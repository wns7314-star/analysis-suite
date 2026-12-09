"""Plain-language verdict for one DIDOV result.

The detailed DIDOV stages stay available, but a user first needs one answer:
"Is there a difference? Is it within spec? Can I decide yet?"  This module turns
an analysis result (the dict returned by ``data_stats.analyze`` or saved as
재현기록.json) into that answer.  It adds no new statistics: every number shown
is already in the result.
"""
from __future__ import annotations

import math

try:
    from suite import plain as inf          # plain words only (no scipy): the case report imports this file
except ImportError:  # the tool started on its own
    import sys as _sys
    from pathlib import Path as _Path
    _sys.path.insert(0, str(_Path(__file__).resolve().parents[2]))
    from suite import plain as inf

# Same strings as data_stats.MODES (a test keeps them in sync) so the suite's case
# report can import this file without loading scipy.
DIST, GROUP, PAIR, CORR, TIME, MAP, CROSS, MATRIX = (
    "분포", "조건별 비교", "대응 비교", "연속형 관계", "시간 추이", "면내 분포", "범주 교차", "상관 행렬",
)

# level: what colour the card uses.  clear = a definite finding, calm = nothing
# notable, hold = cannot decide yet, info = description only.
CLEAR, CALM, HOLD, INFO = "clear", "calm", "hold", "info"
ALPHA = 0.05


def num(v, digits=3):
    if v is None:
        return "-"
    try:
        f = float(v)
    except (TypeError, ValueError):
        return str(v)
    if not math.isfinite(f):
        return "-"
    if f != 0 and (abs(f) >= 1e5 or abs(f) < 1e-3):
        return f"{f:.3g}"
    text = f"{f:.{digits}f}".rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


def ptext(p):
    if p is None:
        return "p값 없음"
    return "p < 0.001" if p < 0.001 else f"p = {num(p, 3)}"


def josa(word, pair="은는"):
    """Korean particle after ``word`` (은/는, 이/가, 와/과)."""
    word = str(word).strip()
    last = word[-1:] or " "
    if "가" <= last <= "힣":
        has_final = (ord(last) - 0xAC00) % 28 != 0
        return word + (pair[0] if has_final else pair[1])
    return word + f"{pair[0]}({pair[1]})"


def _hold_reason(notes):
    for note in notes:
        if "Lot이 완전히" in note or ("보류" in note and "공정능력" not in note):
            return note
    return None


def _spec(m):
    raw = m.get("규격 이탈 / 유효 원시값")
    if raw in (None, ""):
        return None
    try:
        out, total = (int(s) for s in str(raw).split("/"))
        return out, total
    except ValueError:
        return None


