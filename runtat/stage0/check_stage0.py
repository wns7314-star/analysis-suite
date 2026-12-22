"""단계 0 검사: xlsx 두 개를 직접 열어, 원본에서 따로 계산한 값과 기대값표의 모든 칸을 대조한다.

실행: python runtat/stage0/check_stage0.py [--quick]     (다르거나 빠진 것이 있으면 종료 코드 1)
stage0_data.py(파이썬 상수)와 단계 1 읽기 코드는 쓰지 않는다.  --quick 이 아니면 기대값표 칸을 하나씩 틀리게 바꾼 사본과
열·행·시트를 뺀 사본이 전부 실패하는지도 확인한다.
"""
import re
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

from openpyxl import load_workbook

HERE = Path(__file__).resolve().parent
SOURCE, EXPECTED = HERE / "가짜_MES_일정.xlsx", HERE / "기대값표.xlsx"
LOT_FIELDS = ["행", "조회대상 LOT", "모델코드", "상세목적", "PJT", "최초투입일", "투입일", "현공정번호", "진행 공정 수", "마지막 진행 공정",
              "마지막 진행일", "완성", "완성일", "TAT·경과(일)", "목표(일)", "판정", "재작업 공정", "재작업 전 기록", "현공정 역행",
              "건너뛴 공정", "사람 확인"]
SUMMARY_FIELDS = ["입력 행", "중복 제외", "LOT", "LOT 번호 종류", "완성", "진행 중", "투입 전", "완성 중 목표 판정", "완성 초과", "완성 목표 미설정",
                  "진행 중 경과 계산", "진행 중 초과", "계산 제외", "재작업 후보", "현공정 역행", "사람 확인"]
SHEETS = {"LOT별": LOT_FIELDS, "요약": ["항목", "기대값"], "문제 목록": ["칸", "정도", "종류"], "기준": ["항목", "값"]}


def plain(v):
    return v.date() if isinstance(v, datetime) else v


def load_expected(path):
    """{시트: 행 목록}.  시트 · 열 제목이 하나라도 없거나 다르면 ValueError."""
    wb = load_workbook(path)
    if wb.sheetnames != list(SHEETS):
        raise ValueError(f"기대값표 시트가 다름: {wb.sheetnames} (필요: {list(SHEETS)})")
    out = {}
    for name, fields in SHEETS.items():
        ws = wb[name]
        header = [c.value for c in ws[2]]
        if header != fields:
            raise ValueError(f"기대값표 '{name}' 열 제목이 다름: 없는 항목 {[f for f in fields if f not in header]}, 읽은 제목 {header}")
        out[name] = [list(r) for r in ws.iter_rows(min_row=3, max_col=len(fields), values_only=True)]
    if [r[0] for r in out["기준"]] != ["기준 시각"] or not isinstance(out["기준"][0][1], datetime):
        raise ValueError("기대값표 '기준'에 기준 시각이 없음")
    return out


def to_when(v):
    """가짜 샘플에 쓰인 형식만 아는 가장 단순한 해석.  못 읽으면 None.  글자 칸은 날짜만 (시각은 단계 1 검사가 따로 봄)."""
    if isinstance(v, datetime):
        return v
    if isinstance(v, int):
        return datetime.strptime(str(v), "%Y%m%d") if v > 10**7 else datetime(1899, 12, 30) + timedelta(days=v)
    n = [int(x) for x in re.findall(r"\d+", v or "")]
    return datetime(n[0] + (2000 if n[0] < 100 else 0), n[1], n[2]) if len(n) >= 3 else None


