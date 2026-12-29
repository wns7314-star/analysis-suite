"""Two images of the same place (normal A, defect B): line them up, look for differences,
measure the same features on both and compare the values.

Coordinates: every point is kept in its own image's original pixels.  Alignment maps B
onto A:  A = ratio · B + offset   (ratio = B nm/px ÷ A nm/px when both scales are known).
"""
from __future__ import annotations

import csv
import hashlib
import json
import math
import shutil
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
try:
    from suite.safe_output import check_output
except ImportError:  # the tool started on its own
    import sys as _sys
    _sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from suite.safe_output import check_output

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from measure_math import AXES, Scale, measure, segments

DISTANCE = 'CD · 거리'
RECORD = '겹쳐비교기록.json'
FOOTER = 0.2    # bottom part of SEM images (scale bar, text) left out of alignment and difference


@dataclass
class Picture:
    path: Path
    digest: str
    image: Image.Image
    scale: Scale | None = None
    scale_source: str = '축척 없음 · 값은 px'
    footer: dict = field(default_factory=dict)   # what the footer reading found: hfw_nm, green_points
    read_scale: Scale | None = None              # the scale from a record or the footer, kept to check a typed one against
    manual: bool = False                         # the scale was typed by the user on this screen

    @property
    def unit(self):
        return 'nm' if self.scale else 'px'


def open_picture(path, records=None):
    """The image (first frame) and its scale: the latest direct-measurement record, if any."""
    from measure_io import load_raster
    path = Path(path)
    image, digest, _ = load_raster(path, 0)
    picture = Picture(path, digest, image)
    for record in (records or {}).get((digest, 1, image.size), [])[:1]:
        picture.scale = picture.read_scale = record.scale
        picture.scale_source = '직접 측정 기록의 축척'
    return picture


def footer_scale(image, found=None):
    """Scale from the SEM footer when exactly one scale bar is read (None otherwise).  `found` (a dict) also gets
    what the reading saw besides: the printed field width (hfw_nm) and the ends of a green bar (green_points)."""
    from scale_footer import analyze_footer
    seen = analyze_footer(image)
    if found is not None:
        found.update(hfw_nm=seen.get('hfw_nm'), green_points=seen.get('green_points'))
    candidates = seen.get('candidates') or []
    if len(candidates) != 1:
        return None
    c = candidates[0]
    try:
        return Scale.make(BAR, [tuple(map(float, p)) for p in c['points']], c['value'], c['unit'])
    except ValueError:
        return None


BAR = '스케일바 양 끝'
SCALE_APART = 0.03     # same limit as 직접 측정: a typed scale this far from the read one is asked about
RATIO_LIMIT = 10       # two pictures of the same place are not normally taken this many times apart


def typed_scale(picture: Picture, points, value, unit):
    """The scale from the bar ends the user clicked and the length they typed (Scale.make checks both).  A Y/X
    correction confirmed earlier in 직접 측정 stays."""
    return Scale.make('수동 스케일바', [tuple(map(float, p)) for p in points], value, unit,
                      picture.scale.ratio if picture.scale else 1)


def scale_doubts(picture: Picture, scale, other: Picture | None = None):
    """Reasons to ask before a typed scale is used (a wrong unit makes every value 1000 times off)."""
    out = []
    read, hfw = picture.read_scale, (picture.footer or {}).get('hfw_nm')
    if read and abs(scale.x_nm / read.x_nm - 1) > SCALE_APART:
        out.append(f'프로그램이 읽어 둔 축척은 1 px = {fmt(read.x_nm, "nm")}인데 입력한 값은 1 px = {fmt(scale.x_nm, "nm")}입니다.')
    if hfw and abs(scale.x_nm * picture.image.width / hfw - 1) > SCALE_APART:
        out.append(f'사진에 적힌 전체 폭(HFW)은 {fmt(hfw, "nm")}인데 입력한 값으로는 '
                   f'{fmt(scale.x_nm * picture.image.width, "nm")}가 됩니다.')
    if other is not None and other.scale:
        times = max(scale.x_nm / other.scale.x_nm, other.scale.x_nm / scale.x_nm)
        if times > RATIO_LIMIT:
            out.append(f'두 사진의 축척이 {times:,.0f}배 다릅니다. 같은 곳을 찍은 사진이면 단위(nm·µm·mm)를 확인하세요.')
    return out


