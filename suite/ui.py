from __future__ import annotations
import json
import os
import sqlite3
import threading
import time
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk
from .guides import GuideView
from .panels import Session
from . import theme
from .preview import Preview
from .core import IMAGE_TYPES, Project, discover, inside_installed, inside_program, look_for, open_local, open_problem, project_list, seen_now, start_tool, still_there, user_dir, workspace, write_json
from . import panels
from . import case_results

# 작업방 #306: moments when the window thread was blocked (no click or key could be handled) are written here, on
# this PC only — time, how long, which screen was shown.  No file names or paths.
RESPONSE_LOG = '반응기록.log'
RESPONSE_LOG_LIMIT = 64_000      # bytes; older lines are dropped
STALL = 0.5                      # seconds without the window answering that count as a stall
BEAT = 0.1


def gather(project):
    """The main screen's lists, read without touching the window (runs in the background — #306): on company PCs the
    originals often sit in a network/document-system folder where every existence check can take long."""
    inputs = project.inputs()
    results = project.results()
    present = [look_for(p) for p in inputs]
    seen_now(p for p, ok in zip(inputs, present) if ok)     # all of them count from the end of the look
    return list(inputs), present, list(results)


REPORT_FORMATS=[('Excel',['xlsx']),('PPT (회사 보고서 양식)',['pptx']),('Excel + PPT',['xlsx','pptx'])]


def ask_report_options(parent,case_name,current=None):
    """Ask which report files to make and the purpose line.  Returns (formats, purpose) or None."""
    win=tk.Toplevel(parent)
    win.title('통합 보고서 만들기')
    win.transient(parent)
    win.resizable(False,False)
    body=ttk.Frame(win,padding=18)
    body.pack(fill='both',expand=True)
    ttk.Label(body,text=f'{case_name} · 저장된 결과를 한 파일로 묶습니다.',font=(theme.font_family(win),11,'bold')).pack(anchor='w')
    ttk.Label(body,text='만들 형식',padding=(0,12,0,4)).pack(anchor='w')
    labels=[label for label,_ in REPORT_FORMATS]
    choice=tk.StringVar(win,value=next((label for label,f in REPORT_FORMATS if f==current),labels[0]))
    for label in labels:
        ttk.Radiobutton(body,text=label,value=label,variable=choice).pack(anchor='w',pady=1)
    ttk.Label(body,text='보고 목적 (선택 · PPT 첫 장과 Excel 요약에 표시)',padding=(0,12,0,4)).pack(anchor='w')
    purpose=tk.StringVar(win)
    entry=ttk.Entry(body,textvariable=purpose,width=56)
    entry.pack(anchor='w')
    ttk.Label(body,text='비워 두면 ‘분석 건의 분석 결과를 단계별로 정리해 보고’로 작성합니다.',foreground=theme.MUTED).pack(anchor='w',pady=(4,0))
    result={}
    def ok():
        result['value']=(dict(REPORT_FORMATS)[choice.get()],purpose.get().strip() or None)
        win.destroy()
    buttons=ttk.Frame(body)
    buttons.pack(fill='x',pady=(16,0))
    ttk.Button(buttons,text='취소',command=win.destroy).pack(side='right')
    ttk.Button(buttons,text='만들기',style='Primary.TButton',command=ok).pack(side='right',padx=(0,6))
    win.bind('<Return>',lambda _:ok())
    win.bind('<Escape>',lambda _:win.destroy())
    entry.focus_set()
    win.grab_set()
    parent.wait_window(win)
    return result.get('value')


