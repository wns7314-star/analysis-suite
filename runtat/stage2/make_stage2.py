"""단계 2 xlsx 2개를 씀: 가짜_TAT_일정.xlsx · 기대값표.xlsx.  실행: python runtat/stage2/make_stage2.py"""
import sys
from datetime import date
from pathlib import Path

from openpyxl import Workbook
from openpyxl.utils import get_column_letter

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "stage0")]
import make_stage0
import stage0_data as S0
import stage2_data as S


def write_expected(path):
    wb = Workbook()
    wb.remove(wb.active)
    sheets = [(name, S.FIELDS, rows) for name, rows in S.EXPECTED.items()]
    sheets.append(("요약", ["항목", *S.SUMMARY], list(zip(S.GROUPS, *S.SUMMARY.values()))))
    sheets.append(("기준", ["항목", "값"], [("기준 시각", S.REF_TIME)]))
    for title, header, rows in sheets:
        ws = wb.create_sheet(title)
        ws["A1"] = "※ 손계산 기대값 (전부 가짜). ? = 계산하지 않음 (0 아님)."
        for c, v in enumerate(header, 1):
            make_stage0.head(ws.cell(2, c, v))
            ws.column_dimensions[get_column_letter(c)].width = 17
        for r, row in enumerate(rows, 3):
            for c, (name, v) in enumerate(zip(header, row), 1):
                day = name in S.DAY_FIELDS and isinstance(v, int)
                cell = ws.cell(r, c, date(2026, 12, v) if day else v)
                if day:
                    cell.number_format = "yyyy-mm-dd"
        ws.freeze_panes = "E3" if header is S.FIELDS else "A3"
    wb.save(path)


if __name__ == "__main__":
    S0.ROWS, S0.TAT = S.ROWS, S.TAT                     # 시트 모양은 단계 0과 같게
    make_stage0.write_source(HERE / "가짜_TAT_일정.xlsx")
    write_expected(HERE / "기대값표.xlsx")
    print("저장: 가짜_TAT_일정.xlsx · 기대값표.xlsx   → 이어서 check_stage2.py 를 실행하세요")
