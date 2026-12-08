"""Local tabular import. Every observation retains its file, worksheet and physical row."""

import csv
import hashlib
import io
import json
import math
import re
from dataclasses import dataclass
from pathlib import Path
from collections import Counter
from datetime import date

from openpyxl import load_workbook

ROLES = ("식별자", "조건", "측정값", "측정항목", "단위", "위치", "시간", "규격", "파생값", "제외")
SUMMARY = {"평균", "합계", "총합", "소계", "average", "total", "subtotal", "mean"}
UNITS = {
    "nm": ("nm", 1.0),
    "um": ("nm", 1000.0),
    "µm": ("nm", 1000.0),
    "μm": ("nm", 1000.0),
    "mm": ("nm", 1e6),
    "nm²": ("nm²", 1.0),
    "µm²": ("nm²", 1e6),
    "um²": ("nm²", 1e6),
    "μm²": ("nm²", 1e6),
    "°": ("°", 1.0),
    "deg": ("°", 1.0),
    "°c": ("°C", 1.0),
    "%": ("%", 1.0),
    "wt%": ("wt%", 1.0),
    "at%": ("at%", 1.0),
    "cd/m²": ("cd/m²", 1.0),
}
NUM = re.compile(
    r"^([+-]?(?:\d{1,3}(?:,\d{3})+|\d+|\d*\.\d+)(?:\.\d+)?(?:[eE][+-]?\d+)?)\s*([^\d\s].*)?$"
)


def splitnum(v):
    m = NUM.fullmatch(str(v).strip())
    if not m or ((m[2] or "").strip().startswith(("-", "+", "/", ":", ".", ","))):   # 12,5 is never 12
        return None, ""
    try:
        n = float(m[1].replace(",", ""))
    except ValueError:
        return None, ""
    return (n if math.isfinite(n) else None), (m[2] or "").strip()


def heading_unit(name):
    m = re.search(r"[\[(]([^()\[\]]+)[\])]\s*$", name)
    return m[1].strip() if m else ""


def role(name, values):
    s = name.casefold()
    if any(k in s for k in ("차이", "변화율", "평균", "average", "delta", "상관계수")):
        return "파생값", "요약·계산 열 이름"
    if any(
        k in s
        for k in (
            "데이터 이미지",
            "검토 필요 수",
            "소요시간",
            "판독상태",
            "프레임",
            "원본 크기",
            "전체 순번",
            "그룹 내 순번",
            "측정번호",
            "sha-256",
            "nm/px",
        )
    ):
        return "제외", "측정 처리·추적 정보"
    if any(k in s for k in ("경로", "파일명", "sha256", "좌표(px)", "이미지 순번", "측정번호")):
        return "제외", "원본 추적 정보"
    if s in ("번호", "열 번호", "no.", "no"):
        return "식별자", "행 번호"
    if s in ("unit", "units", "단위"):
        return "단위", "단위 열 이름"
    if s in ("x", "y", "x좌표", "y좌표", "위치", "측정점") or "좌표" in s:
        return "위치", "위치 열 이름"
    if (
        any(
            k in s
            for k in (
                "lot",
                "panel",
                "glass",
                "시료",
                "패널",
                "샘플",
                "sample",
                " id",
                "_id",
                "쌍",
                "반복번호",
            )
        )
        or s == "id"
    ):
        return "식별자", "시료·집단 식별 이름"
    if s in ("항목", "측정항목", "parameter", "metric", "원소", "element", "방향"):
        return "측정항목", "측정량·성분 식별"
    if any(k in s for k in ("lsl", "usl", "target", "규격")):
        return "규격", "규격 열 이름"
    if s in ("x", "y", "x좌표", "y좌표", "위치", "측정점") or "좌표" in s:
        return "위치", "위치 열 이름"
    if any(k in s for k in ("date", "timestamp", "날짜", "시각", "순서", "측정일", "측정시간")):
        return "시간", "취득 시각 또는 순서"
    if any(
        k in s
        for k in (
            "설비",
            "조건",
            "온도",
            "공정",
            "recipe",
            "구분",
            "그룹",
            "equipment",
            "temperature",
            "압력",
            "정상/불량",
        )
    ):
        return "조건", "공정 조건·그룹 이름"
    valid = [v for v in values if v][:100]
    if valid and sum(splitnum(v)[0] is not None for v in valid) >= len(valid) * 0.65:
        return "측정값", "숫자와 단위가 있는 관측값"
    return "조건", "문자 범주 또는 혼합값 · 확인 필요"


