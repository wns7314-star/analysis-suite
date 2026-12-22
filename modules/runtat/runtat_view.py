"""계산 결과 → 처음 보는 사람도 읽을 수 있는 문구 (Tk 없음).  숫자는 tat_calc가 낸 값 그대로."""
from openpyxl.utils import get_column_letter

import mes_reader as M
import tat_calc as T

OVER, SOON, DONE_OVER, CHECK, NO_FORECAST, NO_TARGET, FINE, BEFORE, DONE_FINE = T.GROUPS
URGENT = (OVER, SOON, CHECK)
ORDER = [*URGENT, *(g for g in T.GROUPS if g not in URGENT)]            # 화면 순서: 지금 챙길 것 먼저, 나머지는 계산 순서 그대로
CHIPS = [  # (이름, 묶음, 색)
    ("챙길 LOT", URGENT, "plain"), ("목표 넘음", (OVER,), "over"), ("넘을 것 같음", (SOON,), "soon"), ("확인 필요", (CHECK,), "check"),
    ("판정 못 함", (NO_FORECAST, NO_TARGET), "unknown"), ("목표 안", (FINE,), "plain"), ("투입 전", (BEFORE,), "plain"),
    ("완성", (DONE_OVER, DONE_FINE), "plain"), ("전체", tuple(T.GROUPS), "plain")]
COLOR = {OVER: "over", SOON: "soon", CHECK: "check", NO_FORECAST: "unknown", NO_TARGET: "unknown"}


def ordered(rows):
    return sorted(rows, key=lambda r: ORDER.index(r.group))             # 같은 묶음 안의 순서는 유지됨


def count(rows, groups):
    return sum(r.group in groups for r in rows)


def pick(rows, chip, find=""):
    """화면 표에 보일 [(순위, Row)].  찾는 글이 있으면 묶음과 상관없이 모든 LOT에서 찾는다.  보고용 1장도 이것을 쓴다."""
    words, groups = M.key(find), CHIPS[chip][1]
    return [(rank, r) for rank, r in enumerate(rows, 1) if (words in M.key(r.lot.lot) if words else r.group in groups)]


def identity(row):
    """다시 읽은 뒤에도 같은 LOT을 찾는 값."""
    lot = row.lot
    return (M.key(lot.lot), M.key(lot.model), M.key(lot.pjt)) if lot.lot else ("", lot.row)


def n(v):
    return f"{v:g}"


def day(d, ref):
    return f"{d:%m-%d}" if d.year == ref.year else f"{d:%Y-%m-%d}"


def headline(rows):
    count = {g: sum(r.group == g for r in rows) for g in T.GROUPS}
    urgent = sum(count[g] for g in URGENT)
    unknown = count[NO_FORECAST] + count[NO_TARGET]
    if urgent:
        return f"지금 챙길 LOT {urgent}건 — 목표 넘음 {count[OVER]} · 넘을 것 같음 {count[SOON]} · 확인 필요 {count[CHECK]}"
    return "지금 챙길 LOT이 없어요" + (f" (판정 못 한 {unknown}건은 따로 봐 주세요)" if unknown else "")


def verdict(row):
    g, gap = row.group, row.gap
    if g == OVER:
        return f"{n(gap)}일 넘음"
    if g == SOON:
        return f"{n(gap)}일 넘을 듯"
    if g == DONE_OVER:
        return f"완성 · {n(gap)}일 넘김"
    if g == DONE_FINE:
        return "완성 · 목표 안"
    if g == FINE:
        return f"{n(-gap)}일 여유" if gap else "목표에 딱 맞음"
    return {NO_FORECAST: "예상 못 함", NO_TARGET: "목표 없음"}.get(g, g)


def spent(row):
    if row.group == CHECK:
        return "계산 안 함"
    goal = "목표 없음" if row.lot.target is None else f"{n(row.lot.target)}일"
    return f"{'투입 전' if row.days is None else f'{row.days}일'} / {goal}"


def finish(row, ref):
    if row.group == CHECK:
        return "계산 안 함"
    if row.lot.done:
        return f"{day(row.lot.done, ref)} 완성"
    if row.forecast:
        return f"{day(row.forecast, ref)} ({row.forecast_days}일째)"
    return "예상 못 함" if row.state == T.GOING else "-"


def kind(row):
    purpose = T.agreed(row.members, lambda x: x.purpose)
    return f"{row.lot.model} · {'목적이 행마다 다름' if purpose == '?' else purpose or '목적 빈 칸'}"


def issues(result, row):
    """이 LOT의 원본 행에 붙은 오류 · 확인 (참고는 뺌).  심한 것 먼저."""
    lines = {x.row for x in row.members}
    found = [i for i in result.issues if i.sheet == result.layout.sheet and i.row in lines and i.level != M.INFO]
    return sorted(found, key=lambda i: i.level != M.ERROR)


def _line(i):
    return f"{i.cell} {i.column} — {i.message}" + (f" (지금 값: {i.value})" if i.value else "")