def verdict(r: dict) -> dict:
    """Return dict(level, label, headline, evidence, caution, next)."""
    chart = r.get("chart", {})
    mode = chart.get("mode") or r.get("config", {}).get("mode")
    unit = chart.get("unit") or ""
    u = (" " + unit) if unit else ""
    y = chart.get("y") or "측정값"
    n = chart.get("n")
    m = {k: v for k, v in r.get("metrics", [])}
    effect, p, ci = r.get("effect"), r.get("p"), r.get("ci")
    tables = r.get("tables") or []
    notes = list(r.get("notes", []))
    hold = _hold_reason(notes)
    evidence = []
    units = m.get("독립 단위 수")
    if units not in (None, "판단 보류"):
        evidence.append(f"독립 시료 {units}개 · 유효 측정값 {n}개")
    elif n is not None:
        evidence.append(f"유효 측정값 {n}개 (독립 시료 미확정)")
    level, label, headline, nxt = INFO, "요약", f"{y} 기술 요약", ""
    test = r.get("test") or {}
    rank_test = test.get("compares") == "순위·분포" or "Kruskal" in str(r.get("method", ""))
    if test.get("name") and test.get("name") != "기술통계":
        evidence.append(f"검정 {test['name']} · 비교 대상 {test.get('compares') or '-'} · 분석 단위 {test.get('unit') or '-'}"
                        + (f" {test['n_units']}개" if test.get("n_units") else ""))
    if rank_test:
        evidence.append("순위 검정은 평균 차이를 검정하지 않습니다 (평균이 같아도 분포·순위가 다르면 차이로 나옴).")

    t2 = test or {}
    d, dnote = t2.get("delta"), t2.get("delta_note") or ""
    confirmed = t2.get("delta_confirmed", dnote == "사용자 지정")
    proposed = "" if confirmed else "(제안값·미확인)"
    def ci_text(ci):
        return f"95% CI {num(ci[0], 3)} ~ {num(ci[1], 3)}{u}" if ci else "신뢰구간 없음"
    def verdict3(v):
        return {"차이 있음": (CLEAR, "차이 있음"), "실무적으로 동등": (CALM, "실무적으로 동등"),
                "판단 불가": (HOLD, "판단 불가"), "Δ 미설정": (INFO, "Δ 미설정"),
                "Δ 확인 필요": (INFO, "Δ 확인 필요")}.get(v, (HOLD, "판단 보류"))
    def ptexts(x):
        """The uncorrected p only when there is one; the corrected p always under its own correction's name."""
        adj, raw = x.get("p_adj"), x.get("p")
        fam = x.get("family") or 1
        if adj is not None and fam > 1:
            name = x.get("correction_name") or "다중비교"
            return (f"보정 전 {ptext(raw)} · " if raw is not None else "") + f"{name} 보정 {ptext(adj)} (비교 {fam}개)"
        return ptext(raw)
    rank_word = " 순위 검정" if t2.get("test_kind") == "순위" else ""
    if mode in (PAIR, GROUP) and len(tables) == 2 and effect is not None:
        a, b = tables[0][0], tables[1][0]
        ma, mb = tables[0][2], tables[1][2]
        est = t2.get("estimate") or ("쌍별 평균 차이" if mode == PAIR else "평균 차이")
        evidence.append(f"{a} 평균 {num(ma)}{u} → {b} 평균 {num(mb)}{u}")
        if t2.get("method"):
            evidence.append(f"검정 선택: {t2['method']} · {t2.get('reason') or ''} · 보정 {t2.get('correction') or '없음'}")
        diff = f"{b} − {a} {est} {effect:+.3g}{u} ({ci_text(ci)})"
        if hold:
            level, label, headline = HOLD, "판단 보류", f"{diff}. 다만 원인을 조건 차이로 단정할 수 없음"
            nxt = "각 조건에 같은 Lot을 나누어 배정해 다시 측정하세요." if "Lot" in hold else "독립 시료를 추가해 다시 분석하세요."
        elif p is None or not ci:
            level, label, headline = HOLD, "판단 보류", f"{diff}. 독립 시료가 부족해 불확실성을 추정할 수 없음"
            nxt = "독립 시료(패널·Lot)를 추가해 다시 분석하세요."
        else:
            level, label = verdict3(t2.get("verdict"))
            if label == "Δ 확인 필요":
                judged = f"Δ 제안값 ±{num(d)}{u} 확인 필요 → 확인 전에는 동등·차이를 판정하지 않음"
            elif d and label != "Δ 미설정":
                judged = f"Δ ±{num(d)}{u} 기준 {label}"
            else:
                judged = "Δ를 정하면 동등·차이를 판정합니다"
            headline = f"{diff} · {t2.get('method') or ''}{rank_word} {ptexts(t2) if t2 else ptext(p)} · {judged}"
            nxt = {"차이 있음": "다음 Lot 또는 다른 독립 시료에서 같은 차이가 재현되는지 확인하세요.",
                   "실무적으로 동등": "Δ가 공정 규격·측정 반복성에 맞는지 확인하세요.",
                   "판단 불가": "신뢰구간이 Δ에 걸칩니다. 독립 시료를 늘려 다시 확인하세요.",
                   "Δ 확인 필요": "설정의 실무 임계값 Δ에 공정 규격·측정 반복성에 맞는 값을 넣고 다시 분석하세요."}.get(
                label, "실무 임계값 Δ를 정하세요.")
    elif mode == GROUP and len(tables) > 2:
        ranked = sorted((row for row in tables if row[2] is not None), key=lambda row: row[2])
        if ranked:
            evidence.append(
                f"가장 낮은 조건 {ranked[0][0]} {num(ranked[0][2])}{u} · 가장 높은 조건 {ranked[-1][0]} {num(ranked[-1][2])}{u}"
            )
        pairs = t2.get("pairs") or []
        what = "값의 순위(분포)" if rank_test else "평균"
        if t2.get("method"):
            evidence.append(f"검정 선택: {t2['method']} · {t2.get('reason') or ''} · 쌍별 보정 {t2.get('correction') or '-'}")
        if hold or p is None or not pairs:
            level, label, headline = HOLD, "판단 보류", "조건 간 차이를 판단할 근거가 부족함"
            nxt = "조건마다 독립 시료를 추가해 다시 분석하세요."
        else:
            counts = {k: sum(1 for x in pairs if x.get("verdict") == k)
                      for k in ("차이 있음", "실무적으로 동등", "판단 불가", "Δ 확인 필요", "판단 보류")}
            top = max(pairs, key=lambda x: abs(x.get("effect") or 0))
            sentence = (f"{top['b']} − {top['a']} {top['estimate']} {top['effect']:+.3g}{u} ({ci_text(top.get('ci95'))}, "
                        f"{ptexts(top)})")
            judged = (f"Δ ±{num(d)}{u} 기준" if d and confirmed else
                      f"Δ 제안값 ±{num(d)}{u} 확인 필요 · 판정 전 추정만" if d else "Δ 미설정")
            summary = (f"조건 쌍 {len(pairs)}개 ({judged}): 차이 있음 {counts['차이 있음']} · 실무적으로 동등 "
                       f"{counts['실무적으로 동등']} · 판단 불가 {counts['판단 불가']}"
                       + (f" · 판단 보류 {counts['판단 보류']}" if counts['판단 보류'] else ""))
            # the overall statement is the common result's (inference.summarize) — never decided here
            whole = t2.get("summary") or {}
            label = whole.get("label") or "판단 보류"
            level = {"전체 동등": CALM, "일부 차이": CLEAR, "부분 판정": HOLD, "Δ 미설정": INFO,
                     "Δ 확인 필요": INFO}.get(label, HOLD)
            headline = (f"조건에 따른 {y} {what} 비교 · {label}: {whole.get('text', '')} · {summary} · "
                        f"가장 큰 차이 {sentence} · 전체 {t2['method']} {ptext(p)}")
            nxt = "어느 조건끼리 다른지는 상세 결과(Verify)의 쌍별 비교를 확인하세요."
    elif mode == CORR and effect is not None:
        size = abs(effect)
        strength = "강한" if size >= 0.7 else "중간 정도의" if size >= 0.4 else "약한"
        x = chart.get("x") or "조건"
        trend = f"{josa(x, '이가')} 커질수록 {josa(y, '이가')} {'커지는' if effect > 0 else '작아지는'}"
        evidence.append(f"상관계수 r = {effect:.2f} (±1에 가까울수록 강한 관계)")
        if hold or p is None:
            level, label, headline = HOLD, "판단 보류", f"{x}–{y} 관계를 판단할 근거가 부족함"
            nxt = "독립 시료를 추가해 다시 분석하세요."
        elif p < ALPHA:
            level, label, headline = CLEAR, "관계 있음", f"{trend} {strength} 관계 ({ptext(p)})"
            nxt = "관계가 있어도 원인이라는 뜻은 아닙니다. 조건을 바꾼 확인 실험으로 검증하세요."
        else:
            level, label, headline = CALM, "관계 불명확", f"{josa(x, '와과')} {y} 사이 관계가 뚜렷하지 않음 ({ptext(p)})"
    elif mode == CROSS and p is not None:
        # rates: only the observed proportions and the test of association — no equivalence verdict is made
        if hold:
            level, label, headline = HOLD, "판단 보류", f"범주별 비율의 관찰값만 제시 (독립 단위 미확정) · 연관성 검정 {ptext(p)}"
        elif p < ALPHA:
            level, label, headline = CLEAR, "연관 있음", (f"범주에 따라 비율이 다름 (연관성 검정 {ptext(p)}) · "
                                                         "비율 차이의 크기는 세부 근거의 관찰값·신뢰구간 참고")
        else:
            level, label, headline = CALM, "차이 불명확", (f"범주 간 비율 차이가 뚜렷하지 않음 (연관성 검정 {ptext(p)}) · "
                                                          "같다는 뜻은 아님")

    spec = _spec(m)
    if spec:
        out, total = spec
        share = f"{num(out / total * 100, 1)}%" if total else "-"
        evidence.append(f"규격 이탈 {out}/{total}개 ({share})")
        if mode in (DIST, TIME, MAP):
            if out:
                level, label, headline = CLEAR, "규격 이탈 있음", f"규격을 벗어난 {y} {out}개 ({share})"
                nxt = "이탈한 시료의 원본 이미지·측정 위치를 먼저 확인하세요."
            else:
                level, label, headline = CALM, "규격 내", f"모든 {y} 값이 규격 안에 있음"
    if mode in (DIST, TIME, MAP) and "평균" in m:
        evidence.append(f"평균 {num(m['평균'])}{u} · 중앙값 {num(m.get('중앙값'))}{u}")
        if level == INFO:
            headline = f"{y} 평균 {num(m['평균'])}{u}"
    control = chart.get("control")
    if mode == TIME and control and len(control) == 3:
        lcl, _, ucl = control
        points = [pt[1] for pt in chart.get("points", []) if isinstance(pt[1], (int, float))]
        outside = [v for v in points if v < lcl or v > ucl]
        if outside:
            level, label = CLEAR, "관리 이탈 있음"
            headline = (headline + " · " if spec and not spec[0] else "") + f"관리한계를 벗어난 점 {len(outside)}개"
            evidence.append(f"관리한계 {num(lcl, 2)} ~ {num(ucl, 2)}{u}")
            nxt = "관리한계를 벗어난 시점의 공정 변경·설비 이력을 확인하세요."
    if "Cpk" in m:
        cpk = m["Cpk"]
        grade = "충분" if cpk >= 1.33 else "부족" if cpk < 1.0 else "경계"
        evidence.append(f"공정능력 Cpk {num(cpk, 2)} ({grade})")

    caution = hold or next((nt for nt in notes if not nt.startswith("공정능력 보류")), "")
    easy, why = plain_words(label, headline, evidence, dict(test, unit_name=unit), hold)
    return dict(level=level, label=label, headline=headline, evidence=evidence[:5], caution=caution, next=nxt,
                plain=easy, why=why, glossed=inf.gloss(headline), glossary=inf.GLOSSARY)