@dataclass
class Table:
    columns: list
    rows: list
    origins: list
    source: dict
    log: list
    ids: list = None     # one ID per physical column (its letter in the sheet), whatever its heading says
    units: list = None   # the unit each column's own heading gives (kept apart from the shown name)


class AmbiguousNumbers(ValueError):
    """Numbers whose decimal mark cannot be told (1,234 = 1234 or 1.234?): the user chooses."""


DECIMAL_COMMA = re.compile(r"^\s*[+-]?\d+,\d+(?:\s*[^\d\s,.].*)?$")      # 12,5  ·  0,125 nm
GROUPED = re.compile(r"^\s*[+-]?[1-9]\d{0,2}(?:,\d{3})+(?:\.\d+)?(?:\s*[^\d\s,.].*)?$")  # 1,234 · 12,500.5 (never 0,125)
MISSING = {"nd", "n.d.", "n/a", "na", "-", "—", "없음", "미측정", "fail", "실패", "error"}   # not numbers, not text either
EURO = re.compile(r"^\s*[+-]?[1-9]\d{0,2}(?:\.\d{3})+(?:,\d+)?(?:\s*[^\d\s,.].*)?$")   # 1.234,5
POINT = re.compile(r"^\s*[+-]?(?:\d+\.\d*|\.\d+)(?:[eE][+-]?\d+)?(?:\s*[^\d\s,.].*)?$")


def tagged(name, tag):
    """A place tag that never reads as a unit: 'CD · B열 (nm)', 'CD · C열 [nm]', 'CD · B열'."""
    m = re.search(r"\s*[\[(][^()\[\]]+[\])]\s*$", name)
    return f"{name[:m.start()]} · {tag}{name[m.start():]}" if m else f"{name} · {tag}"


def column_letter(index):
    out = ""
    index += 1
    while index:
        index, rem = divmod(index - 1, 26)
        out = chr(65 + rem) + out
    return out