def causes(result, row):
    """'확인 필요'가 된 까닭 [(짧은 말, 자세한 말)].  다른 '확인'과 섞지 않는다."""
    out = []
    if len(row.members) > 1:
        lines = "·".join(str(x.row) for x in row.members)
        out.append((f"{lines}행 내용이 서로 다름", f"{lines}행이 같은 LOT인데 내용이 달라요. 맞는 행 하나만 남기면 계산돼요"))
    first = result.layout.fields["최초투입시간"]                          # 이 열은 틀려도 계산에 영향이 없음
    out += [(f"{i.cell} {i.kind}", _line(i)) for i in issues(result, row) if i.level == M.ERROR and i.col != first]
    if not out:                                                         # 이 행이 아닌 곳의 문제: 병합된 칸 · 공정 열 없음
        out += [(i.kind, _line(i)) for i in result.issues if i.kind in ("병합된 칸", "투입 공정 없음")]
    return out or [("원본 값 확인", "원본 표에서 이 행을 확인해 주세요")]


def blockers(result, row):
    return [long for _, long in causes(result, row)]


def reason(result, row):
    """표에 보일 한 줄."""
    if row.group == CHECK:
        found = causes(result, row)
        return found[0][0] + (f" 외 {len(found) - 1}" if len(found) > 1 else "")
    parts = []
    if row.position:
        parts.append(f"{row.position} 끝낸 뒤 {row.idle}일째" if row.idle else f"{row.position} 오늘 끝남")
    if row.group == NO_FORECAST:
        parts.append("비교할 완성 LOT 없음")
    parts += [f"※{k}" for k in dict.fromkeys(i.kind for i in issues(result, row)) if k != "TAT 기준 없음"]
    return " · ".join(parts)


def detail(result, row):
    """[(모양, 글)]  모양: 제목 · 본문 · 주의"""
    lot, ref = row.lot, result.ref
    name = {p.no: p.name for p in result.processes}
    where = " · ".join(str(x.row) for x in row.members)
    out = [("제목", f"{lot.lot or '(LOT 번호 빈 칸)'}   {kind(row)}   {lot.pjt}   원본 {where}행")]
    target = lot.target
    if row.group == CHECK:
        out.append(("본문", "원본 값을 확인해야 계산할 수 있어요."))
        return out + [("주의", line) for line in blockers(result, row)]
    if row.group == BEFORE:
        out.append(("본문", "아직 투입 전이에요 (1000번 진행일 없음)." + (f" 목표는 {n(target)}일이에요." if target else "")))
    else:
        start = day(lot.start, ref)
        text = (f"{start} 투입 → {day(lot.done, ref)} 완성, {row.days}일 걸렸어요." if lot.done
                else f"{start} 투입, 기준일({day(ref, ref)})까지 {row.days}일 지났어요.")
        if target is None:
            text += " TAT 시트에 이 모델 · 목적의 목표가 없어요."
        else:
            over = row.days - target
            text += f" 목표 {n(target)}일({day(row.due, ref)})" + (f"을 {n(over)}일 넘었어요." if over > 0 else f"까지 {n(-over)}일 남았어요." if not lot.done else " 안이에요.")
        out.append(("본문", text))
    if row.state == T.GOING:
        at = f"{row.position} {name.get(row.position, '')}".strip()
        out.append(("본문", f"마지막으로 끝낸 공정: {at} ({day(row.position_day, ref)}), 그 뒤 {row.idle}일 지났어요."))
        if row.forecast:
            text = f"예상 완성 {day(row.forecast, ref)} · 투입부터 {row.forecast_days}일"
            if target is not None:
                late = row.forecast_days - target
                text += f" · 목표보다 {n(late)}일 늦음" if late > 0 else f" · 목표보다 {n(-late)}일 빠름" if late else " · 목표와 같은 날"
            few = " (적어서 크게 틀릴 수 있어요)" if row.samples < 3 else ""
            out.append(("본문", f"{text} — {row.basis} 완성 LOT {row.samples}건으로 낸 추정{few}"))
        else:
            out.append(("본문", "같은 모델의 완성 LOT이 없어서 완성일을 예상하지 못했어요. 목표 안이라는 뜻이 아니에요."))
    return out + [("주의", _line(i)) for i in issues(result, row) if i.kind != "TAT 기준 없음"]


def goal_source(view):
    """붙여넣은 표의 목표가 어디서 왔는지 (짧은 말, 못 쓰면 알릴 말).  파일 · 예제는 제 TAT 시트를 쓰므로 빈 글."""
    if view.source.path:
        return "", ""
    if any(days is not None for days, _ in view.result.targets.values()):
        return f"목표: {view.targets_from}", ""
    if view.targets_from:
        return "목표 없음", f"목표가 없어 판정하지 못했어요 — 마지막으로 연 파일({view.targets_from})에 쓸 수 있는 목표가 없어요"
    return "목표 없음", "목표가 없어 판정하지 못했어요 — TAT 시트가 있는 파일을 한 번 연 뒤 다시 붙여넣어 주세요"


def file_problems(result):
    """LOT 한 건이 아니라 파일 전체에 걸린 문제."""
    lay = result.layout
    return [f"{i.kind} ({i.sheet} {i.cell})" for i in result.issues
            if i.level == M.ERROR and (i.sheet != lay.sheet or i.row < lay.data_row or i.kind in ("데이터 없음", "병합된 칸"))]


def column_name(s, row, c):
    """열 맞추기 목록에 보일 이름: 'C · 조회대상 LOT'."""
    words = list(dict.fromkeys(filter(None, (M.text(s.head(r, c)) for r in range(row, row + 3)))))
    return f"{get_column_letter(c)} · {' / '.join(words)[:24] or '(빈 제목)'}"
