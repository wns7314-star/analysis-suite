if (new URLSearchParams(location.search).get('panel')==='1') document.documentElement.classList.add('suite-embedded');
'use strict';
const $=s=>document.querySelector(s),$$=s=>[...document.querySelectorAll(s)];
const esc=x=>String(x??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmt=(n,d=2)=>Number.isFinite(n)?n.toFixed(d):'—';
const fields=['mass','norm_mass','norm_atomic'],contextKeys=['sample','stage','process','kv','substrate','coating','exclude','note'];
const token=location.pathname.split('/')[1];let config,mode='simple',result=null,selected=0,chartBasis='mass',tab='process',history=[],demo=false,dirty=false;
async function api(action,p={}){
 const hooks=window.edsTestHooks;   // checks only (?test=1): a slow clipboard answer / a slow start of reading
 if(hooks){if(action==='clipboard'&&hooks.clipboard?.length){const a=hooks.clipboard.shift();await new Promise(r=>setTimeout(r,(a.delay||0)*1000));const {delay,...answer}=a;return answer}
  if(action==='ocr_start'&&hooks.ocrDelay)await new Promise(r=>setTimeout(r,hooks.ocrDelay*1000))}const res=await fetch('api/'+action,{method:'POST',headers:{'Content-Type':'application/json','X-EDS-Token':token},body:JSON.stringify(p)});const data=await res.json();if(!res.ok)throw Error(data.error||'처리 오류');return data}
function error(e){const dialog=$('dialog[open]');if(dialog){let alert=dialog.querySelector('.dialog-error');if(!alert){alert=document.createElement('p');alert.className='dialog-error warning critical';alert.setAttribute('role','alert');dialog.prepend(alert)}alert.textContent=e.message||String(e);alert.hidden=false}$('#error').textContent=e.message||String(e);$('#error').hidden=false;window.scrollTo({top:0,behavior:'smooth'})}
let pendingToolActions = 0;
function safe(fn){return async(...args)=>{pendingToolActions++;try{$('#error').hidden=true;$$('.dialog-error').forEach(x=>x.hidden=true);await fn(...args)}catch(e){error(e)}finally{pendingToolActions--}}}
function on(sel,event,fn){$(sel).addEventListener(event,safe(fn))}
function toast(text){$('#toast').textContent=text;$('#toast').hidden=false;clearTimeout(toast.timer);toast.timer=setTimeout(()=>$('#toast').hidden=true,3500)}
function invalidate(){result=null;dirty=true;$('#result-content').hidden=true;$('#result-empty').hidden=false;$('#result-empty').textContent='입력값이 변경되었습니다. 다시 ‘물질 후보 추정’을 실행해 주세요.'}
function go(page){document.body.dataset.page=page;$$('.page').forEach(x=>x.hidden=x.id!=='page-'+page);$$('.nav').forEach(x=>x.classList.toggle('active',x.dataset.page===page));$('#page-title').textContent={compare:'정상부 · 불량부 비교',comparison:'정상 · 불량 비교 결과',input:'개별 시료 성분 입력',result:'물질 후보 분석',trend:'이력 · Trend',library:'자재 DB · 해석 안내'}[page];$('#error').hidden=true;window.scrollTo(0,0)}
function getElement(text){const s=String(text).trim().toLowerCase();return config.elements.find(e=>[e.symbol,e.en,e.ko,e.label,e.ko.split('(')[0],e.ko.split('(')[1]?.replace(')','')].some(a=>a?.toLowerCase()===s))}
function readRows(){return $$('#rows tr').map(tr=>{const e=tr.querySelector('.element').value;const row={element:getElement(e)?.symbol||e};for(const f of fields)row[f]=mode==='simple'&&f!=='mass'?null:tr.querySelector('.'+f).value;return row})}
function context(){const c=Object.fromEntries(contextKeys.map(k=>[k,$('#'+k).value]));c.demo=demo;return c}
function numeric(s){const t=String(s).trim().replace(/%$/,'').trim();if(!/^\+?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$/.test(t))return null;const n=Number(t);return Number.isFinite(n)&&n<=1e6?n:null}
function updateTotals(){const trs=$$('#rows tr'),rows=readRows();let valid=rows.filter(r=>r.element||r.mass),total=valid.reduce((a,r)=>a+(numeric(r.mass)??0),0);const canCalc=valid.length&&total>0&&valid.every(r=>getElement(r.element)?.supported&&numeric(r.mass)!==null)&&new Set(valid.map(r=>getElement(r.element).symbol)).size===valid.length;const mol=canCalc?valid.reduce((a,r)=>a+numeric(r.mass)/getElement(r.element).weight,0):0;
 if(mode==='simple')trs.forEach((tr,i)=>{const r=rows[i],e=getElement(r.element);tr.querySelector('.norm_mass').value=canCalc&&e&&numeric(r.mass)!==null?(numeric(r.mass)/total*100).toFixed(4):'';tr.querySelector('.norm_atomic').value=canCalc&&e&&numeric(r.mass)!==null?(numeric(r.mass)/e.weight/mol*100).toFixed(4):''});
 for(const f of fields){let nums=trs.map(tr=>numeric(tr.querySelector('.'+f).value)).filter(n=>n!==null);$('#sum-'+f).textContent=nums.length?fmt(nums.reduce((a,b)=>a+b,0),3)+' %':'—'}
 $('#count').textContent=rows.filter(r=>r.element).length+'개 원소';
}
function addRow(r={}){if($$('#rows tr').length>=150)throw Error('최대 150행까지 입력할 수 있습니다.');const tr=document.createElement('tr');const e=getElement(r.element||'');tr.innerHTML=`<td></td><td><input class="element" role="combobox" aria-autocomplete="list" aria-label="원소 선택" placeholder="Si · 규소 / Silicon" autocomplete="off" value="${esc(e?.label||r.element||'')}"></td>${fields.map(f=>`<td><input class="${f}" aria-label="${f}" inputmode="decimal" placeholder="${mode==='simple'&&f!=='mass'?'자동':'0.000'}" value="${esc(r[f]??'')}" ${mode==='simple'&&f!=='mass'?'readonly':''}></td>`).join('')}<td><button class="remove" aria-label="행 삭제">×</button></td>`;
 tr.querySelector('.remove').addEventListener('click',()=>{tr.remove();if(!$('#rows tr'))addRow();renumber();invalidate();updateTotals()});tr.querySelectorAll('input').forEach(el=>el.addEventListener('input',()=>{invalidate();updateTotals()}));const inp=tr.querySelector('.element');inp.addEventListener('focus',()=>inp.select());inp.addEventListener('change',()=>{const e=getElement(inp.value);if(e)inp.value=e.label;updateTotals()});inp.addEventListener('keydown',ev=>{if(ev.key==='Enter'){ev.preventDefault();const e=getElement(inp.value);if(e)inp.value=e.label;tr.querySelector('.mass').focus()}});$('#rows').append(tr);renumber();updateTotals()}
function renumber(){$$('#rows tr').forEach((tr,i)=>tr.firstElementChild.textContent=i+1)}
async function setMode(m,force=false){if(m===mode&&!force)return;if(m==='simple'&&!force&&$$('#rows .norm_mass,#rows .norm_atomic').some(x=>x.value)&&!await ask('간편 모드에서는 정규화 입력값을 사용하지 않고 Mass로 계산합니다. 전환할까요?'))return;
 mode=m;for(const name of ['simple','advanced']){$('#mode-'+name).classList.toggle('active',name===m);$('#mode-'+name).setAttribute('aria-pressed',name===m)}$('#basis').disabled=m==='simple';$('#mode-note').textContent=m==='simple'?'회색 열은 자동 계산 미리보기입니다.':'원본 4개 항목을 입력할 수 있습니다. 최소 한 농도 열을 완성하세요.';$('#nm-label').textContent='정규화 질량 · '+(m==='simple'?'자동 계산':'직접 입력 (선택)');$('#na-label').textContent='정규화 원자 · '+(m==='simple'?'자동 계산':'직접 입력 (선택)');$$('#rows .norm_mass,#rows .norm_atomic').forEach(x=>{x.readOnly=m==='simple';x.value='';x.placeholder=m==='simple'?'자동':'선택'});invalidate();updateTotals()}
/* A saved input project (입력 저장) is checked completely before anything is asked or changed.
   Empty rows, empty values and an unfinished project are fine; anything else in the wrong shape is refused. */
function checkInputProject(d){const plain=v=>v!==null&&typeof v==='object'&&!Array.isArray(v),fail=m=>{throw Error(m)};
 if(!plain(d)||d.schema!=='eds-input-v1')fail('지원하는 입력 프로젝트 형식이 아닙니다.');
 if(!['simple','advanced'].includes(d.mode))fail('입력 파일의 입력 방식(mode)이 올바르지 않습니다.');
 if(!Array.isArray(d.rows)||d.rows.length>150)fail('입력 파일의 원소 표(rows)가 올바르지 않습니다.');
 const value=v=>v===undefined||v===null||(typeof v==='string'&&v.length<=40)||(typeof v==='number'&&Number.isFinite(v));
 d.rows.forEach((r,i)=>{if(!plain(r)||typeof r.element!=='string'||r.element.length>60)fail(`입력 파일 ${i+1}행: 원소(element)가 문자열이 아닙니다.`);
  for(const f of fields)if(!value(r[f]))fail(`입력 파일 ${i+1}행: ${f} 값 형식이 올바르지 않습니다 (숫자 또는 글자만).`)});
 if(!plain(d.context))fail('입력 파일의 시료 정보(context)가 올바르지 않습니다.');
 for(const k of contextKeys){const v=d.context[k];if(!(v===undefined||v===null||(typeof v==='string'&&v.length<=2000)))fail(`입력 파일의 시료 정보 ${k} 형식이 올바르지 않습니다.`)}
 if(!['undefined','boolean'].includes(typeof d.context.demo))fail('입력 파일의 시료 정보 형식이 올바르지 않습니다.');
 if(!(d.basis===undefined||typeof d.basis==='string'))fail('입력 파일의 계산 기준(basis) 형식이 올바르지 않습니다.')}
function populate(rows,m='simple',c={}){setMode(m,true);$('#rows').replaceChildren();rows.forEach(addRow);while($$('#rows tr').length<5)addRow();for(const k of contextKeys){const el=$('#'+k);el.value=c[k]??(el.tagName==='SELECT'?el.options[0].value:'');if(el.tagName==='SELECT'&&el.selectedIndex<0)el.selectedIndex=0}demo=!!c.demo;invalidate();updateTotals()}
/* Anything in the individual sample (typed, pasted or opened) is asked about before it is replaced. */
function hasInput(){if(demo)return false;return readRows().some(r=>r.element||fields.some(f=>r[f]!=null&&r[f]!==''))||['sample','process','kv','note'].some(k=>String($('#'+k)?.value||'').trim())}
async function replacement(){return !(dirty||hasInput())||await ask('현재 입력을 다른 값으로 바꿀까요? 필요한 입력은 먼저 저장하세요.','바꾸기')}
/* Questions are asked inside the page: a browser's own confirm() box can be suppressed when the page sits
   inside another program's window, and then nothing happens when the user presses a button. */
function ask(message,yes='확인',no='취소'){return new Promise(resolve=>{let d=$('#ask-dialog');
 if(!d){document.body.insertAdjacentHTML('beforeend','<dialog id="ask-dialog"><p class="ask-text"></p><div class="dialog-actions"><button type="button" class="ask-no"></button><button type="button" class="ask-yes primary"></button></div></dialog>');d=$('#ask-dialog')}
 const y=d.querySelector('.ask-yes'),n=d.querySelector('.ask-no');d.querySelector('.ask-text').textContent=message;y.textContent=yes;n.textContent=no;
 const done=v=>{y.onclick=n.onclick=d.oncancel=null;if(d.open)d.close();resolve(v)};
 y.onclick=()=>done(true);n.onclick=()=>done(false);d.oncancel=e=>{e.preventDefault();done(false)};d.showModal();y.focus()})}
function download(text,name,mime='application/json'){const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([text],{type:mime+';charset=utf-8'}));a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000)}
function finishExport(file) {
 if (file.project_file) { toast('분석 건에 저장했습니다 · ' + file.project_file); }
 else { download(file.content, file.filename, file.mime); }
}
async function run(){const b=$('#analyze');b.disabled=true;try{const sent=readRows();window.edsLastAnalyzed=sent;result=await api('analyze',{rows:sent,mode,basis:$('#basis').value,context:context()});selected=0;chartBasis='mass';tab='process';renderResult();go('result')}finally{b.disabled=false}}
function renderResult(){if(!result)return;$('#result-empty').hidden=true;$('#result-content').hidden=false;const r=result,c=r.candidates[0],p=r.input;const matched=r.context.stage!==config.stages[0]&&c.material.stages.includes(config.stages.indexOf(r.context.stage));
 $('#result-content').innerHTML=`<div class="result-meta"><span>시료 <b>${esc(r.context.sample||'미입력')}</b></span><span>${esc(r.context.stage)} · ${esc(r.context.kv||'—')} kV</span><span>계산 기준 ${esc(p.basis)}</span><span>${r.context.demo?'가상 예제 · 실측 검증 아님':''}</span></div><div class="hero"><div><span class="pill">${esc(r.status)}</span><h2>${esc(c.material.name)}</h2><p>${esc(c.material.kind)} · ${esc(c.material.note)} ${matched?'· 선택 공정의 점검 후보':''}</p></div><div class="score"><span>조성 유사도 / 100</span><b>${fmt(c.score,1)}</b><small>확률 · 정확도가 아닙니다</small></div></div>
 ${p.critical.length?'<div class="warning critical">'+p.critical.map(esc).join('<br>')+'</div>':''}
 <div class="result-grid"><div class="card"><div class="card-head"><h2>물질 후보 Top 5</h2><span class="muted">행을 눌러 기준 비교</span></div><table class="candidate-table"><thead><tr><th>순위</th><th>디스플레이 물질 후보</th><th>유사도</th></tr></thead><tbody>${r.candidates.slice(0,5).map((x,i)=>`<tr class="${selected===i?'selected':''}" data-candidate="${i}" tabindex="0"><td>0${i+1}</td><td>${esc(x.material.name)}<small>${esc(x.material.kind)}${x.missing.length?' · 필수 원소 누락: '+esc(x.missing.join(', ')):''}</small></td><td>${fmt(x.score,1)}</td></tr>`).join('')}</tbody></table><p class="chart-caption">동일한 원소 비율의 서로 다른 물질은 동점일 수 있습니다.</p></div><div class="card"><div class="card-head"><h2>원소 조성 비교</h2><div class="segmented"><button data-basis="mass" class="${chartBasis==='mass'?'active':''}">wt%</button><button data-basis="atomic" class="${chartBasis==='atomic'?'active':''}">at%</button></div></div><div id="composition-chart"></div></div></div>
 <div class="card"><div class="tabs">${[['process','공정 · 자재 확인'],['evidence','후보 근거'],['quality','입력 점검 '+(p.warnings.length+p.critical.length)],['ratios','원자비 · 수치'],['sensitivity','제외 가정 비교']].map(([id,t])=>`<button data-tab="${id}" class="${tab===id?'active':''}">${t}</button>`).join('')}</div><div id="detail-panel"></div></div>
 <div class="report-actions"><div><button id="save-result" class="primary">분석 이력 저장</button> <button id="register-ref">자재 기준 등록</button></div><div><button data-export="html">HTML 보고서</button> <button data-export="csv">결과 CSV</button> <button data-export="json">결과 JSON</button> <button id="back-input">입력 수정</button></div></div><p class="footnote">${esc(r.limitations[0])} ${esc(r.limitations[2])}</p>`;
 $$('[data-candidate]').forEach(el=>{const select=()=>{selected=Number(el.dataset.candidate);renderResult()};el.addEventListener('click',select);el.addEventListener('keydown',e=>{if(e.key==='Enter')select()})});$$('[data-basis]').forEach(el=>el.addEventListener('click',()=>{chartBasis=el.dataset.basis;renderResult()}));$$('[data-tab]').forEach(el=>el.addEventListener('click',()=>{tab=el.dataset.tab;renderResult()}));on('#save-result','click',async()=>{await api('save',{id:r.result_id});toast('분석 이력에 저장했습니다.')});on('#register-ref','click',()=>$('#ref-dialog').showModal());on('#back-input','click',()=>go('input'));$$('[data-export]').forEach(el=>el.addEventListener('click',safe(async()=>{const f=await api('export',{id:r.result_id,format:el.dataset.export});finishExport(f)})));renderChart();renderDetail()}
