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
LEVEL_LABEL = {'diff': '차이 있음', 'equiv': '실무적으로 동등', 'unclear': '판단 불가', 'pending': 'Δ 확인 필요',
               'nodelta': 'Δ 미설정', 'hold': '판단 보류', 'design': '설계 미확정', 'na': '비교 불가',
               'observed': '관찰 기록(판정 없음)'}
OBSERVED_NOTE = '판정 전 관찰 기록입니다 · p·신뢰구간·판정이 없습니다'
OBSERVED_SUFFIX = '_관찰값만'
CORRECTION = 'Holm'   # the family: every item compared in this comparison
MIN_N = 3          # values per side needed before a test is run
NAME = '⟦항목⟧'     # where an item's own name goes in a generated sentence (filled in only after the wording check)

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
    if v != 0 and abs(v) < 1e-3:
        return f'{v:.3g}'
    # large values (µm written as nm: 2494000) stay plain numbers — no ‘2.49e+06’, and they read back as typed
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


def _digits_of(value):
    text = f'{value:.6f}'.rstrip('0').rstrip('.')
    return text.replace('.', '').strip('0')     # the digits, wherever the point and the unit's zeros sit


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
    columns = o.assign_export_columns([r for _, r in pairs], template, moved_review=True)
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
                                           moved='순서 확인' in (d.note or ''),
                                           decimal=next((part.strip() for part in (d.note or '').split(';')
                                                         if '소수점' in part), ''),
                                           box=[d.box.x, d.box.y, d.box.w, d.box.h], det=j,
                                           id=reading_id(entries[i], j))
    # A value that is another image's value of the same item with the decimal point moved (2494 beside 2.494):
    # the same digits, 10^k apart — shown for a check (the comparison's confirmation step), never corrected
    for item in items:
        cells = [(i, values[i][item['key']]) for i in range(len(entries)) if item['key'] in values[i]]
        for i, cell in cells:
            digits = _digits_of(cell['value'])
            for j, other in cells:
                if j == i or not other['value'] or not cell['value']:
                    continue
                ratio = cell['value'] / other['value']
                k = round(math.log10(ratio)) if ratio > 0 else 0
                if k >= 1 and abs(ratio / 10 ** k - 1) < 1e-6 and digits == _digits_of(other['value']):
                    cell['review'] = True
                    cell['decimal'] = f'다른 이미지 값({num(other["value"], 4)})과 숫자는 같고 소수점 자리만 다름 — 확인 필요'
                    break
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


