import csv
import json
import math
import sys
import tempfile
import time
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image
import os
os.environ.setdefault('ANALYSIS_PRELAUNCH','0')  # hubs in checks start EDS only when a check asks for it

BASE=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(BASE),str(BASE/'modules/metrology'),str(BASE/'modules/comparison')]
from measure_math import PATH,AREA,TAPER,ANGLE,MODES,AXES,Scale,measure
from comparison_data import compare_values,read_records,save_report,summary,physical_views
from suite.core import Project
from suite.ui import Hub

CD=next(iter(MODES))
SAMPLES=BASE/'checks/samples/Comparison'


def until(check,root):
    deadline=time.monotonic()+90
    while time.monotonic()<deadline:
        root.update()
        if check():return
        time.sleep(.04)
    raise AssertionError('OCR 시간 초과')


class ComparisonMath(unittest.TestCase):
    def test_anisotropic_concave_polygon_and_reversed_winding(self):
        scale=Scale.make('bar',[(0,0),(100,0)],200,'nm',3)
        pts=[(1,1),(5,1),(5,3),(3,3),(3,5),(1,5)]
        for q in (pts,pts[::-1],pts[2:]+pts[:2]):
            self.assertEqual(measure(AREA,'',q,scale),(144,'nm²'))
        self.assertEqual(measure(PATH,'',[(0,0),(3,0),(3,4)],scale),(30,'nm'))

    def test_zero_intersecting_and_overlapping_boundaries(self):
        s=Scale.make('bar',[(0,0),(100,0)],100,'nm')
        for pts in [[(0,0),(1,0)],[(0,0),(4,0),(2,0)],[(0,0),(4,4),(0,4),(4,0)],
                    [(0,0),(3,0),(3,0),(3,3)],[(0,0),(6,0),(4,0),(4,3)],[(0,0),(2,0),(2,2),(0,0)]]:
            with self.assertRaises(ValueError):measure(AREA,'',pts,s)
        for pts in [[(0,0)],[(0,0),(0,0)],[(0,0),(math.inf,2)]]:
            with self.assertRaises(ValueError):measure(PATH,'',pts,s)

    def test_common_physical_view_preserves_both_axes(self):
        m=dict(mode=AREA,axis='',points=[(10,10),(60,10),(60,30),(10,30)])
        a=dict(measurement=m,calibration=dict(x_nm=1.,y_nm=3.))
        b=dict(measurement=m,calibration=dict(x_nm=.5,y_nm=.5))
        views,pitch=physical_views([a,b],[(760,300),(750,305)])
        for side,(sx,sy,ox,oy) in zip([a,b],views):
            self.assertAlmostEqual(side['calibration']['x_nm']/sx,pitch)
            self.assertAlmostEqual(side['calibration']['y_nm']/sy,pitch)
        self.assertIsNone(physical_views([None,b],[(400,300)]*2))

    def test_direction_sign_zero_and_angle(self):
        def m(v,mode=CD,axis=AXES[0],unit='nm'):
            return dict(value=v,mode=mode,axis=axis,unit=unit)
        self.assertEqual(compare_values(m(80),m(100))['percent'],25)
        self.assertEqual(compare_values(m(100),m(80))['difference'],-20)
        self.assertEqual(compare_values(m(80),m(80))['percent'],0)
        self.assertIsNone(compare_values(m(0),m(1))['percent'])
        a,b=m(12,TAPER,'','°'),m(18,TAPER,'','°')
        self.assertEqual(compare_values(a,b)['difference'],6)
        self.assertIsNone(compare_values(a,b)['percent'])
        for incompatible in (m(80,axis=AXES[1]),m(80,mode=PATH),m(80,unit='nm²')):
            with self.assertRaises(ValueError):compare_values(m(100),incompatible)
        with self.assertRaises(ValueError):compare_values(a,m(18,ANGLE,'','°'))

    def test_same_frame_pair_requires_distinct_regions(self):
        a=dict(sha256='x',frame=1,measurement=None,pin=(12,13))
        with self.assertRaises(ValueError):summary(a,a,'메모')
        self.assertIsNone(summary(a,dict(a,pin=(14,15)),'메모'))
        self.assertIsNone(summary(a,dict(a,frame=2),'메모'))
        with self.assertRaises(ValueError):summary(a,dict(a,frame=2),'')
        line=dict(mode=CD,axis=AXES[0],unit='nm',value=1,points=[(0,0),(1,0)])
        with self.assertRaises(ValueError):summary(dict(a,measurement=line),dict(a,measurement=dict(line,points=line['points'][::-1])),'')
        with self.assertRaises(ValueError):summary(dict(a,measurement=line),dict(a,frame=2),'관찰')

    def test_atomic_failure_and_excel_safe_observation(self):
        with tempfile.TemporaryDirectory() as t:
            project=Project.create(t,'저장')
            a=dict(image='A.png',sha256='a',frame=1,measurement=None,pin=None,row_number=None)
            b=dict(a,image='B.png',sha256='b')
            img=Image.new('RGB',(20,20))
            with patch('comparison_data.comparison_png',side_effect=OSError('disk')),self.assertRaises(OSError):
                save_report(project,[a,b],[img,img],'기록')
            self.assertEqual(list(project.output_dir('comparison').iterdir()),[])
            p=save_report(project,[a,b],[img,img],'=1+1')
            with (p/'비교표.csv').open(encoding='utf-8-sig') as f:self.assertEqual(list(csv.reader(f))[1][-1],"'=1+1")
            self.assertEqual(json.loads((p/'비교기록.json').read_text('utf-8'))['observation'],'=1+1')