function refAtomic(comp){const vals=Object.fromEntries(Object.entries(comp).map(([e,v])=>[e,v/getElement(e).weight]));const total=Object.values(vals).reduce((a,b)=>a+b,0);return Object.fromEntries(Object.entries(vals).map(([e,v])=>[e,v/total*100]))}
function renderChart(){const cand=result.candidates[selected],measured=result.input[chartBasis],ref=chartBasis==='mass'?cand.material.composition:refAtomic(cand.material.composition);const keys=[...new Set([...Object.keys(measured),...Object.keys(ref)])].sort((a,b)=>(measured[b]||0)-(measured[a]||0));$('#composition-chart').innerHTML=`<p class="muted">비교 기준: ${esc(cand.material.name)}</p><div class="legend"><span><i></i>입력에서 계산</span><span><i class="ref"></i>선택 후보 기준</span></div>${keys.slice(0,12).map(e=>`<div class="chart-row"><b>${e}</b><div class="bars"><div class="bar" style="width:${Math.max(0,measured[e]||0)}%"></div><div class="bar ref" style="width:${ref[e]||0}%"></div></div><div class="numbers">${fmt(measured[e]||0)} / ${fmt(ref[e]||0)}</div></div>`).join('')}<p class="chart-caption">0–100% 공통 축 · ${chartBasis==='mass'?'질량':'원자'} 기준${keys.length>12?' · 상위 12개, 전체는 원자비·수치 탭':''}</p>`}
function renderDetail(){const c=result.candidates[selected],m=c.material,p=result.input;let text='';if(tab==='process'){const cards=result.process_candidates;text=`<p class="muted">원소 조합을 근거로 한 점검 가설입니다. 실제 공정 자재 목록과 대조하세요.</p><div class="process-grid">${cards.length?cards.map(x=>`<div class="process-card"><h3>${esc(x.title)}</h3><span class="badge">${esc(x.evidence)}</span><p><b>확인 위치</b> ${esc(x.where)}</p><p>${esc(x.check)}</p></div>`).join(''):`<div class="process-card"><h3>${esc(m.name)}</h3><p>${esc(m.origin)}</p><p>${esc(m.checks)}</p></div>`}</div>`}
 if(tab==='evidence')text=`<div class="evidence-grid"><div><h3>${esc(m.name)}</h3><p>${esc(m.note)}</p><p><b>점검할 자재</b> ${esc(m.origin)}</p><p><b>관련 공정</b> ${m.stages.map(i=>esc(config.stages[i])).join(' · ')||'사용자 등록 기준'}</p></div><div><h3>확인 방법</h3><p>${esc(m.checks)}</p><p>기준 조성: ${Object.entries(m.composition).map(([e,v])=>`${e} ${fmt(v)} wt%`).join(' · ')}</p><p>미검출 필수 원소: ${esc(c.missing.join(', ')||'없음')}</p></div></div><div class="hint">1위와 2위의 점수 차이 ${fmt(result.gap,1)}점. 낮은 점수·근접 후보·혼합물은 추가 분석이 필요합니다.</div>`;
 if(tab==='quality')text=p.critical.map(x=>`<div class="warning critical">${esc(x)}</div>`).join('')+p.warnings.map(x=>`<div class="warning">${esc(x)}</div>`).join('')+result.limitations.map(x=>`<p class="muted">• ${esc(x)}</p>`).join('')+`<p class="muted">원본 합계 — ${fields.map(f=>`${f}: ${fmt(p.totals[f],3)}`).join(' / ')}. 자동 환산값은 독립 측정 결과가 아닙니다.</p>`;
 if(tab==='ratios'){const vals=Object.values(p.atomic).filter(v=>v>0),minimum=Math.min(...vals);text=`<p class="muted">원자비는 양수 원소 중 최솟값을 1로 둔 비율입니다. 경험식·화합물 확정값이 아닙니다.</p><table class="num-table"><thead><tr><th>Element</th><th>계산 wt%</th><th>계산 at%</th><th>상대 원자비</th><th>후보 대비 Δwt%p</th></tr></thead><tbody>${Object.entries(p.mass).map(([e,v])=>`<tr><td>${esc(getElement(e).label)}</td><td>${fmt(v,4)}</td><td>${fmt(p.atomic[e],4)}</td><td>${fmt(p.atomic[e]/minimum,3)}</td><td>${fmt(v-(m.composition[e]||0),3)}</td></tr>`).join('')}</tbody></table>`}
 if(tab==='sensitivity'){const s=result.sensitivity;text=s?`<p class="warning">${esc(s.note)}</p><p>제외 원소: ${esc(s.excluded.join(', '))}</p>${s.candidates.map((c,i)=>`<p>${i+1}. ${esc(c.material.name)} · 유사도 ${fmt(c.score,1)}</p>`).join('')}<p class="muted">원본의 1위 후보: ${esc(result.candidates[0].material.name)} · ${fmt(result.candidates[0].score,1)}. 원본 결과는 바뀌지 않았습니다.</p>`:'<p>입력 화면의 ‘제외 가정 비교’에 C, Au 등의 원소를 지정하면 해당 원소를 제외한 결과를 별도로 비교합니다.</p><p class="muted">기판 혼입·코팅을 정량적으로 보정하는 기능은 아닙니다.</p>'}
 $('#detail-panel').innerHTML=text}
