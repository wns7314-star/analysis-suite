"""Read an everyday business workbook and work out its structure.

Handles what people actually put in Excel at work: title lines above the
header, merged header cells, total/subtotal rows, blank rows, numbers typed as
text ("1,234 EA"), percentages stored as fractions, dates in several spellings
and month-per-column tables (1월 | 2월 | …) which are turned into rows.
"""
from __future__ import annotations

import csv
import io
import math
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

from openpyxl import load_workbook

MEMO_HINTS = ("의견", "비고", "메모", "코멘트", "comment", "remark", "내용", "사유")
DATE, NUMBER, RATE, CATEGORY, IDENT, TEXT, SKIP = "날짜", "숫자", "비율", "범주", "식별자", "텍스트", "제외"
KINDS = (DATE, NUMBER, RATE, CATEGORY, IDENT, TEXT, SKIP)
SUM, MEAN = "합계", "평균"
SUMMARY_WORDS = {"합계", "총계", "소계", "누계", "총합", "평균", "계", "total", "subtotal", "sum", "average", "grand total"}
SUM_HINTS = ("수량", "금액", "매출", "매입", "생산", "판매", "출하", "입고", "출고", "건수", "개수", "인원", "비용", "원가",
             "재고", "불량수", "불량수량", "qty", "quantity", "amount", "count", "sales", "cost", "revenue", "시간(h)", "교육시간")
RATE_HINTS = ("률", "율", "rate", "ratio", "%", "점유", "비중", "수율", "yield")
ID_HINTS = ("번호", "코드", "id", "no", "사번", "순번", "code", "key")
MEAN_HINTS = ("단가", "가격", "price", "평균", "점수", "온도", "두께", "만족도", "평점")
SUM_UNITS = {"원", "천원", "만원", "백만원", "억원", "억", "개", "ea", "pcs", "건", "명", "대", "장", "set", "box", "h", "시간"}
DATE_HINTS = ("일자", "날짜", "일시", "date", "기간", "년월", "월", "주차", "입고일", "출고일", "작성일", "등록일")
NUMBER_RE = re.compile(r"^\(?([+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|[+-]?\.\d+)\)?\s*([%A-Za-z가-힣/()²³µ°.]*)$")
YEAR_MONTH = re.compile(r"^(\d{4})\s*[-./년]\s*(\d{1,2})\s*월?$")
FULL_DATE = re.compile(r"^(\d{2,4})\s*[-./년]\s*(\d{1,2})\s*[-./월]\s*(\d{1,2})\s*일?(?:[ T].*)?$")
MONTH_ONLY = re.compile(r"^(\d{1,2})\s*월$")
QUARTER = re.compile(r"^(?:(\d{4})\s*[-.년]?\s*)?(?:Q([1-4])|([1-4])\s*분기)$", re.I)
WEEK = re.compile(r"^(?:(\d{4})\s*[-.년]?\s*)?(?:W|wk)\s*(\d{1,2})$|^(\d{1,2})\s*주차$", re.I)
YEAR_ONLY = re.compile(r"^(\d{4})\s*년?$")


@dataclass
class Column:
    name: str
    kind: str
    values: list               # parsed: date / float / str / None
    raw: list                  # cell text as shown
    agg: str = MEAN            # how this column is summed up over groups (numbers)
    unit: str = ""
    note: str = ""             # why the kind was chosen
    bad: int = 0               # cells that did not fit the kind (text in a number column)
    auto: bool = True          # False once the user overrides

    @property
    def missing(self):
        return sum(v is None for v in self.values)

    @property
    def distinct(self):
        return len({v for v in self.values if v is not None})


@dataclass
class Dataset:
    path: Path
    sheet: str
    header_row: int            # 1-based
    columns: list
    rows: int
    notes: list = field(default_factory=list)
    skipped: list = field(default_factory=list)   # (row number, reason)
    reshaped: bool = False
    choices: dict = field(default_factory=dict)   # column -> values before the user's conditions (for the dialog)
    total_rows: int = 0                            # rows before the user's conditions

    def col(self, name):
        return next(c for c in self.columns if c.name == name)

    def of(self, *kinds):
        return [c for c in self.columns if c.kind in kinds]

    @property
    def signature(self):
        return self.sheet + "|" + "|".join(c.name for c in self.columns)


