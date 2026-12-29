"""Read what each tool saved in an analysis case, and combine it.

Used by the overview (progress per step), by the image tool (photo + values
ledger in the same workbook) and by the combined case report.  Every reader
tolerates missing or partial results: a case may hold only images, only EDS,
or everything.
"""
from __future__ import annotations

import copy
import importlib.util
import io
import json
import os
import re
import sys
import time
from collections import OrderedDict
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime
from pathlib import Path

from .core import BASE, IMAGE_TYPES, settled, still_there
from .safe_output import check_output

STEPS = [
    # (group label, tool id) - 도구 재편 2026-12-16: 두 장 겹쳐 비교가 맨 앞, 측정값 자동 읽기가 둘째.
    # 측정 데이터 분석(statistics_tool)은 메뉴에서 빠짐 — 옛 기록은 case_status·결론에서 계속 읽음.
    ("비교", "comparison"),
    ("측정", "ocr"),
    ("성분", "eds"),
    ("측정", "metrology"),
    ("정리", "image"),
]
REPORT_TOOL = "report"
OCR_SHEET = "측정 데이터"
READING_SHEET = "판독 상태"    # written by the OCR tool: one machine-readable state per reading
ROW_ID = "행 ID"              # in each row of 측정 데이터 (moves with the row), 원본 식별 and 판독 상태
VALUE_HEADER = re.compile(r"^(?P<name>.+?)\s*\((?P<unit>[^()]+)\)$")
OCR_TAIL = {"판독상태", "검토 필요 수", "소요시간(초)", "원본 경로"}
# columns of an OCR export that are about the row, never a measured value — wherever they stand
OCR_META = OCR_TAIL | {"시료번호", "파일명", "이미지 순번", "데이터 이미지", "측정 이미지", ROW_ID,
                       "단위", "비고", "오류", "패널", "위치", "열 미배정 값", "구분"}


def _module(name, folder):
    """Import a tool module by file path, sharing it with the tool if already loaded."""
    if name in sys.modules:
        return sys.modules[name]
    path = BASE / "modules" / folder / (name + ".py")
    if str(path.parent) not in sys.path:
        sys.path.insert(0, str(path.parent))
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    except Exception:
        sys.modules.pop(name, None)
        raise
    return module


# 이슈 #62: the screens ask for the progress after every added file and every opened tool.  Reading every original again
# for its SHA-256 each time froze the window (24 pictures: 0.5 s on a fast PC without a virus scanner).
_screen = ContextVar("case_results_screen", default=None)      # None, or what this one pass has already looked up
_kept = {}                  # (what, path) -> (file stamp, result): only used inside for_screen()
KEEP = 2000                 # entries, then it starts over


@contextmanager
def for_screen(present=None):
    """Inside: a file whose size and time are as before is not read again.  Only for what is shown on the screen —
    everything that is saved or reported (Excel, slides, the photo ledger) reads and checks the originals in full.
    present: the originals the screen already knows to be there, so they are not looked for again one by one."""
    token = _screen.set({"present": None if present is None else set(present)})
    try:
        yield
    finally:
        _screen.reset(token)


def _unless_changed(what, path, read):
    """read(path), or its earlier result when for_screen() is on and the file is the same by size and time."""
    if _screen.get() is None:
        return read(path)
    def stamp():
        now = os.stat(path)
        return now.st_size, now.st_mtime_ns
    before, key = stamp(), (what, os.path.normcase(str(path)))
    if key in _kept and _kept[key][0] == before:
        return _kept[key][1]
    result = read(path)
    # a file written just now could be written again within the same clock tick: not kept yet
    if stamp() == before and time.time_ns() - before[1] > 2_000_000_000:
        if len(_kept) >= KEEP:
            _kept.clear()
        _kept[key] = before, result
    return result


def _results(project):
    """project.results(), looked up once per screen pass (it opens the case's database and walks its folders)."""
    seen = _screen.get()
    if seen is None:
        return project.results()
    if project.folder not in seen:
        seen[project.folder] = project.results()
    return seen[project.folder]


def organizer():
    return _module("excel_image_organizer_final_ux", "image")


def verdict_module():
    return _module("data_verdict", "statistics_tool")


def _files(project, tool, pattern):
    """A tool's saved results: those in the case's results/<tool> folder and those the tool saved elsewhere
    (a shared folder, …) and registered with the case — the same results ``project.results()`` lists, so the
    progress, the analysis inputs and the case report all see one set."""
    folder = project.folder / "results" / tool
    found = []
    if folder.is_dir():
        found = [p for p in folder.glob(pattern)
                 if p.is_file() and not any(part.startswith((".", "~$")) for part in p.relative_to(folder).parts)]
    seen = {os.path.normcase(str(p.resolve())) for p in found}
    for path, owner, _ in _results(project):
        if owner != tool or not path.is_file() or path.name.startswith((".", "~$")) or not path.match(pattern):
            continue
        key = os.path.normcase(str(path.resolve()))
        if key not in seen and not path.resolve().is_relative_to(folder.resolve()):
            seen.add(key)
            found.append(path)
    return sorted(found, key=lambda p: (p.stat().st_mtime, p.name))


def _json(path):
    try:
        return json.loads(Path(path).read_text("utf-8"))
    except (OSError, ValueError):
        return None


# --------------------------------------------------------------------------- OCR
def read_ocr_table(path):
    """Return (headers, rows) from an OCR export.  rows: dicts with 시료, 파일명, values{header: (value, fmt)}."""
    from openpyxl import load_workbook

    book = load_workbook(path, read_only=False, data_only=True)
    try:
        if OCR_SHEET not in book.sheetnames:
            return [], []
        sheet = book[OCR_SHEET]
        header_cells = next(sheet.iter_rows(min_row=1, max_row=1))
        names = [str(c.value).strip() if c.value is not None else "" for c in header_cells]
        if "파일명" not in names:
            return [], []
        file_col = names.index("파일명")
        sample_col = names.index("시료번호") if "시료번호" in names else 0
        id_col = names.index(ROW_ID) if ROW_ID in names else None
        # every measured-value column, before or after ‘파일명’ (saved with pictures, the values come first, right
        # beside the picture); only the columns about the row itself are left out
        value_cols = [i for i, name in enumerate(names) if name not in OCR_META and VALUE_HEADER.match(name)]
        headers = [names[i] for i in value_cols]
        rows = []
        for cells in sheet.iter_rows(min_row=2):
            first = cells[sample_col].value if sample_col < len(cells) else None
            if first is None and cells[file_col].value is None:
                continue
            if str(first).strip() == "평균":
                break
            values = OrderedDict()
            for i in value_cols:
                cell = cells[i] if i < len(cells) else None
                if cell is not None and isinstance(cell.value, (int, float)):
                    values[names[i]] = (cell.value, cell.number_format)
            rid = cells[id_col].value if id_col is not None and id_col < len(cells) else None
            rows.append(dict(sample=str(first or ""), file=str(cells[file_col].value or ""), values=values,
                             line=cells[0].row, source=None, row_id=str(rid).strip() if rid else None,
                             has_row_ids=id_col is not None))
        ident = []
        if "원본 식별" in book.sheetnames:
            for cells in book["원본 식별"].iter_rows(min_row=2, values_only=True):
                if cells and isinstance(cells[0], (int, float)) and len(cells) >= 6 and cells[3] and cells[4]:
                    ident.append(dict(line=int(cells[0]), name=str(cells[2] or ""), path=str(cells[3]),
                                      sha256=str(cells[4]), frame=int(cells[5] or 1),
                                      row_id=str(cells[7]).strip() if len(cells) > 7 and cells[7] else None))
        states = []
        if READING_SHEET in book.sheetnames:
            for cells in book[READING_SHEET].iter_rows(min_row=2, values_only=True):
                if cells and len(cells) >= 6 and cells[2]:
                    states.append(dict(header=str(cells[1] or ""), rid=str(cells[2]), state=str(cells[5] or ""),
                                       value=cells[3] if isinstance(cells[3], (int, float)) else None,
                                       unit=str(cells[4] or ""), why=str((cells[6] if len(cells) > 6 else "") or ""),
                                       row_id=str(cells[7]).strip() if len(cells) > 7 and cells[7] else None))
        reconnect(rows, ident, states, has_states=READING_SHEET in book.sheetnames)
        return headers, rows
    finally:
        book.close()


