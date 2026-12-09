import csv
import hashlib
import os
import json
import shutil
import uuid
from datetime import datetime
from pathlib import Path

from PIL import Image,ImageDraw,ImageFont
from measure_math import measure,segments,display,MODES
try:
    from suite.safe_output import check_output
except ImportError:  # the tool started on its own
    import sys
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
    from suite.safe_output import check_output

FORMATS={'.png','.jpg','.jpeg','.jfif','.bmp','.tif','.tiff','.webp'}


def load_raster(path,page=0):
    with path.open('rb') as stream:
        before=os.fstat(stream.fileno())
        digest=hashlib.file_digest(stream,'sha256').hexdigest()
        stream.seek(0)
        with Image.open(stream) as original:
            pages=getattr(original,'n_frames',1)
            original.seek(page)
            if original.mode.startswith('I') or original.mode=='F':
                lo,hi=original.getextrema()
                scalar=original.convert('F')
                gray=scalar.point(lambda v:(v-lo)*(255/max(hi-lo,1e-20))).convert('L')
                raster=gray.convert('RGB')
            else:
                raster=original.convert('RGB')
            after=os.fstat(stream.fileno())
        if (before.st_size,before.st_mtime_ns)!=(after.st_size,after.st_mtime_ns):
            raise ValueError('읽는 동안 원본 파일이 변경됐습니다. 이미지 선택에서 다시 여세요.')
    return raster,digest,pages


def annotated(raster,scale,rows):
    im=raster.copy()
    draw=ImageDraw.Draw(im)
    width,height=im.size
    pen=max(1,round(min(width,height)/400))
    font=ImageFont.load_default(size=max(12,pen*9))
    if scale.method!='HFW':
        draw.line(scale.points,fill='#f6b84c',width=pen)
    for i,row in enumerate(rows,1):
        color='#25e4cf'
        for a,b in segments(row['mode'],row['axis'],row['points']):
            draw.line([a,b],fill=color,width=pen)
            for x,y in (a,b):
                draw.ellipse((x-2*pen,y-2*pen,x+2*pen,y+2*pen),outline=color,width=pen)
        end=row['points'][-1]
        label=f"{i}  "+display(row['value'],row['unit']).replace('µm','um')
        box=draw.textbbox((0,0),label,font=font)
        tx=max(0,min(end[0]+4,width-(box[2]-box[0])-6))
        ty=max(0,min(end[1]+4,height-box[3]-5))
        draw.rectangle((tx,ty,tx+box[2]+4,ty+box[3]+3),fill='#173d3a')
        draw.text((tx+2,ty+1),label,fill='white',font=font)
    return im


def measured_rows(state):
    scale=state.scale
    if not scale or state.dirty or not state.rows:
        raise ValueError('축척을 확정하고 한 개 이상 측정하세요.')
    rows=[]
    for mode,axis,points in state.rows:
        value,unit=measure(mode,axis,points,scale)
        rows.append(dict(mode=mode,axis=axis if MODES[mode]==2 else '',points=points,value=value,unit=unit))
    return rows


IMAGE_TYPES=[('JPG 이미지','*.jpg'),('PNG 이미지','*.png'),('TIF 이미지','*.tif'),('BMP 이미지','*.bmp')]


def save_image(raster,state,target,sources=(),project=None):
    """The image with the measured lines and values drawn on it, in the format of the file name.
    Never onto an original (the image measured, a registered input, or that file under another name)."""
    rows=measured_rows(state)
    target=check_output(target,sources,project)
    kind={'.jpg':'JPEG','.jpeg':'JPEG','.png':'PNG','.tif':'TIFF','.tiff':'TIFF','.bmp':'BMP'}.get(target.suffix.lower())
    if not kind:
        raise ValueError('JPG, PNG, TIF, BMP 중 하나로 저장하세요.')
    image=annotated(raster,state.scale,rows)
    options={'JPEG':dict(quality=95,subsampling=0),'TIFF':dict(compression='tiff_lzw')}.get(kind,{})
    temp=target.with_name('.'+uuid.uuid4().hex[:8]+target.suffix)
    try:
        image.save(temp,kind,**options)
        os.replace(temp,target)
    finally:
        if temp.exists():
            temp.unlink()
    return target


def export(project,path,page,digest,raster,state):
    scale=state.scale
    rows=measured_rows(state)
    root=project.output_dir('metrology')
    stamp=datetime.now().strftime('%Y%m%d_%H%M%S')
    unique=uuid.uuid4().hex
    target=check_output(root/f'{path.stem[:42]}_p{page+1}_{stamp}_{unique[:8]}',[path],project)
    temp=root/('.'+unique)
    temp.mkdir()
    try:
        payload=dict(schema=1,case=project.name,source_path=str(path),source_sha256=digest,
                     image_size_px=list(raster.size),frame_1based=page+1,
                     coordinates='original raster pixel centres, upper left (0,0), positive y down',
                     calibration=scale.record(),footer_ocr=state.footer,
                     footer_status=('판독 실패 · 수동 확정' if state.footer.get('error') else '판독 완료' if state.footer else '판독 전 · 수동 확정'),
                     geometry='image plane; Y/X correction specified by user',measurements=rows)
        (temp/'측정기록.json').write_text(json.dumps(payload,ensure_ascii=False,indent=2,allow_nan=False),'utf-8')
        with (temp/'측정값.csv').open('w',newline='',encoding='utf-8-sig') as f:
            writer=csv.writer(f)
            writer.writerow(['번호','항목','방향','측정값','단위','X nm/px','Y nm/px','축척 방식','원본 좌표(px)','원본 SHA-256','프레임','측정 기준'])
            for n,row in enumerate(rows,1):
                writer.writerow([n,row['mode'],row['axis'] if len(row['points'])==2 else '',row['value'],row['unit'],
                                 scale.x_nm,scale.y_nm,scale.method,json.dumps(row['points']),digest,page+1,'영상면' if scale.ratio==1 else '사용자 Y/X 보정'])
        annotated(raster,scale,rows).save(temp/'측정선.png')
        temp.rename(target)
    finally:
        if temp.exists():
            shutil.rmtree(temp)
    return target
