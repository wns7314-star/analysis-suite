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

SIDES = ('normal', 'defect')
SIDE_LABEL = {'normal': '정상부', 'defect': '불량부'}
ALPHA = 0.05
STATE_FILE = '.여러장비교_작업.json'
RECORD = '그룹비교기록.json'
LEVEL_LABEL = {'diff': '차이 있음', 'minor': '유의하나 변화 작음', 'trend': '차이 경향', 'same': '차이 없음',
               'na': '비교 불가'}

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
            values[i][d.column_key] = dict(value=value, review=d.review_required, unit=unit,
                                           box=[d.box.x, d.box.y, d.box.w, d.box.h])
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


def compare_item(name, unit, normal, defect):
    """Statistics and verdict of one ordered item."""
    a, b = describe(normal), describe(defect)
    out = dict(name=name, unit=unit, normal=a, defect=b, normal_values=list(normal), defect_values=list(defect),
               difference=None, percent=None, p=None, level='na', basis='')
    if not a['n'] or not b['n']:
        out['basis'] = ('정상부' if not a['n'] else '불량부') + ' 값이 없습니다.'
        return out
    diff = b['mean'] - a['mean']
    out['difference'] = diff
    angle = unit == '°'
    out['percent'] = diff / a['mean'] * 100 if a['mean'] and not angle else None
    size = abs(diff) if angle else abs(out['percent'] or 0)
    small = size < (1.0 if angle else 2.0)  # below what a cross-section measurement can resolve
    if a['n'] >= 2 and b['n'] >= 2:
        p = welch_p(normal, defect)
        out['p'] = p
        if p is None:  # both sides constant
            out['level'] = 'same' if diff == 0 else ('minor' if small else 'diff')
            out['basis'] = '양쪽 값이 모두 일정합니다.'
        elif p < ALPHA:
            out['level'] = 'minor' if small else 'diff'
            out['basis'] = 'Welch t-검정 ' + ('p < 0.001' if p < 0.001 else f'p = {num(p, 3)}')
        elif p < 0.10:
            out['level'] = 'trend'
            out['basis'] = f'p = {num(p, 3)} (0.05~0.10): 표본을 늘려 확인'
        else:
            out['level'] = 'same'
            out['basis'] = f'p = {num(p, 3)}: 정상부 산포 안의 차이'
        return out
    # Too few values for a test: compare with the normal spread, else with the size of the change.
    if a['n'] >= 2 and a['sd']:
        z = abs(diff) / a['sd']
        out['level'] = 'same' if small else 'diff' if z >= 3 else 'trend' if z >= 2 else 'same'
        out['basis'] = f'불량부 {b["n"]}개 값이 정상부 평균에서 표준편차의 {num(z, 1)}배 (검정은 양쪽 2개 이상 필요)'
    else:
        out['level'] = 'trend' if size >= (3.0 if angle else 10.0) else 'same'
        out['basis'] = '값이 1개뿐이라 크기만 비교 (통계 판정은 양쪽 2개 이상 필요)'
    return out


def change_text(r):
    """‘Depth가 12.4% 크고’ style phrase."""
    d = r['difference']
    if r['unit'] == '°':
        amount = f"{num(abs(d), 2)}°"
    elif r['percent'] is not None:
        amount = f"{num(abs(r['percent']), 1)}%"
    else:
        amount = f"{num(abs(d))} {r['unit']}"
    return f"{r['name']} {amount} {'큼' if d > 0 else '작음'}"


def conclude(results, notes=()):
    """Headline + one line per item, most important first (두괄식)."""
    def weight(r):
        return abs(r['difference'] or 0) if r['unit'] == '°' else abs(r['percent'] or 0)
    ranked = sorted([r for r in results if r['level'] != 'na'],
                    key=lambda r: (['diff', 'trend', 'minor', 'same'].index(r['level']), -weight(r)))
    diffs = [r for r in ranked if r['level'] == 'diff']
    trends = [r for r in ranked if r['level'] == 'trend']
    compared = len(ranked)
    if not compared:
        headline = '정상부와 불량부에 같은 순번의 측정값이 없어 비교할 수 없습니다.'
        level = 'na'
    elif diffs:
        parts = [change_text(r) for r in diffs[:3]]
        headline = ('불량부는 정상부보다 ' + ', '.join(parts) + f" — 핵심 차이 항목: {diffs[0]['name']}"
                    + (f" (측정 {compared}개 항목 중 {len(diffs)}개에서 뚜렷한 차이)" if compared > 1 else ''))
        level = 'diff'
    elif trends:
        headline = ('뚜렷한 차이는 없고 경향만 보입니다: 불량부 ' + ', '.join(change_text(r) for r in trends[:2])
                    + '. 이미지를 더 추가해 확인하세요.')
        level = 'trend'
    else:
        headline = (f'측정한 {compared}개 항목 모두 정상부와 의미 있는 차이가 없습니다. '
                    '치수보다는 성분(EDS)·형상 관찰로 원인을 확인하세요.')
        level = 'same'
    lines = []
    for r in sorted(results, key=lambda r: r['order']):
        a, b = r['normal'], r['defect']
        if r['level'] == 'na':
            lines.append(f"{r['order']}. {r['name']}: 비교 불가 · {r['basis']}")
            continue
        pct = f" ({r['percent']:+.1f}%)" if r['percent'] is not None else ''
        lines.append(f"{r['order']}. {r['name']}: 정상 {num(a['mean'], 2)} → 불량 {num(b['mean'], 2)} {r['unit']}, "
                     f"차이 {r['difference']:+.2f} {r['unit']}{pct} · {LEVEL_LABEL[r['level']]} · {r['basis']}")
    caveats = list(notes)
    few = [r['name'] for r in results if r['level'] != 'na' and min(r['normal']['n'], r['defect']['n']) < 3]
    if few:
        caveats.append('정상부·불량부 이미지가 각각 3장 이상이면 판정이 더 믿을 만합니다 (값이 적은 항목: '
                       + ', '.join(few[:5]) + ').')
    return dict(level=level, headline=headline, lines=lines, notes=caveats)


