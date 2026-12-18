"""Screen: two images of the same place — line up, overlay, difference, measure the same features."""
from __future__ import annotations

import json
import os
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import numpy as np
from PIL import Image, ImageDraw, ImageTk

import pair_compare as pc
from comparison_data import read_records
from measure_io import FORMATS
from measure_math import AXES, segments
from suite import theme

MODES = ('나란히', '겹쳐 보기', '밀어 보기', '차이 강조')
COLOR = {'a': '#19b39a', 'b': '#ff8a3d'}
SLIDER = {'겹쳐 보기': ('불량 B 비율', 50), '밀어 보기': ('경계 위치', 50), '차이 강조': ('차이 기준(밝기)', 30)}


GROUPS = ('stage', 'measure')
SIDE_OF = {'a': 'a', 'b': 'b', 'ma': 'a', 'mb': 'b'}       # a canvas -> the image it shows (measurable canvases)


SIDE_TAG = {'normal': '[정상] ', 'defect': '[불량] '}
OLD_GROUP_STATE = '.여러장비교_작업.json'   # the old many-image comparison's lists (read only: the tool is gone)


def old_group_entries(project):
    """The normal/defect lists the user made in the old many-image comparison: [{'path', 'side'}] — read, never written."""
    try:
        data = json.loads((project.output_dir('comparison') / OLD_GROUP_STATE).read_text('utf-8'))
        if data.get('schema') == 1:
            return [e for e in data.get('entries', []) if isinstance(e, dict) and Path(e.get('path', '')).is_file()]
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    return []


# 피클 #157: the right 직접 측정 pane at the default window 1320×850 — pictures 110 px high (they grow with the window,
# and get smaller first when it is small), the table keeps at least 3 rows (both grow with the window)
MEASURE_HEIGHT = 110
TABLE_ROWS = 3
MEASURE_MIN = 80        # a smaller window takes table rows before the pictures go below this


class View:
    """A canvas that draws a picture in A's coordinates with the shared zoom/position."""

    def __init__(self, panel, parent, side, group='stage', **size):
        self.panel, self.side, self.group = panel, side, group
        self.canvas = tk.Canvas(parent, background=theme.INK, highlightthickness=0, cursor='crosshair', **size)
        self.photo = None
        self.last_image = None
        self.title = ''
        c = self.canvas
        g = group
        c.bind('<Configure>', lambda _e: panel.resized(g))
        c.bind('<MouseWheel>', lambda e: panel.zoom_at(1.25 if e.delta > 0 else 0.8, e.x, e.y, g))
        c.bind('<Button-4>', lambda e: panel.zoom_at(1.25, e.x, e.y, g))
        c.bind('<Button-5>', lambda e: panel.zoom_at(0.8, e.x, e.y, g))
        c.bind('<ButtonPress-3>', lambda e: panel.pan_start(e.x, e.y, g))
        c.bind('<B3-Motion>', lambda e: panel.pan_move(e.x, e.y, g))
        c.bind('<Button-1>', lambda e: panel.click(self.side, e.x, e.y))
        c.bind('<Motion>', lambda e: panel.hover(self.side, e.x, e.y))

    def size(self):
        return max(self.canvas.winfo_width(), 20), max(self.canvas.winfo_height(), 20)

    def show(self, image):
        self.canvas.delete('all')
        self.last_image = image
        self.photo = ImageTk.PhotoImage(image, master=self.canvas)
        self.canvas.create_image(0, 0, anchor='nw', image=self.photo)
        if self.title:          # 피클 #157: the name sits on the picture, not on a line of its own above it
            item = self.canvas.create_text(4, 2, anchor='nw', text=self.title, fill=COLOR.get(self.side[-1], 'white'),
                                           font=(theme.font_family(self.canvas), 9, 'bold'))
            box = self.canvas.bbox(item)
            if box:
                back = self.canvas.create_rectangle(box[0] - 2, box[1] - 1, box[2] + 2, box[3] + 1,
                                                    fill=theme.INK, outline='')
                self.canvas.tag_lower(back, item)


