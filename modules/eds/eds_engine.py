from __future__ import annotations
import csv, io, math, re, uuid
from datetime import datetime, timezone
from elements import symbol, normalize, mass_to_atomic, atomic_to_mass
from materials import builtins, process_hypotheses, DB_VERSION, STAGES
VERSION='2.1.0'
FIELDS=('mass','norm_mass','norm_atomic')
LABELS={'mass':'Mass Concentration/%','norm_mass':'Norm. mass Concentration/%','norm_atomic':'Norm. atomic Concentration/%'}
class InputError(ValueError): pass

def number(value, field='mass'):
 if value is None or value=='': return None
 if isinstance(value,bool): raise InputError('참/거짓은 농도값으로 사용할 수 없습니다.')
 text=str(value).strip().removesuffix('%').strip()
 if not text: return None
 if not re.fullmatch(r'[+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?',text): raise InputError(f'숫자 형식을 확인하세요: {str(value)[:35]} (소수점은 . 사용)')
 n=float(text)
 if not math.isfinite(n) or n>1e6: raise InputError('유한한 0 이상 농도값을 입력하세요.')
 if field!='mass' and n>100: raise InputError('정규화 농도는 100%를 넘을 수 없습니다.')
 return n

def prepare(rows,basis='auto',mode='advanced'):
 if mode not in ('simple','advanced'): raise InputError('입력 모드를 확인하세요.')
 if basis not in ('auto',*FIELDS): raise InputError('계산 기준을 확인하세요.')
 if not isinstance(rows,list) or len(rows)>150: raise InputError('최대 150행까지 입력할 수 있습니다.')
 clean=[];seen=set();warnings=[];critical=[]
 for i,row in enumerate(rows,1):
  if not isinstance(row,dict): raise InputError(f'{i}행 형식을 확인하세요.')
  if all(row.get(k) is None or (isinstance(row.get(k),str) and not row.get(k).strip()) for k in ('element',*FIELDS)): continue
  try: e=symbol(row.get('element',''))
  except ValueError as exc: raise InputError(f'{i}행: {exc}') from exc
  if e in seen: raise InputError(f'{i}행: {e}가 중복되었습니다. 동일 원소는 한 행에 입력하세요.')
  seen.add(e)
  r={'element':e}
  for field in FIELDS:
   try: r[field]=None if mode=='simple' and field!='mass' else number(row.get(field),field)
   except InputError as exc: raise InputError(f'{i}행 {LABELS[field]}: {exc}') from exc
  if all(r[f] is None for f in FIELDS): raise InputError(f'{i}행 {e}: 농도값을 입력하세요.')
  clean.append(r)
 if not clean: raise InputError('원소와 Mass 값을 한 행 이상 입력하세요.')
 totals={};complete={}
 for f in FIELDS:
  values=[r[f] for r in clean]
  totals[f]=sum(v for v in values if v is not None) if any(v is not None for v in values) else None
  if any(v is not None for v in values) and not all(v is not None for v in values): raise InputError(f'{LABELS[f]} 열이 일부만 입력되었습니다. 해당 열을 모두 입력하거나 비워 주세요. 빈칸은 0과 다릅니다.')
  if all(v is not None for v in values):
   if totals[f]<=0: raise InputError(f'{LABELS[f]} 합계는 0보다 커야 합니다.')
   complete[f]={r['element']:r[f] for r in clean}
 if mode=='simple': basis='mass'
 if basis=='auto': basis=next((f for f in ('norm_mass','mass','norm_atomic') if f in complete),None)
 if basis not in complete: raise InputError('선택한 계산 기준 열을 모든 원소에 입력하세요.')
 mass=atomic_to_mass(complete[basis]) if basis=='norm_atomic' else normalize(complete[basis])
 atomic=mass_to_atomic(mass)
 for f in ('norm_mass','norm_atomic'):
  if f in complete and abs(totals[f]-100)>.5:
   warnings.append(f'{LABELS[f]} 합계 {totals[f]:.3f}%를 계산용으로 100% 재정규화했습니다.')
   if abs(totals[f]-100)>10: critical.append(f'{LABELS[f]} 합계가 100%와 10%p 넘게 다릅니다.')
 if 'mass' in complete and not 95<=totals['mass']<=105: warnings.append(f'원본 Mass 합계 {totals["mass"]:.3f}%. 누락 원소·표준화·시료 조건을 확인하세요. 자동 불합격 기준은 아닙니다.')
 for f,values in complete.items():
  comparable=atomic_to_mass(values) if f=='norm_atomic' else normalize(values)
  diff=max(abs(mass[e]-comparable[e]) for e in mass)
  if diff>2: critical.append(f'{LABELS[f]}와 선택한 기준 간 최대 차이 {diff:.2f}%p. 독립 입력값을 확인하세요.')
 if 'Li' in seen: warnings.append('Li 정량은 장비·검출기 지원 여부를 확인해야 합니다.')
 if seen & {'B','C','N','O','F'}: warnings.append('경원소 정량은 검출기·흡수·표면 오염·시료 조건에 민감합니다.')
 if 'C' in seen: warnings.append('C는 카본 테이프·코팅·빔 오염에서 유래할 수 있습니다. 이물 고유 성분인지 확인하세요.')
 if seen & {'Ga','Pt','Au','Pd'}: warnings.append('Ga/Pt/Au/Pd는 FIB 또는 시료 코팅의 영향일 수 있습니다.')
 if 'Ba' in seen or 'Ti' in seen: warnings.append('Ba L선–Ti K선 중첩 가능성을 원 스펙트럼에서 확인하세요.')
 return dict(rows=clean,totals=totals,basis=basis,mode=mode,mass=mass,atomic=atomic,warnings=warnings,critical=critical)

