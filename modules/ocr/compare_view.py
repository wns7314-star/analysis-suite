"""정상·불량 비교 결과 화면 (도구 재편 단계 3).

한 화면 한 목적, 글보다 그림 먼저 (시안 원칙 5·6, 쥬드 승인 결과화면 예시안):
결론 한 줄 → 박스플롯 → 대표 이미지 → 상세 표(항목이 많으면 접힘) → 주의 배지.
전문 용어(p·신뢰구간·Δ)는 화면에 내보내지 않는다.
"""
from __future__ import annotations

import random
import tkinter as tk
from tkinter import ttk

import tag_compare

NORMAL_COLOR, DEFECT_COLOR = "#2F6FB3", "#C0392B"
MUTED, WARN = "#555555", "#B54708"
FOLD_AFTER = 6          # 항목이 이보다 많으면 상세 표는 접힌 채로 시작


class ComparisonView:
    def __init__(self, parent, results, template=None, on_close=None):
        self.results = results
        self.result = tag_compare.compare(results, template)
        self.plot = None
        self.thumbs = []
        self.table = None
        self._sections = []
        self._conclusions = []
        self._badges = []

        outer = ttk.Frame(parent)
        outer.pack(fill="both", expand=True)
        self.frame = outer
        if on_close is not None:
            top = ttk.Frame(outer, padding=(12, 8, 12, 0))
            top.pack(fill="x")
            ttk.Button(top, text="닫기", command=on_close).pack(side="right")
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
        for text in lines:
            label = ttk.Label(box, text=text, font=("맑은 고딕", 12, "bold"), wraplength=900, justify="left")
            label.pack(anchor="w", pady=1)
            self._conclusions.append(label)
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
        columns = ("item", "unit", "normal", "defect", "diff", "pct", "note")
        heads = ("항목", "단위", "정상 평균 (장)", "불량 평균 (장)", "차이 (불량−정상)", "변화율", "비고")
        widths = (150, 50, 110, 110, 120, 70, 200)
        self.table_box = ttk.Frame(box)
        self.table = ttk.Treeview(self.table_box, columns=columns, show="headings",
                                  height=min(12, 2 * len(self.result.items) + 1))
        for column, text, width in zip(columns, heads, widths):
            self.table.heading(column, text=text)
            self.table.column(column, width=width, anchor="w" if column in ("item", "note") else "center",
                              stretch=column == "note")
        for item in self.result.items:
            pct = f"{item.pct:+.1f}%" if item.pct is not None else "—"
            self.table.insert("", "end", values=(
                item.label, item.unit, f"{tag_compare.num(item.normal.mean)} ({item.normal.n})",
                f"{tag_compare.num(item.defect.mean)} ({item.defect.n})", tag_compare.signed(item.diff), pct,
                item.note))
            if item.pair_line:
                self.table.insert("", "end", values=(
                    "  └ 같은 패널 쌍", item.unit, "", "", tag_compare.signed(item.pair_diff), "",
                    f"차이 평균 · {item.pairs}쌍"))
        self.table.pack(fill="x")
        self._open = len(self.result.items) <= FOLD_AFTER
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

    def section_order(self):
        return [frame.section_name for frame in sorted(self._sections, key=lambda f: f.winfo_y())]

    def conclusion_texts(self):
        return [label.cget("text") for label in self._conclusions]

    def badge_texts(self):
        return [label.cget("text") for label in self._badges]
