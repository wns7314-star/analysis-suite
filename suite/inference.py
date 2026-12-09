"""How a difference is judged — one set of rules for the comparison tool and the measurement analysis tool.

Estimation first: every comparison gives the size of the difference with its 95% confidence interval, in the
measured unit.  The p value is shown beside it, never alone.  The verdict is three-way against a practical
threshold Δ (equivalence by two one-sided tests, i.e. the 90% interval):

    실무적으로 동등      90% CI entirely inside (−Δ, +Δ)
    차이 있음            90% CI entirely outside [−Δ, +Δ]   (and the 95% CI excludes 0)
    판단 불가            anything else: the interval reaches both sides of a Δ bound (too few or too spread values)

Without Δ there is no equivalence verdict at all: only the estimate and ‘Δ를 정하면 판정’.

Method choice (written into the result with its reason, so it can be changed):
    two independent groups  · roughly normal, no strong outliers, n ≥ 3 each → Welch t, mean difference CI
                            · otherwise → Mann–Whitney U, median difference with a bootstrap CI
    paired                  · differences roughly normal → paired t, mean difference CI
                            · otherwise → Wilcoxon signed-rank, median of differences with a bootstrap CI
    three groups or more    · roughly normal → Welch ANOVA; pairs by Games–Howell (Tukey HSD when the spread
                              is alike) · otherwise Kruskal–Wallis; pairs by Mann–Whitney with Holm
    rates                   · Newcombe (Wilson) CI of the rate difference, Fisher exact p
Shapiro–Wilk and Brown–Forsythe are guides only: their p values are shown with the switch they caused.
Bootstrap: percentile interval, B = 4000 resamples, fixed seed — written into the result.
"""
from __future__ import annotations

import math

import numpy as np
from scipy import stats

VERSION = "inference 1.0"
ALPHA = 0.05
BOOT = 4000
SEED = 20261209

EQUIVALENT, DIFFERENT, INCONCLUSIVE, NO_DELTA, NOT_TESTED, DELTA_PENDING = (
    "실무적으로 동등", "차이 있음", "판단 불가", "Δ 미설정", "판단 보류", "Δ 확인 필요")
# States a result passes through, in this order (a result stops at the first that does not hold):
#   설계 미확정 → (설계 확정) → 보류 (추정 불가: 값·산포 부족, 구간이 유효하지 않음) → 보정 → Δ 미설정 / Δ 확인 필요 → 판정
FINAL = (EQUIVALENT, DIFFERENT, INCONCLUSIVE)


def valid_ci(ci):
    """An interval that can carry a verdict: two finite numbers with lo < hi (a point 'interval' cannot)."""
    try:
        lo, hi = float(ci[0]), float(ci[1])
    except (TypeError, ValueError, IndexError):
        return False
    return math.isfinite(lo) and math.isfinite(hi) and hi - lo > 1e-12 * max(1.0, abs(lo), abs(hi))


def check_delta(delta):
    """Δ must be a finite positive number (in the unit the values are compared in)."""
    if delta is None:
        return None
    try:
        d = float(delta)
    except (TypeError, ValueError):
        raise ValueError("실무 임계값 Δ는 숫자로 입력하세요.") from None
    if not math.isfinite(d) or d <= 0:
        raise ValueError("실무 임계값 Δ는 0보다 큰 유한한 숫자로 입력하세요.")
    return d