def _unit_key(text):
    t = str(text or "").strip().replace("μ", "µ").replace("um", "µm").casefold()
    return t


def _header_unit(header):
    m = re.search(r"\(([^()]*)\)\s*$", header)
    return m[1] if m else ""


def _to_review(row, header, why):
    value = row["values"].pop(header)[0]
    row["review"][header] = (value, why)


def reconnect(rows, ident, states, has_states=True):
    """Each row of 측정 데이터 back to its reading records.  The order is fixed:
      1) identify the row — by its 행 ID (written in the row, so it survives sorting), never by the numbers in it;
         an export without row IDs only by its file name, and only when exactly one original carries that name;
         an ID used by more than one row (all rows are looked at first) or by no original: the whole row 재확인;
      2) check each number against that original's reading (same heading, value and unit) — a typed-over number
         is 재확인 even when it happens to equal another original's reading;
      3) the approved readings are values; everything else goes to 재확인 with its reason.
    The current originals are checked afterwards (verify_current).  An export without states approves nothing."""
    from collections import Counter, defaultdict
    counts = Counter(s["rid"] for s in states)
    by_source = defaultdict(list)
    for st in states:
        by_source[st["rid"].rsplit("|", 1)[0]].append(st)
    used_ids = Counter(row.get("row_id") for row in rows if row.get("row_id"))
    by_name = Counter(c["name"].casefold() for c in ident)
    for row in rows:
        row["review"] = OrderedDict()
        row["source"] = None

        def demote(why):
            for header in list(row["values"]):
                _to_review(row, header, why)

        if not has_states or not ident:
            demote("판독 상태 기록 없음 (이전 형식) · 재확인" if not has_states else "원본 식별 기록 없음 · 재확인")
            continue
        # 1) which original this row is
        if row.get("has_row_ids"):
            if not row.get("row_id"):
                demote("행 ID가 비어 있음 · 재확인")
                continue
            if used_ids[row["row_id"]] > 1:
                demote("같은 행 ID가 여러 행에 있음 · 재확인")
                continue
            cands = [c for c in ident if c.get("row_id") == row["row_id"]]
        else:
            if by_name[row["file"].casefold()] > 1:
                demote("이전 형식 · 같은 파일명의 원본이 여럿이라 어느 것인지 모름 · 재확인")
                continue
            cands = [c for c in ident if c["name"].casefold() == row["file"].casefold()]
        if len(cands) != 1:
            demote("행을 원본 기록에 연결할 수 없음 (" + ("기록 없음" if not cands else "기록이 여럿") + ") · 재확인")
            continue
        c = cands[0]
        if c["name"].casefold() != row["file"].casefold():
            demote("행 ID의 원본과 파일명이 다름 · 재확인")
            continue
        row["source"] = dict(path=c["path"], sha256=c["sha256"], frame=c["frame"])
        readings = [st for st in by_source.get(f"{c['path']}|{c['sha256']}", [])
                    if not row.get("has_row_ids") or st.get("row_id") == row["row_id"]]
        # readings kept in no column (열 미배정 값 — weak placement, name clash …): not values, still to check
        row["unassigned"] = [st for st in readings if st["state"] == "미매칭"]
        # 2) each number against that original's own reading
        for header in list(row["values"]):
            value = row["values"][header][0]
            same_place = [st for st in readings if st["header"] == header]
            hit = [st for st in same_place if st["value"] is not None
                   and abs(st["value"] - value) <= 1e-9 * max(1.0, abs(value))
                   and _unit_key(st["unit"]) == _unit_key(_header_unit(header))]
            if len(hit) != 1:
                _to_review(row, header, ("값이 판독 기록과 다름 (수정된 숫자)" if same_place else "판독 기록 없음")
                           + " · 재확인")
            elif counts[hit[0]["rid"]] != 1:
                _to_review(row, header, "판독 ID가 중복됨 · 재확인")
            elif hit[0]["state"] != "승인":   # 3)
                _to_review(row, header, (hit[0]["why"] or hit[0]["state"]) + " · " + hit[0]["state"])


def verify_current(rows, images):
    """Each reconnected row against the originals as they are now (path, SHA-256, frame 1 = the photo).  A row
    whose original changed, is gone, or can be several files — or two rows that land on one file — keeps no
    approved value: everything goes to 재확인 with the reason.  row['target']: the image key it belongs to."""
    keys = {image_key(p): Path(p) for p in images}
    shas = {}

    def sha(key):
        if key not in shas:
            try:
                shas[key] = file_sha256(keys[key])
            except OSError:
                shas[key] = None
        return shas[key]

    def demote(row, why):
        for header in list(row["values"]):
            _to_review(row, header, why)

    targets = {}
    for row in rows:
        row["target"] = None
        src = row.get("source")
        if not src:
            continue
        key = image_key(src["path"])
        if Path(src["path"]).exists():
            try:
                now = file_sha256(src["path"])
            except OSError:
                now = None
            if now != src["sha256"]:
                demote(row, f"원본이 판독 뒤 바뀜 · {RECHECK}")
                row["changed"] = key
                continue
            if int(src.get("frame") or 1) != 1:
                demote(row, f"{src['frame']}번째 프레임 값 · 사진(1번째)과 다름 · {RECHECK}")
                continue
            row["target"] = key if key in keys else None
        else:
            same = [k for k in keys if sha(k) == src["sha256"]]
            if len(same) == 1 and int(src.get("frame") or 1) == 1:
                row["target"] = same[0]
            else:
                demote(row, ("원본과 같은 파일이 여럿 · 어느 것인지 모름" if same else "원본을 찾을 수 없음") + f" · {RECHECK}")
                continue
        if row["target"]:
            targets.setdefault(row["target"], []).append(row)
    for target, group in targets.items():
        paths = {r["source"]["path"] for r in group}
        if len(paths) > 1:
            for r in group:
                demote(r, f"원본 기록 {len(paths)}개가 이 파일 하나로 모임 · 어느 값인지 모름 · {RECHECK}")
                r["target"] = None
    return rows


def latest_ocr(project, images=None):
    """The newest OCR export, its rows reconnected to their reading records and checked against the originals as
    they are now: the one verified reading list the photo ledger, the OCR sheet and the slides all use."""
    for path in reversed(_files(project, "ocr", "*.xlsx")):
        try:
            headers, rows = copy.deepcopy(_unless_changed("ocr", path, read_ocr_table))    # the check below marks the rows
        except Exception:
            continue
        if rows:
            verify_current(rows, image_inputs(project) if images is None else images)
            return path, headers, rows
    return None, [], []


# ------------------------------------------------------------- direct measurement
def metrology_records(project):
    records = []
    for path in _files(project, "metrology", "*/측정기록.json"):
        data = _json(path)
        if isinstance(data, dict) and data.get("measurements"):
            data["_folder"] = path.parent
            records.append(data)
    return records


def _metrology_label(row, index):
    axis = f" {row['axis']}" if row.get("axis") else ""
    return f"직접 {index}. {row.get('mode', '')}{axis} ({row.get('unit', '')})"


def file_sha256(path):
    return _unless_changed("sha256", path, _read_sha256)


def _read_sha256(path):
    import hashlib
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def image_key(path):
    """One image of the case: the file itself (resolved), never its name alone."""
    import os
    if _screen.get() is not None:           # shown only: an original of the case is stored resolved
        return os.path.normcase(str(settled(path)))
    return os.path.normcase(os.path.realpath(str(path)))


def display_names(paths):
    """How each image is named to a reader: its file name, with as many parent folders as it takes to tell
    apart files of the same name (정상/측정.png, 불량/측정.png)."""
    paths = [Path(p) for p in paths]
    names = {}
    for depth in range(0, 8):
        names = {image_key(p): "/".join(p.parts[-1 - depth:]) for p in paths}
        if len(set(names.values())) == len(set(names)):
            break
    return names


# States of a set of measured values against an image (shown in the ledger and the slides)
LINKED = "보고 가능"
RECHECK = "재확인 필요"


class Linked(dict):
    """image_key -> OrderedDict(header -> (value, number_format)); .issues: image_key -> reasons."""

    def __init__(self):
        super().__init__()
        self.issues = {}
        self.unlinked = []
        self.pending = {}    # image_key -> OrderedDict(header -> (value, reason)): read but not approved