# --------------------------------------------------------------------------- alignment
def _gray(image, size=None):
    gray = image.convert('L')
    if size:
        gray = gray.resize(size, Image.Resampling.BILINEAR)
    array = np.asarray(gray, dtype=np.float32)
    return array[: max(8, int(array.shape[0] * (1 - FOOTER)))]


def ratio_of(a: Picture, b: Picture):
    if a.scale and b.scale:
        return b.scale.x_nm / a.scale.x_nm
    return 1.0


def auto_align(a: Picture, b: Picture, ratio=None):
    """Offset (dx, dy) in A pixels so that A = ratio·B + offset, and a 0..1 match score."""
    import cv2
    ratio = ratio_of(a, b) if ratio is None else ratio
    # phase correlation on at most 1600 px of A; B, enlarged by a (possibly mistyped) scale, never over 6400 px
    work = min(1.0, 1600 / max(a.image.size), 6400 / (max(b.image.size) * ratio))
    asize = (max(8, round(a.image.width * work)), max(8, round(a.image.height * work)))
    bsize = (max(8, round(b.image.width * ratio * work)), max(8, round(b.image.height * ratio * work)))
    ga, gb = _gray(a.image, asize), _gray(b.image, bsize)
    h, w = max(ga.shape[0], gb.shape[0]), max(ga.shape[1], gb.shape[1])
    pa = np.zeros((h, w), np.float32)
    pb = np.zeros((h, w), np.float32)
    pa[:ga.shape[0], :ga.shape[1]] = ga - ga.mean()
    pb[:gb.shape[0], :gb.shape[1]] = gb - gb.mean()
    window = cv2.createHanningWindow((w, h), cv2.CV_32F)
    (sx, sy), score = cv2.phaseCorrelate(pa, pb, window)
    # pb is pa moved by (sx, sy): a feature at A x sits at B·ratio x + sx, so A = ratio·B − shift.
    return (-sx / work, -sy / work), float(score)


def warp_b(a: Picture, b: Picture, ratio, offset):
    """B drawn on A's pixel grid, and where B covers A (mask 255)."""
    k = 1.0 / ratio
    data = (k, 0, -offset[0] * k, 0, k, -offset[1] * k)   # B = (A − offset) / ratio
    aligned = b.image.transform(a.image.size, Image.Transform.AFFINE, data, Image.Resampling.BILINEAR,
                                fillcolor=(0, 0, 0))
    mask = Image.new('L', b.image.size, 255).transform(a.image.size, Image.Transform.AFFINE, data,
                                                       Image.Resampling.NEAREST, fillcolor=0)
    return aligned, mask