def finalize(r, *, delta=None, confirmed=True, p_adj=None, family=1, alpha=ALPHA, correction="Holm"):
    """The one place a verdict is made, after the estimate and the family correction:
    an invalid interval (NaN, infinite, a single point) → 판단 보류 with the observed value only;
    no Δ → Δ 미설정; a suggested Δ not yet confirmed → Δ 확인 필요; else the TOST verdict, and in a family of
    several comparisons a ‘차이 있음’ also needs the corrected p below α."""
    delta = check_delta(delta)
    r["reason"] = r.setdefault("reason_base", r.get("reason") or "")      # judged again after a correction
    r["delta"], r["delta_confirmed"] = delta, bool(confirmed and delta is not None)
    r["p_adj"], r["family"] = p_adj, family
    r["correction_name"] = correction if family > 1 else ""
    if not (valid_ci(r.get("ci95")) and valid_ci(r.get("ci90"))):
        if r.get("ci95") is not None or r.get("ci90") is not None:
            r["reason"] = (r.get("reason") or "") + " · 산포가 없어 신뢰구간을 낼 수 없음 (관찰값만)"
        r["ci95"] = r["ci90"] = None
        r["verdict"], r["state"] = NOT_TESTED, "보류"
        return r
    if delta is None:
        r["verdict"], r["state"] = NO_DELTA, "Δ 미설정"
        return r
    if not confirmed:
        r["verdict"], r["state"] = DELTA_PENDING, "Δ 확인 필요"
        return r
    v = equivalence(r["ci90"], delta, r["ci95"])
    if v == DIFFERENT and family > 1 and (p_adj is None or p_adj >= alpha):
        v = INCONCLUSIVE
        r["reason"] = (r.get("reason") or "") + f" · {correction} 보정 후 p {fmt(p_adj)} ≥ {alpha}: 여러 비교 중 하나로는 판단 불가"
    r["verdict"], r["state"] = v, "판정"
    return r


def _finite(values):
    return [float(v) for v in values if v is not None and math.isfinite(float(v))]


def describe(values):
    v = np.asarray(_finite(values), dtype=float)
    if not len(v):
        return dict(n=0, mean=None, sd=None, median=None, min=None, max=None)
    return dict(n=int(len(v)), mean=float(v.mean()), sd=float(v.std(ddof=1)) if len(v) > 1 else None,
                median=float(np.median(v)), min=float(v.min()), max=float(v.max()))


def normal_enough(values):
    """(ok, reason): a guide, not a gate.  n < 3 → not judged; strong outliers or Shapiro p < 0.05 → no."""
    v = np.asarray(_finite(values), dtype=float)
    if len(v) < 3:
        return False, f"값 {len(v)}개 · 정규성 판단 불가"
    if len(set(v)) == 1:
        return False, "모든 값이 같음"
    q1, q3 = np.percentile(v, [25, 75])
    iqr = q3 - q1
    far = int(np.sum((v < q1 - 3 * iqr) | (v > q3 + 3 * iqr))) if iqr > 0 else 0
    p = float(stats.shapiro(v).pvalue) if len(v) <= 5000 else None
    if far:
        return False, f"극단값 {far}개 (IQR 3배 밖)"
    if p is not None and p < 0.05:
        return False, f"Shapiro–Wilk p = {p:.3g} (참고)"
    return True, (f"Shapiro–Wilk p = {p:.3g} (참고)" if p is not None else "표본 큼")


def _boot(fn, samples, level, seed=SEED, b=BOOT):
    rng = np.random.default_rng(seed)
    arrays = [np.asarray(s, dtype=float) for s in samples]
    out = np.empty(b)
    for i in range(b):
        out[i] = fn(*[a[rng.integers(0, len(a), len(a))] for a in arrays])
    lo, hi = np.percentile(out, [(1 - level) / 2 * 100, (1 + level) / 2 * 100])
    return [float(lo), float(hi)]


def _welch(a, b, level):
    a, b = np.asarray(a, float), np.asarray(b, float)
    va, vb = a.var(ddof=1) / len(a), b.var(ddof=1) / len(b)
    d = b.mean() - a.mean()
    se = math.sqrt(va + vb)
    if se == 0:
        return d, [d, d], None
    df = (va + vb) ** 2 / (va ** 2 / (len(a) - 1) + vb ** 2 / (len(b) - 1))
    k = stats.t.ppf((1 + level) / 2, df)
    p = float(2 * stats.t.sf(abs(d / se), df))
    return float(d), [float(d - k * se), float(d + k * se)], p


def _paired_t(d, level):
    d = np.asarray(d, float)
    m, se = d.mean(), d.std(ddof=1) / math.sqrt(len(d))
    if se == 0:
        return float(m), [float(m), float(m)], None
    k = stats.t.ppf((1 + level) / 2, len(d) - 1)
    p = float(2 * stats.t.sf(abs(m / se), len(d) - 1))
    return float(m), [float(m - k * se), float(m + k * se)], p


def hedges_g(a, b):
    a, b = np.asarray(a, float), np.asarray(b, float)
    if len(a) < 2 or len(b) < 2:
        return None
    s = math.sqrt(((len(a) - 1) * a.var(ddof=1) + (len(b) - 1) * b.var(ddof=1)) / (len(a) + len(b) - 2))
    if s == 0:
        return None
    j = 1 - 3 / (4 * (len(a) + len(b)) - 9)
    return float((b.mean() - a.mean()) / s * j)