function groupKey(r){return JSON.stringify(['stage','process','kv','substrate','coating'].map(k=>r.context[k]||''))}
async function loadHistory(){history=await api('history');$('#history-count').textContent=history.length+'건';const groups=[...new Set(history.filter(r=>!r.input.critical.length).map(groupKey))];$('#trend-group').innerHTML=groups.map((g,i)=>`<option value="${i}">${esc(JSON.parse(g).map(x=>x||'미입력').join(' / '))}</option>`).join('');$('#trend-group').dataset.groups=JSON.stringify(groups);$('#history-list').innerHTML=history.length?`<table><thead><tr><th>시료 · 시각</th><th>물질 후보</th><th>유사도</th><th>판정</th><th></th></tr></thead><tbody>${history.map(r=>`<tr><td>${esc(r.context.sample||'미입력')} ${r.context.demo?'<span class="badge">예제</span>':''}<small class="muted" style="display:block">${esc(new Date(r.created_at).toLocaleString('ko-KR'))}</small></td><td>${esc(r.candidates[0].material.name)}</td><td>${fmt(r.candidates[0].score,1)}</td><td>${esc(r.status)}</td><td class="history-actions"><button data-load="${r.result_id}">불러오기</button> <button data-delete="${r.result_id}">삭제</button></td></tr>`).join('')}</tbody></table>`:'<div class="empty">저장된 분석이 없습니다. 결과 화면에서 ‘분석 이력 저장’을 눌러 주세요.</div>';
 $$('[data-load]').forEach(b=>b.addEventListener('click',safe(async()=>{if(!(await replacement()))return;const r=history.find(x=>x.result_id===b.dataset.load);populate(r.input.rows,r.input.mode,r.context);$('#basis').value=r.input.basis;go('input');toast('입력을 불러왔습니다. 현재 DB로 다시 분석해 주세요.')})));$$('[data-delete]').forEach(b=>b.addEventListener('click',safe(async()=>{if(await ask('이 분석 이력을 삭제할까요?','삭제')){await api('delete',{id:b.dataset.delete});await loadHistory()}})));drawTrend()}
