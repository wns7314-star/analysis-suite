"""DIDOV calculations. Inference is always based on user-confirmed sampling units."""

from collections import Counter, defaultdict
from datetime import datetime, timezone
import math
import re
import numpy as np
from scipy import stats
from data_input import UNITS, heading_unit as _heading_unit, splitnum
try:
    from suite import inference as inf
except ImportError:  # the tool started on its own
    import sys as _sys
    from pathlib import Path as _Path
    _sys.path.insert(0, str(_Path(__file__).resolve().parents[2]))
    from suite import inference as inf

DIST, GROUP, PAIR, CORR, TIME, MAP, CROSS, MATRIX = (
    "분포",
    "조건별 비교",
    "대응 비교",
    "연속형 관계",
    "시간 추이",
    "면내 분포",
    "범주 교차",
    "상관 행렬",
)
MODES = (DIST, GROUP, PAIR, CORR, TIME, MAP, CROSS, MATRIX)
STAGES = ("Define", "Identify", "Design", "Optimize", "Verify")


def fmt(x):
    if x is None:
        return "—"
    return f"{x:.6g}" if isinstance(x, (float, np.floating)) else str(x)


def unit(u):
    return UNITS.get(u.casefold(), (u, 1.0))


def number(s):
    n, u = splitnum(s)
    if n is None or u:
        raise ValueError("숫자 형식이 필요합니다.")
    return n


def stamp(s):
    try:
        return number(s)
    except ValueError:
        d = datetime.fromisoformat(s.replace("/", "-"))
        return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).timestamp()


def mean(a):
    return float(np.mean(a))


def interval(m, se, df):
    if se == 0:
        return [m, m]
    k = float(stats.t.ppf(0.975, df)) * se
    return [m - k, m + k]


def pairs(values):
    return [(a, b) for i, a in enumerate(values) for b in values[i + 1 :]]


def welch(a, b):
    m = mean(b) - mean(a)
    va = float(np.var(a, ddof=1)) / len(a)
    vb = float(np.var(b, ddof=1)) / len(b)
    if not va + vb:
        return m, None, None
    df = (va + vb) ** 2 / (va**2 / (len(a) - 1) + vb**2 / (len(b) - 1))
    se = math.sqrt(va + vb)
    return m, float(2 * stats.t.sf(abs(m / se), df)), interval(m, se, df)


def suggest(table, roles, question=""):
    """Recommend visible controls; the user confirms them before running the analysis."""
    by = lambda kind: [k for k in table.columns if roles.get(k) == kind]
    numeric = by("측정값")
    q = question.casefold().replace(" ", "")

    def matches(col):
        label = re.sub(r"[\(\[].*$", "", col).strip().casefold().replace(" ", "")
        return len(label) > 0 and label in q

    metrics = [v for v in numeric if matches(v)] or numeric[:1]
    cond = [k for k in by("조건") if len({r[k] for r in table.rows if r[k]}) >= 2]
    matching = [v for v in cond if matches(v)]
    y = metrics[:1]
    x = ""
    mode = DIST
    ycoord = ""
    coord = by("위치")
    if ("상관행렬" in q or "히트맵" in q and "상관" in q) and len(numeric) > 1:
        mode = MATRIX
        y = metrics if len(metrics) > 1 else numeric
    elif (("면내" in q or "균일도" in q or "좌표" in q) or not q) and len(coord) >= 2:
        mode = MAP
        x, ycoord = coord[:2]
    elif by("시간") and (not q or any(k in q for k in ("추이", "관리도", "시간순", "시간별"))):
        mode = TIME
        x = by("시간")[0]
    elif (
        "구분" in table.columns
        and (not q or any(k in q for k in ("대응", "정상", "불량")))
        and {r["구분"] for r in table.rows} == {"정상", "불량"}
    ):
        x = "구분"
        mode = PAIR
    elif any(k in q for k in ("상관", "관계", "산점도")):
        candidates = matching + [z for z in metrics[1:]] + [z for z in numeric if z not in y]
        if candidates:
            mode = CORR
            x = candidates[0]
    elif not any(k in q for k in ("히스토그램", "전체분포")) and (
        matching or "설비" in cond or "구분" in cond
    ):
        mode = GROUP
        x = (matching or [v for v in ("설비", "구분") if v in cond])[0]
    return mode, x, ycoord, y


PAIR_UNCONFIRMED = ("대응 설계가 확인되지 않아 대응 분석을 하지 않았습니다 — 정상·불량에 같은 번호(패널 ID·쌍 ID)가 있어도 "
                    "같은 패널을 두 번 측정했다는 뜻은 아닙니다. 같은 패널을 정상·불량으로 짝지어 측정했다면 "
                    "‘같은 패널을 정상·불량으로 짝지어 측정함’을 확인하세요.")


