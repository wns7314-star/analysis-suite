"""MES Excel을 읽어 문제 위치를 HTML 미리보기로 보여 줌.  원본은 바꾸지 않는다.

  python runtat/stage1/read_mes.py 파일.xlsx --out 미리보기.html
  자동으로 못 맞추면:  --sheet 일정 --header-row 2 --field "조회대상 LOT=C" --process-start H
  열 맞추기 저장/재사용:  --save-preset 양식.json  /  --preset 양식.json (폴더를 주면 제목이 맞는 양식을 고름)
종료 코드: 0 오류 없음, 1 오류 칸 있음, 2 열 맞추기 필요, 3 파일을 못 엶
"""
import argparse
import sys
from datetime import date, datetime
from pathlib import Path

from openpyxl.utils import column_index_from_string

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[2] / "modules/runtat")]
import mes_reader as M
import preview


def column(v):
    try:
        return column_index_from_string(v.strip().upper())
    except ValueError:
        raise argparse.ArgumentTypeError(f"열 글자가 아니에요: {v}") from None


def field(v):
    name, sep, col = v.rpartition("=")
    if not sep:
        raise argparse.ArgumentTypeError('"항목=열" 형식으로 써 주세요 (예: "조회대상 LOT=C")')
    return name.strip(), column(col)


def when(v):
    """날짜만 쓰면 date, 시각까지 쓰면(00:00 포함) datetime."""
    for kind in (date, datetime):
        try:
            return kind.fromisoformat(v)
        except ValueError:
            pass
    raise argparse.ArgumentTypeError("예: 2026-12-18T08:00 또는 2026-12-18")


def choose_preset(book, path):
    path = Path(path)
    if not path.is_dir():
        return M.load_preset(book, path)
    fits = []
    for p in sorted(path.glob("*.json")):
        try:
            fits.append(M.load_preset(book, p))
        except M.LayoutError:
            continue
    if not fits:
        return M.find_layout(book)
    if any({**vars(f), "how": ""} != {**vars(fits[0]), "how": ""} for f in fits):
        raise M.LayoutError("이 파일에 맞는 열 맞추기가 여러 개예요. 하나를 지정해 주세요: " + ", ".join(f.how for f in fits))
    return fits[0]


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("file")
    ap.add_argument("--out", help="미리보기 HTML 저장 위치 (기본: 지금 폴더의 MES_미리보기.html)", default="MES_미리보기.html")
    ap.add_argument("--ref", type=when, help="기준 시각 (기본: 지금). 00:00도 그 시각 그대로, 날짜만 쓰면 그날 끝까지")
    ap.add_argument("--sheet")
    ap.add_argument("--header-row", type=int, help="제목 세 행 중 첫 행")
    ap.add_argument("--data-row", type=int)
    ap.add_argument("--field", type=field, action="append", default=[], metavar="항목=열")
    ap.add_argument("--process-start", type=column, metavar="열")
    ap.add_argument("--tat-sheet")
    ap.add_argument("--tat-key", type=column, default=2, metavar="열")
    ap.add_argument("--tat-value", type=column, default=3, metavar="열")
    ap.add_argument("--preset")
    ap.add_argument("--save-preset")
    a = ap.parse_args(argv)
    out = Path(a.out)
    if out.suffix.lower() not in (".html", ".htm"):
        ap.error("--out 은 .html 파일이어야 해요")                      # 원본 Excel을 덮어쓰지 않게
    if a.save_preset and Path(a.save_preset).suffix.lower() != ".json":
        ap.error("--save-preset 은 .json 파일이어야 해요")
    if a.preset and (a.sheet or a.header_row or a.data_row or a.field or a.process_start):
        ap.error("--preset 과 직접 지정은 함께 쓸 수 없어요")
    try:
        book = M.Book(a.file)
    except M.ReadError as error:
        print(error)
        return 3
    try:
        if a.preset:
            layout = choose_preset(book, a.preset)
        else:
            layout = M.find_layout(book, a.sheet, a.header_row, a.data_row, dict(a.field), a.process_start,
                                   a.tat_sheet, a.tat_key, a.tat_value)
        result = M.read(book, layout, a.ref)
    except M.LayoutError as error:
        command = f'python runtat/stage1/read_mes.py "{book.path.name}" --sheet 일정 --header-row 2 --field "조회대상 LOT=C" --process-start H'
        out.write_text(preview.layout_html(book, error, command), encoding="utf-8")
        print(f"열 맞추기 필요 · {error}\n미리보기: {out}")
        return 2
    if a.save_preset:
        M.save_preset(book, layout, a.save_preset)
    out.write_text(preview.result_html(book, result), encoding="utf-8")
    print(preview.headline(result))
    for i in result.issues:
        if i.level != M.INFO:
            print(f"  {i.level} {i.sheet}!{i.cell} [{i.column}] {i.kind}: {i.value} — {i.message}")
    print(f"미리보기: {out}")
    return 1 if any(i.level == M.ERROR for i in result.issues) else 0


if __name__ == "__main__":
    sys.exit(main())