def analyze(entries, items, values, names=None, edits=None):
    """Item statistics + conclusion from the aligned values (user corrections applied)."""
    names, edits = names or {}, edits or {}
    results, review = [], 0
    for item in items:
        key = item['key']
        sides = {s: [] for s in SIDES}
        for i, e in enumerate(entries):
            v = cell_value(values, edits, i, key, e)
            if v is None:
                continue
            sides[e['side']].append(v)
            if (values[i].get(key) or {}).get('review') and edit_key(e, key) not in edits:
                review += 1
        r = compare_item(names.get(key) or item['label'], item['unit'], sides['normal'], sides['defect'])
        r.update(order=item['order'], key=key)
        results.append(r)
    notes = []
    if review:
        notes.append(f'판독 확인이 필요한 값 {review}개가 포함되어 있습니다. 이미지별 측정값 표에서 확인하세요.')
    failed = [Path(e['path']).name for e in entries if e.get('status') == 'failed']
    if failed:
        notes.append(f'읽지 못한 이미지 {len(failed)}장: ' + ', '.join(failed[:3]))
    return results, conclude(results, notes)


def edit_key(entry, key):
    return entry['path'] + '|' + key


def cell_value(values, edits, i, key, entry):
    edit = edits.get(edit_key(entry, key), ...)
    if edit is not ...:
        return edit  # number or None (= excluded by the user)
    cell = values[i].get(key) if i < len(values) else None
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
                 '차이(불량−정상)', '변화율(%)', 'p값(Welch)', '판정', '근거']
        for c, h in enumerate(heads):
            t.write(0, c, h, head)
        t.set_column(0, 0, 6)
        t.set_column(1, 1, 16)
        t.set_column(2, 11, 11)
        t.set_column(12, 12, 14)
        t.set_column(13, 13, 50)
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
        t.freeze_panes(1, 2)
        v = book.add_worksheet('이미지별 측정값')
        v.write_row(0, 0, ['구분', '파일명'] + [f"{it['order']}. {names.get(it['key']) or it['label']} ({it['unit']})"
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
                    value = cell_value(values, edits, i, it['key'], e)
                    flagged = (values[i].get(it['key']) or {}).get('review') and edit_key(e, it['key']) not in edits
                    if value is None:
                        v.write(row, c, '', cell)
                    else:
                        v.write_number(row, c, value, review if flagged else number)
                row += 1
        v.freeze_panes(1, 2)
        v.write(row + 1, 0, '노란 칸: 판독 확인이 필요한 값 · 빈 칸: 그 이미지에 해당 순번 값이 없음')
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
    target = root / (datetime.now().strftime('%Y%m%d_%H%M%S') + '_여러장_' + ident[:6])
    temp = root / ('.' + ident)
    temp.mkdir(parents=True)
    try:
        chart = chart_png(results, temp / '항목별_비교.png')
        write_workbook(temp / '정상불량_측정값_비교.xlsx', entries, items, values, results, conclusion, names, edits, chart)
        images = [dict(side=e['side'], file=Path(e['path']).name, path=e['path'], sha256=e.get('sha256'),
                       values={it['key']: cell_value(values, edits, i, it['key'], e) for it in items})
                  for i, e in enumerate(entries)]
        record = dict(schema=1, kind='group', case_id=project.id, created=datetime.now().isoformat(timespec='seconds'),
                      reference=Path(entries[reference]['path']).name if reference is not None else None,
                      items=[dict(it, name=names.get(it['key']) or it['label']) for it in items],
                      results=results, conclusion=conclusion, images=images,
                      difference_definition='불량 − 정상', test='Welch t-test, 유의수준 0.05')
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
    path = project.output_dir('comparison') / STATE_FILE
    temp = path.with_name(path.name + '.tmp')
    temp.write_text(json.dumps(state, ensure_ascii=False), 'utf-8')
    os.replace(temp, path)
