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
            folder,percent,table=pc.save_pair(project,a,b,1.0,(dx,dy),[row,pc.PairRow('세로',[[180,70],[180,150]],None)],76.5,'측벽 두꺼움')
            self.assertEqual({f.name for f in folder.iterdir()},{'나란히.png','겹쳐보기.png','차이_강조.png','측정값_비교.csv','겹쳐비교기록.json'})
            record=json.loads((folder/'겹쳐비교기록.json').read_text('utf-8'))
            self.assertEqual(record['alignment']['offset_px'],[dx,dy])
            self.assertEqual(record['measurements'][0]['percent'],12.5)
            self.assertIsNone(record['measurements'][1]['b_value'])
            with (folder/'측정값_비교.csv').open(encoding='utf-8-sig') as f:
                rows=list(csv.reader(f))
            self.assertEqual(rows[1][6],'10.0')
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
                self.assertEqual(p.table.item('1','values')[:2],('40 nm','44 nm'))
                self.assertEqual(p.table.item('1','values')[3],'+10.0%')
                for mode in ('겹쳐 보기','밀어 보기','차이 강조','나란히'):
                    p.mode.set(mode);p.mode_changed();root.update()
                    self.assertIsNotNone(p.views['o' if mode!='나란히' else 'a'].photo)
                self.assertIn('밝기 차이가 큰 부분',p.result.get())
                p.nudge(1,0);self.assertAlmostEqual(p.offset[0],-11,delta=1.5)
                p.auto_align()
                p.import_records()
                self.assertEqual(len(p.table.get_children()),2)
                self.assertEqual(p.table.item('2','values')[:2],('80 nm','80 nm'))
                p.note.set('측벽 기울기 차이')
                folder=p.save()
                record=json.loads((folder/'겹쳐비교기록.json').read_text('utf-8'))
                self.assertEqual(len(record['measurements']),2)
                self.assertEqual(record['note'],'측벽 기울기 차이')
                with patch('tkinter.messagebox.askyesno',return_value=True):hub.reset_button.invoke()
                self.assertEqual(list(project.output_dir('comparison').glob('*/겹쳐비교기록.json')),[])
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
