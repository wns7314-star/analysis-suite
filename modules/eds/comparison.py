"""Paired EDS comparisons. Missing observations are never inferred as zero."""
from __future__ import annotations
import copy, csv, html, io, json, re, uuid, math
from datetime import datetime, timezone
from eds_engine import analyze, InputError, FIELDS, VERSION
from storage import csv_safe

SCHEMA = 'eds-comparison-v2'
MAX_DEFECTS = 30
CONDITIONS = {'stage': '공정', 'kv': '가속전압', 'substrate': '기판', 'coating': '코팅'}
LIMITATIONS = [
    '차이 = 불량부 − 정상부. %p는 두 농도(%)의 차이이며 증가율(%)이 아닙니다.',
    '정규화 wt%와 at%는 각 시료를 각각 100%로 환산한 상대 조성입니다. 원소 목록·총량이 다르면 공통 원소값도 달라질 수 있습니다.',
    '미입력은 미검출 또는 0%를 뜻하지 않습니다. 양쪽에 값이 있는 원소만 차이를 계산합니다.',
    '정상부 조성을 빼서 순수 이물의 조성이나 함량을 구하지 않습니다. 후보는 각 시료의 전체 조성에서 독립적으로 추정합니다.',
    '후보 유사도는 정확도·확률이 아닙니다. 동일 조건의 표준시료·원 스펙트럼·추가 분석으로 확인하세요.',
    '이 화면은 시료 간 비교입니다. 불량 시료 순서는 시간 추세가 아니며 불량 판정 기준을 자동 설정하지 않습니다.',
]

def validate_project(project):
    """Validate document structure without discarding incomplete draft values."""
    if not isinstance(project, dict) or project.get('schema') != SCHEMA:
        raise InputError('정상·불량 비교 입력 파일 형식이 아닙니다.')
    defects = project.get('defects')
    if not isinstance(defects, list) or not 1 <= len(defects) <= MAX_DEFECTS:
        raise InputError(f'불량부는 1~{MAX_DEFECTS}개 시료를 입력하세요.')
    seen = set()
    def sample(s, label):
        if not isinstance(s, dict): raise InputError(f'{label}: 시료 형식을 확인하세요.')
        sid = s.get('id')
        if not isinstance(sid, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,80}', sid) or sid in seen:
            raise InputError('시료 ID가 없거나 중복되었습니다.')
        seen.add(sid)
        rows = s.get('rows')
        if not isinstance(rows, list) or len(rows) > 150:
            raise InputError(f'{label}: 최대 150행까지 입력할 수 있습니다.')
        clean = []
        for r in rows:
            if not isinstance(r, dict): raise InputError(f'{label}: 원소 행 형식을 확인하세요.')
            row = {k: r.get(k) for k in ('element', *FIELDS)}
            if any(v is not None and (isinstance(v, bool) or not isinstance(v, (str, int, float))) for v in row.values()):
                raise InputError(f'{label}: 원소와 농도에는 문자 또는 숫자를 입력하세요.')
            if any(isinstance(v, float) and not math.isfinite(v) for v in row.values()):
                raise InputError(f'{label}: 유한한 숫자를 입력하세요.')
            if any(isinstance(v, str) and len(v) > 200 for v in row.values()): raise InputError('원소 입력값이 너무 깁니다.')
            clean.append(row)
        mode, basis = s.get('mode', 'simple'), s.get('basis', 'auto')
        if mode not in ('simple', 'advanced') or basis not in ('auto', *FIELDS): raise InputError(f'{label}: 입력 모드·계산 기준을 확인하세요.')
        context = s.get('context', {})
        if not isinstance(context, dict): raise InputError(f'{label}: 측정 조건을 확인하세요.')
        out = {}
        for k in ('sample', 'stage', 'process', 'kv', 'substrate', 'coating', 'exclude', 'note'):
            v = context.get(k, '')
            if v is None: v = ''
            if isinstance(v, bool) or not isinstance(v, (str, int, float)): raise InputError(f'{label}: 측정 조건 형식을 확인하세요.')
            out[k] = str(v)[:2000 if k == 'note' else 160]
        out['demo'] = context.get('demo') is True
        return dict(id=sid, rows=clean, mode=mode, basis=basis, context=out)
    normal = sample(project.get('normal'), '정상부')
    return dict(schema=SCHEMA, normal=normal, defects=[sample(s, f'불량부 {i}') for i, s in enumerate(defects, 1)])

