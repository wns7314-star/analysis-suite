"""Run·TAT 트래커 단계 1: MES '일정' · 'TAT' 시트 읽기, 열 맞추기, 검증.  원본은 읽기만 한다.

    layout = find_layout(book)            제목 3행과 B~G / H~ 경계를 찾음 (못 찾으면 LayoutError에 무엇이 없는지)
    result = read(book, layout, ref)      LOT · TAT 기준 · 문제 목록(칸 주소 포함)

TAT 계산과 판정은 여기서 하지 않는다 (단계 2).
"""
import json
import re
import zipfile
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, time
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter
from openpyxl.utils.datetime import from_excel

FIELDS = ["최초투입시간", "조회대상 LOT", "상세목적", "PJT", "모델코드", "현공정번호"]
ALIASES = {"최초투입시간": ["최초투입일시", "최초투입일"], "조회대상 LOT": ["조회대상LOTID", "LOT", "LOTID"],
           "상세목적": [], "PJT": ["프로젝트"], "모델코드": ["모델"], "현공정번호": ["현재공정번호"]}
SHEET, TAT_SHEET = "일정", "TAT"
HEADER_SEARCH_ROWS = 30
START_NO, DONE_NO = "1000", "95000"                    # 투입일 = 1000 진행일, 완성 = 95000 진행 (쥬드님 확정, 작업방 #197~199 · #206)
BLANK_MARKS = {"-", "–", "—"}
ERROR, CHECK, INFO = "오류", "확인", "참고"          # 값을 못 씀 / 읽었지만 사람이 볼 것 / 알림


class ReadError(Exception):
    """파일이나 시트를 열 수 없음."""


class LayoutError(Exception):
    """제목 줄 · 열 위치를 자동으로 정하지 못함 → 사용자가 지정해야 함."""

    def __init__(self, message, sheet=None, found=None):
        super().__init__(message)
        self.sheet, self.found = sheet, found or {}


@dataclass
class Layout:
    sheet: str
    header_row: int                     # 제목 3행 중 첫 행
    data_row: int
    fields: dict                        # {항목: 열 번호}
    process_start: int
    process_end: int
    how: str = "자동"
    tat_sheet: str = TAT_SHEET
    tat_key: int = 2
    tat_value: int = 3


@dataclass
class Issue:
    sheet: str
    row: int
    col: int
    level: str
    kind: str
    message: str
    value: str = ""
    column: str = ""                    # 열 이름 (공정번호 공정명)

    @property
    def cell(self):
        return f"{get_column_letter(self.col)}{self.row}"


@dataclass
class Process:
    col: int
    no: str
    name: str
    layer: str


@dataclass
class Lot:
    row: int
    lot: str
    model: str
    purpose: str
    pjt: str
    first_in: datetime | None
    current: str
    dates: dict = field(default_factory=dict)       # {열 번호: datetime} 읽을 수 있고 기준 시각 이전인 진행일만
    target: float | None = None                     # 일
    start: datetime | None = None                   # 투입일 = 1000 진행일 (최초투입시간 열과 다를 수 있음)
    rework: list = field(default_factory=list)      # 뒤 공정보다 늦게 끝난 앞 공정 (열 번호)
    stale: list = field(default_factory=list)       # 앞 공정 재진행보다 먼저 끝난 기록 (열 번호)
    repeated: list = field(default_factory=list)    # 같은 공정번호 열에 날짜가 두 번 이상 (열 번호)
    returning: int | None = None                    # 현공정번호가 진행일이 가장 늦은 공정보다 앞 (열 번호)
    gaps: list = field(default_factory=list)        # 비어 있는 앞 공정 = 건너뛴 공정으로 봄 (열 번호)
    done: datetime | None = None                    # 95000 진행일.  그 뒤에 앞 공정이 다시 진행돼도 완성
    unusable: bool = False                          # 오류 칸이 있거나 같은 LOT의 다른 행과 충돌해 시간 계산에 쓰면 안 됨
    needs_check: bool = False


@dataclass
class Result:
    layout: Layout
    ref: datetime
    processes: list
    lots: list
    targets: dict
    issues: list
    input_rows: int
    duplicates: int
    counts: dict                                    # 진행일 칸: 전체 · 읽음 · 기준 시각 뒤 · 오류 · 빈칸 표시
    ref_text: str                                   # 사람에게 보일 기준

    def groups(self):
        """[[Lot, …], …] 실제 LOT 1건마다 원본 행 묶음 (첫 행 순서).  두 행 이상이면 서로 내용이 다른 충돌."""
        out = {}
        for lot in self.lots:                       # LOT 번호가 빈 행끼리는 같은 LOT인지 알 수 없어 묶지 않음
            out.setdefault((key(lot.lot), key(lot.model), key(lot.pjt)) if lot.lot else lot.row, []).append(lot)
        return list(out.values())


# ── 값 다루기 ─────────────────────────────────────────────────────────────────────────────────────
def text(v):
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return re.sub(r"\s+", " ", str(v)).strip()


