"""열 맞추기 화면: 제목이 다른 파일에서 어느 열이 무엇인지 고르고 저장한다."""
import tkinter as tk
from tkinter import messagebox, ttk

from openpyxl.utils import column_index_from_string, get_column_letter

import mes_reader as M
import runtat_view as V
from suite import theme

ROWS, COLS = 14, 24                             # 아래 표에 보일 크기


class MappingPage:
    def __init__(self, parent, store, book, error, layout, on_apply, on_cancel):
        self.store, self.book, self.on_apply = store, book, on_apply
        self.frame = page = ttk.Frame(parent)
        page.columnconfigure(0, weight=1)
        page.rowconfigure(2, weight=1)
        family = theme.font_family(parent)
        self.message = tk.StringVar(page, value=str(error) if error else f"지금 쓰는 열: {layout.how}. 다르면 아래에서 바꿔 주세요.")
        label = tk.Label(page, textvariable=self.message, bg=theme.YELLOW_SOFT, fg=theme.YELLOW_INK, anchor="w", justify="left", padx=10, pady=5, font=(family, 10, "bold"))
        label.grid(row=0, column=0, sticky="ew")
        page.bind("<Configure>", lambda e: label.configure(wraplength=max(300, e.width - 30)))
        form = ttk.Frame(page, padding=(0, 5))
        form.grid(row=1, column=0, sticky="ew")
        ttk.Style(page).configure("Slim.TCombobox", padding=2)
        self.values, self.boxes = {}, {}
        names = ["일정 시트", "제목 첫 행", "공정 시작 열", *M.FIELDS, "TAT 시트", "TAT 이름 열", "TAT 목표 열"]
        for i, name in enumerate(names):
            r, c = divmod(i, 3)
            form.columnconfigure(c * 2 + 1, weight=1, uniform="box")
            ttk.Label(form, text=name).grid(row=r, column=c * 2, sticky="e", padx=(8, 4), pady=1)
            self.values[name] = tk.StringVar(page)
            self.boxes[name] = ttk.Combobox(form, textvariable=self.values[name], state="readonly", width=10, height=20, style="Slim.TCombobox")
            self.boxes[name].grid(row=r, column=c * 2 + 1, sticky="ew", pady=1)
        for name in ("일정 시트", "제목 첫 행"):
            self.boxes[name].bind("<<ComboboxSelected>>", lambda _: self.refresh())
        self.boxes["TAT 시트"].bind("<<ComboboxSelected>>", lambda _: self.refresh_tat())
        table = ttk.Frame(page)
        table.grid(row=2, column=0, sticky="nsew")
        table.columnconfigure(0, weight=1)
        table.rowconfigure(0, weight=1)
        self.tree = ttk.Treeview(table, show="tree headings", height=3, style="RunTat.Treeview")
        self.tree.tag_configure("head", background=theme.ZONE)
        x, y = ttk.Scrollbar(table, orient="horizontal", command=self.tree.xview), ttk.Scrollbar(table, orient="vertical", command=self.tree.yview)
        self.tree.configure(xscrollcommand=x.set, yscrollcommand=y.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        x.grid(row=1, column=0, sticky="ew")
        y.grid(row=0, column=1, sticky="ns")
        foot = ttk.Frame(page, padding=(0, 5, 0, 0))
        foot.grid(row=3, column=0, sticky="ew")
        ttk.Label(foot, text="저장할 이름").pack(side="left", padx=(0, 4))
        self.name = tk.StringVar(page, value=self._new_name())
        ttk.Entry(foot, textvariable=self.name, width=16).pack(side="left")
        ttk.Button(foot, text="저장하고 읽기", style="Primary.TButton", command=self.apply).pack(side="left", padx=6)
        ttk.Button(foot, text="취소", command=on_cancel).pack(side="left")
        self.delete_button = ttk.Button(foot, text="지우기", command=self.delete)
        self.delete_button.pack(side="right")
        self.saved = tk.StringVar(page)
        self.saved_box = ttk.Combobox(foot, textvariable=self.saved, state="readonly", width=16)
        self.saved_box.pack(side="right", padx=4)
        ttk.Label(foot, text="저장된 것").pack(side="right")
        self._list_saved()

        self.boxes["일정 시트"].configure(values=list(book.sheets))
        self.boxes["TAT 시트"].configure(values=list(book.sheets))
        first = (error.sheet if error else layout.sheet) or (book.sheet(M.SHEET) or next(iter(book.sheets.values()))).name
        self.values["일정 시트"].set(first)
        s = book.sheet(first)
        row, found, _ = M.best_header(s)
        found = {**found, **(error.found if error else layout.fields)}
        self.values["제목 첫 행"].set(str(layout.header_row if layout else row or 1))
        self.refresh(found, layout.process_start if layout else None)
        tat = book.sheet(layout.tat_sheet if layout else M.TAT_SHEET)
        self.values["TAT 시트"].set(tat.name if tat else "")
        self.refresh_tat(layout.tat_key if layout else 2, layout.tat_value if layout else 3)

    def _new_name(self):
        used = {p.stem for p in self.store.preset_files()}
        return next(f"일정 양식 {i}" for i in range(1, 10000) if f"일정 양식 {i}" not in used)

    def _list_saved(self):
        names = [p.stem for p in self.store.preset_files()]
        self.saved_box.configure(values=names)
        self.saved.set(names[0] if names else "")
        self.delete_button.configure(state="normal" if names else "disabled")

    def refresh(self, found=None, start=None):
        """시트 · 제목 행이 바뀌면 열 목록과 표를 다시 채움.  이미 고른 열 글자는 유지."""
        s = self.book.sheet(self.values["일정 시트"].get())
        self.boxes["제목 첫 행"].configure(values=[str(r) for r in range(1, min(max(s.max_row, 1), M.HEADER_SEARCH_ROWS) + 1)])
        row = int(self.values["제목 첫 행"].get())
        names = {c: V.column_name(s, row, c) for c in range(1, s.max_col + 1)}
        for name in (*M.FIELDS, "공정 시작 열"):
            if found is None:
                c = self.column(name)
            else:
                c = start if name == "공정 시작 열" else found.get(name)
            self.boxes[name].configure(values=list(names.values()))
            self.values[name].set(names.get(c, ""))
        if found is not None and start is None and found:       # 여섯 항목 바로 뒤, 세 줄 제목이 서로 다른 첫 열을 미리 골라 둠
            after = max(found.values())
            guess = next((c for c in range(after + 1, s.max_col + 1) if not M.is_attribute_column(s, row, c) and not M.is_blank(s.head(row, c))), None)
            self.values["공정 시작 열"].set(names.get(guess, ""))
        cols = list(range(1, min(s.max_col, COLS) + 1))
        self.tree.delete(*self.tree.get_children())
        self.tree.configure(columns=[str(c) for c in cols])
        self.tree.heading("#0", text="행")
        self.tree.column("#0", width=46, stretch=False)
        for c in cols:
            self.tree.heading(str(c), text=get_column_letter(c))
            self.tree.column(str(c), width=96, stretch=False)
        for r in range(1, min(s.max_row, ROWS) + 1):
            self.tree.insert("", "end", text=str(r), values=[M.show(s.head(r, c)) for c in cols], tags=("head",) if row <= r < row + 3 else ())

    def refresh_tat(self, k=2, v=3):
        s = self.book.sheet(self.values["TAT 시트"].get())
        for name, c in (("TAT 이름 열", k), ("TAT 목표 열", v)):
            letters = [get_column_letter(i) for i in range(1, max(s.max_col if s else 0, 3) + 1)]
            self.boxes[name].configure(values=letters)
            self.values[name].set(get_column_letter(c))

    def column(self, name):
        letter = self.values[name].get().split(" ")[0]
        return column_index_from_string(letter) if letter else None

    def apply(self):
        empty = [n for n in (*M.FIELDS, "공정 시작 열") if not self.column(n)]
        if empty:
            self.message.set("아직 고르지 않은 것: " + ", ".join(empty))
            return
        row = int(self.values["제목 첫 행"].get())
        try:
            name = self.name.get().strip()
            exists = self.store.preset_path(name).exists()
            layout = M.find_layout(self.book, self.values["일정 시트"].get(), row, None, {f: self.column(f) for f in M.FIELDS}, self.column("공정 시작 열"),
                                   self.values["TAT 시트"].get() or None, self.column("TAT 이름 열"), self.column("TAT 목표 열"))
        except (M.LayoutError, ValueError) as error:
            self.message.set(str(error))
            return
        if exists and not messagebox.askyesno("열 맞추기", f"‘{name}’이(가) 이미 있어요. 바꿀까요?", parent=self.frame):
            return
        self.message.set("읽는 중…")
        self.on_apply(layout, name)

    def delete(self):
        name = self.saved.get()
        if name and messagebox.askyesno("열 맞추기", f"저장된 ‘{name}’을(를) 지울까요?", parent=self.frame):
            self.store.preset_path(name).unlink(missing_ok=True)
            self._list_saved()