RULE_TEXT = ("판정 규칙: 차이의 90% 신뢰구간이 ±Δ 안이면 실무적으로 동등 · 90% 신뢰구간이 ±Δ 밖이고 95% 신뢰구간이 0을 포함하지 않으며 "
             "(여러 비교면) 보정 p < 0.05이면 차이 있음 · 그 밖은 판단 불가 · 신뢰구간이 없거나 한 점이면 판단 보류 · "
             "Δ가 제안값이면 확인 전에는 판정하지 않음 · 유의하지 않다는 것은 같다는 뜻이 아님.")


def equivalence(ci90, delta, ci95=None):
    """Three-way verdict from the 90% interval and Δ (TOST).  No Δ → no verdict."""
    if delta is None or not (delta > 0):
        return NO_DELTA
    lo, hi = ci90
    if -delta < lo and hi < delta:
        return EQUIVALENT
    if (lo > delta or hi < -delta) and (ci95 is None or not (ci95[0] <= 0 <= ci95[1])):
        return DIFFERENT
    return INCONCLUSIVE


def compare_two(a, b, *, paired=False, delta=None, unit="", min_n=3, method="auto", seed=SEED, delta_confirmed=True):
    """Group a (reference, e.g. 정상) against b: difference = b − a.

    Returns dict(design, method, reason, estimate (what), effect, ci95, ci90, p, g, verdict, delta, unit,
    diagnostics, bootstrap)."""
    a, b = _finite(a), _finite(b)
    out = dict(design=dict(n_a=len(a), n_b=len(b), paired=bool(paired)), unit=unit, delta=delta,
               a=describe(a), b=describe(b), method=None, reason="", estimate="", effect=None, ci95=None,
               ci90=None, p=None, g=None, verdict=NOT_TESTED, state="보류", diagnostics={}, bootstrap=None,
               p_adj=None, family=1, delta_confirmed=False, test_kind="")
    if paired:
        if len(a) != len(b):
            raise ValueError("짝지은 비교는 두 쪽 값의 수가 같아야 합니다.")
        d = [y - x for x, y in zip(a, b)]
        out["design"]["n_pairs"] = len(d)
        if len(d) < min_n:
            out["reason"] = f"쌍 {len(d)}개 · {min_n}쌍 이상 필요해 추정·검정하지 않음"
            out["effect"] = float(np.mean(d)) if d else None
            return out
        ok, why = normal_enough(d)
        out["diagnostics"] = dict(differences=why)
        if method == "auto":
            method = "paired t" if ok or len(d) < 3 else "wilcoxon"
        if method == "paired t":
            out["method"], out["estimate"] = "대응 t", "평균 차이(쌍별)"
            out["reason"] = f"쌍별 차이가 정규 근사 가능 ({why})"
            out["effect"], out["ci95"], out["p"] = _paired_t(d, .95)
            out["ci90"] = _paired_t(d, .90)[1]
        else:
            out["method"], out["estimate"] = "윌콕슨 부호순위", "쌍별 차이의 중앙값"
            out["test_kind"] = "순위"
            out["reason"] = f"쌍별 차이가 정규 근사 어려움 ({why})"
            out["effect"] = float(np.median(d))
            out["ci95"] = _boot(np.median, [d], .95, seed)
            out["ci90"] = _boot(np.median, [d], .90, seed)
            out["p"] = float(stats.wilcoxon(d).pvalue) if any(d) else None
            out["bootstrap"] = dict(B=BOOT, seed=seed, interval="percentile", statistic="쌍별 차이의 중앙값")
    else:
        if len(a) < min_n or len(b) < min_n:
            out["reason"] = f"값이 부족함 (n={len(a)}·{len(b)}, 각 쪽 {min_n}개 이상 필요) · 관찰된 차이만"
            if a and b:
                out["effect"] = float(np.mean(b) - np.mean(a))
                out["estimate"] = "평균 차이(관찰값)"
            return out
        oka, wa = normal_enough(a)
        okb, wb = normal_enough(b)
        out["diagnostics"] = dict(a=wa, b=wb)
        if len(set(a)) == 1 and len(set(b)) == 1:
            out["reason"] = "양쪽 값이 모두 일정해 산포를 추정할 수 없음 · 관찰된 차이만"
            out["effect"] = b[0] - a[0]
            out["estimate"] = "평균 차이(관찰값)"
            return out
        few = min(len(a), len(b)) < 3
        if method == "auto":
            method = "welch" if (oka and okb) or few else "mann-whitney"
        if method == "welch":
            out["method"], out["estimate"] = "웰치 t", "평균 차이"
            out["reason"] = ("값이 적어 정규성을 판단할 수 없음 · 웰치 t (신뢰구간이 넓음)" if few else
                             f"두 쪽 모두 정규 근사 가능 · 등분산을 가정하지 않음 ({wa} / {wb})")
            out["effect"], out["ci95"], out["p"] = _welch(a, b, .95)
            out["ci90"] = _welch(a, b, .90)[1]
            out["g"] = hedges_g(a, b)
        else:
            out["method"], out["estimate"] = "만-휘트니 U", "중앙값 차이"
            out["test_kind"] = "순위"
            out["reason"] = "정규 근사 어려움·이상치·소표본 (" + " / ".join(w for w in (wa, wb)) + ")"
            med = lambda x, y: float(np.median(y) - np.median(x))
            out["effect"] = med(a, b)
            out["ci95"] = _boot(med, [a, b], .95, seed)
            out["ci90"] = _boot(med, [a, b], .90, seed)
            out["p"] = float(stats.mannwhitneyu(a, b, alternative="two-sided").pvalue)
            out["bootstrap"] = dict(B=BOOT, seed=seed, interval="percentile", statistic="중앙값 차이")
    if out["ci95"] is None:
        return out
    return finalize(out, delta=delta, confirmed=delta_confirmed)


