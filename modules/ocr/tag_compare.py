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
import json
import os
import statistics
from dataclasses import dataclass, field
from pathlib import Path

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


def exact(value) -> str:
    """A criterion as the user gave it — never rounded (다츠 단계 4 검토: 27.499 shown and restored as 27.5 turned
    ‘기준 초과’ into ‘기준 이내’). 20.0 → '20', 27.499 → '27.499'."""
    text = repr(float(value))
    return text[:-2] if text.endswith(".0") else text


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


# ---------------------------------------------------------------- 단계 4: 기준 입력·판정 (시안 3절, 9절 3·4)
#
# 기준은 사용자가 그때그때 넣는다(고정값 없음). 두 방식:
#   허용 차이 ±  — 차이(불량 − 정상)의 크기가 허용 차이 안이면 ‘기준 이내’, 넘으면 ‘기준 초과 (+x 넘음)’
#   규격 하한/상한 — 이미지 한 장 한 장의 값이 범위 안(OK)인지 밖(NG)인지, 정상·불량 각각 장수
# 기준이 없으면 판정하지 않는다(숫자만). 색만으로 구분하지 않고 문구를 함께 쓴다.

OK_COLOR, OVER_COLOR, NONE_COLOR = "#1E7B34", "#C0392B", "#777777"
TOLERANCE, RANGE = "tolerance", "range"
NO_VALUE = "판정할 값 없음"


@dataclass(frozen=True)
class Criterion:
    kind: str
    tol: float | None = None
    low: float | None = None
    high: float | None = None

    @classmethod
    def tolerance(cls, value):
        return cls(TOLERANCE, tol=float(value))

    @classmethod
    def range(cls, low, high):
        return cls(RANGE, low=None if low is None else float(low), high=None if high is None else float(high))

    def describe(self) -> str:
        if self.kind == TOLERANCE:
            return f"±{exact(self.tol)}"
        if self.low is not None and self.high is not None:
            return f"{exact(self.low)}~{exact(self.high)}"
        return f"{exact(self.low)} 이상" if self.low is not None else f"{exact(self.high)} 이하"

    def to_json(self) -> dict:
        return {"kind": self.kind, "tol": self.tol, "low": self.low, "high": self.high}

    @classmethod
    def from_json(cls, data):
        try:
            if data.get("kind") == TOLERANCE and data.get("tol"):
                return cls.tolerance(data["tol"])
            if data.get("kind") == RANGE and (data.get("low") is not None or data.get("high") is not None):
                return cls.range(data.get("low"), data.get("high"))
        except (TypeError, ValueError, AttributeError):
            pass
        return None


@dataclass
class Judgement:
    level: str                     # 'ok' · 'over' · 'none'
    text: str
    color: str
    normal_ok: int = 0
    normal_ng: int = 0
    defect_ok: int = 0
    defect_ng: int = 0
    ng_rows: list = field(default_factory=list)


def _number(text):
    text = str(text if text is not None else "").strip().replace("±", "").replace("+-", "").replace(",", "")
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        raise ValueError("기준은 숫자로 적으세요") from None


def parse_criterion(mode, first="", second=""):
    """사용자가 적은 칸 → Criterion | None(비어 있음). 숫자가 아니거나 맞지 않으면 ValueError(그대로 화면에 보임)."""
    if mode == TOLERANCE:
        value = _number(first)
        if value is None:
            return None
        if value <= 0:
            raise ValueError("허용 차이는 0보다 큰 숫자로 적으세요")
        return Criterion.tolerance(value)
    low, high = _number(first), _number(second)
    if low is None and high is None:
        return None
    if low is not None and high is not None and low > high:
        raise ValueError("하한이 상한보다 큽니다 — 두 칸을 확인하세요")
    return Criterion.range(low, high)


