"""Portable acceptance tests using temporary data and the bundled runtime."""
from __future__ import annotations
import hashlib
import importlib.util
import json
import os
import sqlite3
import sys
import tempfile
import subprocess
import time
import unittest
import urllib.request
import zipfile
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch
os.environ.setdefault('ANALYSIS_PRELAUNCH','0')  # hubs in checks start EDS only when a check asks for it

BASE=Path(__file__).resolve().parents[1]
# The packaged runtime is CPython's embeddable build. Its python312._pth disables the
# usual 'script folder on sys.path' rule, so checks/ must be added explicitly for the
# test_* modules imported at the end of this file.
sys.path[:0]=[str(BASE),str(Path(__file__).resolve().parent)]
# Windows may report TEMP as a short 8.3 path (C:\\Users\\ABCDEF~1\\...) for long or
# non-ASCII user names. The suite stores resolved long paths, so tests create their
# files under the resolved temp folder to compare like with like.
tempfile.tempdir=str(Path(tempfile.gettempdir()).resolve())
from suite.boot import setup_runtime
setup_runtime()
from suite.core import Project,discover,project_list,start_tool
from suite.report import write_index

TOOLS,ISSUES=discover()


def adapter(tool):
    directory=BASE/'modules'/tool
    sys.path.insert(0,str(directory))
    spec=importlib.util.spec_from_file_location('test_adapter_'+tool,directory/'adapter.py')
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def until(condition,timeout,update=None):
    end=time.monotonic()+timeout
    while time.monotonic()<end:
        if update:
            update()
        if condition():
            return
        time.sleep(.03)
    raise AssertionError('작업 대기시간 초과')


@contextmanager
def eds_server(project):
    tool=next(t for t in TOOLS if t.id=='eds')
    process,context=start_tool(tool,project,args=['--no-browser'])
    ready=context.with_suffix('.ready.json')
    def has_started():
        if process.poll() is not None:
            raise RuntimeError(context.with_suffix('.log').read_text('utf-8',errors='replace'))
        if ready.exists():
            try:
                return bool(json.loads(ready.read_text('utf-8')).get('url'))
            except ValueError:
                return False
        return False
    try:
        until(has_started,35)
        url=json.loads(ready.read_text('utf-8'))['url']
        token=url.split('/')[-2]
        opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
        def post(action,data=None):
            req=urllib.request.Request(url+'api/'+action, data=json.dumps(data or {}).encode(),
                headers={'X-EDS-Token':token,'Content-Type':'application/json'})
            with opener.open(req,timeout=25) as r:
                return json.load(r)
        yield url,post
        post('quit')
        assert process.wait(12)==0
    finally:
        if process.poll() is None:
            process.terminate()
            process.wait(12)


