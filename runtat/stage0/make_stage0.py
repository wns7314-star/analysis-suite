"""단계 0 xlsx 2개를 씀: 가짜_MES_일정.xlsx(일정 · TAT 시트) · 기대값표.xlsx.  실행: python runtat/stage0/make_stage0.py"""
import sys
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import stage0_data as S

HEAD, FLAG = PatternFill("solid", fgColor="DDE6F0"), PatternFill("solid", fgColor="FFF2CC")


def head(cell):
    cell.font, cell.fill = Font(bold=True), HEAD
    cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)


def write_source(path):
    wb = Workbook()
    ws = wb.active
    ws.title = "일정"
    ws["B1"] = "※ 전부 가짜 데이터 (시트 구조만 실제와 같음)"
    for i, name in enumerate(S.ATTRS):
        for r in (2, 3, 4):
            head(ws.cell(r, 2 + i, name))
    for i, triple in enumerate(S.PROCESSES):
        for r, v in zip((2, 3, 4), triple):
            head(ws.cell(r, 8 + i, v))
    for r, row in enumerate(S.ROWS, 5):
        for c, v in enumerate(row, 2):
            if v is None:
                continue
            cell = ws.cell(r, c, v)
            if hasattr(v, "year"):
                cell.number_format = "m/d"                       # 실제 파일처럼: 값에는 시각까지 있고 화면에는 월/일만
    for c in range(2, 8 + len(S.PROCESSES)):
        ws.column_dimensions[get_column_letter(c)].width = 18 if c in (2, 14) else 13
    ws.column_dimensions["A"].width = 3
    ws.freeze_panes = "H5"

    ws = wb.create_sheet("TAT")
    for c, v in enumerate(S.TAT_HEADER, 2):
        head(ws.cell(2, c, v))
    for r, (key, days) in enumerate(S.TAT, 3):
        ws.cell(r, 2, key)
        ws.cell(r, 3, days)
    ws.column_dimensions["B"].width, ws.column_dimensions["C"].width = 26, 12
    wb.save(path)


def write_expected(path):
    wb = Workbook()
    wb.remove(wb.active)
    for title, note, header, rows in [
        ("LOT별", "※ 손계산 기대값. ? = 계산하지 않음 (0 아님). TAT = 완성일 − 투입일, 경과 = 기준일 − 투입일 (일, 투입일 0일). 투입일 = 1000 진행일.",
         S.LOT_FIELDS, S.EXPECTED_LOTS),
        ("요약", "※ 손계산 기대값.", ["항목", "기대값"], S.EXPECTED_SUMMARY),
        ("문제 목록", "※ 일정 시트에서 나와야 하는 문제 전부.", S.ISSUE_FIELDS, S.EXPECTED_ISSUES),
        ("기준", "※ 기준 시각이 바뀌면 진행 중 LOT의 경과와 판정이 바뀜.", ["항목", "값"], [("기준 시각", S.REF_TIME)]),
    ]:
        ws = wb.create_sheet(title)
        ws["A1"] = note
        ws["A1"].font = Font(italic=True, color="806000")
        for c, v in enumerate(header, 1):
            head(ws.cell(2, c, v))
        for r, row in enumerate(rows, 3):
            for c, v in enumerate(row, 1):
                cell = ws.cell(r, c, v)
                if hasattr(v, "year"):
                    cell.number_format = "yyyy-mm-dd hh:mm" if hasattr(v, "hour") else "yyyy-mm-dd"
                if title == "LOT별" and row[-1]:
                    cell.fill = FLAG
        for c, v in enumerate(header, 1):
            longest = max([len(str(v))] + [len(str(row[c - 1] or "")) for row in rows])
            ws.column_dimensions[get_column_letter(c)].width = min(max(9, longest * 1.5 + 3), 36)
        ws.freeze_panes = "C3" if title == "LOT별" else "A3"
    wb.save(path)


if __name__ == "__main__":
    write_source(HERE / "가짜_MES_일정.xlsx")
    write_expected(HERE / "기대값표.xlsx")
    print("저장: 가짜_MES_일정.xlsx · 기대값표.xlsx   → 이어서 check_stage0.py 를 실행하세요")