def compare_rates(x_a, n_a, x_b, n_b, *, delta=None, delta_confirmed=True):
    """Rate b − a in %p with the Newcombe (Wilson score) interval and Fisher's exact p, judged like any other
    estimate (finalize).  Counts must be whole numbers with 0 ≤ x ≤ n and n ≥ 1; 0% and 100% are allowed."""
    for x, n in ((x_a, n_a), (x_b, n_b)):
        if any(isinstance(v, bool) or not float(v).is_integer() for v in (x, n)) or not 0 <= x <= n or n < 1:
            raise ValueError(f"비율의 개수가 맞지 않습니다: {x}/{n} (0 ≤ 해당 수 ≤ 전체 수, 전체 수 ≥ 1)")
    def wilson(x, n, z):
        if n == 0:
            return 0.0, 0.0, 1.0
        p = x / n
        den = 1 + z * z / n
        c = (p + z * z / (2 * n)) / den
        h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
        return p, max(0.0, c - h), min(1.0, c + h)

    def newcombe(level):
        z = stats.norm.ppf((1 + level) / 2)
        pa, la, ua = wilson(x_a, n_a, z)
        pb, lb, ub = wilson(x_b, n_b, z)
        d = pb - pa
        return d, [d - math.sqrt((pb - lb) ** 2 + (ua - pa) ** 2), d + math.sqrt((ub - pb) ** 2 + (pa - la) ** 2)]

    d, ci95 = newcombe(.95)
    _, ci90 = newcombe(.90)
    p = float(stats.fisher_exact([[x_a, n_a - x_a], [x_b, n_b - x_b]]).pvalue)
    r = dict(method="비율 차이 (Newcombe·Wilson) · 피셔 정확검정", estimate="비율 차이", effect=d * 100,
             ci95=[c * 100 for c in ci95], ci90=[c * 100 for c in ci90], p=p, unit="%p", reason="해당 수/전체 수",
             design=dict(n_a=n_a, n_b=n_b, paired=False), test_kind="")
    return finalize(r, delta=delta, confirmed=delta_confirmed)


def adjust(pvalues, how="holm"):
    """Adjusted p values in the same order (None stays None).  how: 'holm' (family-wise) or 'bh' (FDR)."""
    idx = [i for i, p in enumerate(pvalues) if p is not None]
    ps = [pvalues[i] for i in idx]
    m = len(ps)
    out = list(pvalues)
    if not m:
        return out
    order = sorted(range(m), key=lambda i: ps[i])
    adj = [0.0] * m
    if how == "holm":
        run = 0.0
        for rank, i in enumerate(order):
            run = max(run, min(1.0, (m - rank) * ps[i]))
            adj[i] = run
    elif how == "bh":
        run = 1.0
        for rank in range(m - 1, -1, -1):
            i = order[rank]
            run = min(run, ps[i] * m / (rank + 1))
            adj[i] = min(1.0, run)
    else:
        raise ValueError(how)
    for k, i in enumerate(idx):
        out[i] = adj[k]
    return out


