"""Screen: many normal / defect images → values in order → comparison → one conclusion."""
from __future__ import annotations

import queue
import json
import math
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

from PIL import Image, ImageDraw, ImageFont, ImageOps, ImageTk

import group_compare as gc
from suite import theme

IMAGE_TYPES = ('*.png', '*.jpg', '*.jpeg', '*.tif', '*.tiff', '*.bmp', '*.gif', '*.webp')
LEVEL_TAG = {'diff': 'diff', 'equiv': 'equiv', 'unclear': 'unclear', 'pending': 'hold', 'nodelta': 'hold', 'hold': 'hold',
             'design': 'hold',
             'na': 'na'}
STATUS = {'pending': '읽기 대기', 'reading': '읽는 중…', 'failed': '읽기 실패'}


class GroupPanel:
    def __init__(self, parent, project):
        self.project = project
        self.state = gc.load_state(project)
        for e in self.state['entries']:
            if e.get('status') == 'reading':
                e['status'] = 'pending'
        self.items, self.values, self.results, self.conclusion = [], [], [], None
        self.reference = None
        self.worker = None
        self.stop = threading.Event()
        self.queue = queue.Queue()
        self.poll_timer = None
        self.photo = None
        self.status = tk.StringVar(parent)
        self.headline = tk.StringVar(parent)
        self.reference_choice = tk.StringVar(parent)

        outer = ttk.Frame(parent, padding=(2, 4))
        outer.pack(fill='both', expand=True)
        self.frame = outer
        bar = ttk.Frame(outer)
        bar.pack(fill='x', pady=(0, 4))
        ttk.Button(bar, text='＋ 정상부 이미지', command=lambda: self.add('normal')).pack(side='left')
        ttk.Button(bar, text='＋ 불량부 이미지', command=lambda: self.add('defect')).pack(side='left', padx=4)
        ttk.Button(bar, text='선택 이미지 빼기', command=self.remove).pack(side='left')
        self.read_button = ttk.Button(bar, text='측정값 다시 읽기', command=self.toggle_reading)
        self.read_button.pack(side='left', padx=4)
        self.save_button = ttk.Button(bar, text='비교 결과 저장 (Excel)', style='Primary.TButton', command=self.save)
        self.save_button.pack(side='right')
        # an observation record before any verdict: the values so far, no p, interval or verdict — the verdict
        # save above stays blocked until a confirmed verdict exists
        self.observed_button = ttk.Button(bar, text='관찰값만 저장 (판정 없음)', command=self.save_observed)
        self.observed_button.pack(side='right', padx=(0, 4))
        self.save_why = tk.StringVar(parent)        # why saving is off (no confirmed verdict yet)
        ttk.Label(bar, textvariable=self.save_why, foreground=theme.MUTED).pack(side='right', padx=6)
        ttk.Label(outer, textvariable=self.status, foreground=theme.MUTED, wraplength=1000).pack(fill='x')

        panes = ttk.PanedWindow(outer, orient='horizontal')
        panes.pack(fill='both', expand=True, pady=(4, 0))
        left = ttk.Frame(panes)
        right = ttk.Frame(panes)
        panes.add(left, weight=1)
        panes.add(right, weight=4)

        # images of each side and a preview with the order numbers
        self.lists = {}
        for side, color in (('normal', '#19796b'), ('defect', '#c0532f')):
            box = ttk.LabelFrame(left, text=gc.SIDE_LABEL[side] + ' 이미지', padding=3)
            box.pack(fill='both', expand=False, pady=(0, 4))
            tree = ttk.Treeview(box, columns=('state',), height=4, selectmode='extended')
            tree.heading('#0', text='파일')
            tree.heading('state', text='읽은 값')
            tree.column('#0', width=150)
            tree.column('state', width=72, anchor='center')
            tree.pack(fill='both', expand=True)
            tree.bind('<<TreeviewSelect>>', lambda _e, s=side: self.selected(s))
            tree.tag_configure('failed', foreground=theme.RED)
            self.lists[side] = tree
        ref = ttk.Frame(left)
        ref.pack(fill='x')
        ttk.Label(ref, text='순서 기준 이미지').pack(side='left')
        self.reference_box = ttk.Combobox(ref, textvariable=self.reference_choice, state='readonly', width=16)
        self.reference_box.pack(side='left', fill='x', expand=True, padx=4)
        self.reference_box.bind('<<ComboboxSelected>>', lambda _e: self.choose_reference())
        unit = ttk.Frame(left)
        unit.pack(fill='x', pady=(4, 0))
        ttk.Label(unit, text='독립 단위 (사진들이 서로 다른 패널인지)').pack(anchor='w')
        self.design_choice = tk.StringVar(parent, gc.DESIGNS.get(self.state.get('design') or 'unconfirmed'))
        self.design_box = ttk.Combobox(unit, textvariable=self.design_choice, state='readonly',
                                       width=max(len(v) for v in gc.DESIGNS.values()) + 2,
                                       values=list(gc.DESIGNS.values()))
        self.design_box.pack(fill='x', pady=(2, 0))
        self.design_box.bind('<<ComboboxSelected>>', lambda _e: self.choose_design())
        self.preview = tk.Canvas(left, background=theme.INK, highlightthickness=0, height=220)
        self.preview.pack(fill='both', expand=True, pady=(4, 0))
        self.preview.bind('<Configure>', lambda _e: self.draw_preview())
        self.preview_index = None

        # conclusion first, then the ordered items, then every value
        # three panes the user can resize; each keeps a minimum height, so a long conclusion or a small window
        # never hides the value table
        panes = tk.PanedWindow(right, orient='vertical', sashwidth=6, sashrelief='raised', background=theme.PAPER)
        panes.pack(fill='both', expand=True)
        self.panes = panes
        result = ttk.LabelFrame(panes, text='결론', padding=6)
        panes.add(result, minsize=140, stretch='always')
        family = theme.font_family(parent)
        # what stops a verdict, each with the one action that removes it (shown only while it applies)
        self.design_bar = ttk.Frame(result)
        ttk.Label(self.design_bar, text='독립 단위를 정하면 p·신뢰구간·판정을 냅니다 →',
                  foreground=theme.RED).pack(side='left')
        ttk.Button(self.design_bar, text='사진 1장 = 서로 다른 패널',
                   command=lambda: self.set_design('image')).pack(side='left', padx=4)
        ttk.Button(self.design_bar, text='같은 폴더 = 같은 패널',
                   command=lambda: self.set_design('folder')).pack(side='left')
        self.delta_bar = ttk.Frame(result)
        self.delta_text = tk.StringVar(parent)
        ttk.Label(self.delta_bar, textvariable=self.delta_text, foreground=theme.RED).pack(side='left')
        self.delta_button = ttk.Button(self.delta_bar, text='Δ 일괄 확인', command=self.open_delta_popup)
        self.delta_button.pack(side='left', padx=4)
        self.review_bar = ttk.Frame(result)
        self.review_text = tk.StringVar(parent)
        ttk.Label(self.review_bar, textvariable=self.review_text, foreground=theme.RED).pack(side='left')
        self.review_button = ttk.Button(self.review_bar, text='값 확인', command=self.go_to_review)
        self.review_button.pack(side='left', padx=4)
        self.bars = [self.design_bar, self.delta_bar, self.review_bar]
        self.delta_popup = None
        self.plain = tk.StringVar(parent)       # the plain conclusion and its reason, read first
        ttk.Label(result, textvariable=self.plain, wraplength=760, font=(family, 12, 'bold'),
                  foreground=theme.INK).pack(fill='x')
        self.detail = tk.Text(result, height=8, wrap='word', relief='flat', background=theme.PAPER,
                              font=(family, 9), foreground=theme.INK)
        more = ttk.Scrollbar(result, orient='vertical', command=self.detail.yview)
        self.detail.configure(yscrollcommand=more.set)
        more.pack(side='right', fill='y')
        self.detail.pack(fill='both', expand=True, pady=(4, 0))
        self.detail.configure(state='disabled')
        result.bind('<Configure>', lambda e: self.headline_wrap(e.width))

        items = ttk.LabelFrame(panes, text='측정 항목 (순번별 정상부 vs 불량부) · 이름·Δ 칸을 두 번 눌러 바꾸기 (예: CD, ±2 nm)', padding=3)
        panes.add(items, minsize=110, stretch='never')     # five rows; the conclusion and the values take the rest
        cols = ('name', 'verdict', 'diff', 'ci', 'delta', 'p', 'normal', 'defect', 'unit', 'left')   # the verdict first
        self.item_tree = ttk.Treeview(items, columns=cols, height=4, selectmode='browse')
        for c, text, w in (('#0', '순번', 34), ('name', '항목', 64), ('verdict', '판정', 96), ('diff', '차이(불량−정상)', 84),
                           ('ci', '95% CI', 100), ('delta', 'Δ', 66), ('p', 'p (보정 후)', 84),
                           ('normal', '정상 평균±편차 (n)', 112), ('defect', '불량 평균±편차 (n)', 112), ('unit', '단위', 36),
                           ('left', '뺀 값', 36)):
            self.item_tree.heading(c, text=text)
            self.item_tree.column(c, width=w, anchor='w' if c in ('name', 'verdict') else 'center', stretch=c == 'name')
        # the table is wider than its pane on a 1320 px screen: scroll sideways rather than cut the right columns
        self.item_xscroll = ttk.Scrollbar(items, orient='horizontal', command=self.item_tree.xview)
        self.item_tree.configure(xscrollcommand=self.item_xscroll.set)
        self.item_xscroll.pack(side='bottom', fill='x')
        self.item_tree.pack(fill='both', expand=True)
        self.item_tree.bind('<Double-1>', self.item_double)
        self.item_tree.tag_configure('diff', foreground=theme.RED, background=theme.RED_SOFT, font=(family, 9, 'bold'))
        self.item_tree.tag_configure('hold', foreground=theme.YELLOW_INK, background=theme.YELLOW_SOFT)
        self.item_tree.tag_configure('equiv', foreground=theme.INK, font=(family, 9, 'bold'))
        self.item_tree.tag_configure('na', foreground=theme.MUTED)

        values = ttk.LabelFrame(panes, text='이미지별 측정값 · 두 번 눌러 확인·고치기 (비우면 제외) · ‘?’ 값: 판독 확인 전이라 비교에서 뺌', padding=3)
        panes.add(values, minsize=150, stretch='always')
        self.value_tree = ttk.Treeview(values, height=5, selectmode='browse')
        scroll = ttk.Scrollbar(values, orient='horizontal', command=self.value_tree.xview)
        down = ttk.Scrollbar(values, orient='vertical', command=self.value_tree.yview)
        self.value_tree.configure(xscrollcommand=scroll.set, yscrollcommand=down.set)
        scroll.pack(side='bottom', fill='x')
        down.pack(side='right', fill='y')
        self.value_tree.pack(fill='both', expand=True)
        self.value_tree.bind('<Double-1>', self.edit_value)
        self.value_tree.bind('<<TreeviewSelect>>', lambda _e: self.value_selected())
        self.value_tree.tag_configure('review', background=theme.YELLOW_SOFT)
        self.value_tree.tag_configure('defect', foreground=theme.RED_INK)

        self.refresh()
        if any(e.get('status') == 'pending' for e in self.state['entries']):
            self.start_reading()

    # ------------------------------------------------------------------ images
    def entries(self):
        return self.state['entries']

    def add(self, side, paths=None):
        if paths is None:
            paths = filedialog.askopenfilenames(
                title=gc.SIDE_LABEL[side] + ' 이미지 선택 (여러 장 가능)',
                filetypes=[('측정값이 표시된 이미지', ' '.join(IMAGE_TYPES)), ('모든 파일', '*')])
        known = {e['path'] for e in self.entries()}
        added = 0
        for p in paths or ():
            path = str(Path(p).resolve())
            if path in known or not Path(path).is_file():
                continue
            self.entries().append(dict(side=side, path=path, status='pending'))
            known.add(path)
            added += 1
        if added:
            self.project.add_inputs([e['path'] for e in self.entries()[-added:]])
            self.persist()
            self.refresh()
            self.start_reading()

    def remove(self):
        chosen = {int(i) for tree in self.lists.values() for i in tree.selection()}
        if not chosen:
            self.status.set('빼낼 이미지를 왼쪽 목록에서 선택하세요.')
            return
        if self.busy():
            self.status.set('측정값을 읽는 중에는 이미지를 뺄 수 없습니다. 읽기를 멈춘 뒤 다시 하세요.')
            return
        removed = {self.entries()[i]['path'] for i in chosen}
        self.state['entries'] = [e for i, e in enumerate(self.entries()) if i not in chosen]
        self.state['edits'] = {k: v for k, v in self.state['edits'].items() if k.split('|')[0] not in removed}
        if self.state.get('reference') in removed:
            self.state['reference'] = None
        self.preview_index = None
        self.persist()
        self.refresh()

    # ------------------------------------------------------------------ reading (OCR)
    def busy(self):
        return self.worker is not None and self.worker.is_alive()

    def toggle_reading(self):
        if self.busy():
            self.stop.set()
            self.read_button.configure(text='멈추는 중…', state='disabled')
            return
        chosen = {int(i) for tree in self.lists.values() for i in tree.selection()}
        targets = chosen or {i for i, e in enumerate(self.entries()) if e.get('status') != 'read'} \
            or set(range(len(self.entries())))
        for i in targets:
            self.entries()[i]['status'] = 'pending'
        self.start_reading()

    def start_reading(self):
        if self.busy() or not any(e.get('status') == 'pending' for e in self.entries()):
            self.refresh()
            return
        self.stop.clear()
        jobs = [(e['path']) for e in self.entries() if e.get('status') == 'pending']
        for e in self.entries():
            if e.get('status') == 'pending':
                e['status'] = 'reading'
        self.read_button.configure(text='읽기 멈추기', state='normal')
        self.status.set(f'이미지 {len(jobs)}장의 측정값을 이 PC 안에서 읽는 중… (한 장에 몇 초, 처음 한 번은 더 걸립니다)')

        def work():
            try:
                engine = gc.ocr_module().RapidOCREngine()
            except Exception as exc:
                for path in jobs:
                    self.queue.put((path, {'error': f'측정값 읽기 엔진을 시작하지 못했습니다 · {exc}'}))
                return
            for path in jobs:
                if self.stop.is_set():
                    self.queue.put((path, None))
                    continue
                try:
                    data = gc.scan(path, engine)
                    data['sha256'] = gc.file_digest(path)
                except Exception as exc:
                    data = {'error': str(exc)}
                self.queue.put((path, data))

        self.worker = threading.Thread(target=work, daemon=True)
        self.worker.start()
        self.refresh()
        self.poll()

    def poll(self):
        self.poll_timer = None
        changed = False
        while True:
            try:
                path, data = self.queue.get_nowait()
            except queue.Empty:
                break
            entry = next((e for e in self.entries() if e['path'] == path), None)
            if entry is None:
                continue
            changed = True
            if data is None:
                entry['status'] = 'pending'
            elif 'error' in data:
                entry.update(status='failed', error=data['error'], detections=[])
            else:
                entry.update(status='read', error='', **data)
        if changed:
            self.persist()
            self.refresh()
        if self.busy() or not self.queue.empty():
            self.poll_timer = self.frame.after(150, self.poll)
        else:
            self.read_button.configure(text='측정값 다시 읽기', state='normal')
            if not self.stop.is_set() and any(e.get('status') == 'pending' for e in self.entries()):
                self.start_reading()  # images added while the others were being read
            else:
                self.refresh()

    # ------------------------------------------------------------------ analysis and tables
    def persist(self):
        try:
            gc.save_state(self.project, self.state)
        except OSError as exc:
            self.status.set(f'작업 상태를 저장하지 못했습니다 · {exc}')

    def choose_design(self):
        """What the images are (independent panels or repeat shots) — asked before any p, interval or verdict."""
        chosen = next((k for k, v in gc.DESIGNS.items() if v == self.design_choice.get()), 'unconfirmed')
        self.state['design'] = chosen
        gc.save_state(self.project, self.state)
        self.refresh()

    def reference_index(self):
        path = self.state.get('reference')
        return next((i for i, e in enumerate(self.entries()) if e['path'] == path), None)

    def refresh(self):
        entries = self.entries()
        try:
            self.items, self.values, self.reference = gc.align(entries, self.reference_index())
        except Exception as exc:  # unreadable cached data: read again
            self.items, self.values, self.reference = [], [dict() for _ in entries], None
            self.status.set(f'측정값 정리 실패 · {exc}')
        self.results, self.conclusion = gc.analyze(entries, self.items, self.values, self.state['names'],
                                                   self.state['edits'], self.state.setdefault('deltas', {}),
                                                   self.state.get('design') or 'unconfirmed')
        self.fill_lists()
        self.fill_items()
        self.fill_values()
        self.fill_conclusion()
        self.draw_preview()
        reading = sum(1 for e in entries if e.get('status') in ('reading', 'pending'))
        if not self.busy() and not reading:
            n = {s: sum(1 for e in entries if e['side'] == s) for s in gc.SIDES}
            if not entries:
                self.status.set('측정값이 표시된 FIB/SEM 이미지를 정상부·불량부로 나눠 여러 장씩 추가하세요. '
                                '같은 위치(CD, Depth, 각도 …)의 값이 같은 순번으로 정리되어 비교됩니다.')
            elif not n['normal'] or not n['defect']:
                self.status.set(('불량부' if n['normal'] else '정상부') + ' 이미지도 추가하세요.')
            else:
                self.status.set(f"정상부 {n['normal']}장 · 불량부 {n['defect']}장 · 측정 항목 {len(self.items)}개. "
                                '순번이 다른 위치로 묶였다면 ‘순서 기준 이미지’를 바꾸거나 값을 고치세요.')
        why = self.save_block()
        self.save_why.set(why)
        self.save_button.configure(state='normal' if not why and self.results and not self.busy() else 'disabled')
        read = any(r['level'] != 'na' for r in self.results)
        self.observed_button.configure(state='normal' if read and not self.busy() else 'disabled')
        self.show_bars()

    FINAL_LEVELS = ('diff', 'equiv', 'unclear')

    def save_block(self):
        """Why the comparison cannot be saved yet ('' when it can): only with at least one confirmed verdict —
        independent unit set and Δ confirmed for that item."""
        if not self.results:
            return ''
        if any(r['level'] in self.FINAL_LEVELS and r.get('delta_confirmed') for r in self.results):
            return ''
        if (self.state.get('design') or 'unconfirmed') == 'unconfirmed':
            return '독립 단위와 Δ를 확인하면 저장할 수 있습니다'
        if any(r['level'] in ('pending', 'nodelta') for r in self.results):
            return 'Δ를 확인하면 저장할 수 있습니다'
        return '확정 판정이 없어 저장하지 않습니다 (결론의 이유 참고)'

    def unsure_values(self):
        """[(row, item key)] of readings left out because they are not confirmed yet (shown with ‘?’)."""
        out = []
        for r in self.results:
            item = next((it for it in self.items if it['key'] == r.get('key')), None)
            if item is None:
                continue
            for i, e in enumerate(self.entries()):
                v, why = gc.usable_value(self.values, self.state['edits'], i, item, e)
                if v is not None and why:   # every reason that waits for a check, decimal-point ones included
                    out.append((i, item['key']))
        return out

    def review_reason(self, row, item):
        """Why the value in this row waits for a check ('' when it does not)."""
        e = self.entries()[row]
        v, why = gc.usable_value(self.values, self.state['edits'], row, item, e)
        return why if v is not None else ''

    def review_summary(self, unsure):
        """‘확인 필요 n건 (소수점 자리 1건 · 판독 확인 2건)’ — what the check step holds, by kind."""
        kinds = {}
        for row, key in unsure:
            item = next(it for it in self.items if it['key'] == key)
            why = self.review_reason(row, item)
            kind = ('소수점 자리' if '소수점' in why else '순서' if ('순서' in why or '배치' in why) else '판독 확인')
            kinds[kind] = kinds.get(kind, 0) + 1
        parts = ' · '.join(f'{k} {n}건' for k, n in kinds.items())
        return f'확인 필요 {len(unsure)}건 ({parts}) — 확인 전 값 {len(unsure)}개가 비교에서 빠져 있습니다'

    def show_bars(self):
        ready = bool(self.items) and all(any(e['side'] == s for e in self.entries()) for s in gc.SIDES)
        unconfirmed = ready and (self.state.get('design') or 'unconfirmed') == 'unconfirmed'
        pending = [r for r in self.results if r['level'] in ('pending', 'nodelta')] if ready else []
        unsure = self.unsure_values() if ready else []
        self.delta_text.set(f'Δ 확인 필요 {len(pending)}개 — 제안값을 확인하거나 고쳐야 판정합니다' if pending else '')
        self.review_text.set(self.review_summary(unsure) if unsure else '')
        for bar, on in ((self.design_bar, unconfirmed), (self.delta_bar, bool(pending)), (self.review_bar, bool(unsure))):
            bar.pack_forget()
        first = self.detail.master.winfo_children()
        anchor = next((w for w in first if isinstance(w, ttk.Label)), None)
        for bar, on in ((self.design_bar, unconfirmed), (self.delta_bar, bool(pending)), (self.review_bar, bool(unsure))):
            if on:
                bar.pack(fill='x', pady=(0, 3), before=anchor) if anchor else bar.pack(fill='x', pady=(0, 3))

    def set_design(self, design):
        """One click from the conclusion: what the images are, then compute again at once."""
        self.design_choice.set(gc.DESIGNS[design])
        self.choose_design()

    def confirm_deltas(self, values):
        """Confirm Δ for many items at once ({item id: Δ}); each value must be a number above 0."""
        deltas = self.state.setdefault('deltas', {})
        for item in self.items:
            if item['id'] not in values:
                continue
            for m in [item['id'], *item.get('members', ())]:
                deltas.pop(m, None)
            deltas[item['id']] = float(values[item['id']])
        self.persist()
        self.refresh()

    def open_delta_popup(self):
        """Every item still waiting for its Δ, with the suggestion filled in (change it if the product needs
        another), confirmed together with one button."""
        waiting = [(it, r) for it in self.items for r in self.results
                   if r.get('key') == it['key'] and r['level'] in ('pending', 'nodelta')]
        if not waiting:
            return
        if self.delta_popup is not None:
            try:
                self.delta_popup.destroy()
            except tk.TclError:
                pass
        top = tk.Toplevel(self.frame)
        top.title('Δ 일괄 확인')
        top.transient(self.frame.winfo_toplevel())
        ttk.Label(top, text='실무 임계값 Δ: 이만큼 이내의 차이는 실무상 같은 것으로 봅니다 (예: 공정 규격 폭, 측정 반복성).\n'
                            '제안값(정상부 평균의 5% 등)을 확인하거나 고친 뒤 ‘모두 확인’을 누르세요.',
                  justify='left', padding=8).grid(row=0, column=0, columnspan=4, sticky='w')
        top.values = {}
        for row, (it, r) in enumerate(waiting, 1):
            ttk.Label(top, text=f"{it['order']}. {self.name(it)}").grid(row=row, column=0, sticky='w', padx=8)
            var = tk.StringVar(top, '' if r.get('delta') is None else gc.num(r['delta'], 6))
            ttk.Entry(top, textvariable=var, width=10).grid(row=row, column=1, padx=4, pady=2)
            ttk.Label(top, text=it['unit']).grid(row=row, column=2, sticky='w')
            ttk.Label(top, text=r.get('delta_note') or '', foreground=theme.MUTED).grid(row=row, column=3, sticky='w', padx=6)
            top.values[it['id']] = var
        top.message = tk.StringVar(top)
        ttk.Label(top, textvariable=top.message, foreground=theme.RED).grid(row=len(waiting) + 1, column=0, columnspan=4, sticky='w', padx=8)
        buttons = ttk.Frame(top, padding=8)
        buttons.grid(row=len(waiting) + 2, column=0, columnspan=4, sticky='e')

        def ok():
            chosen = {}
            for key, var in top.values.items():
                text = var.get().strip().lstrip('±').replace(',', '.')
                try:
                    value = float(text)
                    if not math.isfinite(value) or value <= 0:
                        raise ValueError
                except ValueError:
                    top.message.set(f'0보다 큰 숫자를 입력하세요: {text or "(빈칸)"}')
                    return
                chosen[key] = value
            top.destroy()
            self.delta_popup = None
            self.confirm_deltas(chosen)

        top.ok = ttk.Button(buttons, text='모두 확인', style='Primary.TButton', command=ok)
        top.ok.pack(side='right')
        ttk.Button(buttons, text='취소', command=lambda: (top.destroy(), setattr(self, 'delta_popup', None))).pack(side='right', padx=4)
        self.delta_popup = top

    def go_to_review(self):
        """Show the first value that is left out until it is confirmed (‘?’), ready to check."""
        unsure = self.unsure_values()
        if not unsure:
            return
        row, key = unsure[0]
        self.value_tree.selection_set(str(row))
        self.value_tree.see(str(row))
        self.value_tree.focus(str(row))
        item = next(it for it in self.items if it['key'] == key)
        self.status.set(f'{item["order"]}. {self.name(item)} — {self.review_reason(row, item)}. '
                        '‘?’ 값을 두 번 눌러 이미지와 같은지 확인하거나 고치세요. 확인하면 비교에 다시 들어갑니다.')

    def fill_lists(self):
        counts = [sum(1 for v in row.values()) for row in self.values]
        for side, tree in self.lists.items():
            keep = set(tree.selection())
            tree.delete(*tree.get_children())
            for i, e in enumerate(self.entries()):
                if e['side'] != side:
                    continue
                state = STATUS.get(e.get('status'), f'{counts[i]}개') if e.get('status') != 'read' else f'{counts[i]}개'
                if i == self.reference:
                    state += ' · 기준'
                tree.insert('', 'end', iid=str(i), text=Path(e['path']).name, values=(state,),
                            tags=('failed',) if e.get('status') == 'failed' else ())
            tree.selection_set([i for i in keep if tree.exists(i)])
        read = [(i, e) for i, e in enumerate(self.entries()) if e.get('status') == 'read']
        labels = [f"{gc.SIDE_LABEL[e['side']]} · {Path(e['path']).name}" for _, e in read]
        self.reference_box.configure(values=labels)
        self.reference_order = [i for i, _ in read]
        if self.reference in self.reference_order:
            self.reference_box.current(self.reference_order.index(self.reference))
        else:
            self.reference_choice.set('')

    def name(self, item):
        return gc.item_name(item, self.state['names'])

    def fill_items(self):
        tree = self.item_tree
        tree.delete(*tree.get_children())
        def stat(s):
            if not s['n']:
                return '-'
            sd = f" ± {gc.num(s['sd'], 2)}" if s['sd'] is not None else ''
            return f"{gc.num(s['mean'], 2)}{sd} ({s['n']})"
        def pv(p):
            return '-' if p is None else ('<0.001' if p < 0.001 else gc.num(p, 3))
        for r in self.results:
            ci = r.get('ci95')
            tree.insert('', 'end', iid=r['key'], text=str(r['order']),
                        values=(r['name'], gc.LEVEL_LABEL[r['level']],
                                '-' if r['difference'] is None else f"{r['difference']:+.3g}",
                                '-' if not ci else f"{gc.num(ci[0], 2)} ~ {gc.num(ci[1], 2)}",
                                '-' if r.get('delta') is None else f"±{gc.num(r['delta'], 3)}"
                                + ('' if r.get('delta_confirmed') else ' 제안(미확인)'),
                                (pv(r['p_adj']) + f" (보정 전 {pv(r['p'])})" if r.get('p_adj') is not None
                                 and r.get('family', 1) > 1 else pv(r['p'])),          # the corrected p decides
                                stat(r['normal']), stat(r['defect']), r['unit'], len(r.get('excluded') or []) or ''),
                        tags=(LEVEL_TAG[r['level']],))

    def fill_values(self):
        tree = self.value_tree
        keys = [it['key'] for it in self.items]
        tree.configure(columns=['side'] + keys)
        tree.heading('#0', text='파일')
        tree.column('#0', width=180, stretch=False)
        tree.heading('side', text='구분')
        tree.column('side', width=60, anchor='center', stretch=False)
        for it in self.items:
            tree.heading(it['key'], text=f"{it['order']}. {self.name(it)} ({it['unit']})")
            tree.column(it['key'], width=110, anchor='center', stretch=False)
        tree.delete(*tree.get_children())
        for side in gc.SIDES:
            for i, e in enumerate(self.entries()):
                if e['side'] != side:
                    continue
                cells, review = [], False
                for it in self.items:
                    v = gc.cell_value(self.values, self.state['edits'], i, it, e)
                    edited = gc.is_edited(self.values, self.state['edits'], i, it, e)
                    waiting = gc.needs_review(self.values, self.state['edits'], i, it, e)
                    review |= waiting
                    cells.append('' if v is None else gc.num(v) + (' ?' if waiting else ' ✎' if edited else ''))
                tags = (('review',) if review else ()) + (('defect',) if side == 'defect' else ())
                tree.insert('', 'end', iid=str(i), text=Path(e['path']).name,
                            values=[gc.SIDE_LABEL[side]] + cells, tags=tags)

    def fill_conclusion(self):
        c = self.conclusion
        has_both = all(any(e['side'] == s for e in self.entries()) for s in gc.SIDES)
        ready = self.items and has_both
        self.plain.set(f"{c.get('plain', '')} — {c.get('why', '')}" if ready else '')
        self.headline.set(c.get('glossed') or c['headline'] if ready else
                          '정상부와 불량부 이미지를 추가하면 측정값을 읽어 항목별로 비교하고 결론을 보여 줍니다.')
        self.detail.configure(state='normal')
        self.detail.delete('1.0', 'end')
        if self.items and has_both:
            # one short line per item first (its verdict and estimate, as in the item table), so all five are
            # read at a glance; the full reasons follow
            brief = [f"{r['order']}. {gc.LEVEL_LABEL.get(r['level'], r['level'])} · "
                     + (gc.change_text(r) if r.get('difference') is not None else r.get('name', ''))
                     for r in sorted(self.results, key=lambda r: r.get('order', 0))]
            self.detail.insert('end', '\n'.join(['자세히 · ' + self.headline.get()] + brief + ['항목별 근거:'] + c['lines'] + c['notes']))
        self.detail.configure(state='disabled')

    def headline_wrap(self, width):
        for w in self.headline_widgets():
            w.configure(wraplength=max(300, width - 24))

    def headline_widgets(self):
        return [w for w in self.detail.master.winfo_children() if isinstance(w, ttk.Label)]

    # ------------------------------------------------------------------ user corrections
    def item_double(self, event):
        if self.item_tree.column(self.item_tree.identify_column(event.x), 'id') == 'delta':
            self.set_delta(event)
        else:
            self.rename(event)

    def set_delta(self, event):
        """The practical threshold Δ of one item: the difference that matters for the product."""
        key = self.item_tree.identify_row(event.y)
        item = next((it for it in self.items if it['key'] == key), None)
        result = next((r for r in self.results if r['key'] == key), None)
        if item is None:
            return
        current = (result or {}).get('delta')
        text = simpledialog.askstring(
            '실무 임계값 Δ', f"{item['order']}. {self.name(item)} ({item['unit']})\n"
            f"이만큼 이내의 차이는 실무상 같은 것으로 봅니다 (예: 공정 규격 폭, 측정 반복성). 단위: {item['unit']}\n"
            + (f"현재 {gc.num(current, 4)} {item['unit']} · {(result or {}).get('delta_note', '')}\n" if current else '')
            + '비우면 제안값으로 돌아갑니다.',
            initialvalue='' if current is None else gc.num(current, 6), parent=self.frame)
        if text is None:
            return
        text = text.strip().lstrip('±').replace(',', '.')
        deltas = self.state.setdefault('deltas', {})
        for m in [item['id'], *item.get('members', ())]:     # one Δ per measurement, kept under its readings
            deltas.pop(m, None)
        if not text:
            pass
        else:
            try:
                value = float(text)
                if not math.isfinite(value) or value <= 0:
                    raise ValueError
            except ValueError:
                self.status.set(f'0보다 큰 숫자를 입력하세요: {text}')
                return
            deltas[item['id']] = value
        self.persist()
        self.refresh()

    def rename(self, event):
        key = self.item_tree.identify_row(event.y)
        item = next((it for it in self.items if it['key'] == key), None)
        if item is None:
            return
        text = simpledialog.askstring('항목 이름', f"순번 {item['order']}의 이름 (예: CD, Depth, Taper 각도)",
                                      initialvalue=self.name(item), parent=self.frame)
        if text is None:
            return
        text = text.strip()
        for m in [item['id'], *item.get('members', ())]:   # the name follows the readings, not the order number
            self.state['names'].pop(m, None)
        if text:
            self.state['names'][item['id']] = text[:40]
        self.persist()
        self.refresh()

    def edit_value(self, event):
        row = self.value_tree.identify_row(event.y)
        column = self.value_tree.identify_column(event.x)
        if not row or not column or column == '#0':
            return
        name = self.value_tree.column(column, 'id')  # the item key under the pointer
        item = next((it for it in self.items if it['key'] == name), None)
        if item is None:
            return
        i = int(row)
        entry = self.entries()[i]
        current = gc.cell_value(self.values, self.state['edits'], i, item, entry)
        text = simpledialog.askstring(
            '측정값 확인·고치기', f"{Path(entry['path']).name}\n{item['order']}. {self.name(item)} ({item['unit']})\n"
            + (('판독 확인 전 값이라' if self.review_reason(i, item) == '판독 확인 전' else self.review_reason(i, item) + ' —')
               + ' 비교에서 빠져 있습니다. 이미지와 같으면 그대로 확인을 누르세요.\n' if self.review_reason(i, item) else '')
            + '비우면 이 값을 비교에서 뺍니다. ‘원래’를 입력하면 읽은 값으로 돌아갑니다.',
            initialvalue='' if current is None else gc.num(current, 6), parent=self.frame)
        if text is None:
            return
        text = text.strip().replace(',', '.')
        if text == '원래':
            gc.set_edit(self.state['edits'], entry, item, self.values, i, ...)
        elif not text:
            gc.set_edit(self.state['edits'], entry, item, self.values, i, None)
        else:
            try:
                value = float(text)
                if value != value or value in (float('inf'), float('-inf')):
                    raise ValueError
            except ValueError:
                self.status.set(f'숫자가 아닙니다: {text}')
                return
            gc.set_edit(self.state['edits'], entry, item, self.values, i, value)
        self.persist()
        self.refresh()

    def choose_reference(self):
        n = self.reference_box.current()
        if 0 <= n < len(self.reference_order):
            self.state['reference'] = self.entries()[self.reference_order[n]]['path']
            self.persist()
            self.refresh()

    # ------------------------------------------------------------------ preview
    def selected(self, side):
        chosen = self.lists[side].selection()
        if chosen:
            other = self.lists['defect' if side == 'normal' else 'normal']
            other.selection_remove(*other.selection())
            self.preview_index = int(chosen[0])
            self.draw_preview()

    def value_selected(self):
        chosen = self.value_tree.selection()
        if chosen:
            self.preview_index = int(chosen[0])
            self.draw_preview()

    def draw_preview(self):
        c = self.preview
        c.delete('all')
        i = self.preview_index
        if i is None or not 0 <= i < len(self.entries()):
            c.create_text(10, 10, anchor='nw', fill='#9fb3b8', text='이미지를 선택하면 순번 위치를 보여 줍니다.')
            return
        e = self.entries()[i]
        width, height = max(c.winfo_width(), 50), max(c.winfo_height(), 50)
        try:
            with Image.open(e['path']) as source:
                image = ImageOps.exif_transpose(source).convert('RGB')
        except (OSError, ValueError, Image.DecompressionBombError) as exc:
            c.create_text(10, 10, anchor='nw', fill='#ffb199', text=f'열 수 없음 · {exc}')
            return
        scale = min(width / image.width, height / image.height)
        shown = image.resize((max(1, int(image.width * scale)), max(1, int(image.height * scale))))
        draw = ImageDraw.Draw(shown)
        try:
            font = ImageFont.load_default(size=max(12, int(16 * min(1.5, scale * 2))))
        except TypeError:
            font = ImageFont.load_default()
        orders = {it['key']: it['order'] for it in self.items}
        for key, cell in self.values[i].items() if i < len(self.values) else ():
            box = cell.get('box')
            if not box:
                continue
            x, y, w, h = (v * scale for v in box)
            color = '#ffd84d' if cell.get('review') else '#5ff0c8'
            draw.rectangle((x - 2, y - 2, x + w + 2, y + h + 2), outline=color, width=2)
            label = str(orders.get(key, '?'))
            draw.rectangle((x - 2, y - 22, x + 8 + 9 * len(label), y - 2), fill=color)
            draw.text((x + 2, y - 21), label, fill='#102020', font=font)
        self.photo = ImageTk.PhotoImage(shown, master=c)
        c.create_image((width - shown.width) // 2, (height - shown.height) // 2, anchor='nw', image=self.photo)
        c.create_text(6, height - 4, anchor='sw', fill='#e8f2f2',
                      text=f"{gc.SIDE_LABEL[e['side']]} · {Path(e['path']).name}" + (f" · {e.get('error')}" if e.get('status') == 'failed' else ''))

    # ------------------------------------------------------------------ saving
    def save(self):
        try:
            folder, results, conclusion = gc.save_report(self.project, self.entries(), self.items, self.values,
                                                         self.state['names'], self.state['edits'], self.reference,
                                                         self.state.get('deltas', {}),
                                                         self.state.get('design') or 'unconfirmed')
        except (OSError, ValueError) as exc:
            self.status.set(f'저장 실패 · {exc}')
            return None
        self.status.set(f'저장 완료 · {folder.name} (Excel·차트·기록). 통합 보고서에도 이 결론이 들어갑니다.')
        return folder

    def saved_verdicts(self):
        """How many confirmed verdicts (not observation records) this case already has saved."""
        count = 0
        for path in self.project.output_dir('comparison').glob(f'*/{gc.RECORD}'):
            try:
                record = json.loads(path.read_text('utf-8'))
            except (OSError, ValueError):
                continue
            if isinstance(record, dict) and record.get('kind') == 'group' and not record.get('observed_only'):
                count += 1
        return count

    def save_observed(self):
        """‘관찰값만 저장 (판정 없음)’: the values read so far as an observation record — named ‘…_관찰값만’, the
        conclusion sheet opens with the notice, no p · interval · verdict, and the case report marks it so."""
        if not any(r['level'] != 'na' for r in self.results) or self.busy():
            return None
        can_verdict = bool(self.results) and not self.save_block()
        saved_verdict = self.saved_verdicts()
        if (can_verdict or saved_verdict) and not messagebox.askyesno(
                '관찰값만 저장 (판정 없음)',
                ('지금은 확정 판정을 저장할 수 있습니다.' if can_verdict else
                 f'이 사례에는 확정 판정 저장이 이미 {saved_verdict}건 있습니다.')
                + '\n\n‘관찰값만 저장’은 p·신뢰구간·판정 없이 관찰값만 남기는 기록입니다. 확정 판정을 남기려면 '
                  '‘비교 결과 저장 (Excel)’을 쓰세요. 보고서의 대표 결론은 확정 판정이며, 관찰 기록은 그 옆에 '
                  '보조로만 표시됩니다.\n\n그래도 관찰값만 저장할까요?', parent=self.frame):
            self.status.set('관찰값만 저장을 취소했습니다 — 확정 판정은 ‘비교 결과 저장 (Excel)’로 남깁니다.')
            return None
        try:
            folder, _, _ = gc.save_report(self.project, self.entries(), self.items, self.values,
                                          self.state['names'], self.state['edits'], self.reference,
                                          self.state.get('deltas', {}), self.state.get('design') or 'unconfirmed',
                                          observed=True)
        except (OSError, ValueError) as exc:
            self.status.set(f'저장 실패 · {exc}')
            return None
        self.status.set(f'관찰 기록 저장 · {folder.name} — {gc.OBSERVED_NOTE}. '
                        '판정은 독립 단위·Δ를 확인한 뒤 ‘비교 결과 저장 (Excel)’로 남깁니다.')
        return folder

    def close(self):
        self.stop.set()
        if self.poll_timer is not None:
            try:
                self.frame.after_cancel(self.poll_timer)
            except tk.TclError:
                pass