def measurement_records(project):
    """Every saved set of values with the original it was taken from: (headers, records).

    record: source ('OCR'|'직접 측정'), path, sha256 (version of the original when read/measured), frame,
    values OrderedDict(header -> (value, fmt)), name (file name, for messages only)."""
    headers, records = [], []
    _, ocr_headers, ocr_rows = latest_ocr(project)
    headers.extend(ocr_headers)
    for row in ocr_rows:
        src = row.get("source") or {}
        review = row.get("review") or OrderedDict()
        records.append(dict(source="OCR", path=src.get("path"), sha256=src.get("sha256"), frame=src.get("frame", 1),
                            values=row["values"], review=review, name=row["file"],
                            unassigned=len(row.get("unassigned") or ()),
                            issue=next((why for _, why in review.values()), "")))
    latest = {}
    for record in metrology_records(project):  # oldest first: a later record of the same original version replaces
        key = (image_key(record.get("source_path", "")), record.get("source_sha256"), record.get("frame_1based", 1))
        latest[key] = record
    for record in latest.values():
        values = OrderedDict()
        for index, row in enumerate(record["measurements"], 1):
            label = _metrology_label(row, index)
            if label not in headers:
                headers.append(label)
            if isinstance(row.get("value"), (int, float)):
                values[label] = (row["value"], "0.000")
        records.append(dict(source="직접 측정", path=record.get("source_path"), sha256=record.get("source_sha256"),
                            frame=int(record.get("frame_1based") or 1), values=values,
                            name=Path(record.get("source_path", "")).name))
    return headers, records


def link_values(records, images):
    """Values for each image, only where the record was taken from that very file in its present version.

    - same file (resolved path) and the same SHA-256 and frame 1 (the frame the photo shows): linked;
    - same file but changed since (or another frame): not linked, the image is marked 재확인 필요;
    - the recorded file is gone and exactly one image has its SHA-256 (moved or copied): linked;
    - anything else (no record of the original, several candidates): not linked, never guessed by file name.
    """
    images = [Path(p) for p in images]
    keys = {image_key(p): p for p in images}
    shas = {}
    def sha(key):
        if key not in shas:
            try:
                shas[key] = file_sha256(keys[key])
            except OSError:
                shas[key] = None
        return shas[key]
    out = Linked()
    def note(key, text):
        out.issues.setdefault(key, [])
        if text not in out.issues[key]:
            out.issues[key].append(text)
    claims = {}
    for record in records:
        if not record.get("values") and not record.get("review") and not record.get("unassigned"):
            continue
        target = None
        if record.get("path") and record.get("sha256"):
            key = image_key(record["path"])
            if key in keys:
                if sha(key) != record["sha256"]:
                    note(key, f"{record['source']} 이후 원본이 바뀜 · {RECHECK}")
                elif int(record.get("frame") or 1) != 1:
                    note(key, f"{record['source']} 값은 {record['frame']}번째 프레임 · 사진(1번째)과 다름 · {RECHECK}")
                else:
                    target = key
            elif not Path(record["path"]).exists():
                same = [k for k in keys if sha(k) == record["sha256"]]
                if len(same) == 1 and int(record.get("frame") or 1) == 1:
                    target = same[0]
                elif len(same) > 1:
                    for k in same:
                        note(k, f"{record['source']} 원본과 같은 파일이 여럿 · 어느 것인지 모름 · {RECHECK}")
        else:
            for key, path in keys.items():   # an export without its originals recorded: name only is not enough
                if path.name.casefold() == str(record.get("name", "")).casefold():
                    note(key, f"{record['source']} · {record['issue']}" if record.get("issue")
                         else f"{record['source']} 결과에 원본 식별 정보가 없음 · {RECHECK}")
        if target is None:
            out.unlinked.append(record)
            continue
        claims.setdefault(target, []).append(record)
    for target, recs in claims.items():
        # several recorded originals (of one tool) gathered into this one file: no record is picked over another
        origins = {}
        for record in recs:
            origins.setdefault(record["source"], set()).add(str(record.get("path")))
        crowded = [src for src, paths in origins.items() if len(paths) > 1]
        for record in recs:
            if record["source"] in crowded:
                note(target, f"{record['source']} 원본 기록 {len(origins[record['source']])}개가 이 파일 하나로 모임 · "
                             f"어느 값인지 모름 · {RECHECK}")
                out.unlinked.append(record)
                continue
            if record.get("values"):
                values = out.setdefault(target, OrderedDict())
                for header, value in record["values"].items():
                    values[header] = value
            if record.get("review"):
                waiting = out.pending.setdefault(target, OrderedDict())
                for header, item in record["review"].items():
                    waiting[header] = item
                note(target, f"{record['source']} 판독 {len(record['review'])}개 승인 전 · {RECHECK}")
            if record.get("unassigned"):
                note(target, f"{record['source']} 열 미배정 값 {record['unassigned']}개 (어느 열인지 확인 필요) · {RECHECK}")
    return out


def measurement_map(project, images=None):
    """(headers, Linked) for the case's images (or the given ones): see link_values."""
    headers, records = measurement_records(project)
    return headers, link_values(records, image_inputs(project) if images is None else images)


# ------------------------------------------------------------------- comparison
def comparison_records(project):
    out = []
    for path in _files(project, "comparison", "*/비교기록.json"):
        data = _json(path)
        if isinstance(data, dict):
            data["_folder"] = path.parent
            out.append(data)
    return out


def group_comparison_records(project):
    """Many-image normal vs defect comparisons (그룹비교기록.json), oldest first."""
    out = []
    for path in _files(project, "comparison", "*/그룹비교기록.json"):
        data = _json(path)
        if isinstance(data, dict) and data.get("kind") == "group" and isinstance(data.get("conclusion"), dict):
            data["_folder"] = path.parent
            out.append(data)
    return out


def _table_excel_unchanged(data):
    """The record speaks for its Excel only while that Excel is the one it was saved with (다츠 단계 5 검토 94번:
    the same file saved again without the table kept showing the old conclusion). An Excel moved or deleted
    cannot be compared: the record is kept as it was."""
    excel, sha = Path(str(data.get("excel") or "")), str(data.get("excel_sha256") or "")
    if not sha or not str(data.get("excel") or "") or not excel.is_file():
        return True
    try:
        return file_sha256(excel) == sha
    except OSError:
        return True


def table_records(project):
    """정상·불량 비교표 기록 (측정값 자동 읽기가 Excel과 함께 남기는 비교표기록.json, 도구 재편 단계 5), oldest first.
    The newer flow for normal vs defect; the old 그룹비교기록.json records are still read as they are."""
    out = []
    for path in _files(project, "ocr", "*/비교표기록.json"):
        data = _json(path)
        if isinstance(data, dict) and data.get("kind") == "tag_table" and isinstance(data.get("headline"), str) \
                and data["headline"] and data.get("current", True) is not False and _table_excel_unchanged(data):
            data["_path"] = path
            data["_folder"] = path.parent
            out.append(data)
    return out


def one_page():
    return _module("one_page", "ocr")


TABLE_TITLE = "정상·불량 비교표"


def one_page_extras(project):
    """1페이지 요약의 대표 이미지·EDS 한 줄 (시안 5절): (capture, eds).
    capture = (설명, 그림) — 가장 최근 두 장 겹쳐 비교의 캡처(나란히 그림)가 있으면, 없으면 None.
    eds = EDS 비교 결과(불량부 비교)가 있으면 성분 차이 한 줄, 없으면 ''."""
    capture = None
    # 단계 7: [캡처 저장]한 다르게 보이는 영역 캡처가 있으면 그것이 대표 (가장 최근 것)
    captures = [(p, d) for p in _files(project, "comparison", "*/차이영역캡처.json")
                for d in [_json(p)] if isinstance(d, dict) and d.get("kind") == "region_capture"]
    for path, data in reversed(captures):
        picture = path.parent / "차이영역_캡처.png"
        if picture.is_file():
            pct = data.get("changed_percent")
            area = f"{pct:.1f}%" if isinstance(pct, (int, float)) else "면적 계산 불가"
            roles = data.get("roles") if isinstance(data.get("roles"), dict) else {}
            a_label, b_label = roles.get("a_label") or "A", roles.get("b_label") or "B"
            capture = (f"다르게 보이는 영역 {area} · {a_label} {(data.get('a') or {}).get('file', '')} / "
                       f"{b_label} {(data.get('b') or {}).get('file', '')} — 차이 판정이 아닙니다 · "
                       f"{data.get('caution') or '정렬 상태에 따라 면적률이 달라질 수 있습니다'}", picture)
            break
    overlays = overlay_records(project) if capture is None else []
    if overlays:
        rec = overlays[-1]
        picture = rec["_folder"] / "나란히.png"
        if picture.is_file():
            roles = overlay_roles(rec)
            # 각 그림의 역할 이름을 함께 (피클 #115 ④: A=불량·B=정상이면 제목에 정상·불량 말이 빠졌음)
            capture = (f"{roles['title']} · {roles['a_label']} {(rec.get('a') or {}).get('file', '')} / "
                       f"{roles['b_label']} {(rec.get('b') or {}).get('file', '')}", picture)
    eds = ""
    comparisons = [d for d in eds_records(project) if "comparisons" in d]
    if comparisons:
        eds = "EDS 성분 비교 · " + eds_summary(comparisons[-1])
    return capture, eds


