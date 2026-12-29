"""Screen: two images of the same place — line up, overlay, difference, measure the same features."""
from __future__ import annotations

import json
import math
import os
import threading
import tkinter as tk
from dataclasses import dataclass, field
from pathlib import Path
from tkinter import filedialog, font as tkfont, messagebox, ttk

import numpy as np
from PIL import Image, ImageDraw, ImageTk

import pair_compare as pc
from comparison_data import read_records
from measure_io import FORMATS
from measure_math import AXES, UNITS, segments
from suite import theme
from suite.core import still_there

MODES = ('나란히', '겹쳐 보기', '밀어 보기', '차이 강조')
COLOR = {'a': '#19b39a', 'b': '#ff8a3d'}
BAR_COLOR = '#ffc765'      # the scale bar the user clicked (same as 직접 측정)
SLIDER = {'겹쳐 보기': ('불량 B 비율', 50), '밀어 보기': ('경계 위치', 50), '차이 강조': ('차이 기준(밝기)', 30)}


# each has its own zoom/position: A and the overlaid views ('stage', A's pixels), B beside A ('b', B's own pixels —
# the whole picture, never cut by the alignment), and one picture alone while the user clicks the ends of its scale bar
GROUPS = ('stage', 'b', 'scale')
WHEEL = 1.1         # one notch of the wheel; scrolling all the way out always ends at the start view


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


TABLE_ROWS = 3      # the table asks for this many rows and grows with the window
READ_SCALE = '자동으로 읽음 (사진과 다르면 고치세요)'
NO_SCALE = '스케일바를 읽지 못해 값이 px입니다 — [양 끝 찍기] 후 바 길이를 넣으세요.'
NEED_TWO = '나란히'  # the view where A and B can be clicked apart


@dataclass
class Bar:
    """The scale bar of one image as it is being typed in: its two ends (image pixels), length and unit."""
    value: tk.StringVar
    unit: tk.StringVar
    points: list = field(default_factory=list)
    dirty: bool = False       # changed since the last [적용]
    error: str = ''