class OverlayComparison(unittest.TestCase):
    """Two images of the same place: align, overlay, difference, paired measurements."""

    def pictures(self,folder):
        import shutil
        a,b=Path(folder)/'정상.png',Path(folder)/'불량.png'
        src=sorted(SAMPLES.glob('*.png'))
        shutil.copyfile(src[0],a)
        with Image.open(src[0]) as im:                           # the same place, taken a little off, with a bump
            from PIL import ImageDraw
            moved=Image.new('RGB',im.size,(70,74,80));moved.paste(im.convert('RGB').crop((0,0,im.width-12,im.height)),(12,-5))
            moved.paste(im.convert('RGB').crop((0,385,im.width,im.height)),(0,385))  # the footer stays put
            ImageDraw.Draw(moved).ellipse((300,120,360,170),fill=(200,205,205))
            moved.save(b)
        return a,b

    def test_alignment_difference_values_and_saved_record(self):
        import pair_compare as pc
        from suite import case_results as cr
        from suite.case_pptx import build_pptx
        with tempfile.TemporaryDirectory() as t:
            project=Project.create(t,'겹쳐 비교')
            a_path,b_path=self.pictures(t)
            a,b=pc.open_picture(a_path),pc.open_picture(b_path)
            (dx,dy),score=pc.auto_align(a,b)
            self.assertAlmostEqual(dx,-12,delta=1.5);self.assertAlmostEqual(dy,5,delta=1.5)
            aligned,mask=pc.warp_b(a,b,1.0,(dx,dy))
            _,same=pc.difference(a.image,a.image,Image.new('L',a.image.size,255),30)
            self.assertEqual(same,0)
            _,moved=pc.difference(a.image,b.image.convert('RGB'),Image.new('L',a.image.size,255),30)
            _,fixed=pc.difference(a.image,aligned,mask,30)
            self.assertLess(fixed,moved)                             # lining up removes most of the difference
            # Scale: px until known, nm with a scale; the B ratio follows the two scales.
            row=pc.PairRow('가로',[[100,70],[260,70]],[[112,65],[292,65]])
            self.assertEqual(pc.row_values(row,a,b)[:2],(160,180))
            a.scale=Scale.make('bar',[(620,454),(820,454)],100,'nm')
            b.scale=Scale.make('bar',[(620,454),(720,454)],100,'nm')
            self.assertEqual(pc.ratio_of(a,b),2.0)
            va,vb,diff,pct=pc.row_values(row,a,b)
            self.assertAlmostEqual(va,80);self.assertAlmostEqual(vb,180);self.assertAlmostEqual(pct,125)
            b.scale=None
            self.assertIsNone(pc.row_values(row,a,b)[2])               # nm vs px: no difference computed
            b.scale=a.scale
            folder,percent,table=pc.save_pair(project,a,b,1.0,(dx,dy),[row,pc.PairRow('세로',[[180,70],[180,150]],None)],76.5,'측벽 두꺼움',roles={'a':'normal','b':'defect'})
            self.assertEqual({f.name for f in folder.iterdir()},{'나란히.png','겹쳐보기.png','차이_강조.png','측정값_비교.csv','겹쳐비교기록.json'})
            record=json.loads((folder/'겹쳐비교기록.json').read_text('utf-8'))
            self.assertEqual(record['alignment']['offset_px'],[dx,dy])
            self.assertEqual(record['measurements'][0]['percent'],12.5)
            self.assertIsNone(record['measurements'][1]['b_value'])
            with (folder/'측정값_비교.csv').open(encoding='utf-8-sig') as f:
                rows=list(csv.reader(f))
            self.assertEqual(rows[0][9],'차이(B−A)')
            self.assertEqual(rows[1][9],'10.0')
            status=cr.case_status(project)['comparison']
            self.assertTrue(status['done'])
            self.assertIn('가장 큰 변화 #1 +12.5%',status['summary'])
            from openpyxl import load_workbook
            self.assertIn('두 장 겹쳐 비교',load_workbook(cr.build_report(project)).sheetnames)
            from pptx import Presentation
            text=' '.join(sh.text_frame.text for slide in Presentation(build_pptx(project)).slides for sh in slide.shapes if sh.has_text_frame)
            self.assertIn('같은 위치 정상·불량 두 장 비교',text)
            Image.new('RGB',(5,5)).save(a_path)                        # original changed: not saved with old data
            with self.assertRaises(ValueError):
                pc.save_pair(project,a,b,1.0,(dx,dy),[],76.5,'')

    def test_screen_align_modes_measure_import_and_save(self):
        with tempfile.TemporaryDirectory() as t:
            project=Project.create(t,'겹쳐 화면')
            a_path,b_path=self.pictures(t)
            project.add_inputs([a_path,b_path])
            # A direct-measurement record for both pictures (as 직접 측정 saves it).
            sys.path.insert(0,str(BASE/'modules/metrology'))
            from measure_io import export,load_raster
            from types import SimpleNamespace
            for path,points in ((a_path,[(100,110),(260,110)]),(b_path,[(112,105),(272,105)])):
                raster,digest,_=load_raster(path,0)
                state=SimpleNamespace(scale=Scale.make('bar',[(620,454),(820,454)],100,'nm'),dirty=False,
                                      rows=[(CD,'가로',points)],footer={})
                export(project,path,0,digest,raster,state)
            root=tk.Tk();root.geometry('1400x900');hub=Hub(root,t)
            try:
                hub.tool_tree.selection_set('comparison');root.update()
                app=hub.active.app;app.show_pair();root.update()
                p=app.pair
                self.assertEqual((p.a.path,p.b.path),(a_path,b_path))     # the first two images are picked
                self.assertAlmostEqual(p.offset[0],-12,delta=1.5)
                self.assertIn('직접 측정 기록의 축척',p.info['a'].get())
                def click(side,point):
                    q=point if side=='a' else p.b_to_a(point)
                    x,y=p.to_screen(q);p.click(side,x,y);root.update()
                p.axis.set('세로')
                click('a',(180,70));click('a',(180,150))
                self.assertIn('이제 B에서',p.status.get())
                click('b',(192,62));click('b',(192,150))
                self.assertEqual(p.table.item('1','values')[:3],('세로','40 nm','44 nm'))
                self.assertEqual(p.table.item('1','values')[4],'+10.0%')
                for mode in ('겹쳐 보기','밀어 보기','차이 강조','나란히'):
                    p.mode.set(mode);p.mode_changed();root.update()
                    self.assertIsNotNone(p.views['o' if mode!='나란히' else 'a'].photo)
                self.assertNotIn('밝기 차이가 큰 부분',p.result.get())   # 149-2: removed from the screen
                p.nudge(1,0);self.assertAlmostEqual(p.offset[0],-11,delta=1.5)
                p.auto_align()
                p.import_records()
                self.assertEqual(len(p.table.get_children()),2)
                self.assertEqual(p.table.item('2','values')[:3],('가로','80 nm','80 nm'))
                p.note.set('측벽 기울기 차이')
                folder=p.save()
                record=json.loads((folder/'겹쳐비교기록.json').read_text('utf-8'))
                self.assertEqual(len(record['measurements']),2)
                self.assertEqual(record['note'],'측벽 기울기 차이')
                with patch('tkinter.messagebox.askyesno',return_value=True):hub.reset_button.invoke()
                self.assertEqual(list(project.output_dir('comparison').glob('*/겹쳐비교기록.json')),[])
            finally:
                with patch('tkinter.messagebox.askyesno',return_value=True):hub.request_close()