def judge(item, criterion) -> Judgement:
    if criterion is None:
        return Judgement("none", "기준 없음 — 숫자만 표시", NONE_COLOR)
    if not item.units_ok:
        return Judgement("none", "단위가 섞여 판정하지 않았습니다", NONE_COLOR)
    if not item.normal.values and not item.defect.values:
        # every value is to be checked: there is nothing to judge — never ‘이내’ for zero images (다츠 단계 4 검토)
        return Judgement("none", NO_VALUE, NONE_COLOR)
    if criterion.kind == TOLERANCE:
        if item.diff is None:
            return Judgement("none", NO_VALUE, NONE_COLOR)
        size = abs(item.diff)
        if size <= criterion.tol * (1 + 1e-9):
            return Judgement("ok", "기준 이내", OK_COLOR)
        excess = (size - criterion.tol) * (1 if item.diff > 0 else -1)
        return Judgement("over", f"기준 초과 ({signed(excess)} 넘음)", OVER_COLOR)

    def inside(v):
        return ((criterion.low is None or v >= criterion.low - 1e-12) and
                (criterion.high is None or v <= criterion.high + 1e-12))

    counts = {}
    ng_rows = []
    for name, side in (("normal", item.normal), ("defect", item.defect)):
        ok = [i for i, v in side.values if inside(v)]
        ng = [i for i, v in side.values if not inside(v)]
        counts[name] = (len(ok), len(ng))
        ng_rows += ng
    (nok, nng), (dok, dng) = counts["normal"], counts["defect"]
    if ng_rows:
        text = f"규격 밖 {len(ng_rows)}장 — 정상 OK {nok} · NG {nng} / 불량 OK {dok} · NG {dng}"
        return Judgement("over", text, OVER_COLOR, nok, nng, dok, dng, ng_rows)
    return Judgement("ok", f"모두 규격 이내 — 정상 OK {nok} · 불량 OK {dok}", OK_COLOR, nok, nng, dok, dng)


def conclusion(item, criterion=None) -> str:
    """숫자 먼저, 기준이 있을 때만 판정을 뒤에: ‘… (+27.5, +26.8%) · 기준 ±20 초과’."""
    text = item.conclusion
    j = judge(item, criterion)
    if criterion is None or j.level == "none":
        return text
    if criterion.kind == TOLERANCE:
        return f"{text} · 기준 {criterion.describe()} {'이내' if j.level == 'ok' else '초과'}"
    ng = len(j.ng_rows)
    return f"{text} · 규격 {criterion.describe()} {'밖 %d장' % ng if ng else '이내'}"


class CriteriaStore:
    """지난 기준 — 이 PC 전체에서 항목명 + 단위별로 기억 (시안 9절 4). 지우면 다음에도 기준 없음."""

    def __init__(self, path):
        self.path = Path(path) if path else None
        self.data = {}
        if self.path is not None:
            try:
                raw = json.loads(self.path.read_text("utf-8"))
                if raw.get("schema") == 1 and isinstance(raw.get("criteria"), dict):
                    self.data = raw["criteria"]
            except (OSError, ValueError, AttributeError):
                self.data = {}

    @staticmethod
    def key(label, unit):
        return f"{label}|{unit}"

    def get(self, label, unit):
        saved = self.data.get(self.key(label, unit))
        return Criterion.from_json(saved) if saved else None

    def set(self, label, unit, criterion):
        key = self.key(label, unit)
        if criterion is None:
            self.data.pop(key, None)
        else:
            self.data[key] = criterion.to_json()
        if self.path is None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix(".tmp")
        temp.write_text(json.dumps({"schema": 1, "criteria": self.data}, ensure_ascii=False, indent=2), "utf-8")
        os.replace(temp, self.path)


def default_criteria_file():
    try:
        from suite.core import user_dir
        return user_dir() / "비교표_기준.json"
    except Exception:
        return None


# ---------------------------------------------------------------- 단계 5: Excel 비교표 시트 · 비교표기록.json (시안 5절)
#
# 화면 상세 표와 Excel 시트는 한 곳(table_rows)에서 나온다 — 화면 수치 = Excel 수치.
# Excel에는 화면에 보이는 자리수 그대로의 확정값(수식 아님)을 숫자 칸에 쓰고, 무엇을 빼고 계산했는지는 시트 아래 비고로.

SHEET = "정상·불량 비교표"
RECORD = "비교표기록.json"
TABLE_HEADS = ("항목", "단위", "정상 평균 (장)", "불량 평균 (장)", "차이 (불량−정상)", "변화율", "비고", "기준", "판정")
SHEET_HEADS = ("항목", "단위", "정상 평균", "정상 (장)", "불량 평균", "불량 (장)", "차이 (불량−정상)", "변화율 (%)",
               "비고", "기준", "판정")