def representative_group(groups):
    """The record that speaks for the many-image comparison: the newest confirmed verdict; an observation record
    (‘관찰값만 저장’, no verdict) only when there is no confirmed one — a later observation never hides a verdict."""
    confirmed = [g for g in groups if not g.get("observed_only")]
    return (confirmed or groups)[-1] if groups else None


def later_observations(groups, record):
    """Observation records saved after the representative verdict (shown beside it, never instead of it)."""
    if not record or record.get("observed_only"):
        return []
    return [g for g in groups if g.get("observed_only")
            and g["_folder"].stat().st_mtime >= record["_folder"].stat().st_mtime]


def observation_note(groups, record):
    later = later_observations(groups, record)
    return (f"이후 관찰 기록(판정 없음) {len(later)}건 — 판정이 없어 이 결론을 바꾸지 않음" if later else "")


def overlay_records(project):
    """Two images of the same place compared by overlay and paired measurements, oldest first."""
    out = []
    for path in _files(project, "comparison", "*/겹쳐비교기록.json"):
        data = _json(path)
        if isinstance(data, dict) and data.get("kind") == "overlay":
            data["_folder"] = path.parent
            out.append(data)
    return out


def _overlay_comparable(t):
    """Old records have no flag: there a difference was only stored for comparable rows."""
    if "comparable" in t:
        return bool(t["comparable"])
    return isinstance(t.get("difference"), (int, float))


def _overlay_reason(t):
    if t.get("reason"):
        return t["reason"]
    if not isinstance(t.get("a_value"), (int, float)) or not isinstance(t.get("b_value"), (int, float)):
        return "한쪽 측정이 없어 비교할 수 없음"
    return "" if _overlay_comparable(t) else "단위가 달라 비교할 수 없음"


def overlay_summary(record):
    """Same words as the screen: biggest change among comparable rows only, plus how many could not be compared."""
    parts = []
    pct = (record.get("difference") or {}).get("changed_percent")
    if isinstance(pct, (int, float)):
        parts.append(f"차이 면적 {pct:.1f}%")
    table = record.get("measurements") or []
    rows = [t for t in table if _overlay_comparable(t) and isinstance(t.get("percent"), (int, float))]
    blocked = sum(1 for t in table if not _overlay_comparable(t)
                  and isinstance(t.get("a_value"), (int, float)) and isinstance(t.get("b_value"), (int, float)))
    if rows:
        top = max(rows, key=lambda t: abs(t["percent"]))
        parts.append(f"측정 {len(table)}개 · 가장 큰 변화 #{top['number']} {top['percent']:+.1f}%")
    elif table:
        parts.append(f"측정 {len(table)}개")
    if blocked:
        parts.append(f"비교 불가 {blocked}개")
    alone = sum(1 for t in table if isinstance(t.get("a_value"), (int, float)) != isinstance(t.get("b_value"), (int, float)))
    if alone:
        parts.append(f"짝 없음 {alone}개")
    return "두 장 겹쳐 비교 · " + (" · ".join(parts) if parts else "관찰 기록")


def overlay_roles(record):
    """What A and B are, as saved with the comparison (pair_compare.role_model); a record without it names
    neither image normal or defective."""
    roles = record.get("roles") or {}
    if roles.get("a_label") and roles.get("b_label"):
        return roles
    return dict(confirmed=False, a_label="A (역할 미확인)", b_label="B (역할 미확인)", difference="B − A",
                a_role="역할 미확인", b_role="역할 미확인", title="같은 위치 두 장 비교 (정상·불량 역할 미확인)")


def overlay_head(record):
    r = overlay_roles(record)
    return ["번호", "방향", r["a_label"], r["b_label"], f"차이 ({r['difference']})", "변화율", "비교 불가 사유"]


def overlay_rows(record):
    def value(v, unit):
        return "-" if not isinstance(v, (int, float)) else f"{_fmt(v)} {unit}"
    out = []
    for t in record.get("measurements") or []:
        ok = _overlay_comparable(t)
        axis = t.get("axis", "")
        if t.get("axis_a") and t.get("axis_b"):
            axis = t["axis_a"] if t["axis_a"] == t["axis_b"] else f"A {t['axis_a']} · B {t['axis_b']}"
        out.append([str(t.get("number", "")), axis, value(t.get("a_value"), t.get("unit_a", "")),
                    value(t.get("b_value"), t.get("unit_b", "")),
                    f"{t['difference']:+.4g}" if ok and isinstance(t.get("difference"), (int, float)) else "-",
                    f"{t['percent']:+.1f}%" if ok and isinstance(t.get("percent"), (int, float)) else "-",
                    _overlay_reason(t)])
    return out


LEVEL_LABEL = {"diff": "차이 있음", "equiv": "실무적으로 동등", "unclear": "판단 불가", "hold": "판단 보류", "na": "비교 불가",
               "pending": "Δ 확인 필요", "nodelta": "Δ 미설정", "design": "설계 미확정 (관찰값만)", "observed": "관찰 기록(판정 없음)",
               # records saved before 2026-12-09 (p-value only): shown as they were judged then
               "minor": "유의하나 변화 작음(이전 기준)", "trend": "차이 경향(이전 기준)", "same": "이전 기준 판정"}
GROUP_HEAD = ["순번", "항목", "단위", "정상 평균±편차 (n)", "불량 평균±편차 (n)", "차이 (95% CI)", "검정", "p (보정 후)",
              "Δ · 판정", "뺀 값"]


def group_excluded(record):
    return sum(len(r.get("excluded") or []) for r in record.get("results") or [])


EXCLUDED_HEAD = ["순번", "항목", "구분", "파일명", "값", "단위", "제외 사유"]


def group_excluded_rows(record):
    """Every value left out of the group comparison (from results[].excluded), nothing cut off."""
    side = {"normal": "정상부", "defect": "불량부"}
    rows = []
    for r in sorted(record.get("results") or [], key=lambda r: r.get("order", 0)):
        for x in r.get("excluded") or []:
            v = x.get("value")
            rows.append([str(r.get("order", "")), r.get("name", ""), side.get(x.get("side"), x.get("side", "")),
                         x.get("file", ""), _fmt(v) if isinstance(v, (int, float)) else "-", r.get("unit", ""),
                         x.get("reason", "")])
    return rows


