"""화면: 현미경 정상·불량 비교 (작업방 #404).  계산은 detect.py, 상태·저장은 session.py."""
from __future__ import annotations

import queue
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import numpy as np
from PIL import Image, ImageTk

HERE = Path(__file__).resolve().parent
for _p in (str(HERE), str(HERE.parents[1]), str(HERE.parent / 'metrology')):
    if _p not in sys.path:
        sys.path.append(_p)
import session as store  # noqa: E402
from detect import LEVELS, STRONG, Stopped  # noqa: E402
from session import DEFECT, FAIL, NORMAL, OK, VERDICTS, Work  # noqa: E402
from suite import theme  # noqa: E402

MIDDLE = '정상 여러 장의 가운데값'
STATE = {OK: '맞음', FAIL: '비교 못 함'}
MOST_ROWS = 300          # 화면 목록에 넣는 후보 수 (저장 파일에는 모두)
NOTE = '불량 판정이 아니라 다른 점 후보입니다. 후보가 없다는 것이 정상이라는 뜻은 아닙니다.'
IMAGE_KINDS = [('현미경 사진', ' '.join('*' + s for s in sorted(store.FORMATS))), ('모든 파일', '*')]


class View:
    """사진 하나를 그리는 캔버스.  tf를 함께 쓰는 두 화면은 같은 자리를 같은 배율로 본다."""

    def __init__(self, panel, parent, side):
        self.panel, self.side = panel, side
        self.canvas = c = tk.Canvas(parent, background=theme.INK, highlightthickness=0, width=240, height=200)
        self.image = self.photo = None
        c.bind('<Configure>', lambda _e: panel.draw())
        c.bind('<MouseWheel>', lambda e: panel.zoom(self, 1.15 ** (e.delta / 120), e.x, e.y))
        c.bind('<Button-4>', lambda e: panel.zoom(self, 1.15, e.x, e.y))
        c.bind('<Button-5>', lambda e: panel.zoom(self, 1 / 1.15, e.x, e.y))
        c.bind('<ButtonPress-3>', lambda e: panel.grab(self, e.x, e.y))
        c.bind('<B3-Motion>', lambda e: panel.drag(self, e.x, e.y))
        c.bind('<ButtonPress-1>', lambda e: panel.press(self, e.x, e.y))
        c.bind('<B1-Motion>', lambda e: panel.move(self, e.x, e.y))
        c.bind('<ButtonRelease-1>', lambda e: panel.release(self, e.x, e.y))

    def size(self):
        return max(self.canvas.winfo_width(), 20), max(self.canvas.winfo_height(), 20)

    def to_image(self, x, y):
        k, ox, oy = self.panel.tf(self)
        return x / k + ox, y / k + oy

    def to_screen(self, x, y):
        k, ox, oy = self.panel.tf(self)
        return (x - ox) * k, (y - oy) * k

    def show(self):
        c = self.canvas
        c.delete('all')
        if self.image is None:
            return
        k, ox, oy = self.panel.tf(self)
        w, h = self.size()
        ih, iw = self.image.shape[:2]
        x0, y0, x1, y1 = max(0, int(ox)), max(0, int(oy)), min(iw, int(ox + w / k) + 2), min(ih, int(oy + h / k) + 2)
        if x1 <= x0 or y1 <= y0:
            return
        size = max(1, round((x1 - x0) * k)), max(1, round((y1 - y0) * k))
        part = Image.fromarray(self.image[y0:y1, x0:x1]).resize(size, Image.Resampling.NEAREST if k >= 3 else Image.Resampling.BILINEAR)
        self.photo = ImageTk.PhotoImage(part, master=c)
        c.create_image(round((x0 - ox) * k), round((y0 - oy) * k), anchor='nw', image=self.photo)


