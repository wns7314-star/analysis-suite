"""단계 0 검사: 원본표에서 참조 계산으로 다시 구한 값이 손계산 기대값과 같은지, 시간 합계가 맞는지 확인.

실행: python runtat/stage0/check_stage0.py      (실패 항목이 있으면 종료 코드 1)
참조 계산은 단계 2 엔진이 아니다.  시간 명세(시간_명세.md)를 가장 단순하게 옮긴 것으로, 손계산 실수를 잡는 용도다.
"""
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from stage0_data import (COLUMNS, RAW, REF_TIME, STAGNATION_H, ROUTING, TARGETS, RUN_PLAN, LOT_FIELDS,
                         EXPECTED_LOTS, RUN_FIELDS, EXPECTED_RUNS, EXPECTED_SUMMARY)

C = {name: i for i, name in enumerate(COLUMNS)}
FINAL_STEP = ROUTING[-1][0]
NEXT_STEP = {a[0]: b for a, b in zip(ROUTING, ROUTING[1:])}


def hours(td):
    h = td.total_seconds() / 3600
    return int(h) if h == int(h) else round(h, 2)


def dedupe(rows):
    seen, kept, dup = set(), [], 0
    for r in rows:
        k = tuple(r)                     # 모든 열이 같은 행 = 재수입 중복
        if k in seen:
            dup += 1
            continue
        seen.add(k)
        kept.append(r)
    return kept, dup


def target_for(model, first_in):
    valid = [(start, h) for m, h, start in TARGETS if m == model and start.date() <= first_in.date()]
    return max(valid)[1] if valid else ""


def lot_calc(key, rows):
    model, run, lot = key
    procs = [r for r in rows if r[C["구분"]] == "공정"]
    holds = [r for r in rows if r[C["구분"]] == "HOLD"]
    problems = []
    for r in procs:
        a, b = r[C["투입/시작 시각"]], r[C["완료/종료 시각"]]
        if a is None:
            problems.append(f"{r[C['공정 순번']]} {r[C['공정 코드']]} 투입 시각 없음")
        elif b is not None and b < a:
            problems.append(f"{r[C['공정 순번']]} {r[C['공정 코드']]} 완료 < 투입")
    known = sorted((r for r in procs if r[C["투입/시작 시각"]] is not None), key=lambda r: r[C["투입/시작 시각"]])
    first_in = known[0][C["투입/시작 시각"]]
    complete = any(r[C["공정 순번"]] == FINAL_STEP and r[C["완료/종료 시각"]] is not None for r in procs)
    last = max(procs, key=lambda r: (r[C["투입/시작 시각"]] or r[C["완료/종료 시각"]]))
    if complete:
        end, position, stag = max(r[C["완료/종료 시각"]] for r in procs if r[C["완료/종료 시각"]]), "완성", ""
    else:
        end = REF_TIME
        if last[C["완료/종료 시각"]] is None:
            position = f"{last[C['공정 순번']]} {last[C['공정 코드']]} 처리 중"
            stag_h = hours(REF_TIME - last[C["투입/시작 시각"]])
        else:
            nxt = NEXT_STEP[last[C["공정 순번"]]]
            position = f"{nxt[0]} {nxt[1]} 대기"
            stag_h = hours(REF_TIME - last[C["완료/종료 시각"]])
        stag = stag_h if stag_h >= STAGNATION_H else ""
    target = target_for(model, first_in)
    out = {"모델": model, "Run": run, "Lot ID": lot, "상태": "완성" if complete else "진행 중", "현재 위치": position,
           "첫 투입": first_in, "끝 시각": end, "목표": target, "정체(h)": stag}
    if problems:
        out.update({k: "?" for k in ("TAT/경과", "처리", "재작업(처리 중)", "대기", "Hold", "미분리")})
        out.update({"판정": "확인 필요", "확인 필요 사유": ", ".join(problems)})
        return out, []
    # 회차: 같은 Lot·같은 공정 순번 안에서 투입 순서대로 1, 2, ...
    count, steps = defaultdict(int), []
    proc_h = rework_h = 0
    for r in known:
        count[r[C["공정 순번"]]] += 1
        a, b = r[C["투입/시작 시각"]], r[C["완료/종료 시각"]] or REF_TIME
        h = hours(b - a)
        proc_h += h
        if count[r[C["공정 순번"]]] >= 2:
            rework_h += h
        steps.append([model, run, lot, r[C["공정 순번"]], r[C["공정 코드"]], count[r[C["공정 순번"]]], a,
                      r[C["완료/종료 시각"]], h, "예" if count[r[C["공정 순번"]]] >= 2 else ""])
    # 앞 공정 끝 → 이번 투입 사이 빈 시간을 Hold / 대기 / 미분리로 나눔
    hold_h, unsplit_h, wait_h, hold_unknown = 0, 0, 0, False
    for prev, cur in zip(steps, steps[1:]):
        g0, g1 = prev[7], cur[6]
        gap = hours(g1 - g0)
        in_gap = [hd for hd in holds if g0 <= hd[C["투입/시작 시각"]] < g1]
        h_known = sum(hours(hd[C["완료/종료 시각"]] - hd[C["투입/시작 시각"]]) for hd in in_gap
                      if hd[C["완료/종료 시각"]] is not None)
        u = sum(hours(g1 - hd[C["투입/시작 시각"]]) for hd in in_gap if hd[C["완료/종료 시각"]] is None)
        hold_unknown |= u > 0
        hold_h, unsplit_h, wait_h = hold_h + h_known, unsplit_h + u, wait_h + gap - h_known - u
    if not complete and steps[-1][7] is not None:          # 마지막 공정 끝 → 기준 시각 = 다음 공정 대기
        wait_h += hours(REF_TIME - steps[-1][7])
    tat = hours(end - first_in)
    assert tat == proc_h + wait_h + hold_h + unsplit_h, (key, tat, proc_h, wait_h, hold_h, unsplit_h)
    over = target != "" and tat > target
    verdict = "목표 미설정" if target == "" else ("초과" if over else "정상") + ("" if complete else "(진행 중)")
    verdict = verdict.replace("정상(진행 중)", "정상")
    out.update({"TAT/경과": tat, "처리": proc_h, "재작업(처리 중)": rework_h, "대기": wait_h,
                "Hold": "?" if hold_unknown else hold_h, "미분리": unsplit_h, "판정": verdict,
                "확인 필요 사유": "30 HOLD 해제 시각 없음 (Hold/대기 %sh 미분리)" % unsplit_h if hold_unknown else ""})
    return out, steps


