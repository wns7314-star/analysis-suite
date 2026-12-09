"""One plotted figure is used both on screen and in the self-contained report."""

import io
import math
import threading
from collections import defaultdict
import numpy as np
from scipy import stats
from matplotlib import rc_context, font_manager
from matplotlib.figure import Figure
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.ticker import MaxNLocator
from data_stats import DIST, GROUP, PAIR, CORR, CROSS, MATRIX, TIME, MAP, fmt

TYPES = {
    DIST: ["히스토그램", "점 분포", "밀도(KDE)"],
    GROUP: ["상자그림", "원자료 점", "바이올린"],
    PAIR: ["대응선", "쌍별 차이"],
    CORR: ["산점도", "회귀선과 평균 95% 구간"],
    TIME: ["런차트"],
    MAP: ["좌표 분포"],
    CROSS: ["누적 비율", "교차 히트맵"],
    MATRIX: ["상관 히트맵", "페어플롯"],
}
WHY = {
    DIST: "측정값의 중심과 퍼짐을 확인합니다.",
    GROUP: "조건별 분포와 개별 관측값을 비교합니다.",
    PAIR: "같은 시료 안에서의 변화를 확인합니다.",
    CORR: "두 연속 변수의 관계와 흩어짐을 확인합니다.",
    TIME: "취득 순서에 따른 변화를 확인합니다.",
    MAP: "미측정 위치를 비운 채 실측 좌표를 비교합니다.",
    CROSS: "조건 안에서 각 범주의 비율과 분모를 확인합니다.",
    MATRIX: "변수쌍별 유효 관측으로 상관을 비교합니다.",
}


def choices(r):
    c = r["chart"]
    m = c["mode"]
    types = list(TYPES[m])
    if m == DIST and (len(c["points"]) < 5 or len({p[1] for p in c["points"]}) < 2):
        types.remove("밀도(KDE)")
    if m == GROUP and any(len(v) < 5 or len(set(v)) < 2 for v in c["groups"].values()):
        types.remove("바이올린")
    if m == CORR and (r["method"] != "Pearson" or r["p"] is None or len(c["points"]) < 4):
        types = types[:1]
    if m == TIME and c.get("control"):
        types.insert(0, "I-MR" if "mr" in c else "X̄-R")
    if m == MATRIX and len(c["columns"]) > 5:
        types = types[:1]
    return types


_plot_lock = threading.Lock()


def render(r, kind):
    with _plot_lock:
        return _render(r, kind)