def compare_many(groups, *, delta=None, unit="", reference=None, min_n=3, method="auto", delta_confirmed=True):
    """Three groups or more.  groups: {name: values}.  Overall test + every pair (b − a) with its interval,
    corrected p and verdict (finalize).  The pairwise method keeps the family-wise error: Tukey HSD /
    Games–Howell for normal data (their intervals and p are already simultaneous), Mann–Whitney with Holm
    otherwise.  A group without spread, or any interval that is not a real interval, gives 판단 보류 for the
    pairs it is in — never an error, never a verdict from a point."""
    import warnings
    names = list(groups)
    if reference in names:
        names.remove(reference)
        names.insert(0, reference)
    data = {k: _finite(groups[k]) for k in names}
    out = dict(design=dict(groups={k: len(v) for k, v in data.items()}), unit=unit, delta=delta,
               describe={k: describe(v) for k, v in data.items()}, overall=None, pairs=[], method=None, reason="",
               correction=None, family="", state="보류")
    if len(names) < 3 or min(map(len, data.values())) < min_n:
        out["reason"] = f"집단마다 {min_n}개 이상 필요 · 관찰된 평균만"
        return out
    checks = {k: normal_enough(v) for k, v in data.items()}
    spread_all = all(len(set(v)) > 1 for v in data.values())
    normal = (all(ok for ok, _ in checks.values()) or min(map(len, data.values())) < 3) if method == "auto" \
        else method in ("welch anova", "anova")
    spread = None
    if spread_all:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            spread = float(stats.levene(*data.values(), center="median").pvalue)
        spread = spread if math.isfinite(spread) else None
    out["diagnostics"] = dict(normality={k: w for k, (_, w) in checks.items()},
                              brown_forsythe=None if spread is None else f"p = {spread:.3g} (참고)",
                              no_spread=[k for k, v in data.items() if len(set(v)) == 1])
    pairs = [(a, b) for i, a in enumerate(names) for b in names[i + 1:]]
    out["family"] = f"{len(names)}개 조건의 모든 쌍 {len(pairs)}개"
    def overall(fn):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            try:
                v = float(fn().pvalue)
            except (ValueError, ZeroDivisionError, FloatingPointError):
                return None
        return v if math.isfinite(v) else None
    if normal:
        alike = (spread is not None and spread >= 0.05) if method == "auto" else method == "anova"
        out["method"] = "Welch ANOVA" if not alike else "일원 ANOVA"
        out["reason"] = (("모든 집단 정규 근사 가능" if min(map(len, data.values())) >= 3 else "값이 적어 정규성 판단 불가")
                         + " · " + ("산포가 비슷함(Brown–Forsythe 참고)" if alike else "산포가 다를 수 있어 Welch")
                         if method == "auto" else f"사용자가 {out['method']}를 선택")
        out["overall"] = overall(lambda: stats.f_oneway(*data.values(), equal_var=alike)) if spread_all else None
        if alike and spread_all:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                res = stats.tukey_hsd(*[data[k] for k in names])
                ci95, ci90 = res.confidence_interval(.95), res.confidence_interval(.90)
            out["correction"] = "Tukey HSD (쌍별 신뢰구간·p 모두 보정)"
            for a, b in pairs:
                i, j = names.index(a), names.index(b)
                pv = float(res.pvalue[i, j])
                r = dict(a=a, b=b, estimate="평균 차이", effect=float(np.mean(data[b]) - np.mean(data[a])),
                         ci95=[float(-ci95.high[i, j]), float(-ci95.low[i, j])],
                         ci90=[float(-ci90.high[i, j]), float(-ci90.low[i, j])], p_raw=None, test_kind="평균", reason="")
                out["pairs"].append(finalize(r, delta=delta, confirmed=delta_confirmed,
                                             p_adj=pv if math.isfinite(pv) else None, family=len(pairs),
                                             correction="Tukey HSD"))
        else:
            out["correction"] = "Games–Howell (쌍별 신뢰구간·p 모두 보정)"
            for a, b in pairs:
                eff, c95, pv = _games_howell(data[a], data[b], len(names), .95)
                _, c90, _ = _games_howell(data[a], data[b], len(names), .90)
                r = dict(a=a, b=b, estimate="평균 차이", effect=eff, ci95=c95, ci90=c90, p_raw=None, test_kind="평균",
                         reason="")
                out["pairs"].append(finalize(r, delta=delta, confirmed=delta_confirmed, p_adj=pv, family=len(pairs),
                                             correction="Games–Howell"))
    else:
        out["method"] = "Kruskal–Wallis"
        out["reason"] = ("정규 근사 어려운 집단이 있음 (" + "; ".join(f"{k}: {w}" for k, (ok, w) in checks.items() if not ok) + ")"
                         if method == "auto" else "사용자가 Kruskal–Wallis를 선택")
        out["overall"] = overall(lambda: stats.kruskal(*data.values()))
        out["correction"] = "Holm (만-휘트니 순위 검정 p) · 중앙값 차이 부트스트랩 CI는 검정과 별개의 추정"
        raw, made = [], []
        for a, b in pairs:
            r = compare_two(data[a], data[b], method="mann-whitney", delta=None, unit=unit, min_n=min(min_n, 2))
            r.update(a=a, b=b, p_raw=r["p"])
            raw.append(r["p"])
            made.append(r)
        for r, pv in zip(made, adjust(raw, "holm")):
            out["pairs"].append(finalize(r, delta=delta, confirmed=delta_confirmed, p_adj=pv, family=len(pairs),
                                         correction="Holm"))
        out["bootstrap"] = dict(B=BOOT, seed=SEED, interval="percentile", statistic="중앙값 차이")
    for r in out["pairs"]:
        # p is the uncorrected p when there is one (Mann–Whitney); Tukey / Games–Howell give only a corrected p,
        # which is never shown as an uncorrected one
        r["p"] = r.get("p_raw")
    out["correction_name"] = out["pairs"][0]["correction_name"] if out["pairs"] else ""
    out["summary"] = summarize(out["pairs"], unit=unit)
    out["state"] = out["summary"]["state"]
    return out