class PairMeasurePane149(unittest.TestCase):
    """뮤즈 149-2 (쥬드님 실사용): 두 장 겹쳐 비교의 ‘밝기 차이가 큰 부분 %’·‘같은 위치 측정 A vs B’를 어떻게 쓰는지 모름 →
    오른쪽에 A·B를 함께 보는 직접 측정 칸(왼쪽 보기와 상관없이), 다음에 할 일을 알려 주는 단계 안내, % 줄 삭제."""

    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        t=self.tmp.name
        self.project=Project.create(t,'오른쪽 측정')
        self.a_path,self.b_path=OverlayComparison.pictures(None,t)
        self.project.add_inputs([self.a_path,self.b_path])
        self.root=tk.Tk();self.root.geometry('1400x900')
        self.hub=Hub(self.root,t)
        self.hub.tool_tree.selection_set('comparison');self.root.update()
        app=self.hub.active.app;app.show_pair();self.root.update()
        self.p=app.pair

    def tearDown(self):
        with patch('tkinter.messagebox.askyesno',return_value=True):self.hub.request_close()
        self.tmp.cleanup()

    def click(self,side,point):
        p=self.p
        q=point if side=='a' else p.b_to_a(point)
        x,y=p.to_screen(q,'measure');p.click('m'+side,x,y);self.root.update()

    def test_right_pane_shows_both_images_in_every_view(self):
        p=self.p
        for mode in ('겹쳐 보기','밀어 보기','차이 강조','나란히'):
            p.mode.set(mode);p.mode_changed();self.root.update()
            for name in ('ma','mb'):
                self.assertIsNotNone(p.views[name].photo,(mode,name))
                self.assertTrue(p.views[name].canvas.winfo_ismapped(),(mode,name))
        self.assertIn('직접 측정',p.measure_box.cget('text'))

    def test_measure_on_the_right_while_the_left_shows_the_overlay(self):
        """왼쪽은 ‘겹쳐 보기’ 그대로, 오른쪽 A·B 칸에 두 점씩 → 표에 값·차이·변화율 (수정 전: ‘나란히’에서만 측정)."""
        p=self.p
        p.mode.set('겹쳐 보기');p.mode_changed();self.root.update()
        self.assertTrue(p.steps.get().startswith('①'),p.steps.get())
        p.axis.set('세로')
        self.click('a',(180,70))
        self.assertIn('1/2',p.steps.get())
        self.click('a',(180,150))
        self.assertTrue(p.steps.get().startswith('② 오른쪽'),p.steps.get())
        self.click('b',(192,62))
        self.assertIn('(1/2)',p.steps.get())
        self.click('b',(192,150))
        self.assertEqual(p.table.item('1','values')[0],'세로')       # no measurement record here: px or nm (footer)
        self.assertEqual(p.table.item('1','values')[4],'+10.0%')
        self.assertEqual(p.mode.get(),'겹쳐 보기')
        self.assertIn('비교 1개 완료',p.steps.get())

    def test_right_pane_zoom_is_its_own(self):
        p=self.p
        stage=dict(p.tf['stage'])
        p.zoom_at(1.25,50,50,'measure')
        self.assertEqual(p.tf['stage']['zoom'],stage['zoom'])
        self.assertNotEqual(p.tf['measure']['zoom'],stage['zoom'])
        p.fit('measure');self.root.update()
        self.assertFalse(p.tf['measure']['moved'])

    def test_no_brightness_percent_line_and_overlay_click_points_right(self):
        p=self.p
        p.mode.set('차이 강조');p.mode_changed();self.root.update()
        self.assertNotIn('밝기 차이',p.result.get())
        x,y=p.to_screen((100,100));p.click('o',x,y)
        self.assertIn('오른쪽',p.status.get())

    def test_guide_says_where_to_measure(self):
        guide=json.loads((BASE/'modules/comparison/guide.json').read_text('utf-8'))
        text=' '.join(t for _h,t in guide['steps'])
        self.assertIn('오른쪽',text)
        self.assertIn('직접 측정',text)


class PairMeasureFits157(unittest.TestCase):
    """피클 #157 (bdf87d9 차단): 허브 기본 창 1320×850에서 오른쪽 직접 측정 칸 아래 표가 0행, 아래 버튼 4개가 눌려 글자가
    잘림 — 측정을 해도 결과를 볼 수 없음.  수정: 버튼·표(3행 이상)·줄을 먼저 자리 잡고 두 그림이 남는 높이를 씀."""

    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        t=self.tmp.name
        self.project=Project.create(t,'오른쪽 측정 크기')
        a,b=OverlayComparison.pictures(None,t)
        self.project.add_inputs([a,b])
        self.root=tk.Tk()
        self.hub=Hub(self.root,t)
        self.size('1320x850')
        self.hub.tool_tree.selection_set('comparison');self.root.update()
        app=self.hub.active.app;app.show_pair();self.root.update()
        self.p=app.pair
        for i in range(5):
            self.p.table.insert('','end',iid=f'r{i}',text=str(i+1),values=('세로','100','110','+10','+10.0%',''))
        self.settle()

    def tearDown(self):
        with patch('tkinter.messagebox.askyesno',return_value=True):self.hub.request_close()
        self.tmp.cleanup()

    def size(self,g):
        self.root.geometry(g+'+0+0');self.settle()

    def settle(self):
        for _ in range(4):
            self.root.update_idletasks();self.root.update()

    def rows_in_sight(self):
        t=self.p.table
        return sum(1 for i in range(5) if t.bbox(f'r{i}') and sum(t.bbox(f'r{i}')[1::2])<=t.winfo_height())

    def buttons(self):
        line=next(w for w in self.p.measure_box.pack_slaves()
                  if w.winfo_children() and all(c.winfo_class()=='TButton' for c in w.winfo_children())
                  and '선택 삭제' in [c.cget('text') for c in w.winfo_children()])
        return line.winfo_children()

    def test_default_window_shows_three_rows_full_buttons_and_both_pictures(self):
        if self.root.winfo_screenwidth()<1320 or self.root.winfo_screenheight()<850:
            self.skipTest('화면이 1320×850보다 작음 (CI 가상 화면) — 아래 높이별 검사가 같은 순서를 확인')
        self.assertEqual((self.root.winfo_width(),self.root.winfo_height()),(1320,850))
        self.assertGreaterEqual(self.rows_in_sight(),3)
        for b in self.buttons():
            self.assertGreaterEqual(b.winfo_height(),b.winfo_reqheight(),b.cget('text'))
        for name in ('ma','mb'):
            self.assertTrue(self.p.views[name].canvas.winfo_ismapped(),name)
            self.assertGreaterEqual(self.p.views[name].canvas.winfo_height(),80,name)

    def test_picture_names_sit_on_the_pictures(self):
        """그림 위 이름 줄을 없애고(높이 확보) 이름은 그림 왼쪽 위에 — A·B 어느 칸인지 그대로 보임."""
        p=self.p
        for name,side in (('ma','a'),('mb','b')):
            texts=[p.views[name].canvas.itemcget(i,'text') for i in p.views[name].canvas.find_all()
                   if p.views[name].canvas.type(i)=='text']
            self.assertIn(p.model[side+'_label'],texts,name)

    def test_at_any_height_buttons_and_pictures_first_the_table_gives_up_rows(self):
        """화면 크기와 상관없이 칸 높이만 바꿔 봄: 칸이 원하는 높이면 표 3행 · 버튼 제 높이 · 그림 80 px 이상.
        칸이 낮아지면(작은 창) 표만 행을 내주고 버튼·그림은 그대로 (수정 전: 그림이 먼저 자리 잡아 표 0행·버튼 눌림)."""
        p=self.p
        box=p.measure_box
        box.pack_forget()
        full=box.winfo_reqheight()
        seen=[]
        for h in (full,full-60,full-110):
            box.place(x=0,y=0,width=440,height=h);self.settle()
            for b in self.buttons():
                self.assertGreaterEqual(b.winfo_height(),b.winfo_reqheight(),(h,b.cget('text')))
            for name in ('ma','mb'):
                self.assertTrue(p.views[name].canvas.winfo_ismapped(),(h,name))
                self.assertGreaterEqual(p.views[name].canvas.winfo_height(),80,(h,name))
            seen.append(self.rows_in_sight())
        self.assertGreaterEqual(seen[0],3,seen)
        self.assertLess(seen[-1],seen[0],seen)


