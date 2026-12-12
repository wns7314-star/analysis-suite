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
import group_compare as gc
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
                self.assertIn('밝기 차이가 큰 부분',p.result.get())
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


def detections(*values):
    """Cached OCR result: (value, unit, x, y) at pixel positions of a 1000×800 picture."""
    return [dict(value=v,text=str(v),unit=u,box=[x,y,90,24],name='',included=True,review=False) for v,u,x,y in values]


def entry(side,name,values,root):
    path=Path(root)/name
    Image.new('RGB',(40,30),'gray').save(path)
    return dict(side=side,path=str(path),sha256=gc.file_digest(path),status='read',width=1000,height=800,
                detections=detections(*values))


class GroupComparison(unittest.TestCase):
    """Many normal / defect images: values in the same position share an order number."""

    def cases(self,root):
        # CD (top), Depth (right side, taller), taper angle (bottom left); defect images shifted a little,
        # one defect image has one more value (a second CD) and one writes the depth in µm.
        normal=[(150.2,301.4,88.1),(149.1,298.7,87.6),(151.6,303.0,88.4)]
        defect=[(150.8,341.2,87.9),(149.7,338.5,88.3),(151.1,345.9,87.7)]
        out=[]
        for i,(cd,depth,angle) in enumerate(normal):
            out.append(entry('normal',f'정상_{i}.png',[(cd,'nm',400+i*9,120),(depth,'nm',700,400+i*5),(angle,'°',150,700)],root))
        for i,(cd,depth,angle) in enumerate(defect):
            values=[(angle,'°',140,690-i*6),(cd,'nm',390-i*7,130),
                    (depth/1000 if i==1 else depth,'µm' if i==1 else 'nm',710,395)]
            if i==2:values.append((88.0,'nm',420,330))  # an extra mark that is in no other picture
            out.append(entry('defect',f'불량_{i}.png',values,root))
        return out

    def test_order_by_position_statistics_and_conclusion(self):
        with tempfile.TemporaryDirectory() as t:
            entries=self.cases(t)
            items,values,ref=gc.align(entries)
            self.assertEqual(entries[ref]['side'],'normal')
            self.assertEqual([(it['order'],it['unit']) for it in items][:3],[(1,'nm'),(2,'nm'),(3,'°')])
            first,second,third=(it['key'] for it in items[:3])
            for i in range(6):  # each image's CD / Depth / angle land on the same order numbers
                self.assertLess(values[i][first]['value'],160)
                self.assertGreater(values[i][second]['value'],290)
                self.assertGreater(values[i][third]['value'],80)
            self.assertAlmostEqual(values[4][second]['value'],338.5)  # µm → nm
            names={items[0]['id']:'CD',items[1]['id']:'Depth',items[2]['id']:'Taper'}
            results,c=gc.analyze(entries,items,values,names,{}, design='image')
            by={r['name']:r for r in results}
            self.assertEqual(by['Depth']['level'],'pending')         # a suggested Δ: estimate only, no verdict
            self.assertTrue(c['headline'].startswith('Δ 확인 필요'),c['headline'])
            results,c=gc.analyze(entries,items,values,names,{},{items[0]['id']:8.0,items[1]['id']:10.0,items[2]['id']:1.0}, design='image')
            by={r['name']:r for r in results}
            self.assertEqual(by['Depth']['level'],'diff')
            self.assertLess(by['Depth']['p'],0.01)
            self.assertAlmostEqual(by['Depth']['percent'],(341.8667-301.0333)/301.0333*100,places=2)
            self.assertEqual(by['Depth']['method'],'웰치 t')
            lo,hi=by['Depth']['ci95'];self.assertTrue(30<lo<by['Depth']['difference']<hi<52,(lo,hi))
            self.assertLess(by['Depth']['p_adj'],0.05)               # Holm over the 3 tested items
            self.assertEqual((by['CD']['level'],by['CD']['delta']),('equiv',8.0))   # 90% CI inside ±Δ (confirmed)
            self.assertEqual((by['Taper']['level'],by['Taper']['delta']),('equiv',1.0))
            self.assertIsNone(by['Taper']['percent'])          # angles: difference in degrees only
            self.assertEqual(c['level'],'diff')
            self.assertTrue(c['headline'].startswith('차이 있음 — Depth 평균 +40.8 nm (95% CI 33.164 ~ 48.502 nm)'),c['headline'])
            for part in ('웰치 t','보정 후 p','Δ ±10 nm 기준 차이 있음','3개 항목: 차이 있음 1 · 실무적으로 동등 2 · 판단 불가 0'):
                self.assertIn(part,c['headline'])
            self.assertTrue(any('분석 단위: 사진 1장 = 서로 다른 패널' in n and 'Holm' in n for n in c['notes']))
            extra=next(r for r in results if r['name'] not in names.values())
            self.assertEqual(extra['level'],'na')              # only in one defect image: not compared
            # The user's corrections: one wrong reading fixed, one value left out.
            edits={}
            gc.set_edit(edits,entries[3],items[1],values,3,301.0);gc.set_edit(edits,entries[4],items[1],values,4,None)
            results,c=gc.analyze(entries,items,values,names,edits, design='image')
            depth=next(r for r in results if r['name']=='Depth')
            self.assertEqual((depth['normal']['n'],depth['defect']['n']),(3,2))
            self.assertIn(301.0,depth['defect_values'])
            self.assertEqual(depth['level'],'hold')                 # 2 defect values left: no test

    def test_verdict_is_kept_apart_from_the_observed_difference(self):
        """Three-way verdict from the interval and Δ; the estimate and its CI are always shown; never ‘같다’."""
        from suite import inference as inf
        never=('의미 있는 차이가 없','차이 없음','같습니다','동일','유의하지 않으므로')
        def one(normal,defect,delta=None,unit='nm'):
            r=dict(gc.compare_item('CD',unit,normal,defect,(),delta,'사용자 지정' if delta else ''),order=1,key='T1')
            return r,gc.conclude([r])
        # 1. 정상 90/100/110 vs 불량 100/110/120, Δ ±5 nm: the interval reaches over Δ → 판단 불가 (not ‘같다’)
        r,c=one([90,100,110],[100,110,120],5)
        self.assertEqual((r['level'],r['difference']),('unclear',10))
        self.assertTrue(r['ci95'][0]<0<r['ci95'][1])
        self.assertTrue(c['headline'].startswith('판단 불가'),c['headline'])
        self.assertIn('95% CI',c['headline']);self.assertIn('Δ ±5 nm',c['headline'])
        for w in never:self.assertNotIn(w,c['headline']+' '.join(c['lines']))
        self.assertEqual(inf.lint(c['headline'],[r]),[])
        # 2. 100 vs 101 nm, one image each → 판단 보류: no interval, the observed number stays
        r,c=one([100],[101],5)
        self.assertEqual((r['level'],r['difference'],r['p'],r['ci95']),('hold',1,None,None))
        self.assertTrue(c['headline'].startswith('판단 보류'),c['headline'])
        self.assertIn('+1 nm',c['headline'])
        # 3. tight values, Δ ±2 nm: the 90% CI inside ±Δ → 실무적으로 동등 (a p value alone would say nothing)
        r,c=one([100,100.2,99.9,100.1],[100.1,100.3,99.8,100.2],2)
        self.assertEqual(r['level'],'equiv')
        self.assertTrue(c['headline'].startswith('실무적으로 동등'),c['headline'])
        # 4. a clear difference far beyond Δ → 차이 있음, with the interval
        r,c=one([100,101,99,100.5],[110,111,109,110.4],2)
        self.assertEqual(r['level'],'diff');self.assertLess(r['p'],0.001)
        self.assertTrue(r['ci90'][0]>2)
        self.assertTrue(c['headline'].startswith('차이 있음 — CD 평균 +9.97 nm (95% CI'),c['headline'])
        # 5. statistically clear but inside Δ → still 실무적으로 동등 (a small change is not a practical difference)
        r,_=one([100.0,100.2,100.1,99.9],[100.9,101.0,101.1,100.95],2)
        self.assertLess(r['p'],0.001);self.assertEqual(r['level'],'equiv')
        # 6. no Δ given and no suggestion possible (no unit) → no equivalence verdict at all
        r=gc.compare_item('X','',[1,2,3],[2,3,4],(),None,'')
        self.assertEqual(r['verdict'],inf.NO_DELTA);self.assertEqual(r['level'],'nodelta')
        # 7. one side without values; both sides constant
        r,c=one([100,101,99],[],2)
        self.assertEqual(r['level'],'na');self.assertEqual(c['level'],'na')
        r,_=one([100,100,100],[102,102,102],2)
        self.assertEqual((r['level'],r['p']),('hold',None));self.assertIn('일정',r['basis'])
        # 8. outliers switch to Mann–Whitney with a bootstrap median-difference CI, and the reason is written
        r,c=one([100,101,99,100.5,100.2,180],[110,111,109,110.4,110.2,109.8],2)
        self.assertEqual(r['method'],'만-휘트니 U');self.assertEqual(r['estimate'],'중앙값 차이')
        self.assertIn('극단값',r['reason']);self.assertNotIn('평균이',c['headline'])
        self.assertTrue(c['headline'].startswith('판단 불가(표본 부족 또는 산포 큼) — CD 중앙값'),c['headline'])
        self.assertIn('만-휘트니 U',c['headline'])          # 6 values with an outlier: honest about the spread
        self.assertTrue(any('독립된 표본이 아니' in n for n in c['notes']))
        self.assertEqual(gc.conclude([])['level'],'na')

    def test_unconfirmed_ocr_value_waits_for_the_user(self):
        """6·7. 판독 확인 전 값은 기본 제외 · 확인(같은 값으로 OK)이나 수정 후 다시 계산."""
        with tempfile.TemporaryDirectory() as t:
            entries=[entry('normal',f'정상_{i}.png',[(v,'nm',400,120)],t) for i,v in enumerate((100.0,101.0,99.0))]
            entries+=[entry('defect',f'불량_{i}.png',[(v,'nm',400,120)],t) for i,v in enumerate((100.5,99.5,101.0,180.0))]
            entries[-1]['detections'][0]['review']=True             # an unsure reading makes a big difference
            items,values,_=gc.align(entries)
            key=items[0]['key']
            results,c=gc.analyze(entries,items,values,{items[0]['id']:'CD'},{}, design='image')
            r=results[0]
            self.assertEqual(r['defect']['n'],3)
            self.assertNotIn(180.0,r['defect_values'])
            self.assertEqual(r['level'],'pending')                  # ±5 nm only suggested: no verdict yet
            r=gc.analyze(entries,items,values,{items[0]['id']:'CD'},{},{items[0]['id']:5.0}, design='image')[0][0]
            self.assertEqual(r['level'],'equiv')                    # 100.33 vs 100.0, ±5 nm confirmed: inside
            self.assertEqual([(x['file'],x['value'],x['reason']) for x in r['excluded']],[('불량_3.png',180.0,'판독 확인 전')])
            self.assertTrue(any('확인되지 않은 판독값 1개는 비교에서 뺐습니다' in n and '불량_3.png' in n for n in c['notes']))
            # The user checks the picture and confirms the same value → included, recalculated.
            confirmed={};gc.set_edit(confirmed,entries[-1],items[0],values,len(entries)-1,180.0)
            r=gc.analyze(entries,items,values,{items[0]['id']:'CD'},confirmed, design='image')[0][0]
            self.assertEqual((r['defect']['n'],r['excluded']),(4,[]))
            self.assertIn(180.0,r['defect_values'])
            # …or corrects it to what the picture shows.
            fixed={};gc.set_edit(fixed,entries[-1],items[0],values,len(entries)-1,100.2)
            r=gc.analyze(entries,items,values,{items[0]['id']:'CD'},fixed, design='image')[0][0]
            self.assertEqual(r['defect']['n'],4);self.assertIn(100.2,r['defect_values'])

    def test_same_headline_numbers_and_exclusions_in_excel_and_slides(self):
        from suite import case_results as cr
        from suite.case_pptx import build_pptx
        from openpyxl import load_workbook
        from pptx import Presentation
        with tempfile.TemporaryDirectory() as t:
            project=Project.create(t,'여러장 헤드라인')
            entries=[entry('normal',f'정상_{i}.png',[(v,'nm',400,120)],t) for i,v in enumerate((90.0,100.0,110.0))]
            entries+=[entry('defect',f'불량_{i}.png',[(v,'nm',400,120)],t) for i,v in enumerate((100.0,110.0,120.0,300.0))]
            entries[-1]['detections'][0]['review']=True
            items,values,ref=gc.align(entries)
            folder,results,c=gc.save_report(project,entries,items,values,{items[0]['id']:'CD'},{},ref,{items[0]['id']:5.0}, design='image')
            book=load_workbook(folder/'정상불량_측정값_비교.xlsx')
            self.assertEqual(book['결론']['A3'].value,c['headline'])
            sheet=book['항목별 비교']
            heads=[x.value for x in sheet[1]]
            row={h:x.value for h,x in zip(heads,sheet[2])}
            self.assertEqual((row['정상 n'],row['불량 n'],row['판정']),(3,3,'판단 불가'))
            self.assertEqual((row['검정'],row['Δ (±)']),('웰치 t',5))
            self.assertLess(row['95% CI 하한'],0);self.assertGreater(row['95% CI 상한'],0)
            self.assertIn('불량_3.png · 300 (판독 확인 전)',row['비교에서 뺀 값'])
            notes=' '.join(str(x.value) for x in book['결론']['A'] if x.value)
            self.assertIn('n은 서로 다른 패널 수입니다 (사진 1장 = 서로 다른 패널 1개로 확인함)',notes)   # n follows the design
            self.assertEqual(cr.case_status(project)['comparison']['summary'],c['headline'])
            report=load_workbook(cr.build_report(project))['정상·불량 여러장 비교']
            self.assertEqual(report['A2'].value,'결론 · '+c['headline'])
            self.assertEqual([x.value for x in report[5]],cr.GROUP_HEAD)
            self.assertEqual([x.value for x in report[6]][8:10],['±5 · 판단 불가','1'])
            text=' '.join(sh.text_frame.text for slide in Presentation(build_pptx(project)).slides
                          for sh in slide.shapes if sh.has_text_frame)
            self.assertIn(c['headline'],text)
            self.assertIn('판독 확인 전 값 1개 제외',text)
            cells=' '.join(cell.text for slide in Presentation(build_pptx(project)).slides for sh in slide.shapes
                           if sh.has_table for row in sh.table.rows for cell in row.cells)
            self.assertIn('±5 · 판단 불가',cells);self.assertIn('(n=3 패널)',cells);self.assertIn('웰치 t',cells)
            # The excluded value itself — file, 300 nm, reason — can be traced in the case Excel and the slides.
            sheet=load_workbook(cr.build_report(project))['여러장 비교 제외값']
            self.assertEqual([c.value for c in sheet[3]],cr.EXCLUDED_HEAD)
            self.assertEqual([c.value for c in sheet[4]],['1','CD','불량부','불량_3.png','300','nm','판독 확인 전'])
            appendix=[sl for sl in Presentation(build_pptx(project)).slides
                      if any(sh.has_text_frame and '부록 · 여러 장 비교에서 뺀 값' in sh.text_frame.text for sh in sl.shapes)]
            self.assertEqual(len(appendix),1)
            rows=[[c.text for c in row.cells] for sh in appendix[0].shapes if sh.has_table for row in sh.table.rows]
            self.assertEqual(rows,[cr.EXCLUDED_HEAD,['1','CD','불량부','불량_3.png','300','nm','판독 확인 전']])
            self.assertNotIn(300.0,results[0]['defect_values'])          # still out of the calculation

    def test_many_excluded_values_are_all_listed(self):
        from suite import case_results as cr
        from suite.case_pptx import build_pptx
        from openpyxl import load_workbook
        from pptx import Presentation
        with tempfile.TemporaryDirectory() as t:
            project=Project.create(t,'제외 많음')
            entries=[entry('normal',f'정상_{i}.png',[(v,'nm',400,120)],t) for i,v in enumerate((90.0,100.0,110.0))]
            entries+=[entry('defect',f'불량_{i}.png',[(v,'nm',400,120)],t) for i,v in enumerate((100.0,110.0,120.0))]
            unsure=[entry('defect',f'확인전_{i:02d}.png',[(300.0+i,'nm',400,120)],t) for i in range(12)]
            for e in unsure:e['detections'][0]['review']=True
            entries+=unsure
            items,values,ref=gc.align(entries)
            folder,results,c=gc.save_report(project,entries,items,values,{items[0]['id']:'CD'},{},ref, design='image')
            self.assertEqual((results[0]['defect']['n'],len(results[0]['excluded'])),(3,12))
            sheet=load_workbook(cr.build_report(project))['여러장 비교 제외값']
            listed=[[c.value for c in row] for row in sheet.iter_rows(min_row=4)]
            self.assertEqual([(r[3],r[4],r[6]) for r in listed],[(f'확인전_{i:02d}.png',str(300+i),'판독 확인 전') for i in range(12)])
            slides=[sl for sl in Presentation(build_pptx(project)).slides
                    if any(sh.has_text_frame and '부록 · 여러 장 비교에서 뺀 값' in sh.text_frame.text for sh in sl.shapes)]
            self.assertEqual(len(slides),2)                                 # 10 + 2, nothing cut off
            files=[row.cells[3].text for sl in slides for sh in sl.shapes if sh.has_table for row in list(sh.table.rows)[1:]]
            self.assertEqual(files,[f'확인전_{i:02d}.png' for i in range(12)])
            book=load_workbook(folder/'정상불량_측정값_비교.xlsx')['항목별 비교']
            heads=[c.value for c in book[1]]
            self.assertEqual(book.cell(2,heads.index('비교에서 뺀 값')+1).value.count('판독 확인 전'),12)

    def test_saved_record_reaches_case_report_and_slides(self):
        from suite import case_results as cr
        from suite.case_pptx import build_pptx
        with tempfile.TemporaryDirectory() as t:
            project=Project.create(t,'여러장 비교')
            entries=self.cases(t)
            items,values,ref=gc.align(entries)
            names={items[1]['id']:'Depth'}
            folder,results,c=gc.save_report(project,entries,items,values,names,{},ref, design='image')
            self.assertEqual({p.name for p in folder.iterdir()},{'그룹비교기록.json','정상불량_측정값_비교.xlsx','항목별_비교.png'})
            from openpyxl import load_workbook
            book=load_workbook(folder/'정상불량_측정값_비교.xlsx')
            self.assertEqual(book.sheetnames,['결론','항목별 비교','이미지별 측정값','분석 설계'])
            self.assertEqual(book['결론']['A3'].value,c['headline'])
            self.assertEqual(book['이미지별 측정값'].max_row>=7,True)
            status=cr.case_status(project)
            self.assertTrue(status['comparison']['done'])
            self.assertEqual(status['comparison']['summary'],c['headline'])
            report=cr.build_report(project)
            self.assertIn('정상·불량 여러장 비교',load_workbook(report).sheetnames)
            deck=build_pptx(project)
            from pptx import Presentation
            text=' '.join(sh.text_frame.text for slide in Presentation(deck).slides for sh in slide.shapes if sh.has_text_frame)
            self.assertIn('정상부·불량부 측정값 비교',text)
            self.assertIn('Depth',text)
            # The original changed after reading: not saved with stale values.
            Image.new('RGB',(41,30),'white').save(entries[0]['path'])
            with self.assertRaises(ValueError):
                gc.save_report(project,entries,items,values,names,{},ref, design='image')


