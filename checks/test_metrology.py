"""Portable calibration, geometry and UI regression tests for the fourth tool."""
import csv
import hashlib
import json
import math
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image,ImageDraw
import os
os.environ.setdefault('ANALYSIS_PRELAUNCH','0')  # hubs in checks start EDS only when a check asks for it

BASE=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(BASE),str(BASE/'modules'/'metrology')]
from measure_math import Scale,MODES,TAPER,ANGLE,AXES,measure
from measure_io import load_raster
from suite.core import Project,discover

CD,DEPTH=list(MODES)[:2]

def phantom(size=(600,360)):
    im=Image.new('RGB',size,'#43494e')
    draw=ImageDraw.Draw(im)
    draw.polygon([(120,84),(315,84),(375,204),(60,204)],fill='#a5aaa8',outline='#eeeeec',width=2)
    draw.rectangle((0,320,599,359),fill='#171f22')
    draw.line((350,340,550,340),fill='white',width=2)
    for x in (350,550):draw.line((x,335,x,345),fill='white',width=1)
    draw.text((420,323),'100 nm',fill='white')
    return im

class MetrologyGeometry(unittest.TestCase):
    def setUp(self):
        self.s=Scale.make('수동 스케일바',[(350,340),(550,340)],100,'nm')
    def test_axis_components_and_diagonal(self):
        for axis,expected in zip(AXES,[30,40,50]):
            self.assertAlmostEqual(measure(CD,axis,[(10,20),(70,100)],self.s)[0],expected)
    def test_angles_and_direction_reversal(self):
        pts=[(0,0),(10,0),(13,4),(16,8)]
        for p in [pts,pts[:2]+pts[2:][::-1],pts[:2][::-1]+pts[2:]]:
            self.assertAlmostEqual(measure(TAPER,AXES[2],p,self.s)[0],math.degrees(math.atan2(4,3)))
        self.assertAlmostEqual(measure(ANGLE,'',[(0,0),(10,0),(13,4)],self.s)[0],126.869897645844)
        for ends,expected in [([(2,0),(0,0),(0,3)],90), ([(2,0),(0,0),(-2,0)],180), ([(2,0),(0,0),(3,0)],0)]:
            self.assertAlmostEqual(measure(ANGLE,'',ends,self.s)[0],expected)
    def test_unequal_pixel_scale_in_distance_and_angle(self):
        s=Scale.make('ref',[(0,0),(60,40)],100,'nm',2)
        self.assertAlmostEqual(s.x_nm,1)
        self.assertAlmostEqual(s.y_nm,2)
        self.assertAlmostEqual(measure(DEPTH,AXES[1],[(1,0),(2,50)],s)[0],100)
        self.assertAlmostEqual(measure(TAPER,'',[(0,0),(1,0),(0,0),(2,1)],s)[0],45)
    def test_units_resize_and_fov_convention(self):
        for value,unit in [(100,'nm'),(.1,'µm'),(.0001,'mm')]:
            self.assertAlmostEqual(Scale.make('ref',[(0,0),(200,0)],value,unit).x_nm,.5)
        s=Scale.make('HFW',[(-.5,0),(599.5,0)],300,'nm')
        self.assertEqual(s.x_nm,.5)
        half=Scale.make('bar',[(10,15),(110,15)],100,'nm')
        self.assertEqual(measure(CD,AXES[0],[(10,10),(35,10)],half)[0],25)
    def test_invalid_geometry_and_calibration(self):
        for v in ('','0','-1','NaN','inf'):
            with self.assertRaises(ValueError):Scale.make('ref',[(0,0),(30,0)],v,'nm')
        for end in [(0,0),(1,0)]:
            with self.assertRaises(ValueError):Scale.make('ref',[(0,0),end],100,'nm')
        with self.assertRaises(ValueError):Scale.make('ref',[(0,0),(10,0)],100,'dpi')
        with self.assertRaises(ValueError):measure(CD,AXES[0],[(0,0),(0,20)],self.s)
        with self.assertRaises(ValueError):measure(ANGLE,'',[(0,0),(0,0),(2,2)],self.s)
        with self.assertRaises(ValueError):measure(CD,AXES[0],[(0,0),(3,0)],None)
    def test_16bit_multipage_tiff_original_geometry(self):
        with tempfile.TemporaryDirectory() as t:
            import numpy as np
            file=Path(t)/'16bit.tiff'
            arr=np.array([[65535,0],[1200,32000]],dtype=np.uint16)
            Image.fromarray(arr).save(file,save_all=True,append_images=[Image.fromarray(arr[::-1])])
            im,digest,pages=load_raster(file);other,hash2,_=load_raster(file,1)
            self.assertEqual(im.size,(2,2));self.assertEqual(pages,2)
            self.assertEqual(digest,hash2);self.assertEqual(im.getpixel((0,0)),(255,255,255))
            self.assertNotEqual(im.tobytes(),other.tobytes())

    def test_bar_on_light_and_dark_footer(self):
        import numpy as np
        from scale_footer import find_bar
        for light in (True,False):
            bg,ink=(245,20) if light else (4,235)
            image=Image.new('L',(320,70),bg);dr=ImageDraw.Draw(image)
            dr.line((60,40,125,40),fill=ink,width=2);dr.line((175,40,240,40),fill=ink,width=2)
            for x in [60,240]:dr.line((x,36,x,44),fill=ink,width=1)
            a,b=find_bar(np.array(image),150,40,13)
            self.assertLess(abs(a[0]-60),1);self.assertLess(abs(b[0]-240),1)
            self.assertIsNone(find_bar(np.full((70,320),bg,dtype='uint8'),150,40,13))

    def test_atomic_export_failure_preserves_original_and_no_partial_results(self):
        from types import SimpleNamespace
        from measure_io import export
        with tempfile.TemporaryDirectory() as t:
            project=Project.create(t,'부분 저장 검증')
            file=Path(t)/'원본.png';phantom().save(file)
            im,digest,_=load_raster(file)
            state=SimpleNamespace(scale=self.s,dirty=False,rows=[(CD,AXES[0],[(0,0),(20,0)])],footer={})
            with patch('measure_io.annotated',side_effect=OSError('disk full')),self.assertRaises(OSError):
                export(project,file,0,digest,im,state)
            self.assertEqual(project.results(),[])
            self.assertEqual(list(project.output_dir('metrology').iterdir()),[])
            self.assertEqual(hashlib.sha256(file.read_bytes()).hexdigest(),digest)