# ------------------------------------------------------------------ cells
def _cell_value(cell):
    v = cell.value
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.date() if (v.hour, v.minute, v.second) == (0, 0, 0) else v
    if isinstance(v, date):
        return v
    if isinstance(v, bool):
        return "예" if v else "아니오"
    if isinstance(v, (int, float)):
        fmt = cell.number_format or ""
        if "%" in fmt:
            return ("pct", v * 100)
        return v
    text = str(v).strip()
    return text or None


def read_grid(path: Path, sheet: str | None):
    """Return (rows of python values, horizontal merges) for one sheet or a CSV."""
    path = Path(path)
    if path.suffix.lower() in (".xlsx", ".xlsm"):
        big = path.stat().st_size > 25 * 1024 * 1024
        book = load_workbook(path, data_only=True, read_only=big)
        try:
            ws = book[sheet] if sheet else book.worksheets[0]
            rows = [[_cell_value(c) for c in row] for row in ws.iter_rows()]
            merges = []
            if not big:
                for block in ws.merged_cells.ranges:
                    if block.min_row == block.max_row:
                        merges.append((block.min_row - 1, block.min_col - 1, block.max_col))
            return rows, merges
        finally:
            book.close()
    if path.suffix.lower() == ".xls":
        raise ValueError("예전 Excel 형식(.xls)입니다. Excel에서 ‘다른 이름으로 저장 → .xlsx’ 후 다시 열어 주세요.")
    raw = path.read_bytes()
    for enc in (["utf-16"] if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else ["utf-8-sig", "cp949"]):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise ValueError("CSV 문자 인코딩을 읽을 수 없습니다. UTF-8 또는 CP949로 저장해 주세요.")
    try:
        dialect = csv.Sniffer().sniff(text[:10000], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    return [[(v.strip() or None) for v in row] for row in csv.reader(io.StringIO(text), dialect)], []


def sheet_names(path: Path):
    path = Path(path)
    if path.suffix.lower() not in (".xlsx", ".xlsm"):
        return [path.stem]
    book = load_workbook(path, read_only=True)
    try:
        return [ws.title for ws in book.worksheets if ws.sheet_state == "visible"]
    finally:
        book.close()


def best_sheet(path: Path):
    """The visible sheet with the largest filled block (most likely the data)."""
    names = sheet_names(path)
    if len(names) <= 1 or Path(path).suffix.lower() not in (".xlsx", ".xlsm"):
        return names[0] if names else None
    book = load_workbook(path, read_only=True, data_only=True)
    try:
        def filled(name):
            ws = book[name]
            return sum(1 for row in ws.iter_rows(max_row=400, values_only=True) for v in row if v not in (None, ""))
        return max(names, key=filled)
    finally:
        book.close()


# ----------------------------------------------------------------- parsing
def as_number(v):
    """(number, unit, is_percent) or None."""
    if isinstance(v, tuple) and v and v[0] == "pct":
        return float(v[1]), "%", True
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return (float(v), "", False) if math.isfinite(v) else None
    if not isinstance(v, str):
        return None
    m = NUMBER_RE.match(v.strip())
    if not m:
        return None
    try:
        n = float(m.group(1).replace(",", ""))
    except ValueError:
        return None
    if v.strip().startswith("(") and v.strip().endswith(")"):
        n = -n
    unit = m.group(2).strip()
    return n, unit, unit == "%"


def as_date(v):
    if isinstance(v, datetime):
        return v
    if isinstance(v, date):
        return v
    if not isinstance(v, str):
        return None
    s = v.strip()
    m = FULL_DATE.match(s)
    if m:
        y, mo, d = (int(x) for x in m.groups())
        y += 2000 if y < 100 else 0
        try:
            return date(y, mo, d)
        except ValueError:
            return None
    m = YEAR_MONTH.match(s)
    if m:
        y, mo = int(m.group(1)), int(m.group(2))
        return date(y, mo, 1) if 1 <= mo <= 12 else None
    return None


def period_label(text, year=None):
    """Header like '1월', '2026-03', 'Q2', '23주차', '2025년' -> (date, granularity) or None."""
    if not isinstance(text, str):
        if isinstance(text, (date, datetime)):
            return (text if isinstance(text, date) else text.date()), "일"
        return None
    s = text.strip()
    d = as_date(s)
    if d:
        return d, ("월" if YEAR_MONTH.match(s) else "일")
    m = MONTH_ONLY.match(s)
    if m and 1 <= int(m.group(1)) <= 12:
        return date(year or 2000, int(m.group(1)), 1), "월"
    m = QUARTER.match(s)
    if m:
        q = int(m.group(2) or m.group(3))
        return date(int(m.group(1) or year or 2000), 3 * q - 2, 1), "분기"
    m = WEEK.match(s)
    if m:
        y = int(m.group(1) or year or 2000)
        w = int(m.group(2) or m.group(3))
        return date.fromisocalendar(y, max(1, min(w, 52)), 1), "주"
    m = YEAR_ONLY.match(s)
    if m and 1990 <= int(m.group(1)) <= 2100:
        return date(int(m.group(1)), 1, 1), "년"
    return None


def _text(v):
    if v is None:
        return ""
    if isinstance(v, tuple):
        return f"{v[1]:g}%"
    if isinstance(v, float):
        return f"{v:g}"
    if isinstance(v, datetime):
        return v.strftime("%Y-%m-%d %H:%M")
    if isinstance(v, date):
        return v.isoformat()
    return str(v)


def is_summary(row):
    for v in row[:3]:
        if isinstance(v, str) and v.strip().casefold().replace(" ", "") in {w.replace(" ", "") for w in SUMMARY_WORDS}:
            return True
    return False


# ----------------------------------------------------------------- header
def header_row(rows):
    """Index of the header: a mostly-text row followed by rows of similar width with data."""
    best, best_score = 0, -1e9
    for i, row in enumerate(rows[:40]):
        cells = [v for v in row if v is not None]
        if len(cells) < 2:
            continue
        texts = sum(isinstance(v, str) and as_number(v) is None and as_date(v) is None for v in cells)
        periods = sum(period_label(v) is not None for v in cells)
        if texts + periods < len(cells) * 0.7:
            continue
        below = [r for r in rows[i + 1:i + 8] if sum(v is not None for v in r) >= 2]
        if not below:
            continue
        width = len(cells)
        fill = sum(min(sum(v is not None for v in r), width) for r in below) / (len(below) * width)
        numeric_below = sum(as_number(v) is not None or as_date(v) is not None
                            for r in below for v in r if v is not None)
        score = width * 1.0 + fill * 4 + numeric_below * 0.05 + len(set(map(str, cells))) * 0.2 - i * 0.05
        if score > best_score:
            best, best_score = i, score
    return best


# -------------------------------------------------------------- typing
def _hint(name, words):
    s = name.casefold().replace(" ", "")
    return any(w in s for w in words)


def classify(name, raw):
    """Decide a column's kind from its name and values.  Returns Column."""
    present = [v for v in raw if v is not None]
    n = len(present)
    col = Column(name, TEXT, [None] * len(raw), [_text(v) for v in raw])
    if not n:
        col.kind, col.note = SKIP, "값이 없는 열"
        return col
    dates = [as_date(v) for v in present]
    nums = [as_number(v) for v in present]
    date_share = sum(d is not None for d in dates) / n
    num_share = sum(x is not None for x in nums) / n
    distinct = len({_text(v) for v in present})
    if date_share >= 0.8 or (date_share >= 0.5 and _hint(name, DATE_HINTS)):
        col.kind, col.note = DATE, "날짜·기간 값"
        col.values = [as_date(v) for v in raw]
        col.bad = sum(v is not None and col.values[i] is None for i, v in enumerate(raw))
        return col
    typed_numbers = sum(isinstance(v, (int, float)) or isinstance(v, tuple) for v in present)
    worded = [as_number(v) for v in present if isinstance(v, str)]
    if (num_share >= 0.8 and typed_numbers < n * 0.5 and distinct <= 12 and distinct < n * 0.3
            and worded and all(x and x[1] and x[1] != "%" for x in worded if x)):
        # "14인치", "3층", "2호기": labels that start with a number.
        col.values = [_text(v) or None for v in raw]
        col.kind, col.note = CATEGORY, f"구분 값 {distinct}종 (숫자로 시작하는 이름)"
        return col
    if num_share >= 0.8:
        parsed = [as_number(v) for v in raw]
        col.values = [p[0] if p else None for p in parsed]
        col.bad = sum(v is not None and parsed[i] is None for i, v in enumerate(raw))
        units = Counter(p[1] for p in parsed if p and p[1])
        col.unit = units.most_common(1)[0][0] if units else ""
        unit_in_name = re.search(r"[\[(]([^()\[\]]+)[\])]\s*$", name)
        if not col.unit and unit_in_name and not re.search(r"[~\d]", unit_in_name.group(1)):
            col.unit = unit_in_name.group(1).strip()
        nums_only = [v for v in col.values if v is not None]
        integers = all(float(v).is_integer() for v in nums_only)
        if _hint(name, ID_HINTS) and integers and distinct >= 0.9 * n:
            col.kind, col.note = IDENT, "번호·코드 (계산하지 않음)"
            col.values = [_text(v) if v is not None else None for v in raw]
            return col
        if integers and distinct == n and n >= 10 and not _hint(name, SUM_HINTS) and sorted(nums_only) == list(range(int(min(nums_only)), int(min(nums_only)) + n)):
            col.kind, col.note = IDENT, "1씩 늘어나는 순번 (계산하지 않음)"
            col.values = [_text(v) if v is not None else None for v in raw]
            return col
        percent = any(p and p[2] for p in parsed) or col.unit == "%"
        if percent or _hint(name, RATE_HINTS):
            col.kind, col.agg, col.note = RATE, MEAN, "비율 (평균으로 묶음)"
            if col.unit == "" and percent:
                col.unit = "%"
            return col
        col.kind = NUMBER
        if _hint(name, MEAN_HINTS):
            col.agg, col.note = MEAN, "단가·평균형 값 (평균으로 묶음)"
        elif _hint(name, SUM_HINTS) or col.unit.casefold() in SUM_UNITS:
            col.agg, col.note = SUM, "수량·금액 (합계로 묶음)"
        else:
            col.agg, col.note = MEAN, "측정·점수 (평균으로 묶음)"
        if integers and distinct <= 7 and min(nums_only) >= 0 and max(nums_only) <= 10 and not _hint(name, SUM_HINTS):
            col.note = "점수·등급형 숫자 (평균으로 묶음)"
        return col
    texts = [_text(v) for v in raw]
    col.values = [t if t else None for t in texts]
    if n <= len(raw) * 0.1 and len(raw) >= 20:
        col.kind, col.note = TEXT, "대부분 빈 칸인 메모 (분석 제외)"
    elif _hint(name, MEMO_HINTS):
        col.kind, col.note = TEXT, "의견·메모 (분석 제외)"
    elif _hint(name, ID_HINTS) and distinct >= 0.8 * n:
        col.kind, col.note = IDENT, "번호·코드"
    elif distinct <= max(2, min(30, n * 0.5)):
        col.kind, col.note = CATEGORY, f"구분 값 {distinct}종"
    elif distinct >= 0.9 * n and n >= 10 and sum(len(t) for t in texts if t) / n <= 14:
        col.kind, col.note = IDENT, "행마다 다른 값 (이름·코드)"
    else:
        col.kind, col.note = TEXT, "자유 입력 문장 (분석 제외)"
    return col


def apply_kind(col, kind, raw=None):
    """Re-parse a column for a kind the user picked."""
    raw = raw if raw is not None else col.raw
    col.kind, col.auto = kind, False
    if kind == DATE:
        col.values = [as_date(v) if v else None for v in raw]
    elif kind in (NUMBER, RATE):
        parsed = [as_number(v) if v else None for v in raw]
        col.values = [p[0] if p else None for p in parsed]
        col.bad = sum(bool(v) and parsed[i] is None for i, v in enumerate(raw))
        col.agg = MEAN if kind == RATE else col.agg
    elif kind in (CATEGORY, IDENT, TEXT):
        col.values = [v if v else None for v in raw]
    col.note = "직접 지정"
    return col


# ------------------------------------------------------------------ load
def load(path, sheet=None, overrides=None, guide=None):
    """Read one sheet and return a Dataset with typed columns.

    guide (insight_guide.Guide) carries what the user stated: header row, column kinds,
    합계/평균, and the conditions that choose the rows to analyse.
    """
    path = Path(path)
    if guide is not None:
        overrides = {**guide.kinds, **(overrides or {})}
    sheet = sheet or best_sheet(path)
    rows, merges = read_grid(path, sheet)
    rows = [list(r) for r in rows]
    while rows and not any(v is not None for v in rows[-1]):
        rows.pop()
    if not rows:
        raise ValueError("시트가 비어 있습니다.")
    h = header_row(rows)
    if guide is not None and guide.header_row:
        if not 1 <= guide.header_row < len(rows):
            raise ValueError(f"머리글 행 {guide.header_row}은(는) 시트 범위(1~{len(rows) - 1}행) 밖입니다.")
        h = guide.header_row - 1
    head = list(rows[h])
    for i, left, right in merges:
        if i == h:
            head[left:right] = [head[left]] * (right - left)
    width = max(len(head), max((len(r) for r in rows[h + 1:]), default=0))
    head += [None] * (width - len(head))
    names, seen = [], Counter()
    for j, v in enumerate(head):
        base = _text(v).replace("\n", " ").strip() or f"열{j + 1}"
        seen[base] += 1
        names.append(base if seen[base] == 1 else f"{base} ({seen[base]})")
    ds = Dataset(path, sheet, h + 1, [], 0)
    if h:
        title = " ".join(_text(v) for r in rows[:h] for v in r if v is not None)[:80]
        if title:
            ds.notes.append(f"머리글은 {h + 1}행입니다. 위쪽 {h}줄(‘{title}’)은 제목으로 보고 제외했습니다.")
    body = []
    for n, row in enumerate(rows[h + 1:], h + 2):
        row = (row + [None] * width)[:width]
        if not any(v is not None for v in row):
            ds.skipped.append((n, "빈 행"))
            continue
        if is_summary(row):
            ds.skipped.append((n, "합계·소계 행"))
            continue
        if sum(v is not None for v in row) == 1 and isinstance(next(v for v in row if v is not None), str) and width > 3:
            ds.skipped.append((n, "구분 제목 행"))
            continue
        body.append(row)
    if not body:
        raise ValueError("머리글 아래에 데이터 행이 없습니다.")
    keep = [j for j in range(width) if any(r[j] is not None for r in body) or not names[j].startswith("열")]
    total_cols = [j for j in keep if names[j].replace(" ", "").casefold() in {"합계", "총계", "계", "total", "sum"}]
    if total_cols:
        ds.notes.append(f"‘{', '.join(names[j] for j in total_cols)}’ 열은 다른 열의 합계라 분석에서 뺐습니다.")
        keep = [j for j in keep if j not in total_cols]
    # Month/period-per-column tables -> long rows.
    periods = {j: period_label(names[j]) for j in keep}
    period_cols = [j for j, p in periods.items() if p]
    year = next((int(m.group(1)) for r in rows[:h + 1] for v in r if isinstance(v, str)
                 for m in [re.search(r"(20\d{2})\s*년", v)] if m), None)
    if len(period_cols) >= 3 and all(sum(as_number(r[j]) is not None for r in body) >= len(body) * 0.6 for j in period_cols):
        ds.reshaped = True
        id_cols = [j for j in keep if j not in period_cols]
        topic = re.sub(r"(월별|주별|일별|분기별|연도별|년도별|별)", "", ds.sheet or "").strip()
        value_name = topic if topic and not re.fullmatch(r"(sheet|시트)\s*\d*", topic, re.I) else "값"
        unit = re.search(r"단위\s*[:：]?\s*([^)\s,]+)", " ".join(_text(v) for r in rows[:h + 1] for v in r if v))
        if unit:
            value_name = f"{value_name} ({unit.group(1)})"
        long_rows = []
        for r in body:
            for j in period_cols:
                when = period_label(names[j], year)[0]
                long_rows.append([r[k] for k in id_cols] + [when, r[j]])
        grain = period_label(names[period_cols[0]], year)[1]
        ds.notes.append(f"기간이 열로 나열된 표({names[period_cols[0]]}~{names[period_cols[-1]]}, {len(period_cols)}개)를 "
                        f"‘기간·{value_name}’ 행 형태로 바꿔 분석했습니다.")
        if grain == "월" and year is None and any(MONTH_ONLY.match(names[j] or "") for j in period_cols):
            ds.notes.append("연도가 표에 없어 월만 기준으로 정렬했습니다.")
        col_names = [names[k] for k in id_cols] + ["기간", value_name]
        body = long_rows
        keep = list(range(len(col_names)))
        names = col_names
    ds.rows = len(body)
    overrides = overrides or {}
    for j in keep:
        raw = [r[j] for r in body]
        col = classify(names[j], raw)
        if names[j] in overrides and overrides[names[j]] in KINDS and overrides[names[j]] != col.kind:
            apply_kind(col, overrides[names[j]], [_text(v) or None if not isinstance(v, (int, float)) else v for v in raw])
        ds.columns.append(col)
    # Rates kept as fractions (0.012) while the name says % -> show as %.
    for col in ds.of(RATE):
        vals = [v for v in col.values if v is not None]
        if vals and col.unit != "%" and max(abs(v) for v in vals) <= 1.0 and ("%" in col.name or _hint(col.name, ("률", "율"))):
            col.values = [v * 100 if v is not None else None for v in col.values]
            col.unit = "%"
            ds.notes.append(f"‘{col.name}’은 0~1 사이 소수로 저장되어 있어 %로 바꿨습니다.")
    if guide is not None:
        for name, how in guide.agg.items():
            col = next((c for c in ds.columns if c.name == name), None)
            if col is not None and how in (SUM, MEAN) and col.kind in (NUMBER, RATE):
                col.agg = how
                col.note = (col.note + f" · {how}(직접 지정)").strip(" ·")
    ds.total_rows = ds.rows
    ds.choices = {c.name: sorted({r for r in c.raw if r}, key=_natural)[:300]
                  for c in ds.columns if c.kind in (CATEGORY, IDENT, TEXT) or c.distinct <= 30}
    if guide is not None and guide.filters:
        apply_filters(ds, guide.filters)
    bad = [(c.name, c.bad) for c in ds.columns if c.bad]
    for name, count in bad:
        ds.notes.append(f"‘{name}’에서 형식이 맞지 않는 칸 {count}개는 빈 칸으로 처리했습니다.")
    if ds.skipped:
        kinds = Counter(reason for _, reason in ds.skipped)
        ds.notes.append("제외한 행 · " + ", ".join(f"{k} {v}개" for k, v in kinds.items()))
    return ds


def _natural(text):
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", str(text))]


def apply_filters(ds, filters):
    """Keep only the rows that meet the user's conditions (포함/제외/이상/이하/기간)."""
    from insight_guide import AT_LEAST, AT_MOST, BETWEEN, IN, OUT, filter_text
    keep = [True] * ds.rows
    used = []
    for f in filters:
        col = next((c for c in ds.columns if c.name == f["col"]), None)
        if col is None:
            ds.notes.append(f"조건의 ‘{f['col']}’ 열을 이 시트에서 찾지 못해 그 조건은 쓰지 않았습니다.")
            continue
        op = f["op"]
        vals = [str(v).strip() for v in f.get("values", []) if str(v).strip()]
        if op in (IN, OUT):
            want = {v.casefold() for v in vals}
            match = [(col.raw[i] or "").strip().casefold() in want for i in range(ds.rows)]
            mask = match if op == IN else [not m for m in match]
        elif op in (AT_LEAST, AT_MOST):
            limit = as_number(vals[0]) if vals else None
            if limit is None:
                ds.notes.append(f"‘{col.name}’ 조건의 숫자를 읽지 못해 그 조건은 쓰지 않았습니다.")
                continue
            nums = col.values if col.kind in (NUMBER, RATE) else [
                (as_number(r) or (None,))[0] if r else None for r in col.raw]
            mask = [v is not None and (v >= limit[0] if op == AT_LEAST else v <= limit[0]) for v in nums]
        elif op == BETWEEN:
            start, end = [as_day(as_date(v)) if v else None for v in (vals + ["", ""])[:2]]
            if start is None and end is None:
                continue
            days = [as_day(v) for v in col.values] if col.kind == DATE else [as_day(as_date(r)) if r else None
                                                                             for r in col.raw]
            mask = [d is not None and (start is None or d >= start) and (end is None or d <= end) for d in days]
        else:
            continue
        keep = [a and b for a, b in zip(keep, mask)]
        used.append(filter_text(f))
    if not used:
        return
    n = sum(keep)
    if n == 0:
        raise ValueError("분석 조건에 맞는 행이 없습니다. ‘분석 조건’에서 대상 조건을 확인하세요.")
    for c in ds.columns:
        c.values = [v for v, k in zip(c.values, keep) if k]
        c.raw = [v for v, k in zip(c.raw, keep) if k]
        if c.kind in (NUMBER, RATE):
            c.bad = sum(1 for r, v in zip(c.raw, c.values) if r and v is None)
    ds.notes.insert(0, f"분석 조건 적용 · {'; '.join(used)} → 전체 {ds.rows:,}행 중 {n:,}행 분석")
    ds.rows = n


def duplicate_rows(ds):
    keys = Counter(tuple(c.raw[i] for c in ds.columns) for i in range(ds.rows))
    return sum(v - 1 for v in keys.values() if v > 1)


def date_span(ds):
    d = ds.of(DATE)
    if not d:
        return None
    vals = [v if isinstance(v, date) and not isinstance(v, datetime) else (v.date() if isinstance(v, datetime) else None)
            for v in d[0].values]
    vals = [v for v in vals if v]
    return (min(vals), max(vals)) if vals else None


def as_day(v):
    if isinstance(v, datetime):
        return v.date()
    return v if isinstance(v, date) else None


__all__ = [n for n in dir() if not n.startswith("_")] + ["timedelta"]
