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
                    x,y=p.to_screen(point,side);p.click(side,x,y);root.update()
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


class PairScreen(unittest.TestCase):
    """The two-image screen in the hub at 1320×850, footers not read (each check sets its own scales)."""

    def setUp(self):
        import gc
        import pair_panel
        self.addCleanup(gc.collect)
        reader=patch.object(pair_panel.pc,'footer_scale',lambda image,found=None:None)
        reader.start();self.addCleanup(reader.stop)
        self.tmp=tempfile.TemporaryDirectory()
        t=self.tmp.name
        self.project=Project.create(t,'왼쪽 측정')
        self.a_path,self.b_path=OverlayComparison.pictures(None,t)
        self.project.add_inputs([self.a_path,self.b_path])
        self.root=tk.Tk()
        self.hub=Hub(self.root,t)
        self.size('1320x850')
        self.hub.tool_tree.selection_set('comparison');self.root.update()
        app=self.hub.active.app;app.show_pair();self.root.update()
        self.p=app.pair
        until(lambda:'읽는 중' not in self.p.info['a'].get()+self.p.info['b'].get(),self.root)

    def tearDown(self):
        with patch('tkinter.messagebox.askyesno',return_value=True):self.hub.request_close()
        self.tmp.cleanup()

    def size(self,g):
        self.root.geometry(g+'+0+0');self.settle()

    def settle(self):
        for _ in range(4):
            self.root.update_idletasks();self.root.update()

    def click(self,side,point):
        """A click on the left picture itself (its own canvas), at an image point of that side."""
        p=self.p
        x,y=p.to_screen(point,side)
        p.click(side,x,y);self.root.update()

    def bar(self,side,ends,value,unit,answer=None):
        """[양 끝 찍기] → two clicks → length, unit → [적용]; returns the question asked (None: not asked)."""
        p=self.p
        p.bar_buttons[side].invoke();self.root.update()
        for q in ends:
            p.click(side,*p.to_screen(q));self.root.update()
        p.bars[side].value.set(value);p.bars[side].unit.set(unit)
        with patch('tkinter.messagebox.askyesno',return_value=bool(answer)) as asked:
            p.apply_bar(side);self.root.update()
        return asked.call_args.args[1] if asked.call_count else None

    def measure_both(self):
        self.p.axis.set('세로')
        for side,q in (('a',(180,70)),('a',(180,150)),('b',(192,62)),('b',(192,150))):self.click(side,q)


class MeasureOnTheLeft236(PairScreen):
    """쥬드님 #236: 오른쪽 그림은 빼고 왼쪽 그림에서 재며, 오른쪽에는 결과만."""

    def canvases(self,widget):
        return [widget]*isinstance(widget,tk.Canvas)+[c for w in widget.winfo_children() for c in self.canvases(w)]

    def test_no_picture_on_the_right_and_the_left_is_measured(self):
        p=self.p
        self.assertEqual(self.canvases(p.measure_box),[])
        self.assertEqual(sorted(p.views),['a','b','o'])
        self.assertTrue(p.steps.get().startswith('① 왼쪽 A'),p.steps.get())
        p.axis.set('세로')
        self.click('a',(180,70));self.assertIn('(1/2)',p.steps.get())
        self.click('a',(180,150));self.assertTrue(p.steps.get().startswith('② B'),p.steps.get())
        self.click('b',(192,62));self.assertIn('(1/2)',p.steps.get())
        self.click('b',(192,150))
        self.assertEqual(p.table.item('1','values')[:5],('세로','80 px','88 px','+8 px','+10.0%'))
        self.assertIn('비교 1개 완료',p.steps.get())
        for side,value in (('a','1  80 px'),('b','1  88 px')):       # the value stands beside its line on the picture
            c=p.views[side].canvas
            self.assertIn(value,[c.itemcget(i,'text') for i in c.find_all() if c.type(i)=='text'])

    def test_overlaid_views_say_how_to_measure_and_one_press_goes_there(self):
        p=self.p
        self.assertFalse(p.side_by_side_button.winfo_ismapped())
        for mode in ('겹쳐 보기','밀어 보기','차이 강조'):
            p.mode.set(mode);p.mode_changed();self.settle()
            self.assertTrue(p.side_by_side_button.winfo_ismapped(),mode)
            self.assertNotIn('밝기 차이',p.result.get())
            p.click('o',50,50)
            self.assertIn('나란히',p.status.get());self.assertEqual(p.rows,[])
            p.side_by_side_button.invoke();self.settle()
            self.assertEqual(p.mode.get(),'나란히')
            self.assertFalse(p.side_by_side_button.winfo_ismapped())

    def test_a_line_without_length_in_its_direction_is_not_taken(self):
        """px에서는 0으로 남았다가 축척을 넣는 순간 화면 전체가 오류로 멈추던 측정."""
        p=self.p
        p.axis.set('세로')
        self.click('a',(100,100));p.click('a',*[v+d for v,d in zip(p.to_screen((100,100)),(30,0))])
        self.assertEqual(p.rows,[]);self.assertIn('길이가 0',p.status.get())
        self.click('a',(180,150));self.assertEqual(len(p.rows),1)
        self.assertIsNone(self.bar('a',[(620,454),(820,454)],'200','nm'))
        self.assertEqual(p.table.item('1','values')[1],'50 nm')

    def test_picture_names_sit_on_the_pictures(self):
        p=self.p
        for side in ('a','b'):
            c=p.views[side].canvas
            self.assertIn(p.model[side+'_label'],[c.itemcget(i,'text') for i in c.find_all() if c.type(i)=='text'])

    def test_guide_says_where_to_measure(self):
        guide=json.loads((BASE/'modules/comparison/guide.json').read_text('utf-8'))
        text=' '.join(h+t for h,t in guide['steps'])
        for words in ('왼쪽 사진','[양 끝 찍기]','바 길이','[적용]','µm'):self.assertIn(words,text)
        self.assertNotIn('오른쪽 직접 측정',text)


