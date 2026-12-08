"""Pair explicitly selected measurements and preserve their original geometry."""
import csv
import json
import math
import shutil
import uuid
from dataclasses import dataclass
from pathlib import Path
try:
    from suite.safe_output import check_output
except ImportError:  # the tool started on its own
    import sys as _sys
    _sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from suite.safe_output import check_output
from datetime import datetime
from PIL import Image, ImageDraw, ImageFont
from measure_math import Scale, MODES, segments, measure, display


@dataclass
class Record:
    file: Path
    digest: str
    frame: int
    size: tuple
    scale: Scale
    rows: list


def read_records(project):
    index={}
    issues=[]
    for path in sorted(project.output_dir('metrology').glob('*/측정기록.json'), key=lambda p:p.parent.name,reverse=True):
        if path.parent.name.startswith('.'):
            continue
        try:
            data=json.loads(path.read_text('utf-8'))
            if data['schema']!=1:
                raise ValueError('지원하지 않는 기록 형식')
            c=data['calibration']
            scale=Scale.make(c['method'],c['points'],c['label_value'],c['label_unit'],c['ratio'])
            if any(not math.isclose(getattr(scale,k),c[k],rel_tol=1e-9) for k in ('x_nm','y_nm')):
                raise ValueError('저장 축척 불일치')
            w,h=data['image_size_px']
            rows=[]
            for m in data['measurements']:
                pts=m['points']
                if not all(0<=x<w and 0<=y<h for x,y in pts):
                    raise ValueError('원본 범위 밖의 측정점')
                value,unit=measure(m['mode'],m['axis'],pts,scale)
                if m['unit']!=unit or not math.isclose(m['value'],value,rel_tol=1e-9,abs_tol=1e-9):
                    raise ValueError('저장값과 좌표에서 다시 계산한 값이 다릅니다.')
                rows.append(dict(mode=m['mode'],axis=m['axis'] if MODES[m['mode']]==2 else '',
                                 points=pts,value=value,unit=unit))
            r=Record(path,data['source_sha256'],data['frame_1based'],(w,h),scale,rows)
            index.setdefault((r.digest,r.frame,r.size),[]).append(r)
        except (OSError,ValueError,TypeError,KeyError,IndexError,OverflowError) as exc:
            issues.append(f'{path.parent.name} · {exc}')
    return index,issues


def compare_values(a,b):
    if any(a[k]!=b[k] for k in ('mode','axis','unit')):
        raise ValueError('두 영상에서 같은 측정 항목과 방향을 선택하세요.')
    delta=b['value']-a['value']
    percent=delta/a['value']*100 if a['value']!=0 and a['unit']!='°' else None
    if not math.isfinite(delta) or (percent is not None and not math.isfinite(percent)):
        raise ValueError('수치 범위를 확인하세요.')
    return dict(mode=a['mode'],axis=a['axis'],unit=a['unit'],normal=a['value'],
                defect=b['value'],difference=delta,percent=percent)


def summary(a,b,observation):
    if a is None or b is None:
        raise ValueError('정상부와 불량부 이미지를 선택하세요.')
    aa,bb=a['measurement'],b['measurement']
    if bool(aa)!=bool(bb):
        raise ValueError('양쪽의 대응 측정값을 선택하거나 양쪽 모두 영상 관찰을 선택하세요.')
    same_frame=(a['sha256'],a['frame'])==(b['sha256'],b['frame'])
    if same_frame:
        if aa and bb:
            if {tuple(p) for p in aa['points']}=={tuple(p) for p in bb['points']}:
                raise ValueError('동일 영상에서는 서로 다른 측정 위치를 선택하세요.')
        elif a['pin'] is None or b['pin'] is None or a['pin']==b['pin']:
            raise ValueError('동일 영상에서는 서로 다른 두 관찰 위치를 클릭하세요.')
    if aa and bb:
        return compare_values(aa,bb)
    if not observation.strip():
        raise ValueError('영상 관찰을 저장하려면 관찰 내용을 입력하세요.')
    return None


def physical_views(sides, sizes):
    """Common image-plane nm per display pixel, centred on each selected feature."""
    centers=[]
    pitch=0.
    for side,(width,height) in zip(sides,sizes):
        if not side or not side['measurement'] or min(width,height)<=8:
            return None
        m,c=side['measurement'],side['calibration']
        pts=[p for edge in segments(m['mode'],m['axis'],m['points']) for p in edge]
        xs,ys=zip(*pts)
        x,y=c['x_nm'],c['y_nm']
        pitch=max(pitch,1.35*(max(xs)-min(xs))*x/(width-8),
                  1.35*(max(ys)-min(ys))*y/(height-8),x/60,y/60)
        centers.append(((max(xs)+min(xs))/2,(max(ys)+min(ys))/2))
    views=[]
    for side,(w,h),(cx,cy) in zip(sides,sizes,centers):
        c=side['calibration']
        sx,sy=c['x_nm']/pitch,c['y_nm']/pitch
        if min(sx,sy)<.005:
            return None
        views.append((sx,sy,w/2-(cx+.5)*sx,h/2-(cy+.5)*sy))
    return views,pitch