def summarize(pairs, *, unit="", name=None, what="쌍"):
    """The one overall statement of several pairs, made once here and only read by every output.
      - 전체 동등: every pair equivalent, each with a valid interval and a confirmed Δ;
      - 일부 차이: the pairs with a confirmed difference are named — the whole is not called different;
      - 부분 판정: some pairs judged, others 보류 / Δ 미설정 / Δ 확인 필요 — the scope is stated;
      - 판단 보류 / Δ 확인 필요 / Δ 미설정: no pair judged."""
    total = len(pairs)
    name = name or (lambda r: f"{r.get('b')} − {r.get('a')}")
    final = [r for r in pairs if r.get("verdict") in FINAL and valid_ci(r.get("ci95")) and valid_ci(r.get("ci90"))
             and r.get("delta_confirmed")]
    equal = [r for r in final if r["verdict"] == EQUIVALENT]
    diff = [r for r in final if r["verdict"] == DIFFERENT]
    unclear = [r for r in final if r["verdict"] == INCONCLUSIVE]
    open_ = [r for r in pairs if r not in final]
    counts = dict(쌍=total, 판정=len(final), 동등=len(equal), 차이=len(diff), 판단불가=len(unclear), 미판정=len(open_))
    if total and len(equal) == total:
        label, state = "전체 동등", "판정"
        text = (f"모든 {what} {total}개가 Δ ±{fmt(pairs[0].get('delta'))} {unit} 안에서 실무적으로 동등" if unit
                else f"모든 {what} {total}개가 각자의 확정 Δ 안에서 실무적으로 동등").replace("  ", " ")
    elif not final:
        kinds = {r.get("verdict") for r in pairs}
        label = DELTA_PENDING if kinds == {DELTA_PENDING} else NO_DELTA if kinds == {NO_DELTA} else NOT_TESTED
        state = "보류"
        text = f"{what} {total}개 모두 확정 판정 없음 ({label})" if total else f"비교할 {what} 없음"
    elif diff:
        label, state = "일부 차이", "부분 판정"
        text = (f"차이 확인: {', '.join(name(r) for r in diff)} · 판정 {len(final)}/{total}{what}"
                + (f" · 미판정 {len(open_)}{what}({', '.join(name(r) for r in open_)})" if open_ else "")
                + " · 전체가 다르다는 뜻은 아님")
    elif not open_ and not equal:
        label, state = INCONCLUSIVE, "판정"
        text = f"{what} {total}개 모두 판단 불가 (신뢰구간이 Δ에 걸침)"
    else:
        label, state = "부분 판정", "부분 판정"
        text = (f"판정 {len(final)}/{total}{what} (동등 {len(equal)} · 판단 불가 {len(unclear)})"
                + (f" · 미판정 {len(open_)}{what}({', '.join(name(r) for r in open_)})" if open_ else "")
                + " · 모든 쌍이 같다고는 말할 수 없음")
    return dict(label=label, state=state, text=text, counts=counts,
                scope=[name(r) for r in final], open=[name(r) for r in open_])