class PicturesFillTheScreen277(PairScreen):
    """쥬드님 #277: B도 가운데·전체, 휠은 조금씩·끝까지 줄이면 처음 크기, 겹친 보기는 가운데·빈 자리 없이."""

    def shown(self,name):
        """(left, top, right, bottom) of the whole picture on its canvas, and the canvas size."""
        p=self.p;w,h=p.shown_picture(name).image.size
        return *p.to_screen((0,0),name),*p.to_screen((w,h),name),*p.views[name].size()

    def assert_whole_and_centred(self,name):
        l,t,r,b,w,h=self.shown(name)
        self.assertGreaterEqual(min(l,t,w-r,h-b),-.01,name)
        self.assertAlmostEqual(l,w-r,places=3);self.assertAlmostEqual(t,h-b,places=3)
        self.assertLess(min(l,t),.01)                                 # as large as the canvas allows

    def wheel(self,name,notches,at=(60,60)):
        c=self.p.views[name].canvas
        for _ in range(abs(notches)):
            if self.root.tk.call('tk','windowingsystem')=='x11':
                c.event_generate('<Button-4>' if notches>0 else '<Button-5>',x=at[0],y=at[1])
            else:c.event_generate('<MouseWheel>',delta=120 if notches>0 else -120,x=at[0],y=at[1])
        self.settle()

    def test_b_is_whole_and_centred_however_far_the_alignment_moved_it(self):
        p=self.p
        self.assert_whole_and_centred('a');self.assert_whole_and_centred('b')
        p.offset=(-170.,130.);p.update_alignment();self.settle()
        self.assert_whole_and_centred('b')
        import numpy as np                                            # what is drawn is B itself, uncut (its data line at the bottom too)
        l,t,r,b,_,_=map(round,self.shown('b'))
        drawn=np.asarray(p.views['b'].last_image.convert('L').crop((l+2,t+2,r-2,b-2)),dtype=float)
        whole=np.asarray(p.b.image.convert('L').resize((r-l,b-t)),dtype=float)[2:-2,2:-2]
        self.assertLess(np.abs(drawn-whole).mean(),6)
        self.wheel('a',3);p.load('b',self.b_path);self.settle()       # another picture starts at the start view too
        self.assert_whole_and_centred('a');self.assert_whole_and_centred('b')

    def test_wheel_is_fine_and_all_the_way_out_is_the_start_view(self):
        p=self.p
        start={n:dict(p.view_of(n)) for n in 'ab'}
        self.wheel('b',1)
        for n in 'ab':self.assertAlmostEqual(p.view_of(n)['zoom']/start[n]['zoom'],1.1)
        for there in ('a','b'):
            self.wheel(there,5,(200,300));self.wheel(there,-3,(20,30));self.wheel(there,-12,(100,10))
            for n in 'ab':
                self.assertEqual(p.view_of(n)['zoom'],start[n]['zoom']);self.assertEqual(p.view_of(n)['origin'],start[n]['origin'])

    def test_zooming_keeps_the_same_place_in_both(self):
        p=self.p
        x,y=p.to_screen((180,150),'a')
        self.wheel('a',12,(round(x),round(y)))
        here=p.to_image(round(x),round(y),'a')
        self.assertAlmostEqual(here[0],180,delta=2);self.assertAlmostEqual(here[1],150,delta=2)
        bx,by=p.to_screen(p.a_to_b(here),'b');w,h=p.views['b'].size()
        self.assertTrue(0<=bx<=w and 0<=by<=h,(bx,by))
        p.pan_start(0,0);before=[p.to_screen((180,150),n) for n in 'ab'];p.pan_move(15,-9)
        for n,(u,v) in zip('ab',before):
            q=p.to_screen((180,150),n);self.assertAlmostEqual(q[0]-u,15);self.assertAlmostEqual(q[1]-v,-9)

    def test_overlaid_views_open_centred_and_leave_nothing_empty_beside(self):
        p=self.p
        for size in ('1320x850','1900x1000'):
            self.size(size)
            for mode in ('겹쳐 보기','밀어 보기','차이 강조'):
                with self.subTest(size=size,mode=mode):
                    self.wheel(p.active_views()[0],6)                 # zoomed before: the next view still opens whole
                    p.mode.set(mode);p.mode_changed();self.settle()
                    self.assert_whole_and_centred('o')
                    l,_,r,_,w,_=self.shown('o')
                    self.assertLess(l+w-r,4)
                    need=sum(p.column_width[c] for c in p.table['displaycolumns'])+p.column_width['#0']
                    self.assertGreaterEqual(p.table.winfo_width(),need)     # the results still show every number
            p.mode.set('나란히');p.mode_changed();self.settle()
            self.assertTrue(p.scale_box.winfo_ismapped())
            self.assert_whole_and_centred('a');self.assert_whole_and_centred('b')


