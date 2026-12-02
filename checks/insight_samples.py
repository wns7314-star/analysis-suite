"""Example business workbooks (fictional data) for the Excel auto-analysis tool.

Each file imitates a different way people lay out Excel at work, so the
structure detection is exercised, not only the statistics.
"""
from __future__ import annotations

import random
from datetime import date, timedelta
from pathlib import Path

import xlsxwriter


def production(path: Path) -> Path:
    """Daily production log with a title block, units row style headers and a total row.

    Planted facts: line C has about twice the defect rate; November output drops;
    one day on line B has an abnormal defect count.
    """
    rng = random.Random(7)
    with xlsxwriter.Workbook(str(path)) as book:
        ws = book.add_worksheet("생산실적")
        title = book.add_format({"bold": True, "font_size": 14})
        head = book.add_format({"bold": True, "bg_color": "#DDEBF7", "border": 1})
        day_f = book.add_format({"num_format": "yyyy-mm-dd"})
        pct = book.add_format({"num_format": "0.00%"})
        ws.write(0, 0, "2026년 하반기 라인별 생산 실적", title)
        ws.write(1, 0, "작성: 생산관리팀 · 단위: 개")
        headers = ["일자", "라인", "제품", "생산수량", "불량수량", "불량률", "가동률(%)", "비고"]
        for c, h in enumerate(headers):
            ws.write(3, c, h, head)
        row = 4
        start = date(2026, 6, 1)
        lines = {"A": 0.012, "B": 0.013, "C": 0.026, "D": 0.011}
        products = {"A": "14인치", "B": "14인치", "C": "16인치", "D": "13인치"}
        total_q = total_d = 0
        for k in range(183):
            day = start + timedelta(days=k)
            if day.weekday() == 6:
                continue
            for line, rate in lines.items():
                base = 1200 if line != "D" else 900
                if day.month == 11:
                    base *= 0.82
                qty = int(rng.gauss(base, 60))
                defects = max(0, int(rng.gauss(qty * rate, qty * rate * 0.25)))
                note = ""
                if line == "B" and day == date(2026, 9, 15):
                    defects = 180
                    note = "설비 점검 후 재가동"
                ws.write_datetime(row, 0, day, day_f)
                ws.write(row, 1, line)
                ws.write(row, 2, products[line])
                ws.write_number(row, 3, qty)
                ws.write_number(row, 4, defects)
                ws.write_number(row, 5, defects / qty, pct)
                ws.write_number(row, 6, round(min(99.5, rng.gauss(91 if line != "C" else 86, 3)), 1))
                ws.write(row, 7, note)
                total_q += qty
                total_d += defects
                row += 1
        ws.write(row, 0, "합계", head)
        ws.write_number(row, 3, total_q, head)
        ws.write_number(row, 4, total_d, head)
    return path


def monthly_sales(path: Path) -> Path:
    """Wide table: product rows x month columns, with a total column and total row."""
    rng = random.Random(3)
    with xlsxwriter.Workbook(str(path)) as book:
        ws = book.add_worksheet("월별 매출")
        money = book.add_format({"num_format": "#,##0"})
        head = book.add_format({"bold": True, "bg_color": "#FCE4D6", "border": 1})
        ws.merge_range(0, 0, 0, 14, "2026년 제품군별 월 매출 (단위: 백만원)", book.add_format({"bold": True, "font_size": 13}))
        months = [f"{m}월" for m in range(1, 13)]
        for c, h in enumerate(["구분", "제품군", *months, "합계"]):
            ws.write(2, c, h, head)
        plan = [("IT", "노트북 패널", 820, 0.03), ("IT", "모니터 패널", 640, 0.0), ("IT", "태블릿 패널", 310, -0.02),
                ("차량", "CID", 540, 0.05), ("차량", "클러스터", 420, 0.02), ("차량", "P-OLED", 260, 0.09)]
        for r, (group, name, base, growth) in enumerate(plan, 3):
            ws.write(r, 0, group)
            ws.write(r, 1, name)
            values = []
            for m in range(12):
                v = base * (1 + growth) ** m * rng.uniform(0.93, 1.07)
                if name == "모니터 패널" and m == 7:
                    v *= 0.55  # August supply issue
                values.append(round(v))
                ws.write_number(r, 2 + m, values[-1], money)
            ws.write_number(r, 14, sum(values), money)
        ws.write(3 + len(plan), 1, "합계", head)
    return path