def compute():
    rows, dup = dedupe(RAW)
    lots = defaultdict(list)
    for r in rows:
        lots[(r[C["모델"]], r[C["Run"]], r[C["Lot ID"]])].append(r)
    lot_out, step_out = {}, []
    for key, rs in lots.items():
        lot_out[key], st = lot_calc(key, rs)
        step_out += st
    plan = dict(RUN_PLAN)
    runs = {}
    for run in plan:
        mine = [v for k, v in lot_out.items() if k[1] == run]
        done = sum(v["상태"] == "완성" for v in mine)
        prog = len(mine) - done
        if plan[run] is None:
            state = "확인 필요"
        elif prog or len(mine) < plan[run]:
            state = "미완성"
        else:
            state = "완성"
        runs[run] = [run, plan[run] if plan[run] is not None else "", len(mine), done, prog, state]
    valid_done = [v for v in lot_out.values() if v["상태"] == "완성" and v["TAT/경과"] != "?"]
    judged = [v for v in valid_done if v["목표"] != ""]
    summary = {
        "입력 행": len(RAW), "중복 제외 행": dup, "Lot (모델·Run·Lot ID 기준)": len(lot_out),
        "Lot ID 종류 (참고: Lot ID만 쓰면 잘못 합쳐짐)": len({k[2] for k in lot_out}),
        "완성 Lot": sum(v["상태"] == "완성" for v in lot_out.values()),
        "진행 중 Lot": sum(v["상태"] == "진행 중" for v in lot_out.values()),
        "완료 TAT 집계 Lot": len(valid_done), "완료 목표 판정 Lot": len(judged),
        "완료 목표 초과": sum(v["판정"] == "초과" for v in judged),
        "진행 중 목표 초과": sum(v["판정"] == "초과(진행 중)" for v in lot_out.values()),
        "정체 (≥8h)": sum(v["정체(h)"] != "" for v in lot_out.values()),
        "데이터 확인 필요 Lot": sum(v["판정"] == "확인 필요" for v in lot_out.values()),
        "Hold 미확인 Lot": sum(v["Hold"] == "?" and v["TAT/경과"] != "?" for v in lot_out.values()),
        "재작업 발생 Lot": sum(isinstance(v["재작업(처리 중)"], (int, float)) and v["재작업(처리 중)"] > 0
                          for v in lot_out.values()),
    }
    return lot_out, step_out, runs, summary


def main():
    lot_out, step_out, runs, summary = compute()
    fails = []
    skip = {"사례"}
    for exp in EXPECTED_LOTS:
        e = dict(zip(LOT_FIELDS, exp))
        got = lot_out.get((e["모델"], e["Run"], e["Lot ID"]))
        if got is None:
            fails.append(f"{e['Lot ID']}: 참조 계산에 Lot 없음")
            continue
        for f in LOT_FIELDS:
            if f not in skip and got[f] != e[f]:
                fails.append(f"{e['모델']}/{e['Lot ID']} {f}: 기대 {e[f]!r} · 참조 {got[f]!r}")
    if len(EXPECTED_LOTS) != len(lot_out):
        fails.append(f"Lot 수: 기대 {len(EXPECTED_LOTS)} · 참조 {len(lot_out)}")
    for exp in EXPECTED_RUNS:
        got = runs[exp[0]]
        if got != exp[:6]:
            fails.append(f"Run {exp[0]}: 기대 {exp[:6]} · 참조 {got}")
    for name, val in EXPECTED_SUMMARY:
        if name in summary and summary[name] != val:
            fails.append(f"요약 {name}: 기대 {val} · 참조 {summary[name]}")
    # 회차 합계 = Lot 처리 시간 (계산 가능한 Lot)
    for key, v in lot_out.items():
        if v["처리"] != "?":
            s = sum(st[8] for st in step_out if tuple(st[:3]) == key)
            if s != v["처리"]:
                fails.append(f"{key} 회차 처리 합 {s} ≠ Lot 처리 {v['처리']}")
    if fails:
        print("단계 0 검사 실패:\n  " + "\n  ".join(fails))
        return 1
    print(f"단계 0 검사 통과 · Lot {len(lot_out)} · 회차 {len(step_out)} · Run {len(runs)} · 요약 {len(EXPECTED_SUMMARY)}항목")
    return 0


if __name__ == "__main__":
    sys.exit(main())
