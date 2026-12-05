"""Read-only source preview. Histogram counts refer to the displayed thumbnail."""
from concurrent.futures import ThreadPoolExecutor
import tkinter as tk
from PIL import Image, ImageOps, ImageTk

from .theme import INK, MUTED, TEAL, PAPER, LINE, font_family


def load_preview(path, size, histogram):
    try:
        with Image.open(path) as source:
            if source.width * source.height > 40_000_000:
                return None, '대용량 이미지 · 미리보기 생략', []
            detail = f'{source.width:,} × {source.height:,} px'
            # Limit decoder work before loading or rotating full-size microscopy files.
            source.thumbnail((max(size), max(size)))
            image = ImageOps.exif_transpose(source).convert('RGB')
            image.thumbnail(size)
            counts = image.convert('L').histogram() if histogram else []
            bins = [sum(counts[i:i + 8]) for i in range(0, len(counts), 8)]
            return image, detail, bins
    except (ValueError, OSError, Image.DecompressionBombError):
        return None, '미리보기를 열 수 없습니다', []


class Preview:
    def __init__(self, parent, histogram=True):
        self.root = parent.winfo_toplevel()
        self.histogram = histogram
        self.size = (320, 128) if histogram else (205, 145)
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.job = self.timer = self.key = self.photo = None
        self.bins = []
        self.panel = tk.Frame(parent, bg=PAPER, highlightbackground=LINE, highlightthickness=1, padx=10, pady=7)
        self.panel.columnconfigure(0, weight=1, uniform='card')
        title_font = (font_family(parent), 10, 'bold')
        tk.Label(self.panel, text='원본 미리보기', bg=PAPER, fg=INK, font=title_font).grid(row=0, column=0, sticky='w')
        self.picture = tk.Label(self.panel, bg='#f1f1f1', fg=MUTED)
        self.picture.grid(row=1, column=0, sticky='nsew', pady=4)
        self.caption = tk.Label(self.panel, bg=PAPER, fg=MUTED, anchor='w', justify='left')
        self.caption.grid(row=2, column=0, sticky='ew')
        if histogram:
            self.panel.columnconfigure(1, weight=1, uniform='card')
            tk.Label(self.panel, text='밝기 분포 · 미리보기 기준', bg=PAPER, fg=INK, font=title_font).grid(row=0, column=1, sticky='w', padx=(12, 0))
            self.plot = tk.Canvas(self.panel, height=self.size[1], width=100, bg='#f7f7f7', highlightthickness=0)
            self.plot.grid(row=1, column=1, sticky='nsew', padx=(12, 0), pady=4)
            tk.Label(self.panel, text='0  어두움', bg=PAPER, fg=MUTED).grid(row=2, column=1, sticky='w', padx=(12, 0))
            tk.Label(self.panel, text='밝음  255', bg=PAPER, fg=MUTED).grid(row=2, column=1, sticky='e')
            self.plot.bind('<Configure>', lambda event: self.draw())
        else:
            self.caption.configure(wraplength=190)
            self.panel.rowconfigure(1, weight=1)
        self.panel.bind('<Destroy>', self.close)
        self.show(None)

    def cancel_timer(self):
        if self.timer is not None:
            self.root.after_cancel(self.timer)
            self.timer = None

    def close(self, event):
        if event.widget == self.panel:
            self.cancel_timer()
            self.photo=None
            self.pool.shutdown(wait=False, cancel_futures=True)

    def draw(self):
        if not self.histogram:
            return
        c = self.plot
        c.delete('all')
        w, h = c.winfo_width(), c.winfo_height()
        if not self.bins:
            c.create_text(w / 2, h / 2, text='표시할 이미지 없음', fill=MUTED)
            return
        top = max(self.bins) or 1
        for i, count in enumerate(self.bins):
            left = 4 + i * (w - 8) / 32
            right = 4 + (i + 1) * (w - 8) / 32 - 1
            c.create_rectangle(left, h - 3 - (h - 9) * count / top, right, h - 3, fill=TEAL, outline='')

    def show(self, path, selected_file=None):
        try:
            key = (path, path.stat().st_mtime_ns) if path else (None, selected_file)
        except OSError:
            key = (path, None)
        if key == self.key:
            return
        self.key = key
        self.cancel_timer()
        if self.job:
            self.job.cancel()
        self.bins = []
        self.photo = None
        target = path or selected_file
        self.caption.configure(text=target.name[:38] if target else '원본 이미지 미등록')
        message = '이미지 원본을 등록하세요' if selected_file is None else '목록에서 이미지를 선택하세요'
        self.picture.configure(image='', text='불러오는 중' if path else message)
        self.draw()
        if path:
            self.job = self.pool.submit(load_preview, path, self.size, self.histogram)
            self.timer = self.root.after(50, lambda: self.finish(path))

    def finish(self, path):
        self.timer = None
        if not self.job.done():
            self.timer = self.root.after(50, lambda: self.finish(path))
            return
        try:
            image, detail, self.bins = self.job.result()
        except Exception:
            image, detail, self.bins = None, '미리보기 생략', []
        if image:
            self.photo = ImageTk.PhotoImage(image, master=self.panel)
        self.picture.configure(image=self.photo or '', text='' if self.photo else detail)
        self.caption.configure(text=f'{path.name[:38]}  ·  {detail}')
        self.draw()
