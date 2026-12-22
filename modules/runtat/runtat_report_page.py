"""보고용 1장 화면: 문구를 다듬으면서 미리 보고, 한 번 눌러 복사 · 저장한다."""
import tkinter as tk
import webbrowser
from tkinter import ttk

from PIL import Image, ImageTk

import runtat_report as R
from suite import theme


class ReportPage:
    def __init__(self, parent, report, words, folder, on_back):
        """folder: 부르면 저장할 폴더를 준다."""
        self.report, self.folder = report, folder
        self.image = self.photo = self.timer = self.saved = None
        self.cut = False
        family = theme.font_family(parent)
        self.frame = page = ttk.Frame(parent)
        page.columnconfigure(1, weight=1)
        page.rowconfigure(1, weight=1)
        bar = ttk.Frame(page)
        bar.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 5))
        self.buttons = {}
        for name, command, style in (("← 돌아가기", on_back, "TButton"), ("그림 복사", self.copy_image, "Primary.TButton"), ("그림 저장", self.save, "Primary.TButton"),
                                     ("글 복사", self.copy_text, "TButton"), ("문구 되돌리기", self.reset, "TButton"), ("저장한 그림 열기", self.open_saved, "TButton")):
            self.buttons[name] = ttk.Button(bar, text=name, command=command, style=style, padding=(8, 5))
            self.buttons[name].pack(side="left", padx=(0, 5))
        self.buttons["저장한 그림 열기"].configure(state="disabled")
        side = ttk.Frame(page, width=280)
        side.grid(row=1, column=0, sticky="ns", padx=(0, 8))
        side.grid_propagate(False)
        side.columnconfigure(0, weight=1)
        ttk.Label(side, text="제목").grid(row=0, column=0, sticky="w")
        self.title = tk.StringVar(page)
        ttk.Entry(side, textvariable=self.title).grid(row=1, column=0, sticky="ew", pady=(0, 4))
        self.boxes = []
        for row, name, lines in ((2, "한 줄 요약", 3), (4, "덧붙일 말 (없으면 비워 두세요)", 4)):
            ttk.Label(side, text=name).grid(row=row, column=0, sticky="w")
            box = tk.Text(side, height=lines, width=10, wrap="word", bg=theme.PAPER, fg=theme.INK, relief="solid", bd=1, padx=6, pady=3,
                          highlightthickness=0, font=(family, 10), undo=True)
            box.grid(row=row + 1, column=0, sticky="ew", pady=(0, 4))
            box.bind("<<Modified>>", self._typed)
            self.boxes.append(box)
        self.notes = tk.BooleanVar(page, value=words.notes)
        ttk.Checkbutton(side, text="LOT 메모도 넣기", variable=self.notes, command=self.refresh).grid(row=6, column=0, sticky="w")
        self.state = tk.StringVar(page)
        self.state_label = tk.Label(side, textvariable=self.state, bg=theme.BLUE_SOFT, fg=theme.BLUE_INK, anchor="w", justify="left", wraplength=262, padx=6, pady=3)
        fixed = "고정된 조건 (여기서는 안 바뀌어요)\n" + R.conditions(report).replace(" · ", "\n")
        tk.Label(side, text=fixed, bg=theme.PAPER, fg=theme.MUTED, anchor="nw", justify="left", wraplength=274).grid(row=8, column=0, sticky="ew", pady=(4, 0))
        self.preview = tk.Label(page, bg=theme.ZONE, bd=0)
        self.preview.grid(row=1, column=1, sticky="nsew")
        self.preview.bind("<Configure>", lambda _: self._show())
        self.put(words)
        self.title.trace_add("write", lambda *_: self._soon())

    # ── 문구 ─────────────────────────────────────────────────────────────────────────────────────
    def words(self):
        return R.Words(self.title.get(), *(b.get("1.0", "end-1c") for b in self.boxes), self.notes.get())

    def put(self, words):
        self.title.set(words.title)
        for box, text in zip(self.boxes, (words.headline, words.more)):
            box.delete("1.0", "end")
            box.insert("1.0", text)
            box.edit_modified(False)
        self.refresh()

    def reset(self):
        self.put(R.first_words(self.report))
        self.tell("처음 문구로 되돌렸어요")

    def _typed(self, event):
        if event.widget.edit_modified():
            event.widget.edit_modified(False)
            self._soon()

    def _soon(self):
        if self.timer:
            self.frame.after_cancel(self.timer)
        self.timer = self.frame.after(250, self.refresh)

    def tell(self, text, bad=False):
        self.state.set(text)
        self.state_label.configure(bg=theme.RED_SOFT if bad else theme.BLUE_SOFT, fg=theme.RED_INK if bad else theme.BLUE_INK)
        if text:
            self.state_label.grid(row=7, column=0, sticky="ew", pady=(4, 0))
        else:
            self.state_label.grid_remove()

    # ── 그림 ─────────────────────────────────────────────────────────────────────────────────────
    def refresh(self):
        """지금 문구로 다시 그린다.  복사 · 저장도 이것을 먼저 불러서, 막 고친 글이 빠지지 않는다."""
        if self.timer:
            self.frame.after_cancel(self.timer)
            self.timer = None
        try:
            self.image, self.cut = R.draw(self.report, self.words())
        except OSError as error:
            self.image = None
            self.tell(f"그림을 만들지 못했어요 ({error}). [글 복사]는 쓸 수 있어요.", bad=True)
            return False
        self.tell("글이 길어서 그림에서 끝이 잘렸어요. 줄여 주세요." if self.cut else "", bad=True)
        self._show()
        return True

    def _show(self):
        w, h = self.preview.winfo_width() - 8, self.preview.winfo_height() - 8
        if self.image is None or w < 50 or h < 50:
            return
        scale = min(w / self.image.width, h / self.image.height)
        size = max(1, int(self.image.width * scale)), max(1, int(self.image.height * scale))
        self.photo = ImageTk.PhotoImage(self.image.resize(size, Image.Resampling.LANCZOS), master=self.preview)
        self.preview.configure(image=self.photo)

    def _done(self, text):
        self.tell(text + (" 글이 길어서 끝이 잘려 있어요." if self.cut else ""), bad=self.cut)

    def copy_image(self):
        if self.refresh():
            try:
                R.copy_image(self.frame, self.image)
            except OSError as error:
                self.tell(str(error), bad=True)
            else:
                self._done("그림을 복사했어요. 붙여넣으면 돼요.")

    def copy_text(self):
        self.frame.clipboard_clear()
        self.frame.clipboard_append(R.text(self.report, self.words()))
        self.tell("글을 복사했어요. 붙여넣으면 돼요.")

    def save(self):
        if self.refresh():
            try:
                self.saved = R.save(self.image, self.folder(), self.report)
            except OSError as error:
                self.tell(f"저장하지 못했어요 ({error.strerror or error}).", bad=True)
            else:
                self.buttons["저장한 그림 열기"].configure(state="normal")
                self._done(f"분석 건 결과 폴더에 저장했어요: {self.saved.name}")

    def open_saved(self):
        webbrowser.open(self.saved.as_uri())

    def close(self):
        if self.timer:
            self.frame.after_cancel(self.timer)
            self.timer = None
        self.frame.destroy()