def survey(path: Path) -> Path:
    """Training survey exported as CSV-like sheet: categories, scores 1-5, hours, free text."""
    rng = random.Random(11)
    with xlsxwriter.Workbook(str(path)) as book:
        ws = book.add_worksheet("응답")
        headers = ["응답번호", "부서", "직급", "교육과정", "만족도(1~5)", "교육시간(h)", "추천 여부", "의견"]
        for c, h in enumerate(headers):
            ws.write(0, c, h)
        depts = ["개발", "품질", "생산", "영업", "구매"]
        ranks = ["사원", "선임", "책임"]
        courses = {"데이터 분석 기초": 4.3, "AI 활용": 4.5, "보고서 작성": 3.6, "품질 관리": 3.9}
        for i in range(1, 241):
            course = rng.choice(list(courses))
            hours = rng.choice([4, 8, 8, 16])
            score = min(5, max(1, round(rng.gauss(courses[course] - (0.4 if hours == 16 else 0), 0.7))))
            ws.write_number(i, 0, i)
            ws.write(i, 1, rng.choice(depts))
            ws.write(i, 2, rng.choice(ranks))
            ws.write(i, 3, course)
            if i % 37 == 0:
                ws.write(i, 4, "")  # unanswered
            else:
                ws.write_number(i, 4, score)
            ws.write_number(i, 5, hours)
            ws.write(i, 6, "예" if score >= 4 else "아니오")
            ws.write(i, 7, rng.choice(["", "", "실습이 더 필요", "좋았습니다", "시간이 길어요"]))
    return path


def messy_inventory(path: Path) -> Path:
    """Numbers typed as text with commas/units, blank rows, a duplicated row, mixed cells."""
    rng = random.Random(5)
    with xlsxwriter.Workbook(str(path)) as book:
        ws = book.add_worksheet("재고")
        ws.write(0, 0, "자재 재고 현황")
        headers = ["자재코드", "자재명", "창고", "재고수량", "단가(원)", "입고일"]
        for c, h in enumerate(headers):
            ws.write(2, c, h)
        r = 3
        for i in range(60):
            if i in (20, 41):
                r += 1  # blank rows
            qty = rng.randint(10, 900)
            price = rng.choice([1200, 3500, 8800, 15000, 42000])
            ws.write(r, 0, f"M-{1000 + i}")
            ws.write(r, 1, rng.choice(["편광필름", "백라이트", "커버글라스", "FPCB", "구동IC"]))
            ws.write(r, 2, rng.choice(["구미1", "구미2", "파주"]))
            ws.write(r, 3, f"{qty:,} EA" if i % 3 == 0 else qty)
            ws.write(r, 4, f"{price:,}" if i % 4 == 0 else price)
            ws.write(r, 5, f"2026.{rng.randint(6, 11):02d}.{rng.randint(1, 28):02d}")
            r += 1
        ws.write(r, 0, "M-1003")
        ws.write(r, 1, "편광필름")
        ws.write(r, 2, "구미1")
        ws.write(r, 3, "확인중")
        ws.write(r, 4, 1200)
        ws.write(r, 5, "2026.07.01")
    return path


def make_all(folder: Path) -> dict:
    folder.mkdir(parents=True, exist_ok=True)
    return {
        "production": production(folder / "라인별_생산실적.xlsx"),
        "sales": monthly_sales(folder / "제품군별_월매출.xlsx"),
        "survey": survey(folder / "교육_만족도_설문.xlsx"),
        "inventory": messy_inventory(folder / "자재_재고현황.xlsx"),
    }


if __name__ == "__main__":
    import sys

    print(make_all(Path(sys.argv[1] if len(sys.argv) > 1 else "insight_samples")))