class Acceptance(unittest.TestCase):
    def tearDown(self):
        # Each test constructs a separate Tcl interpreter. Reclaim its Tk objects
        # on their creating thread before the next test launches an OCR worker.
        import gc
        gc.collect()

    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix='분석 검증 ')
        def cleanup():
            # A closed tool's process may still be ending (Windows keeps its log open until then).
            started=time.monotonic()
            while True:
                try:
                    self.tmp.cleanup();break
                except PermissionError:
                    if time.monotonic()-started>20:raise
                    time.sleep(0.5)
            if time.monotonic()-started>2:print(f'\n(정리에 {time.monotonic()-started:.1f}초: 닫힌 도구 프로세스가 늦게 끝남)',flush=True)
        self.addCleanup(cleanup)
        self.root=Path(self.tmp.name)
        self.project=Project.create(self.root,'시료 A #001')
        self.toolmap={t.id:t for t in TOOLS}
        self.assertFalse(ISSUES)
        self.assertTrue({'image','ocr','eds'} <= self.toolmap.keys())

    def context(self,key):
        return json.loads(self.project.context(self.toolmap[key]).read_text('utf-8'))

    def sample(self):
        from PIL import Image,ImageDraw,ImageFont
        image=Image.new('RGB',(480,180),'#444444')
        ImageDraw.Draw(image).text((45,50),'167.5 nm',font=ImageFont.load_default(size=32),fill='white')
        path=self.root/'1-02 시료.png'
        image.save(path)
        self.project.add_inputs([path])
        return path

    def test_embedded_workspaces(self):
        import tkinter as tk
        from suite.ui import Hub
        root=tk.Tk()
        self.sample()
        hub=Hub(root,self.root)
        try:
            root.update()
            def select(key):
                hub.tool_tree.selection_set(key)
                until(lambda:hub.active and hub.active.tool.id==key,10,root.update)
                return hub.active.app
            image=select('image')
            image.output_name.set('측정 대장.xlsx')
            image.preview_button.invoke()
            root.update()
            self.assertFalse(image.root.winfo_ismapped())
            ocr=select('ocr')
            self.assertEqual(len(ocr.paths),1)
            prefs=self.root/'view-prefs'
            prefs.mkdir(exist_ok=True)
            with patch('suite.core.user_dir',return_value=prefs):  # never the PC's own '바로 브라우저로 열기' choice
                eds=select('eds')
            def ready():
                if eds.process is None and eds.retry.winfo_ismapped():
                    self.fail(eds.message.cget('text'))
                return getattr(eds,'loaded',False)
            until(ready,100,root.update)
            marker=json.loads(eds.context.with_suffix('.view.json').read_text('utf-8'))
            self.assertTrue(marker['loaded'])
            if os.name=='nt':
                import ctypes
                from ctypes import wintypes
                is_child=ctypes.windll.user32.IsChild
                is_child.argtypes=[wintypes.HWND,wintypes.HWND]
                self.assertTrue(is_child(eds.surface.winfo_id(),marker['child']))
            self.assertIs(select('image'),image)
            self.assertEqual(image.output_name.get(),'측정 대장.xlsx')
            self.assertFalse(image.root.winfo_ismapped())
            self.assertFalse(any(isinstance(w,tk.Toplevel) for w in root.winfo_children()))
            hub.show_overview()
            root.update()
            self.assertIsNone(hub.active)
        finally:
            with patch('tkinter.messagebox.askyesno',return_value=True):
                hub.request_close()

    @unittest.skipUnless(os.name=='nt','Edge view is for Windows')
    def test_eds_is_shown_by_edge_inside_the_pane(self):
        """Edge (as the standalone EDS used) shows the page as a child window of the pane."""
        import tkinter as tk
        import uuid
        sys.path.insert(0,str(BASE/'modules'/'eds'))
        import edge_view
        if not edge_view.find_edge():
            self.skipTest('Edge is not installed')
        from suite.ui import Hub
        prefs=self.root/'edge-prefs'
        prefs.mkdir()
        root=tk.Tk()
        root.geometry('1300x850')
        with patch.dict(os.environ,{'EDS_VIEW_TEST':'1'}),patch('suite.core.user_dir',return_value=prefs):
            hub=Hub(root,self.root)
            try:
                root.update()
                started=time.monotonic()
                hub.tool_tree.selection_set('eds')
                until(lambda:hub.active and hub.active.tool.id=='eds',10,root.update)
                eds=hub.active.app
                until(lambda:eds.loaded or (eds.process is None and eds.retry.winfo_ismapped()),90,root.update)
                self.assertTrue(eds.loaded,eds.message.cget('text')+' '+eds.detail.cget('text'))
                print(f'\nEdge EDS shown after {time.monotonic()-started:.1f}s',flush=True)
                marker=json.loads(eds.context.with_suffix('.view.json').read_text('utf-8'))
                log=''.join(f.read_text('utf-8','replace') for f in eds.project.folder.glob('.analysis/sessions/*.log'))
                self.assertEqual(marker.get('engine'),'edge',log[-3000:])
                def state():
                    ident=uuid.uuid4().hex
                    answer=eds.context.with_suffix(f'.test-{ident}.json')
                    eds.send({'test_state':True,'id':ident})
                    until(answer.exists,10,root.update)
                    return json.loads(answer.read_text('utf-8'))['value']
                until(lambda:state()['page_seen'],30,root.update)      # the page talks to the host
                s=state()
                self.assertTrue(s['child'] and s['alive'],s)
                print('Edge EDS start-up marks',s['marks'],flush=True)
                self.assertIn('Edge 창 연결',s['marks'])
                # The page area is exactly the pane: no title bar, no buttons, no gaps, nothing to drag.
                def fitted():
                    st=state()
                    return st['parent_ok'] and st['page_rect'] and all(abs(a-b)<=1 for a,b in zip(st['page_rect'],st['pane_rect']))
                until(fitted,10,root.update)
                st=state();print('Edge fit',st['page_rect'],st['pane_rect'],st['window_rect'],flush=True)
                self.assertLess(st['window_rect'][1],st['pane_rect'][1])          # its title bar is above the pane, cut off
                root.geometry('1100x760');root.update()
                until(fitted,10,root.update)                                      # follows the pane when it changes size
                root.geometry('1300x850');root.update()
                until(fitted,10,root.update)
                # The page is actually drawn inside the pane (not a blank child window).
                from PIL import ImageGrab
                root.lift();root.attributes('-topmost',True);root.update();time.sleep(1.5);root.update()
                x,y=eds.surface.winfo_rootx(),eds.surface.winfo_rooty()
                shot=ImageGrab.grab((x,y,x+eds.surface.winfo_width(),y+eds.surface.winfo_height()),all_screens=True)
                colours=len(set(shot.convert('RGB').resize((200,150)).tobytes()[i:i+3] for i in range(0,200*150*3,3)))
                print('Edge pane distinct colours',colours,shot.size,flush=True)
                if os.environ.get('GITHUB_WORKSPACE'):  # CI: keep a picture of the whole window to look at
                    whole=ImageGrab.grab((root.winfo_rootx(),root.winfo_rooty(),root.winfo_rootx()+root.winfo_width(),
                                          root.winfo_rooty()+root.winfo_height()),all_screens=True)
                    whole.save(Path(os.environ['GITHUB_WORKSPACE'])/'edge_check.png')
                    import base64,io
                    small=io.BytesIO();whole.convert('RGB').save(small,'JPEG',quality=75)
                    data=base64.b64encode(small.getvalue()).decode()
                    for i in range(0,len(data),6000):print(f'EDGE_SHOT {i//6000:03d} '+data[i:i+6000],flush=True)
                self.assertGreater(colours,40)
                root.attributes('-topmost',False)
                until(lambda:'도구 선택부터 표시까지' in state()['marks'],10,root.update)
                def page(name,timeout=60,**args):
                    ident=uuid.uuid4().hex
                    answer=eds.context.with_suffix(f'.test-{ident}.json')
                    eds.send({'test_page':name,'id':ident,'args':args,'timeout':timeout})
                    until(answer.exists,timeout+10,root.update)
                    return json.loads(answer.read_text('utf-8'))['value']
                # 이 시료에 적용: the pasted table reaches the sample; a second paste asks inside the page first.
                def unchanged_others(r,target):
                    for i,(old,new) in enumerate(zip(r['before'],r['after'])):
                        if i!=target:self.assertEqual(old,new,r)
                for target,text,expected,question in ((0,'O\t53.26\nSi\t46.74',[['O','53.26'],['Si','46.74']],None),
                                                      (1,'Al\t12.5\nO\t47.5\nSi\t40',[['Al','12.5'],['O','47.5'],['Si','40']],None),
                                                      (0,'Si\t40\nO\t60',[['Si','40'],['O','60']],'정상부의 원소 표를 바꿀까요?')):
                    r=page('compare_apply',text=text,target=target)
                    self.assertEqual(r['after'][target]['rows'],expected,r)
                    self.assertEqual(r['question'],question,r)
                    unchanged_others(r,target)
                eds.panel_shown()                                       # refresh goes through the page
                until(eds.ready_to_reset,10,root.update)                # the page answers once the refresh is done
                self.assertTrue(eds.ready_to_reset())
                hub.show_overview();root.update()
                hub.tool_tree.selection_set('eds')
                until(lambda:hub.active and hub.active.tool.id=='eds',10,root.update)
                self.assertIs(hub.active.app,eds)
                self.assertTrue(state()['child'])
                until(fitted,10,root.update)
                # Diagnosis only: what the browser's own confirm() box does inside the pane.
                print('Edge native confirm',page('native_confirm',timeout=8),flush=True)
                process=eds.process
            finally:
                with patch('tkinter.messagebox.askyesno',return_value=True):
                    hub.request_close()
            process.wait(timeout=10)
            self.assertEqual(process.returncode,0)

    def _eds_real_input(self,engine):
        """EDS input with real mouse clicks and key presses: Edge on Windows (SendInput), Qt elsewhere (xdotool)."""
        import tkinter as tk
        import uuid
        import eds_real_flow as flow
        from suite.ui import Hub
        prefs=self.root/f'keys-{engine}'
        prefs.mkdir()
        root=tk.Tk()
        root.geometry('1300x850')
        report={'engine':engine}
        env={'EDS_VIEW_TEST':'1'}
        if engine=='qt':env['EDS_VIEW_ENGINE']='qt'
        with patch.dict(os.environ,env),patch('suite.core.user_dir',return_value=prefs):
            hub=Hub(root,self.root)
            try:
                root.update()
                def open_eds():
                    hub.tool_tree.selection_set('eds')
                    until(lambda:hub.active and hub.active.tool.id=='eds',10,root.update)
                    app=hub.active.app
                    until(lambda:app.loaded or (app.process is None and app.retry.winfo_ismapped()),120,root.update)
                    self.assertTrue(app.loaded)
                    return app
                eds=open_eds()
                def pump(seconds):
                    end=time.monotonic()+seconds
                    while time.monotonic()<end:root.update();time.sleep(0.02)
                class Driver:
                    unicode=engine=='edge'
                    def settle(_,seconds):pump(seconds)
                    def reenter(_):
                        hub.show_overview();pump(.5)
                        self.assertIs(open_eds(),eds);pump(.8)
                if engine=='edge':
                    import real_input as ri
                    def state():
                        ident=uuid.uuid4().hex
                        answer=eds.context.with_suffix(f'.test-{ident}.json')
                        eds.send({'test_state':True,'id':ident})
                        until(answer.exists,10,root.update)
                        return json.loads(answer.read_text('utf-8'))['value']
                    until(lambda:state()['page_seen'],30,root.update)
                    def fitted():
                        st=state()
                        return st['parent_ok'] and st['page_rect'] and all(abs(a-b)<=1 for a,b in zip(st['page_rect'],st['pane_rect']))
                    until(fitted,10,root.update)
                    def page(name,timeout=60,**args):
                        ident=uuid.uuid4().hex
                        answer=eds.context.with_suffix(f'.test-{ident}.json')
                        eds.send({'test_page':name,'id':ident,'args':args,'timeout':timeout})
                        until(answer.exists,timeout+10,root.update)
                        v=json.loads(answer.read_text('utf-8'))['value']
                        self.assertNotIn('timeout',v if isinstance(v,dict) else {},(name,args))
                        return v
                    origin=lambda:state()['page_rect'][:2]
                    press=lambda name,times=1:ri.key(name.capitalize() if len(name)>1 else name.upper(),times)
                    Driver.ctrl=lambda _,letter:ri.key(letter.upper() if len(letter)==1 else letter,ctrl=True)
                    Driver.shift=lambda _,name,times=1:(ri.key(name,times,shift=True),pump(.05))
                    Driver.type=lambda _,text:ri.type_text(text)
                    Driver.key=lambda _,name,times=1:(ri.key(name,times),pump(.05))
                    def click_at(x,y):ri.click(x,y,pause=0.05)
                    Driver.set_clipboard_image=lambda _,path:ri.set_clipboard_image(path)
                    Driver.clear_clipboard=lambda _:ri.clear_clipboard()
                    Driver.set_clipboard_text=lambda _,t:ri.set_clipboard_text(t)
                else:
                    import subprocess
                    def js(expr):
                        ident=uuid.uuid4().hex
                        answer=eds.context.with_suffix(f'.test-{ident}.json')
                        eds.send({'test_js':expr,'id':ident})
                        until(answer.exists,20,root.update)
                        return json.loads(answer.read_text('utf-8'))['value']
                    def page(name,timeout=60,**args):
                        js("window.__r=null;pageTest({test:"+json.dumps(name)+",args:"+json.dumps(args)+"}).then(v=>window.__r=JSON.stringify(v),e=>window.__r=JSON.stringify({error:String(e)}));true")
                        until(lambda:js("window.__r"),timeout,root.update)
                        return json.loads(js("window.__r"))
                    origin=lambda:(eds.surface.winfo_rootx(),eds.surface.winfo_rooty())
                    xd=lambda *a:subprocess.run(['xdotool',*a],check=True)
                    names={'Backspace':'BackSpace','Enter':'Return','Escape':'Escape','Tab':'Tab','End':'End','Home':'Home',
                           'Delete':'Delete','Down':'Down','Up':'Up','Right':'Right','Left':'Left'}
                    Driver.ctrl=lambda _,letter:xd('key','ctrl+'+names.get(letter,letter))
                    Driver.shift=lambda _,name,times=1:xd('key','--repeat',str(times),'--delay','30','shift+'+names[name])
                    def x_image(_,path):
                        subprocess.Popen(['xclip','-selection','clipboard','-t','image/png','-i',str(path)]).wait(5)
                    Driver.set_clipboard_image=x_image
                    # no program holds the clipboard any more: a Ctrl+V then brings nothing (as when it is not delivered)
                    Driver.clear_clipboard=lambda _:subprocess.run(['pkill','-x','xclip'])
                    Driver.set_clipboard_text=lambda _,t:subprocess.run(['xclip','-selection','clipboard'],input=t.encode())
                    Driver.type=lambda _,text:xd('type','--delay','40',text)
                    Driver.key=lambda _,name,times=1:xd('key','--repeat',str(times),'--delay','30',names[name])
                    def click_at(x,y):xd('mousemove','--sync',str(int(x)),str(int(y)),'click','1')
                def click(_,selector,index=0):
                    r=page('rect',selector=selector,index=index)
                    self.assertNotIn('missing',r,r)
                    left,top=origin()
                    click_at(left+(r['x']+min(r['w']/2,40))*r['dpr'],top+(r['y']+r['h']/2)*r['dpr'])
                    pump(.35)
                Driver.page=lambda _,name,**args:page(name,**args)
                Driver.click=click
                drv=Driver()
                root.lift();root.focus_force();pump(.5)
                flow.individual(self,drv,report)
                page('go',page='compare');pump(.5)
                flow.compare_page(self,drv,report)
                flow.detail_keeps_own_sample(self,drv,report)
                flow.late_answers(self,drv,report)
                flow.same_box(self,drv,report)
                from PIL import Image,ImageDraw
                picture=self.root/'table_picture.png'
                shot=Image.new('RGB',(320,120),'white');ImageDraw.Draw(shot).text((10,10),'Element Wt%\nSi 46.74\nO 53.26',fill='black')
                shot.save(picture)
                flow.picture_is_refused(self,drv,report,picture)
                flow.after_reentry(self,drv,report)
                if engine=='edge':report['focus_log']=state()['focus_log'][-3:]
            finally:
                print(f'REAL_INPUT_{engine.upper()} '+json.dumps(report,ensure_ascii=False,default=str),flush=True)
                with patch('tkinter.messagebox.askyesno',return_value=True):
                    hub.request_close()

    def test_eds_real_keyboard_in_edge(self):
        """Edge inside the program (Windows package): real clicks and keys reach element and concentration boxes."""
        if os.name!='nt':self.skipTest('Edge view: Windows only')
        sys.path.insert(0,str(BASE/'modules'/'eds'))
        import edge_view
        if not edge_view.find_edge():
            self.skipTest('Edge is not installed')
        self._eds_real_input('edge')

    def test_eds_real_keyboard_in_qt_view(self):
        """The other view (Qt, used when Edge is missing): the same real clicks and keys (xdotool on X)."""
        import shutil
        if os.name=='nt' or not shutil.which('xdotool'):self.skipTest('real X input not available here')
        self._eds_real_input('qt')

    def test_eds_is_prepared_in_the_background(self):
        """EDS starts hidden once the PC is idle, so opening it shows a ready screen at once."""
        import tkinter as tk
        from suite.ui import Hub
        prefs=self.root/'prepare-prefs'
        prefs.mkdir()
        other=Project.create(self.root,'다른 분석 건')
        root=tk.Tk()
        with patch.dict(os.environ,{'ANALYSIS_PRELAUNCH':'1'}),patch('suite.core.user_dir',return_value=prefs), \
                patch('suite.ui.user_dir',return_value=prefs):
            hub=Hub(root,self.root)
            try:
                hub.reload_projects(self.project.id)
                key=(self.project.folder,'eds')
                until(lambda:key in hub.prepared and hub.prepared[key].app.loaded,120,root.update)
                self.assertEqual(hub.sessions,{})          # not an open tool until the user opens it
                self.assertIsNone(hub.active)
                self.assertTrue(hub.overview.winfo_ismapped())
                prepared=hub.prepared[key].app
                hub.tool_tree.selection_set('eds')
                until(lambda:hub.active and hub.active.tool.id=='eds',10,root.update)
                self.assertIs(hub.active.app,prepared)     # the ready screen, no new start
                self.assertTrue(prepared.loaded)
                self.assertEqual(list(hub.sessions),[key])
                hub.show_overview()
                hub.select_project(next(i for i,p in enumerate(hub.projects) if p.id==other.id))
                until(lambda:(other.folder,'eds') in hub.prepared,120,root.update)
                hub.select_project(next(i for i,p in enumerate(hub.projects) if p.id==self.project.id))
                self.assertNotIn((other.folder,'eds'),hub.prepared)  # only the current case is kept ready
                # On a PC that opens EDS in the browser, nothing is started unasked.
                (prefs/'eds_view.json').write_text('{"browser": true}','utf-8')
                hub.select_project(next(i for i,p in enumerate(hub.projects) if p.id==other.id))
                hub.prepare_tools()
                self.assertNotIn((other.folder,'eds'),hub.prepared)
            finally:
                with patch('tkinter.messagebox.askyesno',return_value=True):
                    hub.request_close()

    def test_eds_falls_back_to_the_default_browser(self):
        """A PC whose embedded Chromium cannot open the page: one more try → default browser."""
        import tkinter as tk
        from suite.ui import Hub
        prefs=self.root/'prefs'
        prefs.mkdir()
        root=tk.Tk()
        with patch.dict(os.environ,{'EDS_VIEW_FAIL_TEST':'1'}), patch('suite.core.user_dir',return_value=prefs), \
                patch('webbrowser.open') as opened:
            hub=Hub(root,self.root)
            try:
                root.update()
                hub.tool_tree.selection_set('eds')
                until(lambda:hub.active and hub.active.tool.id=='eds',10,root.update)
                eds=hub.active.app
                until(lambda:eds.attempt==1 and eds.browser_button.winfo_ismapped(),120,root.update)
                self.assertIn('열지 못함',eds.detail.cget('text'))
                log=next(eds.project.folder.glob('.analysis/sessions/*.log'))
                self.assertTrue(any('[EDS 화면' in f.read_text('utf-8','replace')
                                    for f in eds.project.folder.glob('.analysis/sessions/*.log')),log)
                text=''.join(f.read_text('utf-8','replace') for f in eds.project.folder.glob('.analysis/sessions/*.log'))
                self.assertNotIn('could not acquire lock',text)  # no shutdown abort any more
                os.environ['EDS_VIEW_FAIL_TEST']='0'
                eds.browser_button.invoke()
                until(lambda:eds.loaded,60,root.update)
                self.assertEqual(eds.mode,'browser')
                with urllib.request.urlopen(eds.url(),timeout=10) as page:
                    self.assertEqual(page.status,200)
                self.assertTrue(opened.called)
                eds.remember.set(True)
                eds.save_choice()
                self.assertTrue(json.loads((prefs/'eds_view.json').read_text('utf-8'))['browser'])
            finally:
                with patch('tkinter.messagebox.askyesno',return_value=True):
                    hub.request_close()

    def test_eds_single_sample_changes_only_after_yes(self):
        """초기화·CSV·JSON 불러오기: 확인하면 한 번만 바뀌고, 취소·Esc면 아무것도 바뀌지 않음 (잘못된 파일은 묻지 않고 오류만)."""
        import tkinter as tk
        import uuid
        from suite.ui import Hub
        prefs=self.root/'single-prefs'
        prefs.mkdir()
        root=tk.Tk()
        with patch.dict(os.environ,{'EDS_VIEW_TEST':'1','EDS_VIEW_ENGINE':'qt'}),patch('suite.core.user_dir',return_value=prefs):
            hub=Hub(root,self.root)
            try:
                root.update()
                hub.tool_tree.selection_set('eds')
                until(lambda:hub.active and hub.active.tool.id=='eds',10,root.update)
                eds=hub.active.app
                until(lambda:eds.loaded,120,root.update)
                def js(expr):
                    ident=uuid.uuid4().hex
                    answer=eds.context.with_suffix(f'.test-{ident}.json')
                    eds.send({'test_js':expr,'id':ident})
                    until(answer.exists,20,root.update)
                    return json.loads(answer.read_text('utf-8'))['value']
                def wait(expr,timeout=60):
                    until(lambda:js(expr),timeout,root.update)
                # The file dialog is not opened in a check: the chosen file is handed to the page directly.
                js("HTMLInputElement.prototype.click=function(){};window.__toasts=[];const t0=toast;toast=m=>{__toasts.push(m);t0(m)};"
                   "window.__give=(name,text)=>{const dt=new DataTransfer();dt.items.add(new File([text],name));$('#file').files=dt.files;"
                   "$('#file').dispatchEvent(new Event('change'))};"
                   "window.__state=()=>JSON.stringify({rows:readRows().filter(r=>r.element).map(r=>[r.element,r.mass,r.norm_mass,r.norm_atomic]),mode,"
                   "basis:$('#basis').value,ctx:context(),result:!$('#result-content').hidden,dirty});go('input');true")
                def setup():
                    js("populate([{element:'Si',mass:'46.74'},{element:'O',mass:'53.26'}],'simple',{sample:'시료 X',process:'PR-1',note:'메모'});"
                       "window.__toasts=[];$('#analyze').click();true")
                    wait("!$('#result-content').hidden")
                    js("window.__toasts=[];true")
                    return js("__state()")
                def answer(how):
                    wait("$('#ask-dialog')?.open",10)
                    if how=='yes':js("$('#ask-dialog .ask-yes').click();true")
                    elif how=='no':js("$('#ask-dialog .ask-no').click();true")
                    else:js("$('#ask-dialog').dispatchEvent(new Event('cancel',{cancelable:true}));true")   # Esc
                    wait("!$('#ask-dialog').open",10)
                    time.sleep(.3)
                csv='Element,Mass\nAl,40\nO,60\n'
                saved=json.dumps({'schema':'eds-input-v1','rows':[{'element':'Fe','mass':'','norm_mass':'70','norm_atomic':'40'},
                                                                   {'element':'O','mass':'','norm_mass':'30','norm_atomic':'60'}],
                                  'mode':'advanced','basis':'norm_mass','context':{'sample':'불러온 시료','process':'PR-9','note':'파일'}})
                actions={'clear':"$('#clear').click();true",
                         'csv':"$('#csv-open').click();__give('a.csv',"+json.dumps(csv)+");true",
                         'json':"$('#project-open').click();__give('a.json',"+json.dumps(saved)+");true"}
                for name,action in actions.items():
                    for how in ('no','esc','yes'):
                        before=setup()
                        js(action)
                        answer(how)
                        after=json.loads(js("__state()"));toasts=json.loads(js("JSON.stringify(__toasts)"))
                        if how!='yes':
                            self.assertEqual(after,json.loads(before),(name,how))
                            self.assertEqual(toasts,[],(name,how))
                            continue
                        if name=='clear':
                            self.assertEqual(after['rows'],[]);self.assertEqual(after['ctx']['sample'],'')
                        elif name=='csv':
                            self.assertEqual([r[:2] for r in after['rows']],[['Al','40'],['O','60']])
                            self.assertEqual(toasts,['CSV 표를 불러왔습니다.'])
                        else:
                            self.assertEqual(after['rows'],[['Fe','','70','40'],['O','','30','60']])
                            self.assertEqual((after['mode'],after['basis'],after['ctx']['sample'],after['ctx']['note']),
                                             ('advanced','norm_mass','불러온 시료','파일'))
                            self.assertEqual(toasts,['입력 파일을 불러왔습니다.'])
                        self.assertFalse(after['result'])                                     # old result no longer shown
                        self.assertFalse(js("!!$('#ask-dialog').open"))
                # A wrong file is refused before any question; the input stays.
                bad=[{'schema':'eds-input-v1','mode':'simple','rows':[{}],'context':[]},           # 검토에서 재현한 파일
                     {'schema':'eds-input-v1','mode':'simple','rows':[{'element':'Si'}],'context':[]},
                     {'schema':'eds-input-v1','mode':'simple','rows':[{'element':'Si','mass':{'v':1}}],'context':{}},
                     {'schema':'eds-input-v1','mode':'advanced','rows':[{'element':'Si','norm_mass':[1,2]}],'context':{}},
                     {'schema':'eds-input-v1','mode':'simple','rows':[{'element':3,'mass':'1'}],'context':{}},
                     {'schema':'eds-input-v1','mode':'simple','rows':[['Si','1']],'context':{}},
                     {'schema':'eds-input-v1','mode':'simple','rows':[],'context':{'sample':{'x':1}}}]
                for name,text in [('bad.json','{"schema":"other"}'),('bad.json','not json'),('bad.csv','hello')]+[('bad.json',json.dumps(d)) for d in bad]:
                    before=setup()
                    js(("$('#project-open').click();" if name.endswith('json') else "$('#csv-open').click();")+"__give('"+name+"',"+json.dumps(text)+");true")
                    wait("!$('#error').hidden",10)
                    self.assertFalse(js("!!$('#ask-dialog')?.open"))
                    self.assertEqual(json.loads(js("__state()")),json.loads(before))
                    self.assertEqual(json.loads(js("JSON.stringify(__toasts)")),[])
                    js("$('#error').hidden=true;true")
                # Files the app itself saves open again: empty rows, values not filled in, an unfinished project.
                # 2026-12-14: the input is saved by the server (save_input, full path shown) — the same text is caught
                # on its way there, and the server really writes it
                js("window.__saved=null;window.__api0=window.__api0||api;"
                   "api=async(a,p={})=>{if(a==='save_input')window.__saved=p.content;return window.__api0(a,p)};true")
                for setup_js,expect in (
                        ("populate([{element:'Si',mass:'46.74'},{element:'O',mass:''},{}],'simple',{sample:'작성 중'});",('simple','작성 중')),
                        ("populate([{element:'Fe',mass:'',norm_mass:'70',norm_atomic:''},{}],'advanced',{sample:'고급',note:''});$('#basis').value='norm_mass';",('advanced','고급')),
                        ("populate([],'simple',{});",('simple',''))):
                    js(setup_js+"window.__saved=null;$('#project-save').click();true")
                    wait("!!window.__saved && !$('#saved-bar').hidden", 10)
                    self.assertIn(".json", js("$('#saved-path').textContent"))        # where it went, in full
                    saved=js("window.__saved")
                    self.assertTrue(saved)
                    before=json.loads(js("__state()"))
                    js("populate([{element:'Al',mass:'1'}],'simple',{sample:'다른 값'});window.__toasts=[];true")
                    js("$('#project-open').click();__give('saved.json',"+json.dumps(saved)+");true")
                    answer('yes')
                    after=json.loads(js("__state()"))
                    self.assertTrue(js("$('#error').hidden"),js("$('#error').textContent"))
                    self.assertEqual((after['rows'],after['mode'],after['basis'],after['ctx']['sample']),
                                     (before['rows'],before['mode'],before['basis'],expect[1]))
                    self.assertEqual(json.loads(js("JSON.stringify(__toasts)")),['입력 파일을 불러왔습니다.'])
            finally:
                with patch('tkinter.messagebox.askyesno',return_value=True):
                    hub.request_close()

    def test_eds_history_result_shows_its_db_and_reruns(self):
        """보완 ② (2026-12-15): 이력에서 연 비교 결과에 ‘저장 당시 DB 기준’ 배지와 [현재 DB로 다시 분석] — 누르면 새 결과
        (배지 없음)가 열리고 이력이 하나 늘어남. 새로 비교한 결과에는 배지가 없음."""
        import tkinter as tk
        import uuid
        from suite.ui import Hub
        prefs=self.root/'rerun-prefs'
        prefs.mkdir()
        root=tk.Tk()
        with patch.dict(os.environ,{'EDS_VIEW_TEST':'1','EDS_VIEW_ENGINE':'qt'}),patch('suite.core.user_dir',return_value=prefs):
            hub=Hub(root,self.root)
            try:
                root.update()
                hub.tool_tree.selection_set('eds')
                until(lambda:hub.active and hub.active.tool.id=='eds',10,root.update)
                eds=hub.active.app
                until(lambda:eds.loaded,120,root.update)
                def js(expr):
                    ident=uuid.uuid4().hex
                    answer=eds.context.with_suffix(f'.test-{ident}.json')
                    eds.send({'test_js':expr,'id':ident})
                    until(answer.exists,20,root.update)
                    return json.loads(answer.read_text('utf-8'))['value']
                def wait(expr,timeout=60):
                    until(lambda:js(expr),timeout,root.update)
                js("go('compare');$('#cmp-demo-kind').value='mixed';document.querySelector('[data-action=\"demo\"]').click();true")
                time.sleep(.5)
                if js("!!$('#ask-dialog')?.open"):
                    js("$('#ask-dialog .ask-yes').click();true")
                js("$('#cmp-run').click();true")
                wait("!!document.querySelector('[data-cmp-action=\"export\"][data-format=\"html\"]')")
                self.assertFalse(js("!!$('#cmp-db-basis')"))                                  # a new comparison: no badge
                wait("!!document.querySelector('#cmp-result-history-list [data-cmp-action=\"history-open\"]')")
                js("document.querySelector('#cmp-result-history-list [data-cmp-action=\"history-open\"]').click();true")
                wait("!!$('#cmp-db-basis')")
                badge=js("$('#cmp-db-basis').textContent")
                self.assertIn('저장 당시 DB 기준',badge)
                self.assertIn('지금 DB와 같음',badge)
                self.assertEqual(js("$('#cmp-rerun').textContent"),'현재 DB로 다시 분석')
                js("$('#cmp-rerun').click();true")
                wait("!$('#cmp-db-basis') && document.querySelectorAll('#cmp-result-history-list [data-cmp-action=\"history-open\"]').length===2")
            finally:
                with patch('tkinter.messagebox.askyesno',return_value=True):
                    hub.request_close()

    def test_eds_confirming_a_history_result_keeps_the_unsaved_input(self):
        """다츠 블로커 (2026-12-15): 이력 A를 열어 확정 저장해도 편집 중인 미저장 입력 B(UNSAVED_B · 76.25)는 그대로 보호 —
        [입력 수정]·[전체 초기화] 전에 확인창, 취소하면 B 유지. [입력 수정]의 ‘예’는 A의 입력을 엶."""
        import tkinter as tk
        import uuid
        from suite.ui import Hub
        prefs=self.root/'unsaved-prefs'
        prefs.mkdir()
        root=tk.Tk()
        with patch.dict(os.environ,{'EDS_VIEW_TEST':'1','EDS_VIEW_ENGINE':'qt'}),patch('suite.core.user_dir',return_value=prefs):
            hub=Hub(root,self.root)
            try:
                root.update()
                hub.tool_tree.selection_set('eds')
                until(lambda:hub.active and hub.active.tool.id=='eds',10,root.update)
                eds=hub.active.app
                until(lambda:eds.loaded,120,root.update)
                def js(expr):
                    ident=uuid.uuid4().hex
                    answer=eds.context.with_suffix(f'.test-{ident}.json')
                    eds.send({'test_js':expr,'id':ident})
                    until(answer.exists,20,root.update)
                    return json.loads(answer.read_text('utf-8'))['value']
                def wait(expr,timeout=60):
                    until(lambda:js(expr),timeout,root.update)
                def answer(yes):
                    wait("!!$('#ask-dialog')?.open",10)
                    js("$('#ask-dialog "+('.ask-yes' if yes else '.ask-no')+"').click();true")
                    wait("!$('#ask-dialog').open",10)
                    time.sleep(.3)
                B="JSON.stringify([document.querySelector('#comparison-workspace [data-context=\"sample\"]').value,document.querySelector('#comparison-workspace [data-field=\"mass\"]').value])"
                js("go('compare');$('#cmp-demo-kind').value='mixed';document.querySelector('[data-action=\"demo\"]').click();true")
                time.sleep(.5)
                if js("!!$('#ask-dialog')?.open"):
                    answer(True)
                js("$('#cmp-run').click();true")
                wait("!!document.querySelector('[data-cmp-action=\"edit\"]')")
                js("document.querySelector('[data-cmp-action=\"edit\"]').click();true")
                time.sleep(.3)
                js("for(const [sel,v] of [['[data-context=\"sample\"]','UNSAVED_B'],['[data-field=\"mass\"]','76.25']]){const el=document.querySelector('#comparison-workspace '+sel);"
                   "el.value=v;el.dispatchEvent(new Event('input',{bubbles:true}));}true")
                self.assertEqual(json.loads(js(B)),['UNSAVED_B','76.25'])
                js("document.querySelector('[data-cmp-action=\"history-refresh\"]')?.click();true")
                wait("!!document.querySelector('#cmp-history-list [data-cmp-action=\"history-open\"]')")
                js("document.querySelector('#cmp-history-list [data-cmp-action=\"history-open\"]').click();true")
                wait("!!document.querySelector('[data-cmp-action=\"save-history\"]')")
                js("document.querySelector('[data-cmp-action=\"save-history\"]').click();true")
                time.sleep(.5)
                js("document.querySelector('[data-cmp-action=\"edit\"]').click();true")
                answer(False)                                                   # 입력 수정: 아니요 → B stays
                self.assertEqual(json.loads(js(B)),['UNSAVED_B','76.25'])
                js("go('compare');document.querySelector('[data-action=\"clear\"]').click();true")
                answer(False)                                                   # 전체 초기화: 아니요 → B stays
                self.assertEqual(json.loads(js(B)),['UNSAVED_B','76.25'])
            finally:
                with patch('tkinter.messagebox.askyesno',return_value=True):
                    hub.request_close()

    def test_eds_history_open_count_and_folder_bar(self):
        """피클 UX (2026-12-15): 비교 이력이 펼친 채 시작, 좌측 ‘분석 이력’ 건수에 비교도 셈(비교 1건 → 1건),
        저장 폴더를 바꾸면 띠가 곧바로 새 폴더를 보여 줌."""
        import tkinter as tk
        import uuid
        from suite.ui import Hub
        prefs=self.root/'navcount-prefs'
        prefs.mkdir()
        target=self.root/'바꾼 폴더'
        root=tk.Tk()
        with patch.dict(os.environ,{'EDS_VIEW_TEST':'1','EDS_VIEW_ENGINE':'qt'}),patch('suite.core.user_dir',return_value=prefs):
            hub=Hub(root,self.root)
            try:
                root.update()
                hub.tool_tree.selection_set('eds')
                until(lambda:hub.active and hub.active.tool.id=='eds',10,root.update)
                eds=hub.active.app
                until(lambda:eds.loaded,120,root.update)
                def js(expr):
                    ident=uuid.uuid4().hex
                    answer=eds.context.with_suffix(f'.test-{ident}.json')
                    eds.send({'test_js':expr,'id':ident})
                    until(answer.exists,20,root.update)
                    return json.loads(answer.read_text('utf-8'))['value']
                def wait(expr,timeout=60):
                    until(lambda:js(expr),timeout,root.update)
                self.assertTrue(js("!!$('#cmp-history')?.open"))
                js("go('compare');$('#cmp-demo-kind').value='mixed';document.querySelector('[data-action=\"demo\"]').click();true")
                time.sleep(.5)
                if js("!!$('#ask-dialog')?.open"):
                    js("$('#ask-dialog .ask-yes').click();true")
                js("$('#cmp-run').click();true")
                wait("!!document.querySelector('[data-cmp-action=\"export\"][data-format=\"html\"]')")
                wait("$('#history-count')?.textContent==='1건'",20)
                js("document.querySelector('[data-cmp-action=\"export\"][data-format=\"html\"]').click();true")
                wait("!$('#saved-bar').hidden")
                # in a case (the hub) reports go to the case's own folder, so the folder dialog is not offered there:
                # the bar's own update is checked with a folder handed to it, as the dialog does after [적용]
                self.assertNotEqual(js("$('#saved-path').textContent"),str(target))
                js("showFolder({folder:"+json.dumps(str(target))+"});true")
                self.assertEqual(js("$('#saved-path').textContent"),str(target))
            finally:
                with patch('tkinter.messagebox.askyesno',return_value=True):
                    hub.request_close()

    def test_eds_paste_of_excel_table_and_refused_picture(self):
        """Ctrl+V of an Excel table (text + cell picture) goes in as text; a picture alone is refused with a message."""
        import tkinter as tk
        import uuid
        from suite.ui import Hub
        from PIL import Image,ImageDraw,ImageFont
        fonts=[r'C:\Windows\Fonts\arial.ttf','/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf',
               '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf']
        font=ImageFont.truetype(next(f for f in fonts if os.path.exists(f)),18)
        table=Image.new('RGB',(420,170),'white')
        draw=ImageDraw.Draw(table)
        for y,row in zip((15,55,95,130),(('Element','Wt%','Atomic %'),('O','53.26','66.62'),('Si','46.74','33.38'),('Total','100.00','100.00'))):
            for x,v in zip((20,170,290),row):draw.text((x,y),v,font=font,fill='black')
        capture=self.root/'capture.png'
        table.save(capture)
        prefs=self.root/'paste-prefs'
        prefs.mkdir()
        root=tk.Tk()
        def set_clipboard(text=None,image=None):
            if os.name!='nt':
                root.clipboard_clear()
                if text:root.clipboard_append(text)
                root.update()
                return
            import ctypes,io
            from ctypes import wintypes
            u=ctypes.WinDLL('user32');k=ctypes.WinDLL('kernel32')
            k.GlobalAlloc.restype=wintypes.HGLOBAL;k.GlobalAlloc.argtypes=[wintypes.UINT,ctypes.c_size_t]
            k.GlobalLock.restype=ctypes.c_void_p;k.GlobalLock.argtypes=[wintypes.HGLOBAL];k.GlobalUnlock.argtypes=[wintypes.HGLOBAL]
            u.SetClipboardData.argtypes=[wintypes.UINT,wintypes.HANDLE];u.SetClipboardData.restype=wintypes.HANDLE
            u.OpenClipboard.argtypes=[wintypes.HWND]
            def put(fmt,data):
                h=k.GlobalAlloc(0x2,len(data));ctypes.memmove(k.GlobalLock(h),data,len(data));k.GlobalUnlock(h)
                self.assertTrue(u.SetClipboardData(fmt,h))
            until(lambda:u.OpenClipboard(None),5)
            try:
                u.EmptyClipboard()
                if text:put(13,(text+'\0').encode('utf-16-le'))
                if image:
                    b=io.BytesIO();image.convert('RGB').save(b,'BMP');put(8,b.getvalue()[14:])
            finally:
                u.CloseClipboard()
        # Keys and clipboard are driven through the bundled engine's test hooks (Edge has none).
        with patch.dict(os.environ,{'EDS_VIEW_TEST':'1','EDS_VIEW_ENGINE':'qt'}),patch('suite.core.user_dir',return_value=prefs):
            hub=Hub(root,self.root)
            try:
                root.update()
                hub.tool_tree.selection_set('eds')
                until(lambda:hub.active and hub.active.tool.id=='eds',10,root.update)
                eds=hub.active.app
                until(lambda:eds.loaded,120,root.update)
                def command(**data):
                    data['id']=uuid.uuid4().hex
                    answer=eds.context.with_suffix(f".test-{data['id']}.json")
                    eds.send(data)
                    found={}
                    def done():
                        try:
                            r=json.loads(answer.read_text('utf-8'))
                        except (OSError,ValueError):
                            return False
                        found['value']=r.get('value');return True
                    until(done,60,root.update)
                    return found.get('value')
                def js(expr):return command(test_js=expr)
                def wait_js(expr,timeout=60):
                    try:
                        until(lambda:js(expr),timeout,root.update)
                    except AssertionError:
                        js("api('clipboard').then(d=>window.__clip=d.kind+' '+(d.formats||[]).join(',')+' '+(d.message||'')).catch(e=>window.__clip='error '+e.message);true")
                        time.sleep(3)
                        self.fail(js("JSON.stringify({paste:window.__pasteLog,info:document.querySelector('dialog[open] .paste-info')?.textContent,"
                                     "text:document.querySelector('dialog[open] textarea')?.value,clip:window.__clip,err:$('#error')?.textContent,"
                                     "r:window.__r,cmp:$('#cmp-paste-dialog')?.open,ask:$('#ask-dialog')?.open,page:document.body.dataset.page,"
                                     "cmptext:$('#cmp-paste-text')?.value,dialogs:[...document.querySelectorAll('dialog[open]')].map(d=>d.id),"
                                     "work:$('#paste-dialog').workLog})"))
                js("go('input');window.__pasteLog=[];document.addEventListener('paste',e=>window.__pasteLog.push({types:[...(e.clipboardData?.types||[])],"
                   "items:[...(e.clipboardData?.items||[])].map(i=>i.kind+':'+i.type),target:e.target?.tagName}),true);"
                   "document.addEventListener('keydown',e=>window.__pasteLog.push({key:e.key,code:e.code,ctrl:e.ctrlKey}),true);true")
                # 1. Excel: the cells come as text and as a picture; the text goes into the box as typed.
                set_clipboard('Element\tWt%\r\nSi\t46.74\r\nO\t53.26\r\n',table if os.name=='nt' else None)
                js("$('#paste-btn').click();$('#paste-text').value='';$('#paste-text').focus();true")
                command(test_key=True)
                wait_js("$('#paste-text').value.includes('Si\t46.74')")
                self.assertTrue(js("!document.querySelector('.capture-preview,.capture-box')"))   # no capture reading at all
                js("$('#paste-dialog').close()")
                # 2. A picture alone (a screen capture): refused, the box stays empty, the message says why.
                if os.name=='nt':set_clipboard(image=table)
                else:command(test_clipboard_image=str(capture))
                js("$('#paste-btn').click();$('#paste-text').value='';document.querySelector('#paste-dialog .paste-box').focus();true")
                command(test_key=True)
                wait_js("($('#paste-dialog .paste-info')?.textContent||'').includes('이미지(캡처)는 붙여넣을 수 없습니다')",60)
                self.assertEqual(js("$('#paste-text').value"),'')
                js("$('#paste-dialog').close()")
                # 3. The button that reads this PC's clipboard without Ctrl+V.
                if os.name!='nt':  # no Windows clipboard here: the page gets what the local server would return
                    js("window.__clipData=[{kind:'text',text:'O\\t53.26\\r\\nSi\\t46.74\\r\\n'},{kind:'text',text:'Si\\t40\\r\\nO\\t60\\r\\n'}];"
                       "const realApi=api;api=async(a,p)=>a==='clipboard'?window.__clipData.shift():realApi(a,p);true")
                else:
                    set_clipboard('O\t53.26\r\nSi\t46.74\r\n')
                if True:
                    # Closed and opened again at once: the closed session's cleanup (the dialog's 'close' event
                    # comes later, as its own task) must not end the new session's work (CI run 48053693823).
                    js("$('#paste-dialog').close();$('#paste-btn').click();$('#paste-text').value='';"
                       "document.querySelector('#paste-dialog .paste-clip').click();true")
                    wait_js(r"/O\s+53\.26/.test($('#paste-text').value)",120)
                    self.assertEqual(js(r"$('#paste-dialog').workLog.filter(w=>/^\d+:clipboard/.test(w)).length"),1)
                    js("$('#paste-dialog').close()")
                    set_clipboard('Si\t40\r\nO\t60\r\n',table)
                    js("$('#paste-btn').click();$('#paste-text').value='';document.querySelector('#paste-dialog .paste-clip').click();true")
                    wait_js("$('#paste-text').value==='Si\\t40\\nO\\t60'")
                    js("$('#paste-dialog').close()")
                # 4. Ctrl+V on the input page itself opens the box with the table.
                set_clipboard('Si\t41\r\nO\t59\r\n')
                js("document.activeElement.blur();true")
                command(test_key=True)
                wait_js("$('#paste-dialog').open && $('#paste-text').value.includes('Si\t41')")
                js("$('#paste-dialog').close();true")
                # 이 시료에 적용 (비교 화면): the table reaches the sample; replacing asks inside the page.
                # 정상부 → 불량부 → 정상부 교체: 그 시료의 원소·숫자만 바뀌고 다른 시료는 그대로.
                steps=((0,'O\\t53.26\\nSi\\t46.74',[['O','53.26'],['Si','46.74']],None),
                       (1,'Al\\t12.5\\nO\\t47.5\\nSi\\t40',[['Al','12.5'],['O','47.5'],['Si','40']],None),
                       (0,'Si\\t40\\nO\\t60',[['Si','40'],['O','60']],'정상부의 원소 표를 바꿀까요?'),
                       (1,'Fe\\t70\\nO\\t30',[['Fe','70'],['O','30']],'불량부 1의 원소 표를 바꿀까요?'))
                for target,text,expected,question in steps:
                    js("window.__r=null;pageTest({test:'compare_apply',args:{target:"+str(target)+",text:'"+text+"'}}).then(v=>window.__r=v,e=>window.__r={error:String(e)});true")
                    wait_js("!!window.__r")
                    r=json.loads(js("JSON.stringify(window.__r)"))
                    self.assertEqual(r['after'][target]['rows'],expected,r)
                    self.assertEqual(r['question'],question,r)
                    for i,(old,new) in enumerate(zip(r['before'],r['after'])):
                        if i!=target:self.assertEqual(old,new,r)
            finally:
                with patch('tkinter.messagebox.askyesno',return_value=True):
                    hub.request_close()

    def test_beginner_guides_before_and_during_a_case(self):
        import tkinter as tk
        from suite.ui import Hub
        root=tk.Tk()
        hub=Hub(root,self.root/'empty')
        try:
            root.update()
            self.assertTrue(hub.reset_button.instate(['disabled']))
            hub.help_button.invoke()
            for tool,action in [('image','Excel로 내보내기'),('ocr','후보·값 검토'),('eds','정상·불량 비교 분석')]:
                i=next(i for i,t in enumerate(hub.tools) if t.id==tool)
                hub.guide.menu.invoke(i)
                root.update()
                text=hub.guide.body.get('1.0','end')
                self.assertIn(action,text)
                self.assertIn('따라 해 보기',text)
            hub.guide.back.invoke()
            self.sample()
            hub.store=self.root
            hub.reload_projects()
            hub.tool_tree.selection_set('image')
            root.update()
            image=hub.active.app
            image.output_name.set('입력 중.xlsx')
            image.preview_button.invoke()
            hub.help_button.invoke()
            root.update()
            self.assertTrue(hub.guide.winfo_ismapped())
            hub.guide.back.invoke()
            root.update()
            self.assertIs(hub.active.app,image)
            self.assertEqual(image.output_name.get(),'입력 중.xlsx')
            self.assertFalse(image.root.winfo_ismapped())
            self.assertTrue(hub.active.frame.winfo_ismapped())
        finally:
            with patch('tkinter.messagebox.askyesno',return_value=True):
                hub.request_close()

    def test_reset_current_case_only_and_restore_defaults(self):
        """작업 화면 초기화: originals, results, previews and every tool's history start over (kept in a backup)."""
        import tkinter as tk
        from suite.ui import Hub
        original=self.sample()
        eds_db=self.project.folder/'.analysis'/'eds'/'eds.sqlite3'
        eds_db.parent.mkdir(parents=True)
        db=sqlite3.connect(eds_db)
        db.executescript("CREATE TABLE history(id TEXT PRIMARY KEY,payload TEXT);CREATE TABLE refs(id TEXT PRIMARY KEY,payload TEXT);"
                         "CREATE TABLE comparisons(id TEXT PRIMARY KEY,payload TEXT);"
                         "INSERT INTO history VALUES('h','{}');INSERT INTO comparisons VALUES('c','{}');INSERT INTO refs VALUES('r','{}');")
        db.commit()
        db.close()
        other=Project.create(self.root,'B 다른 시료')
        external=self.root/'별도 결과.xlsx'
        external.write_bytes(b'other result')
        self.project.record_output('ocr',external)
        result=self.project.output_dir('image')/'사진.xlsx'
        result.write_bytes(b'saved')
        before=self.project.results()
        root=tk.Tk()
        hub=Hub(root,self.root)
        def select(case,tool):
            if hub.project.id!=case.id:
                hub.reload_projects(case.id)
            hub.tool_tree.selection_set(tool)
            root.update()
            return hub.active.app
        try:
            second=select(other,'image')
            second.output_name.set('다른 시료 작업.xlsx')
            image=select(self.project,'image')
            image.output_name.set('작업 중.xlsx')
            image.image_column_width.set('41')
            image.check_missing.set(True)
            image._save_current_settings()
            ocr=select(self.project,'ocr')
            ocr.deep_var.set(True)
            ocr.results.append('test-review')
            hub.show_overview()
            with patch('tkinter.messagebox.askyesno',return_value=False):
                hub.reset_button.invoke()
            self.assertEqual(ocr.results,['test-review'])
            with patch('tkinter.messagebox.askyesno',return_value=True):
                image.is_generating=True
                hub.reset_button.invoke()
                self.assertIn('초기화 대기',hub.status.get())
                image.is_generating=False
                ocr.cancel_button.configure(state='normal')
                hub.reset_button.invoke()
                self.assertIn('초기화 대기',hub.status.get())
                ocr.cancel_button.configure(state='disabled')
                self.assertEqual(len(hub.sessions),3)
                self.assertEqual(image.output_name.get(),'작업 중.xlsx')
                hub.reset_button.invoke()
            self.assertEqual(len(hub.sessions),1)
            self.assertIsNone(hub.active)
            # The main screen is empty again: no originals, no results, no preview.
            root.update()
            self.assertEqual(self.project.inputs(),[])
            self.assertEqual(self.project.results(),[])
            self.assertEqual(hub.input_tree.get_children(),())
            self.assertEqual(hub.result_tree.get_children(),())
            self.assertIn('원본 파일 (0)',hub.tabs.tab(0,'text'))
            # Nothing is destroyed: originals stay, results and the EDS history go to the backup.
            self.assertTrue(original.is_file())
            self.assertEqual(external.read_bytes(),b'other result')
            backup=next((self.project.folder/'초기화 전 보관').iterdir())
            self.assertEqual((backup/'results'/'image'/'사진.xlsx').read_bytes(),b'saved')
            self.assertIn(original.name,(backup/'등록 원본 목록.json').read_text('utf-8'))
            db=sqlite3.connect(eds_db)
            counts=[db.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0] for t in ('history','comparisons','refs')]
            db.close()
            self.assertEqual(counts,[0,0,1])  # EDS history cleared, custom references kept
            self.assertIn('초기화 전 보관',hub.status.get())
            fresh=select(self.project,'image')
            from excel_image_organizer_final_ux import IMAGE_COLUMN_WIDTH
            self.assertEqual(float(fresh.image_column_width.get()),IMAGE_COLUMN_WIDTH)
            self.assertFalse(fresh.check_missing.get())
            self.assertNotEqual(fresh.output_name.get(),'작업 중.xlsx')
            self.assertEqual(fresh.selected_paths,[])
            fresh_ocr=select(self.project,'ocr')
            self.assertFalse(fresh_ocr.deep_var.get())
            self.assertEqual(fresh_ocr.results,[])
            self.assertTrue(before)
            self.assertFalse(result.exists())
            self.assertIs(select(other,'image'),second)
            self.assertEqual(second.output_name.get(),'다른 시료 작업.xlsx')
        finally:
            with patch('tkinter.messagebox.askyesno',return_value=True):
                hub.request_close()

    def test_project_reopen_and_reference_only_removal(self):
        path=self.sample()
        self.assertEqual(self.project.add_inputs([path]),0)
        restored=project_list(self.root)[0][0]
        self.assertEqual((restored.id,restored.inputs()),(self.project.id,[path]))
        restored.remove_inputs([path])
        self.assertTrue(path.is_file())
        self.assertEqual(restored.inputs(),[])
        self.assertEqual(Project.create(self.root,restored.name).inputs(),[])

    def test_missing_input_and_external_result(self):
        path=self.sample()
        path.unlink()
        ctx=self.context('ocr')
        self.assertEqual(ctx['inputs'],[])
        self.assertEqual(ctx['missing_inputs'],[str(path)])
        external=self.root/'external.xlsx'
        external.write_bytes(b'test')
        self.project.record_output('ocr',external)
        self.assertEqual(self.project.results()[0][:2],(external,'ocr'))
        external.unlink()
        self.assertEqual(self.project.results()[0][2],0)
        alternate=self.project.output_dir('image')/'other.xlsx'
        alternate.touch()
        self.project.record_output('ocr',alternate)
        self.assertEqual(self.project.results()[0][1],'ocr')
        self.project.record_output('image',alternate)
        self.assertEqual(self.project.results()[0][1],'image')

    def test_report_escaping_and_project_links(self):
        p=Project.create(self.root,'A < B & C')
        result=p.output_dir('image')/'1 #2.xlsx'
        result.write_bytes(b'test')
        (result.parent/'.incomplete.tmp').touch()
        html=write_index(p,{}).read_text('utf-8')
        self.assertIn('A &lt; B &amp; C',html)
        self.assertIn('results/image/1%20%232.xlsx',html)
        self.assertNotIn('.incomplete.tmp',html)

    def test_register_and_run_fourth_tool(self):
        base=self.root/'extra'
        folder=base/'spectrum'
        folder.mkdir(parents=True)
        definition=dict(schema=1,id='spectrum',title='스펙트럼',version='1',description='등록 시험',entry='report.py',runtime='python')
        (folder/'module.json').write_text(json.dumps(definition),'utf-8')
        (folder/'report.py').write_text("import os,json\nfrom pathlib import Path\nc=json.loads(Path(os.environ['ANALYSIS_CONTEXT']).read_text('utf-8'))\n(Path(c['output_dir'])/'ok.txt').write_text(c['project_id'])",'utf-8')
        bad=base/'bad';bad.mkdir()
        (bad/'module.json').write_text('{','utf-8')
        tools,errors=discover(base)
        self.assertEqual(len(errors),1)
        child,ctx=start_tool(tools[0],self.project)
        self.assertEqual(child.wait(30),0,ctx.with_suffix('.log').read_text(errors='replace'))
        self.assertEqual(self.project.results()[0][0].read_text(),self.project.id)
        self.assertEqual(Project.create(self.root,'시료 B').results(),[])

    def test_double_click_entry_and_three_tools(self):
        manifest=BASE/'checks/release_files.json'
        if manifest.is_file():
            # A built package ships compiled bytecode, so the first open of each tool does not compile.
            for package in ('scipy/stats','matplotlib','numpy','PySide6'):
                cache=BASE/'runtime'/'packages'/package/'__pycache__'
                self.assertTrue(any(cache.glob('__init__.cpython-312.pyc')),cache)
            self.assertTrue(any((BASE/'modules'/'eds'/'__pycache__').glob('app_server.cpython-312.pyc')))
            for relative,digest in json.loads(manifest.read_text('utf-8')).items():
                with (BASE/relative).open('rb') as stream:
                    self.assertEqual(hashlib.file_digest(stream,'sha256').hexdigest(),digest,relative)
        receipt=self.root/'startup.json'
        cmd=[str(BASE/'AnalysisSuite.exe')] if os.name=='nt' else [sys.executable,str(BASE/'start.py')]
        subprocess.run(cmd+['--check-launcher',str(receipt)],check=True,timeout=45)
        self.assertTrue({'image','ocr','eds','metrology','comparison'} <= set(json.loads(receipt.read_text('utf-8'))['tools']))  # 단계 8: statistics_tool 삭제

    def test_main_window_project_selection(self):
        import tkinter as tk
        from suite.ui import Hub
        root=tk.Tk()
        try:
            ui=Hub(root,self.root)
            root.update()
            self.assertEqual(ui.project.id,self.project.id)
            p=self.sample()
            ui.refresh()
            self.assertEqual(ui.input_rows,[p])
            ui.input_tree.selection_set('0')
            ui.remove_inputs()
            self.assertTrue(p.is_file())
            other=Project.create(self.root,'두 번째 분석')
            ui.reload_projects(other.id)
            self.assertEqual(ui.project.id,other.id)
            self.assertTrue(ui.home_button.instate(['!disabled']))
            self.assertIsNone(ui.active)
        finally:
            for token in root.tk.splitlist(root.tk.call('after','info')):
                root.after_cancel(token)
            root.destroy()

    def test_source_preview_and_metrics(self):
        import tkinter as tk
        from PIL import Image
        from suite.ui import Hub
        root=tk.Tk()
        try:
            hub=Hub(root,self.root)
            dark,bright,table=[self.root / n for n in ('어두운.png','밝은.png','원소.csv')]
            Image.new('L',(48,20),0).save(dark)
            Image.new('L',(48,20),255).save(bright)
            table.write_text('Element,Mass%','utf-8')
            original=bright.read_bytes()
            hub.add_paths([dark,bright,table])
            until(lambda:hub.preview.photo is not None and '어두운.png' in hub.preview.caption.cget('text'),10,root.update)
            hub.input_tree.selection_set('1')
            until(lambda:hub.preview.photo is not None and '밝은.png' in hub.preview.caption.cget('text'),10,root.update)
            self.assertEqual(hub.preview.bins,[])
            self.assertEqual(bright.read_bytes(),original)
            (self.project.output_dir('image')/'완료.txt').write_text('ok','utf-8')
            hub.refresh()
            root.update()
            self.assertEqual(hub.input_tree.selection(),('1',))
            self.assertEqual([v.get() for v in hub.metrics],['3','1','0/5'])
            self.assertIn('사진 대장', hub.next_text.get())
            self.assertEqual(str(hub.report_button.cget('state')),'disabled')
            hub.input_tree.selection_set('2')
            root.update()
            self.assertIsNone(hub.preview.photo)
            bright.unlink()
            hub.input_tree.selection_set('1')
            hub.refresh()
            until(lambda:'열 수 없습니다' in hub.preview.caption.cget('text'),10,root.update)
            self.assertEqual(hub.input_tree.item('1')['values'][1],'경로 확인')
            new=Project.create(self.root,'새 시료')
            hub.reload_projects(new.id)
            self.assertEqual([v.get() for v in hub.metrics][:2],['0','0'])
            self.assertIsNone(hub.preview.photo)
            self.assertIn('원본 파일', hub.next_text.get())
        finally:
            root.destroy()

    def test_source_preview_reselection_in_native_tools(self):
        from PIL import Image
        import tkinter as tk
        path1=self.sample()
        path2=self.root/'2-01 시료.png'
        Image.new('RGB',(111,64),'white').save(path2)
        self.project.add_inputs([path2])
        for key in ('image','ocr'):
            with self.subTest(tool=key):
                root=tk.Tk()
                try:
                    app=adapter(key).build(self.context(key),root)
                    if key=='image':
                        app.file_list.selection_set(1)
                        app.file_list.event_generate('<<ListboxSelect>>')
                    else:
                        app.path_tree.selection_set('1')
                    until(lambda:path2.name in app.source_preview.caption.cget('text') and app.source_preview.photo is not None,10,root.update)
                    self.assertIn('111 × 64',app.source_preview.caption.cget('text'))
                    if key=='image':
                        app.file_list.selection_clear(0,'end')
                        app.file_list.selection_set(0)
                        app.file_list.event_generate('<<ListboxSelect>>')
                    else:
                        app.path_tree.selection_set('0')
                    until(lambda:path1.name in app.source_preview.caption.cget('text') and app.source_preview.photo is not None,10,root.update)
                finally:
                    for token in root.tk.splitlist(root.tk.call('after','info')):
                        root.after_cancel(token)
                    root.destroy()

    def test_image_gui_worker_exports_registered_workbook(self):
        from suite.adapters import native_window
        a=adapter('image')
        path=self.sample()
        root=native_window(a.organizer.TkinterDnD if a.organizer.DND_AVAILABLE else None)
        try:
            with patch.dict(os.environ,{'ANALYSIS_IMAGE_SETTINGS':str(self.root/'isolated.json')}):
                app=a.build(self.context('image'),root)
                self.assertEqual(app.selected_paths,[path])
                self.assertEqual(Path(app.output_dir.get()),self.project.output_dir('image'))
                # Exercise the same worker, queue, and save notification as the UI.
                with patch.object(a.organizer,'CompletionDialog') as complete:
                    app.create_button.invoke()
                    until(lambda:complete.called,45,root.update)
                rows=self.project.results()
                self.assertEqual(len(rows),1)
                a.organizer.verify_xlsx_package(rows[0][0],1)
        finally:
            for token in root.tk.splitlist(root.tk.call('after','info')):
                root.after_cancel(token)
            root.destroy()

    def test_ocr_gui_scan_and_export(self):
        from suite.adapters import native_window
        from tkinter import filedialog, messagebox
        a=adapter('ocr')
        path=self.sample()
        root=native_window()
        try:
            app=a.build(self.context('ocr'),root)
            self.assertEqual(app.paths,[path])
            self.assertEqual(Path(app.output_dir),self.project.output_dir('ocr'))
            app.scan_button.invoke()
            until(lambda:bool(app.results),150,root.update)
            self.assertFalse(app.results[0].error)
            self.assertIn(('167.5','nm'),[(v.value_text,v.unit) for v in app.results[0].included_detections])
            out=self.project.output_dir('ocr')/'검토 결과.xlsx'
            with patch.object(filedialog,'asksaveasfilename',return_value=str(out)) as dialog, patch.object(messagebox,'askyesno',side_effect=lambda title,*args,**kw: title!='저장 완료'):
                app.export_button.invoke()
            self.assertEqual(Path(dialog.call_args.kwargs['initialdir']),out.parent)
            self.assertEqual(self.project.results()[0][:2],(out,'ocr'))
            from measurement_ocr_v2 import verify_xlsx
            verify_xlsx(out)
        finally:
            for token in root.tk.splitlist(root.tk.call('after','info')):
                root.after_cancel(token)
            root.destroy()

    def test_ocr_waits_for_queued_completion(self):
        import queue
        from types import SimpleNamespace
        from unittest.mock import Mock
        adapter('ocr')
        from display_measurement_automator_v2 import MeasurementAutomatorApp
        # Worker finished between the last queue read and the liveness check.
        ui=SimpleNamespace(events=queue.Queue(),worker=Mock(),root=Mock(),_poll_events=Mock())
        ui.worker.is_alive.return_value=False
        MeasurementAutomatorApp._poll_events(ui)
        ui.root.after.assert_called_once_with(100,ui._poll_events)

    def test_ocr_model_ordering_and_template_roundtrip(self):
        adapter('ocr')
        from display_measurement_automator_v2 import runtime_smoke_test
        self.assertTrue(runtime_smoke_test())

    def test_three_outputs_in_one_case(self):
        image=self.sample()
        csv=self.root/'EDS.tsv'
        csv.write_text('Element\tMass%\nSi\t46.7\nO\t53.3\n','utf-8')
        self.project.add_inputs([csv])
        a=adapter('image')
        files=self.context('image')['inputs']
        self.assertEqual(files,[str(image),str(csv)])
        a.organizer.create_excel([image],self.project.output_dir('image')/'사진.xlsx')
        adapter('ocr')
        from measurement_ocr_v2 import scan_images, export_excel
        results=scan_images([image])
        self.assertFalse(results[0].error)
        export_excel(results,self.project.output_dir('ocr')/'치수.xlsx')
        with eds_server(self.project) as (_,post):
            rows=post('project_table',{'index':0})['rows']
            result=post('analyze',{'rows':rows})
            post('export',{'id':result['result_id'],'format':'html'})
        restored=Project(self.project.folder)
        self.assertEqual({t for _,t,_ in restored.results()},{'image','ocr','eds'})
        html=write_index(restored,{t.id:t.title for t in TOOLS}).read_text('utf-8')
        self.assertIn('분석 결과 3개',html)
        for _,tool,_ in restored.results():
            self.assertIn(f'results/{tool}/',html)
        self.assertEqual(Project.create(self.root,'별도 분석').results(),[])

    def test_eds_http_report_reopen_and_isolation(self):
        path=self.root/'실리카.csv'
        path.write_text('Element,Mass%\nSi,46.7\nO,53.3\n','utf-8-sig')
        self.project.add_inputs([path])
        with eds_server(self.project) as (url,post):
            config=post('init')
            self.assertEqual(config['version'],'2.1.0')
            self.assertEqual(config['project_tables'][0]['name'],path.name)
            table=post('project_table',{'index':0})
            result=post('analyze',{'rows':table['rows'],'context':{'sample':'테스트'}})
            post('save',{'id':result['result_id']})
            for fmt in ('csv','json','html'):
                info=post('export',{'id':result['result_id'],'format':fmt})
                file=self.project.output_dir('eds')/info['project_file']
                self.assertGreater(file.stat().st_size,40)
                if fmt=='json':
                    self.assertEqual(json.loads(file.read_text('utf-8'))['result_id'],result['result_id'])
                if fmt=='csv':
                    self.assertTrue(file.read_text('utf-8-sig').startswith('EDS 성분 분석'))
                    self.assertNotIn(b'\r\r\n',file.read_bytes())
            self.assertEqual(len(self.project.results()),3)
        with eds_server(self.project) as (_,post):
            self.assertEqual(len(post('history')),1)
        with eds_server(Project.create(self.root,'분리 시험')) as (_,post):
            self.assertEqual(post('history'),[])