def _games_howell(a, b, k, level):
    a, b = np.asarray(a, float), np.asarray(b, float)
    va, vb = a.var(ddof=1) / len(a), b.var(ddof=1) / len(b)
    d = float(b.mean() - a.mean())
    se = math.sqrt(va + vb)
    den = va ** 2 / (len(a) - 1) + vb ** 2 / (len(b) - 1)
    df = (va + vb) ** 2 / den if den else float("nan")
    if not se or not math.isfinite(df):
        return d, [d, d], None                    # no spread on both sides: no interval (finalize holds it)
    q = stats.studentized_range.ppf(level, k, df) / math.sqrt(2)
    p = float(stats.studentized_range.sf(abs(d) / se * math.sqrt(2), k, df))
    return d, [float(d - q * se), float(d + q * se)], p


def cluster_means(values, clusters):
    """Values measured several times inside a cluster (Lot, panel, sample) → one mean per cluster."""
    by = {}
    for v, c in zip(values, clusters):
        by.setdefault(c, []).append(v)
    return {c: float(np.mean(v)) for c, v in by.items()}


def suggest_delta(unit, reference_mean=None):
    """(Δ, why): a starting point when no specification is known.  Shown as ‘제안값’ until the user sets it."""
    if unit == "°":
        return 1.0, "각도 기본 제안 ±1° (측정 재현성 수준) · 규격에 맞게 바꾸세요"
    if unit in ("%p", "%", "wt%", "at%"):
        return 1.0, "조성·비율 기본 제안 ±1 %p · 규격에 맞게 바꾸세요"
    if reference_mean:
        d = abs(reference_mean) * 0.05
        mag = 10 ** math.floor(math.log10(d)) if d > 0 else 1
        d = round(d / mag) * mag
        return float(d), f"기준(정상부) 평균의 5% ≈ ±{d:g} {unit} · 공정 규격·측정 반복성(GR&R)에 맞게 바꾸세요"
    return None, "Δ를 정하지 않았습니다"


def fmt(v, digits=3):
    if v is None:
        return "-"
    if v != 0 and (abs(v) >= 1e5 or abs(v) < 1e-3):
        return f"{v:.3g}"
    t = f"{v:.{digits}f}".rstrip("0").rstrip(".")
    return "0" if t in ("-0", "") else t


def ptext(p):
    return "-" if p is None else ("p < 0.001" if p < 0.001 else f"p = {p:.3f}")