def _render(r, kind):
    c = r["chart"]
    m = c["mode"]
    pts = c["points"]
    ys = [p[1] for p in pts]
    families = {f.name for f in font_manager.fontManager.ttflist}
    font = next(
        (
            f
            for f in ("Malgun Gothic", "Noto Sans CJK KR", "Noto Sans CJK JP", "NanumGothic")
            if f in families
        ),
        "DejaVu Sans",
    )
    with rc_context({"font.family": font, "font.size": 9, "axes.unicode_minus": False}):
        fig = Figure(figsize=(7.5, 3.25), dpi=100, layout="constrained")
        ax = fig.subplots()
        teal = "#19796b"
        blue = "#3063a3"

        def scatter(x, y):
            ax.scatter(x, y, s=18, color=teal, alpha=0.75)

        from data_input import heading_unit

        yname = c["y"]
        if c["unit"] and heading_unit(yname):
            yname = yname[: max(yname.rfind("("), yname.rfind("["))].rstrip()

        def axis_name(k):
            u = c.get("axis_units", {}).get(k)
            if not u:
                return k
            label = k[: max(k.rfind("("), k.rfind("["))].strip() if heading_unit(k) else k
            return label + " (" + u + ")"

        ax.set_ylabel(yname + (" (" + c["unit"] + ")" if c["unit"] else ""))
        ax.set_xlabel(axis_name(c["x"]))
        if m == DIST:
            ax.set_xlabel(ax.get_ylabel())
            ax.set_ylabel("관측 수")
            if kind == "점 분포":
                scatter(ys, np.arange(len(ys)))
                ax.set_ylabel("관측 순번")
            else:
                kde = kind == "밀도(KDE)"
                ax.hist(
                    ys,
                    bins=min(30, max(1, math.ceil(math.sqrt(len(ys))))),
                    color=teal,
                    alpha=0.7,
                    density=kde,
                )
                if kde:
                    xx = np.linspace(min(ys), max(ys), 150)
                    ax.plot(xx, stats.gaussian_kde(ys)(xx), color=blue)
                    ax.set_ylabel("밀도")
        elif m == GROUP:
            names = c["names"]
            vs = [c["groups"][k] for k in names]
            if kind == "상자그림":
                ax.boxplot(vs, showfliers=False)
            if kind == "바이올린":
                ax.violinplot(vs, showmeans=True)
            for j, v in enumerate(vs, 1):
                scatter(j + np.random.default_rng(j).uniform(-0.12, 0.12, len(v)), v)
                if len(v) >= 2:   # mean (with its 95% CI only when the rows are independent units), and the median
                    mv = float(np.mean(v))
                    h = float(stats.t.ppf(0.975, len(v) - 1) * np.std(v, ddof=1) / math.sqrt(len(v)))
                    if c.get("independent", True) and math.isfinite(h) and h > 0:
                        ax.errorbar(j + 0.28, mv, yerr=h, fmt="o", color=blue, ms=4, capsize=4, zorder=5)
                    else:
                        ax.plot(j + 0.28, mv, "o", color=blue, ms=4, zorder=5)
                    ax.hlines(float(np.median(v)), j + 0.2, j + 0.36, color=blue, linestyles="dashed", zorder=5)
            ax.set_xticks(range(1, len(vs) + 1), names, rotation=20)
        elif m == PAIR:
            for i, (a, b) in enumerate(c["pairs"], 1):
                if kind == "대응선":
                    ax.plot([0, 1], [a, b], "o-", alpha=0.55, color=teal)
                else:
                    scatter([i], [b - a])
            if kind == "대응선":
                ax.set_xticks([0, 1], c["names"])
            else:
                ax.axhline(0, color=blue)
                ci = (r.get("test") or {}).get("ci95")
                if ci and r.get("effect") is not None and c.get("independent", True):   # estimate + 95% CI over the pairs
                    ax.axhline(r["effect"], color="#b85038", linewidth=1.4)
                    ax.axhspan(ci[0], ci[1], color="#b85038", alpha=0.12)
                d = (r.get("test") or {}).get("delta")
                if d:
                    for sgn in (-1, 1):
                        ax.axhline(sgn * d, color="#7a8794", linestyle=":", linewidth=1)
                ax.set_xlabel("완전한 쌍 순번")
                ax.set_ylabel("쌍별 차이 " + c["unit"])
        elif m == CORR:
            xs = np.array([p[0] for p in pts])
            scatter(xs, ys)
            if kind.startswith("회귀"):
                fit = stats.linregress(xs, ys)
                xx = np.linspace(min(xs), max(xs), 100)
                yy = fit.intercept + fit.slope * xx
                se = np.sqrt(
                    np.sum((np.array(ys) - fit.intercept - fit.slope * xs) ** 2) / (len(xs) - 2)
                )
                band = (
                    stats.t.ppf(0.975, len(xs) - 2)
                    * se
                    * np.sqrt(1 / len(xs) + (xx - xs.mean()) ** 2 / np.sum((xs - xs.mean()) ** 2))
                )
                ax.plot(xx, yy, color=blue)
                if c.get("independent", True):   # an inferential band only over independent units
                    ax.fill_between(xx, yy - band, yy + band, color=blue, alpha=0.12)
        elif m == TIME:
            xx = [p[0] for p in pts]
            yy = ys
            if kind == "X̄-R":
                xx, yy = c["sub_x"], c["sub_y"]
            if c.get("dates"):
                from datetime import datetime, timezone

                xx = [datetime.fromtimestamp(v, timezone.utc) for v in xx]
                fig.autofmt_xdate()
            ax.plot(xx, yy, "o-", color=teal, markersize=3)
            if kind in ("I-MR", "X̄-R"):
                for v in c["control"]:
                    ax.axhline(v, color=blue, linestyle=":")
                ax2 = ax.inset_axes([0.62, 0.64, 0.33, 0.29])
                move = c.get("mr", c.get("ranges", []))
                ax2.plot(move, color=teal)
                ax2.axhline(c.get("r_lcl", 0), color=blue, linestyle=":")
                ax2.axhline(c["r_ucl"], color=blue, linestyle=":")
                ax2.set_title("MR" if kind == "I-MR" else "R", fontsize=8)
        elif m == MAP:
            nodes = defaultdict(list)
            for a, b, p in pts:
                nodes[a, p].append(b)
            color = ax.scatter(
                [k[0] for k in nodes],
                [k[1] for k in nodes],
                c=[np.mean(v) for v in nodes.values()],
                cmap="viridis",
                s=75,
                vmin=c["color_range"][0],
                vmax=c["color_range"][1],
            )
            fig.colorbar(color, ax=ax, label=ax.get_ylabel())
            ax.set_ylabel(axis_name(r["config"]["ycoord"]))
            ax.set_aspect("equal", adjustable="datalim")
            if r["config"].get("invert"):
                ax.invert_yaxis()
        elif m == CROSS:
            xs = list(dict.fromkeys(p[0] for p in c["cross"]))
            cats = list(dict.fromkeys(p[1] for p in c["cross"]))
            matrix = np.zeros((len(xs), len(cats)))
            for a, b, n in c["cross"]:
                matrix[xs.index(a), cats.index(b)] = n
            if kind == "누적 비율":
                base = np.zeros(len(xs))
                for cat, v in zip(cats, (matrix / matrix.sum(axis=1)[:, None] * 100).T):
                    ax.bar(range(len(xs)), v, bottom=base, label=cat)
                    base += v
                ax.set_xticks(
                    range(len(xs)),
                    [str(a) + "\nn=" + fmt(int(n)) for a, n in zip(xs, matrix.sum(axis=1))],
                )
                ax.legend(fontsize=7)
                ax.set_ylabel("%")
            else:
                fig.colorbar(ax.imshow(matrix, aspect="auto"), ax=ax, label="건수")
                ax.set_yticks(range(len(xs)), xs)
                ax.set_xticks(range(len(cats)), cats)
        elif m == MATRIX:
            names = c["columns"]
            n = len(names)
            if kind == "페어플롯":
                fig.clear()
                axes = fig.subplots(n, n, squeeze=False)
                arr = np.array(c["matrix_rows"], dtype=float)
                for i, row in enumerate(axes):
                    for j, p in enumerate(row):
                        if i == j:
                            p.hist(arr[np.isfinite(arr[:, i]), i], bins=8, color=teal)
                        else:
                            p.scatter(arr[:, j], arr[:, i], s=4, color=teal)
                        if i == n - 1:
                            p.set_xlabel(names[j], fontsize=7)
                        if j == 0:
                            p.set_ylabel(names[i], fontsize=7)
            else:
                arr = np.array([[v for v, k in row] for row in c["matrix"]], dtype=float)
                fig.colorbar(ax.imshow(arr, vmin=-1, vmax=1, cmap="coolwarm"), ax=ax)
                ax.set_xticks(range(n), names, rotation=25)
                ax.set_yticks(range(n), names)
                if n <= 12:
                    for i, row in enumerate(c["matrix"]):
                        for j, (v, k) in enumerate(row):
                            ax.text(
                                j,
                                i,
                                ("—" if v is None else f"{v:.2f}") + f"\nn={k}",
                                ha="center",
                                va="center",
                                fontsize=7,
                            )
        if m in (DIST, GROUP, PAIR, CORR, TIME) and kind not in ("쌍별 차이", "X̄-R"):
            for k, v in c["spec"].items():
                (ax.axvline if m == DIST else ax.axhline)(v, color="#b85038", linestyle="--", label=k)
            if c["spec"]:
                ax.legend(fontsize=7)
        fig.text(
            0.99,
            0.005,
            "필터 · "
            + (", ".join(k + "=" + v for k, v in r["config"].get("filters", {}).items()) or "전체"),
            ha="right",
            fontsize=7,
        )
        sample = f"유효 측정값 {c['n']}개"
        if m == PAIR:
            sample += f" · 완전한 쌍 {len(c['pairs'])}개"
        elif m == CORR and r['effect'] is not None:
            sample += f" · {r['method']} {fmt(r['effect'])} · p={fmt(r['p'])}"
        elif m == GROUP and r['p'] is not None:
            t2 = r.get("test") or {}
            ci = t2.get("ci95")
            sample += f" · {len(c['names'])}개 조건" + (
                f" · 차이 {fmt(r['effect'])} [{fmt(ci[0])}, {fmt(ci[1])}]" if ci and r.get("effect") is not None else "") + (
                f" · Δ ±{fmt(t2['delta'])} · {t2.get('verdict', '')}" if t2.get("delta") and t2.get("verdict") else "") + (
                f" · p={fmt(r['p'])}")
        if not c.get("independent", True) and m in (GROUP, PAIR, CORR):
            sample += " · 독립 단위 미확정: 신뢰구간 없음"
        fig.suptitle(f"{kind}  ·  {sample}", fontsize=11)
        out = io.BytesIO()
        FigureCanvasAgg(fig).print_png(out)
        return out.getvalue()
