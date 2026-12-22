"""Run·TAT 트래커 단계 2: LOT별 TAT · 경과일, 목표 대비 판정, 예상 완성일.  단계 1이 읽은 결과(Result)만 쓴다.

    rows = calculate(result)      급한 순서로 정렬된 LOT별 Row
    summary(rows)                 판정별 건수

모든 계산은 날짜 단위(일).  투입일은 0일.  규칙 설명은 단계2_사용법.md
"""
import math
import sys
from collections import Counter
from dataclasses import dataclass
from datetime import date, time, timedelta
from pathlib import Path
from statistics import median

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "stage1"))
import mes_reader as M

DONE, GOING, BEFORE = "완성", "진행 중", "투입 전"
WITHIN, OVER, WILL_OVER, NO_FORECAST, NO_TARGET, CHECK = "기준 이내", "초과", "초과 예상", "예상 불가", "목표 없음", "확인 필요"
GROUPS = ["진행 중 초과", "초과 예상", "완성 초과", "확인 필요", "예상 불가", "목표 없음", "진행 중 기준 이내", "투입 전", "완성 기준 이내"]
SAME_PURPOSE, SAME_MODEL = "같은 모델·목적", "같은 모델"


@dataclass
class Row:
    lot: M.Lot                          # 충돌이면 첫 행
    state: str                          # 충돌한 행끼리 다르면 "?"
    members: list                       # 이 LOT의 원본 행 전부.  2개 이상 = 같은 LOT 충돌 (판정하지 않고 1건으로 셈)
    verdict: str = ""
    group: str = ""                     # 정렬 묶음 (GROUPS 순서)
    rank: int = 0
    days: int | None = None             # 완성: TAT, 진행 중: 기준일까지 경과.  확인 필요 · 투입 전은 None
    due: date | None = None             # 목표일 = 투입일 + 목표
    position: str | None = None         # 진행 중 LOT이 마지막으로 끝낸 공정 (진행일이 가장 늦은 공정)
    position_day: date | None = None
    idle: int | None = None             # 마지막 진행일부터 기준일까지
    forecast: date | None = None        # 예상 완성일
    left: int | None = None             # 예상 잔여일 = 예상 완성일 - 기준일
    forecast_days: int | None = None    # 예상 TAT
    gap: float | None = None            # 목표와의 차이: +면 넘음.  초과는 지금 값, 진행 중이고 아직 안 넘었으면 예상 TAT로
    basis: str | None = None
    samples: int = 0


def latest(lot, index):
    """진행일이 가장 늦은 공정 열.  시각 없는 칸이 섞이면 날짜만 비교하고, 같으면 뒤 공정 (단계 1과 같은 규칙)."""
    whole = all(v.time() != time() for v in lot.dates.values())
    return max(lot.dates, key=lambda c: (lot.dates[c] if whole else lot.dates[c].date(), index[c]))


class History:
    """완성 LOT에서 '이 공정을 끝낸 뒤 완성까지 며칠'을 모은다.

    재작업 후보는 날짜가 덮여 구간이 섞이므로 뺀다.  오류 · 같은 LOT 충돌(unusable)도 뺀다."""

    def __init__(self, result, index):
        self.index, self.groups = index, {}
        finals = [p.col for p in result.processes if M.is_no(p, M.DONE_NO)]
        for lot in result.lots:
            if not lot.done or lot.unusable or lot.rework or lot.repeated:
                continue
            end = max((c for c in finals if c in lot.dates), key=index.get)
            path = sorted((c for c in lot.dates if index[c] <= index[end]), key=index.get)
            left = {c: (lot.done.date() - lot.dates[c].date()).days for c in path}
            steps = {c: (left[c], left[after]) for c, after in zip(path, path[1:])}
            for k in self.keys(lot):
                self.groups.setdefault(k, []).append(steps)

    @staticmethod
    def keys(lot):
        """찾는 순서: 같은 모델코드 + 상세목적 → 같은 모델코드."""
        model = M.key(lot.model)
        return ([(SAME_PURPOSE, model, M.key(lot.purpose))] if lot.purpose else []) + [(SAME_MODEL, model)]

    def forecast(self, lot, at, today):
        """(예상 완성일, 근거, LOT 수).  근거가 될 완성 LOT이 없으면 (None, None, 0)."""
        for k in self.keys(lot):
            found = [steps[at] for steps in self.groups.get(k, []) if at in steps]
            if found:
                usual = lot.dates[at].date() + timedelta(math.ceil(median(a for a, _ in found)))
                # 다음 공정이 아직 안 끝났으므로, 오늘 끝나더라도 그 뒤에 걸릴 날은 남아 있다 (멈춘 LOT의 예상일이 과거로 나오지 않게)
                earliest = today + timedelta(math.ceil(median(b for _, b in found)))
                return max(usual, earliest), k[0], len(found)
        return None, None, 0