from test_comparison import ComparisonMath, OverlayComparison, OverlayPairRules, MeasureOnTheLeft236, PicturesFillTheScreen277, ScaleBarOverItsPicture312, UnitOfAShownNumber, ScaleBarTyped236, ResultTableFits236, ImageChangeSpeed62
from test_metrology import MetrologyGeometry, MetrologyWorkflow, GreenMarkerCalibration, SourceProtection
from test_data_accuracy import (SameNameImages, EDSColumnsAndReports, SixteenBitImages,
                                OutputsKeepEarlierFiles, StandaloneOCRExcel,
                                ReadingStates, PlacementBoundaries)
from test_ux_p0 import PairDefaults, InstrumentLabels, ExternalResults, OcrTableLayouts  # noqa: E402
# 단계 8: 측정 데이터 분석·여러 장 비교 엔진 전용 검사(test_judgement·test_data_analysis 등)는 엔진과 함께 삭제
# 2026-12-14 회사 PC 테스트 후기 버그 수정: Excel 열 · 소수점 · EDS 저장/이력 · 도움말
from test_pc_bugfixes import ExcelColumns, DecimalPoint, SaveWhere, HistoryOpens, GuideWording, ColumnBatch149, ColumnKept284, OthersKept336, MovedTogether371, CutReadings354, SharedCopy286, WorkFolder149  # noqa: E402
from test_tool_restructure import MenuRestructure, TagRules, ReviewScreenTags, TagsSavedAndRestored, PairScreenTidy, \
    ComparisonTable, ComparisonScreen, ReviewListFits, ReviewPreviewZoom, \
    CriteriaJudgement, CriteriaMemory, CriteriaScreen, ComparisonExcel, ComparisonRecord, RecordFollowsTheExcel, HubComparisonTable, OnePageSummary, OnePageMemos, OnePageButton, ReportTableSection, RegionRules, RegionEdge, RegionScreen, RegionGuide, SideBySideFont, CleanupStage8