class ScaleBarOverItsPicture312(PairScreen):
    """작업방 #312: B의 스케일바 길이 입력·[적용]은 B 이미지 위 왼쪽부터, A와 같은 자리에."""

    def places(self,side):
        """Where the name, the button, the length, the unit and [적용] of one side stand, from its picture's left edge."""
        p=self.p;left=p.views[side].canvas.winfo_rootx();top=p.scale_box.winfo_rooty()
        return [(w.winfo_rootx()-left,w.winfo_rooty()-top,w.winfo_width(),w.winfo_height()) for f in p.bar_pieces[side] for w in f.winfo_children()]

    def check(self):
        p=self.p
        a,b=self.places('a'),self.places('b')
        self.assertEqual(len(a),6)
        for one,other in zip(a,b):
            self.assertAlmostEqual(one[0],other[0],delta=4);self.assertEqual(one[1],other[1])
        for side,found in (('a',a),('b',b)):
            c=p.views[side].canvas
            self.assertAlmostEqual(found[0][0],0,delta=2)
            for x,y,w,h in found:
                self.assertLessEqual(x+w,c.winfo_width()+2)             # over its own picture, nothing cut at the side
                self.assertLessEqual(p.scale_box.winfo_rooty()+y+h,c.winfo_rooty())
            for f in p.bar_pieces[side]:
                for w in f.winfo_children():self.assertGreaterEqual(w.winfo_width(),w.winfo_reqwidth())
            state=p.bar_states[side]
            self.assertLessEqual(state.winfo_rooty()+state.winfo_height(),c.winfo_rooty())

    def test_b_starts_at_the_left_of_b_as_a_does_at_every_width(self):
        p=self.p
        for size in ('1320x850','1000x650','1900x1000','1320x850'):
            with self.subTest(size=size):self.size(size);self.check()
        p.set_role('a','normal');p.set_role('b','defect');self.settle();self.check()        # longer names
        for share in (.35,.7):                                         # the user moves the divider
            with self.subTest(share=share):
                p.body.sashpos(0,round(p.body.winfo_width()*share));self.settle();self.check()

    def test_the_layout_settles_at_every_width(self):
        """글이 줄을 바꾸며 너비가 1px씩 오가 화면이 멈추던 결함 (Windows CI 52435244120)."""
        p=self.p;seen=[0];stuck=[]

        def count(_e):
            seen[0]+=1
            if seen[0]>400 and not stuck:                              # without end: let go of, so that the check itself ends
                stuck.append((p.body.sashpos(0),p.scale_side))
                for s in 'ab':p.bar_states[s].unbind('<Configure>');p.bar_halves[s].unbind('<Configure>')
        for side in 'ab':
            for w in (p.bar_halves[side],p.bar_states[side]):w.bind('<Configure>',count,add='+')
        for picking in (False,True):
            if picking:p.bar_buttons['a'].invoke()
            for x in range(170,620):
                seen[0]=0;p.body.sashpos(0,x);self.root.update_idletasks();self.root.update()
                self.assertEqual(stuck,[])

    def test_it_stays_there_through_the_other_views_and_the_clicking(self):
        p=self.p;before=self.places('b')
        p.mode.set('겹쳐 보기');p.mode_changed();self.settle()
        self.assertFalse(p.scale_box.winfo_ismapped())
        p.mode.set('나란히');p.mode_changed();self.settle()
        self.assertEqual(self.places('b'),before)
        self.bar('b',[(620,454),(820,454)],'200','nm',True);self.settle()
        self.assertEqual(p.b.scale.label_value,200);self.assertIsNone(p.a.scale)
        self.check()