PAIR_LABEL = "  └ 같은 패널 쌍"


def pct_text(value) -> str:
    return f"{value:+.1f}%" if value is not None else "—"


def criteria_for(store):
    """CriteriaStore(또는 get(label, unit)이 있는 것) → item → Criterion | None."""
    if store is None:
        return lambda item: None
    return lambda item: store.get(item.label, item.unit)


@dataclass
class TableRow:
    item: Item
    pair: bool = False

    def screen(self, criterion=None, with_judgement=True) -> tuple:
        """화면 상세 표 한 줄(9칸, 문자)."""
        item = self.item
        if self.pair:
            return (PAIR_LABEL, item.unit, "", "", signed(item.pair_diff), "", f"차이 평균 · {item.pairs}쌍", "", "")
        crit = criterion.describe() if criterion else ""
        judgement = judge(item, criterion).text if with_judgement else ""
        return (item.label, item.unit, f"{num(item.normal_mean)} ({item.normal.n})",
                f"{num(item.defect_mean)} ({item.defect.n})", signed(item.diff), pct_text(item.pct),
                item.note, crit, judgement)

    def sheet(self, criterion=None) -> list:
        """Excel 한 줄(11칸) — 숫자는 화면과 같은 자리수의 확정값, 없으면 빈 칸."""
        item = self.item

        def fixed(text):
            return None if text in ("—", "") else float(text)
        if self.pair:
            return [PAIR_LABEL, item.unit, None, None, None, None, fixed(signed(item.pair_diff)), None,
                    f"차이 평균 · {item.pairs}쌍", None, None]
        return [item.label, item.unit, fixed(num(item.normal_mean)), item.normal.n, fixed(num(item.defect_mean)),
                item.defect.n, fixed(signed(item.diff)), None if item.pct is None else round(item.pct, 1),
                item.note or None, criterion.describe() if criterion else None, judge(item, criterion).text]


def table_rows(result) -> list:
    rows = []
    for item in result.items:
        rows.append(TableRow(item))
        if item.pair_line:
            rows.append(TableRow(item, pair=True))
    return rows


def headline(result, criteria=None) -> str:
    """허브 요약 한 줄: 기준을 넘은 항목이 있으면 그 항목, 없으면 첫 항목의 결론 + 나머지 개수."""
    criteria = criteria or (lambda item: None)
    if not result.ready:
        return ""
    over = [i for i in result.items if judge(i, criteria(i)).level == "over"]
    lead = (over or result.items)[0]
    text = conclusion(lead, criteria(lead))
    if len(result.items) > 1:
        text += f" · 외 {len(result.items) - 1}개 항목"
        if over:
            text += f" · 기준 초과 {len(over)}개 항목"
    return text


def calculation_notes(result) -> list:
    """무엇을 빼고 계산했는지 — 다시 계산할 수 있게 (시안 5절)."""
    notes = ["숫자는 저장할 때의 확정값입니다(수식이 아닌 값). 화면 비교표와 같은 자리수로 적었습니다.",
             f"계산에 쓴 이미지: 정상 {result.normal_images}장 · 불량 {result.defect_images}장 "
             "(태그 없는 이미지 · 사용 안 함 이미지는 빼고)"]
    for item in result.items:
        parts = [f"정상 값 {item.normal.n}개 · 불량 값 {item.defect.n}개 사용"]
        excluded = item.normal.excluded + item.defect.excluded
        if excluded:
            parts.append(f"확인 필요 {excluded}개 제외(정상 {item.normal.excluded} · 불량 {item.defect.excluded})")
        if item.pairs:
            parts.append(f"같은 패널 쌍 {item.pairs}쌍")
        if not item.units_ok:
            parts.append("단위가 섞여 평균을 내지 않음")
        notes.append(f"{item.label}: " + " · ".join(parts))
    notes.append("차이 = 불량 평균 − 정상 평균, 변화율 = 차이 ÷ 정상 평균 × 100")
    return notes


