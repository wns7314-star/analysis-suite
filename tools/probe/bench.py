"""python bench.py <program folder> <label>: opens the real hub and times what a user does. All data synthetic."""
import os,sys,time,tempfile,threading,cProfile,pstats,io
from pathlib import Path
prog=Path(sys.argv[1]).resolve(); label=sys.argv[2]; prof=len(sys.argv)>3
tmp=Path(tempfile.mkdtemp(prefix='bench')).resolve()
os.environ['LOCALAPPDATA']=str(tmp/'local'); os.environ.setdefault('ANALYSIS_PRELAUNCH','0')
sys.path.insert(0,str(prog))
import numpy as np
from PIL import Image
opens=[0]; sizes=[0]
def hook(e,a):
    if e=='open': opens[0]+=1
sys.addaudithook(hook)
from suite.boot import setup_runtime; setup_runtime()
import tkinter as tk
from suite.ui import Hub
from suite.adapters import native_window
from suite.core import Project
try:
    from tkinterdnd2 import TkinterDnD
except ImportError: TkinterDnD=None
base=Image.open(prog/'checks/samples/ZEISS_Scale_Test_200um.png').convert('L').resize((2560,1920))
arr=np.asarray(base).astype(np.int16); rng=np.random.default_rng(1)
pics=tmp/'사진'; pics.mkdir()
for i in range(24):
    im=np.clip(np.roll(arr,i*3,1)+rng.integers(-9,9,arr.shape),0,255).astype(np.uint8)
    im[1600:]=arr[1600:]
    Image.fromarray(im).convert('RGB').save(pics/f'S{i:02}.tif')
files=sorted(pics.iterdir())
t0=time.perf_counter(); root=native_window(TkinterDnD); hub=Hub(root,tmp/'work'); root.update(); print(f'{label} | 창 띄우기 {time.perf_counter()-t0:.2f}s')
from tkinter import messagebox; messagebox.showerror=lambda *a,**k:print('ERR',a)
def do(name,f,settle=0.0):
    o=opens[0]; pr=cProfile.Profile() if prof else None
    t=time.perf_counter()
    if pr: pr.enable()
    f(); root.update()
    if pr: pr.disable()
    d=time.perf_counter()-t
    # afterwards: longest time the window did not answer
    worst=0; end=time.perf_counter()+settle
    while time.perf_counter()<end:
        a=time.perf_counter(); root.update(); worst=max(worst,time.perf_counter()-a); time.sleep(.005)
    print(f'{label} | {name}: {d*1000:.0f} ms · 파일 열기 {opens[0]-o} · 뒤이어 멈춤 최대 {worst*1000:.0f} ms',flush=True)
    if pr and d>.15:
        s=io.StringIO(); pstats.Stats(pr,stream=s).sort_stats('cumtime').print_stats(22); print(s.getvalue()[:3500])
p=Project.create(tmp/'work','속도'); 
do('분석 건 열기',lambda:hub.reload_projects(p.id))
def tool(i): hub.choose_tool(next(t for t in hub.tools if t.id==i))
do('파일 추가 24장 (시작 직후)',lambda:hub.add_paths(files),1)
do('대기(예열 끝)',lambda:None,0)
e=time.time()+90
while hub.warmup_timer and time.time()<e: root.update(); time.sleep(.01)
do('예열 뒤 8초',lambda:None,8 if os.environ['ANALYSIS_PRELAUNCH']=='1' else 0)
do('두 장 비교 처음 열기',lambda:tool('comparison'),2)
pair=hub.active.app.pair
def pick(s,i):
    pair.pickers[s].current(i); pair.choose(s)
do('B 이미지 변경',lambda:pick('b',3),2)
do('B 이미지 변경 2',lambda:pick('b',4),2)
do('A 이미지 변경',lambda:pick('a',5),2)
do('B 되돌리기(같은 사진)',lambda:pick('b',3),2)
do('휠 확대',lambda:pair.zoom_at(1.1,200,200,'a'))
pair.mode.set('겹쳐 보기'); do('겹쳐 보기',pair.mode_changed)
do('측정값 읽기 열기',lambda:tool('ocr'),1)
do('이미지 정리 열기',lambda:tool('image'),1)
do('직접 측정 열기',lambda:tool('metrology'),2)
do('현황 화면으로',hub.show_overview,2)
# saved results: 3 readings of 24 pictures
from measurement_ocr_v2 import MeasurementDetection,ImageScanResult,Box,file_sha256,export_excel
res=[]
for f in files:
    ds=[]
    for k in range(3):
        ds.append(MeasurementDetection(f'{f.stem}-{k}',Box(300*k+100,300,80,20),2560,1920,order=k+1,value_text='101.5',unit='nm',confidence=.99))
    res.append(ImageScanResult(f,f.stem,1,2560,1920,detections=ds,source_sha256=file_sha256(f)))
for n in range(3): export_excel(res,p.output_dir('ocr')/f'r{n}.xlsx')
hub.last_view=None
do('결과 있을 때 현황 갱신',hub.refresh)
more=pics/'extra.tif'; files[0].replace(more) if 0 else __import__('shutil').copy(files[0],more)
do('결과 있을 때 파일 1장 추가',lambda:hub.add_paths([more]))
do('도구로',lambda:tool('comparison'),2)
do('현황으로',hub.show_overview)
do('이미지 정리로',lambda:tool('image'))
do('목록 갱신(2.5초마다)',hub.refresh)
root.destroy()
