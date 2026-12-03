"""Automatic analysis of a typed Dataset: plain-language findings with charts.

Each analysis answers one everyday question and writes the answer as a short
Korean sentence.  Statistics (tests, p-values) are used only to decide how
firmly to word a sentence and are kept in the details, not the headline.
"""
from __future__ import annotations

import math
import statistics
from collections import Counter, OrderedDict, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime

from scipy import stats

from insight_data import (CATEGORY, DATE, IDENT, MEAN, NUMBER, RATE, SKIP, SUM, TEXT, as_day, date_span,
                          duplicate_rows)
from insight_guide import AT_MOST, HIGH_GOOD, LOW_GOOD, NONE, Guide

PRIORITY = ("매출", "생산", "불량", "수량", "금액", "만족", "수율", "출하", "판매", "재고", "비용", "가동", "점수")
ALPHA = 0.01  # many comparisons are made automatically, so a stricter bar than 0.05
TREND, COMPARE, OUTLIER, RELATION, CROSS, COUNT = "추이", "항목 비교", "이상값", "관계", "교차", "구성"
TARGET = "목표"


@dataclass
class Finding:
    key: str
    kind: str
    title: str
    headline: str
    details: list = field(default_factory=list)
    score: float = 0.0
    chart: dict | None = None
    table: tuple | None = None      # (header, rows)
    tone: str = "info"              # up / down / warn / info


@dataclass
class Result:
    dataset: object
    kpis: list
    findings: list
    top: list
    quality: list
    measures: list
    categories: list
    time: object
    guide: object = None


# ---------------------------------------------------------------- numbers
def fmt(v, unit="", digits=None):
    if v is None or (isinstance(v, float) and not math.isfinite(v)):
        return "-"
    a = abs(v)
    if digits is None:
        digits = 0 if a >= 100 else 1 if a >= 10 else 2
        if unit == "%" and a < 100:
            digits = 2 if a < 10 else 1
    text = f"{v:,.{digits}f}"
    if digits:
        text = text.rstrip("0").rstrip(".") if "." in text else text
    if not unit:
        return text
    return text + ("%" if unit == "%" else f" {unit}")


def pct(v):
    return f"{v:+.1f}%" if v is not None else "-"


def josa(word, pair="은는"):
    last = str(word).strip()[-1:] or " "
    if "가" <= last <= "힣":
        return word + (pair[0] if (ord(last) - 0xAC00) % 28 else pair[1])
    if last.isdigit():
        return word + (pair[0] if last in "013678" else pair[1])
    return word + f"{pair[0]}({pair[1]})"


def ro(text):
    """'로' or '으로' after a word or number as it is read aloud."""
    t = str(text).strip()
    last = t[-1:] or " "
    if "가" <= last <= "힣":
        final = (ord(last) - 0xAC00) % 28
        return t + ("로" if final in (0, 8) else "으로")
    if last.isdigit():
        return t + ("으로" if last in "036" else "로")
    return t + "로"


def label(col):
    """Column name without a trailing (unit)."""
    name = col.name
    for opener in ("(", "["):
        if name.endswith((")", "]")) and opener in name:
            name = name[: name.rfind(opener)].strip() or name
    return name


def aggregate(values, how):
    vals = [v for v in values if v is not None]
    if not vals:
        return None
    return sum(vals) if how == SUM else sum(vals) / len(vals)


def agg_word(col):
    return "합계" if col.agg == SUM else "평균"


# -------------------------------------------------------------- selection
POSITIVE = ("예", "yes", "y", "o", "ok", "합격", "pass", "양품", "정상", "있음", "true", "적합", "완료")
NEGATIVE = ("아니오", "아니요", "no", "n", "x", "ng", "불합격", "fail", "불량", "이상", "없음", "false", "부적합", "미완료")


class YesRate:
    """A two-value column (예/아니오, OK/NG …) analysed as the share of the positive answer."""

    def __init__(self, col, positive):
        self.source = col
        self.name = f"{col.name} ‘{positive}’ 비율"
        self.kind = RATE
        self.agg = MEAN
        self.unit = "%"
        self.note = f"‘{positive}’이면 100, 아니면 0으로 보고 평균"
        self.values = [None if v is None else (100.0 if str(v) == positive else 0.0) for v in col.values]
        self.distinct = 2
        self.missing = col.missing
        self.bad = 0


def yes_rates(ds):
    out = []
    for c in ds.of(CATEGORY):
        levels = {str(v) for v in c.values if v is not None}
        if len(levels) != 2:
            continue
        low = {v.casefold(): v for v in levels}
        pos = next((low[w] for w in POSITIVE if w in low), None)
        neg = next((low[w] for w in NEGATIVE if w in low), None)
        if pos and neg:
            out.append(YesRate(c, pos))
    return out


def pick_measures(ds, limit=4):
    cols = [c for c in ds.of(NUMBER, RATE) if c.distinct >= 2 and c.missing < ds.rows * 0.6]
    cols += yes_rates(ds)

    def weight(c):
        name = c.name.casefold()
        hint = next((i for i, w in enumerate(PRIORITY) if w in name), len(PRIORITY))
        position = ds.columns.index(getattr(c, "source", c))
        return (hint + (0.5 if isinstance(c, YesRate) else 0), c.missing, position)
    return sorted(cols, key=weight)[:limit]