class PairPanel:
    def __init__(self, parent, project):
        self.project = project
        self.records = {}
        self.files = []
        self.a = self.b = None
        self.ratio, self.offset, self.score = 1.0, (0.0, 0.0), None
        self.aligned = self.mask = None
        self.rows: list[pc.PairRow] = []
        self.pending = {'a': [], 'b': []}
        # each group of canvases has its own zoom/position, in A's coordinates: the left stage (the view modes) and
        # the right 직접 측정 pane (A and B side by side, always — 뮤즈 149-2)
        self.tf = {g: {'zoom': 1.0, 'origin': (0.0, 0.0), 'fit': True, 'moved': False} for g in GROUPS}
        self.cache = {}
        self.changed = None
        self.status = tk.StringVar(parent)
        self.result = tk.StringVar(parent)
        self.note = tk.StringVar(parent)
        self.mode = tk.StringVar(parent, value=MODES[0])
        self.axis = tk.StringVar(parent, value=AXES[2])
        self.level = tk.DoubleVar(parent, value=50)
        self.info = {'a': tk.StringVar(parent), 'b': tk.StringVar(parent)}

        page = ttk.Frame(parent)
        page.pack(fill='both', expand=True)
        self.frame = page
        top = ttk.Frame(page)
        top.pack(fill='x', pady=(0, 4))
        self.pickers = {}
        self.titles = {}
        # Who owns each slot's image: 'auto' (picked by the program, replaced while no work is done on it) or
        # 'user' (picked by the user — never replaced automatically).  All choosing goes through select().
        self.owner = {'a': 'auto', 'b': 'auto'}
        self.roles = {'a': None, 'b': None}        # the real role of the image in each slot (user-confirmed)
        self.role_vars = {}
        self.model = pc.role_model(None)
        self.note_roles = ''
        # [비교 저장] first, on the right: whatever the left side needs, the button is never cut (피클 N1 — at the hub's
        # 1320 × 850 with roles not known the row ran over and showed ‘비교 ㅈ’)
        self.save_button = ttk.Button(top, text='비교 저장', style='Primary.TButton', command=self.save)
        self.save_button.pack(side='right')
        for side, title in (('a', '정상부 A'), ('b', '불량부 B')):
            self.titles[side] = ttk.Label(top, text=title, foreground=COLOR[side])
            self.titles[side].pack(side='left', padx=(0 if side == 'a' else 10, 4))
            box = ttk.Combobox(top, state='readonly', width=18)
            box.pack(side='left')
            box.bind('<<ComboboxSelected>>', lambda _e, s=side: self.choose(s))
            self.pickers[side] = box
            # 도구 재편 단계 1: the user says what each image is, right here (optional — without it A/B is compared)
            for role, word in (('normal', '정상'), ('defect', '불량')):
                var = tk.BooleanVar(parent, value=False)
                # a check box with its word (피클 N2: the flat Toolbutton read as a label, not as something to press)
                ttk.Checkbutton(top, text=word, variable=var,
                                command=lambda s=side, r=role: self.set_role(s, r)).pack(side='left', padx=(6 if role == 'normal' else 2, 0))
                self.role_vars[(side, role)] = var
        ttk.Button(top, text='이미지 추가', command=self.add).pack(side='left', padx=8)

        tools = ttk.Frame(page)
        tools.pack(fill='x', pady=(0, 4))
        for m in MODES:
            ttk.Radiobutton(tools, text=m, value=m, variable=self.mode, command=self.mode_changed).pack(side='left', padx=(0, 6))
        self.slider_label = ttk.Label(tools, text='')
        self.slider_label.pack(side='left', padx=(10, 4))
        self.slider = ttk.Scale(tools, from_=0, to=100, variable=self.level, command=lambda _v: self.slid(), length=160)
        self.slider.pack(side='left')
        ttk.Separator(tools, orient='vertical').pack(side='left', fill='y', padx=10)
        ttk.Button(tools, text='위치 자동 맞춤', command=self.auto_align).pack(side='left')
        for text, d in (('←', (-1, 0)), ('→', (1, 0)), ('↑', (0, -1)), ('↓', (0, 1))):
            ttk.Button(tools, text=text, width=3, command=lambda d=d: self.nudge(*d)).pack(side='left', padx=1)
        ttk.Button(tools, text='맞춤 보기', command=self.fit).pack(side='right')

        # 도구 재편 단계 7: 다르게 보이는 영역 — 어느 보기에서나 윤곽, 면적률, 민감도, 캡처 (판정이 아님)
        region_row = ttk.Frame(page)
        region_row.pack(fill='x', pady=(0, 4))
        self.region_on = tk.BooleanVar(parent, value=False)
        self.sensitivity = tk.DoubleVar(parent, value=pc.DEFAULT_SENSITIVITY)
        self.region_text = tk.StringVar(parent, value='')
        self.region_data = None
        self.region_toggle = ttk.Checkbutton(region_row, text='다르게 보이는 영역 표시', variable=self.region_on,
                                             command=self.region_changed)
        self.region_toggle.pack(side='left')
        self.capture_button = ttk.Button(region_row, text='캡처 저장', command=self.save_capture, state='disabled')
        self.capture_button.pack(side='right')
        ttk.Label(region_row, text='민감도').pack(side='left', padx=(10, 4))
        self.sensitivity_scale = ttk.Scale(region_row, from_=0, to=100, variable=self.sensitivity, length=140,
                                           command=lambda _v: self.sensitivity_changed())
        self.sensitivity_scale.pack(side='left')
        self.sensitivity_scale.state(['disabled'])
        ttk.Label(region_row, textvariable=self.region_text, foreground=theme.RED).pack(side='left', padx=(10, 0))
        self.region_caution = ttk.Label(page, text=f'{pc.REGION_NOTE} · {pc.ALIGN_CAUTION}', foreground=theme.MUTED)

        ttk.Label(page, textvariable=self.status, wraplength=1000, foreground=theme.MUTED).pack(side='bottom', anchor='w', pady=(4, 0))
        body = ttk.PanedWindow(page, orient='horizontal')
        body.pack(fill='both', expand=True)
        self.stage = ttk.Frame(body)
        side = ttk.Frame(body, width=380)
        body.add(self.stage, weight=3)
        body.add(side, weight=2)
        self.stage.rowconfigure(0, weight=1)
        self.views = {'a': View(self, self.stage, 'a'), 'b': View(self, self.stage, 'b'), 'o': View(self, self.stage, 'o')}

        ttk.Label(side, textvariable=self.result, wraplength=330, foreground=theme.INK,
                  font=(theme.font_family(parent), 10, 'bold')).pack(anchor='w', pady=(0, 4))
        note = ttk.Frame(side)
        note.pack(fill='x', pady=(0, 6))
        ttk.Label(note, text='관찰 내용').pack(side='left')
        ttk.Entry(note, textvariable=self.note).pack(side='left', fill='x', expand=True, padx=(4, 0))
        # 뮤즈 149-2 (쥬드님 실사용): 직접 측정은 오른쪽에서 — A와 B를 한 번에 보며 같은 곳을 두 점씩 찍음 (왼쪽 보기와 상관없이)
        box = ttk.LabelFrame(side, text='직접 측정 · A·B 함께 보며 재기', padding=6)
        self.measure_box = box
        box.pack(fill='both', expand=True)
        self.steps = tk.StringVar(parent)
        steps = ttk.Label(box, textvariable=self.steps, foreground=theme.INK)
        steps.pack(anchor='w', fill='x')
        steps.bind('<Configure>', lambda e: steps.configure(wraplength=max(e.width - 4, 200)))
        # 피클 #157: at the default window (1320×850) the table showed 0 rows and the buttons were squashed — pack
        # gives space in packing order and takes it back from the last packed first.  So the buttons, the table
        # (at least 3 rows) and the lines above it are packed first (from the bottom), and the two pictures last:
        # they take what is left and are the ones that get smaller when the window is small.
        line = ttk.Frame(box)
        line.pack(side='bottom', fill='x', pady=(4, 0))
        ttk.Button(line, text='선택 삭제', command=self.remove).pack(side='left')
        ttk.Button(line, text='찍던 점 취소', command=self.cancel_points).pack(side='left', padx=4)
        ttk.Button(line, text='두 행 짝짓기', command=self.pair_rows).pack(side='left')
        ttk.Button(line, text='짝 풀기', command=self.unpair_rows).pack(side='left', padx=(4, 0))
        self.table = ttk.Treeview(box, columns=('axis', 'a', 'b', 'diff', 'pct', 'why'), height=TABLE_ROWS,
                                  selectmode='extended')
        for c, t, w in (('#0', '#', 30), ('axis', '방향', 56), ('a', '정상 A', 72), ('b', '불량 B', 72),
                        ('diff', '차이 B−A', 64), ('pct', '변화율', 58), ('why', '짝·비교 불가 사유', 220)):
            self.table.heading(c, text=t)
            self.table.column(c, width=w, minwidth=28, anchor='center', stretch=False)
        self.table.pack(side='bottom', fill='both', expand=True, pady=(4, 0))
        info = ttk.Frame(box)
        info.pack(side='bottom', fill='x')
        for s_ in ('a', 'b'):     # one line each (no wrapping): the table below needs the height
            ttk.Label(info, textvariable=self.info[s_], foreground=theme.MUTED,
                      font=(theme.font_family(parent), 8)).pack(anchor='w')
        line = ttk.Frame(box)
        line.pack(side='bottom', fill='x', pady=(4, 0))
        ttk.Label(line, text='방향').pack(side='left')
        ttk.Combobox(line, textvariable=self.axis, values=AXES, state='readonly', width=6).pack(side='left', padx=4)
        ttk.Button(line, text='맞춤', command=lambda: self.fit('measure')).pack(side='left', padx=(4, 0))
        ttk.Button(line, text='직접 측정 기록 가져오기', command=self.import_records).pack(side='right')
        pane = ttk.Frame(box)
        pane.pack(side='top', fill='both', expand=True, pady=(4, 0))
        pane.columnconfigure(0, weight=1, uniform='measure')
        pane.columnconfigure(1, weight=1, uniform='measure')
        pane.rowconfigure(0, weight=1)
        for col, name in enumerate(('ma', 'mb')):
            self.views[name] = View(self, pane, name, 'measure', height=MEASURE_HEIGHT, width=160)
            self.views[name].canvas.grid(row=0, column=col, sticky='nsew', padx=(0, 2) if col == 0 else (2, 0))
        box.bind('<Configure>', lambda _e: self.after_fit(), add='+')
        self.table.tag_configure('big', foreground=theme.RED, background=theme.RED_SOFT)
        self.table.bind('<<TreeviewSelect>>', lambda _e: self.repaint())
        self.mode_changed()
        self.panel_shown()

    # ------------------------------------------------------------------ images
    def panel_shown(self):
        self.records, _ = read_records(self.project)
        self.files = [p for p in self.project.inputs() if p.suffix.lower() in FORMATS and p.is_file()]
        sides = self.file_sides()
        names = [f"{SIDE_TAG.get(sides[i], '')}{i + 1}. {p.name}" for i, p in enumerate(self.files)]
        for side, box in self.pickers.items():
            box.configure(values=names)
            current = getattr(self, side)
            if current and current.path in self.files:
                box.current(self.files.index(current.path))
        if len(self.files) >= 2:
            self.auto_choose(sides)
        self.show_roles(sides)
        self.refresh()

    def work_started(self):
        """Measured lines or points being placed: the images are in use."""
        return bool(self.rows or any(self.pending.values()))

    def select(self, side, index, owner):
        """The one way an image gets into a slot."""
        self.owner[side] = owner
        self.pickers[side].current(index)
        self.load(side, self.files[index], align=side == 'b' and self.a is not None)

    def auto_choose(self, sides):
        """The images the program picks for A and B, worked out again each time the screen is shown (roles may
        have been set meanwhile).  A slot the user picked stays as picked.  With both roles known:
        A = the first normal image, B = the first defect image.  Otherwise two different images, and their
        roles stay ‘미확인’."""
        index = {side: (self.files.index(getattr(self, side).path)
                        if getattr(self, side) and getattr(self, side).path in self.files else None) for side in 'ab'}
        want = dict(index)
        normal = next((i for i, s in enumerate(sides) if s == 'normal'), None)
        defect = next((i for i, s in enumerate(sides) if s == 'defect'), None)
        auto = {side: self.owner[side] == 'auto' for side in 'ab'}
        if auto['a']:
            want['a'] = normal if normal is not None else next(
                (i for i, s in enumerate(sides) if s != 'defect' and (auto['b'] or i != index['b'])), 0)
        if auto['b']:
            want['b'] = defect if defect is not None and defect != want['a'] else next(
                (i for i, s in enumerate(sides) if i != want['a'] and s != 'normal'),
                next(i for i in range(len(self.files)) if i != want['a']))
        if want['a'] == want['b']:                 # never the same image on both sides
            free = 'b' if auto['b'] else 'a'
            want[free] = next(i for i in range(len(self.files)) if i != want['b' if free == 'a' else 'a'])
        change = [side for side in ('a', 'b') if want[side] != index[side]]
        if not change:
            return
        if self.work_started() and None not in (index['a'], index['b']):
            # measured already: the points belong to these images — keep them unless the user says to change
            names = ' · '.join(f"{side.upper()} {self.files[index[side]].name} → {self.files[want[side]].name}"
                               for side in change)
            if not messagebox.askyesno('정상·불량 이미지 바꾸기',
                                       f"정상·불량 지정에 맞춰 이미지를 바꿀까요?\n{names}\n"
                                       f"바꾸면 바뀐 쪽에 찍은 측정점이 지워집니다. ‘아니요’를 누르면 지금 이미지와 측정이 그대로 남습니다.",
                                       parent=self.frame):
                for side in change:
                    self.owner[side] = 'user'      # kept by the user's answer: not asked again
                return
        for side in change:
            self.select(side, want[side], 'auto')

    def show_roles(self, sides):
        """Name each slot by the role its image really has (pc.role_model): ‘정상 A’ / ‘불량 B’ only when the user
        said so (the [정상]/[불량] buttons, or an earlier normal/defect list); the difference is ‘불량 B − 정상 A’
        only for A normal and B defect, otherwise ‘B − A’."""
        for side in ('a', 'b'):
            picture = getattr(self, side)
            self.roles[side] = (sides[self.files.index(picture.path)]
                                if picture is not None and picture.path in self.files else None)
        self.model = m = pc.role_model(self.roles)
        for side in ('a', 'b'):
            self.titles[side].configure(text=m[side + '_label'])
            for role in ('normal', 'defect'):
                self.role_vars[(side, role)].set(self.roles[side] == role)
        self.table.heading('a', text=m['a_label'])
        self.table.heading('b', text=m['b_label'])
        self.table.heading('diff', text=f"차이 {m['difference'].replace(' ', '')}")
        self.measure_box.configure(text=f"직접 측정 · {m['a_label']}·{m['b_label']} 함께 보며 재기")
        for side in ('a', 'b'):
            self.views['m' + side].title = m[side + '_label']
        if self.a and self.b and not (self.roles['a'] == 'normal' and self.roles['b'] == 'defect'):
            self.note_roles = ('정상/불량을 정하지 않아 A·B로 비교합니다 — A·B 옆 [정상]/[불량]을 누르면 '
                               '정상·불량 비교로 저장됩니다.')
        else:
            self.note_roles = ''

    ROLE_FILE = '두장_역할.json'

    def user_roles(self):
        """{image path (normcase): 'normal' | 'defect' | ''} — what the user said on this screen ('' = cleared)."""
        try:
            data = json.loads((self.project.output_dir('comparison') / self.ROLE_FILE).read_text('utf-8'))
            return dict(data.get('roles', {})) if data.get('schema') == 1 else {}
        except (OSError, ValueError, AttributeError):
            return {}

    def set_role(self, side, role):
        """[정상]/[불량] beside a slot: the image in it becomes that — pressed again, not known.  Only the user
        decides; nothing is set for them."""
        picture = getattr(self, side)
        if picture is None:
            self.status.set('먼저 이미지를 고르세요.')
            self.show_roles(self.file_sides())
            return
        key = os.path.normcase(str(Path(picture.path).resolve()))
        roles = self.user_roles()
        roles[key] = '' if self.roles[side] == role else role
        path = self.project.output_dir('comparison') / self.ROLE_FILE
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_name(path.name + '.tmp')
        temp.write_text(json.dumps({'schema': 1, 'roles': roles}, ensure_ascii=False), 'utf-8')
        os.replace(temp, path)
        self.owner[side] = 'user'                     # what the user marked stays where it is
        self.panel_shown()

    def file_sides(self):
        """'normal' / 'defect' / None for each image: what the user said on this screen, else the normal/defect lists
        the user made earlier in the many-image comparison (old cases)."""
        mine = self.user_roles()
        entries = old_group_entries(self.project)
        known = {}
        for e in entries:
            try:
                known.setdefault(os.path.normcase(str(Path(e['path']).resolve())), e['side'])
            except (KeyError, OSError, TypeError):
                continue
        out = []
        for p in self.files:
            key = os.path.normcase(str(p.resolve()))
            out.append((mine[key] or None) if key in mine else known.get(key))
        return out

    def add(self):
        files = filedialog.askopenfilenames(filetypes=[('현미경 이미지', ' '.join('*' + s for s in sorted(FORMATS))), ('모든 파일', '*')])
        if files:
            self.project.add_inputs(files)
            self.panel_shown()

    def choose(self, side):
        n = self.pickers[side].current()
        if 0 <= n < len(self.files):
            self.select(side, n, 'user')            # the user's pick: kept, never replaced automatically
            self.show_roles(self.file_sides())

    def load(self, side, path, align=True):
        try:
            picture = pc.open_picture(path, self.records)
        except (OSError, ValueError, EOFError, Image.DecompressionBombError) as exc:
            self.status.set(f'{Path(path).name} 열기 실패 · {exc}')
            return
        setattr(self, side, picture)
        for r in self.rows:  # lines on the replaced image no longer apply
            setattr(r, side, None)
        self.rows = [r for r in self.rows if r.a or r.b]
        self.pending = {'a': [], 'b': []}
        self.cache.clear()
        if not picture.scale:
            self.read_footer(side, picture)
        if side == 'a':
            for g in GROUPS:
                self.tf[g]['fit'], self.tf[g]['moved'] = True, False
        if align and self.a and self.b:
            self.auto_align()
        else:
            self.update_alignment()

    def read_footer(self, side, picture):
        """Read the scale bar in the background; the values switch to nm when found."""
        picture.scale_source = '축척 읽는 중… (값은 우선 px)'
        box = []

        def work():
            try:
                box.append(pc.footer_scale(picture.image))
            except Exception:
                box.append(None)
        worker = threading.Thread(target=work, daemon=True)
        worker.start()
        self.workers = [w for w in getattr(self, 'workers', []) if w.is_alive()] + [worker]

        def wait():  # Tk only on its own thread: look for the answer from here
            if worker.is_alive():
                self.frame.after(150, wait)
            elif self.frame.winfo_exists():
                self.footer_done(side, picture, box[0] if box else None)
        self.frame.after(150, wait)

    def footer_done(self, side, picture, scale):
        if getattr(self, side) is not picture:
            return
        if scale:
            picture.scale = scale
            picture.scale_source = f'하단 스케일바 자동 판독 ({scale.label_value:g} {scale.label_unit} · {scale.x_nm:.4g} nm/px)'
            if self.a and self.b and self.a.scale and self.b.scale and abs(pc.ratio_of(self.a, self.b) - self.ratio) > 1e-6:
                self.auto_align()
                return
        else:
            picture.scale_source = '축척을 읽지 못함 · 값은 px (직접 측정에서 축척을 확정해 저장하면 nm로 비교)'
        self.refresh()

    # ------------------------------------------------------------------ alignment
    def auto_align(self):
        if not (self.a and self.b):
            return
        try:
            self.ratio = pc.ratio_of(self.a, self.b)
            self.offset, score = pc.auto_align(self.a, self.b, self.ratio)
            self.score = min(1.0, score)
        except Exception as exc:
            self.status.set(f'자동 맞춤 실패 · {exc}')
            self.offset, self.score = (0.0, 0.0), None
        self.update_alignment()

    def nudge(self, dx, dy):
        if self.a and self.b:
            self.offset = (self.offset[0] + dx, self.offset[1] + dy)
            self.update_alignment()

    def update_alignment(self):
        self.cache.clear()
        if self.a and self.b:
            self.aligned, self.mask = pc.warp_b(self.a, self.b, self.ratio, self.offset)
            # Lines paired by place are paired again for the new position (pairs made by the user stay).
            self.rows = pc.repair(self.rows, self.a, self.b, self.ratio, self.offset)
        else:
            self.aligned = self.mask = None
        self.changed = None
        self.region_data = None
        self.refresh()

    # ------------------------------------------------------------------ 다르게 보이는 영역 (단계 7)
    def region_changed(self):
        on = self.region_on.get()
        self.sensitivity_scale.state(['!disabled'] if on else ['disabled'])
        if on:
            self.region_caution.pack(fill='x', anchor='w', pady=(0, 4), after=self.region_toggle.master)
        else:
            self.region_caution.pack_forget()
        self.refresh()

    def sensitivity_changed(self):
        self.region_data = None
        if self.region_on.get():
            self.refresh()

    def region(self):
        """The current region (A grid), worked out again after a move, a new image or a new sensitivity."""
        if not (self.region_on.get() and self.a and self.b and self.aligned is not None):
            return None
        if self.region_data is None:
            self.region_data = pc.region(self.a, self.b, self.ratio, self.offset, self.sensitivity.get())
        return self.region_data

    def draw_region(self, picture, size, group='stage'):
        r = self.region()
        if r is None:
            return picture
        key = ('region', round(r.sensitivity, 3), self.offset, self.ratio)
        line = self.rendered(r.outline.convert('RGB'), size, key, group).convert('L').point(lambda v: 255 if v > 40 else 0)
        return pc.outlined(picture, line)

    def save_capture(self):
        if not (self.region_on.get() and self.a and self.b):
            return None
        try:
            self.show_roles(self.file_sides())
            folder, r = pc.save_capture(self.project, self.a, self.b, self.ratio, self.offset, self.sensitivity.get(),
                                        roles=dict(self.roles), note=self.note.get().strip())
        except (OSError, ValueError, OverflowError) as exc:
            self.status.set(f'캡처 저장 실패 · {exc}')
            return None
        self.status.set(f'차이 영역 캡처 저장 · {folder.name} · {pc.region_caption(r.percent, r.sensitivity)} '
                        f'(1페이지 요약의 대표 이미지로 쓰입니다)')
        return folder

    # ------------------------------------------------------------------ view
    def mode_changed(self):
        mode = self.mode.get()
        for v in self.views.values():
            if v.group == 'stage':          # the right 직접 측정 pane stays in every view
                v.canvas.grid_forget()
        for i in (0, 1):
            self.stage.columnconfigure(i, weight=1, uniform='pair')
        if mode == '나란히':
            self.views['a'].canvas.grid(row=0, column=0, sticky='nsew', padx=(0, 2))
            self.views['b'].canvas.grid(row=0, column=1, sticky='nsew', padx=(2, 0))
        else:
            self.views['o'].canvas.grid(row=0, column=0, columnspan=2, sticky='nsew')
        label, default = SLIDER.get(mode, ('', None))
        self.slider_label.configure(text=label)
        if default is None:
            self.slider.state(['disabled'])
        else:
            self.slider.state(['!disabled'])
            self.level.set(default)
        self.pending = {'a': [], 'b': []}
        self.repaint()
        self.refresh()

    def slid(self):
        if self.mode.get() == '차이 강조':
            self.changed = None
            self.refresh()
        self.repaint()

    def active_views(self, group='stage'):
        if group == 'measure':
            return ('ma', 'mb')
        return ('a', 'b') if self.mode.get() == '나란히' else ('o',)

    @property
    def zoom(self):
        return self.tf['stage']['zoom']

    @property
    def origin(self):
        return self.tf['stage']['origin']

    def fit(self, group=None):
        for g in (group,) if group else GROUPS:
            self.tf[g]['fit'], self.tf[g]['moved'] = True, False
        self.repaint()

    def resized(self, group='stage'):
        if not self.tf[group]['moved']:
            self.tf[group]['fit'] = True  # keep the whole picture in view until the user zooms or moves
        self.repaint()

    def apply_fit(self, group='stage'):
        if not self.a:
            return
        w, h = self.views[self.active_views(group)[0]].size()
        zoom = min(w / self.a.image.width, h / self.a.image.height)
        self.tf[group].update(zoom=zoom, fit=False,
                              origin=((self.a.image.width - w / zoom) / 2, (self.a.image.height - h / zoom) / 2))

    def to_screen(self, p, group='stage'):
        t = self.tf[group]
        return (p[0] - t['origin'][0]) * t['zoom'], (p[1] - t['origin'][1]) * t['zoom']

    def to_a(self, x, y, group='stage'):
        t = self.tf[group]
        return t['origin'][0] + x / t['zoom'], t['origin'][1] + y / t['zoom']

    def b_to_a(self, p):
        return p[0] * self.ratio + self.offset[0], p[1] * self.ratio + self.offset[1]

    def a_to_b(self, p):
        return (p[0] - self.offset[0]) / self.ratio, (p[1] - self.offset[1]) / self.ratio

    def zoom_at(self, factor, x, y, group='stage'):
        if not self.a:
            return
        ax, ay = self.to_a(x, y, group)
        t = self.tf[group]
        t['moved'] = True
        t['zoom'] = min(40.0, max(0.02, t['zoom'] * factor))
        t['origin'] = (ax - x / t['zoom'], ay - y / t['zoom'])
        self.repaint()

    def pan_start(self, x, y, group='stage'):
        self.tf[group]['moved'] = True
        self.drag = (x, y, self.tf[group]['origin'])

    def pan_move(self, x, y, group='stage'):
        x0, y0, (ox, oy) = self.drag
        t = self.tf[group]
        t['origin'] = (ox - (x - x0) / t['zoom'], oy - (y - y0) / t['zoom'])
        self.repaint()

    def rendered(self, image, size, key, group='stage'):
        """`image` (A grid) as seen on a canvas of `size` with the group's zoom/position."""
        t = self.tf[group]
        zoom, origin = t['zoom'], t['origin']
        k = (key, size, round(zoom, 6), round(origin[0], 3), round(origin[1], 3))
        if k in self.cache:
            return self.cache[k]
        source, z = image, zoom
        factor = 1
        while z * factor < 0.5 and source.width // 2 > 32:  # sample a smaller copy when zoomed far out
            factor *= 2
            source = self.reduced(image, key, factor)
        f = factor
        data = (1 / (z * f), 0, origin[0] / f, 0, 1 / (z * f), origin[1] / f)
        out = source.transform(size, Image.Transform.AFFINE, data, Image.Resampling.BILINEAR, fillcolor=(28, 28, 20))
        if len(self.cache) > 40:
            self.cache.clear()
        self.cache[k] = out
        return out

    def reduced(self, image, key, factor):
        k = ('reduced', key, factor)
        if k not in self.cache:
            self.cache[k] = image.reduce(factor)
        return self.cache[k]

    def repaint(self):
        for g in GROUPS:
            if self.tf[g]['fit']:
                self.apply_fit(g)
        mode = self.mode.get()
        for name in self.active_views() + self.active_views('measure'):
            view = self.views[name]
            g = view.group
            size = view.size()
            if not self.a:
                view.canvas.delete('all')
                view.canvas.create_text(12, 12, anchor='nw', fill='#e8e4c8', width=max(size[0] - 20, 60),
                                        text='정상부 A와 불량부 B 이미지를 고르세요 (같은 위치를 찍은 사진).'
                                        if g == 'stage' else '이미지를 고르면 여기서 바로 잽니다.')
                continue
            a_img = self.rendered(self.a.image, size, 'a', g)
            if SIDE_OF.get(name) == 'a':
                picture = a_img
            elif SIDE_OF.get(name) == 'b':
                picture = self.rendered(self.aligned, size, 'b', g) if self.aligned is not None else Image.new('RGB', size, (28, 28, 20))
            elif self.aligned is None:
                picture = a_img
            else:
                b_img = self.rendered(self.aligned, size, 'b')
                m_img = self.rendered(self.mask.convert('RGB'), size, 'm').convert('L')
                level = self.level.get() / 100
                if mode == '겹쳐 보기':
                    picture = Image.composite(Image.blend(a_img, b_img, level), a_img, m_img)
                elif mode == '밀어 보기':
                    cut = int(size[0] * level)
                    picture = a_img.copy()
                    region = Image.composite(b_img, a_img, m_img).crop((cut, 0, size[0], size[1]))
                    picture.paste(region, (cut, 0))
                    ImageDraw.Draw(picture).line([(cut, 0), (cut, size[1])], fill='#ffe14d', width=2)
                else:
                    ga = np.asarray(a_img.convert('L'), dtype=np.int16)
                    gb = np.asarray(b_img.convert('L'), dtype=np.int16)
                    diff = (np.abs(ga - gb) > self.level.get() * 2.55) & (np.asarray(m_img) > 0)
                    base = np.asarray(a_img.convert('L').convert('RGB'), dtype=np.float32) * 0.75
                    base[diff] = base[diff] * 0.3 + np.array([230, 40, 40]) * 0.7
                    picture = Image.fromarray(base.astype(np.uint8))
            view.show(self.draw_region(picture, size, g))
            self.draw_lines(view, name)

    def draw_lines(self, view, name):
        c = view.canvas
        g = view.group
        to_screen = lambda p: self.to_screen(p, g)  # noqa: E731
        shown = SIDE_OF.get(name, 'o')
        selected = self.table.selection()
        for n, row in enumerate(self.rows, 1):
            for side in ('a', 'b'):
                if shown not in (side, 'o') or getattr(row, side) is None:
                    continue
                pts = getattr(row, side)
                if side == 'b':
                    pts = [self.b_to_a(p) for p in pts]
                (p, q), = segments(pc.DISTANCE, row.axis_a if side == 'a' else row.b_axis, pts)
                width = 4 if str(n) in selected else 2
                c.create_line(*to_screen(p), *to_screen(q), fill=COLOR[side], width=width)
                x, y = to_screen(q)
                c.create_text(x + 6, y + 6, anchor='nw', text=str(n), fill=COLOR[side],
                              font=(theme.font_family(c), 10, 'bold'))
        for side in ('a', 'b'):
            if shown == side and self.pending[side]:
                p = self.pending[side][0]
                p = self.b_to_a(p) if side == 'b' else p
                x, y = to_screen(p)
                c.create_oval(x - 5, y - 5, x + 5, y + 5, outline='#ffe14d', width=2)

    # ------------------------------------------------------------------ measuring
    def click(self, name, x, y):
        if name not in SIDE_OF or not (self.a and self.b):
            if name == 'o':
                self.status.set('측정은 오른쪽 ‘직접 측정’ 칸(또는 ‘나란히’ 보기)에서 A와 B에 각각 두 점씩 찍으세요.')
            return
        p = self.to_a(x, y, self.views[name].group)
        name = SIDE_OF[name]
        picture = self.a if name == 'a' else self.b
        point = p if name == 'a' else self.a_to_b(p)
        if not (0 <= point[0] < picture.image.width and 0 <= point[1] < picture.image.height):
            return
        self.pending[name].append(point)
        if len(self.pending[name]) == 2:
            pts, self.pending[name] = self.pending[name], []
            # Only the line just started on this screen gets its partner; imported lines are never filled up by order.
            row = next((r for r in self.rows if r.source == '이 화면' and r.match == 'user' and getattr(r, name) is None), None)
            if row is None:
                row = pc.PairRow(self.axis.get())
                self.rows.append(row)
            setattr(row, name, [list(pts[0]), list(pts[1])])
            # Each side keeps the direction chosen when it was measured.
            if name == 'a':
                row.axis = self.axis.get()
            else:
                row.axis_b = self.axis.get()
            other = 'B' if name == 'a' else 'A'
            self.keep_status = True
            self.status.set(f'#{self.rows.index(row) + 1} 측정 · ' +
                            (f'이제 {other}에서 같은 부분을 두 점으로 찍으세요.' if getattr(row, 'b' if name == 'a' else 'a') is None
                             else f"{self.model['a_label']}와 {self.model['b_label']} 값을 비교했습니다."))
        self.refresh()
        self.keep_status = False

    def after_fit(self):
        """After the window's new size is laid out."""
        self.measure_box.after_idle(self.fit_table_rows)

    def fit_table_rows(self):
        """A window smaller than the default (1366×768 laptop): the table gives up rows (down to 1) so the two
        pictures keep MEASURE_MIN px; it takes them back (up to TABLE_ROWS) when the window grows (피클 #157).
        Worked out from the box's height and what the other lines ask for — not from the pictures' height, which
        moves with the table and would make the two chase each other."""
        box, table = self.measure_box, self.table
        if not box.winfo_ismapped():
            return

        def pady(w):
            v = w.pack_info().get('pady', 0)
            v = [v] if isinstance(v, (int, str)) else list(v)
            return sum(int(x) for x in v) * (2 if len(v) == 1 else 1)
        try:
            step = int(ttk.Style(table).lookup('Treeview', 'rowheight') or 0) or 30
        except (tk.TclError, ValueError):
            step = 30
        rows = int(table.cget('height'))
        slaves = box.pack_slaves()
        asked = sum(w.winfo_reqheight() + pady(w) for w in slaves)
        frame = box.winfo_reqheight() - asked                  # the box's own title and padding
        header = table.winfo_reqheight() - rows * step
        pane = next((w for w in slaves if self.views['ma'].canvas in w.winfo_children()), None)
        others = sum(w.winfo_reqheight() + pady(w) for w in slaves if w is not table and w is not pane)
        room = box.winfo_height() - frame - others - pady(table) - header - MEASURE_MIN - (pady(pane) if pane else 0)
        want = max(1, min(TABLE_ROWS, room // step))
        if want != rows:
            table.configure(height=want)

    def step_text(self):
        """Where the user is in one measurement, said as the next thing to do (149-2: ‘how do I use this?’)."""
        if not (self.a and self.b):
            return '두 이미지를 고르면 여기서 A와 B를 함께 보며 같은 곳을 잽니다.'
        open_row = next((r for r in self.rows if r.source == '이 화면' and r.match == 'user'
                         and (r.a is None) != (r.b is None)), None)
        if open_row is not None:
            side = 'b' if open_row.b is None else 'a'
            where = '오른쪽' if side == 'b' else '왼쪽'
            n = len(self.pending[side])
            return (f"② {where} {self.model[side + '_label']}에서 같은 곳의 양 끝을 클릭하세요 ({n}/2) — "
                    f"#{self.rows.index(open_row) + 1}")
        started = next((s_ for s_ in ('a', 'b') if self.pending[s_]), None)
        if started:
            return (f"① {self.model[started + '_label']}에서 끝점 하나를 더 클릭하세요 (1/2)")
        done = sum(1 for r in self.rows if r.a is not None and r.b is not None)
        if done:        # one line at the default window (피클 #157): the pictures below need the height
            return f'① A·B 한쪽 양 끝 클릭 → ② 다른 쪽 같은 곳 · 비교 {done}개 완료'
        return '① A·B 중 한쪽에서 양 끝 클릭 → ② 다른 쪽 같은 곳 양 끝 클릭'

    def hover(self, name, x, y):
        pass

    def cancel_points(self):
        self.pending = {'a': [], 'b': []}
        self.steps.set(self.step_text())
        self.repaint()

    def remove(self):
        chosen = self.selected_rows()
        if chosen:
            self.rows = [r for n, r in enumerate(self.rows) if n not in chosen]
            self.table.selection_set(())
            self.refresh()

    def selected_rows(self):
        return sorted(int(k) - 1 for k in self.table.selection())

    def pair_rows(self):
        """Pair A of one selected row with B of another, or confirm the pair of one selected row."""
        chosen = self.selected_rows()
        if len(chosen) not in (1, 2):
            self.status.set('짝지을 행을 고르세요: A만 있는 행과 B만 있는 행 두 개(Ctrl+클릭), 또는 확인할 행 하나.')
            return
        try:
            self.rows = pc.join(self.rows, chosen[0], chosen[-1])
        except ValueError as exc:
            self.status.set(str(exc))
            return
        self.keep_status = True
        self.status.set('직접 짝을 지었습니다. 방향·단위가 같아야 차이를 계산합니다.')
        self.table.selection_set(())
        self.refresh()
        self.keep_status = False

    def unpair_rows(self):
        chosen = self.selected_rows()
        if len(chosen) != 1:
            self.status.set('짝을 풀 행을 하나 고르세요.')
            return
        self.rows = pc.split(self.rows, chosen[0])
        self.table.selection_set(())
        self.refresh()

    def import_records(self):
        if not (self.a and self.b):
            return
        self.records, _ = read_records(self.project)
        found = pc.rows_from_records(self.records, self.a, self.b, self.ratio, self.offset, pc.taken_lines(self.rows))
        if not found:
            if any(pc.taken_lines(self.rows)):
                self.rows = [r for r in self.rows if not r.auto]
                self.refresh()
                self.status.set('직접 측정 기록의 측정은 모두 이미 표에 있습니다 (직접 지정·짝 풀기한 측정은 다시 가져오지 않음).')
            else:
                self.status.set('이 두 이미지의 직접 측정 기록이 없습니다. 직접 측정에서 측정·저장하거나 여기서 바로 측정하세요.')
            return
        # Importing again replaces the earlier imported pairing (in its place); pairs the user made stay.
        kept, placed = [], False
        for r in self.rows:
            if not r.auto:
                kept.append(r)
            elif not placed:
                kept.extend(found)
                placed = True
        self.rows = kept if placed else kept + found
        for side in ('a', 'b'):
            picture = getattr(self, side)
            hit = self.records.get((picture.digest, 1, picture.image.size), [])
            if hit:
                picture.scale = hit[0].scale
                picture.scale_source = f'직접 측정 기록의 축척 ({hit[0].scale.x_nm:.4g} nm/px)'
        if self.a.scale and self.b.scale and abs(pc.ratio_of(self.a, self.b) - self.ratio) > 1e-6:
            self.auto_align()          # the scales change the size ratio: align again, pairs follow
            found = [r for r in self.rows if r.auto]
        alone = sum(1 for r in found if r.a is None or r.b is None)
        self.status.set(f'직접 측정 기록을 가져왔습니다: 겹친 위치가 같은 {len(found) - alone}쌍만 자동 비교.' +
                        (f' 짝이 없거나 애매한 측정 {alone}개는 비교하지 않았습니다: 같은 부분이면 두 행을 Ctrl+클릭으로 고르고 ‘두 행 짝짓기’를 누르세요.'
                         if alone else ''))
        self.keep_status = True
        self.refresh()
        self.keep_status = False

    # ------------------------------------------------------------------ table, result
    def difference_percent(self):
        if self.aligned is None:
            return None
        if self.changed is None:
            threshold = self.level.get() * 2.55 if self.mode.get() == '차이 강조' else 30 * 2.55
            self.changed = pc.difference(self.a.image, self.aligned, self.mask, threshold)[1]
        return self.changed

    def refresh(self):
        t = self.table
        keep = t.selection()
        t.delete(*t.get_children())
        biggest = None
        blocked = alone = 0
        for n, row in enumerate(self.rows, 1):
            r = pc.compare_row(row, self.a, self.b) if self.a and self.b else None
            va, vb, diff, pct = (r['a_value'], r['b_value'], r['difference'], r['percent']) if r else (None,) * 4
            big = pct is not None and abs(pct) >= 5
            t.insert('', 'end', iid=str(n), text=str(n),
                     values=(pc.axis_text(row.axis_a, row.b_axis),
                             pc.fmt(va, self.a.unit) if self.a else '-', pc.fmt(vb, self.b.unit) if self.b else '-',
                             '-' if diff is None else f'{diff:+.4g}', '-' if pct is None else f'{pct:+.1f}%',
                             (r['reason'] or pc.MATCH_LABEL.get(r['match'], '')) if r else ''),
                     tags=('big',) if big else ())
            if r and r['a_value'] is not None and r['b_value'] is not None and not r['comparable']:
                blocked += 1
            if r and (r['a_value'] is None) != (r['b_value'] is None):
                alone += 1
            if pct is not None and (biggest is None or abs(pct) > abs(biggest[1])):
                biggest = (n, pct)
        t.selection_set([k for k in keep if t.exists(k)])
        for side in ('a', 'b'):
            picture = getattr(self, side)
            name = self.model[side + '_label']
            self.info[side].set(f'{name}: {picture.path.name} · {picture.scale_source}' if picture else f'{name}: 선택 안 됨')
        if self.a and self.b:
            if self.a.unit != self.b.unit:
                self.info['b'].set(self.info['b'].get() + f' · A({self.a.unit})와 단위가 달라 차이를 계산하지 않습니다.')
            parts = []     # 149-2: no ‘밝기 차이가 큰 부분 %’ here — [다르게 보이는 영역 표시] is the one place for that
            if biggest:
                parts.append(f'가장 큰 측정 변화 #{biggest[0]} {biggest[1]:+.1f}%')
            if blocked:
                parts.append(f'비교 불가 {blocked}개 (사유는 표 참고)')
            if alone:
                parts.append(f'짝 없음 {alone}개')
            self.result.set(' · '.join(parts) if parts else '')
            moved = f'B를 x {self.offset[0]:+.1f}, y {self.offset[1]:+.1f} px 옮김' + (
                f' · 배율 {self.ratio:.3g}배' if abs(self.ratio - 1) > 1e-9 else '')
            score = '' if self.score is None else (' · 자동 맞춤 잘 맞음' if self.score > 0.2 else ' · 자동 맞춤이 약함: 화살표로 조정하세요')
            if not any(self.pending.values()) and not getattr(self, 'keep_status', False):
                self.status.set(f'{moved}{score}. 휠 확대 · 오른쪽 끌기 이동 · 오른쪽 ‘직접 측정’에서 A·B에 두 점씩 찍어 측정')
        else:
            self.result.set('')
            self.status.set('같은 위치를 찍은 정상부 A와 불량부 B 이미지를 고르세요. 겹쳐 보거나 같은 부분을 측정해 비교합니다.')
        self.steps.set(self.step_text())
        self.save_button.configure(state='normal' if self.a and self.b else 'disabled')
        r = self.region()
        self.region_text.set(pc.region_caption(r.percent, r.sensitivity) if r else '')
        self.capture_button.configure(state='normal' if r else 'disabled')
        self.repaint()

    def save(self):
        if not (self.a and self.b):
            return None
        threshold = self.level.get() * 2.55 if self.mode.get() == '차이 강조' else 30 * 2.55
        self.rows = pc.repair(self.rows, self.a, self.b, self.ratio, self.offset)
        self.refresh()
        try:
            self.show_roles(self.file_sides())
            folder, pct, table = pc.save_pair(self.project, self.a, self.b, self.ratio, self.offset, self.rows,
                                             threshold, self.note.get().strip(), roles=dict(self.roles))
        except (OSError, ValueError, OverflowError) as exc:
            self.status.set(f'비교 저장 실패 · {exc}')
            return None
        self.status.set(f'저장 완료 · {folder.name} (나란히·겹쳐보기·차이 강조 PNG, 측정값 CSV, 기록 JSON)'
                        + (f' · {self.note_roles}' if self.note_roles else ''))
        return folder

    def close(self):
        # a scale-bar reading still running (OCR in native code) is let finish: ending the program under it
        # aborts the process
        for worker in getattr(self, 'workers', []):
            worker.join(timeout=60)
        self.cache.clear()
