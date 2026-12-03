"""What the user tells 데이터 리포트 about the data (분석 조건).

Automatic structure reading can be wrong, so the user can state:
  - the report title and purpose,
  - which rows to analyse (conditions: only these lines, exclude test lots, a date range),
  - the header row, the kind and the 합계/평균 of each column,
  - which date column, which measures and which groupings matter,
  - which direction is good (불량률: 낮을수록 좋음) and a target (1.5% 이하).
Everything here is optional; empty means "decide automatically".
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

AUTO, NONE = "", "사용 안 함"
IN, OUT, AT_LEAST, AT_MOST, BETWEEN = "포함", "제외", "이상", "이하", "기간"
HIGH_GOOD, LOW_GOOD = "높을수록 좋음", "낮을수록 좋음"
OPS_TEXT = (IN, OUT)
OPS_NUMBER = (AT_LEAST, AT_MOST)
OPS_DATE = (BETWEEN,)
TARGET_OPS = (AT_MOST, AT_LEAST)


@dataclass
class Guide:
    title: str = ""               # report title (default: file name)
    purpose: str = ""             # 보고 목적 line
    header_row: int = 0           # 1-based, 0 = automatic
    kinds: dict = field(default_factory=dict)      # column -> kind
    agg: dict = field(default_factory=dict)        # column -> 합계 / 평균
    time: str = AUTO              # date column, AUTO or NONE
    measures: list = field(default_factory=list)   # focus numbers, [] = automatic
    categories: list = field(default_factory=list)  # groupings to compare, [] = automatic
    filters: list = field(default_factory=list)    # [{"col", "op", "values"}]
    better: dict = field(default_factory=dict)     # column -> HIGH_GOOD / LOW_GOOD
    targets: dict = field(default_factory=dict)    # column -> {"op": 이하/이상, "value": float}

    # ------------------------------------------------------------ storage
    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, data):
        data = data or {}
        if data and all(isinstance(v, str) for v in data.values()) and "kinds" not in data:
            return cls(kinds=dict(data))  # settings saved before 분석 조건 existed: {column: kind}
        known = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
        g = cls(**known)
        g.header_row = int(g.header_row or 0)
        g.filters = [f for f in g.filters if isinstance(f, dict) and f.get("col") and f.get("op")]
        g.targets = {k: v for k, v in g.targets.items()
                     if isinstance(v, dict) and v.get("op") in TARGET_OPS and isinstance(v.get("value"), (int, float))}
        return g

    def copy(self):
        return Guide.from_dict(self.to_dict())

    # ------------------------------------------------------------ text
    @property
    def empty(self):
        return self == Guide()

    def count(self):
        """How many things the user set (for the button label)."""
        return sum([bool(self.title), bool(self.purpose), bool(self.header_row), len(self.kinds), len(self.agg),
                    self.time != AUTO, bool(self.measures), bool(self.categories), len(self.filters),
                    len(self.better), len(self.targets)])

    def describe(self):
        """Plain lines for the screen and the reports."""
        lines = []
        for f in self.filters:
            lines.append("대상 · " + filter_text(f))
        if self.time == NONE:
            lines.append("날짜 · 기간별 추이는 보지 않음")
        elif self.time:
            lines.append(f"날짜 · ‘{self.time}’ 기준")
        if self.measures:
            lines.append("중점 지표 · " + ", ".join(self.measures))
        if self.categories:
            lines.append("비교 기준 · " + ", ".join(self.categories))
        for col, way in self.better.items():
            lines.append(f"판단 방향 · {col}: {way}")
        for col, t in self.targets.items():
            lines.append(f"목표 · {col} {number(t['value'])} {t['op']}")
        if self.header_row:
            lines.append(f"머리글 · {self.header_row}행")
        for col, kind in self.kinds.items():
            lines.append(f"열 종류 · {col}: {kind}")
        for col, how in self.agg.items():
            lines.append(f"묶는 방법 · {col}: {how}")
        return lines


def number(v):
    return f"{v:,.0f}" if float(v).is_integer() else f"{v:,.4g}"


def filter_text(f):
    col, op, values = f["col"], f["op"], [str(v) for v in f.get("values", []) if str(v).strip()]
    if op == BETWEEN:
        start, end = (values + ["", ""])[:2]
        return f"‘{col}’ {start or '처음'} ~ {end or '끝'}"
    if op in OPS_NUMBER:
        return f"‘{col}’ {values[0] if values else ''} {op}"
    return f"‘{col}’이(가) {', '.join(values)}{'인 행만' if op == IN else '인 행 제외'}"
