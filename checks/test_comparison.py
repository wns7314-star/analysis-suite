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


class ComparisonWorkflow(unittest.TestCase):
    def test_real_two_scale_mouse_inspection_and_saved_pair(self):
        import shutil
        with tempfile.TemporaryDirectory() as t:
            project=Project.create(t,'두 단면')
            files=[Path(t)/name for name in ('정상.png','불량.png')]
            for f,g in zip(files,sorted(SAMPLES.glob('*.png'))):shutil.copyfile(g,f)
            project.add_inputs(files)
            root=tk.Tk();hub=Hub(root,t)
            try:
                def choose(key):
                    hub.tool_tree.selection_set(key);root.update();return hub.active.app
                met=choose('metrology')
                for i,file in enumerate(files):
                    if i:met.open(file,0)
                    until(lambda:met.future is None,root)
                    self.assertEqual(met.draft.unit,'nm')
                    met.apply_button.invoke();root.update()
                    self.assertEqual(met.draft.scale.x_nm,[1,.5][i])
                    met.view.want_fit=False;met.view.zoom=1;met.view.ox=met.view.oy=.5
                    met.view.repaint();root.update()
                    def click(p):
                        x,y=met.view.screen(p)
                        met.view.event_generate('<Button-1>',x=round(x),y=round(y));root.update()
                    left,top,right,bottom=[(120,95,220,155),(100,70,260,150)][i]
                    pts=[(left,top),(right,top),(right,bottom),(left,bottom)]
                    met.mode.set(CD);met.change_mode()
                    for q in pts[:2]:click(q)
                    met.mode.set(AREA);met.change_mode()
                    for q in pts:click(q)
                    click((left+2,bottom+2));met.undo_point.invoke();met.finish_button.invoke()
                    self.assertEqual(len(met.draft.rows),2)
                    met.mode.set(PATH);met.change_mode()
                    for q in pts[:3]:click(q)
                    met.finish_button.invoke()
                    self.assertEqual(measure(*met.draft.rows[2],met.draft.scale)[0],[160,120][i])
                    met.save_button.invoke();root.update()
                app=choose('comparison')
                a,b=app.sides
                self.assertIs(a.view.winfo_toplevel(),root)
                self.assertEqual((a.path,b.path),tuple(files))
                self.assertTrue(app.save_button.instate(['disabled']))
                a.mark((180,120));b.mark((180,120));app.obs.set('상부 폭과 단면적 비교')
                app.save_button.invoke()
                def saved():
                    return [p for p,tool,_ in project.results() if tool=='comparison' and p.suffix=='.json']
                self.assertEqual(len(saved()),1)
                self.assertIsNone(json.loads(saved()[0].read_text('utf-8'))['comparison'])
                for side in (a,b):side.row.current(1);side.update()
                self.assertEqual(app.obs.get(),'')
                self.assertIn('-20 nm',app.result.get())
                app.scale_button.invoke();root.update()
                self.assertAlmostEqual(a.view.zoom,2*b.view.zoom)
                for side in (a,b):
                    pt=(145,110)
                    for got,expected in zip(side.view.raw(*side.view.screen(pt)),pt):self.assertAlmostEqual(got,expected)
                app.obs.set('상부 CD');app.save_button.invoke()
                for side in (a,b):side.row.current(2);side.update()
                self.assertIn('-2800 nm²',app.result.get());app.save_button.invoke()
                reports=[json.loads(p.read_text('utf-8')) for p in saved()]
                area=next(r for r in reports if r['comparison'] and r['comparison']['unit']=='nm²')
                self.assertEqual((area['comparison']['normal'],area['comparison']['defect']),(6000,3200))
                self.assertAlmostEqual(area['comparison']['percent'],-46.6666666667)
                self.assertEqual(area['normal']['calibration']['x_nm'],1)
                self.assertEqual(area['defect']['measurement']['points'][0],[100,70])
                self.assertEqual(len({r['normal']['sha256'] for r in reports}),1)
                for p in saved():
                    r=json.loads(p.read_text('utf-8'))['comparison']
                    with (p.parent/'비교표.csv').open(encoding='utf-8-sig') as f:line=list(csv.reader(f))[1]
                    if r:self.assertAlmostEqual(float(line[11]),r['difference'])
                    with Image.open(p.parent/'정상부_불량부.png') as im:self.assertEqual(im.size,(1600,634))
                b.row.current(1);b.update()
                self.assertTrue(app.save_button.instate(['disabled']))
                a.row.current(1);a.update();self.assertEqual(app.obs.get(),'상부 CD')
                choose('metrology');choose('comparison')
                self.assertEqual(a.row.current(),1)
                # A changed source cannot silently inherit its old physical calibration.
                Image.new('RGB',(900,480),'red').save(files[1])
                app.save_button.invoke();self.assertIn('원본이 변경',app.status.get())
                self.assertEqual(len(saved()),3)
                app.panel_shown()
                self.assertFalse(b.records)
                path=next(project.output_dir('metrology').glob('*/측정기록.json'))
                raw=json.loads(path.read_text('utf-8'));raw['measurements'][0]['value']+=7
                path.write_text(json.dumps(raw),'utf-8')
                _,errors=read_records(project);self.assertEqual(len(errors),1)
                hub.help_button.invoke();root.update()
                self.assertEqual(hub.guide.current_tool.get(),'정상·불량 이미지 비교')
            finally:
                with patch('tkinter.messagebox.askyesno',return_value=True):hub.request_close()

    def test_multiframe_visual_observation_and_reset(self):
        with tempfile.TemporaryDirectory() as tmp:
            project=Project.create(tmp,'프레임 비교')
            file=Path(tmp)/'두 단면.tif'
            a=Image.new('RGB',(120,90),'gray')
            a.save(file,save_all=True,append_images=[Image.new('RGB',(120,90),'white')])
            project.add_inputs([file])
            root=tk.Tk();hub=Hub(root,tmp)
            try:
                hub.tool_tree.selection_set('comparison');root.update()
                app=hub.active.app
                left,right=app.sides
                app.obs.set('같은 프레임');self.assertTrue(app.save_button.instate(['disabled']))
                right.pages.current(1);right.pages.event_generate('<<ComboboxSelected>>');root.update()
                self.assertEqual(right.page,2);self.assertEqual(app.obs.get(),'')
                app.obs.set('두 번째 프레임의 밝기가 다릅니다.')
                self.assertTrue(app.scale_button.instate(['disabled']))
                self.assertFalse(app.save_button.instate(['disabled']))
                app.save_button.invoke()
                report=next(project.output_dir('comparison').glob('*/비교기록.json'))
                data=json.loads(report.read_text('utf-8'))
                self.assertEqual((data['normal']['frame'],data['defect']['frame']),(1,2))
                self.assertEqual(data['normal']['sha256'],data['defect']['sha256'])
                with patch('tkinter.messagebox.askyesno',return_value=True):hub.reset_button.invoke()
                self.assertFalse(report.is_file())  # 작업 화면 초기화 starts over; the record is kept in the backup
                self.assertTrue(any((project.folder/'초기화 전 보관').rglob('비교기록.json')))
                hub.tool_tree.selection_set('comparison');root.update()
                self.assertEqual(hub.active.app.obs.get(),'')
                self.assertEqual(hub.active.app.sides[1].page,1)
            finally:
                with patch('tkinter.messagebox.askyesno',return_value=True):hub.request_close()