def show(v):
    """사람에게 보일 원래 값: Excel에 월/일로만 보여도 연도와 시각까지.  시각이 없으면(00:00:00) 날짜만."""
    if isinstance(v, datetime):
        return v.strftime("%Y-%m-%d" if v.time() == time() else "%Y-%m-%d %H:%M:%S" if v.second else "%Y-%m-%d %H:%M")
    return text(v)


def key(v):
    return re.sub(r"\s+", "", text(v)).upper()


def is_blank(v):
    return text(v) == ""


KNOWN = {key(n): f for f, names in ALIASES.items() for n in [f, *names]}
_HALF = r"(AM|PM|오전|오후)?"
_TIME = rf"(?:\s*T?\s*{_HALF}\s*(\d{{1,2}}):(\d{{2}})(?::(\d{{2}})(?:\.\d+)?)?\s*{_HALF})?"
_YMD = re.compile(r"(\d{4}|\d{2})\s*([-./])\s*(\d{1,2})\s*\2\s*(\d{1,2})\.?" + _TIME, re.I)
_KOR = re.compile(r"(\d{4}|\d{2})\s*년\s*(\d{1,2})\s*월\s*(\d{1,2})\s*일" + _TIME, re.I)
_COMPACT = re.compile(r"(20\d{2})(\d{2})(\d{2})" + _TIME, re.I)
_NO_YEAR = re.compile(r"\d{1,2}\s*[-./월]\s*\d{1,2}\s*일?" + _TIME, re.I)
_YEAR_LAST = re.compile(r"\d{1,2}\s*[-./]\s*\d{1,2}\s*[-./]\s*\d{4}" + _TIME, re.I)


def hour24(before, hour, after):
    """오전/오후(AM/PM)가 붙은 시를 24시간으로.  맞지 않는 조합은 ValueError."""
    half, h = (before or after or "").upper(), int(hour or 0)
    if not half:
        return h
    pm = half in ("PM", "오후")
    if (before and after) or h > (23 if pm else 12) or (pm and h == 0):
        raise ValueError("오전/오후와 시가 맞지 않음")
    return h % 12 + 12 * pm if h <= 12 else h


def parse_date(v, epoch):
    """(datetime | None, 문제 종류 | None).  datetime이 없으면 오류, 둘 다 있으면 참고."""
    if isinstance(v, datetime):
        return v.replace(tzinfo=None), None
    if isinstance(v, date):
        return datetime(v.year, v.month, v.day), None
    if isinstance(v, bool) or isinstance(v, time):
        return None, "날짜가 아닌 값"
    if isinstance(v, (int, float)):
        if 36526 <= v < 73051:                                      # 2000 ~ 2099년의 Excel 날짜 번호
            return from_excel(v, epoch), "숫자로 저장된 날짜"
        m = _COMPACT.fullmatch(text(v))
        kind = "숫자로 저장된 날짜"
    else:
        s = text(v)
        m = _YMD.fullmatch(s)
        kind = "글자로 저장된 날짜"
        if m:
            m = (m[1], *m.groups()[2:])
        else:
            m = _KOR.fullmatch(s) or _COMPACT.fullmatch(s)
        if not m and _NO_YEAR.fullmatch(s):
            return None, "연도 없는 날짜"
        if not m and _YEAR_LAST.fullmatch(s):
            return None, "월·일 순서가 불분명한 날짜"
    if not m:
        return None, "날짜가 아닌 값"
    parts = m if isinstance(m, tuple) else m.groups()
    year = int(parts[0])
    if year < 100:
        year, kind = year + 2000, "두 자리 연도"
    try:
        half, hour, minute, second, tail = parts[3:]
        return datetime(year, int(parts[1]), int(parts[2]), hour24(half, hour, tail), int(minute or 0), int(second or 0)), kind
    except ValueError:
        return None, "없는 날짜"


FIX = {
    "연도 없는 날짜": "연도를 넣어 주세요 (예: 2026-12-09)",
    "월·일 순서가 불분명한 날짜": "연-월-일 순서로 바꿔 주세요",
    "날짜가 아닌 값": "날짜로 바꾸거나 비워 주세요",
    "없는 날짜": "달력에 없는 날짜이거나 없는 시각이에요",
    "글자로 저장된 날짜": "글자를 날짜로 바꿔 읽었어요",
    "숫자로 저장된 날짜": "숫자를 날짜로 바꿔 읽었어요",
    "두 자리 연도": "20○○년으로 읽었어요",
}


def before(a, b):
    """원본 칸 a가 원본 칸 b보다 먼저인지.  한쪽이라도 시각이 없으면(00:00) 날짜만 비교해서 같은 날은 '먼저'가 아님.

    기준 시각과 비교할 때는 쓰지 않는다: 기준 시각의 00:00은 '시각 없음'이 아니라 자정이다."""
    if a.time() == time() or b.time() == time():
        return a.date() < b.date()
    return a < b