function drawTrend(){const groups=JSON.parse($('#trend-group').dataset.groups||'[]'),g=groups[Number($('#trend-group').value)],rs=history.filter(r=>!r.input.critical.length&&groupKey(r)===g).slice(0,30).reverse();if(rs.length<2){$('#trend-chart').innerHTML='<div class="empty">같은 조건으로 저장한 분석이 2건 이상이면 Trend가 표시됩니다.</div>';return}const elems=[...new Set(rs.flatMap(r=>Object.keys(r.input.mass)))].sort((a,b)=>Math.max(...rs.map(r=>r.input.mass[b]||0))-Math.max(...rs.map(r=>r.input.mass[a]||0))).slice(0,6);const colors=['#188c94','#e2a24d','#678ebd','#bd7eaa','#609f76','#976d64'];const xx=i=>55+i*835/(rs.length-1),yy=v=>235-v*2;let svg='<svg class="trend-svg" viewBox="0 0 940 285" role="img" aria-label="같은 측정 조건의 원소 wt% 추세">';for(let v=0;v<=100;v+=25)svg+=`<path d="M55 ${yy(v)}H895" stroke="#e1e9ef"/><text x="43" y="${yy(v)+4}" text-anchor="end" fill="#8a9daa" font-size="10">${v}%</text>`;elems.forEach((e,j)=>{let prev=null;rs.forEach((r,i)=>{const v=r.input.mass[e];if(v===undefined){prev=null;return}if(prev)svg+=`<path d="M${prev.x} ${prev.y}L${xx(i)} ${yy(v)}" fill="none" stroke="${colors[j]}" stroke-width="2"/>`;svg+=`<circle cx="${xx(i)}" cy="${yy(v)}" r="3" fill="${colors[j]}"><title>${esc(r.context.sample)} ${e} ${fmt(v)} wt%</title></circle>`;prev={x:xx(i),y:yy(v)}})});rs.forEach((r,i)=>{if(rs.length<10||i%5===0||i===rs.length-1)svg+=`<text x="${xx(i)}" y="264" text-anchor="middle" fill="#8197a5" font-size="10">${i+1}</text>`});svg+='</svg>';$('#trend-chart').innerHTML=`<div class="legend">${elems.map((e,i)=>`<span><i style="background:${colors[i]}"></i>${e}</span>`).join('')}</div>${svg}<p class="muted">X축: 저장 순서 · Y축: 계산 wt% · 최근 ${rs.length}건 · 점에 마우스를 올리면 시료/수치를 확인할 수 있습니다. 조건 미입력값이 같아도 실제 측정 조건이 같은지는 사용자가 확인해야 합니다.</p>`}
function renderDB(){const q=$('#db-search').value.trim().toLowerCase();const mats=config.materials.filter(m=>[m.name,m.origin,m.family,...Object.keys(m.composition)].join(' ').toLowerCase().includes(q));$('#db-count').textContent=config.materials.length+'개 기준';$('#db-list').innerHTML=mats.map(m=>`<div class="db-entry"><div><h3>${esc(m.name)} <span class="badge">${esc(m.kind)}</span></h3><p>${esc(m.origin)}</p><p>${Object.entries(m.composition).map(([e,v])=>`${e} ${fmt(v)}%`).join(' · ')} — ${esc(m.note)}</p></div>${m.id.startsWith('user_')?`<button data-delref="${m.id}">삭제</button>`:''}</div>`).join('')||'<p>검색 결과가 없습니다.</p>';$$('[data-delref]').forEach(b=>b.addEventListener('click',safe(async()=>{if(await ask('이 사용자 자재 기준을 삭제할까요?','삭제')){await api('delete_ref',{id:b.dataset.delref});config.materials=await api('materials');renderDB()}})))}
async function init(){config=await api('init');$('#version').textContent='v'+config.version;$('#elements').innerHTML=config.elements.filter(e=>e.supported).map(e=>`<option value="${esc(e.label)}"></option>`).join('');$('#stage').innerHTML=config.stages.map(x=>`<option>${esc(x)}</option>`).join('');$('#sources').innerHTML=Object.values(config.sources).map(([n,u])=>`<a class="source-link" href="${esc(u)}" target="_blank" rel="noreferrer">${esc(n)} ↗</a>`).join('');$('#data-dir').textContent=config.data_dir;populate([]);dirty=false;renderDB();$$('.nav').forEach(el=>el.addEventListener('click',safe(async()=>{if(el.dataset.page==='trend')await loadHistory();if(el.dataset.page==='library'){config.materials=await api('materials');renderDB()}go(el.dataset.page)})));
 contextKeys.concat('basis').forEach(k=>on('#'+k,'input',invalidate));on('#add-row','click',()=>{addRow();invalidate();$$('#rows .element').at(-1).focus()});on('#mode-simple','click',()=>setMode('simple'));on('#mode-advanced','click',()=>setMode('advanced'));on('#analyze','click',run);
 on('#demo','click',async()=>{if(!(await replacement()))return;const name=$('#demo-type').value;const d=await api('demo',{name});populate(d.rows,'simple',{sample:'DEMO · '+({silica:'SiO₂계 이물',ITO:'ITO 투명전극',steel:'Fe–Cr–Ni 부품'}[name]),stage:config.stages[1],process:name==='ITO'?'DEMO-ITO':'DEMO-LINE',kv:'10',substrate:'유리',coating:'없음',note:'가상 검증용 데이터 · 실제 공정 시료가 아닙니다.',demo:true});toast('가상 예제입니다. 원소와 Mass만 채워졌습니다.')});on('#clear','click',async()=>{if(!(await replacement()))return;populate([]);demo=false;dirty=false});
 on('#paste-btn','click',()=>$('#paste-dialog').showModal());on('#paste-cancel','click',()=>$('#paste-dialog').close());on('#paste-apply','click',async()=>{const d=await api('parse',{text:$('#paste-text').value});if(!(await replacement()))return;const c=context();c.demo=false;populate(d.rows,d.mode,c);$('#paste-dialog').close();toast('표를 적용했습니다.')});
 on('#project-save','click',()=>{download(JSON.stringify({schema:'eds-input-v1',rows:readRows(),mode,basis:$('#basis').value,context:context()},null,2),'EDS_input.json');toast('입력 파일을 저장했습니다.')});let fileAction='';on('#project-open','click',()=>{fileAction='project';$('#file').accept='.json';$('#file').value='';$('#file').click()});on('#csv-open','click',()=>{fileAction='csv';$('#file').accept='.csv,.tsv,.txt';$('#file').value='';$('#file').click()});
 on('#file','change',async()=>{const f=$('#file').files[0];if(!f)return;if(f.size>1e6)throw Error('1 MB 이하 파일을 사용하세요.');const text=await f.text();/* The file is checked first; the current input changes only after the user agrees (취소·Esc: nothing changes). */if(fileAction==='csv'){const d=await api('parse',{text});if(!(await replacement()))return;populate(d.rows,d.mode,{});toast('CSV 표를 불러왔습니다.')}else{let d;try{d=JSON.parse(text)}catch(e){throw Error('입력 파일(JSON)을 읽을 수 없습니다.')}checkInputProject(d);if(!(await replacement()))return;populate(d.rows,d.mode,d.context);$('#basis').value=['auto',...fields].includes(d.basis)?d.basis:'auto';toast('입력 파일을 불러왔습니다.')}});
 on('#ref-cancel','click',()=>$('#ref-dialog').close());on('#ref-apply','click',async()=>{if(!result)throw Error('다시 분석해 주세요.');await api('reference',{id:result.result_id,name:$('#ref-name').value,provenance:$('#ref-provenance').value});$('#ref-dialog').close();$('#ref-name').value='';$('#ref-provenance').value='';config.materials=await api('materials');toast('자재 기준을 등록했습니다.')});on('#history-refresh','click',loadHistory);on('#trend-group','change',drawTrend);on('#db-search','input',renderDB);on('#quit','click',async()=>{if(await ask('프로그램을 종료할까요? 저장하지 않은 입력은 사라집니다.','종료')){await api('quit');window.dispatchEvent(new Event('eds-quit'));document.body.innerHTML='<main style="margin:0;text-align:center;padding:120px 20px"><h1>프로그램을 종료했습니다.</h1><p>브라우저 탭을 닫아 주세요.</p></main>';clearInterval(heartbeat)}});const heartbeat=setInterval(()=>api('heartbeat').catch(()=>{}),30000)
}
async function setupProjectFiles() {
 if (!config.analysis_project) return;
 document.title = config.analysis_project + ' · EDS 성분 분석' + (new URLSearchParams(location.search).get('win') ? ' · ' + new URLSearchParams(location.search).get('win') : '');  // the token lets the host find its Edge window
 const panel = document.createElement('div');
 panel.className = 'card suite-project';
 const name = document.createElement('strong');
 name.textContent = '분석 건 · ' + config.analysis_project;
 panel.append(name);
 {
  const select = document.createElement('select');
  select.setAttribute('aria-label','분석 건 EDS 원본 표');
  function setTables(files) {
   const previous=select.selectedOptions[0]?.dataset.path;
   select.replaceChildren();
   for (const file of files) {
   const option = document.createElement('option');
   option.value = file.index;
   option.textContent = file.name;
   option.title = file.path;
   option.dataset.path=file.path;
   select.append(option);
   if (file.path===previous) option.selected=true;
   }
   select.hidden=button.hidden=!files.length;
  }
  const button = document.createElement('button');
  button.id = 'suite-table-load';
  button.textContent = '개별 시료로 불러오기';
  setTables(config.project_tables || []);
  window.refreshProjectTables=safe(async()=>setTables(await api('project_tables')));
  button.addEventListener('click',safe(async () => {
   if (!(await replacement())) return;
   const data = await api('project_table',{path:select.selectedOptions[0].dataset.path});
   populate(data.rows,data.mode,{sample:data.sample});
   go('input');
   toast('원본 표를 불러왔습니다.');
  }));
  panel.append(' ',select,' ',button);
 }
 document.querySelector('main').prepend(panel);
}
/* Captured image → offline OCR → table text in the paste box (checked by the user before applying). */
function clipText(ev){return trimBlankLines(ev.clipboardData?.getData('text/plain')||'')}
/* Excel copies its cells both as text and as a picture: the text wins, only a capture alone is read by OCR. */
function captureFile(ev){if(clipText(ev))return null;const items=[...(ev.clipboardData?.items||[])];const it=items.find(i=>i.kind==='file'&&i.type.startsWith('image/'));return it?it.getAsFile():null}
function fileToDataURL(f){return new Promise((ok,no)=>{const r=new FileReader();r.onload=()=>ok(r.result);r.onerror=()=>no(Error('이미지를 읽지 못했습니다.'));r.readAsDataURL(f)})}
async function shrinkImage(url){const img=new Image();await new Promise((ok,no)=>{img.onload=ok;img.onerror=()=>no(Error('이미지를 열 수 없습니다. 캡처 도구로 다시 캡처해 주세요.'));img.src=url});const s=Math.min(1,3000/Math.max(img.width,img.height));if(s===1&&url.length<11e6)return url;const c=document.createElement('canvas');c.width=Math.round(img.width*s);c.height=Math.round(img.height*s);const g=c.getContext('2d');g.fillStyle='#fff';g.fillRect(0,0,c.width,c.height);g.drawImage(img,0,0,c.width,c.height);return c.toDataURL('image/png')}
/* Empty lines around a pasted table go; the tabs at the end of a row stay (they are its empty last cells). */
function trimBlankLines(t){const ls=String(t||'').replace(/\r\n?/g,'\n').split('\n');while(ls.length&&!ls[0].trim())ls.shift();while(ls.length&&!ls[ls.length-1].trim())ls.pop();return ls.join('\n')}
function setupCapture(dialogSel,textSel){
 const dialog=$(dialogSel),text=$(textSel);if(!dialog||dialog.querySelector('.capture-box'))return;
 const box=document.createElement('div');box.className='capture-box';box.tabIndex=0;
 box.innerHTML='<div class="capture-drop"><b>PDF 캡처 이미지 붙여넣기</b><span>캡처 도구(Win+Shift+S)로 원소·함유량 표를 캡처한 뒤 이 창에서 <kbd>Ctrl</kbd>+<kbd>V</kbd>, 또는 ‘클립보드에서 가져오기’. 이미지 파일은 이 상자에 끌어다 놓아도 됩니다. 이 PC 안에서만 글자를 읽습니다.</span><div class="capture-buttons"><button type="button" class="capture-clip primary">클립보드에서 가져오기</button><button type="button" class="capture-open">이미지 파일 열기</button></div><input type="file" accept="image/png,image/jpeg,image/bmp" hidden></div><img class="capture-preview" alt="붙여넣은 캡처" hidden><div class="capture-info" hidden></div>';
 (text.previousElementSibling||dialog.querySelector('h2')).before(box);
 const info=box.querySelector('.capture-info'),preview=box.querySelector('.capture-preview'),file=box.querySelector('input');
 async function read(blob){if(blob.size>15e6)throw Error('이미지가 너무 큽니다. 원소 표 부분만 캡처해 주세요.');
  // the new piece of work first (it also finishes a closed session's cleanup), then this one's message
  const mine=dialog.newWork(true,'read');info.hidden=false;info.className='capture-info busy';info.textContent='캡처 이미지에서 원소와 함유량을 읽는 중… (처음 한 번은 몇 초 걸립니다)';dialog.stage('image:'+blob.size);captured=true;
  const url=await shrinkImage(await fileToDataURL(blob));if(mine!==readCount||!dialog.open)return;preview.src=url;preview.hidden=false;
  text.value='';showColumns({});let d;try{d=await ocrJob(url,info,dialog,mine)}catch(e){if(mine===readCount&&dialog.open){busy=false;info.className='capture-info bad';info.textContent=e.message}return}
  if(mine!==readCount||!dialog.open)return;    // the box was closed (or another capture started) meanwhile: nothing comes back
  dialog.stage('shown:'+mine);busy=false;text.value=d.text;info.className='capture-info '+(d.warnings.length?'warn':'good');
  info.innerHTML=`<b>${d.rows.length}개 원소를 읽었습니다.</b> 아래 표를 캡처 원본과 비교해 확인·수정한 뒤 적용하세요.`+(d.warnings.length?'<ul>'+d.warnings.map(w=>`<li>${esc(w)}</li>`).join('')+'</ul>':'');
  showColumns(d);text.focus()}
 /* Which number column of the capture is which concentration: named from the header, or chosen here.
    A column that could not be told stays out until the user decides (never filled by its order).
    The box below the panel is the preview: the user may correct or fill values there; choosing columns
    keeps those corrections where the same column still feeds the cell, and asks before losing any. */
 const map=document.createElement('div');map.className='capture-columns';map.hidden=true;info.after(map);
 const apply=dialog.querySelector('.dialog-actions .primary'),LABEL={mass:'Mass',norm_mass:'Norm. mass',norm_atomic:'Norm. atomic'},FS=['mass','norm_mass','norm_atomic'];
 let cap=null,roles=[],confirmed=true,base=null,unlinked=[],readCount=0,captured=false,busy=false;
 /* Every input this box receives (a capture, a clipboard request, a pasted table) is one piece of work.
    Starting another, typing while one is still coming, or closing the box ends the earlier one: whatever
    it brings back later (text, picture, message, a reading) is dropped. */
 dialog.workLog=[];
 dialog.stage=why=>{dialog.workLog=[...dialog.workLog.slice(-15),`${why}@${Date.now()%100000}`]};
 dialog.newWork=(pending=false,why='')=>{closings(watcher.takeRecords());readCount++;dialog.querySelector('.capture-guard')?.setAttribute('hidden','');dialog.workLog=[...dialog.workLog.slice(-11),`${readCount}:${why}${pending?'+':''}@${Date.now()%100000}`];if(dialog.ocrJob){api('ocr_cancel',{job:dialog.ocrJob}).catch(()=>{});dialog.ocrJob=null}busy=pending;return readCount};
 dialog.workToken=()=>readCount;
 dialog.isCurrent=t=>t===readCount&&dialog.open;
 dialog.done=t=>{if(t===readCount)busy=false};
 const fmtv=v=>v==null?'':String(v);
 const sourceOf=(rs,f)=>rs.indexOf(f);                 // which capture column feeds field f (-1: none)
 function layout(rs){const fs=FS.filter(f=>rs.includes(f));return {fs,adv:fs.some(f=>f!=='mass')}}
 function grid(t){const ls=String(t||'').split('\n');if(ls.length&&/^\s*element\b/i.test(ls[0]))ls.shift();
  const head=String(t||'').split('\n')[0]||'',adv=head.split('\t').length>=4||/norm/i.test(head);
  return ls.filter(l=>l.trim()).map(l=>{const c=l.split('\t');return adv?{element:c[0]||'',mass:c[1]??'',norm_mass:c[2]??'',norm_atomic:c[3]??''}:{element:c[0]||'',mass:c[1]??'',norm_mass:'',norm_atomic:''}})}
 function render(cells,rs){const {fs,adv}=layout(rs);if(!fs.length)return '';
  return adv?'Element\tMass\tNorm. mass\tNorm. atomic\n'+cells.map(r=>[r.element,r.mass,r.norm_mass,r.norm_atomic].join('\t')).join('\n')
   :'Element\tMass\n'+cells.map(r=>r.element+'\t'+r.mass).join('\n')}
 function fresh(rs){return cap.elements.map((e,i)=>{const r={element:e,mass:'',norm_mass:'',norm_atomic:''};FS.forEach(f=>{const k=sourceOf(rs,f);if(k>=0)r[f]=fmtv(cap.columns[k].values[i])});return r})}
 /* the table for new column choices, keeping what the user typed where the same column still feeds it */
 /* Which capture row a preview row is: by its element, never by its line number (the user may move,
    add or delete lines).  An element that is not in the capture, or appears twice, is not linked. */
 const symbolOf=e=>{const t=String(e||'').trim();return getElement(t)?.symbol||t};
 function links(cells){const count={};cells.forEach(r=>{const k=symbolOf(r.element);count[k]=(count[k]||0)+1});
  const where={};cap.elements.forEach((e,i)=>{where[e]=where[e]==null?i:-2});
  return cells.map(r=>{const k=symbolOf(r.element);return count[k]===1&&where[k]>=0?where[k]:-1})}
 /* the table for new column choices: every cell stays with its own element; a column whose source
    changes gets that element's value from the capture.  A row that cannot be linked gets nothing guessed
    (the cell is left empty and applying waits until the user fills it); a value the user typed that
    would be replaced is listed so the user can say no. */
 function remake(rs){const now=grid(text.value),link=links(now),lost=[],guessless=[];
  const cells=now.map((r,i)=>{const out={...r},k=link[i];
   FS.forEach(f=>{const from=sourceOf(roles,f),to=sourceOf(rs,f);if(from===to)return;     // same source: kept as it is
    const was=k>=0&&base?base[k][f]:'',typed=String(r[f]??'').trim()!==''&&r[f]!==was;
    if(typed)lost.push(`${r.element||(i+1)+'행'} ${LABEL[f]} ${r[f]}${k<0?'(캡처 원본 행과 연결 안 됨)':''}`);
    if(to<0){out[f]='';return}
    if(k<0){out[f]='';guessless.push({el:r.element||'',f});return}
    out[f]=fmtv(cap.columns[to].values[k])});return out});
  return {cells,lost,guessless}}
 function block(why){if(apply){apply.disabled=!!why;apply.title=why||''}const m=map.querySelector('.map-msg');if(m)m.textContent=why||'';
  const c=map.querySelector('.map-confirm');if(c)c.hidden=confirmed}
 /* checked on every change of the choices or of the preview box */
 function validate(){if(!cap){block('');return}
  const used=roles.filter(Boolean),dup=used.find((f,i)=>used.indexOf(f)!==i),cells=grid(text.value),gaps=[],bad=[];
  for(const f of FS.filter(f=>used.includes(f))){const miss=cells.filter(r=>!String(r[f]).trim()).map(r=>r.element||'?');if(miss.length)gaps.push(`${LABEL[f]}: ${miss.join(', ')}`);
   const wrong=cells.filter(r=>String(r[f]).trim()&&!/^[+-]?(\d+([.,]\d*)?|[.,]\d+)$/.test(String(r[f]).trim())).map(r=>r.element);if(wrong.length)bad.push(`${LABEL[f]}: ${wrong.join(', ')}`)}
  map.querySelectorAll('[data-gap]').forEach(x=>{const f=roles[+x.dataset.gap],miss=f?cells.filter(r=>!String(r[f]).trim()).map(r=>r.element||'?'):[];x.textContent=miss.length?'빈 값: '+miss.join(', '):'';x.hidden=!miss.length});
  const open=unlinked.filter(({el,f})=>{const row=cells.find(r=>(r.element||'')===el);return row&&!String(row[f]??'').trim()}).map(({el,f})=>`${el||'원소 없는 행'} ${LABEL[f]}`);
  block(dup?`${LABEL[dup]} 열이 두 번 지정되었습니다. 한 열만 고르세요.`
   :open.length?`캡처 원본 행과 연결할 수 없는 행이 있어 값을 넣지 않았습니다 (${open.join(' · ')}: 원소 이름을 바꿨거나 같은 원소가 두 번이거나 새로 더한 행). 아래 표에 직접 입력하거나 원소 이름·행을 정리한 뒤 열을 다시 지정하세요.`
   :!used.length?'적용할 농도 열을 하나 이상 지정하세요.'
   :gaps.length?`빈 값이 있습니다 (${gaps.join(' · ')}). 캡처 원본을 보고 아래 표에 채우거나 그 열을 ‘넣지 않음’으로 지정하세요. 빈칸을 0으로 넣지 않습니다.`
   :bad.length?`숫자가 아닌 값이 있습니다 (${bad.join(' · ')}).`
   :!confirmed?'열 지정을 확인해야 적용할 수 있습니다. 캡처 원본과 비교한 뒤 ‘이 열 지정으로 확인’을 누르세요.':'')}
 function showColumns(d){cap=d.columns?.length?d:null;map.hidden=!cap;base=null;if(!cap){block('');return}
  roles=cap.columns.map(c=>LABEL[c.role]?c.role:'');confirmed=!cap.unresolved;unlinked=[];
  map.innerHTML=`<div class="map-head"><b>캡처한 숫자 열 확인</b><span>머리글로 어느 농도인지 정했습니다. 확인하지 못한 열은 비워 두었으니 필요하면 고르세요. 값은 아래 표에서 직접 고칠 수 있습니다.</span></div>
   <table><thead><tr><th>캡처 원본 열 (머리글)</th><th>읽은 값</th><th>넣을 칸</th></tr></thead><tbody>${cap.columns.map((c,k)=>`<tr class="${c.role===null||c.check?'unsure':''}"><td>${esc(c.header||'머리글 없음')}${c.note?` <small>(${esc(c.note)})</small>`:''}${c.role===null||c.check?' <small class="need">확인 필요</small>':''}<small class="gap" data-gap="${k}" hidden></small></td><td>${c.values.map((v,i)=>`${esc(cap.elements[i])} ${v==null?'<b class="blank">빈칸</b>':esc(String(v))}`).slice(0,6).join(' · ')}${c.values.length>6?' …':''}</td><td><select data-col="${k}" aria-label="${esc(c.header||'머리글 없음')} 열을 넣을 칸"><option value="">넣지 않음</option>${Object.entries(LABEL).map(([f,t])=>`<option value="${f}" ${roles[k]===f?'selected':''}>${t}</option>`).join('')}</select></td></tr>`).join('')}</tbody></table>
   <div class="map-actions"><button type="button" class="map-confirm" ${confirmed?'hidden':''}>이 열 지정으로 확인</button><span class="map-msg"></span><span class="map-again">값이 이상하면 머리글까지 포함해 다시 캡처하세요.</span><button type="button" class="map-discard">캡처 표 버리고 직접 입력</button></div>`;
  base=fresh(roles);text.value=render(base,roles);validate()}
 map.addEventListener('change',safe(async ev=>{const k=ev.target.dataset?.col;if(k==null||!cap)return;
  const next=[...roles];next[+k]=ev.target.value;const {cells,lost,guessless}=remake(next);
  // 취소: the preview and the column choices stay exactly as they were
  if(lost.length&&!(await ask(`직접 고친 값이 열 지정 변경으로 바뀝니다: ${lost.join(', ')}. 계속할까요?`,'바꾸기'))){ev.target.value=roles[+k];return}
  roles=next;confirmed=false;base=fresh(roles);           // a changed mapping is checked again
  unlinked=guessless;
  text.value=render(cells,roles);validate()}));
 map.addEventListener('click',ev=>{if(ev.target.classList.contains('map-confirm')&&cap){confirmed=true;validate()}});   // keeps the box as it is
 text.addEventListener('input',ev=>{
  // typing while something is still coming (a reading, a clipboard answer): that is cancelled, the typing wins.
  // Cancelling is all it does: a capture table already shown keeps its columns and checks (editing it
  // does not turn it into a checked hand-made table); a capture still being read had no table yet.
  if(busy&&ev.isTrusted!==false){dialog.newWork(false,'typing:'+ev.inputType);
   if(!cap){captured=false;preview.hidden=true}
   note('warn','직접 입력을 시작해 가져오던 캡처·클립보드 내용을 취소했습니다.');if(cap)validate();return}
  if(cap)validate()});
 /* Replacing a capture table by a hand-made one is a choice of its own (a button), never a side effect. */
 map.addEventListener('click',ev=>{if(!ev.target.classList.contains('map-discard'))return;
  dialog.newWork(false,'discard');captured=false;preview.hidden=true;showColumns({});text.value='';
  note('good','캡처 표를 버렸습니다. 아래 칸에 표를 직접 입력하거나 붙여넣으세요.');text.focus()});
 dialog.captureState=()=>cap&&{roles:[...roles],confirmed,blocked:!!apply?.disabled,why:apply?.title||'',columns:cap.columns.map(c=>({header:c.header,role:c.role,check:!!c.check}))};
 function note(kind,message){info.hidden=false;info.className='capture-info '+kind;info.textContent=message}
 dialog.capture=read;watchPasteBox(dialog);
 /* A capture table whose columns are not confirmed yet is replaced only through its own button: a table that
    comes from Ctrl+V, the delayed Ctrl+V fallback or 'clipboard' leaves it (picture, columns, check) as it is. */
 const guard=document.createElement('div');guard.className='capture-info warn capture-guard';guard.hidden=true;map.after(guard);
 dialog.putText=t=>{closings(watcher.takeRecords());if(cap&&!confirmed){busy=false;dialog.stage('blocked-putText');
   guard.textContent='열 지정을 확인하지 않은 캡처 표가 있어 새 표로 바꾸지 않았습니다. 새 표를 넣으려면 ‘캡처 표 버리고 직접 입력’을 먼저 누르세요.';guard.hidden=false;return false}
  dialog.newWork(false,'putText');captured=false;showColumns({});text.value=trimBlankLines(t);preview.hidden=true;note('good','표를 붙여넣었습니다. 확인한 뒤 적용하세요.');text.focus();return true};
 dialog.note=note;
 dialog.addEventListener('paste',safe(async ev=>{dialog.stage('paste:'+(ev.target===text?'text':ev.target?.tagName)+':'+[...(ev.clipboardData?.types||[])].join('/'));const f=captureFile(ev);if(f){ev.preventDefault();await read(f);return}
  const t=clipText(ev);if(t&&ev.target!==text){ev.preventDefault();dialog.putText(t)}}));
 box.querySelector('.capture-clip').addEventListener('click',safe(()=>pasteFromSystem(dialog)));
 box.querySelector('.capture-open').addEventListener('click',()=>{file.value='';file.click()});
 file.addEventListener('change',safe(async()=>{if(file.files[0])await read(file.files[0])}));
 box.addEventListener('dragover',ev=>{ev.preventDefault();box.classList.add('drag')});
 box.addEventListener('dragleave',()=>box.classList.remove('drag'));
 box.addEventListener('drop',safe(async ev=>{ev.preventDefault();box.classList.remove('drag');const f=[...(ev.dataTransfer?.files||[])].find(x=>x.type.startsWith('image/'));if(f)await read(f);else note('bad','이미지 파일(PNG·JPG·BMP)을 놓아 주세요.')}));
 /* Closing (취소, Esc, after applying) ends a capture: its table goes with its column choices and checks,
    so a capture that was never checked cannot be applied later as plain text.  Typed or pasted text
    without a capture stays as before. */
 /* The 'close' event comes later, as a task of its own: by then the box may already be open again with new
    work in it (closed and reopened quickly), which that late cleanup would wipe.  The cleanup runs when the
    box actually closes instead (seen right after the change), and any work started before that is seen
    first ends the closed session (newWork reads the pending changes first). */
 const ended=()=>{if(captured||cap)text.value='';captured=false;dialog.querySelector('.capture-guard')?.setAttribute('hidden','');
  preview.hidden=true;preview.removeAttribute('src');info.hidden=true;showColumns({})};
 const closings=records=>{for(const r of records)if(r.oldValue!==null){
   readCount++;if(dialog.ocrJob){api('ocr_cancel',{job:dialog.ocrJob}).catch(()=>{});dialog.ocrJob=null}busy=false;
   dialog.stage('close');ended()}};
 const watcher=new MutationObserver(closings);watcher.observe(dialog,{attributes:true,attributeFilter:['open'],attributeOldValue:true});
}
/* OCR runs in its own process on this PC: start it, show the seconds, allow closing the box meanwhile. */
async function ocrJob(url,info,dialog,ticket){
 const {job}=await api('ocr_start',{image:url});dialog.stage?.('ocr_start:'+String(job).slice(0,6)+' t'+ticket+'/'+dialog.workToken?.());
 // the box's work changed while the reading was being started (closed, typed into, new input): stop it
 if(ticket!=null&&!dialog.isCurrent(ticket)){api('ocr_cancel',{job}).catch(()=>{});throw Error('취소했습니다.')}
 dialog.ocrJob=job;
 while(true){
  await new Promise(r=>setTimeout(r,500));
  if(dialog.ocrJob!==job)throw Error('취소했습니다.');
  const s=await api('ocr_status',{job});dialog.stage?.('status:'+s.state+':'+s.seconds);
  if(dialog.ocrJob!==job||(ticket!=null&&!dialog.isCurrent(ticket)))throw Error('취소했습니다.');     // closed while asking
  if(s.state==='done'){dialog.ocrJob=null;return s.result}
  if(s.state==='error'){dialog.ocrJob=null;throw Error(s.error)}
  info.textContent=`캡처 이미지에서 원소와 함유량을 읽는 중… ${Math.round(s.seconds)}초 (최대 ${s.limit}초 · 처음 한 번은 더 걸립니다). 기다리지 않으려면 취소하세요.`}}
