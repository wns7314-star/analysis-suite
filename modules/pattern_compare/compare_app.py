"""현미경 정상·불량 비교 화면 (작업방 #404).  회사 PC에서 실제 사진으로 위치 맞춤을 확인하는 시험판.

    runtime\\python.exe -X utf8 modules\\pattern_compare\\compare_app.py

정상 사진(처음 고른 것이 기준)과 불량 사진을 고르고 [위치 맞추기]를 누르면, 사진마다 맞음 / 확인 필요 / 비교 못 함과
이유가 나온다.  겹침(정상 빨강·불량 청록), 정상, 불량, 번갈아 보기로 눈으로 확인하고, 자동으로 안 맞으면 같은 자리를
2~3곳 찍어 맞춘다.  차이 찾기(2단계)는 아직 없다.  사진은 이 PC 안에서 읽기만 하고 어디에도 보내지 않는다.
"""
from __future__ import annotations

import queue
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageTk

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
for extra in (HERE, ROOT):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))
import session  # noqa: E402
from align import CHECK, FAIL, OK  # noqa: E402

TITLE = '현미경 정상·불량 비교 (시험판)'
MODES = ('겹침', '정상', '불량', '번갈아')
PICTURES = [('사진', '*.png *.jpg *.jpeg *.bmp *.tif *.tiff'), ('모든 파일', '*.*')]
COLORS = {OK: '#1e7a46', CHECK: '#b26a00', FAIL: '#b3261e'}
BLINK_MS = 600
MARK = ('#ff3b30', '#00c7be')      # 정상 점, 불량 점


