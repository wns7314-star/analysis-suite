'use strict';
/* Independent paired workspace; the single-sample workflow remains available. */
(() => {
 const C={project:null,active:null,result:null,selected:null,basis:'mass',query:'',changed:false,dirty:false,revision:0};
 const uid=()=> 's_'+crypto.randomUUID().replaceAll('-','');
 const clone=x=>JSON.parse(JSON.stringify(x));
 const blankRow=()=>({element:'',mass:'',norm_mass:'',norm_atomic:''});
 const makeSample=(name)=>({id:uid(),rows:Array.from({length:4},blankRow),mode:'simple',basis:'auto',context:{sample:name,stage:'미지정',process:'',kv:'',substrate:'미지정',coating:'미지정',note:'',exclude:'',demo:false}});
 const makeProject=()=>({schema:'eds-comparison-v2',normal:makeSample('정상부'),defects:[makeSample('불량부 1')]});
 const samples=()=>[C.project.normal,...C.project.defects];
 const sample=id=>samples().find(s=>s.id===id);
 const label=s=>s.context.sample.trim()|| (s===C.project.normal?'정상부':'이름 미입력');
 const mark=()=>{C.revision++;C.dirty=true;C.result=null;$('#comparison-content').innerHTML='<div class="empty">입력값이 변경되었습니다. ‘정상·불량 비교 분석’을 다시 실행해 주세요.</div>';$('#cmp-save-status').textContent='저장 전 변경사항 있음';};
 // the result on screen was computed from the input being edited now (not one opened from the history)
 const ownResult=()=>!!C.result&&C.result.from_input===C.revision;
 const confirmReplace=async()=>!C.dirty||await ask('현재 비교 입력 전체를 바꿀까요? 필요한 입력은 먼저 저장하세요.','바꾸기');
 const roleLabel=s=>s===C.project.normal?'정상부':`불량부 ${C.project.defects.indexOf(s)+1}`;
 const inputFields=['sample','stage','process','kv','substrate','coating','note','exclude'];
 const filled=s=>s.rows.some(r=>r.element||fields.some(f=>r[f]!==''&&r[f]!==null&&r[f]!==undefined));
 function options(values,current){return values.map(v=>`<option ${v===current?'selected':''}>${esc(v)}</option>`).join('');}
 function setProject(p){C.project=p;C.active=p.defects[0].id;mark();renderInputs();}
 function renderTabs(){
  $('#cmp-count').textContent=`불량부 ${C.project.defects.length}건 / 최대 30건`;
  $('#cmp-tabs').innerHTML=C.project.defects.map((s,i)=>`<button type="button" role="tab" aria-selected="${s.id===C.active}" data-action="select" data-id="${s.id}" class="${s.id===C.active?'active':''}"><span>${String(i+1).padStart(2,'0')}</span> ${esc(label(s))}</button>`).join('');
  $('#cmp-add').disabled=C.project.defects.length>=30;
 }
 function renderInputs(){renderTabs();renderEditor('normal');renderEditor('defect');}
 function renderEditor(role){
  const s=role==='normal'?C.project.normal:sample(C.active), normal=role==='normal';
  const host=$('#cmp-'+role);host.dataset.sampleId=s.id;
  host.innerHTML=`<div class="cmp-editor-heading"><div><span class="cmp-role ${normal?'normal':'defect'}">${roleLabel(s)}${normal?' · 비교 기준':''}</span><h2>${normal?'정상부 입력':'불량부 입력'}</h2></div><div>${!normal?'<button data-action="duplicate">복제</button> <button data-action="delete" '+(C.project.defects.length===1?'disabled':'')+'>삭제</button>':''}</div></div>
   <div class="studio-editor-toolbar"><label class="cmp-name">시료명<input data-context="sample" maxlength="160" value="${esc(s.context.sample)}" placeholder="시료 이름을 입력하세요"></label>
   <div class="cmp-editor-tools"><label class="studio-mode-label">입력 방식<select data-mode aria-label="${normal?'정상부':'불량부'} 입력 모드"><option value="simple" ${s.mode==='simple'?'selected':''}>간편 입력 · 원소 + Mass</option><option value="advanced" ${s.mode==='advanced'?'selected':''}>상세 입력 · 4개 항목</option></select></label><button data-action="paste">표 붙여넣기</button><button data-action="csv">CSV 가져오기</button></div></div>
   <div class="studio-mode-guide"><span>${s.mode==='simple'?'간편 입력: 원소와 Mass를 입력하면 정규화 질량·원자 농도를 자동 계산합니다.':'상세 입력: 4개 항목을 직접 입력합니다. 사용할 농도 열은 모든 원소에 입력하세요.'}</span><label>계산 기준<select data-cmp-basis ${s.mode==='simple'?'disabled':''}>${[['auto','자동 선택'],['mass','Mass'],['norm_mass','Norm. mass'],['norm_atomic','Norm. atomic']].map(([v,t])=>`<option value="${v}" ${s.basis===v?'selected':''}>${t}</option>`).join('')}</select></label></div>
   <div class="cmp-scroll"><table class="cmp-input-table"><thead><tr><th>Element<small>기호 · 한글 / English</small></th><th>Mass / %<small>직접 입력</small></th><th title="Norm. mass Concentration/%">Norm. mass / %<small>${s.mode==='simple'?'자동 계산':'직접 입력'}</small></th><th title="Norm. atomic Concentration/%">Norm. atomic / %<small>${s.mode==='simple'?'자동 계산':'직접 입력'}</small></th><th></th></tr></thead><tbody>${s.rows.map((r,i)=>rowHTML(r,i,s)).join('')}</tbody><tfoot><tr><th>합계</th>${fields.map(f=>`<td data-total="${f}">—</td>`).join('')}<td></td></tr></tfoot></table></div>
   <div class="cmp-under-table"><button data-action="add-row">＋ 원소 행 추가</button><span class="muted">빈칸 ≠ 0 · 원소명 검색 가능</span></div>
   <details class="cmp-conditions"><summary>측정 조건 · 계산 기준 <span class="muted">시료별 설정</span></summary>
   ${!normal?'<button data-action="copy-conditions" class="cmp-copy">정상부 측정 조건 복사</button>':''}
   <div class="cmp-fields"><label>공정<select data-context="stage">${options(config.stages,s.context.stage)}</select></label><label>가속전압 / kV<input data-context="kv" inputmode="decimal" value="${esc(s.context.kv)}" placeholder="예: 10"></label><label>기판<select data-context="substrate">${options(['미지정','유리','Si','폴리머','금속','없음'],s.context.substrate)}</select></label><label>코팅<select data-context="coating">${options(['미지정','없음','Carbon','Au/Pd','Pt','기타'],s.context.coating)}</select></label><label>라인 · 설비 / Lot<input data-context="process" maxlength="160" value="${esc(s.context.process)}"></label></div><label class="note-label">측정 메모<input data-context="note" maxlength="2000" value="${esc(s.context.note)}"></label>${s.context.exclude?`<p class="warning">이전 제외 가정: ${esc(s.context.exclude)}. 비교는 전체 조성 기준입니다.</p>`:''}</details>`;
  updateSums(host,s);
 }
 function rowHTML(r,i,s){const e=getElement(r.element||'');return `<tr data-row="${i}"><td><input class="cmp-element" data-field="element" role="combobox" aria-autocomplete="list" autocomplete="off" aria-label="원소 선택" value="${esc(e?.label||r.element||'')}" placeholder="Si · 규소 / Silicon"></td>${fields.map(f=>`<td><input data-field="${f}" aria-label="${f}" inputmode="decimal" ${s.mode==='simple'&&f!=='mass'?'readonly':''} value="${esc(r[f]??'')}" placeholder="${s.mode==='simple'&&f!=='mass'?'자동':'값'}"></td>`).join('')}<td><button data-action="remove-row" data-row-index="${i}" aria-label="원소 행 삭제">×</button></td></tr>`;}
 function updateSums(host,s){
  const data=s.rows.filter(r=>r.element||r.mass!==''&&r.mass!=null);
  const total=data.reduce((v,r)=>v+(numeric(r.mass)??0),0);
  const valid=data.length&&total>0&&data.every(r=>getElement(r.element)?.supported&&numeric(r.mass)!==null)&&new Set(data.map(r=>getElement(r.element)?.symbol)).size===data.length;
  const mol=valid?data.reduce((v,r)=>v+numeric(r.mass)/getElement(r.element).weight,0):0;
  if(s.mode==='simple')host.querySelectorAll('[data-row]').forEach(tr=>{const r=s.rows[Number(tr.dataset.row)],e=getElement(r.element);for(const f of ['norm_mass','norm_atomic'])tr.querySelector(`[data-field="${f}"]`).value=valid&&e&&numeric(r.mass)!==null?(f==='norm_mass'?numeric(r.mass)/total*100:numeric(r.mass)/e.weight/mol*100).toFixed(4):'';});
  for(const f of fields){const vals=[...host.querySelectorAll(`[data-field="${f}"]`)].map(x=>numeric(x.value)).filter(v=>v!==null);host.querySelector(`[data-total="${f}"]`).textContent=vals.length?fmt(vals.reduce((a,b)=>a+b,0),3)+' %':'—';}
 }
 function rowData(s){return s.rows.map(r=>({...r,element:getElement(r.element)?.symbol||r.element,norm_mass:s.mode==='simple'?null:r.norm_mass,norm_atomic:s.mode==='simple'?null:r.norm_atomic}));}
 function snapshot(){const p=clone(C.project);[p.normal,...p.defects].forEach(s=>s.rows=rowData(s));return p;}
 async function runCompare(){
  const rev=C.revision,b=$('#cmp-run');b.disabled=true;b.textContent='비교 분석 중…';
  try{const r=await api('compare',{project:snapshot()});if(rev!==C.revision)throw Error('분석 중 입력값이 변경되었습니다. 다시 비교 분석해 주세요.');r.from_input=rev;C.result=r;C.selected=r.comparisons[0].sample_id;C.basis='mass';C.query='';C.changed=false;renderComparison();go('comparison');}
  finally{b.disabled=false;b.textContent='정상·불량 비교 분석 →';}
 }
 function numberCell(v,delta=false){if(v===null||v===undefined)return '<span class="cmp-missing">—</span>';const cls=delta?(v>1e-8?'cmp-up':v< -1e-8?'cmp-down':''):'';return `<span class="${cls}">${delta&&v>1e-8?'+':''}${fmt(v,3)}</span>`;}
 const conditionLabel=s=>({matched:'입력 조건 일치',incomplete:'조건 확인 필요',mismatch:'조건 불일치'}[s]);
 function allElements(){return [...new Set(C.result.comparisons.flatMap(c=>c.rows.map(r=>r.element)))].sort();}
 function matches(e){const q=C.query.toLowerCase();return !q||(getElement(e)?.label||e).toLowerCase().includes(q);}
 // a result opened from the history: which database it was computed with, and one click to compute it on today's
 function dbBasis(r){
  if(!r.from_history)return '';
  const b=r.db_basis,when=b&&b.at?new Date(b.at).toLocaleString('ko-KR'):'';
  const what=b?`DB ${esc(b.db_version)} · 사용자 기준 ${b.user_refs}개${when?' · '+when:''}`:'이전 버전에서 저장되어 DB 기록 없음';
  const now=r.db_changed?`<b class="db-changed">지금 DB와 다를 수 있음</b> (지금: DB ${esc(r.db_now.db_version)} · 사용자 기준 ${r.db_now.user_refs}개)`:'지금 DB와 같음';
  return `<div class="db-basis" id="cmp-db-basis"><span class="pill">저장 당시 DB 기준</span><span>${what} — ${now}</span><button data-cmp-action="rerun" id="cmp-rerun">현재 DB로 다시 분석</button></div>`;}
 function renderComparison(){
  if(!C.result)return;
  const r=C.result, sel=r.comparisons.find(c=>c.sample_id===C.selected)||r.comparisons[0];C.selected=sel.sample_id;
  $('#comparison-content').className='';
  $('#comparison-content').innerHTML=`<div class="cmp-result-heading"><div><span class="eyebrow">NORMAL vs DEFECT · ${r.comparisons.length} SAMPLES</span><h2>정상부와 다른 점을 한눈에</h2><p class="muted">정상부: ${esc(r.normal.context.sample)} · ${new Date(r.created_at).toLocaleString('ko-KR')}${[r.normal,...r.comparisons.map(c=>c.analysis)].some(a=>a.context.demo)?' · 가상 예제 (실측 아님)':''}</p>${dbBasis(r)}</div><button data-cmp-action="edit">입력 수정</button></div>
  <div class="cmp-summary-scroll studio-all-candidates"><table class="cmp-summary"><thead><tr><th>시료</th><th>1위 물질 후보 / 유사도</th><th>정상부 대비 최대 차이</th><th>조건 · 입력 점검</th></tr></thead><tbody>
  <tr class="cmp-normal-summary"><td><b>정상부</b><small>${esc(r.normal.context.sample)}</small></td><td>${esc(r.normal.candidates[0].material.name)} <b>${fmt(r.normal.candidates[0].score,1)}</b><small>${esc(r.normal.status)}</small></td><td>비교 기준</td><td>${r.normal.input.critical.length?'입력 검토 필요':'기준 시료'}<small>입력 경고 ${r.normal.input.warnings.length}건</small></td></tr>
  ${r.comparisons.map((c,i)=>{const a=c.analysis,m=c.max_common_delta;return `<tr class="${c.sample_id===C.selected?'cmp-selected':''}"><td><button data-cmp-action="select-result" data-id="${c.sample_id}" aria-pressed="${c.sample_id===C.selected}">불량부 ${i+1} · ${esc(a.context.sample)}</button></td><td>${esc(a.candidates[0].material.name)} <b>${fmt(a.candidates[0].score,1)}</b><small>${esc(a.status)}</small></td><td>${m?`${esc(m.element)} ${numberCell(m.mass.delta,true)} %p`:'공통 원소 없음'}<small>공통 입력 원소의 정규화 wt% 기준</small></td><td>${conditionLabel(c.condition_status)}<small>${a.input.critical.length?'입력 검토 필요 · ':''}입력 경고 ${a.input.warnings.length}건</small></td></tr>`;}).join('')}</tbody></table></div>
  <div class="cmp-reading-note"><b>차이 = 불량부 − 정상부 (%p)</b> · 정규화 조성의 차이이며 순수 이물 성분이나 불량률이 아닙니다. ‘—’는 해당 값 미입력입니다. 유사도는 정확도·확률이 아닙니다.</div>
  <div class="card cmp-comparison-card"><div class="cmp-controls"><div class="segmented">${[['mass','정규화 wt%'],['atomic','정규화 at%'],['raw','원본 Mass']].map(([v,t])=>`<button data-cmp-action="basis" data-value="${v}" aria-pressed="${C.basis===v}" class="${C.basis===v?'active':''}">${t}</button>`).join('')}</div><input id="cmp-filter" value="${esc(C.query)}" placeholder="원소 검색 (예: Fe, 철)" aria-label="비교 원소 검색"><label class="cmp-check"><input id="cmp-changed" type="checkbox" ${C.changed?'checked':''}>입력·수치 차이만</label></div><div id="cmp-matrix"></div></div>
  <div class="card"><div class="card-head"><h2>선택한 불량부 상세 비교</h2><select id="cmp-result-select" aria-label="상세 비교할 불량부">${r.comparisons.map((c,i)=>`<option value="${c.sample_id}" ${c.sample_id===sel.sample_id?'selected':''}>${i+1}. ${esc(c.analysis.context.sample)}</option>`).join('')}</select></div><div id="cmp-pair"></div></div>
  <div class="cmp-candidate-panels">${candidatePanel(r.normal,'정상부',r.normal.sample_id)}${candidatePanel(sel.analysis,'선택한 불량부',sel.sample_id)}</div>
  <details class="card cmp-full-notes"><summary>전체 시료의 입력 점검 · 비교 해석 안내</summary>${[r.normal,...r.comparisons.map(c=>c.analysis)].map((a,i)=>`<h3>${i===0?'정상부':`불량부 ${i}`} · ${esc(a.context.sample)}</h3><p>계산 기준 ${esc(a.input.basis)} / 원본 합계 ${fields.map(f=>`${f}: ${fmt(a.input.totals[f],3)}`).join(' · ')}</p>${a.input.critical.map(m=>`<p class="warning critical">${esc(m)}</p>`).join('')}${a.input.warnings.map(m=>`<p class="warning">${esc(m)}</p>`).join('')}`).join('')}${r.comparisons.map(c=>`<h3>비교 점검 · ${esc(c.analysis.context.sample)}</h3>${c.warnings.map(m=>`<p>${esc(m)}</p>`).join('')}`).join('')}<ul>${r.limitations.map(m=>`<li>${esc(m)}</li>`).join('')}</ul></details>
  <div class="report-actions"><button data-cmp-action="save-history" class="primary" ${r.history_state==='확정'?'disabled':''}>${r.history_state==='확정'?'이력에 확정 저장됨':'이력에 확정으로 저장'}</button><div>${['html','csv','json'].map(f=>`<button data-cmp-action="export" data-format="${f}">비교 ${f==='html'?'보고서 HTML':f.toUpperCase()}</button>`).join(' ')} <button data-cmp-action="edit">입력 수정</button></div></div>
  <p class="muted">이 결과는 이력에 자동으로 남았습니다 (${esc(r.history_state||'미검증')}). 보고서는 서버가 저장 폴더에 바로 저장하고, 위쪽에 전체 경로와 ‘폴더 열기’가 보입니다.</p>
  <details class="card" id="cmp-result-history" open><summary>비교 이력 — 저장된 결과를 그대로 다시 엽니다</summary><div id="cmp-result-history-list"></div></details>`;
  renderMatrix();renderPair();renderStudioOverview();loadCmpHistory().catch(error);
 }
 function renderStudioOverview(){
  const r=C.result,c=r.comparisons.find(x=>x.sample_id===C.selected);
  const terms=c.rows.filter(x=>x.mass.delta!==null).sort((a,b)=>Math.abs(b.mass.delta)-Math.abs(a.mass.delta)).slice(0,3);
  const heading=$('.cmp-result-heading');
  heading.insertAdjacentHTML('afterend',`<div class="studio-overview"><div><span class="cmp-role normal">비교 기준</span><h3>${esc(r.normal.context.sample||'정상부')}</h3><small>정상부 · ${r.normal.input.mode==='simple'?'간편 입력':'상세 입력'}</small></div><div><span class="cmp-role">선택한 불량부</span><h3>${esc(c.analysis.context.sample)}</h3><small>불량부 ${r.comparisons.indexOf(c)+1} / 전체 ${r.comparisons.length}개 · ${c.analysis.input.mode==='simple'?'간편 입력':'상세 입력'}</small></div><div><span class="cmp-role defect">조건 확인</span><h3>${conditionLabel(c.condition_status)}</h3><small>시료별 kV · 공정 · 기판 · 코팅 점검</small></div></div><div class="studio-delta"><b>선택 시료 요약</b>${terms.length?terms.map(x=>`<span>${esc(x.element)} <strong>${numberCell(x.mass.delta,true)} %p</strong></span>`).join(''):'<span>공통 입력 원소가 없어 차이를 계산하지 않습니다.</span>'}<small>정규화 wt% 기준 · 불량부 − 정상부</small></div>`);
  const matrix=$('.cmp-comparison-card'), overview=$('.studio-all-candidates');matrix.after(overview);
 }
 function renderMatrix(){
  const r=C.result,k=C.basis,unit=k==='mass'?'wt%':k==='atomic'?'at%':'Mass/%';
  const rows=allElements().filter(e=>matches(e)).filter(e=>!C.changed||r.comparisons.some(c=>{const row=c.rows.find(x=>x.element===e);return row&&(row.presence!=='both'||(row[k].normal===null)!==(row[k].defect===null)||row[k].delta!==null&&Math.abs(row[k].delta)>1e-8);}));
  const nvals=k==='raw'?Object.fromEntries(r.normal.input.rows.map(x=>[x.element,x.mass])):r.normal.input[k];
  $('#cmp-matrix').innerHTML=`<h3>전체 시료 비교표 <span class="muted">${unit} · 모든 불량부를 가로로 비교</span></h3><div class="cmp-matrix-scroll"><table class="cmp-matrix"><thead><tr><th rowspan="2">원소</th><th rowspan="2" class="cmp-normal-col">정상부<small>${esc(r.normal.context.sample)}</small></th>${r.comparisons.map((c,i)=>`<th colspan="2">불량부 ${i+1}<small>${esc(c.analysis.context.sample)}</small></th>`).join('')}</tr><tr>${r.comparisons.map(()=>'<th>값</th><th>차이 (%p)</th>').join('')}</tr></thead><tbody>${rows.length?rows.map(e=>`<tr><th title="${esc(getElement(e)?.label||e)}">${e}</th><td class="cmp-normal-col">${numberCell(nvals[e])}</td>${r.comparisons.map(c=>{const a=c.rows.find(x=>x.element===e)?.[k];return `<td>${numberCell(a?.defect)}</td><td>${numberCell(a?.delta,true)}</td>`;}).join('')}</tr>`).join(''):`<tr><td colspan="${2+r.comparisons.length*2}">조건에 맞는 원소가 없습니다.</td></tr>`}</tbody></table></div><p class="muted">${k==='raw'?'원본 Mass가 입력된 경우에만 표시합니다. 원자% 등에서 환산한 값을 원본으로 표시하지 않습니다.':'각 시료를 각각 100%로 환산합니다. 입력 원소 목록이 다르면 정규화값 해석에 주의하세요.'} ‘—’를 0%로 해석하지 마세요.</p>`;
 }
 function renderPair(){
  const c=C.result.comparisons.find(c=>c.sample_id===C.selected),k=C.basis;
  const rows=c.rows.filter(r=>matches(r.element)).filter(r=>!C.changed||r.presence!=='both'||(r[k].normal===null)!==(r[k].defect===null)||r[k].delta!==null&&Math.abs(r[k].delta)>1e-8).sort((a,b)=>Math.abs(b[k].delta??0)-Math.abs(a[k].delta??0));
  $('#cmp-pair').innerHTML=`<div class="cmp-pair-facts"><span>공통 입력 <b>${c.common_count}개</b></span><span>불량부에만 입력 <b>${esc(c.defect_only.join(', ')||'없음')}</b></span><span>정상부에만 입력 <b>${esc(c.normal_only.join(', ')||'없음')}</b></span></div>${c.warnings.map(m=>`<p class="warning">${esc(m)}</p>`).join('')}${C.result.normal.input.critical.length||c.analysis.input.critical.length?'<p class="warning critical">입력값에 확인할 사항이 있습니다. 아래 입력 점검 항목을 확인하세요.</p>':''}<p class="muted">같은 0–100% 축의 두 막대를 비교하세요. + 증가 / − 감소이며 좋음·나쁨의 판정이 아닙니다.${k==='raw'?' 원본 Mass가 100%를 넘으면 막대 끝을 100%로 제한하며 실제값은 숫자로 표시합니다.':''}</p><div class="cmp-pair-legend"><span class="normal">정상부</span><span class="defect">불량부</span><span>차이 (%p)</span></div>${rows.length?rows.map(row=>{const a=row[k];return `<div class="cmp-pair-row"><b title="${esc(getElement(row.element)?.label)}">${row.element}</b><div class="cmp-bar-pair">${[['normal','정상'],['defect','불량']].map(([v,t])=>`<div class="cmp-bar-line"><span>${t}</span><div class="cmp-track">${a[v]===null?'<span class="cmp-missing">미입력</span>':`<div class="cmp-bar ${v}" style="width:${Math.min(a[v],100)}%"></div>`}</div><span>${numberCell(a[v])}</span></div>`).join('')}</div><strong>${numberCell(a.delta,true)}</strong></div>`;}).join(''):'<p class="empty">표시할 원소가 없습니다.</p>'}`;
 }
 function candidatePanel(a,role,id){return `<div class="card cmp-candidates"><div class="card-head"><h2>${role} 후보 Top 5</h2><button data-cmp-action="single" data-id="${id}">개별 상세 분석</button></div><p class="muted">${esc(a.context.sample)} · ${esc(a.status)}</p><ol>${a.candidates.slice(0,5).map(c=>`<li><div>${esc(c.material.name)}<small>${esc(c.material.kind)}</small></div><b>${fmt(c.score,1)}</b></li>`).join('')}</ol><details><summary>공정에서 확인할 자재·부품</summary>${a.process_candidates.length?a.process_candidates.map(p=>`<h3>${esc(p.title)}</h3><p>${esc(p.where)}</p><p>${esc(p.check)}</p>`).join(''):`<p>${esc(a.candidates[0].material.checks)}</p>`}</details><p class="muted">시료 전체 조성의 후보입니다. 순수 이물 성분이나 실제 발생원의 확정 결과가 아닙니다.</p></div>`;}
 async function loadCmpHistory(){const rs=await api('comparison_history');
  // every comparison is kept by itself (미검증); ‘확정으로 저장’ marks the one the user stands by (확정)
  const rows=full=>rs.length?rs.map(r=>`<div class="cmp-history-row"><div><span class="pill ${r.state==='확정'?'':'muted'}">${esc(r.state)}</span> <b>${esc(r.normal)}</b> vs 불량부 ${r.defects.length}건<small>${esc(new Date(r.created_at).toLocaleString('ko-KR'))} · ${esc(r.defects.join(', '))}</small></div><button data-action="history-open" data-cmp-action="history-open" data-id="${esc(r.id)}" class="primary">결과 열기</button>${full?`<button data-action="history-load" data-id="${esc(r.id)}">입력 복원</button><button data-action="history-delete" data-id="${esc(r.id)}">삭제</button>`:''}</div>`).join(''):'<p class="muted">비교 이력이 없습니다. 비교 분석을 하면 자동으로 남습니다.</p>';
  const work=$('#cmp-history-list'),shown=$('#cmp-result-history-list');if(work)work.innerHTML=rows(true);if(shown)shown.innerHTML=rows(false);
  window.edsComparisonCount=rs.length;window.showHistoryCount?.();}   // the side menu counts comparisons as well
 async function openHistory(id){const r=await api('comparison_open',{id});C.result=r;C.selected=r.comparisons[0].sample_id;C.basis='mass';C.query='';C.changed=false;renderComparison();go('comparison');toast('저장된 비교 결과를 그대로 열었습니다 ('+(r.history_state||'확정')+').');}
 function demoProject(kind){
  const p=makeProject();const context={stage:config.stages[1],kv:'10',substrate:'유리',coating:'없음',process:'DEMO-LINE',demo:true,note:'가상 비교 예제 · 실제 시료가 아닙니다.'};
  function setup(s,name,comp,field='mass'){s.context={...s.context,...context,sample:'DEMO · '+name};s.rows=Object.entries(comp).map(([element,v])=>({...blankRow(),element,[field]:v}));if(field!=='mass'){s.mode='advanced';s.basis=field;}}
  setup(p.normal,'정상 SiO₂', {Si:46.7437,O:53.2563});
  setup(p.defects[0],'금속 성분 혼입 가정',{Si:42.06933,O:47.93067,Fe:10});
  if(kind==='same')setup(p.defects[0],'정상부와 동일 조성',{Si:46.7437,O:53.2563});
  if(kind==='mixed'){for(const [n,comp] of [['금속 입자 가정',{Fe:72,Cr:18,Ni:10}],['동일 조성 대조',{Si:46.7437,O:53.2563}]]){const s=makeSample(n);setup(s,n,comp);p.defects.push(s);}}
  if(kind==='conditions'){p.defects[0].context.kv='15';p.defects[0].context.coating='Carbon';}
  if(kind==='atomic'){setup(p.normal,'정상 원자% 입력',{Si:33.3333333333,O:66.6666666667},'norm_atomic');setup(p.defects[0],'불량 원자% 입력',{Si:30,O:60,Al:10},'norm_atomic');}
  return p;
 }
 let fileAction='',fileTarget='',pasteTarget='';
 async function workspaceClick(ev){
  const b=ev.target.closest('[data-action]');if(!b)return;
  const action=b.dataset.action,host=b.closest('[data-sample-id]'),s=host?sample(host.dataset.sampleId):null;
  if(action==='select'){C.active=b.dataset.id;renderTabs();renderEditor('defect');}
  if(action==='add'){if(C.project.defects.length>=30)throw Error('불량부는 최대 30건입니다.');const n=makeSample('불량부 '+(C.project.defects.length+1));C.project.defects.push(n);C.active=n.id;mark();renderInputs();}
  if(action==='duplicate'){if(C.project.defects.length>=30)throw Error('불량부는 최대 30건입니다.');const n=clone(s);n.id=uid();n.context.sample=(label(s)+' 복사').slice(0,160);C.project.defects.push(n);C.active=n.id;mark();renderInputs();}
  if(action==='delete'){if(C.project.defects.length<=1)return;if(!(await ask(label(s)+' 시료를 삭제할까요?','삭제')))return;C.project.defects=C.project.defects.filter(x=>x.id!==s.id);C.active=C.project.defects[0].id;mark();renderInputs();}
  if(action==='add-row'){if(s.rows.length>=150)throw Error('시료당 최대 150행입니다.');s.rows.push(blankRow());mark();renderEditor(s===C.project.normal?'normal':'defect');host.querySelector('tbody tr:last-child input').focus();}
  if(action==='remove-row'){s.rows.splice(Number(b.dataset.rowIndex),1);if(!s.rows.length)s.rows.push(blankRow());mark();renderEditor(s===C.project.normal?'normal':'defect');}
  if(action==='copy-conditions'){for(const k of ['stage','kv','substrate','coating','process'])s.context[k]=C.project.normal.context[k];mark();renderEditor('defect');toast('정상부의 입력 조건을 복사했습니다. 실제 측정 조건도 같은지 확인하세요.');}
  if(action==='paste'){pasteTarget=s.id;$('#cmp-paste-title').textContent=roleLabel(s)+' · '+label(s);openPasteBox('#cmp-paste-dialog');}
  if(action==='csv'){fileAction='csv';fileTarget=s.id;$('#cmp-file').accept='.csv,.tsv,.txt';$('#cmp-file').value='';$('#cmp-file').click();}
  if(action==='save-project'){const f=await api('save_input',{content:JSON.stringify(snapshot(),null,2),filename:'EDS_comparison_input.json'});finishExport(f);C.dirty=false;$('#cmp-save-status').textContent='비교 입력 저장 · '+f.path;}
  if(action==='open-project'){fileAction='project';$('#cmp-file').accept='.json';$('#cmp-file').value='';$('#cmp-file').click();}
  if(action==='demo'){if(await confirmReplace())setProject(demoProject($('#cmp-demo-kind').value));}
  if(action==='clear'){if(await confirmReplace())setProject(makeProject());}
  if(action==='run')await runCompare();
  if(action==='history-refresh')await loadCmpHistory();
  if(action==='history-load'){if(!(await confirmReplace()))return;const p=await api('comparison_load',{id:b.dataset.id});setProject(p);toast('입력을 복원했습니다. 현재 DB로 다시 비교 분석해 주세요.');}
  if(action==='history-delete'){if(await ask('저장된 비교 이력을 삭제할까요?','삭제')){await api('comparison_delete',{id:b.dataset.id});await loadCmpHistory();}}
  if(action==='history-open')await openHistory(b.dataset.id);
 }
 async function resultClick(ev){
  const b=ev.target.closest('[data-cmp-action]');if(!b||!C.result)return;
  const action=b.dataset.cmpAction;
  if(action==='edit'){
   // a result from the history: its own input is opened, after the question that protects the input being edited
   if(!ownResult()){if(!(await confirmReplace()))return;setProject(clone(C.result.project));C.dirty=false;toast('이 결과의 입력을 열었습니다.');}
   go('compare');}
  if(action==='select-result'){C.selected=b.dataset.id;renderComparison();}
  if(action==='basis'){C.basis=b.dataset.value;renderComparison();}
  if(action==='save-history'){await api('comparison_save',{id:C.result.result_id});C.result.history_state='확정';if(ownResult())C.dirty=false;   // confirming another (history) result leaves the input being edited unsaved
  $('#cmp-save-status').textContent='비교 이력 확정 저장 완료';renderComparison();toast('이 비교 결과를 확정으로 이력에 저장했습니다.');}
  if(action==='history-open')await openHistory(b.dataset.id);
  if(action==='rerun'){const r=await api('comparison_rerun',{id:C.result.result_id});C.result=r;C.selected=r.comparisons[0].sample_id;C.changed=false;renderComparison();await loadCmpHistory();toast('저장된 입력을 현재 DB로 다시 분석했습니다. 새 결과는 이력에 미검증으로 남고, 저장된 결과는 그대로입니다.');}
  if(action==='export'){const f=await api('comparison_export',{id:C.result.result_id,format:b.dataset.format});finishExport(f);}
  if(action==='single'){const a=b.dataset.id===C.result.normal.sample_id?C.result.normal:C.result.comparisons.find(c=>c.sample_id===b.dataset.id).analysis;
   // the individual sample page may hold the user's own work: ask before it is replaced (취소·Esc: nothing changes)
   if(!(await replacement()))return;
   populate(a.input.rows,a.input.mode,a.context);$('#basis').value=a.input.basis;dirty=false;go('input');await run();}
 }
 async function initComparison(){
  await window.edsReady;
  C.project=makeProject();C.active=C.project.defects[0].id;
  $('#comparison-workspace').innerHTML=`<div class="cmp-intro"><div><h2>시료를 등록하고, 차이를 비교하세요</h2><p>정상부와 불량부 모두 간편 입력·상세 입력을 선택할 수 있습니다.</p></div><div class="cmp-demo-controls"><select id="cmp-demo-kind" aria-label="비교 예제 선택"><option value="mixed">다중 불량부 비교</option><option value="same">동일 조성 대조</option><option value="conditions">측정 조건 불일치</option><option value="atomic">원자% 단독 입력</option></select><button data-action="demo">가상 예제</button></div></div>
   <div class="studio-steps" aria-label="입력 순서"><span><b>01</b> 정상부 설정</span><i></i><span><b>02</b> 불량부 입력</span><i></i><span><b>03</b> 비교 분석</span></div>
   <div class="cmp-editors"><article id="cmp-normal" class="cmp-editor"></article>
   <div class="studio-defect-group"><div class="cmp-sample-strip"><div><b>비교할 불량부</b> <span id="cmp-count" class="muted"></span><button id="cmp-add" data-action="add">＋ 불량부 추가</button></div><div id="cmp-tabs" role="tablist" aria-label="불량부 목록"></div></div><article id="cmp-defect" class="cmp-editor"></article></div></div>
   <div class="cmp-actionbar"><div><button data-action="save-project">비교 입력 저장</button><button data-action="open-project">비교 입력 불러오기</button><button data-action="clear" class="text-button">전체 초기화</button><small id="cmp-save-status">모든 시료를 하나의 파일로 보관합니다.</small></div><button id="cmp-run" data-action="run" class="primary">정상·불량 비교 분석 →</button></div>
   <p class="footnote">불량부 1건은 분석 위치 또는 시료 1건의 EDS 정량표입니다. 혼합물의 성분을 자동 분리하는 기능이 아닙니다.</p>
   <details class="card" id="cmp-history" open><summary>저장된 정상·불량 비교 이력</summary><button data-action="history-refresh">새로고침</button><p class="muted">최근 100건 표시 · 예전 이력도 자동 삭제하지 않습니다.</p><div id="cmp-history-list"></div></details>`;
  on('#studio-home','click',ev=>{ev.preventDefault();go('compare');});
  on('#studio-projects','click',()=>{go('compare');$('#cmp-history').open=true;$('#cmp-history').scrollIntoView({behavior:'smooth',block:'start'});});
  document.body.dataset.page='compare';
  document.body.insertAdjacentHTML('beforeend','<dialog id="cmp-paste-dialog"><h2>원소 표 붙여넣기</h2><p id="cmp-paste-title"></p><p>Excel이나 결과 프로그램에서 복사한 표를 아래 칸에 붙여넣으세요(Element + Mass 2열 또는 4열). 이미지(캡처)는 받지 않습니다.</p><textarea id="cmp-paste-text" rows="9"></textarea><div class="dialog-actions"><button id="cmp-paste-cancel">취소</button><button id="cmp-paste-apply" class="primary">이 시료에 적용</button></div></dialog><input id="cmp-file" type="file" hidden>');
  setupPasteBox('#cmp-paste-dialog','#cmp-paste-text');
  renderInputs();await loadCmpHistory();
  $('#comparison-workspace').addEventListener('click',safe(workspaceClick));
  $('#comparison-workspace').addEventListener('input',safe(ev=>{const el=ev.target,host=el.closest('[data-sample-id]');if(!host)return;const s=sample(host.dataset.sampleId);if(el.dataset.field){s.rows[Number(el.closest('[data-row]').dataset.row)][el.dataset.field]=el.value;mark();updateSums(host,s);}if(el.dataset.context){s.context[el.dataset.context]=el.value;mark();if(el.dataset.context==='sample')renderTabs();}}));
  $('#comparison-workspace').addEventListener('change',safe(async ev=>{const el=ev.target,host=el.closest('[data-sample-id]');if(!host)return;const s=sample(host.dataset.sampleId),role=s===C.project.normal?'normal':'defect';if(el.dataset.field==='element'){const e=getElement(el.value);if(e){el.value=e.label;s.rows[Number(el.closest('[data-row]').dataset.row)].element=e.symbol;}updateSums(host,s);}
   if(el.hasAttribute('data-mode')){if(el.value==='simple'&&s.rows.some(r=>r.norm_mass||r.norm_atomic)&&!(await ask('간편 입력으로 바꾸면 직접 입력한 정규화 값은 지워지고 Mass로 다시 계산합니다. 전환할까요?','전환'))){el.value=s.mode;return;}s.mode=el.value;s.rows.forEach(r=>{r.norm_mass='';r.norm_atomic='';});s.basis='auto';mark();renderEditor(role);}
   if(el.hasAttribute('data-cmp-basis')){s.basis=el.value;mark();}
  }));
  $('#comparison-workspace').addEventListener('keydown',ev=>{if(ev.key==='Enter'&&ev.target.dataset.field==='element'){ev.preventDefault();ev.target.dispatchEvent(new Event('change',{bubbles:true}));ev.target.closest('tr').querySelector('[data-field="mass"]').focus();}});
  on('#cmp-paste-cancel','click',()=>$('#cmp-paste-dialog').close());
  on('#cmp-paste-apply','click',async()=>{const d=await api('parse',{text:$('#cmp-paste-text').value}),s=sample(pasteTarget);if(!s)throw Error('대상 시료가 삭제되었습니다.');if(filled(s)&&!(await ask(label(s)+'의 원소 표를 바꿀까요?','바꾸기')))return;s.rows=d.rows;s.mode=d.mode;s.basis='auto';s.context.demo=false;mark();renderInputs();$('#cmp-paste-dialog').close();});
  on('#cmp-file','change',async()=>{const f=$('#cmp-file').files[0],target=fileTarget,action=fileAction;if(!f)return;if(f.size>3e6)throw Error('3 MB 이하 파일을 사용하세요.');const text=await f.text();
   if(action==='csv'){const d=await api('parse',{text}),s=sample(target);if(!s)throw Error('대상 시료가 없습니다.');if(filled(s)&&!(await ask(label(s)+'의 원소 표를 바꿀까요?','바꾸기')))return;s.rows=d.rows;s.mode=d.mode;s.basis='auto';s.context.demo=false;mark();renderInputs();}
   else{let p=JSON.parse(text);if(p.schema==='eds-input-v1'){if(!(await ask('이전 단일 시료 파일입니다. 정상부 입력으로 불러올까요? 불량부 입력은 유지됩니다.')))return;p={...snapshot(),normal:{id:C.project.normal.id,rows:p.rows,mode:p.mode,basis:p.basis||'auto',context:p.context}};}else if(!(await confirmReplace()))return;const validated=await api('comparison_validate',{project:p});setProject(validated);toast('정상부와 불량부 입력을 불러왔습니다.');}
  });
  $('#comparison-content').addEventListener('click',safe(resultClick));
  $('#comparison-content').addEventListener('input',ev=>{if(ev.target.id==='cmp-filter'){C.query=ev.target.value;renderMatrix();renderPair();}});
  $('#comparison-content').addEventListener('change',ev=>{if(ev.target.id==='cmp-changed'){C.changed=ev.target.checked;renderMatrix();renderPair();}if(ev.target.id==='cmp-result-select'){C.selected=ev.target.value;renderComparison();}});
  window.addEventListener('eds-quit',()=>{C.dirty=false;});
  window.addEventListener('beforeunload',ev=>{if(C.dirty){ev.preventDefault();ev.returnValue='';}});
 }
 initComparison().catch(error);
})();