def same_grouping(a, b):
    """True when two columns split the rows identically (e.g. 라인 A always 14인치)."""
    pairs = {(x, y) for x, y in zip(a.values, b.values) if x is not None and y is not None}
    return len(pairs) == len({x for x, _ in pairs}) == len({y for _, y in pairs})


class NumberGroups:
    """A number column with few distinct values (4h / 8h / 16h) used as a grouping."""

    def __init__(self, col):
        self.source = col
        self.name = col.name
        self.kind = CATEGORY
        self.unit = col.unit
        self.values = [None if v is None else (fmt(v) + (col.unit if col.unit and col.unit != "%" else "")) for v in col.values]
        self.distinct = col.distinct
        self.missing = col.missing


def pick_categories(ds, limit=3):
    rates = {r.source.name for r in yes_rates(ds)}
    cols = [c for c in ds.of(CATEGORY) if 2 <= c.distinct <= 30 and c.missing < ds.rows * 0.3 and c.name not in rates]
    cols = sorted(cols, key=lambda c: (abs(c.distinct - 5), ds.columns.index(c)))
    kept = []
    for c in cols:
        if not any(same_grouping(c, k) for k in kept):
            kept.append(c)
    for c in ds.of(NUMBER):
        nums = [v for v in c.values if v is not None]
        if 2 <= c.distinct <= 6 and len(nums) >= 20 and all(float(v).is_integer() for v in nums) \
                and c.note.startswith(("수량", "측정")) and len(kept) < limit + 1:
            kept.append(NumberGroups(c))
    return kept[:limit + 1]


def pick_time(ds):
    for c in ds.of(DATE):
        if len({as_day(v) for v in c.values if v is not None}) >= 3:
            return c
    return None


def grain(span_days):
    if span_days > 3 * 365:
        return "년"
    if span_days > 120:
        return "월"
    if span_days > 28:
        return "주"
    return "일"


def period_key(d, g):
    if g == "년":
        return date(d.year, 1, 1)
    if g == "월":
        return date(d.year, d.month, 1)
    if g == "주":
        y, w, _ = d.isocalendar()
        return date.fromisocalendar(y, w, 1)
    return d


def short_names(keys, g):
    """Axis labels: '6월' when every period is in one year, otherwise '25.12'."""
    if g == "월":
        years = {k.year for k in keys}
        return [f"{k.month}월" if len(years) == 1 else f"{k.year % 100}.{k.month:02d}" for k in keys]
    if g == "년":
        return [f"{k.year}" for k in keys]
    return [f"{k:%m/%d}" for k in keys]


def period_name(d, g):
    if g == "년":
        return f"{d.year}년"
    if g == "월":
        return f"{d.year}년 {d.month}월" if d.year != 2000 else f"{d.month}월"
    if g == "주":
        return f"{d:%m/%d} 주"
    return f"{d:%m/%d}"