def write_sheet(workbook, result, criteria=None) -> None:
    """xlsxwriter 통합문서에 비교표 시트 + 막대그래프(정상 vs 불량 평균). result.ready일 때만 부른다."""
    criteria = criteria or (lambda item: None)
    sheet = workbook.add_worksheet(SHEET)
    base = {"font_name": "맑은 고딕", "valign": "vcenter"}
    title = workbook.add_format({**base, "bold": True, "font_size": 14})
    bold = workbook.add_format({**base, "bold": True, "font_size": 11})
    muted = workbook.add_format({**base, "font_color": "#555555"})
    warn = workbook.add_format({**base, "font_color": "#B54708"})
    head = workbook.add_format({**base, "bold": True, "border": 1, "bg_color": "#D9EAF7", "align": "center",
                                "text_wrap": True})
    cell = workbook.add_format({**base, "border": 1})
    number = workbook.add_format({**base, "border": 1, "align": "right", "num_format": "General"})
    signed_fmt = workbook.add_format({**base, "border": 1, "align": "right", "num_format": "+General;-General;0"})
    pct_fmt = workbook.add_format({**base, "border": 1, "align": "right", "num_format": "+0.0;-0.0;0.0"})
    colors = {"ok": OK_COLOR, "over": OVER_COLOR, "none": NONE_COLOR}
    verdict = {k: workbook.add_format({**base, "border": 1, "bold": k != "none", "font_color": c})
               for k, c in colors.items()}

    r = 0
    sheet.write_string(r, 0, SHEET, title)
    r += 1
    sheet.write_string(r, 0, f"정상 {result.normal_images}장 · 불량 {result.defect_images}장 기준", muted)
    r += 2
    sheet.write_string(r, 0, "결론", bold)
    r += 1
    for item in result.items:
        sheet.write_string(r, 0, conclusion(item, criteria(item)), bold)
        r += 1
    r += 1
    table_top = r
    for c, text in enumerate(SHEET_HEADS):
        sheet.write_string(r, c, text, head)
    r += 1
    item_rows = []
    for row in table_rows(result):
        crit = None if row.pair else criteria(row.item)
        values = row.sheet(crit)
        for c, value in enumerate(values):
            if value is None:
                sheet.write_blank(r, c, None, cell)
            elif c in (2, 3, 4, 5):
                sheet.write_number(r, c, value, number)
            elif c == 6:
                sheet.write_number(r, c, value, signed_fmt)
            elif c == 7:
                sheet.write_number(r, c, value, pct_fmt)
            elif c == 10:
                sheet.write_string(r, c, value, verdict[judge(row.item, crit).level])
            else:
                sheet.write_string(r, c, str(value), cell)
        if not row.pair:
            item_rows.append((r, row.item))
        r += 1
    r += 1
    if result.badges:
        sheet.write_string(r, 0, "주의", bold)
        r += 1
        for text in result.badges:
            sheet.write_string(r, 0, text, warn)
            r += 1
        r += 1
    sheet.write_string(r, 0, "비고 (계산 방법)", bold)
    r += 1
    for text in calculation_notes(result):
        sheet.write_string(r, 0, text, muted)
        r += 1

    # 그래프 값: 항목별 정상·불량 평균을 표 오른쪽 한 덩어리로 (쌍 줄이 끼지 않게)
    g = len(SHEET_HEADS) + 1
    sheet.write_string(table_top, g, "그래프 값", head)
    sheet.write_string(table_top, g + 1, "정상 평균", head)
    sheet.write_string(table_top, g + 2, "불량 평균", head)
    for k, (row_at, item) in enumerate(item_rows):
        at = table_top + 1 + k
        sheet.write_string(at, g, f"{item.label} ({item.unit})" if item.unit else item.label, cell)
        for c, value in ((g + 1, item.normal_mean), (g + 2, item.defect_mean)):
            if value is None:
                sheet.write_blank(at, c, None, cell)
            else:
                sheet.write_number(at, c, float(num(value)), number)
    last = table_top + len(item_rows)
    chart = workbook.add_chart({"type": "column"})
    for c, name, color in ((g + 1, "정상 평균", "#2F6FB3"), (g + 2, "불량 평균", "#C0392B")):
        chart.add_series({"name": name, "categories": [SHEET, table_top + 1, g, last, g],
                          "values": [SHEET, table_top + 1, c, last, c],
                          "fill": {"color": color}, "border": {"color": color}, "data_labels": {"value": True}})
    chart.set_title({"name": "항목별 정상 vs 불량 평균", "name_font": {"name": "맑은 고딕", "size": 12}})
    chart.set_legend({"position": "bottom", "font": {"name": "맑은 고딕"}})
    chart.set_x_axis({"num_font": {"name": "맑은 고딕"}})
    chart.set_y_axis({"num_font": {"name": "맑은 고딕"}, "major_gridlines": {"visible": True,
                                                                             "line": {"color": "#EEEEEE"}}})
    chart.set_size({"width": 560, "height": 320})
    sheet.insert_chart(last + 2, g, chart)

    for c, width in enumerate((22, 7, 11, 8, 11, 8, 14, 10, 24, 14, 40)):
        sheet.set_column(c, c, width)
    sheet.set_column(g, g, 20)
    sheet.set_column(g + 1, g + 2, 11)
    sheet.hide_gridlines(2)
    sheet.set_landscape()
    sheet.fit_to_pages(1, 0)


