"""Read beginner guides shipped alongside tool entries."""
import json
import tkinter as tk
from tkinter import ttk

from . import theme


class GuideView(ttk.Frame):
    def __init__(self, parent, on_back):
        super().__init__(parent, padding=(20, 16))
        self.columnconfigure(0, weight=1)
        self.rowconfigure(2, weight=1)
        heading = ttk.Frame(self)
        heading.grid(row=0, column=0, sticky='ew', pady=(0, 12))
        ttk.Label(heading, text='도구 사용법', font=(theme.font_family(self), 18, 'bold')).pack(side='left')
        self.back = ttk.Button(heading, text='작업으로 돌아가기', command=on_back)
        self.back.pack(side='right')
        picker = ttk.Frame(self)
        picker.grid(row=1, column=0, sticky='w', pady=(0, 8))
        ttk.Label(picker, text='안내할 도구').pack(side='left', padx=(0, 9))
        self.current_tool = tk.StringVar(self)
        self.selector = ttk.Menubutton(picker, textvariable=self.current_tool, width=24)
        self.menu = tk.Menu(self.selector, tearoff=False)
        self.selector.configure(menu=self.menu)
        self.selector.pack(side='left')
        page = ttk.Frame(self)
        page.grid(row=2, column=0, sticky='nsew')
        self.body = tk.Text(page, wrap='word', bg=theme.PAPER, fg=theme.INK, padx=12, pady=6,
                            relief='flat', highlightthickness=0, width=30, height=10, cursor='arrow')
        scroll = ttk.Scrollbar(page, command=self.body.yview)
        self.body.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right', fill='y')
        self.body.pack(fill='both', expand=True)
        for key, size, color, above, below, weight in (
            ('title', 16, theme.INK, 5, 6, 'bold'), ('summary', 11, theme.MUTED, 0, 9, 'normal'),
            ('step', 12, theme.RAIL_INK, 10, 3, 'bold'), ('body', 11, theme.INK, 0, 4, 'normal')):
            self.body.tag_configure(key, font=(theme.font_family(self), size, weight), foreground=color,
                                    spacing1=above, spacing2=2, spacing3=below)
        self.body.bind('<Escape>', lambda _: on_back())
        self.selector.bind('<Escape>', lambda _: on_back())

    def select(self, tools, selected):
        self.menu.delete(0, 'end')
        for tool in tools:
            self.menu.add_command(label=tool.title, command=lambda t=tool: self.render(t))
        default = next(iter(tools), None)
        self.render(next((tool for tool in tools if tool.id == selected), default))

    def render(self, tool):
        self.body.configure(state='normal')
        self.body.delete('1.0', 'end')
        def line(value, tag):
            self.body.insert('end', value + '\n', tag)
        self.current_tool.set(tool.title if tool else '등록된 도구 없음')
        if tool:
            line(tool.title, 'title')
            line(tool.description, 'summary')
            try:
                guide = json.loads((tool.entry.parent / 'guide.json').read_text('utf-8'))
                for i, (title, body) in enumerate(guide['steps'], 1):
                    line(f'{i}. {title}', 'step')
                    line(body, 'body')
                for key, title in [('example', '따라 해 보기'), ('tip', '작업 팁')]:
                    line(title, 'step')
                    line(guide[key], 'body')
            except (OSError, ValueError, TypeError, KeyError):
                line('새 분석 건에 원본을 등록한 뒤 왼쪽에서 이 도구를 선택하세요. 이 도구의 상세 사용법은 아직 등록되지 않았습니다.', 'body')
        else:
            line('사용 가능한 분석 도구가 없습니다.', 'body')
        self.body.configure(state='disabled')
        self.body.yview_moveto(0)