# ---------------------------------------------------------------- analyses
def trend(ds, time, measure, category=None):
    g_rows = defaultdict(list)
    days = defaultdict(set)
    span = date_span(ds)
    g = grain((span[1] - span[0]).days if span else 0)
    if ds.reshaped:
        dates = sorted({as_day(v) for v in time.values if v})
        g = "월" if len(dates) > 1 and all(d.day == 1 for d in dates) else g
    for i in range(ds.rows):
        d, v = as_day(time.values[i]), measure.values[i]
        if d is None or v is None:
            continue
        k = period_key(d, g)
        g_rows[k].append(v)
        days[k].add(d)
    keys = sorted(g_rows)
    if len(keys) < 3:
        return None
    if measure.agg == MEAN and statistics.median(len(g_rows[k]) for k in keys) < 3:
        return None  # an average of one or two rows per period is noise, not a trend
    series = [aggregate(g_rows[k], measure.agg) for k in keys]
    partial = False
    if measure.agg == SUM and not ds.reshaped and g in ("월", "주"):
        typical = statistics.median(len(days[k]) for k in keys[:-1])
        if len(days[keys[-1]]) < typical * 0.6:
            partial = True
    use = keys[:-1] if partial else keys
    vals = series[:-1] if partial else series
    if len(vals) < 3:
        return None
    last, prev = vals[-1], vals[-2]
    change = (last - prev) / abs(prev) * 100 if prev else None
    slope = stats.linregress(range(len(vals)), vals)
    first_last = (vals[-1] - vals[0]) / abs(vals[0]) * 100 if vals[0] else None
    peak = max(range(len(vals)), key=lambda i: vals[i])
    low = min(range(len(vals)), key=lambda i: vals[i])
    sd = statistics.pstdev(vals)
    mean = statistics.fmean(vals)
    unusual = [i for i, v in enumerate(vals) if sd and abs(v - mean) / sd >= 2.2]
    name, unit = label(measure), measure.unit
    lp, pp = period_name(use[-1], g), period_name(use[-2], g)
    word = "증가" if (change or 0) > 0 else "감소"
    headline = (f"{lp} {josa(name)} {ro(fmt(last, unit))} {pp}보다 {abs(change):.1f}% {word}했습니다"
                if change is not None and abs(change) >= 0.5 else
                f"{lp} {josa(name)} {ro(fmt(last, unit))} {pp}와 비슷합니다")
    details = []
    trend_word = None
    caveat = None
    if change is not None and abs(change) >= 5 and not ds.reshaped:
        n_last, n_prev = len(g_rows[use[-1]]), len(g_rows[use[-2]])
        if measure.agg == SUM and n_prev:
            per_last, per_prev = last / n_last, prev / n_prev
            per_change = (per_last - per_prev) / abs(per_prev) * 100 if per_prev else 0
            if abs(n_last - n_prev) / n_prev >= 0.2 and abs(per_change) < abs(change) / 2:
                caveat = (f"기록 건수가 {n_prev}건 → {n_last}건으로 달라진 영향이 큽니다 "
                          f"(1건당 값은 {pct(per_change)})")
        elif measure.agg == MEAN and category is not None:
            both = defaultdict(lambda: defaultdict(list))
            for i in range(ds.rows):
                d, v, c = as_day(time.values[i]), measure.values[i], category.values[i]
                if d is not None and v is not None and c is not None:
                    k = period_key(d, g)
                    if k in (use[-1], use[-2]):
                        both[c][k].append(v)
            pairs = [(statistics.fmean(x[use[-2]]), statistics.fmean(x[use[-1]])) for x in both.values()
                     if x.get(use[-1]) and x.get(use[-2])]
            if pairs:
                a0 = statistics.fmean(p[0] for p in pairs)
                a1 = statistics.fmean(p[1] for p in pairs)
                same = (a1 - a0) / abs(a0) * 100 if a0 else 0
                if abs(same) < abs(change) / 2:
                    caveat = (f"{label(category)} 구성이 달라진 영향이 큽니다 "
                              f"(같은 {label(category)}끼리 비교하면 {pct(same)})")
    if caveat is None and measure.agg == MEAN and change is not None and abs(change) >= 5:
        a_, b_ = g_rows[use[-2]], g_rows[use[-1]]
        if len(a_) >= 3 and len(b_) >= 3:
            try:
                p_last = stats.mannwhitneyu(a_, b_).pvalue
            except ValueError:
                p_last = None
            if p_last is not None and p_last >= 0.05:
                caveat = "값이 크게 흩어져 있어 우연한 변동일 수 있습니다"
    if caveat:
        headline += f" — 단, {caveat}"
        details.append(f"주의: 직전 {g} 대비 변화는 {caveat}.")
    if slope.pvalue < 0.05 and len(vals) >= 4 and first_last is not None and abs(first_last) >= 3:
        trend_word = "꾸준히 늘어나는" if slope.slope > 0 else "꾸준히 줄어드는"
        details.append(f"전체 {len(vals)}개 {g} 동안 {trend_word} 흐름입니다 (처음 대비 {pct(first_last)}).")
        headline += f". 전체적으로 {'증가' if slope.slope > 0 else '감소'} 추세입니다"
    details.append(f"가장 높은 {g}: {period_name(use[peak], g)} {fmt(vals[peak], unit)} · "
                   f"가장 낮은 {g}: {period_name(use[low], g)} {fmt(vals[low], unit)}")
    for i in unusual:
        if i not in (peak, low) or len(unusual) == 1:
            details.append(f"{period_name(use[i], g)}은 다른 {g}과 크게 다른 값({fmt(vals[i], unit)})입니다.")
    if partial:
        details.append(f"마지막 {period_name(keys[-1], g)}은 데이터가 일부 기간만 있어 비교에서 뺐습니다.")
    details.append(f"{g}별 {agg_word(measure)} 기준")
    if category is not None and 2 <= category.distinct <= 15:
        each = defaultdict(lambda: defaultdict(list))
        for i in range(ds.rows):
            d, v, c = as_day(time.values[i]), measure.values[i], category.values[i]
            if d is not None and v is not None and c is not None:
                each[str(c)][period_key(d, g)].append(v)
        worst = None
        for c, per in each.items():
            line = [(k, aggregate(per[k], measure.agg)) for k in use if per.get(k)]
            if len(line) < 5:
                continue
            if not ds.reshaped and statistics.median(len(per[k]) for k, _ in line) < 3:
                continue  # one or two rows per period: swings are noise
            counts = {k: len(per[k]) for k, _ in line}
            # Compare each period with its neighbours so steady growth is not called a spike,
            # and only flag a jump that is large next to this series' usual wobble.
            devs = []
            for i, (k, v) in enumerate(line):
                around = [line[j][1] for j in (i - 1, i + 1) if 0 <= j < len(line)]
                base = sum(around) / len(around)
                devs.append((k, v, (v - base) / abs(base) * 100 if base else 0.0))
            for i, (k, v, dev) in enumerate(devs):
                if not ds.reshaped:
                    near = [devs[j][0] for j in (i - 1, i, i + 1) if 0 <= j < len(devs)]
                    if min(counts[x] for x in near) < 3:
                        continue  # the spike and its neighbours each need enough rows
                    if measure.agg == SUM:
                        side = [counts[x] for x in near if x != k]
                        if abs(counts[k] - sum(side) / len(side)) > 0.3 * (sum(side) / len(side)):
                            continue  # a sum that moved only because rows were added or missing
                usual = statistics.median(abs(d) for kk, _, d in devs if kk != k) or 1e-9
                if abs(dev) >= 30 and abs(dev) >= 3 * usual and (worst is None or abs(dev) > abs(worst[2])):
                    worst = (c, k, dev, v)
        if worst:
            c, k, dev, v = worst
            details.insert(0, f"{label(category)} ‘{c}’의 {period_name(k, g)} 값({fmt(v, unit)})이 앞뒤 {g}보다 "
                              f"{abs(dev):.0f}% {'높았' if dev > 0 else '낮았'}습니다.")
            headline += f". 특히 ‘{c}’의 {period_name(k, g)} 값이 앞뒤 {g}보다 {abs(dev):.0f}% {'높았' if dev > 0 else '낮았'}습니다"
            score_bonus = min(abs(dev) / 25, 2.5)
        else:
            score_bonus = 0
    else:
        score_bonus = 0
    lines = OrderedDict([(f"전체 {agg_word(measure)}", series)])
    if category is not None and 2 <= category.distinct <= 6:
        by = defaultdict(lambda: defaultdict(list))
        for i in range(ds.rows):
            d, v, c = as_day(time.values[i]), measure.values[i], category.values[i]
            if d is not None and v is not None and c is not None:
                by[c][period_key(d, g)].append(v)
        lines = OrderedDict((str(c), [aggregate(by[c].get(k, []), measure.agg) for k in keys])
                            for c in sorted(by, key=str))
        if measure.agg == MEAN:
            lines["전체 평균"] = series
    score = min(abs(change or 0) / 8, 3) + (1.5 if trend_word else 0) + 0.6 * len(unusual) + 0.5 + score_bonus
    if caveat:
        score *= 0.4
    if measure.agg == MEAN:
        groups = [g_rows[k] for k in use if len(g_rows[k]) >= 3]
        try:
            p_period = stats.kruskal(*groups).pvalue if len(groups) >= 3 else None
        except ValueError:
            p_period = None
        if p_period is not None and p_period >= ALPHA and not trend_word:
            details.insert(0, f"{g}별 평균의 차이는 우연 범위와 구분되지 않습니다 (값이 흩어져 있음).")
            score *= 0.3
    tone = "up" if (change or 0) > 0 else "down"
    table = ([g, f"{name} ({agg_word(measure)})" + (f" [{unit}]" if unit else ""), "직전 대비"],
             [[period_name(k, g), fmt(v, unit), pct((v - series[i - 1]) / abs(series[i - 1]) * 100)
               if i and series[i - 1] else ""] for i, (k, v) in enumerate(zip(keys, series))])
    return Finding(f"trend:{measure.name}", TREND, f"{name} {g}별 추이", headline, details, score,
                   dict(type="line", x=short_names(keys, g), series=lines, unit=unit,
                        ylabel=f"{name} ({agg_word(measure)})", partial=partial,
                        mark=[keys.index(use[i]) for i in unusual]),
                   table, tone)