# ── 파일 ─────────────────────────────────────────────────────────────────────────────────────────
class Sheet:
    def __init__(self, ws, formulas):
        self.name = ws.title
        # 서식만 있는 수많은 빈 칸을 훑지 않도록 실제로 있는 칸만 본다
        self.cells = {rc: c.value for rc, c in ws._cells.items() if c.value is not None}
        self.no_result = {rc for rc, c in formulas._cells.items() if c.data_type == "f" and rc not in self.cells}
        self.merged = [(m.min_row, m.min_col, m.max_row, m.max_col) for m in ws.merged_cells.ranges]
        self.hidden = {r for r, dim in ws.row_dimensions.items() if dim.hidden}
        self.max_row = max((r for r, _ in self.cells), default=0)
        self.max_col = max((c for _, c in [*self.cells, *self.no_result]), default=0)

    def get(self, r, c):
        return self.cells.get((r, c))

    def head(self, r, c):
        """제목용: 병합된 칸이면 병합 범위의 값."""
        if (r, c) in self.cells:
            return self.cells[r, c]
        for r1, c1, r2, c2 in self.merged:
            if r1 <= r <= r2 and c1 <= c <= c2:
                return self.cells.get((r1, c1))
        return None


class Book:
    def __init__(self, path):
        self.path = Path(path)
        if self.path.suffix.lower() not in (".xlsx", ".xlsm"):
            raise ReadError(f"{self.path.name}: xlsx · xlsm만 읽어요. Excel에서 'Excel 통합 문서(.xlsx)'로 저장해 주세요.")
        try:
            values, formulas = load_workbook(self.path, data_only=True), load_workbook(self.path)
        except FileNotFoundError:
            raise ReadError(f"파일이 없어요: {self.path}") from None
        except PermissionError:
            raise ReadError(f"{self.path.name}: 파일을 열 권한이 없거나 다른 프로그램이 잠갔어요.") from None
        except (zipfile.BadZipFile, KeyError, ValueError, OSError) as error:
            raise ReadError(f"{self.path.name}: Excel 파일로 열 수 없어요. 암호나 보안(DRM)이 걸렸거나 손상됐을 수 있어요. ({error})") from None
        self._take(values, formulas)

    @classmethod
    def from_workbook(cls, wb, name):
        """파일 없이 만든 표 (붙여넣기)."""
        book = cls.__new__(cls)
        book.path = Path(name)
        book._take(wb, wb)
        return book

    def _take(self, values, formulas):
        self.epoch = values.epoch
        self.sheets = {ws.title: Sheet(ws, formulas[ws.title]) for ws in values.worksheets}

    def sheet(self, name):
        for title, s in self.sheets.items():
            if key(title) == key(name):
                return s
        return None


# ── 열 맞추기 ─────────────────────────────────────────────────────────────────────────────────────
def header_fields(s, row):
    """row부터 세 행이 같은 이름인 열 → ({항목: 열}, 겹친 항목).  병합된 제목도 같은 값으로 본다."""
    found, twice = {}, []
    for c in range(1, s.max_col + 1):
        names = {key(s.head(r, c)) for r in range(row, row + 3)}
        if len(names) == 1 and (f := KNOWN.get(names.pop())):
            if f in found:
                twice.append(f)
            found.setdefault(f, c)
    return found, twice


def best_header(s):
    best = (0, {}, [])
    for row in range(1, min(s.max_row, HEADER_SEARCH_ROWS) + 1):
        found, twice = header_fields(s, row)
        if len(found) > len(best[1]):
            best = (row, found, twice)
    return best


def is_attribute_column(s, row, c):
    names = [key(s.head(r, c)) for r in range(row, row + 3)]
    return names[0] != "" and len(set(names)) == 1


