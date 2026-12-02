from __future__ import annotations
import json
import os
import sqlite3
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk
from .guides import GuideView
from .panels import Session
from . import theme
from .preview import Preview
from .core import IMAGE_TYPES, Project, discover, open_local, project_list, start_tool, user_dir, workspace, write_json


class Hub:
    def __init__(self,root,root_dir=None):
        self.root=root
        self.store=Path(root_dir or workspace())
        self.store.mkdir(parents=True,exist_ok=True)
        self.projects=[]
        self.project=None
        self.tools=[]
        self.running={}
        self.sessions={}
        self.active=None
        self.closing=False
        self.reading_guide=False
        self.last_view=None
        self.input_rows=[]
        self.result_rows=[]
        self.status=tk.StringVar(value='새 분석 건을 만들거나 기존 건을 선택하세요.')
        self.project_label=tk.StringVar()
        self.tool_info=tk.StringVar()
        root.title('분석 결과 통합 시스템 · 1.6.0')
        width=min(1320,root.winfo_screenwidth()-24)
        height=min(850,root.winfo_screenheight()-80)
        root.geometry(f'{width}x{height}')
        root.minsize(min(1000,width),min(650,height))
        self._widgets()
        self.reload_tools()
        self.reload_projects()
        self.poll_timer=root.after(1500,self._poll)
        root.protocol("WM_DELETE_WINDOW",self.request_close)

    def _widgets(self):
        theme.apply(self.root)
        left=tk.Frame(self.root,bg=theme.RAIL,width=212,padx=12,pady=16)
        left.pack(side='left',fill='y')
        left.pack_propagate(False)
        brand=tk.Frame(left,bg=theme.RAIL)
        brand.pack(fill='x',pady=(0,25))
        theme.mark(brand, rail=True).pack(side='left')
        tk.Label(brand,text='분석 워크스페이스',bg=theme.RAIL,fg=theme.RAIL_INK,
                 font=(theme.font_family(self.root),12,'bold')).pack(side='left',padx=4)
        self.home_button=ttk.Button(left,text='시료 개요 · 분석 결과',command=self.show_overview)
        self.home_button.pack(fill='x',pady=(0,16))
        tk.Label(left,text='분석 도구',bg=theme.RAIL,fg=theme.RAIL_MUTED).pack(anchor='w',padx=8,pady=(0,6))
        self.tool_tree=ttk.Treeview(left,show='tree',style='Rail.Treeview',height=5,selectmode='browse')
        self.tool_tree.column('#0',width=156,minwidth=80)
        scroll=ttk.Scrollbar(left,orient='vertical',command=self.tool_tree.yview)
        def scroll_tools(first,last):
            if float(first)>0 or float(last)<1:
                scroll.place(relx=1,y=self.tool_tree.winfo_y(),anchor='ne',height=self.tool_tree.winfo_height())
            else:
                scroll.place_forget()
            scroll.set(first,last)
        self.tool_tree.configure(yscrollcommand=scroll_tools)
        self.tool_tree.pack(fill='both',expand=True)
        shell=ttk.Frame(self.root,padding=(17,12),style='Page.TFrame')
        shell.pack(fill='both',expand=True)
        bar=ttk.Frame(shell,padding=(10,7))
        bar.pack(fill='x',pady=(0,10))
        ttk.Label(bar,text='분석 건').pack(side='left',padx=(0,8))
        self.combo=ttk.Combobox(bar,state='readonly',width=24)
        self.combo.pack(side='left',fill='x',expand=True)
        self.combo.bind('<<ComboboxSelected>>',lambda _:self.select_project(self.combo.current()))
        ttk.Button(bar,text='새 분석 건',style='Primary.TButton',command=lambda:self.guard(self.new_project)).pack(side='left',padx=6)
        ttk.Button(bar,text='저장 위치 변경',command=lambda:self.guard(self.change_store)).pack(side='left')
        self.help_button=ttk.Button(bar,text='도구 사용법',command=self.show_guide)
        self.help_button.pack(side='left',padx=(6,0))
        self.reset_button=ttk.Button(bar,text='도구 전체 초기화',command=lambda:self.guard(self.reset_tools))
        self.reset_button.pack(side='left',padx=(6,0))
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
        ttk.Button(left,text='도구 목록 새로고침',command=lambda:self.guard(self.reload_tools)).pack(fill='x',pady=3)
        tk.Label(right,textvariable=self.project_label,bg=theme.BG,fg=theme.INK,
                 font=(theme.font_family(self.root),17,'bold')).pack(anchor='w',pady=(0,8))
        cards=tk.Frame(right,bg=theme.BG)
        cards.pack(fill='x',pady=(0,8))
        self.metrics=[]
        for i,(title,color,background) in enumerate([
                ('등록 원본',theme.BLUE,'#e5efff'),('저장 결과',theme.TEAL,'#ddf4f0'),
                ('사용 가능 도구','#565a99','#eeedfa')]):
            box=tk.Frame(cards,bg=background,padx=12,pady=6)
            box.grid(row=0,column=i,sticky='ew',padx=(0,6 if i<2 else 0))
            cards.columnconfigure(i,weight=1,uniform='count')
            tk.Label(box,text=title,bg=background,fg=theme.INK).pack(side='left')
            value=tk.StringVar(value='0')
            self.metrics.append(value)
            tk.Label(box,textvariable=value,bg=background,fg=color,
                     font=(theme.font_family(self.root),17,'bold')).pack(side='right')
        self.preview=Preview(right)
        self.preview.panel.pack(fill='x',pady=(0,9))
        ttk.Label(shell,textvariable=self.status,style='Page.TLabel').pack(side='bottom',before=self.deck,anchor='w',fill='x',pady=(5,0))
        self.tabs=ttk.Notebook(right)
        self.tabs.pack(fill='both',expand=True)
        self.inputs_tab=ttk.Frame(self.tabs,padding=8)
        self.results_tab=ttk.Frame(self.tabs,padding=8)
        self.tabs.add(self.inputs_tab,text='원본 파일')
        self.tabs.add(self.results_tab,text='분석 결과')
        self.input_tree=self.table(self.inputs_tab,[('파일명',185),('상태',68),('원본 경로',235)])
        self.result_tree=self.table(self.results_tab,[('결과 파일',180),('분석 도구',110),('저장 시각',125)])
        self.input_tree.bind('<<TreeviewSelect>>',self.show_selection)
        self.result_tree.bind('<Double-1>',lambda _:self.guard(self.open_result))
        self.buttons=[]
        for parent,items in [(self.inputs_tab,[('파일 추가',self.add_files),('이미지 폴더 추가',self.add_folder),('목록에서 제외',self.remove_inputs)]),
                             (self.results_tab,[('결과 열기',self.open_result),('결과 폴더 열기',self.open_results_folder),('통합 목록 저장',self.save_index),('새로고침',self.refresh)])]:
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
            self.status.set(str(exc))
            messagebox.showerror('분석 결과 통합 시스템',str(exc),parent=self.root)

    def reload_tools(self):
        previous=self.tool_tree.selection()
        self.tools,errors=discover()
        self.tool_tree.delete(*self.tool_tree.get_children())
        for tool in self.tools:
            self.tool_tree.insert('','end',iid=tool.id,text=tool.title)
        if previous and self.tool_tree.exists(previous[0]):
            self.tool_tree.selection_set(previous[0])
        self.tool_description()
        self.metrics[2].set(str(len(self.tools)))
        self.status.set('등록한 도구 %d개'%len(self.tools) if not errors else '등록 오류 · '+' / '.join(errors))
        self.last_view=None

    def selected_tool(self):
        selected=self.tool_tree.selection()
        return next((t for t in self.tools if selected and t.id==selected[0]),None)

    def tool_description(self):
        t=self.selected_tool()
        self.tool_info.set(f'{t.title} · {t.version}\n{t.description}' if t else '')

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
        for button in [self.home_button,self.reset_button,*self.buttons]:
            button.configure(state='normal' if self.project else 'disabled')
        self.last_view=None
        self.refresh()
        self.status.set(f'저장 위치 · {self.project.folder if self.project else self.store}')

    def new_project(self):
        name=simpledialog.askstring('새 분석 건','시료명 또는 분석 건 이름',parent=self.root)
        if name:
            project=Project.create(self.store,name)
            self.reload_projects(project.id)

    def change_store(self):
        target=filedialog.askdirectory(title='분석 건을 보관할 상위 폴더',initialdir=str(self.store),parent=self.root)
        if target:
            self.store=Path(target).resolve()
            write_json(user_dir()/'settings.json',{'workspace':str(self.store)})
            self.reload_projects()

    def add_files(self):
        files=filedialog.askopenfilenames(title='분석에 사용할 원본 파일',parent=self.root)
        if files:
            self.add_paths(files)

    def add_folder(self):
        directory=filedialog.askdirectory(title='이미지 폴더 선택 (하위 폴더 포함)',parent=self.root)
        if directory:
            self.add_paths(p for p in Path(directory).rglob('*') if p.suffix.lower() in IMAGE_TYPES)

    def add_paths(self,paths):
        count=self.project.add_inputs(paths)
        self.refresh()
        self.status.set(f'원본 파일 {count}개 추가 · 같은 경로는 한 번만 등록됩니다.')

    def remove_inputs(self):
        paths=[self.input_rows[int(i)] for i in self.input_tree.selection()]
        if paths:
            self.project.remove_inputs(paths)
            self.refresh()
            self.status.set(f'분석 건에서 {len(paths)}개 제외 · 원본 파일은 해당 위치에 보관되어 있습니다.')

    def refresh(self):
        selected=[self.input_rows[int(i)] for i in self.input_tree.selection() if int(i)<len(self.input_rows)] if self.last_view else []
        self.input_rows=self.project.inputs() if self.project else []
        self.result_rows=self.project.results() if self.project else []
        present=[p.is_file() for p in self.input_rows]
        view=(list(self.input_rows),present,list(self.result_rows))
        if view==self.last_view:
            self.show_selection()
            return
        self.last_view=view
        self.project_label.set(self.project.name if self.project else '분석 건을 만들어 시작하세요')
        self.tabs.tab(0,text=f'원본 파일 ({len(self.input_rows)})')
        self.tabs.tab(1,text=f'분석 결과 ({len(self.result_rows)})')
        labels={t.id:t.title for t in self.tools}
        for tree in (self.input_tree,self.result_tree):
            tree.delete(*tree.get_children())
        for n,(p,ok) in enumerate(zip(self.input_rows,present)):
            self.input_tree.insert('','end',iid=str(n),values=(p.name,'등록됨' if ok else '경로 확인',str(p)))
        if selected:
            self.input_tree.selection_set([str(i) for i,p in enumerate(self.input_rows) if p in selected])
        for n,(p,tool,stamp) in enumerate(self.result_rows):
            time=datetime.fromtimestamp(stamp).strftime('%Y-%m-%d %H:%M') if stamp else '경로 확인'
            self.result_tree.insert('','end',iid=str(n),values=(p.name,labels.get(tool,tool),time))

        self.metrics[0].set(str(len(self.input_rows)))
        self.metrics[1].set(str(len(self.result_rows)))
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
        from .report import write_index
        path=write_index(self.project,{t.id:t.title for t in self.tools})
        self.status.set(f'통합 결과 목록 저장 · {path}')
        open_local(path)

    def open_results_folder(self):
        open_local(self.project.folder/'results')

    def show_guide(self):
        self.reading_guide=True
        if self.active:
            self.active.hide()
        self.overview.grid_remove()
        tool=self.selected_tool()
        self.guide.select(self.tools,tool.id if tool else None)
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
            return names
        names=busy_names()
        if names:
            self.status.set('초기화 대기 · '+', '.join(names)+' 작업을 완료하거나 종료한 뒤 다시 누르세요.')
            return
        prompt=(f'「{project.name}」의 모든 도구를 초기화할까요?\n\n'
                '저장 전 입력·정렬·검토 결과를 비우고 작업 옵션을 기본값으로 되돌립니다.\n'
                '등록한 원본, 저장한 결과, EDS 이력·자재 기준은 보관합니다. 다른 분석 건은 그대로입니다.')
        if not messagebox.askyesno('현재 분석 건 · 도구 전체 초기화',prompt,parent=self.root,default='no'):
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
        # Commit case defaults before removing drafts, including the closed Excel panel.
        write_json(project.folder/'.analysis'/'image_settings.json',{})
        self.show_overview()
        for session in sessions:
            session.close(remember=False)
            del self.sessions[(project.folder,session.tool.id)]
        self.status.set(f'{project.name} · 도구 초기화 완료. 왼쪽에서 다시 사용할 도구를 선택하세요.')

    def show_overview(self):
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
            self.refresh()

    def pick_row(self,event):
        row=self.tool_tree.identify_row(event.y)
        if self.reading_guide and self.project and row and self.tool_tree.selection()==(row,):
            self.guard(self.choose_tool)
        elif self.project and row and self.tool_tree.selection()!=(row,):
            self.tool_tree.selection_set(row)

    def choose_tool(self):
        tool=self.selected_tool()
        self.tool_description()
        if not tool:
            return
        if not self.project:
            self.status.set('먼저 새 분석 건을 만들거나 기존 분석 건을 선택하세요.')
            self.tool_tree.selection_remove(tool.id)
            return
        self.hide_guide()
        if not tool.panel_entry:
            if self.active:
                self.active.hide()
                self.active=None
            self.overview.grid()
            self.overview.tkraise()
            self.launch_button.configure(text='외부 도구 실행',state='normal')
            return
        key=(self.project.folder,tool.id)
        session=self.sessions.get(key)
        if session is None:
            try:
                session=Session(self.deck,self.project,tool)
            except Exception as exc:
                self.show_overview()
                raise RuntimeError(f'{tool.title} 작업 화면을 열 수 없습니다. {exc}') from exc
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
            if messagebox.askyesno('작업 닫기','이 도구의 저장하지 않은 입력을 닫을까요?',parent=self.root):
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
        if self.sessions and not messagebox.askyesno('통합 프로그램 종료','열린 도구와 저장하지 않은 입력을 닫고 종료할까요?',parent=self.root):
            return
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
        for session in self.sessions.values():
            session.close()
        self.sessions.clear()
        self.root.destroy()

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
            if self.project and self.root.focus_displayof() is not None:
                self.refresh()
        except (OSError,sqlite3.Error) as exc:
            self.status.set(str(exc))
        finally:
            self.poll_timer=self.root.after(2500,self._poll)
