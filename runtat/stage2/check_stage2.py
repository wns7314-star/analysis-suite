"""단계 2 검사: 기대값표.xlsx(손계산)를 ① 계산 결과 ② 원본 xlsx에서 따로 계산한 값 ③ HTML 표와 모든 칸 대조한다.

실행: python runtat/stage2/check_stage2.py     (실패가 있으면 종료 코드 1)
기대값은 xlsx에서만 읽는다.  이어서 틀린 기대값표, 규칙을 일부러 되돌린 계산, 양식 변형이 모두 잡히는지 확인한다.
"""
import contextlib
import hashlib
import io
import sys
import tempfile
import types
from datetime import date, datetime, timedelta
from html.parser import HTMLParser
from pathlib import Path

from openpyxl import load_workbook

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1] / "modules/runtat"), str(HERE.parent / "stage1"), str(HERE.parent / "stage0")]
import calc_tat
import mes_reader as M
import preview
import tat_calc as T
from check_stage0 import SOURCE as SOURCE0
from check_stage0 import to_when

EXPECTED = HERE / "기대값표.xlsx"
SOURCES = {"단계2 샘플": HERE / "가짜_TAT_일정.xlsx", "단계0 샘플": SOURCE0}
FIELDS = ["순위", "정렬 묶음", "행", "조회대상 LOT", "모델코드", "상세목적", "상태", "판정", "목표 차이(일)", "TAT·경과(일)", "목표(일)", "투입일", "목표일",
          "완성일", "마지막 공정", "마지막 진행일", "멈춘 날(일)", "예상 완성일", "예상 잔여(일)", "예상 TAT(일)", "예상 근거", "근거 LOT 수", "사람 확인"]
GROUPS = ["진행 중 초과", "초과 예상", "완성 초과", "확인 필요", "예상 불가", "목표 없음", "진행 중 기준 이내", "투입 전", "완성 기준 이내"]
SHEETS = {**dict.fromkeys(SOURCES, FIELDS), "요약": ["항목", *SOURCES], "기준": ["항목", "값"]}
FAILED, COUNT = [], 0


def ok(name, condition, detail=""):
    global COUNT
    COUNT += 1
    if not condition:
        FAILED.append(name)
        print(f"실패 · {name}" + (f" · {detail}" if detail != "" else ""))


def load_expected(path):
    wb = load_workbook(path)
    if wb.sheetnames != list(SHEETS):
        raise ValueError(f"기대값표 시트가 다름: {wb.sheetnames}")
    out = {}
    for name, fields in SHEETS.items():
        header = [c.value for c in wb[name][2]]
        if header != fields:
            raise ValueError(f"기대값표 '{name}' 열 제목이 다름: {header}")
        out[name] = [[v.date() if isinstance(v, datetime) and name in SOURCES else v for v in r]
                     for r in wb[name].iter_rows(min_row=3, max_col=len(fields), values_only=True)]
    if [r[0] for r in out["요약"]] != ["LOT", *GROUPS]:
        raise ValueError("기대값표 '요약' 항목이 다름")
    if [r[0] for r in out["기준"]] != ["기준 시각"] or not isinstance(out["기준"][0][1], datetime):
        raise ValueError("기대값표 '기준'에 기준 시각이 없음")
    return out


def differences(name, want, got):
    out = [] if len(want) == len(got) else [f"{name}: 기대 {len(want)}행, 계산 {len(got)}행"]
    for w, g in zip(want, got):
        out += [f"{name} {w[2]}행 '{f}': 기대 {x!r}, 계산 {y!r}" for f, x, y in zip(FIELDS, w, g) if x != y or isinstance(x, str) != isinstance(y, str)]
    return out


def total(rows):
    return [len(rows)] + [sum(r[1] == g for r in rows) for g in GROUPS]


def engine(path, ref, module=T):
    book = M.Book(path)
    return [[get(r) for get in module.COLUMNS.values()] for r in module.calculate(M.read(book, M.find_layout(book), ref))]