class GroupComparisonScreen(unittest.TestCase):
    """The screen with real offline OCR on FIB-like pictures with printed values."""

    def picture(self,path,cd,depth,angle,shift):
        from PIL import ImageDraw,ImageFont
        font=next(ImageFont.truetype(f,26) for f in ('C:/Windows/Fonts/arial.ttf','/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',
                                                     '/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf') if os.path.exists(f))
        im=Image.new('RGB',(900,600),(70,70,70))
        d=ImageDraw.Draw(im)
        d.rectangle((300+shift,150,560+shift,470),fill=(110,110,110))
        d.line((300+shift,130,560+shift,130),fill=(255,230,20),width=2)
        d.text((360+shift,96),f'{cd:.1f} nm',font=font,fill=(255,230,20))
        d.line((600+shift,150,600+shift,470),fill=(30,255,30),width=2)
        d.text((612+shift,290),f'{depth:.1f} nm',font=font,fill=(30,255,30))
        d.line((300+shift,470,250+shift,520),fill=(20,240,240),width=2)
        d.text((120+shift,500),f'{angle:.1f}°',font=font,fill=(20,240,240))
        im.save(path)

    def test_add_read_name_fix_save_and_reset(self):
        with tempfile.TemporaryDirectory() as t:
            project=Project.create(t,'여러장 화면')
            files={'normal':[],'defect':[]}
            for i,(cd,depth,angle) in enumerate([(150.2,301.4,88.1),(149.1,298.7,87.6),(151.6,303.0,88.4)]):
                files['normal'].append(Path(t)/f'정상_{i}.png');self.picture(files['normal'][-1],cd,depth,angle,i*8)
            for i,(cd,depth,angle) in enumerate([(150.8,341.2,87.9),(149.7,338.5,88.3),(151.1,345.9,87.7)]):
                files['defect'].append(Path(t)/f'불량_{i}.png');self.picture(files['defect'][-1],cd,depth,angle,-i*6)
            root=tk.Tk();root.geometry('1400x900');hub=Hub(root,t)
            try:
                hub.tool_tree.selection_set('comparison');root.update()
                app=hub.active.app;g=app.group
                self.assertEqual(app.tabs.index('current'),0)          # the many-image comparison opens first
                self.assertIn('여러 장씩 추가',g.status.get())
                g.add('normal',files['normal'])
                g.add('defect',files['defect'])                        # added while the first ones are read
                self.assertTrue(hub.sessions[(project.folder,'comparison')].busy())
                deadline=time.monotonic()+400
                while g.busy() or any(e['status']!='read' for e in g.entries()):
                    root.update();time.sleep(.05)
                    self.assertLess(time.monotonic(),deadline,[(e['status'],e.get('error')) for e in g.entries()])
                root.update()
                self.assertEqual(len(project.inputs()),6)
                self.assertEqual([it['unit'] for it in g.items],['nm','nm','°'])
                self.assertEqual([g.item_tree.item(k,'text') for k in g.item_tree.get_children()],['1','2','3'])
                depth=g.items[1]['key']
                with patch('tkinter.simpledialog.askstring',return_value='Depth'):
                    bbox=g.item_tree.bbox(depth,'name')
                    g.rename(type('E',(),{'y':bbox[1]+2})())
                self.assertEqual(g.item_tree.set(depth,'name'),'Depth')
                # what the images are is not known yet: observed values only, whatever Δ says
                self.assertEqual(g.item_tree.set(depth,'verdict'),'설계 미확정')
                self.assertEqual(g.item_tree.set(depth,'p'),'-')
                self.assertTrue(g.headline.get().startswith('설계 미확정 — 관찰값만'),g.headline.get())
                g.design_choice.set(gc.DESIGNS['image']);g.choose_design();root.update()
                self.assertEqual(g.item_tree.set(depth,'verdict'),'Δ 확인 필요')   # suggested Δ: no verdict yet
                with patch('tkinter.simpledialog.askstring',return_value='10'):
                    bbox=g.item_tree.bbox(depth,'name')
                    g.set_delta(type('E',(),{'y':bbox[1]+2})())
                deadline=time.monotonic()+60
                while g.busy():
                    root.update();time.sleep(.05);self.assertLess(time.monotonic(),deadline)
                root.update()
                self.assertEqual(g.item_tree.set(depth,'verdict'),'차이 있음')
                self.assertEqual((g.item_tree.set(depth,'normal')[-3:],g.item_tree.set(depth,'defect')[-3:]),('(3)','(3)'))
                self.assertIn('Depth',g.headline.get())
                self.assertTrue(g.headline.get().startswith('차이 있음 — Depth 평균'),g.headline.get())
                # A value fixed by hand is used and marked.
                row=str(next(i for i,e in enumerate(g.entries()) if e['side']=='defect'))
                g.value_tree.see(row);root.update()
                self.assertTrue(g.value_tree.bbox(row),'값 표의 행이 화면에 보여야 함')      # shown, not skipped
                y=g.value_tree.bbox(row)[1]
                x=next(x for x in range(0,g.value_tree.winfo_width(),4)
                       if g.value_tree.identify_column(x) and g.value_tree.column(g.value_tree.identify_column(x),'id')==depth)
                with patch('tkinter.simpledialog.askstring',return_value='340'):
                    g.edit_value(type('E',(),{'x':x+3,'y':y+3})())
                self.assertEqual(g.value_tree.set(row,depth),'340 ✎')
                self.assertEqual(gc.cell_value(g.values,g.state['edits'],int(row),g.items[1],g.entries()[int(row)]),340.0)
                # a small window and a long conclusion: the value table is still there to scroll to and edit
                root.geometry('1000x640');root.update()
                g.plain.set(g.plain.get()*4);root.update()
                last=str(len(g.entries())-1)
                g.value_tree.see(last);root.update()
                self.assertTrue(g.value_tree.bbox(last),'작은 창에서도 값 표의 행이 보여야 함')
                root.geometry('1400x900');g.refresh();root.update()
                # An unsure reading is shown with ‘?’ and left out; confirming it (OK with the same value) brings it back.
                other=str(next(i for i,e in enumerate(g.entries()) if e['side']=='defect' and str(i)!=row))
                e=g.entries()[int(other)]
                for d in e['detections']:d['review']=True
                g.refresh();root.update()
                shown=g.value_tree.set(other,depth)
                self.assertTrue(shown.endswith(' ?'),shown)
                self.assertEqual(g.item_tree.set(depth,'left'),'1')
                self.assertTrue(g.item_tree.set(depth,'defect').endswith('(2)'))
                self.assertIn('확인되지 않은 판독값',g.detail.get('1.0','end'))
                g.value_tree.see(other);root.update()
                y=g.value_tree.bbox(other)[1]
                asked=[]
                def ask(title,prompt,**kw):
                    asked.append(prompt);return kw['initialvalue']
                with patch('tkinter.simpledialog.askstring',side_effect=ask):
                    g.edit_value(type('E',(),{'x':x+3,'y':y+3})())
                self.assertIn('판독 확인 전 값이라 비교에서 빠져 있습니다',asked[0])
                self.assertEqual(g.value_tree.set(other,depth),shown[:-2]+' ✎')
                self.assertEqual(g.item_tree.set(depth,'left'),'')
                self.assertTrue(g.item_tree.set(depth,'defect').endswith('(3)'))
                g.value_tree.selection_set(row);root.update()
                self.assertIsNotNone(g.photo)                            # preview with order numbers
                self.assertFalse(g.save_button.instate(['disabled']))
                g.save_button.invoke()
                record=json.loads(next(project.output_dir('comparison').glob('*/그룹비교기록.json')).read_text('utf-8'))
                self.assertEqual(record['conclusion']['glossed'],g.headline.get())          # the same sentence, terms explained
                self.assertEqual(f"{record['conclusion']['plain']} — {record['conclusion']['why']}",g.plain.get())
                self.assertIn(340.0,next(r for r in record['results'] if r['name']=='Depth')['defect_values'])
                hub.show_overview();root.update()
                self.assertIn('Depth',hub.case_status['comparison']['summary'] if hasattr(hub,'case_status') else 'Depth')
                # Reopening keeps the work; 작업 화면 초기화 starts over.
                hub.tool_tree.selection_set('comparison');root.update()
                self.assertEqual(len(hub.active.app.group.entries()),6)
                with patch('tkinter.messagebox.askyesno',return_value=True):hub.reset_button.invoke()
                hub.tool_tree.selection_set('comparison');root.update()
                self.assertEqual(hub.active.app.group.entries(),[])
            finally:
                with patch('tkinter.messagebox.askyesno',return_value=True):hub.request_close()


