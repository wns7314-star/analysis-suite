"""Measurements in original raster coordinates. The pixel centre at upper left is (0, 0)."""
from dataclasses import dataclass, asdict
import math

UNITS = {'nm': 1., 'µm': 1000., 'mm': 1_000_000.}
MODES = {'CD · 거리': 2, 'Depth · 깊이': 2, 'Taper · 기준선/측벽': 4, '각도 · 세 점': 3}
AXES = ('가로', '세로', '자유')
TAPER, ANGLE = list(MODES)[2:]


PATH = '윤곽 · 경로 길이'
AREA = '면적 · 다각형'
TRACED = (PATH, AREA)
MODES.update({PATH: None, AREA: None})


def polygon_area(points, scale):
    def cross(a,b,c):
        return (b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0])
    def touches(a,b,c,d):
        if any(max(a[k],b[k])<min(c[k],d[k]) or max(c[k],d[k])<min(a[k],b[k]) for k in (0,1)):
            return False
        return cross(a,b,c)*cross(a,b,d)<=0 and cross(c,d,a)*cross(c,d,b)<=0
    n=len(points)
    edges=list(zip(points,points[1:]+points[:1]))
    for i,(a,b) in enumerate(edges):
        c=points[(i+2)%n]
        if cross(a,b,c)==0 and sum((b[k]-a[k])*(c[k]-b[k]) for k in (0,1))<=0:
            raise ValueError('겹치거나 되짚는 변이 있습니다. 경계를 한 방향으로 지정하세요.')
        for j in range(i+2,n):
            if (i,j)!=(0,n-1) and touches(a,b,*edges[j]):
                raise ValueError('다각형의 변이 교차합니다. 경계 순서대로 다시 지정하세요.')
    area=abs(math.fsum(cross(points[0],a,b) for a,b in edges))*.5*scale.x_nm*scale.y_nm
    if not math.isfinite(area) or area<=0:
        raise ValueError('면적을 정의하는 서로 다른 경계점을 지정하세요.')
    return area,'nm²'


def positive(value, name):
    try:
        number = float(value)
    except (ValueError, TypeError):
        raise ValueError(name+'에 양수를 입력하세요.') from None
    if not math.isfinite(number) or number <= 0:
        raise ValueError(name+'에 유한한 양수를 입력하세요.')
    return number


@dataclass(frozen=True)
class Scale:
    method: str
    points: tuple
    label_value: float
    label_unit: str
    x_nm: float
    y_nm: float
    ratio: float
    reference_px: float
    @classmethod
    def make(cls, method, points, value, unit, ratio=1):
        value = positive(value,'기준 길이')
        ratio = positive(ratio,'Y/X 비율')
        if unit not in UNITS:
            raise ValueError('nm, µm, mm 중 하나를 선택하세요.')
        a,b = points
        dx,dy = b[0]-a[0],b[1]-a[1]
        span = math.hypot(dx,dy)
        if not math.isfinite(span) or span < 2:
            raise ValueError('축척 양 끝점을 2 px 이상 떨어지게 지정하세요.')
        x_nm = positive(value*UNITS[unit]/math.hypot(dx, dy*ratio),'X 축척')
        y_nm = positive(x_nm*ratio,'Y 축척')
        return cls(method,tuple(tuple(p) for p in points),value,unit,x_nm,y_nm,ratio,span)

    def record(self):
        return asdict(self)


def segments(mode, axis, p):
    if mode in TRACED:
        return list(zip(p,p[1:]+p[:1] if mode==AREA else p[1:]))
    if mode == TAPER:
        return [(p[0],p[1]),(p[2],p[3])]
    if mode == ANGLE:
        return [(p[1],p[0]),(p[1],p[2])]
    a,b = p
    if axis == AXES[0]:
        b = (b[0],a[1])
    elif axis == AXES[1]:
        b = (a[0],b[1])
    elif axis != AXES[2]:
        raise ValueError('측정 방향을 선택하세요.')
    return [(a,b)]


def measure(mode, axis, points, scale):
    if not scale:
        raise ValueError('먼저 축척을 확인하고 확정하세요.')
    if mode in TRACED:
        if len(points)<(3 if mode==AREA else 2) or any(len(p)!=2 or not all(map(math.isfinite,p)) for p in points):
            raise ValueError('경로는 두 점, 면적은 세 점 이상 지정하세요.')
        if mode==AREA:
            return polygon_area(points,scale)
        lengths=[math.hypot((b[0]-a[0])*scale.x_nm,(b[1]-a[1])*scale.y_nm)
                 for a,b in zip(points,points[1:])]
        total=math.fsum(lengths)
        if not all(lengths) or not math.isfinite(total):
            raise ValueError('연속된 점을 서로 다른 위치에 지정하세요.')
        return total,'nm'
    if mode not in MODES or len(points) != MODES[mode]:
        raise ValueError('측정에 필요한 점 개수를 확인하세요.')
    vectors=[]
    for a,b in segments(mode,axis,points):
        dx,dy=(b[0]-a[0])*scale.x_nm,(b[1]-a[1])*scale.y_nm
        length=math.hypot(dx,dy)
        if not math.isfinite(length) or length == 0:
            raise ValueError('서로 다른 두 점을 선택하세요. 지정한 방향의 길이가 0입니다.')
        vectors.append((dx/length,dy/length))
    if len(vectors)==1:
        return length,'nm'
    (ax,ay),(bx,by)=vectors
    theta=math.degrees(math.atan2(abs(ax*by-ay*bx), ax*bx+ay*by))
    return (min(theta,180.-theta) if mode==TAPER else theta),'°'


def display(value, unit):
    if unit=='°':
        return f'{value:.2f}°'
    if unit=='nm²':
        return f'{value/1e6:.4g} µm²' if abs(value)>=1e6 else f'{value:.4g} nm²'
    if abs(value)>=1000:
        return f'{value/1000:.4g} µm'
    return f'{value:.4g} nm'
