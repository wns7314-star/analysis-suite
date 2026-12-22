"""단계 1 검사: 단계 0의 xlsx를 실제로 읽은 결과를 기대값표.xlsx · 원본 칸과 직접 대조하고, 양식이 달라진 사본으로 실패 경로를 확인한다.

실행: python runtat/stage1/check_stage1.py     (실패가 있으면 종료 코드 1)
기대값은 xlsx에서만 읽는다 (stage0_data.py 상수는 쓰지 않음).  기대값표에 시트나 항목이 빠져 있으면 실패한다.
"""
import contextlib
import hashlib
import io
import sys
import tempfile
from datetime import date, datetime
from pathlib import Path

from openpyxl import Workbook, load_workbook

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1] / "modules/runtat"), str(HERE.parent / "stage0")]
import mes_reader as M
import preview
import read_mes
from check_stage0 import EXPECTED, LOT_FIELDS, SOURCE, load_expected, plain

FAILED = []
DONE = 0


def ok(name, condition, detail=""):
    global DONE
    DONE += 1
    if not condition:
        FAILED.append(name)
        print(f"실패 · {name}" + (f" · {detail}" if detail != "" else ""))


def d(day, *hm):
    return datetime(2026, 12, day, *hm)


def reader_row(lot, result):
    """기대값표 LOT별의 항목 중 단계 1이 책임지는 값.  TAT · 판정은 단계 2 몫이라 넣지 않는다."""
    no = {p.col: p.no for p in result.processes}
    order = list(no)
    last = max(lot.dates, key=lambda c: (lot.dates[c].date(), order.index(c)), default=None)
    names = lambda cols: ", ".join(no[c] for c in cols) or None
    return {"행": lot.row, "조회대상 LOT": lot.lot, "모델코드": lot.model, "상세목적": lot.purpose, "PJT": lot.pjt,
            "최초투입일": plain(lot.first_in), "투입일": plain(lot.start), "현공정번호": lot.current or None, "진행 공정 수": len(lot.dates), "마지막 진행 공정": no.get(last),
            "마지막 진행일": plain(lot.dates[last]) if last else None, "완성": "완성" if lot.done else "진행 중" if lot.dates else "투입 전",
            "완성일": plain(lot.done), "목표(일)": lot.target, "재작업 공정": names(lot.rework),
            "재작업 전 기록": names(lot.stale), "현공정 역행": no.get(lot.returning), "건너뛴 공정": names(lot.gaps),
            "사람 확인": "예" if lot.needs_check else None}