class PatternCompare:
    def __init__(self, parent, project, tool=None):
        self.project = project
        self.work = Work(project)
        self.worker = None
        self.cancel_event = threading.Event()
        self.inbox = queue.Queue()
        self.timer = None
        self.key = None                  # 지금 보는 사진 (종류, 경로)
        self.loaded = None               # (사진, 정상 모습, 비교한 곳): 지금 보는 사진의 것
        self.base = None                 # 기준 사진 원본 (뺄 곳·같은 자리 찍기)
        self.real = {}                   # 지금 사진 위에 놓은 정상 원본
        self.wanted = 0                  # 사진 읽기 순번: 마지막에 고른 것만 그린다
        self.mode = None                 # None / 'exclude' / 'points' / 'missed'
        self.points = ([], [])
        self.flip = False
        self.box = None
        self.grabbed = None
        self.fits = {'main': None, 'base': None}
        self.rows = []
        self.same = {}
        self.status = tk.StringVar(parent, value='정상 사진과 불량 사진을 넣고 [비교 시작]을 누르세요. 사진은 이 PC 밖으로 나가지 않습니다.')
        self.reason = tk.StringVar(parent)
        self.totals = tk.StringVar(parent)
        self.left_name = tk.StringVar(parent, value=MIDDLE)
        self.level = tk.StringVar(parent, value=self.work.level)
        self.build(parent)
        self.refresh()
        first = next(((DEFECT, p) for p in self.work.defects), next(((NORMAL, p) for p in self.work.normals), None))
        if first:
            self.photos.selection_set(Work.key(*first))

    # ---------------------------------------------------------------- 배치
    def build(self, parent):
        page = ttk.Frame(parent, padding=6)
        page.pack(fill='both', expand=True)
        self.page = page
        theme.banner(page, '현미경 다른 점 찾기 (시험판)', self.project.name)
        style = ttk.Style(parent)
        style.configure('Small.TButton', padding=(7, 3))
        style.configure('Photos.Treeview', indent=8)
        family = theme.font_family(parent)

        top = ttk.Frame(page)
        top.pack(fill='x', pady=(6, 4))
        self.save_button = ttk.Button(top, text='결과 저장', command=self.export)
        self.save_button.pack(side='right')
        ttk.Button(top, text='숫자 요약 복사', command=self.copy_summary).pack(side='right', padx=4)
        self.add_buttons = [ttk.Button(top, text=f'{kind} 사진 추가', command=lambda k=kind: self.add(k)) for kind in (NORMAL, DEFECT)]
        for b in self.add_buttons:
            b.pack(side='left', padx=(0, 4))
        self.run_button = ttk.Button(top, text='비교 시작', style='Primary.TButton', command=self.start)
        self.run_button.pack(side='left', padx=(4, 4))
        self.stop_button = ttk.Button(top, text='멈춤', command=self.cancel_event.set, state='disabled')
        self.stop_button.pack(side='left')
        self.bar = ttk.Progressbar(top, length=90)
        ttk.Label(top, text='찾는 정도').pack(side='left', padx=(12, 4))
        box = ttk.Combobox(top, textvariable=self.level, values=list(LEVELS), state='readonly', width=13)
        box.pack(side='left')
        box.bind('<<ComboboxSelected>>', lambda _e: self.level_changed())

        ttk.Label(page, textvariable=self.status, foreground=theme.MUTED, wraplength=1000).pack(side='bottom', anchor='w', pady=(3, 0))
        ttk.Label(page, text=NOTE, foreground=theme.YELLOW_INK, background=theme.YELLOW_SOFT, padding=(8, 2)).pack(side='bottom', fill='x')

        label = ttk.Label(page, textvariable=self.reason, foreground=theme.RED, wraplength=1000, justify='left')
        label.pack(fill='x')                     # 사진 위가 아니라 전체 폭에: 이유가 길어도 사진이 작아지지 않게
        label.bind('<Configure>', lambda e: label.configure(wraplength=max(200, e.width - 4)))
        body = ttk.PanedWindow(page, orient='horizontal')
        body.pack(fill='both', expand=True)
        left, middle, right = ttk.Frame(body), ttk.Frame(body, padding=(6, 0)), ttk.Frame(body)
        for part, weight in ((left, 0), (middle, 1), (right, 0)):
            body.add(part, weight=weight)

        # 왼쪽: 사진 목록
        line = ttk.Frame(left)
        line.pack(side='bottom', fill='x', pady=(4, 0))
        ttk.Button(line, text='목록에서 빼기', style='Small.TButton', command=self.remove).pack(side='left')
        ttk.Button(line, text='기준으로', style='Small.TButton', command=self.make_base).pack(side='left', padx=4)
        self.photos = self.tree(left, (('#0', '사진', 112), ('state', '위치', 72), ('n', '후보', 46)), 'tree headings', 10)
        self.photos.configure(style='Photos.Treeview')
        self.photos.bind('<<TreeviewSelect>>', lambda _e: self.chosen())

        # 가운데: 정상과 불량
        line = ttk.Frame(middle)
        line.pack(fill='x', pady=(0, 3))
        self.mode_buttons = {}
        for mode, text in (('exclude', '뺄 곳 지정'), ('points', '같은 자리 찍기'), ('missed', '놓친 곳 표시')):
            b = self.mode_buttons[mode] = ttk.Button(line, text=text, style='Small.TButton', command=lambda m=mode: self.set_mode(m))
            b.pack(side='left', padx=(0, 4))
        self.act_button = ttk.Button(line, style='Small.TButton', command=self.act)
        ttk.Button(line, text='전체 보기', style='Small.TButton', command=self.fit).pack(side='right')
        stage = ttk.Frame(middle)
        stage.pack(fill='both', expand=True)
        stage.rowconfigure(1, weight=1)
        self.views = {}
        for col, side in enumerate(('a', 'b')):
            stage.columnconfigure(col, weight=1, uniform='view')
            v = self.views[side] = View(self, stage, side)
            v.canvas.grid(row=1, column=col, sticky='nsew', padx=(0, 3) if col == 0 else (3, 0))
        self.left_box = ttk.Combobox(stage, textvariable=self.left_name, state='readonly', width=20)
        self.left_box.grid(row=0, column=0, sticky='ew', padx=(0, 3), pady=(0, 2))
        self.left_box.bind('<<ComboboxSelected>>', lambda _e: self.pick_left())
        self.right_title = ttk.Label(stage, text='불량', font=(family, 10, 'bold'))
        self.right_title.grid(row=0, column=1, sticky='w', padx=(3, 0))

        # 오른쪽: 후보
        ttk.Label(right, textvariable=self.totals, justify='left', wraplength=262, font=(family, 9)).pack(side='bottom', anchor='w', pady=(4, 0))
        line = ttk.Frame(right)
        line.pack(side='bottom', fill='x', pady=(4, 0))
        for n, (v, text) in enumerate((('yes', '맞음 1'), ('no', '아님 2'), ('hold', '보류 3'), ('', '지움 0'))):
            ttk.Button(line, text=text, style='Small.TButton', command=lambda v=v: self.judge(v)).grid(row=0, column=n, padx=(0, 3))
        self.table = self.tree(right, (('n', '#', 38), ('kind', '구분', 68), ('look', '차이', 66), ('same', '장수', 40), ('verdict', '판정', 52)), 'headings', 12)
        self.table.tag_configure('strong', foreground=theme.RED_INK)
        self.table.tag_configure('no', foreground=theme.FAINT)
        self.table.bind('<<TreeviewSelect>>', lambda _e: self.picked())
        for key, v in (('1', 'yes'), ('2', 'no'), ('3', 'hold'), ('0', '')):
            self.table.bind(key, lambda _e, v=v: self.judge(v))
            self.table.bind(f'<KP_{key}>', lambda _e, v=v: self.judge(v))
        self.table.bind('<space>', lambda _e: self.toggle())
        for v in self.views.values():
            v.canvas.bind('<space>', lambda _e: self.toggle())

    @staticmethod
    def tree(parent, columns, show, height):
        frame = ttk.Frame(parent)
        frame.pack(fill='both', expand=True)
        t = ttk.Treeview(frame, columns=[c for c, *_ in columns if c != '#0'], show=show, height=height, selectmode='browse')
        for c, title, width in columns:
            t.heading(c, text=title)
            t.column(c, width=width, minwidth=width, stretch=c in ('#0', 'kind'), anchor='w' if c == '#0' else 'center')
        bar = ttk.Scrollbar(frame, orient='vertical', command=t.yview)
        t.configure(yscrollcommand=bar.set)
        bar.pack(side='right', fill='y')
        t.pack(side='left', fill='both', expand=True)
        return t

    # ---------------------------------------------------------------- 목록
    def refresh(self):
        """왼쪽 목록과 아래 합계를 지금 상태로."""
        t, picked = self.photos, self.photos.selection()
        t.delete(*t.get_children())
        for kind, paths in ((NORMAL, self.work.normals), (DEFECT, self.work.defects)):
            t.insert('', 'end', iid=kind, text=f'{kind} {len(paths)}장', open=True)
            for n, p in enumerate(paths):
                r = self.work.photo(kind, p)
                state, count = '', ''
                if kind == NORMAL and str(p) in self.work.normal_notes:
                    state = '기준 제외'
                elif r and r.get('stale'):
                    state = '다시 비교'
                elif r:
                    state = STATE.get(r['status'], '확인 필요')
                    if r['status'] == OK and r['share'] < .98:
                        state = '일부만 비교'
                    count = '–' if r['status'] == FAIL else len(self.work.shown(r))
                if kind == NORMAL:
                    state = '기준' if n == 0 and state in ('', STATE[OK]) else state
                t.insert(kind, 'end', iid=Work.key(kind, p), text=p.name, values=(state, count))
        if picked and t.exists(picked[0]):
            t.selection_set(picked[0])
        self.left_box.configure(values=[MIDDLE, *self.normal_names()])
        n = self.work.counts()
        self.same = self.work.same_places()
        self.totals.set(f"불량 {n['defect']}장: 위치 맞음 {n['ok']} · 확인 필요 {n['check']} · 비교 못 함 {n['fail']}\n"
                        f"후보 {n['marks']}곳: 맞음 {n['yes']} · 아님 {n['no']} · 보류 {n['hold']} · 미검토 {n['open']}\n"
                        + (f"위치 확인 필요 사진의 후보 {n['held']}곳은 따로\n" if n['held'] else '') +
                        f"약해서 숨긴 후보 {n['hidden']}곳 · 놓친 곳 {n['missed']}곳\n"
                        f"정상끼리 비교 {n['normal_checked']}장에서 표시 {n['normal_marks']}곳\n"
                        "‘장수’: 반복 칸 안 같은 자리에 나온 불량 사진 수")

    def normal_names(self):
        """{보일 이름: 경로} — 같은 이름의 사진이 있으면 번호로 가린다."""
        return {f'정상 {n} · {p.name}': p for n, p in enumerate(self.work.normals, 1) if str(p) in self.work.members}

    def path_of(self, iid):
        for kind, paths in ((NORMAL, self.work.normals), (DEFECT, self.work.defects)):
            for p in paths:
                if Work.key(kind, p) == iid:
                    return kind, p
        return None

    def add(self, kind):
        if self.busy():
            return
        files = filedialog.askopenfilenames(parent=self.page.winfo_toplevel(), title=f'{kind} 사진 고르기', filetypes=IMAGE_KINDS)
        if files:
            self.add_paths(kind, files)

    def add_paths(self, kind, files):
        self.project.add_inputs(files)           # 원본으로 등록: 어느 도구도 이 파일에 덮어쓰지 않는다
        n = self.work.add(kind, files)
        self.work.save()
        self.base = None
        self.refresh()
        more = f' ({len(files) - n}장은 이미 있거나 사진이 아니어서 넣지 않음)' if n < len(files) else ''
        self.status.set(f'{kind} 사진 {n}장을 넣었습니다.{more}')
        if self.key is None and n:
            self.photos.selection_set(Work.key(kind, (self.work.normals if kind == NORMAL else self.work.defects)[-n]))

    def remove(self):
        if self.key is None or self.busy():
            return
        self.work.remove(*self.key)
        self.work.save()
        self.key = self.loaded = self.base = None
        self.end_mode()
        self.refresh()
        self.show_rows()
        self.draw()

    def make_base(self):
        if self.key is None or self.key[0] != NORMAL or self.busy():
            self.status.set('기준으로 쓸 정상 사진을 목록에서 고르세요.')
            return
        cleared = bool(self.work.exclude)
        self.work.make_base(self.key[1])
        self.work.save()
        self.base = None
        self.refresh()
        self.status.set(f'{self.key[1].name}을(를) 기준으로 정했습니다. 다시 비교해 주세요.' + (' 뺄 곳은 지워졌으니 다시 지정하세요.' if cleared else ''))

    # ---------------------------------------------------------------- 일 (창이 멈추지 않게 따로)
    def busy(self):
        if self.worker and self.worker.is_alive():
            self.status.set('비교하는 중입니다. 끝나거나 [멈춤]을 누른 뒤에 하세요.')
            return True
        return False

    def start(self, only=None):
        if self.busy():
            return
        self.end_mode()
        self.cancel_event.clear()
        work, post, stop = self.work, self.inbox.put, self.cancel_event

        def job():
            try:
                work.run(only, stop, lambda *a: post(('progress', *a)), lambda *a: post(('base', *a)), lambda *a: post(('done', *a)))
                post(('end', ''))
            except Stopped:
                post(('end', '멈췄습니다. 끝난 사진의 결과는 남아 있습니다.'))
            except Exception as e:  # noqa: BLE001 — 무엇이든 화면에 알린다
                post(('fail', str(e) or type(e).__name__))
        self.worker = threading.Thread(target=job, name='pattern-compare', daemon=True)
        self.run_button.state(['disabled'])
        self.stop_button.state(['!disabled'])
        self.bar.pack(side='left', padx=(6, 0), after=self.stop_button)
        self.worker.start()
        self.listen()

    def listen(self):
        if self.timer is None:
            self.timer = self.page.after(60, self.hear)

    def hear(self):
        self.timer = None
        waiting = False
        while True:
            try:
                what, *data = self.inbox.get_nowait()
            except queue.Empty:
                break
            if what == 'progress':
                text, n, of = data
                self.bar.configure(maximum=of, value=n)
                self.status.set(f'비교하는 중 {n}/{of} · {text}')
            elif what == 'base':
                self.work.set_base(*data)
            elif what == 'done':
                key, out = data
                self.work.take(key, out)
                self.refresh()
                if self.key and Work.key(*self.key) == key:
                    self.chosen(True)
            elif what in ('end', 'fail'):
                self.worker.join()
                self.worker = None
                self.run_button.state(['!disabled'])
                self.stop_button.state(['disabled'])
                self.bar.pack_forget()
                self.refresh()
                n = self.work.counts()
                self.status.set(data[0] or f"비교를 마쳤습니다. 위치 확인 필요 {n['check']}장, 비교 못 함 {n['fail']}장은 먼저 살펴보세요.")
                if what == 'fail':
                    messagebox.showerror('비교하지 못했습니다', data[0], parent=self.page.winfo_toplevel())
            elif what == 'picture':
                self.arrived(*data)
        waiting = self.worker is not None or self.reading
        if waiting and self.page.winfo_exists():
            self.listen()

    reading = 0

    def fetch(self, what, job):
        """사진을 뒤에서 읽는다.  느린 폴더에서도 창이 멈추지 않는다."""
        self.reading += 1
        token, post = self.wanted, self.inbox.put

        def go():
            try:
                post(('picture', token, what, job(), ''))
            except Exception as e:  # noqa: BLE001
                post(('picture', token, what, None, str(e) or type(e).__name__))
        threading.Thread(target=go, name='pattern-picture', daemon=True).start()
        self.listen()

    def arrived(self, token, what, value, error):
        self.reading -= 1
        if token != self.wanted:                 # 그 사이 다른 사진을 골랐다
            return
        if error:
            self.status.set(error)
            return
        if what == 'photo':
            fresh = self.loaded is None or self.loaded[0].shape != value[0].shape
            self.loaded = value
            if fresh:
                self.fits['main'] = None
        elif what == 'base':
            self.base = value
            self.fits['base'] = None
        else:
            self.real[what] = value
        self.draw()

    # ---------------------------------------------------------------- 사진 고르기
    def chosen(self, again=False):
        picked = self.photos.selection()
        found = self.path_of(picked[0]) if picked else None
        if found is None or (found == self.key and not again):
            return
        if found != self.key:
            self.end_mode()
            self.loaded = None
        self.key = found
        self.wanted += 1
        self.real = {}
        self.flip = False
        self.left_name.set(MIDDLE)
        work = self.work
        self.fetch('photo', lambda: work.pictures(*found))
        self.show_rows()
        self.draw()

    def result(self):
        r = self.work.photo(*self.key) if self.key else None
        return None if r is None or r.get('stale') else r

    def show_rows(self):
        """오른쪽 후보 목록과 위의 이유 줄."""
        t, r = self.table, self.result()
        t.delete(*t.get_children())
        self.rows = []
        if self.key is None:
            self.reason.set('')
            return
        note = self.work.normal_notes.get(str(self.key[1])) if self.key[0] == NORMAL else None
        if note:
            self.reason.set(f'기준에서 뺀 정상 사진 · {note}')
        elif r is None:
            self.reason.set('아직 비교하지 않았습니다.' if self.work.photo(*self.key) is None else '정상 사진이나 뺄 곳이 바뀌었습니다. 다시 비교해 주세요.')
        else:
            words = [] if r['status'] == OK else ['위치 확인 필요' if r['status'] != FAIL else '비교 못 함']
            words += r['reasons']
            if r['status'] != FAIL and r['share'] < .995:
                words.append(f"{r['share'] * 100:.0f}%만 비교했습니다 (보라색은 보지 못한 곳)")
            self.rows = self.work.shown(r)
            if len(self.rows) > MOST_ROWS:
                words.append(f'후보 {len(self.rows)}곳 중 점수가 높은 {MOST_ROWS}곳만 목록에 있습니다')
                self.rows = self.rows[:MOST_ROWS]
            self.reason.set(' · '.join(words))
            key = Work.key(*self.key)
            for n, i in enumerate(self.rows, 1):
                c = r['candidates'][i]
                t.insert('', 'end', iid=str(i), values=(n, '뚜렷함' if c['kind'] == STRONG else c['kind'], c['look'], f"{self.same[key, i]}장" if (key, i) in self.same else '',
                                                        VERDICTS[c['verdict']]), tags=('no' if c['verdict'] == 'no' else 'strong' if c['kind'] == STRONG else '',))

    def level_changed(self):
        self.work.level = self.level.get()
        self.work.save()
        self.refresh()
        self.show_rows()
        self.draw()

    def picked(self):
        """후보를 고르면 그 자리를 두 화면 가운데에."""
        i = self.selected()
        r = self.result()
        if i is None or r is None:
            return
        x0, y0, x1, y1 = r['candidates'][i]['box']
        w, h = self.views['b'].size()
        k = min(6.0, .35 * min(w / max(x1 - x0, 12), h / max(y1 - y0, 12)))
        self.fits['main'] = k, (x0 + x1) / 2 - w / k / 2, (y0 + y1) / 2 - h / k / 2
        if self.left_name.get() != MIDDLE:
            self.pick_left()
        self.draw()

    def selected(self):
        s = self.table.selection()
        return int(s[0]) if s else None

    def judge(self, verdict):
        """판정하고 다음 후보로."""
        i, r = self.selected(), self.result()
        if i is None or r is None:
            self.status.set('판정할 후보를 오른쪽 목록에서 고르세요.')
            return 'break'
        if self.busy():
            return 'break'
        r['candidates'][i]['verdict'] = verdict
        self.work.save()
        at = self.rows.index(i)
        after = self.rows[min(at + 1, len(self.rows) - 1)]
        self.refresh()
        self.show_rows()
        if not self.table.exists(str(after)):
            after = self.rows[min(at, len(self.rows) - 1)] if self.rows else None
        if after is not None:
            self.table.selection_set(str(after))
            self.table.focus(str(after))
            self.table.see(str(after))
            self.table.focus_set()
        return 'break'

    def pick_left(self):
        """왼쪽에 정상 원본 한 장을 놓는다: 가운데값 그림만 믿지 않게."""
        name, r = self.left_name.get(), self.result()
        path = self.normal_names().get(name)
        if path is None or r is None or r['matrix'] is None or self.loaded is None:
            self.left_name.set(MIDDLE)
        else:
            i = self.selected()
            h, w = self.loaded[0].shape[:2]
            x0, y0, x1, y1 = r['candidates'][i]['box'] if i is not None else (0, 0, w, h)
            work = self.work
            self.real.pop(name, None)
            self.fetch(name, lambda: work.real_normal(path, r, ((x0 + x1) / 2, (y0 + y1) / 2), (w, h)))
        self.draw()

    def toggle(self):
        self.flip = not self.flip
        self.draw()
        return 'break'

    # ---------------------------------------------------------------- 뺄 곳·같은 자리·놓친 곳
    TELL = {'exclude': '왼쪽 기준 사진에서 스케일바·글자를 끌어 감싸세요. 모두 지우려면 [뺄 곳 지우기].',
            'points': '왼쪽 정상에서 한 곳, 오른쪽 불량에서 같은 자리를 번갈아 2~3쌍 찍으세요. 서로 먼 자리일수록 정확합니다.',
            'missed': '오른쪽 불량 사진에서 프로그램이 놓친 자리를 누르세요. 다시 누르면 지워집니다.'}

    def set_mode(self, mode):
        if self.mode == mode:
            self.end_mode()
            self.draw()
            return
        if self.busy():
            return
        if mode in ('exclude', 'points') and not self.work.normals:
            self.status.set('정상 사진을 먼저 넣어 주세요.')
            return
        r = self.result()
        if mode != 'exclude' and (self.key is None or self.key[0] != DEFECT or r is None or not r['digest']):
            self.status.set('비교를 마친 불량 사진을 왼쪽 목록에서 고르세요.')
            return
        self.end_mode()
        self.mode = mode
        self.points = ([], [])
        self.flip = False
        for m, button in self.mode_buttons.items():          # 좁은 창에서도 지금 쓸 단추가 모두 보이게
            if m != mode:
                button.pack_forget()
        self.mode_buttons[mode].configure(text='끝내기')
        if mode != 'missed':
            self.act_button.configure(text='뺄 곳 지우기' if mode == 'exclude' else '다시 비교')
            self.act_button.pack(side='left')
            if self.base is None:
                path = self.work.normals[0]
                self.fetch('base', lambda: store.read(path)[0])
        self.status.set(self.TELL[mode])
        self.draw()

    def end_mode(self):
        for mode, text in (('exclude', '뺄 곳 지정'), ('points', '같은 자리 찍기'), ('missed', '놓친 곳 표시')):
            self.mode_buttons[mode].pack_forget()
            self.mode_buttons[mode].configure(text=text)
            self.mode_buttons[mode].pack(side='left', padx=(0, 4))
        self.act_button.pack_forget()
        self.mode = self.box = None

    def act(self):
        if self.mode == 'exclude':
            self.change_exclude([])
        elif self.mode == 'points':
            a, b = self.points
            n = min(len(a), len(b))
            try:
                self.work.set_points(self.key[1], a[:n], b[:n])
            except ValueError as e:
                self.status.set(str(e))
                return
            self.start({Work.key(*self.key)})

    def change_exclude(self, boxes):
        self.work.exclude = boxes
        self.work.outdate()
        self.work.save()
        self.refresh()
        self.show_rows()
        self.status.set(f'뺄 곳 {len(boxes)}군데. [비교 시작]을 누르면 적용됩니다.')
        self.draw()

    def press(self, view, x, y):
        view.canvas.focus_set()
        if view.image is None:
            return
        px, py = view.to_image(x, y)
        h, w = view.image.shape[:2]
        inside = 0 <= px < w and 0 <= py < h
        if self.mode == 'exclude' and view.side == 'a':
            self.box = [px, py, px, py]
        elif self.mode == 'points' and inside:
            a, b = self.points
            mine, other = (a, b) if view.side == 'a' else (b, a)
            if len(mine) > len(other) or view.side == 'b' and len(a) == len(b):
                self.status.set('같은 자리를 반대쪽 사진에서 먼저 찍으세요.' if len(mine) > len(other) else '왼쪽 정상 사진부터 찍으세요.')
            elif len(mine) < 3:
                mine.append((px, py))
                self.draw()
        elif self.mode == 'missed' and view.side == 'b' and inside:
            spots = self.result()['missed']
            k = self.tf(view)[0]
            near = [s for s in spots if np.hypot(s[0] - px, s[1] - py) * k < 14]
            if near:
                spots.remove(near[0])
            else:
                spots.append([round(px, 1), round(py, 1)])
            self.work.save()
            self.refresh()
            self.draw()

    def move(self, view, x, y):
        if self.box and view.side == 'a':
            self.box[2:] = view.to_image(x, y)
            self.draw()

    def release(self, view, x, y):
        if not self.box:
            return
        h, w = view.image.shape[:2]
        xs, ys = sorted((self.box[0], self.box[2])), sorted((self.box[1], self.box[3]))
        box = [max(0, round(xs[0])), max(0, round(ys[0])), min(w, round(xs[1])), min(h, round(ys[1]))]
        self.box = None
        if box[2] - box[0] >= 4 and box[3] - box[1] >= 4:
            self.change_exclude([*self.work.exclude, tuple(box)])
        else:
            self.draw()

    # ---------------------------------------------------------------- 그리기
    def group(self, view):
        return 'base' if view.side == 'a' and self.mode in ('exclude', 'points') else 'main'

    def tf(self, view):
        g = self.group(view)
        if self.fits[g] is None:
            image = self.base if g == 'base' else self.loaded[0] if self.loaded else None
            if image is None:
                return 1.0, 0.0, 0.0
            (w, h), (ih, iw) = view.size(), image.shape[:2]
            k = min(w / iw, h / ih)
            return k, -(w / k - iw) / 2, -(h / k - ih) / 2
        return self.fits[g]

    def fit(self):
        self.fits = {'main': None, 'base': None}
        self.draw()

    def zoom(self, view, by, x, y):
        k, ox, oy = self.tf(view)
        new = min(max(k * by, .02), 20)
        self.fits[self.group(view)] = new, ox + x / k - x / new, oy + y / k - y / new
        self.draw()

    def grab(self, view, x, y):
        self.grabbed = x, y, self.tf(view)

    def drag(self, view, x, y):
        if self.grabbed:
            gx, gy, (k, ox, oy) = self.grabbed
            self.fits[self.group(view)] = k, ox - (x - gx) / k, oy - (y - gy) / k
            self.draw()

    def draw(self):
        if 'b' not in self.views:
            return
        a, b = self.views['a'], self.views['b']
        image, look, seen = self.loaded or (None, None, None)
        name = self.left_name.get()
        normal = look if name == MIDDLE else self.real.get(name)
        kind = self.key[0] if self.key else DEFECT
        r = self.result()
        a.image = self.base if self.group(a) == 'base' else normal
        if self.flip and normal is not None:
            b.image, title = normal, '정상 모습 (스페이스: 되돌리기)'
        else:
            b.image, title = None if image is None else store.blind(image, seen if r else None), f'{kind} · {self.key[1].name}' if self.key else kind
        self.right_title.configure(text=title, foreground=theme.BLUE_INK if self.flip else theme.INK)
        for v in (a, b):
            v.show()
        if self.group(a) == 'base' and a.image is not None:
            for box in [*self.work.exclude, *([self.box] if self.box else [])]:
                a.canvas.create_rectangle(*a.to_screen(*box[:2]), *a.to_screen(*box[2:]), outline='#c77dff', width=2, dash=(4, 3))
        elif a.image is None:
            text = '비교하면 정상 모습이 여기에 나옵니다' if r is None else '비교하지 못한 사진입니다' if r['status'] == FAIL else ''
            a.canvas.create_text(a.size()[0] / 2, a.size()[1] / 2, text=text, fill='white', width=a.size()[0] - 20)
        if self.mode == 'points':
            for v, spots in ((a, self.points[0]), (b, self.points[1])):
                for n, p in enumerate(spots, 1):
                    self.cross(v, p, str(n), '#4cff88')
        elif r is not None and b.image is not None:
            chosen = self.selected()
            for n, i in enumerate(self.rows, 1):
                c = r['candidates'][i]
                color = '#8e8e93' if c['verdict'] == 'no' else store.STRONG_COLOR if c['kind'] == STRONG else store.WEAK_COLOR
                for v in (a, b) if i == chosen and self.group(a) == 'main' and a.image is not None else (b,):
                    x0, y0 = v.to_screen(*c['box'][:2])
                    x1, y1 = v.to_screen(*c['box'][2:])
                    item = v.canvas.create_rectangle(x0 - 4, y0 - 4, x1 + 4, y1 + 4, outline=color, width=3 if i == chosen else 1)
                    v.canvas.create_text(x0 - 4, y0 - 5, text=str(n), anchor='sw', fill=color)
                    if i != chosen:
                        v.canvas.tag_bind(item, '<Button-1>', lambda _e, i=i: self.mode or self.table.selection_set(str(i)))
            for p in r['missed']:
                self.cross(b, p, '놓침', store.MISSED_COLOR)

    @staticmethod
    def cross(view, p, text, color):
        x, y = view.to_screen(*p)
        view.canvas.create_line(x - 8, y, x + 8, y, fill=color, width=2)
        view.canvas.create_line(x, y - 8, x, y + 8, fill=color, width=2)
        view.canvas.create_text(x + 9, y - 9, text=text, anchor='sw', fill=color)

    # ---------------------------------------------------------------- 내보내기
    def export(self):
        if self.busy():
            return
        try:
            folder = self.work.export()
        except (OSError, ValueError) as e:
            messagebox.showerror('저장하지 못했습니다', str(e), parent=self.page.winfo_toplevel())
            return
        self.status.set(f'저장했습니다 · {folder}')

    def copy_summary(self):
        text = self.work.summary()
        top = self.page.winfo_toplevel()
        top.clipboard_clear()
        top.clipboard_append(text)
        self.status.set('숫자 요약을 복사했습니다. 사진·파일 이름·폴더 이름은 들어 있지 않습니다.')

    def panel_shown(self):
        self.draw()

    def close_panel(self):
        self.cancel_event.set()
        if self.timer is not None:
            self.page.after_cancel(self.timer)
            self.timer = None


def build_panel(parent, project, tool):
    return PatternCompare(parent, project, tool)


if __name__ == '__main__':
    from suite.core import Project, load_context
    root = tk.Tk()
    root.title('현미경 다른 점 찾기')
    root.geometry('1280x800')
    theme.apply(root)
    app = build_panel(root, Project(load_context()['project_dir']), None)
    root.protocol('WM_DELETE_WINDOW', lambda: (app.close_panel(), root.destroy()))
    root.mainloop()
