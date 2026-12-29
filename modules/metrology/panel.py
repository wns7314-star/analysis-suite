"""Integrated manual FIB/SEM image metrology."""
import json
import math
import os
import tkinter as tk
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass,field
from pathlib import Path
from tkinter import ttk,filedialog,messagebox
from PIL import Image

from suite import theme
from suite import core
from measure_math import AXES,MODES,TAPER,ANGLE,TRACED,AREA,UNITS,Scale,measure,display,segments
from measure_io import FORMATS,IMAGE_TYPES,load_raster,export,measured_rows,save_image
from measure_view import ImageView

BAR='스케일바 양 끝'
HFW='전체 시야폭(HFW)'


@dataclass
class Draft:
    points: list=field(default_factory=list)
    value: str=''
    unit: str=''
    ratio: str='1'
    method: str=BAR
    scale: object=None
    dirty: bool=True
    rows: list=field(default_factory=list)
    footer: dict=field(default_factory=dict)
    source: str='수동 스케일바'
    manual: bool=False
    needs_crosscheck: bool=False


class Metrology:
    def __init__(self,parent,project,tool):
        self.parent,self.project=parent,project
        self.pool=ThreadPoolExecutor(max_workers=1)
        self.drafts={}
        self.files=[]
        self.key=None
        self.draft=None
        self.path=None
        self.raster=None
        self.pages=0
        self.future=self.timer=None
        self.pending=[]
        self.cal_clicks=False
        self.loading=False
        self.hover_point=None
        self.filename=tk.StringVar(parent)
        self.page=tk.StringVar(parent,value='1')
        self.method=tk.StringVar(parent,value=BAR)
        self.value=tk.StringVar(parent)
        self.unit=tk.StringVar(parent)
        self.ratio=tk.StringVar(parent,value='1')
        self.mode=tk.StringVar(parent,value=next(iter(MODES)))
        self.axis=tk.StringVar(parent,value=AXES[0])
        self.note=tk.StringVar(parent,value='이미지를 선택하면 하단 축척을 읽습니다.')
        self.scale_info=tk.StringVar(parent,value='축척 미확정')
        self.ref_info=tk.StringVar(parent)
        self.readout=tk.StringVar(parent)
        self.prompt=tk.StringVar(parent)
        self.build()
        for v in (self.method,self.value,self.unit,self.ratio):
            v.trace_add('write',self.edit)
        self.panel_shown()

    def build(self):
        frame=ttk.Frame(self.parent,padding=(7,4))
        frame.pack(fill='both',expand=True)
        theme.banner(frame,'직접 측정',self.project.name)
        top=ttk.Frame(frame,padding=(0,6))
        top.pack(fill='x')
        self.picker=ttk.Combobox(top,textvariable=self.filename,state='readonly',width=23)
        self.picker.pack(side='left',fill='x',expand=True)
        self.picker.bind('<<ComboboxSelected>>',lambda _:self.open(self.files[self.picker.current()],0))
        ttk.Button(top,text='이미지 추가',command=self.add).pack(side='left',padx=3)
        self.page_picker=ttk.Combobox(top,textvariable=self.page,state='readonly',width=4)
        self.page_picker.bind('<<ComboboxSelected>>',lambda _:self.open(self.path,int(self.page.get())-1))
        self.page_label=ttk.Label(top,text='프레임')
        for label,cmd in [('맞춤',lambda:self.view.fit()),('하단 확대',self.zoom_footer),('−',lambda:self.view.scale_at(1/1.5)),('+',lambda:self.view.scale_at(1.5))]:
            ttk.Button(top,text=label,command=cmd).pack(side='left',padx=1)
        main=ttk.Frame(frame)
        main.pack(fill='both',expand=True)
        side=ttk.Frame(main,width=278)
        side.pack(side='right',fill='y',padx=(6,0))
        side.pack_propagate(False)
        self.tabs=ttk.Notebook(side)
        self.tabs.pack(fill='both',expand=True)
        cal=ttk.Frame(self.tabs,padding=8)
        marks=ttk.Frame(self.tabs,padding=8)
        self.tabs.add(cal,text='축척 설정')
        self.tabs.add(marks,text='측정값')
        self.cal_tab,self.mark_tab=cal,marks
        def line(parent,text):
            ttk.Label(parent,text=text,wraplength=235,justify='left').pack(anchor='w',pady=(5,1))
        def fieldbox(parent,var,values):
            box=ttk.Combobox(parent,textvariable=var,values=values,state='readonly')
            box.pack(fill='x')
            return box
        line(cal,'기준 선택')
        fieldbox(cal,self.method,[BAR,HFW])
        self.ref_button=ttk.Button(cal,text='이미지에서 양 끝점 지정',command=self.pick_reference)
        self.ref_button.pack(fill='x',pady=(4,0))
        ttk.Label(cal,textvariable=self.ref_info,wraplength=235).pack(anchor='w')
        line(cal,'하단에 표시된 기준 길이')
        row=ttk.Frame(cal);row.pack(fill='x')
        ttk.Entry(row,textvariable=self.value,width=10).pack(side='left',fill='x',expand=True)
        ttk.Combobox(row,textvariable=self.unit,values=list(UNITS),state='readonly',width=5).pack(side='left',padx=(3,0))
        line(cal,'Y/X 비율 · 기본 1 (정사각 픽셀)')
        ttk.Entry(cal,textvariable=self.ratio,width=10).pack(fill='x')
        line(cal,'영상면 기준으로 측정합니다. Y축 보정은 별도로 확인한 비율만 입력하세요.')
        self.apply_button=ttk.Button(cal,text='축척 확인·적용',style='Primary.TButton',command=self.apply)
        self.apply_button.pack(fill='x',pady=(8,3))
        ttk.Button(cal,text='기존 축척으로 복귀',command=self.revert).pack(fill='x')
        self.ocr_label=ttk.Label(cal,wraplength=232,justify='left',foreground=theme.MUTED)
        self.ocr_label.pack(anchor='w',pady=(8,0))
        line(marks,'측정 항목')
        fieldbox(marks,self.mode,list(MODES)).bind('<<ComboboxSelected>>',self.change_mode)
        line(marks,'거리 방향')
        self.axis_picker=fieldbox(marks,self.axis,AXES)
        self.axis_picker.bind('<<ComboboxSelected>>',self.reset_clicks)
        ttk.Label(marks,textvariable=self.prompt,wraplength=234,foreground=theme.RAIL_INK).pack(anchor='w',pady=6)
        self.tracebar=ttk.Frame(marks)
        self.tracebar.pack(fill='x',pady=(0,3))
        self.finish_button=ttk.Button(self.tracebar,text='윤곽 확정',command=self.finish_trace)
        self.finish_button.pack(side='left')
        self.undo_point=ttk.Button(self.tracebar,text='마지막 점 취소',command=self.undo_trace)
        self.undo_point.pack(side='left')
        self.table=ttk.Treeview(marks,columns=('id','type','value'),show='headings',height=5,selectmode='browse')
        for key,title,width in [('id','#',28),('type','항목',69),('value','측정값',90)]:
            self.table.heading(key,text=title);self.table.column(key,width=width,minwidth=24)
        sc=ttk.Scrollbar(marks,orient='vertical',command=self.table.yview)
        self.table.configure(yscrollcommand=sc.set)
        row=ttk.Frame(marks);row.pack(side='bottom',fill='x',pady=(5,0))
        ttk.Button(row,text='선택 삭제',command=self.remove).pack(side='left')
        self.save_button=ttk.Button(row,text='결과 저장',style='Primary.TButton',command=self.save)
        self.save_button.pack(side='right')
        self.image_button=ttk.Button(marks,text='측정 이미지 저장 (JPG·PNG·TIF)',command=self.save_picture)
        self.image_button.pack(side='bottom',fill='x',pady=(5,0))
        self.table.pack(side='left',fill='both',expand=True)
        sc.pack(side='right',fill='y')
        self.view=ImageView(main,self.clicked,self.hover,self.overlay)
        self.view.pack(side='left',fill='both',expand=True)
        self.view.bind('<Escape>',self.reset_clicks)
        self.table.bind('<<TreeviewSelect>>',lambda _:self.view.repaint())
        strip=ttk.Frame(frame);strip.pack(fill='x',pady=(4,0))
        ttk.Label(strip,textvariable=self.scale_info,foreground=theme.RAIL_INK).pack(side='left')
        ttk.Label(strip,textvariable=self.readout).pack(side='right')
        ttk.Label(frame,textvariable=self.note,wraplength=820,justify='left').pack(anchor='w')
        self.refresh_state()

    def panel_shown(self):
        self.files=[p for p in self.project.inputs() if p.suffix.lower() in FORMATS and core.still_there(p)]
        self.picker.configure(values=[f'{i+1}. {p.name}' for i,p in enumerate(self.files)])
        if self.path in self.files:
            self.picker.current(self.files.index(self.path))
        elif self.files:
            self.open(self.files[0],0)
        else:
            self.clear_image()

    def open_path(self,path):
        """Open one image (e.g. sent from the OCR tool), registering it in the case if needed."""
        path=Path(path).resolve()
        if path.suffix.lower() not in FORMATS or not path.is_file():
            self.note.set(f'{path.name} · 직접 측정할 수 없는 파일입니다.')
            return
        self.project.add_inputs([path])
        self.panel_shown()
        self.open(path,0)
        self.note.set(f'{path.name} · 측정값 자동 읽기에서 넘어왔습니다. 축척을 확인한 뒤 측정하세요.')

    def clear_image(self):
        self.cancel_probe()
        self.key=self.path=self.raster=self.draft=None
        self.pages=0
        self.filename.set('')
        self.readout.set('')
        self.pending=[]
        self.cal_clicks=False
        self.view.set_image(None)
        self.page_picker.pack_forget()
        self.page_label.pack_forget()
        self.sync()
        self.ocr_label.configure(text='')
        self.note.set('측정할 이미지를 추가하세요.')
        self.refresh_state()

    def add(self):
        files=filedialog.askopenfilenames(parent=self.parent.winfo_toplevel(),title='원본 FIB/SEM 이미지 선택',
                                           filetypes=[('현미경 이미지','*.png *.jpg *.jpeg *.jfif *.tif *.tiff *.bmp *.webp'),('모든 파일','*')])
        if files:
            files=[Path(s).resolve() for s in files if Path(s).suffix.lower() in FORMATS]
            if not files:
                self.note.set('PNG·JPEG·TIFF·BMP·WebP 이미지를 선택하세요.')
                return
            self.project.add_inputs(files)
            self.panel_shown()
            if files[0] in self.files and self.path!=files[0]:
                self.open(files[0],0)

    def open(self,path,page):
        # Use the case's own entry for this file: the same file can arrive as a short
        # 8.3 path (C:/Users/ABCDEF~1/...) or with different letter case on Windows.
        path=Path(path)
        key=os.path.normcase(str(core.settled(path)))
        path=next((f for f in self.files if os.path.normcase(str(core.settled(f)))==key),path)
        try:
            raster,digest,count=load_raster(path,page)
        except (OSError,ValueError,EOFError,Image.DecompressionBombError) as exc:
            self.clear_image()
            self.note.set(f'{path.name} 열기 실패 · {exc}')
            return
        self.cancel_probe()
        self.path,self.raster,self.pages=path,raster,count
        self.key=(str(path),page,digest)
        self.draft=self.drafts.setdefault(self.key,Draft())
        self.pending=[]
        self.cal_clicks=False
        self.hover_point=None
        self.readout.set('')
        self.page.set(str(page+1))
        if path in self.files:
            self.picker.current(self.files.index(path))
        self.page_picker.configure(values=[str(n+1) for n in range(count)])
        if count>1:
            self.page_label.pack(side='left');self.page_picker.pack(side='left')
        else:
            self.page_label.pack_forget();self.page_picker.pack_forget()
        self.view.set_image(raster)
        self.sync()
        self.tabs.select(self.cal_tab if self.draft.dirty else self.mark_tab)
        self.refresh_state()
        if not self.draft.footer:
            self.note.set('이미지 하단의 축척을 읽는 중입니다. 직접 양 끝점을 지정할 수도 있습니다.')
            self.ocr_label.configure(text='하단 정보 판독 중…')
            self.future=self.pool.submit(read_footer,raster)
            self.timer=self.parent.after(120,self.check_probe)
        else:
            self.footer_summary()
            self.note.set('이미지의 저장 전 작업을 불러왔습니다.')

    def cancel_probe(self):
        if self.timer is not None:
            self.parent.after_cancel(self.timer);self.timer=None
        if self.future is not None:
            self.future.cancel();self.future=None

    def check_probe(self):
        self.timer=None
        if not self.future.done():
            self.timer=self.parent.after(160,self.check_probe)
            return
        try:
            self.draft.footer=self.future.result()
        except Exception as exc:
            self.draft.footer={'error':str(exc),'candidates':[]}
        self.future=None
        items=self.draft.footer.get('candidates',[])
        if len(items)==1 and not self.draft.manual and not self.draft.scale:
            candidate=items[0]
            self.draft.points=list(candidate['points'])
            self.draft.value=str(candidate['value']).removesuffix('.0')
            self.draft.unit=candidate['unit']
            self.draft.source=('하단 OCR + 녹색 스케일바' if candidate.get('method')=='green' else '하단 OCR + 스케일바')
            self.sync()
            self.note.set('금색 두 끝점과 입력된 숫자·단위를 원본 하단에서 확인한 뒤 축척을 적용하세요.')
            self.zoom_footer()
        elif self.draft.footer.get('green_points') and not self.draft.manual and not self.draft.scale:
            self.draft.points=list(self.draft.footer['green_points'])
            self.draft.source='녹색 스케일바 + 수동 길이'
            self.draft.value=self.draft.unit=''
            self.sync()
            self.zoom_footer()
            self.note.set('녹색 바의 끝점을 표시했습니다. 바 바로 위의 길이와 단위를 원본에서 확인해 직접 입력하세요.')
        elif not self.draft.manual and not self.draft.scale:
            self.note.set('축척 후보가 하나로 확인되지 않았습니다. 하단을 확대해 스케일바 양 끝점과 길이를 직접 지정하세요.')
        d=self.draft
        hfw=d.footer.get('hfw_nm')
        if d.scale and not d.dirty and d.scale.method!='HFW' and hfw and abs(d.scale.x_nm*self.raster.width/hfw-1)>.03:
            d.dirty=d.needs_crosscheck=True
            self.pending=[]
            self.tabs.select(self.cal_tab)
            self.note.set('추가로 판독한 HFW와 적용한 축척이 3% 이상 다릅니다. 하단 원본을 확인하고 축척을 다시 적용하세요.')
        self.footer_summary()
        self.refresh_state()

    def footer_summary(self):
        f=self.draft.footer
        texts=' · '.join(t['text'] for t in f.get('texts',[]))
        hfw=f.get('hfw_nm')
        label=('하단 OCR (참고)\n'+texts[:180]) if texts else '하단 OCR 판독 없음 · 수동 지정 가능'
        if f.get('green_count'):
            label='녹색 바 · 바 위의 숫자와 단위를 확인하세요.\n'+label
        if hfw:
            label+=f'\nHFW 후보 {hfw:g} nm'
        self.ocr_label.configure(text=label)

    def sync(self):
        self.loading=True
        d=self.draft or Draft()
        try:
            for var,v in [(self.value,d.value),(self.unit,d.unit),(self.method,d.method),(self.ratio,d.ratio)]:
                var.set(v)
        finally:
            self.loading=False

    def edit(self,*_):
        d=self.draft
        if self.loading or d is None:return
        new_method=self.method.get()
        if d.method!=new_method:
            d.points=[]
            d.value=''
            self.pending=[]
            self.cal_clicks=False
            if new_method==HFW and d.footer.get('hfw_nm'):
                d.value=f"{d.footer['hfw_nm']:g}";d.unit='nm'
            d.method=new_method
            self.sync()
        d.value,d.unit,d.ratio=self.value.get(),self.unit.get(),self.ratio.get()
        d.dirty=d.manual=True
        if d.source.startswith('하단 OCR'):
            d.source='스케일바 · 사용자 확인/편집'
        self.pending=[]
        self.refresh_state()

    def zoom_footer(self):
        if self.raster is None:return
        w,h=self.raster.size
        pts=self.draft.points
        if len(pts)==2 and self.draft.method==BAR:
            aa,bb=pts
            left,right=sorted((aa[0],bb[0]))
            pad=max(12,(right-left)*.16)
            upper_pad=max(pad,h*.12) if self.draft.footer.get('green_count') else pad
            self.view.fit((max(0,left-pad),max(0,min(aa[1],bb[1])-upper_pad),
                           min(w,right+pad),min(h,max(aa[1],bb[1])+pad)))
        else:
            self.view.fit((0,h*.82,w,h))

    def pick_reference(self):
        if not self.draft:return
        self.draft.manual=self.draft.dirty=True
        self.draft.method=BAR
        self.draft.source='수동 스케일바'
        self.draft.points=[]
        self.cal_clicks=True
        self.pending=[]
        self.sync()
        self.note.set('스케일바의 첫 번째 끝점 중심을 클릭하세요. 휠로 확대하고 오른쪽 버튼으로 끌어 이동합니다.')
        self.refresh_state()

    def clicked(self,p):
        d=self.draft
        if not d:return
        if self.cal_clicks:
            d.points.append(p)
            if len(d.points)==2:
                self.cal_clicks=False
                self.note.set('기준 길이와 단위를 입력하고 축척 확인·적용을 누르세요.')
            else:
                self.note.set('스케일바의 반대쪽 끝점 중심을 클릭하세요.')
            self.refresh_state()
            return
        if not d.scale or d.dirty or self.tabs.select()!=str(self.mark_tab):
            self.note.set('축척 설정에서 양 끝점을 지정하고 길이·단위를 확인해 적용하세요.')
            return
        self.pending.append(p)
        mode=self.mode.get()
        if len(self.pending)==MODES[mode]:
            try:
                measure(mode,self.axis.get(),self.pending,d.scale)
            except ValueError as exc:
                self.pending.pop()
                self.note.set(str(exc));self.refresh_state();return
            d.rows.append((mode,self.axis.get(),tuple(self.pending)))
            self.pending=[]
            self.note.set('측정값을 추가했습니다. 다음 위치를 클릭하거나 결과를 저장하세요.')
        self.refresh_state()

    def apply(self):
        d=self.draft
        if not d or self.raster is None:return
        hfw=d.method==HFW
        w,h=self.raster.size
        points=[(-.5,0),(w-.5,0)] if hfw else d.points
        if len(points)!=2:
            self.note.set('먼저 원본 스케일바의 양 끝점을 지정하세요.')
            return
        try:
            scale=Scale.make('HFW' if hfw else d.source,points,d.value,d.unit,d.ratio)
            for mode,axis,pts in d.rows:
                measure(mode,axis,pts,scale)
        except (ValueError,OverflowError) as exc:
            self.note.set(str(exc));return
        question=[]
        if hfw:
            question.append('HFW는 현재 프레임 전체 가로폭에 해당해야 합니다. 원본 좌우가 잘리거나 여백이 추가되지 않았는지 확인하세요.')
        f=d.footer.get('hfw_nm')
        if f and not hfw and abs(scale.x_nm*w/f-1)>.03:
            question.append(f'하단 HFW({f:g} nm)와 스케일바 환산 시야폭({scale.x_nm*w:.5g} nm)이 3% 이상 다릅니다. 원본 자르기·끝점·단위를 확인하세요.')
        if scale.ratio!=1:
            question.append(f'Y/X 보정 {scale.ratio:g}을 모든 거리와 각도에 적용합니다. 이 비율이 해당 단면의 실제 측정축과 맞는지 확인하세요.')
        if d.rows and scale!=d.scale:
            question.append(f'기존 측정 {len(d.rows)}개를 같은 원본 좌표에서 새 축척으로 다시 계산합니다.')
        if question and not messagebox.askyesno('축척 확인','\n\n'.join(question)+'\n\n이 조건으로 적용할까요?',parent=self.parent.winfo_toplevel(),default='no'):
            return
        d.scale=scale;d.dirty=False;d.manual=True;d.needs_crosscheck=False
        self.pending=[];self.cal_clicks=False
        self.tabs.select(self.mark_tab);self.view.fit()
        self.note.set('측정할 점을 순서대로 클릭하세요. 휠 확대 · 오른쪽 끌기 이동 · Esc 진행 중 취소')
        self.refresh_state()

    def revert(self):
        d=self.draft
        if not d or not d.scale:return
        if d.needs_crosscheck:
            self.note.set('새로 확인된 HFW와 차이가 있습니다. 축척을 확인하고 다시 적용하세요.')
            return
        s=d.scale
        d.method=HFW if s.method=='HFW' else BAR
        d.points=[] if d.method==HFW else list(s.points)
        d.value,d.unit,d.ratio,d.source=str(s.label_value),s.label_unit,str(s.ratio),s.method
        d.dirty=False;self.cal_clicks=False;self.pending=[]
        self.sync();self.tabs.select(self.mark_tab);self.refresh_state()
        self.note.set('확정해 둔 축척으로 돌아왔습니다.')

    def finish_trace(self):
        mode=self.mode.get()
        d=self.draft
        if mode not in TRACED or not d or not d.scale or d.dirty or self.tabs.select()!=str(self.mark_tab):
            return
        try:
            measure(mode,'',self.pending,d.scale)
        except ValueError as exc:
            self.note.set(str(exc));return
        d.rows.append((mode,'',tuple(self.pending)))
        self.pending=[]
        self.note.set('윤곽 측정값을 추가했습니다.')
        self.refresh_state()

    def undo_trace(self):
        if self.mode.get() in TRACED and self.pending:
            self.pending.pop()
            self.refresh_state()

    def change_mode(self,*_):
        self.axis.set(AXES[1] if self.mode.get()=='Depth · 깊이' else AXES[0])
        self.reset_clicks()

    def reset_clicks(self,*_):
        self.pending=[]
        if self.cal_clicks and self.draft:
            self.draft.points=[]
        self.cal_clicks=False
        self.refresh_state()

    def refresh_state(self):
        d=self.draft
        ok=bool(d and d.scale and not d.dirty)
        self.scale_info.set((f'X {d.scale.x_nm:.6g} · Y {d.scale.y_nm:.6g} nm/px'
                            +(' · 검증한 Y/X 보정' if d.scale.ratio!=1 else ' · 영상면 / 정사각 픽셀')) if ok else '축척 미확정 · 실측값 저장 대기')
        ref=''
        if d and d.method==HFW:
            ref='원본 프레임 전체 가로폭을 사용합니다.'
        elif d and len(d.points)==2:
            span=math.dist(*d.points)
            ref=f'기준선 {span:.2f} px'
            if span>=2:
                ref+=f' · 1 px는 기준선의 {100/span:.2g}%'
        elif d:
            ref=f'끝점 {len(d.points)} / 2'
        if d and d.unit in UNITS and d.value and d.method==BAR:
            try:
                nm=float(d.value)*UNITS[d.unit]
                if math.isfinite(nm) and nm>0 and d.unit!='nm':
                    ref+=f'\n{d.value} {d.unit} = {nm:,.12g} nm'
            except ValueError:
                pass
        self.ref_info.set(ref)
        self.ref_button.configure(state='normal' if d and d.method==BAR else 'disabled')
        self.apply_button.configure(state='normal' if d else 'disabled')
        self.axis_picker.configure(state='readonly' if MODES[self.mode.get()]==2 else 'disabled')
        self.save_button.configure(state='normal' if ok and d.rows else 'disabled')
        mode=self.mode.get();i=len(self.pending)
        steps={ANGLE:['첫 번째 선 위의 점','각의 꼭짓점','두 번째 선 위의 점'],
               TAPER:['기준선 시작점','기준선 끝점','측벽 시작점','측벽 끝점']}
        names=steps.get(mode,['시작점','끝점'])
        if mode in TRACED:
            enough=i >= (3 if mode==AREA else 2)
            self.finish_button.configure(state='normal' if ok and enough else 'disabled')
            self.undo_point.configure(state='normal' if i else 'disabled')
            self.prompt.set(f'{i}점 지정 · 경계를 따라 클릭하고 윤곽 확정')
            if not self.tracebar.winfo_manager():
                self.tracebar.pack(fill='x',before=self.table)
        else:
            self.tracebar.pack_forget()
            self.prompt.set(f'{i+1}/{len(names)} · {names[i]} 클릭'+(' · 두 선의 예각' if mode==TAPER else ''))
        self.table.delete(*self.table.get_children())
        if d:
            for n,(kind,axis,pts) in enumerate(d.rows,1):
                value=display(*measure(kind,axis,pts,d.scale)) if ok else '축척 대기'
                self.table.insert('','end',iid=str(n),values=(n,kind.split(' ·')[0],value))
        self.view.repaint()

    def hover(self,p):
        self.hover_point=p
        msg=''
        if p is not None and self.raster is not None:
            msg=f'{self.view.zoom*100:.0f}%   x {p[0]:.2f} · y {p[1]:.2f} px'
            if self.pending and self.draft.scale and len(self.pending)+1==MODES[self.mode.get()]:
                try:
                    msg+='   '+display(*measure(self.mode.get(),self.axis.get(),[*self.pending,p],self.draft.scale))
                except ValueError:
                    pass
        self.readout.set(msg)
        self.view.delete('cursor')
        if p is not None and (self.pending or self.cal_clicks):
            x,y=self.view.screen(p)
            self.view.create_line(x-9,y,x+9,y,fill='white',tags='cursor')
            self.view.create_line(x,y-9,x,y+9,fill='white',tags='cursor')
            pts=self.draft.points if self.cal_clicks else self.pending
            if pts and not (self.mode.get()==TAPER and len(pts)==2 and not self.cal_clicks):
                end=p
                if not self.cal_clicks and self.mode.get() not in (TAPER,ANGLE):
                    end=segments(self.mode.get(),self.axis.get(),[pts[-1],p])[0][1]
                self.view.create_line(*self.view.screen(pts[-1]),*self.view.screen(end),fill='#f4c46c',dash=(4,3),tags='cursor')

    def overlay(self):
        d=self.draft
        if not d:return
        v=self.view
        def dot(p,col):
            x,y=v.screen(p);v.create_oval(x-3,y-3,x+3,y+3,outline=col,width=2)
        if d.method==BAR and d.points:
            for p in d.points:dot(p,'#ffc765')
            if len(d.points)==2:v.create_line(*v.screen(d.points[0]),*v.screen(d.points[1]),fill='#ffc765',dash=(4,3))
        for n,(kind,axis,pts) in enumerate(d.rows,1):
            col='#ffd369' if str(n) in self.table.selection() else '#43e3d2'
            for a,b in segments(kind,axis,pts):
                v.create_line(*v.screen(a),*v.screen(b),fill=col,width=2)
                dot(a,col);dot(b,col)
            x,y=v.screen(pts[-1])
            label=f'{n}  '+(display(*measure(kind,axis,pts,d.scale)) if not d.dirty else '축척 대기')
            text=v.create_text(x+5,y-4,anchor='sw',text=label,fill='white')
            box=v.create_rectangle(v.bbox(text),fill='#203c3b',outline='')
            v.tag_lower(box,text)
        for p in self.pending:dot(p,'#ffc765')
        if self.mode.get() in TRACED:
            for a,b in zip(self.pending,self.pending[1:]):
                v.create_line(*v.screen(a),*v.screen(b),fill='#ffc765',width=2)
            return
        if self.pending and len(self.pending)>=2:
            v.create_line(*v.screen(self.pending[0]),*v.screen(self.pending[1]),fill='#ffc765',width=2)

    def remove(self):
        selected=self.table.selection()
        if self.draft and selected:
            self.draft.rows.pop(int(selected[0])-1);self.refresh_state()

    def save(self):
        if self.draft is None:return
        if self.future and not self.draft.footer:
            if not messagebox.askyesno('수동 축척으로 저장','하단 정보 자동 판독이 아직 진행 중입니다. 직접 확인한 축척으로 저장할까요?',parent=self.parent.winfo_toplevel(),default='no'):
                return
        try:
            folder=export(self.project,self.path,self.key[1],self.key[2],self.raster,self.draft)
        except (OSError,ValueError,OverflowError) as exc:
            self.note.set(f'결과 저장 실패 · {exc}');return
        self.note.set('측정값 CSV · 측정선 PNG · 원본 좌표 JSON 저장 완료 · '+folder.name)

    def save_picture(self,target=None):
        """Save the image with the measured lines and values to a folder and format the user picks."""
        if self.draft is None:return None
        try:
            measured_rows(self.draft)
        except (ValueError,OverflowError) as exc:
            self.note.set(f'이미지 저장 실패 · {exc}');return None
        prefs=core.user_dir()/'metrology_image.json'
        try:
            last=json.loads(prefs.read_text('utf-8'))
        except (OSError,ValueError):
            last={}
        if target is None:
            folder=last.get('folder') if last.get('folder') and Path(last['folder']).is_dir() else str(self.project.output_dir('metrology'))
            kind=last.get('suffix','.jpg')
            types=sorted(IMAGE_TYPES,key=lambda t:t[1]!='*'+kind)
            target=filedialog.asksaveasfilename(parent=self.parent.winfo_toplevel(),title='측정값 표시 이미지 저장',
                                                initialdir=folder,initialfile=f'{self.path.stem}_측정{kind}',
                                                defaultextension=kind,filetypes=types)
            if not target:return None
        try:
            saved=save_image(self.raster,self.draft,target,[self.path],self.project)
        except (OSError,ValueError,OverflowError) as exc:
            self.note.set(f'이미지 저장 실패 · {exc}');return None
        try:
            prefs.parent.mkdir(parents=True,exist_ok=True)
            prefs.write_text(json.dumps({'folder':str(saved.parent),'suffix':saved.suffix.lower()},ensure_ascii=False),'utf-8')
        except OSError:
            pass
        self.note.set(f'측정값 표시 이미지 저장 완료 · {saved}')
        return saved

    def close_panel(self):
        self.cancel_probe()
        self.pool.shutdown(wait=False,cancel_futures=True)
        self.view.shutdown()


def read_footer(raster):
    from scale_footer import analyze_footer
    return analyze_footer(raster)


def build_panel(parent,project,tool):
    return Metrology(parent,project,tool)


if __name__=='__main__':
    from suite.core import Project,load_context
    root=tk.Tk();root.title('직접 측정')
    root.geometry('1060x740');theme.apply(root)
    app=build_panel(root,Project(load_context()['project_dir']),None)
    def quit_app():
        app.close_panel();root.destroy()
    root.protocol('WM_DELETE_WINDOW',quit_app);root.mainloop()