def reference(source, ref):
    """원본 xlsx를 고정 위치(2~4행 제목, B~G, H~)로 읽어 LOT별 · 요약 값을 계산."""
    wb = load_workbook(source)
    ws, tat = wb["일정"], wb["TAT"]
    names = ["최초투입시간", "조회대상 LOT", "상세목적", "PJT", "모델코드", "현공정번호"]
    for r in (2, 3, 4):
        if [ws.cell(r, c).value for c in range(2, 8)] != names:
            raise ValueError(f"일정 시트 {r}행 B~G 제목이 다름")
    nos = [str(ws.cell(2, c).value) for c in range(8, ws.max_column + 1)]
    if "None" in nos or any(ws.cell(r, c).value is None for r in (3, 4) for c in range(8, ws.max_column + 1)):
        raise ValueError("H열부터의 공정번호 · 공정명 · Layer 중 빈 칸이 있음")
    targets = {tat.cell(r, 2).value: tat.cell(r, 3).value for r in range(3, tat.max_row + 1)}
    lots, seen, total = [], set(), 0
    for r in range(5, ws.max_row + 1):
        raw = tuple(ws.cell(r, c).value for c in range(2, 8 + len(nos)))
        total += 1
        if raw in seen:
            continue
        seen.add(raw)
        first, lot, purpose, pjt, model, cur = raw[:6]
        first, cur = to_when(first), None if cur is None else str(cur)
        bad, check = False, first is None
        days = []
        for v in raw[6:]:
            x = None if v is None else to_when(v)
            if v is not None and (x is None or (first and x.date() < first.date())):
                bad = check = True
                x = "bad"
            elif x and x > ref:
                check, x = True, "later"
            days.append(x)
        good = [(i, x) for i, x in enumerate(days) if x and not isinstance(x, str)]
        if any(x.time() == datetime.min.time() for _, x in good):       # 시각 없는 칸이 섞인 행은 날짜로만 비교
            good = [(i, datetime(x.year, x.month, x.day)) for i, x in good]
        rework = [i for i, x in good if any(k > i and y < x for k, y in good)]
        stale = [i for i, x in good if any(k < i and y > x for k, y in good)]
        last = max(good, key=lambda p: (p[1], p[0])) if good else None
        gaps = [i for i, x in enumerate(days) if x is None and nos[i] != "1000" and any(k > i for k, _ in good)]
        back = cur if cur in nos and last and nos.index(cur) < last[0] else None
        end = nos.index("95000")
        done = any(i == end for i, _ in good)                           # 그 뒤에 앞 공정이 다시 진행돼도 완성
        unlike = cur != (nos[last[0]] if last else None) and not (cur in nos and isinstance(days[nos.index(cur)], str))
        first, last = first and first.date(), last and (last[0], last[1].date())
        done_day = dict(good)[end].date() if done else None
        start = dict(good).get(nos.index("1000"))
        start = start and start.date()
        bad = bad or bool(good and not start) or bool(done and start and dict(good)[end] < dict(good)[nos.index("1000")])
        check = check or bad
        state = "완성" if done else "진행 중" if good else "투입 전"
        target = targets.get(f"{model}{purpose}")
        tat_days = "?" if bad else None if not good else ((done_day if done else ref.date()) - start).days
        if bad:
            verdict = "확인 필요"
        elif not good:
            verdict = "투입 전"
        elif target is None:
            verdict = "목표 미설정"
        elif done:
            verdict = "초과" if tat_days > target else "정상"
        else:
            verdict = "초과(진행 중)" if tat_days > target else "진행 중"
        check = check or bool(rework or unlike) or target is None
        join = lambda idx: ", ".join(nos[i] for i in idx) or None
        lots.append([r, lot, model, purpose, pjt, first, start, cur, len(good), nos[last[0]] if last else None, last[1] if last else None,
                     state, done_day, tat_days, target, verdict,
                     join(rework), join(stale), back, join(gaps), "예" if check else None])
    f = {n: i for i, n in enumerate(LOT_FIELDS)}
    count = lambda cond: sum(1 for x in lots if cond(x))
    done, going, calc = (lambda x: x[f["완성"]] == "완성"), (lambda x: x[f["완성"]] == "진행 중"), (lambda x: x[f["TAT·경과(일)"]] != "?")
    verdict = lambda x: x[f["판정"]]
    summary = [total, total - len(lots), len(lots), len({x[1] for x in lots}), count(done), count(going), count(lambda x: x[f["완성"]] == "투입 전"),
               count(lambda x: verdict(x) in ("정상", "초과")), count(lambda x: verdict(x) == "초과"),
               count(lambda x: done(x) and verdict(x) == "목표 미설정"), count(lambda x: going(x) and calc(x)),
               count(lambda x: verdict(x) == "초과(진행 중)"), count(lambda x: not calc(x)), count(lambda x: x[f["재작업 공정"]]),
               count(lambda x: x[f["현공정 역행"]]), count(lambda x: x[f["사람 확인"]])]
    return {"LOT별": lots, "요약": [list(p) for p in zip(SUMMARY_FIELDS, summary)]}


def compare(expected, actual):
    """칸 단위 비교 → 다른 칸 목록.  행이 많거나 적어도 다름."""
    out = []
    for name, rows in actual.items():
        want = expected[name]
        if len(want) != len(rows):
            out.append(f"{name}: 기대 {len(want)}행, 계산 {len(rows)}행")
        for i, (w, a) in enumerate(zip(want, rows)):
            for field, x, y in zip(SHEETS[name], w, a):
                if plain(x) != plain(y) or isinstance(x, str) != isinstance(y, str):
                    out.append(f"{name} {i + 3}행 '{field}': 기대 {plain(x)!r}, 계산 {plain(y)!r}")
    return out


def problems(expected_path, source=SOURCE):
    try:
        expected = load_expected(expected_path)
        return compare(expected, reference(source, expected["기준"][0][1]))
    except ValueError as error:
        return [str(error)]


def tampered():
    """기대값표를 한 군데씩 망가뜨린 사본이 모두 실패하는지. → (시도 수, 놓친 것)"""
    tried, missed = 0, []
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "t.xlsx"

        def attempt(label, change):
            nonlocal tried
            wb = load_workbook(EXPECTED)
            change(wb)
            wb.save(path)
            tried += 1
            if not problems(path):
                missed.append(label)

        book = load_workbook(EXPECTED)
        for name in ("LOT별", "요약"):
            ws = book[name]
            for r in range(3, ws.max_row + 1):
                for c in range(1, ws.max_column + 1):
                    attempt(f"{name} {ws.cell(r, c).coordinate} 값 변경", lambda wb: wb[name].cell(r, c, 999))
            for c in range(1, ws.max_column + 1):
                attempt(f"{name} {c}번째 열 삭제", lambda wb: wb[name].delete_cols(c))
            for r in range(3, ws.max_row + 1):
                attempt(f"{name} {r}행 삭제", lambda wb: wb[name].delete_rows(r))
        for name in SHEETS:
            attempt(f"{name} 시트 삭제", lambda wb: wb.remove(wb[name]))
        attempt("기준 시각 하루 뒤로", lambda wb: wb["기준"].cell(3, 2, datetime(2026, 12, 19, 8)))
    return tried, missed


def main(quick=False):
    found = problems(EXPECTED)
    for p in found:
        print("다름 ·", p)
    if found:
        return 1
    rows = load_expected(EXPECTED)
    print(f"통과 · xlsx 직접 대조: LOT {len(rows['LOT별'])}건 × {len(LOT_FIELDS)}항목, 요약 {len(rows['요약'])}항목")
    if not quick:
        tried, missed = tampered()
        print(f"일부러 틀린 기대값표 {tried}개 중 {tried - len(missed)}개 잡아냄" + "".join(f"\n놓침 · {m}" for m in missed))
        return 1 if missed else 0
    return 0


if __name__ == "__main__":
    sys.exit(main("--quick" in sys.argv[1:]))