def paired_design(c):
    """The one check every paired analysis goes through, right before computing (basic screen, advanced
    settings, loaded comparison records, the Δ button): a paired analysis only with an explicitly confirmed paired
    design (``paired``).  A shared number — a panel ID reused on both sides, or the pair ID of a record that set
    items side by side — is not evidence that one panel was measured twice: without the confirmation the
    comparison is made between groups, with the shared key dropped (so it is not taken for repeated units
    either), and inference only as far as the design allows.  Returns (config, note or '')."""
    if c.get("mode") != PAIR or (c.get("paired") and not c.get("independent")):
        return c, ""
    c = dict(c, mode=GROUP, id="")
    return c, PAIR_UNCONFIRMED


def analyze(t, c, check=lambda: None):
    # the unit of each column comes from its own heading as written (Table.units), never from the shown name
    own_units = dict(zip(t.columns, t.units)) if getattr(t, "units", None) else {}

    def heading_unit(k):
        return own_units[k] if k in own_units else _heading_unit(k)
    check()
    c, design_note = paired_design(c)
    mode = c["mode"]
    ys = c["ys"]
    if not ys:
        raise ValueError("측정 열 Y를 선택하세요.")
    x = c.get("x", "") if mode not in (DIST, MATRIX) else ""
    uid = c.get("id", "")
    lot = c.get("lot", "")
    ucol = c.get("unitcol", "")
    y = ys[0]
    sc = c.get("unit", "").strip()
    if not ys or any(k not in t.columns for k in ys):
        raise ValueError("측정 열 Y를 확인하세요.")
    if mode in (GROUP, PAIR, CORR, TIME, MAP, CROSS) and (not x or x in ys):
        raise ValueError("Y와 다른 조건·시간·좌표 열 X를 선택하세요.")
    if mode == PAIR and not uid:
        raise ValueError("같은 대상의 두 값을 연결할 대응 키를 선택하세요.")
    if mode == MAP and (not c.get("ycoord") or c["ycoord"] in [x, *ys]):
        raise ValueError("세로 위치 좌표를 따로 선택하세요.")
    if mode == MATRIX and (len(ys) < 2 or c.get("wide")):
        raise ValueError("상관 행렬은 별개 측정 열을 두 개 이상 선택하세요.")
    if not c.get("wide") and len(ys) > 1 and mode != MATRIX:
        raise ValueError("여러 Y를 같은 항목의 반복 위치로 합칠지 확인하세요.")
    if c.get("wide") and len(ys) > 1 and not uid:
        raise ValueError("가로 반복은 원본 행의 시료 식별 열을 선택하세요.")
    if (
        any(c.get("roles", {}).get(k) in ("식별자", "제외", "파생값", "규격") for k in ys)
        and mode != CROSS
    ):
        raise ValueError("선택한 Y의 열 역할을 확인하세요.")

    def composition(value):
        compact = "".join(ch for ch in value.lower() if ch.isalnum() or ch == "%")
        return any(
            w in compact for w in ("mass%", "atomic%", "질량%", "원자%", "중량%", "wt%", "at%")
        ) or ("%" in compact and any(w in compact for w in ("mass", "atomic", "원자", "질량")))

    if mode in (CORR, MATRIX) and (
        any(composition(k) for k in [*ys, x])
        or (ucol and any(composition(r.get(ucol, "")) for r in t.rows))
    ):
        raise ValueError(
            "조성 백분율은 합계 제약이 있습니다. 성분·기준별 분포나 조건 비교를 선택하세요."
        )
    filters = c.get("filters", {})
    rows = [(r, o) for r, o in zip(t.rows, t.origins) if all(r.get(k) == v for k, v in filters.items())]
    if not rows:
        raise ValueError("선택한 필터에 해당하는 행이 없습니다.")
    for k, kind in c.get("roles", {}).items():
        if kind == "측정항목" and k not in (x, *ys) and len({r[k] for r, _ in rows if r[k]}) > 1:
            raise ValueError(
                k + " 값이 여러 개입니다. 한 항목으로 필터링하거나 비교 조건으로 지정하세요."
            )
    if any(str(c.get(k, "")).strip() for k in ("LSL", "USL", "Target")):
        for col in t.columns:
            if (
                col.casefold() in ("제품", "제품명", "제품코드", "product", "product id")
                and len({r.get(col) for r, o in rows}) > 1
            ):
                raise ValueError("제품별 규격을 적용하도록 제품 하나를 필터에서 선택하세요.")
    if mode == MAP and uid and len({r[uid] for r, _ in rows}) > 1:
        raise ValueError("면내 분포는 패널을 하나 선택해 필터링하세요.")
    log = list(t.log)
    metrics = []
    notes = [design_note] if design_note else []
    raw = []
    dims = set()
    excluded = Counter()

    def add(label, v):
        metrics.append((label, v))

    def flag(o, k, why):
        excluded[why] += 1
        log.append((o, k, why))

    for row, origin in zip(t.rows, t.origins):
        mismatch = [col for col, value in filters.items() if row.get(col) != value]
        if mismatch:
            flag(origin, " / ".join(mismatch), "필터 제외")

    def outcome(r, k, o):
        n, suffix = splitnum(r[k])
        if n is None:
            text = r[k].strip().casefold()
            why = (
                "빈칸"
                if not text
                else (
                    "미검출"
                    if text in ("nd", "n/d", "미검출", "불검출", "<lod")
                    else (
                        "측정 실패"
                        if text in ("fail", "실패", "측정 실패", "error")
                        else "숫자 형식 오류"
                    )
                )
            )
            flag(o, k, why)
            return None
        explicit = r.get(ucol, "").strip() if ucol else ""
        source_u = suffix or explicit or heading_unit(k) or sc
        if suffix and explicit and unit(suffix) != unit(explicit):
            raise ValueError(f"{o} · {k} · 셀과 단위 열의 표기가 충돌합니다.")
        hu = heading_unit(k)
        if hu and (suffix or explicit) and unit(hu)[0] != unit(source_u)[0]:
            raise ValueError(f"{o} · {k} · 열 머리글과 셀의 단위가 호환되지 않습니다.")
        dest, factor = unit(source_u)
        if dest != source_u or factor != 1:
            log.append((o, k, f"{r[k]} {source_u} → {fmt(n*factor)} {dest}"))
        if not math.isfinite(n * factor):
            flag(o, k, "변환 범위 초과")
            return None
        return n * factor, dest

    axis_units = defaultdict(set)

    def axis_value(r, k, o):
        n, u = splitnum(r[k])
        hu = heading_unit(k)
        if n is None:
            raise ValueError()
        dest, factor = unit(u or hu)
        if u and hu and unit(hu)[0] != dest:
            raise RuntimeError(f"{o} · {k} · 축과 셀의 단위가 호환되지 않습니다.")
        axis_units[k].add(dest)
        if len(axis_units[k]) > 1:
            raise RuntimeError(k + " 축의 단위가 섞였습니다. 단위를 명시하세요.")
        if factor != 1:
            log.append((o, k, f"{r[k]} → {fmt(n*factor)} {dest}"))
        return n * factor

    cols_units = defaultdict(set)
    cross = Counter()
    for r, o in rows:
        check()
        key = tuple(r[k] for k in dict.fromkeys([lot, uid]) if k) if uid else (o,)
        if uid and not all(key):
            flag(o, uid, "분석 단위 식별자 누락")
            continue
        xv = r.get(x, "") if x else ""
        if x and not xv:
            flag(o, x, "조건 누락")
            continue
        if mode in (CORR, MAP, TIME):
            try:
                xv = stamp(xv) if mode == TIME else axis_value(r, x, o)
            except (ValueError, OSError, OverflowError):
                flag(o, x, "시간·숫자 형식 오류")
                continue
        if mode == CROSS:
            if r[y]:
                cross[(xv, r[y])] += 1
            else:
                flag(o, y, "빈 범주")
            continue
        if mode == MAP:
            try:
                pos = axis_value(r, c["ycoord"], o)
            except ValueError:
                flag(o, c["ycoord"], "좌표 오류")
                continue
        else:
            pos = None
        for k in ys:
            v = outcome(r, k, o)
            if v is None:
                continue
            value, dimension = v
            cols_units[k].add(dimension)
            dims.add(dimension)
            raw.append((xv, value, key, r.get(lot, ""), pos, o, k))
    if any(len(s) > 1 for s in cols_units.values()) or (mode != MATRIX and len(dims) > 1):
        raise ValueError(
            "단위가 섞였거나 일부 행의 단위가 비어 있습니다. 단위를 수정하거나 필터링하세요."
        )
    label = next(iter(dims), "") if mode != MATRIX else ""
    if sc and mode != MATRIX and dims and unit(sc)[0] != label:
        raise ValueError("확정 단위와 측정 데이터의 차원이 다릅니다.")
    spec = {}
    for k in ("LSL", "USL", "Target"):
        if str(c.get(k, "")).strip():
            if label and not sc:
                raise ValueError("규격·목표를 입력한 단위를 명시하세요.")
            spec[k] = number(str(c[k])) * (unit(sc)[1] if sc else 1.0)
    if "LSL" in spec and "USL" in spec and spec["LSL"] >= spec["USL"]:
        raise ValueError("LSL은 USL보다 작아야 합니다.")
    if "Target" in spec and not spec.get("LSL", -math.inf) <= spec["Target"] <= spec.get(
        "USL", math.inf
    ):
        raise ValueError("Target과 규격 범위를 확인하세요.")
    if spec and mode in (MATRIX, CROSS):
        raise ValueError("여러 변수 또는 범주 교차 분석의 규격을 비워 주세요.")
    if not raw and not cross:
        raise ValueError("유효한 데이터가 없습니다. Y·단위·필터를 확인하세요.")
    by = defaultdict(list)
    for a, b, k, l, p, o, h in raw:
        by[(a, k, l, p, h if mode == MATRIX else "")].append(b)
    obs = [(a, mean(v), k, l, p, h) for (a, k, l, p, h), v in by.items()]
    groups = defaultdict(list)
    levels = defaultdict(set)
    clusters = defaultdict(set)
    for a, b, k, l, p, h in obs:
        groups[a].append(b)
        levels[k].add(a)
        clusters[a].add(l)
    # The unit a condition was assigned to is the unit that is compared.  When every Lot got one condition and holds
    # several panels, the panels of a Lot are not independent repeats of the condition: the Lot means are compared
    # (n = number of Lots), and the result says so.
    assigned = uid or "행"
    if lot and mode == GROUP:
        lot_conditions, lot_units = defaultdict(set), defaultdict(set)
        for a, b, k, l, p, h in obs:
            if l:
                lot_conditions[l].add(a)
                lot_units[l].add(k)
        if (lot_conditions and all(len(v) == 1 for v in lot_conditions.values())
                and any(len(v) > 1 for v in lot_units.values())
                and all(l for a, b, k, l, p, h in obs)):
            per_lot = defaultdict(list)
            for a, b, k, l, p, h in obs:
                per_lot[(a, l)].append(b)
            groups = defaultdict(list)
            for (a, l), v in per_lot.items():
                groups[a].append(mean(v))
            assigned = lot
            notes.append(f"조건이 {lot} 단위로 배정되어 {lot} 평균끼리 비교했습니다 ({lot} {len(lot_conditions)}개 · "
                         f"같은 {lot} 안의 시료는 조건의 독립 반복이 아님).")
    independent = bool(uid or c.get("independent") or assigned == lot)
    eligible = independent
    if not independent:
        notes.append("독립 관측 단위가 미확정입니다. 행 단위 기술통계만 제공합니다.")
    if x and uid == x and mode in (GROUP, PAIR, CORR):
        raise ValueError("분석 단위와 조건이 같은 열입니다. 독립 시료 또는 대응 키를 확인하세요.")
    if any(len(v) > 1 for v in levels.values()) and mode in (GROUP, CORR, TIME):
        eligible = False
        notes.append(
            "동일 시료가 여러 조건·시점에 반복됩니다. 대응 설계 또는 독립 단위 재설정이 필요합니다."
        )
    if (
        lot
        and mode == GROUP
        and len(clusters) > 1
        and all(len(v) == 1 for v in clusters.values())
        and len({next(iter(v)) for v in clusters.values()}) == len(clusters)
    ):
        eligible = False
        notes.append("설비·조건과 Lot이 완전히 겹쳐 효과를 분리할 수 없습니다.")
    n = len(raw) if mode != CROSS else sum(cross.values())
    chart = {
        "independent": bool(eligible),
        "mode": mode,
        "x": x,
        "y": " / ".join(ys),
        "unit": label,
        "spec": spec,
        "points": [[a, b, p] for a, b, k, l, p, h in obs],
        "n": n,
        "groups": {},
        "pairs": [],
    }
    chart["axis_units"] = {k: next(iter(v)) for k, v in axis_units.items()}
    if mode == MAP:
        bounds = []
        for row in t.rows:
            if any(row.get(k) != v for k, v in filters.items() if k != uid):
                continue
            for k in ys:
                val, suf = splitnum(row[k])
                base, factor = unit(suf or row.get(ucol, "") or heading_unit(k) or sc)
                if val is not None and base == label:
                    bounds.append(val * factor)
        chart["color_range"] = (
            [c.get("vmin"), c.get("vmax")] if c.get("vmin") is not None else [min(bounds), max(bounds)]
        )
    nums = [v[1] for v in obs]
    method = "기술통계"
    effect = None
    pval = None
    ci = None
    counts = Counter(tuple(r.values()) for r, o in rows)
    add("원본 범위 행 수", len(t.rows) + len([1 for _, _, v in t.log if v == "빈 행 또는 요약 행"]))
    add("집계 후 분석점 수", len(obs) if mode != CROSS else sum(cross.values()))
    add("동일 행 중복 후보(보존)", sum(v - 1 for v in counts.values()))
    add("반복 집계로 통합한 유효값 수", max(0, n - len(obs)) if mode != CROSS else 0)
    add("유효 측정값 수", n)
    add("선택 범위 행 수", len(rows))
    for k in dict.fromkeys([lot, uid]):
        if k:
            add(k + " 고유값 수", len({r[k] for r, o in rows if r[k]}))
    add("독립 단위 수", (sum(map(len, groups.values())) if assigned == lot and lot else len({v[2] for v in obs}))
        if eligible and mode != CROSS else "판단 보류")
    add("조건 배정 단위", assigned)
    tables = []
    lower = upper = None
    if nums and mode != MATRIX:
        values = np.array(nums)
        add("평균", mean(values))
        add("중앙값", float(np.median(values)))
        q1, q3 = np.percentile(values, [25, 75])
        iqr = q3 - q1
        lower, upper = q1 - 1.5 * iqr, q3 + 1.5 * iqr
        outlier_keys = {(a, k, l, p) for a, b, k, l, p, h in obs if b < lower or b > upper}
        for a, b, k, l, p, o, h in raw:
            if (a, k, l, p) in outlier_keys:
                log.append((o, h, "IQR 표시점의 원자료 · 기본 포함"))
        keep = values[(values >= lower) & (values <= upper)]
        add("IQR 표시 수(집계점)", len(values) - len(keep))
        add("표시점 제외 후 평균", mean(keep) if len(keep) else None)
        if any(k in spec for k in ("LSL", "USL")):
            failures = sum(
                not spec.get("LSL", -math.inf) <= v[1] <= spec.get("USL", math.inf) for v in raw
            )
            add("규격 이탈 / 유효 원시값", f"{failures} / {n}")
            add("규격 이탈률(%)", 100 * failures / n)
    infer = None
    delta, delta_note = None, ""
    if mode in (GROUP, PAIR):
        given = str(c.get("delta", "") or "").strip().lstrip("±")
        if given:
            # Δ is entered in the unit set for the analysis (기본 단위) and compared in the unit of the values
            if sc and unit(sc)[0] != label and label:
                raise ValueError(f"Δ의 단위({sc})와 측정값의 단위({label})가 맞지 않습니다.")
            try:
                delta = inf.check_delta(float(given)) * (unit(sc)[1] if sc else 1.0)
            except ValueError:
                raise ValueError("실무 임계값 Δ는 0보다 큰 유한한 숫자로 입력하세요.") from None
            delta_note = "사용자 지정"
    if mode in (GROUP, PAIR):
        chart["groups"] = dict(groups)
        names = list(groups)
        if len(names) < 2:
            notes.append("비교 가능한 조건이 한 개입니다.")
        ref = c.get("reference", "") or ("정상" if "정상" in names else "")
        if ref:
            if ref not in names:
                raise ValueError("기준 그룹이 현재 조건에 없습니다.")
            names.remove(ref)
            names.insert(0, ref)
        chart["names"] = names
        if delta is None and names and groups.get(names[0]):
            delta, why = inf.suggest_delta(label, mean(groups[names[0]]))
            delta_note = ("제안값 · " + why) if delta else why
        if mode == GROUP and eligible and len(names) >= 2:
            for name in names:
                sample = groups[name]
                if 3 <= len(sample) <= 5000 and len(set(sample)) >= 2:
                    add("정규성 참고 · Shapiro p · " + name, float(stats.shapiro(sample).pvalue))
            if all(len(v) >= 3 for v in groups.values()) and any(
                len(set(abs(z - float(np.median(v))) for z in v)) > 1 for v in groups.values()
            ):
                lp = float(stats.levene(*groups.values(), center="median").pvalue)
                if math.isfinite(lp):
                    add("등분산성 참고 · Brown–Forsythe p", lp)
        for a in names:
            vs = groups[a]
            rv = [v[1] for v in raw if v[0] == a]
            fail = sum(not spec.get("LSL", -math.inf) <= v <= spec.get("USL", math.inf) for v in rv)
            tables.append(
                [
                    a,
                    len(vs),
                    mean(vs),
                    float(np.median(vs)),
                    float(np.std(vs, ddof=1)) if len(vs) > 1 else None,
                    f"{fail}/{len(rv)}" if "LSL" in spec or "USL" in spec else "규격 없음",
                ]
            )
        if len(names) == 2 and ("LSL" in spec or "USL" in spec):
            rates = []
            for name in names:
                rv = [v[1] for v in raw if v[0] == name]
                rates.append(
                    100
                    * sum(not spec.get("LSL", -math.inf) <= v <= spec.get("USL", math.inf) for v in rv)
                    / len(rv)
                )
            add("규격 이탈률 차이(%p) · " + names[1] + " − " + names[0], rates[1] - rates[0])
        if mode == PAIR:
            if len(names) != 2:
                raise ValueError("대응 비교는 기준·비교 그룹 두 개가 필요합니다.")
            per = defaultdict(dict)
            for a, b, k, l, p, h in obs:
                per[k][a] = b
            joined = [[z[names[0]], z[names[1]]] for z in per.values() if len(z) == 2]
            chart["pairs"] = joined
            add("완전한 쌍", len(joined))
            add("짝이 빠진 단위", len(per) - len(joined))
            if joined and eligible:
                r = inf.compare_two([z[0] for z in joined], [z[1] for z in joined], paired=True, delta=delta,
                                    unit=label, min_n=2, delta_confirmed=delta_note == "사용자 지정")
                r["design"]["incomplete"] = sorted(" / ".join(k) if isinstance(k, tuple) else str(k)
                                                   for k, z in per.items() if len(z) != 2)
                infer = r
                effect, pval, ci = r["effect"], r["p"], r["ci95"]
                method = f"쌍별 차이 · {names[1]} − {names[0]} · " + (r["method"] or "추정 불가")
            elif joined:
                effect = mean(np.diff(joined, axis=1).ravel())
                method = "쌍별 차이 · " + names[1] + " − " + names[0]
            if joined and infer is None or (infer and infer["p"] is None):
                notes.append("쌍 수 또는 쌍별 차이의 분산이 부족해 추론을 보류합니다.")
        elif len(names) == 2:
            a, b = [groups[k] for k in names]
            effect = mean(b) - mean(a)
            method = names[1] + " − " + names[0]
            if eligible and min(len(a), len(b)) >= 2:
                r = inf.compare_two(a, b, delta=delta, unit=label, min_n=2, delta_confirmed=delta_note == "사용자 지정")
                infer = r
                effect, pval, ci = r["effect"], r["p"], r["ci95"]
                method += " · " + (r["method"] or "추정 불가")
        elif len(names) > 2 and eligible and min(map(len, groups.values())) >= 2 and len(set(nums)) > 1:
            choice = {"Welch ANOVA": "welch anova", "일원 ANOVA": "anova", "Kruskal–Wallis": "kruskal"}.get(
                c.get("grouptest", "자동"), "auto")
            many = inf.compare_many({k: groups[k] for k in names}, delta=delta, unit=label, reference=names[0],
                                    min_n=2, method=choice, delta_confirmed=delta_note == "사용자 지정")
            infer = many
            pval = many["overall"]
            method = (many["method"] or "기술통계") + (" · 순위·분포 비교" if many["method"] == "Kruskal–Wallis" else " · 평균 비교")
            for pair in many["pairs"]:
                add(f"쌍별 {pair['estimate']} · {pair['b']} − {pair['a']}", pair["effect"])
                add(f"쌍별 95% CI · {pair['b']} − {pair['a']}",
                    " ~ ".join(fmt(v) for v in pair["ci95"]) if pair.get("ci95") else "없음 (산포·값 부족 · 관찰값만)")
                if pair.get("p_raw") is not None:
                    add(f"쌍별 보정 전 p · {pair['b']} − {pair['a']}", pair["p_raw"])
                add(f"쌍별 보정 p ({pair.get('correction_name') or many['correction'].split(' (')[0]}) · "
                    f"{pair['b']} − {pair['a']}", pair.get("p_adj"))
                add(f"쌍별 판정 · {pair['b']} − {pair['a']}", pair["verdict"])
        if (
            mode == GROUP
            and c.get("goal") in ("작게", "크게", "목표 근접")
            and eligible
            and len(names) > 1
            and all(len(v) >= 2 for v in groups.values())
        ):
            if c["goal"] == "목표 근접" and "Target" not in spec:
                raise ValueError("목표 근접 분석에는 Target이 필요합니다.")
            best = min(
                names,
                key=lambda k: (
                    abs(mean(groups[k]) - spec["Target"])
                    if c["goal"] == "목표 근접"
                    else mean(groups[k]) * (1 if c["goal"] == "작게" else -1)
                ),
            )
            add("관측 평균 기준 후보 조건", best)
    elif mode == CORR:
        xs = np.array([p[0] for p in obs])
        ys0 = np.array(nums)
        if len(xs) >= 3 and len(set(xs)) > 1 and len(set(nums)) > 1 and eligible:
            method = c.get("correlation", "Pearson")
            test = stats.pearsonr(xs, ys0) if method == "Pearson" else stats.spearmanr(xs, ys0)
            effect, pval = float(test.statistic), float(test.pvalue)
            if method == "Pearson" and len(xs) > 3:
                ci = list(map(float, test.confidence_interval()))
        else:
            notes.append("독립 시료·변수의 변화가 부족해 상관 검정을 보류합니다.")
    elif mode == MATRIX:
        if not uid:
            notes.append("같은 행의 측정값을 짝지은 탐색 결과입니다.")
        wide = defaultdict(dict)
        for a, b, k, l, p, h in obs:
            wide[k][h] = b
        chart["matrix"] = []
        chart["columns"] = ys
        chart["units_by_column"] = {k: next(iter(cols_units[k]), "") for k in ys}
        for a in ys:
            check()
            line = []
            for b in ys:
                pp = [(z[a], z[b]) for z in wide.values() if a in z and b in z]
                coef = None
                if len(pp) >= 3 and all(len(set(v)) > 1 for v in zip(*pp)):
                    coef = float(np.corrcoef(np.asarray(pp).T)[0, 1])
                line.append([coef, len(pp)])
            chart["matrix"].append(line)
        chart["matrix_rows"] = [[z.get(k) for k in ys] for z in wide.values()]
        method = "변수쌍별 완전 관측 Pearson · 탐색"
    elif mode == CROSS:
        chart["cross"] = [[a, b, n] for (a, b), n in cross.items()]
        for a, b in cross:
            den = sum(v for (k, _), v in cross.items() if k == a)
            tables.append([a, b, cross[a, b], den, 100 * cross[a, b] / den])
        method = "교차표 · 조건 내 행 비율"
    elif mode == TIME:
        time_origins = {row[5] for row in raw}
        types = {
            "date" if re.match(r"^\d{4}[-/]\d\d[-/]\d\d", r[x]) else "sequence"
            for r, o in rows
            if r[x] and o in time_origins
        }
        if len(types) > 1:
            raise ValueError("시간 열에 날짜와 순번이 섞여 있습니다. 하나의 기준으로 통일하세요.")
        chart["dates"] = "date" in types
        chart["points"].sort(key=lambda v: v[0])
        if (
            len(set(a for a, b, p in chart["points"])) == len(nums)
            and eligible
            and c.get("stable")
            and len(nums) >= 2
        ):
            ordered = [b for a, b, p in chart["points"]]
            mr = np.abs(np.diff(ordered))
            sigma = mean(mr) / 1.128
            if sigma > 0:
                chart["control"] = [mean(ordered) - 3 * sigma, mean(ordered), mean(ordered) + 3 * sigma]
                chart["mr"] = list(map(float, mr))
                chart["r_ucl"] = 3.267 * mean(mr)
                method = "개별값·이동범위(I-MR)"
                if (
                    spec
                    and c.get("normal")
                    and len(nums) >= 25
                    and all(chart["control"][0] <= v <= chart["control"][2] for v in nums)
                    and max(mr) <= 3.267 * mean(mr)
                ):
                    fromspec = {}
                    if "USL" in spec:
                        fromspec["Cpu"] = (spec["USL"] - mean(ordered)) / (3 * sigma)
                    if "LSL" in spec:
                        fromspec["Cpl"] = (mean(ordered) - spec["LSL"]) / (3 * sigma)
                    for k, v in fromspec.items():
                        add(k, v)
                    if len(fromspec) == 2:
                        add("Cp", (spec["USL"] - spec["LSL"]) / (6 * sigma))
                        add("Cpk", min(fromspec.values()))
                    add("공정 내 σ · MR̄/1.128", sigma)
        elif c.get("subgroup") and c.get("stable") and eligible:
            # Tabulated Shewhart constants for equal-size rational subgroups (2..10).
            constants = {
                2: (1.880, 3.267, 1.128),
                3: (1.023, 2.574, 1.693),
                4: (0.729, 2.282, 2.059),
                5: (0.577, 2.114, 2.326),
                6: (0.483, 2.004, 2.534),
                7: (0.419, 1.924, 2.704),
                8: (0.373, 1.864, 2.847),
                9: (0.337, 1.816, 2.970),
                10: (0.308, 1.777, 3.078),
            }
            sizes = {len(v) for v in groups.values()}
            if len(sizes) == 1 and next(iter(sizes)) in constants and len(groups) >= 2:
                A, D, d2 = constants[next(iter(sizes))]
                ss = sorted(groups)
                centers = [mean(groups[k]) for k in ss]
                ranges = [max(groups[k]) - min(groups[k]) for k in ss]
                rb = mean(ranges)
                center = mean(centers)
                if rb > 0:
                    chart.update(
                        sub_x=ss,
                        sub_y=centers,
                        ranges=ranges,
                        r_ucl=D * rb,
                        control=[center - A * rb, center, center + A * rb],
                    )
                    method = "합리적 부분군 X̄-R"
                    sig = rb / d2
                    d3 = {7: 0.076, 8: 0.136, 9: 0.184, 10: 0.223}.get(next(iter(sizes)), 0)
                    chart["r_lcl"] = d3 * rb
                    if (
                        c.get("normal")
                        and len(ss) >= 25
                        and all(abs(v - center) <= A * rb for v in centers)
                        and all(d3 * rb <= v <= D * rb for v in ranges)
                    ):
                        caps = []
                        for name, k, sgn in [("Cpu", "USL", 1), ("Cpl", "LSL", -1)]:
                            if k in spec:
                                value = sgn * (spec[k] - center) / (3 * sig)
                                caps.append(value)
                                add(name, value)
                        if len(caps) == 2:
                            add("Cp", (spec["USL"] - spec["LSL"]) / (6 * sig))
                            add("Cpk", min(caps))
            else:
                notes.append("부분군 크기·개수를 확인하세요. 런차트만 제공합니다.")
    if spec and not any(k in ("Cp", "Cpu", "Cpl") for k, v in metrics):
        notes.append(
            "공정능력 보류 · 시간순 독립 관측, 공정 안정성·분포 확인, 충분한 범위와 공정 내 산포가 필요합니다."
        )
    if pval is not None and not math.isfinite(pval):
        pval = None
    if mode in (GROUP, PAIR, CORR) and pval is None:
        notes.append("p값을 보고할 근거가 부족합니다. 독립 시료와 반복 구조를 확인하세요.")
    if mode == PAIR and chart["pairs"] and len(chart["pairs"]) < 5:
        notes.append("완전한 쌍이 적습니다. 신뢰구간과 각 쌍의 차이를 함께 확인하세요.")
    if mode == PAIR and not chart["pairs"]:
        notes.append("확인된 완전한 쌍이 없습니다. 두 그룹에서 같은 시료 키를 사용하세요.")
    if mode == MAP:
        method = "실측 좌표별 분포 · 보간 없음"
    if len(nums) > 0 and len(nums) < 5:
        notes.append("소표본입니다. 개별 관측값과 효과 크기를 우선 확인하세요.")
    if effect is not None:
        add("효과 · " + method, effect)
    if pval is not None:
        add("p값", pval)
    if ci is not None:
        add("95% 신뢰구간", " ~ ".join(fmt(v) for v in ci))
    if mode in (GROUP, PAIR) and len(chart.get("names", [])) == 2:
        a, b = chart["names"]
        if mode == PAIR:
            ds = (
                [v - u for u, v in chart["pairs"] if lower <= v <= upper and lower <= u <= upper]
                if lower is not None
                else []
            )
            sensitive = mean(ds) if ds else None
        else:
            clean = [[v for v in groups[g] if lower <= v <= upper] for g in (a, b)]
            sensitive = mean(clean[1]) - mean(clean[0]) if all(clean) else None
        add("IQR 표시점 제외 후 비교 차이", sensitive)
    if mode == CORR and effect is not None:
        clean = [(xv, yv) for xv, yv, _ in chart["points"] if lower <= yv <= upper]
        if len(clean) >= 3 and all(len(set(z)) > 1 for z in zip(*clean)):
            fn = stats.pearsonr if method == "Pearson" else stats.spearmanr
            add("Y 이상치 제외 후 상관계수", float(fn(*zip(*clean)).statistic))
    if mode == MATRIX and not eligible:
        notes.append("독립성 미확정 · 상관 행렬은 기술 요약입니다.")
    trace = [[o, h, b, next(iter(cols_units[h])), " / ".join(k)] for a, b, k, l, p, o, h in raw]
    if mode == CROSS:
        trace = [
            [o, y, r[y], "", r[x]]
            for r, o in rows
            if r.get(x) and r.get(y) and (not uid or all(r.get(k) for k in (uid, lot) if k))
        ]
    # what was tested, on what: the report words the result from this, never from a guess
    kind = ("순위·분포" if "Kruskal" in method or "Mann" in method or "Spearman" in method
            else "평균" if any(w in method for w in ("Welch", "ANOVA", "대응 t")) else
            "상관" if mode == CORR else "")
    if infer is not None:      # the final wording is checked before it is shown or saved
        judged = infer.get("pairs") or [infer]
        # generated wording only: condition names (user input) are replaced by placeholders
        text = " ".join(inf.sentence(f"쌍{k}", x) for k, x in enumerate(judged, 1) if x.get("effect") is not None)
        problems = inf.guard(text, judged, family=len(judged), corrected=True)
        if problems:
            infer["lint"] = problems
            if infer.get("pairs"):
                infer["summary"] = inf.summarize(infer["pairs"], unit=infer.get("unit", ""))
                infer["state"] = infer["summary"]["state"]
            notes.append("결론 문구 검사에서 문제가 있어 확정 판정을 내지 않음: " + " · ".join(problems))
    test = dict(name=method, compares=kind, unit=assigned, n_units=(sum(map(len, groups.values()))
                if mode == GROUP and groups else None), p=pval, delta=delta, delta_note=delta_note,
                paired=mode == PAIR, version=inf.VERSION, delta_confirmed=delta_note == "사용자 지정",
                design=dict(independent=bool(eligible), unit=assigned, paired=mode == PAIR,
                            complete_pairs=len(chart.get("pairs") or []) if mode == PAIR else None,
                            incomplete=(infer or {}).get("design", {}).get("incomplete", []) if mode == PAIR else []),
                state=(infer or {}).get("state") or ("설계 미확정 (기술통계만)" if not eligible else "보류"))
    if infer is not None:
        test.update(method=infer.get("method"), reason=infer.get("reason"), estimate=infer.get("estimate"),
                    ci95=infer.get("ci95"), ci90=infer.get("ci90"), verdict=infer.get("verdict"),
                    p_adj=infer.get("p_adj"), test_kind=infer.get("test_kind", ""),
                    correction=infer.get("correction") or ("없음 (비교 1개)" if mode in (GROUP, PAIR) else ""),
                    family=infer.get("family", ""), bootstrap=infer.get("bootstrap"), pairs=infer.get("pairs"),
                    diagnostics=infer.get("diagnostics"), summary=infer.get("summary"),
                    correction_name=infer.get("correction_name", ""))
        if infer.get("method") and ("만-휘트니" in infer["method"] or "윌콕슨" in infer["method"] or "Kruskal" in infer["method"]):
            test["compares"] = "순위·분포"
        elif infer.get("method"):
            test["compares"] = "평균"
    if mode in (GROUP, PAIR) and test.get("compares") == "순위·분포" and infer and infer.get("estimate"):
        kind = "순위·분포"
    return dict(
        test=test,
        trace=trace,
        metrics=metrics,
        tables=tables,
        chart=chart,
        method=method,
        notes=list(dict.fromkeys(notes)),
        log=log,
        excluded=dict(excluded),
        config=c,
        source=t.source,
        effect=effect,
        p=pval,
        ci=ci,
    )