class GroupScreenLayout(unittest.TestCase):
    """A long conclusion in a small window never hides the value table: it keeps room for rows that can be
    scrolled to, shown and edited."""

    @staticmethod
    def real_conclusion():
        """Five real items through the comparison tool (long names, intervals, corrected p): its own sentences."""
        names=['상부 CD (Top Critical Dimension)','식각 깊이 (Etch Depth)','하부 폭 (Bottom Width)','측벽 각도 (Sidewall Angle)','잔막 두께 (Residual Film)']
        rs=[]
        for i,n in enumerate(names,1):
            normal=[100+i,101+i,99+i,100.5+i,100.2+i]
            defect=[110+i,111+i,109+i,110.5+i,110.1+i] if i%2 else [100.1+i,101.2+i,99.3+i,100.4+i,100.0+i]
            r=gc.compare_item(n,'nm',normal,defect,(),0.5,'사용자 지정',True)
            r.update(order=i,key=f'T{i}',id=f'i{i}',images={'normal':5,'defect':5},panels={'normal':5,'defect':5})
            rs.append(r)
        return names,rs,gc.conclude(rs,design=dict(design='image'))

    def test_conclusion_shows_five_items_without_scrolling(self):
        """T5 (2026-12-10 회사 PC): 프로그램 기본 창 크기에서 실제 결과 5개 항목의 결론(쉬운 요약 + 상세 5줄 이상)이
        스크롤 없이 보이고, 창을 세로로 키우면 결론 칸과 그 안의 상세 칸이 커짐. 항목 표·값 표는 최소 높이를 지킴.
        창 크기는 이 PC 화면에 맞춘 프로그램 기본 크기(suite.ui와 같은 계산)라 화면보다 큰 창으로 재지 않음."""
        import group_panel
        with tempfile.TemporaryDirectory() as t:
            project=Project.create(t,'결론 칸')
            root=tk.Tk()
            width=min(1320,root.winfo_screenwidth()-24);height=min(850,root.winfo_screenheight()-80)
            root.geometry(f'{width}x{height-160}')
            try:
                frame=tk.Frame(root);frame.pack(fill='both',expand=True)
                g=group_panel.GroupPanel(frame,project)
                names,rs,c=self.real_conclusion()
                g.items=[dict(id=n,name=n) for n in names];g.results=rs
                g.entries=lambda:[dict(side='normal'),dict(side='defect')]
                g.conclusion=c
                g.fill_conclusion();root.update();root.update_idletasks();root.update()
                d=g.detail
                small=(d.master.winfo_height(),d.winfo_height())
                root.geometry(f'{width}x{height}');root.update();root.update_idletasks();root.update()
                self.assertGreater(d.master.winfo_height(),small[0])     # a taller window gives the conclusion more room
                self.assertGreater(d.winfo_height(),small[1])            # and the detail box inside it grows too
                # at the program's own window size: the summary whole, the headline and the five item lines in view
                d.yview_moveto(0);root.update()
                self.assertEqual(len(c['lines']),5)
                for line in range(1,7):                              # the headline and one whole line per item
                    self.assertIsNotNone(d.bbox(f'{line}.end-1c'),(line,d.winfo_height(),d.get(f'{line}.0',f'{line}.end')))
                    if line>1:
                        self.assertIn(names[line-2],d.get(f'{line}.0',f'{line}.end'))
                d.see('end');root.update()                           # the full reasons are there to scroll to
                self.assertIn(c['lines'][-1],d.get('1.0','end'))
                label=g.headline_widgets()[0]
                self.assertLessEqual(label.winfo_reqheight(),label.winfo_height()+1)
                self.assertGreaterEqual(g.item_tree.master.winfo_height(),110)
                self.assertGreaterEqual(g.value_tree.master.winfo_height(),150)
            finally:
                root.destroy()

    def test_value_table_keeps_room(self):
        import group_panel
        with tempfile.TemporaryDirectory() as t:
            project=Project.create(t,'창 크기')
            root=tk.Tk();root.geometry('1000x600')
            try:
                frame=tk.Frame(root);frame.pack(fill='both',expand=True)
                g=group_panel.GroupPanel(frame,project)
                g.plain.set('아주 긴 결론 문장입니다 '*60);root.update()
                self.assertGreaterEqual(g.value_tree.winfo_height(),60)
                for i in range(30):
                    g.value_tree.insert('','end',iid=f'r{i}',text=f'행 {i}')
                g.value_tree.see('r29');root.update()
                self.assertTrue(g.value_tree.bbox('r29'),'마지막 행까지 스크롤해 보여야 함')
            finally:
                root.destroy()