def middle_up(values):
    """중앙값을 올림.  (정렬해서 가운데 둘의 합을 2로 나눔)"""
    v = sorted(values)
    return -(-(v[(len(v) - 1) // 2] + v[len(v) // 2]) // 2)


def reference(path, ref):
    """원본 xlsx를 고정 위치로 직접 읽어 따로 계산 (단계 1 읽기 · 단계 2 계산 코드를 쓰지 않음)."""
    wb = load_workbook(path)
    ws = wb["일정"]
    nos = [str(ws.cell(2, c).value) for c in range(8, ws.max_column + 1)]
    end, targets = nos.index("95000"), {r[1]: r[2] for r in wb["TAT"].iter_rows(min_row=3, max_col=3, values_only=True)}
    lots, seen = [], set()
    for r in range(5, ws.max_row + 1):
        raw = tuple(ws.cell(r, c).value for c in range(2, 8 + len(nos)))
        if raw in seen:
            continue
        seen.add(raw)
        first, cur, bad, check, days = to_when(raw[0]), raw[5], False, raw[0] is None, {}
        for i, v in enumerate(raw[6:]):
            if v is None:
                continue
            when = to_when(v)
            if when is None or (first and when.date() < first.date()):
                bad = True
            elif when > ref:
                check = True
            else:
                days[i] = when
        bad = bad or bool(days and 0 not in days)
        dates = {i: x.date() for i, x in days.items()}
        last = max(days, key=lambda i: (days[i] if all(x.time() != datetime.min.time() for x in days.values()) else dates[i], i)) if days else None
        rework = any(days[a] > days[b] and dates[a] >= dates[b] for a in days for b in days if a < b) and not isinstance(raw[6], str)
        target = targets.get(f"{raw[4]}{raw[2]}")
        check = check or bad or rework or target is None or (str(cur) if cur else None) != (nos[last] if days else None)
        lots.append(dict(r=r, lot=raw[1], pjt=raw[3], purpose=raw[2], model=raw[4], bad=bad, dates=dates, last=last, rework=rework, target=target, check=check))
    alike = lambda x: [y for y in lots if (y["lot"], y["model"], y["pjt"]) == (x["lot"], x["model"], x["pjt"])]
    clash = {x["r"]: alike(x) for x in lots if len(alike(x)) > 1}
    for x in lots:
        x["bad"] = x["bad"] or x["r"] in clash
        x["check"] = x["check"] or x["bad"]
    today, out = ref.date(), []
    for x in lots:
        if x["r"] in clash and clash[x["r"]][0] is not x:               # 충돌은 첫 행 자리에 1건만
            continue
        dates, target, last = x["dates"], x["target"], x["last"]
        done = dates.get(end)
        state = "완성" if done else "진행 중" if dates else "투입 전"
        v = dict.fromkeys(FIELDS)
        v.update({"행": x["r"], "조회대상 LOT": x["lot"], "모델코드": x["model"], "상세목적": x["purpose"], "상태": state, "목표(일)": target,
                  "투입일": dates.get(0), "완성일": done, "사람 확인": "예" if x["check"] else None})
        if x["bad"]:
            v.update({"정렬 묶음": "확인 필요", "판정": "확인 필요", "TAT·경과(일)": "?"})
            if x["r"] in clash:
                pack = clash[x["r"]]
                kind = lambda y: "완성" if end in y["dates"] else "진행 중" if y["dates"] else "투입 전"
                for f, get in {"상태": kind, "상세목적": lambda y: y["purpose"], "목표(일)": lambda y: y["target"],
                               "투입일": lambda y: y["dates"].get(0), "완성일": lambda y: y["dates"].get(end)}.items():
                    v[f] = get(x) if len({get(y) for y in pack}) == 1 else "?"
                v["행"] = ", ".join(str(y["r"]) for y in pack)
        elif not dates:
            v.update({"정렬 묶음": "투입 전", "판정": "투입 전"})
        else:
            spent = ((done or today) - dates[0]).days
            v["TAT·경과(일)"], final = spent, spent
            v["목표일"] = target and dates[0] + timedelta(int(target))
            if not done:
                v.update({"마지막 공정": nos[last], "마지막 진행일": dates[last], "멈춘 날(일)": (today - dates[last]).days})
                final = None
                past = [y for y in lots if end in y["dates"] and not y["bad"] and not y["rework"] and y["model"] == x["model"] and last in y["dates"]]
                exact = [y for y in past if y["purpose"] == x["purpose"]]
                if past:
                    use = exact or past
                    a = middle_up([(y["dates"][end] - y["dates"][last]).days for y in use])
                    b = middle_up([(y["dates"][end] - y["dates"][min(i for i in y["dates"] if i > last)]).days for y in use])
                    finish = max(dates[last] + timedelta(a), today + timedelta(b))
                    final = (finish - dates[0]).days
                    v.update({"예상 완성일": finish, "예상 잔여(일)": (finish - today).days, "예상 TAT(일)": final,
                              "예상 근거": "같은 모델·목적" if exact else "같은 모델", "근거 LOT 수": len(use)})
            if target is None:
                verdict = group = "목표 없음"
            elif spent > target:
                verdict, group, final = "초과", state + " 초과", spent
            elif final is None:
                verdict = group = "예상 불가"
            elif final > target:
                verdict = group = "초과 예상"
            else:
                verdict, group = "기준 이내", state + " 기준 이내"
            v.update({"판정": verdict, "정렬 묶음": group, "목표 차이(일)": None if None in (target, final) else final - target})
        out.append(v)
    big = 10 ** 6
    down = lambda n: big if n is None else -n
    out.sort(key=lambda v: (GROUPS.index(v["정렬 묶음"]), down(v["목표 차이(일)"]), down(v["멈춘 날(일)"]), int(str(v["행"]).split(",")[0])))
    return [[i if f == "순위" else v[f] for f in FIELDS] for i, v in enumerate(out, 1)]


class Table(HTMLParser):
    def __init__(self, html, name="tat"):
        super().__init__()
        self.name = name
        self.rows, self.on, self.text = [], False, None
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self.on = dict(attrs).get("id") == self.name
        elif self.on and tag == "tr":
            self.rows.append([])
        elif self.on and tag in ("td", "th"):
            self.text = ""

    def handle_data(self, data):
        if self.text is not None:
            self.text += data

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self.text is not None:
            self.rows[-1].append(self.text)
            self.text = None


def shown(field, v):
    if v is None:
        return ""
    if isinstance(v, date):
        return v.isoformat()
    if field == "목표 차이(일)" and v > 0:
        return f"+{v}"
    return str(v)


def sample_checks(folder):
    expected = load_expected(EXPECTED)
    ref = expected["기준"][0][1]
    for k, (name, path) in enumerate(SOURCES.items(), 1):
        digest, want = hashlib.sha256(path.read_bytes()).hexdigest(), expected[name]
        got, own = engine(path, ref), reference(path, ref)
        for label, rows in (("계산", got), ("따로 계산", own)):
            for w, g in zip(want, rows):
                for f, x, y in zip(FIELDS, w, g):
                    ok(f"{name} {w[2]}행 {f} ({label})", x == y and isinstance(x, str) == isinstance(y, str), f"기대 {x!r}, 결과 {y!r}")
            ok(f"{name} LOT 수 ({label})", len(rows) == len(want), len(rows))
            ok(f"{name} 요약 ({label})", total(rows) == [r[k] for r in expected["요약"]], total(rows))
        book = M.Book(path)
        rows = T.calculate(M.read(book, M.find_layout(book), ref))
        ok(f"{name} 프로그램 요약", list(T.summary(rows).values()) == [r[k] for r in expected["요약"]])
        out = folder / "t.html"
        with contextlib.redirect_stdout(io.StringIO()):
            code = calc_tat.main([str(path), "--ref", ref.isoformat(), "--out", str(out)])
        table = Table(out.read_text(encoding="utf-8")).rows
        ok(f"{name} HTML 표", code == 0 and table == [FIELDS] + [[shown(f, v) for f, v in zip(FIELDS, w)] for w in want])
        ok(f"{name} 원본 그대로", hashlib.sha256(path.read_bytes()).hexdigest() == digest)
    return expected, ref


def tampered(expected, ref, folder):
    """기대값을 한 칸씩 틀리게, 열 · 행 · 시트를 빼면 실패하는지."""
    got = {name: engine(path, ref) for name, path in SOURCES.items()}
    for name, rows in got.items():
        for r, row in enumerate(expected[name]):
            for c, f in enumerate(FIELDS):
                wrong = [list(x) for x in expected[name]]
                wrong[r][c] = 999
                ok(f"틀린 기대값 {name} {row[2]}행 {f}", differences(name, wrong, rows))
            ok(f"빠진 행 {name} {row[2]}행", differences(name, expected[name][:r] + expected[name][r + 1:], rows))
    path = folder / "e.xlsx"
    changes = [(f"{n} 시트 삭제", lambda wb, n=n: wb.remove(wb[n])) for n in SHEETS]
    changes += [(f"{f} 열 삭제", lambda wb, c=c: wb["단계2 샘플"].delete_cols(c)) for c, f in enumerate(FIELDS, 1)]
    for label, change in changes:
        wb = load_workbook(EXPECTED)
        change(wb)
        wb.save(path)
        try:
            load_expected(path)
            ok(f"기대값표 {label}", False)
        except ValueError:
            ok(f"기대값표 {label}", True)


MUTANTS = [  # 규칙을 일부러 되돌린 계산 → 기대값과 달라야 함
    ("같으면 초과로 봄", "elif row.days > target:", "elif row.days >= target:"),
    ("예상이 같으면 초과 예상", "row.verdict = WILL_OVER if row.gap > 0", "row.verdict = WILL_OVER if row.gap >= 0"),
    ("멈춘 날을 무시", "return max(usual, earliest)", "return usual"),
    ("마지막 진행일을 무시", "return max(usual, earliest)", "return earliest"),
    ("중앙값 버림 (마지막 공정)", "math.ceil(median(a", "math.floor(median(a"),
    ("중앙값 버림 (다음 공정)", "math.ceil(median(b", "math.floor(median(b"),
    ("재작업 LOT을 근거로 씀", "or lot.rework or", "or"),
    ("상세목적을 안 가림", "[(SAME_PURPOSE, model, M.key(lot.purpose))] if lot.purpose else []", "[]"),
    ("같은 모델로 넓히지 않음", " + [(SAME_MODEL, model)]", ""),
    ("투입일을 1일로 셈", "(lot.done.date() if lot.done else today) - start).days", "(lot.done.date() if lot.done else today) - start).days + 1"),
    ("뒤 열을 현재 위치로 봄", "at = latest(lot, index)", "at = max(lot.dates, key=index.get)"),
    ("많이 넘은 순 정렬 뒤집음", "-row.gap if", "row.gap if"),
    ("멈춘 순 정렬 뒤집음", "-row.idle if", "row.idle if"),
    ("목표일 올림", "math.floor(target)", "math.ceil(target)"),
    ("같은 LOT 충돌을 행마다 셈", "for members in result.groups():", "for members in [[x] for x in result.lots]:"),
    ("충돌한 값 중 첫 행 값을 보임", 'return "?" if any(v != first for v in rest) else first', "return first"),
    ("오류 LOT도 계산", "if lot.unusable:\n            row.verdict", "if lot.unusable and not lot.start:\n            row.verdict"),
]


def mutants(expected, ref):
    source = Path(T.__file__).read_text(encoding="utf-8")
    for name, old, new in MUTANTS:
        ok(f"변이 자리 {name}", source.count(old) == 1, source.count(old))
        module = types.ModuleType("mutant")
        module.__file__ = T.__file__
        sys.modules["mutant"] = module
        exec(compile(source.replace(old, new), "mutant", "exec"), module.__dict__)
        ok(f"변이 {name}", any(differences(n, expected[n], engine(p, ref, module)) for n, p in SOURCES.items()))


def conflicts(ref, folder):
    """같은 LOT 충돌 (작업방 Dot 단계 2 블로커).  GK002(6행: 목표 10일 · TAT 10일)를 복사해 바꾼 xlsx를 저장 · 재개봉해 확인."""
    path, out, later = folder / "c.xlsx", folder / "c.html", datetime(2026, 12, 13, 9)

    def run(*copies, first=False):
        """copies: 복사한 행마다 바꿀 칸 {열: 값}.  first: 바꾼 행이 원래 행보다 앞에 오게."""
        wb = load_workbook(SOURCES["단계2 샘플"])
        ws = wb["일정"]
        base = [ws.cell(6, c).value for c in range(1, 16)]
        rows = [{**dict(enumerate(base, 1)), **change} for change in copies]
        spots = [28 + i for i in range(len(rows))]
        if first:
            rows, spots = [rows[0], dict(enumerate(base, 1))], [6, 28]
        for r, row in zip(spots, rows):
            for c, v in row.items():
                ws.cell(r, c).value = v
        wb.save(path)
        before = path.read_bytes()
        with contextlib.redirect_stdout(io.StringIO()):
            calc_tat.main([str(path), "--ref", ref.isoformat(), "--out", str(out)])
        ok("충돌 xlsx 원본 그대로", path.read_bytes() == before)
        book = M.Book(path)
        result = M.read(book, M.find_layout(book), ref)
        got = T.calculate(result)
        ok("충돌 xlsx: 따로 계산과 같음", engine(path, ref) == reference(path, ref))
        html = out.read_text(encoding="utf-8")
        listed = [r for r in Table(html, "conflict").rows[1:] if r[0] == "GK002"]
        shown_rows = [r for r in Table(html).rows[1:] if r[3] == "GK002"]
        return [r for r in got if r.lot.lot == "GK002"], T.summary(got), listed, shown_rows, result

    source = M.Book(SOURCES["단계2 샘플"])
    clean = T.summary(T.calculate(M.read(source, M.find_layout(source), ref)))
    # 진행 중 LOT은 GK002가 예상 근거에서 빠져 판정이 달라질 수 있음 (reference와 대조).  나머지 묶음은 그대로여야 함
    fixed = lambda n: {k: n[k] for k in ("LOT", "완성 초과", T.CHECK, "완성 기준 이내")}
    held = {"LOT": 22, "완성 초과": 1, T.CHECK: 3, "완성 기준 이내": 4}
    for label, first in (("뒤", False), ("앞", True)):
        rows, n, listed, html, result = run({15: later}, first=first)
        ok(f"충돌 행이 {label}: 확정 0건 · 확인 1건", [(r.verdict, r.days, r.gap, r.due) for r in rows] == [(T.CHECK, None, None, None)], rows)
        ok(f"충돌 행이 {label}: LOT 수 · 완성 초과 그대로, 기준 이내에서 빠짐", fixed(n) == held, n)
        ok(f"충돌 행이 {label}: 원본 2행 보존", [x.row for x in result.lots if x.lot == "GK002"] == [6, 28] and [x.row for x in rows[0].members] == [6, 28])
        days = ("2026-12-13", "2026-12-12") if first else ("2026-12-12", "2026-12-13")
        ok(f"충돌 행이 {label}: HTML에 원본 두 행과 다른 칸", [r[3] for r in listed] == ["6", "28"]
           and all(f"O{r[3]} [95000" in r[4] and day in r[4] and " · " not in r[4] for r, day in zip(listed, days)), listed)
        ok(f"충돌 행이 {label}: HTML 표 1줄 · 완성일 ?", [(r[2], r[7], r[13]) for r in html] == [("6, 28", T.CHECK, "?")], html)
        ok(f"충돌 행이 {label}: 단계 1 요약도 1건", preview.headline(result).startswith("LOT 22건 중 19건"), preview.headline(result))
    rows, n, listed, html, _ = run({})
    ok("똑같은 행은 충돌 아님", n == clean and not listed and [(r.verdict, r.days) for r in rows] == [(T.WITHIN, 10)], rows)
    for label, change in (("모델", {6: "FM-D2"}), ("PJT", {5: "PJ-Z"})):
        rows, n, listed, html, _ = run({**change, 15: later})
        ok(f"{label}이 다른 같은 LOT 번호는 따로 판정", n["LOT"] == clean["LOT"] + 1 and not listed and len(rows) == 2
           and {r.days for r in rows} == {10, 11} and T.CHECK not in {r.verdict for r in rows}, rows)
    rows, n, listed, html, _ = run({15: later}, {}, {15: None, 7: 2300}, {4: "조건변경"})
    ok("세 가지로 다른 행 + 똑같은 행: 충돌 1건, 다른 값은 ?", fixed(n) == held and [r[3] for r in listed] == ["6", "28", "30", "31"]
       and [(r[2], r[5], r[6], r[10], r[11], r[13]) for r in html] == [("6, 28, 30, 31", "?", "?", "?", "2026-12-02", "?")], html)


def variants(ref, folder):
    path = folder / "v.xlsx"

    def run(change, when=ref):
        wb = load_workbook(SOURCES["단계2 샘플"])
        change(wb["일정"], wb["TAT"])
        wb.save(path)
        book = M.Book(path)
        return {r.lot.row: r for r in T.calculate(M.read(book, M.find_layout(book), when))}

    same = lambda ws, tat: None
    r = run(same, date(2026, 12, 18))
    ok("날짜만 기준일이어도 같은 판정", (r[11].days, r[8].forecast, r[8].left) == (13, date(2026, 12, 21), 3))
    r = run(same, datetime(2026, 12, 14, 0, 0))
    ok("기준 시각에 아직 완성 안 된 LOT은 근거로 안 씀", (r[7].state, r[11].samples) == (T.GOING, 2), r[7])
    r = run(lambda ws, tat: ws.delete_rows(5, 3))
    ok("근거 LOT이 없으면 초과 예상을 내지 않음", (r[7].verdict, r[7].forecast) == (T.NO_FORECAST, None), r[7])
    r = run(lambda ws, tat: tat.delete_rows(3, 5))
    ok("기준이 없으면 정상으로 세지 않음", {x.verdict for x in r.values()} == {T.NO_TARGET, T.CHECK, T.BEFORE}, r)
    r = run(lambda ws, tat: ws.delete_cols(15))
    ok("95000 열이 없으면 완성 · 예상 없음", not any(x.state == T.DONE or x.forecast for x in r.values()))

    def twin(ws, tat):
        for c in range(2, 16):
            ws.cell(28, c, ws.cell(5, c).value)
        ws.cell(28, 15, datetime(2026, 12, 16, 9))
    r = run(twin)
    ok("같은 LOT 여러 행은 근거에서 뺌", r[8].samples == 2, r[8])

    conflicts(ref, folder)

    def beyond(ws, tat):                                                # 95000 열 뒤의 공정만 진행된 LOT
        for row, v in ((2, 96000), (3, "출하"), (4, "FINAL")):
            ws.cell(row, 16, v)
        ws.cell(8, 16, datetime(2026, 12, 17, 23, 0))
    r = run(beyond)
    ok("95000을 건너뛴 LOT은 예상 불가", (r[8].state, r[8].verdict) == (T.GOING, T.NO_FORECAST), r[8])

    def hostile(ws, tat):
        ws["C8"] = "<script>x</script>"
    run(hostile)
    out = folder / "h.html"
    with contextlib.redirect_stdout(io.StringIO()):
        calc_tat.main([str(path), "--ref", ref.isoformat(), "--out", str(out)])
        ok("없는 파일 코드 3", calc_tat.main([str(folder / "none.xlsx"), "--out", str(out)]) == 3)
    ok("HTML 글자 그대로", "<script>" not in out.read_text(encoding="utf-8"))
    wb = load_workbook(path)
    wb["일정"].delete_rows(2)
    wb.save(path)
    with contextlib.redirect_stdout(io.StringIO()):
        ok("열을 못 맞추면 코드 2", calc_tat.main([str(path), "--out", str(out)]) == 2)


def main():
    with tempfile.TemporaryDirectory() as folder:
        folder = Path(folder)
        expected, ref = sample_checks(folder)
        tampered(expected, ref, folder)
        mutants(expected, ref)
        variants(ref, folder)
    if FAILED:
        print(f"실패 {len(FAILED)}건 / 검사 {COUNT}건")
        return 1
    print(f"통과 · 검사 {COUNT}건: LOT {sum(len(expected[n]) for n in SOURCES)}건 × {len(FIELDS)}항목을 계산 · 따로 계산 · HTML과 대조, "
          f"규칙을 되돌린 계산 {len(MUTANTS)}가지 모두 잡음")
    return 0


if __name__ == "__main__":
    sys.exit(main())