class View:
    """A canvas that draws a picture with the shared zoom/position."""

    def __init__(self, panel, parent, side):
        self.side = side
        self.canvas = tk.Canvas(parent, background=theme.INK, highlightthickness=0, cursor='crosshair',
                                width=280)     # asks for little: the results get the width their numbers need, the rest is the pictures'
        self.photo = None
        self.last_image = None
        self.title = ''
        c = self.canvas
        c.bind('<Configure>', lambda _e: panel.resized())
        c.bind('<MouseWheel>', lambda e: panel.zoom_at(WHEEL ** (e.delta / 120), e.x, e.y, side))
        c.bind('<Button-4>', lambda e: panel.zoom_at(WHEEL, e.x, e.y, side))
        c.bind('<Button-5>', lambda e: panel.zoom_at(1 / WHEEL, e.x, e.y, side))
        c.bind('<ButtonPress-3>', lambda e: panel.pan_start(e.x, e.y))
        c.bind('<B3-Motion>', lambda e: panel.pan_move(e.x, e.y))
        c.bind('<Button-1>', lambda e: panel.click(self.side, e.x, e.y))

    def size(self):
        return max(self.canvas.winfo_width(), 20), max(self.canvas.winfo_height(), 20)

    def show(self, image):
        self.canvas.delete('all')
        self.last_image = image
        self.photo = ImageTk.PhotoImage(image, master=self.canvas)
        self.canvas.create_image(0, 0, anchor='nw', image=self.photo)
        if self.title:          # the name sits on the picture: which of the two is A, which is B
            item = self.canvas.create_text(4, 2, anchor='nw', text=self.title, fill=COLOR.get(self.side, 'white'),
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
        self.warped = None              # (B on A's grid, where B covers A) once a view needs it — see aligned
        self.footers = {}               # {image digest: (footer, scale)} read on this screen: the OCR runs once per image
        self.rows: list[pc.PairRow] = []
        self.pending = {'a': [], 'b': []}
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
        self.reason = tk.StringVar(parent)
        self.bars = {s: Bar(tk.StringVar(parent), tk.StringVar(parent)) for s in ('a', 'b')}
        self.scale_side = None          # the image whose scale bar is being clicked (shown alone on the left)
        self.loading_bar = False
        self.typed = {}                 # {image digest: (scale, source)} typed on this screen: back when the image is

        style = ttk.Style(parent)          # lower buttons where the height is short
        style.configure('Small.TButton', padding=(8, 3))
        style.configure('Small.Primary.TButton', padding=(10, 3))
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
        self.slider = ttk.Scale(tools, from_=0, to=100, variable=self.level, command=lambda _v: self.slid(), length=140)
        self.slider.pack(side='left')
        ttk.Separator(tools, orient='vertical').pack(side='left', fill='y', padx=10)
        ttk.Button(tools, text='위치 자동 맞춤', command=self.auto_align).pack(side='left')
        self.arrows = [ttk.Button(tools, text=text, width=3, command=lambda d=d: self.nudge(*d)) for text, d in
                       (('←', (-1, 0)), ('→', (1, 0)), ('↑', (0, -1)), ('↓', (0, 1)))]
        for arrow in self.arrows:
            arrow.pack(side='left', padx=1)
        ttk.Button(tools, text='맞춤 보기', command=lambda: self.fit()).pack(side='right')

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
        # in the free part of this row: the right side is left to the results
        ttk.Label(region_row, text='관찰 내용').pack(side='left', padx=(14, 4))
        ttk.Entry(region_row, textvariable=self.note, width=12).pack(side='left', fill='x', expand=True, padx=(0, 10))
        self.region_caution = ttk.Label(page, text=f'{pc.REGION_NOTE} · {pc.ALIGN_CAUTION}', foreground=theme.MUTED)

        ttk.Label(page, textvariable=self.status, wraplength=1000, foreground=theme.MUTED).pack(side='bottom', anchor='w', pady=(4, 0))
        body = ttk.PanedWindow(page, orient='horizontal')
        body.pack(fill='both', expand=True)
        self.body = body
        self.side_share = None          # how the user had the pictures and the results divided, while overlaid
        body.bind('<Configure>', lambda _e: self.fit_stage())
        self.stage = ttk.Frame(body)
        self.results = side = ttk.Frame(body)
        body.add(self.stage, weight=3)
        body.add(side, weight=1)
        self.stage.rowconfigure(1, weight=1)
        self.build_scale_line(self.stage)
        self.views = {'a': View(self, self.stage, 'a'), 'b': View(self, self.stage, 'b'), 'o': View(self, self.stage, 'o')}

        ttk.Label(side, textvariable=self.result, wraplength=330, foreground=theme.INK,
                  font=(theme.font_family(parent), 10, 'bold')).pack(anchor='w', pady=(0, 4))
        # 쥬드님 #236: no pictures here — the left ones are measured, this side holds only the results
        box = ttk.LabelFrame(side, text='직접 측정 결과', padding=6)
        self.measure_box = box
        box.pack(fill='both', expand=True)
        self.steps = tk.StringVar(parent)
        self.steps_line = ttk.Frame(box)
        self.steps_line.pack(side='top', fill='x')
        self.side_by_side_button = ttk.Button(self.steps_line, text='‘나란히’로 바꾸기', style='Small.Primary.TButton',
                                              command=self.to_side_by_side)
        self.steps_label = self.wrapped(ttk.Label(self.steps_line, textvariable=self.steps, foreground=theme.INK))
        self.steps_label.pack(side='left', fill='x', expand=True)
        # pack takes space back from the last packed first, so this order is the priority: buttons → 방향 line →
        # the table → the reason line (in a small window it goes first; picking a row shows it at the bottom too)
        line = ttk.Frame(box)
        line.pack(side='bottom', fill='x', pady=(4, 0))
        ttk.Button(line, text='선택 삭제', style='Small.TButton', command=self.remove).pack(side='left')
        ttk.Button(line, text='찍던 점 취소', style='Small.TButton', command=self.cancel_points).pack(side='left', padx=4)
        ttk.Button(line, text='두 행 짝짓기', style='Small.TButton', command=self.pair_rows).pack(side='left')
        ttk.Button(line, text='짝 풀기', style='Small.TButton', command=self.unpair_rows).pack(side='left', padx=(4, 0))
        line = ttk.Frame(box)
        line.pack(side='top', fill='x', pady=(4, 0))
        ttk.Label(line, text='방향').pack(side='left')
        ttk.Combobox(line, textvariable=self.axis, values=AXES, state='readonly', width=6).pack(side='left', padx=4)
        ttk.Button(line, text='직접 측정 기록 가져오기', style='Small.TButton', command=self.import_records).pack(side='right')
        self.table = ttk.Treeview(box, columns=('axis', 'a', 'b', 'diff', 'pct', 'why'), height=TABLE_ROWS,
                                  selectmode='extended')
        small = tkfont.Font(root=parent, family=theme.font_family(parent), size=10)
        head = tkfont.Font(root=parent, family=theme.font_family(parent), size=9, weight='bold')
        # as wide as the longest value (whatever the PC's font and display scale); the last column is shown only where
        # there is room left for it — its full text is on the line below the table
        self.column_width = {}
        for c, t, sample in (('#0', '#', '00'), ('axis', '방향', '가로'), ('a', '정상 A', '188.8 µm'), ('b', '불량 B', '188.8 µm'),
                             ('diff', '차이 불량B−정상A', '+188.8 µm'), ('pct', '변화율', '+100.0%'), ('why', '짝·사유', '같은 위치(자동)')):
            self.table.heading(c, text=t)
            wide = max(small.measure(sample) + 14, head.measure(t) + 18)
            self.column_width[c] = wide
            self.table.column(c, width=wide, minwidth=wide, anchor='center', stretch=c == 'why')
        self.table.configure(displaycolumns=self.table['columns'][:-1])
        self.table.pack(side='top', fill='both', expand=True, pady=(4, 0))
        self.table.bind('<Configure>', lambda e: self.fit_columns(e.width))
        self.wrapped(ttk.Label(box, textvariable=self.reason, foreground=theme.MUTED,
                               font=(theme.font_family(parent), 9))).pack(side='bottom', anchor='w', fill='x', pady=(3, 0))
        self.table.tag_configure('big', foreground=theme.RED, background=theme.RED_SOFT)
        self.table.bind('<<TreeviewSelect>>', lambda _e: self.row_picked())
        self.mode_changed()
        self.panel_shown()

    def warp(self):
        """B drawn on A's pixels.  Worked out when a view first needs it (이슈 #62): ‘나란히’ shows both pictures as they
        are, and this was half the wait of every image change there."""
        if not (self.a and self.b):
            return None, None
        if self.warped is None:
            self.warped = pc.warp_b(self.a, self.b, self.ratio, self.offset)
        return self.warped

    @property
    def aligned(self):
        return self.warp()[0]

    @property
    def mask(self):
        return self.warp()[1]

    @staticmethod
    def wrapped(label):
        """A label that wraps at its own width."""
        label.bind('<Configure>', lambda e: label.configure(wraplength=max(e.width - 4, 160)))
        return label

    # ------------------------------------------------------------------ scale bar (쥬드님 #236)
    def build_scale_line(self, page):
        """Above each picture, from its left edge, A and B alike (작업방 #312): click the two ends of the bar on the
        picture → type its length → [적용].  The same steps and the same calculation (measure_math.Scale) as 직접 측정."""
        # in the picture area itself, divided as the pictures are: B's boxes stay over B however the window is divided.
        # It asks for no width of its own (the results keep theirs); its height follows what is in it.
        box = ttk.Frame(page, width=1, height=1)
        self.scale_box = box
        box.bind('<Configure>', lambda _e: self.place_bars())
        self.bar_halves, self.bar_rows, self.bar_pieces, self.bar_breaks = {}, {}, {}, None
        self.bar_names, self.bar_buttons, self.bar_entries, self.bar_states = {}, {}, {}, {}
        for s in ('a', 'b'):
            half = ttk.Frame(box)
            half.bind('<Configure>', lambda _e: self.flow_bars())
            self.bar_halves[s] = half
            line = ttk.Frame(half)
            line.pack(fill='x')
            self.bar_rows[s] = [ttk.Frame(line) for _ in range(4)]
            self.bar_pieces[s] = name, ends, length, use = [ttk.Frame(line) for _ in range(4)]
            for piece in self.bar_pieces[s]:        # its words changed: it may no longer fit in its row
                piece.bind('<Configure>', lambda _e: self.flow_bars())
            bar = self.bars[s]
            self.bar_names[s] = ttk.Label(name, foreground=COLOR[s], font=(theme.font_family(page), 10, 'bold'))
            self.bar_names[s].pack(side='left')
            self.bar_buttons[s] = ttk.Button(ends, style='Small.TButton', command=lambda s=s: self.pick_bar(s))
            self.bar_buttons[s].pack(side='left')
            ttk.Label(length, text='바 길이').pack(side='left')
            entry = ttk.Entry(length, textvariable=bar.value, width=7, justify='right')
            entry.pack(side='left', padx=(4, 0))
            entry.bind('<Return>', lambda _e, s=s: self.apply_bar(s))
            self.bar_entries[s] = entry
            ttk.Combobox(use, textvariable=bar.unit, values=list(UNITS), state='readonly', width=4).pack(side='left')
            ttk.Button(use, text='적용', style='Small.Primary.TButton',
                       command=lambda s=s: self.apply_bar(s)).pack(side='left', padx=(6, 0))
            for var in (bar.value, bar.unit):
                var.trace_add('write', lambda *_a, s=s: self.bar_edited(s))
            self.bar_states[s] = ttk.Label(half, textvariable=self.info[s], foreground=theme.MUTED,
                                           font=(theme.font_family(page), 9))
            self.bar_states[s].pack(anchor='w', fill='x')

    def place_bars(self):
        """Each half as wide as its picture.  The widths come from the picture area alone, never from the words in it:
        when the words had a say, wrapping changed the width and the width the wrapping, without end (멈춤, Windows CI)."""
        whole = self.scale_box.winfo_width()
        if whole < 10:
            return
        half = whole // 2
        for side, x, width in (('a', 0, half - 2), ('b', half + 2, whole - half - 2)):
            self.bar_halves[side].place(x=x, y=0, width=width)
            if str(self.bar_states[side].cget('wraplength')) != str(width - 4):
                self.bar_states[side].configure(wraplength=width - 4)
        self.flow_bars()

    def flow_bars(self):
        """The boxes of one picture go on to the next row where the picture is narrow; A and B always break alike."""
        width = min(h.winfo_width() for h in self.bar_halves.values())
        if width > 1:
            gap, rows, used = 6, [[]], 0
            for k in range(4):
                need = max(p[k].winfo_reqwidth() for p in self.bar_pieces.values())
                if rows[-1] and used + gap + need > width:
                    rows.append([])
                    used = 0
                used += need + (gap if rows[-1] else 0)
                rows[-1].append(k)
            if rows != self.bar_breaks:
                self.bar_breaks = rows
                for side, frames in self.bar_rows.items():
                    for frame in frames:
                        frame.pack_forget()
                    for frame, row in zip(frames, rows):
                        frame.pack(anchor='w', pady=(0, 2))
                        for k in row:
                            self.bar_pieces[side][k].pack(in_=frame, side='left', padx=(gap if k != row[0] else 0, 0))
        height = max(h.winfo_reqheight() for h in self.bar_halves.values())
        if height != int(str(self.scale_box.cget('height'))):
            self.scale_box.configure(height=height)

    def fill_bar(self, side):
        """The boxes show the scale in use (the bar the program read, or the one typed before)."""
        scale = getattr(self, side).scale
        bar = self.bars[side]
        known = scale is not None and scale.method != 'HFW'       # an HFW scale has no bar to show
        bar.points = [tuple(p) for p in scale.points] if known else []
        bar.dirty, bar.error = False, ''
        self.loading_bar = True
        try:
            bar.value.set(repr(float(scale.label_value)).removesuffix('.0') if known else '')
            bar.unit.set(scale.label_unit if known else '')
        finally:
            self.loading_bar = False

    def bar_edited(self, side):
        if self.loading_bar:
            return
        self.bars[side].dirty, self.bars[side].error = True, ''
        self.show_bars()

    def pick_bar(self, side):
        """[양 끝 찍기]: the picture alone on the left, in its own pixels (B is otherwise drawn moved onto A, and its
        footer can be outside), until the length is applied.  Pressed again: cancelled."""
        if self.scale_side == side:
            self.end_pick()
            self.refresh()
            return
        if getattr(self, side) is None:
            self.status.set('먼저 이미지를 고르세요.')
            return
        if self.scale_side:
            self.end_pick()
        bar = self.bars[side]
        self.before_pick = (bar.points, bar.dirty)
        bar.points, bar.dirty, bar.error = [], True, ''
        self.scale_side = side
        self.pending = {'a': [], 'b': []}
        self.fit_later('scale')
        self.layout_stage()
        self.refresh()

    def end_pick(self):
        """Back to the view chosen above; ends clicked only halfway are dropped and the earlier ones stay."""
        bar = self.bars[self.scale_side]
        if len(bar.points) < 2:
            bar.points = self.before_pick[0]
            bar.dirty = self.before_pick[1]
        bar.error = ''
        self.scale_side = None
        self.layout_stage()

    def bar_click(self, x, y):
        side = self.scale_side
        picture, bar = getattr(self, side), self.bars[side]
        point = self.to_image(x, y)
        if not (0 <= point[0] < picture.image.width and 0 <= point[1] < picture.image.height):
            return
        if len(bar.points) == 2:          # a third click starts over
            bar.points = []
        if bar.points and max(abs(bar.points[0][k] - point[k]) for k in (0, 1)) < 2:
            bar.error = '두 끝이 너무 가깝습니다. 바의 반대쪽 끝을 클릭하세요.'
        else:
            bar.points = [*bar.points, point]
            bar.error = ''
            bar.dirty = True
            if len(bar.points) == 2:
                self.bar_entries[side].focus_set()
                self.bar_entries[side].selection_range(0, 'end')
        self.refresh()

    def apply_bar(self, side):
        picture, bar = getattr(self, side), self.bars[side]
        if picture is None:
            self.status.set('먼저 이미지를 고르세요.')
            return
        if len(bar.points) != 2:
            bar.error = '먼저 [양 끝 찍기]를 누르고 왼쪽 사진에서 스케일바의 양 끝을 클릭하세요.'
            self.show_bars()
            return
        if picture.scale and not bar.dirty:
            if self.scale_side == side:
                self.end_pick()
            self.refresh()
            return
        try:
            scale = pc.typed_scale(picture, bar.points, bar.value.get().strip(), bar.unit.get())
        except (ValueError, OverflowError) as exc:
            bar.error = str(exc)
            self.show_bars()
            return
        doubts = pc.scale_doubts(picture, scale, self.b if side == 'a' else self.a)
        measured = sum(1 for r in self.rows if getattr(r, side))
        if picture.scale and measured and abs(scale.x_nm / picture.scale.x_nm - 1) > 1e-9:
            doubts.append(f'이미 잰 {self.model[side + "_label"]} 측정 {measured}개를 새 축척으로 다시 계산합니다.')
        if doubts and not messagebox.askyesno('축척 확인', '\n\n'.join(doubts) + '\n\n이대로 적용할까요?',
                                              parent=self.frame, default='no'):
            return
        picture.scale, picture.manual = scale, True
        picture.scale_source = '직접 입력한 스케일바'
        self.typed[picture.digest] = scale, picture.scale_source
        bar.dirty, bar.error = False, ''
        if self.scale_side:
            self.end_pick()
        other = 'b' if side == 'a' else 'a'
        self.scale_changed()
        self.keep_status = True
        self.status.set(f"{self.model[side + '_label']} 축척을 적용했습니다: 1 px = {pc.fmt(scale.x_nm, 'nm')}." +
                        ('' if getattr(self, other) is None or getattr(self, other).scale else
                         f" {self.model[other + '_label']}도 스케일바 길이를 넣어야 두 값의 차이가 나옵니다."))
        self.refresh()
        self.keep_status = False

    def scale_changed(self):
        """A new scale can change the size ratio of the two pictures: line them up again only then."""
        if self.a and self.b and abs(pc.ratio_of(self.a, self.b) - self.ratio) > 1e-6:
            self.auto_align()
        else:
            self.refresh()

    def bar_text(self, side):
        """(what to do next or what is in use, colour) for one image's scale."""
        picture, bar = getattr(self, side), self.bars[side]
        if picture is None:
            return '이미지를 고르지 않았습니다.', theme.MUTED
        if bar.error:
            return bar.error, theme.RED
        span = math.dist(*bar.points) if len(bar.points) == 2 else None
        if self.scale_side == side:
            if span is None:
                which = '한쪽' if not bar.points else '반대쪽'
                return (f'왼쪽 사진에서 스케일바의 {which} 끝을 클릭하세요 ({len(bar.points)}/2) · 휠로 확대',
                        theme.BLUE)
            rough = f' · 바가 짧아 1 px 차이에 {100 / span:.1f}% 달라집니다 (확대해 찍기)' if span < 100 else ''
            return f'바 = {span:.1f} px. 사진에 적힌 바 길이·단위를 넣고 [적용]을 누르세요{rough}', theme.BLUE
        if bar.dirty:
            if span is None:
                return '[양 끝 찍기]로 스케일바의 양 끝도 찍어야 적용됩니다.', theme.RED
            return ('아직 적용 전입니다 — 바 길이·단위를 확인하고 [적용]을 누르세요.' +
                    (f' (지금 값은 1 px = {pc.fmt(picture.scale.x_nm, "nm")} 기준)' if picture.scale else ''), theme.RED)
        if picture.scale:
            s = picture.scale
            what = '전체 폭(HFW)' if s.method == 'HFW' else '바'
            return (f'✓ {what} {s.label_value:g} {s.label_unit} = {s.reference_px:.4g} px → 1 px = {pc.fmt(s.x_nm, "nm")} · '
                    f'{picture.scale_source}', theme.GREEN)
        if span is not None:
            return f'녹색 바 양 끝을 찾았습니다({span:.0f} px). 사진에 적힌 바 길이와 단위만 넣고 [적용]을 누르세요.', theme.RED
        return picture.scale_source, theme.MUTED if picture.scale_source.startswith('스케일바 읽는 중') else theme.RED

    def short(self, side):
        return self.model[side + '_label'].replace(' (역할 미확인)', '')

    def show_bars(self):
        for side in ('a', 'b'):
            text, colour = self.bar_text(side)
            self.info[side].set(text)
            self.bar_states[side].configure(foreground=colour)
            self.bar_names[side].configure(text=self.short(side) + ' 스케일바')
            self.bar_buttons[side].configure(text='찍기 그만' if self.scale_side == side else '양 끝 찍기')

    def to_side_by_side(self):
        self.mode.set(NEED_TWO)
        self.mode_changed()

    def fit_columns(self, width):
        """The numbers are never cut: the last column (pair · reason) gives way first."""
        every = self.table['columns']
        shown = every if width >= sum(self.column_width.values()) else every[:-1]
        if tuple(self.table['displaycolumns']) != tuple(shown):
            self.table.configure(displaycolumns=shown)

    def row_picked(self):
        self.show_reason()
        if self.table.selection() and self.reason.get():
            self.status.set(self.reason.get())
        self.repaint()

    def show_reason(self):
        """The full text of the last column: of the row picked, else of the first row that could not be compared."""
        t = self.table
        chosen = t.selection()
        rows = [(k, t.item(k, 'values')) for k in (chosen[:1] or t.get_children())]
        hit = next(((k, v[-1]) for k, v in rows if v[-1] and (chosen or v[-1] not in pc.MATCH_LABEL.values())), None)
        self.reason.set(f'#{hit[0]} {hit[1]}' if hit else '')

    # ------------------------------------------------------------------ images
    def panel_shown(self):
        self.records, _ = read_records(self.project)
        self.files = [p for p in self.project.inputs() if p.suffix.lower() in FORMATS and still_there(p)]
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
        for side in ('a', 'b'):      # short here: the full name is above and on the picture
            self.table.heading(side, text=self.short(side))
            self.views[side].title = m[side + '_label']
        self.table.heading('diff', text=f"차이 {m['difference'].replace(' ', '')}")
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
        key = self.key(picture.path)
        roles = self.user_roles()
        roles[key] = '' if self.roles[side] == role else role
        path = self.project.output_dir('comparison') / self.ROLE_FILE
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_name(path.name + '.tmp')
        temp.write_text(json.dumps({'schema': 1, 'roles': roles}, ensure_ascii=False), 'utf-8')
        os.replace(temp, path)
        self.owner[side] = 'user'                     # what the user marked stays where it is
        self.panel_shown()

    @staticmethod
    def key(path):
        """An image of the case as its role is kept.  The case stores the paths already resolved (Project.add_inputs):
        resolving all of them again at every image change took seconds in a slow folder (작업방 #315)."""
        return os.path.normcase(str(path))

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
            key = self.key(p)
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
        if self.scale_side:
            self.end_pick()
        if picture.digest in self.typed:        # the length typed for this image earlier on this screen
            picture.scale, picture.scale_source = self.typed[picture.digest]
            picture.manual = True
        known = self.footers.get(picture.digest)
        if known and not picture.scale:         # read earlier on this screen: the same answer without the OCR
            picture.footer, picture.read_scale = dict(known[0]), known[1]
            picture.scale = known[1]
            picture.scale_source = READ_SCALE if known[1] else NO_SCALE
        setattr(self, side, picture)
        self.warped = None
        self.fill_bar(side)
        if known and not picture.scale and picture.footer.get('green_points'):
            self.bars[side].points = [tuple(map(float, p)) for p in picture.footer['green_points']]
        for r in self.rows:  # lines on the replaced image no longer apply
            setattr(r, side, None)
        self.rows = [r for r in self.rows if r.a or r.b]
        self.pending = {'a': [], 'b': []}
        self.cache.clear()
        if not picture.scale and not known:
            self.read_footer(side, picture)
        self.fit_later(*GROUPS)         # a new picture starts whole and in the middle, A and B alike
        if align and self.a and self.b:
            self.auto_align()
        else:
            self.update_alignment()

    def read_footer(self, side, picture):
        """Read the scale bar in the background; the values switch to nm when found."""
        picture.scale_source = '스케일바 읽는 중… (값은 우선 px)'
        box, failed = [], []

        def work():
            try:
                box.append(pc.footer_scale(picture.image, picture.footer))
            except Exception:
                box.append(None)
                failed.append(True)
        worker = threading.Thread(target=work, daemon=True)
        worker.start()
        self.workers = [w for w in getattr(self, 'workers', []) if w.is_alive()] + [worker]

        def wait():  # Tk only on its own thread: look for the answer from here
            if worker.is_alive():
                self.frame.after(150, wait)
            elif self.frame.winfo_exists():
                if not failed:          # an error is not an answer: tried again next time
                    self.footers[picture.digest] = dict(picture.footer), box[0]
                self.footer_done(side, picture, box[0] if box else None)
        self.frame.after(150, wait)

    def footer_done(self, side, picture, scale):
        picture.read_scale = scale
        if getattr(self, side) is not picture:
            return
        if picture.manual:          # typed before the reading was done: the user's stays, a disagreement is said
            if pc.scale_doubts(picture, picture.scale):
                picture.scale_source = '직접 입력한 스케일바 — 사진에서 읽은 값과 3% 넘게 다릅니다. 길이·단위를 확인하세요.'
                self.refresh()
            return
        bar = self.bars[side]
        if not scale:
            picture.scale_source = NO_SCALE
            if picture.footer.get('green_points') and not bar.dirty:
                bar.points = [tuple(map(float, p)) for p in picture.footer['green_points']]
            self.refresh()
            return
        if bar.dirty:          # the user is already typing it in: theirs is not replaced under their hands
            picture.scale_source = '값이 px입니다.'
            self.refresh()
            return
        picture.scale = scale
        picture.scale_source = READ_SCALE
        self.fill_bar(side)
        self.scale_changed()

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
        self.warped = None
        if self.a and self.b:
            # Lines paired by place are paired again for the new position (pairs made by the user stay).
            self.rows = pc.repair(self.rows, self.a, self.b, self.ratio, self.offset)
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

    def draw_region(self, picture, size, name):
        r = self.region()
        if r is None:
            return picture
        key = ('region', round(r.sensitivity, 3), self.offset, self.ratio)
        t = self.view_of(name)
        if name == 'b':         # the outline is on A's grid; B stands in its own pixels
            t = dict(zoom=t['zoom'] / self.ratio, origin=self.b_to_a(t['origin']))
        line = self.rendered(r.outline.convert('RGB'), size, key, t).convert('L').point(lambda v: 255 if v > 40 else 0)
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
    def layout_stage(self):
        """Which pictures are on the left: the chosen view, or one picture alone while its scale bar is clicked."""
        for v in self.views.values():
            v.canvas.grid_forget()
        for i in (0, 1):
            self.stage.columnconfigure(i, weight=1, uniform='pair')
        if self.scale_side:
            self.views[self.scale_side].canvas.grid(row=1, column=0, columnspan=2, sticky='nsew')
        elif self.mode.get() == NEED_TWO:
            self.views['a'].canvas.grid(row=1, column=0, sticky='nsew', padx=(0, 2))
            self.views['b'].canvas.grid(row=1, column=1, sticky='nsew', padx=(2, 0))
        else:
            self.views['o'].canvas.grid(row=1, column=0, columnspan=2, sticky='nsew')
        # overlaid: the scale-bar line is not used there, its height goes to the picture
        if self.overlaid():
            self.scale_box.grid_forget()
        elif not self.scale_box.winfo_manager():
            self.scale_box.grid(row=0, column=0, columnspan=2, sticky='ew', pady=(0, 4))
        self.fit_stage()

    def overlaid(self):
        return not self.scale_side and self.mode.get() != NEED_TWO

    def fit_stage(self):
        """Overlaid views: the picture area takes the picture's own shape, so nothing is left empty beside it (쥬드님
        #277) — as far as the results keep the width they need.  Side by side: divided as the user had it."""
        body = self.body
        width, height = body.winfo_width(), body.winfo_height()
        if width < 50 or height < 50:
            return
        if self.overlaid() and self.a:
            if self.side_share is None:
                self.side_share = body.sashpos(0) / width
            results = max(self.results.winfo_reqwidth(), sum(list(self.column_width.values())[:-1]) + 20)
            want = min(round(height * self.a.image.width / self.a.image.height), width - results)
            body.sashpos(0, max(want, width // 3))
        elif not self.overlaid() and self.side_share is not None:
            body.sashpos(0, round(self.side_share * width))
            self.side_share = None

    def mode_changed(self):
        mode = self.mode.get()
        if self.scale_side:
            self.end_pick()
        self.fit_later('stage', 'b')    # every view opens whole and in the middle, whatever was zoomed before
        self.layout_stage()
        if mode == NEED_TWO:
            self.side_by_side_button.pack_forget()
        else:
            self.side_by_side_button.pack(side='right', padx=(6, 0), before=self.steps_label)
        for arrow in self.arrows:       # they move B over A: nothing to see while the two stand apart
            arrow.state(['disabled' if mode == NEED_TWO else '!disabled'])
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

    def active_views(self):
        if self.scale_side:
            return (self.scale_side,)
        return ('a', 'b') if self.mode.get() == NEED_TWO else ('o',)

    def fit_later(self, *groups):
        for g in groups:
            self.tf[g].update(fit=True, moved=False)

    def fit(self):
        self.fit_later(*(('scale',) if self.scale_side else ('stage', 'b')))
        self.fit_stage()
        self.repaint()

    def resized(self):
        for g in GROUPS:
            if not self.tf[g]['moved']:
                self.tf[g]['fit'] = True  # keep the whole picture in view until the user zooms or moves
        self.repaint()

    def shown_picture(self, name):
        """The picture whose own pixels the canvas `name` shows."""
        return getattr(self, self.scale_side) if self.scale_side else self.b if name == 'b' else self.a

    def view_of(self, name='a'):
        """Zoom and position in use on the canvas `name`."""
        return self.tf['scale' if self.scale_side else 'b' if name == 'b' else 'stage']

    def whole(self, name):
        """(zoom, origin) that show the whole picture in the middle of its canvas."""
        image = self.shown_picture(name).image
        w, h = self.views[name].size()
        zoom = min(w / image.width, h / image.height)
        return zoom, ((image.width - w / zoom) / 2, (image.height - h / zoom) / 2)

    def apply_fit(self):
        for name in self.active_views():
            if self.shown_picture(name) and self.view_of(name)['fit']:
                zoom, origin = self.whole(name)
                self.view_of(name).update(zoom=zoom, origin=origin, fit=False)

    def to_screen(self, p, name='a'):
        """A point of the picture on the canvas `name`, in that picture's own pixels, on the screen."""
        t = self.view_of(name)
        return (p[0] - t['origin'][0]) * t['zoom'], (p[1] - t['origin'][1]) * t['zoom']

    def to_image(self, x, y, name='a'):
        """A screen point in the own pixels of the picture on the canvas `name`."""
        t = self.view_of(name)
        return t['origin'][0] + x / t['zoom'], t['origin'][1] + y / t['zoom']

    def b_to_a(self, p):
        return p[0] * self.ratio + self.offset[0], p[1] * self.ratio + self.offset[1]

    def a_to_b(self, p):
        return (p[0] - self.offset[0]) / self.ratio, (p[1] - self.offset[1]) / self.ratio

    def zoom_at(self, factor, x, y, name='a'):
        """Zoom around the pointer.  Side by side the other picture follows around the same place (by the alignment).
        Never smaller than the whole picture: scrolling out ends exactly at the start view."""
        if not self.shown_picture(name):
            return
        self.apply_fit()
        least = self.whole(name)[0]
        times = min(max(40.0, least), self.view_of(name)['zoom'] * factor) / least
        if times <= 1 + 1e-6:
            self.fit_later(*(('scale',) if self.scale_side else ('stage', 'b')))
            self.repaint()
            return
        point = self.to_image(x, y, name)
        for other in self.active_views():
            picture = self.shown_picture(other)
            if not picture:
                continue
            p, at = point, (x, y)
            if other != name:
                p = self.a_to_b(point) if other == 'b' else self.b_to_a(point)
                p = tuple(min(max(v, 0), size) for v, size in zip(p, picture.image.size))
                size = self.views[other].size()
                there = self.to_screen(p, other)
                if all(0 <= v <= limit for v, limit in zip(there, size)):
                    at = there          # else that place is out of sight: brought under the pointer's position
            t = self.view_of(other)
            zoom = self.whole(other)[0] * times
            origin = [p[k] - at[k] / zoom for k in (0, 1)]
            if factor < 1:              # on the way back the picture closes in on the middle, no jump at the end
                for k, (length, seen) in enumerate(zip(picture.image.size, self.views[other].size())):
                    room = length - seen / zoom
                    origin[k] = room / 2 if room <= 0 else min(max(origin[k], 0), room)
            t.update(zoom=zoom, origin=tuple(origin), moved=True, fit=False)
        self.repaint()

    def moving(self):
        return [self.view_of(name) for name in self.active_views()]

    def pan_start(self, x, y):
        self.drag = (x, y, [t['origin'] for t in self.moving()])

    def pan_move(self, x, y):
        x0, y0, origins = self.drag
        for t, (ox, oy) in zip(self.moving(), origins):
            t.update(moved=True, origin=(ox - (x - x0) / t['zoom'], oy - (y - y0) / t['zoom']))
        self.repaint()

    def rendered(self, image, size, key, t=None):
        """`image` as seen on a canvas of `size` with the zoom/position `t` (else A's, or the one in use)."""
        t = t or self.view_of()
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
        self.apply_fit()
        if self.scale_side:
            view = self.views[self.scale_side]
            view.show(self.rendered(getattr(self, self.scale_side).image, view.size(), 'bar ' + self.scale_side))
            self.draw_bar(view, self.scale_side, self.to_screen)
            return
        mode = self.mode.get()
        for name in self.active_views():
            view = self.views[name]
            size = view.size()
            if not self.a:
                view.canvas.delete('all')
                view.canvas.create_text(12, 12, anchor='nw', fill='#e8e4c8', width=max(size[0] - 20, 60),
                                        text='정상부 A와 불량부 B 이미지를 고르세요 (같은 위치를 찍은 사진).')
                continue
            a_img = self.rendered(self.a.image, size, 'a')
            if name == 'a':
                picture = a_img
            elif name == 'b':
                picture = (self.rendered(self.b.image, size, 'own b', self.view_of('b')) if self.b
                           else Image.new('RGB', size, (28, 28, 20)))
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
            view.show(self.draw_region(picture, size, name))
            self.draw_lines(view, name)

    def draw_lines(self, view, name):
        c = view.canvas
        shown = name

        def to_screen(p):
            return self.to_screen(p, name)
        if name in ('a', 'b') and getattr(self, name):
            self.draw_bar(view, name, to_screen)
        selected = self.table.selection()
        for n, row in enumerate(self.rows, 1):
            for side in ('a', 'b'):
                if shown not in (side, 'o') or getattr(row, side) is None:
                    continue
                pts = getattr(row, side)
                if side == 'b' and shown == 'o':
                    pts = [self.b_to_a(p) for p in pts]
                (p, q), = segments(pc.DISTANCE, row.axis_a if side == 'a' else row.b_axis, pts)
                width = 4 if str(n) in selected else 2
                c.create_line(*to_screen(p), *to_screen(q), fill=COLOR[side], width=width)
                x, y = to_screen(q)
                label = str(n)
                if shown == side:       # the value beside its line (one picture per canvas: room for it)
                    picture = getattr(self, side)
                    label += '  ' + pc.fmt(pc.line_value(getattr(row, side), row.axis_a if side == 'a' else row.b_axis,
                                                         picture.scale), picture.unit)
                c.create_text(x + 6, y + 6, anchor='nw', text=label, fill=COLOR[side],
                              font=(theme.font_family(c), 10, 'bold'))
        for side in ('a', 'b'):
            if shown == side and self.pending[side]:
                x, y = to_screen(self.pending[side][0])
                c.create_oval(x - 5, y - 5, x + 5, y + 5, outline='#ffe14d', width=2)

    def draw_bar(self, view, side, to_screen):
        """The scale bar in use (or being clicked): two gold ends and a dashed line, to check against the picture."""
        c = view.canvas
        points = [to_screen(p) for p in self.bars[side].points]
        for x, y in points:
            c.create_oval(x - 4, y - 4, x + 4, y + 4, outline=BAR_COLOR, width=2, tags='bar')
        if len(points) == 2:
            c.create_line(*points[0], *points[1], fill=BAR_COLOR, dash=(4, 3), tags='bar')

    # ------------------------------------------------------------------ measuring
    def click(self, name, x, y):
        if self.scale_side:
            self.bar_click(x, y)
            return
        if name not in ('a', 'b') or not (self.a and self.b):
            if name == 'o':
                self.status.set('이 보기에서는 A와 B가 겹쳐 있어 잴 수 없습니다. ‘나란히’ 보기에서 A와 B에 각각 두 점씩 찍으세요.')
            return
        picture = self.a if name == 'a' else self.b
        point = self.to_image(x, y, name)
        if not (0 <= point[0] < picture.image.width and 0 <= point[1] < picture.image.height):
            return
        self.pending[name].append(point)
        if len(self.pending[name]) == 2:
            (p, q), = segments(pc.DISTANCE, self.axis.get(), self.pending[name])
            if math.dist(p, q) == 0:        # no length in this direction: no value now, and an error once there is a scale
                self.pending[name].pop()
                self.status.set(f'{self.axis.get()} 방향 길이가 0입니다. 다른 곳을 클릭하거나 방향을 바꾸세요.')
                return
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

    def step_text(self):
        """Where the user is in one measurement, said as the next thing to do (149-2: ‘how do I use this?’)."""
        if not (self.a and self.b):
            return '두 이미지를 고르면 왼쪽 사진에서 재고, 결과가 여기에 나옵니다.'
        if self.scale_side:
            return '스케일바를 찍는 중 — [적용]한 뒤 이어서 잽니다.'
        if self.mode.get() != NEED_TWO:
            return '재려면 A와 B를 따로 봐야 합니다.'
        open_row = next((r for r in self.rows if r.source == '이 화면' and r.match == 'user'
                         and (r.a is None) != (r.b is None)), None)
        if open_row is not None:
            side = 'b' if open_row.b is None else 'a'
            n = len(self.pending[side])
            return f"② {self.short(side)} 사진에서 같은 곳 양 끝 클릭 ({n}/2) — #{self.rows.index(open_row) + 1}"
        started = next((s_ for s_ in ('a', 'b') if self.pending[s_]), None)
        if started:
            return f"① {self.short(started)} 사진에서 반대쪽 끝 클릭 (1/2)"
        done = sum(1 for r in self.rows if r.a is not None and r.b is not None)
        if done:
            return f'비교 {done}개 완료 · 계속: ① A 양 끝 클릭 → ② B 같은 곳'
        return '① 왼쪽 A에서 잴 곳 양 끝 클릭 → ② B에서 같은 곳'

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
                picture.read_scale = hit[0].scale
                if not picture.manual:       # a length typed on this screen stays the one in use
                    picture.scale = hit[0].scale
                    picture.scale_source = '직접 측정 기록의 축척'
                    if not self.bars[side].dirty:
                        self.fill_bar(side)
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
                             pc.fmt_difference(diff, self.a.unit if self.a else ''), '-' if pct is None else f'{pct:+.1f}%',
                             (r['reason'] or pc.MATCH_LABEL.get(r['match'], '')) if r else ''),
                     tags=('big',) if big else ())
            if r and r['a_value'] is not None and r['b_value'] is not None and not r['comparable']:
                blocked += 1
            if r and (r['a_value'] is None) != (r['b_value'] is None):
                alone += 1
            if pct is not None and (biggest is None or abs(pct) > abs(biggest[1])):
                biggest = (n, pct)
        t.selection_set([k for k in keep if t.exists(k)])
        self.show_bars()
        self.show_reason()
        if self.a and self.b:
            parts = []     # 149-2: no ‘밝기 차이가 큰 부분 %’ here — [다르게 보이는 영역 표시] is the one place for that
            if biggest:
                parts.append(f'가장 큰 측정 변화 #{biggest[0]} {biggest[1]:+.1f}%')
            if blocked:
                parts.append(f'비교 불가 {blocked}개 (사유는 표 참고)')
            if alone:
                parts.append(f'짝 없음 {alone}개')
            self.result.set(' · '.join(parts) if parts else '')
            moved = ('겹칠 때 ' if self.mode.get() == NEED_TWO else '') + f'B를 x {self.offset[0]:+.1f}, y {self.offset[1]:+.1f} px 옮김' + (
                f' · 배율 {self.ratio:.3g}배' if abs(self.ratio - 1) > 1e-9 else '')
            score = '' if self.score is None else (' · 자동 맞춤 잘 맞음' if self.score > 0.2 else ' · 자동 맞춤이 약함: 겹쳐 보기에서 화살표로 조정하세요')
            if not any(self.pending.values()) and not getattr(self, 'keep_status', False):
                self.status.set(f'{moved}{score}. 휠 확대(끝까지 줄이면 처음 크기) · 오른쪽 끌기 이동 · ‘나란히’에서 A·B 사진에 두 점씩 찍어 측정')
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