def decimal_marks(columns, rows, decimal=None, numeric=frozenset()):
    """Per column: '.', ',' or None (no decimals) — or AmbiguousNumbers when it cannot be told.

    numeric: (row, column) of cells a workbook stored as numbers: they are numbers already and never re-read.
    decimal: the user's choice for the file ('.' or ','), else it is read from the column itself:
    12,5 means 12.5 only when that column has no point decimals and its commas are never thousands groups;
    a column with only 1,234-like values (thousands or decimal?) or with both 12,5 and 12.5 is asked.
    With a choice made, a cell that does not follow it (1.2 under ',' — unless 1.234,5 grouping — or 2,5 under
    '.') is asked too: never turned into another number."""
    marks, unclear = {}, []
    for j, k in enumerate(columns):
        vals = [str(r.get(k, "")).strip() for n, r in enumerate(rows) if (n, j) not in numeric and str(r.get(k, "")).strip()
                and str(r.get(k, "")).strip().casefold() not in MISSING]   # ND and blanks do not excuse the rest
        comma = [v for v in vals if DECIMAL_COMMA.match(v) and not GROUPED.match(v)]
        grouped = [v for v in vals if GROUPED.match(v)]
        point = [v for v in vals if POINT.match(v)]
        # 1.234,5 · 1.234.567: points that can only be thousand groups (a single 1.234 stays a point decimal)
        dotted = [v for v in vals if EURO.match(v) and ("," in v or v.count(".") > 1)]
        plain = [v for v in vals if re.match(r"^\s*[+-]?\d+(?:\s*[^\d\s,.].*)?$", v)]
        if not vals or len(comma) + len(grouped) + len(point) + len(plain) + len(dotted) < 0.8 * len(vals):
            marks[k] = None          # not a number column (names, IDs, notes): left as written
            continue
        if decimal == ",":
            wrong = [v for v in point if v not in dotted]
            if wrong:
                unclear.append(f"{k}: 소수점을 ,로 골랐지만 {wrong[0]} (점 소수)")
            marks[k] = "," if (comma or grouped or dotted) else None
            continue
        if decimal == ".":
            wrong = comma + [v for v in dotted if "," in v]
            if wrong:
                unclear.append(f"{k}: 소수점을 .로 골랐지만 {wrong[0]} (쉼표 소수)")
            marks[k] = "." if (point or grouped) else None
            continue
        if comma and (point or grouped):
            unclear.append(f"{k}: {comma[0]} 와 {(point or grouped)[0]}")
        elif dotted and (point or grouped):
            unclear.append(f"{k}: {dotted[0]} 와 {(point or grouped)[0]}")
        elif grouped and not comma:
            unclear.append(f"{k}: {grouped[0]} (천 단위 쉼표인지 소수점인지)")
        elif comma or dotted:
            marks[k] = ","
        else:
            marks[k] = "." if (point or grouped) else None
    if unclear:
        raise AmbiguousNumbers("소수점 기호를 알 수 없는 열이 있습니다 (" + "; ".join(unclear[:3])
                               + "). ‘소수점’에서 . 또는 , 를 골라 다시 읽으세요. 추정해서 읽지 않습니다.")
    return marks


def apply_decimal(value, mark):
    """A cell written with a decimal comma (12,5 · 1.234,5) as the point form the analysis reads — only when it
    is written by that rule; anything else is left exactly as written."""
    if mark != "," or not value:
        return value
    m = re.match(r"^(\s*[+-]?)(\d{1,3}(?:\.\d{3})+|\d+)(,\d+)?(\s*[^\d\s,.].*)?$", value)
    if not m or not (m[3] or "." in m[2]):
        return value
    whole = m[2].replace(".", "")          # 1.234,5: the points group thousands
    return m[1] + whole + ("." + m[3][1:] if m[3] else "") + (m[4] or "")


def sheets(path):
    if path.suffix.lower() != ".xlsx":
        return ["데이터"]
    book = load_workbook(path, read_only=True, data_only=True)
    try:
        return book.sheetnames
    finally:
        book.close()


def _text(cell):
    v = cell.value
    if v is None:
        return ""
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, int) and re.fullmatch("0{2,}", cell.number_format or ""):
        return str(v).zfill(len(cell.number_format))
    return str(v).strip()


class Cells(list):
    """Rows of cell text; .numeric holds (row, column) of cells the workbook stored as numbers."""
    numeric = frozenset()