def compare(project, custom=None):
    project = validate_project(project)
    analyzed, errors = [], []
    for i, s in enumerate([project['normal'], *project['defects']]):
        role = '정상부' if i == 0 else f'불량부 {i}'
        c = copy.deepcopy(s['context']); c['sample'] = c['sample'].strip() or role
        try:
            r = analyze(s['rows'], c, s['basis'], s['mode'], custom)
            r['sample_id'] = s['id']; analyzed.append(r)
        except (ValueError, TypeError) as e:
            errors.append(f'{role} ({c["sample"]}): {e}')
    if errors: raise InputError('\n'.join(errors))
    normal = analyzed[0]
    n_raw = {r['element']: r['mass'] for r in normal['input']['rows']}
    comparisons = []
    for defect in analyzed[1:]:
        d_raw = {r['element']: r['mass'] for r in defect['input']['rows']}
        nm, dm = normal['input']['mass'], defect['input']['mass']
        pairs = []
        for e in sorted(set(nm) | set(dm)):
            row = dict(element=e, presence='both' if e in nm and e in dm else ('normal_only' if e in nm else 'defect_only'))
            for kind, n, d in [('mass', nm, dm), ('atomic', normal['input']['atomic'], defect['input']['atomic']), ('raw', n_raw, d_raw)]:
                a, b = n.get(e), d.get(e)
                delta = b - a if a is not None and b is not None else None
                if delta is not None and abs(delta) < 1e-10: delta = 0.0
                row[kind] = dict(normal=a, defect=b, delta=delta)
            pairs.append(row)
        mismatch, unknown = [], []
        for key, label in CONDITIONS.items():
            a, b = normal['context'][key], defect['context'][key]
            if a in ('', '미지정') or b in ('', '미지정'): unknown.append(label)
            elif a != b: mismatch.append(f'{label}: 정상부 {a} / 불량부 {b}')
        warning = []
        if mismatch: warning.append('측정 조건 불일치 — ' + '; '.join(mismatch) + '. 조성 차이를 이물 영향으로 단정하지 마세요.')
        if unknown: warning.append('조건 확인 필요 — ' + ', '.join(unknown) + ' 미입력/미지정.')
        if set(nm) != set(dm): warning.append('원소 입력 목록이 다릅니다. 미입력은 0으로 처리하지 않았으며, 정규화 기준 차이를 확인하세요.')
        if normal['input']['basis'] != defect['input']['basis']: warning.append('시료별 계산 입력 기준이 다릅니다. 환산된 wt%/at%와 원본 입력을 함께 확인하세요.')
        if normal['input']['critical'] or defect['input']['critical']: warning.append('입력 검토가 필요한 시료가 있습니다. 비교값을 최종 판단에 사용하기 전에 입력을 확인하세요.')
        if not any(r['presence'] == 'both' for r in pairs): warning.append('공통 입력 원소가 없어 농도 차이를 계산할 수 없습니다.')
        if any(r['context']['exclude'] for r in (normal, defect)): warning.append('비교표는 제외 가정을 적용하지 않은 전체 조성입니다.')
        changed = sorted((r for r in pairs if r['mass']['delta'] is not None), key=lambda r: abs(r['mass']['delta']), reverse=True)
        comparisons.append(dict(sample_id=defect['sample_id'], analysis=defect, rows=pairs,
            condition_status='mismatch' if mismatch else ('incomplete' if unknown else 'matched'), warnings=warning,
            common_count=len(changed), normal_only=[r['element'] for r in pairs if r['presence']=='normal_only'],
            defect_only=[r['element'] for r in pairs if r['presence']=='defect_only'],
            max_common_delta=changed[0] if changed else None))
    return dict(schema='eds-comparison-result-v2', version=VERSION, result_id=uuid.uuid4().hex,
        created_at=datetime.now(timezone.utc).isoformat(), project=project, normal=normal,
        comparisons=comparisons, limitations=LIMITATIONS)

