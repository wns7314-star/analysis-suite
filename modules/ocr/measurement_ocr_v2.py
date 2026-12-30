from __future__ import annotations

import copy
import hashlib
import io
import json
import math
import os
import sys
import re
import tempfile
import time
import unicodedata
import zipfile
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from xml.etree import ElementTree

# ONNX Runtime enables telemetry in some official builds.  This variable must be
# set before onnxruntime is imported by RapidOCR.
os.environ.setdefault("ORT_DISABLE_TELEMETRY", "1")

import cv2
import numpy as np
from PIL import Image, ImageOps

APP_VERSION = "2.3.0"
SUPPORTED_SUFFIXES = {
    ".bmp",
    ".dib",
    ".gif",
    ".jfif",
    ".jpeg",
    ".jpg",
    ".png",
    ".tif",
    ".tiff",
    ".webp",
}
MEASUREMENT_RE = re.compile(
    r"(?<![\d.])(?P<value>\d+(?:[.,]\d+)?)\s*"
    r"(?P<unit>n\s*m|[uµμ]\s*m|°|d\s*e\s*g)(?![a-z])",
    re.IGNORECASE,
)
POINT_NAME_RE = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,63}")
POINT_BEFORE_VALUE_RE = re.compile(
    r"(?P<point>[A-Za-z][A-Za-z0-9_-]{0,63})"
    r"(?:(?:\s*[=:]\s*)|(?:\s*\(\s*)|\s+)$"
)
NATURAL_PART_RE = re.compile(r"(\d+)")
LEADING_SAMPLE_RE = re.compile(
    r"^((?:sample|specimen|시료|샘플|no)?\s*\d+)", re.IGNORECASE
)


class MeasurementError(RuntimeError):
    pass


class OCRUnavailableError(MeasurementError):
    pass


class BatchCancelled(MeasurementError):
    pass


@dataclass
class Box:
    x: int
    y: int
    w: int
    h: int
    area: int = 0
    label: int = 0

    @property
    def x2(self) -> int:
        return self.x + self.w

    @property
    def y2(self) -> int:
        return self.y + self.h

    @property
    def cx(self) -> float:
        return self.x + self.w / 2

    @property
    def cy(self) -> float:
        return self.y + self.h / 2

    def as_tuple(self) -> tuple[int, int, int, int]:
        return self.x, self.y, self.x2, self.y2

    def clipped(self, width: int, height: int) -> Box:
        x1 = max(0, min(width, self.x))
        y1 = max(0, min(height, self.y))
        x2 = max(x1, min(width, self.x2))
        y2 = max(y1, min(height, self.y2))
        return Box(x1, y1, x2 - x1, y2 - y1, self.area, self.label)


@dataclass
class ParsedMeasurement:
    point_name: str
    value_text: str
    unit: str
    item_index: int = 0
    label: str = ""          # the words written right before this number in its line (its own label)
    start: int = -1          # where this number (with its unit) sits in the normalised text: its token position
    end: int = -1
    trace: str = ""          # ‘2 494’: digits split by a space where a decimal point likely was (kept, never fixed)


@dataclass
class OCRAttempt:
    text: str
    confidence: float
    mode: str
    value_text: str = ""
    unit: str = ""
    point_name: str = ""
    item_index: int = 0
    label: str | None = None  # this number's own label from parsing (None: not parsed from text)
    trace: str = ""           # see ParsedMeasurement.trace
    cut_left: bool = False    # the text starts at the inner left edge of a search tile: its front may be cut off

    @property
    def valid(self) -> bool:
        return bool(self.value_text and self.unit)


@dataclass
class MeasurementDetection:
    detection_id: str
    box: Box
    image_width: int
    image_height: int
    order: int = 0
    value_text: str = ""
    unit: str = ""
    point_name: str = ""
    raw_text: str = ""
    confidence: float = 0.0
    source_mode: str = ""
    orientation: str = "horizontal"
    included: bool = True
    review_required: bool = False
    note: str = ""
    column_key: str = ""
    alternatives: list[OCRAttempt] = field(default_factory=list)
    user_column: str = ""   # the export column the user chose for this reading (review screen): kept as it is
    before_ids: list[str] | None = None   # set to 사용 안 함 on the review screen: the values that came after it
    label: str | None = None  # the label of the reading shown (its parsed own label), None when not known

    @property
    def numeric_value(self) -> float | None:
        if not self.value_text:
            return None
        try:
            return float(Decimal(self.value_text))
        except (InvalidOperation, ValueError):
            return None

    @property
    def center_normalized(self) -> tuple[float, float]:
        if self.image_width <= 0 or self.image_height <= 0:
            return 0.0, 0.0
        return self.box.cx / self.image_width, self.box.cy / self.image_height

    @property
    def group_key(self) -> str:
        return measurement_group(self.unit)

    @property
    def status(self) -> str:
        if not self.included:
            return "제외"
        if self.numeric_value is None or not self.unit:
            return "값 확인 필요"
        if self.review_required:
            return "확인 필요"
        return "정상"


@dataclass
class ImageIdentity:
    path: Path
    sample_id: str
    image_index: int
    inferred: bool = False


@dataclass
class ImageScanResult:
    path: Path
    sample_id: str
    image_index: int
    image_width: int
    image_height: int
    detections: list[MeasurementDetection] = field(default_factory=list)
    selected: bool = True
    elapsed_seconds: float = 0.0
    color_threshold: int | None = None
    used_full_fallback: bool = False
    identity_inferred: bool = False
    error: str = ""
    # which original was read: its SHA-256 when it was read (the same bytes the reading used) and the frame
    source_sha256: str = ""
    frame: int = 1
    # 도구 재편 단계 2: what the user said this image is ('정상' | '불량' | '') and its panel number ('' = another
    # panel) — set only on the review screen, never guessed (see image_tags)
    tag: str = ""
    panel: str = ""

    @property
    def included_detections(self) -> list[MeasurementDetection]:
        return sorted(
            (item for item in self.detections if item.included),
            key=lambda item: (item.order, item.box.y, item.box.x),
        )

    @property
    def status(self) -> str:
        if self.error:
            return "실패"
        included = self.included_detections
        if not included:
            return "측정값 없음"
        if any(item.status != "정상" for item in included):
            return "확인 필요"
        return "정상"


@dataclass
class TemplatePoint:
    slot_id: str
    order: int
    x_norm: float
    y_norm: float
    expected_unit: str = ""
    label: str = ""
    point_name: str = ""
    group_key: str = ""


@dataclass
class MeasurementTemplate:
    reference_name: str
    reference_width: int
    reference_height: int
    points: list[TemplatePoint]
    group_order: list[str] = field(default_factory=list)
    created_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat(timespec="seconds")
    )
    schema_version: int = 3

    def to_dict(self) -> dict[str, object]:
        return {
            "schema_version": self.schema_version,
            "reference_name": self.reference_name,
            "reference_width": self.reference_width,
            "reference_height": self.reference_height,
            "group_order": self.group_order,
            "created_at": self.created_at,
            "points": [
                {
                    "slot_id": point.slot_id,
                    "order": point.order,
                    "x_norm": point.x_norm,
                    "y_norm": point.y_norm,
                    "expected_unit": point.expected_unit,
                    "label": point.label,
                    "point_name": point.point_name,
                    "group_key": point.group_key,
                }
                for point in self.points
            ],
        }

    @classmethod
    def from_dict(cls, data: dict[str, object]) -> MeasurementTemplate:
        points_raw = data.get("points")
        if not isinstance(points_raw, list):
            raise ValueError("템플릿의 points 항목이 올바르지 않습니다.")
        points: list[TemplatePoint] = []
        for index, item in enumerate(points_raw, 1):
            if not isinstance(item, dict):
                raise ValueError("템플릿 측정위치 형식이 올바르지 않습니다.")
            x_norm = float(item.get("x_norm", -1))
            y_norm = float(item.get("y_norm", -1))
            if not (0 <= x_norm <= 1 and 0 <= y_norm <= 1):
                raise ValueError("템플릿 상대좌표가 0~1 범위를 벗어났습니다.")
            points.append(
                TemplatePoint(
                    str(item.get("slot_id") or f"T{index}"),
                    int(item.get("order") or index),
                    x_norm,
                    y_norm,
                    normalize_unit(str(item.get("expected_unit") or "")),
                    str(item.get("label") or f"측정값 {index}"),
                    normalize_point_name(str(item.get("point_name") or "")),
                    str(item.get("group_key") or "")
                    or measurement_group(str(item.get("expected_unit") or "")),
                )
            )
        points.sort(key=lambda point: point.order)
        raw_group_order = data.get("group_order") or []
        if not isinstance(raw_group_order, list):
            raw_group_order = []
        group_order = [
            str(item)
            for item in raw_group_order
            if isinstance(item, str) and item
        ]
        for point in points:
            if point.group_key and point.group_key not in group_order:
                group_order.append(point.group_key)
        return cls(
            reference_name=str(data.get("reference_name") or ""),
            reference_width=int(data.get("reference_width") or 0),
            reference_height=int(data.get("reference_height") or 0),
            points=points,
            group_order=group_order,
            created_at=str(data.get("created_at") or ""),
            schema_version=int(data.get("schema_version") or 2),
        )


@dataclass
class ExportColumn:
    key: str
    display_order: int
    x_norm: float
    y_norm: float
    label: str
    expected_unit: str = ""
    point_name: str = ""
    group_key: str = ""
    points: list[tuple[float, float]] = field(default_factory=list)
    number: int = 0        # its number within its kind (높이 3 → 3), also when it is called by a point name

    @property
    def spread(self) -> float:
        if not self.points:
            return 0.0
        return max(math.dist((self.x_norm, self.y_norm), point) for point in self.points)


@dataclass
class ExportSummary:
    output_path: Path
    selected_images: int
    measurement_count: int
    review_count: int
    column_count: int
    sha256: str
    comparison_record: Path | None = None    # 비교표기록.json (정상·불량 태그가 양쪽 다 있을 때만)


def normalize_unit(unit: str) -> str:
    compact = re.sub(r"\s+", "", unicodedata.normalize("NFKC", unit)).lower()
    if compact == "nm":
        return "nm"
    if compact in {"um", "μm", "µm"}:
        return "µm"
    if compact in {"°", "deg"}:
        return "°"
    return ""


def measurement_group(unit: str) -> str:
    normalized = normalize_unit(unit)
    if normalized in {"nm", "µm"}:
        return "length"
    if normalized == "°":
        return "angle"
    return "unknown"


def measurement_group_label(group_key: str) -> str:
    return {"length": "높이", "angle": "각도", "unknown": "기타"}.get(
        group_key, "기타"
    )


def normalize_point_name(point_name: str) -> str:
    normalized = unicodedata.normalize("NFKC", point_name).strip()
    return normalized if POINT_NAME_RE.fullmatch(normalized) else ""


def point_name_key(point_name: str) -> str:
    return normalize_point_name(point_name).casefold()


def derive_group_order(
    detections: Sequence[MeasurementDetection],
) -> list[str]:
    output: list[str] = []
    for detection in sorted(detections, key=lambda item: (item.order, item.box.y, item.box.x)):
        if not detection.included:
            continue
        key = detection.group_key
        if key not in output:
            output.append(key)
    return output


def complete_group_order(
    group_order: Sequence[str], detections: Sequence[MeasurementDetection]
) -> list[str]:
    output: list[str] = []
    for key in group_order:
        if key and key not in output:
            output.append(key)
    for key in derive_group_order(detections):
        if key not in output:
            output.append(key)
    return output


def order_result_by_groups(
    result: ImageScanResult, group_order: Sequence[str], *, preserve_within_group: bool = False
) -> list[str]:
    resolved = complete_group_order(group_order, result.detections)
    rank = {key: index for index, key in enumerate(resolved)}
    included = sorted(
        (item for item in result.detections if item.included),
        key=lambda item: (
            rank.get(item.group_key, len(rank)),
            item.order if preserve_within_group else 0,
            item.box.y,
            item.box.x,
            point_name_key(item.point_name),
        ),
    )
    excluded = sorted(
        (item for item in result.detections if not item.included),
        key=lambda item: (item.box.y, item.box.x),
    )
    result.detections[:] = included + excluded
    for index, detection in enumerate(result.detections, 1):
        detection.order = index
    return resolved


def in_kept_places(result: ImageScanResult) -> list[MeasurementDetection]:
    """The image's values in their order, one set to 사용 안 함 at the place it had (the list shows those last)."""
    ordered = sorted(result.detections, key=lambda item: (item.order, item.box.y, item.box.x))
    out = [d for d in ordered if d.included or d.before_ids is None]
    for d in ordered:
        if not d.included and d.before_ids is not None:
            out.insert(next((n for n, x in enumerate(out) if x.detection_id in d.before_ids), len(out)), d)
    return out


def switch_use(result: ImageScanResult, detection: MeasurementDetection) -> None:
    """[값 사용 전환]: switched on again, the value is back at its place in the order — and so in its Excel column."""
    ordered = in_kept_places(result)
    if detection.included:
        k = next(n for n, d in enumerate(ordered) if d is detection)
        detection.before_ids = [d.detection_id for d in ordered[k + 1:]]
    elif detection.before_ids is not None:
        for number, d in enumerate(ordered, 1):
            d.order = number
        detection.before_ids = None
    detection.included = not detection.included


def move_detection_within_group(
    result: ImageScanResult, detection: MeasurementDetection, direction: int
) -> bool:
    """Move one included value by one place without crossing a unit group.

    The detection object (not its displayed row number) remains the selection.
    A boundary, excluded/foreign value, or invalid direction is a no-op.
    """
    if direction not in (-1, 1) or not detection.included:
        return False
    ordered = result.included_detections
    positions = [i for i, item in enumerate(ordered) if item.group_key == detection.group_key]
    current = next((i for i, pos in enumerate(positions) if ordered[pos] is detection), None)
    if current is None or not 0 <= current + direction < len(positions):
        return False
    left, right = positions[current], positions[current + direction]
    ordered[left], ordered[right] = ordered[right], ordered[left]
    result.detections[:] = ordered + [item for item in result.detections if not item.included]
    for index, item in enumerate(result.detections, 1):
        item.order = index
    return True


def _append_note(detection: MeasurementDetection, note: str) -> None:
    notes = [item.strip() for item in detection.note.split(";") if item.strip()]
    if note not in notes:
        notes.append(note)
    detection.note = "; ".join(notes)


def mark_duplicate_point_names(result: ImageScanResult) -> None:
    duplicate_note = "동일 이미지 내 포인트명 중복"
    for detection in result.detections:
        had_duplicate_warning = duplicate_note in detection.note
        notes = [
            item.strip()
            for item in detection.note.split(";")
            if item.strip() and item.strip() != duplicate_note
        ]
        detection.note = "; ".join(notes)
        if had_duplicate_warning:
            other_review_reason = (
                detection.numeric_value is None
                or not detection.unit
                or detection.confidence < 0.75
                or any(
                    marker in detection.note
                    for marker in ("불일치", "확정하지 못함", "하단 스케일바")
                )
            )
            detection.review_required = other_review_reason

    by_name: dict[str, list[MeasurementDetection]] = {}
    for detection in result.detections:
        key = point_name_key(detection.point_name)
        if detection.included and key:
            by_name.setdefault(key, []).append(detection)
    for detections in by_name.values():
        if len(detections) < 2:
            continue
        for detection in detections:
            detection.review_required = True
            _append_note(detection, duplicate_note)


def canonical_decimal(value: str) -> str:
    normalized = value.replace(",", ".")
    decimal_value = Decimal(normalized)
    if not decimal_value.is_finite() or decimal_value < 0:
        raise ValueError("측정값은 0 이상의 유한 숫자여야 합니다.")
    # Decimal keeps the number of displayed fractional digits.  Measurement
    # precision is meaningful, so 428.0 and 1.2300 must not become 428/1.23.
    return format(decimal_value, "f")


def decimal_places(value: str) -> int:
    normalized = value.replace(",", ".")
    return len(normalized.rsplit(".", 1)[1]) if "." in normalized else 0


def parse_measurement_items(text: str) -> list[ParsedMeasurement]:
    normalized = unicodedata.normalize("NFKC", text)
    normalized = normalized.translate(str.maketrans({"，": ".", "．": ".", "·": "."}))
    parsed: list[ParsedMeasurement] = []
    previous_end = 0
    for match in MEASUREMENT_RE.finditer(normalized):
        prefix = normalized[previous_end : match.start()]
        point_match = POINT_BEFORE_VALUE_RE.search(prefix)
        point_name = (
            normalize_point_name(point_match.group("point")) if point_match else ""
        )
        # A bare digit group separated by whitespace usually means OCR lost a
        # decimal point ("2 494 µm").  The reading is kept as it was read — never fixed by guessing where the
        # point goes — and carries its trace so it is shown for a check (decimal_checks).
        split = re.search(r"(\d+)(\s+)$", prefix) if not point_name else None
        if split and re.fullmatch(r"\d+", match.group("value")):
            before = prefix[: split.start()]
            point_match = POINT_BEFORE_VALUE_RE.search(before)
            unit = normalize_unit(match.group("unit"))
            if unit:
                parsed.append(ParsedMeasurement(
                    normalize_point_name(point_match.group("point")) if point_match else "",
                    canonical_decimal(split.group(1) + match.group("value")), unit, item_index=len(parsed),
                    label=before.strip(" =:\t"), start=previous_end + split.start(), end=match.end(),
                    trace=f"{split.group(1)} {match.group('value')}"))
            previous_end = match.end()
            continue
        if not point_name and re.search(r"\d\s+$", prefix):
            previous_end = match.end()
            continue
        try:
            value = canonical_decimal(match.group("value"))
        except (InvalidOperation, ValueError):
            previous_end = match.end()
            continue
        unit = normalize_unit(match.group("unit"))
        if unit:
            parsed.append(
                ParsedMeasurement(point_name, value, unit, item_index=len(parsed),
                                  label=prefix.strip(" =:\t"), start=match.start(), end=match.end())
            )
        previous_end = match.end()
    return parsed


def parse_measurement_text(text: str) -> tuple[str, str] | None:
    # a reading split where a point likely was (‘2 35 µm’) is never taken as one plain value: OCR keeps it only
    # as a reading to check (decimal_checks)
    parsed = [p for p in parse_measurement_items(text) if not p.trace]
    if not parsed:
        return None
    return parsed[0].value_text, parsed[0].unit


def validate_point_name(point_name: str) -> str:
    if not point_name.strip():
        return ""
    normalized = normalize_point_name(point_name)
    if not normalized:
        raise ValueError(
            "포인트명은 영문으로 시작하고 영문·숫자·하이픈·언더바만 사용하세요."
        )
    return normalized