function watchPasteBox(dialog){
 new MutationObserver(()=>{if(dialog.open)api('ocr_warm').catch(()=>{});else if(dialog.ocrJob){api('ocr_cancel',{job:dialog.ocrJob}).catch(()=>{});dialog.ocrJob=null}})
  .observe(dialog,{attributes:true,attributeFilter:['open']})}
/* The paste box a capture or table goes to from the page itself (no box open yet). */
function pasteDialogFor(){
 const page=document.body.dataset.page;
 if(page==='input'){$('#paste-text').value='';$('#paste-dialog').showModal();return $('#paste-dialog')}
 if(page==='compare'){const host=document.activeElement?.closest?.('[data-sample-id]');const button=host?.querySelector('[data-action="paste"]');
  if(!button){toast('붙여넣을 시료(정상부·불량부)의 입력 칸을 한 번 누른 뒤 다시 붙여넣으세요.');return null}
  button.click();return $('#cmp-paste-dialog')}
 toast('표나 캡처는 시료 입력 화면에서 붙여넣으세요.');return null}
/* Ctrl+V on an input page (not inside a text box) opens the right paste box. */
document.addEventListener('paste',safe(async ev=>{
 if($('dialog[open]'))return;const f=captureFile(ev),t=clipText(ev);
 if(!f&&!(t&&/\d/.test(t)&&/[\t\n,;]/.test(t)))return;
 const editable=ev.target?.closest?.('input,textarea,[contenteditable]');if(!f&&editable)return;
 ev.preventDefault();const d=pasteDialogFor();if(!d)return;
 if(f)await d.capture(f);else d.putText(t);
}));
function dataURLBlob(url){const [head,data]=url.split(',');const bytes=atob(data),out=new Uint8Array(bytes.length);for(let i=0;i<bytes.length;i++)out[i]=bytes.charCodeAt(i);return new Blob([out],{type:head.slice(5).split(';')[0]||'image/png'})}
/* Read this PC's clipboard through the local server: for PCs where the embedded view gets no
   usable paste (Ctrl+V not delivered, or the clipboard is handed only to approved programs). */