def sample_checks():
    digest = hashlib.sha256(SOURCE.read_bytes()).hexdigest()
    expected = load_expected(EXPECTED)
    ref = expected["기준"][0][1]
    book = M.Book(SOURCE)
    layout = M.find_layout(book)
    result = M.read(book, layout, ref)
    ok("제목 2행 · 데이터 5행 · B~G · H~O 자동 감지", (layout.header_row, layout.data_row, list(layout.fields.values()),
       layout.process_start, layout.process_end) == (2, 5, [2, 3, 4, 5, 6, 7], 8, 15), layout)

    want = [dict(zip(LOT_FIELDS, map(plain, r))) for r in expected["LOT별"]]
    got = [reader_row(lot, result) for lot in result.lots]
    ok("LOT 수", len(want) == len(got), f"기대 {len(want)}, 읽음 {len(got)}")
    for w, g in zip(want, got):
        for f, v in g.items():
            ok(f"{w['행']}행 {f}", w[f] == v, f"기대 {w[f]!r}, 읽음 {v!r}")
    ok("계산 제외 LOT", [w["행"] for w in want if w["TAT·경과(일)"] == "?"] == [x.row for x in result.lots if x.unusable])
    summary = dict(expected["요약"])
    for name, v in {"입력 행": result.input_rows, "중복 제외": result.duplicates, "LOT": len(result.lots), "완성": sum(bool(x.done) for x in result.lots),
                    "투입 전": sum(not x.dates for x in result.lots),
                    "LOT 번호 종류": len({x.lot for x in result.lots}), "계산 제외": sum(x.unusable for x in result.lots),
                    "재작업 후보": sum(bool(x.rework) for x in result.lots), "현공정 역행": sum(x.returning is not None for x in result.lots),
                    "사람 확인": sum(x.needs_check for x in result.lots)}.items():
        ok(f"요약 {name}", summary[name] == v, f"기대 {summary[name]}, 읽음 {v}")
    issues = sorted((i.cell, i.level, i.kind) for i in result.issues)
    listed = sorted(tuple(r) for r in expected["문제 목록"])
    ok("문제 목록 전체 일치 (칸 · 정도 · 종류)", issues == listed, f"더 나옴 {set(issues) - set(listed)}, 빠짐 {set(listed) - set(issues)}")

    # 원본 칸 하나하나: 날짜 칸은 그 값 그대로 읽혔거나 문제 목록에 있어야 함 (조용히 사라진 칸 0)
    ws = load_workbook(SOURCE)["일정"]
    at = {(i.row, i.col) for i in result.issues}
    by_row = {x.row: x for x in result.lots}
    cells = 0
    for row in ws.iter_rows(min_row=5, min_col=8):
        for c in row:
            if c.value is None or c.row not in by_row:
                continue
            cells += 1
            read = by_row[c.row].dates.get(c.column)
            ok(f"원본 {c.coordinate}", read == c.value or (c.row, c.column) in at, f"{c.value!r} → {read!r}")
    ok("진행일 칸 수 합계", result.counts["전체"] == cells == sum(v for k, v in result.counts.items() if k != "전체"), result.counts)
    ok("공정 제목", [(p.no, p.name, p.layer) for p in result.processes] ==
       [tuple(str(ws.cell(r, c).value) for r in (2, 3, 4)) for c in range(8, ws.max_column + 1)])
    ok("원본 파일이 그대로", hashlib.sha256(SOURCE.read_bytes()).hexdigest() == digest)
    return len(got), len(issues), cells