class UnitOfAShownNumber(unittest.TestCase):

    def test_the_unit_follows_the_number_as_it_is_shown(self):
        """클릭 좌표의 계산 오차로 999.9999999999989 nm가 되어도 '1000 nm'가 아니라 '1 µm' (이슈 #65)."""
        import pair_compare as pc
        for value,shown in ((999.9999999999989,'1 µm'),(1000.0,'1 µm'),(-999.9999999999989,'-1 µm'),(999.4,'999.4 nm'),(1234.0,'1.234 µm')):
            with self.subTest(value=value):self.assertEqual(pc.fmt(value,'nm'),shown)
        self.assertEqual(pc.fmt(1000.0,'px'),'1000 px')


class ScaleBarTyped236(PairScreen):
    """쥬드님 #236: 스케일바 길이를 넣으면 px 대신 실제 단위로 — 직접 측정 도구와 같은 방법·같은 계산."""
    ENDS=[(620,454),(820,454)]

    def test_px_becomes_real_units_same_numbers_as_the_direct_tool(self):
        p=self.p
        self.measure_both()
        self.assertIn('값이 px',p.info['a'].get())
        self.assertIsNone(self.bar('a',self.ENDS,'200','µm'))
        self.assertEqual(p.table.item('1','values')[1:5],('80 µm','88 px','-','-'))     # one side only: no difference yet
        self.assertIn('B',p.status.get());self.assertIn('스케일바 길이를 넣어야',p.status.get())
        self.assertIn('단위가 달라',p.reason.get())
        self.assertIsNone(self.bar('b',self.ENDS,'200','µm'))
        self.assertEqual(p.table.item('1','values')[1:5],('80 µm','88 µm','+8 µm','+10.0%'))
        self.assertIn('1 px = 1 µm',p.info['b'].get())
        direct=Scale.make('수동 스케일바',self.ENDS,'200','µm')
        for side,axis in (('a',p.rows[0].axis_a),('b',p.rows[0].b_axis)):
            want=measure(CD,axis,getattr(p.rows[0],side),direct)[0]
            self.assertAlmostEqual(getattr(p,side).scale.x_nm,direct.x_nm)
            import pair_compare as pc
            self.assertAlmostEqual(pc.line_value(getattr(p.rows[0],side),axis,getattr(p,side).scale),want)
        folder=p.save()
        record=json.loads((folder/'겹쳐비교기록.json').read_text('utf-8'))
        for side in 'ab':
            self.assertAlmostEqual(record[side]['scale_nm_px'],1000)
            self.assertEqual((record[side]['scale']['label_value'],record[side]['scale']['label_unit']),(200,'µm'))
            self.assertIn('직접 입력',record[side]['scale_source'])
        t=record['measurements'][0]
        self.assertAlmostEqual(t['a_value'],80000);self.assertAlmostEqual(t['difference'],8000);self.assertEqual(t['unit_a'],'nm')

    def test_each_unit(self):
        for value,unit,shown in (('100','nm','40 nm'),('0.5','µm','200 nm'),('2','mm','800 µm')):
            if not self.p.rows:self.measure_both()
            self.bar('a',self.ENDS,value,unit,answer=True)
            self.assertEqual(self.p.table.item('1','values')[1],shown,(value,unit))

    def test_bad_input_is_said_and_changes_nothing(self):
        p=self.p
        p.bars['a'].value.set('200');p.bars['a'].unit.set('nm');p.apply_bar('a')
        self.assertIn('양 끝을 클릭',p.info['a'].get());self.assertIsNone(p.a.scale)
        for value,unit,words in (('','nm','양수'),('0','nm','양수'),('-5','nm','양수'),('이백','nm','양수'),('nan','nm','양수'),('200','','nm, µm, mm')):
            self.bar('a',self.ENDS,value,unit)
            self.assertIn(words,p.info['a'].get(),(value,unit));self.assertIsNone(p.a.scale)
            self.assertEqual(p.scale_side,'a')                        # still on the bar: the user corrects it there
            p.bar_buttons['a'].invoke()
        p.bar_buttons['a'].invoke();p.click('a',*p.to_screen((620,454)));p.click('a',*p.to_screen((620.5,454)))
        self.assertIn('너무 가깝',p.info['a'].get());self.assertEqual(len(p.bars['a'].points),1)

    def test_typed_but_not_applied_is_shown_and_not_used(self):
        p=self.p
        self.measure_both();self.bar('a',self.ENDS,'200','nm');self.bar('b',self.ENDS,'200','nm')
        p.bars['a'].value.set('400')
        self.assertIn('아직 적용 전',p.info['a'].get())
        self.assertEqual(p.table.item('1','values')[1],'80 nm')

    def test_asks_when_it_disagrees_and_no_keeps_the_old_one(self):
        """단위를 잘못 고르면(nm↔µm) 모든 값이 1000배 틀림: 읽어 둔 값·HFW·다른 사진과 다르면 물어봄."""
        p=self.p
        self.measure_both()
        p.a.read_scale=Scale.make('bar',self.ENDS,200,'nm');p.a.footer['hfw_nm']=float(p.a.image.width)
        text=self.bar('a',self.ENDS,'200','µm',answer=False)
        self.assertIsNotNone(text)
        self.assertIn('프로그램이 읽어 둔',text);self.assertIn('HFW',text)
        self.assertIsNone(p.a.scale);self.assertEqual(p.table.item('1','values')[1],'80 px')
        p.bar_buttons['a'].invoke()
        self.assertIsNone(self.bar('a',self.ENDS,'201','nm'))         # within 3 %: not asked
        text=self.bar('b',self.ENDS,'200','µm',answer=False)
        self.assertIn('두 사진의 축척이',text);self.assertIsNone(p.b.scale)

    def test_the_bar_is_clicked_on_the_picture_alone_in_its_own_pixels(self):
        """B는 A에 맞춰 옮겨 그려지므로 하단 바가 화면 밖에 있을 수 있음 → 찍는 동안 그 사진만 원래 좌표로."""
        p=self.p
        p.nudge(0,400);self.root.update()                              # B's footer is far outside A's frame now
        stage=dict(p.tf['stage'])
        p.bar_buttons['b'].invoke();self.settle()
        self.assertTrue(p.views['b'].canvas.winfo_ismapped());self.assertFalse(p.views['a'].canvas.winfo_ismapped())
        x,y=p.to_screen((820,454));w,h=p.views['b'].size()
        self.assertTrue(0<x<w and 0<y<h,(x,y,w,h))
        for q in self.ENDS:p.click('b',*p.to_screen(q))
        for got,want in zip(p.bars['b'].points,self.ENDS):
            self.assertAlmostEqual(got[0],want[0]);self.assertAlmostEqual(got[1],want[1])
        self.assertEqual(p.rows,[])                                   # bar clicks are never measurements
        p.bars['b'].value.set('200');p.bars['b'].unit.set('nm');p.apply_bar('b');self.settle()
        self.assertTrue(p.views['a'].canvas.winfo_ismapped() and p.views['b'].canvas.winfo_ismapped())
        self.assertEqual(p.tf['stage']['zoom'],stage['zoom'])

    def test_stopping_halfway_keeps_the_scale_in_use(self):
        p=self.p
        self.bar('a',self.ENDS,'200','nm')
        p.bar_buttons['a'].invoke();p.click('a',*p.to_screen((10,10)))
        p.mode.set('겹쳐 보기');p.mode_changed();self.settle()          # another view: the bar clicking ends too
        self.assertIsNone(p.scale_side)
        self.assertEqual([round(v) for q in p.bars['a'].points for v in q],[620,454,820,454])
        self.assertTrue(p.info['a'].get().startswith('✓'),p.info['a'].get());self.assertAlmostEqual(p.a.scale.x_nm,1)

    def test_the_typed_one_wins_over_a_late_reading_and_comes_back_with_its_image(self):
        p=self.p
        self.bar('a',self.ENDS,'200','nm')
        p.footer_done('a',p.a,Scale.make('bar',self.ENDS,200,'µm'))
        self.assertAlmostEqual(p.a.scale.x_nm,1);self.assertIn('3% 넘게',p.info['a'].get())
        p.load('a',self.b_path);self.assertIsNone(p.a.scale)
        p.load('a',self.a_path);self.assertAlmostEqual(p.a.scale.x_nm,1)
        self.assertEqual((p.bars['a'].value.get(),p.bars['a'].unit.get()),('200','nm'))

    def test_a_reading_does_not_replace_what_is_being_typed(self):
        p=self.p
        p.bars['a'].value.set('350')
        p.footer_done('a',p.a,Scale.make('bar',self.ENDS,200,'nm'))
        self.assertIsNone(p.a.scale);self.assertEqual(p.bars['a'].value.get(),'350')
        p.b.footer['green_points']=[(620.,454.),(820.,454.)]           # only the bar was found: the length is all that is left
        p.footer_done('b',p.b,None)
        self.assertIn('녹색 바',p.info['b'].get())
        p.bars['b'].value.set('200');p.bars['b'].unit.set('nm');p.apply_bar('b')
        self.assertAlmostEqual(p.b.scale.x_nm,1)

    def test_a_wild_ratio_does_not_blow_up_the_alignment(self):
        import pair_compare as pc
        a,b=self.p.a,self.p.b
        sizes=[]
        real=pc._gray
        with patch.object(pc,'_gray',lambda image,size=None:(sizes.append(size),real(image,size))[1]):
            pc.auto_align(a,b,1000.0)
        self.assertLessEqual(max(max(s) for s in sizes),6400)