def rank(mass,materials,limit=8):
 ranked=[]
 for m in materials:
  ref=m['composition'];keys=set(mass)|set(ref)
  distance=sum(abs(mass.get(e,0)-ref.get(e,0)) for e in keys)/2
  raw=max(0,100-distance)
  missing=[e for e in m.get('required',[]) if mass.get(e,0)<=0]
  score=min(raw,49.9) if missing else raw
  residual=[dict(element=e,measured=mass.get(e,0),reference=ref.get(e,0),delta=mass.get(e,0)-ref.get(e,0)) for e in sorted(keys,key=lambda e:mass.get(e,0),reverse=True)]
  ranked.append(dict(material=m,score=round(score,3),raw_score=round(raw,3),missing=missing,residual=residual))
 return sorted(ranked,key=lambda x:(-x['score'],x['material']['id']))[:limit]

def context_clean(context):
 if not isinstance(context,dict): raise InputError('시료 정보를 확인하세요.')
 out={k:str(context.get(k,'') or '').strip()[:(2000 if k=='note' else 160)] for k in ('sample','stage','process','kv','substrate','coating','exclude','note')}
 if out['kv']:
  try: kv=number(out['kv'])
  except InputError as exc: raise InputError('가속전압은 숫자로 입력하세요.') from exc
  if kv is None or not 0<kv<=100: raise InputError('가속전압을 0 초과 100 이하 kV로 입력하세요.')
  out['kv']=f'{kv:g}'
 if out['stage'] not in STAGES: out['stage']='미지정'
 out['demo']=bool(context.get('demo',False))
 return out

def analyze(rows,context=None,basis='auto',mode='simple',custom=None):
 p=prepare(rows,basis,mode); c=context_clean(context or {})
 if c['substrate'] not in ('','없음','미지정'): p['warnings'].append(f'기판({c["substrate"]})과 이물 신호가 섞일 수 있습니다. 정상 기판과 동일 조건으로 비교하세요.')
 if c['coating'] not in ('','없음','미지정'): p['warnings'].append(f'코팅({c["coating"]}) 성분이 포함될 수 있습니다. 자동 차감하지 않았습니다.')
 mats=builtins()+list(custom or []); ranked=rank(p['mass'],mats)
 for candidate in ranked:
  saved=candidate['material'].get('context')
  if saved and any((saved.get(k) or '')!=(c.get(k) or '') for k in ('kv','substrate','coating')):
   p['warnings'].append('사용자 기준 '+candidate['material']['name']+'의 kV·기판·코팅 조건이 현재 입력과 다릅니다.')
 top=ranked[0];gap=top['score']-ranked[1]['score'] if len(ranked)>1 else top['score']
 if p['critical']: status='입력 검토 필요'
 elif top['score']<75 or top['missing']: status='판정 보류 · 혼합물/DB 외 가능'
 elif gap<5: status='복수 후보 · 추가 분석 필요'
 else: status='조성 후보 · 확정 아님'
 excluded=[];sensitivity=None
 if c['exclude']:
  for text in re.split(r'[,;\s]+',c['exclude']):
   if not text: continue
   try: e=symbol(text)
   except ValueError as exc: raise InputError(f'제외 원소: {exc}') from exc
   if e not in p['mass']: raise InputError(f'제외 원소 {e}가 입력에 없습니다.')
   if e not in excluded: excluded.append(e)
  retained={e:v for e,v in p['mass'].items() if e not in excluded}
  if sum(retained.values())<=0: raise InputError('모든 성분을 제외할 수 없습니다.')
  sensitivity=dict(excluded=excluded,mass=normalize(retained),candidates=rank(normalize(retained),mats,3),note='사용자가 지정한 원소를 제외한 가정 비교입니다. 실제 기판·코팅 보정값이 아닙니다.')
 return dict(version=VERSION,db_version=DB_VERSION,result_id=uuid.uuid4().hex,created_at=datetime.now(timezone.utc).isoformat(),input=p,context=c,candidates=ranked,status=status,gap=round(gap,3),process_candidates=process_hypotheses(p['mass']),sensitivity=sensitivity,limitations=['유사도는 조성 거리 점수이며 정확도·확률이 아닙니다.','EDS 정량표만으로 결합 상태·결정상·유기물 종류·실제 발생원을 확정할 수 없습니다.','선택한 공정은 점수에 가산하지 않습니다. 공정 안내는 점검 가설입니다.','기본 DB는 이론·예시 조성입니다. 실측 자재 DB와 정상 기판 비교가 필요합니다.'])

