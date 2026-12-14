import sqlite3, json, uuid, html, csv, io
from pathlib import Path
from elements import normalize
from materials import SOURCES
from eds_engine import InputError, VERSION
class Store:
 def __init__(self,directory):
  self.path=Path(directory);self.path.mkdir(parents=True,exist_ok=True)
  self.db=sqlite3.connect(self.path/'eds.sqlite3')
  self.db.execute('CREATE TABLE IF NOT EXISTS history(id TEXT PRIMARY KEY, payload TEXT NOT NULL)')
  self.db.execute('CREATE TABLE IF NOT EXISTS refs(id TEXT PRIMARY KEY, payload TEXT NOT NULL)')
  self.db.execute('CREATE TABLE IF NOT EXISTS comparisons(id TEXT PRIMARY KEY, payload TEXT NOT NULL)')
  self.db.commit()
 def save(self,result):
  self.db.execute('INSERT OR REPLACE INTO history VALUES(?,?)',(result['result_id'],json.dumps(result,ensure_ascii=False)));self.db.commit();return result['result_id']
 def history(self): return [json.loads(r[0]) for r in self.db.execute('SELECT payload FROM history ORDER BY rowid DESC LIMIT 2000')]
 def delete(self,rid): self.db.execute('DELETE FROM history WHERE id=?',(rid,));self.db.commit()
 def refs(self): return [json.loads(r[0]) for r in self.db.execute('SELECT payload FROM refs ORDER BY rowid')]
 def reference(self,result,name,provenance):
  name=str(name).strip()[:120];provenance=str(provenance).strip()[:1000]
  if not name or not provenance: raise InputError('자재명과 확인 근거/출처를 모두 입력하세요.')
  if result['input']['critical']: raise InputError('입력 검토가 필요한 결과는 기준으로 등록할 수 없습니다.')
  comp=result['input']['mass']
  m=dict(id='user_'+uuid.uuid4().hex,name=name,family='사용자 자재',composition=comp,kind='사용자 실측 기준',origin=provenance,stages=[],checks='동일 kV·기판·코팅 조건을 확인하세요. 사용자 등록값은 인증 표준물질과 다릅니다.',source='user',note='등록 근거: '+provenance,required=[e for e,v in comp.items() if v>=1],context=result['context'])
  self.db.execute('INSERT INTO refs VALUES(?,?)',(m['id'],json.dumps(m,ensure_ascii=False)));self.db.commit();return m
 def delete_ref(self,rid): self.db.execute('DELETE FROM refs WHERE id=?',(rid,));self.db.commit()
 def close(self): self.db.close()
 def save_comparison(self,result):
  self.db.execute('INSERT OR REPLACE INTO comparisons VALUES(?,?)',(result['result_id'],json.dumps(result,ensure_ascii=False,allow_nan=False)));self.db.commit();return result['result_id']
 def comparison_history(self):
  out=[]
  for rid,payload in self.db.execute('SELECT id,payload FROM comparisons ORDER BY rowid DESC LIMIT 100'):
   r=json.loads(payload);out.append(dict(id=rid,created_at=r['created_at'],normal=r['normal']['context']['sample'],defects=[c['analysis']['context']['sample'] for c in r['comparisons']],
                                         state=r.get('history_state') or '확정'))   # older records were saved by hand
  return out
 def comparison_load(self,rid):
  row=self.db.execute('SELECT payload FROM comparisons WHERE id=?',(rid,)).fetchone()
  if not row: raise InputError('저장된 비교 이력을 찾을 수 없습니다.')
  return json.loads(row[0])
 def comparison_delete(self,rid):
  self.db.execute('DELETE FROM comparisons WHERE id=?',(rid,));self.db.commit()

def csv_safe(x):
 s=str(x)
 return "'"+s if s.lstrip().startswith(('=','+','-','@')) else s

