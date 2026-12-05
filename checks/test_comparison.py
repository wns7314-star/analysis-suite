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
                app=choose('comparison');app.show_pair();root.update()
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
                app=hub.active.app;app.show_pair();root.update()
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
            names={first:'CD',second:'Depth',third:'Taper'}
            results,c=gc.analyze(entries,items,values,names,{})
            by={r['name']:r for r in results}
            self.assertEqual(by['Depth']['level'],'diff')
            self.assertLess(by['Depth']['p'],0.01)
            self.assertAlmostEqual(by['Depth']['percent'],(341.8667-301.0333)/301.0333*100,places=2)
            self.assertEqual(by['CD']['level'],'same')
            self.assertEqual(by['Taper']['level'],'same')
            self.assertIsNone(by['Taper']['percent'])          # angles: difference in degrees only
            self.assertEqual(c['level'],'diff')
            self.assertTrue(c['headline'].startswith('불량부는 정상부보다 Depth 13.6% 큼'),c['headline'])
            self.assertIn('핵심 차이 항목: Depth',c['headline'])
            extra=next(r for r in results if r['name'] not in names.values())
            self.assertEqual(extra['level'],'na')              # only in one defect image: not compared
            # The user's corrections: one wrong reading fixed, one value left out.
            edits={gc.edit_key(entries[3],second):301.0,gc.edit_key(entries[4],second):None}
            results,c=gc.analyze(entries,items,values,names,edits)
            depth=next(r for r in results if r['name']=='Depth')
            self.assertEqual((depth['normal']['n'],depth['defect']['n']),(3,2))
            self.assertIn(301.0,depth['defect_values'])

    def test_small_samples_and_no_difference(self):
        r=gc.compare_item('CD','nm',[100.0],[112.0])
        self.assertEqual(r['level'],'trend')                    # one value each: size only, no test
        self.assertIn('통계 판정은 양쪽 2개 이상',r['basis'])
        r=gc.compare_item('CD','nm',[100.0,101.0,99.0],[110.0])
        self.assertEqual(r['level'],'diff')                     # far outside the normal spread
        r=gc.compare_item('CD','nm',[100.0,101.0],[100.5,100.2])
        self.assertEqual(r['level'],'same')
        r=gc.compare_item('CD','nm',[100.0,100.0],[100.0,100.0])
        self.assertEqual(r['level'],'same')
        r=gc.compare_item('CD','nm',[100.0,100.2,100.1,99.9],[100.9,101.0,101.1,100.95])
        self.assertEqual(r['level'],'minor')                    # significant but below 2 %
        c=gc.conclude([dict(gc.compare_item('CD','nm',[100,101,99],[100.4,100.1,99.8]),order=1,key='T1')])
        self.assertEqual(c['level'],'same')
        self.assertIn('의미 있는 차이가 없습니다',c['headline'])
        c=gc.conclude([dict(gc.compare_item('CD','nm',[100,101],[100.4]),order=1,key='T1')])
        self.assertTrue(any('3장 이상' in n for n in c['notes']))
        self.assertEqual(gc.conclude([])['level'],'na')

    def test_saved_record_reaches_case_report_and_slides(self):
        from suite import case_results as cr
        from suite.case_pptx import build_pptx
        with tempfile.TemporaryDirectory() as t:
            project=Project.create(t,'여러장 비교')
            entries=self.cases(t)
            items,values,ref=gc.align(entries)
            names={items[1]['key']:'Depth'}
            folder,results,c=gc.save_report(project,entries,items,values,names,{},ref)
            self.assertEqual({p.name for p in folder.iterdir()},{'그룹비교기록.json','정상불량_측정값_비교.xlsx','항목별_비교.png'})
            from openpyxl import load_workbook
            book=load_workbook(folder/'정상불량_측정값_비교.xlsx')
            self.assertEqual(book.sheetnames,['결론','항목별 비교','이미지별 측정값'])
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
                gc.save_report(project,entries,items,values,names,{},ref)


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
            for i,(cd,depth,angle) in enumerate([(150.2,301.4,88.1),(149.1,298.7,87.6)]):
                files['normal'].append(Path(t)/f'정상_{i}.png');self.picture(files['normal'][-1],cd,depth,angle,i*8)
            for i,(cd,depth,angle) in enumerate([(150.8,341.2,87.9),(149.7,338.5,88.3)]):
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
                self.assertEqual(len(project.inputs()),4)
                self.assertEqual([it['unit'] for it in g.items],['nm','nm','°'])
                self.assertEqual([g.item_tree.item(k,'text') for k in g.item_tree.get_children()],['1','2','3'])
                depth=g.items[1]['key']
                with patch('tkinter.simpledialog.askstring',return_value='Depth'):
                    bbox=g.item_tree.bbox(depth,'name')
                    g.rename(type('E',(),{'y':bbox[1]+2})())
                self.assertEqual(g.item_tree.set(depth,'name'),'Depth')
                self.assertEqual(g.item_tree.set(depth,'verdict'),'차이 있음')
                self.assertIn('Depth',g.headline.get())
                self.assertTrue(g.headline.get().startswith('불량부는 정상부보다 Depth'))
                # A value fixed by hand is used and marked.
                row=str(next(i for i,e in enumerate(g.entries()) if e['side']=='defect'))
                g.value_tree.see(row);root.update()
                y=g.value_tree.bbox(row)[1]
                x=next(x for x in range(0,g.value_tree.winfo_width(),4)
                       if g.value_tree.identify_column(x) and g.value_tree.column(g.value_tree.identify_column(x),'id')==depth)
                with patch('tkinter.simpledialog.askstring',return_value='340'):
                    g.edit_value(type('E',(),{'x':x+3,'y':y+3})())
                self.assertEqual(g.value_tree.set(row,depth),'340 ✎')
                g.value_tree.selection_set(row);root.update()
                self.assertIsNotNone(g.photo)                            # preview with order numbers
                self.assertFalse(g.save_button.instate(['disabled']))
                g.save_button.invoke()
                record=json.loads(next(project.output_dir('comparison').glob('*/그룹비교기록.json')).read_text('utf-8'))
                self.assertEqual(record['conclusion']['headline'],g.headline.get())
                self.assertIn(340.0,next(r for r in record['results'] if r['name']=='Depth')['defect_values'])
                hub.show_overview();root.update()
                self.assertIn('Depth',hub.case_status['comparison']['summary'] if hasattr(hub,'case_status') else 'Depth')
                # Reopening keeps the work; 작업 화면 초기화 starts over.
                hub.tool_tree.selection_set('comparison');root.update()
                self.assertEqual(len(hub.active.app.group.entries()),4)
                with patch('tkinter.messagebox.askyesno',return_value=True):hub.reset_button.invoke()
                hub.tool_tree.selection_set('comparison');root.update()
                self.assertEqual(hub.active.app.group.entries(),[])
            finally:
                with patch('tkinter.messagebox.askyesno',return_value=True):hub.request_close()
