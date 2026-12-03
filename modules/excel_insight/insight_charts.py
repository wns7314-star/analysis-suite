"""Charts for findings: one PNG per finding, used on screen and in every report."""
from __future__ import annotations

import io
import math
import threading

from matplotlib import font_manager, rc_context
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from matplotlib.ticker import FuncFormatter, MaxNLocator

RED = "#A50034"
BLUE = "#2F6DB5"
GRAY = "#A7B0BA"
INK = "#2B2B2B"
GRID = "#E6E9ED"
PALETTE = [RED, BLUE, "#3C8D5A", "#E08A00", "#6B4FA3", "#5F6B76", "#C2185B", "#00897B"]
_lock = threading.Lock()


KOREAN = ("Malgun Gothic", "맑은 고딕", "Noto Sans CJK KR", "Noto Sans CJK JP", "Noto Sans KR", "NanumGothic",
          "AppleGothic")
FONT_FILES = ("C:/Windows/Fonts/malgun.ttf", "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
              "/usr/share/fonts/truetype/nanum/NanumGothic.ttf", "/System/Library/Fonts/AppleSDGothicNeo.ttc")
_chosen = None


def _font():
    """A font with Korean glyphs; registers a known font file when the cache lacks one."""
    global _chosen
    if _chosen:
        return _chosen
    families = {f.name for f in font_manager.fontManager.ttflist}
    found = next((f for f in KOREAN if f in families), None)
    if not found:
        for path in FONT_FILES:
            try:
                font_manager.fontManager.addfont(path)
                found = font_manager.FontProperties(fname=path).get_name()
                break
            except (OSError, RuntimeError, ValueError):
                continue
    _chosen = found or "DejaVu Sans"
    return _chosen


def _num(v, unit=""):
    if v is None:
        return ""
    a = abs(v)
    if a >= 1e6:
        text = f"{v / 1e6:,.1f}백만" if unit not in ("", "%") else f"{v:,.0f}"
    elif a >= 100:
        text = f"{v:,.0f}"
    elif a >= 10:
        text = f"{v:,.1f}"
    else:
        text = f"{v:,.2f}"
    if "." in text and not text.endswith("백만"):
        text = text.rstrip("0").rstrip(".")
    return text + ("%" if unit == "%" else "")