class MetrologyWorkflow(unittest.TestCase):
    def test_hfw_confirm_unit_mismatch_and_frame_isolation(self):
        import tkinter as tk
        from suite.ui import Hub
        with tempfile.TemporaryDirectory() as t:
            root=tk.Tk();project=Project.create(t,'시야폭')
            source=Path(t)/'두 프레임.tif'
            pic=phantom();pic.save(source,save_all=True,append_images=[pic.transpose(Image.Transpose.FLIP_TOP_BOTTOM)])
            project.add_inputs([source])
            h=Hub(root,t)
            try:
                with patch('scale_footer.analyze_footer',return_value={'candidates':[],'texts':[]}):
                    h.tool_tree.selection_set('metrology');root.update()
                    a=h.active.app
                    a.method.set('전체 시야폭(HFW)');a.value.set('.3');a.unit.set('µm')
                    with patch('tkinter.messagebox.askyesno',return_value=False):a.apply()
                    self.assertIsNone(a.draft.scale)
                    with patch('tkinter.messagebox.askyesno',return_value=True):a.apply()
                    self.assertAlmostEqual(a.draft.scale.x_nm,.5)
                    a.open(source,1);self.assertIsNone(a.draft.scale)
                    a.open(source,0);self.assertAlmostEqual(a.draft.scale.y_nm,.5)
                    a.draft.footer={'hfw_nm':300,'candidates':[],'texts':[]}
                    a.pick_reference();a.clicked((0,0));a.clicked((200,0))
                    a.value.set('1');a.unit.set('µm')
                    with patch('tkinter.messagebox.askyesno',return_value=False) as confirm:a.apply()
                    self.assertIn('3%',confirm.call_args.args[1])
                    self.assertTrue(a.draft.dirty)
                    a.revert();self.assertEqual(a.draft.scale.method,'HFW')
                    from concurrent.futures import Future
                    a.cancel_probe()
                    a.draft.footer={}
                    a.pick_reference();a.clicked((0,0));a.clicked((200,0))
                    a.value.set('200');a.unit.set('nm');a.apply()
                    self.assertFalse(a.draft.dirty)
                    a.future=Future()
                    a.future.set_result({'texts':[],'candidates':[],'hfw_nm':300})
                    a.check_probe()
                    self.assertTrue(a.draft.needs_crosscheck)
                    a.revert();self.assertTrue(a.draft.dirty)
                    with patch('tkinter.messagebox.askyesno',return_value=True):a.apply()
                    self.assertFalse(a.draft.needs_crosscheck)
            finally:
                with patch('tkinter.messagebox.askyesno',return_value=True):h.request_close()


    def test_fourth_tool_mouse_calibration_measure_export_and_reset(self):
        import tkinter as tk
        from suite.ui import Hub
        with tempfile.TemporaryDirectory(prefix='계측 ') as t:
            root=tk.Tk()
            p=Project.create(t,'검증')
            src=Path(t)/'기준 단면.png';phantom().save(src)
            src2=Path(t)/'다른 배율.png';phantom().resize((300,180)).save(src2)
            p.add_inputs([src,src2]);original=src.read_bytes()
            hub=Hub(root,t)
            try:
                with patch('scale_footer.analyze_footer',return_value={'candidates':[],'texts':[]}):
                    hub.tool_tree.selection_set('metrology');root.update()
                    app=hub.active.app
                    self.assertIn('metrology',{x.id for x in discover()[0]})
                    self.assertIs(app.view.winfo_toplevel(),root)
                    self.assertTrue(app.save_button.instate(['disabled']))
                    def click(point):
                        x,y=app.view.screen(point)
                        app.view.event_generate('<Button-1>',x=round(x),y=round(y));root.update()
                    def integer_view():
                        app.view.want_fit=False;app.view.zoom=1;app.view.ox=app.view.oy=.5
                        app.view.repaint();root.update()
                    integer_view()
                    for point in [(100,60),(200,60)]:click(point)
                    self.assertFalse(app.draft.rows)
                    app.ref_button.invoke();click((350,340));click((550,340))
                    app.value.set('100');app.unit.set('nm');app.apply_button.invoke();root.update()
                    self.assertAlmostEqual(app.draft.scale.x_nm,.5,places=8)
                    integer_view();click((120,84));click((315,84))
                    self.assertAlmostEqual(measure(*app.draft.rows[0],app.draft.scale)[0],97.5)
                    app.mode.set(DEPTH);app.change_mode();click((120,84));click((60,204))
                    self.assertAlmostEqual(measure(*app.draft.rows[1],app.draft.scale)[0],60)
                    app.mode.set(TAPER);app.change_mode()
                    for q in [(60,204),(375,204),(315,84),(375,204)]:click(q)
                    self.assertAlmostEqual(measure(*app.draft.rows[2],app.draft.scale)[0],63.4349488229)
                    app.view.scale_at(3,160,110);root.update()
                    for q in [(120.,84.),(130.,94.)]:
                        back=app.view.raw(*app.view.screen(q))
                        for a,b in zip(back,q):self.assertAlmostEqual(a,b)
                    hub.help_button.invoke();root.update()
                    self.assertEqual(hub.guide.current_tool.get(),'직접 측정')
                    hub.guide.back.invoke();root.update()
                    self.assertEqual(len(app.draft.rows),3)
                    with patch('tkinter.messagebox.askyesno',return_value=True):app.save_button.invoke()
                    root.update()
                    results=[z[0] for z in p.results()]
                    self.assertEqual({f.suffix for f in results},{'.csv','.json','.png'})
                    j=json.loads(next(f for f in results if f.suffix=='.json').read_text('utf-8'))
                    self.assertEqual(j['source_sha256'],hashlib.sha256(original).hexdigest())
                    self.assertEqual(len(j['measurements']),3)
                    self.assertEqual(j['measurements'][1]['value'],60)
                    with next(f for f in results if f.suffix=='.csv').open(encoding='utf-8-sig') as f:
                        rows=list(csv.reader(f));self.assertEqual(float(rows[1][3]),97.5)
                    with Image.open(next(f for f in results if f.suffix=='.png')) as annotated:
                        self.assertEqual(annotated.size,(600,360))
                    # The measured image, saved where and as what the user chooses.
                    out=Path(t)/'내 폴더';out.mkdir()
                    with patch('suite.core.user_dir',return_value=Path(t)/'prefs'):
                        for name in ('단면 측정.jpg','단면 측정.tif','단면 측정.png'):
                            with patch('tkinter.filedialog.asksaveasfilename',return_value=str(out/name)) as dialog:
                                app.image_button.invoke();root.update()
                            with Image.open(out/name) as picture:
                                self.assertEqual(picture.size,(600,360))
                                self.assertEqual(picture.format,{'.jpg':'JPEG','.tif':'TIFF','.png':'PNG'}[Path(name).suffix])
                                self.assertNotEqual(picture.convert('RGB').getpixel((217,84)),phantom().convert('RGB').getpixel((217,84)))
                        self.assertEqual(dialog.call_args.kwargs['initialdir'],str(out))   # remembers the last folder
                        self.assertEqual(dialog.call_args.kwargs['initialfile'],'기준 단면_측정.tif')  # and the last format
                    self.assertIn('이미지 저장 완료',app.note.get())
                    app.open(src2,0);self.assertIsNone(app.draft.scale);self.assertFalse(app.draft.rows)
                    with patch('tkinter.filedialog.asksaveasfilename') as dialog:
                        app.image_button.invoke()
                    dialog.assert_not_called()
                    self.assertIn('축척을 확정하고',app.note.get())
                    app.open(src,0);self.assertEqual(len(app.draft.rows),3)
                    app.value.set('200');self.assertTrue(app.save_button.instate(['disabled']))
                    with patch('tkinter.messagebox.askyesno',return_value=False):app.apply()
                    self.assertEqual(app.draft.scale.x_nm,.5)
                    app.revert();self.assertFalse(app.draft.dirty)
                    with patch('tkinter.messagebox.askyesno',return_value=True):hub.reset_button.invoke()
                    self.assertIsNone(hub.active);self.assertEqual(p.results(),[])
                    self.assertEqual(len([f for f in (p.folder/'초기화 전 보관').rglob('*') if f.is_file() and 'results' in f.parts]),3)
                    hub.tool_tree.selection_set('metrology');root.update()
                    self.assertIsNone(hub.active.app.draft)  # no original registered any more: nothing open
                    self.assertEqual(src.read_bytes(),original)
            finally:
                with patch('tkinter.messagebox.askyesno',return_value=True):hub.request_close()


