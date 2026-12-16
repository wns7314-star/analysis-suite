"""정상·불량 비교 결과 화면 (도구 재편 단계 3).

한 화면 한 목적, 글보다 그림 먼저 (시안 원칙 5·6, 쥬드 승인 결과화면 예시안):
결론 한 줄 → 박스플롯 → 대표 이미지 → 상세 표(접힌 채 시작, [펼치기]) → 주의 배지.
단계 4: 결론 줄마다 기준 칸(허용 차이 ± / 규격 하한~상한). 넣으면 바로 판정(색 + 문구), 비우면 숫자만.
지난 기준은 이 PC에 항목명+단위로 기억되어 ‘지난번 기준’ 표시와 함께 불러와진다.
전문 용어(p·신뢰구간·Δ)는 화면에 내보내지 않는다.
"""
from __future__ import annotations

import random
import tkinter as tk
from tkinter import ttk

import tag_compare

NORMAL_COLOR, DEFECT_COLOR = "#2F6FB3", "#C0392B"
MUTED, WARN = "#555555", "#B54708"


class ComparisonView:
    def __init__(self, parent, results, template=None, on_close=None, criteria_file=None, on_summary=None):
        self.results = results
        self.result = tag_compare.compare(results, template)
        # criteria_file=None: nothing remembered (checks); the tool passes this PC's file
        self.store = tag_compare.CriteriaStore(criteria_file)
        self.criteria = {}
        self._rows = {}
        self.plot = None
        self.thumbs = []
        self.table = None
        self._sections = []
        self._conclusions = []
        self._badges = []

        outer = ttk.Frame(parent)
        outer.pack(fill="both", expand=True)
        self.frame = outer
        top = ttk.Frame(outer, padding=(12, 8, 12, 0))
        top.pack(fill="x")
        if on_close is not None:
            ttk.Button(top, text="닫기", command=on_close).pack(side="right")
        # A4 한 장 요약 (단계 6): 결론·비교표·대표 이미지·주의 — 지금 화면의 기준 그대로
        self.summary_button = ttk.Button(top, text="1페이지 요약",
                                         command=lambda: on_summary(self) if on_summary else None,
                                         state="normal" if self.result.ready and on_summary else "disabled")
        self.summary_button.pack(side="right", padx=(0, 8))
        # scrolls when the window is short; everything lines up on one left edge
        canvas = tk.Canvas(outer, highlightthickness=0)
        bar = ttk.Scrollbar(outer, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        body = ttk.Frame(canvas, padding=(16, 12))
        window = canvas.create_window(0, 0, window=body, anchor="nw")
        body.bind("<Configure>", lambda _e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(window, width=e.width))
        self.body = body

        self._build_conclusion()
        if self.result.ready:
            self._build_plot()
            self._build_pictures()
            self._build_table()
            self._build_badges()

    # ------------------------------------------------------------ sections

    def _section(self, name, title=None):
        frame = ttk.Frame(self.body)
        frame.pack(fill="x", anchor="w", pady=(0, 14))
        frame.section_name = name
        if title:
            ttk.Label(frame, text=title, foreground=MUTED).pack(anchor="w", pady=(0, 4))
        self._sections.append(frame)
        return frame

    def _build_conclusion(self):
        box = self._section("결론")
        lines = [item.conclusion for item in self.result.items] if self.result.ready else [self.result.message]
        items = self.result.items if self.result.ready else [None]
        for text, item in zip(lines, items):
            label = ttk.Label(box, text=text, font=("맑은 고딕", 12, "bold"), wraplength=900, justify="left")
            label.pack(anchor="w", pady=(4, 1))
            self._conclusions.append(label)
            if item is not None:
                self.criteria[item.label] = CriterionRow(self, box, item, label)
        if self.result.ready:
            ttk.Label(box, text=f"정상 {self.result.normal_images}장 · 불량 {self.result.defect_images}장 기준",
                      foreground=MUTED).pack(anchor="w", pady=(2, 0))

    def _build_plot(self):
        box = self._section("그래프", "항목별 정상·불량 값 (점 하나 = 이미지 1장, 상자 = 가운데 절반 값)")
        items = self.result.items
        self.item_var = tk.StringVar(box, value=items[0].label)
        if len(items) > 1:
            pick = ttk.Combobox(box, state="readonly", width=24, textvariable=self.item_var,
                                values=[item.label for item in items])
            pick.pack(anchor="w", pady=(0, 6))
            pick.bind("<<ComboboxSelected>>", lambda _e: self.draw_plot())
        self.plot = tk.Canvas(box, width=560, height=250, bg="white", highlightthickness=1,
                              highlightbackground="#DDDDDD")
        self.plot.pack(anchor="w")
        self.draw_plot()

    def criterion_changed(self, row):
        """A criterion was typed: the conclusion line, the table's two cells and the plot follow at once."""
        if self.table is not None and row.item.label in self._rows:
            crit = row.current
            self.table.set(self._rows[row.item.label], "criterion", crit.describe() if crit else "")
            self.table.set(self._rows[row.item.label], "judgement", row.judgement_text())
        if self.plot is not None and getattr(self, "item_var", None) is not None \
                and self.item_var.get() == row.item.label:
            self.draw_plot()

    def draw_plot(self):
        canvas = self.plot
        canvas.delete("all")
        item = next((i for i in self.result.items if i.label == self.item_var.get()), self.result.items[0])
        values = [v for _i, v in item.normal.values + item.defect.values]
        w, h = 560, 250
        left, right, top, bottom = 70, 24, 18, 64
        if not values or not item.units_ok:
            canvas.create_text(w // 2, h // 2, text=item.conclusion, width=w - 40, fill=MUTED)
            return
        low, high = min(values), max(values)
        pad = (high - low) * 0.12 or abs(high) * 0.05 or 1.0
        low, high = low - pad, high + pad

        def y(v):
            return top + (high - v) / (high - low) * (h - top - bottom)

        for v in (low + pad, high - pad):                     # the smallest and largest value on the axis
            canvas.create_line(left - 4, y(v), w - right, y(v), fill="#EEEEEE")
            canvas.create_text(left - 8, y(v), text=tag_compare.num(v), anchor="e", fill=MUTED)
        canvas.create_text(12, top, text=item.unit, anchor="w", fill=MUTED)
        rng = random.Random(7)                                 # the same picture every time
        for k, (side, name, color, tag) in enumerate(((item.normal, "정상", NORMAL_COLOR, "normal_point"),
                                                      (item.defect, "불량", DEFECT_COLOR, "defect_point"))):
            cx = left + (w - left - right) * (0.28 + 0.44 * k)
            stats = side.box()
            canvas.create_text(cx, h - bottom + 16, text=f"{name} ({side.n}장)", fill=color,
                               font=("맑은 고딕", 10, "bold"))
            if stats is None:
                canvas.create_text(cx, h / 2 - 20, text="값 없음", fill=MUTED)
                continue
            lo, q1, med, q3, hi = stats
            canvas.create_line(cx, y(lo), cx, y(hi), fill=color)
            for v in (lo, hi):
                canvas.create_line(cx - 10, y(v), cx + 10, y(v), fill=color)
            canvas.create_rectangle(cx - 34, y(q3), cx + 34, y(q1), outline=color, width=2, fill="#FFFFFF")
            canvas.create_line(cx - 34, y(med), cx + 34, y(med), fill=color, width=3)
            for _i, v in side.values:
                jitter = rng.uniform(-22, 22)
                canvas.create_oval(cx + jitter - 4, y(v) - 4, cx + jitter + 4, y(v) + 4,
                                   fill=color, outline="white", tags=(tag,))
        row = self.criteria.get(item.label)
        crit = row.current if row is not None else None
        if crit is not None and crit.kind == tag_compare.RANGE:      # the spec limits on the same axis
            for v, word in ((crit.low, "하한"), (crit.high, "상한")):
                if v is not None and low <= v <= high:
                    canvas.create_line(left, y(v), w - right, y(v), fill=tag_compare.OVER_COLOR, dash=(4, 3),
                                       tags=("spec",))
                    canvas.create_text(w - right, y(v) - 7, text=f"{word} {tag_compare.exact(v)}", anchor="e",
                                       fill=tag_compare.OVER_COLOR, tags=("spec",))
        canvas.create_text(w // 2, h - 18, text=item.spread, font=("맑은 고딕", 11, "bold"), fill="#222222")

    def _build_pictures(self):
        box = self._section("대표 이미지", "대표 이미지")
        row = ttk.Frame(box)
        row.pack(anchor="w")
        normal_i, defect_i = self.result.representative
        for index, word, color in ((normal_i, "정상", NORMAL_COLOR), (defect_i, "불량", DEFECT_COLOR)):
            cell = ttk.Frame(row)
            cell.pack(side="left", padx=(0, 16))
            path = self.results[index].path
            photo = None
            try:
                from PIL import Image, ImageOps, ImageTk
                with Image.open(path) as picture:
                    image = ImageOps.exif_transpose(picture).convert("RGB")
                image.thumbnail((260, 190))
                photo = ImageTk.PhotoImage(image, master=cell)
            except Exception:
                photo = None
            if photo is not None:
                self.thumbs.append(photo)
                ttk.Label(cell, image=photo).pack(anchor="w")
            else:
                ttk.Label(cell, text="이미지를 열 수 없음", foreground=MUTED).pack(anchor="w")
            ttk.Label(cell, text=f"{word} · {path.name}", foreground=color).pack(anchor="w", pady=(4, 0))

    def _build_table(self):
        box = self._section("상세 표")
        head = ttk.Frame(box)
        head.pack(fill="x")
        ttk.Label(head, text="상세 표", foreground=MUTED).pack(side="left")
        self.fold_button = ttk.Button(head, text="", width=10, command=self.toggle_details)
        self.fold_button.pack(side="left", padx=(8, 0))
        columns = ("item", "unit", "normal", "defect", "diff", "pct", "note", "criterion", "judgement")
        heads = tag_compare.TABLE_HEADS
        widths = (140, 46, 104, 104, 112, 64, 150, 80, 230)
        self.table_box = ttk.Frame(box)
        self.table = ttk.Treeview(self.table_box, columns=columns, show="headings",
                                  height=min(12, 2 * len(self.result.items) + 1))
        for column, text, width in zip(columns, heads, widths):
            self.table.heading(column, text=text)
            self.table.column(column, width=width,
                              anchor="w" if column in ("item", "note", "judgement") else "center",
                              stretch=column == "judgement")
        for row in tag_compare.table_rows(self.result):        # the same rows the Excel sheet is written from
            iid = self.table.insert("", "end", values=row.screen(with_judgement=False)[:7] + ("", ""))
            if not row.pair:
                self._rows[row.item.label] = iid
        self.table.pack(fill="x")
        for row in self.criteria.values():          # the criteria came before the table: fill its two cells now
            row.apply(save=False)
        self._open = False          # 접힌 채 시작: 결론 한 줄과 그래프가 먼저 (뮤즈 결정 60번, 승인 목업)
        self._show_details()

    def _show_details(self):
        if self._open:
            self.table_box.pack(fill="x", pady=(4, 0))
        else:
            self.table_box.pack_forget()
        self.fold_button.configure(text="접기" if self._open else "펼치기")

    def toggle_details(self):
        self._open = not self._open
        self._show_details()

    def details_open(self) -> bool:
        return bool(self.table is not None and self._open)

    def _build_badges(self):
        if not self.result.badges:
            return
        box = self._section("주의")
        for text in self.result.badges:
            label = ttk.Label(box, text=text, foreground=WARN, wraplength=900, justify="left")
            label.pack(anchor="w", pady=1)
            self._badges.append(label)

    # ------------------------------------------------------------ for checks and the tool

    def summary_data(self) -> dict:
        """1페이지 요약·기록과 같은 구조(tag_compare.record) — 지금 화면에 넣은 기준 그대로."""
        rows = self.criteria
        return tag_compare.record(self.result, self.results,
                                  lambda item: rows[item.label].current if item.label in rows else None)

    def section_order(self):
        return [frame.section_name for frame in sorted(self._sections, key=lambda f: f.winfo_y())]

    def conclusion_texts(self):
        return [label.cget("text") for label in self._conclusions]

    def badge_texts(self):
        return [label.cget("text") for label in self._badges]


class CriterionRow:
    """One item's criterion, under its conclusion line: [허용 차이 ±] or [규격 하한~상한], the judgement beside it."""

    MODES = ((tag_compare.TOLERANCE, "허용 차이 ±"), (tag_compare.RANGE, "규격 하한~상한"))

    def __init__(self, view, parent, item, conclusion_label):
        self.view, self.item, self.conclusion_label = view, item, conclusion_label
        self.current = None
        self._quiet = True
        line = ttk.Frame(parent)
        line.pack(anchor="w", padx=(18, 0), pady=(0, 2))
        ttk.Label(line, text="기준", foreground=MUTED).pack(side="left", padx=(0, 6))
        self.mode = tk.StringVar(line, value=tag_compare.TOLERANCE)
        for value, text in self.MODES:
            ttk.Radiobutton(line, text=text, value=value, variable=self.mode).pack(side="left", padx=(0, 6))
        self.value, self.low, self.high = (tk.StringVar(line) for _ in range(3))
        self.boxes = ttk.Frame(line)
        self.boxes.pack(side="left", padx=(0, 10))
        self.tol_box = ttk.Frame(self.boxes)
        self.tol_entry = ttk.Entry(self.tol_box, textvariable=self.value, width=8)
        self.tol_entry.pack(side="left")
        ttk.Label(self.tol_box, text=item.unit, foreground=MUTED).pack(side="left", padx=(3, 0))
        self.range_box = ttk.Frame(self.boxes)
        self.low_entry = ttk.Entry(self.range_box, textvariable=self.low, width=8)
        self.low_entry.pack(side="left")
        ttk.Label(self.range_box, text="~").pack(side="left", padx=3)
        ttk.Entry(self.range_box, textvariable=self.high, width=8).pack(side="left")
        ttk.Label(self.range_box, text=item.unit, foreground=MUTED).pack(side="left", padx=(3, 0))
        self.judgement = ttk.Label(line, text="", foreground=tag_compare.NONE_COLOR, font=("맑은 고딕", 10, "bold"))
        self.judgement.pack(side="left")
        self.recalled = ttk.Label(line, text="", foreground=MUTED)
        self.recalled.pack(side="left", padx=(8, 0))
        self.ng_button = ttk.Button(line, text="NG 이미지 보기", command=self.show_ng, state="disabled")
        self.ng_button.pack(side="left", padx=(8, 0))
        self._recalled = None
        saved = view.store.get(item.label, item.unit)
        if saved is not None:                          # the last criterion for this item on this PC — marked
            self.mode.set(saved.kind)
            if saved.kind == tag_compare.TOLERANCE:              # exactly as saved — never rounded
                self.value.set(tag_compare.exact(saved.tol))
            else:
                self.low.set("" if saved.low is None else tag_compare.exact(saved.low))
                self.high.set("" if saved.high is None else tag_compare.exact(saved.high))
            self._recalled = self._snapshot()
        for var in (self.mode, self.value, self.low, self.high):
            var.trace_add("write", lambda *_a: self.apply())
        self._quiet = False
        self.apply(save=False)

    def _snapshot(self):
        return (self.mode.get(), self.value.get().strip(), self.low.get().strip(), self.high.get().strip())

    def apply(self, save=True):
        if self._quiet:
            return
        mode = self.mode.get()
        self.tol_box.pack_forget()
        self.range_box.pack_forget()
        (self.tol_box if mode == tag_compare.TOLERANCE else self.range_box).pack(side="left")
        if self._recalled is not None and self._snapshot() != self._recalled:
            self._recalled = None                      # changed by the user: it is the new criterion now
        self.recalled.configure(text="지난번 기준" if self._recalled is not None else "")
        try:
            if mode == tag_compare.TOLERANCE:
                crit = tag_compare.parse_criterion(mode, self.value.get())
            else:
                crit = tag_compare.parse_criterion(mode, self.low.get(), self.high.get())
        except ValueError as exc:
            self.current = None
            self.judgement.configure(text=str(exc), foreground=tag_compare.NONE_COLOR)
            self.ng_button.configure(state="disabled")
            self.conclusion_label.configure(text=tag_compare.conclusion(self.item, None))
            self.view.criterion_changed(self)
            return
        self.current = crit
        j = tag_compare.judge(self.item, crit)
        self.last = j
        self.judgement.configure(text=j.text, foreground=j.color)
        self.ng_button.configure(state="normal" if j.ng_rows else "disabled")
        self.conclusion_label.configure(text=tag_compare.conclusion(self.item, crit))
        if save:
            try:
                self.view.store.set(self.item.label, self.item.unit, crit)
            except OSError:
                pass
        self.view.criterion_changed(self)

    def judgement_text(self):
        return self.judgement.cget("text")

    def recalled_text(self):
        return self.recalled.cget("text")

    def ng_names(self):
        j = getattr(self, "last", None)
        return [self.view.results[i].path.name for i in (j.ng_rows if j else [])]

    def show_ng(self):
        j = getattr(self, "last", None)
        if not j or not j.ng_rows:
            return
        window = tk.Toplevel(self.judgement)
        window.title(f"{self.item.label} · 규격 밖 이미지")
        values = {i: v for i, v in self.item.normal.values + self.item.defect.values}
        ttk.Label(window, text=f"규격 {self.current.describe()} {self.item.unit} 밖 — {len(j.ng_rows)}장",
                  padding=(12, 10, 12, 4)).pack(anchor="w")
        box = tk.Listbox(window, width=60, height=min(12, len(j.ng_rows)))
        for i in j.ng_rows:
            r = self.view.results[i]
            box.insert("end", f"{r.tag} · {r.path.name} · {tag_compare.num(values.get(i))} {self.item.unit}")
        box.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        self.ng_window = window