def _axis(ax, unit):
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: _num(v, unit)))
    ax.grid(axis="y", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    ax.spines["left"].set_color("#C9CED4")
    ax.spines["bottom"].set_color("#C9CED4")


def render(chart, size=(7.6, 3.7), dpi=110):
    """PNG bytes for a finding's chart spec."""
    if not chart:
        return None
    with _lock, rc_context({"font.family": _font(), "font.size": 9, "axes.unicode_minus": False,
                            "axes.edgecolor": "#C9CED4", "text.color": INK, "axes.labelcolor": INK,
                            "xtick.color": "#4A5561", "ytick.color": "#4A5561"}):
        fig = Figure(figsize=size, dpi=dpi, layout="constrained")
        ax = fig.subplots()
        kind = chart["type"]
        unit = chart.get("unit", "")
        if kind == "line":
            x = chart["x"]
            idx = list(range(len(x)))
            for n, (name, values) in enumerate(chart["series"].items()):
                pts = [(i, v) for i, v in zip(idx, values) if v is not None]
                is_total = name.startswith("전체")
                color = "#2B2B2B" if is_total and len(chart["series"]) > 1 else PALETTE[n % len(PALETTE)]
                ax.plot([p[0] for p in pts], [p[1] for p in pts], marker="o", markersize=3.5,
                        linewidth=2.2 if is_total or len(chart["series"]) == 1 else 1.6,
                        linestyle="--" if is_total and len(chart["series"]) > 1 else "-", color=color, label=name)
                if len(chart["series"]) == 1 and pts:
                    ax.annotate(_num(pts[-1][1], unit), pts[-1], textcoords="offset points", xytext=(0, 7),
                                ha="center", fontsize=8.5, color=color, fontweight="bold")
            if chart.get("partial"):
                ax.axvspan(len(x) - 1.5, len(x) - 0.5, color="#F1F1F1", zorder=0)
                ax.text(len(x) - 1, ax.get_ylim()[1], "일부 기간", ha="center", va="top", fontsize=8, color="#7A848E")
            step = max(1, math.ceil(len(x) / 12))
            ax.set_xticks(idx[::step])
            ax.set_xticklabels(x[::step], rotation=0 if len(x) <= 8 else 30, ha="center" if len(x) <= 8 else "right")
            ax.set_ylabel(chart.get("ylabel", ""))
            if len(chart["series"]) > 1:
                ax.legend(fontsize=8, frameon=False, ncols=min(4, len(chart["series"])), loc="upper left",
                          bbox_to_anchor=(0, 1.16))
            _axis(ax, unit)
        elif kind in ("bar", "pareto"):
            labels, values = chart["labels"], chart["values"]
            n = len(labels)
            colors = [GRAY] * n
            if chart.get("colors"):
                colors = [RED if c == "red" else GRAY for c in chart["colors"]]
            elif chart.get("highlight"):
                hi, lo = chart["highlight"]
                colors[hi] = RED
                if n > 2:
                    colors[lo] = BLUE
            elif n:
                colors[0] = RED
                if n > 2 and kind == "bar" and chart.get("mean") is not None:
                    colors[-1] = BLUE
            bars = ax.bar(range(n), values, color=colors, width=0.62)
            for rect, v in zip(bars, values):
                ax.annotate(_num(v, unit), (rect.get_x() + rect.get_width() / 2, rect.get_height()),
                            textcoords="offset points", xytext=(0, 3), ha="center", fontsize=8)
            ax.set_xticks(range(n))
            ax.set_xticklabels(labels, rotation=0 if n <= 6 and max(len(str(s)) for s in labels) <= 8 else 30,
                               ha="center" if n <= 6 else "right")
            if chart.get("mean") is not None:
                ax.axhline(chart["mean"], color="#5F6B76", linestyle="--", linewidth=1)
                ax.text(n - 0.5, chart["mean"], f" 전체 평균 {_num(chart['mean'], unit)}", va="bottom", ha="right",
                        fontsize=8, color="#5F6B76")
            if chart.get("target") is not None:
                ax.axhline(chart["target"], color=RED, linestyle="--", linewidth=1.2, zorder=3)
                ax.text(n - 0.5, chart["target"], f"{chart.get('target_label', '목표')} ", va="bottom", ha="right",
                        fontsize=8.5, color=RED, fontweight="bold", zorder=4,
                        bbox=dict(facecolor="white", edgecolor="none", pad=1.5, alpha=0.9))
                top = max(max(values, default=0), chart["target"])
                ax.set_ylim(top=top * 1.12 if top > 0 else None)
            ax.set_ylabel(chart.get("ylabel", ""))
            _axis(ax, unit)
            if kind == "pareto":
                ax2 = ax.twinx()
                cum, run = [], 0
                for s in chart["share"]:
                    run += s
                    cum.append(run)
                ax2.plot(range(n), cum, color="#2B2B2B", marker="o", markersize=3, linewidth=1.4)
                ax2.axhline(80, color="#7A848E", linestyle=":", linewidth=1)
                ax2.set_ylim(0, 105)
                ax2.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:.0f}%"))
                ax2.set_ylabel("누적 비중")
                for side in ("top",):
                    ax2.spines[side].set_visible(False)
        elif kind == "hist":
            values = chart["values"]
            bins = min(40, max(8, int(math.sqrt(len(values)))))
            ax.hist(values, bins=bins, color=GRAY, edgecolor="white")
            if chart.get("lo") is not None:
                ax.axvspan(chart["lo"], chart["hi"], color="#E8F0FA", zorder=0, label="보통 범위(가운데 50%)")
            for v in chart.get("marks", []):
                ax.axvline(v, color=RED, linewidth=1.4)
            if chart.get("marks"):
                ax.plot([], [], color=RED, label="크게 벗어난 값")
            ax.legend(fontsize=8, frameon=False)
            ax.set_xlabel(chart.get("ylabel", "") + (f" ({unit})" if unit else ""))
            ax.set_ylabel("행 수")
            ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _: _num(v, unit)))
            ax.yaxis.set_major_locator(MaxNLocator(integer=True))
            _axis(ax, "")
        elif kind == "scatter":
            ax.scatter(chart["x"], chart["y"], s=12, color=BLUE, alpha=0.55, edgecolors="none")
            ax.set_xlabel(chart.get("xlabel", ""))
            ax.set_ylabel(chart.get("ylabel", ""))
            _axis(ax, "")
            ax.grid(axis="x", color=GRID, linewidth=0.8)
        elif kind == "heatmap":
            matrix = [[(v if v is not None else float("nan")) for v in row] for row in chart["matrix"]]
            im = ax.imshow(matrix, cmap="Reds", aspect="auto")
            ax.set_xticks(range(len(chart["cols"])))
            ax.set_xticklabels(chart["cols"], rotation=0 if len(chart["cols"]) <= 6 else 30,
                               ha="center" if len(chart["cols"]) <= 6 else "right")
            ax.set_yticks(range(len(chart["rows"])))
            ax.set_yticklabels(chart["rows"])
            finite = [v for row in matrix for v in row if v == v]
            top = max(finite) if finite else 0
            for i, row in enumerate(matrix):
                for j, v in enumerate(row):
                    if v == v:
                        ax.text(j, i, _num(v, unit), ha="center", va="center", fontsize=8,
                                color="white" if top and v > top * 0.6 else INK)
            ax.set_xlabel(chart.get("xlabel", ""))
            ax.set_ylabel(chart.get("ylabel", ""))
            fig.colorbar(im, ax=ax, shrink=0.8, format=FuncFormatter(lambda v, _: _num(v, unit)))
        buffer = io.BytesIO()
        FigureCanvasAgg(fig).print_png(buffer)
        return buffer.getvalue()
