"""Pair a footer length label with its nearby bar. All outputs are unconfirmed."""
import math
import re
import threading
from functools import lru_cache
from pathlib import Path
import sys

import cv2
import numpy as np
from PIL import Image
from measure_math import UNITS
from green_marker import green_bars

LENGTH = r'(\d+(?:[.,]\d+)?)\s*(nm|[µμu]m|mm)'
LABEL = re.compile(r'^[\s|Ⅰ―—─\-+–]*'+LENGTH+r'[\s|Ⅰ―—─\-+–]*$', re.I)
HFW = re.compile(r'H\s*F\s*W\s*[:=]?\s*'+LENGTH, re.I)
ENGINE_LOCK=threading.Lock()


def unit_name(s):
    return s.lower().replace('μ','µ').replace('um','µm')


@lru_cache(maxsize=1)
def engine():
    directory=str(Path(__file__).resolve().parents[1]/'ocr')
    if directory not in sys.path:
        sys.path.insert(0,directory)
    from measurement_ocr_v2 import RapidOCREngine
    return RapidOCREngine()


def runs(mask):
    edges=np.flatnonzero(np.diff(np.r_[False,mask,False].astype(np.int8)))
    return list(zip(edges[::2],edges[1::2]-1))


def find_bar(gray, cx,cy, text_h):
    """Find collinear flanks of an interrupted bar or a continuous bar under its label."""
    h,w=gray.shape
    options=[]
    text_h=max(5,text_h)
    ymin=max(3,round(cy-1.7*text_h));ymax=min(h-3,round(cy+1.9*text_h)+1)
    for y in range(ymin,ymax):
        row=gray[y].astype(float)
        delta=max(2,min(7,round(.35*text_h)))
        upper=gray[max(0,y-delta)].astype(float)
        lower=gray[min(h-1,y+delta)].astype(float)
        contrast=row-(upper+lower)*.5
        for sign in (1,-1):
            mask=sign*contrast>32
            spans=[(int(a),int(b)) for a,b in runs(mask) if b-a>=max(5,w*.006)]
            if abs(y-cy)<.5*text_h+1:
                left=[(a,b) for a,b in spans if b<cx and cx-b<=3.6*text_h]
                right=[(a,b) for a,b in spans if a>cx and a-cx<=3.6*text_h]
                for a,b in left:
                    for c,d in right:
                        n,m=b-a,d-c
                        if min(n,m)<.35*max(n,m) or abs((a+d)/2-cx)>.18*(d-a):
                            continue
                        # delta masks may omit an end tick. Follow the same row
                        # into contiguous ink of matching polarity up to its tip.
                        a,d=extend_tips(row,a,d,sign,n,m)
                        score=3+min(n,m)/max(n,m)-abs(y-cy)/text_h
                        options.append((score,((a,y),(d,y))))
            if abs(y-cy)>.45*text_h:
                for a,d in spans:
                    n=d-a
                    if max(10,w*.02)<=n<=w*.65 and abs((a+d)/2-cx)<min(n*.16,2*text_h):
                        a,d=extend_tips(row,a,d,sign,n,n)
                        options.append((2-abs(y-cy)/(3*text_h),((a,y),(d,y))))
    if not options:
        return None
    (a,y),(b,_) = max(options,key=lambda e:e[0])[1]
    return ((tick_center(gray,a,y),y),(tick_center(gray,b,y),y))


def tick_center(gray,x,y):
    # A cap spans several rows. Estimate its centre across those rows using
    # lateral contrast so thick or antialiased ticks are not measured edge-to-edge.
    if x<7 or x+7>=gray.shape[1] or y<3 or y+3>=gray.shape[0]:
        return float(x)
    band=gray[[y-3,y-2,y-1,y+1,y+2,y+3],x-7:x+8].astype(float)
    bg=np.median(np.column_stack((band[:,:3],band[:,-3:])),axis=1)
    ink=np.abs(band[:,4:11]-bg[:,None])
    profile=np.sort(ink,axis=0)[-2:].mean(axis=0)
    peak=int(np.argmax(profile))
    if peak in (0,6) or profile[peak]<28 or profile[peak]<1.5*max(1,np.median(profile)):
        return float(x)
    weights=np.maximum(0,profile[peak-1:peak+2]-.15*profile[peak])
    offset=np.average(np.arange(peak-1,peak+2),weights=weights)
    return round(float(x-3+offset),3)


def extend_tips(row,a,d,sign,n,m):
    def tip(i,step,length):
        ink=np.median([row[i-step*k] for k in range(min(5,length))])
        for _ in range(3):
            if i+step<0 or i+step>=len(row) or sign*(row[i+step]-ink)<-52:
                break
            i+=step
        return i
    return tip(a,-1,n),tip(d,1,m)


# A length assigned to an instrument field is never a scale-bar label.
FIELD = re.compile(r'aperture|aper[.]?\s*size|magnification|pixel\s*size|working\s*distance|field\s*width|\b(?:wd|mag|hfw|fov|hv|tilt)\b', re.I)
MAG_VALUE = re.compile(r'\d+(?:[.,]\d+)?\s*[kKmM]?\s*[xX×]\b|[xX×]\s*\d+', re.I)


def field_value(label, texts):
    """Veto a split inline assignment or a stacked equipment-column header."""
    for item in texts:
        match = FIELD.search(item['text'])
        if not match or item is label:
            continue
        rest = item['text'][match.end():]
        if re.search(LENGTH, rest, re.I) or MAG_VALUE.search(rest):
            continue
        dx = label['left'] - item['right']
        dy = label['y'] - item['y']
        ht = max(label['height'], item['height'], 4)
        assignment = re.search(r'[:=]|aperture', item['text'], re.I)
        if abs(dy) < .7*ht and dx >= -.4*ht and (assignment or dx < 1.5*ht):
            return True
        if 0 < dy <= 2.5*ht and item['left']-ht <= label['x'] <= item['right']+ht:
            return True
    return False


