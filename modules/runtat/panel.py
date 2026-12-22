"""Run · TAT 현황 화면.  읽기는 다른 스레드(runtat_load), 문구는 runtat_view, 저장은 runtat_store."""
import gc
import queue
import sys
import threading
import tkinter as tk
import webbrowser
from datetime import date, datetime
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import mes_reader as M
import preview
import runtat_load as L
import runtat_view as V
import runtat_report as R
from runtat_mapping import MappingPage
from runtat_report_page import ReportPage
from runtat_store import Store
from suite import theme

FILL = {"over": theme.RED_SOFT, "soon": theme.YELLOW_SOFT, "check": "#e9e2fa", "unknown": "#e6e6e6", "plain": theme.PAPER}
COLUMNS = [("#0", "순위 · LOT", 14), ("kind", "모델 · 목적", 21), ("verdict", "판정", 13), ("spent", "지금 / 목표", 12),
           ("finish", "예상 완성", 15), ("note", "이유 · 메모", 32)]
WATCH_MS = 2000
RETRY_MS = 5000                         # 저장하지 못한 메모를 다시 저장해 보는 간격


def parse_ref(words):
    """'2026-12-18'이면 그날 끝까지, 시각까지 쓰면 그 시각, 비우면 None(지금)."""
    words = words.strip()
    if not words:
        return None
    for kind in (date, datetime):
        try:
            return kind.fromisoformat(words)
        except ValueError:
            pass
    raise ValueError("2026-12-18 또는 2026-12-18 08:00처럼 적어 주세요.")