class ImageChangeSpeed62(PairScreen):
    """이슈 #62: changing an image does only the work the view needs."""

    def test_side_by_side_does_not_draw_the_overlay_and_overlay_is_never_an_old_one(self):
        import numpy as np
        import pair_compare as pc
        p=self.p;calls=[];real=pc.warp_b
        with patch.object(pc,'warp_b',lambda *a:(calls.append(1),real(*a))[1]):
            p.load('b',self.b_path);p.load('a',self.a_path);self.settle()
            self.assertEqual(calls,[])
            p.mode.set('겹쳐 보기');p.mode_changed();self.settle()
            self.assertEqual(len(calls),1)
            p.nudge(7,-4);self.settle()
            self.assertEqual(len(calls),2)
            p.load('b',self.a_path);self.settle()
            for got,want in zip((p.aligned,p.mask),real(p.a,p.b,p.ratio,p.offset)):
                self.assertTrue(np.array_equal(np.asarray(got),np.asarray(want)))

    def test_the_scale_bar_of_an_image_is_read_once(self):
        import pair_compare as pc
        p=self.p;read=[]
        answers={p.a.digest:(None,[(620,454),(820,454)]),p.b.digest:(Scale.make('bar',[(620,454),(820,454)],200,'nm'),None)}
        by_size={}

        def reader(image,found):
            digest=next(q.digest for q in by_size.values() if q.image is image)
            read.append(digest);scale,green=answers[digest]
            found.update(hfw_nm=None,green_points=green)
            return scale

        def load(side,path):
            real=pc.open_picture

            def opened(*a):
                q=real(*a);by_size[side]=q
                return q
            with patch.object(pc,'open_picture',opened):p.load(side,path)
            until(lambda:'읽는 중' not in getattr(p,side).scale_source,self.root)
        p.footers.clear()
        with patch.object(pc,'footer_scale',reader):
            load('b',self.a_path);load('b',self.b_path)
            first=(p.b.scale,p.b.scale_source,p.bars['b'].value.get(),p.bars['b'].unit.get())
            self.assertEqual(len(read),2)
            load('b',self.a_path)
            self.assertIsNone(p.b.scale);self.assertIn('px',p.b.scale_source);self.assertEqual(len(p.bars['b'].points),2)
            load('b',self.b_path)
            self.assertEqual(len(read),2)
            self.assertEqual((p.b.scale,p.b.scale_source,p.bars['b'].value.get(),p.bars['b'].unit.get()),first)
            self.assertEqual(first[2:],('200','nm'))