def agreed(members, get):
    """원본 행들의 값이 모두 같으면 그 값, 다르면 "?" (충돌한 값 중 하나를 골라 보이지 않게)."""
    first, *rest = map(get, members)
    return "?" if any(v != first for v in rest) else first


def calculate(result):
    index = {p.col: i for i, p in enumerate(result.processes)}
    number = {p.col: p.no for p in result.processes}
    today, history = result.ref.date(), History(result, index)
    rows = []
    for members in result.groups():
        lot = members[0]
        row = Row(lot, agreed(members, lambda x: DONE if x.done else GOING if x.dates else BEFORE), members)
        rows.append(row)
        if lot.unusable:
            row.verdict = row.group = CHECK
            continue
        if row.state == BEFORE:
            row.verdict = row.group = BEFORE
            continue
        start, target = lot.start.date(), lot.target
        row.days = ((lot.done.date() if lot.done else today) - start).days
        row.due = None if target is None else start + timedelta(math.floor(target))
        if row.state == GOING:
            at = latest(lot, index)
            row.position, row.position_day = number[at], lot.dates[at].date()
            row.idle = (today - row.position_day).days
            row.forecast, row.basis, row.samples = history.forecast(lot, at, today)
            if row.forecast:
                row.left, row.forecast_days = (row.forecast - today).days, (row.forecast - start).days
        if target is None:
            row.verdict = row.group = NO_TARGET
        elif row.days > target:
            row.verdict, row.gap, row.group = OVER, row.days - target, f"{row.state} {OVER}"
        elif row.state == DONE:
            row.verdict, row.gap, row.group = WITHIN, row.days - target, f"{DONE} {WITHIN}"
        elif row.forecast is None:
            row.verdict = row.group = NO_FORECAST
        else:
            row.gap = row.forecast_days - target
            row.verdict = WILL_OVER if row.gap > 0 else WITHIN
            row.group = WILL_OVER if row.gap > 0 else f"{GOING} {WITHIN}"
    rows.sort(key=order)
    for i, row in enumerate(rows, 1):
        row.rank = i
    return rows


def order(row):
    """묶음 → 목표를 많이 넘은 순 → 오래 멈춘 순 → 원본 행."""
    return (GROUPS.index(row.group), -row.gap if row.gap is not None else math.inf,
            -row.idle if row.idle is not None else math.inf, row.lot.row)


def summary(rows):
    n = Counter(r.group for r in rows)
    return {"LOT": len(rows), **{g: n[g] for g in GROUPS}}


COLUMNS = {  # 표 제목 → 값.  화면 · 기대값표가 같은 이름을 쓴다
    "순위": lambda r: r.rank, "정렬 묶음": lambda r: r.group, "행": lambda r: r.lot.row if len(r.members) == 1 else ", ".join(str(x.row) for x in r.members), "조회대상 LOT": lambda r: r.lot.lot,
    "모델코드": lambda r: r.lot.model, "상세목적": lambda r: agreed(r.members, lambda x: x.purpose), "상태": lambda r: r.state, "판정": lambda r: r.verdict,
    "목표 차이(일)": lambda r: r.gap, "TAT·경과(일)": lambda r: "?" if r.verdict == CHECK else r.days, "목표(일)": lambda r: agreed(r.members, lambda x: x.target),
    "투입일": lambda r: agreed(r.members, lambda x: x.start and x.start.date()), "목표일": lambda r: r.due, "완성일": lambda r: agreed(r.members, lambda x: x.done and x.done.date()),
    "마지막 공정": lambda r: r.position, "마지막 진행일": lambda r: r.position_day, "멈춘 날(일)": lambda r: r.idle,
    "예상 완성일": lambda r: r.forecast, "예상 잔여(일)": lambda r: r.left, "예상 TAT(일)": lambda r: r.forecast_days,
    "예상 근거": lambda r: r.basis, "근거 LOT 수": lambda r: r.samples or None, "사람 확인": lambda r: "예" if r.lot.needs_check else None,
}