class SourceProtection(unittest.TestCase):
    """측정 표시 이미지 저장(ZEISS TIFF 주석)은 원본·같은 파일의 다른 이름에 쓰지 않음 · 다른 경로는 정상 저장."""
    def zeiss_tiff(self,file):
        import numpy as np
        arr=(np.arange(360*600,dtype=np.uint32).reshape(360,600)*7%65536).astype(np.uint16)
        Image.fromarray(arr).save(file,save_all=True,append_images=[Image.fromarray(arr[::-1].copy())])
    def facts(self,file):
        with Image.open(file) as im:
            return hashlib.sha256(file.read_bytes()).hexdigest(),im.mode,getattr(im,'n_frames',1)
    def test_annotated_save_never_onto_original_or_alias(self):
        import tkinter as tk
        from suite.ui import Hub
        with tempfile.TemporaryDirectory(prefix='원본 보호 ') as t:
            t=Path(t);root=tk.Tk()
            p=Project.create(t,'원본 보호')
            src=t/'ZEISS_단면.tif';self.zeiss_tiff(src);before=self.facts(src)
            self.assertEqual(before[1:],('I;16',2))
            p.add_inputs([src])
            aliases=[t/'ZEISS_단면.TIF' if os.name=='nt' else t/'sub'/'..'/'ZEISS_단면.tif',t/'hard_link.tif']
            os.link(src,aliases[1])
            if os.name!='nt':
                (t/'sub').mkdir();os.symlink(src,t/'sym_link.tif');aliases.append(t/'sym_link.tif')
            hub=Hub(root,t)
            try:
                with patch('scale_footer.analyze_footer',return_value={'candidates':[],'texts':[]}):
                    hub.tool_tree.selection_set('metrology');root.update()
                    app=hub.active.app
                    app.open(src,0);root.update()
                    app.draft.scale=Scale.make('수동 스케일바',[(350,340),(550,340)],100,'nm')
                    app.draft.dirty=False;app.draft.rows=[(CD,AXES[0],[(100,60),(200,60)])]
                    with patch('suite.core.user_dir',return_value=t/'prefs'):
                        for target in [src,*aliases]:
                            # the save dialog's own "replace?" was answered yes: still refused
                            with patch('tkinter.filedialog.asksaveasfilename',return_value=str(target)):
                                self.assertIsNone(app.save_picture(),target)
                            self.assertIn('원본 파일에는 저장할 수 없습니다',app.note.get())
                            self.assertEqual(self.facts(src),before,target)
                        other=t/'결과'/'ZEISS_단면_측정.tif';other.parent.mkdir()
                        with patch('tkinter.filedialog.asksaveasfilename',return_value=str(other)):
                            self.assertEqual(app.save_picture(),other)
                        with Image.open(other) as saved:self.assertEqual(saved.size,(600,360))
                    self.assertEqual(self.facts(src),before)
                    from measure_io import save_image
                    from suite.safe_output import ProtectedOutput
                    with self.assertRaises(ProtectedOutput):save_image(app.raster,app.draft,src,[src])
            finally:
                with patch('tkinter.messagebox.askyesno',return_value=True):hub.request_close()
            self.assertEqual(self.facts(src),before)