def group_rows(record):
    """Table rows of one group comparison: order, item, unit, normal, defect, difference, change, p, verdict."""
    rows = []
    for r in sorted(record.get("results") or [], key=lambda r: r.get("order", 0)):
        def stat(side):
            s = r.get(side) or {}
            if not s.get("n"):
                return "-"
            sd = f" ± {_fmt(s['sd'])}" if isinstance(s.get("sd"), (int, float)) else ""
            unit = (r.get("analysis") or {}).get("unit_shown")
            used = (r.get("photos_used") or {}).get(side)
            shots = f" · 사용 사진 {used}장" if isinstance(used, int) and unit == "패널 평균" else ""
            return f"{_fmt(s.get('mean'))}{sd} (n={s['n']}{' ' + unit if unit else ''}{shots})"
        def pv(p):
            return ("<0.001" if p < 0.001 else _fmt(p, 3)) if isinstance(p, (int, float)) else "-"
        ci = r.get("ci95")
        diff = (f"{r['difference']:+.3g}" if isinstance(r.get("difference"), (int, float)) else "-") + (
            f" [{_fmt(ci[0], 2)}, {_fmt(ci[1], 2)}]" if ci else "")
        p, adj = r.get("p"), r.get("p_adj")
        delta = r.get("delta")
        rows.append([str(r.get("order", "")), r.get("name", ""), r.get("unit", ""), stat("normal"), stat("defect"), diff,
                     r.get("method") or "검정 안 함",
                     pv(p) + (f" ({pv(adj)})" if isinstance(adj, (int, float)) and adj != p else ""),
                     (f"±{_fmt(delta)} · " if isinstance(delta, (int, float)) else "") + LEVEL_LABEL.get(r.get("level"), ""),
                     str(len(r.get("excluded") or [])) if r.get("excluded") else ""])
    return rows


# -------------------------------------------------------------------------- EDS
def eds_records(project):
    out = []
    for path in _files(project, "eds", "*.json"):
        data = _json(path)
        if isinstance(data, dict) and ("comparisons" in data or "candidates" in data):
            data["_path"] = path
            out.append(data)
    return out


def _top_candidate(analysis):
    cands = (analysis or {}).get("candidates") or []
    if not cands:
        return None
    c = cands[0]
    return c.get("material", {}).get("name", "?"), c.get("score")


def eds_common_delta(item):
    """Mass change of an element present on both sides (the engine's 'both'), else None."""
    delta = (item.get("mass") or {}).get("delta")
    return float(delta) if isinstance(delta, (int, float)) and item.get("presence") in ("both", None) else None


def eds_largest_change(data):
    """The largest change of a common element over every defect sample: (sample_id, element, delta %p) or None.
    Taken from each sample's rows (not its own summary), so no sample is left out.  'Common' is the comparison
    engine's own rule (modules/eds/comparison.py): an element whose mass change could be computed, i.e. present on
    both sides (presence 'both'); the same rule as the engine's max_common_delta."""
    best = None
    for comp in data.get("comparisons") or []:
        for item in comp.get("rows") or []:
            delta = eds_common_delta(item)
            if delta is not None:
                if best is None or abs(delta) > abs(best[2]):
                    best = (str(comp.get("sample_id", "")), item.get("element", ""), delta)
    return best


def eds_summary(data):
    if "comparisons" in data:
        comps = data.get("comparisons") or []
        parts = [f"불량부 {len(comps)}개 비교"]
        largest = eds_largest_change(data)
        if largest:
            parts.append(f"가장 큰 변화 {largest[1]} {largest[2]:+.2f}%p (불량부 {largest[0]})")
        tops = [(str(c.get("sample_id", "")), _top_candidate(c.get("analysis"))) for c in comps]
        tops = [(sid, t) for sid, t in tops if t]
        if tops:
            names = sorted({t[0] for _, t in tops})
            parts.append("불량부 1순위 후보 " + ", ".join(names[:3]) + (f" 외 {len(names) - 3}종" if len(names) > 3 else ""))
        return " · ".join(parts)
    top = _top_candidate(data)
    return f"1순위 후보 {top[0]} (유사도 {top[1]:.1f})" if top and top[1] is not None else "물질 후보 분석"


# ------------------------------------------------------------------------ DIDOV
def didov_records(project):
    out = []
    for path in _files(project, "statistics_tool", "*/재현기록.json"):
        data = _json(path)
        if isinstance(data, dict) and "chart" in data:
            data["_folder"] = path.parent
            out.append(data)
    return out


# ----------------------------------------------------------------------- status
def image_inputs(project):
    screen = _screen.get()
    known = (screen or {}).get("present")
    there = Path.is_file if screen is None else still_there
    return [p for p in project.inputs() if p.suffix.lower() in IMAGE_TYPES
            and (there(p) if known is None else p in known)]


def _fmt(v, digits=3):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return str(v)
    return f"{f:.{digits}f}".rstrip("0").rstrip(".")


# Which result answers the question first: judgments, then composition, then measurements.
CONCLUSION_ORDER = ["comparison", "eds", "metrology", "ocr", "image"]   # 단계 8: 측정 데이터 분석은 옛 기록 표시만


def conclusions(status, titles=None):
    """[(tool title, summary)] of finished steps, most decisive first (두괄식 reports)."""
    titles = titles or {}
    return [(titles.get(t, t), status[t]["summary"]) for t in CONCLUSION_ORDER
            if status.get(t, {}).get("done") and status[t].get("summary")]


def case_status(project):
    """tool id -> dict(done, count, summary).  Never raises for unreadable results."""
    status = {}

    def put(tool, count, summary):
        status[tool] = dict(done=count > 0, count=count, summary=summary if count else "")

    image_files = _files(project, "image", "*.xlsx")
    put("image", len(image_files), f"사진 대장 {len(image_files)}개")
    try:
        _, headers, rows = latest_ocr(project)
    except Exception:
        headers, rows = [], []
    ocr_count = len(_files(project, "ocr", "*.xlsx"))
    put("ocr", ocr_count, f"이미지 {len(rows)}장 · 측정 항목 {len(headers)}개" if rows else f"Excel {ocr_count}개")
    met = metrology_records(project)
    put("metrology", len(met), f"이미지 {len(met)}장 · 측정 {sum(len(r['measurements']) for r in met)}개")
    eds = eds_records(project)
    eds_any = len(_files(project, "eds", "*.*"))
    put("eds", eds_any, eds_summary(eds[-1]) if eds else f"보고서 {eds_any}개")
    cmp_records = comparison_records(project)
    groups = group_comparison_records(project)
    overlays = overlay_records(project)
    tables = table_records(project)
    summary = ""

    def saved(record):
        return record["_path"].stat().st_mtime if "_path" in record else record["_folder"].stat().st_mtime

    newest = max([(saved(r), kind, r) for kind, records in
                  (("table", tables[-1:]), ("group", groups[-1:]), ("overlay", overlays[-1:]),
                   ("pair", cmp_records[-1:])) for r in records],
                 key=lambda x: x[0], default=None)

    def group_line():
        lead = representative_group(groups)
        return " · ".join(x for x in (lead["conclusion"].get("headline", ""), observation_note(groups, lead)) if x)

    # 정상·불량 비교: 비교표 기록과 구 여러장 비교 기록이 둘 다 있으면 최신 저장이 대표, 다른 쪽은 보조로 (시안 7절)
    if newest and newest[1] == "table":
        summary = tables[-1]["headline"] + (f" · 보조(이전 여러장 비교): {group_line()}" if groups else "")
    elif newest and newest[1] == "group":
        summary = group_line() + (f" · 보조(비교표): {tables[-1]['headline']}" if tables else "")
    elif newest and newest[1] == "overlay":
        summary = overlay_summary(overlays[-1])
    elif cmp_records:
        c = cmp_records[-1].get("comparison") or {}
        if c:
            summary = (f"{c.get('mode', '')} {_fmt(c.get('normal'))} → {_fmt(c.get('defect'))} {c.get('unit', '')}"
                       + (f" ({_fmt(c.get('percent'), 1)}%)" if c.get("percent") is not None else ""))
        else:
            summary = "영상 관찰 기록"
    put("comparison", len(cmp_records) + len(groups) + len(overlays) + len(tables), summary)
    # 측정 데이터 분석 도구는 없어짐(단계 8): 옛 기록은 지우지 않고 ‘있음’만 — 파일은 결과 목록에서 열고, 결론은 통합
    # 보고서·PPT의 옛 기록 칸에서 (data_verdict, 읽기 전용)
    didov = didov_records(project)
    put("statistics_tool", len(didov), f"이전 측정 데이터 분석 기록 있음 ({len(didov)}건)" if didov else "")
    return status