def grid(path, sheet):
    if path.suffix.lower() == ".xlsx":
        book = load_workbook(path, data_only=True)
        try:
            ws = book[sheet]
            cells = Cells([[_text(c) for c in row] for row in ws.iter_rows()])
            cells.numeric = frozenset((i, j) for i, row in enumerate(ws.iter_rows()) for j, c in enumerate(row)
                                      if isinstance(c.value, (int, float)) and not isinstance(c.value, bool))
            merges = []
            # Only horizontally merged labels inherit text; missing measurements stay empty.
            for block in ws.merged_cells.ranges:
                if block.min_row == block.max_row:
                    merges.append((block.min_row - 1, block.min_col - 1, block.max_col))
            return cells, merges
        finally:
            book.close()
    raw = path.read_bytes()
    for enc in (["utf-16"] if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else ["utf-8-sig", "cp949"]):
        try:
            txt = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise ValueError("CSV 문자 인코딩을 확인하세요.")
    try:
        dialect = csv.Sniffer().sniff(txt[:10000], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    return [[v.strip() for v in row] for row in csv.reader(io.StringIO(txt), dialect)], []


def header_guess(rows):
    best = (-1, 0)
    for i, row in enumerate(rows[:40]):
        words = [v for v in row if v]
        if not words:
            continue
        score = sum(splitnum(v)[0] is None for v in words) + len(set(words)) * 0.12 - i * 0.06
        if all(splitnum(v)[0] is not None for v in words):
            continue
        for v in words:
            if role(v, [])[0] in ("식별자", "단위", "측정항목", "시간", "규격") or heading_unit(v):
                score += 2
        if score > best[0]:
            best = (score, i)
    return best[1]


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def read_table(path, names, header=0, depth=1, start=0, end=0, decimal=None):
    ident = digest(path)
    allrows = []
    numeric = set()
    origins = []
    logs = []
    cols = None
    layouts = {}
    for sheet in names:
        data, merges = grid(path, sheet)
        if any(
            "파일명 검증표 (실제 배치 순서)" in row
            or {"전체 순번", "그룹 내 순번", "파일명", "원본 경로"} <= set(row)
            for row in data[:3]
        ):
            raise ValueError("사진 대장 시트입니다. OCR 측정 데이터 시트나 수치 결과표를 선택하세요.")
        h = header - 1 if header else header_guess(data)
        if depth < 1 or h < 0 or h + depth > len(data):
            raise ValueError("헤더 시작과 줄 수를 확인하세요.")
        parts = [list(r) for r in data[h : h + depth]]
        for i, left, right in merges:
            if h <= i < h + depth:
                row = parts[i - h]
                row[left:right] = [row[left]] * (right - left)
        width = max(map(len, parts))
        names0 = []
        for j in range(width):
            words = list(dict.fromkeys(r[j] for r in parts if len(r) > j and r[j]))
            names0.append(" / ".join(words) or f"열 {j+1}")
        if not any(x.strip() for r in parts for x in r) or all(
            not x or splitnum(x)[0] is not None for r in parts for x in r
        ):
            raise ValueError("헤더에서 열 이름을 식별할 수 없습니다. 헤더 위치를 확인하세요.")
        first = h + depth
        if first < len(data):
            ur = data[first]
            tokens = [x.casefold() for x in ur if x]
            if tokens and all(x in UNITS or x in ("-", "단위") for x in tokens):
                names0 = [
                    n + " (" + ur[j] + ")" if j < len(ur) and ur[j].casefold() in UNITS else n
                    for j, n in enumerate(names0)
                ]
                first += 1
        # Two columns with the same heading stay two columns: each keeps its own place (its column letter).
        # The unit a heading gives stays at its end ('CD · B열 (nm)'): the place tag goes before it.
        counts = Counter(names0)
        heading_units = [heading_unit(n) for n in names0]    # the unit from the heading as written, first
        names0 = [n if counts[n] == 1 else tagged(n, f"{column_letter(j)}열") for j, n in enumerate(names0)]
        while len(set(names0)) < len(names0):   # a heading that happens to read like that: still apart
            again = Counter(names0)
            names0 = [n if again[n] == 1 else tagged(n, f"{column_letter(j)}열 #{j + 1}") for j, n in enumerate(names0)]
        if cols is not None and names0 != cols:
            raise ValueError("시트의 열 이름·단위·순서가 다릅니다. 시트를 개별 선택하세요.")
        cols = names0
        first = max(first, start - 1)
        if end and end <= first:
            raise ValueError("데이터 범위가 비어 있습니다.")
        layouts[sheet] = [h + 1, depth, first + 1, min(end or len(data), len(data))]
        for n, row in enumerate(data[first : end or None], first + 1):
            loc = f"{sheet}!{n}"
            if not any(row) or any(v.casefold() in SUMMARY for v in row[:2]):
                logs.append((loc, "", "빈 행 또는 요약 행"))
                continue
            if any(row[width:]):
                raise ValueError(f"{loc} · 헤더 밖의 데이터가 있습니다. 헤더와 범위를 확인하세요.")
            stored = getattr(data, "numeric", frozenset())
            numeric |= {(len(allrows), j) for j in range(width) if (n - 1, j) in stored}
            allrows.append(dict(zip(cols, (row + [""] * width)[:width])))
            origins.append(loc)
    if digest(path) != ident:
        raise ValueError("읽는 중 파일이 변경되었습니다.")
    if not allrows:
        raise ValueError("분석할 데이터 행이 없습니다.")
    marks = decimal_marks(cols, allrows, decimal, numeric)
    if any(m == "," for m in marks.values()):
        for n, row in enumerate(allrows):
            for j, (k, m) in enumerate(marks.items()):
                if (n, j) not in numeric:          # a workbook number is a number already
                    row[k] = apply_decimal(row[k], m)
    ids = [column_letter(j) for j in range(len(cols))]
    units = heading_units
    return Table(cols, allrows, origins, {"file": str(path), "sha256": ident, "시트범위": layouts,
                                          "열 ID": dict(zip(cols, ids)),
                                          "열": [dict(id=i, name=k, unit=u) for i, k, u in zip(ids, cols, units)],
                                          "소수점": {k: m for k, m in marks.items() if m}}, logs, ids, units)


def json_records(paths):
    cols = ["파일명", "원본 ID", "프레임", "측정항목", "방향", "단위", "측정값", "구분", "쌍 ID"]
    rows = []
    orig = []
    files = {}
    log = []
    seen = {}
    assignments = {}
    for p in paths:
        raw = p.read_bytes()
        files[str(p)] = hashlib.sha256(raw).hexdigest()
        d = json.loads(raw)
        if not isinstance(d, dict):
            raise ValueError("직접 측정 또는 비교 기록 JSON을 선택하세요.")
        if "measurements" in d:
            parts = [
                (v, d["source_path"], d["source_sha256"], d["frame_1based"], "", "")
                for v in d["measurements"]
            ]
        elif "normal" in d and "defect" in d:
            pair = " / ".join([d[s]["sha256"] + ":" + str(d[s]["frame"]) for s in ("normal", "defect")])
            parts = [
                (d[s]["measurement"], d[s]["image"], d[s]["sha256"], d[s]["frame"], k, pair)
                for s, k in [("normal", "정상"), ("defect", "불량")]
                if d[s]["measurement"]
            ]
        else:
            raise ValueError("지원하는 직접 측정·비교 기록 JSON을 고르세요.")
        for i, (m, img, sha, frame, group, pair) in enumerate(parts, 1):
            points = m["points"]
            if len(points) == 2:
                points = sorted(points)
            key = (sha, frame, m["mode"], m["axis"], json.dumps(points), pair, group)
            site = key[:5]
            if site in assignments and assignments[site] != (pair, group):
                raise ValueError(
                    "같은 측정이 다른 비교 쌍이나 직접 측정 기록에 중복됩니다. 출처를 하나 선택하세요."
                )
            assignments[site] = pair, group
            val = str(m["value"])
            if key in seen:
                if seen[key] != val:
                    raise ValueError("같은 좌표의 저장값이 다릅니다. 사용할 기록을 하나만 고르세요.")
                log.append((p.parent.name + "!" + str(i), "측정값", "동일 원본·좌표 중복 제외"))
                continue
            seen[key] = val
            rows.append(
                dict(
                    zip(
                        cols,
                        [
                            Path(img).name,
                            sha,
                            str(frame),
                            m["mode"],
                            m["axis"],
                            m["unit"],
                            val,
                            group,
                            pair,
                        ],
                    )
                )
            )
            orig.append(str(p) + "!" + str(i))
    if not rows:
        raise ValueError("선택한 기록에는 정량 측정값이 없습니다.")
    return Table(cols, rows, orig, {"기록": files}, log)