class RunTat:
    def __init__(self, parent, project, store=None):
        self.project, self.store = project, store or Store()
        self.view = None                    # 지금 화면의 Loaded
        self.rows, self.shown = [], {}      # 화면 순서의 Row 전부 · {줄 id: Row}
        self.current = None                 # 메모 칸이 가리키는 (번호, 모델코드)
        self.worker = self.pending = None
        self.answers = queue.Queue()
        self.closed = self.gc_off = False
        self.discard = False                # 저장 못 한 메모를 버리고 닫겠다고 답함
        self.failed = None                  # 자동으로 다시 읽다 실패한 파일의 signature
        self.settling = None                # 저장이 끝났는지 보려고 한 번 더 기다리는 signature
        self.chip = 0
        self.timers = {}
        family = theme.font_family(parent)
        self.page = ttk.Frame(parent, padding=6)
        self.page.pack(fill="both", expand=True)
        self.page.columnconfigure(0, weight=1)
        self.page.rowconfigure(1, weight=1)
        bar = tk.Frame(self.page, bg=theme.ZONE, padx=10, pady=6, highlightbackground=theme.CONTROL, highlightthickness=1)
        bar.grid(row=0, column=0, sticky="ew")
        tk.Label(bar, text="Run · TAT 현황", bg=theme.ZONE, fg=theme.INK, font=(family, 13, "bold")).pack(side="left", padx=(0, 10))
        self.buttons = {}
        for label, command, style in (("파일 열기", self.ask_file, "Primary.TButton"), ("붙여넣기", self.paste, "TButton"),
                                      ("다시 읽기", self.reload, "TButton"), ("열 맞추기", self.open_mapping, "TButton"),
                                      ("기준 시각", self.ask_ref, "TButton"), ("원본 표 보기", self.open_original, "TButton")):
            self.buttons[label] = ttk.Button(bar, text=label, command=command, style=style)
            self.buttons[label].configure(padding=(8, 5))
            self.buttons[label].pack(side="left", padx=(0, 5))
        self.deck = ttk.Frame(self.page)
        self.deck.grid(row=1, column=0, sticky="nsew", pady=(6, 0))
        self.deck.columnconfigure(0, weight=1)
        self.deck.rowconfigure(0, weight=1)
        self.message = tk.StringVar(parent)
        self.message_label = tk.Label(self.page, textvariable=self.message, bg=theme.RED_SOFT, fg=theme.RED_INK, anchor="w", justify="left", padx=10, pady=5)
        self.unsaved = tk.StringVar(parent)
        self.unsaved_bar = tk.Frame(self.page, bg=theme.RED_SOFT, padx=10, pady=3)
        ttk.Button(self.unsaved_bar, text="지금 다시 저장", command=self.save_note).pack(side="right", padx=(8, 0))
        unsaved_label = tk.Label(self.unsaved_bar, textvariable=self.unsaved, bg=theme.RED_SOFT, fg=theme.RED_INK, anchor="w", justify="left")
        unsaved_label.pack(side="left", fill="x", expand=True)

        def wrap(event):
            self.message_label.configure(wraplength=max(300, event.width - 40))
            unsaved_label.configure(wraplength=max(300, event.width - 190))
        self.page.bind("<Configure>", wrap)
        self.mapping = self.mapping_source = None
        self.report = None                  # 열려 있는 보고용 1장 화면
        self.report_words = None            # (내용 번호, 다듬은 문구): 돌아갔다 다시 열어도 남게
        self._start_page(family)
        self._main_page(family)
        for widget in (self.start, self.tree):
            widget.bind("<Control-v>", lambda _: self.paste())
            widget.bind("<Control-V>", lambda _: self.paste())
        self.show_page()
        self._later("answers", 80, self._collect)
        self._later("watch", WATCH_MS, self._watch)

    # ── 배치 ─────────────────────────────────────────────────────────────────────────────────────
    def _start_page(self, family):
        self.start = tk.Frame(self.deck, bg=theme.PAPER, takefocus=1, highlightthickness=0)
        box = tk.Frame(self.start, bg=theme.PAPER)
        box.place(relx=.5, rely=.45, anchor="center")
        tk.Label(box, text="MES 일정 Excel을 열면\n목표를 넘은 LOT부터 보여 드려요", bg=theme.PAPER, fg=theme.INK, font=(family, 17, "bold")).pack(pady=(0, 14))
        row = tk.Frame(box, bg=theme.PAPER)
        row.pack()
        ttk.Button(row, text="파일 열기", style="Primary.TButton", command=self.ask_file).pack(side="left", padx=4)
        ttk.Button(row, text="붙여넣기 (Ctrl+V)", command=self.paste).pack(side="left", padx=4)
        ttk.Button(row, text="예제 보기 (가짜 데이터)", command=self.open_example).pack(side="left", padx=4)
        self.recent_button = ttk.Button(box, command=self.open_recent)
        self.recent_button.pack(pady=(10, 0))
        tk.Label(box, text="파일이 다시 저장되면 자동으로 새로 읽어요. 원본 Excel은 바꾸지 않아요.\n"
                           "붙여넣을 때는 제목 세 줄까지 함께 복사해 주세요.", bg=theme.PAPER, fg=theme.MUTED).pack(pady=(14, 0))
        self.start_state = tk.StringVar(self.start)
        tk.Label(box, textvariable=self.start_state, bg=theme.PAPER, fg=theme.BLUE_INK, font=(family, 11, "bold")).pack(pady=(10, 0))

    def _main_page(self, family):
        self.main = page = ttk.Frame(self.deck)
        page.columnconfigure(0, weight=1)
        page.rowconfigure(3, weight=1)
        self.headline = tk.StringVar(page)
        self.state = tk.StringVar(page)
        tk.Label(page, textvariable=self.headline, bg=theme.PAPER, fg=theme.INK, anchor="w", font=(family, 14, "bold")).grid(row=0, column=0, sticky="ew")
        line = ttk.Frame(page)
        line.grid(row=1, column=0, sticky="ew", pady=(0, 4))
        self.report_button = ttk.Button(line, text="보고용 1장", command=self.open_report, padding=(8, 1))
        self.report_button.pack(side="right", padx=(8, 0))
        self.find = tk.StringVar(page)
        ttk.Entry(line, textvariable=self.find, width=14).pack(side="right")
        ttk.Label(line, text="LOT 찾기").pack(side="right", padx=(8, 4))
        self.find.trace_add("write", lambda *_: self.fill())
        ttk.Label(line, textvariable=self.state, foreground=theme.MUTED, anchor="w", width=10).pack(side="left", fill="x", expand=True)
        chips = tk.Frame(page, bg=theme.PAPER)
        chips.grid(row=2, column=0, sticky="ew", pady=(0, 5))
        self.chips = []
        for i, (name, _, color) in enumerate(V.CHIPS):
            chips.columnconfigure(i, weight=1, uniform="chip")
            b = tk.Button(chips, bg=FILL[color], activebackground=FILL[color], fg=theme.INK, relief="solid", bd=1, padx=0, pady=2, width=1,
                          highlightthickness=2, highlightbackground=theme.PAPER, font=(family, 10, "bold"), command=lambda i=i: self.choose(i))
            b.grid(row=0, column=i, sticky="ew")
            self.chips.append(b)
        table = ttk.Frame(page)
        table.grid(row=3, column=0, sticky="nsew")
        table.columnconfigure(0, weight=1)
        table.rowconfigure(0, weight=1)
        self.tree = ttk.Treeview(table, columns=[c for c, *_ in COLUMNS[1:]], show="tree headings", height=4, selectmode="browse")
        ttk.Style(page).configure("RunTat.Treeview", rowheight=26, indent=0)
        ttk.Style(page).map("RunTat.Treeview", background=[("disabled", theme.BG)])      # 고른 줄도 판정 색이 가려지지 않게 (굵은 글자로 표시)
        self.tree.configure(style="RunTat.Treeview")
        for c, name, _ in COLUMNS:
            self.tree.heading(c, text=name, anchor="w")
            self.tree.column(c, anchor="w", stretch=False, minwidth=40)
        for color, fill in FILL.items():
            self.tree.tag_configure(color, background=fill)
        self.tree.tag_configure("chosen", font=(family, 10, "bold"), foreground=theme.BLUE_INK)
        y = ttk.Scrollbar(table, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=y.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        y.grid(row=0, column=1, sticky="ns")
        self.empty = tk.Label(self.tree, bg=theme.PAPER, fg=theme.MUTED)
        self.tree.bind("<Configure>", self._fit)
        self.tree.bind("<<TreeviewSelect>>", lambda _: self.show_detail())
        low = ttk.Frame(page)
        low.grid(row=4, column=0, sticky="ew", pady=(5, 0))
        low.columnconfigure(0, weight=3, uniform="low")
        low.columnconfigure(1, weight=1, uniform="low")
        self.detail = tk.Text(low, height=6, width=20, wrap="word", bg=theme.SUBTLE, fg=theme.INK, relief="solid", bd=1, padx=8, pady=4,
                              highlightthickness=0, font=(family, 10), cursor="arrow", state="disabled")
        self.detail.tag_configure("제목", font=(family, 11, "bold"), rmargin=16)
        self.detail.tag_configure("본문", rmargin=16)
        self.detail.tag_configure("주의", foreground=theme.RED_INK, lmargin2=12, rmargin=16)      # 오른쪽은 스크롤 막대 자리
        self.detail.grid(row=0, column=0, sticky="nsew")
        y2 = ttk.Scrollbar(low, orient="vertical", command=self.detail.yview)
        self.detail.configure(yscrollcommand=lambda a, b: (y2.set(a, b), y2.place(in_=self.detail, relx=1, rely=0, relheight=1, anchor="ne")
                                                           if float(a) > 0 or float(b) < 1 else y2.place_forget()))
        side = ttk.Frame(low)
        side.grid(row=0, column=1, sticky="nsew", padx=(6, 0))
        side.columnconfigure(0, weight=1)
        side.rowconfigure(1, weight=1)
        self.note_state = tk.StringVar(page)
        ttk.Label(side, textvariable=self.note_state, foreground=theme.MUTED, width=10).grid(row=0, column=0, sticky="ew")
        self.note = tk.Text(side, height=4, width=10, wrap="word", bg=theme.PAPER, fg=theme.INK, relief="solid", bd=1, padx=6, pady=4,
                            highlightthickness=0, font=(family, 10), undo=True)
        self.note.grid(row=1, column=0, sticky="nsew")
        self.note.bind("<<Modified>>", self._note_changed)
        self.note.bind("<FocusOut>", lambda _: self.save_note())

    def _fit(self, event):
        """여섯 열을 항상 폭에 맞춤: 가로 스크롤이 없으므로 순위 · LOT이 사라지지 않는다."""
        total, left = sum(w for *_, w in COLUMNS), event.width - 2
        for c, _, w in COLUMNS[:-1]:
            size = event.width * w // total
            self.tree.column(c, width=size)
            left -= size
        self.tree.column(COLUMNS[-1][0], width=left)

    def show_page(self):
        """시작 · 열 맞추기 · 본 화면 중 하나."""
        for w in (self.start, self.main):
            w.grid_remove()
        now = self.mapping.frame if self.mapping else self.report.frame if self.report else self.main if self.view else self.start
        now.grid(row=0, column=0, sticky="nsew")
        if now is self.start:
            last = self.store.last_file()
            if last and last.is_file():
                self.recent_button.configure(text=f"최근 파일 다시 열기 · {last.name}")
                self.recent_button.pack_configure()
            else:
                self.recent_button.pack_forget()
            self.start.focus_set()
        self._enable()

    def _enable(self):
        aside = self.mapping or self.report
        for name in ("다시 읽기", "기준 시각", "원본 표 보기"):
            self.buttons[name].configure(state="normal" if self.view and not aside else "disabled")
        self.buttons["열 맞추기"].configure(state="normal" if self.view and not aside and self.view.source.kind != "예제" else "disabled")

    def warn(self, text=""):
        self.message.set(text)
        if text:
            self.message_label.grid(row=2, column=0, sticky="ew", pady=(4, 0))
        else:
            self.message_label.grid_remove()

    # ── 가져오기 ──────────────────────────────────────────────────────────────────────────────────
    def ask_file(self):
        path = filedialog.askopenfilename(title="MES 일정 Excel", filetypes=[("Excel", "*.xlsx *.xlsm")], parent=self.page)
        if path:
            self.open_path(path)

    def open_path(self, path):
        self.begin(L.Source("파일", Path(path)))

    def open_recent(self):
        last = self.store.last_file()
        if last:
            self.open_path(last)

    def open_example(self):
        self.begin(L.Source("예제", L.EXAMPLE))

    def paste(self):
        try:
            data = L.clipboard(self.page)
        except (L.PasteError, OSError) as error:
            self.warn(str(error))
        else:
            self.begin(L.Source("붙여넣기", data=data))
        return "break"

    def reload(self, ref="그대로"):
        if self.view:
            self.begin(self.view.source, self.view.ref if ref == "그대로" else ref)

    def ask_ref(self):
        words = simpledialog.askstring("기준 시각", "어느 시점으로 볼까요?\n예: 2026-12-18 08:00 (날짜만 쓰면 그날 끝까지, 비우면 지금)", parent=self.page)
        if words is None:
            return
        try:
            self.reload(parse_ref(words))
        except ValueError as error:
            self.warn(str(error))

    def begin(self, source, ref=None, auto=False, **options):
        """읽기 시작.  읽는 중에 또 부르면 마지막 요청만 이어서 한다."""
        if self.closed:
            return
        if self.worker:
            if not auto:
                self.pending = (source, ref, options)
            return
        self.save_note()
        self._say(f"{source.name} 읽는 중…")
        gc.collect()                                    # Tk 객체는 주 스레드에서만 지워야 하므로 읽는 동안 자동 정리를 끔
        if gc.isenabled():
            gc.disable()
            self.gc_off = True

        def work():
            try:
                answer = L.load(source, self.store, ref, **options)
            except Exception as error:                  # 화면에 알리고 이전 결과는 그대로 둠
                answer = error
            self.answers.put((source, auto, answer))
        self.worker = threading.Thread(target=work, name="runtat-read", daemon=True)
        self.worker.start()

    def _say(self, text):
        self.state.set(text)
        self.start_state.set(text)

    def _collect(self):
        try:
            source, auto, answer = self.answers.get_nowait()
        except queue.Empty:
            pass
        else:
            self._finish_worker()
            if self.pending:                            # 그사이 다른 파일을 골랐으면 이 결과는 버림
                (source, ref, options), self.pending = self.pending, None
                self.begin(source, ref, **options)
            else:
                self._arrived(source, auto, answer)
        self._later("answers", 80, self._collect)

    def _finish_worker(self):
        self.worker.join()
        self.worker = None
        if self.gc_off:
            gc.enable()
            self.gc_off = False

    def _arrived(self, source, auto, answer):
        self.start_state.set("")
        if isinstance(answer, L.Loaded):
            self.failed = None
            self.warn()
            if self.mapping:
                self.close_mapping()
            if self.report:
                self.close_report()
            fresh = not self.view or (self.view.source.kind, self.view.source.path) != (source.kind, source.path)
            self.show(answer, fresh)
            return
        if auto and self.view:
            self.failed = L.signature(source.path)
        kept = f" 아래는 {self.view.at:%m-%d %H:%M}에 읽은 {self.view.source.name} 내용이에요." if self.view else ""
        if self.mapping and source is self.mapping_source:
            self.mapping.message.set(str(answer))       # 고르던 열은 그대로 둠
        elif isinstance(answer, L.NeedLayout) and not auto:
            self.open_mapping(source, answer)
        elif isinstance(answer, (M.ReadError, L.PasteError, L.NeedLayout)):
            self.warn(("바뀐 파일을 읽지 못했어요: " if auto else "") + str(answer) + kept)
        else:
            self.warn(f"{source.name}: 읽는 중 문제가 생겼어요 ({type(answer).__name__}: {answer}).{kept}")
        self._show_state()

    def _watch(self):
        """열어 둔 파일이 다시 저장되면(또는 날짜가 바뀌면) 다시 읽음."""
        if self.report:                                 # 보고용 1장은 연 때의 내용으로 고정: 다시 읽지 않고 알리기만
            now = L.signature(self.view.source.path) if self.view.source.kind == "파일" else None
            if now and now not in (self.view.signature, self.failed) and not self.message.get():
                self.warn("원본 파일이 다시 저장됐어요. 이 보고용 1장은 그 전 내용이에요. [← 돌아가기]를 누르면 새로 읽어요.")
        elif not self.worker and not self.mapping and self.view and self.page.winfo_ismapped():
            view = self.view
            if view.source.kind == "파일":
                now = L.signature(view.source.path)
                if now and now not in (view.signature, self.failed):
                    if now == self.settling:            # 두 번 연속 같으면 저장이 끝난 것
                        self.settling = None
                        self.begin(view.source, view.ref, auto=True)
                    else:
                        self.settling = now
            if not self.worker and view.ref is None and view.source.kind != "예제" and view.result.ref.date() != date.today() and not self.failed:
                self.begin(view.source, None, auto=True)
        self._later("watch", WATCH_MS, self._watch)

    # ── 보여주기 ──────────────────────────────────────────────────────────────────────────────────
    @property
    def notes(self):
        return self.store.example_notes if self.view and self.view.source.kind == "예제" else self.store.notes

    def show(self, view, fresh=True):
        self.save_note()
        keep = self.selected()
        keep = V.identity(keep) if keep and not fresh else None
        self.view, self.rows = view, V.ordered(view.rows)
        self.notes.reload()
        if fresh:
            self.chip = 0
            self.current = self.settling = None
            self.shown = {}                             # 이전 파일에서 고른 줄이 새 파일로 이어지지 않게
            self.find.set("")
        self.headline.set(V.headline(self.rows))
        for i, (b, (name, groups, _)) in enumerate(zip(self.chips, V.CHIPS)):
            b.configure(text=f"{name}\n{V.count(self.rows, groups)}")
        self._show_state()
        self.show_page()
        self.fill(keep)
        problems = V.file_problems(view.result)
        if no_goal := V.goal_source(view)[1]:
            problems.insert(0, no_goal)
        if self.notes.warning:
            problems.append(self.notes.warning)
        if problems:
            more = f" 외 {len(problems) - 3}가지" if len(problems) > 3 else ""
            self.warn("파일에서 먼저 볼 것: " + " · ".join(problems[:3]) + more)

    def _show_state(self):
        if not self.view:
            self.state.set("")
            return
        v = self.view
        how = {"파일": "저장되면 자동으로 다시 읽음", "붙여넣기": "자동 갱신 없음, 바뀌면 다시 붙여넣기", "예제": "전부 가짜 데이터"}[v.source.kind]
        goal = V.goal_source(v)[0]
        self.state.set(f"{v.source.name} · {v.result.ref_text} · {v.at:%H:%M}에 읽음 ({how})" + (f" · {goal}" if goal else ""))

    def choose(self, i):
        self.chip = i
        if self.find.get():
            self.find.set("")                           # trace가 다시 채움
        else:
            self.fill()

    def note_text(self, row):
        return self.notes.get(row.lot.lot, row.lot.model) if row.lot.lot else ""

    def line(self, row):
        note = " ".join(self.note_text(row).split())
        why = V.reason(self.view.result, row)
        name = "메모(저장 안 됨)" if row.lot.lot and self.notes.unsaved(row.lot.lot, row.lot.model) else "메모"
        return " · ".join(filter(None, (why, f"{name}: {note}" if note or name != "메모" else "")))

    def fill(self, keep=None):
        if not self.view:
            return
        if keep is None and (row := self.selected()):
            keep = V.identity(row)
        words = M.key(self.find.get())
        ref = self.view.result.ref
        self.tree.delete(*self.tree.get_children())
        self.shown, chosen = {}, None
        for rank, row in V.pick(self.rows, self.chip, self.find.get()):
            item = self.tree.insert("", "end", text=f"{rank}. {row.lot.lot or '(번호 없음)'}", tags=(V.COLOR.get(row.group, "plain"),),
                                    values=(V.kind(row), V.verdict(row), V.spent(row), V.finish(row, ref), self.line(row)))
            self.shown[item] = row
            if V.identity(row) == keep:
                chosen = item
        for i, b in enumerate(self.chips):
            b.configure(highlightbackground=theme.ACCENT if i == self.chip and not words else theme.PAPER)
        if self.shown:
            self.empty.place_forget()
        else:
            self.empty.configure(text="찾는 LOT이 없어요" if words else "해당하는 LOT이 없어요")
            self.empty.place(relx=.5, rely=.5, anchor="center")
        chosen = chosen or next(iter(self.shown), None)
        if chosen:
            self.tree.selection_set(chosen)
            self.tree.see(chosen)
        self.show_detail()

    def selected(self):
        chosen = self.tree.selection()
        return self.shown.get(chosen[0]) if chosen else None

    def show_detail(self):
        row = self.selected()
        for item, r in self.shown.items():
            tags = (V.COLOR.get(r.group, "plain"), *(("chosen",) if r is row else ()))
            if self.tree.item(item, "tags") != tags:
                self.tree.item(item, tags=tags)
        self.detail.configure(state="normal")
        self.detail.delete("1.0", "end")
        for kind, text in V.detail(self.view.result, row) if row else ():
            self.detail.insert("end", ("• " if kind == "주의" else "") + text + "\n", kind)
        if row and row.lot.lot:
            for model, text in self.notes.others(row.lot.lot, row.lot.model):
                self.detail.insert("end", f"번호가 같은 다른 모델({model or '빈 칸'})의 메모: {text}\n", "본문")
        self.detail.configure(state="disabled")
        target = (row.lot.lot, row.lot.model) if row and row.lot.lot else None
        if target != self.current or target is None:    # 같은 LOT이면 쓰던 글을 건드리지 않음
            self.save_note()
            self.current = target
            self.note.configure(state="normal")
            self.note.delete("1.0", "end")
            if target:
                self.note.insert("1.0", self.notes.get(*target))
            self.note.edit_reset()
            self.note.edit_modified(False)
            self.note.configure(state="normal" if target else "disabled")
            self.note_state.set("메모 · 아직 저장 안 됨" if target and self.notes.unsaved(*target) else "메모 (자동 저장)" if target else "LOT 번호가 없어 메모를 못 남겨요" if row else "메모")
        else:
            self._refresh_note()

    # ── 메모 ─────────────────────────────────────────────────────────────────────────────────────
    def _note_changed(self, _):
        if self.note.edit_modified() and self.current:
            self.note_state.set("메모 · 쓰는 중…")
            self._later("note", 800, self.save_note)

    def save_note(self):
        """쓰던 메모와 전에 저장하지 못한 메모를 모두 저장.  남은 메모가 없으면 True.  저장하지 못한 설정 · 목표도 다시 저장한다.
        실패한 글은 LOT별 초안으로 남으므로 다른 LOT · 파일로 옮겨도 되고, 저장될 때까지 다시 시도한다."""
        here = self.notes
        if self.current and self.note.edit_modified():
            here.keep(*self.current, self.note.get("1.0", "end-1c"))
            self.note.edit_modified(False)
        saved, problem = set(), None
        for notes in (self.store.notes, self.store.example_notes):
            try:
                done = notes.flush()
            except OSError as error:
                problem = error
            else:
                saved |= done if notes is here else set()
        self._show_unsaved(problem, self.store.retry())
        for item, row in self.shown.items():
            if row.lot.lot and (here.key(row.lot.lot, row.lot.model) in saved or here.unsaved(row.lot.lot, row.lot.model)):
                self.tree.set(item, "note", self.line(row))
        if self.current:
            if here.unsaved(*self.current):
                self.note_state.set("메모 · 아직 저장 안 됨")
            elif here.key(*self.current) in saved:
                self._refresh_note()
                self.note_state.set(f"메모 · {datetime.now():%H:%M} 저장됨")
            elif self.note_state.get().endswith("쓰는 중…"):
                self.note_state.set("메모 (자동 저장)")
        return problem is None

    def _refresh_note(self):
        """다른 창에서 바뀐 글을 메모 칸에 반영 (쓰는 중이면 건드리지 않음)."""
        text = self.notes.get(*self.current)
        if not self.note.edit_modified() and self.note.get("1.0", "end-1c").rstrip() != text:
            self.note.delete("1.0", "end")
            self.note.insert("1.0", text)
            self.note.edit_reset()
            self.note.edit_modified(False)

    def _drafts(self):
        return [(("예제 " if notes is self.store.example_notes else "") + d["lot"], d["text"])
                for notes in (self.store.notes, self.store.example_notes) for d in notes.drafts.values()]

    def _show_unsaved(self, problem, settings):
        """저장 안 된 것이 있는 동안 늘 보이는 줄.  다른 안내에 덮이지 않게 따로 둔다."""
        if problem is None and not settings:
            self.unsaved_bar.grid_remove()
            self.unsaved.set("")
            return
        words = []
        if problem:
            lots = [lot for lot, _ in self._drafts()]
            names = ", ".join(lots[:3]) + (f" 외 {len(lots) - 3}건" if len(lots) > 3 else "")
            words.append(f"{names} 메모를 저장하지 못했어요 ({problem.strerror or problem}). 쓴 글은 화면에 남아 있고, 저장될 때까지 자동으로 다시 시도해요.")
        if settings:
            names, error = " · ".join(name for name, _ in settings), settings[0][1]
            words.append(f"파일은 열었지만 다음에 쓸 {names} 저장을 못 했어요 ({error.strerror or error}). 저장되기 전에 프로그램을 닫으면 이전에 저장된 것을 써요.")
        self.unsaved.set("\n".join(words))
        self.unsaved_bar.grid(row=3, column=0, sticky="ew", pady=(4, 0))
        self._later("retry", RETRY_MS, self.save_note)

    # ── 원본 표 · 열 맞추기 ────────────────────────────────────────────────────────────────────────
    def open_original(self):
        """원본 표와 문제 칸을 HTML로 저장하고, 고른 LOT의 칸으로 연다."""
        view, row = self.view, self.selected()
        out = self.project.output_dir("runtat") / f"원본 표 확인_{Path(view.source.name).stem}.html"
        temp = out.with_name("." + out.name + ".tmp")
        try:
            temp.write_text(preview.result_html(view.book, view.result), encoding="utf-8")
            temp.replace(out)
        except OSError as error:
            self.warn(f"원본 표를 저장하지 못했어요 ({error.strerror or error}).")
            return None
        cell = ""
        if row:
            found = V.issues(view.result, row)
            cell = "#" + (found[0].cell if found else f"{M.get_column_letter(view.result.layout.fields['조회대상 LOT'])}{row.lot.row}")
        webbrowser.open(out.as_uri() + cell)
        return out

    def open_mapping(self, source=None, problem=None):
        self.save_note()
        if self.mapping:
            self.mapping.frame.destroy()
        if self.report:
            self.close_report()
        source = source or self.view.source
        self.mapping_source = source
        ref = self.view.ref if self.view and self.view.source is source else None
        book = problem.book if problem else self.view.book
        self.mapping = MappingPage(self.deck, self.store, book, problem and problem.error, None if problem else self.view.result.layout,
                                   lambda layout, name: self.begin(source, ref, layout=layout, save_as=name), self.close_mapping)
        self.warn()
        self.show_page()

    def close_mapping(self):
        if self.mapping:
            self.mapping.frame.destroy()
            self.mapping = None
        self.warn()
        self._show_state()
        self.show_page()

    # ── 보고용 1장 ─────────────────────────────────────────────────────────────────────────────────
    def open_report(self):
        """지금 화면의 기준 시각 · 보기 · 숫자로 고정한 한 장."""
        if self.worker:                                 # 곧 바뀔 내용으로 만들지 않는다
            self.warn("파일을 읽는 중이에요. 다 읽은 뒤에 다시 눌러 주세요.")
            return
        self.save_note()
        report = R.build(self.view, self.rows, self.chip, self.find.get(), self.note_text)
        kept = self.report_words
        words = kept[1] if kept and kept[0] == report.code else R.first_words(report)
        self.report = ReportPage(self.deck, report, words, lambda: self.project.output_dir("runtat"), self.close_report)
        self.warn()
        self.show_page()

    def close_report(self):
        self.report_words = self.report.report.code, self.report.words()
        self.report.close()
        self.report = None
        self.warn()
        self.show_page()

    # ── 허브 연결 ──────────────────────────────────────────────────────────────────────────────────
    def _later(self, name, ms, call):
        if name in self.timers:
            self.page.after_cancel(self.timers[name])
        if not self.closed:
            self.timers[name] = self.page.after(ms, call)

    def ready_to_reset(self):
        return not self.worker and self.save_note()

    def _draft_words(self):
        return "\n\n".join(f"[{lot}]\n{text or '(메모를 지움)'}" for lot, text in self._drafts())

    def may_close(self):
        """닫기 전에 허브가 묻는다.  저장 못 한 메모가 있으면 버리겠다고 답할 때만 닫는다."""
        self.discard = not self.save_note() and messagebox.askyesno(
            "저장 안 된 메모", f"아래 메모를 저장하지 못했어요. 지금 닫으면 사라져요.\n\n{self._draft_words()}\n\n메모를 버리고 닫을까요?",
            default="no", icon="warning", parent=self.page)
        return self.discard or not self._drafts()

    def close_panel(self):
        if not self.save_note() and not self.discard:
            messagebox.showwarning("메모", f"메모를 저장하지 못했어요. 필요하면 복사해 두세요.\n\n{self._draft_words()}", parent=self.page)
        self.closed = True
        if self.report:
            self.report.close()
        for timer in self.timers.values():
            self.page.after_cancel(timer)
        if self.worker:
            self._finish_worker()


def build_panel(parent, project, tool):
    return RunTat(parent, project)


if __name__ == "__main__":
    from suite.core import Project, load_context
    root = tk.Tk()
    root.title("Run · TAT 현황")
    root.geometry("1080x720")
    theme.apply(root)
    app = build_panel(root, Project(load_context()["project_dir"]), None)
    root.protocol("WM_DELETE_WINDOW", lambda: app.may_close() and (app.close_panel(), root.destroy()))
    root.mainloop()