class ResultTableFits236(PairScreen):
    """#236-3 (피클 #157에 이어): 허브 기본 창 1320×850에서 결과 표가 잘리지 않음."""

    def fill(self,n=6):
        import pair_compare as pc
        p=self.p
        p.a.scale=p.b.scale=Scale.make('bar',[(620,454),(820,454)],200,'µm')
        p.rows=[pc.PairRow('가로',[[10,20*k],[170.7,20*k]],[[10,20*k],[190.4,20*k]]) for k in range(1,n+1)]
        p.refresh();self.settle()

    def rows_in_sight(self):
        t=self.p.table
        return sum(1 for i in t.get_children() if t.bbox(i) and sum(t.bbox(i)[1::2])<=t.winfo_height())

    def buttons(self):
        found=[]
        def walk(w):
            if w.winfo_class()=='TButton' and w.winfo_ismapped():found.append(w)
            for c in w.winfo_children():walk(c)
        walk(self.p.measure_box);walk(self.p.scale_box)
        return found

    def check_whole(self):
        t=self.p.table
        from tkinter import font as tkfont
        from suite import theme
        f=tkfont.Font(root=self.root,family=theme.font_family(self.root),size=10)
        bold=tkfont.Font(root=self.root,family=theme.font_family(self.root),size=9,weight='bold')
        right=0
        for c in t['displaycolumns']:
            x,_y,w,_h=t.bbox('1',c);right=max(right,x+w)
            self.assertLessEqual(f.measure(t.set('1',c)),w,c)            # no number cut inside its column
            self.assertLessEqual(bold.measure(t.heading(c,'text')),w,c)
        self.assertLessEqual(right,t.winfo_width())                    # no column past the edge
        for b in self.buttons():
            self.assertGreaterEqual(b.winfo_width(),b.winfo_reqwidth(),b.cget('text'))
            self.assertGreaterEqual(b.winfo_height(),b.winfo_reqheight(),b.cget('text'))

    def test_default_window(self):
        if self.root.winfo_screenwidth()<1320 or self.root.winfo_screenheight()<850:
            self.skipTest('화면이 1320×850보다 작음 (CI 가상 화면) — 아래 높이별 검사가 같은 순서를 확인')
        self.assertEqual((self.root.winfo_width(),self.root.winfo_height()),(1320,850))
        self.p.set_role('a','normal');self.p.set_role('b','defect')      # the longest headings
        self.fill()
        self.assertEqual(self.p.table.heading('diff','text'),'차이 불량B−정상A')
        self.assertEqual(self.p.table.item('1','values')[1:5],('160.7 µm','180.4 µm','+19.7 µm','+12.3%'))
        self.assertGreaterEqual(self.rows_in_sight(),4)
        self.check_whole()

    def test_lower_box_keeps_buttons_whole_and_only_the_table_gives_way(self):
        self.fill()
        box=self.p.measure_box
        width=box.winfo_width();box.pack_forget()
        full=box.winfo_reqheight()
        seen=[]
        for h in (full+120,full,full-50):
            box.place(x=0,y=0,width=max(width,400),height=h);self.settle()
            for b in self.buttons():self.assertGreaterEqual(b.winfo_height(),b.winfo_reqheight(),(h,b.cget('text')))
            seen.append(self.rows_in_sight())
        self.assertGreaterEqual(seen[1],3,seen);self.assertGreater(seen[0],seen[2],seen)

    def test_the_reason_is_readable_in_full_when_its_column_is_not_shown(self):
        p=self.p
        self.fill(2)
        p.rows[1].axis_b='세로';p.rows[1].b=[[10,20],[10,60]];p.refresh()
        self.assertEqual(p.reason.get(),'#2 측정 방향이 달라 비교할 수 없음 (A 가로 · B 세로)')
        p.table.selection_set('1');self.settle()
        self.assertEqual(p.reason.get(),'#1 직접 지정')
        p.fit_columns(10);self.assertNotIn('why',p.table['displaycolumns'])
        p.fit_columns(2000);self.assertIn('why',p.table['displaycolumns'])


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
                self.assertEqual([v[1:5] for v in table()],[('30 nm','51 nm','+21 nm','+70.0%'),('50 nm','-','-','-')])
                move_to(0,0)                                       # B corrected — no new import
                rows=table()
                self.assertEqual([v[1:5] for v in rows],[('30 nm','-','-','-'),('50 nm','51 nm','+1 nm','+2.0%')])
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
                self.assertEqual(table()[0][1:6],('30 nm','51 nm','+21 nm','+70.0%','같은 위치(자동)'))
                p.table.selection_set(('1',));p.pair_rows();root.update()
                self.assertEqual(table()[0][1:6],('30 nm','51 nm','+21 nm','+70.0%','직접 지정'))
                saved=p.save();root.update()
                self.assertEqual(table()[0][1:6],('30 nm','51 nm','+21 nm','+70.0%','직접 지정'))   # right after saving
                t=json.loads((saved/'겹쳐비교기록.json').read_text('utf-8'))['measurements'][0]
                self.assertEqual((t['a_value'],t['b_value'],t['difference'],t['match']),(30,51,21,'user'))
                move_to(0,0)
                self.assertEqual(table()[0][1:6],('30 nm','51 nm','+21 nm','+70.0%','직접 지정'))   # after moving B
                saved=p.save();root.update()
                t=json.loads((saved/'겹쳐비교기록.json').read_text('utf-8'))['measurements'][0]
                self.assertEqual((t['a_value'],t['b_value'],t['difference'],t['match']),(30,51,21,'user'))
                p.table.selection_set(('1',));p.unpair_rows();root.update()
                self.assertEqual([v[1:3] for v in table()][:2],[('30 nm','-'),('-','51 nm')])
                # A pair the user makes survives further moves.
                move_to(0,0)
                p.table.selection_set(('1','2'));p.pair_rows();root.update()   # A 30 with B 51 by hand
                self.assertEqual(table()[0][1:6],('30 nm','51 nm','+21 nm','+70.0%','직접 지정'))
                move_to(0,-25);move_to(0,0)
                self.assertEqual(table()[0][1:6],('30 nm','51 nm','+21 nm','+70.0%','직접 지정'))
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
                self.assertEqual([v[1:4] for v in table()],[('30 nm','-','-'),('50 nm','51 nm','+1 nm')])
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
                want=sorted([('가로','30 nm','30 nm','+0 nm'),('세로','20 nm','20 nm','+0 nm')])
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
                    x,y=p.to_screen(point,side);p.click(side,x,y);root.update()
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
                self.assertEqual(p.table.item('1','values')[3:6],('+0 px','+0.0%','직접 지정'))
                p.table.selection_set('1');p.unpair_rows()
                self.assertEqual(len(p.table.get_children()),2)
                self.assertEqual(p.table.item('1','values')[3],'-')
                self.assertIn('짝 없음 2개',p.result.get())
                p.table.selection_set(('1','2'));p.pair_rows()
                self.assertEqual(len(p.table.get_children()),1)
                self.assertEqual(p.table.item('1','values')[3:6],('+0 px','+0.0%','직접 지정'))
            finally:
                with patch('tkinter.messagebox.askyesno',return_value=True):hub.request_close()
        finally:
            try:root.destroy()
            except tk.TclError:pass