def compare(ds, category, measure):
    groups = defaultdict(list)
    for c, v in zip(category.values, measure.values):
        if c is not None and v is not None:
            groups[str(c)].append(v)
    if len(groups) < 2:
        return None
    agg = {k: aggregate(v, measure.agg) for k, v in groups.items()}
    order = sorted(agg, key=lambda k: agg[k], reverse=True)
    natural = None
    if isinstance(category, NumberGroups):
        # 4h / 8h / 16h: keep the number order on the chart so the trend reads left to right
        first = {}
        for label_, raw in zip(category.values, category.source.values):
            if label_ is not None and raw is not None:
                first.setdefault(label_, raw)
        natural = sorted(agg, key=lambda k: first.get(k, 0))
    name, unit, cname = label(measure), measure.unit, label(category)
    top, bottom = order[0], order[-1]
    details, score, tone = [], 0.0, "info"
    if measure.agg == SUM:
        total = sum(agg.values())
        if not total:
            return None
        share = {k: agg[k] / total * 100 for k in order}
        cum, need = 0.0, 0
        for k in order:
            cum += share[k]
            need += 1
            if cum >= 80:
                break
        if len(order) == 2:
            headline = (f"{cname}별 {name} 비중은 ‘{top}’ {share[top]:.1f}%, ‘{bottom}’ {share[bottom]:.1f}%입니다")
        else:
            headline = (f"{cname}별 {name} 비중은 ‘{top}’ {ro(f'{share[top]:.1f}%')} 가장 크고, "
                        f"‘{bottom}’ {ro(f'{share[bottom]:.1f}%')} 가장 작습니다")
        if len(order) >= 5:
            details.append(f"상위 {need}개 {cname}{'이' if josa(cname)[-1] == '은' else '가'} 전체의 {cum:.0f}%를 차지합니다 (전체 {len(order)}개).")
            score += 1.0 if need <= len(order) * 0.4 else 0.3
        details.append(f"전체 {fmt(total, unit)} 중 ‘{top}’ {fmt(agg[top], unit)}")
        score += min((share[top] - 100 / len(order)) / 10, 2.5)
        chart = dict(type="pareto" if len(order) >= 5 else "bar", labels=order, values=[agg[k] for k in order],
                     unit=unit, ylabel=f"{name} 합계", share=[share[k] for k in order])
        table = ([cname, f"{name} 합계", "비중", "행 수"],
                 [[k, fmt(agg[k], unit), f"{share[k]:.1f}%", len(groups[k])] for k in order])
    else:
        overall = statistics.fmean(v for vals in groups.values() for v in vals)
        ratio = agg[top] / overall if overall else None
        test_groups = [v for v in groups.values() if len(v) >= 3]
        p = None
        if len(test_groups) >= 2:
            try:
                p = (stats.mannwhitneyu(*test_groups).pvalue if len(test_groups) == 2
                     else stats.kruskal(*test_groups).pvalue)
            except ValueError:
                p = None
        gap = agg[top] - agg[bottom]
        rel = gap / abs(overall) * 100 if overall else 0
        if len(order) == 2:
            headline = (f"{cname}별 {josa(name)} ‘{top}’ {fmt(agg[top], unit)}, "
                        f"‘{bottom}’ {fmt(agg[bottom], unit)}입니다")
        else:
            headline = (f"{josa(name, '이가')} 가장 높은 {josa(cname)} ‘{top}’({fmt(agg[top], unit)}), "
                        f"가장 낮은 {josa(cname)} ‘{bottom}’({fmt(agg[bottom], unit)})입니다")
        if p is not None and p < ALPHA:
            if ratio and ratio >= 1.3:
                details.append(f"‘{top}’ 값은 전체 평균({fmt(overall, unit)})의 {ratio:.1f}배이며, 우연으로 보기 어려운 차이입니다.")
            else:
                details.append(f"차이({fmt(gap, unit)})는 우연으로 보기 어려운 수준입니다.")
            score += 1.5 + min(rel / 15, 2.5)
            tone = "warn"
        elif p is not None:
            details.append(f"다만 {cname} 간 차이는 우연 범위와 구분되지 않습니다 (데이터가 흩어져 있음).")
            headline += " — 단, 값이 흩어져 있어 뚜렷한 차이로 보기는 어렵습니다"
            score += min(rel / 40, 0.6)
        else:
            details.append("그룹별 데이터가 적어 차이가 의미 있는지는 판단하지 않았습니다.")
            score += min(rel / 30, 1.0)
        if p is not None:
            details.append(f"검정: {'Mann-Whitney' if len(test_groups) == 2 else 'Kruskal-Wallis'} p = {p:.3g} (참고)")
        shown = natural or order
        chart = dict(type="bar", labels=shown, values=[agg[k] for k in shown], unit=unit,
                     ylabel=f"{name} 평균", mean=overall, highlight=[shown.index(top), shown.index(bottom)])
        table = ([cname, f"{name} 평균", "전체 대비", "행 수"],
                 [[k, fmt(agg[k], unit), pct((agg[k] - overall) / abs(overall) * 100) if overall else "", len(groups[k])]
                  for k in order])
    return Finding(f"compare:{category.name}:{measure.name}", COMPARE, f"{cname}별 {name}", headline, details,
                   score, chart, table, tone)


