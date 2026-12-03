"""분석 조건 window: the user tells 데이터 리포트 what the data is and what to look at.

Four tabs, everything optional:
  보고서       title and purpose shown on the reports
  분석 대상    conditions that choose the rows (only line A·B, exclude test lots, from July)
  지표·목표    which numbers matter, 합계/평균, which direction is good, a target value
  기준·구조    date column, groupings to compare, header row
"""
from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk

from suite import theme

import insight_data as data
from insight_guide import (AT_LEAST, AT_MOST, AUTO, BETWEEN, HIGH_GOOD, IN, LOW_GOOD, NONE, OPS_DATE, OPS_NUMBER,
                           OPS_TEXT, OUT, TARGET_OPS, Guide, filter_text)

AUTO_LABEL = "자동"
NO_TARGET = "없음"


def ops_for(col):
    if col.kind == data.DATE:
        return OPS_DATE
    if col.kind in (data.NUMBER, data.RATE):
        return OPS_NUMBER + OPS_TEXT
    return OPS_TEXT


class Scroll(ttk.Frame):
    """A frame whose content scrolls when there are many columns."""

    def __init__(self, parent, height=300):
        super().__init__(parent)
        self.canvas = tk.Canvas(self, highlightthickness=0, height=height, bg=theme.PAPER)
        bar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.inner = tk.Frame(self.canvas, bg=theme.PAPER)
        self.inner.bind("<Configure>", lambda _: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.canvas.configure(yscrollcommand=bar.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        bar.pack(side="right", fill="y")


class GuideDialog:
    """Modal window.  self.result is the new Guide, or None when cancelled."""

    def __init__(self, parent, dataset, guide):
        self.ds = dataset
        self.guide = guide.copy()
        self.result = None
        top = tk.Toplevel(parent)
        self.top = top
        top.title("분석 조건 — 데이터 리포트")
        top.transient(parent.winfo_toplevel())
        top.geometry("900x640")
        top.minsize(760, 520)
        top.configure(bg=theme.BG)
        family = theme.font_family(top)
        head = ttk.Frame(top, padding=(16, 12, 16, 4))
        head.pack(fill="x")
        ttk.Label(head, text="분석 조건 알려주기", font=(family, 14, "bold")).pack(anchor="w")
        ttk.Label(head, foreground=theme.MUTED, wraplength=840, justify="left",
                  text="자동 판단이 틀릴 수 있는 부분을 직접 정해 주세요. 비워 둔 항목은 자동으로 판단합니다. "
                       "정한 조건은 같은 파일·시트를 다시 열 때 그대로 적용되고, 보고서의 ‘분석 조건’에도 적힙니다.").pack(anchor="w")
        foot = ttk.Frame(top, padding=(16, 4, 16, 12))
        foot.pack(fill="x", side="bottom")  # packed first so the buttons always stay visible
        self.tabs = ttk.Notebook(top)
        self.tabs.pack(fill="both", expand=True, padx=16, pady=8)
        self._report_tab()
        self._filter_tab()
        self._measure_tab()
        self._basis_tab()
        ttk.Button(foot, text="모두 자동으로 되돌리기", command=self.reset).pack(side="left")
        ttk.Button(foot, text="적용하고 다시 분석", style="Primary.TButton", command=self.apply).pack(side="right")
        ttk.Button(foot, text="취소", command=top.destroy).pack(side="right", padx=(0, 8))
        top.bind("<Escape>", lambda _: top.destroy())

    def show(self):
        self.top.grab_set()
        self.top.wait_window()
        return self.result

    # ------------------------------------------------------------ tab 1
    def _report_tab(self):
        tab = ttk.Frame(self.tabs, padding=14)
        self.tabs.add(tab, text="보고서")
        ttk.Label(tab, text="보고서 제목").grid(row=0, column=0, sticky="w", pady=4)
        self.title = tk.StringVar(tab, self.guide.title)
        ttk.Entry(tab, textvariable=self.title, width=70).grid(row=0, column=1, sticky="we", pady=4)
        ttk.Label(tab, text="분석 목적").grid(row=1, column=0, sticky="w", pady=4)
        self.purpose = tk.StringVar(tab, self.guide.purpose)
        ttk.Entry(tab, textvariable=self.purpose, width=70).grid(row=1, column=1, sticky="we", pady=4)
        ttk.Label(tab, foreground=theme.MUTED, justify="left", wraplength=760,
                  text="예) 제목: 2026년 하반기 라인별 생산 실적 점검\n"
                       "      목적: 불량률 목표(1.5% 이하) 관리 상태와 개선이 필요한 라인 확인\n"
                       "비워 두면 파일 이름과 분석한 열로 자동 작성합니다.").grid(row=2, column=1, sticky="w", pady=(8, 0))
        tab.columnconfigure(1, weight=1)

    # ------------------------------------------------------------ tab 2
    def _filter_tab(self):
        tab = ttk.Frame(self.tabs, padding=14)
        self.tabs.add(tab, text="분석 대상")
        ttk.Label(tab, foreground=theme.MUTED, wraplength=800, justify="left",
                  text="분석할 행만 고릅니다. 예) 라인 A·B만, 시험 생산 제외, 2026-07-01 이후, 생산수량 100 이상. "
                       "여러 조건은 모두 만족하는 행만 분석합니다.").pack(anchor="w")
        add = ttk.Frame(tab)
        add.pack(fill="x", pady=(10, 6))
        cols = [c.name for c in self.ds.columns if c.kind != data.SKIP]
        self.f_col = tk.StringVar(tab)
        self.f_op = tk.StringVar(tab)
        self.f_v1 = tk.StringVar(tab)
        self.f_v2 = tk.StringVar(tab)
        ttk.Label(add, text="열").grid(row=0, column=0, sticky="w")
        box = ttk.Combobox(add, textvariable=self.f_col, values=cols, state="readonly", width=18)
        box.grid(row=1, column=0, padx=(0, 6))
        box.bind("<<ComboboxSelected>>", self._filter_column)
        ttk.Label(add, text="조건").grid(row=0, column=1, sticky="w")
        self.op_box = ttk.Combobox(add, textvariable=self.f_op, state="readonly", width=8)
        self.op_box.grid(row=1, column=1, padx=(0, 6))
        self.op_box.bind("<<ComboboxSelected>>", self._filter_op)
        self.v1_label = ttk.Label(add, text="값")
        self.v1_label.grid(row=0, column=2, sticky="w")
        self.v1 = ttk.Combobox(add, textvariable=self.f_v1, width=22)
        self.v1.grid(row=1, column=2, padx=(0, 6))
        self.v2_label = ttk.Label(add, text="끝 (YYYY-MM-DD)")
        self.v2 = ttk.Entry(add, textvariable=self.f_v2, width=14)
        ttk.Button(add, text="조건 추가", command=self.add_filter).grid(row=1, column=4, padx=(6, 0))
        self.f_hint = ttk.Label(tab, text="", foreground=theme.MUTED)
        self.f_hint.pack(anchor="w")
        self.f_list = ttk.Treeview(tab, columns=("text",), show="headings", height=6)
        self.f_list.heading("text", text="적용할 조건")
        self.f_list.pack(fill="both", expand=True, pady=(6, 4))
        ttk.Button(tab, text="선택한 조건 삭제", command=self.remove_filter).pack(anchor="w")
        self._show_filters()

    def _filter_column(self, _=None):
        col = self.ds.col(self.f_col.get())
        ops = ops_for(col)
        self.op_box.configure(values=ops)
        self.f_op.set(ops[0])
        self.v1.configure(values=self.ds.choices.get(col.name, []))
        self.f_v1.set("")
        self.f_v2.set("")
        self._filter_op()

    def _filter_op(self, _=None):
        op = self.f_op.get()
        col = self.ds.col(self.f_col.get()) if self.f_col.get() else None
        if op == BETWEEN:
            self.v1_label.configure(text="시작 (YYYY-MM-DD)")
            self.v2_label.grid(row=0, column=3, sticky="w")
            self.v2.grid(row=1, column=3)
            span = data.date_span(self.ds)
            hint = f"데이터 기간 {span[0]:%Y-%m-%d} ~ {span[1]:%Y-%m-%d}. 한쪽은 비워도 됩니다." if span else ""
        else:
            self.v1_label.configure(text="값")
            self.v2_label.grid_remove()
            self.v2.grid_remove()
            if op in OPS_NUMBER and col is not None:
                nums = [v for v in col.values if isinstance(v, (int, float))]
                hint = f"‘{col.name}’ 범위 {min(nums):,.4g} ~ {max(nums):,.4g}" if nums else ""
            else:
                hint = "목록에서 고르거나 직접 입력하세요. 같은 열에 값을 더 추가하면 함께 적용됩니다 (A, B)."
        self.f_hint.configure(text=hint)

    def add_filter(self):
        col, op, v1, v2 = self.f_col.get(), self.f_op.get(), self.f_v1.get().strip(), self.f_v2.get().strip()
        if not col or not op:
            messagebox.showinfo("분석 조건", "열과 조건을 고르세요.", parent=self.top)
            return
        if op == BETWEEN:
            bad = [v for v in (v1, v2) if v and data.as_date(v) is None]
            if bad or not (v1 or v2):
                messagebox.showinfo("분석 조건", "날짜는 2026-07-01 형식으로 적어 주세요.", parent=self.top)
                return
            values = [v1, v2]
        elif op in OPS_NUMBER:
            if data.as_number(v1) is None:
                messagebox.showinfo("분석 조건", "기준 숫자를 적어 주세요.", parent=self.top)
                return
            values = [v1]
        else:
            if not v1:
                messagebox.showinfo("분석 조건", "값을 고르거나 적어 주세요.", parent=self.top)
                return
            same = next((f for f in self.guide.filters if f["col"] == col and f["op"] == op), None)
            if same:
                if v1 not in same["values"]:
                    same["values"].append(v1)
                self._show_filters()
                return
            values = [v1]
        self.guide.filters = [f for f in self.guide.filters if not (f["col"] == col and f["op"] == op)]
        self.guide.filters.append({"col": col, "op": op, "values": values})
        self.f_v1.set("")
        self._show_filters()

    def remove_filter(self):
        for iid in self.f_list.selection():
            del self.guide.filters[int(iid)]
        self._show_filters()

    def _show_filters(self):
        self.f_list.delete(*self.f_list.get_children())
        for i, f in enumerate(self.guide.filters):
            self.f_list.insert("", "end", iid=str(i), values=(filter_text(f),))

    # ------------------------------------------------------------ tab 3
    def _measure_tab(self):
        tab = ttk.Frame(self.tabs, padding=14)
        self.tabs.add(tab, text="지표·목표")
        ttk.Label(tab, foreground=theme.MUTED, wraplength=800, justify="left",
                  text="중점으로 볼 숫자 열에 체크하세요 (없으면 자동 선택). 좋은 방향을 정하면 변화를 ‘개선/악화’로 쓰고, "
                       "목표를 정하면 목표 대비 달성 여부를 가장 먼저 보여 줍니다. 합계 지표의 목표는 기간별(예: 월 생산) 기준입니다.").pack(anchor="w")
        area = Scroll(tab, height=240)
        area.pack(fill="both", expand=True, pady=(8, 0))
        grid = area.inner
        for j, text in enumerate(["중점", "열", "묶는 방법", "좋은 방향", "목표", "목표 값"]):
            tk.Label(grid, text=text, bg=theme.PAPER, fg=theme.MUTED).grid(row=0, column=j, sticky="w", padx=6, pady=4)
        self.m_rows = {}
        numbers = [c for c in self.ds.columns if c.kind in (data.NUMBER, data.RATE)]
        if not numbers:
            tk.Label(grid, text="숫자 열이 없습니다. 열 종류를 먼저 확인하세요.", bg=theme.PAPER).grid(row=1, column=0,
                                                                                    columnspan=6, sticky="w")
        for i, c in enumerate(numbers, 1):
            focus = tk.BooleanVar(grid, c.name in self.guide.measures)
            agg = tk.StringVar(grid, self.guide.agg.get(c.name, AUTO_LABEL))
            way = tk.StringVar(grid, self.guide.better.get(c.name, AUTO_LABEL))
            t = self.guide.targets.get(c.name)
            op = tk.StringVar(grid, t["op"] if t else NO_TARGET)
            value = tk.StringVar(grid, f"{t['value']:g}" if t else "")
            tk.Checkbutton(grid, variable=focus, bg=theme.PAPER).grid(row=i, column=0, padx=6)
            tk.Label(grid, text=c.name + (f" ({c.unit})" if c.unit and c.unit not in c.name else ""), bg=theme.PAPER,
                     anchor="w").grid(row=i, column=1, sticky="w", padx=6)
            ttk.Combobox(grid, textvariable=agg, values=[AUTO_LABEL, data.SUM, data.MEAN], state="readonly",
                         width=7).grid(row=i, column=2, padx=6, pady=2)
            ttk.Combobox(grid, textvariable=way, values=[AUTO_LABEL, HIGH_GOOD, LOW_GOOD], state="readonly",
                         width=13).grid(row=i, column=3, padx=6)
            ttk.Combobox(grid, textvariable=op, values=[NO_TARGET, *TARGET_OPS], state="readonly",
                         width=6).grid(row=i, column=4, padx=6)
            ttk.Entry(grid, textvariable=value, width=12).grid(row=i, column=5, padx=6)
            self.m_rows[c.name] = (focus, agg, way, op, value, c)

    # ------------------------------------------------------------ tab 4
    def _basis_tab(self):
        tab = ttk.Frame(self.tabs, padding=14)
        self.tabs.add(tab, text="기준·구조")
        dates = [c.name for c in self.ds.columns if c.kind == data.DATE]
        ttk.Label(tab, text="기간 기준 날짜 열").grid(row=0, column=0, sticky="w", pady=4)
        self.time = tk.StringVar(tab, self.guide.time or AUTO_LABEL)
        ttk.Combobox(tab, textvariable=self.time, values=[AUTO_LABEL, NONE, *dates], state="readonly",
                     width=22).grid(row=0, column=1, sticky="w", pady=4)
        ttk.Label(tab, text="머리글(열 이름) 행").grid(row=1, column=0, sticky="w", pady=4)
        self.header = tk.StringVar(tab, str(self.guide.header_row) if self.guide.header_row else AUTO_LABEL)
        ttk.Combobox(tab, textvariable=self.header, values=[AUTO_LABEL, *map(str, range(1, 21))],
                     width=8).grid(row=1, column=1, sticky="w", pady=4)
        ttk.Label(tab, text=f"지금은 {self.ds.header_row}행을 머리글로 읽었습니다.",
                  foreground=theme.MUTED).grid(row=1, column=2, sticky="w", padx=8)
        ttk.Label(tab, text="비교 기준 열 (항목별로 나눠 볼 열)").grid(row=2, column=0, columnspan=3, sticky="w",
                                                             pady=(14, 2))
        ttk.Label(tab, text="체크하지 않으면 자동으로 고릅니다. 위에서부터 중요한 순서로 쓰입니다.",
                  foreground=theme.MUTED).grid(row=3, column=0, columnspan=3, sticky="w")
        area = Scroll(tab, height=200)
        area.grid(row=4, column=0, columnspan=3, sticky="nsew", pady=(6, 0))
        self.c_vars = {}
        options = [c for c in self.ds.columns if c.kind in (data.CATEGORY, data.IDENT)
                   or (c.kind in (data.NUMBER, data.RATE) and 2 <= c.distinct <= 12)]
        for i, c in enumerate(options):
            var = tk.BooleanVar(area.inner, c.name in self.guide.categories)
            sample = ", ".join(self.ds.choices.get(c.name, [])[:5])
            tk.Checkbutton(area.inner, variable=var, bg=theme.PAPER, anchor="w",
                           text=f"{c.name}  ·  {c.distinct}종류" + (f"  (예: {sample})" if sample else "")).grid(
                row=i, column=0, sticky="w", padx=6, pady=1)
            self.c_vars[c.name] = var
        tab.columnconfigure(2, weight=1)
        tab.rowconfigure(4, weight=1)

    # ------------------------------------------------------------ result
    def collect(self):
        g = self.guide
        g.title, g.purpose = self.title.get().strip(), self.purpose.get().strip()
        g.measures, g.agg, g.better, g.targets = [], {}, {}, {}
        for name, (focus, agg, way, op, value, col) in self.m_rows.items():
            if focus.get():
                g.measures.append(name)
            if agg.get() in (data.SUM, data.MEAN):
                g.agg[name] = agg.get()
            if way.get() in (HIGH_GOOD, LOW_GOOD):
                g.better[name] = way.get()
            if op.get() in TARGET_OPS:
                number = data.as_number(value.get().strip())
                if number is None:
                    raise ValueError(f"‘{name}’의 목표 값을 숫자로 적어 주세요.")
                g.targets[name] = {"op": op.get(), "value": number[0]}
        time = self.time.get()
        g.time = AUTO if time == AUTO_LABEL else time
        g.categories = [n for n, v in self.c_vars.items() if v.get()]
        header = self.header.get().strip()
        if header in ("", AUTO_LABEL):
            g.header_row = 0
        elif header.isdigit() and int(header) >= 1:
            g.header_row = int(header)
        else:
            raise ValueError("머리글 행은 1 이상의 숫자로 적어 주세요.")
        return g

    def apply(self):
        try:
            self.result = self.collect()
        except ValueError as exc:
            messagebox.showinfo("분석 조건", str(exc), parent=self.top)
            return
        self.top.destroy()

    def reset(self):
        if messagebox.askyesno("분석 조건", "직접 정한 조건(열 종류 포함)을 모두 지우고 자동 판단으로 되돌릴까요?",
                               parent=self.top):
            self.result = Guide()
            self.top.destroy()


_unused = (AT_LEAST, AT_MOST, IN, OUT, OPS_DATE)