def plain_words(label, headline, evidence, test, hold):
    """(easy conclusion, easy reason) from the label already decided — never a new decision."""
    whole = test.get("summary") or {}
    unit = test.get("unit_label") or test.get("unit_name") or ""
    d = test.get("delta")
    corrected = bool(test.get("pairs")) or (test.get("p_adj") is not None and (test.get("family") or 1) != 1
                                            and str(test.get("family")) not in ("", "1"))
    if label in ("차이 있음", "실무적으로 동등", "판단 불가", "Δ 확인 필요", "Δ 미설정"):
        return inf.explain(label, delta=d, unit=unit, corrected=corrected)
    if label in ("전체 동등", "일부 차이", "부분 판정"):
        return inf.explain(label, delta=d, unit=unit, scope=whole.get("text", ""), corrected=corrected)
    if label == "판단 보류":
        design = test.get("design") or {}
        if design and not design.get("independent", True):
            return inf.explain("hold", scope="어떤 행이 서로 독립된 시료인지(시료 ID·Lot 단위)를 정하지 않아서입니다 · "
                                             "같은 시료를 여러 번 잰 값은 독립된 표본이 아닙니다")
        return inf.explain("hold", cause="few", scope=(hold or ""))
    return headline, ("왜냐하면 " + evidence[0] + "." if evidence else "")


def verdict_lines(r: dict) -> list[str]:
    v = verdict(r)
    lines = [f"[{v['label']}] {v['headline']}"] + ["· " + e for e in v["evidence"]]
    if v["caution"]:
        lines.append("주의 · " + v["caution"])
    if v["next"]:
        lines.append("다음 확인 · " + v["next"])
    return lines