def find_layout(book, sheet=None, header_row=None, data_row=None, fields=None, process_start=None,
                tat_sheet=None, tat_key=2, tat_value=3):
    """자동으로 찾고, 넘겨받은 값(사용자 지정)은 그대로 우선한다."""
    fields = dict(fields or {})
    unknown = [f for f in fields if f not in FIELDS]
    if unknown:
        raise LayoutError(f"모르는 항목 이름: {', '.join(unknown)} (쓸 수 있는 이름: {', '.join(FIELDS)})")
    manual = bool(sheet or header_row or data_row or fields or process_start)
    if sheet:
        s = book.sheet(sheet)
        if s is None:
            raise LayoutError(f"'{sheet}' 시트가 없어요. 있는 시트: {', '.join(book.sheets)}")
    else:
        s = book.sheet(SHEET)
        if s is None:
            full = [x for x in book.sheets.values() if len(best_header(x)[1]) == len(FIELDS)]
            if len(full) != 1:
                raise LayoutError(f"'{SHEET}' 시트가 없어요. 읽을 시트를 지정해 주세요. 있는 시트: {', '.join(book.sheets)}")
            s = full[0]
    if header_row:
        row, (found, twice) = header_row, header_fields(s, header_row)
    else:
        row, found, twice = best_header(s)
    twice = [f for f in twice if f not in fields]
    found = {**found, **fields}
    if not row:
        raise LayoutError(f"'{s.name}' 시트에서 제목 줄을 못 찾았어요. 제목 첫 행을 지정해 주세요.", s.name, found)
    missing = [f for f in FIELDS if f not in found]
    if missing:
        raise LayoutError(f"'{s.name}' 시트 {row}~{row + 2}행에서 못 찾은 항목: {', '.join(missing)}. 열을 지정해 주세요.", s.name, found)
    if twice:
        raise LayoutError(f"같은 제목이 두 번 있어요: {', '.join(twice)}. 어느 열인지 지정해 주세요.", s.name, found)
    if len(set(found.values())) != len(found):
        raise LayoutError("두 항목이 같은 열로 지정됐어요.", s.name, found)

    last = max(found.values())
    if process_start is None:
        mixed = [c for c in range(min(found.values()), last) if c not in found.values()
                 and not is_attribute_column(s, row, c) and any(not is_blank(s.head(r, c)) for r in range(row, row + 3))]
        if mixed:
            raise LayoutError(f"속성 열 사이에 공정처럼 보이는 열이 있어요: {', '.join(map(get_column_letter, mixed))}. "
                              "공정이 시작하는 열을 지정해 주세요.", s.name, found)
        process_start = next((c for c in range(last + 1, s.max_col + 1) if not is_attribute_column(s, row, c)
                              and not is_blank(s.head(row, c))), None)
        if process_start is None:
            raise LayoutError(f"{get_column_letter(last)}열 뒤에서 공정 열을 못 찾았어요. 공정이 시작하는 열을 지정해 주세요.", s.name, found)
    elif process_start <= last:
        raise LayoutError(f"공정 시작 열({get_column_letter(process_start)})이 속성 열({get_column_letter(last)})보다 뒤에 있어야 해요.",
                          s.name, found)
    if process_start > s.max_col:
        raise LayoutError(f"공정 시작 열({get_column_letter(process_start)}) 뒤에 값이 없어요.", s.name, found)
    data_row = data_row or row + 3
    if data_row < row + 3:
        raise LayoutError(f"데이터 시작 행({data_row})은 제목 세 행 다음({row + 3}행)부터여야 해요.", s.name, found)
    return Layout(s.name, row, data_row, {f: found[f] for f in FIELDS}, process_start, s.max_col,
                  "사용자 지정" if manual else "자동", tat_sheet or TAT_SHEET, tat_key, tat_value)


def preset_data(book, layout):
    """저장할 열 맞추기.  제목 글자도 함께 넣어, 다른 양식의 파일에 잘못 쓰이지 않게 한다 (데이터 값은 넣지 않음)."""
    s = book.sheet(layout.sheet)
    data = asdict(layout)
    data["titles"] = {f: [text(s.head(r, c)) for r in range(layout.header_row, layout.header_row + 3)] for f, c in layout.fields.items()}
    return data


def save_preset(book, layout, path):
    Path(path).write_text(json.dumps(preset_data(book, layout), ensure_ascii=False, indent=2), encoding="utf-8")


def load_preset(book, path, data=None):
    """저장한 열 맞추기를 이 파일에 적용.  제목이 다르면 LayoutError.  data: 아직 파일에 쓰지 못한 내용이 있으면 그것."""
    try:
        data = data or json.loads(Path(path).read_text(encoding="utf-8"))
        titles, columns, row = data["titles"], {f: int(data["fields"][f]) for f in FIELDS}, int(data["header_row"])
        options = {k: data[k] for k in ("sheet", "data_row", "process_start", "tat_sheet", "tat_key", "tat_value")}
        wanted = {f: list(titles[f]) for f in FIELDS}
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        raise LayoutError(f"열 맞추기 파일을 읽을 수 없어요: {Path(path).name} ({type(error).__name__}: {error})") from None
    s = book.sheet(options["sheet"])
    if s is None:
        raise LayoutError(f"저장한 열 맞추기의 '{options['sheet']}' 시트가 이 파일에 없어요.")
    wrong = [f"{get_column_letter(columns[f])}{row}({f})" for f in FIELDS
             if [text(s.head(r, columns[f])) for r in range(row, row + 3)] != wanted[f]]
    if wrong:
        raise LayoutError(f"저장한 열 맞추기와 제목이 달라요: {', '.join(wrong)}", s.name, columns)
    layout = find_layout(book, header_row=row, fields=columns, **options)
    layout.how = f"저장한 열 맞추기 ({Path(path).name})"
    return layout


# ── 읽기 · 검증 ───────────────────────────────────────────────────────────────────────────────────
def is_no(process, no):
    return key(process.no).lstrip("0") == no