def sentence(name, r, *, n_label=""):
    """The one sentence a result may be reported with: what was estimated + its 95% CI and unit, the test (a
    rank test named as a test of ranks, apart from the estimate) with its reason, the corrected p when it is one
    of several comparisons, and Δ with the state of the verdict.  Screen, Excel, PPT and HTML use it."""
    u = r.get("unit") or ""
    if r.get("effect") is None and r.get("difference") is not None:
        r = dict(r, effect=r["difference"])
    if r.get("effect") is None:
        return f"{name}: 비교할 값이 없음"
    est = r.get("estimate") or "차이"
    head = f"{name}: {est} {r['effect']:+.3g} {u}".rstrip()
    if r.get("ci95"):
        head += f" (95% CI {fmt(r['ci95'][0])} ~ {fmt(r['ci95'][1])} {u})".replace("  ", " ")
    else:
        head += " (신뢰구간 없음 · 관찰값)"
    parts = [head]
    if n_label:
        parts.append(n_label)
    if r.get("method"):
        rank = r.get("test_kind") == "순위"
        test = f"{r['method']}" + (" 순위 검정" if rank else "") + f" {ptext(r.get('p'))}"
        if r.get("family", 1) > 1 and r.get("p_adj") is not None:
            test += f" · {r.get('correction_name') or '다중비교'} 보정 후 {ptext(r['p_adj'])} (비교 {r['family']}개)"
        if rank:
            test += f" · {est}의 신뢰구간은 순위 검정과 별개의 부트스트랩 추정"
        parts.append(test)
        if r.get("reason"):
            parts.append("선택 이유: " + r["reason"].lstrip(" ·"))
    elif r.get("reason"):
        parts.append(r["reason"].lstrip(" ·"))
    d, v = r.get("delta"), r.get("verdict")
    if v == NOT_TESTED:
        parts.append(f"{NOT_TESTED} (추정할 산포·값이 부족함)")
    elif v == NO_DELTA:
        parts.append("Δ 미설정 → 동등·차이 판정 없음")
    elif v == DELTA_PENDING:
        parts.append(f"Δ 제안값 ±{fmt(d)} {u} 확인 필요 → 확인 전에는 판정하지 않음".replace("  ", " "))
    else:
        parts.append(f"Δ ±{fmt(d)} {u} 기준 {v}".replace("  ", " ")
                     + (f" (90% CI {fmt(r['ci90'][0])} ~ {fmt(r['ci90'][1])})" if r.get("ci90") else ""))
    return " · ".join(parts)


BANNED = (
    ("유의하지 않으므로 차이가 없", "비유의를 차이 없음으로 씀"),
    ("유의하지 않아 차이가 없", "비유의를 차이 없음으로 씀"),
    ("차이가 없다", "‘차이 없음’ 단정"),
    ("차이 없음", "‘차이 없음’ 단정"),
    ("같습니다", "‘같다’ 단정"),
)


from suite.plain import TERMS, GLOSSARY, gloss, explain  # noqa: E402,F401  (plain words, scipy-free)


def guard(text, results, *, family=1, corrected=False):
    """Run lint on a final conclusion before it is shown or saved.  Any problem: every final verdict among the
    results is withdrawn (판단 보류, with the problem as the reason) and the problems are returned; the caller
    then shows and saves no final wording."""
    problems = lint(text, results, family=family, corrected=corrected)
    if problems:
        for r in results:
            if r.get("verdict") in FINAL:
                r["verdict"] = NOT_TESTED
                r["state"] = "보류"
                r["lint"] = problems
    return problems


def lint(text, results, *, family=1, corrected=False):
    """Problems of a conclusion text (empty list = it may be shown).  results: the dicts it reports."""
    problems = []
    for words, why in BANNED:
        if words in text:
            problems.append(why)
    for r in results:
        if r.get("verdict") in FINAL and not (valid_ci(r.get("ci95")) and valid_ci(r.get("ci90"))):
            problems.append("유효하지 않은 신뢰구간으로 판정")
        if r.get("verdict") in FINAL and not r.get("delta_confirmed", True):
            problems.append("확인 안 된 Δ로 판정")
        if r.get("verdict") == DIFFERENT and r.get("family", 1) > 1 and not (r.get("p_adj") is not None and r["p_adj"] < ALPHA):
            problems.append("보정 전 결과로 차이 판정")
        rank = r.get("method") and any(k in r["method"] for k in ("만-휘트니", "윌콕슨", "Kruskal", "Mann", "Wilcoxon"))
        if rank and "평균이 다름" in text or rank and "평균이 같" in text:
            problems.append("순위 검정을 평균 문구로 씀")
        if r.get("p") is not None and (r.get("ci95") is None or "95% CI" not in text):
            problems.append("p값만 있고 효과크기·신뢰구간이 없음")
        if r.get("verdict") in (EQUIVALENT, DIFFERENT, INCONCLUSIVE) and not r.get("delta"):
            problems.append("Δ 없이 동등성 판정")
        if r.get("unit") and r.get("effect") is not None and r["unit"] not in text:
            problems.append("단위가 없음")
    if family > 1 and not corrected and ("유의" in text or "차이 있음" in text):
        problems.append("보정 없이 여러 항목을 각각 단정")
    return sorted(set(problems))