class Hub:
    def __init__(self,root,root_dir=None):
        self.root=root
        self.store=Path(root_dir or workspace())
        self.store.mkdir(parents=True,exist_ok=True)
        self.projects=[]
        self.project=None
        self.prepared={}  # (case folder, tool id) -> hidden Session started ahead of time (EDS)
        self.tools=[]
        self.running={}
        self.sessions={}
        self.active=None
        self.closing=False
        self.adding=None        # the case whose files are being added in the background
        self.waiting=None       # (tool, file) to open as soon as they are all registered
        self.said=False         # say() has written in the next-step line
        self.close_wait=None    # the window shown while closing waits for them
        self.reading_guide=False
        self.last_view=None
        self.input_rows=[]
        self.result_rows=[]
        self.status=tk.StringVar(value='새 분석 건을 만들거나 기존 건을 선택하세요.')
        self.project_label=tk.StringVar()
        self.tool_info=tk.StringVar()
        root.title('분석 결과 통합 시스템 · 1.9.0')
        width=min(1320,root.winfo_screenwidth()-24)
        height=min(850,root.winfo_screenheight()-80)
        root.geometry(f'{width}x{height}')
        root.minsize(min(1000,width),min(650,height))
        self._widgets()
        self.reload_tools()
        self.reload_projects()
        self.looking=False      # look_for_changes() is under way
        self.look_again=False   # … and was asked for once more meanwhile
        self.look_timer=None
        self.poll_timer=root.after(1500,self._poll)
        self.last_input=time.monotonic()
        self.warmup_deadline=0
        for event in ('<ButtonPress>','<KeyPress>','<MouseWheel>'):
            root.bind_all(event,self.user_input,add='+')
        self.beat_last=time.monotonic()
        self.beat_timer=root.after(int(BEAT*1000),self._beat)
        self.warmup_timer=root.after(600,self.start_warmup)  # load the tools' libraries while the main screen is shown
        root.protocol("WM_DELETE_WINDOW",self.request_close)
        panels.NAVIGATOR=self.open_in_tool
        self.report_choice=['xlsx']

    def _widgets(self):
        theme.apply(self.root)
        left=tk.Frame(self.root,bg=theme.RAIL,width=220,padx=12,pady=16,highlightbackground=theme.LINE,highlightthickness=1)
        left.pack(side='left',fill='y')
        left.pack_propagate(False)
        brand=tk.Frame(left,bg=theme.RAIL)
        brand.pack(fill='x',pady=(0,25))
        theme.mark(brand, rail=True).pack(side='left')
        tk.Label(brand,text='분석 워크스페이스',bg=theme.RAIL,fg=theme.RAIL_INK,
                 font=(theme.font_family(self.root),12,'bold')).pack(side='left',padx=6)
        self.home_button=ttk.Button(left,text='진행 현황 · 결과',command=self.show_overview)
        self.home_button.pack(fill='x',pady=(0,16))
        tk.Label(left,text='분석 도구\n필요한 도구만 골라 쓰세요',bg=theme.RAIL,fg=theme.RAIL_MUTED,justify='left',font=(theme.font_family(self.root),9)).pack(anchor='w',padx=8,pady=(0,6))
        self.tool_tree=ttk.Treeview(left,show='tree',style='Rail.Treeview',height=5,selectmode='browse')
        self.tool_tree.column('#0',width=176,minwidth=80)
        self.tool_tree.tag_configure('group',foreground=theme.FAINT,font=(theme.font_family(self.root),9,'bold'))
        self.tool_tree.tag_configure('done',foreground=theme.GREEN)
        scroll=ttk.Scrollbar(left,orient='vertical',command=self.tool_tree.yview)
        def scroll_tools(first,last):
            if float(first)>0 or float(last)<1:
                scroll.place(relx=1,y=self.tool_tree.winfo_y(),anchor='ne',height=self.tool_tree.winfo_height())
            else:
                scroll.place_forget()
            scroll.set(first,last)
        self.tool_tree.configure(yscrollcommand=scroll_tools)
        self.tool_tree.pack(fill='both',expand=True)
        shell=ttk.Frame(self.root,padding=(20,14),style='Page.TFrame')
        shell.pack(fill='both',expand=True)
        bar=tk.Frame(shell,bg=theme.PAPER,padx=12,pady=8,highlightbackground=theme.LINE,highlightthickness=1)
        bar.pack(fill='x',pady=(0,12))
        tk.Label(bar,text='분석 건',bg=theme.PAPER,fg=theme.MUTED).pack(side='left',padx=(0,8))
        self.combo=ttk.Combobox(bar,state='readonly',width=24)
        self.combo.pack(side='left',fill='x',expand=True)
        self.combo.bind('<<ComboboxSelected>>',lambda _:self.select_project(self.combo.current()))
        ttk.Button(bar,text='새 분석 건',style='Primary.TButton',command=lambda:self.guard(self.new_project)).pack(side='left',padx=6)
        ttk.Button(bar,text='보관 폴더 변경',command=lambda:self.guard(self.change_store)).pack(side='left')
        self.help_button=ttk.Button(bar,text='사용법',command=self.show_guide)
        self.help_button.pack(side='left',padx=(6,0))
        self.reset_button=ttk.Button(bar,text='작업 화면 초기화',command=lambda:self.guard(self.reset_tools))
        self.reset_button.pack(side='left',padx=(6,0))
        # 149-3: where the work is kept — this PC and this Windows user, never inside the program file people pass on
        self.store_text=tk.StringVar(self.root)
        self.store_label=ttk.Label(shell,textvariable=self.store_text,style='Page.TLabel',justify='left')
        self.store_label.pack(fill='x',pady=(0,8))
        # 피클 #299: what to do comes last in the warning, so it wraps to the window instead of being cut off
        self.store_label.bind('<Configure>',lambda e:self.store_label.configure(wraplength=max(1,e.width-4)))
        self.show_store()
        self.deck=ttk.Frame(shell,style='Page.TFrame')
        self.deck.pack(fill='both',expand=True)
        self.deck.rowconfigure(0,weight=1)
        self.deck.columnconfigure(0,weight=1)
        self.overview=right=ttk.Frame(self.deck,style='Page.TFrame')
        self.guide=GuideView(self.deck,self.return_from_guide)
        right.grid(row=0,column=0,sticky='nsew')
        self.tool_tree.bind('<<TreeviewSelect>>',lambda _:self.guard(self.choose_tool))
        self.tool_tree.bind('<ButtonRelease-1>', self.pick_row)
        tk.Label(left,textvariable=self.tool_info,wraplength=175,justify='left',anchor='w',bg=theme.RAIL,fg=theme.RAIL_MUTED).pack(fill='x',pady=(12,7))
        self.launch_button=ttk.Button(left,text='현재 도구 닫기',command=lambda:self.guard(self.tool_action))
        self.launch_button.pack(fill='x',pady=3)
        family=theme.font_family(self.root)
        head=tk.Frame(right,bg=theme.BG)
        head.pack(fill='x',pady=(0,6))
        tk.Label(head,textvariable=self.project_label,bg=theme.BG,fg=theme.INK,
                 font=(family,17,'bold')).pack(side='left')
        self.report_button=ttk.Button(head,text='통합 보고서 만들기',style='Primary.TButton',
                                      command=lambda:self.guard(self.make_report))
        self.report_button.pack(side='right')
        self.folder_button=ttk.Button(head,text='결과 폴더 열기',command=lambda:self.guard(self.open_results_folder))
        self.folder_button.pack(side='right',padx=(0,6))
        self.metrics=[tk.StringVar(value='0') for _ in range(3)]
        self.counts=tk.StringVar()
        tk.Label(right,textvariable=self.counts,bg=theme.BG,fg=theme.MUTED,anchor='w').pack(fill='x')
        self.next_text=tk.StringVar()
        tk.Label(right,textvariable=self.next_text,bg=theme.BLUE_SOFT,fg=theme.BLUE_INK,anchor='w',justify='left',
                 padx=14,pady=10,font=(family,10,'bold'),wraplength=900).pack(fill='x',pady=(6,8))
        self.step_cards={}
        grid=tk.Frame(right,bg=theme.BG)
        grid.pack(fill='x',pady=(0,8))
        for i,(group,tool_id) in enumerate(case_results.STEPS):
            card=tk.Frame(grid,bg=theme.PAPER,highlightbackground=theme.LINE,highlightthickness=1,
                          padx=14,pady=10,cursor='hand2')
            card.grid(row=i//3,column=i%3,sticky='nsew',padx=(0,6 if i%3<2 else 0),pady=(0,6))
            grid.columnconfigure(i%3,weight=1,uniform='step')
            step=tk.Label(card,text=group,bg=theme.PAPER,fg=theme.FAINT,anchor='w',font=(family,9,'bold'))
            step.pack(fill='x')
            title=tk.Label(card,text=tool_id,bg=theme.PAPER,fg=theme.INK,anchor='w',font=(family,11,'bold'))
            title.pack(fill='x')
            state=tk.Label(card,text='',bg=theme.PAPER,fg=theme.MUTED,anchor='w',justify='left',wraplength=250)
            state.pack(fill='x',pady=(3,0))
            for widget in (card,step,title,state):
                widget.bind('<Button-1>',lambda _e,t=tool_id:self.guard(lambda:self.open_in_tool(t)))
            self.step_cards[tool_id]=(card,title,state)
        ttk.Label(shell,textvariable=self.status,style='Page.TLabel').pack(side='bottom',before=self.deck,anchor='w',fill='x',pady=(5,0))
        self.tabs=ttk.Notebook(right)
        self.tabs.pack(fill='both',expand=True)
        self.inputs_tab=ttk.Frame(self.tabs,padding=8)
        self.results_tab=ttk.Frame(self.tabs,padding=8)
        self.tabs.add(self.inputs_tab,text='원본 파일')
        self.tabs.add(self.results_tab,text='분석 결과')
        side=ttk.Frame(self.inputs_tab)
        side.pack(side='right',fill='y',padx=(8,0))
        self.preview=Preview(side,histogram=False)
        self.preview.panel.pack(fill='both',expand=True)
        self.input_tree=self.table(self.inputs_tab,[('파일명',185),('상태',68),('원본 경로',235)])
        self.result_tree=self.table(self.results_tab,[('결과 파일',180),('분석 도구',110),('저장 시각',125)])
        self.input_tree.bind('<<TreeviewSelect>>',self.show_selection)
        self.result_tree.bind('<Double-1>',lambda _:self.guard(self.open_result))
        self.buttons=[]
        for parent,items in [(self.inputs_tab,[('파일 추가',self.add_files),('이미지 폴더 추가',self.add_folder),('목록에서 제외',self.remove_inputs)]),
                             (self.results_tab,[('결과 열기',self.open_result),('결과 폴더 열기',self.open_results_folder),('결과 목록(HTML) 저장',self.save_index)])]:
            row=ttk.Frame(parent)
            row.pack(side='bottom',before=parent.winfo_children()[0],fill='x',pady=(8,0))
            for label,command in items:
                button=ttk.Button(row,text=label,command=lambda f=command:self.guard(f))
                button.pack(side='left',padx=(0,4))
                self.buttons.append(button)

    @staticmethod
    def table(parent,columns):
        panel=ttk.Frame(parent)
        panel.pack(fill='both',expand=True)
        tree=ttk.Treeview(panel,columns=[c[0] for c in columns],show='headings',height=10)
        for name,width in columns:
            tree.heading(name,text=name)
            tree.column(name,width=width,minwidth=55)
        y=ttk.Scrollbar(panel,orient='vertical',command=tree.yview)
        x=ttk.Scrollbar(panel,orient='horizontal',command=tree.xview)
        tree.configure(yscrollcommand=y.set,xscrollcommand=x.set)
        tree.grid(row=0,column=0,sticky='nsew')
        y.grid(row=0,column=1,sticky='ns')
        x.grid(row=1,column=0,sticky='ew')
        panel.columnconfigure(0,weight=1)
        panel.rowconfigure(0,weight=1)
        return tree

    def guard(self,fn):
        try:
            return fn()
        except (ValueError,OSError,sqlite3.Error,RuntimeError) as exc:
            self.status.set(str(exc).split('\n')[0])  # one line here, all of it in the message
            messagebox.showerror('분석 결과 통합 시스템',str(exc),parent=self.root)

    def reload_tools(self):
        previous=self.tool_tree.selection()
        self.tools,errors=discover()
        self.tool_tree.delete(*self.tool_tree.get_children())
        steps=dict((tool,group) for group,tool in case_results.STEPS)
        order={tool:i for i,(_,tool) in enumerate(case_results.STEPS)}
        groups=[]
        for tool in sorted((t for t in self.tools if not t.hidden),key=lambda t:(order.get(t.id,99),t.order,t.title)):
            group=steps.get(tool.id,'기타')
            if group not in groups:
                groups.append(group)
                self.tool_tree.insert('','end',iid='group:'+group,text=group,open=True,tags=('group',))
            self.tool_tree.insert('group:'+group,'end',iid=tool.id,text='   '+tool.title)
        if previous and self.tool_tree.exists(previous[0]):
            self.tool_tree.selection_set(previous[0])
        self.tool_description()
        titles={t.id:t.title for t in self.tools}
        for tool_id,(_,title,_) in self.step_cards.items():
            title.configure(text=titles.get(tool_id,tool_id))
        self.status.set('사용할 도구를 왼쪽에서 고르거나 아래 단계 카드를 누르세요.' if not errors else '등록 오류 · '+' / '.join(errors))
        self.last_view=None

    def update_progress(self):
        """Refresh the step cards, menu check marks and the next-step hint."""
        if not self.project:
            self.next_text.set('왼쪽 위 ‘새 분석 건’으로 시료 또는 분석 건을 만들어 시작하세요.')
            for tool_id,(card,title,state) in self.step_cards.items():
                state.configure(text='',fg=theme.MUTED)
            return
        try:
            with case_results.for_screen([p for p,ok in zip(*self.last_view[:2]) if ok] if self.last_view else None):
                status=case_results.case_status(self.project)
                following=case_results.next_step(self.project,status)
        except Exception as exc:
            self.status.set(f'진행 현황을 읽지 못했습니다 · {exc}')
            return
        done=0
        for tool_id,(card,title,state) in self.step_cards.items():
            st=status.get(tool_id,{})
            if st.get('done'):
                done+=1
                state.configure(text='✓ 완료 · '+st.get('summary',''),fg=theme.GREEN_INK)
                card.configure(highlightbackground='#9fcf97')
            else:
                state.configure(text='미진행 · 필요할 때만 사용',fg=theme.MUTED)
                card.configure(highlightbackground=theme.LINE)
        titles={t.id:t.title for t in self.tools}
        for tool_id in titles:
            if self.tool_tree.exists(tool_id):
                ok=status.get(tool_id,{}).get('done')
                self.tool_tree.item(tool_id,text=('✓ ' if ok else '   ')+titles[tool_id],tags=('done',) if ok else ())
        self.metrics[2].set(f'{done}/{len(self.step_cards)}')
        old_note=status.get('statistics_tool',{}).get('summary','') if status.get('statistics_tool',{}).get('done') else ''  # 단계 8: 도구는 없고 옛 기록 ‘있음’만
        self.counts.set(f'원본 {self.metrics[0].get()}개 · 저장 결과 {self.metrics[1].get()}개 · 완료 단계 {done}/{len(self.step_cards)}'
                        +(f' · {old_note}' if old_note else ''))
        self.next_text.set('다음 할 일 · '+following)
        self.report_button.configure(state='normal' if done else 'disabled')

    def make_report(self):
        if not self.project or self.hold('통합 보고서'):
            return
        options=ask_report_options(self.root,self.project.name,self.report_choice)
        if not options:
            return
        formats,purpose=options
        self.report_choice=formats
        self.status.set('통합 보고서를 만드는 중입니다…')
        self.root.update_idletasks()
        titles={t.id:t.title for t in self.tools}
        paths=[]
        if 'xlsx' in formats:
            paths.append(case_results.build_report(self.project,titles,purpose=purpose))
        if 'pptx' in formats:
            from .case_pptx import build_pptx
            paths.append(build_pptx(self.project,titles,purpose=purpose))
        self.last_view=None
        self.refresh()
        names='\n'.join(p.name for p in paths)
        self.status.set('통합 보고서 저장 · '+' / '.join(p.name for p in paths))
        if messagebox.askyesno('통합 보고서',f'통합 보고서를 저장했습니다.\n\n{names}\n\n지금 열어 볼까요?',parent=self.root):
            for path in paths:
                open_local(path)

    def open_in_tool(self,tool_id,path=None):
        """Switch the work area to a tool; optionally open one file there."""
        if not self.project or not self.tool_tree.exists(tool_id):
            return
        self.tool_tree.selection_set(tool_id)
        self.tool_tree.see(tool_id)
        self.choose_tool()
        if self.waiting and path is not None:
            self.waiting=(self.waiting[0],path)
        if path is not None and self.active and self.active.tool.id==tool_id and hasattr(self.active.app,'open_path'):
            self.active.app.open_path(path)

    def selected_tool(self):
        selected=self.tool_tree.selection()
        return next((t for t in self.tools if selected and t.id==selected[0]),None)

    def tool_description(self):
        t=self.selected_tool()
        self.tool_info.set(t.description if t else '')

    def reload_projects(self,preferred=None):
        self.projects,errors=project_list(self.store)
        names=[p.name for p in self.projects]
        self.combo.configure(values=[n if names.count(n)==1 else n+' · '+p.id[:6] for n,p in zip(names,self.projects)])
        idx=next((i for i,p in enumerate(self.projects) if p.id==preferred),0)
        self.select_project(idx if self.projects else -1)
        if errors:
            self.status.set('열지 못한 분석 건 · '+' / '.join(errors))

    def select_project(self,idx):
        self.show_overview()
        self.project=self.projects[idx] if 0<=idx<len(self.projects) else None
        if self.project:
            self.combo.current(idx)
        else:
            self.combo.set('')
        for button in [self.home_button,self.reset_button,self.folder_button,*self.buttons]:
            button.configure(state='normal' if self.project else 'disabled')
        if not self.project:
            self.report_button.configure(state='disabled')
            self.update_progress()
        self.last_view=None
        self.refresh()
        self.status.set(f'저장 위치 · {self.project.folder if self.project else self.store}')
        self.drop_prepared(self.project.folder if self.project else None)
        if self.project:
            self.schedule_prepare()

    def new_project(self):
        name=simpledialog.askstring('새 분석 건','시료명 또는 분석 건 이름',parent=self.root)
        if name:
            project=Project.create(self.store,name)
            self.reload_projects(project.id)

    def show_store(self):
        if inside_installed(self.store):
            self.store_text.set(f'작업 폴더 · {self.store}\n주의: 프로그램 폴더 안(이전 버전 포함): 저장한 작업은 그대로 있습니다. 이 폴더의 '
                                '분석 건 폴더들을 문서 폴더 등으로 복사한 뒤 [보관 폴더 변경]으로 그 폴더를 고르세요')
            self.store_label.configure(foreground=theme.RED)
        elif inside_program(self.store):
            self.store_text.set(f'작업 폴더 · {self.store}\n주의: 프로그램 폴더 안: 새 버전으로 바꾸면 사라지고, 폴더째 공유하면 '
                                '작업도 함께 넘어갑니다 — [보관 폴더 변경]으로 문서 폴더 등으로 옮기세요')
            self.store_label.configure(foreground=theme.RED)
        else:
            self.store_text.set(f'작업 폴더 · {self.store} (이 PC·이 Windows 사용자에게만 저장 · 프로그램 파일에는 들어가지 않음)')
            self.store_label.configure(foreground=theme.MUTED)

    def change_store(self):
        target=filedialog.askdirectory(title='분석 건을 보관할 상위 폴더',parent=self.root,
                                       initialdir=str(Path.home()/'Documents' if inside_installed(self.store) else self.store))
        if target:
            if inside_installed(target):
                messagebox.showwarning(
                    '보관 폴더 확인',
                    f'이 폴더에는 작업을 보관할 수 없습니다.\n{Path(target)}\n\n'
                    '프로그램이 설치되는 자리(이전 버전 포함)라서 새 버전으로 바뀌면 정리되는 곳입니다.\n'
                    '문서 폴더처럼 프로그램 밖의 폴더를 골라 주세요. 보관 폴더는 바꾸지 않았습니다.\n\n'
                    '이 안에 이미 저장한 분석 건이 있으면, 분석 건 폴더를 문서 폴더로 복사한 뒤 그 폴더를 고르면 됩니다.',
                    parent=self.root)
                return
            if inside_program(target) and not messagebox.askyesno(
                    '보관 폴더 확인',
                    f'고른 폴더가 프로그램 폴더 안입니다.\n{Path(target)}\n\n'
                    '새 버전으로 바꾸거나 프로그램 폴더를 지우면 작업도 함께 사라지고, 프로그램 폴더째 다른 사람에게 '
                    '공유하면 작업 파일도 함께 넘어갑니다.\n문서 폴더처럼 프로그램 밖의 폴더를 권장합니다.\n\n'
                    '그래도 이 폴더를 쓸까요?',icon='warning',default='no',parent=self.root):
                return
            self.store=Path(target).resolve()
            write_json(user_dir()/'settings.json',{'workspace':str(self.store)})
            self.show_store()
            self.reload_projects()

    def add_files(self):
        files=filedialog.askopenfilenames(title='분석에 사용할 원본 파일',parent=self.root)
        if files:
            self.add_in_background(lambda:files)

    def add_folder(self):
        directory=filedialog.askdirectory(title='이미지 폴더 선택 (하위 폴더 포함)',parent=self.root)
        if directory:
            self.add_in_background(lambda:[p for p in Path(directory).rglob('*') if p.suffix.lower() in IMAGE_TYPES])

    def add_in_background(self,find):
        """Files chosen in a dialog: found and registered off the window's thread (작업방 #315) — a folder of 24 pictures in a
        slow place froze the window for 5 s."""
        if self.adding:
            self.status.set('앞서 고른 파일을 추가하는 중입니다. 끝난 뒤 다시 누르세요.')
            return
        project,result=self.project,[]
        self.adding=project
        self.add_stopped=stopped=threading.Event()
        self.status.set('원본 파일을 추가하는 중…')
        def work():             # files and the case's database only: no Tk here
            try:
                result.append(project.add_inputs(find(),stopped))
            except Exception as exc:
                result.append(exc)
        def done():
            if thread.is_alive():
                self.add_timer=self.root.after(30,done)
                return
            here=self.adding_here()
            self.adding=self.add_timer=None
            self.added(project,here,result[0])
        thread=threading.Thread(target=work,name='case-add',daemon=True)
        thread.start()
        self.add_timer=self.root.after(30,done)

    def adding_here(self):
        """Are files being added to the case on the screen?  By folder: the list of cases may have been read again."""
        return bool(self.adding and self.project and self.adding.folder==self.project.folder)

    def added(self,project,here,result):
        """The files are registered, or could not be: say so, then do what waited for it (작업방 #326)."""
        if self.closing:
            return
        waiting=self.waiting
        self.stop_waiting()
        if isinstance(result,Exception):
            self.end_close_wait()       # not closed: the user can choose the files again
            if waiting and here:
                self.tool_tree.selection_remove(*self.tool_tree.selection())
            text=f'「{project.name}」에 원본 파일을 추가하지 못했습니다.'
            self.status.set(f'{text} {result}'.split('\n')[0])
            messagebox.showerror('원본 파일 추가',f'{text}\n\n{result}',parent=self.root)
            return
        text=f'원본 파일 {result}개 추가 · 같은 경로는 한 번만 등록됩니다.'
        if not here:
            text=f'「{project.name}」 · {text}'
        elif self.active is None:
            self.refresh_soon()
        self.status.set(text)
        if self.close_wait:
            self.close_text.set(f'{text}\n프로그램을 닫습니다.')
            for button in self.close_buttons:
                button.configure(state='disabled')
            self.close_timer=self.root.after(800,self.close_now)
        elif waiting and here:
            self.guard(lambda:self.open_waiting(*waiting,result))

    def open_waiting(self,tool,path,count):
        self.choose_tool(tool)
        if self.active and self.active.tool.id==tool.id:
            self.status.set(f'{self.project.name} · {tool.title} · 원본 파일 {count}개 추가')
            if path is not None and hasattr(self.active.app,'open_path'):
                self.active.app.open_path(path)

    def hold(self,name):
        """True while this case's files are still being added: what reads its list of originals would miss them."""
        if not self.adding_here():
            return False
        self.say(f'원본 파일을 추가하는 중입니다. 끝난 뒤 {name} 단추를 다시 누르세요.')
        return True

    def say(self,text):
        self.status.set(text)
        self.next_text.set(text)
        self.said=True

    def stop_waiting(self):
        self.waiting=None
        if self.said:
            self.said=False
            self.update_progress()      # the next-step line again, where say() had written

    def add_paths(self,paths):
        count=self.project.add_inputs(paths)
        self.refresh_soon()
        self.status.set(f'원본 파일 {count}개 추가 · 같은 경로는 한 번만 등록됩니다.')

    def remove_inputs(self):
        paths=[self.input_rows[int(i)] for i in self.input_tree.selection()]
        if paths:
            self.project.remove_inputs(paths)
            self.refresh_soon()
            self.status.set(f'분석 건에서 {len(paths)}개 제외 · 원본 파일은 해당 위치에 보관되어 있습니다.')

    def refresh_soon(self):
        """Draw the lists at once with what is already known about the files shown before, and look at them again in the
        background (작업방 #306): with 24 originals in a slow folder, adding one file froze the window for over a second
        because every other original was looked for again first."""
        if self.last_view is None:
            self.refresh()
            return
        known=dict(zip(*self.last_view[:2]))
        inputs=self.project.inputs()
        self.refresh((inputs,[known[p] if p in known else still_there(p) for p in inputs],self.project.results()))
        self.look_for_changes()

    def refresh(self,view=None):
        selected=[self.input_rows[int(i)] for i in self.input_tree.selection() if int(i)<len(self.input_rows)] if self.last_view else []
        if view is None:
            view=gather(self.project) if self.project else ([],[],[])
        self.input_rows,present,self.result_rows=list(view[0]),list(view[1]),list(view[2])
        if view==self.last_view:
            self.show_selection()
            return
        self.last_view=view
        self.project_label.set(self.project.name if self.project else '분석 건을 만들어 시작하세요')
        self.tabs.tab(0,text=f'원본 파일 ({len(self.input_rows)})')
        self.tabs.tab(1,text=f'분석 결과 ({len(self.result_rows)})')
        labels={t.id:t.title for t in self.tools}
        labels[case_results.REPORT_TOOL]='통합 보고서'
        labels.setdefault('statistics_tool','측정 데이터 분석 (이전 기록)')  # 단계 8: 도구는 없고 옛 기록만
        labels.setdefault('runtat','Run · TAT 현황 (이전 기록)')  # 별도 프로그램으로 나감: 분석 건에 저장했던 파일만
        for tree in (self.input_tree,self.result_tree):
            tree.delete(*tree.get_children())
        for n,(p,ok) in enumerate(zip(self.input_rows,present)):
            self.input_tree.insert('','end',iid=str(n),values=(p.name,'등록됨' if ok else '경로 확인',str(p)))
        if selected:
            self.input_tree.selection_set([str(i) for i,p in enumerate(self.input_rows) if p in selected])
        for n,(p,tool,stamp) in enumerate(self.result_rows):
            when=datetime.fromtimestamp(stamp).strftime('%Y-%m-%d %H:%M') if stamp else '경로 확인'
            self.result_tree.insert('','end',iid=str(n),values=(p.name,labels.get(tool,tool),when))

        self.metrics[0].set(str(len(self.input_rows)))
        self.metrics[1].set(str(len(self.result_rows)))
        self.update_progress()
        self.show_selection()

    def show_selection(self,event=None):
        selected=self.input_tree.selection()
        path=self.input_rows[int(selected[0])] if selected else None
        if not selected:
            path=next((p for p in self.input_rows if p.suffix.lower() in IMAGE_TYPES),None)
        if path and path.suffix.lower() in IMAGE_TYPES:
            self.preview.show(path)
        else:
            self.preview.show(None,path)

    def open_result(self):
        selected=self.result_tree.selection()
        if selected:
            open_local(self.result_rows[int(selected[0])][0])

    def save_index(self):
        if self.hold('결과 목록(HTML) 저장'):
            return
        from .report import write_index
        path=write_index(self.project,{t.id:t.title for t in self.tools})
        self.status.set(f'통합 결과 목록 저장 · {path}')
        open_local(path)

    def open_results_folder(self):
        open_local(self.project.folder/'results')

    def show_guide(self):
        self.reading_guide=True
        self.forget_waiting()
        if self.active:
            self.active.hide()
        self.overview.grid_remove()
        # the guide of the tool in use — also one kept off the menu while it is open (its old records)
        tool=self.active.tool if self.active else self.selected_tool()
        shown=[t for t in self.tools if not t.hidden or (tool and t.id==tool.id)]
        self.guide.select(shown,tool.id if tool else None)
        self.guide.grid(row=0,column=0,sticky='nsew')
        self.guide.tkraise()
        self.guide.selector.focus_set()

    def hide_guide(self):
        if self.reading_guide:
            self.guide.grid_remove()
            self.reading_guide=False

    def return_from_guide(self):
        self.hide_guide()
        if self.project and self.selected_tool():
            self.guard(self.choose_tool)
        else:
            self.show_overview()

    def reset_tools(self):
        project=self.project
        if project is None:
            return
        sessions=[s for (folder,_),s in self.sessions.items() if folder==project.folder]
        def busy_names():
            names=[s.tool.title for s in sessions if s.busy()]
            names.extend(title for (case,_),(child,_,title,_) in self.running.items()
                         if case==project.id and child.poll() is None)
            if self.adding and self.adding.folder==project.folder:
                names.append('원본 파일 추가')
            return names
        names=busy_names()
        if names:
            self.status.set('초기화 대기 · '+', '.join(names)+' 작업을 완료하거나 종료한 뒤 다시 누르세요.')
            return
        prompt=(f'「{project.name}」의 작업을 처음 상태로 초기화할까요?\n\n'
                '· 메인 화면의 원본 파일 목록, 분석 결과 이력, 미리보기를 비웁니다.\n'
                '· 모든 도구의 입력·진행 내용과 EDS 분석·비교 이력을 비우고 옵션을 기본값으로 되돌립니다.\n\n'
                '원본 파일 자체는 지우지 않습니다. 저장했던 결과 파일과 EDS 이력은 분석 건 폴더의\n'
                '‘초기화 전 보관’에 옮겨 두므로 필요하면 다시 꺼낼 수 있습니다.\n'
                'EDS 자재 기준과 다른 분석 건은 그대로입니다.')
        if not messagebox.askyesno('현재 분석 건 · 작업 화면 초기화',prompt,parent=self.root,default='no'):
            return
        if self.project is not project:
            return
        names=busy_names()
        for session in sessions:
            ready=getattr(session.app,'ready_to_reset',None)
            if ready and not ready():
                names.append(session.tool.title)
        if names:
            self.status.set('초기화 대기 · '+', '.join(names)+' 작업을 완료한 뒤 다시 누르세요.')
            return
        self.show_overview()
        for session in sessions:
            session.close(remember=False)
            del self.sessions[(project.folder,session.tool.id)]
        for key in [k for k in self.prepared if k[0]==project.folder]:
            self.prepared.pop(key).close(remember=False)
        for key in [k for k,(child,*_) in self.running.items() if k[0]==project.id and child.poll() is not None]:
            del self.running[key]
        try:
            backup=project.reset_work()
        except (OSError,sqlite3.Error) as exc:
            messagebox.showerror('작업 화면 초기화',f'일부를 초기화하지 못했습니다. 결과 파일이 열려 있으면 닫고 다시 누르세요.\n\n{exc}',parent=self.root)
            backup=None
        self.last_view=None
        self.refresh()
        self.show_overview()
        self.schedule_prepare(3000)
        self.status.set(f'{project.name} · 작업 화면을 처음 상태로 초기화했습니다.'
                        +(f' 이전 결과는 ‘{backup.parent.name}/{backup.name}’에 보관했습니다.' if backup else ''))

    def forget_waiting(self):
        """The user went somewhere else meanwhile: the tool does not open by itself any more."""
        if self.waiting:
            self.stop_waiting()
            self.status.set('원본 파일을 추가하는 중…')

    def show_overview(self):
        self.forget_waiting()
        self.hide_guide()
        if self.active:
            self.active.hide()
            self.active=None
        self.tool_tree.selection_remove(*self.tool_tree.selection())
        self.overview.grid()
        self.overview.tkraise()
        self.tool_info.set('')
        self.launch_button.configure(text='현재 도구 닫기',state='disabled')
        if self.project:
            self.refresh_soon()

    def pick_row(self,event):
        row=self.tool_tree.identify_row(event.y)
        if row.startswith('group:'):
            return
        if self.reading_guide and self.project and row and self.tool_tree.selection()==(row,):
            self.guard(self.choose_tool)
        elif self.project and row and self.tool_tree.selection()!=(row,):
            self.tool_tree.selection_set(row)

    def choose_tool(self,tool=None):
        """Open the tool chosen in the menu — or the one given (a tool kept off the menu, e.g. for its old records)."""
        if tool is None:
            selected=self.tool_tree.selection()
            if selected and selected[0].startswith('group:'):
                self.tool_tree.selection_remove(selected[0])
                return
            tool=self.selected_tool()
            self.tool_description()
        if not tool:
            return
        if not self.project:
            self.status.set('먼저 새 분석 건을 만들거나 기존 분석 건을 선택하세요.')
            if self.tool_tree.exists(tool.id):
                self.tool_tree.selection_remove(tool.id)
            return
        self.hide_guide()
        if tool.panel_entry and self.adding_here():
            # 작업방 #326: opened now, it would show the list without the files still being added
            if self.active:
                self.active.hide()
                self.active=None
            self.overview.grid()
            self.overview.tkraise()
            if not self.waiting or self.waiting[0].id!=tool.id:
                self.waiting=(tool,None)
            self.say(f'원본 파일을 추가하는 중입니다. 끝나면 ‘{tool.title}’ 화면이 저절로 열립니다.')
            return
        if not tool.panel_entry:
            if self.active:
                self.active.hide()
                self.active=None
            self.overview.grid()
            self.overview.tkraise()
            self.launch_button.configure(text='외부 도구 실행',state='normal')
            return
        key=(self.project.folder,tool.id)
        session=self.sessions.get(key) or self.prepared.pop(key,None)
        if session is not None:
            self.sessions[key]=session
        if session is None:
            self.status.set(f'{self.project.name} · {tool.title} 여는 중…')
            self.root.update_idletasks()  # show the message before the tool is built
            try:
                session=Session(self.deck,self.project,tool)
            except Exception as exc:
                self.show_overview()
                raise RuntimeError(f'{tool.title} 작업 화면을 열 수 없습니다. {open_problem(tool,exc)}') from exc
            self.sessions[key]=session
        if self.active and self.active is not session:
            self.active.hide()
        self.overview.grid_remove()
        self.active=session
        session.show()
        self.launch_button.configure(text='현재 도구 닫기',state='normal')
        self.status.set(f'{self.project.name} · {tool.title}')

    def tool_action(self):
        if self.active:
            session=self.active
            if session.busy():
                self.status.set('작업 진행 중 · 완료 후 닫거나 도구에서 취소할 수 있습니다.')
                return
            if messagebox.askyesno('작업 닫기','이 도구의 저장하지 않은 입력을 닫을까요?',parent=self.root) and session.may_close():
                self.show_overview()
                self.sessions.pop((session.project.folder,session.tool.id))
                session.close()
        else:
            self.launch_selected()

    def launch_selected(self):
        tool=self.selected_tool()
        if not tool or not self.project:
            return
        if tool.panel_entry:
            self.choose_tool()
            return
        if self.hold('외부 도구 실행'):
            return
        key=(self.project.id,tool.id)
        running=self.running.get(key)
        if running and running[0].poll() is None:
            return
        process,context=start_tool(tool,self.project)
        self.running[key]=(process,context,tool.title,self.project.name)
        self.status.set(f'{self.project.name} · {tool.title} 실행 요청')

    def request_close(self):
        if self.closing:
            return
        if self.close_wait:
            self.close_wait.lift()
            return
        if self.sessions and not messagebox.askyesno('통합 프로그램 종료','열린 도구와 저장하지 않은 입력을 닫고 종료할까요?',parent=self.root):
            return
        if not all(session.may_close() for session in self.sessions.values()):
            return
        if self.adding:
            self.wait_to_close()
            return
        self.close_now()

    def wait_to_close(self):
        """Files are still being added: the program closes when they are registered, or without them if the user says so
        (작업방 #326: closing at once lost them without a word)."""
        if self.root.state()=='iconic':
            self.root.deiconify()       # closed from the taskbar: the question would stay hidden with the main window
        self.close_wait=win=tk.Toplevel(self.root)
        win.title('원본 파일을 추가하는 중')
        win.transient(self.root)
        win.resizable(False,False)
        body=ttk.Frame(win,padding=18)
        body.pack(fill='both',expand=True)
        self.close_text=tk.StringVar(win,value=f'「{self.adding.name}」에 원본 파일을 추가하고 있습니다.\n끝나면 프로그램이 저절로 닫힙니다.')
        ttk.Label(body,textvariable=self.close_text,justify='left',wraplength=460).pack(anchor='w')
        row=ttk.Frame(body)
        row.pack(fill='x',pady=(16,0))
        stay=ttk.Button(row,text='닫지 않고 계속 쓰기',command=self.end_close_wait)
        stay.pack(side='right')
        drop=ttk.Button(row,text='추가를 취소하고 닫기',command=self.close_without_adding)
        drop.pack(side='right',padx=(0,6))
        self.close_buttons=[stay,drop]
        win.protocol('WM_DELETE_WINDOW',lambda:stay.invoke())
        win.geometry(f'+{self.root.winfo_rootx()+self.root.winfo_width()//3}+{self.root.winfo_rooty()+self.root.winfo_height()//3}')
        try:
            win.wait_visibility()
            win.grab_set()
            stay.focus_set()
        except tk.TclError:
            pass        # the addition ended in this very moment and the window is gone again

    def end_close_wait(self):
        if self.close_wait:
            self.close_wait.destroy()
            self.close_wait=None

    def close_without_adding(self):
        self.add_stopped.set()
        self.close_now()

    def close_now(self):
        self.end_close_wait()
        self.closing=True
        for session in self.sessions.values():
            if session.busy() and hasattr(session.app, 'cancel_event'):
                session.app.cancel_event.set()
        self.finish_close()

    def finish_close(self):
        if any(s.busy() for s in self.sessions.values()):
            self.status.set('진행 중인 작업을 정리하고 있습니다.')
            self.root.after(150,self.finish_close)
            return
        self.root.after_cancel(self.poll_timer)
        for timer in (getattr(self,'warmup_timer',None),getattr(self,'prepare_timer',None),self.look_timer,self.beat_timer,getattr(self,'add_timer',None)):
            if timer:
                self.root.after_cancel(timer)
        self.drop_prepared()
        for session in self.sessions.values():
            session.close()
        self.sessions.clear()
        if getattr(panels.NAVIGATOR,'__self__',None) is self:
            panels.NAVIGATOR=None
        self.root.destroy()

    # Preparing in the background gives way to the user (이슈 #62): on the first start of the single EXE every library and
    # program is scanned by the PC's security program, and the user's own clicks waited behind that.
    WARMUP_IDLE=3       # seconds without a click or key before libraries are loaded (again)
    PREPARE_IDLE=10     # … before EDS is started hidden

    def idle(self):
        """Seconds since the user last did something — in the whole PC on Windows (file windows are not Tk's)."""
        quiet=time.monotonic()-self.last_input
        if os.name=='nt':
            import ctypes
            class LastInput(ctypes.Structure):
                _fields_=[('size',ctypes.c_uint),('tick',ctypes.c_uint)]
            last=LastInput(ctypes.sizeof(LastInput),0)
            if ctypes.windll.user32.GetLastInputInfo(ctypes.byref(last)):
                quiet=min(quiet,((ctypes.windll.kernel32.GetTickCount()-last.tick)&0xffffffff)/1000)
        return quiet

    def user_input(self,event=None):
        self.last_input=time.monotonic()
        from . import warmup
        warmup.pause()

    def start_warmup(self):
        from . import warmup
        self.warmup_timer=None
        quiet=self.idle()>=self.WARMUP_IDLE
        if not warmup.finish(force=time.monotonic()>self.warmup_deadline):
            if not quiet:
                warmup.pause()
        elif warmup.state['finished']:
            self.schedule_prepare()
            return
        elif quiet:
            self.warmup_deadline=time.monotonic()+120
            warmup.start()
        self.warmup_timer=self.root.after(200,self.start_warmup)

    # EDS draws its screen with a separate process and browser engine.  Its first start
    # reads ~200 MB of engine files (scanned by the security program on company PCs), so
    # it is started hidden in the background once the PC is idle; opening EDS then only
    # shows the ready screen.
    PREPARE_TOOLS=('eds',)

    def schedule_prepare(self,delay=1500):
        if getattr(self,'prepare_timer',None):
            self.root.after_cancel(self.prepare_timer)
        self.prepare_timer=self.root.after(delay,self.prepare_when_quiet)

    def prepare_when_quiet(self):
        """One thing after the other: the libraries first, then EDS, and neither while the user is working."""
        from . import warmup
        self.prepare_timer=None
        # warmup_timer is None: start_warmup() has seen the end too and turned the cycle collector back on
        if warmup.state['finished'] and self.warmup_timer is None and self.idle()>=self.PREPARE_IDLE \
                and not self.adding_here():
            self.prepare_tools()
        else:
            self.schedule_prepare(1000)

    def prepare_tools(self):
        self.prepare_timer=None
        # 작업방 #306: EDS (a separate browser-engine process whose window is put inside ours) starts when it is
        # opened, not hidden on its own any more — ANALYSIS_PRELAUNCH=1 keeps the earlier start-ahead
        if os.environ.get('ANALYSIS_PRELAUNCH','0')!='1' or not self.project:
            return
        for tool in self.tools:
            key=(self.project.folder,tool.id)
            if tool.id not in self.PREPARE_TOOLS or not tool.panel_entry or key in self.sessions or key in self.prepared:
                continue
            if tool.id=='eds':
                try:
                    if json.loads((user_dir()/'eds_view.json').read_text('utf-8')).get('browser'):
                        continue  # this PC opens EDS in the browser: never pop one up unasked
                except (OSError,ValueError):
                    pass
            try:
                session=Session(self.deck,self.project,tool)
            except Exception:
                continue  # opening it by hand later will show the real error
            session.hide()
            if self.active is None:
                self.overview.tkraise()
            self.prepared[key]=session

    def drop_prepared(self,keep_folder=None):
        for key in [k for k in self.prepared if k[0]!=keep_folder]:
            self.prepared.pop(key).close(remember=False)

    def look_for_changes(self):
        """Has a file of the case come, gone or changed?  Asked every few seconds, so never on the window's thread (이슈 #62):
        with originals on a network drive or a security program in between, each look at 24 files froze the window for
        most of a second, again and again.  The lists are drawn again only when something is different."""
        if self.looking:
            self.look_again=True        # files may have been added after that look began: one more when it ends
            return
        self.look_again=False
        project,shown,found=self.project,self.last_view,[]
        def look():             # files and the case's own database only: no Tk here
            try:
                found.append(gather(project))
            except (OSError,sqlite3.Error) as exc:
                found.append(exc)
        def done():
            if thread.is_alive():
                self.look_timer=self.root.after(50,done)
                return
            self.looking=False
            if self.look_again and self.project and self.active is None:
                self.look_for_changes()
                return
            if self.project is not project or self.active is not None or self.last_view is not shown or not found:
                return          # the user went on meanwhile: that already drew the newer state
            if isinstance(found[0],Exception):
                self.status.set(str(found[0]))
            elif found[0]!=shown:
                self.guard(lambda:self.refresh(found[0]))
        self.looking=True
        thread=threading.Thread(target=look,name='case-look',daemon=True)
        thread.start()
        self.look_timer=self.root.after(50,done)

    def _poll(self):
        for key, (child,context,title,name) in list(self.running.items()):
            code=child.poll()
            if code is not None:
                self.running.pop(key)
                if code:
                    log=context.with_suffix('.log')
                    self.status.set(f'{name} · {title} 오류 · {log}')
                    if messagebox.askyesno('실행 오류',f'{title} 실행 중 오류가 발생했습니다. 진단 기록을 여시겠습니까?',parent=self.root):
                        self.guard(lambda:open_local(log))
                else:
                    self.status.set(f'{name} · {title} 종료')
        try:
            # Only the main screen shows the case lists; while a tool is open, do no file checks.
            if self.project and self.active is None and self.overview.winfo_ismapped() \
                    and self.root.focus_displayof() is not None:
                self.look_for_changes()
        except (OSError,sqlite3.Error) as exc:
            self.status.set(str(exc))
        finally:
            self.poll_timer=self.root.after(2500,self._poll)

    def _beat(self):
        now=time.monotonic()
        late=now-self.beat_last-BEAT
        self.beat_last=now
        if late>=STALL:
            self.note_stall(late)
        self.beat_timer=self.root.after(int(BEAT*1000),self._beat)

    def note_stall(self,seconds):
        """One line in 반응기록.log (this PC only): when, how long, which screen — no file names or paths."""
        from . import warmup
        screen=self.active.tool.id if self.active else ('사용법' if self.reading_guide else '시작 화면')
        loading='라이브러리 준비 중' if getattr(warmup.start,'thread',None) is not None and warmup.start.thread.is_alive() else '-'
        line=(f"{datetime.now():%Y-%m-%d %H:%M:%S} 멈춤 {seconds:.1f}초 화면={screen} 열린 도구={len(self.sessions)} "
              f"미리 띄운 도구={len(self.prepared)} 목록 확인={'진행 중' if self.looking else '-'} 준비={loading}\n")
        try:
            log=user_dir()/RESPONSE_LOG
            log.parent.mkdir(parents=True,exist_ok=True)
            lines=(log.read_text('utf-8',errors='replace').splitlines(keepends=True) if log.is_file() else [])+[line]
            while len(lines)>1 and len(''.join(lines).encode('utf-8'))>RESPONSE_LOG_LIMIT:
                lines.pop(0)          # the oldest go first
            log.write_text(''.join(lines)[-RESPONSE_LOG_LIMIT:],'utf-8')
        except OSError:
            pass