def green_candidate(line, texts):
    """Only pair a single printed value directly above the horizontal marker."""
    if line['clipped']:
        return []
    (x1, y), (x2, _) = line['points']
    matches = []
    for item in texts:
        height = item['height']
        if abs(item['x']-(x1+x2)/2) > max(1.25*height, .22*(x2-x1)):
            continue
        if not .15*height <= y-item['y'] <= 3.2*height+3:
            continue
        if field_value(item, texts):
            continue
        # An uncertain second unit-bearing label makes the association ambiguous.
        match = re.fullmatch(LENGTH, item['text'], re.I)
        if match:
            matches.append((item, match))
        elif re.search(LENGTH, item['text'], re.I) or re.fullmatch(r'[\d.,]+', item['text']):
            return []
    if len(matches) != 1:
        return []
    item, match = matches[0]
    if re.fullmatch(r'[1-9]\d*,\d{3}',match[1]):
        return []  # Decimal comma and thousands separator have different meanings.
    value = float(match[1].replace(',', '.'))
    if item['score'] < .90 or not math.isfinite(value) or value <= 0:
        return []
    return [dict(points=line['points'], value=value, unit=unit_name(match[2]),
                 text=item['text'], score=item['score'], method='green')]


def analyze_footer(image):
    w,h=image.size
    y0=max(0,int(h*.87))
    footer=image.crop((0,y0,w,h)).convert('RGB')
    lines=green_bars(footer,y0)
    if lines:
        # Include the row above the marker, where ZEISS prints its length.
        y0=max(0,int(h*.77))
        footer=image.crop((0,y0,w,h)).convert('RGB')
    # Cap both dimensions for predictable OCR on large TIFF frames.
    zoom=min(3.,2600/w,720/footer.height)
    scaled=footer.resize((max(1,round(footer.width*zoom)),max(1,round(footer.height*zoom))),Image.Resampling.BICUBIC)
    rgb=np.asarray(scaled)
    fx,fy=scaled.width/w,scaled.height/footer.height
    with ENGINE_LOCK:
        out=engine()._engine(cv2.cvtColor(rgb,cv2.COLOR_RGB2BGR),use_det=True,use_cls=False,use_rec=True)
    gray=np.array(footer.convert('L'))
    texts=[];labels=[];hfw=None;hfw_rects=[]
    if getattr(out,'boxes',None) is not None:
        for raw,score,box in zip(out.txts,out.scores,out.boxes):
            box=np.asarray(box)/[fx,fy]
            x,y=box.mean(axis=0)
            text=raw.strip()
            texts.append({'text':text,'score':float(score),'x':float(x),'y':float(y+y0),
                          'left':float(box[:,0].min()),'right':float(box[:,0].max()),
                          'height':float(np.ptp(box[:,1]))})
            if text.upper()=='HFW' and score>=.9:
                hfw_rects.append((x,y,np.ptp(box[:,0]),np.ptp(box[:,1])))
            field=HFW.search(text)
            if field and float(score)>=.85:
                hfw=float(field[1].replace(',','.'))*UNITS[unit_name(field[2])]
            match=LABEL.fullmatch(text)
            if lines or not match or score<.80:
                continue
            value=float(match[1].replace(',','.'));unit=unit_name(match[2])
            if not value or not math.isfinite(value):
                continue
            pts=find_bar(gray,x,y,np.ptp(box[:,1]))
            if pts and pts[1][0]-pts[0][0] > 1.12*np.ptp(box[:,0]):
                labels.append({'points':[(a,b+y0) for a,b in pts], 'value':value,'unit':unit,'text':text,'score':float(score),'label_index':len(texts)-1})
    if hfw is None and len(hfw_rects)==1:
        x,y,tw,th=hfw_rects[0]
        box=(max(0,int((x-max(tw*.88,th*1.7))*fx)),max(0,int((y+th*.5)*fy)),
             min(scaled.width,math.ceil((x+max(tw*.88,th*1.7))*fx)),min(scaled.height,math.ceil((y+th*2.05)*fy)))
        if box[2]>box[0] and box[3]>box[1]:
            crop=np.asarray(scaled.crop(box))
            with ENGINE_LOCK:
                rec=engine()._engine(cv2.cvtColor(crop,cv2.COLOR_RGB2BGR),use_det=False,use_cls=False,use_rec=True)
            if rec.txts and rec.scores and rec.scores[0]>=.85:
                m=LABEL.fullmatch(rec.txts[0].strip())
                if m:
                    hfw=float(m[1].replace(',','.'))*UNITS[unit_name(m[2])]
    # Exclude typed equipment fields whose numerical value lies under its column header.
    fields=[t for t in texts if t['text'].strip().upper() in {'WD','HFW','MAG','HV','TILT','FOV'}]
    labels=[item for item in labels if not any(
        abs((item['points'][0][0]+item['points'][1][0])/2-t['x'])<max(14,w*.04)
        and 0<item['points'][0][1]-t['y']<max(16,h*.07) for t in fields)]
    labels=[item for item in labels if not field_value(texts[item['label_index']],texts)]
    for item in labels:
        del item['label_index']
    if not lines and any(re.search(r'aperture',t['text'],re.I) for t in texts):
        labels=[]
    points=None
    if lines:
        labels=[]
        if len(lines)==1 and not lines[0]['clipped']:
            points=lines[0]['points']
            labels=green_candidate(lines[0],texts)
    return {'candidates':labels,'hfw_nm':hfw,'texts':texts,
            'green_count':len(lines),'green_points':points}