def read_processes(s, layout, add):
    """공정 열 목록.  제목이 빈 열은 데이터가 있으면 오류."""
    row, out = layout.header_row, []
    used = {c for (r, c) in s.cells if r >= layout.data_row}
    for c in range(layout.process_start, layout.process_end + 1):
        no, name, layer = (text(s.head(r, c)) for r in range(row, row + 3))
        if not (no or name or layer):
            if c in used:
                add(row, c, ERROR, "제목 없는 열", "공정번호 · 공정명 · Layer가 모두 비어 있어서 이 열의 값은 읽지 않았어요")
            continue
        if is_attribute_column(s, row, c):
            add(row, c, INFO, "공정이 아닌 열", "세 행 제목이 모두 같아서 공정으로 보지 않았어요", no)
            continue
        if not no:
            add(row, c, ERROR, "공정번호 없음", "공정번호가 없어서 이 열의 값은 읽지 않았어요", name)
            continue
        for r, v, label in ((row + 1, name, "공정명"), (row + 2, layer, "Layer")):
            if not v:
                add(r, c, CHECK, f"{label} 없음", f"공정 {no}의 {label} 칸이 비어 있어요")
        same = [p for p in out if key(p.no) == key(no)]
        if same:
            add(row, c, CHECK, "같은 공정번호 열", f"{get_column_letter(same[0].col)}열과 공정번호가 같아요. 재작업은 같은 칸에 덮인다고 들어서, 왜 열이 둘인지 확인이 필요해요 (둘 다 읽음)", no)
        out.append(Process(c, no, name, layer))
    if not any(is_no(p, START_NO) for p in out):
        add(row, layout.process_start, ERROR, "투입 공정 없음", f"공정번호 {START_NO} 열이 없어서 투입일을 알 수 없어요. 모든 LOT의 TAT를 계산할 수 없어요")
    if not any(is_no(p, DONE_NO) for p in out):
        add(row, layout.process_start, CHECK, "완성 공정 없음", f"공정번호 {DONE_NO} 열이 없어서 어느 LOT도 완성으로 보지 않았어요")
    numbers = [(p, int(p.no)) for p in out if p.no.isdigit()]
    for (_, a), (p, b) in zip(numbers, numbers[1:]):
        if b < a and not any(q.no == p.no and q.col < p.col for q in out):
            add(row, p.col, CHECK, "공정번호 순서", f"앞 열({a})보다 번호가 작아요. 공정 순서는 번호가 아니라 열 순서로 봤어요", p.no)
    return out


def squash(v):
    return re.sub(r"[\s&_\-/+|,·]+", "", text(v)).upper()


def read_targets(book, layout, add):
    """TAT 시트 → {정리한 키: (일수, 행)}.  서로 다른 기준이 겹친 키는 값을 None으로 둔다."""
    s = book.sheet(layout.tat_sheet)
    if s is None:
        add(1, 1, ERROR, "TAT 시트 없음", f"'{layout.tat_sheet}' 시트가 없어서 목표를 못 읽었어요", sheet=layout.tat_sheet)
        return {}
    out, started, kc, vc = {}, False, layout.tat_key, layout.tat_value
    for r in range(1, max([s.max_row] + [r for r, _ in s.no_result]) + 1):
        name, v = text(s.get(r, kc)), s.get(r, vc)
        lost = next((c for c in (kc, vc) if (r, c) in s.no_result), None)
        if lost:
            add(r, lost, ERROR, "수식 결과 없음", "수식의 계산 결과가 파일에 없어요. Excel에서 열어 다시 저장해 주세요", sheet=s.name)
            started = True
            continue
        if not name and is_blank(v):
            continue
        m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(일|days?|d|시간|hours?|hrs?|hr|h)?", text(v), re.I)
        if isinstance(v, (bool, datetime, date, time)):
            m = None
        if not started and not m and not re.search(r"\d", text(v)):
            continue                                                    # 안내문 · 제목 줄
        started = True
        if not name:
            add(r, kc, ERROR, "TAT 키 없음", "모델코드&상세목적이 비어 있어요", sheet=s.name)
        elif not m or float(m[1]) <= 0:
            add(r, vc, ERROR, "TAT 기준이 숫자가 아님", f"'{name}'의 기준을 읽을 수 없어요", text(v), s.name)
        else:
            if m[2] and m[2][0] not in "일dD":
                add(r, vc, ERROR, "TAT 기준 단위가 일이 아님", f"'{name}'의 기준이 시간으로 적혀 있어서 쓰지 않았어요. 일 단위로 적어 주세요", text(v), s.name)
                continue
            k = squash(name)
            old = out.get(k)
            if old is None:
                out[k] = (float(m[1]), r)
            elif old[0] == float(m[1]):
                add(r, kc, INFO, "같은 TAT 기준 반복", f"{old[1]}행과 같은 기준이에요", name, s.name)
            else:
                add(r, kc, ERROR, "TAT 기준이 서로 다름", f"{old[1]}행과 키는 같은데 기준이 달라서 이 목표는 쓰지 않아요", name, s.name)
                out[k] = (None, old[1])
    if not out:
        add(1, kc, ERROR, "TAT 기준 없음", "TAT 시트에서 읽은 기준이 하나도 없어요", sheet=s.name)
    return out


