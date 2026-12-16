"""정상·불량 비교표 (도구 재편 단계 3, 시안 2026-12-14 3절).

[정상]/[불량] 태그를 단 이미지로 항목(측정표의 열)마다:
- 정상 평균 (n) · 불량 평균 (n) · 차이 (불량 − 정상) · 변화율 (차이 ÷ 정상 평균)
- 확인 필요 값(검토 필요 · 숫자 아님)은 평균에서 빼고 뺀 개수를 적는다
- 같은 패널 쌍(정상 1 + 불량 1)이 있으면 ‘같은 패널 쌍 차이 평균’을 보조 줄로 (어느 쪽이 정답인지 판정하지 않음)
- 주의 배지: 표본 적음(한쪽 3장 미만) · 쌍 포함 · 확인 필요 제외 · 장수 차이 큼 · 짝이 애매한 패널
- 퍼짐은 상자(사분위)가 겹치는지로 쉬운 말 한 줄. p값·신뢰구간 같은 판정은 하지 않는다.

열 배정은 Excel 저장과 같은 규칙(assign_export_columns)을 사본에 적용해 쓴다 — 화면 표와 Excel 열이 같은 항목이다.
"""
from __future__ import annotations

import copy
import statistics
from dataclasses import dataclass, field

import image_tags
from measurement_ocr_v2 import _column_units, assign_export_columns, changed_originals

SMALL = 3            # 한쪽이 이 장수 미만이면 표본 적음 (쥬드 결정 2026-12-14, 시안 9절 1)
UNBALANCED = 3       # 많은 쪽이 적은 쪽의 이 배 이상이면 장수 차이 큼
EMPTY = "이미지에 [정상]/[불량]을 표시하면 비교표가 자동으로 만들어집니다"


@dataclass
class Side:
    values: list = field(default_factory=list)     # (행, 값) — 그래프의 점 하나가 이미지 한 장
    excluded: int = 0                               # 확인 필요로 뺀 값

    @property
    def n(self) -> int:
        return len(self.values)

    @property
    def mean(self):
        return statistics.fmean(v for _i, v in self.values) if self.values else None

    def box(self):
        """(최소, 1사분위, 중앙값, 3사분위, 최대) — 값이 하나면 모두 같은 값."""
        data = sorted(v for _i, v in self.values)
        if not data:
            return None
        if len(data) == 1:
            return (data[0],) * 5
        q1, med, q3 = statistics.quantiles(data, n=4, method="inclusive")
        return data[0], q1, med, q3, data[-1]


@dataclass
class Item:
    key: str
    label: str
    unit: str
    normal: Side
    defect: Side
    units_ok: bool = True
    pair_values: list = field(default_factory=list)   # 같은 패널 쌍마다 불량 − 정상

    # the only means anything shows (conclusion, table, report): none when the units are mixed — an average of
    # 101 nm and 0.104 µm is not a number of either (다츠 단계 3 검토: the table showed ‘50.55 (2)’)
    @property
    def normal_mean(self):
        return self.normal.mean if self.units_ok else None

    @property
    def defect_mean(self):
        return self.defect.mean if self.units_ok else None

    @property
    def diff(self):
        if self.normal_mean is None or self.defect_mean is None:
            return None
        return self.defect.mean - self.normal.mean

    @property
    def pct(self):
        d = self.diff
        if d is None or not self.normal_mean:
            return None
        return d / self.normal.mean * 100

    @property
    def pairs(self) -> int:
        return len(self.pair_values)

    @property
    def pair_diff(self):
        return statistics.fmean(self.pair_values) if self.pair_values and self.units_ok else None

    @property
    def pair_line(self) -> str:
        if self.pair_diff is None:
            return ""
        return f"같은 패널 쌍 차이 평균 {signed(self.pair_diff)} ({self.pairs}쌍)"

    @property
    def note(self) -> str:
        n = self.normal.excluded + self.defect.excluded
        parts = ([] if self.units_ok else ["단위가 섞여 평균 없음"]) + ([f"확인 필요 {n}개 제외"] if n else [])
        return " · ".join(parts)

    @property
    def conclusion(self) -> str:
        """숫자 먼저: ‘높이 1: 정상 102.5 → 불량 130 nm (+27.5, +26.8%)’."""
        if not self.units_ok:
            return f"{self.label}: 단위가 섞여 있어 평균을 내지 않았습니다 — 측정표에서 단위를 확인하세요"
        if self.normal.mean is None or self.defect.mean is None:
            missing = "정상" if self.normal.mean is None else "불량"
            return f"{self.label}: {missing} 쪽에 쓸 수 있는 값이 없어 비교하지 않았습니다"
        pct = f", {self.pct:+.1f}%" if self.pct is not None else ""
        return (f"{self.label}: 정상 {num(self.normal_mean)} → 불량 {num(self.defect_mean)} {self.unit}"
                f" ({signed(self.diff)}{pct})").replace("  ", " ")

    @property
    def spread(self) -> str:
        """상자(1~3사분위)가 겹치는지로 쉬운 말 한 줄."""
        if not self.units_ok or self.normal.n < 2 or self.defect.n < 2:
            return "장수가 적어 퍼짐은 비교하지 않았어요"
        _a, n1, nm, n3, _b = self.normal.box()
        _c, d1, dm, d3, _d = self.defect.box()
        if d1 > n3 or n1 > d3:
            return "차이가 뚜렷해요"
        if not (d1 <= nm <= d3) and not (n1 <= dm <= n3):
            return "차이는 작아요"
        return "겹쳐서 뚜렷하지 않아요"