async function pasteFromSystem(dialog,target){
 /* The answer belongs to the box (and its current piece of work) or, with no box open, to the page and
    the field that asked: if the box was closed or reopened, another input started, or the page moved on,
    a late answer is dropped without a word. */
 const ticket=dialog?.newWork?dialog.newWork(true,'clipboard'):null,page=document.body.dataset.page,focus=document.activeElement;
 const d=await api('clipboard');dialog?.stage?.('clipboard-answer:'+d.kind+':t'+ticket+'/'+dialog?.workToken?.());
 if(dialog?.newWork){if(!dialog.isCurrent(ticket))return false}
 else if($('dialog[open]')||document.body.dataset.page!==page||document.activeElement!==focus)return false;
 if(d.kind==='image'){dialog=dialog||pasteDialogFor();if(dialog)await dialog.capture(dataURLBlob(d.image));return true}
 if(d.kind==='text'){
  const table=/[\t\n]/.test(d.text.trim());
  if(target&&(target.matches?.('textarea')||(!table&&target.matches?.('input:not([type=file]):not([type=checkbox]):not([type=radio])')))){
   dialog?.done?.(ticket);
   const s=target.selectionStart??target.value.length,e=target.selectionEnd??s;target.setRangeText(d.text.replace(/\r\n/g,'\n'),s,e,'end');target.dispatchEvent(new Event('input',{bubbles:true}));return true}
  dialog=dialog||pasteDialogFor();if(dialog)dialog.putText(d.text);return true}
 dialog?.done?.(ticket);
 if(dialog?.note)dialog.note('bad',d.message);else toast(d.message);return false}
