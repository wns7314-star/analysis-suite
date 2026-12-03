"""데이터 리포트 — open any work spreadsheet and get findings, charts and reports.

Runs inside the analysis suite (results go to the case's results folder) or on
its own via DataReport.exe (results go next to the opened file).
"""
from __future__ import annotations

import gc
import json
import queue
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

HERE = Path(__file__).resolve().parent
BASE = HERE.parents[1]
for folder in (HERE, BASE):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

from suite import theme  # noqa: E402
from suite.core import open_local, user_dir, write_json  # noqa: E402

import insight_analyze as engine  # noqa: E402
import insight_data as data  # noqa: E402
import insight_report as report  # noqa: E402
from guide_dialog import GuideDialog  # noqa: E402
from insight_guide import Guide  # noqa: E402
from insight_charts import render  # noqa: E402

TITLE = "데이터 리포트"
FILETYPES = [("Excel·CSV", "*.xlsx *.xlsm *.csv *.txt *.tsv"), ("모든 파일", "*.*")]
SETTINGS = "excel_insight.json"
KIND_CHOICES = [data.DATE, data.NUMBER, data.RATE, data.CATEGORY, data.IDENT, data.TEXT, data.SKIP]
KIND_HELP = {data.DATE: "날짜·기간", data.NUMBER: "숫자(합계/평균)", data.RATE: "비율(%)", data.CATEGORY: "구분(라인·부서 등)",
             data.IDENT: "번호·코드", data.TEXT: "메모(분석 제외)", data.SKIP: "분석 제외"}


def load_settings():
    try:
        return json.loads((user_dir() / SETTINGS).read_text("utf-8"))
    except (OSError, ValueError):
        return {}


class ConditionError(Exception):
    """The user's 분석 조건 left nothing to analyse; .dataset is the file read without them."""

    def __init__(self, message, dataset):
        super().__init__(message)
        self.dataset = dataset


def save_settings(value):
    try:
        write_json(user_dir() / SETTINGS, value)
    except OSError:
        pass