def comparison_png(images,sides,result):
    sheet=Image.new('RGB',(1600,634),'#172926')
    dr=ImageDraw.Draw(sheet)
    font=ImageFont.load_default(size=17)
    common=physical_views(sides,[(780,526)]*2) if result else None
    for i,(image,side) in enumerate(zip(images,sides)):
        if common:
            sx,sy,ox,oy=common[0][i]
            view=image.transform((780,526),Image.Transform.AFFINE,(1/sx,0,-ox/sx,0,1/sy,-oy/sy),
                                 Image.Resampling.NEAREST if min(sx,sy)>=2 else Image.Resampling.BILINEAR,
                                 fillcolor='#182626')
            offset=i*800+10,53
        else:
            view=image.copy()
            view.thumbnail((780,526),Image.Resampling.LANCZOS)
            sx,sy=view.width/image.width,view.height/image.height
            ox=oy=0.
            offset=i*800+(800-view.width)//2,53+(526-view.height)//2
        local=ImageDraw.Draw(view)
        def screen(p):
            return (ox+(p[0]+.5)*sx,oy+(p[1]+.5)*sy)
        m=side['measurement']
        col=['#64e0bf','#ffae79'][i]
        if m:
            for a,b in segments(m['mode'],m['axis'],m['points']):
                p,q=screen(a),screen(b)
                local.line((p,q),fill=col,width=3)
                for x,y in (p,q):local.ellipse((x-3,y-3,x+3,y+3),outline=col,width=2)
        if side['pin'] is not None:
            x,y=screen(side['pin'])
            local.ellipse((x-7,y-7,x+7,y+7),outline=col,width=2)
            local.line((x-10,y,x+10,y),fill=col,width=2)
            local.line((x,y-10,x,y+10),fill=col,width=2)
        sheet.paste(view,offset)
        title=['A  |  NORMAL','B  |  DEFECT'][i]+f"   /   frame {side['frame']}"
        if m:title+=f"   /   #{side['row_number']}   {display(m['value'],m['unit'])}"
        dr.text((i*800+12,15),title,font=font,fill=col)
    footer=(f'Common scale  {common[1]:.5g} nm/display px' if common else 'Independent image fit')+'   |   '+('Visual observation' if result is None else
            f"B - A = {result['difference']:+.6g} {result['unit']}")
    if common:
        approx=common[1]*120
        base=10**math.floor(math.log10(approx))
        length=max(v*base for v in (1,2,5,10) if v*base<=approx)
        start=1560-length/common[1]
        dr.line((start,611,1560,611),fill='white',width=2)
        for x in (start,1560):dr.line((x,606,x,616),fill='white',width=2)
        dr.text((start,584),display(length,'nm'),font=font,fill='white')
    dr.text((16,598),footer,font=font,fill='white')
    return sheet


def save_report(project,sides,images,observation):
    result=summary(*sides,observation)
    root=project.output_dir('comparison')
    ident=uuid.uuid4().hex
    target=check_output(root/(datetime.now().strftime('%Y%m%d_%H%M%S')+'_'+ident[:8]),(),project)
    temp=root/('.'+ident)
    temp.mkdir()
    try:
        data=dict(schema=1,case_id=project.id,normal=sides[0],defect=sides[1],comparison=result,
                  observation=observation,geometry='image plane',difference_definition='B - A')
        (temp/'비교기록.json').write_text(json.dumps(data,ensure_ascii=False,allow_nan=False,indent=2),'utf-8')
        with (temp/'비교표.csv').open('w',newline='',encoding='utf-8-sig') as f:
            writer=csv.writer(f)
            writer.writerow(['정상부 원본','정상 프레임','정상 측정번호','불량부 원본','불량 프레임','불량 측정번호','항목','방향','단위','정상 A','불량 B','차이 B−A','정상 대비 변화율(%)','관찰 내용'])
            row=[v for side in sides for v in (Path(side['image']).name,side['frame'],side['row_number'])]
            values=[result[k] for k in ('mode','axis','unit','normal','defect','difference','percent')] if result else ['영상 관찰']+['']*6
            def cell(v):
                if isinstance(v,str) and v.lstrip().startswith(('=','+','-','@')):
                    return "'"+v
                return v
            writer.writerow([cell(v) for v in row+values+[observation]])
        comparison_png(images,sides,result).save(temp/'정상부_불량부.png')
        temp.rename(target)
    finally:
        if temp.exists():shutil.rmtree(temp)
    return target