def next_step(project, status):
    images = image_inputs(project)
    if not project.inputs():
        return "원본 파일(이미지·EDS 결과·측정 표)을 추가하세요."
    done = sum(1 for s in status.values() if s["done"])
    if done >= 2:
        tip = " 사진 대장이 필요하면 ‘이미지 Excel 정리’를 사용하세요." if images and not status["image"]["done"] else ""
        return f"결과 {done}단계가 저장되어 있습니다. ‘통합 보고서 만들기’로 한 파일에 묶을 수 있습니다.{tip}"
    if images and not status["image"]["done"]:
        return "이미지가 등록되어 있습니다. ‘이미지 Excel 정리’로 사진 대장을 만드세요."
    if images and not (status["ocr"]["done"] or status["metrology"]["done"]):
        return "사진에 치수가 표시되어 있다면 ‘측정값 자동 읽기’를, 없다면 ‘직접 측정’을 사용하세요."
    return "필요한 도구를 왼쪽에서 선택하세요. 사용하지 않는 단계는 건너뛰어도 됩니다."


# ----------------------------------------------------------------------- ledger
def _cell_pixels(width, height):
    org = organizer()
    return org.excel_column_width_to_pixels(width), org.excel_row_height_to_pixels(height)


def _png_bytes(path):
    org = organizer()
    with org._open_image_any_format(Path(path)) as image:
        try:
            image.seek(0)
        except (AttributeError, EOFError):
            pass
        frame = image.copy()
    frame, _ = org.preview_8bit(frame)        # 16-bit: a stretched preview, never a clipped white picture
    if frame.mode not in ("RGB", "RGBA", "L", "LA"):
        frame = frame.convert("RGBA" if "A" in frame.getbands() else "RGB")
    buffer = io.BytesIO()
    frame.save(buffer, format="PNG")
    return buffer, frame.size


def write_ledger(workbook, images, values_by_file, headers, *, title="사진·측정값",
                 column_width=17.0, row_height=80.0):
    """Add one sheet: one row per image with its photo and measured values.  Returns images inserted."""
    org = organizer()
    sheet = workbook.add_worksheet(title)
    bold = workbook.add_format({"bold": True, "bg_color": "#EAF1F6", "border": 1, "align": "center",
                                "valign": "vcenter", "text_wrap": True})
    cell = workbook.add_format({"border": 1, "valign": "vcenter", "text_wrap": True})
    big = workbook.add_format({"bold": True, "font_size": 14})
    avg = workbook.add_format({"bold": True, "border": 1, "bg_color": "#F4F8F6", "num_format": "0.000"})
    pending = getattr(values_by_file, "pending", {})
    used = [h for h in headers if any(h in values_by_file.get(image_key(p), {}) or h in pending.get(image_key(p), {})
                                      for p in images)]
    issues = getattr(values_by_file, "issues", {})
    wait = workbook.add_format({"border": 1, "valign": "vcenter", "bg_color": "#FFF2CC", "font_color": "#9C6500",
                                "text_wrap": True})
    sheet.write(0, 0, f"{title} 대장 (사진 1장당 1행)", big)
    columns = ["시료", "사진", "파일명", *used, "값 연결"]
    for col, name in enumerate(columns):
        sheet.write(1, col, name, bold)
    sheet.set_column(0, 0, 10)
    sheet.set_column(1, 1, column_width)
    sheet.set_column(2, 2, 22)
    sheet.set_column(3, 3 + max(len(used) - 1, 0), 13)
    sheet.set_row(1, 30)
    sheet.freeze_panes(2, 3)
    _print_setup(sheet, 1)
    cell_w, cell_h = _cell_pixels(column_width, row_height)
    ordered = [item for _, items in org.organize_paths(images) for item in items]
    shown_names = display_names([item.path for item in ordered])
    inserted = 0
    formats = {}
    for index, item in enumerate(ordered):
        row = index + 2
        sheet.set_row(row, row_height)
        sheet.write_string(row, 0, item.group, cell)
        sheet.write_string(row, 2, shown_names[image_key(item.path)], cell)
        try:
            data, (w, h) = _png_bytes(item.path)
            sheet.insert_image(row, 1, item.path.stem + ".png", {
                "image_data": data, "x_scale": cell_w / w, "y_scale": cell_h / h, "object_position": 1})
            inserted += 1
        except Exception as exc:  # keep going; the cell says what happened
            sheet.write_string(row, 1, f"사진 삽입 실패\n{exc}"[:200], cell)
        values = values_by_file.get(image_key(item.path), {})
        problems = issues.get(image_key(item.path), [])
        sheet.write_string(row, 3 + len(used), " / ".join(problems) if problems else (LINKED if values else "저장된 값 없음"),
                           cell)
        waiting = pending.get(image_key(item.path), {})
        for col, header in enumerate(used, 3):
            if header in values:
                value, fmt = values[header]
                key = fmt or "General"
                if key not in formats:
                    formats[key] = workbook.add_format({"border": 1, "valign": "vcenter", "num_format": key})
                sheet.write_number(row, col, value, formats[key])
            elif header in waiting:     # read but not approved: its reason, never a number or in the average
                sheet.write_string(row, col, f"{RECHECK} · {waiting[header][1]}"[:120], wait)
            else:
                sheet.write_blank(row, col, None, cell)
    if ordered and used:
        last = len(ordered) + 2
        sheet.write_string(last, 2, "평균", avg)
        for col, header in enumerate(used, 3):
            column = [values_by_file.get(image_key(item.path), {}).get(header) for item in ordered]
            fmt = next((c[1] for c in column if c), "0.000") or "0.000"
            key = ("avg", fmt)
            if key not in formats:
                formats[key] = workbook.add_format({"bold": True, "border": 1, "bg_color": "#F4F8F6", "num_format": fmt})
            letter = _col_letter(col)
            sheet.write_formula(last, col, f'=IFERROR(AVERAGE({letter}3:{letter}{last}),"")', formats[key],
                                _average([c[0] for c in column if c]))
    return inserted


def _print_setup(sheet, header_row=None):
    """A4 landscape, fit to one page wide, header row repeated on every page."""
    sheet.set_paper(9)
    sheet.set_landscape()
    sheet.fit_to_pages(1, 0)
    sheet.set_margins(left=0.4, right=0.4, top=0.5, bottom=0.5)
    if header_row is not None:
        sheet.repeat_rows(header_row)


def _average(values):
    nums = [v for v in values if isinstance(v, (int, float))]
    return sum(nums) / len(nums) if nums else ""


def _col_letter(index):
    letters = ""
    index += 1
    while index:
        index, rem = divmod(index - 1, 26)
        letters = chr(65 + rem) + letters
    return letters


def ledger_extension(project, *, column_width=17.0, row_height=80.0):
    """Return a create_excel(extend_workbook=...) callable, or None when no values are saved."""
    headers, records = measurement_records(project)
    if not headers:
        return None

    def extend(workbook, results):
        images = [r.path for r in results if getattr(r, "success", False)]
        if not images:
            return 0
        values = link_values(records, images)
        return write_ledger(workbook, images, values, headers, column_width=column_width, row_height=row_height)

    return extend