/* Element search list inside the page.  The browser's own suggestion list (datalist) shows only the
   element already chosen once a value is in the box, and in the embedded Edge it may not open at all:
   this list opens on click, shows every element again for a filled box, and is searched by symbol,
   Korean or English name.  Choosing changes only the element (the row's numbers stay). */
const elementPicker=(()=>{
 let box=null,input=null,items=[],active=-1,fresh=false;
 const isElementInput=el=>!!el?.matches?.('input.element,input[data-field="element"]');
 const holder=()=>{if(!box){box=document.createElement('div');box.className='element-picker';box.setAttribute('role','listbox');box.hidden=true;document.body.appendChild(box);
  box.addEventListener('pointerdown',ev=>{ev.preventDefault();const o=ev.target.closest('[role=option]');if(o)choose(+o.dataset.i)})}return box};
 function find(q){q=String(q||'').trim().toLowerCase();const all=(config?.elements||[]).filter(e=>e.supported);if(!q)return all;
  const rank=e=>{const s=e.symbol.toLowerCase(),ko=(e.ko||'').toLowerCase(),en=(e.en||'').toLowerCase();
   if(s===q)return 0;if(s.startsWith(q))return 1;if(ko.startsWith(q)||en.startsWith(q))return 2;if(e.label.toLowerCase().includes(q))return 3;return 9};
  return all.map(e=>[rank(e),e]).filter(x=>x[0]<9).sort((a,b)=>a[0]-b[0]).map(x=>x[1])}
 function place(){const r=input.getBoundingClientRect(),b=holder(),below=innerHeight-r.bottom-8;
  b.style.left=Math.max(4,Math.min(r.left,innerWidth-260))+'px';b.style.minWidth=Math.max(220,r.width)+'px';
  if(below<170&&r.top>below){b.style.top='';b.style.bottom=(innerHeight-r.top+2)+'px';b.style.maxHeight=Math.min(300,r.top-8)+'px'}
  else{b.style.bottom='';b.style.top=(r.bottom+2)+'px';b.style.maxHeight=Math.min(300,below)+'px'}}
 function render(){const b=holder();b.innerHTML=items.length?items.slice(0,120).map((e,i)=>`<div role="option" data-i="${i}" class="${i===active?'active':''}" aria-selected="${i===active}">${esc(e.label)}</div>`).join(''):'<div class="none">일치하는 원소가 없습니다</div>';
  b.querySelector('.active')?.scrollIntoView({block:'nearest'})}
 function open(el,q){input=el;items=find(q);active=items.findIndex(e=>e.label===el.value);holder().hidden=false;place();render()}
 function close(){if(box)box.hidden=true;input=null}
 function choose(i){const e=items[i],el=input;if(!e||!el)return;el.value=e.label;close();
  el.dispatchEvent(new Event('input',{bubbles:true}));el.dispatchEvent(new Event('change',{bubbles:true}))}
 document.addEventListener('focusin',ev=>{if(isElementInput(ev.target)){fresh=true;open(ev.target,'')}else if(!box?.contains(ev.target))close()});
 document.addEventListener('pointerdown',ev=>{if(box&&!box.hidden&&!box.contains(ev.target)&&ev.target!==input)close();
  else if(isElementInput(ev.target)&&ev.target===document.activeElement&&(!box||box.hidden)){fresh=true;open(ev.target,'')}},true);
 document.addEventListener('input',ev=>{if(isElementInput(ev.target)&&document.activeElement===ev.target){fresh=false;open(ev.target,ev.target.value)}});
 document.addEventListener('keydown',ev=>{const el=ev.target;if(!isElementInput(el))return;
  if(ev.key==='ArrowDown'||ev.key==='ArrowUp'){ev.preventDefault();if(!box||box.hidden||input!==el)open(el,fresh?'':el.value);
   const n=items.length;if(!n)return;active=active<0?(ev.key==='ArrowDown'?0:n-1):(ev.key==='ArrowDown'?(active+1)%n:(active-1+n)%n);render();return}
  if(ev.key==='Enter'&&box&&!box.hidden&&active>=0&&input===el){choose(active);return}
  if(ev.key==='Escape'&&box&&!box.hidden){ev.preventDefault();ev.stopPropagation();close();return}
  if(ev.key==='Tab')close()},true);
 addEventListener('resize',()=>{if(box&&!box.hidden&&input)place()});
 document.addEventListener('scroll',ev=>{if(box&&!box.hidden&&input&&!box.contains(ev.target))place()},true);
 return {close,open:el=>open(el,'')};
})();
let inputSerial=0,stroke=null;
/* any change the user makes in a box (typing, deleting, a real paste) after Ctrl+V was pressed means the
   delayed fallback for that Ctrl+V is no longer wanted */
document.addEventListener('input',ev=>{if(ev.isTrusted!==false)inputSerial++},true);
/* One Ctrl+V, one table.  The browser's own paste and the delayed fallback (reading the clipboard through the
   local server) are two ways the same key press may arrive; whichever starts first owns the key press:
   - the browser's paste comes first: the fallback does nothing;
   - the fallback has started (its request is out or already answered): the browser's paste of that key press,
     arriving late, is dropped (no insertion into whatever box has the focus by then).
   A key press ends with the next key or click, so a later paste (a new Ctrl+V, the context menu) is normal. */
const strokeDialog=()=>document.activeElement?.closest?.('dialog[open]')||$('dialog[open]');
document.addEventListener('keydown',ev=>{if(['Control','Meta','Shift','Alt'].includes(ev.key))return;
 if((ev.ctrlKey||ev.metaKey)&&!ev.altKey&&!ev.shiftKey&&(ev.code==='KeyV'||ev.key.toLowerCase()==='v'))return;stroke=null},true);
document.addEventListener('pointerdown',()=>{stroke=null},true);
function strokePaste(ev){
 const s=stroke,d=strokeDialog();if(!s)return true;
 if(s.owner==='fallback'){ev.preventDefault();ev.stopImmediatePropagation();stroke=null;d?.stage?.('late-paste-dropped');return false}
 if(!s.owner&&ev.clipboardData?.types?.length){s.owner='browser';d?.stage?.('paste-first')}  // an empty paste (blocked clipboard) still falls back
 return true}
/* Checks only: hold the browser's paste for a while, then hand it to the page as the browser would (into the
   box that has the focus then), to reproduce a late paste at a chosen moment. */
function heldPaste(ev){
 const hold=window.edsTestHooks?.pasteHold;if(!hold||!ev.isTrusted)return false;
 const dt=new DataTransfer();for(const t of ev.clipboardData?.types||[])if(t!=='Files')dt.setData(t,ev.clipboardData.getData(t));
 // a paste on a box that is not a text box may come without its text (Edge): the check gives the text it set
 if(!dt.getData('text/plain')&&window.edsTestHooks?.pasteText)dt.setData('text/plain',window.edsTestHooks.pasteText);
 for(const f of ev.clipboardData?.files||[])dt.items.add(f);
 ev.preventDefault();ev.stopImmediatePropagation();strokeDialog()?.stage?.('paste-held');
 setTimeout(()=>{const target=document.activeElement||document.body,again=new ClipboardEvent('paste',{clipboardData:dt,bubbles:true,cancelable:true});
  target.dispatchEvent(again);
  if(!again.defaultPrevented&&target.matches?.('textarea,input:not([type=file]):not([type=checkbox]):not([type=radio])')){
   const t=dt.getData('text/plain');if(t){const a=target.selectionStart??target.value.length,b=target.selectionEnd??a;
    target.setRangeText(t,a,b,'end');target.dispatchEvent(new InputEvent('input',{bubbles:true,inputType:'insertFromPaste'}))}}},hold*1000);
 return true}
