from pathlib import Path
import hashlib
import sys
import tkinter as tk
from tkinter import ttk,filedialog
from PIL import Image

sibling=str(Path(__file__).resolve().parents[1]/'metrology')
if sibling not in sys.path:
    sys.path.insert(0,sibling)
from suite import theme
from measure_io import FORMATS,load_raster
from measure_math import display,segments
from measure_view import ImageView
from comparison_data import read_records,summary,save_report,physical_views
from group_panel import GroupPanel


class Side:
    def __init__(self,app,parent,title,color):
        self.app=app
        self.frame=ttk.LabelFrame(parent,text=title,padding=5)
        self.color=color
        self.path=self.image=self.digest=self.pin=None
        self.page=1
        self.files=[]
        self.records=[]
        self.source=ttk.Combobox(self.frame,state='readonly',width=12)
        self.source.pack(fill='x')
        self.source.bind('<<ComboboxSelected>>',lambda _:self.load(1))
        toolbar=ttk.Frame(self.frame)
        toolbar.pack(fill='x',pady=3)
        ttk.Label(toolbar,text='프레임').pack(side='left')
        self.pages=ttk.Combobox(toolbar,state='readonly',width=4)
        self.pages.pack(side='left')
        self.pages.bind('<<ComboboxSelected>>',lambda _:self.load(self.pages.current()+1))
        ttk.Button(toolbar,text='맞춤',command=self.fit).pack(side='right')
        self.view=ImageView(self.frame,self.mark,lambda p:None,self.overlay)
        self.view.configure(width=110,height=110)
        self.info=ttk.Label(self.frame,text='원본을 선택하세요.',wraplength=325)
        self.info.pack(side='bottom',fill='x')
        self.row=ttk.Combobox(self.frame,state='readonly',width=15)
        self.row.pack(side='bottom',fill='x',pady=2)
        self.row.bind('<<ComboboxSelected>>',lambda _:self.update())
        self.record=ttk.Combobox(self.frame,state='readonly',width=15)
        self.record.pack(side='bottom',fill='x')
        self.record.bind('<<ComboboxSelected>>',lambda _:self.set_rows())
        self.view.pack(fill='both',expand=True)

    def populate(self,files,index):
        old=self.path
        self.files=files
        self.source.configure(values=[f'{i+1}. {f.name}' for i,f in enumerate(files)])
        if files:
            selected=files.index(old) if old in files else min(index,len(files)-1)
            self.source.current(selected)
            self.load(self.page if files[selected]==old else 1)
        else:
            self.source.set('')
            self.clear()

    def clear(self):
        self.path=self.image=self.digest=self.pin=None
        self.page=1
        for box in (self.pages,self.row,self.record):
            box.set('');box.configure(values=[])
        self.records=[]
        self.view.set_image(None)
        self.info.configure(text='원본을 선택하세요.')

    def load(self,page):
        idx=self.source.current()
        if idx<0:return
        path=self.files[idx]
        try:
            image,digest,count=load_raster(path,page-1)
        except (OSError,ValueError,EOFError,Image.DecompressionBombError) as exc:
            self.clear()
            self.app.status.set(f'{path.name} 열기 실패 · {exc}')
            self.app.update_result();return
        same=(path,page,digest)==(self.path,self.page,self.digest)
        oldrec=self.selected_record()
        oldrow=self.row.current()
        self.path,self.page,self.image,self.digest=path,page,image,digest
        self.pages.configure(values=tuple(range(1,count+1)))
        self.pages.current(page-1)
        if not same:
            self.pin=None
            self.view.y_ratio=1.
            self.view.set_image(image)
        self.records=self.app.index.get((digest,page,image.size),[])
        self.record.configure(values=[f'측정 기록 {i+1} · {r.file.parent.name}' for i,r in enumerate(self.records)])
        choice=next((i for i,r in enumerate(self.records) if same and oldrec and r.file==oldrec.file),0)
        if self.records:self.record.current(choice)
        else:self.record.set('')
        self.set_rows(oldrow if same and oldrec and self.selected_record() and self.selected_record().file==oldrec.file else 0)

    def selected_record(self):
        n=self.record.current()
        return self.records[n] if 0<=n<len(self.records) else None

    def set_rows(self,n=0):
        r=self.selected_record()
        labels=['영상 관찰']
        if r:
            labels.extend(f"#{i+1} {m['mode']} {m['axis']} · {display(m['value'],m['unit'])}" for i,m in enumerate(r.rows))
        self.row.configure(values=labels)
        self.row.current(n if 0<=n<len(labels) else 0)
        self.update()

    def selection(self):
        if not self.path:return None
        n=self.row.current()
        r=self.selected_record()
        m=r.rows[n-1] if r and 0<n<=len(r.rows) else None
        return dict(image=str(self.path),sha256=self.digest,frame=self.page,size_px=self.image.size,
                    pin=self.pin,record=str(r.file.relative_to(self.app.project.folder)) if m else None,
                    calibration=r.scale.record() if m else None,row_number=n if m else None,measurement=m)

    def fit(self):
        self.view.y_ratio=1.
        self.view.fit()

    def mark(self,point):
        self.pin=point
        self.update()

    def update(self):
        s=self.selection()
        if s:
            c=s['calibration']
            text=(f"X {c['x_nm']:.5g} · Y {c['y_nm']:.5g} nm/px" if c else '영상 관찰 · 각 화면 독립 배율')
            if self.pin:text+=f'   위치 ({self.pin[0]:.1f}, {self.pin[1]:.1f}) px'
            self.info.configure(text=text)
        self.view.repaint()
        self.app.update_result()

    def overlay(self):
        s=self.selection()
        if not s:return
        v=self.view
        m=s['measurement']
        if m:
            c=s['calibration']
            self.info.configure(text=f"원본 X {c['x_nm']:.5g} · Y {c['y_nm']:.5g} nm/px\n화면 X {c['x_nm']/v.zoom:.4g} · Y {c['y_nm']/(v.zoom*v.y_ratio):.4g} nm/px")
            for a,b in segments(m['mode'],m['axis'],m['points']):
                v.create_line(*v.screen(a),*v.screen(b),fill=self.color,width=3)
                for p in (a,b):
                    x,y=v.screen(p)
                    v.create_oval(x-3,y-3,x+3,y+3,outline=self.color,width=2)
        if self.pin:
            x,y=v.screen(self.pin)
            v.create_oval(x-7,y-7,x+7,y+7,outline=self.color,width=2)
            v.create_line(x-10,y,x+10,y,fill=self.color,width=2)
            v.create_line(x,y-10,x,y+10,fill=self.color,width=2)