def export_csv(result):
 s=io.StringIO();w=csv.writer(s)
 w.writerow(['EDS 성분 분석',VERSION]);w.writerow(['Sample',csv_safe(result['context']['sample'])]);w.writerow(['Status',result['status']]);w.writerow(['Basis',result['input']['basis']]);w.writerow(['Element','Input Mass/%','Input Norm.mass/%','Input Norm.atomic/%','Calculated wt%','Calculated at%'])
 for r in result['input']['rows']:
  e=r['element'];w.writerow([e,*[r[k] if r[k] is not None else '' for k in ('mass','norm_mass','norm_atomic')],result['input']['mass'][e],result['input']['atomic'][e]])
 w.writerow([]);w.writerow(['Candidate','Similarity score (not probability)','Type','Process material hypothesis','Missing required elements'])
 for c in result['candidates']: w.writerow([csv_safe(c['material']['name']),c['score'],c['material']['kind'],csv_safe(c['material']['origin']),','.join(c['missing'])])
 w.writerow([]);w.writerow(['Quality / limitations'])
 for msg in result['input']['critical']+result['input']['warnings']+result['limitations']: w.writerow([csv_safe(msg)])
 return '\ufeff'+s.getvalue()

def export_html(r):
 esc=lambda x: html.escape(str(x))
 rows=''.join('<tr><td>'+esc(c['material']['name'])+'</td><td>'+f'{c["score"]:.2f}'+'</td><td>'+esc(c['material']['kind'])+'</td><td>'+esc(c['material']['origin'])+'</td></tr>' for c in r['candidates'])
 comp=''.join(f'<tr><td>{esc(e)}</td><td>{v:.4f}</td><td>{r["input"]["atomic"][e]:.4f}</td></tr>' for e,v in r['input']['mass'].items())
 process=''.join(f'<li><b>{esc(p["title"])}</b> · {esc(p["where"])}<br>{esc(p["check"])}</li>' for p in r['process_candidates'])
 msgs=''.join('<li>'+esc(m)+'</li>' for m in r['input']['critical']+r['input']['warnings']+r['limitations'])
 sources=''.join(f'<li><a href="{esc(u)}">{esc(n)}</a></li>' for n,u in SOURCES.values())
 return f'''<!doctype html><html lang="ko"><meta charset="utf-8"><title>EDS 분석 보고서</title><style>body{{font:15px/1.7 'Malgun Gothic',sans-serif;max-width:1100px;margin:40px auto;padding:20px;color:#183044}}h1,h2{{color:#103d4b}}table{{border-collapse:collapse;width:100%}}td,th{{border:1px solid #d5e0e5;padding:10px;text-align:left}}th{{background:#eef5f6}}li{{margin:9px 0}}pre{{white-space:pre-wrap;word-break:break-word;background:#f6f8fa;padding:15px}}.notice{{padding:16px;background:#fff5db}}</style><h1>EDS 디스플레이 이물 분석</h1><p>시료: {esc(r['context']['sample'] or '미입력')} · {esc(r['created_at'])} · v{VERSION}</p><p class="notice">{esc(r['status'])} | 유사도는 확률이 아닙니다. {'가상 예제 데이터' if r['context']['demo'] else '사용자 입력 데이터'}</p><h2>물질 후보</h2><table><tr><th>디스플레이 물질 후보</th><th>유사도 /100</th><th>기준</th><th>확인할 자재·부품</th></tr>{rows}</table><h2>공정에서 확인할 항목</h2><p>원소 조합에 따른 점검 가설이며 실제 발생원 판정이 아닙니다.</p><ul>{process}</ul><h2>계산 조성</h2><p>계산 기준: {esc(r['input']['basis'])}</p><table><tr><th>원소</th><th>wt%</th><th>at%</th></tr>{comp}</table><h2>입력 점검과 한계</h2><ul>{msgs}</ul><h2>분석 조건 · 원본 · 민감도</h2><pre>{esc(json.dumps({'context':r['context'],'raw_rows':r['input']['rows'],'totals':r['input']['totals'],'sensitivity':r['sensitivity']},ensure_ascii=False,indent=2))}</pre><h2>참고 자료</h2><ul>{sources}</ul><p>기본 후보는 이론/예시 조성. 점검 가설은 공정 추론이며 특정 제조사의 실제 자재 사양이 아닙니다.</p></html>'''