def check_order(lot, processes, blank, unread, add):
    """재작업(진행일 역행) · 현공정번호 대조 · 건너뛴 공정 · 완성.

    현공정번호 = 마지막으로 끝낸 공정.  재작업하면 앞 공정 칸이 새 날짜로 덮인다.  unread: 값은 있지만 쓰지 않은 열."""
    index = {p.col: i for i, p in enumerate(processes)}
    order = [p.col for p in processes]
    label = {p.col: p.no for p in processes}
    dated = sorted(lot.dates, key=index.get)
    # 시각이 있는 칸과 없는 칸이 섞이면 날짜만 비교 (비교 규칙이 칸마다 달라지지 않게)
    whole = all(v.time() != time() for v in lot.dates.values())
    when = {c: v if whole else v.date() for c, v in lot.dates.items()}
    lot.rework = [c for i, c in enumerate(dated) if any(when[k] < when[c] for k in dated[i + 1:])]
    lot.stale = [c for i, c in enumerate(dated) if any(when[k] > when[c] for k in dated[:i])]
    names = lambda cols: ", ".join(label[c] for c in cols)

    visits = {}
    for c in dated:
        visits.setdefault(key(label[c]), []).append(c)
    lot.repeated = [c for cols in visits.values() for c in cols[1:]]

    latest = max(dated, key=lambda c: (when[c], index[c])) if dated else None
    matches = [c for c in order if key(label[c]) == key(lot.current)]
    if not matches and lot.current:                                     # 0100 ↔ 100
        matches = [c for c in order if key(label[c]).lstrip("0") == key(lot.current).lstrip("0")]
    at = index[latest] if latest is not None else -1
    fits = latest in matches
    known = fits or any(c in unread for c in matches)                   # 그 칸은 이미 문제로 표시됨
    if lot.current and not matches:
        add(lot.row, None, CHECK, "모르는 현공정번호", "공정 열에 없는 번호예요", lot.current)
    elif matches and not known and max(index[c] for c in matches) < at:
        lot.returning = matches[-1]
        add(lot.row, None, CHECK, "현공정번호 역행", f"진행일이 가장 늦은 공정은 {label[latest]}인데 현공정번호(마지막으로 끝낸 공정)는 그보다 앞이에요. "
            "재작업으로 돌아갔는지 확인해 주세요", lot.current)
    elif matches and not known:
        add(lot.row, None, CHECK, "현공정번호 불일치", f"진행일이 가장 늦은 공정({label[latest] if dated else '없음'})과 달라요. "
            "현공정번호는 마지막으로 끝낸 공정이어야 해요", lot.current)

    finals = [p.col for p in processes if is_no(p, DONE_NO) and p.col in lot.dates]
    if finals:                                                          # 그 뒤에 앞 공정이 다시 진행돼도 완성 (작업방 #206)
        lot.done = lot.dates[finals[-1]]
        began = next((p.col for p in processes if is_no(p, START_NO) and p.col in lot.dates), None)
        if began is not None and when[finals[-1]] < when[began]:
            add(lot.row, began, ERROR, "투입일이 완성일보다 늦음", f"{DONE_NO}번 진행 뒤에 {START_NO}번이 다시 진행돼 원래 투입일이 덮인 것 같아요. TAT를 계산할 수 없어요", show(lot.dates[began]))

    if lot.rework:
        c = lot.rework[0]
        first = any(is_no(p, START_NO) and p.col in lot.rework for p in processes)
        why = "현공정번호와도 맞아요" if fits else "현공정번호로는 확인되지 않아요. 날짜 입력 오류일 수도 있어요"
        why += f". {START_NO}번도 다시 진행돼서 원래 투입일이 덮였을 수 있어요" if first else ""
        why += f". {DONE_NO}번이 진행돼서 완성으로 봤어요" if finals and finals[-1] in lot.stale else ""
        add(lot.row, c, CHECK, "재작업 후보", f"{names(lot.rework)}의 진행일이 뒤 공정 {names(lot.stale)}보다 늦어요. {why}", show(lot.dates[c]))
    for c in lot.repeated:
        add(lot.row, c, CHECK, "같은 공정 두 번 진행", f"공정 {label[c]}에 진행일이 두 번 있어요 (재작업 후보)", show(lot.dates[c]))
    end = index[dated[-1]] if dated else 0
    lot.gaps = [c for c in order[:end] if c not in lot.dates and c in blank and key(label[c]) not in visits
                and not is_no(processes[index[c]], START_NO)]
    if lot.gaps:                                                        # LOT마다 한 줄만 (공정이 많으면 목록이 묻히므로)
        few = names(lot.gaps[:5]) + (" 등" if len(lot.gaps) > 5 else "")
        add(lot.row, lot.gaps[0], INFO, "건너뛴 공정", f"뒤 공정이 진행돼서 비어 있는 {len(lot.gaps)}개 공정({few})은 건너뛴 것으로 봤어요")


def attach_targets(lots, targets, add):
    """목표 붙이기.  겹치는 키를 모든 LOT에서 먼저 모은 뒤 붙인다 (행 순서에 따라 목표가 달라지지 않게)."""
    pairs = {}
    named = [(lot, squash(lot.model + lot.purpose)) for lot in lots if lot.model and lot.purpose]
    for lot, k in named:
        pairs.setdefault(k, set()).add((key(lot.model), key(lot.purpose)))
    for lot, k in named:
        value = targets.get(k, (None, 0))[0]
        if len(pairs[k]) > 1:
            add(lot, ERROR, "TAT 키가 겹침", "다른 모델코드 · 상세목적 조합과 이어 붙인 글자가 같아서 목표를 정할 수 없어요", lot.model + lot.purpose)
            lot.needs_check = True
        elif value is None:
            add(lot, CHECK, "TAT 기준 없음", f"TAT 시트에 쓸 수 있는 '{lot.model}{lot.purpose}' 기준이 없어요", lot.model)
            lot.needs_check = True
        else:
            lot.target = value