@dataclass
class Comparison:
    items: list
    normal_images: int
    defect_images: int
    badges: list
    representative: tuple = (None, None)      # (정상 행, 불량 행) — 대표 이미지 (같은 패널 쌍이 있으면 그 쌍)
    message: str = ""

    @property
    def ready(self) -> bool:
        return bool(self.items)


def num(value) -> str:
    return f"{value:.4g}" if value is not None else "—"


def signed(value) -> str:
    if value is None:
        return "—"
    text = f"{value:+.4g}"
    return "0" if text in ("+0", "-0") else text


def compare(results, template=None) -> Comparison:
    """results: 측정값 자동 읽기의 이미지 결과(태그·패널 번호 포함). 원본은 바꾸지 않는다."""
    copies = copy.deepcopy(list(results))
    used = [i for i, r in enumerate(copies) if getattr(r, "selected", True) and not getattr(r, "error", "")]
    normal_rows = [i for i in used if copies[i].tag == image_tags.NORMAL]
    defect_rows = [i for i in used if copies[i].tag == image_tags.DEFECT]
    if not normal_rows or not defect_rows:
        return Comparison([], len(normal_rows), len(defect_rows), [], message=EMPTY)

    selected = [copies[i] for i in used]
    changed = changed_originals(selected)            # 판독 뒤 원본이 바뀐 이미지는 빼고 (Excel과 같은 규칙)
    kept_rows = [i for k, i in enumerate(used) if k not in changed]
    kept = [copies[i] for i in kept_rows]
    columns = assign_export_columns(kept, template)
    units = _column_units(kept, columns)

    items = []
    for column in columns:
        unit, consistent = units.get(column.key, ("", True))
        item = Item(column.key, column.label, unit, Side(), Side(), units_ok=consistent)
        for i in kept_rows:
            r = copies[i]
            side = item.normal if r.tag == image_tags.NORMAL else item.defect if r.tag == image_tags.DEFECT else None
            if side is None:
                continue
            for d in r.included_detections:
                if d.column_key != column.key:
                    continue
                if d.review_required or d.numeric_value is None:
                    side.excluded += 1
                else:
                    side.values.append((i, d.numeric_value))
        if not (item.normal.values or item.defect.values or item.normal.excluded or item.defect.excluded):
            continue
        values = {side: dict(getattr(item, side).values) for side in ("normal", "defect")}
        for _panel, (ni, di) in image_tags.pairs(results).items():
            if ni in values["normal"] and di in values["defect"]:
                item.pair_values.append(values["defect"][di] - values["normal"][ni])
        items.append(item)

    # the sample is the images that gave a value: an image whose every value is to be checked is not counted
    n = len({i for item in items for i, _v in item.normal.values})
    d = len({i for item in items for i, _v in item.defect.values})
    badges = []
    if n < SMALL or d < SMALL:
        badges.append(f"⚠ 표본 적음: 정상 {n}장 · 불량 {d}장 — 경향 참고용입니다")
    pair_count = len(image_tags.pairs(results))
    if pair_count:
        badges.append(f"⚠ 같은 패널 쌍 {pair_count}쌍 포함 — 쌍 차이 평균도 함께 보세요")
    for warning in image_tags.warnings(results):
        badges.append("⚠ " + warning.replace(" — 번호를 확인하세요", " — 쌍 계산에서 뺐습니다"))
    excluded = sum(i.normal.excluded + i.defect.excluded for i in items)
    if excluded:
        badges.append(f"⚠ 확인 필요 값 {excluded}개를 빼고 계산했습니다")
    if min(n, d) and max(n, d) >= UNBALANCED * min(n, d) and max(n, d) > min(n, d) + 1:
        badges.append(f"⚠ 정상·불량 장수 차이가 큽니다 (정상 {n}장 · 불량 {d}장)")
    if changed:
        badges.append(f"⚠ 판독 뒤 원본이 바뀐 이미지 {len(changed)}장은 빼고 계산했습니다")

    pairs = image_tags.pairs(results)
    representative = next(iter(pairs.values())) if pairs else (normal_rows[0], defect_rows[0])
    return Comparison(items, n, d, badges, representative)