def validate_manual_measurement(value: str, unit: str) -> tuple[str, str]:
    try:
        normalized_value = canonical_decimal(value.strip())
    except (InvalidOperation, ValueError) as exc:
        raise ValueError("수치값은 0 이상의 숫자로 입력하세요.") from exc
    normalized_unit = normalize_unit(unit)
    if not normalized_unit:
        raise ValueError("단위는 nm, µm(um) 또는 °(deg)만 사용할 수 있습니다.")
    return normalized_value, normalized_unit


def _natural_sort_key(text: str) -> tuple[tuple[int, object], ...]:
    normalized = unicodedata.normalize("NFKC", text).strip().casefold()
    key: list[tuple[int, object]] = []
    for part in NATURAL_PART_RE.split(normalized):
        if not part:
            continue
        key.append((0, int(part)) if part.isdigit() else (1, part))
    key.append((2, normalized))
    return tuple(key)


def split_sample_and_sequence(filename_or_stem: str) -> tuple[str, str]:
    stem = unicodedata.normalize("NFKC", Path(filename_or_stem).stem).strip()
    if not stem:
        raise ValueError("빈 파일명")
    segments: list[tuple[int, int]] = []
    start: int | None = None
    for index, character in enumerate(stem):
        if character.isalnum():
            start = index if start is None else start
        elif start is not None:
            segments.append((start, index))
            start = None
    if start is not None:
        segments.append((start, len(stem)))
    if len(segments) >= 2:
        first_start, first_end = segments[0]
        first = stem[first_start:first_end]
        if any(character.isdigit() for character in first):
            return first, stem[segments[1][0] :]
        if len(segments) >= 3:
            second_start, second_end = segments[1]
            second = stem[second_start:second_end]
            if any(character.isdigit() for character in second):
                return stem[:second_end], stem[segments[2][0] :]
    match = LEADING_SAMPLE_RE.match(stem)
    if match:
        return match.group(1), stem[match.end() :]
    # Names whose sample code has no digit (``LotA_01``, ``Ref-02``,
    # ``Sample_A_01``): the first segment with a number is the image number when
    # it is the last segment; otherwise it ends the sample code.  This matches
    # how the image Excel tool groups the same files, so one analysis case reads
    # the same sample code in both tools.
    numbered = [i for i, (s, e) in enumerate(segments) if i and any(c.isdigit() for c in stem[s:e])]
    if numbered:
        k = numbered[0]
        if k < len(segments) - 1:
            return stem[: segments[k][1]], stem[segments[k + 1][0] :]
        return stem[: segments[k - 1][1]], stem[segments[k][0] :]
    raise ValueError("파일명에서 시료와 이미지 순번을 구분할 수 없습니다.")


def settled(value):
    """The resolved path.  Inside the suite an original of the case is stored resolved and is not resolved again: that
    asked a slow folder several times per picture whenever this screen opened (작업방 #315)."""
    core = sys.modules.get("suite.core")
    return core.settled(value) if core else Path(value).expanduser().resolve()


def infer_identities(paths: Iterable[str | os.PathLike[str]]) -> list[ImageIdentity]:
    unique: dict[str, Path] = {}
    for raw in paths:
        path = settled(raw)
        if path.suffix.lower() in SUPPORTED_SUFFIXES:
            unique.setdefault(os.path.normcase(str(path)), path)
    ordered = sorted(unique.values(), key=lambda path: _natural_sort_key(path.name))
    identities: list[ImageIdentity] = []
    for fallback_index, path in enumerate(ordered, 1):
        try:
            sample_id, remainder = split_sample_and_sequence(path.name)
            matches = re.findall(r"\d+", remainder)
            if not matches:
                raise ValueError("이미지 순번 없음")
            identities.append(ImageIdentity(path, sample_id, int(matches[0]), False))
        except ValueError:
            identities.append(
                ImageIdentity(path, path.parent.name or "미분류", fallback_index, True)
            )
    identities.sort(
        key=lambda item: (
            _natural_sort_key(item.sample_id),
            item.image_index,
            _natural_sort_key(item.path.name),
        )
    )
    return identities


def identity_warnings(identities: Sequence[ImageIdentity]) -> list[str]:
    """Filename problems to confirm before OCR starts.

    Same sample + same image number (``S1_01`` and ``S1_1``) or a filename whose
    sample/number could not be read would put the wrong image in a row, so the
    user is asked to check them before scanning instead of finding out later.
    """

    warnings: list[str] = []
    seen: dict[tuple[str, int], list[str]] = {}
    for identity in identities:
        if identity.inferred:
            continue
        key = (unicodedata.normalize("NFKC", identity.sample_id).casefold(), identity.image_index)
        seen.setdefault(key, []).append(identity.path.name)
    for (_, number), names in seen.items():
        if len(names) > 1:
            warnings.append(f"같은 시료·순번({number}번) 파일이 여러 개: {', '.join(names)}")
    unparsed = [identity.path.name for identity in identities if identity.inferred]
    if unparsed:
        shown = ", ".join(unparsed[:5]) + (f" 외 {len(unparsed) - 5}개" if len(unparsed) > 5 else "")
        warnings.append(f"파일명에서 시료·순번을 읽지 못해 폴더명으로 임시 지정(*): {shown}")
    return warnings


def supported_image_paths(paths: Iterable[str | os.PathLike[str]]) -> list[Path]:
    return [item.path for item in infer_identities(paths)]


def file_sha256(path: str | os.PathLike[str]) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _components(mask: np.ndarray, min_area: int = 3) -> list[Box]:
    count, _, stats, _ = cv2.connectedComponentsWithStats(mask, 8)
    result: list[Box] = []
    for label in range(1, count):
        x, y, w, h, area = map(int, stats[label])
        if area >= min_area:
            result.append(Box(x, y, w, h, area, label))
    return result


def _color_layers(
    rgb: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, int]:
    rgb16 = rgb.astype(np.int16)
    chroma = rgb16.max(axis=2) - rgb16.min(axis=2)
    noise = float(np.percentile(chroma, 97))
    threshold = int(min(24, max(8, round(noise + 5))))
    base = np.where(chroma >= threshold, 255, 0).astype(np.uint8)
    height, width = base.shape
    run = max(25, round(min(height, width) * 0.055))
    horizontal = cv2.morphologyEx(
        base, cv2.MORPH_OPEN, np.ones((1, run), np.uint8)
    )
    vertical = cv2.morphologyEx(
        base, cv2.MORPH_OPEN, np.ones((run, 1), np.uint8)
    )
    lines = cv2.bitwise_or(horizontal, vertical)
    widened = cv2.dilate(lines, np.ones((3, 3), np.uint8))
    text = cv2.bitwise_and(base, cv2.bitwise_not(widened))
    return base, lines, text, threshold