def read(book, layout, ref=None):
    """ref: datetime이면 자정(00:00)도 그 시각 그대로, date(날짜만)면 그날 끝까지, 없으면 지금."""
    ref = ref or datetime.now().replace(second=0, microsecond=0)
    if isinstance(ref, datetime):
        ref_text = f"기준 시각 {ref:%Y-%m-%d %H:%M}" + (f":{ref:%S}" if ref.second else "")
    else:
        ref_text = f"기준일 {ref:%Y-%m-%d} (그날 끝까지)"
        ref = datetime.combine(ref, time.max)
    s = book.sheet(layout.sheet)
    issues, titles = [], {c: f for f, c in layout.fields.items()}

    def add(row, col, level, kind, message, value="", sheet=None):
        name = titles.get(col, "") if sheet is None else ""
        issues.append(Issue(sheet or s.name, row, col, level, kind, message, value, name))

    if key(layout.sheet) != key(SHEET) and layout.how == "자동":
        add(layout.header_row, 1, INFO, "다른 시트 사용", f"'{SHEET}' 시트가 없어서 제목이 맞는 '{layout.sheet}' 시트를 읽었어요")
    processes = read_processes(s, layout, add)
    if not processes:
        raise LayoutError("읽을 수 있는 공정 열이 없어요. 공정이 시작하는 열을 확인해 주세요.", s.name, layout.fields)
    titles.update({p.col: f"{p.no} {p.name}".strip() for p in processes})
    for i in issues:
        i.column = i.column or (titles.get(i.col, "") if i.sheet == s.name else "")
    for c in range(1, layout.process_start):
        if c not in titles and any((r, c) in s.cells for r in range(layout.data_row, s.max_row + 1)):
            add(layout.header_row, c, INFO, "읽지 않은 열", "여섯 항목에 없는 열이라 읽지 않았어요", text(s.head(layout.header_row, c)))
    targets = read_targets(book, layout, add)
    for r1, c1, r2, c2 in s.merged:
        if r2 >= layout.data_row:
            add(max(r1, layout.data_row), c1, ERROR, "병합된 칸", f"{get_column_letter(c1)}{r1}:{get_column_letter(c2)}{r2} 병합 — 첫 칸 값만 읽혀요. 병합을 풀어 주세요")

    F, cols = layout.fields, [*layout.fields.values(), *(p.col for p in processes)]
    lots, seen, by_lot = [], {}, {}
    counts = dict.fromkeys(("전체", "읽음", "기준 시각 뒤", "오류", "빈칸 표시"), 0)
    rows = duplicates = hidden = 0
    lost = {}
    for r, c in s.no_result:
        lost.setdefault(r, set()).add(c)
    for r in range(layout.data_row, max([s.max_row, *lost]) + 1):
        raw = tuple(s.get(r, c) for c in cols)
        no_result = lost.get(r, set()) & set(cols)
        if all(is_blank(v) for v in raw) and not no_result:
            continue
        if KNOWN.get(key(s.get(r, F["조회대상 LOT"]))) == "조회대상 LOT":
            add(r, F["조회대상 LOT"], CHECK, "제목 줄 반복", "데이터 안에 제목이 다시 나와서 이 행은 건너뛰었어요")
            continue
        rows += 1
        hidden += r in s.hidden
        same = tuple(text(v) for v in raw)
        if same in seen and not no_result:
            duplicates += 1
            add(r, F["조회대상 LOT"], INFO, "똑같은 행", f"{seen[same]}행과 모든 값이 같아서 한 번만 셌어요", text(s.get(r, F["조회대상 LOT"])))
            continue
        seen.setdefault(same, r)

        start = len(issues)
        val = {f: text(s.get(r, c)) for f, c in F.items()}
        for c in sorted(no_result):
            add(r, c, ERROR, "수식 결과 없음", "수식의 계산 결과가 파일에 없어요. Excel에서 열어 다시 저장해 주세요")
        for f in FIELDS:
            if f == "현공정번호" and all(is_blank(v) for v in raw[len(F):]):
                continue                                                # 아직 끝낸 공정이 없으면 비어 있는 게 맞음
            if not val[f] and F[f] not in no_result:
                level = ERROR if f in ("조회대상 LOT", "모델코드") else CHECK
                add(r, F[f], level, "빈 필수 칸" if level == ERROR else "빈 칸", f"{f} 칸이 비어 있어요")

        first = None
        if val["최초투입시간"]:
            first, kind = parse_date(s.get(r, F["최초투입시간"]), book.epoch)
            if kind:
                add(r, F["최초투입시간"], INFO if first else ERROR, kind, FIX[kind], show(s.get(r, F["최초투입시간"])))
            if first and first > ref:
                add(r, F["최초투입시간"], ERROR, "기준 시각 뒤 투입", f"{ref_text}보다 늦어요", show(s.get(r, F["최초투입시간"])))
                first = None
        lot = Lot(r, val["조회대상 LOT"], val["모델코드"], val["상세목적"], val["PJT"], first, val["현공정번호"])

        blank, unread = set(), set()
        starts = [p.col for p in processes if is_no(p, START_NO)]
        # 투입보다 빠른지 볼 기준: 최초투입시간과 1000 진행일 중 이른 쪽
        begun = [w for w in (parse_date(s.get(r, c), book.epoch)[0] for c in starts) if w]
        floor = min([first, *begun]) if first else None
        for p in processes:
            v = s.get(r, p.col)
            if is_blank(v):
                if p.col not in no_result:
                    blank.add(p.col)
                continue
            counts["전체"] += 1
            if text(v) in BLANK_MARKS:
                counts["빈칸 표시"] += 1
                blank.add(p.col)
                add(r, p.col, INFO, "빈칸 표시", "진행일 없음으로 읽었어요", text(v))
                continue
            when, kind = parse_date(v, book.epoch)
            if when is None:
                counts["오류"] += 1
                add(r, p.col, ERROR, kind, FIX[kind], show(v))
            elif floor and before(when, floor):
                counts["오류"] += 1
                add(r, p.col, ERROR, "투입보다 빠른 날짜", f"투입({show(floor)})보다 빨라서 쓰지 않았어요", show(v))
            elif when > ref:
                counts["기준 시각 뒤"] += 1
                add(r, p.col, CHECK, "기준 시각 뒤 날짜", f"{ref_text} 뒤라서 아직 진행 안 된 것으로 봤어요 (예정일인지 확인)", show(v))
            else:
                counts["읽음"] += 1
                lot.dates[p.col] = when
                if kind:
                    add(r, p.col, INFO, kind, FIX[kind], show(v))
            if p.col not in lot.dates:
                unread.add(p.col)
            elif p.col in starts and first and before(when, first):
                add(r, p.col, CHECK, "최초투입시간보다 빠른 투입일", f"최초투입시간({show(first)})보다 빨라요. TAT는 {START_NO}번 진행일로 계산해요", show(v))
        lot.start = next((lot.dates[c] for c in starts if c in lot.dates), None)
        if lot.dates and lot.start is None and starts and starts[0] in blank:
            add(r, starts[0], ERROR, "투입일 없음", f"뒤 공정은 진행됐는데 {START_NO}번 진행일이 비어 있어서 TAT를 계산할 수 없어요")

        check_order(lot, processes, blank, unread | no_result,
                    lambda row, col, *rest: add(row, F["현공정번호"] if col is None else col, *rest))

        if lot.lot:
            others = by_lot.setdefault(key(lot.lot), [])
            twins = [o for o in others if (key(o.model), key(o.pjt)) == (key(lot.model), key(lot.pjt))]
            if twins:
                add(r, F["조회대상 LOT"], CHECK, "같은 LOT 여러 행", f"{twins[0].row}행과 같은 LOT인데 내용이 달라요. 어느 행이 맞는지 정해질 때까지 두 행 모두 계산하지 않아요", lot.lot)
            elif others:
                add(r, F["조회대상 LOT"], INFO, "다른 모델의 같은 LOT", f"{others[0].row}행과 LOT 번호는 같지만 모델 · PJT가 달라서 따로 셌어요", lot.lot)
            others.append(lot)
        mine = [i for i in issues[start:] if i.row == r and i.sheet == s.name]
        # 최초투입시간 칸은 계산에 쓰지 않으므로 틀려도 계산은 가능
        lot.unusable = any(i.level == ERROR and i.col != F["최초투입시간"] for i in mine) or bool(lot.dates and lot.start is None)
        lot.needs_check |= lot.unusable or any(i.level != INFO for i in mine)
        lots.append(lot)
    attach_targets(lots, targets, lambda lot, *rest: add(lot.row, F["모델코드"], *rest))
    if hidden:
        add(layout.data_row, 1, INFO, "숨긴 행 포함", f"숨기거나 필터로 가린 {hidden}행도 읽었어요")
    if not lots:
        add(layout.data_row, F["조회대상 LOT"], ERROR, "데이터 없음", f"{layout.data_row}행부터 읽을 LOT이 없어요")
    # 병합된 칸이 걸친 행도 값을 믿을 수 없음
    for r1, _, r2, _ in s.merged:
        for lot in lots:
            if r1 <= lot.row <= r2:
                lot.unusable = lot.needs_check = True
    issues.sort(key=lambda i: (i.sheet != s.name, i.row, i.col))
    result = Result(layout, ref, processes, lots, targets, issues, rows, duplicates, counts, ref_text)
    for members in result.groups():
        if len(members) > 1:                                            # 어느 행이 맞는지 모르므로 먼저 나온 행도 함께 제외
            for lot in members:
                lot.unusable = lot.needs_check = True
    return result