class InsightApp:
    def __init__(self, parent, project=None, tool=None):
        self.parent = parent
        self.project = project
        self.tool = tool
        self.path = None
        self.dataset = None
        self.result = None
        self.charts = {}
        self.photos = {}
        self.worker = None
        self.closed = False
        self.events = queue.Queue()
        self.settings = load_settings()
        self.guide = Guide()
        self.out_dir = None
        root = ttk.Frame(parent)
        root.pack(fill="both", expand=True)
        self.root = root
        theme.banner(root, TITLE, project.name if project else "엑셀 파일을 넣으면 구조 파악부터 보고서까지 자동으로")
        family = theme.font_family(root)

        bar = ttk.Frame(root, padding=(14, 10, 14, 6))
        bar.pack(fill="x")
        self.open_button = ttk.Button(bar, text="엑셀 파일 열기", style="Primary.TButton", command=self.choose_file)
        self.open_button.pack(side="left")
        self.file_label = ttk.Label(bar, text="분석할 엑셀(.xlsx)·CSV 파일을 여세요.", foreground=theme.MUTED)
        self.file_label.pack(side="left", padx=(10, 0))
        self.rerun_button = ttk.Button(bar, text="다시 분석", command=self.rerun, state="disabled")
        self.rerun_button.pack(side="right")
        self.guide_button = ttk.Button(bar, text="분석 조건 알려주기", command=self.edit_guide, state="disabled")
        self.guide_button.pack(side="right", padx=(0, 8))
        self.sheet = tk.StringVar(root)
        self.sheet_box = ttk.Combobox(bar, textvariable=self.sheet, state="disabled", width=22)
        self.sheet_box.pack(side="right", padx=(0, 8))
        self.sheet_box.bind("<<ComboboxSelected>>", lambda _: self.load(self.path, self.sheet.get()))
        ttk.Label(bar, text="시트").pack(side="right", padx=(0, 4))

        self.status = tk.StringVar(root, value="")
        body = ttk.PanedWindow(root, orient="horizontal")
        body.pack(fill="both", expand=True, padx=14, pady=(0, 6))

        left = ttk.Frame(body, padding=(0, 0, 8, 0))
        body.add(left, weight=2)
        ttk.Label(left, text="데이터 구조 (자동 판단)", font=(family, 11, "bold")).pack(anchor="w")
        self.summary = ttk.Label(left, text="", foreground=theme.MUTED, wraplength=360, justify="left")
        self.summary.pack(anchor="w", pady=(2, 6))
        self.columns = ttk.Treeview(left, columns=("kind", "how", "empty"), show="tree headings", height=10)
        self.columns.heading("#0", text="열")
        self.columns.heading("kind", text="판단")
        self.columns.heading("how", text="집계")
        self.columns.heading("empty", text="빈 칸")
        self.columns.column("#0", width=150)
        self.columns.column("kind", width=64, anchor="center", stretch=False)
        self.columns.column("how", width=52, anchor="center", stretch=False)
        self.columns.column("empty", width=56, anchor="center", stretch=False)
        self.columns.pack(fill="both", expand=True)
        self.columns.bind("<<TreeviewSelect>>", self.show_column)
        edit = ttk.Frame(left)
        edit.pack(fill="x", pady=(6, 0))
        ttk.Label(edit, text="선택한 열을").pack(side="left")
        self.kind = tk.StringVar(root)
        self.kind_box = ttk.Combobox(edit, textvariable=self.kind, values=KIND_CHOICES, state="disabled", width=8)
        self.kind_box.pack(side="left", padx=4)
        self.kind_box.bind("<<ComboboxSelected>>", self.change_kind)
        ttk.Label(edit, text="(으)로 보기").pack(side="left")
        self.column_note = ttk.Label(left, text="판단이 틀렸으면 열을 고르고 바꾸세요. 바꾼 설정은 같은 양식 파일에 다시 적용됩니다.",
                                     foreground=theme.MUTED, wraplength=360, justify="left")
        self.column_note.pack(anchor="w", pady=(4, 0))
        self.guide_text = tk.Label(left, text="", bg=theme.BG, fg=theme.INK, wraplength=360, justify="left",
                                   anchor="w", cursor="hand2")
        self.guide_text.pack(fill="x", pady=(0, 6), before=self.columns)
        self.guide_text.bind("<Button-1>", lambda _: self.edit_guide())
        self.notes = ttk.Label(left, text="", foreground=theme.MUTED, wraplength=360, justify="left")
        self.notes.pack(anchor="w", pady=(8, 0))

        right = ttk.Frame(body)
        body.add(right, weight=5)
        self.kpi_row = tk.Frame(right, bg=theme.BG)
        self.kpi_row.pack(fill="x")
        self.tabs = ttk.Notebook(right)
        self.tabs.pack(fill="both", expand=True, pady=(6, 0))
        self.top_tab = tk.Frame(self.tabs, bg=theme.PAPER, padx=14, pady=10)
        self.all_tab = ttk.Frame(self.tabs, padding=8)
        self.quality_tab = tk.Frame(self.tabs, bg=theme.PAPER, padx=14, pady=10)
        self.tabs.add(self.top_tab, text="핵심 발견")
        self.tabs.add(self.all_tab, text="전체 분석")
        self.tabs.add(self.quality_tab, text="데이터 품질")
        self.top_list = tk.Frame(self.top_tab, bg=theme.PAPER)
        self.top_list.pack(fill="x")
        self.top_picture = ttk.Label(self.top_tab, background=theme.PAPER)
        self.top_picture.pack(anchor="w", pady=(8, 0))
        self.empty = tk.Label(self.top_tab, text="엑셀 파일을 열면 자동으로 분석합니다.\n\n"
                              "· 제목 줄·병합 셀·합계 행은 알아서 건너뜁니다.\n"
                              "· ‘1월 | 2월 | …’처럼 월이 열로 된 표도 읽습니다.\n"
                              "· 결과는 HTML·Excel·PPT(회사 양식) 보고서로 저장할 수 있습니다.",
                              bg=theme.PAPER, fg=theme.MUTED, justify="left", font=(family, 11))
        self.empty.pack(anchor="w", pady=20)

        split = ttk.PanedWindow(self.all_tab, orient="horizontal")
        split.pack(fill="both", expand=True)
        self.finding_list = ttk.Treeview(split, show="tree headings", height=16)
        self.finding_list.heading("#0", text="분석 (종류)")
        self.finding_list.column("#0", width=250, minwidth=180)
        self.finding_list.bind("<<TreeviewSelect>>", self.show_finding)
        split.add(self.finding_list, weight=1)
        detail = tk.Frame(split, bg=theme.PAPER, padx=12, pady=8)
        split.add(detail, weight=3)
        self.detail = detail
        self.detail_width = 620
        detail.bind("<Configure>", self.resize_detail)
        self.detail_title = tk.Label(detail, text="", bg=theme.PAPER, fg=theme.INK, font=(family, 12, "bold"),
                                     wraplength=620, justify="left", anchor="w")
        self.detail_title.pack(fill="x")
        self.detail_text = tk.Label(detail, text="", bg=theme.PAPER, fg=theme.INK, font=(family, 10),
                                    wraplength=620, justify="left", anchor="w")
        self.detail_text.pack(fill="x", pady=(4, 6))
        self.detail_picture = ttk.Label(detail, background=theme.PAPER)
        self.detail_picture.pack(anchor="w")
        self.quality_text = tk.Label(self.quality_tab, text="", bg=theme.PAPER, fg=theme.INK, font=(family, 11),
                                     justify="left", anchor="nw", wraplength=760)
        self.quality_text.pack(fill="both", expand=True)

        out = ttk.Frame(root, padding=(14, 4, 14, 10))
        out.pack(fill="x", side="bottom", before=body)
        ttk.Label(out, text="보고서 저장").pack(side="left")
        self.export_buttons = []
        for text, kinds in (("HTML", ["html"]), ("Excel", ["xlsx"]), ("PPT (회사 양식)", ["pptx"]),
                            ("모두 저장", ["html", "xlsx", "pptx"])):
            b = ttk.Button(out, text=text, command=lambda k=kinds: self.export(k), state="disabled",
                           style="Primary.TButton" if len(kinds) == 3 else "TButton")
            b.pack(side="left", padx=(8 if not self.export_buttons else 4, 0))
            self.export_buttons.append(b)
        self.where = ttk.Label(out, text="", foreground=theme.MUTED)
        self.where.pack(side="left", padx=(12, 0))
        if project is None:
            ttk.Button(out, text="저장 위치 변경", command=self.choose_folder).pack(side="right")
        ttk.Label(root, textvariable=self.status, foreground=theme.MUTED, padding=(14, 0, 14, 4)).pack(
            anchor="w", side="bottom", before=out)
        self.top_tab.bind("<Configure>", self.reflow)
        self._enable_drop()
        self.timer = root.after(100, self.poll)

    # ------------------------------------------------------------ input
    def _enable_drop(self):
        target = self.root.winfo_toplevel()
        if not hasattr(target, "drop_target_register"):
            return
        try:
            target.drop_target_register("DND_Files")
            target.dnd_bind("<<Drop>>", self.dropped)
            self.file_label.configure(text="분석할 엑셀(.xlsx)·CSV 파일을 여세요. 창에 끌어다 놓아도 됩니다.")
        except Exception:
            pass

    def dropped(self, event):
        try:
            paths = self.root.tk.splitlist(event.data)
        except Exception:
            return
        if paths:
            self.load(Path(paths[0]))

    def choose_file(self):
        start = str(self.path.parent) if self.path else None
        name = filedialog.askopenfilename(parent=self.root, title="분석할 엑셀 파일", filetypes=FILETYPES,
                                          initialdir=start)
        if name:
            self.load(Path(name))

    def choose_folder(self):
        name = filedialog.askdirectory(parent=self.root, title="보고서를 저장할 폴더")
        if name:
            self.out_dir = Path(name)
            self.where.configure(text=f"저장 위치 · {self.out_dir}")

    def output_folder(self):
        if self.project is not None:
            return self.project.output_dir("excel_insight")
        if self.out_dir:
            return self.out_dir
        folder = self.path.parent / "데이터리포트_결과"
        return folder

    def open_path(self, path):
        self.load(Path(path))

    def load(self, path, sheet=None):
        if self.busy:
            return
        path = Path(path)
        try:
            sheets = data.sheet_names(path)
            chosen = sheet or data.best_sheet(path)
        except Exception as exc:
            messagebox.showerror(TITLE, f"파일을 열 수 없습니다.\n\n{exc}", parent=self.root)
            return
        self.path = path
        if self.project is not None:
            try:
                self.project.add_inputs([path])
            except Exception:
                pass
        self.sheet_box.configure(values=sheets, state="readonly" if len(sheets) > 1 else "disabled")
        self.sheet.set(chosen or "")
        self.file_label.configure(text=f"{path.name}", foreground=theme.INK)
        self.guide = Guide.from_dict(self.settings.get(self._key(path, chosen)))
        guide = self.guide.copy()
        self.start(lambda: self._read_and_analyze(path, chosen, guide),
                   f"‘{path.name}’ 구조를 파악하고 분석하는 중…"
                   + (f" (저장된 분석 조건 {guide.count()}개 적용)" if not guide.empty else ""))

    def _key(self, path, sheet):
        return f"{Path(path).name}|{sheet}"

    def _read_and_analyze(self, path, sheet, guide):
        try:
            ds = data.load(path, sheet, guide=guide)
        except ValueError as exc:
            if not guide.filters:
                raise
            bare = guide.copy()
            bare.filters = []
            raise ConditionError(str(exc), data.load(path, sheet, guide=bare)) from exc
        result = engine.analyze(ds, guide)
        charts = report.charts_for(result)
        return ds, result, charts

    # ------------------------------------------------------------ work
    @property
    def busy(self):
        return self.worker is not None and self.worker.is_alive()

    def start(self, job, message):
        self.status.set(message)
        for b in [self.open_button, self.rerun_button, self.guide_button, *self.export_buttons]:
            b.configure(state="disabled")

        def run():
            try:
                self.events.put(("ok", job()))
            except Exception as exc:  # shown to the user, never crashes the window
                self.events.put(("error", exc))
        # Tk objects must only be freed on this (the window's) thread.  Collect leftovers
        # here and keep the cycle collector off while the worker runs, so it cannot free a
        # Tk variable from the worker thread (Tcl_AsyncDelete / 'main thread' errors).
        gc.collect()
        gc.disable()
        self.worker = threading.Thread(target=run, daemon=True)
        self.worker.start()

    def poll(self):
        try:
            while True:
                kind, value = self.events.get_nowait()
                if self.worker is not None:
                    self.worker.join()
                gc.enable()
                gc.collect()
                self.open_button.configure(state="normal")
                if kind == "error":
                    if isinstance(value, ConditionError):
                        self.dataset = value.dataset
                        self.status.set(f"{value} ‘분석 조건 알려주기’에서 조건을 고쳐 주세요.")
                    else:
                        self.status.set(f"분석하지 못했습니다 · {value}")
                    if self.dataset:
                        self.rerun_button.configure(state="normal")
                        self.guide_button.configure(state="normal")
                    continue
                if isinstance(value, tuple) and len(value) == 3:
                    self.show(*value)
                elif isinstance(value, list):
                    self.exported(value)
        except queue.Empty:
            pass
        if not self.closed:
            self.timer = self.root.after(100, self.poll)

    def rerun(self):
        if not self.dataset:
            return
        key = self._key(self.path, self.dataset.sheet)
        if self.guide.empty:
            self.settings.pop(key, None)
        else:
            self.settings[key] = self.guide.to_dict()
        save_settings(self.settings)
        guide, sheet = self.guide.copy(), self.dataset.sheet
        self.start(lambda: self._read_and_analyze(self.path, sheet, guide), "다시 분석하는 중…")

    def edit_guide(self):
        if not self.dataset or self.busy:
            return
        new = GuideDialog(self.root, self.dataset, self.guide).show()
        if new is not None:
            self.guide = new
            self.rerun()

    def change_kind(self, _=None):
        selected = self.columns.selection()
        if not selected or not self.dataset:
            return
        col = self.dataset.columns[int(selected[0])]
        if self.kind.get() != col.kind:
            self.guide.kinds[col.name] = self.kind.get()
            self.rerun()

    # ------------------------------------------------------------ show
    def show(self, ds, result, charts):
        self.dataset, self.result, self.charts = ds, result, charts
        self.photos = {}
        self.columns.delete(*self.columns.get_children())
        for i, c in enumerate(ds.columns):
            how = c.agg if c.kind in (data.NUMBER, data.RATE) else ""
            self.columns.insert("", "end", iid=str(i), text=c.name,
                                values=(c.kind, how, f"{c.missing}" if c.missing else ""))
        span = data.date_span(ds)
        self.summary.configure(text=f"시트 ‘{ds.sheet}’ · 머리글 {ds.header_row}행 · {ds.rows:,}행 · {len(ds.columns)}열"
                               + (f" · {span[0]:%Y.%m.%d}~{span[1]:%Y.%m.%d}" if span else ""))
        self.notes.configure(text="\n".join("· " + n for n in ds.notes))
        self.show_guide()
        for w in self.kpi_row.winfo_children():
            w.destroy()
        family = theme.font_family(self.root)
        for k, v in result.kpis:
            box = tk.Frame(self.kpi_row, bg=theme.PAPER, highlightbackground=theme.LINE, highlightthickness=1,
                           padx=12, pady=6)
            box.pack(side="left", padx=(0, 6))
            tk.Label(box, text=k, bg=theme.PAPER, fg=theme.MUTED).pack(anchor="w")
            tk.Label(box, text=v, bg=theme.PAPER, fg=theme.INK, font=(family, 13, "bold")).pack(anchor="w")
        for w in self.top_list.winfo_children():
            w.destroy()
        self.empty.pack_forget()
        if not result.top:
            tk.Label(self.top_list, text="눈에 띄는 차이·변화를 찾지 못했습니다. 열 판단을 확인해 보세요.",
                     bg=theme.PAPER, fg=theme.MUTED, font=(family, 11)).pack(anchor="w")
        self.top_rows = []
        for i, f in enumerate(result.top, 1):
            row = tk.Frame(self.top_list, bg=theme.PAPER, cursor="hand2", padx=6, pady=4)
            row.pack(fill="x")
            color = report.TONE[f.tone][0]
            tag = tk.Label(row, text=f" {f.kind} ", bg=color, fg="white", font=(family, 9, "bold"))
            tag.pack(side="left", anchor="n", pady=2)
            text = tk.Label(row, text=f"{i}. {f.headline}", bg=theme.PAPER, fg=theme.INK, font=(family, 11),
                            wraplength=760, justify="left", anchor="w")
            text.pack(side="left", fill="x", padx=(8, 0))
            for w in (row, tag, text):
                w.bind("<Button-1>", lambda _e, k=f.key, r=row: self.pick_top(k, r))
            self.top_rows.append((f.key, row, text))
        self.finding_list.delete(*self.finding_list.get_children())
        for f in result.findings:
            self.finding_list.insert("", "end", iid=f.key, text=f"[{f.kind}] {f.title}")
        self.quality_text.configure(
            text="데이터 품질\n" + "\n".join("· " + q for q in result.quality)
            + "\n\n엑셀을 읽은 방식\n" + ("\n".join("· " + n for n in ds.notes) or "· 특별히 바꾼 내용이 없습니다."))
        self.reflow()
        if result.top:
            self.pick_top(result.top[0].key, self.top_rows[0][1])
        if result.findings:
            self.finding_list.selection_set(result.findings[0].key)
        self.tabs.select(self.top_tab)
        self.rerun_button.configure(state="normal")
        self.guide_button.configure(state="normal")
        for b in self.export_buttons:
            b.configure(state="normal")
        self.where.configure(text=f"저장 위치 · {self.output_folder()}")
        self.status.set(f"분석 완료 · 발견 {len(result.findings)}건 · 핵심 {len(result.top)}건. "
                        "판단이 틀렸으면 왼쪽에서 열 종류를 바꾸거나 ‘분석 조건’에서 직접 알려 주세요.")

    def reflow(self, event=None):
        width = max(320, (event.width if event else self.top_tab.winfo_width()) - 110)
        for _, _, text in getattr(self, "top_rows", []):
            text.configure(wraplength=width)

    def show_guide(self):
        lines = self.guide.describe()
        if self.guide.title:
            lines.insert(0, f"제목 · {self.guide.title}")
        if lines:
            shown = lines[:4] + ([f"… 외 {len(lines) - 4}개"] if len(lines) > 4 else [])
            self.guide_text.configure(text="직접 정한 분석 조건 (눌러서 수정)\n" + "\n".join("· " + t for t in shown),
                                      bg="#FBEEF1", padx=8, pady=6)
            self.guide_button.configure(text="분석 조건 · 적용 중")
        else:
            self.guide_text.configure(text="", bg=theme.BG, padx=0, pady=0)
            self.guide_button.configure(text="분석 조건 알려주기")

    def photo(self, key, width=700, height=330):
        key_size = (key, width, height)
        if key_size in self.photos:
            return self.photos[key_size]
        png = self.charts.get(key)
        if not png:
            return None
        from io import BytesIO

        from PIL import Image, ImageTk
        image = Image.open(BytesIO(png))
        scale = min(width / image.width, height / image.height, 1.0)
        if scale < 1.0:
            image = image.resize((int(image.width * scale), int(image.height * scale)), Image.LANCZOS)
        self.photos[key_size] = ImageTk.PhotoImage(image, master=self.root)
        return self.photos[key_size]

    def pick_top(self, key, row):
        for _, r, t in self.top_rows:
            r.configure(bg=theme.PAPER)
            t.configure(bg=theme.PAPER)
        row.configure(bg="#FBEEF1")
        for child in row.winfo_children():
            if isinstance(child, tk.Label) and child.cget("fg") == theme.INK:
                child.configure(bg="#FBEEF1")
        self.root.update_idletasks()
        width = max(320, self.top_tab.winfo_width() - 40)
        height = max(180, self.top_tab.winfo_height() - self.top_list.winfo_reqheight() - 40)
        self.top_picture.configure(image=self.photo(key, width, min(height, 420)) or "")

    def show_finding(self, _=None):
        sel = self.finding_list.selection()
        if not sel or not self.result:
            return
        f = next(x for x in self.result.findings if x.key == sel[0])
        self.detail_title.configure(text=f.headline)
        self.detail_text.configure(text="\n".join("· " + d for d in f.details))
        self.detail_picture.configure(image=self.photo(f.key, self.detail_width, 360) or "")

    def resize_detail(self, event):
        width = max(300, event.width - 28)
        if abs(width - self.detail_width) < 24:
            return
        self.detail_width = width
        self.detail_title.configure(wraplength=width)
        self.detail_text.configure(wraplength=width)
        self.show_finding()

    def show_column(self, _=None):
        sel = self.columns.selection()
        if not sel or not self.dataset:
            return
        c = self.dataset.columns[int(sel[0])]
        self.kind.set(c.kind)
        self.kind_box.configure(state="readonly")
        sample = ", ".join(v for v in dict.fromkeys(r for r in c.raw if r) if v)[:80]
        self.column_note.configure(text=f"‘{c.name}’ · {c.note}\n예: {sample}")

    # ------------------------------------------------------------ export
    def export(self, kinds):
        if not self.result:
            return
        folder = self.output_folder()
        result, charts = self.result, self.charts

        def job():
            folder.mkdir(parents=True, exist_ok=True)
            writers = {"html": report.write_html, "xlsx": report.write_xlsx, "pptx": report.write_pptx}
            result.stem = None
            return [writers[k](result, folder, charts) for k in kinds]
        self.start(job, "보고서를 저장하는 중…")

    def exported(self, paths):
        self.rerun_button.configure(state="normal")
        self.guide_button.configure(state="normal")
        for b in self.export_buttons:
            b.configure(state="normal")
        self.status.set("저장 완료 · " + " / ".join(p.name for p in paths))
        if messagebox.askyesno(TITLE, "보고서를 저장했습니다.\n\n" + "\n".join(p.name for p in paths)
                               + f"\n\n위치: {paths[0].parent}\n\n지금 열어 볼까요?", parent=self.root):
            for p in paths:
                open_local(p)

    def panel_shown(self):
        pass

    def close_panel(self):
        self.closed = True
        gc.enable()
        try:
            self.root.after_cancel(self.timer)
        except tk.TclError:
            pass


def build_panel(parent, project, tool):
    return InsightApp(parent, project, tool)


def standalone(argv=None):
    """Window for DataReport.exe: no analysis case, reports next to the opened file."""
    argv = argv if argv is not None else sys.argv[1:]
    try:
        from tkinterdnd2 import TkinterDnD
        root = TkinterDnD.Tk()
    except Exception:
        root = tk.Tk()
    root.title(TITLE)
    root.geometry("1280x820")
    theme.apply(root)
    app = InsightApp(root)
    root.protocol("WM_DELETE_WINDOW", lambda: (app.close_panel(), root.destroy()))
    files = [a for a in argv if not a.startswith("-")]
    if files:
        root.after(200, lambda: app.load(Path(files[0])))
    root.mainloop()


if __name__ == "__main__":
    standalone()