class GreenMarkerCalibration(unittest.TestCase):
    line={'points':[(600,450),(800,450)], 'clipped':False}

    @staticmethod
    def token(text, x=700, y=428, width=70, height=19, score=.99):
        return dict(text=text,score=score,x=x,y=y,left=x-width/2,right=x+width/2,height=height)

    def test_supported_units_and_changed_scale(self):
        from scale_footer import green_candidate
        for raw,value,unit in [('200 um',200,'µm'),('200 nm',200,'nm'),('0,25 μm',.25,'µm'),('1.2 µm',1.2,'µm')]:
            candidate,=green_candidate(self.line,[self.token(raw),self.token('Aperture Size = 30 um',200),self.token('Mag = 50 K X',160)])
            self.assertEqual((candidate['value'],candidate['unit']),(value,unit))
            self.assertEqual(candidate['points'],self.line['points'])

    def test_equip_fields_inline_split_and_stacked(self):
        from scale_footer import green_candidate
        for equipment in ['Aperture Size =','Aperture','WD','HFW','Pixel Size =','Mag =']:
            for x,y,width in [(605,429,105),(700,406,120)]:
                tokens=[self.token(equipment,x,y,width),self.token('30.00 um')]
                self.assertEqual(green_candidate(self.line,tokens),[],equipment)
        self.assertEqual(green_candidate(self.line,[self.token('Aperture Size = 30.00 um')]),[])
        self.assertEqual(green_candidate(self.line,[self.token('Mag = 50.00 K X     200 um')]),[])

    def test_ambiguous_units_labels_and_positions(self):
        from scale_footer import green_candidate
        for tokens in [[],[self.token('200')],[self.token('1,000 um')],[self.token('-2 um')],[self.token('200 pm')],[self.token('2 nm',score=.79)],
                       [self.token('2 nm'),self.token('5 um',711,408)],
                       [self.token('2 um',550)],[self.token('2 um',700,466)]]:
            self.assertEqual(green_candidate(self.line,tokens),[])
        self.assertEqual(green_candidate(dict(self.line,clipped=True),[self.token('2 um')]),[])

    def test_colored_geometry_original_pixel_centers_clipping_and_decoys(self):
        from green_marker import green_bars
        for color in [(62,206,49),(39,99,48)]:
            im=Image.new('RGB',(400,72),'#111111')
            d=ImageDraw.Draw(im)
            d.rectangle((10,10,30,38),fill=color)
            d.line((70,46,190,46),fill=color,width=3)
            for x in (70,190):
                d.line((x,40,x,52),fill=color,width=3)
            d.line((210,12,300,12),fill='white',width=2)
            line,=green_bars(im,300)
            self.assertEqual(line,{'points':[(70,346),(190,346)],'clipped':False})
            d.line((0,62,44,62),fill=color)
            lines=green_bars(im,300)
            self.assertEqual(len(lines),2)
            self.assertEqual(sum(item['clipped'] for item in lines),1)

    def test_partial_probe_no_unit_or_cross_image_carryover(self):
        import tkinter as tk
        from suite.ui import Hub
        from concurrent.futures import Future
        with tempfile.TemporaryDirectory() as t:
            root=tk.Tk()
            project=Project.create(t,'녹색 바')
            a,b=[Path(t)/(s+'.png') for s in ['시료 A','시료 B']]
            phantom((900,480)).save(a);phantom((900,480)).save(b)
            project.add_inputs([a,b]);h=Hub(root,t)
            try:
                with patch('scale_footer.analyze_footer',return_value={'candidates':[]}):
                    h.tool_tree.selection_set('metrology');root.update()
                    app=h.active.app
                    def offer(candidates):
                        app.cancel_probe()
                        app.future=Future()
                        app.future.set_result({'candidates':candidates,'green_count':1,
                                               'green_points':self.line['points'],'texts':[]})
                        app.check_probe()
                    app.open(a,0)
                    offer([dict(self.line,value=200,unit='µm',method='green')])
                    self.assertIsNone(app.draft.scale)
                    self.assertIn('200,000 nm',app.ref_info.get())
                    app.apply_button.invoke()
                    self.assertEqual(app.draft.scale.x_nm,1000)
                    app.open(b,0);offer([])
                    self.assertEqual((app.value.get(),app.unit.get()),('',''))
                    self.assertEqual(app.draft.points,self.line['points'])
                    app.value.set('200');app.apply_button.invoke()
                    self.assertIsNone(app.draft.scale)
                    app.unit.set('nm');app.apply_button.invoke()
                    self.assertEqual(app.draft.scale.x_nm,1)
                    app.open(a,0);self.assertEqual(app.draft.scale.x_nm,1000)
            finally:
                with patch('tkinter.messagebox.askyesno',return_value=True):h.request_close()

    def test_real_ocr_on_bundled_two_row_zeiss_example(self):
        from scale_footer import analyze_footer
        with Image.open(BASE/'checks/samples/ZEISS_Scale_Test_200um.png') as im:
            footer=analyze_footer(im)
        candidate,=footer['candidates']
        self.assertEqual((candidate['value'],candidate['unit']),(200,'µm'))
        self.assertEqual(candidate['points'],[(620,454),(820,454)])
        self.assertTrue(any('aperture' in t['text'].lower() for t in footer['texts']))