document.addEventListener('paste',ev=>{if(heldPaste(ev))return;strokePaste(ev)},true);
document.addEventListener('keydown',ev=>{
 if(!(ev.ctrlKey||ev.metaKey)||ev.altKey||ev.shiftKey||(ev.code!=='KeyV'&&ev.key.toLowerCase()!=='v'))return;
 if(ev.repeat)return;
 const target=document.activeElement,dialog=target?.closest?.('dialog[open]')||$('dialog[open]');
 const mine={owner:null};stroke=mine;
 const ticket=dialog?.workToken?.(),page=document.body.dataset.page,serial=inputSerial;
 dialog?.stage?.('ctrl-v');
 setTimeout(()=>{dialog?.stage?.(`fallback?owner:${mine.owner},current:${stroke===mine},input:${inputSerial!==serial}`);
  if(stroke!==mine||mine.owner||inputSerial!==serial)return;
  // the box was closed/reopened or got other input, or the page moved on: this Ctrl+V is over
  if(dialog?.isCurrent?(!dialog.isCurrent(ticket)):(dialog&&!dialog.open))return;
  if(!dialog&&($('dialog[open]')||document.body.dataset.page!==page||document.activeElement!==target))return;
  mine.owner='fallback';pasteFromSystem(dialog,target).catch(error)},400);
},true);
setupCapture('#paste-dialog','#paste-text');
window.edsReady=init().then(setupProjectFiles); window.edsReady.catch(error);
/* In a normal browser tab the local server stops after 3 idle minutes; keep it alive while the tab is open. */
if(!document.documentElement.classList.contains('suite-embedded'))setInterval(()=>{api('heartbeat').catch(()=>{})},30000);
/* Checks only (?test=1): actions the program's checks run in an Edge window, which has no script channel. */
async function pageTest(c){
 const wait=async(f,ms=60000)=>{const end=Date.now()+ms;while(Date.now()<end){const v=f();if(v)return v;await new Promise(r=>setTimeout(r,100))}throw Error('timeout')};
 const samples=()=>[...document.querySelectorAll('[data-sample-id]')].map(h=>({id:h.dataset.sampleId,
  rows:[...h.querySelectorAll('[data-row]')].map(r=>[r.querySelector('[data-field=element]')?.value.split(' ')[0]||'',r.querySelector('[data-field=mass]')?.value||'']).filter(r=>r[0])}));
 const target=(c.args||{}).target||0;
 if(c.test==='native_confirm'){const t=performance.now();const r=confirm('점검');return {result:r,ms:Math.round(performance.now()-t),visibility:document.visibilityState}}
 if(c.test==='compare_apply'||c.test==='capture_apply'){
  go('compare');await wait(()=>document.querySelectorAll('[data-sample-id] [data-action=paste]').length>target);
  const before=samples();
  document.querySelectorAll('[data-sample-id] [data-action=paste]')[target].click();const d=$('#cmp-paste-dialog');
  if(c.test==='capture_apply'){d.capture(dataURLBlob(c.args.image));await wait(()=>$('#cmp-paste-text').value.includes('Si'),150000)}
  else $('#cmp-paste-text').value=c.args.text;
  const text=$('#cmp-paste-text').value;$('#cmp-paste-apply').click();
  const asked=await wait(()=>($('#ask-dialog')?.open?'ask':(!d.open?'closed':null)),10000);
  const question=asked==='ask'?$('#ask-dialog .ask-text').textContent:null;if(asked==='ask')$('#ask-dialog .ask-yes').click();
  await wait(()=>!d.open,10000);
  const after=samples();
  return {text,question,before,after,elements:after[target].rows.map(r=>r[0]),error:$('#error').hidden?null:$('#error').textContent}}
 /* Real-input checks: the check clicks and types with the system's mouse and keyboard; the page only
    reports where things are and what they hold now. */
 const describe=el=>el?{tag:el.tagName,cls:el.className||'',field:el.dataset?.field||'',value:'value' in el?el.value:null,id:el.id||''}:null;
 const all=sel=>[...document.querySelectorAll(sel)];
 if(c.test==='setup_input'){go('input');populate(c.args.rows||[],c.args.mode||'simple',c.args.context||{});dirty=false;await new Promise(r=>setTimeout(r,100));return {ok:true}}
 if(c.test==='clip_script'){window.edsTestHooks={clipboard:c.args.answers||[],ocrDelay:c.args.ocr_delay||0,pasteHold:c.args.paste_hold||0,pasteText:c.args.paste_text||''};return {ok:true}}
 if(c.test==='go'){if(c.args.page==='compare'){go('compare')}else go(c.args.page);await new Promise(r=>setTimeout(r,150));return {ok:true}}
 if(c.test==='rect'){const el=all(c.args.selector)[c.args.index||0];if(!el)return {missing:c.args.selector};el.scrollIntoView({block:'center',inline:'nearest'});
  await new Promise(r=>setTimeout(r,120));const r=el.getBoundingClientRect();
  return {x:r.left,y:r.top,w:r.width,h:r.height,dpr:devicePixelRatio,iw:innerWidth,ih:innerHeight}}
 if(c.test==='inspect'){const rows=all('#rows tr').map(tr=>[...tr.querySelectorAll('input')].map(i=>i.value));
  const cmp=all('[data-sample-id]').map(h=>({id:h.dataset.sampleId,role:h.id.replace('cmp-',''),mode:h.querySelector('[data-mode]')?.value,
   rows:all(`[data-sample-id="${h.dataset.sampleId}"] [data-row]`).map(r=>[...r.querySelectorAll('input')].map(i=>i.value)),
   totals:Object.fromEntries(all(`[data-sample-id="${h.dataset.sampleId}"] [data-total]`).map(t=>[t.dataset.total,t.textContent]))}));
  const store=window.edsCompareState?.()||null;
  return {active:describe(document.activeElement),focus:document.hasFocus(),visibility:document.visibilityState,rows,cmp,store,
   totals:Object.fromEntries(all('#input-table tfoot [id^=total-], #input-table tfoot td').map((t,i)=>[t.id||String(i),t.textContent])),
   picker:!!$('.element-picker:not([hidden])'),pickerItems:all('.element-picker:not([hidden]) [role=option]').map(o=>o.textContent).slice(0,12),
   ask:$('#ask-dialog')?.open?$('#ask-dialog .ask-text').textContent:null,error:$('#error').hidden?null:$('#error').textContent,
   result:!$('#result-content').hidden,mode,sample:$('#sample')?.value,note:$('#note')?.value,page:document.body.dataset.page,toast:$('.toast')?.textContent||$('#toast')?.textContent||null,cmpError:$('#cmp-error')?.hidden===false?$('#cmp-error').textContent:null,
   paste:{open:!!$('#paste-dialog')?.open,text:$('#paste-text')?.value,state:$('#paste-dialog')?.captureState?.()||null,
    info:$('#paste-dialog .capture-info')?.hidden===false?$('#paste-dialog .capture-info').textContent:null,applyDisabled:!!$('#paste-apply')?.disabled,work:$('#paste-dialog')?.workLog,
    guard:$('#paste-dialog .capture-guard')?.hidden===false?$('#paste-dialog .capture-guard').textContent:null},
   cmpPaste:{open:!!$('#cmp-paste-dialog')?.open,text:$('#cmp-paste-text')?.value,state:$('#cmp-paste-dialog')?.captureState?.()||null,
    info:$('#cmp-paste-dialog .capture-info')?.hidden===false?$('#cmp-paste-dialog .capture-info').textContent:null,applyDisabled:!!$('#cmp-paste-apply')?.disabled,work:$('#cmp-paste-dialog')?.workLog,
    guard:$('#cmp-paste-dialog .capture-guard')?.hidden===false?$('#cmp-paste-dialog .capture-guard').textContent:null},
   analysis_rows:(window.edsLastAnalyzed||[]).filter(r=>r.element).map(r=>[r.element,r.mass==null||r.mass===''?null:Number(r.mass)])}}
 return {error:'unknown test'}}
/* Inside the suite: the host's commands and start-up times come through the local server
   (an Edge window has no other channel to the program). */
if(document.documentElement.classList.contains('suite-embedded')){
 const win=new URLSearchParams(location.search).get('win');
 /* Edge inside the program: a click in the page must also bring the keyboard here (otherwise the
    program around the page keeps the keys and typing, Backspace, arrows do nothing). */
 if(new URLSearchParams(location.search).get('edge')==='1')
  document.addEventListener('pointerdown',()=>{api('focus').catch(()=>{})},true);
 if(win)document.title='EDS 성분 분석 · '+win;  // lets the host find this Edge window
 let shown='';
 const bridge=async(reply)=>{try{const d=await api('bridge',{pending:pendingToolActions,reply});
  for(const c of d.commands||[]){
   if(c.refresh)window.refreshProjectTables?.();
   if(c.probe)bridge({id:c.probe,pending:pendingToolActions});
   if(c.test&&new URLSearchParams(location.search).get('test')==='1')pageTest(c).then(value=>bridge({id:c.id,value}),e=>bridge({id:c.id,value:{error:String(e)}}))}
  const m=d.info&&d.info.marks;
  if(m){const total=m['도구 선택부터 표시까지'];const text=`${d.info.engine}${total!=null?` · ${total}초`:''}`;
   if(text!==shown){shown=text;let v=$('#view-time');if(!v&&$('.studio-status')){v=document.createElement('small');v.id='view-time';$('.studio-status').insertBefore(v,$('#quit'))}if(v){v.title='EDS 화면 시작 단계별 시간(초): '+Object.entries(m).map(([k,x])=>`${k} ${x}`).join(' · ');v.textContent=text}}}
 }catch(e){}};
 setInterval(()=>bridge(),500);bridge();
}
