"""단계 0 산출물을 Excel로 씀: 가짜 원본표 · 가짜 설정표 · 기대값표.  값은 stage0_data.py 그대로 (전부 가짜).

실행: python runtat/stage0/make_stage0.py     → 이 폴더에 xlsx 3개 생성 (먼저 check_stage0.py 통과를 확인함)
"""
import sys
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import check_stage0
from stage0_data import (COLUMNS, RAW, REF_TIME, STAGNATION_H, ROUTING, TARGETS, RUN_PLAN, LOT_FIELDS,
                         EXPECTED_LOTS, RUN_FIELDS, EXPECTED_RUNS, EXPECTED_SUMMARY)

NOTE = "※ 전부 가짜 데이터입니다. 열 구성은 실제 MES 확인 전 가정입니다."
HEAD = PatternFill("solid", fgColor="DDE6F0")
FLAG = PatternFill("solid", fgColor="FFF2CC")
DT = "yyyy-mm-dd hh:mm"


def sheet(ws, header, rows, note=NOTE, flag_col=None):
    ws.append([note])
    ws["A1"].font = Font(italic=True, color="806000")
    ws.append(header)
    for c in ws[2]:
        c.font, c.fill = Font(bold=True), HEAD
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    for r in rows:
        ws.append(["" if v is None else v for v in r])
        for c in ws[ws.max_row]:
            if hasattr(c.value, "year"):
                c.number_format = DT
        if flag_col is not None and r[flag_col] not in ("", None):
            for c in ws[ws.max_row]:
                c.fill = FLAG
    for i, name in enumerate(header, 1):
        width = max([len(str(name))] + [len(str(r[i - 1])) if not hasattr(r[i - 1], "year") else 16 for r in rows])
        ws.column_dimensions[get_column_letter(i)].width = min(max(8, width * 1.6 + 2), 48)
    ws.freeze_panes = "A3"


def main():
    if check_stage0.main() != 0:
        return 1
    wb = Workbook()
    sheet(wb.active, COLUMNS, RAW)
    wb.active.title = "공정이력"
    wb.save(HERE / "가짜_MES_공정이력.xlsx")

    wb = Workbook()
    sheet(wb.active, ["공정 순번", "공정 코드", "공정명"], ROUTING, "※ 가짜 라우팅. 마지막 공정(40 FIN) 완료 = Lot 완성.")
    wb.active.title = "라우팅"
    sheet(wb.create_sheet("목표"), ["모델", "Lot TAT 목표(h)", "적용 시작일"], [(m, h, d) for m, h, d in TARGETS],
          "※ 가짜 목표. Lot 첫 투입 날짜에 유효한 목표로 판정 (가정). MC는 일부러 비움.")
    sheet(wb.create_sheet("Run 계획"), ["Run", "계획 Lot 수"], RUN_PLAN, "※ 가짜 계획. MC-R01은 일부러 비움.")
    sheet(wb.create_sheet("기준"), ["항목", "값"], [("기준 시각", REF_TIME), ("정체 기준(h)", STAGNATION_H)],
          "※ 같은 원본·같은 기준 시각·같은 목표면 화면/Excel/PPT 숫자가 같아야 함.")
    wb.save(HERE / "가짜_설정.xlsx")

    _, steps, _, _ = check_stage0.compute()
    wb = Workbook()
    sheet(wb.active, LOT_FIELDS, EXPECTED_LOTS,
          "※ 손계산 기대값 (단위 h). ? = 미확인/확인 필요 (0 아님). 노란 줄 = 확인 필요 사유 있음. TAT = 처리 + 대기 + Hold + 미분리.",
          flag_col=LOT_FIELDS.index("확인 필요 사유"))
    wb.active.title = "Lot별"
    sheet(wb.create_sheet("Run별"), RUN_FIELDS, EXPECTED_RUNS, "※ 계획 Lot 수가 없거나 덜 보이면 Run 완성으로 보지 않음.")
    sheet(wb.create_sheet("요약"), ["항목", "기대값"], EXPECTED_SUMMARY, "※ 1장 보고 요약 숫자의 기대값.")
    sheet(wb.create_sheet("회차별(참조)"),
          ["모델", "Run", "Lot ID", "공정 순번", "공정 코드", "회차", "투입", "완료", "처리(h)", "재작업"], steps,
          "※ 참조 계산 결과 (손계산 아님). 계산 가능한 Lot만. 진행 중 회차의 처리는 기준 시각까지.")
    wb.save(HERE / "기대값표.xlsx")
    print("저장: 가짜_MES_공정이력.xlsx · 가짜_설정.xlsx · 기대값표.xlsx")
    return 0


if __name__ == "__main__":
    sys.exit(main())