def export_comparison_csv(r):
    buf = io.StringIO(); w = csv.writer(buf)
    w.writerow(['EDS Compare Studio', VERSION, '정상·불량 비교'])
    w.writerow(['정상부', csv_safe(r['normal']['context']['sample'])])
    w.writerow(['불량부 번호','불량부명','Element','입력 구분','정상 원본 Mass/%','불량 원본 Mass/%','차이 원본 Mass/%p','정상 wt%','불량 wt%','차이 wt%p','정상 at%','불량 at%','차이 at%p'])
    for i, c in enumerate(r['comparisons'], 1):
        for row in c['rows']:
            w.writerow([i, csv_safe(c['analysis']['context']['sample']), row['element'], row['presence'], *[row[k][v] for k in ('raw','mass','atomic') for v in ('normal','defect','delta')]])
    w.writerow([]); w.writerow(['시료 구분','시료명','계산 기준','원본 Mass 합계','Norm. mass 합계','Norm. atomic 합계','순위','물질 후보','유사도 (확률 아님)','상태'])
    samples = [('정상부', r['normal'])] + [(f'불량부 {i}', c['analysis']) for i,c in enumerate(r['comparisons'],1)]
    for role,a in samples:
        for j,c in enumerate(a['candidates'][:5],1):
            w.writerow([role,csv_safe(a['context']['sample']),a['input']['basis'],*[a['input']['totals'][f] for f in FIELDS],j,csv_safe(c['material']['name']),c['score'],a['status']])
        w.writerow([role,'측정 조건',csv_safe(json.dumps(a['context'],ensure_ascii=False))])
        for msg in a['input']['critical']+a['input']['warnings']: w.writerow([role,'입력 점검',csv_safe(msg)])
        w.writerow([role,'원본 입력','Element',*FIELDS])
        for row in a['input']['rows']: w.writerow([role,'원본 입력',row['element'],*[row[f] for f in FIELDS]])
    for i,c in enumerate(r['comparisons'],1):
        for msg in c['warnings']: w.writerow([f'불량부 {i}','비교 점검',csv_safe(msg)])
    for msg in r['limitations']: w.writerow(['해석 안내',msg])
    return '\ufeff'+buf.getvalue()

def export_comparison_html(r):
    esc = lambda x: html.escape(str(x))
    num = lambda v: '— (미입력)' if v is None else f'{v:.4f}'
    out = ['<!doctype html><html lang="ko"><meta charset="utf-8"><title>EDS Compare Studio · 비교 보고서</title><style>body{font:14px/1.7 "Malgun Gothic",sans-serif;max-width:1200px;margin:32px auto;padding:20px;color:#183448}table{border-collapse:collapse;width:100%;margin:16px 0}td,th{border:1px solid #ccd8df;padding:8px;text-align:left}th{background:#eef4f7}pre{white-space:pre-wrap;overflow-wrap:anywhere}li{margin:6px 0}.scroll{overflow:auto}@media print{body{margin:0;padding:0}h2,h3{break-after:avoid}tr{break-inside:avoid}}</style>']
    out += ['<h1>EDS Compare Studio · 정상부·불량부 비교</h1>',f'<p>v{VERSION} · {esc(r["created_at"])} · 정상부: {esc(r["normal"]["context"]["sample"])}</p>']
    out += ['<ul>'+''.join(f'<li>{esc(m)}</li>' for m in r['limitations'])+'</ul>']
    for i,c in enumerate(r['comparisons'],1):
        out += [f'<h2>불량부 {i} — {esc(c["analysis"]["context"]["sample"])}</h2>', '<ul>'+''.join(f'<li>{esc(m)}</li>' for m in c['warnings'])+'</ul>']
        for kind,label in [('mass','정규화 질량 wt%'),('atomic','정규화 원자 at%'),('raw','원본 Mass/%')]:
            out += [f'<h3>{label}</h3><table><tr><th>원소</th><th>정상부</th><th>불량부</th><th>차이 (%p)</th></tr>']
            for row in c['rows']:
                out += ['<tr><td>'+esc(row['element'])+'</td>'+''.join('<td>'+num(row[kind][v])+'</td>' for v in ('normal','defect','delta'))+'</tr>']
            out += ['</table>']
    for role,a in [('정상부',r['normal'])]+[(f'불량부 {i}',c['analysis']) for i,c in enumerate(r['comparisons'],1)]:
        out += [f'<h2>{role}: {esc(a["context"]["sample"])}</h2><p>{esc(a["status"])} · 계산 기준 {esc(a["input"]["basis"])}</p><table><tr><th>순위</th><th>후보</th><th>유사도</th><th>확인할 항목</th></tr>']
        for i,c in enumerate(a['candidates'][:5],1): out += [f'<tr><td>{i}</td><td>{esc(c["material"]["name"])}</td><td>{c["score"]:.3f}</td><td>{esc(c["material"]["checks"])}</td></tr>']
        out += ['</table><ul>'+''.join(f'<li>{esc(m)}</li>' for m in a['input']['critical']+a['input']['warnings'])+'</ul>', '<h3>원본 입력·조건·합계</h3><pre>'+esc(json.dumps(dict(context=a['context'],rows=a['input']['rows'],totals=a['input']['totals']),ensure_ascii=False,indent=2))+'</pre>']
    return ''.join(out)+'</html>'