class CompareApp:
    def __init__(self, root):
        self.root = root
        self.work = session.Session()
        self.jobs: queue.Queue = queue.Queue()
        self.thread: threading.Thread | None = None
        self.stop = threading.Event()  # 창을 닫는 중: 다음 사진부터는 맞추지 않는다
        self.poll = None
        self.picks = None              # 기준점 찍는 중: ([정상 점], [불량 점])
        self.picking = None            # 그 기준점을 찍고 있는 사진
        self.blink = None
        self.frame = None              # 지금 그린 사진: (배율, 왼쪽 여백, 위 여백)
        self.mode = tk.StringVar(value='겹침')
        self.band = tk.IntVar(value=0)
        self.status_text = tk.StringVar(value='정상 사진을 고르세요. 처음 고른 정상 사진이 기준입니다.')
        self.progress_text = tk.StringVar(value='')
        self._build()
        root.protocol('WM_DELETE_WINDOW', self.close)
        self.view.bind('<Destroy>', lambda _e: self._quiet())

    # 화면 -----------------------------------------------------------------
    def _build(self):
        top = ttk.Frame(self.root, padding=(10, 8))
        top.pack(fill='x')
        normal = ttk.Button(top, text='정상 사진 고르기', command=lambda: self.choose('정상'))
        normal.pack(side='left')
        defect = ttk.Button(top, text='불량 사진 고르기', command=lambda: self.choose('불량'))
        defect.pack(side='left', padx=(6, 0))
        ttk.Label(top, text='아래 정보 띠 빼기(%)').pack(side='left', padx=(14, 4))
        self.spin = spin = ttk.Spinbox(top, from_=0, to=30, width=4, textvariable=self.band, command=self.band_changed)
        spin.pack(side='left')
        spin.bind('<FocusOut>', lambda _e: self.band_changed())
        spin.bind('<Return>', lambda _e: self.band_changed())
        self.align_button = ttk.Button(top, text='위치 맞추기', style='Primary.TButton', command=self.start_align)
        self.align_button.pack(side='left', padx=(14, 0))
        opener = ttk.Button(top, text='저장한 결과 열기', command=self.choose_reopen)
        opener.pack(side='right')
        saver = ttk.Button(top, text='결과 저장', command=self.choose_save)
        saver.pack(side='right', padx=(0, 6))

        body = ttk.Panedwindow(self.root, orient='horizontal')
        body.pack(fill='both', expand=True, padx=10, pady=(0, 6))
        left = ttk.Frame(body)
        self.tree = ttk.Treeview(left, columns=('종류', '파일', '결과'), show='headings', height=18, selectmode='browse')
        for name, width in (('종류', 50), ('파일', 190), ('결과', 80)):
            self.tree.heading(name, text=name)
            self.tree.column(name, width=width, stretch=name == '파일')
        for status, color in COLORS.items():
            self.tree.tag_configure(status, foreground=color)
        self.tree.pack(fill='both', expand=True)
        self.tree.bind('<<TreeviewSelect>>', lambda _e: self.selected_changed())
        ttk.Label(left, textvariable=self.progress_text).pack(anchor='w', pady=(4, 0))
        body.add(left, weight=1)

        right = ttk.Frame(body)
        bar = ttk.Frame(right)
        bar.pack(fill='x')
        for m in MODES:
            ttk.Radiobutton(bar, text=m + ' 보기', value=m, variable=self.mode, command=self.show).pack(side='left', padx=(0, 8))
        self.points_button = ttk.Button(bar, text='기준점 찍기', command=self.start_points)
        self.points_button.pack(side='right')
        self.locked = (normal, defect, spin, self.align_button, opener, saver, self.points_button)   # 맞추는 동안 잠근다
        self.cancel_button = ttk.Button(bar, text='취소', command=self.cancel_points)
        self.finish_button = ttk.Button(bar, text='찍은 점으로 맞추기', command=self.finish_points, state='disabled')
        self.view = tk.Canvas(right, bg='#20242a', highlightthickness=0, width=760, height=520)
        self.view.pack(fill='both', expand=True, pady=(6, 0))
        self.view.bind('<Configure>', lambda _e: self.show(check=False))
        self.view.bind('<Button-1>', self.clicked)
        self.status = ttk.Label(right, textvariable=self.status_text, wraplength=740, justify='left')
        self.status.pack(fill='x', pady=(6, 0))
        body.add(right, weight=3)
        ttk.Label(self.root, style='Page.TLabel', padding=(10, 0, 10, 6),
                  text='겹침 보기: 정상 빨강·불량 청록, 잘 맞은 곳은 회색, 어둡게 가린 곳은 정상과 겹치지 않아 비교하지 못한 곳. ‘맞음’은 위치가 맞았다는 뜻이며 차이가 없다는 뜻은 아닙니다. '
                       '사진은 이 PC 안에서 읽기만 하고 원본은 바꾸지 않습니다.').pack(fill='x')

    def refresh(self):
        chosen = self.current_index()
        self.tree.delete(*self.tree.get_children())
        for i, photo in enumerate(self.work.items):
            self.tree.insert('', 'end', iid=str(i), **self._row(photo))
        base = self.work.base
        self.progress_text.set(f'기준 정상: {base.path.name}' if base else '기준 정상 사진이 없습니다.')
        if chosen is not None and chosen < len(self.work.items):
            self.tree.selection_set(str(chosen))
        self.show()

    @staticmethod
    def _row(photo):
        r = photo.result
        status = r.status if r else ('다시 맞춤' if photo.note else '')
        return {'values': (photo.kind, photo.path.name, status), 'tags': (r.status,) if r else ()}

    def current_index(self):
        sel = self.tree.selection()
        return int(sel[0]) if sel else None

    def current(self):
        i = self.current_index()
        return None if i is None else self.work.items[i]

    # 사진 고르기 -----------------------------------------------------------
    def choose(self, kind):
        paths = filedialog.askopenfilenames(parent=self.root, title=f'{kind} 사진 고르기', filetypes=PICTURES)
        if paths:
            self.add_files(paths, kind)

    def add_files(self, paths, kind):
        if self.busy():
            return
        added = self.work.add(paths, kind)
        self.refresh()
        if added and not self.tree.selection() and self.work.items:
            self.tree.selection_set('0')
        if self.work.base and self.work.items:
            self.status_text.set('[위치 맞추기]를 누르세요.')
        return added

    def band_changed(self):
        """화면의 정보 띠를 작업에 옮긴다.  바뀌면 맞춘 결과를 지우고 True.  맞추는 동안에는 쓰고 있는 값으로 되돌린다."""
        if self.busy():
            self.band.set(self.work.band_percent)
            return False
        try:
            value = max(0, min(30, int(self.band.get())))
        except (tk.TclError, ValueError):
            value = 0
        self.band.set(value)
        if not self.work.set_band(value):
            return False
        self.refresh()
        self.status_text.set('정보 띠를 바꿨습니다. [위치 맞추기]를 다시 누르세요.')
        return True

    # 위치 맞춤 (화면이 멈추지 않게 따로 돈다) ---------------------------------
    def busy(self):
        return self.thread is not None

    def _run(self, job, done):
        """job(시작할 때의 사진·설정)을 따로 계산하고, 결과는 화면 쪽에서 대조한 뒤 남긴다.  끝나면 done()을 아래에 적는다."""
        if self.busy():
            return

        def work():
            try:
                for outcome in job.run():
                    self.jobs.put(('result', outcome))
                    if self.stop.is_set():
                        break
                self.jobs.put(('done', None))
            except Exception as e:                                            # 화면에 알리고 계속 쓸 수 있게
                self.jobs.put(('error', str(e)))
        self.done, self.count, self.total = done, 0, len(job.todo)
        self.thread = threading.Thread(target=work, daemon=True)
        for widget in self.locked:
            widget.state(['disabled'])
        self.thread.start()
        self.poll = self.root.after(50, self._poll)

    def _poll(self):
        self.poll = None
        ended = None
        while ended is None and not self.jobs.empty():
            what, value = self.jobs.get()
            if what == 'result':
                self.count += 1
                self.work.commit(value)
                self.refresh()
                self.progress_text.set(f'맞추는 중 {self.count}/{self.total}: {value.photo.path.name}')
            else:
                ended = what, value
        if ended is None:
            self.poll = self.root.after(50, self._poll)
            return
        self.thread.join()
        self.thread = None
        for widget in self.locked:
            widget.state(['!disabled'])
        self.refresh()
        if ended[0] == 'error':
            messagebox.showerror(TITLE, ended[1], parent=self.root)
        else:
            self.progress_text.set(self.done())

    def _quiet(self):
        """예약해 둔 일을 모두 거둔다."""
        self.stop.set()
        for waiting in (self.poll, self.blink):
            if waiting:
                self.root.after_cancel(waiting)
        self.poll = self.blink = None

    def close(self):
        """맞추는 중이면 창을 먼저 감추고, 계산하던 한 장이 끝난 뒤 닫는다."""
        self._quiet()
        if self.thread and self.thread.is_alive():
            self.root.withdraw()
            self.poll = self.root.after(50, self.close)
            return
        self.root.destroy()

    def start_align(self):
        if self.busy():
            return
        if self.work.base is None or not self.work.items:
            self.status_text.set('정상 사진과 불량 사진을 먼저 고르세요.')
            return
        if self.picks is not None:
            self.cancel_points()
        self.band_changed()                                                   # 적어 놓고 아직 반영하지 않은 값도 쓴다
        started = time.time()

        def done_text():
            counts = [p.result.status for p in self.work.items if p.result]
            again = sum(p.result is None for p in self.work.items)
            return (f'맞춤 끝 ({time.time() - started:.0f}초): ' + ' · '.join(f'{s} {counts.count(s)}' for s in (OK, CHECK, FAIL))
                    + (f' · 다시 맞춤 {again}' if again else ''))
        self._run(self.work.begin(), done_text)

    # 보기 -----------------------------------------------------------------
    def selected_changed(self):
        if self.picks is not None and self.current() is not self.picking:
            self.cancel_points()
        self.show()

    def show(self, check=True):
        """고른 사진을 그린다.  check: 실제 파일과 대조해, 맞춘 뒤 바뀐 사진이면 옛 결과를 먼저 버린다."""
        if self.blink:
            self.root.after_cancel(self.blink)
            self.blink = None
        photo = self.current()
        if check and self.work.recheck([photo] if photo else []):
            for i, item in enumerate(self.work.items):
                self.tree.item(str(i), **self._row(item))
            if self.picks is not None:                                        # 바뀐 사진에 찍던 점은 쓸 수 없다
                self.cancel_points()
                return
        if photo is None:
            try:
                self._draw(self.work.image(self.work.base) if self.work.base and not self.busy() else None)
            except (OSError, ValueError) as e:
                self._draw(None)
                self.status_text.set(f'사진을 읽지 못했습니다: {e}')
            return
        self.status_text.set(session.verdict(photo))
        self.status.configure(foreground=COLORS.get(photo.result.status if photo.result else '', '#333333'))
        try:
            if self.picks is not None:
                self._draw_picking()
                return
            a, b = self.work.image(self.work.base), self.work.image(photo)
        except (OSError, ValueError) as e:
            self._draw(None)
            self.status_text.set(f'사진을 읽지 못했습니다: {e}')
            return
        m = photo.result.matrix if photo.result is not None else None
        mode = self.mode.get()
        if mode == '번갈아':
            frames = [session.normal_on(a, b, m) if m is not None else a, b]
            self._alternate(frames, 0)
            return
        if mode == '겹침':
            image = session.overlay(a, b, m) if m is not None else b
        elif mode == '정상':
            image = session.normal_on(a, b, m) if m is not None else a                 # 맞춘 뒤에는 불량 사진의 자리에
        else:
            image = b
        self._draw(image)

    def _alternate(self, frames, i):
        self._draw(frames[i % 2], '정상' if i % 2 == 0 else '불량')
        self.blink = self.root.after(BLINK_MS, lambda: self._alternate(frames, i + 1))

    def _draw(self, image, label=''):
        self.view.delete('all')
        self.frame = None
        if image is None:
            return
        cw, ch = max(self.view.winfo_width(), 50), max(self.view.winfo_height(), 50)
        if cw <= 50:
            cw, ch = int(self.view['width']), int(self.view['height'])
        k = min(cw / image.width, ch / image.height)
        shown = image.resize((max(1, round(image.width * k)), max(1, round(image.height * k))), Image.Resampling.LANCZOS)
        ox, oy = (cw - shown.width) / 2, (ch - shown.height) / 2
        self._photo = ImageTk.PhotoImage(shown)                                   # 그림이 지워지지 않게 붙잡아 둔다
        self.view.create_image(ox, oy, image=self._photo, anchor='nw', tags='photo')
        self.frame = (k, ox, oy)
        if label:
            self.view.create_text(ox + 8, oy + 8, text=label, anchor='nw', fill='white', font=('', 12, 'bold'))

    # 기준점 찍기 -----------------------------------------------------------
    def start_points(self):
        if self.current() is None or self.work.base is None or self.busy():
            self.status_text.set('목록에서 맞출 사진을 먼저 고르세요.')
            return
        self.band_changed()
        self.picks, self.picking = ([], []), self.current()
        self.points_button.pack_forget()
        self.finish_button.pack(side='right')
        self.cancel_button.pack(side='right', padx=(0, 6))
        self.finish_button.state(['disabled'])
        self.show()

    def _side(self):
        return 0 if len(self.picks[0]) == len(self.picks[1]) else 1

    def _draw_picking(self):
        side = self._side()
        photo = self.current()
        image = self.work.image(self.work.base if side == 0 else photo)
        self._draw(image, '정상 (기준)' if side == 0 else '불량')
        k, ox, oy = self.frame
        for j, (x, y) in enumerate(self.picks[side], 1):
            cx, cy = ox + x * k, oy + y * k
            self.view.create_oval(cx - 6, cy - 6, cx + 6, cy + 6, outline=MARK[side], width=2)
            self.view.create_text(cx + 10, cy - 10, text=str(j), fill=MARK[side], font=('', 11, 'bold'))
        n = len(self.picks[0]) + (1 if side == 0 else 0)
        where = '정상 사진에서' if side == 0 else '불량 사진에서 같은 자리를'
        self.status_text.set(f'{where} {n}번 점을 누르세요. 서로 떨어진 2~3곳을 같은 순서로 찍습니다. '
                             f'(찍은 쌍 {len(self.picks[1])}개)')
        self.status.configure(foreground='#1761cc')

    def clicked(self, event):
        if self.picks is None or self.frame is None:
            return
        k, ox, oy = self.frame
        self.pick_at_image((event.x - ox) / k, (event.y - oy) / k)

    def pick_at_image(self, x, y):
        """사진 좌표(원본 px)로 점 하나를 찍는다: 정상 → 불량 → 정상 … 차례."""
        if self.picks is None:
            return
        side = self._side()
        image = self.work.image(self.work.base if side == 0 else self.current())
        if not (0 <= x < image.width and 0 <= y < image.height):
            return
        self.picks[side].append((float(x), float(y)))
        ready = len(self.picks[0]) == len(self.picks[1]) >= 2
        self.finish_button.state(['!disabled'] if ready else ['disabled'])
        self.show()

    def cancel_points(self):
        self.picks = self.picking = None
        self.finish_button.pack_forget()
        self.cancel_button.pack_forget()
        self.points_button.pack(side='right')
        self.show()

    def finish_points(self):
        if not self.picks or len(self.picks[0]) != len(self.picks[1]) or len(self.picks[1]) < 2:
            return
        photo, points = self.current(), (list(self.picks[0]), list(self.picks[1]))
        self.band_changed()
        job = self.work.begin(photo, points)                                   # 점을 찍을 때 보던 사진 버전에 묶는다
        self.cancel_points()
        try:
            session.from_points_check(points)
        except ValueError as e:
            messagebox.showwarning(TITLE, str(e), parent=self.root)
            return
        self._run(job, lambda: '찍은 점으로 맞췄습니다.' if photo.result else '맞추지 못했습니다. 다시 맞춰 주세요.')

    # 저장·다시 열기 ---------------------------------------------------------
    def choose_save(self):
        if self.busy():
            return
        parent = filedialog.askdirectory(parent=self.root, title='결과를 만들 폴더 고르기 (사진 폴더 밖)',
                                         initialdir=case_output() or None)
        if parent:
            out = Path(parent) / time.strftime('현미경비교_%Y%m%d_%H%M%S')
            path = self.save_to(out)
            if path:
                messagebox.showinfo(TITLE, f'저장했습니다.\n{out}', parent=self.root)

    def save_to(self, out):
        if self.busy():
            return None
        if self.band_changed():
            messagebox.showwarning(TITLE, '정보 띠가 바뀌어 저장하지 않았습니다. 다시 맞춘 뒤 저장해 주세요.', parent=self.root)
            return None
        try:
            return self.work.save(out)
        except (OSError, ValueError) as e:
            self.refresh()
            messagebox.showerror(TITLE, str(e), parent=self.root)
            return None

    def choose_reopen(self):
        if self.busy():
            return
        path = filedialog.askopenfilename(parent=self.root, title='저장한 위치맞춤.json 열기',
                                          filetypes=[('위치맞춤 기록', '위치맞춤.json'), ('JSON', '*.json')])
        if path:
            self.reopen(path)

    def reopen(self, path):
        if self.busy():
            return False
        try:
            work = session.Session.reopen(path)
        except (OSError, ValueError, KeyError) as e:
            messagebox.showerror(TITLE, f'열지 못했습니다: {e}', parent=self.root)
            return False
        self.work = work
        self.band.set(work.band_percent)
        self.tree.selection_remove(*self.tree.selection())
        self.refresh()
        if work.items:
            self.tree.selection_set('0')
        if work.old_record:
            messagebox.showwarning(TITLE, f'{session.OLD_NOTE}\n사진 목록과 정보 띠만 가져왔고, 저장된 결과와 기준점은 쓰지 않았습니다. '
                                   '[위치 맞추기]를 눌러 주세요.', parent=self.root)
        if work.changed:
            names = '\n'.join(p.name for p in work.changed)
            messagebox.showwarning(TITLE, f'저장 뒤 바뀌었거나 없어진 사진이 있어 그 결과는 쓰지 않았습니다. 다시 맞춰 주세요.\n{names}',
                                   parent=self.root)
        return True


def case_output():
    """통합 화면에서 열었으면 이 분석 건의 결과 폴더 (모듈_추가.md의 ANALYSIS_CONTEXT)."""
    import json
    import os
    try:
        context = json.loads(Path(os.environ['ANALYSIS_CONTEXT']).read_text(encoding='utf-8'))
        return str(context['output_dir'])
    except (KeyError, OSError, ValueError, TypeError):
        return ''


def main():
    root = tk.Tk()
    root.title(TITLE)
    root.geometry('1280x820')
    try:
        from suite.theme import apply, banner
        apply(root)
        banner(root, TITLE, '사진은 이 PC 안에서만')
    except Exception:                                                          # 테마가 없어도 화면은 연다
        pass
    CompareApp(root)
    root.mainloop()


if __name__ == '__main__':
    main()