# ------------------------------------------------------------------ case report
def build_report(project, titles=None, purpose=None):
    """Write 통합보고서 xlsx with every result the case has.  Returns the path."""
    import xlsxwriter

    from .core import discover
    titles = {**{t.id: t.title for t in discover()[0]}, **(titles or {})}
    status = case_status(project)
    out_dir = project.output_dir(REPORT_TOOL)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    safe = re.sub(r'[\\/:*?"<>|]', "_", project.name)[:40]
    target = check_output(out_dir / f"통합보고서_{safe}_{stamp}.xlsx", (), project)
    temp = out_dir / f".{target.stem}.tmp.xlsx"
    images = image_inputs(project)
    headers, values = measurement_map(project)
    ocr_path, ocr_headers, ocr_rows = latest_ocr(project)
    met = metrology_records(project)
    cmp_records = comparison_records(project)
    groups = group_comparison_records(project)
    eds = eds_records(project)
    didov = didov_records(project)
    try:
        with xlsxwriter.Workbook(str(temp)) as book:
            big = book.add_format({"bold": True, "font_size": 16})
            h2 = book.add_format({"bold": True, "font_size": 12, "font_color": "#15624f"})
            head = book.add_format({"bold": True, "bg_color": "#EAF1F6", "border": 1, "text_wrap": True,
                                    "valign": "vcenter"})
            cell = book.add_format({"border": 1, "text_wrap": True, "valign": "top"})
            num = book.add_format({"border": 1, "num_format": "0.000"})
            done_f = book.add_format({"border": 1, "font_color": "#1e7b4f", "bold": True})
            todo_f = book.add_format({"border": 1, "font_color": "#8a96a3"})
            muted = book.add_format({"font_color": "#52677b", "text_wrap": True})
            note = book.add_format({"font_color": "#52677b"})

            # 1. summary
            s = book.add_worksheet("요약")
            s.set_column(0, 0, 14)
            s.set_column(1, 1, 22)
            s.set_column(2, 2, 10)
            s.set_column(3, 3, 70)
            s.write(0, 0, f"통합 분석 보고서 · {project.name}", big)
            s.write(1, 0, f"작성 {datetime.now():%Y-%m-%d %H:%M} · 원본 {len(project.inputs())}개", muted)
            key = conclusions(status, titles)
            s.write(2, 0, "결론 · " + (key[0][1] if key else "저장된 결과가 없습니다"),
                    book.add_format({"bold": True, "font_color": "#A50034", "font_size": 12}))
            row = 3
            if purpose:
                s.write(row, 0, "목적 · " + purpose, book.add_format({"bold": True}))
                row += 1
            row += 1
            s.write(row, 0, "핵심 결론", book.add_format({"bold": True, "font_size": 12}))
            row += 1
            for i, (t, text) in enumerate(key, 1):
                s.write(row, 0, f"{i}. {t}", book.add_format({"bold": i == 1}))
                s.merge_range(row, 1, row, 3, text, book.add_format({"bold": i == 1, "text_wrap": True}))
                row += 1
            row += 1
            for col, name in enumerate(["단계", "도구", "상태", "핵심 내용"]):
                s.write(row, col, name, head)
            row += 1
            for group, tool in STEPS:
                st = status.get(tool, {})
                s.write(row, 0, group, cell)
                s.write(row, 1, titles.get(tool, tool), cell)
                s.write(row, 2, "완료" if st.get("done") else "미진행", done_f if st.get("done") else todo_f)
                s.write(row, 3, st.get("summary", ""), cell)
                row += 1
            s.merge_range(row + 1, 0, row + 1, 3, "사용하지 않은 단계는 비워 두었습니다. 각 시트는 해당 도구가 저장한 결과에서 만들었습니다.", muted)
            s.set_column(3, 3, 62)
            _print_setup(s, 3)

            # 2. photo + values
            if images:
                write_ledger(book, images, values, headers)

            # 3. OCR table
            if ocr_rows:
                o = book.add_worksheet("측정값 (OCR)")
                o.write(0, 0, f"측정값 자동 읽기 결과 · {ocr_path.name}", h2)
                cols = ["시료", "파일명", *ocr_headers]
                for col, name in enumerate(cols):
                    o.write(1, col, name, head)
                o.set_column(0, 1, 18)
                o.set_column(2, 1 + len(cols), 13)
                fmts = {}
                for r_i, rec in enumerate(ocr_rows, 2):
                    o.write(r_i, 0, rec["sample"], cell)
                    o.write(r_i, 1, rec["file"], cell)
                    for c_i, header in enumerate(ocr_headers, 2):
                        if header in rec["values"]:
                            value, fmt = rec["values"][header]
                            fmts.setdefault(fmt, book.add_format({"border": 1, "num_format": fmt or "General"}))
                            o.write_number(r_i, c_i, value, fmts[fmt])
                        elif header in rec.get("review", {}):
                            o.write_string(r_i, c_i, f"{RECHECK} · {rec['review'][header][1]}"[:120], cell)
                last = len(ocr_rows) + 2
                o.write(last, 1, "평균", head)
                for c_i, header in enumerate(ocr_headers, 2):
                    letter = _col_letter(c_i)
                    cells = [rec["values"].get(header) for rec in ocr_rows]
                    fmt = next((c[1] for c in cells if c), "0.000") or "0.000"
                    fmts.setdefault(("avg", fmt), book.add_format({"border": 1, "bold": True, "num_format": fmt}))
                    o.write_formula(last, c_i, f'=IFERROR(AVERAGE({letter}3:{letter}{last}),"")', fmts[("avg", fmt)],
                                    _average([c[0] for c in cells if c]))
                _print_setup(o, 1)

            # 4. direct measurement
            if met:
                m = book.add_worksheet("직접 측정")
                m.write(0, 0, "직접 측정 결과 (영상면 기준)", h2)
                for col, name in enumerate(["이미지", "번호", "항목", "방향", "측정값", "단위", "축척 방식"]):
                    m.write(1, col, name, head)
                m.set_column(0, 0, 26)
                m.set_column(1, 6, 12)
                r_i = 2
                for rec in met:
                    for n, meas in enumerate(rec["measurements"], 1):
                        m.write(r_i, 0, Path(rec.get("source_path", "")).name, cell)
                        m.write(r_i, 1, n, cell)
                        m.write(r_i, 2, meas.get("mode", ""), cell)
                        m.write(r_i, 3, meas.get("axis", ""), cell)
                        if isinstance(meas.get("value"), (int, float)):
                            m.write_number(r_i, 4, meas["value"], num)
                        m.write(r_i, 5, meas.get("unit", ""), cell)
                        m.write(r_i, 6, (rec.get("calibration") or {}).get("method", ""), cell)
                        r_i += 1
                _print_setup(m, 1)

            # 5. normal vs defect images
            if cmp_records:
                c = book.add_worksheet("정상·불량 비교")
                c.write(0, 0, "정상부·불량부 비교 (차이 = 불량 − 정상)", h2)
                for col, name in enumerate(["정상부 이미지", "불량부 이미지", "항목", "단위", "정상", "불량", "차이", "변화율(%)", "관찰 내용"]):
                    c.write(1, col, name, head)
                c.set_column(0, 1, 22)
                c.set_column(2, 7, 11)
                c.set_column(8, 8, 40)
                r_i = 2
                for rec in cmp_records:
                    comp = rec.get("comparison") or {}
                    c.write(r_i, 0, Path((rec.get("normal") or {}).get("image", "")).name, cell)
                    c.write(r_i, 1, Path((rec.get("defect") or {}).get("image", "")).name, cell)
                    c.write(r_i, 2, comp.get("mode", "영상 관찰"), cell)
                    c.write(r_i, 3, comp.get("unit", ""), cell)
                    for col, key in ((4, "normal"), (5, "defect"), (6, "difference"), (7, "percent")):
                        if isinstance(comp.get(key), (int, float)):
                            c.write_number(r_i, col, comp[key], num)
                    c.write(r_i, 8, rec.get("observation", ""), cell)
                    r_i += 1
                _print_setup(c, 1)
                picture = cmp_records[-1]["_folder"] / "정상부_불량부.png"
                if picture.is_file():
                    c.write(r_i + 1, 0, "최근 비교 이미지", h2)
                    c.insert_image(r_i + 2, 0, str(picture), {"x_scale": 0.55, "y_scale": 0.55})

            # 5a. 정상·불량 비교표 (측정값 자동 읽기의 태그 비교, 단계 6): 1페이지 요약과 같은 결론·표·주의
            tables = table_records(project)
            if tables:
                rec = tables[-1]
                t = book.add_worksheet(TABLE_TITLE)
                t.set_column(0, 0, 22)
                t.set_column(1, 4, 15)
                t.set_column(5, 5, 12)
                t.set_column(6, 6, 42)
                t.write(0, 0, f"{TABLE_TITLE} (차이 = 불량 − 정상) · 정상 {rec.get('normal_images', 0)}장 · "
                              f"불량 {rec.get('defect_images', 0)}장", h2)
                over_f = book.add_format({"bold": True, "font_color": "#C0392B", "text_wrap": True})
                r_i = 1
                for item in rec.get("items") or []:
                    over = (item.get("judgement") or {}).get("level") == "over"
                    t.write(r_i, 0, ("[기준 초과] " if over else "") + item.get("conclusion", ""),
                            over_f if over else book.add_format({"bold": True}))
                    r_i += 1
                r_i += 1
                for col, name in enumerate(one_page().HEADS):
                    t.write(r_i, col, name, head)
                r_i += 1
                over_cell = book.add_format({"border": 1, "text_wrap": True, "bold": True, "font_color": "#C0392B"})
                for level, cells in one_page().table(rec):
                    for col, v in enumerate(cells):
                        t.write_string(r_i, col, v, over_cell if level == "over" else cell)
                    r_i += 1
                r_i += 1
                for line in rec.get("badges") or []:
                    t.write(r_i, 0, line, book.add_format({"font_color": "#B54708"}))
                    r_i += 1
                for line in rec.get("notes") or []:
                    t.write(r_i, 0, line, note)
                    r_i += 1
                _print_setup(t, 1)

            # 5c. two images of the same place
            overlays = overlay_records(project)
            if overlays:
                g = book.add_worksheet("두 장 겹쳐 비교")
                rec = overlays[-1]
                g.set_column(0, 1, 8)
                g.set_column(2, 3, 18)
                g.set_column(4, 5, 12)
                roles = overlay_roles(rec)
                g.write(0, 0, f"{roles['title']} (차이 = {roles['difference']})", h2)
                g.write(1, 0, "결론 · " + overlay_summary(rec), book.add_format({"bold": True, "font_color": "#A50034"}))
                g.write(2, 0, f"{roles['a_label']} {rec['a']['file']} · {roles['b_label']} {rec['b']['file']} · "
                              f"{rec.get('note') or ''}", note)
                g.set_column(6, 6, 40)
                for col, name in enumerate(overlay_head(rec)):
                    g.write(4, col, name, head)
                rows = overlay_rows(rec)
                for r_i, values in enumerate(rows, 5):
                    for col, v in enumerate(values):
                        g.write(r_i, col, v, cell)
                r_i = 6 + len(rows)
                for name in ("나란히.png", "차이_강조.png"):
                    picture = rec["_folder"] / name
                    if picture.is_file():
                        from PIL import Image as _Image
                        with _Image.open(picture) as im:
                            k = min(1.0, 900 / im.width)
                            rows_used = int(im.height * k / 20) + 2
                        g.insert_image(r_i, 0, str(picture), {"x_scale": k, "y_scale": k})
                        r_i += rows_used
                _print_setup(g, 4)

            # 5b. normal vs defect over many images
            if groups:
                g = book.add_worksheet("정상·불량 여러장 비교")
                rec = representative_group(groups)
                later = observation_note(groups, rec)
                g.set_column(0, 0, 6)
                g.set_column(1, 1, 16)
                g.set_column(2, 2, 6)
                g.set_column(3, 4, 22)
                g.set_column(5, 7, 10)
                g.set_column(8, 8, 14)
                g.write(0, 0, "정상부 vs 불량부 측정값 비교 (여러 장, 차이 = 불량 − 정상)"
                        + (f" · {later}" if later else ""), h2)
                g.write(1, 0, "결론 · " + rec["conclusion"].get("headline", ""),
                        book.add_format({"bold": True, "font_color": "#A50034"}))
                n = {side: sum(1 for i in rec.get("images") or [] if i.get("side") == side) for side in ("normal", "defect")}
                g.write(2, 0, f"등록 사진 정상부 {n['normal']}장 · 불량부 {n['defect']}장 (항목별로 실제 쓴 수는 표의 n·사용 사진) · "
                              f"{(rec.get('design') or {}).get('state') or ''} · {rec.get('test', '')}", note)
                for col, name in enumerate(GROUP_HEAD):
                    g.write(4, col, name, head)
                rows = group_rows(rec)
                for r_i, values in enumerate(rows, 5):
                    for col, v in enumerate(values):
                        g.write(r_i, col, v, cell)
                r_i = 6 + len(rows)
                excluded = group_excluded_rows(rec)
                if excluded:
                    g.write(r_i, 0, f"비교에서 뺀 값 {len(excluded)}개: 파일·값·사유는 ‘여러장 비교 제외값’ 시트", note)
                    r_i += 1
                for line in rec["conclusion"].get("notes") or []:
                    g.write(r_i, 0, line, note)
                    r_i += 1
                if excluded:
                    x = book.add_worksheet("여러장 비교 제외값")
                    x.set_column(0, 0, 6)
                    x.set_column(1, 2, 12)
                    x.set_column(3, 3, 36)
                    x.set_column(4, 5, 10)
                    x.set_column(6, 6, 30)
                    x.write(0, 0, "정상·불량 여러장 비교에서 뺀 값 (계산에 쓰지 않음, 확인·수정하면 포함)", h2)
                    for col, name in enumerate(EXCLUDED_HEAD):
                        x.write(2, col, name, head)
                    for x_i, values in enumerate(excluded, 3):
                        for col, v in enumerate(values):
                            x.write(x_i, col, v, cell)
                    _print_setup(x, 2)
                chart = rec["_folder"] / "항목별_비교.png"
                if chart.is_file():
                    g.insert_image(r_i + 1, 0, str(chart), {"x_scale": 0.7, "y_scale": 0.7})
                _print_setup(g, 4)

            # 6. EDS
            if eds:
                e = book.add_worksheet("EDS")
                e.set_column(0, 0, 16)
                e.set_column(1, 3, 13)
                e.set_column(4, 4, 18)
                r_i = 0
                data = eds[-1]
                e.write(r_i, 0, f"EDS 성분 분석 · {data['_path'].name}", h2)
                r_i += 1
                e.write(r_i, 0, eds_summary(data), note)
                r_i += 2
                if "comparisons" in data:
                    for comp in data["comparisons"]:
                        e.write(r_i, 0, f"불량부 {comp.get('sample_id', '')} vs 정상부 (Mass %, 차이 = 불량 − 정상 %p)", h2)
                        r_i += 1
                        for col, name in enumerate(["원소", "정상", "불량", "차이(%p)", "비고"]):
                            e.write(r_i, col, name, head)
                        r_i += 1
                        for item in comp.get("rows", []):
                            mass = item.get("mass") or {}
                            e.write(r_i, 0, item.get("element", ""), cell)
                            for col, key in ((1, "normal"), (2, "defect"), (3, "delta")):
                                if isinstance(mass.get(key), (int, float)):
                                    e.write_number(r_i, col, mass[key], num)
                                else:
                                    e.write(r_i, col, "미입력", cell)
                            e.write(r_i, 4, {"defect_only": "불량부에만 있음", "normal_only": "정상부에만 있음"}.get(item.get("presence"), ""), cell)
                            r_i += 1
                        top = _top_candidate(comp.get("analysis"))
                        if top:
                            e.write(r_i, 0, f"불량부 1순위 물질 후보: {top[0]} (조성 유사도 {top[1]:.1f}, 확률 아님)", note)
                        r_i += 2
                else:
                    for col, name in enumerate(["순위", "물질 후보", "조성 유사도"]):
                        e.write(r_i, col, name, head)
                    r_i += 1
                    for rank, cand in enumerate((data.get("candidates") or [])[:5], 1):
                        e.write(r_i, 0, rank, cell)
                        e.write(r_i, 1, cand.get("material", {}).get("name", ""), cell)
                        if isinstance(cand.get("score"), (int, float)):
                            e.write_number(r_i, 2, cand["score"], num)
                        r_i += 1
                e.write(r_i + 1, 0, "조성 유사도는 확률·정확도가 아닙니다. EDS만으로 물질을 확정할 수 없습니다.", note)
                _print_setup(e)

            # 7. data analysis verdicts
            if didov:
                d = book.add_worksheet("데이터 분석")
                d.set_column(0, 0, 100)
                _print_setup(d)
                vm = verdict_module()
                r_i = 0
                for rec in reversed(didov[-3:]):
                    v = vm.verdict(rec)
                    question = (rec.get("config") or {}).get("question") or rec.get("chart", {}).get("mode", "")
                    d.write(r_i, 0, f"{question} · {rec.get('chart', {}).get('y', '')}", h2)
                    d.write(r_i + 1, 0, f"[{v['label']}] {v['headline']}", book.add_format({"bold": True, "font_size": 12}))
                    r_i += 2
                    for line in v["evidence"]:
                        d.write(r_i, 0, "· " + line)
                        r_i += 1
                    if v["caution"]:
                        d.write(r_i, 0, "주의 · " + v["caution"], muted)
                        r_i += 1
                    if v["next"]:
                        d.write(r_i, 0, "다음 확인 · " + v["next"], muted)
                        r_i += 1
                    chart = rec["_folder"] / "차트.png"
                    if chart.is_file():
                        d.insert_image(r_i, 0, str(chart), {"x_scale": 0.6, "y_scale": 0.6})
                        r_i += 22
                    r_i += 2
        temp.replace(target)
    finally:
        temp.unlink(missing_ok=True)
    return target