def outliers(ds, measure, context):
    vals = [(i, v) for i, v in enumerate(measure.values) if v is not None]
    if len(vals) < 12:
        return None
    xs = sorted(v for _, v in vals)
    q1, q3 = xs[len(xs) // 4], xs[(3 * len(xs)) // 4]
    iqr = q3 - q1
    if iqr <= 0:
        return None
    lo, hi = q1 - 3 * iqr, q3 + 3 * iqr
    far = [(i, v) for i, v in vals if v < lo or v > hi]
    if not far or len(far) > len(vals) * 0.05:
        return None
    med = statistics.median(xs)
    name, unit = label(measure), measure.unit
    far.sort(key=lambda t: abs(t[1] - med), reverse=True)
    rows = []
    for i, v in far[:10]:
        where = [str(c.values[i]) if not isinstance(c.values[i], date) else as_day(c.values[i]).isoformat()
                 for c in context if c.values[i] is not None]
        rows.append([" · ".join(where) or f"{i + 1}번째 행", fmt(v, unit), f"{v / med:.1f}배" if med else ""])
    first = rows[0]
    headline = (f"{name}에서 보통 범위를 크게 벗어난 값이 {len(far)}건 있습니다. "
                f"가장 벗어난 값은 {first[0]}의 {first[1]}(보통 값 {fmt(med, unit)}의 {first[2]})입니다")
    details = [f"보통 범위(가운데 50%): {fmt(q1, unit)} ~ {fmt(q3, unit)}",
               "입력 실수인지 실제 이상인지 원본을 확인하세요."]
    score = 1.2 + min(abs(far[0][1] - med) / (iqr * 6), 2)
    return Finding(f"outlier:{measure.name}", OUTLIER, f"{name} 이상값", headline, details, score,
                   dict(type="hist", values=[v for _, v in vals], unit=unit, ylabel=name, marks=[v for _, v in far],
                        lo=q1, hi=q3),
                   (["위치", name, "보통 값 대비"], rows), "warn")


def relation(ds, a, b):
    pairs = [(x, y) for x, y in zip(a.values, b.values) if x is not None and y is not None]
    if len(pairs) < 8 or len({p[0] for p in pairs}) < 4 or len({p[1] for p in pairs}) < 4:
        return None
    rho, p = stats.spearmanr(*zip(*pairs))
    if not math.isfinite(rho) or abs(rho) < 0.5 or p >= 0.01:
        return None
    na, nb = label(a), label(b)
    strength = "강한" if abs(rho) >= 0.7 else "뚜렷한"
    direction = "높을수록" if rho > 0 else "높을수록 오히려"
    headline = f"{josa(na, '이가')} {direction} {josa(nb, '이가')} {'커지는' if rho > 0 else '작아지는'} {strength} 관계가 있습니다"
    details = [f"순위 상관계수 {rho:+.2f} (±1에 가까울수록 강함) · 데이터 {len(pairs)}쌍",
               "관계가 있다고 원인이라는 뜻은 아닙니다."]
    stem = 0
    while stem < min(len(na), len(nb)) and na[stem] == nb[stem]:
        stem += 1
    obvious = stem >= 2  # 불량수량 vs 불량률: one is made from the other
    if obvious:
        details.insert(0, "두 항목은 이름이 비슷해 한쪽이 다른 쪽으로 계산된 값일 수 있습니다.")
    if len(pairs) > 2000:
        step = len(pairs) // 2000 + 1
        pairs = pairs[::step]
    return Finding(f"relation:{a.name}:{b.name}", RELATION, f"{na} – {nb} 관계", headline, details,
                   (1.0 + abs(rho) * 2) * (0.4 if obvious else 1), dict(type="scatter", x=[p[0] for p in pairs], y=[p[1] for p in pairs],
                                            xlabel=na + (f" ({a.unit})" if a.unit else ""),
                                            ylabel=nb + (f" ({b.unit})" if b.unit else "")),
                   None, "info")


def cross(ds, c1, c2, measure):
    if not (2 <= c1.distinct <= 12 and 2 <= c2.distinct <= 12):
        return None
    cells = defaultdict(list)
    for a, b, v in zip(c1.values, c2.values, measure.values):
        if a is not None and b is not None and v is not None:
            cells[(str(a), str(b))].append(v)
    rows = sorted({k[0] for k in cells}, key=str)
    cols = sorted({k[1] for k in cells}, key=str)
    if len(rows) < 2 or len(cols) < 2 or len(cells) < 4:
        return None
    if len(cells) <= max(len(rows), len(cols)):
        return None  # one grouping decides the other (제품군 → 구분): the table would be mostly empty
    matrix = [[aggregate(cells.get((r, c), []), measure.agg) for c in cols] for r in rows]
    if measure.agg == MEAN and statistics.median(len(v) for v in cells.values()) < 5:
        return None  # averages of a few rows per cell are not worth reading
    flat = [(v, r, c) for r, line in zip(rows, matrix) for c, v in zip(cols, line) if v is not None]
    best = max(flat)
    name, unit = label(measure), measure.unit
    headline = (f"{label(c1)}·{label(c2)} 조합 중 {josa(name + ' ' + agg_word(measure), '이가')} 가장 큰 곳은 "
                f"‘{best[1]} · {best[2]}’({fmt(best[0], unit)})입니다")
    return Finding(f"cross:{c1.name}:{c2.name}:{measure.name}", CROSS, f"{label(c1)} × {label(c2)} {name}",
                   headline, [f"칸마다 {name} {agg_word(measure)}"], 0.6,
                   dict(type="heatmap", rows=rows, cols=cols, matrix=matrix, unit=unit,
                        xlabel=label(c2), ylabel=label(c1)),
                   ([label(c1), *cols], [[r, *[fmt(v, unit) if v is not None else "" for v in line]] for r, line in zip(rows, matrix)]),
                   "info")


def counts(ds, category):
    c = Counter(str(v) for v in category.values if v is not None)
    if len(c) < 2 or ds.reshaped:
        return None  # a reshaped period table has one row per item and period by construction
    if max(c.values()) <= min(c.values()) * 1.1:
        return None  # every group has about the same number of rows: nothing to say
    total = sum(c.values())
    order = [k for k, _ in c.most_common()]
    top = order[0]
    name = label(category)
    headline = f"가장 많은 {josa(name)} ‘{top}’ {c[top]}건({c[top] / total * 100:.0f}%)입니다"
    return Finding(f"count:{category.name}", COUNT, f"{name} 구성", headline,
                   [f"전체 {total}건 · {len(order)}종"], 0.4 + max(0, (c[top] / total - 1 / len(order)) * 3),
                   dict(type="bar", labels=order[:15], values=[c[k] for k in order[:15]], unit="건", ylabel="건수"),
                   ([name, "건수", "비율"], [[k, c[k], f"{c[k] / total * 100:.1f}%"] for k in order]), "info")


# ------------------------------------------------------------------ driver
def quality(ds):
    items = []
    for c in ds.columns:
        if c.kind in (CATEGORY, NUMBER, RATE, DATE, IDENT) and c.missing:
            share = c.missing / ds.rows * 100
            if share >= 5:
                items.append(f"‘{c.name}’ 빈 칸 {c.missing}개 ({share:.0f}%)")
        if c.bad:
            odd = [r for r, v in zip(c.raw, c.values) if r and v is None][:3]
            items.append(f"‘{c.name}’ 형식이 다른 값 {c.bad}개"
                         + (f" ({', '.join('‘' + o + '’' for o in odd)})" if odd else "") + " → 빈 칸으로 처리")
    dup = duplicate_rows(ds)
    if dup:
        items.append(f"완전히 같은 행 {dup}개 (중복 입력 여부 확인)")
    ids = ds.of(IDENT)
    for c in ids:
        counts = Counter(v for v in c.values if v is not None)
        repeated = sum(v - 1 for v in counts.values() if v > 1)
        if repeated and c.distinct >= ds.rows * 0.8:
            same = [str(k) for k, v in counts.items() if v > 1][:3]
            items.append(f"‘{c.name}’ 값이 겹치는 행 {repeated}개 ({', '.join(same)}) — 중복 입력인지 확인하세요")
    if not items:
        items.append("빈 칸·형식 오류·중복 행이 눈에 띄지 않습니다.")
    return items


def target(ds, measure, rule, time, category):
    """Compare a measure with the user's target (불량률 1.5% 이하, 월 생산 90,000 이상)."""
    goal, op = float(rule["value"]), rule["op"]
    meets = (lambda v: v <= goal) if op == AT_MOST else (lambda v: v >= goal)
    name, unit = label(measure), measure.unit
    vals = [v for v in measure.values if v is not None]
    if not vals:
        return None
    goal_text = f"{fmt(goal, unit)} {op}"
    miss_word = "넘었습니다" if op == AT_MOST else "못 미쳤습니다"
    details, chart, table = [], None, None
    labels, values = [], []
    by = None
    per_period = measure.agg == SUM and time is not None
    if per_period:
        # A target for a sum is a target per period (월 생산 90,000 이상).
        span = date_span(ds)
        g = grain((span[1] - span[0]).days if span else 0)
        groups, days = defaultdict(list), defaultdict(set)
        for i in range(ds.rows):
            d, v = as_day(time.values[i]), measure.values[i]
            if d is not None and v is not None:
                groups[period_key(d, g)].append(v)
                days[period_key(d, g)].add(d)
        keys = sorted(groups)
        if len(keys) >= 2 and not ds.reshaped and g in ("월", "주"):
            if len(days[keys[-1]]) < statistics.median(len(days[k]) for k in keys[:-1]) * 0.6:
                details.append(f"마지막 {g}({period_name(keys[-1], g)})은 일부 기간이라 비교에서 뺐습니다.")
                keys = keys[:-1]
        labels = [period_name(k, g) for k in keys]
        values = [aggregate(groups[k], SUM) for k in keys]
        by = f"{g}별"
    elif category is not None:
        groups = defaultdict(list)
        for c, v in zip(category.values, measure.values):
            if c is not None and v is not None:
                groups[c].append(v)
        labels = sorted(groups, key=lambda k: aggregate(groups[k], measure.agg), reverse=op == AT_MOST)
        values = [aggregate(groups[k], measure.agg) for k in labels]
        by = f"{label(category)}별"
    overall = None if per_period else aggregate(vals, measure.agg)
    miss = [(k, v) for k, v in zip(labels, values) if not meets(v)]
    shown = ", ".join(f"‘{k}’ {fmt(v, unit)}" for k, v in miss[:3]) + (f" 외 {len(miss) - 3}곳" if len(miss) > 3 else "")
    if overall is not None and not meets(overall):
        headline = f"{name} {agg_word(measure)} {fmt(overall, unit)}로 목표({goal_text})를 {miss_word}"
        if miss:
            headline += f" — 목표 밖: {shown}"
        score, tone = 20.0, "warn"  # a missed target the user set always comes first
    elif miss:
        whole = f"전체 {fmt(overall, unit)}는 목표({goal_text}) 안이지만" if overall is not None else f"목표({goal_text}) 기준"
        headline = f"{name} {whole} {len(miss)}곳이 목표 밖입니다: {shown}"
        score, tone = 15.0, "warn"
    else:
        where = f" {by} 모두" if labels else ""
        headline = f"{josa(name)}{where} 목표({goal_text}) 안입니다" + (f" (전체 {fmt(overall, unit)})" if overall is not None else "")
        score, tone = 2.5, "up"
    if labels:
        details.append(f"{by} {len(labels)}곳 중 목표 안 {len(labels) - len(miss)}곳, 목표 밖 {len(miss)}곳")
        chart = dict(type="bar", labels=labels, values=values, unit=unit, ylabel=f"{name} {agg_word(measure)}",
                     target=goal, target_label=f"목표 {goal_text}",
                     colors=["red" if not meets(v) else "gray" for v in values])
        table = ([by[:-1], f"{name} {agg_word(measure)}", "목표 대비", "판정"],
                 [[k, fmt(v, unit), pct((v - goal) / abs(goal) * 100) if goal else "", "달성" if meets(v) else "미달"]
                  for k, v in zip(labels, values)])
    return Finding(f"target:{measure.name}", TARGET, f"{name} 목표 대비", headline, details, score, chart, table, tone)


def apply_direction(found, better):
    """The user said which way is good: mark trends as 개선/악화 and name the worst group."""
    for f in found:
        parts = f.key.split(":")
        way = better.get(parts[-1])
        if not way:
            continue
        if f.kind == TREND and f.tone in ("up", "down") and "비슷합니다" not in f.headline.split(" — ")[0]:
            good = (f.tone == "up") == (way == HIGH_GOOD)
            first, sep, rest = f.headline.partition(" — ")
            f.headline = first + (" (개선)" if good else " (악화)") + sep + rest
            if not good:
                f.tone = "warn"
                f.score += 0.8
        elif f.kind == COMPARE and f.chart and f.chart.get("labels"):
            vals = f.chart["values"]
            i = (min if way == HIGH_GOOD else max)(range(len(vals)), key=lambda k: vals[k])
            f.details.insert(0, f"{way} 지표라 ‘{f.chart['labels'][i]}’이(가) 가장 나쁩니다.")


def kpis(ds, measures, time):
    out = [("데이터", f"{ds.rows:,}행 · {sum(c.kind not in ('제외', '텍스트') for c in ds.columns)}개 항목")]
    span = date_span(ds)
    if span:
        out.append(("기간", f"{span[0]:%Y.%m.%d} ~ {span[1]:%Y.%m.%d}" if not ds.reshaped
                    else f"{span[0]:%Y.%m} ~ {span[1]:%Y.%m}"))
    for m in measures[:3]:
        value = aggregate(m.values, m.agg)
        out.append((f"{label(m)} {agg_word(m)}", fmt(value, m.unit)))
    return out


def _chosen(ds, names, kinds):
    out = []
    for n in names:
        c = next((c for c in ds.columns if c.name == n), None)
        if c is not None and c.kind in kinds:
            out.append(c)
    return out


def analyze(ds, guide=None):
    guide = guide or Guide()
    measures = _chosen(ds, guide.measures, (NUMBER, RATE))[:6] or pick_measures(ds)
    chosen_cats = []
    for c in _chosen(ds, guide.categories, (CATEGORY, IDENT, TEXT, NUMBER, RATE, DATE)):
        chosen_cats.append(NumberGroups(c) if c.kind in (NUMBER, RATE) else c)
    categories = chosen_cats or pick_categories(ds)
    if guide.time == NONE:
        time = None
    elif guide.time:
        time = next(iter(_chosen(ds, [guide.time], (DATE,))), None) or pick_time(ds)
    else:
        time = pick_time(ds)
    found = []
    main_cat = categories[0] if categories else None
    if time:
        for m in measures:
            f = trend(ds, time, m, main_cat)
            if f:
                found.append(f)
    def determined(c):
        """c is fully decided by another chosen grouping (라인 → 제품): its comparisons repeat."""
        for k in categories:
            if k is c or k.distinct <= c.distinct:
                continue
            pairs = {(x, y) for x, y in zip(k.values, c.values) if x is not None and y is not None}
            if len(pairs) == len({x for x, _ in pairs}):
                return True
        return False
    for cat in categories:
        repeat = determined(cat) or any(same_grouping(cat, k) for k in categories if k is not cat)
        for m in measures:
            if getattr(cat, "source", None) is m:
                continue
            f = compare(ds, cat, m)
            if f:
                if repeat:
                    f.score *= 0.4
                found.append(f)
    context = [c for c in (time, *categories[:2], *ds.of(IDENT)[:1]) if c is not None]
    for m in measures:
        f = outliers(ds, m, context)
        if f:
            found.append(f)
    nums = measures if guide.measures and len(measures) >= 2 else pick_measures(ds, limit=6)
    for i, a in enumerate(nums):
        for b in nums[i + 1:]:
            f = relation(ds, a, b)
            if f:
                found.append(f)
    if len(categories) >= 2 and measures:
        f = cross(ds, categories[0], categories[1], measures[0])
        if f:
            found.append(f)
    for cat in categories[:2]:
        f = counts(ds, cat)
        if f and (not measures or cat is categories[0]):
            found.append(f)
    for name, rule in guide.targets.items():
        m = next(iter(_chosen(ds, [name], (NUMBER, RATE))), None)
        if m is not None:
            f = target(ds, m, rule, time, main_cat)
            if f:
                found.append(f)
    apply_direction(found, guide.better)
    if guide.measures:
        focus = set(guide.measures)
        for f in found:
            if f.key.split(":")[-1] in focus:
                f.score *= 1.3
    found.sort(key=lambda f: f.score, reverse=True)
    top, per_kind = [], Counter()
    for f in found:
        if per_kind[f.kind] < (1 if f.kind == OUTLIER else 2):
            top.append(f)
            per_kind[f.kind] += 1
        if len(top) == 5:
            break
    return Result(ds, kpis(ds, measures, time), found, top, quality(ds), measures, categories, time, guide)


__all__ = ["Finding", "Result", "analyze", "fmt", "label", "TREND", "COMPARE", "OUTLIER", "RELATION", "CROSS", "COUNT",
           "TARGET"]
_unused = (datetime, IDENT, SKIP, LOW_GOOD)