class Comparison:
    def __init__(self,parent,project,tool):
        self.project=project
        self.index={}
        self.sides=[]
        self.notes={}
        self.note_key=None
        self.status=tk.StringVar(parent)
        self.result=tk.StringVar(parent)
        self.obs=tk.StringVar(parent)
        page=ttk.Frame(parent,padding=6);page.pack(fill='both',expand=True)
        theme.banner(page,'정상·불량 이미지 비교',project.name)
        self.tabs=ttk.Notebook(page);self.tabs.pack(fill='both',expand=True,pady=(4,0))
        group_tab=ttk.Frame(self.tabs,padding=4)
        outer=ttk.Frame(self.tabs,padding=4)
        self.tabs.add(group_tab,text='여러 장 측정값 비교 (정상부 vs 불량부)')
        self.tabs.add(outer,text='한 쌍 나란히 보기 (직접 측정 기록)')
        self.group=GroupPanel(group_tab,project)
        bar=ttk.Frame(outer);bar.pack(fill='x',pady=3)
        ttk.Button(bar,text='이미지 추가',command=self.add).pack(side='left')
        ttk.Button(bar,text='측정 기록 새로고침',command=self.panel_shown).pack(side='left',padx=4)
        self.scale_button=ttk.Button(bar,text='같은 축척으로 보기',command=self.match_views)
        self.scale_button.pack(side='left')
        self.save_button=ttk.Button(bar,text='비교 저장',style='Primary.TButton',command=self.save)
        self.save_button.pack(side='right')
        bottom=ttk.Frame(outer);bottom.pack(side='bottom',fill='x')
        ttk.Label(bottom,textvariable=self.result,wraplength=850,foreground=theme.RAIL_INK).pack(anchor='w',pady=2)
        line=ttk.Frame(bottom);line.pack(fill='x',pady=2)
        ttk.Label(line,text='관찰 내용').pack(side='left')
        ttk.Entry(line,textvariable=self.obs).pack(side='left',fill='x',expand=True,padx=4)
        ttk.Label(bottom,textvariable=self.status,wraplength=850).pack(anchor='w')
        columns=ttk.Frame(outer);columns.pack(fill='both',expand=True)
        columns.rowconfigure(0,weight=1)
        for i,(title,color) in enumerate([('정상부 A','#64e0bf'),('불량부 B','#ffae79')]):
            columns.columnconfigure(i,weight=1,uniform='side')
            side=Side(self,columns,title,color)
            side.frame.grid(row=0,column=i,sticky='nsew',padx=3)
            self.sides.append(side)
        self.obs.trace_add('write',lambda *_:self.update_result())
        self.panel_shown()

    @property
    def worker(self):
        return self.group.worker  # reading images: the hub keeps the tool open until it finishes

    def show_pair(self):
        self.tabs.select(1)

    def add(self):
        files=filedialog.askopenfilenames(filetypes=[('현미경 이미지',' '.join('*'+s for s in sorted(FORMATS))),('모든 파일','*')])
        if files:
            self.project.add_inputs(files)
            self.panel_shown()

    def panel_shown(self):
        self.index,errors=read_records(self.project)
        files=[p for p in self.project.inputs() if p.suffix.lower() in FORMATS]
        self.status.set(('검토가 필요한 측정 기록 · '+errors[0]) if errors else
                        '치수 비교는 직접 측정에서 저장한 기록을 양쪽에서 선택하세요. 휠 확대 · 오른쪽 끌기 이동')
        for i,side in enumerate(self.sides):side.populate(files,i)
        self.update_result()

    def update_result(self):
        if len(self.sides)!=2:return
        sides=[s.selection() for s in self.sides]
        self.scale_button.configure(state='disabled')
        key=tuple((s['image'],s['sha256'],s['frame'],s['record'],s['row_number']) if s else None for s in sides)
        if key!=self.note_key:
            if self.note_key is not None:
                self.notes[self.note_key]=self.obs.get()
            self.note_key=key
            self.obs.set(self.notes.get(key,''))
        try:
            result=summary(*sides,self.obs.get())
        except ValueError as exc:
            self.result.set(str(exc))
            self.save_button.configure(state='disabled')
            return
        self.save_button.configure(state='normal')
        if result:
            self.scale_button.configure(state='normal')
            d=result
            pct=f" · 변화율 {d['percent']:+.4g}%" if d['percent'] is not None else ''
            self.result.set(f"불량 B − 정상 A   {d['difference']:+.6g} {d['unit']}{pct}")
        else:self.result.set('두 영상의 관찰 위치와 내용을 함께 저장합니다.')

    def match_views(self):
        sizes=[(s.view.winfo_width(),s.view.winfo_height()) for s in self.sides]
        common=physical_views([s.selection() for s in self.sides],sizes)
        if not common:
            self.status.set('두 화면에 공통으로 표시할 수 있는 축척 범위를 확인하세요.');return
        for side,(sx,sy,ox,oy) in zip(self.sides,common[0]):
            v=side.view
            v.want_fit=False
            v.zoom,v.y_ratio,v.ox,v.oy=sx,sy/sx,ox,oy
            v.repaint()
        self.status.set('측정 위치를 같은 물리 축척으로 맞췄습니다. 휠로 각 화면을 별도로 확대할 수 있습니다.')

    def save(self):
        try:
            sides=[s.selection() for s in self.sides]
            summary(*sides,self.obs.get())
            for path,digest in {(s['image'],s['sha256']) for s in sides}:
                with Path(path).open('rb') as f:
                    if hashlib.file_digest(f,'sha256').hexdigest()!=digest:
                        raise ValueError('원본이 변경되었습니다. 새로고침 후 다시 선택하세요.')
            folder=save_report(self.project,sides,[s.image for s in self.sides],self.obs.get())
        except (OSError,ValueError,OverflowError) as exc:
            self.status.set(f'비교 저장 실패 · {exc}');return
        self.status.set('비교표 CSV · 비교 영상 PNG · 비교기록 JSON 저장 완료 · '+folder.name)

    def close_panel(self):
        self.group.close()
        for side in self.sides:side.view.shutdown()


def build_panel(parent,project,tool):
    return Comparison(parent,project,tool)


if __name__=='__main__':
    from suite.core import Project,load_context
    root=tk.Tk();root.title('정상·불량 이미지 비교');root.geometry('1060x740');theme.apply(root)
    app=build_panel(root,Project(load_context()['project_dir']),None)
    root.protocol('WM_DELETE_WINDOW',lambda:(app.close_panel(),root.destroy()))
    root.mainloop()