def header_roles(cells):
 """Roles of a header row's columns ('element', a field, or 'skip'), or None when the row is not a header.
 A named column is never guessed: a header the program does not know, or two columns with the same meaning,
 stops the paste with the reason, so the user picks the columns instead."""
 from table_headers import role_of
 names=[c.strip() for c in cells]
 roles=[role_of(n) if n else 'skip' for n in names]
 if 'element' not in roles or roles.index('element')!=next(i for i,n in enumerate(names) if n): return None
 if roles.count('element')>1: raise InputError('Element 열이 둘 이상입니다. 원소 열 하나만 남겨 붙여넣으세요.')
 known=[r for r in roles if r in FIELDS]
 unknown=[n for n,r in zip(names,roles) if r is None]
 if unknown: raise InputError('머리글을 알 수 없는 열이 있습니다: '+', '.join(unknown[:3])+'. Mass·Norm. mass·Norm. atomic 열만 남기거나 이름을 확인하세요.')
 dup=sorted({LABELS[r] for r in known if known.count(r)>1})
 if dup: raise InputError('같은 뜻의 열이 둘 있습니다: '+', '.join(dup)+'. 쓸 열 하나만 남겨 붙여넣으세요.')
 if not known: raise InputError('농도 열(Mass·Norm. mass·Norm. atomic)을 머리글에서 찾지 못했습니다.')
 return roles

def parse_table(text):
 if not isinstance(text,str) or len(text)>200000: raise InputError('표 크기를 확인하세요.')
 # empty lines before/after the table go; the tabs that end a row stay (they mark its empty last cells)
 lines=text.lstrip('\ufeff').replace('\r\n','\n').replace('\r','\n').split('\n')
 while lines and not lines[0].strip(): lines.pop(0)
 while lines and not lines[-1].strip(): lines.pop()
 text='\n'.join(lines)
 if not text.strip(): raise InputError('붙여넣을 표가 없습니다.')
 records=list(csv.reader(io.StringIO(text),delimiter='\t' if '\t' in text else ','))
 roles=header_roles(records[0]) if records else None
 rows=[]
 if roles is not None:
  # A header row: each named column is read by its name, in whatever order the columns come.
  for i,values in enumerate(records[1:],2):
   if not any(v.strip() for v in values): continue
   if len(values)>len(roles) and any(v.strip() for v in values[len(roles):]): raise InputError(f'{i}행: 머리글보다 칸이 많습니다. 표를 다시 복사하세요.')
   row={'element':'',**{f:'' for f in FIELDS}}
   for role,value in zip(roles,values):
    if role in row: row[role]=value
   rows.append(row)
 else:
  for i,values in enumerate(records,1):
   if not any(v.strip() for v in values): continue
   if len(values) not in (2,4): raise InputError(f'{i}행: Element+Mass 2열 또는 전체 4열을 붙여넣으세요.')
   rows.append(dict(zip(('element',*FIELDS),values+['']*(4-len(values)))))
 mode='advanced' if any(str(r['norm_mass'] or '').strip() or str(r['norm_atomic'] or '').strip() for r in rows) else 'simple'
 p=prepare(rows,mode=mode)
 return dict(rows=p['rows'],mode=mode)

def demo_rows(name='silica'):
 refs={'silica':{'Si':43.9,'O':50.1,'C':3.0},'ITO':builtins()[next(i for i,x in enumerate(builtins()) if x['id']=='ITO')]['composition'],'steel':{'Fe':72,'Cr':18,'Ni':10}}
 return [dict(element=e,mass=round(v,4),norm_mass=None,norm_atomic=None) for e,v in refs.get(name,refs['silica']).items()]