def difference(a_image, aligned, mask, threshold):
    """Pixels whose brightness differs by more than `threshold` (0–255) where both images exist,
    left out the footer; and their share of the compared area in %."""
    ga = np.asarray(a_image.convert('L'), dtype=np.int16)
    gb = np.asarray(aligned.convert('L'), dtype=np.int16)
    import cv2
    # Where both images really exist: B's edge row, blended with the black fill by the resampling, is left out too
    m = cv2.erode((np.asarray(mask) > 0).astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    m[int(m.shape[0] * (1 - FOOTER)):] = False
    # A light blur keeps noise and one-pixel misalignment from counting as a difference — over the compared pixels
    # only (Dot 단계 7 검토: blurring first let the black outside B spread a false difference into the edge; the
    # same picture moved 20 px read 0.3 %). Normalised: each pixel is the mean difference of its compared neighbours.
    weight = m.astype(np.float32)
    raw = np.abs(ga - gb).astype(np.float32) * weight
    total = cv2.GaussianBlur(weight, (5, 5), 0)
    diff = cv2.GaussianBlur(raw, (5, 5), 0) / np.maximum(total, 1e-6)
    changed = (diff > threshold) & m
    area = int(m.sum())
    return changed, (changed.sum() / area * 100 if area else None)


# --------------------------------------------------------------------------- measurements
@dataclass
class PairRow:
    """One measured feature on A and on B.  Each side keeps its own direction and kind of
    measurement; values are compared only when direction, unit and kind agree (or the user
    confirmed that two differently named measurements are the same feature)."""
    axis: str = AXES[2]            # direction on A
    a: list | None = None          # two points in A pixels
    b: list | None = None          # two points in B pixels
    source: str = '이 화면'
    axis_b: str | None = None      # direction on B (None: same as A)
    kind_a: str = DISTANCE         # kind of measurement as saved (CD, Depth, ...)
    kind_b: str | None = None      # None: same as A
    confirmed: bool = False        # user confirmed the pair although the kinds differ
    match: str = 'user'            # 'user': paired by the user · 'position': same place after alignment · '': not paired
    pair_note: str = ''            # why a measurement was left without a partner
    auto: bool = False             # paired (or left alone) by place from 직접 측정 기록: redone when the alignment changes
    src_a: tuple | None = None     # which saved measurement the A side is (image side, record, row, kind, direction)
    src_b: tuple | None = None

    @property
    def axis_a(self):
        return self.axis

    @property
    def b_axis(self):
        return self.axis_b or self.axis

    @property
    def b_kind(self):
        return self.kind_b or self.kind_a

    @property
    def needs_confirmation(self):
        if self.a is None or self.b is None:
            return False
        return not self.match or (self.kind_a != self.b_kind and not self.confirmed)


def short_kind(kind):
    return (kind or '').split(' ·')[0]


def line_value(points, axis, scale):
    if not points:
        return None
    if scale:
        return measure(DISTANCE, axis, points, scale)[0]
    (p, q), = segments(DISTANCE, axis, points)
    return math.hypot(q[0] - p[0], q[1] - p[1])


def compare_row(row: PairRow, a: Picture, b: Picture):
    """Both values (each with its own direction and scale) and, only when the two are
    really the same kind of quantity, the difference B − A; otherwise the reason."""
    va = line_value(row.a, row.axis_a, a.scale)
    vb = line_value(row.b, row.b_axis, b.scale)
    diff = pct = None
    reason = ''
    if va is None and vb is None:
        reason = '측정 없음'
    elif va is None:
        reason = row.pair_note or '정상 A 측정이 없어 비교할 수 없음'
    elif vb is None:
        reason = row.pair_note or '불량 B 측정이 없어 비교할 수 없음'
    elif not row.match:
        reason = '짝 확인 필요: 같은 위치인지 확인되지 않음'
    elif row.needs_confirmation:
        reason = f'측정 종류가 달라(A {short_kind(row.kind_a)} · B {short_kind(row.b_kind)}) 같은 부분인지 확인 필요'
    elif row.axis_a != row.b_axis:
        reason = f'측정 방향이 달라 비교할 수 없음 (A {row.axis_a} · B {row.b_axis})'
    elif a.unit != b.unit:
        reason = f'단위가 달라 비교할 수 없음 (A {a.unit} · B {b.unit}: 축척이 없는 쪽을 확인하세요)'
    else:
        diff = vb - va
        if abs(diff) <= 1e-9 * max(abs(va), abs(vb), 1.0):
            diff = 0.0      # float residue of the scale/alignment arithmetic (e.g. +7.1e-15 on Windows) is no difference
        pct = diff / va * 100 if va else None
    return dict(a_value=va, b_value=vb, unit_a=a.unit, unit_b=b.unit, axis_a=row.axis_a, axis_b=row.b_axis,
                kind_a=row.kind_a, kind_b=row.b_kind, difference=diff, percent=pct,
                comparable=diff is not None, reason=reason, match=row.match if row.a and row.b else '')


def row_values(row: PairRow, a: Picture, b: Picture):
    r = compare_row(row, a, b)
    return r['a_value'], r['b_value'], r['difference'], r['percent']


def axis_text(axis_a, axis_b):
    return axis_a if axis_a == axis_b else f'A {axis_a} · B {axis_b}'


def fmt(value, unit):
    if value is None:
        return '-'
    # the unit follows the number as it is shown: 999.9999999999989 (a clicked point's rounding) is 1 µm, not 1000 nm
    if unit == 'nm' and float(f'{abs(value):.4g}') >= 1000:
        return f'{value / 1000:.4g} µm'
    return f'{value:.4g} {unit}'


def fmt_difference(value, unit):
    """B − A with its sign and unit: the values beside it switch to µm at 1000 nm, so a bare number would mislead."""
    if value is None:
        return '-'
    return ('+' if value >= 0 else '') + fmt(value, unit)


MATCH_LABEL = {'position': '같은 위치(자동)', 'user': '직접 지정', '': ''}
NO_B = '짝 없음: 같은 위치의 불량 B 측정을 찾지 못함 (‘두 행 짝짓기’로 직접 지정 가능)'
NO_A = '짝 없음: 같은 위치의 정상 A 측정을 찾지 못함 (‘두 행 짝짓기’로 직접 지정 가능)'


def _middle(points):
    (x1, y1), (x2, y2) = points
    return (x1 + x2) / 2, (y1 + y2) / 2


def line_key(points):
    return tuple(tuple(round(float(v), 3) for v in p) for p in points) if points else None


def taken_lines(rows):
    """The saved measurements the user already placed (paired by hand, confirmed or unpaired), each
    named by its image side, record, row, kind and direction — not by its points: two different
    measurements (가로 and 세로) can share the same points."""
    mine = [r for r in rows if not r.auto]
    return {r.src_a for r in mine if r.a and r.src_a}, {r.src_b for r in mine if r.b and r.src_b}


def rows_from_records(records, a: Picture, b: Picture, ratio=1.0, offset=(0.0, 0.0), taken=(set(), set())):
    """Lines saved in 직접 측정 for these two images.  A and B lines are paired only when they lie at
    the same place once B is put on A (A = ratio·B + offset) and nothing else is near: the order number
    alone is never enough, because a line can be missing or measured in another order.  Anything
    unclear is left unpaired for the user to pair (or not)."""
    def lines(picture, name):
        found = records.get((picture.digest, 1, picture.image.size), [])
        if not found:
            return []
        out, seen = [], {}
        for r in found[0].rows:
            if len(r['points']) == 2:
                # the measurement itself (kind, direction, points), not its place in the list: the record can
                # be listed in another order.  Identical repeats are told apart by their count.
                what = (r.get('mode') or DISTANCE, r.get('axis') or '', line_key(r['points']))
                seen[what] = seen.get(what, 0) + 1
                src = (name, picture.digest, str(r['id']) if r.get('id') is not None else seen[what]) + what
                out.append(dict(r, _src=src))
        return out
    # a measurement the user already placed is not brought back a second time (that one only)
    la = [r for r in lines(a, 'a') if r['_src'] not in taken[0]]
    lb = [r for r in lines(b, 'b') if r['_src'] not in taken[1]]
    return pair_lines(la, lb, a, ratio, offset)


def pair_lines(la, lb, a: Picture, ratio=1.0, offset=(0.0, 0.0), source='직접 측정 기록'):
    """A lines and B lines (dicts with points, axis, mode) paired by place for this alignment."""
    tol = max(12.0, 0.03 * math.hypot(*a.image.size))   # A pixels
    def to_a(p):
        return ratio * p[0] + offset[0], ratio * p[1] + offset[1]
    near = {}
    for i, ra in enumerate(la):
        ma = _middle(ra['points'])
        for j, rb in enumerate(lb):
            mb = to_a(_middle(rb['points']))
            if math.hypot(ma[0] - mb[0], ma[1] - mb[1]) <= tol:
                near.setdefault(('a', i), []).append(j)
                near.setdefault(('b', j), []).append(i)
    def kind(r):
        return r.get('mode') or DISTANCE
    pair_of, note_a, note_b = {}, {}, {}
    for i, ra in enumerate(la):
        js = near.get(('a', i), [])
        if not js:
            note_a[i] = NO_B
        elif len(js) > 1 or len(near[('b', js[0])]) > 1:
            note_a[i] = '짝 확인 필요: 같은 위치에 후보가 여러 개 (‘두 행 짝짓기’로 지정)'
        elif kind(ra) != kind(lb[js[0]]):
            note_a[i] = (f'짝 확인 필요: 같은 위치에 종류가 다른 측정 (A {short_kind(kind(ra))} · '
                         f'B {short_kind(kind(lb[js[0]]))})')
        else:
            pair_of[i] = js[0]
    paired_b = set(pair_of.values())
    for j in range(len(lb)):
        if j not in paired_b:
            others = near.get(('b', j), [])
            note_b[j] = NO_A if not others else note_a.get(others[0], '짝 확인 필요').replace('불량 B', '정상 A')
    out = []
    for i, ra in enumerate(la):
        rb = lb[pair_of[i]] if i in pair_of else None
        out.append(PairRow(axis=ra.get('axis') or AXES[2], a=ra['points'], b=rb['points'] if rb else None,
                           source=source, axis_b=(rb.get('axis') or AXES[2]) if rb else None,
                           kind_a=kind(ra), kind_b=kind(rb) if rb else None,
                           match='position' if rb else '', pair_note='' if rb else note_a[i], auto=True,
                           src_a=ra.get('_src'), src_b=rb.get('_src') if rb else None))
    for j, rb in enumerate(lb):
        if j not in paired_b:
            out.append(PairRow(axis=rb.get('axis') or AXES[2], a=None, b=rb['points'], source=source,
                               axis_b=rb.get('axis') or AXES[2], kind_a=kind(rb), kind_b=kind(rb),
                               match='', pair_note=note_b[j], auto=True, src_b=rb.get('_src')))
    return out


def repair(rows, a: Picture, b: Picture, ratio, offset):
    """After the alignment (offset, ratio) changed: pair the place-paired rows again for the current
    alignment.  Rows the user paired or unpaired are left exactly as they are; the new automatic rows
    take the place of the first old one."""
    auto = [r for r in rows if r.auto]
    if not auto:
        return rows
    la = [dict(points=r.a, axis=r.axis_a, mode=r.kind_a, _src=r.src_a) for r in auto if r.a is not None]
    lb = [dict(points=r.b, axis=r.b_axis, mode=r.b_kind, _src=r.src_b) for r in auto if r.b is not None]
    fresh = pair_lines(la, lb, a, ratio, offset, auto[0].source)
    out, placed = [], False
    for r in rows:
        if not r.auto:
            out.append(r)
        elif not placed:
            out.extend(fresh)
            placed = True
    return out


def side(row: PairRow, name):
    """(points, direction, kind) of one side of a row."""
    if name == 'a':
        return row.a, row.axis_a, row.kind_a
    return row.b, row.b_axis, row.b_kind


def single(name, points, axis, kind, source, note, src=None):
    if name == 'a':
        return PairRow(axis=axis, a=points, source=source, kind_a=kind, match='', pair_note=note, src_a=src)
    return PairRow(axis=axis, b=points, source=source, axis_b=axis, kind_a=kind, kind_b=kind, match='', pair_note=note,
                   src_b=src)


def join(rows, first, second):
    """The user pairs A of one row with B of another (or confirms one row's own pair when first == second).
    Sides left over keep their own rows.  Direction, unit and kind are still checked by compare_row."""
    one, two = rows[first], rows[second]
    if first == second:
        if one.a is None or one.b is None:
            raise ValueError('A와 B 측정이 모두 있는 행이거나, A가 있는 행과 B가 있는 행 두 개를 고르세요.')
        one.match, one.confirmed, one.pair_note, one.auto = 'user', True, '', False
        return rows
    if one.a is not None and two.b is not None:
        ra, rb = one, two
    elif two.a is not None and one.b is not None:
        ra, rb = two, one
    else:
        raise ValueError('한 행에는 정상 A 측정, 다른 행에는 불량 B 측정이 있어야 짝지을 수 있습니다.')
    pa, axa, ka = side(ra, 'a')
    pb, axb, kb = side(rb, 'b')
    new = PairRow(axis=axa, a=pa, b=pb, source=ra.source, axis_b=axb, kind_a=ka, kind_b=kb,
                  confirmed=True, match='user', src_a=ra.src_a, src_b=rb.src_b)
    left = []
    if ra.b is not None:
        left.append(single('b', *side(ra, 'b'), ra.source, NO_A, ra.src_b))
    if rb.a is not None:
        left.append(single('a', *side(rb, 'a'), rb.source, NO_B, rb.src_a))
    out = []
    for n, r in enumerate(rows):
        if r is ra:
            out.append(new)
        elif r is not rb:
            out.append(r)
    return out + left


def split(rows, index):
    """Undo a pair: A and B become separate rows without a partner."""
    row = rows[index]
    if row.a is None or row.b is None:
        return rows
    a_row = single('a', *side(row, 'a'), row.source, '짝 풀림: 비교하려면 B 측정과 짝지으세요', row.src_a)
    b_row = single('b', *side(row, 'b'), row.source, '짝 풀림: 비교하려면 A 측정과 짝지으세요', row.src_b)
    return rows[:index] + [a_row, b_row] + rows[index + 1:]


# --------------------------------------------------------------------------- pictures to save
def draw_lines(image, lines, color, to_image=lambda p: p):
    out = image.convert('RGB').copy()
    draw = ImageDraw.Draw(out)
    pen = max(1, round(min(out.size) / 400))
    font = ImageFont.load_default(size=max(12, pen * 9))
    for number, axis, points, label in lines:
        if not points:
            continue
        (p, q), = segments(DISTANCE, axis, [to_image(points[0]), to_image(points[1])])
        draw.line([p, q], fill=color, width=pen)
        for x, y in (p, q):
            draw.ellipse((x - 2 * pen, y - 2 * pen, x + 2 * pen, y + 2 * pen), outline=color, width=pen)
        text = f'{number}  {label}'.replace('µm', 'um')
        box = draw.textbbox((0, 0), text, font=font)
        tx = max(0, min(q[0] + 4, out.width - box[2] - 6))
        ty = max(0, min(q[1] + 4, out.height - box[3] - 5))
        draw.rectangle((tx, ty, tx + box[2] + 4, ty + box[3] + 3), fill='#15150c')
        draw.text((tx + 2, ty + 1), text, fill='white', font=font)
    return out


KOREAN_FONTS = ('malgun.ttf', 'C:/Windows/Fonts/malgun.ttf', 'NanumGothic.ttf',
                '/usr/share/fonts/truetype/nanum/NanumGothic.ttf',
                '/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc',
                '/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc',
                '/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc',
                '/System/Library/Fonts/AppleSDGothicNeo.ttc')


def korean_font_path():
    for name in KOREAN_FONTS:
        try:
            ImageFont.truetype(name, 12)
            return name
        except OSError:
            continue
    return None


def label_font(size):
    """A font that draws Korean (피클 단계 6 메모: the built-in font drew the labels of 나란히.png as boxes)."""
    path = korean_font_path()
    if path:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            pass
    return ImageFont.load_default(size=size)


def side_by_side(left, right, titles):
    height = max(left.height, right.height)
    gap = max(8, left.width // 100)
    band = max(28, height // 25)
    out = Image.new('RGB', (left.width + right.width + gap, height + band), 'white')
    out.paste(left, (0, band))
    out.paste(right, (left.width + gap, band))
    draw = ImageDraw.Draw(out)
    font = label_font(max(14, band * 2 // 3))
    draw.text((4, 2), titles[0], fill='#19796b', font=font)
    draw.text((left.width + gap + 4, 2), titles[1], fill='#c0532f', font=font)
    return out


def highlight(a_image, changed):
    base = np.asarray(a_image.convert('L').convert('RGB'), dtype=np.float32) * 0.75
    base[changed] = base[changed] * 0.3 + np.array([230, 40, 40]) * 0.7
    return Image.fromarray(base.astype(np.uint8))


# ------------------------------------------------------------------ 다르게 보이는 영역 (도구 재편 단계 7, 시안 6절)
# ‘차이가 있다’는 판정이 아니라 두 장을 겹쳤을 때 밝기가 다르게 보이는 곳을 보여 줄 뿐이다. 면적률은 정렬에 따라 달라진다.
REGION_NOTE = '다르게 보이는 영역 표시입니다 — 차이 판정이 아닙니다'
ALIGN_CAUTION = '정렬 상태에 따라 면적률이 달라질 수 있습니다'
CAPTURE_RECORD = '차이영역캡처.json'
CAPTURE_IMAGE = '차이영역_캡처.png'
DEFAULT_SENSITIVITY = 70          # 밝기 차이 기준 30(%) — ‘차이 강조’ 보기의 기본값과 같음


def sensitivity_threshold(sensitivity):
    """민감도 0~100 → 밝기 차이 기준 0~255 (민감도가 높을수록 옅은 차이도 잡음)."""
    return (100 - float(sensitivity)) * 2.55


@dataclass
class Region:
    changed: object               # bool array on A's grid
    percent: float | None         # share of the compared area (both images, footer left out)
    outline: Image.Image          # L image, 255 on the edge of each region
    threshold: float
    sensitivity: float


def region_outline(changed, size):
    """The edge of each region (not its inside), as an L image the size of A."""
    import cv2
    mask = np.asarray(changed, dtype=np.uint8) * 255
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    out = np.zeros(mask.shape, np.uint8)
    width = max(1, round(max(size) / 400))
    cv2.drawContours(out, contours, -1, 255, width)
    return Image.fromarray(out, 'L')


def region(a: Picture, b: Picture, ratio, offset, sensitivity):
    aligned, mask = warp_b(a, b, ratio, offset)
    threshold = sensitivity_threshold(sensitivity)
    changed, percent = difference(a.image, aligned, mask, threshold)
    return Region(changed, percent, region_outline(changed, a.image.size), threshold, sensitivity)


def region_caption(percent, sensitivity):
    area = '면적 계산 불가 (겹친 부분 없음)' if percent is None else f'{percent:.1f}%'
    return f'다르게 보이는 영역 {area} · 민감도 {round(float(sensitivity))}'


def outlined(base, outline, color=(230, 40, 40)):
    """`base` (RGB) with the region edges drawn in `color`."""
    picture = base.convert('RGB').copy()
    picture.paste(Image.new('RGB', picture.size, color), mask=outline)
    return picture


def save_capture(project, a: Picture, b: Picture, ratio, offset, sensitivity, roles=None, note=''):
    """[캡처 저장]: A 위에 다르게 보이는 영역의 윤곽 + 아래 설명 띠(파일·역할·면적률·민감도·주의 문구) PNG와 기록 JSON.
    1페이지 요약의 대표 이미지가 된다 (suite.case_results.one_page_extras)."""
    model = role_model(roles)
    for picture in (a, b):
        with picture.path.open('rb') as f:
            if hashlib.file_digest(f, 'sha256').hexdigest() != picture.digest:
                raise ValueError(f'{picture.path.name} 원본이 바뀌었습니다. 다시 선택하세요.')
    r = region(a, b, ratio, offset, sensitivity)
    shot = outlined(a.image, r.outline)
    lines = [f"{model['a_label']} · {a.path.name}  /  {model['b_label']} · {b.path.name}",
             region_caption(r.percent, sensitivity) + f' · {REGION_NOTE}',
             ALIGN_CAUTION]
    size = max(14, shot.width // 60)
    font = label_font(size)
    band = (size + 8) * len(lines) + 8
    out = Image.new('RGB', (shot.width, shot.height + band), 'white')
    out.paste(shot, (0, 0))
    draw = ImageDraw.Draw(out)
    for k, text in enumerate(lines):
        draw.text((8, shot.height + 6 + k * (size + 8)), text, fill='#C0392B' if k == 1 else '#333333', font=font)
    root = project.output_dir('comparison')
    ident = uuid.uuid4().hex
    target = check_output(root / (datetime.now().strftime('%Y%m%d_%H%M%S') + '_차이영역_' + ident[:6]), [a.path, b.path], project)
    temp = root / ('.' + ident)
    temp.mkdir(parents=True)
    try:
        out.save(temp / CAPTURE_IMAGE)
        record = dict(schema=1, kind='region_capture', case_id=project.id,
                      created=datetime.now().isoformat(timespec='seconds'),
                      a=dict(file=a.path.name, path=str(a.path), sha256=a.digest),
                      b=dict(file=b.path.name, path=str(b.path), sha256=b.digest),
                      alignment=dict(ratio=ratio, offset_px=list(offset), definition='A = ratio·B + offset'),
                      sensitivity=round(float(sensitivity)), threshold=r.threshold, changed_percent=r.percent,
                      definition='두 장을 겹쳤을 때 밝기 차이가 기준보다 큰 면적(하단 정보 영역 제외)',
                      note_region=REGION_NOTE, caution=ALIGN_CAUTION, note=note,
                      roles=dict(model, source='사용자가 정한 정상·불량'))
        (temp / CAPTURE_RECORD).write_text(json.dumps(record, ensure_ascii=False, indent=2, allow_nan=False), 'utf-8')
        temp.rename(target)
    finally:
        if temp.exists():
            shutil.rmtree(temp)
    return target, r


ROLE_PART = {'normal': '정상부', 'defect': '불량부'}
ROLE_WORD = {'normal': '정상', 'defect': '불량'}


def role_model(roles):
    """The one description of what A and B are, used by the screen, the CSV, the JSON record, the case Excel and the
    slides.  roles: {'a': 'normal'|'defect'|None, 'b': …} — each image's real role (what the user said: the [정상]/[불량] buttons or earlier lists);
    None = not known.  Only A normal and B defect make a normal-vs-defect comparison ('불량 B − 정상 A');
    anything else is the neutral 'B − A', with each image named by its real role."""
    roles = roles or {}
    a, b = roles.get('a'), roles.get('b')
    confirmed = a == 'normal' and b == 'defect'

    def label(slot, role):
        return f'{ROLE_WORD[role]} {slot}' if role in ROLE_WORD else f'{slot} (역할 미확인)'
    return dict(a=a, b=b, confirmed=confirmed,
                a_role=ROLE_PART.get(a, '역할 미확인'), b_role=ROLE_PART.get(b, '역할 미확인'),
                a_label=label('A', a), b_label=label('B', b),
                difference='불량 B − 정상 A' if confirmed else 'B − A',
                title='같은 위치 정상·불량 두 장 비교' if confirmed else '같은 위치 두 장 비교 (정상·불량 역할 미확인)'
                if not (a in ROLE_WORD and b in ROLE_WORD) else '같은 위치 두 장 비교')


def save_pair(project, a: Picture, b: Picture, ratio, offset, rows, threshold, note, roles=None):
    """roles: {'a': 'normal'|'defect'|None, 'b': …} — each image's real role (see role_model); without it both are
    written as not known (the A/B slots alone never make an image normal or defective)."""
    model = role_model(roles)
    rows = repair(rows, a, b, ratio, offset)      # never save a place-pairing made for an older alignment
    for picture in (a, b):
        with picture.path.open('rb') as f:
            if hashlib.file_digest(f, 'sha256').hexdigest() != picture.digest:
                raise ValueError(f'{picture.path.name} 원본이 바뀌었습니다. 다시 선택하세요.')
    aligned, mask = warp_b(a, b, ratio, offset)
    changed, percent = difference(a.image, aligned, mask, threshold)
    table = []
    for n, row in enumerate(rows, 1):
        r = compare_row(row, a, b)
        table.append(dict(number=n, axis=axis_text(r['axis_a'], r['axis_b']), source=row.source,
                          a_points=row.a, b_points=row.b, confirmed=row.confirmed, **r))
    root = project.output_dir('comparison')
    ident = uuid.uuid4().hex
    target = check_output(root / (datetime.now().strftime('%Y%m%d_%H%M%S') + '_겹쳐_' + ident[:6]), [a.path, b.path], project)
    temp = root / ('.' + ident)
    temp.mkdir(parents=True)
    try:
        a_lines = [(t['number'], t['axis_a'], t['a_points'], fmt(t['a_value'], a.unit)) for t in table]
        b_lines = [(t['number'], t['axis_b'], t['b_points'], fmt(t['b_value'], b.unit)) for t in table]
        left = draw_lines(a.image, a_lines, '#25e4cf')
        right = draw_lines(b.image, b_lines, '#ff9f5a')
        side_by_side(left, right, (f"{model['a_label']} · {a.path.name}",
                                   f"{model['b_label']} · {b.path.name}")).save(temp / '나란히.png')
        Image.blend(a.image.convert('RGB'), Image.composite(aligned, a.image.convert('RGB'), mask), 0.5).save(temp / '겹쳐보기.png')
        highlight(a.image, changed).save(temp / '차이_강조.png')
        with (temp / '측정값_비교.csv').open('w', newline='', encoding='utf-8-sig') as f:
            w = csv.writer(f)
            w.writerow(['번호', 'A 방향', 'A 종류', model['a_label'], 'A 단위', 'B 방향', 'B 종류', model['b_label'],
                        'B 단위', '차이(B−A)', '변화율(%)', '비교 불가 사유', '출처', '짝', 'A 이미지 (역할)', 'B 이미지 (역할)'])
            images = (f"{a.path.name} ({model['a_role']})", f"{b.path.name} ({model['b_role']})")
            for t in table:
                w.writerow([t['number'], t['axis_a'], short_kind(t['kind_a']), '' if t['a_value'] is None else t['a_value'],
                            t['unit_a'], t['axis_b'], short_kind(t['kind_b']), '' if t['b_value'] is None else t['b_value'],
                            t['unit_b'], '' if t['difference'] is None else t['difference'],
                            '' if t['percent'] is None else t['percent'], t['reason'], t['source'],
                            MATCH_LABEL.get(t['match'], ''), *images])
        record = dict(schema=1, kind='overlay', case_id=project.id, created=datetime.now().isoformat(timespec='seconds'),
                      a=dict(file=a.path.name, path=str(a.path), sha256=a.digest, size_px=list(a.image.size),
                             scale_nm_px=a.scale.x_nm if a.scale else None, scale_source=a.scale_source,
                             scale=a.scale.record() if a.scale else None),
                      b=dict(file=b.path.name, path=str(b.path), sha256=b.digest, size_px=list(b.image.size),
                             scale_nm_px=b.scale.x_nm if b.scale else None, scale_source=b.scale_source,
                             scale=b.scale.record() if b.scale else None),
                      alignment=dict(ratio=ratio, offset_px=list(offset), definition='A = ratio·B + offset'),
                      difference=dict(threshold=threshold, changed_percent=percent,
                                      definition='밝기 차이가 기준보다 큰 면적(하단 정보 영역 제외)'),
                      measurements=table, note=note, difference_definition=model['difference'],
                      roles=dict(model, source='사용자가 정한 정상·불량 ([정상]/[불량] 버튼 또는 이전 정상부·불량부 목록)'))
        (temp / RECORD).write_text(json.dumps(record, ensure_ascii=False, indent=2, allow_nan=False), 'utf-8')
        temp.rename(target)
    finally:
        if temp.exists():
            shutil.rmtree(temp)
    return target, percent, table