# Run · TAT 현황은 별도 프로그램(RunTAT): 검사 checks/test_runtat.py는 그 설치본에서 실행
from test_user_flow import CaseResults, HubFlow, NoReferenceCycles, Warmup, BackgroundGivesWay62, SlowFiles62
from test_responsiveness import AddingInTheBackground327, Responsiveness306  # noqa: E402  작업방 #306·#327
from test_pattern_align import PatternAlign398  # noqa: E402  현미경 비교 1단계 위치 맞춤
from test_pattern_detect import PatternDetect404, PatternJpeg404, PatternScreen404, PatternWork404  # noqa: E402  2단계 다른 점 찾기·화면


def unexpected_window(kind):
    """A message window no check expects would wait for a click until the build runs out of time, and say nothing about
    why it came (Windows CI 52447425582).  Say it, with the error behind it, and go on."""
    def shown(title=None,message=None,**_options):
        import traceback
        print(f'UNEXPECTED WINDOW {kind} · {title} · {message}',file=sys.stderr)
        traceback.print_exc()
        traceback.print_stack()
        sys.stderr.flush()
        raise AssertionError(f'{kind} · {title} · {message}')
    return shown


if __name__=='__main__':
    import faulthandler
    faulthandler.dump_traceback_later(20*60,repeat=True)   # a check stuck for 20 minutes shows where it is
    import tkinter.messagebox
    for kind in ('showinfo','showwarning','showerror','askyesno','askokcancel','askyesnocancel','askquestion','askretrycancel'):
        setattr(tkinter.messagebox,kind,unexpected_window(kind))
    unittest.main(verbosity=2)