# ── 양식이 달라진 사본 ───────────────────────────────────────────────────────────────────────────────
def variants(folder):
    path = folder / "v.xlsx"

    def changed(change):
        wb = load_workbook(SOURCE)
        change(wb)
        wb.save(path)
        return M.Book(path)

    def run(change, **options):
        book = changed(change)
        return M.read(book, M.find_layout(book, **options), d(18, 8))

    def fails(name, change, words, **options):
        try:
            run(change, **options)
        except M.LayoutError as error:
            ok(name, all(w in str(error) for w in words), str(error))
        else:
            ok(name, False, "오류 없이 읽음")

    def has(result, kind, cell=None):
        return any(i.kind == kind and (cell is None or i.cell == cell) for i in result.issues)

    def put(**cells):
        def change(wb):
            for name, v in cells.items():
                wb["일정"][name] = v
                if not isinstance(v, datetime):
                    wb["일정"][name].number_format = "General"
        return change

    def clear_from(wb, row):
        wb["일정"].delete_rows(row, 100)

    base = run(lambda wb: None)
    key = lambda r: [(x.lot, x.model, sorted(v for v in x.dates.values()), x.target, x.needs_check) for x in r.lots]

    # 제목 자동 감지
    r = run(lambda wb: wb["일정"].insert_rows(1, 3))
    ok("위에 조회조건 3줄이 더 있어도 감지", r.layout.header_row == 5 and key(r) == key(base))
    r = run(lambda wb: wb["일정"].insert_cols(1, 2))
    ok("왼쪽에 빈 열이 더 있어도 감지", r.layout.process_start == 10 and key(r) == key(base))

    def merge(wb):
        for c in "BCDEFG":
            wb["일정"].merge_cells(f"{c}2:{c}4")
    ok("B~G 제목이 세로 병합돼 있어도 감지", key(run(merge)) == key(base))

    def swap(wb):
        ws = wb["일정"]
        for row in ws.iter_rows(min_row=2, min_col=3, max_col=4):
            row[0].value, row[1].value = row[1].value, row[0].value
    r = run(swap)
    ok("속성 열 순서가 달라도 이름으로 맞춤", (r.layout.fields["조회대상 LOT"], r.lots[0].lot) == (4, "FK001"))
    r = run(lambda wb: setattr(wb["일정"], "title", "Sheet1"))
    ok("시트 이름이 달라도 제목이 맞으면 읽고 알림", r.layout.sheet == "Sheet1" and has(r, "다른 시트 사용"))

    # 필드 누락 · 경계
    def rename(name):
        def change(wb):
            for x in (2, 3, 4):
                wb["일정"].cell(x, 3, name)
        return change
    fails("LOT 제목이 없으면 읽지 않음", rename("LOT NO"), ["조회대상 LOT"])
    for c, f in enumerate(M.FIELDS, 2):
        fails(f"'{f}' 제목 누락", lambda wb: [setattr(wb["일정"].cell(x, c), "value", None) for x in (2, 3, 4)], [f])
    r = run(rename("LOT NO"), fields={"조회대상 LOT": 3})
    ok("없는 제목은 열을 지정하면 읽음", key(r) == key(base) and r.layout.how == "사용자 지정")
    fails("같은 제목 두 번", lambda wb: [wb["일정"].cell(x, 4, "조회대상 LOT") for x in (2, 3, 4)], ["상세목적"])
    fails("공정 시작 열이 속성 열과 겹침", lambda wb: None, ["공정 시작 열"], process_start=5)
    fails("없는 시트 지정", lambda wb: None, ["없는시트", "TAT"], sheet="없는시트")
    fails("제목 행을 잘못 지정", lambda wb: None, ["못 찾은 항목"], header_row=3)

    def extra(wb):
        ws = wb["일정"]
        ws.insert_cols(8)
        for x in (2, 3, 4):
            ws.cell(x, 8, "비고")
        ws["H5"] = "메모"
    r = run(extra)
    ok("G 뒤에 모르는 속성 열이 있으면 공정으로 읽지 않고 알림", r.layout.process_start == 9 and key(r) == key(base) and has(r, "읽지 않은 열", "H2"))

    def process_inside(wb):
        ws = wb["일정"]
        ws.insert_cols(5)
        for x, v in zip((2, 3, 4), (500, "세정", "L0")):
            ws.cell(x, 5, v)
    fails("속성 열 사이의 공정 열", process_inside, ["E", "공정이 시작하는 열"])
    ok("공정번호 없는 열", has(run(put(J2=None)), "공정번호 없음", "J2"))
    ok("제목이 다 빈 열에 데이터", has(run(put(J2=None, J3=None, J4=None)), "제목 없는 열", "J2"))
    ok("공정명 · Layer 누락 위치", has(run(put(J3=None)), "공정명 없음", "J3") and has(run(put(J4=None)), "Layer 없음", "J4"))

    # 날짜
    for v, kind in {"2026-13-01": "없는 날짜", "2026-02-30": "없는 날짜", "12/09/2026": "월·일 순서가 불분명한 날짜", "12월 9일": "연도 없는 날짜",
                    "완료": "날짜가 아닌 값", 15: "날짜가 아닌 값", True: "날짜가 아닌 값", "2027-01-02": "기준 시각 뒤 날짜",
                    "20/12/26": "투입보다 빠른 날짜", "-": "빈칸 표시", "2026-12-13 13:05 AM": "없는 날짜", "2026-12-13 0:05 PM": "없는 날짜", "12/13 2:05 PM": "연도 없는 날짜"}.items():
        r = run(put(K7=v))
        ok(f"진행일 {v!r} → {kind}", has(r, kind, "K7") and 11 not in r.lots[2].dates)
    for v, want in {"2026-12-13": d(13), "2026-12-13 14:05": d(13, 14, 5), "2026. 12. 13.": d(13), "20261213": d(13), "26/12/13": d(13),
                    "2026-12-13 2:05:09 PM": d(13, 14, 5, 9), "2026-12-13 오후 2:05:09": d(13, 14, 5, 9), "2026-12-13 PM 2:05": d(13, 14, 5),
                    "2026-12-13 12:30:00 AM": d(13, 0, 30), "2026-12-13 12:30 pm": d(13, 12, 30), "2026년 12월 13일 오전 9:01": d(13, 9, 1),
                    46369.5: d(13, 12), "2026-12-13T14:05:00": d(13, 14, 5)}.items():
        got = run(put(K7=v)).lots[2].dates.get(11)
        ok(f"진행일 {v!r} 읽기", got == want, got)
    for shown in ("m/d", "mm/dd", 'm"월" d"일"', "[$-409]yyyy-mm-dd h:mm:ss AM/PM;@"):
        def style(wb):
            wb["일정"]["K7"] = d(13, 14, 5, 9)
            wb["일정"]["K7"].number_format = shown
        r = run(style)
        ok(f"표시 형식 {shown}이어도 시각까지 그대로", r.lots[2].dates.get(11) == d(13, 14, 5, 9) and not has(r, "숫자로 저장된 날짜", "K7"))
    ok("미리보기에 보일 값은 초까지", (M.show(d(13, 14, 5, 9)), M.show(d(13))) == ("2026-12-13 14:05:09", "2026-12-13"))
    r = run(put(H5=d(1, 7), H17=d(1, 7)))                               # 17행 = 5행과 똑같은 행.  한쪽만 바꾸면 같은 LOT 충돌이 됨
    ok("1000 진행일이 최초투입시간보다 빨라도 투입일로 쓰고 알림", r.lots[0].start == d(1, 7) and not r.lots[0].unusable
       and has(r, "최초투입시간보다 빠른 투입일", "H5"))
    ok("같은 날 투입 시각보다 이른 시각은 오류", has(run(put(I7=d(10, 7))), "투입보다 빠른 날짜", "I7"))

    # 투입일 = 1000 진행일
    r = run(put(B7=d(8, 9)))
    ok("최초투입시간과 1000 진행일이 다르면 1000", r.lots[2].start == load_workbook(SOURCE)["일정"]["H7"].value and not r.lots[2].needs_check)
    r = run(put(B7="12/08"))
    ok("최초투입시간을 못 읽어도 계산은 가능, 확인 필요", has(r, "연도 없는 날짜", "B7") and not r.lots[2].unusable and r.lots[2].needs_check)
    r = run(put(H7=None))
    ok("1000만 비면 투입일 없음 · 계산 제외", has(r, "투입일 없음", "H7") and r.lots[2].unusable and not r.lots[2].gaps)
    r = run(put(H7=d(25)))
    ok("1000이 기준 시각 뒤면 계산 제외", r.lots[2].start is None and r.lots[2].unusable and r.lots[2].needs_check)
    r = run(put(H7=d(15, 9)))
    ok("1000이 다시 진행되면 투입일이 덮였을 수 있다고 알림", any(i.cell == "H7" and "투입일이 덮였을" in i.message for i in r.issues))
    r = run(put(H2=1001))
    ok("1000 열이 없으면 오류 한 건, 진행된 LOT 모두 계산 제외", sum(i.kind == "투입 공정 없음" for i in r.issues) == 1 and not has(r, "투입일 없음")
       and has(r, "투입 공정 없음", "H2") and all(x.unusable == bool(x.dates) for x in r.lots))

    # 재작업 · 순서
    r = run(put(K7=d(12)))
    ok("같은 날 두 공정은 역행이 아님", not r.lots[2].rework)
    r = run(put(H7=d(10, 10), I7=d(11, 9), J7=d(12, 15), K7=d(12, 11)))
    ok("모든 칸에 시각이 있으면 같은 날도 순서를 봄", r.lots[2].rework == [10])
    r = run(put(G8=95000))
    ok("역행과 현공정번호가 안 맞으면 불일치도 알림", has(r, "현공정번호 불일치", "G8") and has(r, "재작업 후보", "I8"))

    # 현공정번호 = 마지막으로 끝낸 공정
    r = run(put(G7=2100))
    ok("다음 공정 번호는 불일치", has(r, "현공정번호 불일치", "G7") and r.lots[2].needs_check)
    r = run(put(G7=1200))
    ok("앞 공정 번호는 역행", has(r, "현공정번호 역행", "G7") and r.lots[2].returning == 10)
    ok("진행일이 없는데 현공정번호가 있으면 불일치", has(run(put(G20=1000)), "현공정번호 불일치", "G20"))
    ok("진행일이 있는데 현공정번호가 비면 확인", has(run(put(G7=None)), "빈 칸", "G7"))
    r = run(put(I20="확인중"))
    ok("못 읽는 진행일만 있어도 빈 현공정번호를 알림", has(r, "빈 칸", "G20"))

    # 완성 = 95000 진행
    ok("95000이 비면 완성 아님", run(put(O5=None, G5=2300)).lots[0].done is None)
    ok("완성일은 시각까지", base.lots[0].done == load_workbook(SOURCE)["일정"]["O5"].value)
    r = run(put(N5=d(12, 9), G5=2300, N17=d(12, 9), G17=2300))
    ok("95000 뒤에 앞 공정이 다시 진행돼도 완성 (완성일은 95000 진행일), 확인은 남김", r.lots[0].done == base.lots[0].done and not r.lots[0].unusable
       and r.lots[0].needs_check and any(i.cell == "N5" and i.kind == "재작업 후보" and "완성으로 봤어요" in i.message for i in r.issues))
    r = run(put(G5=1200))
    ok("95000은 있는데 현공정번호가 역행이어도 완성, 확인은 남김", r.lots[0].done == base.lots[0].done and has(r, "현공정번호 역행", "G5"))
    r = run(put(H5=d(12, 9), G5=1000, H17=d(12, 9), G17=1000))
    ok("95000 뒤에 1000이 다시 진행되면 완성이지만 TAT가 음수라 계산 제외", r.lots[0].done == base.lots[0].done and r.lots[0].unusable
       and has(r, "투입일이 완성일보다 늦음", "H5"))

    def after(wb):
        for x, v in zip((2, 3, 4), (96000, "출하", "FINAL")):
            wb["일정"].cell(x, 16, v)
        wb["일정"]["P6"], wb["일정"]["G6"] = d(12, 9), 96000
    r = run(after)
    ok("95000 뒤에 열이 더 있어도 완성일은 95000", r.lots[0].done == base.lots[0].done and r.lots[1].done == base.lots[1].done and not r.lots[1].needs_check)
    r = run(put(O2=94000))
    ok("95000 열이 없으면 알리고 완성 0건", has(r, "완성 공정 없음", "H2") and not any(x.done for x in r.lots))

    # 기준 시각은 자정이어도 정확한 시각.  저장한 xlsx를 다시 열어 95000(O5) 12/13 13:02:05 완료를 여러 기준으로 읽음 (작업방 #203)
    def finish(wb):
        ws = wb["일정"]
        for c in range(9, 15):
            ws.cell(5, c).value = None
        ws["B5"], ws["H5"], ws["O5"], ws["G5"] = d(12, 8), d(12, 9, 15, 30), d(13, 13, 2, 5), 95000
        ws["H5"].number_format = ws["O5"].number_format = "m/d"
    book = changed(finish)
    saved = load_workbook(path)["일정"]
    ok("자정 기준: 재개봉한 xlsx에 시각이 그대로", (saved["H5"].value, saved["O5"].value, saved["O5"].number_format) == (d(12, 9, 15, 30), d(13, 13, 2, 5), "m/d"))
    layout = M.find_layout(book)
    for ref, done in ((d(13), False), (d(13, 0, 1), False), (d(13, 13, 2, 4), False), (d(13, 13, 2, 5), True), (d(13, 13, 3), True), (d(14), True),
                      (date(2026, 12, 12), False), (date(2026, 12, 13), True)):
        r = M.read(book, layout, ref)
        lot = r.lots[0]
        ok(f"기준 {ref!r}: 95000 {'완료' if done else '미완료'}", (lot.done, 15 in lot.dates, has(r, "기준 시각 뒤 날짜", "O5")) ==
           ((d(13, 13, 2, 5), True, False) if done else (None, False, True)) and lot.start == d(12, 9, 15, 30), (lot.done, lot.start))
    late = M.read(book, layout, d(12))
    ok("자정 기준: 그날 오전의 투입(1000 · 최초투입시간)도 아직", late.lots[0].start is None and late.lots[0].first_in is None
       and has(late, "기준 시각 뒤 날짜", "H5") and has(late, "기준 시각 뒤 투입", "B5"))
    book = changed(put(O5=d(13)))
    ok("시각 없는 칸은 그날 0시: 같은 날 자정 기준이면 진행, 전날이면 아직", M.read(book, layout, d(13)).lots[0].done == d(13)
       and M.read(book, layout, d(12, 23, 59)).lots[0].done is None)

    # 빈 칸 = 건너뛴 공정
    r = run(put(I6=None, L6=None))
    skipped = [i for i in r.issues if i.row == 6]
    ok("건너뛴 공정은 LOT마다 참고 한 줄, 사람 확인 아님", [(i.cell, i.level, i.kind) for i in skipped] == [("I6", "참고", "건너뛴 공정")]
       and "3개 공정(1100, 1200, 2100)" in skipped[0].message and not r.lots[1].needs_check and r.lots[1].done and r.lots[1].gaps == [9, 10, 12])

    def repeat(wb):
        ws = wb["일정"]
        for x, v in zip((2, 3, 4), (1100, "증착A", "L1")):
            ws.cell(x, 16, v)
        ws["P7"] = d(16)
    r = run(repeat)
    ok("같은 공정번호 열이 또 있으면 두 번째 진행으로", has(r, "같은 공정번호 열", "P2") and r.lots[2].repeated == [16] and has(r, "같은 공정 두 번 진행", "P7"))

    # 행
    r = run(put(C21="FK004", D21="신뢰성평가"))
    ok("같은 LOT · 다른 내용은 합치지 않고 알림", len(r.lots) == len(base.lots) and has(r, "같은 LOT 여러 행", "C21") and r.lots[3].needs_check)
    ok("같은 LOT 충돌은 두 행 모두 계산 제외, 1건으로 묶음", [x.row for x in r.lots if x.unusable and x.lot == "FK004"] == [8, 21]
       and [[x.row for x in g] for g in r.groups() if len(g) > 1] == [[8, 21]] and len(r.groups()) == len(r.lots) - 1)
    ok("LOT 번호가 빈 행끼리는 묶지 않음", all(len(g) == 1 for g in run(put(C7=None, C10=None)).groups()))
    ok("LOT 빈 칸", has(run(put(C7=None)), "빈 필수 칸", "C7"))
    r = run(put(C20="조회대상 LOT"))
    ok("데이터 안에 반복된 제목 줄", has(r, "제목 줄 반복", "C20") and len(r.lots) == len(base.lots) - 1)
    r = run(lambda wb: wb["일정"].insert_rows(9))
    ok("중간 빈 행 뒤도 읽음", len(r.lots) == len(base.lots))
    r = run(lambda wb: setattr(wb["일정"].row_dimensions[7], "hidden", True))
    ok("숨긴 행도 읽고 알림", key(r) == key(base) and has(r, "숨긴 행 포함"))
    r = run(lambda wb: wb["일정"].merge_cells("K7:L7"))
    ok("데이터 병합 칸", has(r, "병합된 칸", "K7") and r.lots[2].unusable)
    r = run(put(K7="=J7+2"))
    ok("계산 결과가 저장되지 않은 수식", has(r, "수식 결과 없음", "K7") and r.lots[2].unusable)
    ok("데이터 0행", has(run(lambda wb: clear_from(wb, 5)), "데이터 없음"))

    # TAT 시트
    def tat(**cells):
        def change(wb):
            for name, v in cells.items():
                wb["TAT"][name] = v
        return change
    r = run(lambda wb: wb.remove(wb["TAT"]))
    ok("TAT 시트 없음", has(r, "TAT 시트 없음") and all(x.target is None for x in r.lots))
    for written in ("FM-A1&신뢰성평가", "FM-A1 신뢰성평가", "fm-a1_신뢰성평가"):
        ok(f"TAT 키 표기 {written}", run(tat(B3=written)).lots[0].target == 10)
    r = run(tat(B7="FM-A1신뢰성평가", C7=99))
    ok("서로 다른 기준이 겹치면 목표를 쓰지 않음", has(r, "TAT 기준이 서로 다름", "B7") and r.lots[0].target is None)
    ok("숫자가 아닌 TAT 기준", has(run(tat(C4="미정")), "TAT 기준이 숫자가 아님", "C4"))
    r = run(tat(C3="240시간", C4="7일"))
    ok("TAT 기준은 일: 시간으로 적힌 기준은 쓰지 않고 알림", (r.lots[0].target, r.lots[1].target) == (None, 7) and has(r, "TAT 기준 단위가 일이 아님", "C3"))
    for order in ((("MA", "BC"), ("MAB", "C")), (("MAB", "C"), ("MA", "BC"))):
        def clash(wb):
            for x, (model, purpose) in zip((5, 6), order):
                wb["일정"].cell(x, 6, model), wb["일정"].cell(x, 4, purpose)
            wb["TAT"]["B7"], wb["TAT"]["C7"] = "MABC", 7
        r = run(clash)
        ok(f"모델+목적 글자가 겹치면 행 순서와 상관없이 둘 다 목표 없음 · 확인 필요 {order[0]}", all(
            x.target is None and x.needs_check and not x.unusable and has(r, "TAT 키가 겹침", f"F{x.row}") for x in r.lots[:2]))
        ok(f"겹치지 않는 LOT의 목표는 그대로 {order[0]}", {x.row: x.target for x in r.lots if x.row not in (5, 6, 17)} == {x.row: x.target for x in base.lots if x.row > 6})

    # 열 맞추기 저장 · 재사용 (CLI까지)
    def cli(*args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = read_mes.main([str(path), "--out", str(folder / "p.html"), "--ref", "2026-12-18T08:00", *args])
        return code, out.getvalue(), (folder / "p.html").read_text(encoding="utf-8")
    changed(rename("LOT NO"))
    code, _, html = cli()
    ok("CLI: 자동 실패 → 2, 표와 지정 방법 안내", code == 2 and "열 맞추기가 필요해요" in html and "LOT NO" in html)
    presets = folder / "양식"
    presets.mkdir()
    code, _, _ = cli("--field", "조회대상 LOT=C", "--save-preset", str(presets / "a.json"))
    ok("CLI: 열 지정 후 저장", code == 1 and "FK001" not in (presets / "a.json").read_text(encoding="utf-8"))
    code, _, html = cli("--preset", str(presets))
    ok("CLI: 폴더에서 맞는 양식을 골라 씀", code == 1 and "저장한 열 맞추기" in html)
    changed(rename("LOT 번호"))
    code, said, _ = cli("--preset", str(presets / "a.json"))
    ok("CLI: 제목이 다른 파일에는 저장한 양식을 쓰지 않음", code == 2 and "C2(조회대상 LOT)" in said, said)

    # 기준 시각 입력: 날짜만 쓰면 그날 끝까지, 00:00을 쓰면 자정 그대로
    changed(finish)
    for ref, later, label in (("2026-12-13", False, "기준일 2026-12-13 (그날 끝까지)"), ("2026-12-13T00:00", True, "기준 시각 2026-12-13 00:00"),
                              ("2026-12-13 00:01", True, "기준 시각 2026-12-13 00:01"), ("2026-12-13T13:02:05", False, "기준 시각 2026-12-13 13:02:05")):
        _, said, html = cli("--ref", ref)
        ok(f"CLI: --ref {ref}", ("일정!O5" in said and "기준 시각 뒤 날짜" in said) == later and label in html)

    # 미리보기
    changed(put(L13="<script>alert(1)</script>"))
    _, _, html = cli()
    ok("미리보기: 원본 글자를 코드로 넣지 않음", "<script" not in html and "&lt;script&gt;" in html)
    ok("미리보기: 문제 칸 연결", 'href="#J13"' in html and 'id="J13" class="err"' in html)

    ok("미리보기: 이동한 칸이 고정된 머리글에 가리지 않게 여백을 둠", ".grid td{scroll-margin:36px" in html)
    limit, preview.ROW_LIMIT = preview.ROW_LIMIT, 3
    _, _, html = cli()
    preview.ROW_LIMIT = limit
    ok("미리보기: 행이 넘치면 참고보다 오류 행을 먼저 보임", all(f'id="B{x}"' in html for x in (13, 14, 18)) and 'id="B6"' not in html)

    # 파일
    for name, data in {"a.xlsx": b"\xd0\xcf\x11\xe0" + b"0" * 600, "b.csv": b"a,b"}.items():
        (folder / name).write_bytes(data)
        try:
            M.Book(folder / name)
        except M.ReadError as error:
            ok(f"못 여는 파일 {name}", ("DRM" in str(error)) == (name == "a.xlsx"))
        else:
            ok(f"못 여는 파일 {name}", False)

    # 큰 파일: LOT 2,000 × 공정 150
    wb = Workbook()
    ws = wb.active
    ws.title = "일정"
    for x in (2, 3, 4):
        ws.append([])
    for x in (2, 3, 4):
        for c, f in enumerate(M.FIELDS, 2):
            ws.cell(x, c, f)
        for c in range(150):
            ws.cell(x, 8 + c, [1000 + c if c < 149 else 95000, f"공정{c}", "L1"][x - 2])
    for n in range(2000):
        for c, v in enumerate([d(1), f"BG{n}", "평가", "P", "M", 95000] + [d(1 + c // 10) for c in range(150)], 2):
            ws.cell(5 + n, c, v)
    wb.create_sheet("TAT").append([None, "M평가", 20])
    wb.save(path)
    start = datetime.now()
    book = M.Book(path)
    r = M.read(book, M.find_layout(book), d(18, 8))
    took = (datetime.now() - start).total_seconds()
    ok("LOT 2,000 × 공정 150", (len(r.lots), r.counts["읽음"], len(r.issues)) == (2000, 300000, 0), (len(r.lots), r.counts, r.issues[:2]))
    return took


def main():
    lots, issues, cells = sample_checks()
    with tempfile.TemporaryDirectory() as folder:
        took = variants(Path(folder))
    if FAILED:
        print(f"실패 {len(FAILED)}건 / 검사 {DONE}건")
        return 1
    print(f"통과 · 검사 {DONE}건: LOT {lots}건 · 문제 {issues}건 · 진행일 {cells}칸을 xlsx와 직접 대조, 나머지는 양식 변형. "
          f"LOT 2,000 × 공정 150 읽기 {took:.0f}초")
    return 0


if __name__ == "__main__":
    sys.exit(main())