class OverlayPairRules(unittest.TestCase):
    """두 장 겹쳐 비교: A·B 각자의 방향·축척으로 값을 구하고, 같은 양일 때만 차이를 냄.
    화면 표·CSV·JSON·보고서 표가 같은 판단을 보임."""

    def setUp(self):
        import pair_compare as pc
        self.pc=pc
        self.tmp=tempfile.TemporaryDirectory()
        self.dir=Path(self.tmp.name)
        self.paths=[]
        for name,colour in (('A.png','gray'),('B.png','#7a7a7a')):
            path=self.dir/name
            Image.new('RGB',(400,300),colour).save(path)
            self.paths.append(path)

    def tearDown(self):
        self.tmp.cleanup()

    def pics(self,scale_a=None,scale_b=None):
        a,b=(self.pc.open_picture(p) for p in self.paths)
        a.scale,b.scale=scale_a,scale_b
        return a,b

    def check_outputs(self,a,b,rows):
        """Screen rule (compare_row) = saved CSV/JSON = case Excel = PPT: numbers and reasons."""
        from suite import case_results as cr
        from suite.case_pptx import build_pptx
        from openpyxl import load_workbook
        from pptx import Presentation
        import uuid
        project=Project.create(self.dir/uuid.uuid4().hex[:8],'규칙')
        # A normal, B defect, as ‘여러 장 비교’ assigns them (without roles the pair is saved as roles unknown, B − A)
        folder,_,table=self.pc.save_pair(project,a,b,1.0,(0,0),rows,76.5,'',roles={'a':'normal','b':'defect'})
        record=json.loads((folder/'겹쳐비교기록.json').read_text('utf-8'))
        with (folder/'측정값_비교.csv').open(encoding='utf-8-sig') as f:
            lines=list(csv.reader(f))[1:]
        shown=cr.overlay_rows(record)
        sheet=load_workbook(cr.build_report(project))['두 장 겹쳐 비교']
        excel=[['' if c.value is None else c.value for c in sheet[n]][:7] for n in range(6,6+len(rows))]
        slide=next(sl for sl in Presentation(build_pptx(project)).slides
                   if any(sh.has_text_frame and '같은 위치 정상·불량 두 장 비교' in sh.text_frame.text for sh in sl.shapes))
        cells=[[c.text for c in row.cells] for sh in slide.shapes if sh.has_table for row in sh.table.rows][1:]
        self.assertEqual(len(record['measurements']),len(rows))
        for n,(row,t,line,report) in enumerate(zip(rows,record['measurements'],lines,shown)):
            r=self.pc.compare_row(row,a,b)
            self.assertEqual((t['difference'],t['percent'],t['reason'],t['comparable']),
                             (r['difference'],r['percent'],r['reason'],r['comparable']))
            self.assertEqual(line[9],'' if r['difference'] is None else str(r['difference']))
            self.assertEqual(line[11],r['reason'])
            self.assertEqual(report[4]=='-',r['difference'] is None)
            self.assertEqual(report[6],r['reason'])
            self.assertEqual(excel[n],report)                       # case Excel shows the same row
            if n<5:self.assertEqual(cells[n],report)                # the slide table (first 5 rows) too
        return record

    def lines(self,*rows):
        """Saved direct-measurement lines: (mode, axis, points)."""
        from types import SimpleNamespace
        return [SimpleNamespace(rows=[dict(mode=m,axis=ax,points=pts) for m,ax,pts in rows])]

    def imported(self,a_lines,b_lines,a=None,b=None,**align):
        if a is None:a,b=self.pics()
        key=lambda pic:(pic.digest,1,pic.image.size)
        rows=self.pc.rows_from_records({key(a):self.lines(*a_lines),key(b):self.lines(*b_lines)},a,b,**align)
        return a,b,rows,[self.pc.compare_row(r,a,b) for r in rows]

    def test_1_same_axis_same_unit(self):
        a,b=self.pics()
        row=self.pc.PairRow('가로',[[10,10],[40,10]],[[10,10],[50,10]])
        r=self.pc.compare_row(row,a,b)
        self.assertEqual((r['a_value'],r['b_value'],r['difference'],r['reason']),(30,40,10,''))
        self.assertAlmostEqual(r['percent'],33.333,places=2)
        self.check_outputs(a,b,[row])

    def test_2_horizontal_vs_vertical_no_difference(self):
        """회귀: A 가로 30px vs B 세로 20px — 예전에는 B도 가로로 읽어 30 vs 30, 차이 0."""
        a,b=self.pics()
        row=self.pc.PairRow('가로',[[10,10],[40,10]],[[10,10],[10,30]],axis_b='세로')
        r=self.pc.compare_row(row,a,b)
        self.assertEqual((r['a_value'],r['b_value']),(30,20))
        self.assertIsNone(r['difference']);self.assertIsNone(r['percent'])
        self.assertEqual(r['reason'],'측정 방향이 달라 비교할 수 없음 (A 가로 · B 세로)')
        record=self.check_outputs(a,b,[row])
        self.assertEqual(record['measurements'][0]['axis'],'A 가로 · B 세로')

    def test_3_different_scales_same_unit(self):
        a,b=self.pics(Scale.make('bar',[(0,0),(100,0)],100,'nm'),Scale.make('bar',[(0,0),(50,0)],100,'nm'))
        row=self.pc.PairRow('가로',[[10,10],[110,10]],[[10,10],[60,10]])       # A 100 px·1 nm/px, B 50 px·2 nm/px
        r=self.pc.compare_row(row,a,b)
        self.assertAlmostEqual(r['a_value'],100);self.assertAlmostEqual(r['b_value'],100)
        self.assertAlmostEqual(r['difference'],0);self.assertEqual(r['reason'],'')
        self.check_outputs(a,b,[row])

    def test_4_only_one_side_has_scale(self):
        a,b=self.pics(Scale.make('bar',[(0,0),(100,0)],100,'nm'),None)
        row=self.pc.PairRow('가로',[[10,10],[40,10]],[[10,10],[40,10]])
        r=self.pc.compare_row(row,a,b)
        self.assertEqual((r['unit_a'],r['unit_b']),('nm','px'))
        self.assertIsNone(r['difference'])
        self.assertIn('단위가 달라 비교할 수 없음',r['reason'])
        self.check_outputs(a,b,[row])

    def test_5_records_pair_by_place_not_by_number(self):
        """검토 재현: A 가로 CD 위 30 px·아래 50 px, B 아래 51 px 하나 — 예전엔 #1끼리 묶어 +21 px(+70%)."""
        top,low=[[10,20],[40,20]],[[10,200],[60,200]]
        a,b,rows,res=self.imported([(CD,'가로',top),(CD,'가로',low)],[(CD,'가로',[[10,200],[61,200]])])
        self.assertEqual([(r['a_value'],r['b_value'],r['difference']) for r in res],[(30,None,None),(50,51,1)])
        self.assertAlmostEqual(res[1]['percent'],2.0)
        self.assertTrue(res[0]['reason'].startswith('짝 없음'),res[0]['reason'])
        self.assertEqual(res[1]['match'],'position')
        self.check_outputs(a,b,rows)

    def test_5b_missing_first_or_middle_reordered_and_shifted(self):
        L=[[[10,20],[40,20]],[[10,100],[50,100]],[[10,200],[70,200]]]        # 30, 40, 60 px
        B=[[[10,20],[42,20]],[[10,100],[51,100]],[[10,200],[73,200]]]        # 32, 41, 63 px
        cd=lambda pts:(CD,'가로',pts)
        for name,b_lines,expected in (
                ('첫 항목 누락',[cd(B[1]),cd(B[2])],[(30,None),(40,41),(60,63)]),
                ('중간 항목 누락',[cd(B[0]),cd(B[2])],[(30,32),(40,None),(60,63)]),
                ('입력 순서 바뀜',[cd(B[2]),cd(B[0]),cd(B[1])],[(30,32),(40,41),(60,63)])):
            a,b,rows,res=self.imported([cd(p) for p in L],b_lines)
            self.assertEqual([(r['a_value'],r['b_value']) for r in res],expected,name)
            self.assertEqual([r['difference'] for r in res],[None if y is None else y-x for x,y in expected],name)
            self.check_outputs(a,b,rows)
        # B taken a little off: pairing follows the alignment (A = B + offset).
        moved=[[[x-25,y+15] for x,y in pts] for pts in B]
        a,b,rows,res=self.imported([cd(p) for p in L],[cd(moved[2]),cd(moved[0])],offset=(25,-15))
        self.assertEqual([(r['a_value'],r['b_value']) for r in res],[(30,32),(40,None),(60,63)])

    def test_5c_duplicates_and_other_kinds_wait_for_the_user(self):
        a,b,rows,res=self.imported([(CD,'가로',[[10,200],[60,200]]),(CD,'가로',[[12,203],[62,203]])],
                                   [(CD,'가로',[[10,200],[61,200]])])
        self.assertEqual([r['difference'] for r in res],[None,None,None])   # same kind twice at one place: no guess
        self.assertTrue(all('짝 확인 필요' in r['reason'] for r in res),[r['reason'] for r in res])
        self.check_outputs(a,b,rows)
        a,b,rows,res=self.imported([('Depth · 깊이','세로',[[30,20],[30,90]])],[(CD,'세로',[[30,20],[30,91]])])
        self.assertEqual([r['difference'] for r in res],[None,None])
        self.assertIn('종류가 다른 측정 (A Depth · B CD)',res[0]['reason'])
        # The user pairs them: compared (same direction and unit).
        rows=self.pc.join(rows,0,1)
        r=self.pc.compare_row(rows[0],a,b)
        self.assertEqual((len(rows),r['difference'],r['match']),(1,1,'user'))
        self.check_outputs(a,b,rows)

    def test_5d_user_pairs_any_two_but_direction_and_unit_still_count(self):
        top,low=[[10,20],[40,20]],[[10,200],[60,200]]
        a,b,rows,res=self.imported([(CD,'가로',top),(CD,'가로',low)],[(CD,'가로',[[10,200],[61,200]])])
        # Re-pair: the user says B belongs to the upper line instead.
        rows=self.pc.join(rows,0,1)
        res=[self.pc.compare_row(r,a,b) for r in rows]
        self.assertEqual([(r['a_value'],r['b_value'],r['difference']) for r in res],[(30,51,21),(50,None,None)])
        self.check_outputs(a,b,rows)
        rows=self.pc.split(rows,0)                                           # and undoes it
        self.assertEqual([(r.a is not None,r.b is not None) for r in rows],[(True,False),(False,True),(True,False)])
        # Paired by hand across directions: values shown, no difference.
        a,b,rows,res=self.imported([(CD,'가로',top)],[(CD,'세로',[[25,10],[25,30]])])   # same place, other direction
        self.assertEqual((len(rows),res[0]['difference']),(1,None))
        self.assertIn('측정 방향이 달라',res[0]['reason'])
        a,b,rows,_=self.imported([(CD,'가로',top)],[(CD,'세로',[[100,120],[100,140]])])
        rows=self.pc.join(rows,0,1)
        r=self.pc.compare_row(rows[0],a,b)
        self.assertEqual((r['a_value'],r['b_value'],r['difference']),(30,20,None))
        self.assertIn('측정 방향이 달라',r['reason'])
        self.check_outputs(a,b,rows)
        # Paired by hand with only one scale: values in nm and px, no difference.
        a,b=self.pics(Scale.make('bar',[(0,0),(100,0)],100,'nm'),None)
        a,b,rows,_=self.imported([(CD,'가로',top)],[(CD,'가로',[[100,120],[130,120]])],a,b)
        rows=self.pc.join(rows,0,1)
        r=self.pc.compare_row(rows[0],a,b)
        self.assertIsNone(r['difference']);self.assertIn('단위가 달라',r['reason'])
        self.check_outputs(a,b,rows)

    def test_5e_place_pairs_follow_a_new_alignment(self):
        """정렬이 바뀌면 자동(위치) 짝만 다시 계산 · 직접 지정·짝 풀기 행은 그대로."""
        cd=lambda y,w:(CD,'가로',[[10,y],[10+w,y]])
        a,b,rows,res=self.imported([cd(100,30),cd(150,50)],[cd(150,51)],offset=(0,-50))   # B 50 px off
        self.assertEqual([(r['a_value'],r['b_value'],r['difference']) for r in res],[(30,51,21),(50,None,None)])
        rows=self.pc.repair(rows,a,b,1.0,(0,0))                                        # corrected
        res=[self.pc.compare_row(r,a,b) for r in rows]
        self.assertEqual([(r['a_value'],r['b_value'],r['difference']) for r in res],[(30,None,None),(50,51,1)])
        self.assertAlmostEqual(res[1]['percent'],2.0)
        # Unclear after a move: no number, a reason.
        a,b,rows,res=self.imported([cd(100,30),cd(112,40)],[cd(150,51)],offset=(0,-60))
        self.assertEqual(res[0]['difference'],21)
        res=[self.pc.compare_row(r,a,b) for r in self.pc.repair(rows,a,b,1.0,(0,-44))]
        self.assertEqual([r['difference'] for r in res],[None,None,None])
        self.assertTrue(all('후보가 여러 개' in r['reason'] for r in res),[r['reason'] for r in res])
        # Pairs the user made or undid are not touched; saving uses the current alignment.
        a,b,rows,res=self.imported([cd(100,30),cd(150,50)],[cd(150,51)],offset=(0,-50))
        rows=self.pc.split(rows,0)                                                     # user undoes 30↔51
        rows=self.pc.repair(rows,a,b,1.0,(0,0))
        res=[self.pc.compare_row(r,a,b) for r in rows]
        self.assertEqual([(r['a_value'],r['b_value']) for r in res],[(30,None),(None,51),(50,None)])
        project=Project.create(self.dir/'save','저장')
        a,b,rows,_=self.imported([cd(100,30),cd(150,50)],[cd(150,51)],offset=(0,-50))
        _,_,table=self.pc.save_pair(project,a,b,1.0,(0,0),rows,76.5,'')
        self.assertEqual([(t['a_value'],t['b_value'],t['difference']) for t in table],[(30,None,None),(50,51,1)])

    def test_screen_repairs_after_moving_b(self):
        """검토 재현(화면): B가 위로 50 px 어긋난 채 가져오면 30→51, B를 아래로 50 px 옮기면 다시 가져오지 않아도 50→51 +1(+2%)."""
        sys.path.insert(0,str(BASE/'modules/metrology'))
        from measure_io import export,load_raster
        from types import SimpleNamespace
        root=tk.Tk();root.geometry('1400x900')
        try:
            folder=self.dir/'screen';project=Project.create(folder,'재정렬')
            project.add_inputs(self.paths)
            one=Scale.make('bar',[(0,0),(100,0)],100,'nm')
            for path,lines in ((self.paths[0],[(CD,'가로',[(10,100),(40,100)]),(CD,'가로',[(10,150),(60,150)])]),
                               (self.paths[1],[(CD,'가로',[(10,150),(61,150)])])):
                raster,digest,_=load_raster(path,0)
                export(project,path,0,digest,raster,SimpleNamespace(scale=one,dirty=False,rows=lines,footer={}))
            hub=Hub(root,folder)
            try:
                hub.tool_tree.selection_set('comparison');root.update()
                app=hub.active.app;app.show_pair();root.update()
                p=app.pair
                def move_to(x,y):
                    p.nudge(x-p.offset[0],y-p.offset[1]);root.update()
                def table():
                    return [p.table.item(k,'values') for k in p.table.get_children()]
                move_to(0,-50)
                p.import_records();root.update()
                self.assertEqual([v[1:5] for v in table()],[('30 nm','51 nm','+21','+70.0%'),('50 nm','-','-','-')])
                move_to(0,0)                                       # B corrected — no new import
                rows=table()
                self.assertEqual([v[1:5] for v in rows],[('30 nm','-','-','-'),('50 nm','51 nm','+1','+2.0%')])
                self.assertTrue(rows[0][5].startswith('짝 없음'),rows[0][5])
                saved=p.save()
                record=json.loads((saved/'겹쳐비교기록.json').read_text('utf-8'))
                self.assertEqual([(t['a_value'],t['b_value'],t['difference']) for t in record['measurements']],
                                 [(30,None,None),(50,51,1)])
                self.assertAlmostEqual(record['measurements'][1]['percent'],2.0)
                with (saved/'측정값_비교.csv').open(encoding='utf-8-sig') as f:
                    lines=list(csv.reader(f))[1:]
                self.assertEqual([(l[3],l[7],l[9],l[13]) for l in lines],[('30.0','','',''),('50.0','51.0','1.0','같은 위치(자동)')])
                # Moved to an unclear place: no numbers, a reason.
                move_to(0,-25)
                self.assertEqual([v[3] for v in table()],['-','-','-'])
                self.assertTrue(all(v[5].startswith('짝 없음') for v in table()))
                # Confirming one imported row (one row + ‘두 행 짝짓기’) makes it the user's: kept after saving and moving B.
                move_to(0,-50)
                self.assertEqual(table()[0][1:6],('30 nm','51 nm','+21','+70.0%','같은 위치(자동)'))
                p.table.selection_set(('1',));p.pair_rows();root.update()
                self.assertEqual(table()[0][1:6],('30 nm','51 nm','+21','+70.0%','직접 지정'))
                saved=p.save();root.update()
                self.assertEqual(table()[0][1:6],('30 nm','51 nm','+21','+70.0%','직접 지정'))   # right after saving
                t=json.loads((saved/'겹쳐비교기록.json').read_text('utf-8'))['measurements'][0]
                self.assertEqual((t['a_value'],t['b_value'],t['difference'],t['match']),(30,51,21,'user'))
                move_to(0,0)
                self.assertEqual(table()[0][1:6],('30 nm','51 nm','+21','+70.0%','직접 지정'))   # after moving B
                saved=p.save();root.update()
                t=json.loads((saved/'겹쳐비교기록.json').read_text('utf-8'))['measurements'][0]
                self.assertEqual((t['a_value'],t['b_value'],t['difference'],t['match']),(30,51,21,'user'))
                p.table.selection_set(('1',));p.unpair_rows();root.update()
                self.assertEqual([v[1:3] for v in table()][:2],[('30 nm','-'),('-','51 nm')])
                # A pair the user makes survives further moves.
                move_to(0,0)
                p.table.selection_set(('1','2'));p.pair_rows();root.update()   # A 30 with B 51 by hand
                self.assertEqual(table()[0][1:6],('30 nm','51 nm','+21','+70.0%','직접 지정'))
                move_to(0,-25);move_to(0,0)
                self.assertEqual(table()[0][1:6],('30 nm','51 nm','+21','+70.0%','직접 지정'))
                self.assertEqual(table()[1][1:3],('50 nm','-'))
            finally:
                with patch('tkinter.messagebox.askyesno',return_value=True):hub.request_close()
        finally:
            try:root.destroy()
            except tk.TclError:pass

    def test_5f_confirmed_auto_pair_stays_after_save_and_moving_b(self):
        """한 행을 ‘두 행 짝짓기’로 확정하면 직접 지정 짝: 저장 직후·B 위치를 바꾼 후에도 짝과 비교값 유지."""
        cd=lambda y,w:(CD,'가로',[[10,y],[10+w,y]])
        a,b,rows,res=self.imported([cd(100,30),cd(150,50)],[cd(150,51)],offset=(0,-50))   # auto: 30→51
        rows=self.pc.join(rows,0,0)                                                      # the user confirms this row
        self.assertEqual((rows[0].match,rows[0].auto),('user',False))
        project=Project.create(self.dir/'confirmed','확정')
        _,_,table=self.pc.save_pair(project,a,b,1.0,(0,0),rows,76.5,'')                # saved at another alignment
        self.assertEqual([(t['a_value'],t['b_value'],t['difference'],t['match']) for t in table[:1]],[(30,51,21,'user')])
        for offset in ((0,0),(0,-25),(7,3)):
            rows=self.pc.repair(rows,a,b,1.0,offset)
            r=self.pc.compare_row(rows[0],a,b)
            self.assertEqual((r['a_value'],r['b_value'],r['difference'],r['match']),(30,51,21,'user'),offset)
            self.assertEqual(rows[1].a is not None and rows[1].b is None,True)               # 50 px still alone

    def test_reimport_does_not_bring_back_or_copy_placed_pairs(self):
        """A50→B51 확정 후 ‘직접 측정 기록’을 여러 번 다시 가져와도 화면·CSV·JSON·통합 보고서에 한 번만."""
        sys.path.insert(0,str(BASE/'modules/metrology'))
        from measure_io import export,load_raster
        from types import SimpleNamespace
        from suite import case_results as cr
        from openpyxl import load_workbook
        root=tk.Tk();root.geometry('1400x900')
        try:
            folder=self.dir/'reimport';project=Project.create(folder,'재가져오기')
            project.add_inputs(self.paths)
            one=Scale.make('bar',[(0,0),(100,0)],100,'nm')
            for path,lines in ((self.paths[0],[(CD,'가로',[(10,100),(40,100)]),(CD,'가로',[(10,150),(60,150)])]),
                               (self.paths[1],[(CD,'가로',[(10,150),(61,150)])])):
                raster,digest,_=load_raster(path,0)
                export(project,path,0,digest,raster,SimpleNamespace(scale=one,dirty=False,rows=lines,footer={}))
            hub=Hub(root,folder)
            try:
                hub.tool_tree.selection_set('comparison');root.update()
                app=hub.active.app;app.show_pair();root.update()
                p=app.pair
                p.nudge(-p.offset[0],-p.offset[1]);root.update()
                table=lambda:[p.table.item(k,'values') for k in p.table.get_children()]
                p.import_records();root.update()
                self.assertEqual([v[1:4] for v in table()],[('30 nm','-','-'),('50 nm','51 nm','+1')])
                p.table.selection_set(('2',));p.pair_rows();root.update()          # the user confirms A50→B51
                before=table()
                for _ in range(3):
                    p.import_records();root.update()
                    self.assertEqual(table(),before)
                saved=p.save()
                record=json.loads((saved/'겹쳐비교기록.json').read_text('utf-8'))
                pairs=[(t['a_value'],t['b_value'],t['match']) for t in record['measurements']]
                self.assertEqual(pairs,[(30,None,''),(50,51,'user')])
                with (saved/'측정값_비교.csv').open(encoding='utf-8-sig') as f:
                    self.assertEqual(len(list(csv.reader(f)))-1,2)
                sheet=load_workbook(cr.build_report(project))['두 장 겹쳐 비교']
                listed=[[c.value for c in row][:4] for row in sheet.iter_rows(min_row=6,max_row=9)]
                self.assertEqual([r for r in listed if r[0]],[['1','가로','30 nm','-'],['2','가로','50 nm','51 nm']])
                # undo the pair: two single rows, and importing again does not bring the pair back
                p.table.selection_set(('2',));p.unpair_rows();root.update()
                before=table()
                p.import_records();root.update()
                self.assertEqual(table(),before)
                self.assertEqual([v[1:3] for v in table()],[('30 nm','-'),('50 nm','-'),('-','51 nm')])
            finally:
                with patch('tkinter.messagebox.askyesno',return_value=True):hub.request_close()
        finally:
            try:root.destroy()
            except tk.TclError:pass

    def test_reimport_keeps_other_measurements_at_the_same_place(self):
        """같은 좌표의 가로 30 px만 직접 확정 → 다시 가져와도 세로 20 px는 남음 (측정 기록·행 단위로 판단)."""
        from types import SimpleNamespace
        srt=lambda x:sorted(x,key=repr)
        a,b=self.pics()
        key=lambda pic:(pic.digest,1,pic.image.size)
        same=[[10,100],[40,120]]                                   # one pair of points, measured twice
        recA=[SimpleNamespace(rows=[dict(mode=CD,axis='가로',points=same),dict(mode=CD,axis='세로',points=same)])]
        recB=[SimpleNamespace(rows=[dict(mode=CD,axis='가로',points=same),dict(mode=CD,axis='세로',points=same)])]
        records={key(a):recA,key(b):recB}
        rows=self.pc.rows_from_records(records,a,b)
        vals=lambda rs:srt((r['a_value'],r['b_value'],r['axis_a'],r['axis_b']) for r in (self.pc.compare_row(x,a,b) for x in rs))
        self.assertEqual(len(rows),4)                              # two measurements at one place → user decides
        # the user pairs A 가로 with B 가로 by hand
        ia=next(i for i,r in enumerate(rows) if r.a and r.axis_a=='가로')
        ib=next(i for i,r in enumerate(rows) if r.b and r.b_axis=='가로')
        rows=self.pc.join(rows,ia,ib)
        for n in range(3):                                           # import again, several times
            fresh=self.pc.rows_from_records(records,a,b,taken=self.pc.taken_lines(rows))
            rows=[r for r in rows if not r.auto]+fresh
            got=vals(rows)
            self.assertEqual(got,srt([(30,30,'가로','가로'),(20,20,'세로','세로')]),n)
        # records listed in another order: still each measurement once
        recA[0].rows.reverse();recB[0].rows.reverse()
        fresh=self.pc.rows_from_records(records,a,b,taken=self.pc.taken_lines(rows))
        rows=[r for r in rows if not r.auto]+fresh
        self.assertEqual(vals(rows),srt([(30,30,'가로','가로'),(20,20,'세로','세로')]))
        # undo the pair: the two 가로 come back as single rows, never twice
        k=next(i for i,r in enumerate(rows) if r.match=='user')
        rows=self.pc.split(rows,k)
        fresh=self.pc.rows_from_records(records,a,b,taken=self.pc.taken_lines(rows))
        rows=[r for r in rows if not r.auto]+fresh
        self.assertEqual(srt((r.a is not None,r.b is not None,r.axis_a if r.a else r.b_axis) for r in rows),
                         srt([(True,False,'가로'),(False,True,'가로'),(True,True,'세로')]))
        project=Project.create(self.dir/'same-place','같은 좌표')
        _,_,table=self.pc.save_pair(project,a,b,1.0,(0,0),rows,76.5,'')
        self.assertEqual(srt((t['a_value'],t['b_value'],t['axis_a']) for t in table),
                         srt([(30,None,'가로'),(None,30,'가로'),(20,20,'세로')]))

    def test_screen_reimport_with_two_measurements_at_one_place(self):
        """화면: 같은 좌표의 가로 30·세로 20 — 가로만 직접 짝지은 뒤 여러 번 다시 가져와도 세로가 남고 중복 없음."""
        sys.path.insert(0,str(BASE/'modules/metrology'))
        from measure_io import export,load_raster
        from types import SimpleNamespace
        root=tk.Tk();root.geometry('1400x900')
        try:
            folder=self.dir/'same-screen';project=Project.create(folder,'같은 좌표 화면')
            project.add_inputs(self.paths)
            one=Scale.make('bar',[(0,0),(100,0)],100,'nm')
            for path in self.paths:
                raster,digest,_=load_raster(path,0)
                lines=[(CD,'가로',[(10,100),(40,120)]),(CD,'세로',[(10,100),(40,120)])]
                export(project,path,0,digest,raster,SimpleNamespace(scale=one,dirty=False,rows=lines,footer={}))
            hub=Hub(root,folder)
            try:
                hub.tool_tree.selection_set('comparison');root.update()
                app=hub.active.app;app.show_pair();root.update()
                p=app.pair
                p.nudge(-p.offset[0],-p.offset[1]);root.update()
                table=lambda:sorted((v[0],v[1],v[2],v[3]) for v in (p.table.item(k,'values') for k in p.table.get_children()))
                p.import_records();root.update()
                self.assertEqual(len(p.table.get_children()),4)                 # two at one place: the user decides
                ia=next(str(i+1) for i,r in enumerate(p.rows) if r.a and r.axis_a=='가로')
                ib=next(str(i+1) for i,r in enumerate(p.rows) if r.b and r.b_axis=='가로')
                p.table.selection_set((ia,ib));p.pair_rows();root.update()
                want=sorted([('가로','30 nm','30 nm','+0'),('세로','20 nm','20 nm','+0')])
                for _ in range(3):
                    p.import_records();root.update()
                    self.assertEqual(table(),want)
                self.assertEqual(sorted(r.match for r in p.rows),['position','user'])
                saved=p.save()
                record=json.loads((saved/'겹쳐비교기록.json').read_text('utf-8'))
                self.assertEqual(sorted((t['axis'],t['a_value'],t['b_value'],t['match']) for t in record['measurements']),
                                 [('가로',30,30,'user'),('세로',20,20,'position')])
                with (saved/'측정값_비교.csv').open(encoding='utf-8-sig') as f:
                    self.assertEqual(len(list(csv.reader(f)))-1,2)
            finally:
                with patch('tkinter.messagebox.askyesno',return_value=True):hub.request_close()
        finally:
            try:root.destroy()
            except tk.TclError:pass

    def test_slides_hold_every_overlay_row(self):
        """여섯 번째 이후 측정도 PPT에: 6번째가 가장 큰 변화인 7개 측정 → 전체 행·사유가 다음 슬라이드에."""
        from suite import case_results as cr
        from suite.case_pptx import build_pptx
        from pptx import Presentation
        a,b=self.pics()
        rows=[self.pc.PairRow('가로',[[10,20*k],[40,20*k]],[[10,20*k],[41,20*k]]) for k in range(1,6)]
        rows.append(self.pc.PairRow('가로',[[10,130],[40,130]],[[10,130],[70,130]]))          # #6: +100%
        rows.append(self.pc.PairRow('가로',[[10,150],[40,150]],[[10,150],[10,170]],axis_b='세로'))  # #7: not comparable
        project=Project.create(self.dir/'ppt7','여러 측정')
        self.pc.save_pair(project,a,b,1.0,(0,0),rows,76.5,'')
        record=cr.overlay_records(project)[-1]
        self.assertIn('#6 +100.0%',cr.overlay_summary(record))
        deck=Presentation(build_pptx(project))
        def tables(title):
            out=[]
            for sl in deck.slides:
                if any(sh.has_text_frame and title in sh.text_frame.text for sh in sl.shapes):
                    out+=[[c.text for c in r.cells] for sh in sl.shapes if sh.has_table for r in list(sh.table.rows)[1:]]
            return out
        full=tables('같은 위치 두 장 비교 · 측정값 전체')
        self.assertEqual([r[0] for r in full],[str(k) for k in range(1,8)])
        self.assertEqual(full[5][2:6],['30 px','60 px','+30','+100.0%'])
        self.assertEqual(full[6][4:7],['-','-','측정 방향이 달라 비교할 수 없음 (A 가로 · B 세로)'])
        self.assertEqual(full,cr.overlay_rows(record))
        main=' '.join(sh.text_frame.text for sl in deck.slides for sh in sl.shapes if sh.has_text_frame)
        self.assertIn('측정 7개 중 5개만 표시',main)

    def test_screen_shows_the_same_verdict(self):
        root=tk.Tk();root.geometry('1400x900')
        try:
            project=Project.create(self.dir/'s','화면')
            project.add_inputs(self.paths)
            hub=Hub(root,self.dir/'s')
            try:
                hub.tool_tree.selection_set('comparison');root.update()
                app=hub.active.app;app.show_pair();root.update()
                p=app.pair
                p.a.scale=p.b.scale=None
                def click(side,point):
                    q=point if side=='a' else p.b_to_a(point)
                    x,y=p.to_screen(q);p.click(side,x,y);root.update()
                p.axis.set('가로');click('a',(10,10));click('a',(40,10))
                p.axis.set('세로');click('b',(10,10));click('b',(10,30))
                values=p.table.item('1','values')
                self.assertEqual(values[:6],('A 가로 · B 세로','30 px','20 px','-','-','측정 방향이 달라 비교할 수 없음 (A 가로 · B 세로)'))
                self.assertIn('비교 불가 1개',p.result.get())
                self.assertNotIn('가장 큰 측정 변화',p.result.get())
                folder=p.save()
                t=json.loads((folder/'겹쳐비교기록.json').read_text('utf-8'))['measurements'][0]
                self.assertAlmostEqual(t['a_value'],30);self.assertAlmostEqual(t['b_value'],20)
                self.assertEqual((t['difference'],t['reason']),(None,values[5]))
                from suite import case_results as cr
                self.assertIn('비교 불가 1개',cr.case_status(project)['comparison']['summary'])
                # Pairing from the screen: split, then pick an A row and a B row.
                p.rows[0].axis_b='가로';p.rows[0].b=[[10,10],[40,10]];p.refresh()
                self.assertEqual(p.table.item('1','values')[3:6],('+0','+0.0%','직접 지정'))
                p.table.selection_set('1');p.unpair_rows()
                self.assertEqual(len(p.table.get_children()),2)
                self.assertEqual(p.table.item('1','values')[3],'-')
                self.assertIn('짝 없음 2개',p.result.get())
                p.table.selection_set(('1','2'));p.pair_rows()
                self.assertEqual(len(p.table.get_children()),1)
                self.assertEqual(p.table.item('1','values')[3:6],('+0','+0.0%','직접 지정'))
            finally:
                with patch('tkinter.messagebox.askyesno',return_value=True):hub.request_close()
        finally:
            try:root.destroy()
            except tk.TclError:pass


