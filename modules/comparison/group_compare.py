"""Normal vs defect comparison over many images with printed measurement values.

1. Every image is read by the offline measurement OCR (same engine as ‘측정값 자동 읽기’).
2. Values are put in order by their position in the picture: a reference image fixes the
   order (1, 2, 3 …) and the other images are matched to it, so value n is the same measured
   region (CD, Depth, angle …) in every image.
3. For each ordered item the normal and defect values are compared (mean, spread, Welch t-test)
   and one conclusion is written, most important difference first.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import shutil
import sys
import uuid
from datetime import datetime
from pathlib import Path
try:
    from suite.safe_output import check_output
except ImportError:  # the tool started on its own
    import sys as _sys
    _sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from suite.safe_output import check_output

SIDES = ('normal', 'defect')
SIDE_LABEL = {'normal': '정상부', 'defect': '불량부'}
ALPHA = 0.05
STATE_FILE = '.여러장비교_작업.json'
RECORD = '그룹비교기록.json'
LEVEL_LABEL = {'diff': '차이 있음', 'unclear': '차이 확인 못함', 'hold': '판단 보류', 'na': '비교 불가'}
MIN_N = 3          # values per side needed before a test is run
N_NOTE = ('n은 비교에 쓴 값(이미지)의 개수입니다. 같은 시료·같은 위치를 여러 장 찍은 값이면 서로 독립된 표본이 아니므로 '
          'p값이 실제보다 작게 나올 수 있습니다.')

_ocr = None


def ocr_module():
    """measurement_ocr_v2 from the sibling OCR tool (loaded once)."""
    global _ocr
    if _ocr is None:
        folder = str(Path(__file__).resolve().parents[1] / 'ocr')
        if folder not in sys.path:
            sys.path.insert(0, folder)
        import measurement_ocr_v2
        _ocr = measurement_ocr_v2
    return _ocr


def file_digest(path):
    with Path(path).open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def num(v, digits=3):
    if v is None or not isinstance(v, (int, float)) or not math.isfinite(v):
        return '-'
    if v != 0 and (abs(v) >= 1e5 or abs(v) < 1e-3):
        return f'{v:.3g}'
    text = f'{v:.{digits}f}'.rstrip('0').rstrip('.')
    return '0' if text in ('-0', '') else text


# --------------------------------------------------------------------------- reading
def scan(path, engine=None):
    """One image → {'width','height','detections':[...]} or {'error': text}."""
    o = ocr_module()
    engine = engine or o.RapidOCREngine()
    result = o.scan_image(o.ImageIdentity(Path(path), Path(path).stem, 1), engine)
    if result.error:
        return {'error': result.error}
    found = []
    for d in result.detections:
        value = d.numeric_value
        if value is None or not d.unit:
            continue
        found.append(dict(value=value, text=d.value_text, unit=o.normalize_unit(d.unit) or d.unit,
                          box=[d.box.x, d.box.y, d.box.w, d.box.h], name=d.point_name,
                          included=bool(d.included), review=bool(d.review_required), note=d.note))
    return {'width': result.image_width, 'height': result.image_height, 'detections': found}


def _results(entries):
    """ImageScanResult objects for the read images (for the OCR tool's position matching)."""
    o = ocr_module()
    out = []
    for i, e in enumerate(entries):
        if e.get('status') != 'read':
            continue
        r = o.ImageScanResult(path=Path(e['path']), sample_id=e['side'], image_index=i + 1,
                              image_width=e['width'], image_height=e['height'])
        for j, d in enumerate(e['detections']):
            if not d.get('included', True):
                continue
            x, y, w, h = d['box']
            r.detections.append(o.MeasurementDetection(
                detection_id=f'{i}-{j}', box=o.Box(x, y, w, h), image_width=e['width'], image_height=e['height'],
                order=j + 1, value_text=d['text'], unit=d['unit'], point_name=d.get('name', ''),
                review_required=d.get('review', False)))
        o.order_result_by_groups(r, o.derive_group_order(r.detections))
        out.append((i, r))
    return out


def reference_index(entries):
    """The image that fixes the order: a normal image with the most values (else any image)."""
    best = None
    for i, e in enumerate(entries):
        if e.get('status') != 'read':
            continue
        n = sum(1 for d in e['detections'] if d.get('included', True))
        key = (e['side'] == 'normal', n, -i)
        if n and (best is None or key > best[0]):
            best = (key, i)
    return None if best is None else best[1]


def align(entries, reference=None):
    """Ordered items and the value of each item in each image.

    Returns (items, values, reference) where items = [{'key','order','label','unit','group'}] and
    values[i] = {key: {'value', 'review', 'unit'}} for entry i."""
    o = ocr_module()
    pairs = _results(entries)
    if reference is None or not (0 <= reference < len(entries)) or entries[reference].get('status') != 'read':
        reference = reference_index(entries)
    values = [dict() for _ in entries]
    if reference is None:
        return [], values, None
    ref = next(r for i, r in pairs if i == reference)
    if not ref.included_detections:
        return [], values, None
    template = o.create_template_from_result(ref)
    columns = o.assign_export_columns([r for _, r in pairs], template)
    items = []
    for c in columns:
        group = c.group_key or o.measurement_group(c.expected_unit)
        items.append(dict(key=c.key, order=c.display_order, label=c.label, group=group,
                          unit='°' if group == 'angle' else 'nm' if group == 'length' else (c.expected_unit or '')))
    for i, r in pairs:
        for d in r.included_detections:
            if not d.column_key:
                continue
            value = d.numeric_value
            if value is None:
                continue
            unit = o.normalize_unit(d.unit)
            if unit == 'µm':
                value *= 1000.0  # lengths are compared in nm
            j = int(d.detection_id.split('-')[1])   # this reading in its image: the measurement's own identity
            values[i][d.column_key] = dict(value=value, review=d.review_required, unit=unit,
                                           box=[d.box.x, d.box.y, d.box.w, d.box.h], det=j,
                                           id=reading_id(entries[i], j))
    _follow_moved_layout(entries, items, values, reference)
    # Each item is named after a reading, not after its place in the order (T1, T2 change with the reference
    # image): the reference image's reading in it, else the first image's.  members: every reading it holds.
    order = [reference] + [i for i in range(len(entries)) if i != reference]
    for item in items:
        item['members'] = [values[i][item['key']]['id'] for i in range(len(entries)) if item['key'] in values[i]]
        item['id'] = next((values[i][item['key']]['id'] for i in order if item['key'] in values[i]), 'empty|' + item['key'])
    # The reference image's positions keep numbers 1..n; values seen only in other images follow.
    items.sort(key=lambda it: (not it['key'].startswith('T'), it['order']))
    for n, item in enumerate(items, 1):
        item['order'] = n
    # Fill a missing name from the OCR label: 길이 1 · 각도 1 rather than ‘높이’ for every length.
    counters = {}
    for item in items:
        counters[item['group']] = counters.get(item['group'], 0) + 1
        if not item['label'] or item['label'].startswith(('높이 ', '각도 ', '기타 ')):
            item['label'] = {'length': '길이', 'angle': '각도'}.get(item['group'], '값') + f" {counters[item['group']]}"
    return items, values, reference


MOVE_TOLERANCE = 0.05   # of the picture's width / height


def _centre(entry, cell):
    x, y, w, h = cell['box']
    return (x + w / 2) / max(entry.get('width') or 1, 1), (y + h / 2) / max(entry.get('height') or 1, 1)


def _kind(cell):
    return 'angle' if cell.get('unit') == '°' else 'length'


def _match(entry, cells, anchors, dx, dy):
    """Readings → reference anchors after moving the readings by (-dx, -dy): one to one, nearest first."""
    pairs = []
    for rk, cell in cells.items():
        cx, cy = _centre(entry, cell)
        for ak, (ax, ay, kind) in anchors.items():
            if kind != _kind(cell):
                continue
            d = math.hypot(cx - dx - ax, cy - dy - ay)
            if d <= MOVE_TOLERANCE:
                pairs.append((d, rk, ak))
    used_r, used_a, out, total = set(), set(), {}, 0.0
    for d, rk, ak in sorted(pairs):
        if rk in used_r or ak in used_a:
            continue
        used_r.add(rk); used_a.add(ak); out[rk] = ak; total += d
    return out, total


def _follow_moved_layout(entries, items, values, reference):
    """Dimension lines that all moved together (another field of view, a cropped capture) must not swap items.

    Matching by place alone would give a moved CD the Depth's place.  For each image the readings are matched to
    the reference image's readings after the shift that lines up most of them; when that differs from the
    matching by place, the readings follow the shift (their order is kept) and each moved reading asks for a
    check before it is used (review), since a changed layout is never taken on trust."""
    ref = entries[reference]
    anchors = {k: (*_centre(ref, c), _kind(c)) for k, c in values[reference].items()}
    if not anchors:
        return
    for i, e in enumerate(entries):
        if i == reference or not values[i]:
            continue
        cells = values[i]
        shifts = {(0.0, 0.0)}
        for cell in cells.values():
            cx, cy = _centre(e, cell)
            for ax, ay, kind in anchors.values():
                if kind == _kind(cell):
                    shifts.add((cx - ax, cy - ay))
        def score(shift):
            m, total = _match(e, cells, anchors, *shift)
            return (len(m), -total), m
        best = max(shifts, key=lambda sh: score(sh)[0])
        (n_best, _), moved = score(best)
        (n_still, _), _still = score((0.0, 0.0))
        if n_best <= n_still or not moved:
            continue
        current = {rk: rk for rk in cells if rk in anchors}
        if all(current.get(rk) == ak for rk, ak in moved.items()):
            continue
        new = {}
        for rk, ak in moved.items():
            new[ak] = dict(cells[rk], review=True, moved=True)
        for rk, cell in cells.items():
            if rk in moved:
                continue
            if rk not in new:
                new[rk] = cell
            else:   # its place went to a moved reading: it gets an item of its own, never dropped
                extra = f'M{i}-{rk}'
                new[extra] = dict(cell, review=True, moved=True)
                if not any(it['key'] == extra for it in items):
                    src = next((it for it in items if it['key'] == rk), {})
                    items.append(dict(key=extra, order=10 ** 6, label='', group=src.get('group', 'length'),
                                      unit=src.get('unit', cell.get('unit', ''))))
        values[i] = new
    used = {k for v in values for k in v}
    items[:] = [it for it in items if it['key'] in used]


# --------------------------------------------------------------------------- statistics
def describe(values):
    n = len(values)
    if not n:
        return dict(n=0, mean=None, sd=None, min=None, max=None)
    mean = sum(values) / n
    sd = math.sqrt(sum((v - mean) ** 2 for v in values) / (n - 1)) if n > 1 else None
    return dict(n=n, mean=mean, sd=sd, min=min(values), max=max(values))


def welch_p(a, b):
    from scipy import stats
    va = sum((v - sum(a) / len(a)) ** 2 for v in a) / (len(a) - 1) / len(a)
    vb = sum((v - sum(b) / len(b)) ** 2 for v in b) / (len(b) - 1) / len(b)
    if va + vb == 0:
        return None
    t = (sum(b) / len(b) - sum(a) / len(a)) / math.sqrt(va + vb)
    df = (va + vb) ** 2 / (va ** 2 / (len(a) - 1) + vb ** 2 / (len(b) - 1))
    return float(2 * stats.t.sf(abs(t), df))


def compare_item(name, unit, normal, defect, excluded=()):
    """One ordered item: the observed difference (always shown when both sides have values)
    kept apart from the verdict.  The verdict comes only from a test:
      diff    — Welch t-test p < 0.05
      unclear — tested, p ≥ 0.05: the data do not show a difference (never ‘the same’)
      hold    — too few values, or no valid test (e.g. both sides constant)
      na      — one side has no values"""
    a, b = describe(normal), describe(defect)
    out = dict(name=name, unit=unit, normal=a, defect=b, normal_values=list(normal), defect_values=list(defect),
               difference=None, percent=None, p=None, level='na', basis='', excluded=list(excluded))
    if not a['n'] or not b['n']:
        out['basis'] = ('정상부' if not a['n'] else '불량부') + ' 값이 없습니다.'
        return out
    diff = b['mean'] - a['mean']
    out['difference'] = diff
    out['percent'] = diff / a['mean'] * 100 if a['mean'] and unit != '°' else None
    counts = f"정상 n={a['n']} · 불량 n={b['n']}"
    if a['n'] < MIN_N or b['n'] < MIN_N:
        out['level'] = 'hold'
        out['basis'] = f'값이 부족해 검정하지 않음 ({counts}, 각 쪽 {MIN_N}개 이상 필요) · 관찰된 차이만 표시'
        return out
    p = welch_p(normal, defect)
    if p is None:
        out['level'] = 'hold'
        out['basis'] = f'양쪽 값이 모두 일정해 검정할 수 없음 ({counts}) · 관찰된 차이만 표시'
        return out
    out['p'] = p
    shown = 'p < 0.001' if p < 0.001 else f'p = {num(p, 3)}'
    if p < ALPHA:
        out['level'] = 'diff'
        out['basis'] = f'Welch t-검정 {shown} ({counts})'
    else:
        out['level'] = 'unclear'
        out['basis'] = f'Welch t-검정 {shown} ({counts}): 현재 데이터로는 차이를 확인하지 못함 (같다는 뜻은 아님)'
    return out


def change_text(r):
    """‘Depth 12.4% 큼’ style phrase of the observed change."""
    d = r['difference']
    if r['unit'] == '°':
        amount = f"{num(abs(d), 2)}°"
    elif r['percent'] is not None:
        amount = f"{num(abs(r['percent']), 1)}%"
    else:
        amount = f"{num(abs(d))} {r['unit']}"
    return f"{r['name']} {amount} {'큼' if d > 0 else '작음' if d < 0 else '같음'}"


def conclude(results, notes=()):
    """Headline + one line per item, most important first (두괄식).  The same headline is used on
    the screen, in Excel and in the PPT."""
    def weight(r):
        return abs(r['difference'] or 0) if r['unit'] == '°' else abs(r['percent'] or 0)
    ranked = sorted([r for r in results if r['level'] != 'na'],
                    key=lambda r: (['diff', 'unclear', 'hold'].index(r['level']), -weight(r)))
    diffs = [r for r in ranked if r['level'] == 'diff']
    unclear = [r for r in ranked if r['level'] == 'unclear']
    held = [r for r in ranked if r['level'] == 'hold']
    compared = len(ranked)
    if not compared:
        headline = '정상부와 불량부에 같은 순번의 측정값이 없어 비교할 수 없습니다.'
        level = 'na'
    elif diffs:
        parts = [change_text(r) for r in diffs[:3]]
        headline = ('불량부는 정상부보다 ' + ', '.join(parts) + f" (Welch 검정 p < 0.05) — 차이가 확인된 항목: {diffs[0]['name']}"
                    + (f" · 검정한 {len(diffs) + len(unclear)}개 항목 중 {len(diffs)}개" if len(diffs) + len(unclear) > 1 else ''))
        if held:
            headline += f" · 판단 보류 {len(held)}개(검정 불가)"
        level = 'diff'
    elif unclear:
        headline = (f'현재 데이터로는 정상부와 불량부의 차이를 확인하지 못함 (검정한 {len(unclear)}개 항목, p ≥ 0.05). '
                    '같다는 결론은 아니며, 관찰된 차이: ' + ', '.join(change_text(r) for r in unclear[:2])
                    + (f" · 판단 보류 {len(held)}개(검정 불가)" if held else ''))
        level = 'unclear'
    else:
        why = ('양쪽 값이 일정해 검정할 수 없습니다' if all(r['normal']['n'] >= MIN_N and r['defect']['n'] >= MIN_N for r in held)
               else f'검정에 필요한 값이 부족합니다 (각 쪽 {MIN_N}개 이상 필요)')
        headline = f'판단 보류: {why}. 관찰된 차이: ' + ', '.join(change_text(r) for r in held[:2])
        level = 'hold'
    lines = []
    for r in sorted(results, key=lambda r: r['order']):
        a, b = r['normal'], r['defect']
        if r['level'] == 'na':
            lines.append(f"{r['order']}. {r['name']}: 비교 불가 · {r['basis']}")
            continue
        pct = f" ({r['percent']:+.1f}%)" if r['percent'] is not None else ''
        lines.append(f"{r['order']}. {r['name']}: 정상 {num(a['mean'], 2)} (n={a['n']}) → 불량 {num(b['mean'], 2)} (n={b['n']}) "
                     f"{r['unit']}, 관찰된 차이 {r['difference']:+.2f} {r['unit']}{pct} · {LEVEL_LABEL[r['level']]} · {r['basis']}")
    caveats = list(notes)
    if compared:
        caveats.append(N_NOTE)
    return dict(level=level, headline=headline, lines=lines, notes=caveats)


def excluded_text(x):
    return f"{SIDE_LABEL[x['side']]} {x['file']} · {num(x['value'])} ({x['reason']})"


def analyze(entries, items, values, names=None, edits=None):
    """Item statistics + conclusion from the aligned values (user corrections applied).
    A value the OCR flagged for review is left out until the user confirms or edits it."""
    names, edits = names or {}, edits or {}
    results, left_out = [], []
    for item in items:
        key = item['key']
        sides = {s: [] for s in SIDES}
        excluded = []
        for i, e in enumerate(entries):
            v, reason = usable_value(values, edits, i, item, e)
            if reason:
                excluded.append(dict(side=e['side'], file=Path(e['path']).name, value=v, reason=reason))
                continue
            if v is not None:
                sides[e['side']].append(v)
        r = compare_item(item_name(item, names), item['unit'], sides['normal'], sides['defect'], excluded)
        r.update(order=item['order'], key=key, id=item['id'])
        results.append(r)
        left_out += [f"{item['order']}. {r['name']}: {excluded_text(x)}" for x in excluded]
    notes = []
    if left_out:
        notes.append(f'확인되지 않은 판독값 {len(left_out)}개는 비교에서 뺐습니다 (값을 두 번 눌러 확인하거나 고치면 포함): '
                     + '; '.join(left_out[:6]) + (f' 외 {len(left_out) - 6}개 (전체 목록은 ‘항목별 비교’ 표·보고서 제외값 시트)'
                                                  if len(left_out) > 6 else ''))
    failed = [Path(e['path']).name for e in entries if e.get('status') == 'failed']
    if failed:
        notes.append(f'읽지 못한 이미지 {len(failed)}장: ' + ', '.join(failed[:3]))
    return results, conclude(results, notes)


def reading_id(entry, j):
    """One reading: the original (path and its version when read) and the reading's place in that image."""
    return f"{entry['path']}|{entry.get('sha256', '')}|d{j}"


def edit_key(entry, item, values, i):
    """Where a confirmation or correction is kept: the reading itself; for an empty cell, this image + this item."""
    cell = values[i].get(item['key']) if i < len(values) else None
    if cell and cell.get('id'):
        return cell['id']
    return f"{entry['path']}|{entry.get('sha256', '')}|empty|{item['id']}"


def set_edit(edits, entry, item, values, i, value):
    """value: a number, None (left out) or ... (back to the reading).  The item it was confirmed as is kept."""
    key = edit_key(entry, item, values, i)
    if value is ...:
        edits.pop(key, None)
    else:
        edits[key] = dict(value=value, item=item['id'])


def _edit(edits, entry, item, values, i):
    """(edit, state): state 'ok' when the confirmation was made for this same item; 'moved' when the reading now
    sits under another item (a new reference image, moved dimension lines): then it is not used, it asks again."""
    edit = edits.get(edit_key(entry, item, values, i))
    if not isinstance(edit, dict) or 'value' not in edit:
        return None, None          # nothing, or an old-style note (kept by order number): never applied
    if edit.get('item') == item['id'] or edit.get('item') in item.get('members', ()):
        return edit, 'ok'
    return edit, 'moved'


def is_edited(values, edits, i, item, entry):
    return _edit(edits, entry, item, values, i)[1] == 'ok'


def item_name(item, names):
    """A name the user gave follows the reading it was given for, not the order number."""
    names = names or {}
    if names.get(item.get('id')):
        return names[item['id']]
    return next((names[m] for m in item.get('members', ()) if names.get(m)), None) or item['label']


def account(entries, items, values, edits):
    """Every included reading of every read image, in exactly one place:
    '승인' (used in the comparison), '재확인' (waits for the user's look), '미매칭' (in no item).
    Returns {reading id: (state, item key or None)}."""
    out = {}
    for i, e in enumerate(entries):
        if e.get('status') != 'read':
            continue
        where = {cell.get('id'): key for key, cell in values[i].items() if cell.get('id')}
        for j, d in enumerate(e.get('detections') or []):
            if not d.get('included', True):
                continue
            rid = reading_id(e, j)
            if rid in out:
                raise ValueError(f'판독이 두 번 나옴: {rid}')
            key = where.get(rid)
            if key is None:
                out[rid] = ('미매칭', None)
                continue
            item = next((it for it in items if it['key'] == key), None)
            out[rid] = (('재확인' if item is None or needs_review(values, edits, i, item, e) else '승인'), key)
    return out


def needs_review(values, edits, i, item, entry):
    """OCR asked for a check (or a confirmation was made for another item) and the user has not confirmed it here."""
    cell = values[i].get(item['key']) if i < len(values) else None
    edit, state = _edit(edits, entry, item, values, i)
    if state == 'moved':
        return cell is not None
    return bool(cell and cell.get('review')) and state != 'ok'


def usable_value(values, edits, i, item, entry):
    """(value, reason it is left out or '')."""
    v = cell_value(values, edits, i, item, entry)
    if v is not None and needs_review(values, edits, i, item, entry):
        moved = _edit(edits, entry, item, values, i)[1] == 'moved'
        if moved:
            return v, '재확인 필요 (확인한 뒤 항목 배치가 바뀜)'
        if (values[i].get(item['key']) or {}).get('moved'):
            return v, '치수선 위치가 함께 이동 · 순서 확인 필요'
        return v, '판독 확인 전'
    return v, ''


def cell_value(values, edits, i, item, entry):
    edit, state = _edit(edits, entry, item, values, i)
    if state == 'ok':
        return edit['value']  # number or None (= excluded by the user)
    cell = values[i].get(item['key']) if i < len(values) else None
    return None if cell is None else cell['value']


# --------------------------------------------------------------------------- saving
def chart_png(results, path):
    from matplotlib import font_manager, rc_context
    from matplotlib.figure import Figure
    shown = [r for r in results if r['normal']['n'] or r['defect']['n']]
    if not shown:
        return None
    families = {f.name for f in font_manager.fontManager.ttflist}
    font = next((f for f in ('Malgun Gothic', 'Noto Sans CJK KR', 'NanumGothic') if f in families), 'DejaVu Sans')
    cols = min(4, len(shown))
    rows = math.ceil(len(shown) / cols)
    with rc_context({'font.family': font, 'font.size': 9, 'axes.unicode_minus': False}):
        fig = Figure(figsize=(3.0 * cols, 2.7 * rows), dpi=110, layout='constrained')
        axes = fig.subplots(rows, cols, squeeze=False)
        colors = {'normal': '#19796b', 'defect': '#d0603a'}
        for ax, r in zip(axes.flat, shown):
            for x, side in enumerate(SIDES):
                vals = r[side + '_values']
                if not vals:
                    continue
                spread = [x + (k - (len(vals) - 1) / 2) * min(0.05, 0.5 / max(len(vals), 1)) for k in range(len(vals))]
                ax.scatter(spread, vals, s=22, color=colors[side], alpha=.8, zorder=3)
                m = sum(vals) / len(vals)
                ax.hlines(m, x - .28, x + .28, color=colors[side], linewidth=2.2, zorder=4)
            ax.set_xticks([0, 1], ['정상부', '불량부'])
            ax.set_xlim(-.6, 1.6)
            tag = LEVEL_LABEL[r['level']]
            ax.set_title(f"{r['order']}. {r['name']} ({r['unit']}) · {tag}", fontsize=9,
                         color='#b3452a' if r['level'] == 'diff' else '#1d3340')
            ax.grid(axis='y', color='#e3e8ea', linewidth=.7)
            for s in ('top', 'right'):
                ax.spines[s].set_visible(False)
        for ax in list(axes.flat)[len(shown):]:
            ax.set_visible(False)
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter('ignore', UserWarning)  # a PC without a Korean font still saves the chart
            fig.savefig(path)
    return path


def write_workbook(path, entries, items, values, results, conclusion, names, edits, chart=None):
    import xlsxwriter
    book = xlsxwriter.Workbook(str(path))
    try:
        h1 = book.add_format({'bold': True, 'font_size': 14, 'font_color': '#16313f'})
        head = book.add_format({'bold': True, 'bg_color': '#E7F1EF', 'border': 1, 'text_wrap': True, 'valign': 'vcenter'})
        cell = book.add_format({'border': 1, 'valign': 'vcenter'})
        wrap = book.add_format({'text_wrap': True, 'valign': 'top'})
        number = book.add_format({'border': 1, 'num_format': '0.000'})
        red = book.add_format({'border': 1, 'bold': True, 'font_color': '#B3452A'})
        review = book.add_format({'border': 1, 'num_format': '0.000', 'bg_color': '#FFF2CC'})
        s = book.add_worksheet('결론')
        s.set_column(0, 0, 120)
        s.write(0, 0, '정상부 vs 불량부 측정값 비교 · 결론', h1)
        s.write(2, 0, conclusion['headline'], book.add_format({'bold': True, 'font_size': 12, 'text_wrap': True}))
        row = 4
        for line in conclusion['lines'] + [''] + conclusion['notes']:
            s.write(row, 0, line, wrap)
            row += 1
        if chart and Path(chart).is_file():
            s.insert_image(row + 1, 0, str(chart), {'x_scale': .8, 'y_scale': .8})
        t = book.add_worksheet('항목별 비교')
        heads = ['순번', '항목', '단위', '정상 n', '정상 평균', '정상 표준편차', '불량 n', '불량 평균', '불량 표준편차',
                 '관찰된 차이(불량−정상)', '변화율(%)', 'p값(Welch)', '판정', '근거', '비교에서 뺀 값']
        for c, h in enumerate(heads):
            t.write(0, c, h, head)
        t.set_column(0, 0, 6)
        t.set_column(1, 1, 16)
        t.set_column(2, 11, 11)
        t.set_column(12, 12, 14)
        t.set_column(13, 14, 50)
        for r_i, r in enumerate(sorted(results, key=lambda r: r['order']), 1):
            t.write_number(r_i, 0, r['order'], cell)
            t.write(r_i, 1, r['name'], cell)
            t.write(r_i, 2, r['unit'], cell)
            for c, (side, k) in enumerate((('normal', 'n'), ('normal', 'mean'), ('normal', 'sd'),
                                            ('defect', 'n'), ('defect', 'mean'), ('defect', 'sd')), 3):
                v = r[side][k]
                if isinstance(v, (int, float)):
                    t.write_number(r_i, c, v, cell if k == 'n' else number)
                else:
                    t.write(r_i, c, '', cell)
            for c, k in ((9, 'difference'), (10, 'percent'), (11, 'p')):
                if isinstance(r[k], (int, float)):
                    t.write_number(r_i, c, r[k], number)
                else:
                    t.write(r_i, c, '', cell)
            t.write(r_i, 12, LEVEL_LABEL[r['level']], red if r['level'] == 'diff' else cell)
            t.write(r_i, 13, r['basis'], cell)
            t.write(r_i, 14, '; '.join(excluded_text(x) for x in r.get('excluded') or []), cell)
        t.freeze_panes(1, 2)
        v = book.add_worksheet('이미지별 측정값')
        v.write_row(0, 0, ['구분', '파일명'] + [f"{it['order']}. {item_name(it, names)} ({it['unit']})"
                                                   for it in items], head)
        v.set_column(0, 0, 8)
        v.set_column(1, 1, 30)
        v.set_column(2, 1 + len(items), 14)
        row = 1
        for side in SIDES:
            for i, e in enumerate(entries):
                if e['side'] != side:
                    continue
                v.write(row, 0, SIDE_LABEL[side], cell)
                v.write(row, 1, Path(e['path']).name + ('' if e.get('status') == 'read' else ' (읽기 실패)'), cell)
                for c, it in enumerate(items, 2):
                    value = cell_value(values, edits, i, it, e)
                    flagged = needs_review(values, edits, i, it, e)
                    if value is None:
                        v.write(row, c, '', cell)
                    else:
                        v.write_number(row, c, value, review if flagged else number)
                row += 1
        v.freeze_panes(1, 2)
        v.write(row + 1, 0, '노란 칸: 판독 확인 전 값 (비교에서 뺌) · 빈 칸: 그 이미지에 해당 순번 값이 없음')
        v.write(row + 2, 0, N_NOTE)
    finally:
        book.close()


def save_report(project, entries, items, values, names, edits, reference=None):
    results, conclusion = analyze(entries, items, values, names, edits)
    if not any(r['level'] != 'na' for r in results):
        raise ValueError(conclusion['headline'])
    for e in entries:
        if e.get('status') == 'read' and file_digest(e['path']) != e['sha256']:
            raise ValueError(f"{Path(e['path']).name} 원본이 바뀌었습니다. 다시 읽은 뒤 저장하세요.")
    root = project.output_dir('comparison')
    ident = uuid.uuid4().hex
    target = check_output(root / (datetime.now().strftime('%Y%m%d_%H%M%S') + '_여러장_' + ident[:6]), (), project)
    temp = root / ('.' + ident)
    temp.mkdir(parents=True)
    try:
        chart = chart_png(results, temp / '항목별_비교.png')
        write_workbook(temp / '정상불량_측정값_비교.xlsx', entries, items, values, results, conclusion, names, edits, chart)
        images = [dict(side=e['side'], file=Path(e['path']).name, path=e['path'], sha256=e.get('sha256'),
                       values={it['key']: cell_value(values, edits, i, it, e) for it in items},
                       readings={it['key']: (values[i].get(it['key']) or {}).get('id') for it in items})
                  for i, e in enumerate(entries)]
        record = dict(schema=1, kind='group', case_id=project.id, created=datetime.now().isoformat(timespec='seconds'),
                      reference=Path(entries[reference]['path']).name if reference is not None else None,
                      items=[dict(it, name=item_name(it, names)) for it in items],
                      results=results, conclusion=conclusion, images=images,
                      difference_definition='불량 − 정상', test=f'Welch t-test, 유의수준 0.05, 각 쪽 값 {MIN_N}개 이상일 때만',
                      n_definition=N_NOTE)
        (temp / RECORD).write_text(json.dumps(record, ensure_ascii=False, indent=2, allow_nan=False), 'utf-8')
        temp.rename(target)
    finally:
        if temp.exists():
            shutil.rmtree(temp)
    return target, results, conclusion


# --------------------------------------------------------------------------- work state
def load_state(project):
    path = project.output_dir('comparison') / STATE_FILE
    try:
        data = json.loads(path.read_text('utf-8'))
        if data.get('schema') == 1:
            data['entries'] = [e for e in data.get('entries', []) if Path(e['path']).is_file()]
            return data
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return dict(schema=1, entries=[], names={}, edits={}, reference=None)


def save_state(project, state):
    path = check_output(project.output_dir('comparison') / STATE_FILE, (), project)
    temp = path.with_name(path.name + '.tmp')
    temp.write_text(json.dumps(state, ensure_ascii=False), 'utf-8')
    os.replace(temp, path)