def describe(values):
    n = len(values)
    if not n:
        return dict(n=0, mean=None, sd=None, median=None, min=None, max=None)
    mean = sum(values) / n
    sd = math.sqrt(sum((v - mean) ** 2 for v in values) / (n - 1)) if n > 1 else None
    ordered = sorted(values)
    median = ordered[n // 2] if n % 2 else (ordered[n // 2 - 1] + ordered[n // 2]) / 2
    return dict(n=n, mean=mean, sd=sd, median=median, min=min(values), max=max(values))


def compare_item(name, unit, normal, defect, excluded=(), delta=None, delta_note='', delta_confirmed=None,
                 analysis=None):
    """One ordered item: the estimate (불량 − 정상) with its 95%/90% CI and the test chosen by rule with its reason
    (suite.inference).  The verdict is made once, in correct(), after the family correction:
      diff    — 90% CI outside ±Δ, 95% CI without 0, and (several items) the Holm-corrected p below 0.05
      equiv   — 90% CI inside ±Δ (실무적으로 동등)
      unclear — the interval reaches over a Δ bound (판단 불가)
      pending — Δ is only a suggestion: estimate shown, no verdict until the user confirms Δ (Δ 확인 필요)
      nodelta — no Δ at all (Δ 미설정)
      hold    — too few values, no spread, or no valid interval: the observed difference only (판단 보류)
      na      — one side has no values"""
    from suite import inference as inf
    a, b = describe(normal), describe(defect)
    if delta_confirmed is None:
        delta_confirmed = delta_note == '사용자 지정'
    out = dict(name=name, unit=unit, normal=a, defect=b, normal_values=list(normal), defect_values=list(defect),
               difference=None, percent=None, p=None, p_adj=None, level='na', basis='', excluded=list(excluded),
               ci95=None, ci90=None, method=None, reason='', estimate='', verdict=None, delta=delta,
               delta_note=delta_note, delta_confirmed=bool(delta_confirmed), test_kind='', family=1, state='보류')
    if analysis:
        out['analysis'] = analysis     # the counted unit names n in the sentence
    if not a['n'] or not b['n']:
        out['basis'] = ('정상부' if not a['n'] else '불량부') + ' 값이 없습니다.'
        return out
    r = inf.compare_two(normal, defect, delta=None, unit=unit, min_n=MIN_N)
    out.update(difference=r['effect'], ci95=r['ci95'], ci90=r['ci90'], method=r['method'], reason=r['reason'],
               estimate=r['estimate'], p=r['p'], g=r.get('g'), bootstrap=r.get('bootstrap'),
               diagnostics=r.get('diagnostics'), test_kind=r.get('test_kind', ''))
    base = a['median'] if r['estimate'] == '중앙값 차이' else a['mean']
    out['percent'] = r['effect'] / base * 100 if base and unit != '°' and r['effect'] is not None else None
    judge(out, family=1, p_adj=None)
    return out


def judge(r, *, family, p_adj):
    """The verdict of one item (suite.inference.finalize) and its level, basis sentence and state."""
    from suite import inference as inf
    inf.finalize(r, delta=r.get('delta'), confirmed=r.get('delta_confirmed', False), p_adj=p_adj, family=family)
    r['level'] = {inf.DIFFERENT: 'diff', inf.EQUIVALENT: 'equiv', inf.INCONCLUSIVE: 'unclear',
                  inf.DELTA_PENDING: 'pending', inf.NO_DELTA: 'nodelta'}.get(r['verdict'], 'hold')
    a, b = r['normal'], r['defect']
    unit = (r.get('analysis') or {}).get('unit_shown')
    r['basis_t'] = inf.sentence(NAME, r, n_label=(f"정상 {a['n']} · 불량 {b['n']} ({unit} 단위)" if unit else
                                                  f"정상 {a['n']}장 · 불량 {b['n']}장 (이미지 단위)"))
    r['basis'] = fill(r['basis_t'], r['name'])
    return r


def fill(template, name):
    """A generated sentence with the item's own name put in its slot — the name is never part of what is checked."""
    return template.replace(NAME, name or '')


def change_text(r, label=None):
    """‘Depth +40.8 nm (95% CI 30.1 ~ 51.5 nm)’: the estimate always with its interval and unit."""
    from suite import inference as inf
    d = r['difference']
    what = '중앙값' if r.get('estimate') == '중앙값 차이' else '평균'
    text = f"{r['name'] if label is None else label} {what} {d:+.3g} {r['unit']}".rstrip()
    if r.get('ci95'):
        text += f" (95% CI {inf.fmt(r['ci95'][0])} ~ {inf.fmt(r['ci95'][1])} {r['unit']})".replace('  ', ' ')
    return text


def conclude(results, notes=(), design=None):
    """Headline + one line per item, most important first (두괄식).  The same text goes to the screen, Excel
    and the PPT.  Only final verdicts (made after the correction, with a confirmed Δ) are counted as verdicts;
    estimates waiting for Δ are shown as estimates.  It always carries the unit compared and n, the estimate with
    its 95% CI, the test, the correction and Δ, and what is left unsure."""
    from suite import inference as inf
    design = design or {}
    # every generated sentence is built with a slot per item (⟦항목n⟧); the wording check reads only that, and the
    # user's item names are put in afterwards — a name can neither hide nor fake a system claim
    def slot(r):
        return f"⟦항목{r['order']}⟧"
    def tpl(r):
        return (r.get('basis_t') or r['basis']).replace(NAME, slot(r))
    def item_t(r):
        return change_text(r, slot(r))
    def weight(r):
        return abs(r['difference'] or 0) if r['unit'] == '°' else abs(r['percent'] or 0)
    order = ['diff', 'unclear', 'equiv', 'pending', 'nodelta', 'hold', 'design', 'observed']
    ranked = sorted([r for r in results if r['level'] != 'na'], key=lambda r: (order.index(r['level']), -weight(r)))
    by = {k: [r for r in ranked if r['level'] == k] for k in order}
    tested = [r for r in ranked if r.get('family', 1) >= 1 and r['p'] is not None and r.get('ci95')]
    counts = (f"{len(ranked)}개 항목: 차이 있음 {len(by['diff'])} · 실무적으로 동등 {len(by['equiv'])} · "
              f"판단 불가 {len(by['unclear'])}"
              + (f" · Δ 확인 필요 {len(by['pending'])}" if by['pending'] else '')
              + (f" · Δ 미설정 {len(by['nodelta'])}" if by['nodelta'] else '')
              + (f" · 판단 보류 {len(by['hold'])}" if by['hold'] else ''))
    unit_line = design.get('unit_line') or '분석 단위: 이미지 1장'
    corr = (f"{CORRECTION} 보정(비교 가족: 이 비교에서 추정·검정한 {len(tested)}개 항목)" if len(tested) > 1
            else '보정 없음(추정·검정한 항목 1개)')
    def item(r):
        adj = f" · 보정 후 {inf.ptext(r['p_adj'])}" if r.get('p_adj') is not None and r.get('family', 1) > 1 else ''
        rank = ' 순위 검정' if r.get('test_kind') == '순위' else ''
        return (f"{item_t(r)} · {r['method']}{rank} {inf.ptext(r['p'])}{adj} · Δ ±{inf.fmt(r['delta'])} {r['unit']} 기준 "
                f"{LEVEL_LABEL[r['level']]}")
    whole = inf.summarize([r for r in ranked if r['level'] not in ('design', 'observed')], name=slot, what='항목')
    # values only waiting for a check are not ‘missing’: say how many, so the check step is the way on
    waiting = sum(1 for r in results for x in (r.get('excluded') or []) if x.get('value') is not None)
    if not ranked:
        headline = (f'확인 전 값 {waiting}개가 비교에서 빠져 있어 아직 비교할 수 없습니다 — [값 확인]으로 확인하면 비교합니다.'
                    if waiting else '정상부와 불량부에 같은 순번의 측정값이 없어 비교할 수 없습니다.')
        level = 'na'
    elif design.get('blocked') == 'observed':
        r = max(ranked, key=weight)
        headline = (f"관찰 기록(판정 없음) — {OBSERVED_NOTE}: {slot(r)} 정상 평균 {num(r['normal']['mean'], 2)} → "
                    f"불량 평균 {num(r['defect']['mean'], 2)} {r['unit']} (사진 {r['normal']['n']}·{r['defect']['n']}장)")
        level = 'observed'
    elif design.get('blocked') or all(r['level'] == 'design' for r in ranked):
        r = max(ranked, key=weight)
        shared = (design.get('counts') or {}).get('shared')
        headline = ((f"독립 비교 불가 — 같은 패널 {shared}개가 정상·불량 두 조건에 모두 포함되어 관찰값만: "
                     if design.get('blocked') == 'shared' else "설계 미확정 — 관찰값만: ")
                    + f"{slot(r)} 정상 평균 {num(r['normal']['mean'], 2)} → 불량 평균 "
                    f"{num(r['defect']['mean'], 2)} {r['unit']} (사진 {r['normal']['n']}·{r['defect']['n']}장) · "
                    + ("같은 패널을 두 조건에서 잰 대응 설계는 아직 지원하지 않아 p·신뢰구간·판정을 내지 않습니다"
                       if design.get('blocked') == 'shared' else
                       "사진이 몇 개의 패널·시료·Lot에서 왔는지 확인하기 전에는 p·신뢰구간·판정을 내지 않습니다"))
        level = 'design'
    elif whole['label'] == '일부 차이':     # the items with a confirmed difference are named, not the whole
        headline = ('차이 있음 — ' + item(by['diff'][0]) + f" · {whole['text']} ({counts})")
        level = 'diff'
    elif whole['label'] == '전체 동등':
        headline, level = '실무적으로 동등 — ' + item(by['equiv'][0]) + f" · {whole['text']} ({counts})", 'equiv'
    elif whole['label'] == inf.INCONCLUSIVE:
        headline, level = '판단 불가(표본 부족 또는 산포 큼) — ' + item(by['unclear'][0]) + f" ({counts})", 'unclear'
    elif whole['label'] == '부분 판정':
        lead = (by['unclear'] or by['equiv'])[0]
        headline = f"부분 판정 — {whole['text']} · " + item(lead) + f" ({counts})"
        level = 'unclear'
    elif by['pending'] or by['nodelta']:
        r = (by['pending'] or by['nodelta'])[0]
        headline = (f"Δ 확인 필요 — 판정 전 추정: {item_t(r)} · {r['method']} {inf.ptext(r['p'])}"
                    + (f" · 보정 후 {inf.ptext(r['p_adj'])}" if r.get('p_adj') is not None and r.get('family', 1) > 1 else '')
                    + (f" · 제안 Δ ±{inf.fmt(r['delta'])} {r['unit']}" if r.get('delta') else '')
                    + f" ({counts}) · 항목 표의 Δ 칸을 두 번 눌러 확인하면 판정합니다")
        level = 'pending'
    else:
        r = (by['hold'] or ranked)[0]
        headline = (f"판단 보류 — 신뢰구간을 낼 값·산포가 부족함 (각 쪽 독립 단위 {MIN_N}개 이상, 값이 모두 같지 않아야 함) · "
                    f"관찰된 차이 {slot(r)} {(r['difference'] or 0):+.3g} {r['unit']} ({counts})")
        level = 'hold'
    lines = []
    for r in sorted(results, key=lambda r: r['order']):
        if r['level'] == 'na':
            lines.append(f"{r['order']}. {slot(r)}: 비교 불가 · {tpl(r)}")
            continue
        a, b = r['normal'], r['defect']
        lines.append(f"{r['order']}. 정상 평균 {num(a['mean'], 2)} (n={a['n']}) → 불량 평균 {num(b['mean'], 2)} (n={b['n']}) "
                     f"{r['unit']} · {LEVEL_LABEL[r['level']]} · {tpl(r)}"
                     + (f" · Δ: {r['delta_note']}" if r.get('delta_note') else ''))
    analysis = design.get('analysis') or (
        analysis_state(design['design'], design.get('blocked', '')) if design.get('design') in DESIGNS else
        dict(pairing='설계 정보 없음 (직접 호출)',
             n_note=('설계 정보 없음: n은 비교에 쓴 값의 개수입니다. 같은 패널을 여러 장 찍은 값이면 서로 독립된 표본이 아니므로 '
                     'p값이 실제보다 작게 나올 수 있습니다.')))
    caveats = list(notes)
    if ranked:
        caveats.append(f"{unit_line} · 짝지음·독립성: {analysis['pairing']} · {corr}")
        caveats.append(RULE_TEXT)
        caveats.append(analysis['n_note'])
    # the final wording is checked before it is shown or saved; a problem withdraws every final verdict
    problems = inf.guard(headline + ' ' + ' '.join(lines), [r for r in ranked if r['level'] not in ('design', 'observed')],
                         family=len(tested), corrected=True)
    if problems:      # every output reads this final state: items, the overall summary, headline and lines
        for r in ranked:
            if r.get('lint'):
                r['level'] = 'hold'
                r['basis_t'] = f"{NAME}: 판단 보류 (결론 문구 검사: {' · '.join(problems)})"
                r['basis'] = fill(r['basis_t'], r['name'])
        whole = inf.summarize([r for r in ranked if r['level'] not in ('design', 'observed')], name=slot, what='항목')
        headline = '판단 보류 — 결론 문구 검사에서 문제가 있어 확정 판정을 내지 않음: ' + ' · '.join(problems)
        level = 'hold'
        lines = [f"{r['order']}. {slot(r)}: {LEVEL_LABEL[r['level']]}" for r in sorted(results, key=lambda r: r['order'])]
    # plain words first (anyone can read them); the technical sentence follows with its terms explained
    if level == 'observed':
        easy, why = OBSERVED_NOTE, ('독립 단위와 Δ를 확인하기 전에 지금까지의 측정값만 남긴 기록이라, 차이가 있는지·같은지는 '
                                    '판단하지 않았습니다.')
    elif level == 'design' and design.get('blocked') == 'shared':
        shared = (design.get('counts') or {}).get('shared')
        easy, why = inf.explain('hold', cause='shared', scope=(
            f"같은 패널 {shared}개가 정상·불량 두 조건에 모두 들어 있어, 두 그룹이 서로 독립이 아니기 때문입니다 · "
            "같은 패널을 두 조건에서 잰 대응 비교는 아직 지원하지 않습니다"))
    elif level == 'design':
        easy, why = inf.explain('hold', cause='design')
    elif problems:
        easy, why = inf.explain('hold', cause='lint')
    elif level == 'hold':
        few = [r for r in ranked if r['level'] == 'hold' and r.get('panels')
               and min(v or 0 for v in r['panels'].values()) < MIN_N]
        if few:
            r = few[0]
            shots = r.get('images') or {}
            easy, why = inf.explain('hold', cause='one_panel', scope=(
                f"{slot(r)}에 실제로 쓴 사진은 정상 {shots.get('normal', 0)}·불량 {shots.get('defect', 0)}장이지만 "
                f"서로 다른 패널은 정상 {r['panels']['normal']}·불량 {r['panels']['defect']}개뿐이라서입니다 "
                f"(각 쪽 {MIN_N}개 이상 필요)"))
        else:
            easy, why = inf.explain('hold', cause='few')
    elif level == 'na':
        easy, why = '비교할 수 없습니다', (
            f'왜냐하면 확인 전 값 {waiting}개가 비교에서 빠져 있기 때문입니다. [값 확인]으로 확인하면 비교합니다.' if waiting
            else '왜냐하면 정상부와 불량부에 같은 순번의 측정값이 없기 때문입니다.')
    else:
        lead = (by['diff'] or by['equiv'] or by['unclear'] or by['pending'] or by['nodelta'] or [None])[0]
        label = whole['label']
        scope = (', '.join(slot(r) for r in by['diff']) + ' 항목') if label == '일부 차이' else (
            whole['text'] if label == '부분 판정' else '')
        easy, why = inf.explain(label, delta=lead and lead.get('delta'), unit=lead['unit'] if lead else '',
                                scope=scope, corrected=bool(lead and lead.get('family', 1) > 1
                                                            and lead.get('p_adj') is not None))
    caveats.append('용어 풀이: ' + ' · '.join(inf.GLOSSARY))
    def show(text):    # the checked wording with each item's own name put in its slot
        for r in results:
            text = text.replace(slot(r), r['name'] or f"항목{r['order']}") if 'order' in r else text
        return text
    whole = {k: show(v) if isinstance(v, str) else v for k, v in whole.items()}
    return dict(level=level, headline=show(headline), lines=[show(x) for x in lines], notes=caveats, summary=whole,
                lint=problems, plain=show(easy), why=show(why), glossed=show(inf.gloss(headline)),
                design=dict(unit=unit_line, paired=False, correction=corr, version=inf.VERSION,
                            design=design.get('design', 'image'), analysis=design.get('analysis'),
                            bootstrap=dict(B=inf.BOOT, seed=inf.SEED, interval='percentile')))


from suite.inference import RULE_TEXT  # noqa: E402  (one rule text for every output)


def excluded_text(x):
    return f"{SIDE_LABEL[x['side']]} {x['file']} · {num(x['value'])} ({x['reason']})"


def delta_for(item, deltas, normal):
    """(Δ, note, confirmed): the Δ the user set for this item — kept under the item's readings, so it follows the
    same measurement when the reference image changes — else a suggestion that is not used for a verdict.
    Two different Δ reaching one item (a re-matching joined items) is asked again."""
    from suite import inference as inf
    deltas = deltas or {}
    found = {float(deltas[k]) for k in [item.get('id'), *item.get('members', ())]
             if isinstance(deltas.get(k), (int, float)) and math.isfinite(deltas[k]) and deltas[k] > 0}
    if len(found) == 1:
        return found.pop(), '사용자 지정', True
    mean = sum(normal) / len(normal) if normal else None
    d, why = inf.suggest_delta(item['unit'], mean)
    if len(found) > 1:
        why = f"이 항목에 다른 Δ가 둘 이상 연결됨 ({', '.join(num(x) for x in sorted(found))}) · 다시 지정하세요 · " + why
    return d, ('제안값 · ' + why) if d else why, False


DESIGNS = {
    'unconfirmed': '독립 단위 미확정 · 관찰값만 (p·신뢰구간·판정 없음)',
    'image': '사진 1장 = 서로 다른 패널(독립)',
    'folder': '같은 폴더의 사진 = 같은 패널 (패널 평균으로 비교)',
}


def panel_of(entry, design, index):
    """The independent unit (panel ID) an image belongs to — made from the image itself before it is split into
    normal and defect: the original's folder for 'folder', the image for 'image' (index: its place in the list)."""
    if design == 'folder':
        return str(Path(entry['path']).resolve().parent)
    return f"#{index}"


def design_counts(entries, design):
    """Photos, distinct panels and panels that appear on both sides — what n means under this design."""
    sides = {s: [panel_of(e, design, i) for i, e in enumerate(entries) if e['side'] == s] for s in SIDES}
    both = set(sides['normal']) & set(sides['defect']) if design != 'unconfirmed' else set()
    return dict(images={s: len(v) for s, v in sides.items()},
                panels=None if design == 'unconfirmed' else {s: len(set(v)) for s, v in sides.items()},
                shared=len(both))


def analyze(entries, items, values, names=None, edits=None, deltas=None, design='unconfirmed', observed=False):
    """Item statistics + conclusion from the aligned values (user corrections applied).
    A value the OCR flagged for review is left out until the user confirms or edits it.

    design — what the images are, decided before any inference:
      unconfirmed: the number of images is not the number of panels; only observed values (no p, CI or verdict),
                   whatever Δ says (a confirmed Δ never stands in for independence);
      image:       every image is a different panel;
      folder:      images in one folder are repeat shots of one panel — each panel's mean is one value."""
    names, edits = names or {}, edits or {}
    design = design if design in DESIGNS else 'unconfirmed'
    counts = design_counts(entries, design)
    # the same panel on both sides is a paired design, which is not supported: observed values only, with why
    blocked = ('observed' if observed else 'unconfirmed' if design == 'unconfirmed' else
               'shared' if counts['shared'] else '')
    few = (not blocked and min(counts['panels'][s] for s in SIDES) < MIN_N)
    analysis = analysis_state(design, blocked, few)
    results, left_out = [], []
    for item in items:
        key = item['key']
        sides = {s: [] for s in SIDES}
        panels = {s: {} for s in SIDES}
        shots = {s: 0 for s in SIDES}
        excluded = []
        for i, e in enumerate(entries):
            v, reason = usable_value(values, edits, i, item, e)
            if reason:
                excluded.append(dict(side=e['side'], file=Path(e['path']).name, value=v, reason=reason))
                continue
            if v is not None:
                shots[e['side']] += 1
                panels[e['side']].setdefault(panel_of(e, design, i), []).append(v)
        for side in SIDES:     # one value per independent unit
            sides[side] = [sum(v) / len(v) for v in panels[side].values()]
        delta, note, confirmed = delta_for(item, deltas, sides['normal'])
        if blocked:
            r = observe_item(item_name(item, names), item['unit'], [v for vs in panels['normal'].values() for v in vs],
                             [v for vs in panels['defect'].values() for v in vs], excluded, delta, note, confirmed,
                             why=(f"같은 패널 {counts['shared']}개가 정상·불량 두 조건에 모두 포함됨 (대응 설계는 아직 지원하지 않음)"
                                  if blocked == 'shared' else '판정 전 관찰 기록' if blocked == 'observed' else ''))
            if blocked == 'observed' and r['level'] == 'design':
                r['level'], r['state'] = 'observed', STATE_OBSERVED
        thin = not blocked and min(len(panels[s]) for s in SIDES) < MIN_N
        state = analysis_state(design, blocked, thin) if thin != few else analysis
        if not blocked:
            r = compare_item(item_name(item, names), item['unit'], sides['normal'], sides['defect'], excluded, delta,
                             note, confirmed, analysis=state)
        r.update(order=item['order'], key=key, id=item['id'], design=design, images=shots,
                 # registered photos (the whole comparison) apart from the photos this item actually used
                 photos_used=dict(shots), photos_registered=dict(counts['images']),
                 panels={s: (len(panels[s]) if design != 'unconfirmed' else None) for s in SIDES},
                 shared=counts['shared'], blocked=blocked,
                 analysis=state,
                 # the interval of each side's mean on the counted unit — only when independent inference is allowed
                 side_ci=None if (blocked or thin) else {s: mean_ci(sides[s]) for s in SIDES})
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
    correct(results)
    unit_line = ('분석 단위: ' + DESIGNS[design]
                 + " · 등록 사진 정상 {0}·불량 {1}장".format(*[counts['images'][s] for s in SIDES])
                 + ("" if design == 'unconfirmed' else
                    " · 고유 패널 정상 {0}·불량 {1}개".format(*[counts['panels'][s] for s in SIDES])
                    + (f" · 두 조건에 겹치는 패널 {counts['shared']}개 → 독립 비교 안 함" if counts['shared'] else
                       " · n = 패널 수")))
    return results, conclude(results, notes, dict(unit_line=unit_line, design=design, blocked=blocked, counts=counts,
                                                  analysis=analysis))


STATE_UNCONFIRMED, STATE_SHARED, STATE_INDEPENDENT = '설계 미확정', '독립 비교 불가 (패널 겹침)', '독립 비교 가능'
STATE_FEW = '서로 다른 패널 확인 · 표본 부족으로 판단 보류'
STATE_OBSERVED = '관찰 기록(판정 없음)'


def analysis_state(design, blocked, few=False):
    """The one record of what may be inferred, made once in analyze() and only read by every output (chart,
    Excel '분석 설계', slides, the case report, 그룹비교기록.json).  Only '독립 비교 가능' allows a p value, an
    inferential interval or a final verdict; the other two show observed values only, whatever Δ says."""
    if blocked == 'observed':      # saved on purpose before any verdict: observed values only, whatever is set
        return dict(state=STATE_OBSERVED, independent=False, unit_shown='사진',
                    unit_text='사진 1장 (판정 전 관찰 기록 — 관찰값만)',
                    n_meaning='n = 사진 수 · 평균은 사진 평균 · 추론 없음',
                    n_note=OBSERVED_NOTE + '. n은 실제로 쓴 사진 수입니다. 독립 단위와 Δ를 확인한 뒤 ‘비교 결과 저장’으로 '
                           '저장해야 판정이 남습니다.',
                    pairing='판정 전 관찰 기록 · 짝지음·독립성을 판단에 쓰지 않음')
    if blocked == 'unconfirmed':
        return dict(state=STATE_UNCONFIRMED, independent=False, unit_shown='사진',
                    unit_text='사진 1장 (독립 단위 미확정 — 관찰값만)',
                    n_meaning='n = 사진 수 · 평균은 사진 평균 (패널 평균이 아님) · 추론 없음',
                    n_note=('n은 실제로 쓴 사진 수입니다. 사진이 어느 패널에서 왔는지 확인하기 전이라 독립된 단위로 보지 않고, '
                            'p값·신뢰구간·판정을 내지 않습니다 (관찰값만).'),
                    pairing='알 수 없음 (사진이 어느 패널에서 왔는지 확인 전)')
    if blocked == 'shared':
        return dict(state=STATE_SHARED, independent=False, unit_shown='사진',
                    unit_text='사진 1장 (같은 패널이 정상·불량 양쪽에 포함됨 — 대응 분석 미지원, 관찰값만)',
                    n_meaning='n = 사진 수 · 평균은 사진 평균 (패널 평균이 아님) · 추론 없음',
                    n_note=('n은 실제로 쓴 사진 수입니다. 같은 패널이 정상·불량 양쪽에 있어 두 그룹이 서로 독립이 아니므로 '
                            'p값·신뢰구간·판정을 내지 않습니다 (관찰값만, 대응 분석 미지원).'),
                    pairing='같은 패널이 양쪽에 포함됨 · 대응 분석은 아직 지원하지 않음 · 두 그룹은 서로 독립이 아님')
    unit = '패널 평균' if design == 'folder' else '패널'
    n_note = ('n은 서로 다른 패널 수입니다 (같은 폴더의 사진은 그 패널의 평균 하나로 셈).' if design == 'folder' else
              'n은 서로 다른 패널 수입니다 (사진 1장 = 서로 다른 패널 1개로 확인함).')
    if few:      # distinct panels, but too few of them on a side: no interval, no p, no verdict
        return dict(state=STATE_FEW, independent=True, unit_shown=unit,
                    unit_text=('패널 1개 (같은 폴더 사진들의 평균 하나)' if design == 'folder' else
                               '사진 1장 = 서로 다른 패널 1개'),
                    n_meaning='n = 패널 수' + (' · 평균은 패널 평균' if design == 'folder' else '') + ' · 추론 없음',
                    n_note=n_note + f' 한쪽이라도 패널이 {MIN_N}개 미만이라 p값·신뢰구간·판정을 내지 않습니다.',
                    pairing=f'없음 · 정상부와 불량부는 서로 다른 패널 (겹침 없음) · 패널 수가 부족해 추론하지 않음')
    return dict(state=STATE_INDEPENDENT, independent=True, unit_shown=unit,
                unit_text=('패널 1개 (같은 폴더 사진들의 평균 하나)' if design == 'folder' else '사진 1장 = 서로 다른 패널 1개'),
                n_meaning='n = 패널 수' + (' · 평균은 패널 평균의 평균' if design == 'folder' else ''),
                n_note=n_note,
                pairing='없음 · 정상부와 불량부는 서로 다른 패널 (독립 표본)')


def mean_ci(vals):
    """95% t interval of a mean (independent units only); None when it cannot be made."""
    if len(vals) < 2:
        return None
    from scipy import stats as _st
    m = sum(vals) / len(vals)
    sd = (sum((v - m) ** 2 for v in vals) / (len(vals) - 1)) ** .5
    if not sd:
        return None
    h = float(_st.t.ppf(.975, len(vals) - 1) * sd / len(vals) ** .5)
    return [m - h, m + h]


def observe_item(name, unit, normal, defect, excluded=(), delta=None, delta_note='', delta_confirmed=False, why=''):
    """Observed values only — the design (which images are independent panels) is not confirmed yet: no p,
    no interval, no verdict, and the images are not called independent samples."""
    a, b = describe(normal), describe(defect)
    out = dict(name=name, unit=unit, normal=a, defect=b, normal_values=list(normal), defect_values=list(defect),
               difference=None, percent=None, p=None, p_adj=None, level='design', basis='', excluded=list(excluded),
               ci95=None, ci90=None, method=None, reason='', estimate='', verdict=None, delta=delta,
               delta_note=delta_note, delta_confirmed=bool(delta_confirmed), test_kind='', family=1,
               state='설계 미확정 (관찰값만)', side_ci=None)
    if a['n'] and b['n']:
        out['difference'] = b['mean'] - a['mean']
        out['estimate'] = '평균 차이(관찰값)'
        out['percent'] = out['difference'] / a['mean'] * 100 if a['mean'] and unit != '°' else None
        out['basis_t'] = (f"{NAME}: 관찰된 평균 차이 {out['difference']:+.3g} {unit} · 사진 정상 {a['n']}·불량 {b['n']}장 · "
                          + (why or "독립 단위(패널·시료·Lot) 미확정") + " → p·신뢰구간·판정 없음").replace('  ', ' ')
        out['basis'] = fill(out['basis_t'], name)
        if why:
            out['state'] = '독립 비교 불가 (관찰값만)'
    else:
        out['level'] = 'na'
        out['basis'] = ('정상부' if not a['n'] else '불량부') + ' 값이 없습니다.'
    return out


def correct(results):
    """Several items compared at once: Holm over the family of items with an estimate and a p value, then each
    item's verdict (judge) with its corrected p — a ‘차이 있음’ needs the corrected p below 0.05 as well."""
    from suite import inference as inf
    tested = [r for r in results if r['p'] is not None and r.get('ci95')]
    adjusted = inf.adjust([r['p'] for r in tested], 'holm')
    for r, p in zip(tested, adjusted):
        judge(r, family=len(tested), p_adj=p)
    return results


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
        if (values[i].get(item['key']) or {}).get('decimal'):
            return v, values[i][item['key']]['decimal']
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
                band = (r.get('side_ci') or {}).get(side)     # from the common result only — never recomputed here
                if band:
                    ax.errorbar(x + .36, (band[0] + band[1]) / 2, yerr=(band[1] - band[0]) / 2, fmt='none',
                                ecolor=colors[side], elinewidth=1.6, capsize=4, zorder=4)
                ax.hlines(sorted(vals)[len(vals) // 2] if len(vals) % 2 else
                          (sorted(vals)[len(vals) // 2 - 1] + sorted(vals)[len(vals) // 2]) / 2,
                          x - .18, x + .18, color=colors[side], linewidth=1, linestyles='dashed', zorder=4)
            unit_shown = (r.get('analysis') or {}).get('unit_shown', '')
            ax.set_xticks([0, 1], [f"정상부\n(n={r['normal']['n']} {unit_shown})", f"불량부\n(n={r['defect']['n']} {unit_shown})"])
            ax.set_xlim(-.6, 1.6)
            tag = LEVEL_LABEL[r['level']]
            ci = r.get('ci95')
            sub = (f"\n차이 {r['difference']:+.3g} [{num(ci[0], 2)}, {num(ci[1], 2)}] · Δ ±{num(r.get('delta'))}"
                   if ci and r.get('delta') is not None else '')
            ax.set_title(f"{r['order']}. {r['name']} ({r['unit']}) · {tag}{sub}", fontsize=9,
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
        observed = conclusion.get('level') == 'observed'
        s.write(0, 0, OBSERVED_NOTE if observed else '정상부 vs 불량부 측정값 비교 · 결론', h1)
        s.write(1, 0, f"{conclusion.get('plain', '')} — {conclusion.get('why', '')}",
                book.add_format({'bold': True, 'font_size': 14, 'text_wrap': True}))     # plain words first
        s.write(2, 0, conclusion['headline'], book.add_format({'bold': True, 'font_size': 11, 'text_wrap': True}))
        row = 4
        for line in conclusion['lines'] + [''] + conclusion['notes']:
            s.write(row, 0, line, wrap)
            row += 1
        if chart and Path(chart).is_file():
            s.insert_image(row + 1, 0, str(chart), {'x_scale': .8, 'y_scale': .8})
        t = book.add_worksheet('항목별 비교')
        heads = ['순번', '항목', '단위', '정상 n', '정상 평균', '정상 표준편차', '불량 n', '불량 평균', '불량 표준편차',
                 '추정 대상', '차이(불량−정상)', '95% CI 하한', '95% CI 상한', '90% CI 하한', '90% CI 상한', '변화율(%)',
                 '검정', '선택 이유', 'p값', f'보정 후 p ({CORRECTION})', 'Δ (±)', 'Δ 출처', '판정', '근거', '비교에서 뺀 값',
                 '분석 상태 · 집계 단위 · n 정의 · 사용/등록 사진']
        for c, h in enumerate(heads):
            t.write(0, c, h, head)
        t.set_column(0, 0, 6)
        t.set_column(1, 1, 16)
        t.set_column(2, 15, 11)
        t.set_column(16, 17, 30)
        t.set_column(18, 21, 11)
        t.set_column(22, 22, 14)
        t.set_column(23, 24, 50)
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
            t.write(r_i, 9, r.get('estimate') or '', cell)
            ci95, ci90 = r.get('ci95') or [None, None], r.get('ci90') or [None, None]
            for c, v in ((10, r['difference']), (11, ci95[0]), (12, ci95[1]), (13, ci90[0]), (14, ci90[1]),
                         (15, r['percent'])):
                if isinstance(v, (int, float)):
                    t.write_number(r_i, c, v, number)
                else:
                    t.write(r_i, c, '', cell)
            t.write(r_i, 16, r.get('method') or '검정 안 함', cell)
            t.write(r_i, 17, r.get('reason') or '', cell)
            for c, v in ((18, r['p']), (19, r.get('p_adj')), (20, r.get('delta'))):
                if isinstance(v, (int, float)):
                    t.write_number(r_i, c, v, number)
                else:
                    t.write(r_i, c, '', cell)
            t.write(r_i, 21, r.get('delta_note') or '', cell)
            t.write(r_i, 22, LEVEL_LABEL[r['level']], red if r['level'] == 'diff' else cell)
            t.write(r_i, 23, r['basis'], cell)
            t.write(r_i, 24, '; '.join(excluded_text(x) for x in r.get('excluded') or []), cell)
            an = r.get('analysis') or {}
            used, reg = r.get('photos_used') or {}, r.get('photos_registered') or {}
            t.write(r_i, 25, f"{an.get('state', '-')} · {an.get('unit_shown', '-')} · {an.get('n_meaning', '-')} · "
                             f"사용 사진 정상 {used.get('normal', '-')}/등록 {reg.get('normal', '-')} · "
                             f"불량 {used.get('defect', '-')}/등록 {reg.get('defect', '-')}", cell)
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
        v.write(row + 2, 0, ((conclusion.get('design') or {}).get('analysis') or analysis_state('unconfirmed', 'unconfirmed'))['n_note'])
        from suite import inference as inf
        d = book.add_worksheet('분석 설계')
        d.set_column(0, 0, 22)
        d.set_column(1, 1, 110)
        a = (conclusion.get('design') or {}).get('analysis') or analysis_state('unconfirmed', 'unconfirmed')
        info = [('분석 상태', a['state'] + (' · p값·추론용 신뢰구간·확정 판정 없음 (관찰값만)' if not a['independent'] else '')),
                ('선택한 설계', DESIGNS.get((conclusion.get('design') or {}).get('design'), '-')),
                ('집계 단위', a['unit_text']),
                ('n 정의', a['n_meaning']),
                ('짝지음·독립성', a['pairing']),
                ('차이 정의', '불량 − 정상 (단위는 각 항목의 측정 단위)'),
                ('검정 선택 규칙', '두 쪽 모두 정규 근사 가능 → 웰치 t (등분산 가정 안 함, 평균 차이 CI) · 아니면 만-휘트니 U '
                              '(중앙값 차이 부트스트랩 CI) · 각 쪽 3개 미만이면 추정·검정하지 않음'),
                ('진단', '샤피로–윌크·IQR 3배 극단값은 참고용 · 결과의 ‘선택 이유’에 표시'),
                ('다중 비교 보정', f'{CORRECTION} · 가족: 이 비교에서 검정한 항목 전체 · 보정 후 p ≥ 0.05면 ‘차이 있음’이 아님'),
                ('판정 규칙', RULE_TEXT),
                ('Δ', '; '.join(f"{r['name']} ±{num(r['delta'])} {r['unit']} ({r.get('delta_note') or '-'})"
                               for r in results if r.get('delta') is not None) or '-'),
                ('부트스트랩', f'재표집 {inf.BOOT}회 · 시드 {inf.SEED} · 백분위 구간'),
                ('도구 버전', inf.VERSION),
                ('입력 파일 (SHA-256)', '; '.join(f"{Path(e['path']).name} {str(e.get('sha256') or '')[:16]}…" for e in entries))]
        for r_i, (k, val) in enumerate(info):
            d.write(r_i, 0, k, head)
            d.write(r_i, 1, val, wrap)
    finally:
        book.close()


def save_report(project, entries, items, values, names, edits, reference=None, deltas=None, design='unconfirmed',
                observed=False):
    """Save the comparison.  observed=True: an observation record before any verdict (‘관찰값만 저장’) — the same
    values, no p, interval or verdict anywhere, names ending in ‘_관찰값만’, marked as such in every output."""
    results, conclusion = analyze(entries, items, values, names, edits, deltas, design, observed=observed)
    suffix = OBSERVED_SUFFIX if observed else ''
    if not any(r['level'] != 'na' for r in results):
        raise ValueError(conclusion['headline'])
    for e in entries:
        if e.get('status') == 'read' and file_digest(e['path']) != e['sha256']:
            raise ValueError(f"{Path(e['path']).name} 원본이 바뀌었습니다. 다시 읽은 뒤 저장하세요.")
    root = project.output_dir('comparison')
    ident = uuid.uuid4().hex
    target = check_output(root / (datetime.now().strftime('%Y%m%d_%H%M%S') + '_여러장_' + ident[:6] + suffix), (),
                          project)
    temp = root / ('.' + ident)
    temp.mkdir(parents=True)
    try:
        chart = chart_png(results, temp / '항목별_비교.png')
        write_workbook(temp / f'정상불량_측정값_비교{suffix}.xlsx', entries, items, values, results, conclusion, names, edits, chart)
        from suite import inference as inf
        images = [dict(side=e['side'], file=Path(e['path']).name, path=e['path'], sha256=e.get('sha256'),
                       values={it['key']: cell_value(values, edits, i, it, e) for it in items},
                       readings={it['key']: (values[i].get(it['key']) or {}).get('id') for it in items})
                  for i, e in enumerate(entries)]
        record = dict(schema=1, kind='group', case_id=project.id, created=datetime.now().isoformat(timespec='seconds'),
                      reference=Path(entries[reference]['path']).name if reference is not None else None,
                      items=[dict(it, name=item_name(it, names)) for it in items],
                      results=results, conclusion=conclusion, images=images,
                      difference_definition='불량 − 정상',
                      observed_only=bool(observed),
                      test=('검정 안 함 (판정 전 관찰 기록)' if observed else
                            '항목마다 규칙으로 선택: 정규 근사 가능 → 웰치 t(평균 차이 CI), 아니면 만-휘트니(중앙값 차이 '
                            f'부트스트랩 CI) · 각 쪽 {MIN_N}개 이상일 때만'),
                      design=dict(conclusion.get('design') or {},
                                  selected_design=DESIGNS.get(design, design),
                                  state=(conclusion['design'].get('analysis') or {}).get('state'),
                                  unit_of_analysis=(conclusion['design'].get('analysis') or {}).get('unit_text'),
                                  unit_shown=(conclusion['design'].get('analysis') or {}).get('unit_shown'),
                                  n_meaning=(conclusion['design'].get('analysis') or {}).get('n_meaning'),
                                  independent=bool((conclusion['design'].get('analysis') or {}).get('independent')),
                                  paired=False,
                                  **design_counts(entries, design),

                                  correction=f'{CORRECTION} (가족: 이 비교의 검정한 항목 전체)', alpha=ALPHA,
                                  verdict_rule=RULE_TEXT,
                                  deltas={r['name']: dict(delta=r.get('delta'), source=r.get('delta_note'), confirmed=r.get('delta_confirmed', False)) for r in results},
                                  bootstrap=dict(B=inf.BOOT, seed=inf.SEED, interval='percentile'),
                                  version=inf.VERSION,
                                  inputs=[dict(file=Path(e['path']).name, sha256=e.get('sha256')) for e in entries]),
                      n_definition=((conclusion.get('design') or {}).get('analysis') or {}).get('n_note'))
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