def line_layers(rgb: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(all long thin colored line pixels, the bent/diagonal ones among them).

    A measurement line is a colored component much longer than a glyph and thin for its length, in any
    direction (horizontal, vertical, or the two arms of an angle).  Glyphs are short, so real text — also text
    written sideways — never counts as a line."""
    base, lines, _, _ = _color_layers(rgb)
    height, width = base.shape
    run = max(25, round(min(height, width) * 0.055))
    count, labels, stats, _ = cv2.connectedComponentsWithStats(base, 8)
    long_thin = np.zeros(count, bool)
    bent = np.zeros(count, bool)
    for label in range(1, count):
        x, y, w, h, area = map(int, stats[label])
        length = max(w, h)
        if length >= run and area <= length * 8:
            long_thin[label] = True
            bent[label] = min(w, h) >= run // 2          # neither flat nor upright: an angle's arms
    mask = np.where(long_thin[labels], 255, 0).astype(np.uint8) | lines
    return mask, np.where(bent[labels], 255, 0).astype(np.uint8)


def erase_lines(rgb: np.ndarray, mask: np.ndarray | None = None) -> np.ndarray:
    """The picture with its measurement lines painted over by the surrounding background (glyphs untouched)."""
    if mask is None:
        mask, _ = line_layers(rgb)
    if not np.count_nonzero(mask):
        return rgb
    wide = cv2.dilate(mask, np.ones((5, 5), np.uint8))
    return cv2.cvtColor(cv2.inpaint(cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR), wide, 3, cv2.INPAINT_TELEA),
                        cv2.COLOR_BGR2RGB)


def info_bar_top(rgb: np.ndarray) -> int | None:
    """Top row of a dark information bar along the bottom (instrument data, date, scale), or None.

    Dark rows with bright lettering are not enough: a dark sample picture with bright measurement labels looks
    the same.  A bar counts only with evidence of its own — a band of rows, dark across at least 80 % of the
    width and reaching the bottom, that starts inside the bottom 10 % with a sharp edge: the rows just above
    are clearly brighter (by 20 or more) or a bright separator line runs across them — and that is one even
    color behind its lettering.  The lettering itself is required but is never the evidence.  Without that
    evidence nothing is treated as a bar."""
    height, width = rgb.shape[:2]
    if height < 50:
        return None
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    limit = int(height * 0.88)                       # look a little higher than 10 % to see where the band starts
    top = None
    for y in range(height - 1, limit - 1, -1):
        row = gray[y]
        if np.median(row) < 60 and np.count_nonzero(row < 60) >= 0.8 * width:
            top = y
        elif top is None and y >= height - 3:
            continue                                     # a border line at the very bottom
        else:
            break
    if top is None or top <= limit or top < int(height * 0.90) or height - top < max(6, height * 0.02):
        return None                                      # no edge in sight, or not in the bottom 10 %
    bar = gray[top:height]
    letters = bar > 180
    if np.count_nonzero(letters) < 20:
        return None
    ground = bar[bar <= 120]
    if ground.size < bar.size * 0.6 or float(np.std(ground)) > 10:
        return None                                      # not one even color behind the lettering
    above = gray[max(0, top - 6):top - 1]
    step = float(np.median(above)) - float(np.median(ground)) if above.size else 0.0
    separator = any(np.count_nonzero(gray[y] > 150) >= 0.8 * width for y in range(max(0, top - 3), top))
    if step < 20 and not separator:
        return None                                      # nothing sets the band apart from the picture above
    return top


def _interval_gap(a0: float, a1: float, b0: float, b1: float) -> float:
    if a1 < b0:
        return b0 - a1
    if b1 < a0:
        return a0 - b1
    return 0.0


def detect_colored_measurement_regions(
    rgb: np.ndarray,
) -> tuple[list[tuple[Box, str]], int]:
    height, width = rgb.shape[:2]
    base, lines, _, threshold = _color_layers(rgb)
    base_components = _components(base, 12)
    anchors: list[Box] = []
    minimum_length = max(42, int(min(height, width) * 0.075))
    for box in base_components:
        line_pixels = int(np.count_nonzero(lines[box.y : box.y2, box.x : box.x2]))
        if max(box.w, box.h) >= minimum_length and line_pixels >= 20:
            anchors.append(box)
    anchor_labels = {box.label for box in anchors}
    words = [
        box
        for box in base_components
        if box.label not in anchor_labels
        and box.area >= 20
        and box.w >= 6
        and box.h >= 4
        and box.w <= width * 0.35
        and box.h <= height * 0.35
    ]

    possible_pairs: list[tuple[float, int, int]] = []
    for anchor_index, anchor in enumerate(anchors):
        vertical_line = anchor.h > anchor.w * 1.35
        for word_index, word in enumerate(words):
            if vertical_line:
                along = _interval_gap(anchor.y, anchor.y2, word.y, word.y2)
                across = _interval_gap(anchor.x, anchor.x2, word.x, word.x2)
                limit = max(80.0, width * 0.13)
                center_distance = abs(word.cy - anchor.cy)
            else:
                along = _interval_gap(anchor.x, anchor.x2, word.x, word.x2)
                across = _interval_gap(anchor.y, anchor.y2, word.y, word.y2)
                limit = max(60.0, height * 0.13)
                center_distance = abs(word.cx - anchor.cx)
            if along > max(12.0, max(anchor.w, anchor.h) * 0.12) or across > limit:
                continue
            size_bonus = min(word.area, 500) * 0.015
            overlap_bonus = 20.0 if across == 0 else 0.0
            score = across + center_distance * 0.25 - size_bonus - overlap_bonus
            possible_pairs.append((score, anchor_index, word_index))

    assignments: dict[int, Box] = {}
    used_words: set[int] = set()
    for _, anchor_index, word_index in sorted(possible_pairs):
        if anchor_index in assignments or word_index in used_words:
            continue
        assignments[anchor_index] = words[word_index]
        used_words.add(word_index)

    regions: list[tuple[Box, str]] = []
    for anchor_index, anchor in enumerate(anchors):
        word = assignments.get(anchor_index)
        if word is not None:
            pad_x, pad_y = 12, 7
            region = Box(
                word.x - pad_x,
                word.y - pad_y,
                word.w + pad_x * 2,
                word.h + pad_y * 2,
                word.area,
            ).clipped(width, height)
            orientation = (
                "external_vertical"
                if word.h > word.w * 1.35
                else "external_horizontal"
            )
        else:
            pad = 7
            region = Box(
                anchor.x - pad,
                anchor.y - pad,
                anchor.w + pad * 2,
                anchor.h + pad * 2,
                anchor.area,
            ).clipped(width, height)
            orientation = (
                "internal_vertical"
                if anchor.h > anchor.w * 1.35
                else "internal_horizontal"
            )
        regions.append((region, orientation))

    deduped: list[tuple[Box, str]] = []
    for region, orientation in sorted(regions, key=lambda item: (item[0].y, item[0].x)):
        duplicate = False
        for previous, _ in deduped:
            inter_w = max(0, min(region.x2, previous.x2) - max(region.x, previous.x))
            inter_h = max(0, min(region.y2, previous.y2) - max(region.y, previous.y))
            overlap = inter_w * inter_h
            smaller = min(region.w * region.h, previous.w * previous.h)
            if smaller and overlap / smaller >= 0.65:
                duplicate = True
                break
        if not duplicate:
            deduped.append((region, orientation))
    return deduped, threshold


def _chroma_projection(crop: np.ndarray, low: int = 4) -> np.ndarray:
    array = crop.astype(np.float32)
    score = array.max(axis=2) - array.min(axis=2)
    positive = score[score > low]
    high = float(np.percentile(positive, 98)) if positive.size else float(low + 8)
    high = max(high, low + 8)
    gray = 255 - np.clip((score - low) * 255 / (high - low), 0, 255)
    return cv2.cvtColor(gray.astype(np.uint8), cv2.COLOR_GRAY2BGR)


def _contrast_projection(rgb: np.ndarray) -> np.ndarray:
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    # Stretch only existing pixel information; never synthesize digits.
    gray = cv2.normalize(gray, None, 0, 255, cv2.NORM_MINMAX)
    gray = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(gray)
    return cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)


def search_tiles(width: int, height: int, side: int = 640, overlap: int = 128) -> list[Box]:
    """Cover every original pixel, including borders, with overlapping tiles."""
    if side <= 0 or not 0 <= overlap < side:
        raise ValueError("Invalid tile size/overlap")
    def starts(length: int) -> list[int]:
        if length <= side:
            return [0]
        positions = list(range(0, length - side + 1, side - overlap))
        if positions[-1] != length - side:
            positions.append(length - side)
        return positions
    return [Box(x, y, min(side, width - x), min(side, height - y))
            for y in starts(height) for x in starts(width)]


def detection_tiles(width: int, height: int, side: int = 640, overlap: int = 128) -> list[Box]:
    """The search tiles plus a second grid moved by about half a tile: every inner edge of the first grid lies
    well inside (at least side/4 from the border of) a second-grid tile, so a value cut by one tile is whole in
    another."""
    first = search_tiles(width, height, side, overlap)
    def shifted(length: int, starts: list[int]) -> list[int]:
        if length <= side:
            return []
        edges = sorted({s for s in starts if s > 0} | {s + side for s in starts if s + side < length})
        out: list[int] = []
        group: list[int] = []
        for edge in edges + [None]:
            if edge is not None and (not group or edge - group[0] <= side // 2):
                group.append(edge)
                continue
            if group:
                middle = (group[0] + group[-1]) // 2
                out.append(min(max(0, middle - side // 2), length - side))
            group = [edge] if edge is not None else []
        return sorted(set(out))
    xs = sorted({t.x for t in first})
    ys = sorted({t.y for t in first})
    extra = [(x, y) for x in shifted(width, xs) for y in ys] + [(x, y) for x in xs for y in shifted(height, ys)]
    seen = {(t.x, t.y) for t in first}
    tiles = list(first)
    for x, y in extra:
        if (x, y) not in seen:
            seen.add((x, y))
            tiles.append(Box(x, y, min(side, width - x), min(side, height - y)))
    return tiles


def _same_text_box(first: Box, second: Box) -> bool:
    """Use physical overlap, not 9% of the entire image (which merged neighbours)."""
    iw = max(0, min(first.x2, second.x2) - max(first.x, second.x))
    ih = max(0, min(first.y2, second.y2) - max(first.y, second.y))
    smaller = min(first.w * first.h, second.w * second.h)
    if not smaller or iw * ih / smaller < 0.55:
        return False
    return abs(first.cy - second.cy) <= max(first.h, second.h) * 0.55


def detect_unanchored_color_text(rgb: np.ndarray) -> list[tuple[Box, str]]:
    """Find colored glyph groups even when the neural detector misses a small word."""
    height, width = rgb.shape[:2]
    base, lines, text, _ = _color_layers(rgb)
    if np.count_nonzero(base) > base.size * 0.20:
        return []  # Dense colored backgrounds use the general text detector.
    output: list[tuple[Box, str]] = []
    for kernel, orientation in [((3, 13), "horizontal"), ((13, 3), "vertical")]:
        joined = cv2.morphologyEx(text, cv2.MORPH_CLOSE, np.ones(kernel, np.uint8))
        for box in _components(joined, 20):
            long_side, short_side = max(box.w, box.h), min(box.w, box.h)
            if not (18 <= long_side <= 500 and 5 <= short_side <= 60):
                continue
            if orientation == "horizontal" and box.w < box.h * 1.8:
                continue
            if orientation == "vertical" and box.h < box.w * 1.8:
                continue
            region = Box(box.x - 5, box.y - 4, box.w + 10, box.h + 8).clipped(width, height)
            output.append((region, orientation))
    # A whole vertical word must not be suppressed by an earlier single-glyph box.
    deduped = []
    for region, orientation in sorted(output, key=lambda pair: pair[0].w * pair[0].h, reverse=True):
        if not any(_same_text_box(region, other) for other, _ in deduped):
            deduped.append((region, orientation))
    return deduped


def detect_sparse_monochrome_text(rgb: np.ndarray) -> list[tuple[Box, str]]:
    """Rescue thin grayscale glyphs on smooth local backgrounds.

    Textured SEM tiles stay with the neural detector. A sparse-foreground check
    avoids running recognition on hundreds of texture components.
    """
    height, width = rgb.shape[:2]
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    candidates = []
    for tile in search_tiles(width, height):
        local = gray[tile.y:tile.y2, tile.x:tile.x2]
        p10, median, p90 = np.percentile(local, [10, 50, 90])
        if p90 - p10 > 10:
            continue
        difference = np.abs(local.astype(np.float32) - median)
        threshold = max(5, float(p90 - p10) * 2)
        mask = np.uint8(difference >= threshold) * 255
        fraction = np.count_nonzero(mask) / mask.size
        if not 0 < fraction <= 0.08:
            continue
        joined = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((3, 13), np.uint8))
        for box in _components(joined, 20):
            if not (18 <= box.w <= 500 and 5 <= box.h <= 60 and box.w >= box.h * 1.8):
                continue
            # A word cut at an internal tile seam must be read from its neighbour.
            if ((box.x <= 1 and tile.x > 0) or (box.x2 >= tile.w - 1 and tile.x2 < width)
                or (box.y <= 1 and tile.y > 0) or (box.y2 >= tile.h - 1 and tile.y2 < height)):
                continue
            region = Box(tile.x + box.x - 5, tile.y + box.y - 4, box.w + 10, box.h + 8).clipped(width, height)
            candidates.append((region, "horizontal"))
    result = []
    for region, orientation in sorted(candidates, key=lambda pair: pair[0].w * pair[0].h, reverse=True):
        if not any(_same_text_box(region, other) for other, _ in result):
            result.append((region, orientation))
    return result


def is_scale_bar_candidate(rgb: np.ndarray, box: Box, attempt: OCRAttempt) -> bool:
    """Only a unitless-name length near an actual footer bar is excluded.

    Angles and named points are not scale bars, even at the bottom edge.
    """
    height, width = rgb.shape[:2]
    if attempt.unit not in {"nm", "µm"} or attempt.point_name or box.cy < height * 0.85:
        return False
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    x0, x1 = max(0, box.x - box.w), min(width, box.x2 + box.w)
    radius = max(15, int(box.h * 2.2))
    y0, y1 = max(0, box.y - radius), min(height, box.y2 + radius)
    band = gray[y0:y1, x0:x1]
    if band.size == 0:
        return False
    length = max(10, int(box.w * 0.2))
    _, binary = cv2.threshold(band, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
    side_lines = []
    for mask in (binary, cv2.bitwise_not(binary)):
        lines = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((1, length), np.uint8))
        for line in _components(lines, length):
            if line.h > max(5, box.h * 0.4) or line.w < length:
                continue
            ly = y0 + line.cy
            lx, rx = x0 + line.x, x0 + line.x2
            if not box.y - 2 <= ly <= box.y2 + 2 and lx < box.cx < rx:
                return True
            if box.y <= ly <= box.y2 and (rx <= box.x + box.w * 0.4 or lx >= box.x2 - box.w * 0.4):
                side_lines.append((lx, rx, ly))
    return any(left[1] <= box.cx <= right[0] and abs(left[2] - right[2]) <= 3
               for left in side_lines for right in side_lines if left != right)


def disable_onnxruntime_telemetry() -> bool:
    """Turn off ONNX Runtime telemetry on every platform.

    ``ORT_DISABLE_TELEMETRY`` is honoured only by non-Windows builds.  Official
    Windows builds emit ETW trace events unless the Python API below is called,
    so the OCR engine calls it before any inference session is created.
    """

    os.environ["ORT_DISABLE_TELEMETRY"] = "1"
    try:
        import onnxruntime
    except Exception:  # pragma: no cover - reported by RapidOCREngine
        return False
    disable = getattr(onnxruntime, "disable_telemetry_events", None)
    if disable is None:
        return False
    disable()
    return True


class RapidOCREngine:
    """In-process local OCR.  No image or OCR text is sent over the network.

    Models are loaded only from the files bundled in the installed RapidOCR
    package; automatic model download is never used, and ONNX Runtime telemetry
    is disabled before the engine is created.
    """

    def __init__(self) -> None:
        try:
            self.telemetry_disabled = disable_onnxruntime_telemetry()
            import rapidocr
            from rapidocr import RapidOCR
        except Exception as exc:  # pragma: no cover - environment dependent
            raise OCRUnavailableError(
                "OCR 구성요소(RapidOCR)를 찾을 수 없습니다. 배포 폴더 전체를 다시 복사한 뒤 "
                "CHECK_WINDOWS.cmd로 확인하세요."
            ) from exc
        if not self.telemetry_disabled:
            raise OCRUnavailableError(
                "ONNX Runtime 원격 진단(텔레메트리)을 끌 수 없어 OCR을 시작하지 않습니다."
            )

        model_root = Path(rapidocr.__file__).resolve().parent / "models"
        model_paths = {
            "Det.model_path": model_root / "PP-OCRv6_det_small.onnx",
            "Cls.model_path": model_root / "ch_ppocr_mobile_v2.0_cls_mobile.onnx",
            "Rec.model_path": model_root / "PP-OCRv6_rec_small.onnx",
        }
        missing = [path.name for path in model_paths.values() if not path.is_file()]
        if missing:
            raise OCRUnavailableError(
                "로컬 OCR 모델이 누락되었습니다. 네트워크 자동 다운로드는 실행하지 "
                f"않습니다: {', '.join(missing)}"
            )
        params: dict[str, object] = {
            "Global.log_level": "error",
            "Global.model_root_dir": str(model_root),
        }
        params.update({key: str(value) for key, value in model_paths.items()})
        try:
            self._engine = RapidOCR(params=params)
        except Exception as exc:  # pragma: no cover - environment dependent
            raise OCRUnavailableError(f"RapidOCR 초기화 실패: {exc}") from exc

    def recognize_region(
        self, rgb: np.ndarray, region: Box, orientation: str
    ) -> list[OCRAttempt]:
        crop = rgb[region.y : region.y2, region.x : region.x2]
        if crop.size == 0:
            return []
        variants: list[tuple[str, np.ndarray]] = [
            ("raw", cv2.cvtColor(crop, cv2.COLOR_RGB2BGR)),
            ("chroma", _chroma_projection(crop)),
        ]
        if "vertical" in orientation or region.h > region.w * 1.15:
            variants.extend(
                [
                    ("raw_rot90", cv2.rotate(cv2.cvtColor(crop, cv2.COLOR_RGB2BGR), cv2.ROTATE_90_COUNTERCLOCKWISE)),
                    (
                        "chroma_rot90",
                        cv2.rotate(
                            _chroma_projection(crop), cv2.ROTATE_90_COUNTERCLOCKWISE
                        ),
                    ),
                    ("raw_rot270", cv2.rotate(cv2.cvtColor(crop, cv2.COLOR_RGB2BGR), cv2.ROTATE_90_CLOCKWISE)),
                    ("chroma_rot270", cv2.rotate(_chroma_projection(crop), cv2.ROTATE_90_CLOCKWISE)),
                ]
            )
        if orientation == "internal_vertical":
            band_half = max(14, min(20, region.h // 7))
            center = region.h // 2
            y0, y1 = max(0, center - band_half), min(region.h, center + band_half)
            mid = crop[y0:y1, :]
            if mid.size:
                variants.extend(
                    [("mid_raw", cv2.cvtColor(mid, cv2.COLOR_RGB2BGR)), ("mid_chroma", _chroma_projection(mid))]
                )
        attempts: list[OCRAttempt] = []
        for mode, variant in variants:
            try:
                output = self._engine(
                    variant, use_det=False, use_cls=False, use_rec=True
                )
                text = output.txts[0] if output.txts else ""
                confidence = float(output.scores[0]) if output.scores else 0.0
            except Exception as exc:
                attempts.append(OCRAttempt(f"OCR 오류: {exc}", 0.0, mode))
                continue
            parsed_items = parse_measurement_items(text)
            if not parsed_items:
                attempts.append(OCRAttempt(text, confidence, mode))
                continue
            for parsed in parsed_items:
                attempts.append(
                    OCRAttempt(
                        text=text,
                        confidence=confidence,
                        mode=mode,
                        value_text=parsed.value_text,
                        unit=parsed.unit,
                        point_name=parsed.point_name,
                        item_index=parsed.item_index,
                        label=parsed.label,
                        trace=parsed.trace,
                    )
                )
        return attempts

    def reread_zoomed(self, rgb: np.ndarray, box: Box, height: int = 64) -> list[str]:
        """The text in ``box`` read again with its letters enlarged to about ``height`` px and the contrast
        stretched: a faint or one-pixel decimal point that the first reading missed becomes visible."""
        pad = max(3, box.h // 3)
        y0, y1 = max(0, box.y - pad), min(rgb.shape[0], box.y2 + pad)
        x0, x1 = max(0, box.x - pad), min(rgb.shape[1], box.x2 + pad)
        crop = rgb[y0:y1, x0:x1]
        if crop.size == 0:
            return []
        scale = max(1.0, height / max(1, box.h))
        big = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        gray = cv2.normalize(cv2.cvtColor(big, cv2.COLOR_RGB2GRAY), None, 0, 255, cv2.NORM_MINMAX)
        # every mark clearly off the background made solid (a faint point too), dark text on white
        level = cv2.cvtColor(big, cv2.COLOR_RGB2GRAY).astype(np.int16)
        edge = np.concatenate([level[0], level[-1], level[:, 0], level[:, -1]])
        off = np.abs(level - int(np.median(edge)))
        solid = np.where(off > max(12, 0.12 * float(off.max() or 1)), 0, 255).astype(np.uint8)
        texts = []
        for variant in (cv2.cvtColor(big, cv2.COLOR_RGB2BGR), cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR),
                        cv2.cvtColor(solid, cv2.COLOR_GRAY2BGR)):
            try:
                output = self._engine(variant, use_det=False, use_cls=False, use_rec=True)
            except Exception:
                continue
            texts.extend(str(t) for t in (output.txts or ()))
        return texts

    def detect_full_image(
        self, rgb: np.ndarray, *, deep_verify: bool = False,
        cancelled: Callable[[], bool] | None = None, line_mask: np.ndarray | None = None,
    ) -> list[tuple[Box, OCRAttempt]]:
        """Whole-frame search plus magnified overlapping tiles, always enabled.

        Also: a second tile grid across the first grid's edges (contrast view), and — when the picture has
        measurement lines — the whole frame once more with the lines painted over (mode ``nolines``), so a line
        is never read as a ‘1’ and a value crossed by a line is still read."""
        height, width = rgb.shape[:2]
        detections: list[tuple[Box, OCRAttempt]] = []
        views = [(Box(0, 0, width, height), "raw", 1.0)]
        side = 480 if deep_verify else 640
        first = {(t.x, t.y) for t in search_tiles(width, height, side=side)}
        for box in detection_tiles(width, height, side=side):
            views.append((box, "contrast", 2.0))
            if (box.x, box.y) not in first:
                continue
            crop = rgb[box.y:box.y2, box.x:box.x2]
            chroma = crop.max(axis=2).astype(np.int16) - crop.min(axis=2).astype(np.int16)
            if np.count_nonzero(chroma > 8) >= 16:
                views.append((box, "chroma", 2.0))
        if line_mask is None:
            line_mask, _ = line_layers(rgb)
        clean = erase_lines(rgb, line_mask) if np.count_nonzero(line_mask) else None
        if clean is not None:
            views.append((Box(0, 0, width, height), "nolines", 1.0))
        for region, mode, scale in views:
            if cancelled and cancelled():
                raise BatchCancelled("사용자가 검사를 취소했습니다.")
            crop = (clean if mode == "nolines" else rgb)[region.y:region.y2, region.x:region.x2]
            if mode in ("raw", "nolines"):
                view = cv2.cvtColor(crop, cv2.COLOR_RGB2BGR)
            elif mode == "chroma":
                view = _chroma_projection(crop, low=2)
            else:
                view = _contrast_projection(crop)
            if scale != 1:
                view = cv2.resize(view, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
            pad = 32
            # Constant median margin avoids repeating edge glyphs or adding false digits.
            background = tuple(float(x) for x in np.median(view.reshape(-1, 3), axis=0))
            view = cv2.copyMakeBorder(view, pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=background)
            for box, attempt in self._detect_view(view):
                x1 = int(math.floor((box.x - pad) / scale)) + region.x
                y1 = int(math.floor((box.y - pad) / scale)) + region.y
                x2 = int(math.ceil((box.x2 - pad) / scale)) + region.x
                y2 = int(math.ceil((box.y2 - pad) / scale)) + region.y
                mapped = Box(x1, y1, x2 - x1, y2 - y1).clipped(width, height)
                if mapped.w and mapped.h:
                    attempt.mode = mode + (":metadata" if "metadata" in attempt.mode else "")
                    attempt.cut_left = region.x > 0 and x1 <= region.x + TILE_EDGE
                    detections.append((mapped, attempt))
        return detections

    def _detect_view(self, bgr: np.ndarray) -> list[tuple[Box, OCRAttempt]]:
        try:
            output = self._engine(bgr, use_det=True, use_cls=True, use_rec=True)
        except Exception as exc:
            raise MeasurementError(f"전체 이미지 OCR 실패: {exc}") from exc
        if output.txts is None or output.boxes is None:
            return []
        scores = output.scores or tuple(0.0 for _ in output.txts)
        detections: list[tuple[Box, OCRAttempt]] = []
        metadata_boxes = [np.asarray(points, dtype=float) for points, text in zip(output.boxes, output.txts)
                          if re.search(r"\b(?:HFW|HV|WD|MAG|TILT|EHT)\b", str(text), re.IGNORECASE)]
        metadata_top = min((b[:, 1].min() for b in metadata_boxes), default=float("inf"))
        for points, text, confidence in zip(output.boxes, output.txts, scores):
            parsed_items = parse_measurement_items(str(text))
            if not parsed_items:
                continue
            array = np.asarray(points, dtype=float)
            x1, y1 = np.floor(array.min(axis=0)).astype(int)
            x2, y2 = np.ceil(array.max(axis=0)).astype(int)
            box = Box(int(x1), int(y1), max(1, int(x2 - x1)), max(1, int(y2 - y1)))
            for parsed in parsed_items:
                detections.append(
                    (
                        box,
                        OCRAttempt(
                            text=str(text),
                            confidence=float(confidence),
                            mode="metadata" if len(metadata_boxes) >= 2 and box.y >= metadata_top - 5 else "full_image",
                            value_text=parsed.value_text,
                            unit=parsed.unit,
                            point_name=parsed.point_name,
                            item_index=parsed.item_index,
                            label=parsed.label,
                            trace=parsed.trace,
                        ),
                    )
                )
        return detections


def _build_detection(
    detection_id: str,
    region: Box,
    orientation: str,
    image_width: int,
    image_height: int,
    attempts: list[OCRAttempt],
) -> MeasurementDetection:
    valid = sorted(
        (attempt for attempt in attempts if attempt.valid),
        key=lambda attempt: attempt.confidence,
        reverse=True,
    )
    if valid:
        chosen = valid[0]
        unique_values = {(attempt.value_text, attempt.unit) for attempt in valid}
        unique_point_names = {
            point_name_key(attempt.point_name)
            for attempt in valid
            if attempt.point_name
        }
        review = (
            chosen.confidence < 0.75
            or len(unique_values) > 1
            or len(unique_point_names) > 1
        )
        notes: list[str] = []
        if chosen.confidence < 0.75:
            notes.append("낮은 OCR 신뢰도")
        if len(unique_values) > 1:
            notes.append("전처리별 판독값 불일치")
        if len(unique_point_names) > 1:
            notes.append("전처리별 포인트명 불일치")
        return MeasurementDetection(
            detection_id=detection_id,
            box=region,
            image_width=image_width,
            image_height=image_height,
            value_text=chosen.value_text,
            unit=chosen.unit,
            point_name=chosen.point_name,
            raw_text=chosen.text,
            label=chosen.label,
            confidence=chosen.confidence,
            source_mode=f"color_anchor:{chosen.mode}",
            orientation=orientation,
            review_required=review,
            note="; ".join(notes),
            alternatives=attempts,
        )
    best = max(attempts, key=lambda attempt: attempt.confidence, default=None)
    return MeasurementDetection(
        detection_id=detection_id,
        box=region,
        image_width=image_width,
        image_height=image_height,
        raw_text=best.text if best else "",
        confidence=best.confidence if best else 0.0,
        source_mode=f"color_anchor:{best.mode if best else 'none'}",
        orientation=orientation,
        review_required=True,
        note="측정선 위치는 찾았지만 수치+단위를 확정하지 못함",
        alternatives=attempts,
    )


def _build_region_detections(
    detection_id: str,
    region: Box,
    orientation: str,
    image_width: int,
    image_height: int,
    attempts: list[OCRAttempt],
) -> list[MeasurementDetection]:
    item_indices = sorted({attempt.item_index for attempt in attempts if attempt.valid})
    if not item_indices:
        item_indices = [0]
    detections: list[MeasurementDetection] = []
    for output_index, item_index in enumerate(item_indices, 1):
        grouped = [
            attempt
            for attempt in attempts
            if attempt.item_index == item_index
            and (attempt.valid or item_index == item_indices[0])
        ]
        suffix = "" if len(item_indices) == 1 else f"_{output_index}"
        detections.append(
            _build_detection(
                detection_id + suffix,
                region,
                orientation,
                image_width,
                image_height,
                grouped,
            )
        )
    return detections


def _centers_close(first: Box, second: Box, width: int, height: int) -> bool:
    dx = (first.cx - second.cx) / max(1, width)
    dy = (first.cy - second.cy) / max(1, height)
    return math.hypot(dx, dy) <= 0.09


def _label_key(label: str | None) -> str | None:
    """A parsed label in comparable form (None: the reading was not parsed from text, so it has no known label)."""
    if label is None:
        return None
    return " ".join(unicodedata.normalize("NFKC", label).casefold().strip(" =:\t").split())


def _compact(text: str) -> str:
    return "".join(unicodedata.normalize("NFKC", text or "").casefold().split())


def _token_at(whole: str, item_index: int, whole_box: Box, part_box: Box, value: str, unit: str) -> bool | None:
    """A reading of the bare number alone (OCR boxed only ‘30.00 nm’) inside a box read as a whole line: is it
    this line's item ``item_index``?  Told by the token positions the parser gives: the only item with that value
    and unit, or the one whose place in the line lies under the bare box (and clearly nearer than any other)."""
    items = parse_measurement_items(whole)
    same = [p for p in items if (p.value_text, p.unit) == (value, unit)]
    mine = next((p for p in items if p.item_index == item_index), None)
    if mine is None or (mine.value_text, mine.unit) != (value, unit):
        return False
    if len(same) == 1:
        return True
    length = max(1, len(unicodedata.normalize("NFKC", whole)))
    where = (part_box.cx - whole_box.x) / max(1, whole_box.w)
    near = sorted((abs((p.start + p.end) / 2 / length - where), p.item_index) for p in same)
    if near[1][0] - near[0][0] < 0.1:
        return None                                  # not clear which of them
    return near[0][1] == item_index


def _token_span(text: str, item_index: int, box: Box) -> tuple[float, float, float] | None:
    """x from-to of one parsed number (with its unit) in the picture, from its token position in the text read in
    ``box`` (characters spread over the box), and the width of one character."""
    if not text or box.w <= 0:
        return None
    item = next((p for p in parse_measurement_items(text) if p.item_index == item_index), None)
    length = len(unicodedata.normalize("NFKC", text))
    if item is None or item.start < 0 or not length:
        return None
    char = box.w / length
    return box.x + char * item.start, box.x + char * item.end, char


def same_item(detection: "MeasurementDetection", attempt: OCRAttempt, box: Box | None = None) -> bool | None:
    """Is this new reading the same measured item as an existing detection at the same place?

    Decided by what the parser already told apart — the item's own name, its own label, and its token
    (the exact OCR text and the position of the number in it) — never by the number and unit alone: one OCR
    line can hold two items with the same value (‘H1 = 30.00 nm  H2 = 30.00 nm’, ‘HFW = 2.07 µm  CD = 2.07 µm’).
    True: the same item read again (an overlapping tile, the whole frame); False: a different item;
    None: cannot tell — the caller keeps it, for review, instead of folding it away."""
    readings = [(a.text, a.item_index) for a in detection.alternatives] or [(detection.raw_text, 0)]
    if attempt.text and (attempt.text, attempt.item_index) in readings:
        return True                                  # the very same token, read again
    texts = [t for t, _ in readings] + [detection.raw_text]

    def cropped(a: str, b: str) -> bool:
        # a tile edge cut the front of the label (‘Aperture Size’ → ‘ze’) and the rest of the text is the same
        # text: one item read again, its number at the same place after the same words
        if not (a and b) or a == b or not (a.endswith(b) or b.endswith(a)):
            return False
        mine_text = [_compact(t) for t in texts if t]
        their_text = _compact(attempt.text)
        return bool(their_text) and any(their_text in t or t in their_text for t in mine_text if t)

    if box is not None:
        # where the number itself sits in the picture, from its token position in the read text: the end of a
        # number (its unit) stays put when a tile edge cuts its front (‘Spot-1 = 456.7 nm’ → ‘i 6.7 nm’), and
        # another item of the same line lies elsewhere (‘H1 = 123.4 nm  H2 = 23.4 nm’) — never just the digits
        whole_index = next((a.item_index for a in detection.alternatives if a.text == detection.raw_text), 0)
        mine_span = _token_span(detection.raw_text, whole_index, detection.box)
        their_span = _token_span(attempt.text, attempt.item_index, box)
        if mine_span and their_span:
            tolerance = 1.5 * max(mine_span[2], their_span[2])
            if abs(mine_span[1] - their_span[1]) <= tolerance and min(mine_span[1], their_span[1]) > max(
                    mine_span[0], their_span[0]):
                return True                          # the same number at the same place
            if their_span[1] <= mine_span[0] + tolerance or their_span[0] >= mine_span[1] - tolerance:
                return False                         # a number beside it: another item
    a, b = point_name_key(detection.point_name or ""), point_name_key(attempt.point_name or "")
    if a and b and (a == b or cropped(a.casefold(), b.casefold())):
        return True
    mine = [k for k in [_label_key(detection.label)] + [_label_key(a.label) for a in detection.alternatives]
            if k]
    theirs = _label_key(attempt.label)
    if mine and theirs:
        return theirs in mine or any(cropped(k, theirs) for k in mine)

    def bare(text: str, label: str | None, point: str) -> bool:
        return label == "" and not point_name_key(point or "") and len(parse_measurement_items(text)) == 1

    if box is not None:
        # the number read alone, inside the place where the whole line (with its label) was read
        if bare(attempt.text, attempt.label, attempt.point_name) and mine:
            whole = next((a for a in detection.alternatives if _label_key(a.label)), None)
            if whole is not None:
                return _token_at(whole.text, whole.item_index, detection.box, box,
                                 attempt.value_text, attempt.unit)
        if theirs and not mine and detection.alternatives and all(
                bare(a.text, a.label, a.point_name) for a in detection.alternatives):
            return _token_at(attempt.text, attempt.item_index, box, detection.box,
                             attempt.value_text, attempt.unit)
    if not mine and theirs == "" and _label_key(detection.label) == "" and detection.alternatives and \
            all(a.item_index == attempt.item_index for a in detection.alternatives) and \
            all(len(parse_measurement_items(t)) == 1 for t in (attempt.text, detection.raw_text)):
        return True                                  # one unlabelled number in each text, at the same place
    return None


TILE_EDGE = 4              # px: a text box this near its tile's inner edge was cut there (the detector pads its boxes)


def drop_cut_readings(items: list[tuple[Box, OCRAttempt]]) -> list[tuple[Box, OCRAttempt]]:
    """The readings without the pieces of numbers a search tile cut: ‘8.65 nm’ of ‘228.65 nm’ is no second opinion
    on the value (work room #354: values read at 1.00 were sent for a check because of such pieces).

    A piece is left out only when the whole number was read uncut, the same text at least twice, over the same line
    and past the tile's edge, and everything in the piece but its first (half cut) character is the end of that text.
    A piece that shows another digit, or has no such whole reading, stays and is compared as before."""
    whole = [(box, _compact(a.text), a) for box, a in items if not a.cut_left and a.item_index == 0]

    def piece(box: Box, attempt: OCRAttempt) -> bool:
        text = _compact(attempt.text)
        if not attempt.cut_left or attempt.item_index or not re.match(r"[\d.,]", text):
            return False
        same_line = [(b, t, a) for b, t, a in whole
                     if len(t) > len(text) and t.endswith(text[1:]) and abs(b.cy - box.cy) <= 0.5 * min(b.h, box.h)
                     and b.x < box.x - 0.25 * box.h and abs(b.x2 - box.x2) <= 0.75 * box.h]
        for _b, t, a in same_line:
            if sum(other == t for _b2, other, _a in same_line) < 2:
                continue
            full, part = parse_measurement_items(a.text), parse_measurement_items(attempt.text)
            if len(full) >= len(part) and (full[-len(part)].value_text, full[-len(part)].unit) != (
                    attempt.value_text, attempt.unit):
                return True          # that very number, without its front (not a whole number beside another one)
        return False

    return [(box, a) for box, a in items if not piece(box, a)]


def _merge_full_image_attempts(
    result: ImageScanResult,
    full_items: list[tuple[Box, OCRAttempt]],
) -> None:
    for box, attempt in full_items:
        existing = next(
            (
                detection
                for detection in result.detections
                if _same_text_box(detection.box, box)
                and (
                    detection.numeric_value is None
                    or (
                        detection.point_name
                        and attempt.point_name
                        and point_name_key(detection.point_name)
                        == point_name_key(attempt.point_name)
                    )
                    or (
                        (not (detection.point_name and attempt.point_name) or
                         (detection.value_text, detection.unit) == (attempt.value_text, attempt.unit))
                        and (not detection.alternatives or
                             detection.alternatives[0].item_index == attempt.item_index)
                        # a differing reading of this place stays a mismatch to check (below); the same value
                        # and unit with nothing saying it is the same item is left to the unsure path
                        and same_item(detection, attempt, box) is True
                    )
                    # the same item read again (another tile, the whole frame): its own name, label or token
                    # says so — the same number and unit alone never do (two items can share a value)
                    or (attempt.value_text and (detection.value_text, detection.unit)
                        == (attempt.value_text, attempt.unit) and same_item(detection, attempt, box) is True)
                )
            ),
            None,
        )
        if existing is not None:
            existing.alternatives.append(attempt)
            if existing.numeric_value is None:
                existing.value_text = attempt.value_text
                existing.unit = attempt.unit
                existing.point_name = attempt.point_name
                existing.raw_text = attempt.text
                existing.label = attempt.label
                existing.confidence = attempt.confidence
                existing.source_mode = "full_image"
                existing.review_required = attempt.confidence < 0.75
                existing.note = "전체 이미지 OCR로 보완" + (
                    "; 낮은 OCR 신뢰도" if attempt.confidence < 0.75 else ""
                )
            if not existing.point_name and attempt.point_name:
                existing.point_name = attempt.point_name
            if leading_digits_differ(existing.value_text, existing.unit, attempt.value_text, attempt.unit):
                # ‘23.4’ and ‘123.4’ at one place: never settled quietly on the shorter reading
                if len(attempt.value_text) > len(existing.value_text):
                    existing.value_text, existing.raw_text = attempt.value_text, attempt.text
                    existing.label = attempt.label
                existing.review_required = True
                _append_note(existing, "앞자리 불일치 — 확인 필요")
                continue
            if (existing.value_text, existing.unit) != (
                attempt.value_text,
                attempt.unit,
            ):
                existing.review_required = True
                existing.note = (
                    existing.note + "; " if existing.note else ""
                ) + f"전체 OCR와 불일치({attempt.value_text} {attempt.unit})"
            continue

        # the same number and unit at this place, but nothing says whether it is the same item: kept, not
        # folded away — left out of the values until someone checks it (never counted twice, never lost)
        unsure = attempt.value_text and any(
            _same_text_box(d.box, box) and d.numeric_value is not None
            and same_item(d, attempt, box) is None for d in result.detections)
        item = MeasurementDetection(
            detection_id=f"F{len(result.detections) + 1}",
            box=box.clipped(result.image_width, result.image_height),
            image_width=result.image_width,
            image_height=result.image_height,
            value_text=attempt.value_text,
            unit=attempt.unit,
            point_name=attempt.point_name,
            raw_text=attempt.text,
            label=attempt.label,
            confidence=attempt.confidence,
            source_mode=f"full_image:{attempt.mode}",
            orientation="horizontal",
            included=True,
            review_required=attempt.confidence < 0.75 or attempt.mode.startswith("nolines"),
            note="전체 이미지/확대 영역 OCR로 검출" + (
                "; 선을 지운 보조 화면에서만 검출 — 확인 필요" if attempt.mode.startswith("nolines") else ""),
            alternatives=[attempt],
        )
        if unsure:
            item.included = False
            item.review_required = True
            _append_note(item, "같은 자리의 다시 읽은 값 — 같은 항목인지 확인 필요")
        result.detections.append(item)


def leading_digits_differ(first: str, first_unit: str, second: str, second_unit: str) -> bool:
    """True for two readings of one place that differ only by digits at the front (‘23.4’ / ‘123.4’)."""
    if not first or not second or first == second or normalize_unit(first_unit) != normalize_unit(second_unit):
        return False
    short, long = sorted((first, second), key=len)
    return long.endswith(short) and long[: len(long) - len(short)].isdigit()


INSTRUMENT_LABEL = re.compile(
    r"(?:aperture(?:\s*size)?|mag(?:nification)?|WD|EHT|detector|HFW|HV|tilt|spot\s*size|spot|"
    r"signal(?:\s*[AB])?|dwell(?:\s*time)?|pixel\s*size|probe(?:\s*current)?|beam\s*current|scan\s*speed|"
    r"vac(?:uum)?(?:\s*mode)?|stage\s*at\s*[TR]?|FIB\s*(?:mag|current)|I\s*probe)", re.IGNORECASE)
def instrument_name(label: str) -> bool:
    """True when a label is, as a whole, the name of an instrument setting (not ‘Spot-1’, not ‘Size’)."""
    return bool(label) and bool(INSTRUMENT_LABEL.fullmatch(label.strip(" =:\t")))


def is_instrument_label(raw_text: str, point_name: str = "") -> bool:
    """True for an instrument setting written on the picture (Aperture Size, Mag, WD, EHT, Detector, HFW …):
    judged by the label the parser connected to the first number of the text, or the name given to it."""
    if instrument_name(point_name):
        return True
    items = parse_measurement_items(raw_text or "")
    if items:
        return instrument_name(items[0].label)
    if not re.search(r"\d", raw_text or ""):        # a setting without a number (Detector = InLens)
        return instrument_name(re.split(r"[=:]", raw_text or "")[0])
    found = re.match(r"\s*([^\d=:]+?)\s*[=:]?\s*\d", raw_text or "")
    return instrument_name(found.group(1)) if found else False


def instrument_vote(item) -> str:
    """'yes' / 'maybe' / 'no' for one detected number: is it an instrument setting?

    Only the label the parser connected to this very number counts (carried with the reading as ``label``) —
    never the OCR line it came in (a line can hold an instrument setting and a real measurement side by side)
    and never the number searched for again in the text.  The number's own name or its shown reading's label
    decides when there is one; otherwise its other readings of the same item vote: most of them naming an
    instrument setting → 'yes', some → 'maybe' (kept, for review)."""
    if instrument_name(item.point_name):
        return "yes"
    if item.label:
        return "yes" if instrument_name(item.label) else "no"
    labels = [a.label for a in item.alternatives
              if a.label and a.value_text == item.value_text and a.unit == item.unit]
    hits = sum(instrument_name(x) for x in labels)
    if not hits:
        return "no"
    return "yes" if hits * 2 > len(labels) else "maybe"


def exclude_instrument_labels(result: ImageScanResult) -> None:
    """Instrument settings are left out of the measured values (kept for review, with the reason); a number that
    may be one is only marked for review."""
    for item in result.detections:
        vote = instrument_vote(item)
        if vote == "yes":
            item.included = False
            item.review_required = True
            _append_note(item, "장비 정보 — 측정값 아님 (기본 제외)")
        elif vote == "maybe":
            item.review_required = True
            _append_note(item, "장비 정보일 수 있음 — 확인 필요")


def exclude_bottom_info_bar(result: ImageScanResult, rgb: np.ndarray) -> None:
    """Readings inside a dark information bar at the bottom are left out (kept for review).

    Only when such a bar is really there (``info_bar_top``).  A named point (a template's or a labelled value)
    or a box only partly inside the bar is not left out: it is only marked for review."""
    top = info_bar_top(rgb)
    if top is None:
        return
    for item in result.detections:
        if item.box.y2 <= top:
            continue
        item.review_required = True
        if item.box.y >= top - 2 and not item.point_name:
            item.included = False
            _append_note(item, "하단 정보 바 — 기본 제외")
        else:
            _append_note(item, "하단 정보 바와 겹침 — 확인 필요")


def exclude_line_readings(result: ImageScanResult, rgb: np.ndarray, line_mask: np.ndarray,
                          bent_mask: np.ndarray) -> None:
    """A reading that is a measurement line, not a label, is left out (kept for review).

    Judged by the glyph pixels in its box: when 80 % or more of the colored ink there belongs to long thin line
    components, or the box is a bare upright stroke (taller than 8× its width and under 6 px wide).  A reading
    whose ink is half an angle's arms or more is kept but marked for review.  Text written sideways is made of
    short glyphs, so it is never taken for a line."""
    base, _, _, _ = _color_layers(rgb)
    for item in result.detections:
        box = item.box
        if box.w <= 0 or box.h <= 0:
            continue
        ink = int(np.count_nonzero(base[box.y:box.y2, box.x:box.x2]))
        on_line = int(np.count_nonzero(cv2.bitwise_and(base, line_mask)[box.y:box.y2, box.x:box.x2]))
        on_angle = int(np.count_nonzero(cv2.bitwise_and(base, bent_mask)[box.y:box.y2, box.x:box.x2]))
        stroke = box.h > box.w * 8 and box.w < 6
        if stroke or (ink >= 20 and on_line >= 0.8 * ink):
            item.included = False
            item.review_required = True
            _append_note(item, "측정선 — 값 아님 (기본 제외)")
        elif ink >= 20 and on_angle >= 0.5 * ink:
            item.review_required = True
            _append_note(item, "각도선과 겹침 — 확인 필요")


def scan_image(
    identity: ImageIdentity,
    engine: RapidOCREngine,
    *,
    deep_verify: bool = False,
    cancelled: Callable[[], bool] | None = None,
) -> ImageScanResult:
    started = time.perf_counter()
    try:
        data = Path(identity.path).read_bytes()   # read once: the values and the recorded version are one
        with Image.open(io.BytesIO(data)) as source:
            image = ImageOps.exif_transpose(source).convert("RGB")
            rgb = np.asarray(image)
        height, width = rgb.shape[:2]
        result = ImageScanResult(
            path=identity.path,
            sample_id=identity.sample_id,
            image_index=identity.image_index,
            image_width=width,
            image_height=height,
            identity_inferred=identity.inferred,
            source_sha256=hashlib.sha256(data).hexdigest(),
            frame=1,
        )
        regions, threshold = detect_colored_measurement_regions(rgb)
        result.color_threshold = threshold
        line_mask, bent_mask = line_layers(rgb)
        clean = None
        for index, (region, orientation) in enumerate(regions, 1):
            if cancelled and cancelled():
                raise BatchCancelled("사용자가 검사를 취소했습니다.")
            if orientation.startswith("internal_"):
                # a line with no label beside it: the line itself is never the place to read. Read the same
                # place once with the lines painted over; nothing read there means nothing to show.
                if clean is None:
                    clean = erase_lines(rgb, line_mask)
                attempts = engine.recognize_region(clean, region, orientation)
                if not any(a.valid for a in attempts):
                    continue
            else:
                attempts = engine.recognize_region(rgb, region, orientation)
            items = _build_region_detections(
                f"C{index}",
                region,
                orientation,
                width,
                height,
                attempts,
            )
            result.detections.extend(items)

        for region, orientation in detect_unanchored_color_text(rgb) + detect_sparse_monochrome_text(rgb):
            if cancelled and cancelled():
                raise BatchCancelled("사용자가 검사를 취소했습니다.")
            # Preserve the known anchor reading; this pass only rescues uncovered glyphs.
            if any(_same_text_box(region, d.box) for d in result.detections):
                continue
            attempts = engine.recognize_region(rgb, region, orientation)
            _merge_full_image_attempts(result, [(region, a) for a in attempts if a.valid])

        full_items = engine.detect_full_image(rgb, deep_verify=deep_verify, cancelled=cancelled, line_mask=line_mask)
        result.used_full_fallback = True
        _merge_full_image_attempts(result, drop_cut_readings(full_items))
        for item in result.detections:
            attempt = OCRAttempt(item.raw_text, item.confidence, item.source_mode,
                                 item.value_text, item.unit, item.point_name)
            metadata = item.box.cy >= height * 0.85 and (
                any("metadata" in a.mode for a in item.alternatives)
                or bool(re.search(r"\b(?:HFW|HV|WD|MAG|TILT|EHT)\b", item.raw_text, re.IGNORECASE)))
            if metadata or is_scale_bar_candidate(rgb, item.box, attempt):
                item.included = False
                item.review_required = True
                _append_note(item, "하단 장비정보 확인 — 기본 제외" if metadata else "하단 스케일바 선 확인 — 기본 제외")
        exclude_bottom_info_bar(result, rgb)
        exclude_line_readings(result, rgb, line_mask, bent_mask)
        exclude_instrument_labels(result)
        decimal_checks(result, rgb, engine)

        mark_duplicate_point_names(result)
        order_result_by_groups(result, derive_group_order(result.detections))
        result.selected = any(item.included for item in result.detections)
        result.elapsed_seconds = time.perf_counter() - started
        return result
    except BatchCancelled:
        raise
    except Exception as exc:
        return ImageScanResult(
            path=identity.path,
            sample_id=identity.sample_id,
            image_index=identity.image_index,
            image_width=0,
            image_height=0,
            selected=False,
            elapsed_seconds=time.perf_counter() - started,
            identity_inferred=identity.inferred,
            error=str(exc),
        )


DECIMAL_TRACE = "소수점 자리로 보이는 띄어쓰기"


def _digits(text: str) -> str:
    """The digits of a number without leading zeros: 0.835, 835 and 0835 are the same digits read apart."""
    return re.sub(r"\D", "", text or "").lstrip("0") or "0"


def decimal_checks(result: ImageScanResult, rgb: np.ndarray | None = None, engine=None) -> None:
    """A number that may have lost its decimal point is shown for a check — never corrected by a guess:
      - read with a space where the point was (‘2 494’): kept as read, its trace in the note;
      - readings of it that differ only by the separator (2.494 / 2494);
      - a whole number that, re-read with its letters enlarged and with faint marks made solid, shows a point or
        a gap where one was;
      - 자릿수 일관성: a whole number of 3+ digits beside a number of the same unit whose point was seen (in its
        value or by any of the evidence above) with an integer part 2+ digits shorter (2494 µm next to 0.835 µm)."""
    readings = [d for d in result.detections if d.numeric_value is not None and d.unit]
    point_seen: dict[int, int] = {}          # id(detection) -> length of the integer part where a point was seen

    def seen(d, text):
        point_seen[id(d)] = len(text.replace(",", ".").split(".")[0].split(" ")[0])

    for d in readings:
        if decimal_places(d.value_text):
            seen(d, d.value_text)
        trace = next((a.trace for a in d.alternatives if a.trace), "")
        if trace:
            d.review_required = True
            seen(d, trace)
            _append_note(d, f"{DECIMAL_TRACE} ‘{trace}’ — 소수점 확인 필요 (자동 수정 안 함)")
        others = {a.value_text for a in d.alternatives if a.valid and normalize_unit(a.unit) == normalize_unit(d.unit)
                  and _digits(a.value_text) == _digits(d.value_text) and a.value_text != d.value_text}
        if others:
            d.review_required = True
            seen(d, next((o for o in sorted(others) if decimal_places(o)), d.value_text))
            _append_note(d, f"소수점 판독이 서로 다름 ({' / '.join(sorted(others | {d.value_text}))}) — 확인 필요")
        if (engine is not None and rgb is not None and "." not in d.value_text and "," not in d.value_text
                and len(_digits(d.value_text)) >= 2 and not trace and not others):
            for text in engine.reread_zoomed(rgb, d.box):
                found = [p for p in parse_measurement_items(text)
                         if normalize_unit(p.unit) == normalize_unit(d.unit)
                         and ("." in p.value_text or p.trace) and _digits(p.value_text) == _digits(d.value_text)]
                if found:
                    d.review_required = True
                    shown = found[0].trace and f"‘{found[0].trace}’" or found[0].value_text
                    seen(d, found[0].trace or found[0].value_text)
                    _append_note(d, f"확대 판독에 소수점 자리가 보임 ({shown}) — 값 확인 필요 (자동 수정 안 함)")
                    break
    by_unit: dict[str, list[MeasurementDetection]] = {}
    for d in readings:
        if d.included:
            by_unit.setdefault(normalize_unit(d.unit), []).append(d)
    for unit, members in by_unit.items():
        with_point = [point_seen[id(d)] for d in members if id(d) in point_seen]
        if not with_point:
            continue
        for d in members:
            whole = _digits(d.value_text)
            if (id(d) not in point_seen and not decimal_places(d.value_text) and len(whole) >= 3
                    and len(whole) >= min(with_point) + 2):
                d.review_required = True
                _append_note(d, "같은 단위의 다른 값에는 소수점이 있음 · 소수점이 빠졌을 수 있음 — 확인 필요")


def scan_images(
    paths: Iterable[str | os.PathLike[str]],
    *,
    deep_verify: bool = False,
    progress: Callable[[int, int, Path], None] | None = None,
    cancelled: Callable[[], bool] | None = None,
) -> list[ImageScanResult]:
    identities = infer_identities(paths)
    if not identities:
        raise ValueError("검사할 지원 이미지가 없습니다.")
    engine = RapidOCREngine()
    results: list[ImageScanResult] = []
    total = len(identities)
    for index, identity in enumerate(identities, 1):
        if cancelled and cancelled():
            raise BatchCancelled("사용자가 검사를 취소했습니다.")
        if progress:
            progress(index, total, identity.path)
        results.append(scan_image(identity, engine, deep_verify=deep_verify, cancelled=cancelled))
    return results


def create_template_from_result(
    result: ImageScanResult, group_order: Sequence[str] | None = None
) -> MeasurementTemplate:
    resolved_group_order = complete_group_order(
        group_order or derive_group_order(result.detections), result.detections
    )
    rank = {key: index for index, key in enumerate(resolved_group_order)}
    detections = sorted(
        result.included_detections,
        key=lambda item: (
            rank.get(item.group_key, len(rank)),
            item.order,
            item.box.y,
            item.box.x,
        ),
    )
    if not detections:
        raise ValueError("기준 순서로 저장할 측정위치가 없습니다.")
    counters: dict[str, int] = {}
    points: list[TemplatePoint] = []
    for index, detection in enumerate(detections, 1):
        counters[detection.group_key] = counters.get(detection.group_key, 0) + 1
        fallback_label = (
            f"{measurement_group_label(detection.group_key)} "
            f"{counters[detection.group_key]}"
        )
        points.append(
            TemplatePoint(
                slot_id=f"T{index}",
                order=index,
                x_norm=detection.center_normalized[0],
                y_norm=detection.center_normalized[1],
                expected_unit=detection.unit,
                label=detection.point_name or fallback_label,
                point_name=detection.point_name,
                group_key=detection.group_key,
            )
        )
    return MeasurementTemplate(
        reference_name=result.path.name,
        reference_width=result.image_width,
        reference_height=result.image_height,
        points=points,
        group_order=resolved_group_order,
    )


def order_result_by_template(
    result: ImageScanResult, template: MeasurementTemplate
) -> None:
    """Put matched detections in the user's sample order and append new positions."""

    included = [item for item in result.detections if item.included]
    excluded = [item for item in result.detections if not item.included]
    assignments, unmatched = _match_to_template(included, template.points)
    ordered: list[MeasurementDetection] = []
    resolved_group_order = complete_group_order(template.group_order, included)
    point_groups = {
        point.slot_id: point.group_key or measurement_group(point.expected_unit)
        for point in template.points
    }
    for group_key in resolved_group_order:
        for point in sorted(template.points, key=lambda item: item.order):
            if point_groups[point.slot_id] != group_key:
                continue
            matched = assignments.get(point.slot_id)
            if matched is not None:
                ordered.append(matched)
        ordered.extend(
            sorted(
                (item for item in unmatched if item.group_key == group_key),
                key=lambda item: (item.box.y, item.box.x),
            )
        )
    ordered.extend(sorted(excluded, key=lambda item: (item.box.y, item.box.x)))
    result.detections[:] = ordered
    for index, detection in enumerate(result.detections, 1):
        detection.order = index


def _check_output(target, sources=()):
    """The suite's one save check (never onto an original), also when this tool runs on its own."""
    try:
        from suite.safe_output import check_output
    except ImportError:
        sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
        from suite.safe_output import check_output
    return check_output(target, sources)


def save_template(template: MeasurementTemplate, path: str | os.PathLike[str]) -> Path:
    destination = _check_output(Path(path).expanduser())
    destination = destination.resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)
    # a temporary file of this save only (created exclusively), never a fixed name another file may already use
    handle, name = tempfile.mkstemp(prefix="." + destination.stem + "_", suffix=".tmp", dir=destination.parent)
    temporary = Path(name)
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(json.dumps(template.to_dict(), ensure_ascii=False, indent=2))
        os.replace(temporary, destination)
    finally:
        if temporary.exists():
            temporary.unlink()
    return destination


def load_template(path: str | os.PathLike[str]) -> MeasurementTemplate:
    source = Path(path).expanduser().resolve()
    data = json.loads(source.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("템플릿 최상위 형식이 올바르지 않습니다.")
    return MeasurementTemplate.from_dict(data)


def _match_to_template(
    detections: list[MeasurementDetection],
    points: list[TemplatePoint],
    *,
    maximum_distance: float = 0.25,
) -> tuple[dict[str, MeasurementDetection], list[MeasurementDetection]]:
    """Screen order by the template, by the same rule as the Excel columns: exact names reserved first, the rest
    by one checked shift (place_unnamed).  A placement with a problem places nothing (those points stay unordered
    at the end of their group, for the user to check)."""
    assignments: dict[str, MeasurementDetection] = {}
    used: set[str] = set()
    taken: set[int] = set()
    unique, clashing = unique_names(detections)
    allowed = {id(d) for d in unique}
    for point in points:
        key = point_name_key(point.point_name)
        if not key:
            continue
        group = point.group_key or measurement_group(point.expected_unit)
        candidates = [(math.dist((point.x_norm, point.y_norm), d.center_normalized), n)
                      for n, d in enumerate(detections)
                      if n not in taken and id(d) in allowed and point_name_key(d.point_name) == key
                      and group in ("unknown", d.group_key)]
        if candidates:
            _, n = min(candidates)
            detections[n].column_key = point.slot_id
            assignments[point.slot_id] = detections[n]
            used.add(point.slot_id)
            taken.add(n)
    pool = [ExportColumn(key=p.slot_id, display_order=p.order, x_norm=p.x_norm, y_norm=p.y_norm, label=p.label,
                         expected_unit=p.expected_unit, point_name="",
                         group_key=p.group_key or measurement_group(p.expected_unit), points=[])
            for p in points if not point_name_key(p.point_name) and p.slot_id not in used]
    rest = [d for n, d in enumerate(detections) if n not in taken and not point_name_key(d.point_name)]
    plans, weak = place_by_group(rest, pool)       # the Excel rule: each kind on its own, weak ones unplaced
    if True:
        for d in rest:
            column = None if d.detection_id in weak else plans[d.group_key].mapping.get(d.detection_id)
            if column is not None:
                d.column_key = column.key
                assignments[column.key] = d
                taken.add(next(n for n, x in enumerate(detections) if x is d))
    unmatched = [d for n, d in enumerate(detections) if n not in taken]
    return assignments, unmatched


def changed_originals(results: Sequence[ImageScanResult]) -> set[int]:
    """Positions of results whose original is not the version that was read (or cannot be read any more)."""
    out = set()
    for i, result in enumerate(results):
        if not result.source_sha256:
            continue
        try:
            now = file_sha256(result.path)
        except OSError:
            now = None
        if now != result.source_sha256:
            out.add(i)
    return out


NAME_CLASH = "같은 이름·측정 종류가 이 이미지에 둘 이상 · 어느 것도 승인하지 않음 (값·위치는 검토 목록에)"


def unique_names(detections: Sequence[MeasurementDetection]) -> tuple[list[MeasurementDetection], list[MeasurementDetection]]:
    """(named points whose name is unique in this image, the clashing ones) — decided before any column is chosen.

    Two or more points of one image with the same normalized name and kind of measurement: none of them gets a
    column (neither the first, nor the nearest, nor one moved by a position correction); each keeps its value and
    place and goes to the review list with the reason.  The same rule for the Excel columns, the template order on
    screen and the comparison tool."""
    groups: dict[tuple[str, str], list[MeasurementDetection]] = {}
    for d in detections:
        key = point_name_key(d.point_name)
        if key:
            groups.setdefault((key, d.group_key), []).append(d)
    unique, clashing = [], []
    for members in groups.values():
        if len(members) == 1:
            unique.extend(members)
            continue
        for d in members:
            d.column_key = ""
            d.review_required = True
            if NAME_CLASH not in d.note:
                d.note = (d.note + "; " if d.note else "") + NAME_CLASH
            clashing.append(d)
    return unique, clashing


PLACE_TOLERANCE = 0.04     # normalized distance a point may differ from its column after the common shift
SURE_MOVE_POINTS = 3       # two points share one spacing only: any two neighbours of a longer row can fit (Dot #368)


@dataclass
class Placement:
    mapping: dict[str, ExportColumn] = field(default_factory=dict)
    shift: tuple[float, float] = (0.0, 0.0)
    residual: float = 0.0
    moved: bool = False
    problem: str = ""
    displaced: set = field(default_factory=set)   # left out by the shift, yet sitting on a column where it stands
    contested: bool = False    # moved, yet a point stands on another column where it is: maybe one place further


UNASSIGNED = "열 미배정 값"
NEW_COLUMN = "새 열로 보내기"
USER_COLUMN_CHANGED = "사용자가 정한 열을 이번 저장에서 같은 뜻으로 찾지 못함"   # the user's choice on the review screen: this reading opens a column of its own


def same_group(column: "ExportColumn", detection: MeasurementDetection) -> bool:
    """A column takes only its own kind of measurement (height with height, angle with angle) — exactly."""
    return (column.group_key or measurement_group(column.expected_unit)) == detection.group_key


def place_by_group(detections: Sequence[MeasurementDetection], columns: Sequence[ExportColumn]):
    """Columns for one image's unnamed points, each kind of measurement on its own (a shift that fits the heights
    says nothing about the angles).  Returns (placement per group, weak reason per detection id).

    A placement is weak — its points get no column at all, never a guess — when place_unnamed found a problem,
    or when some points of the group find no column while columns of that group are still free for this image
    (the points then would slide into new columns beside the empty right ones).  Points displaced by a shift are
    left without a column too."""
    plans, weak = {}, {}
    groups: dict[str, list[MeasurementDetection]] = {}
    for d in detections:
        groups.setdefault(d.group_key, []).append(d)
    for group, members in groups.items():
        pool = [c for c in columns if (c.group_key or measurement_group(c.expected_unit)) == group]
        plan = place_unnamed(members, pool)
        plans[group] = plan
        unplaced = [d for d in members if d.detection_id not in plan.mapping]
        used = {c.key for c in plan.mapping.values()}
        free = [c for c in pool if c.key not in used]
        reason = plan.problem or (
            "같은 종류의 빈 열이 남았는데 맞는 자리가 없음 · 어느 열인지 확인 필요" if unplaced and free else "")
        for d in members:
            if reason:
                weak[d.detection_id] = reason
            elif d.detection_id in plan.displaced:
                weak[d.detection_id] = "이동 보정 뒤 제자리 칸과 겹침 · 어느 열인지 확인 필요"
    return plans, weak


def place_unnamed(detections: Sequence[MeasurementDetection], columns: Sequence[ExportColumn]) -> Placement:
    """Columns for one image's unnamed points.

    The same number of points is no evidence by itself.  Every common shift of the whole image is tried; the
    one placing most points (then the smallest residual) is taken only when
      - each placed point is within PLACE_TOLERANCE of its column after that shift (residual),
      - the placed points keep the columns' left-right and top-bottom order,
      - no other shift places as many points as well with a different matching (uniqueness), and
      - a shift beyond the tolerance rests on at least two placed points.
    Otherwise the points are placed as the best try but marked for a check (problem), so the columns' averages
    are held."""
    out = Placement()
    if not detections or not columns:
        return out

    def centre(column):
        return column.x_norm, column.y_norm

    def try_shift(dx, dy):
        pairs = []
        for d in detections:
            cx, cy = d.center_normalized
            for column in columns:
                if not same_group(column, d):
                    continue
                ax, ay = centre(column)
                dist = math.hypot(cx - dx - ax, cy - dy - ay)
                if dist <= PLACE_TOLERANCE:
                    pairs.append((dist, d.detection_id, column.key, column))
        used_d, used_c, mapping, total = set(), set(), {}, 0.0
        for dist, did, key, column in sorted(pairs, key=lambda x: x[:3]):
            if did in used_d or key in used_c:
                continue
            used_d.add(did); used_c.add(key); mapping[did] = column; total += dist
        return mapping, total

    shifts = {(0.0, 0.0)}
    for d in detections:
        cx, cy = d.center_normalized
        for column in columns:
            if same_group(column, d):
                ax, ay = centre(column)
                shifts.add((round(cx - ax, 6), round(cy - ay, 6)))
    tried = []
    for shift in shifts:
        mapping, total = try_shift(*shift)
        tried.append((len(mapping), -total, shift, mapping))
    tried.sort(key=lambda t: (t[0], t[1], -math.hypot(*t[2])), reverse=True)
    n, neg_total, shift, mapping = tried[0]
    if not n:
        return out
    out.mapping, out.shift, out.residual = mapping, shift, -neg_total / n
    out.moved = math.hypot(*shift) > PLACE_TOLERANCE
    signature = {k: c.key for k, c in mapping.items()}
    rivals = [t for t in tried[1:] if t[0] == n and -t[1] <= -neg_total + PLACE_TOLERANCE
              and {k: c.key for k, c in t[3].items()} != signature]
    by_id = {d.detection_id: d for d in detections}
    placed = [(by_id[k].center_normalized, centre(c)) for k, c in mapping.items()]
    order_broken = any(
        (p1[0] - p2[0]) * (c1[0] - c2[0]) < 0 and abs(p1[0] - p2[0]) > PLACE_TOLERANCE
        or (p1[1] - p2[1]) * (c1[1] - c2[1]) < 0 and abs(p1[1] - p2[1]) > PLACE_TOLERANCE
        for i, (p1, c1) in enumerate(placed) for (p2, c2) in placed[i + 1:])
    if out.moved:
        still, _ = try_shift(0.0, 0.0)
        out.displaced = {k for k in still if k not in mapping}
        out.contested = any(signature.get(k) != c.key for k, c in still.items())
    if not out.moved:
        # Points sitting where they were (no shift) are not made doubtful by a placement that needs a real move —
        # an image with one value fewer always fits one column further down as well.  Two placements that are
        # both without a move still are (columns too close to tell apart).
        rivals = [t for t in rivals if math.hypot(*t[2]) <= PLACE_TOLERANCE]
    if rivals:
        out.problem = "위치 매칭이 둘 이상 가능 · 순서 확인 필요"
    elif order_broken:
        out.problem = "이동 뒤 치수선 순서가 바뀜 · 순서 확인 필요"
    elif out.moved and n < 2:
        out.problem = "이동 근거 부족(맞는 점 1개) · 순서 확인 필요"
    return out


def points_behind_move(plan: Placement, members: Sequence[MeasurementDetection], pool: Sequence[ExportColumn],
                       off: Sequence[MeasurementDetection], gone: Sequence[ExportColumn]) -> int:
    """How many points the move rests on.  Dot #364: the values the user set to 사용 안 함 — of this image (off) and of
    the images before it (gone) — still tell which places the pictures show: they count when they fit the same move,
    and a move that is another one with them in rests on nothing (0)."""
    gone = [c for c in gone if all(math.dist((c.x_norm, c.y_norm), (x.x_norm, x.y_norm)) > PLACE_TOLERANCE for x in pool)]
    if not off and not gone:
        return len(plan.mapping)
    full = place_unnamed([*members, *off], [*pool, *gone])
    same = not full.problem and all(
        d.detection_id in full.mapping and full.mapping[d.detection_id].key == plan.mapping[d.detection_id].key
        for d in members if d.detection_id in plan.mapping)
    return len(full.mapping) if same else 0


def assign_export_columns(
    results: Sequence[ImageScanResult],
    template: MeasurementTemplate | None,
    *,
    moved_review: bool = True,
) -> list[ExportColumn]:
    """moved_review: a placement that needed a shift is sent for a check unless it is sure — then it is only noted
    (work room #357).  Sure: one matching, order kept, two points or more (place_unnamed), no other reading without
    the shift (contested), and complete: the image has a value for every column of that kind and none besides.  With
    a value missing or switched off, the ones left can fit the wrong columns better than their own (Dot #364).
    Complete is judged on all the selected images, whatever their order: a place only a later image shows counts as
    well (Dot #366).  Every image may lack a value, so equal counts do not prove it: the move must rest on
    SURE_MOVE_POINTS points (Dot #368).  A template does not replace them: it holds what was read of one image."""
    selected = [result for result in results if result.selected and not result.error]
    columns: list[ExportColumn] = []
    template_points = (
        sorted(template.points, key=lambda point: point.order) if template else []
    )
    for point in template_points:
        columns.append(
            ExportColumn(
                key=point.slot_id,
                display_order=point.order,
                x_norm=point.x_norm,
                y_norm=point.y_norm,
                label=point.label or f"측정값 {point.order}",
                expected_unit=point.expected_unit,
                point_name=point.point_name,
                group_key=point.group_key
                or measurement_group(point.expected_unit),
                points=[(point.x_norm, point.y_norm)],
            )
        )

    # One rule for every image, with or without a template:
    #   1) an exact point name is reserved for the column of that name (never moved by a position correction);
    #   2) the remaining unnamed points share one checked shift (place_unnamed) over the unnamed columns —
    #      the template's unnamed points first, then the columns earlier images opened;
    #   3) a point without a column opens a new one; one column never takes two points of one image.
    extra_columns: list[ExportColumn] = []
    user_checks: list[MeasurementDetection] = []
    kept_numbers: dict[str, int] = {}      # column key -> the number the user chose it by (높이 3 → 3)
    new_last: set[str] = set()             # columns opened by ‘새 열로 보내기’: numbered after the others
    switched_off: list[ExportColumn] = []  # places of values the user set to 사용 안 함, in the reference frame
    unsure_kinds: set[str] = set()         # kinds with a column opened by a move that is not sure
    moves: list[tuple[MeasurementDetection, Placement, set[str]]] = []    # moved value, its move, columns it was judged on
    outside: set[str] = set()              # kinds where some image has a value that fits none of the columns
    for result in selected:
        detections = result.included_detections
        for detection in detections:
            detection.column_key = ""
            undo_export_marks(detection)   # every save decides afresh (images left out, put back, reordered)
        used_keys: set[str] = set()
        known = {c.key: c for c in columns + extra_columns}       # the columns before this image
        # 0) a column the user chose on the review screen is kept as it is — no rule moves it again.  The choice is
        #    held by what the column means (template slot, or kind + place in the reference frame) and by the name
        #    the user saw, never by the E-number, which is given out again on every save.
        locked = set()
        for detection in detections:
            if not detection.user_column:
                continue
            locked.add(id(detection))
            here = detection.center_normalized
            if detection.user_column == NEW_COLUMN:
                column, why, number = None, None, 0
                x, y, chosen = *here, ""
            else:
                others = [d.center_normalized for d in detections
                          if d is not detection and d.group_key == detection.group_key]
                column, why = locate_user_column(detection.user_column, columns + extra_columns, used_keys, others,
                                                 kept_numbers)
                _kind, x, y, chosen = parse_user_column(detection.user_column)
                number = column_number(chosen, detection.group_key)
                if x is None or any(math.dist((c.x_norm, c.y_norm), (x, y)) <= SAME_COLUMN and same_group(c, detection)
                                    for c in columns + extra_columns):
                    x, y = here          # no place kept, or another column is there: its own place
            if column is None and why is None:      # not opened yet (this or a later image opens it): it opens here
                column = ExportColumn(key=f"E{len(extra_columns) + 1}", display_order=0, x_norm=x, y_norm=y,
                                      label="", expected_unit=detection.unit, point_name="" if number else chosen,
                                      group_key=detection.group_key, points=[])
                extra_columns.append(column)
                if detection.user_column == NEW_COLUMN:
                    new_last.add(column.key)
            if column is None:
                unplace_user_choice(detection, why)
                continue
            if number and not column.point_name:
                kept_numbers.setdefault(column.key, number)
            column.points.append(here)
            detection.column_key = column.key
            used_keys.add(column.key)
            if chosen:
                user_checks.append(detection)
        chosen_here = [d for d in detections if id(d) in locked and d.column_key and not point_name_key(d.point_name)]
        detections = [d for d in detections if id(d) not in locked]
        named, clashing = unique_names(detections)
        unnamed = [d for d in detections if not point_name_key(d.point_name)]
        for detection in named:
            point = detection.center_normalized
            name_key = point_name_key(detection.point_name)
            same = [c for c in columns + extra_columns
                    if point_name_key(c.point_name) == name_key
                    and (c.group_key or measurement_group(c.expected_unit)) in ("unknown", detection.group_key)]
            free = [c for c in same if c.key not in used_keys]
            column = min(free, key=lambda c: math.dist((c.x_norm, c.y_norm), point)) if free else None
            if column is None:
                column = ExportColumn(key=f"E{len(extra_columns) + 1}", display_order=0, x_norm=point[0],
                                      y_norm=point[1], label=detection.point_name, expected_unit=detection.unit,
                                      point_name=detection.point_name, group_key=detection.group_key, points=[])
                extra_columns.append(column)
            column.points.append(point)
            detection.column_key = column.key
            used_keys.add(column.key)
        pool = [c for c in columns + extra_columns if not c.point_name and c.key not in used_keys]
        plans, weak = place_by_group(unnamed, pool)
        # The values the user placed are evidence too: when they and the rest fit the columns by one shift, the rest
        # is placed by it (confirming one value of a moved image does not leave the others without a column).
        for group in {d.group_key for d in chosen_here} & set(plans):
            pinned = [d for d in chosen_here if d.group_key == group]
            rest = [d for d in unnamed if d.group_key == group]
            keys = {d.column_key for d in pinned}
            both, doubt = place_by_group(pinned + rest, pool + [c for c in columns + extra_columns if c.key in keys])
            mapping = both[group].mapping if group in both else {}
            if not doubt and all(d.detection_id in mapping and mapping[d.detection_id].key == d.column_key
                                 for d in pinned):
                plans[group] = both[group]
                for d in rest:
                    weak.pop(d.detection_id, None)
            else:
                plans[group].contested = True      # the values the user placed do not fit this move
        for group, plan in plans.items():
            members = [d for d in unnamed if d.group_key == group]
            if any(d.detection_id in weak and d.detection_id not in plan.mapping for d in members):
                outside.add(group)
            off = [d for d in result.detections if not d.included and d.before_ids is not None and d.group_key == group]
            if plan.moved:
                every = {k for k, c in known.items()
                         if (c.group_key or measurement_group(c.expected_unit)) == group}
                here = [d for d in result.included_detections if d.group_key == group]
                has = {d.column_key for d in here} | {c.key for c in plan.mapping.values()}
                complete = has - {""} == every and len(here) == len(every)
                points = points_behind_move(
                    plan, [d for d in here if not point_name_key(d.point_name)],
                    [c for c in known.values() if c.key in every and not c.point_name], off,
                    [c for c in switched_off if c.group_key == group])
                if not complete or group in unsure_kinds or points < SURE_MOVE_POINTS:
                    plan.contested = True
                    if any(d.detection_id not in plan.mapping and d.detection_id not in weak for d in members):
                        unsure_kinds.add(group)
        for detection in unnamed:
            plan = plans[detection.group_key]
            if detection.detection_id in weak:
                # weak evidence: the value stays (review list, every sheet), but in no column and no average
                detection.column_key = ""
                mark_for_export(detection, f"{UNASSIGNED} — {weak[detection.detection_id]} · 평균 제외")
                continue
            point = detection.center_normalized
            here = (point[0] - plan.shift[0], point[1] - plan.shift[1])   # in the reference frame
            column = plan.mapping.get(detection.detection_id)
            if column is None:
                column = ExportColumn(key=f"E{len(extra_columns) + 1}", display_order=0, x_norm=here[0],
                                      y_norm=here[1], label="", expected_unit=detection.unit, point_name="",
                                      group_key=detection.group_key, points=[])
                extra_columns.append(column)
            column.points.append(here)
            detection.column_key = column.key
            used_keys.add(column.key)
            if plan.moved and detection.detection_id in plan.mapping:
                moves.append((detection, plan, set(known)))

        for d in result.detections:                # what this image had there counts for the images after it
            if d.included or d.before_ids is None:
                continue
            plan = plans.get(d.group_key)
            if plan is None or not (plan.problem or plan.contested):
                dx, dy = plan.shift if plan and plan.moved else (0.0, 0.0)
                switched_off.append(ExportColumn(
                    key=f"off{len(switched_off) + 1}", display_order=0, x_norm=d.center_normalized[0] - dx,
                    y_norm=d.center_normalized[1] - dy, label="", expected_unit=d.unit, point_name="",
                    group_key=d.group_key, points=[]))

    # Dot #366: a move matched one to one with the columns of the images before it.  When a later image shows a place
    # that was not among them (a new column, or a value that fits none), the match may be one place off: asked.
    for detection, plan, judged_on in moves:
        if detection.group_key in outside or any(c.key not in judged_on for c in extra_columns if same_group(c, detection)):
            plan.contested = True
        ask = moved_review and plan.contested
        mark_for_export(detection, f"치수선 위치가 함께 이동 · 잔차 {plan.residual:.3f} · 순서 "
                        + ("확인 필요" if ask else "유지 확인"), review=ask)

    columns.extend(extra_columns)
    if template and template.group_order:
        group_order = list(template.group_order)
    elif selected:
        group_order = derive_group_order(selected[0].included_detections)
    else:
        group_order = []
    for column in columns:
        if not column.group_key:
            column.group_key = measurement_group(column.expected_unit)
        if column.group_key not in group_order:
            group_order.append(column.group_key)
    rank = {key: index for index, key in enumerate(group_order)}
    template_rank = {point.slot_id: index for index, point in enumerate(template_points)}
    extra_rank = {column.key: index for index, column in enumerate(extra_columns)}
    columns.sort(
        key=lambda column: (
            rank.get(column.group_key, len(rank)),
            0 if column.key in template_rank else 1,
            template_rank.get(column.key, 0) if template else extra_rank[column.key],
            column.y_norm,
            column.x_norm,
            point_name_key(column.point_name),
        )
    )
    # Numbers within a kind: the template's columns first, then the numbers the user chose (kept even when a lower
    # one is not used), then the other columns in their order in the numbers left; ‘새 열로 보내기’ comes last.
    numbers: dict[str, int] = {}
    taken: set[tuple[str, int]] = set()

    def give(column, number):
        numbers[column.key] = number
        taken.add((column.group_key, number))

    def lowest_free(column):
        return next(n for n in range(1, len(columns) + len(taken) + 2) if (column.group_key, n) not in taken)

    for column in columns:
        if column.key in template_rank:
            give(column, lowest_free(column))
    for column in columns:
        wanted = kept_numbers.get(column.key)
        if wanted and column.key not in numbers and (column.group_key, wanted) not in taken:
            give(column, wanted)
    for last in (False, True):
        for column in columns:
            if column.key not in numbers and (column.key in new_last) == last:
                give(column, lowest_free(column))
    columns.sort(key=lambda column: (rank.get(column.group_key, len(rank)), numbers[column.key]))
    for index, column in enumerate(columns, 1):
        column.display_order = index
        column.number = numbers[column.key]
        column.label = column.point_name or f"{measurement_group_label(column.group_key)} {numbers[column.key]}"
    # a choice whose column is now called by another name (images left out, order changed): asked again, not moved
    labels = {column.key: column.label for column in columns}
    for detection in user_checks:
        chosen = parse_user_column(detection.user_column)[3]
        if chosen and labels.get(detection.column_key) != chosen:
            unplace_user_choice(detection, f"‘{chosen}’이 이번 저장에서는 ‘{labels.get(detection.column_key)}’")
    return columns


def user_column_token(column: ExportColumn) -> str:
    """What the user's column choice is kept as: template slot, or kind + place (reference frame) — and the name."""
    if not column.key.startswith("E"):
        return f"#{column.key}|{column.label}"
    return f"@{column.group_key}|{column.x_norm:.5f}|{column.y_norm:.5f}|{column.label}"


def parse_user_column(token: str):
    """(kind, x, y, label) — kind is a slot key ('#…') or a measurement kind ('@…'); old E-numbers are not kept."""
    if token.startswith("#"):
        key, _, label = token[1:].partition("|")
        return "#" + key, None, None, label
    if token.startswith(NEW_COLUMN + "|"):      # a new column, kept by the number it was given
        return NEW_COLUMN, None, None, token.partition("|")[2]
    if token.startswith("@"):
        parts = token[1:].split("|", 3)
        if len(parts) == 4:
            try:
                return "@" + parts[0], float(parts[1]), float(parts[2]), parts[3]
            except ValueError:
                pass
    return None, None, None, ""


def column_number(label: str, group_key: str) -> int:
    """3 for ‘높이 3’ of the heights; 0 for a point name or no label."""
    match = re.fullmatch(re.escape(measurement_group_label(group_key)) + r" ([1-9]\d{0,3})", label or "")
    return int(match.group(1)) if match else 0


SAME_COLUMN = 1e-4         # a choice keeps its column's place to 5 decimals: closer than this is that very column


def locate_user_column(token, columns, used_keys, others=(), kept_numbers=None):
    """(column, None) found · (None, None) not opened yet — it opens at the chosen place · (None, reason) not found
    as chosen.  others: the places of the image's other values of that kind; kept_numbers: the columns other choices
    already hold by a number — the same number is the same column, another number is another one.

    The column of an earlier image is found at exactly the chosen place.  One merely near it (its image was left out,
    another image opened it) is taken only when it is free and no other value of this image sits closer to it — else it
    is the neighbour's column (‘높이 2’ next to ‘높이 3’)."""
    kind, x, y, label = parse_user_column(token)
    if kind is None:
        return None, "예전 방식으로 정한 열"
    if kind.startswith("#"):
        column = next((c for c in columns if c.key == kind[1:]), None)
        if column is None:
            return None, "정한 템플릿 열이 없음"
    else:
        kept = kept_numbers or {}
        prefix = label.rpartition(" ")[0]
        group = kind[1:] if kind != NEW_COLUMN else next(
            (g for g in ("length", "angle", "unknown") if measurement_group_label(g) == prefix), "unknown")

        def away(c, place=(x, y)):
            return math.dist((c.x_norm, c.y_norm), place)

        same = [c for c in columns if (c.group_key or measurement_group(c.expected_unit)) == group]
        if label and not column_number(label, group):         # a column called by its point name
            named = [c for c in same if point_name_key(c.point_name) == point_name_key(label)]
            column = min(named, key=away, default=None)
        else:
            number = column_number(label, group)
            same = [c for c in same if not c.point_name and kept.get(c.key, number) == number]
            column = next((c for c in same if c.key in kept), None)
            if column is None and kind != NEW_COLUMN:
                column = min(same, key=away, default=None)
            if column is not None and column.key not in kept and away(column) > SAME_COLUMN:
                near = [c for c in same if away(c) <= PLACE_TOLERANCE and c.key not in used_keys
                        and not any(away(c, place) < away(c) for place in others)]
                column = min(near, key=away, default=None)
        if column is None:
            return None, None
    if column.key in used_keys:
        return None, "같은 이미지의 다른 값이 그 열을 차지함"
    return column, None


def unplace_user_choice(detection: MeasurementDetection, why: str) -> None:
    detection.column_key = ""
    mark_for_export(detection, f"{UNASSIGNED} — {USER_COLUMN_CHANGED}({why}) · 다시 확인 필요 · 평균 제외")


def mark_for_export(detection: MeasurementDetection, text: str, review: bool = True) -> None:
    """A note (and check) the column rule adds on a save — remembered, so the next save can take it back."""
    added = ("; " if detection.note else "") + text
    detection.note = detection.note + added
    raised = review and not detection.review_required
    detection.review_required = detection.review_required or review
    marks = getattr(detection, "_export_marks", None) or []
    marks.append((added, raised))
    detection._export_marks = marks


def undo_export_marks(detection: MeasurementDetection) -> None:
    """Take back what the previous save added — only while the user has not edited the reading since."""
    for added, raised in reversed(getattr(detection, "_export_marks", None) or []):
        if added and detection.note.endswith(added):
            detection.note = detection.note[: -len(added)]
            if raised:
                detection.review_required = False
    detection._export_marks = []


def column_choices(results: Sequence[ImageScanResult], template: MeasurementTemplate | None, i: int, j: int):
    """For the review screen's edit window: ([(key, label)] of the columns of this reading's kind, current label —
    a label, UNASSIGNED or '')."""
    copies = copy.deepcopy(list(results))
    columns = assign_export_columns(copies, template)
    detection = copies[i].detections[j]
    same = [(user_column_token(c), c.label) for c in columns
            if (c.group_key or measurement_group(c.expected_unit)) in (detection.group_key, "unknown")]
    # an image with three heights can always send one to 높이 3, also while no image has opened that column yet
    count = sum(d.included and d.group_key == detection.group_key for d in copies[i].detections)
    used = {c.number for c in columns if (c.group_key or measurement_group(c.expected_unit)) == detection.group_key}
    for number in range(1, count + 1):
        label = f"{measurement_group_label(detection.group_key)} {number}"
        if number not in used:
            same.append((f"{NEW_COLUMN}|{label}", label))
    same.append((NEW_COLUMN, NEW_COLUMN))
    labels = {c.key: c.label for c in columns}
    if not copies[i].selected or copies[i].error or not detection.included:
        current = ""
    else:
        current = labels.get(detection.column_key, "") if detection.column_key else UNASSIGNED
    return same, current


def _kind_in_order(result: ImageScanResult, group: str) -> list:
    """Every value of that kind in the image — used or not (사용 안 함 too) — in the order the review screen shows."""
    return [d for d in in_kept_places(result) if d.group_key == group]


def _same_place(result: ImageScanResult, detection: MeasurementDetection):
    """(kind, place among all the image's values of that kind, how many values of that kind) — a value set to
    사용 안 함 keeps its place, so the values after it do not slide up into its column (Dot #155)."""
    same = _kind_in_order(result, detection.group_key)
    return detection.group_key, next((k for k, d in enumerate(same) if d is detection), None), len(same)


def matching_unassigned(results: Sequence[ImageScanResult], template: MeasurementTemplate | None, i: int, j: int,
                        where: dict | None = None, unsure: list | None = None) -> list:
    """The other images' readings at the same place as reading (i, j) — same kind, same place in the image's order
    (the order [현재 순서를 기준으로 설정] uses) — that go in no Excel column now: [(image index, detection index)].
    The place counts every value of the kind, used or not: when the other image's value at that place is
    사용 안 함, nothing there gets the column.  When the other image has a different number of values of that
    kind (one missed or deleted), which value is the same point cannot be told — its column-less values are
    left as they are and, when `unsure` is given, listed there."""
    if where is None:
        where = excel_columns(results, template)
    source = results[i]
    if not (0 <= j < len(source.detections)):
        return []
    group, k, count = _same_place(source, source.detections[j])
    if k is None:
        return []
    out = []
    for i2, other in enumerate(results):
        if i2 == i or not other.selected or other.error:
            continue
        same = _kind_in_order(other, group)
        index = {id(d): n for n, d in enumerate(other.detections)}
        if len(same) != count:
            if unsure is not None:
                unsure.extend((i2, index[id(d)]) for d in same if where.get((i2, index[id(d)])) == UNASSIGNED)
            continue
        j2 = index[id(same[k])]            # a value set to 사용 안 함 there is not exported (''): left alone
        if where.get((i2, j2)) == UNASSIGNED:
            out.append((i2, j2))
    return out


def apply_column_like(results: Sequence[ImageScanResult], template: MeasurementTemplate | None, i: int,
                      js: Sequence[int]):
    """149-1: the Excel column of reading(s) (i, j) given at once to the readings at the same place in the other
    images that go in no column (matching_unassigned).  Kept like a column chosen in [수정] (user_column), checked by
    the export's own rule afterwards: a reading that does not land in that column is put back as it was.
    Returns ([(image index, detection index, column label)] applied, number not applied, number left column-less
    because the same point could not be told — the other image has a different number of values of that kind)."""
    copies = copy.deepcopy(list(results))
    columns = {c.key: c for c in assign_export_columns(copies, template)}
    where = excel_columns(results, template)
    planned, before, unsure = [], {}, []
    for j in js:
        key = copies[i].detections[j].column_key if 0 <= j < len(copies[i].detections) else ""
        column = columns.get(key) if key else None
        if column is None or where.get((i, j)) in ("", UNASSIGNED):
            continue
        token = user_column_token(column)
        for i2, j2 in matching_unassigned(results, template, i, j, where, unsure):
            if (i2, j2) in before:
                continue
            detection = results[i2].detections[j2]
            before[(i2, j2)] = detection.user_column
            detection.user_column = token
            planned.append((i2, j2, column.label))
    skipped = 0
    for _round in range(3):          # a reading put back may free a column for another: check until nothing changes
        after = excel_columns(results, template)
        missed = [p for p in planned if after.get(p[:2]) != p[2]]
        if not missed:
            break
        for i2, j2, _label in missed:
            results[i2].detections[j2].user_column = before[(i2, j2)]
        planned = [p for p in planned if p not in missed]
        skipped += len(missed)
    return planned, skipped, len(set(unsure) - set(before))


def unassigned_counts(results: Sequence[ImageScanResult], template: MeasurementTemplate | None = None) -> dict:
    """{image index: number of readings that will go in no Excel column} — only images that have any."""
    out: dict[int, int] = {}
    for (i, _j), where in excel_columns(results, template).items():
        if where == UNASSIGNED:
            out[i] = out.get(i, 0) + 1
    return out


def excel_columns(results: Sequence[ImageScanResult], template: MeasurementTemplate | None = None) -> dict:
    """Where each reading will go in the Excel, by the export's own rule (worked on copies, nothing changes):
    {(image index, detection index): column label · UNASSIGNED · '' (not exported)} — for the review screen."""
    return {key: column for key, (column, _status) in excel_states(results, template).items()}


def excel_states(results: Sequence[ImageScanResult], template: MeasurementTemplate | None = None) -> dict:
    """excel_columns with the state each reading will have in the Excel: {(i, j): (column, status)}.  The column rule
    asks for a check of its own (an image whose places moved together), which holds the column's average — the review
    screen shows it before the save, not only after it (work room #349)."""
    copies = copy.deepcopy(list(results))
    labels = {column.key: column.label for column in assign_export_columns(copies, template)}
    out = {}
    for i, result in enumerate(copies):
        for j, detection in enumerate(result.detections):
            if not result.selected or result.error or not detection.included:
                out[(i, j)] = "", detection.status
            elif detection.column_key:
                out[(i, j)] = labels.get(detection.column_key, ""), detection.status
            else:
                out[(i, j)] = UNASSIGNED, detection.status
    return out


def _column_units(
    selected: Sequence[ImageScanResult], columns: Sequence[ExportColumn]
) -> dict[str, tuple[str, bool]]:
    output: dict[str, tuple[str, bool]] = {}
    for column in columns:
        units = {
            detection.unit
            for result in selected
            for detection in result.included_detections
            if detection.column_key == column.key and detection.numeric_value is not None
        }
        if len(units) == 1:
            output[column.key] = (next(iter(units)), True)
        elif not units and column.expected_unit:
            output[column.key] = (column.expected_unit, True)
        elif not units:
            output[column.key] = ("단위 미확인", False)
        else:
            output[column.key] = ("단위 확인 필요", False)
    return output


def _write_workbook(
    path: Path,
    results: Sequence[ImageScanResult],
    template: MeasurementTemplate | None,
    compact: bool = True,
    image_cell: tuple[float, float] | None = None,
    comparison=None,
    criteria=None,
) -> tuple[int, int, int]:
    """image_cell = (column width, row height) puts each measured image in the first column,
    with its values beside it (same cell sizes as the image→Excel tool).
    comparison (tag_compare.Comparison, ready) adds the 정상·불량 비교표 sheet right after 측정 데이터."""
    counts = _write_workbook_cells(path, results, template, compact, image_cell, comparison, criteria)
    if image_cell:
        _fit_images_to_cells(path, image_cell[1])
    return counts


def _fit_images_to_cells(path: Path, row_height: float) -> None:
    """Make every first-column image span exactly its cell, and the rows exactly the height asked.

    xlsxwriter places an image by pixel size computed with a 7-pixel character width; Excel
    lays columns out with the PC's own font and screen scale, so a fixed pixel size ends short
    of the cell (e.g. 30.5 in a 35.1 wide column).  Anchoring the picture's far corner to the
    next cell's corner makes Excel stretch it to the cell on every PC."""
    import re
    import zipfile

    def snap(match):
        row = int(match.group(1))
        return (f"<xdr:from><xdr:col>0</xdr:col><xdr:colOff>0</xdr:colOff><xdr:row>{row}</xdr:row>"
                f"<xdr:rowOff>0</xdr:rowOff></xdr:from><xdr:to><xdr:col>1</xdr:col><xdr:colOff>0</xdr:colOff>"
                f"<xdr:row>{row + 1}</xdr:row><xdr:rowOff>0</xdr:rowOff></xdr:to>")

    anchor = re.compile(r"<xdr:from><xdr:col>0</xdr:col><xdr:colOff>0</xdr:colOff><xdr:row>(\d+)</xdr:row>"
                        r"<xdr:rowOff>0</xdr:rowOff></xdr:from><xdr:to>.*?</xdr:to>")
    height = f"{row_height:g}"
    temporary = path.with_name(path.name + ".fit")
    with zipfile.ZipFile(path) as source, zipfile.ZipFile(temporary, "w", zipfile.ZIP_DEFLATED) as target:
        for item in source.infolist():
            data = source.read(item.filename)
            if item.filename == "xl/drawings/drawing1.xml":
                data = anchor.sub(snap, data.decode("utf-8")).encode("utf-8")
            elif item.filename == "xl/worksheets/sheet1.xml":
                text = data.decode("utf-8")
                pictured = {int(m) + 1 for m in anchor.findall(source.read("xl/drawings/drawing1.xml").decode("utf-8"))} \
                    if "xl/drawings/drawing1.xml" in source.namelist() else set()
                text = re.sub(r'<row r="(\d+)"([^>]*?) ht="[^"]*"',
                              lambda m: f'<row r="{m.group(1)}"{m.group(2)} ht="{height}"' if int(m.group(1)) in pictured
                              else m.group(0), text)
                data = text.encode("utf-8")
            target.writestr(item, data)
    os.replace(temporary, path)


READING_SHEET = "판독 상태"
COMPARISON_SHEET = "정상·불량 비교표"   # only when images are tagged 정상 and 불량 (도구 재편 단계 5)


def _tag_compare():
    try:
        import tag_compare
    except ImportError:          # imported as part of a package: the OCR folder is where tag_compare lives
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import tag_compare
    return tag_compare
COLUMN_CHECK_SHEET = "열 배정 검토"   # readings kept out of every column, one per line (only when there are any)
ROW_ID = "행 ID"   # one per row of 측정 데이터, in the row itself: it moves with the row when the sheet is sorted
READING_HEADERS = ["측정 데이터 행", "열 머리글", "판독 ID", "수치", "단위", "상태", "사유", ROW_ID]   # 승인 · 재확인 · 미매칭


def row_id(index: int, result: ImageScanResult) -> str:
    """A stable ID of one row: its place in the export and the original (path, SHA-256 when read, frame)."""
    origin = f"{Path(result.path).resolve()}|{result.source_sha256 or ''}|{result.frame}"
    return f"R{index + 1:04d}-{hashlib.sha256(origin.encode('utf-8')).hexdigest()[:12]}"


def _write_workbook_cells(
    path: Path,
    results: Sequence[ImageScanResult],
    template: MeasurementTemplate | None,
    compact: bool = True,
    image_cell: tuple[float, float] | None = None,
    comparison=None,
    criteria=None,
) -> tuple[int, int, int]:
    try:
        import xlsxwriter
        from xlsxwriter.utility import xl_col_to_name
    except Exception as exc:  # pragma: no cover - environment dependent
        raise MeasurementError("XlsxWriter가 설치되지 않았습니다.") from exc

    selected = [result for result in results if result.selected and not result.error]
    if not selected:
        raise ValueError("Excel에 저장할 선택 이미지가 없습니다.")
    # 1) original check first: a row whose original changed after it was read takes no part in column
    #    matching, units or averages, and gets neither the new picture nor the old values
    changed = changed_originals(selected)
    kept = [r for i, r in enumerate(selected) if i not in changed]
    for i in changed:
        for d in selected[i].included_detections:
            d.column_key = ""
    # 2) candidate matching over the rows whose original is the one read
    columns = assign_export_columns(kept, template)
    units = _column_units(kept, columns)
    review_count = sum(
        detection.status != "정상"
        for result in selected
        for detection in result.included_detections
    )
    measurement_count = sum(len(result.included_detections) for result in selected)

    with xlsxwriter.Workbook(str(path)) as workbook:
        workbook.set_properties(
            {
                "title": "디스플레이 구조분석 측정값",
                "subject": "FIB/SEM 이미지 측정값 자동 검출 결과",
                "author": f"디스플레이 측정값 자동 정리 v{APP_VERSION}",
                "comments": "확인 필요 항목은 원본 이미지와 대조한 뒤 사용하세요.",
            }
        )
        header = workbook.add_format(
            {
                "font_name": "맑은 고딕",
                "bold": True,
                "font_color": "#FFFFFF",
                "bg_color": "#1F4E78",
                "border": 1,
                "align": "center",
                "valign": "vcenter",
            }
        )
        normal = workbook.add_format(
            {"font_name": "맑은 고딕", "border": 1, "valign": "vcenter"}
        )
        center = workbook.add_format(
            {
                "font_name": "맑은 고딕",
                "border": 1,
                "align": "center",
                "valign": "vcenter",
            }
        )
        warning = workbook.add_format(
            {
                "font_name": "맑은 고딕",
                "border": 1,
                "bg_color": "#FFF2CC",
                "font_color": "#9C6500",
                "valign": "vcenter",
                **({"align": "center"} if image_cell else {}),
            }
        )
        average = workbook.add_format(
            {
                "font_name": "맑은 고딕",
                "bold": True,
                "border": 1,
                "bg_color": "#D9EAF7",
                "num_format": "0.00#######",
                "valign": "vcenter",
                **({"align": "center"} if image_cell else {}),
            }
        )
        numeric_formats: dict[tuple[int, bool], object] = {}

        def measurement_number_format(value_text: str, needs_review: bool = False):
            places = min(15, decimal_places(value_text))
            key = (places, needs_review)
            if key not in numeric_formats:
                properties: dict[str, object] = {
                    "font_name": "맑은 고딕",
                    "border": 1,
                    "align": "center" if image_cell else "right",
                    "valign": "vcenter",
                    "num_format": "0" + ("." + "0" * places if places else ""),
                }
                if needs_review:
                    properties.update(
                        {"bg_color": "#FFF2CC", "font_color": "#9C6500"}
                    )
                numeric_formats[key] = workbook.add_format(properties)
            return numeric_formats[key]

        sheet = workbook.add_worksheet("측정 데이터")
        fixed = ["시료번호", "파일명"] if compact else ["시료번호", "이미지 순번", "데이터 이미지"]
        measurement_headers = [
            f"{column.label} ({units[column.key][0]})"
            for column in columns
        ]
        # 도구 재편 단계 2: 구분·패널 only when the user tagged or numbered an image (an untagged Excel stays as it was)
        tag_cols = ["구분", "패널"] if any(getattr(r, "tag", "") or getattr(r, "panel", "") for r in selected) else []
        tail = ([] if compact else ["판독상태", "검토 필요 수", "소요시간(초)", "원본 경로"]) + tag_cols + [ROW_ID]
        # readings kept out of every column (weak placement): shown in their own row, right after the values, so a
        # row that looks short says why — only when there are any (the usual layout stays as it was)
        unplaced_of = [[d for d in sorted(r.included_detections, key=lambda item: item.order) if not d.column_key]
                       for r in selected]
        extra = [UNASSIGNED] if any(unplaced_of) else []
        row_ids = [row_id(i, r) for i, r in enumerate(selected)]   # moves with its row when the sheet is sorted
        if image_cell:
            # Image first, its values right beside it, then the file details.
            data_start = 1
            fixed_start = 1 + len(columns) + len(extra)
            headings = ["측정 이미지"] + measurement_headers + extra + fixed + tail
        else:
            data_start = len(fixed)
            fixed_start = 0
            headings = fixed + measurement_headers + extra + tail
        tail_start = (fixed_start + len(fixed)) if image_cell else data_start + len(columns) + len(extra)
        for col, heading in enumerate(headings):
            sheet.write_string(0, col, heading, header)
        thumbs = tempfile.TemporaryDirectory(prefix="ocr_excel_images_") if image_cell else None
        if image_cell:
            cell_w = int(image_cell[0] * 7 + 0.5) + 5 if image_cell[0] >= 1 else int(image_cell[0] * 12 + 0.5)
            cell_h = int(4.0 / 3.0 * image_cell[1])

        for row, result in enumerate(selected, 1):
            stale = (row - 1) in changed
            if image_cell:
                sheet.set_row(row, image_cell[1])
                sheet.write_blank(row, 0, None, center)
                try:
                    if stale:
                        raise MeasurementError("원본이 판독 뒤 바뀜")
                    from PIL import Image as _Image, ImageOps as _ImageOps
                    # the picture is made from the very bytes whose SHA-256 is checked here
                    data = Path(result.path).read_bytes()
                    if result.source_sha256 and hashlib.sha256(data).hexdigest() != result.source_sha256:
                        changed.add(row - 1)
                        stale = True
                        raise MeasurementError("원본이 판독 뒤 바뀜")
                    with _Image.open(io.BytesIO(data)) as source:
                        picture = _ImageOps.exif_transpose(source).convert("RGB")
                    # The original pixels, lossless (as the image organizer does): only the scale fits the cell,
                    # so the picture stays sharp when zoomed or copied out of Excel.
                    thumb = Path(thumbs.name) / f"{row:06d}.png"
                    picture.save(thumb, "PNG")
                    sheet.insert_image(row, 0, str(thumb), {
                        "x_scale": cell_w / picture.width, "y_scale": cell_h / picture.height,
                        "object_position": 1, "description": result.path.name})
                except Exception:
                    sheet.write_string(row, 0, "원본 변경 · 재확인 필요" if stale else "이미지 열기 실패", warning)
            sheet.write_string(row, fixed_start, result.sample_id, center)
            if compact:
                sheet.write_string(row, fixed_start + 1, result.path.name, normal)
            else:
                sheet.write_number(row, fixed_start + 1, result.image_index, center)
                sheet.write_string(row, fixed_start + 2, result.path.name, normal)
            by_key = {
                detection.column_key: detection
                for detection in result.included_detections
                if detection.column_key
            }
            for offset, column in enumerate(columns):
                detection = by_key.get(column.key)
                col = data_start + offset
                if stale:
                    sheet.write_string(row, col, "재확인 필요", warning)
                elif detection and detection.numeric_value is not None:
                    fmt = measurement_number_format(
                        detection.value_text, detection.review_required
                    )
                    sheet.write_number(row, col, detection.numeric_value, fmt)
                else:
                    sheet.write_blank(
                        row,
                        col,
                        None,
                        warning if detection else measurement_number_format("0"),
                    )
            if extra:
                unplaced = unplaced_of[row - 1]
                if unplaced:
                    text = f"{len(unplaced)}개: " + "; ".join(
                        f"{measurement_group_label(d.group_key)} {d.value_text or '?'} {d.unit}".rstrip()
                        for d in unplaced) + " — 어느 열인지 확인 필요 (‘열 배정 검토’ 시트)"
                    sheet.write_string(row, data_start + len(columns), text, warning)
                else:
                    sheet.write_blank(row, data_start + len(columns), None, normal)
            if not compact:
                result_review = sum(d.status != "정상" for d in result.included_detections)
                status_fmt = warning if result.status != "정상" else center
                sheet.write_string(row, tail_start, result.status, status_fmt)
                sheet.write_number(row, tail_start + 1, result_review, center)
                sheet.write_number(row, tail_start + 2, result.elapsed_seconds, center)
                sheet.write_string(row, tail_start + 3, str(result.path), normal)
            if tag_cols:
                tag_at = tail_start + len(tail) - 1 - len(tag_cols)
                for k, text in enumerate((getattr(result, "tag", ""), getattr(result, "panel", ""))):
                    if text:
                        sheet.write_string(row, tag_at + k, text, center)
                    else:
                        sheet.write_blank(row, tag_at + k, None, center)
            sheet.write_string(row, tail_start + len(tail) - 1, row_ids[row - 1], normal)

        average_row = len(selected) + 1
        sheet.write_string(average_row, 0, "평균", average)
        if not image_cell:
            sheet.write_blank(average_row, 1, None, average)
            if not compact:
                sheet.write_string(average_row, 2, "숫자 셀 기준", average)
        for offset, column in enumerate(columns):
            col = data_start + offset
            unit_consistent = units[column.key][1]
            stable_position = bool(column.point_name) or column.spread <= 0.18
            unresolved = any(d.review_required or d.numeric_value is None
                             for i, r in enumerate(selected) if i not in changed for d in r.included_detections
                             if d.column_key == column.key)
            if unit_consistent and stable_position and not unresolved:
                col_name = xl_col_to_name(col)
                values = [
                    detection.numeric_value
                    for i, result in enumerate(selected)
                    if i not in changed
                    for detection in result.included_detections
                    if detection.column_key == column.key
                    and detection.numeric_value is not None
                ]
                if values:
                    cached = sum(values) / len(values)
                    formula = f'=IFERROR(AVERAGE({col_name}2:{col_name}{len(selected) + 1}),"")'
                    sheet.write_formula(average_row, col, formula, average, cached)
                else:
                    sheet.write_string(average_row, col, "값 없음", warning)
            else:
                reason = "단위 확인 필요" if not unit_consistent else ("값 확인 필요" if unresolved else "위치 확인 필요")
                sheet.write_string(average_row, col, reason, warning)
        sheet.set_row(0, 26)
        sheet.set_row(average_row, 24)
        if image_cell:
            sheet.set_column(0, 0, image_cell[0])
            sheet.set_column(fixed_start, fixed_start, 16)
            sheet.set_column(fixed_start + len(fixed) - 1, fixed_start + len(fixed) - 1, 34)
            if not compact:
                sheet.set_column(fixed_start + 1, fixed_start + 1, 12)
        else:
            sheet.set_column(0, 0, 16)
            sheet.set_column(data_start - 1, data_start - 1, 34)
            if not compact:
                sheet.set_column(1, 1, 12)
        if columns:
            sheet.set_column(data_start, data_start + len(columns) - 1, 19)
        if extra:
            sheet.set_column(data_start + len(columns), data_start + len(columns), 48)
        if not compact:
            sheet.set_column(tail_start, tail_start + 2, 15)
            sheet.set_column(tail_start + 3, tail_start + 3, 60)
        if tag_cols:
            sheet.set_column(tail_start + len(tail) - 1 - len(tag_cols), tail_start + len(tail) - 2, 9)
        sheet.freeze_panes(1, data_start)
        sheet.autofilter(0, 0, len(selected), len(headings) - 1)
        sheet.hide_gridlines(2)
        sheet.set_landscape()
        sheet.fit_to_pages(1, 0)

        if comparison is not None:
            # 정상·불량 비교표: 화면 비교표와 같은 수치 + 막대그래프 (도구 재편 단계 5) — 태그가 없으면 만들지 않음
            _tag_compare().write_sheet(workbook, comparison, criteria)

        if extra:
            # one line per reading left out of the columns: which row, what was read, why — to place it by hand
            check = workbook.add_worksheet(COLUMN_CHECK_SHEET)
            check_headers = ["측정 데이터 행", "시료번호", "파일명", "측정 순서", "측정 그룹", "수치", "단위", "사유",
                             "할 일", ROW_ID]
            for col, heading in enumerate(check_headers):
                check.write_string(0, col, heading, header)
            line = 1
            for k, item in enumerate(selected):
                for d in unplaced_of[k]:
                    check.write_number(line, 0, k + 2, center)
                    check.write_string(line, 1, item.sample_id, center)
                    check.write_string(line, 2, item.path.name, normal)
                    check.write_number(line, 3, d.order, center)
                    check.write_string(line, 4, measurement_group_label(d.group_key), center)
                    if d.numeric_value is not None:
                        check.write_number(line, 5, d.numeric_value, normal)
                    else:
                        check.write_blank(line, 5, None, normal)
                    check.write_string(line, 6, d.unit, center)
                    check.write_string(line, 7, d.note or "어느 열인지 확인 필요", normal)
                    check.write_string(line, 8, "측정값 자동 읽기 검토 화면에서 [수정] → ‘Excel 열’을 골라 다시 저장", normal)
                    check.write_string(line, 9, row_ids[k], normal)
                    line += 1
            check.set_column(0, 1, 14)
            check.set_column(2, 2, 30)
            check.set_column(7, 8, 60)
            check.freeze_panes(1, 0)

        def write_identity():
            # Which original each row was read from (the suite links values to images by this, not by file name).
            ident = workbook.add_worksheet("원본 식별")
            for col, heading in enumerate(["측정 데이터 행", "시료번호", "파일명", "원본 경로", "원본 SHA-256(판독 시점)", "프레임",
                                           "상태", ROW_ID]):
                ident.write_string(0, col, heading, header)
            for line, item in enumerate(selected, 1):
                ident.write_number(line, 0, line + 1, center)
                ident.write_string(line, 1, item.sample_id, center)
                ident.write_string(line, 2, item.path.name, normal)
                ident.write_string(line, 3, str(Path(item.path).resolve()), normal)
                ident.write_string(line, 4, item.source_sha256 or "", normal)
                ident.write_number(line, 5, item.frame, center)
                ident.write_string(line, 6, "재확인 필요 (원본이 판독 뒤 바뀜)" if (line - 1) in changed else
                                   ("확인 필요 값 있음" if any(d.review_required for d in item.included_detections)
                                    else "판독 완료"), normal)
                ident.write_string(line, 7, row_ids[line - 1], normal)
            ident.set_column(0, 2, 16)
            ident.set_column(3, 4, 60)

        # one state per reading, used by every sheet below and by the suite's report (machine-readable sheet)
        position = {id(r): i for i, r in enumerate(selected)}
        heading_of = {column.key: measurement_headers[k] for k, column in enumerate(columns)}

        def state_of(result, detection):
            i = position.get(id(result))
            if i is None or not detection.included:
                return "제외", "선택하지 않은 이미지" if i is None else "사용하지 않음"
            if i in changed:
                return "재확인", "원본이 판독 뒤 바뀜"
            if not detection.column_key:
                return "미매칭", detection.note or "열에 배정되지 않음"
            if detection.numeric_value is None or not detection.unit:
                return "재확인", "값·단위 확인 필요"
            if detection.review_required:
                return "재확인", detection.note or "확인 필요"
            if not units[detection.column_key][1]:
                return "재확인", "열의 단위가 섞임"
            return "승인", ""

        states = workbook.add_worksheet(READING_SHEET)
        for col, heading in enumerate(READING_HEADERS):
            states.write_string(0, col, heading, header)
        line = 1
        for result in selected:
            for detection in sorted(result.included_detections, key=lambda item: item.order):
                state, why = state_of(result, detection)
                states.write_number(line, 0, position[id(result)] + 2, center)
                states.write_string(line, 1, "" if position[id(result)] in changed
                                    else heading_of.get(detection.column_key, ""), normal)
                states.write_string(line, 2, f"{Path(result.path).resolve()}|{result.source_sha256 or ''}|d{detection.order}",
                                    normal)
                if detection.numeric_value is not None:
                    states.write_number(line, 3, detection.numeric_value, normal)
                else:
                    states.write_blank(line, 3, None, normal)
                states.write_string(line, 4, detection.unit, normal)
                states.write_string(line, 5, state, warning if state != "승인" else center)
                states.write_string(line, 6, why, normal)
                states.write_string(line, 7, row_ids[position[id(result)]], normal)
                line += 1
        states.set_column(0, 0, 12)
        states.set_column(1, 1, 22)
        states.set_column(2, 2, 70)
        states.set_column(5, 6, 30)
        review_count = sum(state_of(r, d)[0] in ("재확인", "미매칭") for r in selected for d in r.included_detections)

        detail = workbook.add_worksheet("전체 검출 목록")
        detail_headers = [
            "시료번호",
            "이미지 순번",
            "파일명",
            "이미지 선택",
            "측정 순서",
            "사용 여부",
            "포인트명",
            "측정 그룹",
            "수치값",
            "단위",
            "상태",
            "신뢰도",
            "OCR 원문",
            "검출 방식",
            "비고",
            "x",
            "y",
            "width",
            "height",
            "열 키",
            "판독 상태",
        ]
        for col, heading in enumerate(detail_headers):
            detail.write_string(0, col, heading, header)
        row = 1
        for result in results:
            for detection in sorted(result.detections, key=lambda item: item.order):
                values: list[object] = [
                    result.sample_id,
                    result.image_index,
                    result.path.name,
                    "예" if result.selected else "아니오",
                    detection.order,
                    "예" if detection.included else "아니오",
                    detection.point_name,
                    measurement_group_label(detection.group_key),
                    detection.numeric_value if detection.numeric_value is not None else "",
                    detection.unit,
                    detection.status,
                    detection.confidence,
                    detection.raw_text,
                    detection.source_mode,
                    detection.note,
                    detection.box.x,
                    detection.box.y,
                    detection.box.w,
                    detection.box.h,
                    detection.column_key,
                ]
                state, why = state_of(result, detection)
                if state == "재확인" and position.get(id(result)) in changed:
                    values[10] = "재확인 필요 (원본 변경)"
                values.append(state + (f" · {why}" if why else ""))
                for col, value in enumerate(values):
                    fmt = warning if state not in ("승인", "제외") or detection.status not in ("정상", "제외") else normal
                    if isinstance(value, (int, float)) and not isinstance(value, bool):
                        if col == 8 and detection.value_text:
                            fmt = measurement_number_format(
                                detection.value_text, detection.status != "정상"
                            )
                        detail.write_number(row, col, value, fmt)
                    elif value == "":
                        detail.write_blank(row, col, None, fmt)
                    else:
                        detail.write_string(row, col, str(value), fmt)
                row += 1
        detail_widths = [
            15,
            11,
            30,
            11,
            11,
            11,
            18,
            12,
            14,
            10,
            15,
            11,
            30,
            22,
            45,
            9,
            9,
            9,
            9,
            12,
            34,
        ]
        for col, width in enumerate(detail_widths):
            detail.set_column(col, col, width)
        detail.freeze_panes(1, 0)
        detail.autofilter(0, 0, max(1, row - 1), len(detail_headers) - 1)
        detail.hide_gridlines(2)

        review = workbook.add_worksheet("검토 필요")
        review_headers = [
            "시료번호",
            "이미지 순번",
            "파일명",
            "측정 순서",
            "포인트명",
            "측정 그룹",
            "현재 수치",
            "단위",
            "상태",
            "사유",
            "OCR 원문",
        ]
        for col, heading in enumerate(review_headers):
            review.write_string(0, col, heading, header)
        review_row = 1
        for result in results:
            for detection in result.detections:
                state, why = state_of(result, detection)
                if state in ("승인", "제외"):
                    continue
                row_values = [
                    result.sample_id,
                    result.image_index,
                    result.path.name,
                    detection.order,
                    detection.point_name,
                    measurement_group_label(detection.group_key),
                    detection.value_text,
                    detection.unit,
                    state,
                    why,
                    detection.raw_text,
                ]
                for col, value in enumerate(row_values):
                    if isinstance(value, int):
                        review.write_number(review_row, col, value, warning)
                    elif value == "":
                        review.write_blank(review_row, col, None, warning)
                    else:
                        review.write_string(review_row, col, str(value), warning)
                review_row += 1
        for col, width in enumerate([15, 11, 30, 11, 18, 12, 14, 10, 15, 48, 32]):
            review.set_column(col, col, width)
        review.freeze_panes(1, 0)
        review.hide_gridlines(2)
        if compact:
            write_identity()
            return measurement_count, review_count, len(columns)

        info = workbook.add_worksheet("설정 정보")
        info.write_string(0, 0, "항목", header)
        info.write_string(0, 1, "내용", header)
        group_order = (
            list(template.group_order)
            if template and template.group_order
            else list(dict.fromkeys(column.group_key for column in columns))
        )
        metadata = [
            ("프로그램 버전", APP_VERSION),
            ("OCR", "RapidOCR 3.9.2 / PP-OCRv6 / ONNX Runtime CPU"),
            ("실행 방식", "로컬 처리; 이미지·OCR 결과 외부 전송 없음"),
            ("선택 이미지 수", str(len(selected))),
            ("측정값 수", str(measurement_count)),
            ("검토 필요 수 (재확인·미매칭 판독)", str(review_count)),
            ("원본 변경으로 재확인할 행", str(len(changed))),
            ("열 수", str(len(columns))),
            ("기준 이미지", template.reference_name if template else "미설정"),
            (
                "측정 그룹 순서",
                " → ".join(measurement_group_label(key) for key in group_order),
            ),
            ("생성시각(UTC)", datetime.now(timezone.utc).isoformat(timespec="seconds")),
        ]
        for row_index, (name, value) in enumerate(metadata, 1):
            info.write_string(row_index, 0, name, normal)
            info.write_string(row_index, 1, value, normal)
        info.set_column(0, 0, 24)
        info.set_column(1, 1, 70)
        info.hide_gridlines(2)
        write_identity()

    return measurement_count, review_count, len(columns)


def verify_xlsx(path: str | os.PathLike[str]) -> None:
    source = Path(path)
    try:
        with zipfile.ZipFile(source, "r") as archive:
            required = {
                "[Content_Types].xml",
                "xl/workbook.xml",
                "xl/worksheets/sheet1.xml",
                "xl/worksheets/sheet2.xml",
            }
            missing = required - set(archive.namelist())
            if missing:
                raise MeasurementError(f"XLSX 필수 파일 누락: {sorted(missing)}")
            bad_member = archive.testzip()
            if bad_member:
                raise MeasurementError(f"XLSX CRC 오류: {bad_member}")
            for name in archive.namelist():
                if name.endswith((".xml", ".rels")):
                    ElementTree.fromstring(archive.read(name))
            workbook = ElementTree.fromstring(archive.read("xl/workbook.xml"))
            tag = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}sheet"
            names = [node.attrib.get("name", "") for node in workbook.iter(tag)]
            full = ["측정 데이터", READING_SHEET, "전체 검출 목록", "검토 필요", "설정 정보", "원본 식별"]
            allowed = (full, [n for n in full if n != "설정 정보"])
            allowed += tuple([x[0], COLUMN_CHECK_SHEET, *x[1:]] for x in allowed)
            allowed += tuple([x[0], COMPARISON_SHEET, *x[1:]] for x in allowed)
            if names not in allowed:
                raise MeasurementError(f"시트 검증 실패: {names}")
    except zipfile.BadZipFile as exc:
        raise MeasurementError("올바른 XLSX 파일이 아닙니다.") from exc
    except ElementTree.ParseError as exc:
        raise MeasurementError(f"XLSX XML 오류: {exc}") from exc


def export_excel(
    results: Sequence[ImageScanResult],
    output_path: str | os.PathLike[str],
    *,
    template: MeasurementTemplate | None = None,
    overwrite: bool = False,
    compact: bool = True,
    image_cell: tuple[float, float] | None = None,
    criteria=None,
) -> ExportSummary:
    """criteria: 이 PC의 기준(tag_compare.CriteriaStore) — 비교표 시트·기록의 기준·판정. 없으면 숫자만."""
    destination = Path(output_path).expanduser()
    if destination.suffix.lower() != ".xlsx":
        destination = destination.with_suffix(".xlsx")
    destination = _check_output(destination, [r.path for r in results]).resolve()
    if destination.exists() and not overwrite:
        raise FileExistsError(f"이미 존재하는 파일입니다: {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary_name = tempfile.mkstemp(
        prefix=destination.stem + "_", suffix=".tmp.xlsx", dir=destination.parent
    )
    os.close(handle)
    temporary = Path(temporary_name)
    comparison = judge_by = None
    if any(getattr(r, "tag", "") for r in results):
        tc = _tag_compare()
        comparison = tc.compare(results, template)
        judge_by = tc.criteria_for(criteria)
        if not comparison.ready:              # 한쪽 태그만: 비교표 없음 (태그 없는 Excel과 같음)
            comparison = None
    try:
        measurement_count, review_count, column_count = _write_workbook(
            temporary, results, template, compact=compact, image_cell=image_cell,
            comparison=comparison, criteria=judge_by,
        )
        verify_xlsx(temporary)
        os.replace(temporary, destination)
    finally:
        if temporary.exists():
            temporary.unlink()
    record_path = None
    sha256 = file_sha256(destination)
    tc = _tag_compare()
    if comparison is not None:
        data = tc.record(comparison, results, judge_by, destination)
        data["excel_sha256"] = sha256
        record_path = tc.save_record(tc.record_folder(destination), data)
    else:
        tc.retire_record(destination)      # 이 Excel의 옛 비교표기록은 남기되 지금 결론이 아님으로
    selected_images = sum(result.selected and not result.error for result in results)
    return ExportSummary(
        output_path=destination,
        selected_images=selected_images,
        measurement_count=measurement_count,
        review_count=review_count,
        column_count=column_count,
        sha256=sha256,
        comparison_record=record_path,
    )