def record(result, results, criteria=None, excel=None) -> dict:
    """비교표기록.json 내용: 태그·패널 번호·항목별 평균/차이/변화율·기준·판정·주의 배지·제외 개수·결론 문구."""
    import datetime
    criteria = criteria or (lambda item: None)
    used = [r for r in results if getattr(r, "selected", True) and not getattr(r, "error", "")
            and getattr(r, "tag", "") in (image_tags.NORMAL, image_tags.DEFECT)]
    items = []
    for item in result.items:
        crit = criteria(item)
        j = judge(item, crit)
        items.append({
            "label": item.label, "unit": item.unit, "units_ok": item.units_ok,
            "normal_mean": item.normal_mean, "normal_n": item.normal.n,
            "defect_mean": item.defect_mean, "defect_n": item.defect.n,
            "diff": item.diff, "pct": item.pct,
            "excluded": item.normal.excluded + item.defect.excluded,
            "excluded_normal": item.normal.excluded, "excluded_defect": item.defect.excluded,
            "pairs": item.pairs, "pair_diff": item.pair_diff, "note": item.note,
            "criterion": ({**crit.to_json(), "text": crit.describe()} if crit else None),
            "judgement": {"level": j.level, "text": j.text},
            "conclusion": conclusion(item, crit),
        })
    return {
        "schema": 1, "kind": "tag_table", "current": True,
        "saved_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "excel": str(excel) if excel else "",
        "excel_sha256": "",        # 저장한 Excel의 SHA-256 — 허브는 지금 Excel과 같을 때만 이 기록을 결론으로 쓴다
        "normal_images": result.normal_images, "defect_images": result.defect_images,
        "tags": [{"file": r.path.name, "tag": r.tag, "panel": getattr(r, "panel", "") or ""} for r in used],
        "items": items, "badges": list(result.badges),
        "representative": {side: str(results[i].path) for side, i in zip(("normal", "defect"), result.representative)
                           if i is not None},
        "conclusions": [x["conclusion"] for x in items],
        "headline": headline(result, criteria),
        "notes": calculation_notes(result),
    }


def save_record(folder, data) -> Path:
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / RECORD
    temp = folder / (RECORD + ".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf-8")
    os.replace(temp, path)
    return path


def retire_record(excel_path):
    """같은 Excel에 비교표 없이 다시 저장했을 때: 그 Excel의 옛 기록은 지우지 않고 ‘지난 기록’으로 표시
    (다츠 단계 5 검토 94번 — 허브가 옛 결론을 현재 결론처럼 보이던 문제). 표시한 기록 경로, 없으면 None."""
    import datetime
    path = record_folder(excel_path) / RECORD
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("current") is False:
        return None
    data["current"] = False
    data["retired"] = (f"같은 파일에 비교표 없이 다시 저장됨 "
                       f"({datetime.datetime.now().isoformat(sep=' ', timespec='minutes')}) — 지금 결론 아님")
    return save_record(path.parent, data)


def record_folder(excel_path) -> Path:
    """Excel 옆, Excel 이름의 폴더: 분석 건 results/ocr/ 에 저장하면 results/ocr/비교표_<이름>/비교표기록.json."""
    excel_path = Path(excel_path)
    return excel_path.parent / f"비교표_{excel_path.stem}"
