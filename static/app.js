'use strict';
const $=q=>document.querySelector(q);
const esc=x=>String(x??'').replace(/[&<>"']/g,v=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[v]));
let boot, current, page='assistant', seq=0, timer, history={}, pollingJobs=new Map();
const labels={overview:'Resumen',assistant:'Asistente',campaigns:'Google Ads',tasks:'Propuestas',drafts:'Propuestas',history:'Historial',settings:'Configuración',intel:'Diagnóstico',optimize:'Propuestas',research:'Investigación',autonomy:'Delegación',measurement:'Medición',reviews:'Revisiones'};
const content=$('#content');
function c(){return boot.clients.find(x=>x.id===current)}
async function api(path,body=null){
  const init=body===null?{}:{method:'POST',headers:{'Content-Type':'application/json','X-Local-Token':boot.token},body:JSON.stringify({client:current,...body})};
  const r=await fetch(path,init);const data=await r.json();if(!r.ok)throw Error(data.error||'Error de conexión');return data;
}
// An equivalent proposal is never duplicated silently: the operator chooses.
async function createDraft(path,body){
  let done;try{done=await api(path,body)}catch(e){if(!/propuesta equivalente/.test(e.message)||!window.confirm(e.message+'\n\n¿Quieres guardarla aparte de todas formas?'))throw e;done=await api(path,{...body,separate:true})}
  notify(done.outcome==='SAME'?'Ya existía una propuesta idéntica; no se ha duplicado':'Propuesta guardada');return done;
}
async function waitChatJob(cid,job){
  const key=cid+':'+job.id;if(pollingJobs.has(key))return pollingJobs.get(key);
  const poll=(async()=>{let failures=0;while(['QUEUED','RUNNING'].includes(job.status)){
    await new Promise(resolve=>setTimeout(resolve,750));
    try{job=await api('/api/chat/jobs?'+new URLSearchParams({client:cid,id:job.id}));failures=0}
    catch(e){if(++failures>=5)throw Error('Conexión interrumpida. Recarga el chat para recuperar el trabajo; no se ha reenviado.')}
  }if(job.status!=='COMPLETE')throw Error(job.error||'Trabajo sin resultado. Revisa el historial.');return job.result})();
  pollingJobs.set(key,poll);try{return await poll}finally{pollingJobs.delete(key)}
}
async function importResearch(cid,raw,filename,append,file){
  const payload={client:cid,csv:raw,append,filename};
  const preview=await api('/api/research/import',{...payload,preview:true});
  if(cid!==current)throw Error('Cliente cambiado antes de importar.');
  if(!preview.recognized_keywords&&preview.columns.length){
    const column=window.prompt('No se reconoció ninguna columna de palabras clave. Indica el nombre exacto de una de estas columnas, o cancela para no importar:\n'+preview.columns.join(' · '));
    if(column===null)throw Error('Importación cancelada; ningún dato modificado.');
    if(!preview.columns.includes(column))throw Error('Selecciona una columna exacta del archivo.');
    payload.column_map={keyword:column};
  }
  if(preview.identity==='NOT_DECLARED'&&!window.confirm('El archivo «'+filename+'» no declara a qué negocio pertenece. ¿Confirmas que es de '+c().name+'?'))throw Error('Importación cancelada; ningún dato modificado.');
  payload.reviewed=true;
  // The server archives the original first and links the study to that version.
  if(file)payload.original=await fileBase64(file);
  return api('/api/research/import',payload);
}
function notify(msg,bad=false){const t=$('#toast');t.textContent=msg;t.className='visible'+(bad?' bad':'');clearTimeout(timer);timer=setTimeout(()=>t.className='',5500)}
function title(h,p,extra=''){return '<div class="title"><div><h1>'+esc(h)+'</h1><p>'+esc(p)+'</p></div>'+extra+'</div>'}
function button(text,id,cls='primary'){return '<button type="button" class="'+cls+'" id="'+id+'">'+esc(text)+'</button>'}
function status(label,ok,detail){return '<div class="status"><i class="'+(ok?'ok':'')+'"></i><div><strong>'+esc(label)+'</strong><small>'+esc(detail)+'</small></div></div>'}
function metric(label,val,desc){return '<div class="card metric"><small>'+esc(label)+'</small><strong>'+esc(val)+'</strong><p>'+esc(desc)+'</p></div>'}
const money=x=>new Intl.NumberFormat('es-ES',{style:'currency',currency:'EUR'}).format(x);
const fmt=x=>new Intl.NumberFormat('es-ES',{maximumFractionDigits:2}).format(x);
function err(el,e){el.innerHTML='<div class="error">'+esc(e.message)+'</div>'}
function on(id,fn){const el=$('#'+id);if(el)el.addEventListener('click',fn)}
async function run(btn,fn){btn.disabled=true;try{await fn()}catch(e){notify(e.message,true)}finally{btn.disabled=false}}
async function count(){const id=current,mine=seq;try{const p=await api('/api/proposals?client='+encodeURIComponent(id)+'&status=PENDING&limit=1');if(id===current&&mine===seq){$('#count').textContent=p.total||'';const tab=$('#count-actions');if(tab)tab.textContent=p.total?' '+p.total:''}}catch{if(id===current&&mine===seq)$('#count').textContent=''}}
function refreshHeader(){ const frozen=boot.runtime?.frozen===true;$('#mode').textContent=frozen?'Escrituras bloqueadas':boot.write?'Escritura autorizable':'Solo lectura';$('#mode').className='mode'+(boot.write||frozen?' warn':'');const stop=$('#runtime-stop');stop.textContent=frozen?'Rearmar escrituras':'Parada de emergencia';stop.classList.toggle('frozen',frozen);stop.disabled=false;document.title=labels[page]+' · Altamira';document.querySelectorAll('#nav button').forEach(x=>{const active=x.dataset.page===page;x.classList.toggle('active',active);if(active){x.setAttribute('aria-current','page');x.scrollIntoView({block:'nearest',inline:'nearest'})}else x.removeAttribute('aria-current')});}
function go(p){page=p;seq++;refreshHeader();count();render()}
async function overview(){
  const mine=seq;
  content.innerHTML=title('Resumen',c().name+' · '+c().sector+' · últimos 30 días completos',button('Actualizar métricas','loadmetrics'))+'<div class="grid">'+metric('Gasto','—','Pulsa Actualizar métricas para leer Google Ads')+metric('Clics','—','Últimos 30 días completos')+metric('Conversiones','—','Acciones configuradas en Google Ads')+'</div><div class="section"><div class="section-head"><h2>Conexiones</h2>'+button('Comprobar conexiones','check-health','secondary')+'</div><div class="grid">'+status('Google Ads',boot.google&&c().configured,boot.google&&c().configured?'Credenciales definidas · sin verificar':'Faltan variables en .env')+status('Proveedor IA',boot.ai,boot.ai?(boot.ai_provider?.provider||'IA')+' · '+boot.model:'Configura el proveedor y el modelo')+status('Configuración comercial',c().monthly_cap!==null&&c().geo_ids.length>0,c().monthly_cap===null?'Presupuesto pendiente':money(c().monthly_cap)+' / mes · '+c().geo_ids.length+' zonas autorizadas')+'</div></div><div class="section"><div class="section-head"><h2>Rendimiento de campañas</h2>'+button('Ver campañas','viewads','secondary')+'</div><div id="recent" class="tablewrap"><div class="empty">Todavía no se han consultado datos de la cuenta.</div></div></div>';
  const healthHost=document.createElement('div');healthHost.className='card section';healthHost.innerHTML='<h2>Estado de APIs</h2><p class="muted">Usa Comprobar conexiones para probar acceso real de solo lectura.</p>';content.appendChild(healthHost);
 on('check-health',ev=>run(ev.currentTarget,async()=>{const r=await api('/api/health',{client:c().id});if(mine!==seq)return;healthHost.innerHTML='<h2>Estado de APIs</h2>'+r.checks.map(x=>status({oauth:'Acceso a Google',google_ads:'Google Ads',ga4_data:'Analytics: datos',ga4_admin:'Analytics: configuración',gtm:'Tag Manager',gsc:'Search Console',ai_provider:'Proveedor de IA'}[x.service]||x.service,x.status==='ok',({ok:'Responde',configured:'Configurado, sin comprobar'}[x.status]||x.status)+(x.detail?' · '+x.detail:''))).join('')+'<p class="muted">'+esc(r.note)+'</p>'}));
 on('viewads',()=>go('campaigns'));on('loadmetrics',ev=>run(ev.currentTarget,async()=>{const r=await api('/api/report',{kind:'campaigns',days:30});if(mine!==seq)return;const t=r.rows.reduce((a,x)=>{const m=x.metrics||{};a[0]+=Number(m.costMicros||0)/1e6;a[1]+=Number(m.clicks||0);a[2]+=Number(m.conversions||0);return a},[0,0,0]);content.querySelector('.grid').innerHTML=metric('Gasto',fmt(t[0]),'Moneda de la cuenta · filas devueltas')+metric('Clics',fmt(t[1]),'Últimos 30 días completos')+metric('Conversiones',fmt(t[2]),'Según objetivos de Ads');$('#recent').innerHTML=table(r.rows,'campaigns');notify('Datos reales actualizados')}));
}
function table(rows,kind){
 if(!rows.length)return '<div class="empty">No se encontraron filas para esta consulta.</div>';
 if(['campaigns','keywords','terms'].includes(kind)){
  let head=kind==='campaigns'?'Campaña':kind==='keywords'?'Keyword':'Término de búsqueda';
  return '<table><thead><tr><th>'+head+'</th><th>Campaña / Estado</th><th class="num">Impr.</th><th class="num">Clics</th><th class="num">CTR</th><th class="num">Coste*</th><th class="num">Conv.</th><th class="num">CPA*</th></tr></thead><tbody>'+rows.map(r=>{const m=r.metrics||{},im=Number(m.impressions||0),cl=Number(m.clicks||0),cost=Number(m.costMicros||0)/1e6,conv=Number(m.conversions||0),k=r.adGroupCriterion?.keyword;return '<tr><td>'+esc(kind==='campaigns'?r.campaign?.name:kind==='keywords'?k?.text+' · '+k?.matchType:r.searchTermView?.searchTerm)+'</td><td>'+esc(kind==='campaigns'?AltamiraView.stateName(r.campaign?.status):r.campaign?.name)+'</td><td class="num">'+fmt(im)+'</td><td class="num">'+fmt(cl)+'</td><td class="num">'+(im?fmt(cl/im*100)+'%':'—')+'</td><td class="num">'+fmt(cost)+'</td><td class="num">'+fmt(conv)+'</td><td class="num">'+(conv?fmt(cost/conv):'—')+'</td></tr>'}).join('')+'</tbody></table>';
 }
 return '<pre>'+esc(JSON.stringify(rows,null,2))+'</pre>';
}
function campaigns(){
 const mine=seq;content.innerHTML=title('Google Ads','Consulta campañas, keywords, términos y objetivos reales.')+'<div class="card"><div class="row"><label for="reportkind">Informe</label><select id="reportkind"><option value="campaigns">Rendimiento de campañas</option><option value="keywords">Palabras clave</option><option value="terms">Términos de búsqueda</option><option value="conversions">Acciones de conversión</option><option value="inventory">Inventario y presupuesto</option><option value="account">Cuenta y moneda</option></select><label for="days">Periodo</label><select id="days"><option value="7">7 días</option><option selected value="30">30 días</option><option value="90">90 días</option></select>'+button('Consultar','consult')+'</div><p class="muted section">* Coste y CPA en moneda de la cuenta. Las conversiones de Ads no equivalen necesariamente a clientes reales. La consulta tiene un límite de filas.</p></div><div id="report" class="tablewrap section"><div class="empty">Selecciona un informe para consultar Google Ads.</div></div>';
 on('consult',ev=>run(ev.currentTarget,async()=>{const kind=$('#reportkind').value,days=Number($('#days').value);$('#report').innerHTML='<div class="empty">Consultando Google Ads…</div>';try{const r=await api('/api/report',{kind,days});if(mine===seq)$('#report').innerHTML=table(r.rows,kind)}catch(e){if(mine===seq)err($('#report'),e)}}));
}
function renderProposals(host,items,cid,mine,reload){
 if(!host||mine!==seq||cid!==current)return;
 host.innerHTML=items.length?items.map((r,i)=>AltamiraView.proposal(r,{write:boot.write,index:i})).join(''):'<div class="empty">Las propuestas aparecerán aquí para validación y aprobación.</div>';
 host.querySelectorAll('.open-snapshot').forEach(b=>b.onclick=()=>run(b,async()=>{
  const r=await api('/api/research/compare',{client:cid,snapshot:b.dataset.snapshot});
  if(mine===seq&&cid===current)renderSnapshot(b.nextElementSibling,r.snapshot);
 }));
 const act=(selector,action)=>host.querySelectorAll(selector).forEach(b=>b.onclick=()=>run(b,async()=>{
  if(mine!==seq||cid!==current)return;const rec=items[Number(b.dataset.i)];
  try{
   const body={client:cid,id:rec.id};
   if(action==='validate-apply'){if(!window.confirm('¿Autorizas validar y ejecutar esta propuesta en Google Ads? '+rec.title+'\nLas campañas nuevas quedan pausadas. Los aumentos requieren consentimiento específico.'))return;body.confirm=rec.title}
   if(action==='apply'){const input=host.querySelector('.chat-confirm[data-i="'+b.dataset.i+'"]');body.confirm=input?.value;if(body.confirm!==rec.confirmation)throw Error('Escribe la confirmación exacta.');body.fingerprint=rec.result?.fingerprint||rec.result?.exemption?.fingerprint}
   const done=await api('/api/'+rec.kind+'/'+action,body);
   // Read the exact target back before presenting a successful local transition.
   await api('/api/proposals/get?'+new URLSearchParams({client:cid,id:rec.id,kind:rec.kind}));
   if(mine!==seq||cid!==current)return;
   if(action!=='validate'&&host.id==='chatApprovals'&&$('#proposal-status')?.value==='PENDING'&&!['DRAFT','VALIDATED','VALIDATING','CREATED_PAUSED','REVIEW_REQUIRED'].includes(done.status))$('#proposal-status').value='';
   count();notify(action==='validate'?'Validación completada: no se modificó Ads':'Resultado: '+AltamiraView.stateName(done.status));await reload();
  }catch(e){
   if(mine!==seq||cid!==current)return;
   // Any action can leave uncertain state: refresh the record after an error, never repeat the operation.
   try{await reload();count()}catch{}
   if(mine!==seq||cid!==current)return;
   AltamiraView.showProposalFailure(host,rec,action,e.message);
  }
 }));
 host.querySelectorAll('.chat-revise').forEach(b=>b.onclick=()=>{if(mine!==seq||cid!==current)return;const rec=items[Number(b.dataset.i)];const card=b.closest('.proposal-card');if(card.querySelector('.revision-editor'))return;const editor=document.createElement('div');editor.className='section revision-editor';card.appendChild(editor);revisionEditor(editor,cid,mine,reload,rec)});
 host.querySelectorAll('.chat-policy').forEach(b=>b.onclick=()=>{if(mine!==seq||cid!==current)return;const card=b.closest('.proposal-card');let box=card.querySelector('.policy-review');if(box){box.remove();return}box=document.createElement('div');box.className='section policy-review';card.appendChild(box);policyReview(box,cid,mine,items[Number(b.dataset.i)],reload)});
 act('.chat-validate','validate');act('.chat-verify','verify');act('.chat-run','validate-apply');act('.chat-apply','apply');
}
async function chatApprovals(cid,mine,offset=0){
 const host=$('#chatApprovals');if(!host||mine!==seq||cid!==current)return;
 try{
  const status=$('#proposal-status')?.value||'';
  const params={client:cid,limit:8,offset};if(status)params.status=status;
  const result=await api('/api/proposals?'+new URLSearchParams(params));if(mine!==seq||cid!==current||($('#proposal-status')?.value||'')!==status)return;
  renderProposals(host,result.items,cid,mine,()=>chatApprovals(cid,mine,offset));
  host.insertAdjacentHTML('beforeend','<div class="row"><small>'+esc(result.total)+' propuestas guardadas</small>'+(offset?'<button type="button" class="secondary" id="chat-proposals-prev">Anteriores</button>':'')+(result.next_cursor!==null?'<button type="button" class="secondary" id="chat-proposals-next">Siguientes</button>':'')+'</div>');
  on('chat-proposals-prev',ev=>run(ev.currentTarget,()=>chatApprovals(cid,mine,Math.max(0,offset-8))));on('chat-proposals-next',ev=>run(ev.currentTarget,()=>chatApprovals(cid,mine,result.next_cursor)));
 }catch(e){if(mine===seq)err(host,e)}
}
async function showLegacyContext(cid,mine,cursor=0){
 if(mine!==seq||cid!==current)return;
 const result=await api('/api/context/legacy?client='+encodeURIComponent(cid)+'&cursor='+cursor);
 if(mine!==seq||cid!==current)return;
 const host=$('#legacy-records');host.innerHTML='<p class="note">Confirma la procedencia en tus registros. Vincular a la cuenta '+esc(result.customer)+' solo recupera memoria local: no autoriza acciones. Las propuestas validadas necesitarán nueva validación.</p>'+result.items.map((r,i)=>'<div class="approval-card"><strong>'+esc(r.title||r.record_kind)+'</strong><p>'+esc(r.id)+' · '+esc(r.created)+' · '+esc(r.status)+'</p><button type="button" class="secondary context-attribute" data-i="'+i+'">Confirmar cuenta de este registro</button></div>').join('')+(result.next_cursor!==null?'<button type="button" class="secondary" id="legacy-next">Siguiente página</button>':'');
 host.querySelectorAll('.context-attribute').forEach(b=>b.onclick=()=>run(b,async()=>{
  if(mine!==seq||cid!==current)return;
  const r=result.items[Number(b.dataset.i)],expected='VINCULAR '+r.id+' A '+result.customer;
  if(window.prompt('Solo si has comprobado que este registro pertenece a esta cuenta, escribe:\n'+expected)!==expected)return;
  await api('/api/context/attribute',{client:cid,id:r.id,kind:r.kind,confirm:expected});
  // Read back the exact evidence through the normal account-scoped path.
  await api('/api/context/query',{client:cid,tool:r.record_kind==='diagnosis'?'get_diagnosis':'get_proposal',arguments:r.record_kind==='diagnosis'?{diagnosis_id:r.id}:{proposal_id:r.id,kind:r.kind}});
  if(mine===seq&&cid===current){notify('Registro vinculado; no se modificó Google Ads');go('assistant')}
 }));
 on('legacy-next',ev=>run(ev.currentTarget,()=>showLegacyContext(cid,mine,result.next_cursor)));
}
function receiptCard(receipt){
 if(!receipt)return '';
 return '<section class="note"><strong>Resultado del motor · '+esc(c().name)+'</strong><p>'+esc(receipt.summary).replaceAll('\n','<br>')+'</p><div class="row"><button class="secondary" data-copy-turn>Copiar resumen</button><button class="secondary" data-export-turn>Exportar turno</button></div></section>';
}
function referenceCards(refs=[]){
 return refs.filter(r=>['diagnosis','work','optimization','plans','campaign','document','memory','learning_scan','learning_change','business_comparison','seo_scan','cro_scan'].includes(r.kind)).map(r=>'<details class="approval-card reference-card"><summary>'+(r.revision?esc((r.relation==='latest'?'Vigente · ':'')+'r'+r.revision+' · '+r.id+' · '):'')+esc(r.kind==='cro_scan'?'Análisis de captación':r.kind==='seo_scan'?'Monitor SEO':r.kind==='business_comparison'?'Conciliación comercial':r.kind==='learning_scan'?'Oportunidades guardadas':r.kind==='learning_change'?'Impacto observado':r.kind==='memory'?'Memoria estratégica':r.kind==='document'?'Referencia de texto':r.kind==='diagnosis'?'Diagnóstico':r.kind==='plans'||r.kind==='campaign'?'Campaña propuesta':'Optimización')+' <small>'+esc(AltamiraView.when(r.created)||'sin fecha')+(['COMPLETE','ACTIVE',undefined,null,''].includes(r.status)?'':' · '+esc(AltamiraView.stateName(r.status)))+'</small></summary><p class="muted">Fuente local · '+esc(r.id)+(r.period?' · '+esc(r.period.join(' → ')):'')+' · Estado referenciado al responder; consulta el detalle para comprobar el estado actual. No acredita vigencia ni autorización.</p><button type="button" class="secondary" data-context-id="'+esc(r.id)+'" data-context-kind="'+esc(r.kind)+'">Ver evidencia guardada</button><div class="evidence-content"></div></details>').join('');
}
function wireDiagnosis(host,result,cid,mine){
 const target=document.createElement('div');target.className='diagnosis-dataset';host.appendChild(target);
 const load=async(dataset,offset=0,filters={})=>{
  if(mine!==seq||cid!==current)return;
  const page=await api('/api/context/query',{client:cid,tool:'get_diagnosis',arguments:{diagnosis_id:result.id,dataset,offset,limit:25,...filters}});
  if(mine!==seq||cid!==current)return;
  target.innerHTML='<h3>'+esc(dataset)+'</h3><form class="row dataset-filters"><label>ID campaña<input name="campaign_id" value="'+esc(filters.campaign_id||'')+'"></label><label>ID grupo<input name="group_id" value="'+esc(filters.group_id||'')+'"></label><label>ID anuncio<input name="ad_id" value="'+esc(filters.ad_id||'')+'"></label><button class="secondary">Filtrar evidencia</button></form>'+AltamiraView.rows(page.rows)+(page.available===false?'<p class="note">Informe no disponible en este diagnóstico; no significa cero resultados.</p>':'')+'<div class="row">'+(offset?'<button type="button" class="secondary dataset-prev">Anterior</button>':'')+(page.rows.next_cursor!==null?'<button type="button" class="secondary dataset-next">Siguiente</button>':'')+'</div><details><summary>JSON avanzado de esta página</summary><pre>'+esc(JSON.stringify(page,null,2))+'</pre></details>';
  target.querySelector('form').onsubmit=ev=>{ev.preventDefault();const args={};for(const [k,v] of new FormData(ev.currentTarget))if(v.trim())args[k]=v.trim();run(ev.submitter,()=>load(dataset,0,args))};
  const prev=target.querySelector('.dataset-prev'),next=target.querySelector('.dataset-next');if(prev)prev.onclick=()=>run(prev,()=>load(dataset,Math.max(0,offset-25),filters));if(next)next.onclick=()=>run(next,()=>load(dataset,page.rows.next_cursor,filters));
 };
 host.querySelectorAll('[data-dataset]').forEach(b=>b.onclick=()=>run(b,()=>load(b.dataset.dataset)));
}
function wireEvidence(host,cid,mine){
 host.querySelectorAll('[data-context-id], [data-turn-id]').forEach(b=>b.onclick=()=>run(b,async()=>{
  if(mine!==seq||cid!==current)return;
  let result;
  const target=b.parentElement.querySelector('.evidence-content');
  if(b.dataset.turnId){result=await api('/api/chat/turn?client='+encodeURIComponent(cid)+'&id='+encodeURIComponent(b.dataset.turnId));if(mine===seq&&cid===current)target.innerHTML=AltamiraView.trace(result)}
  else if(b.dataset.contextKind==='cro_scan'){
   result=await api('/api/cro/get?'+new URLSearchParams({client:cid,id:b.dataset.contextId}));
   if(mine===seq&&cid===current)target.innerHTML=croView(result);
  }
  else if(b.dataset.contextKind==='seo_scan'){
   result=await api('/api/seo/monitor/get?'+new URLSearchParams({client:cid,id:b.dataset.contextId}));
   if(mine===seq&&cid===current)target.innerHTML=seoScan(result);
  }
  else if(b.dataset.contextKind==='business_comparison'){
   result=await api('/api/business/get?'+new URLSearchParams({client:cid,id:b.dataset.contextId}));
   if(mine===seq&&cid===current)target.innerHTML=businessComparison(result);
  }
  else if(['learning_scan','learning_change'].includes(b.dataset.contextKind)){
   const kind=b.dataset.contextKind==='learning_scan'?'scans':'changes';
   result=await api('/api/learning/get?'+new URLSearchParams({client:cid,id:b.dataset.contextId,kind}));
   if(mine===seq&&cid===current)target.innerHTML=kind==='scans'?learningScan(result):learningChange(result);
  }
  else if(b.dataset.contextKind==='memory'){
   result=await api('/api/memory/get?'+new URLSearchParams({client:cid,id:b.dataset.contextId}));
   if(mine===seq&&cid===current){target.innerHTML=memoryDetail(result)+'<button type="button" class="secondary open-memory">Abrir memoria estratégica</button>';target.querySelector('.open-memory').onclick=()=>$('#tab-memory')?.click()}
  }
  else if(b.dataset.contextKind==='document'){
   result=await api('/api/documents/get?'+new URLSearchParams({client:cid,id:b.dataset.contextId}));
   if(mine===seq&&cid===current){target.innerHTML='<h3>'+esc(result.title)+'</h3><pre>'+esc(result.text)+'</pre><p class="muted">'+esc(result.note)+'</p>'+(result.next_cursor!==null?'<button type="button" class="secondary open-documents">Ver documento completo en Archivos</button>':'');const open=target.querySelector('.open-documents');if(open)open.onclick=()=>{$('#tab-files')?.click()}}
  }
  else if(b.dataset.contextKind==='diagnosis'){
   result=await api('/api/context/query',{client:cid,tool:'get_diagnosis',arguments:{diagnosis_id:b.dataset.contextId}});
   if(mine===seq&&cid===current){target.innerHTML=AltamiraView.diagnosis(result);wireDiagnosis(target,result,cid,mine)}
  }else{
   result=await api('/api/proposals/get?'+new URLSearchParams({client:cid,id:b.dataset.contextId,kind:['plans','campaign'].includes(b.dataset.contextKind)?'plans':'work'}));
   const refresh=async()=>{const rec=await api('/api/proposals/get?'+new URLSearchParams({client:cid,id:result.id,kind:result.kind}));renderProposals(target,[rec],cid,mine,refresh);await chatApprovals(cid,mine)};
   if(mine===seq&&cid===current)renderProposals(target,[result],cid,mine,refresh);
  }
 }));
}
const workspaceTabs={context:'Contexto',actions:'Propuestas',memory:'Memoria',files:'Archivos',follow:'Seguimiento'};
const selectedPanel=new Map(),draftMessages=new Map(),activeChats=new Map();
async function assistant(){
 const cid=current,mine=seq,valid=()=>mine===seq&&cid===current&&page==='assistant';
 const suggestions=[
 ['Auditar cuenta','Realiza una auditoría profunda de 30 días, compara con el periodo anterior y genera un plan de optimización priorizado.','30 días frente al periodo anterior y plan priorizado'],
 ['Optimizar anuncios','Analiza las keywords y anuncios RSA, y propón cambios ejecutables con evidencias.','Keywords y RSA, con cambios listos para aprobar'],
 ['Medir conversiones','Revisa la medición y acciones de conversión; identifica problemas de atribución y objetivos.','Acciones, objetivos y atribución'],
 ['Crear campaña','Estudia mis servicios y archivos adjuntos. Diseña una campaña Search pausada con anuncios y landing.','Search en pausa, con anuncios y landing'],
 ['SEO y CRO','Audita las landings, su indexación, posición y oportunidades de CRO.','Indexación, posiciones y landings'],
 ['Contrastar Semrush','Contrasta mi estudio de Semrush con las campañas de Google Ads: oportunidades, gasto sin conversiones, CPC y negativas que bloquean. Prioriza qué hacer.','Tu estudio frente a lo que compras'],
 ['Revisión de optimización','/revisar-ads ','Lectura directa de Ads, sin IA'],
 ['Oportunidades','Revisa las oportunidades del último análisis guardado y el impacto de cambios verificados. Prioriza el siguiente plan de optimización; no deduzcas causalidad.','Último análisis e impacto de lo aplicado'],
 ['Memoria estratégica','Revisa mis objetivos, decisiones y experimentos vigentes. Contrástalos con los resultados guardados e indica qué aprendizaje conviene registrar.','Objetivos, decisiones y experimentos']
 ];
 content.innerHTML='<div class="workspace-head"><div><h1>'+esc(c().name)+'</h1><p>'+esc(c().domain)+' · '+esc(c().sector)+'</p></div><div class="workspace-status"><span class="chip">'+esc(boot.ai?(boot.ai_provider?.provider||'IA')+(boot.ai_provider?.tools?' · herramientas':' · solo texto'):'IA sin configurar')+'</span><span class="chip">'+esc(c().automation_measurement_ready?'Medición declarada para automatización':c().measurement_declared_by_operator?'Reconfirmar acciones Ads':'Medición pendiente')+'</span><button type="button" class="secondary" id="workspace-refresh">Actualizar contexto</button></div></div>'+
 '<div class="workspace-layout"><section class="card chat workspace-chat"><div class="chat-top"><div><strong>Conversación</strong><small>'+esc(boot.model||'Modelo sin configurar')+'</small></div><button type="button" class="secondary" id="clearchat">Limpiar chat</button></div><div id="messages" class="messages" role="log" aria-live="polite"><div class="empty">Recuperando conversación…</div></div><div class="quick-prompts" aria-label="Consultas sugeridas">'+suggestions.map(([label,prompt,hint])=>'<button type="button" class="secondary suggestion" data-prompt="'+esc(prompt)+'">'+esc(label)+'<span>'+esc(hint)+'</span></button>').join('')+'</div><div id="pending-task" class="pending-task" aria-live="polite" hidden></div><form class="composer" id="chatForm"><textarea id="prompt" placeholder="Pide un análisis, una auditoría o un cambio en las campañas" required maxlength="10000" aria-label="Mensaje"></textarea><button class="primary" type="submit" id="send" disabled>Enviar</button></form><div class="composer-tools"><button type="button" id="openfiles" class="secondary">Adjuntar archivos</button><details class="execution-option"><summary>Opciones de ejecución</summary><label class="approval-confirm"><input type="checkbox" id="chat-auto-run" '+(!boot.write?'disabled':'')+'> Validar y ejecutar propuestas elegibles de la siguiente petición. Sin aumentos ni cambios con diff obligatorio; activación de campaña y puja delegada requieren autorización específica.</label></details><small>Sin datos clínicos ni secretos.</small></div><div id="chat-state" class="chat-state" role="status"></div></section>'+
 '<aside class="card workspace-panel"><div class="panel-top"><h2>Espacio del cliente</h2><nav class="workspace-tabs" role="tablist" aria-label="Contexto y acciones">'+Object.entries(workspaceTabs).map(([key,label])=>'<button type="button" role="tab" id="tab-'+key+'" data-panel="'+key+'" aria-controls="panel-'+key+'" aria-selected="false">'+label+'<small class="tab-count" id="count-'+key+'"></small></button>').join('')+'</nav></div>'+
 '<section class="workspace-pane" role="tabpanel" id="panel-context" aria-labelledby="tab-context"><div id="context-summary"></div><div class="row chat-tools"><label>Periodo<select id="chat-diagnostic-days"><option>7</option><option selected>30</option><option>90</option></select></label>'+button('Ejecutar diagnóstico','chat-diagnose','secondary')+'</div><div id="shared-context"><p class="muted">Recuperando evidencia local…</p></div></section>'+
 '<section class="workspace-pane" role="tabpanel" id="panel-actions" aria-labelledby="tab-actions" hidden><div class="section-head"><h2>Propuestas de Ads</h2>'+button('Nueva propuesta','chat-create','secondary')+'</div><p class="muted">Valida y aprueba el cambio exacto. Los aumentos necesitan consentimiento específico.</p><label class="proposal-filter">Estado <select id="proposal-status"><option value="PENDING" selected>Pendientes</option><option value="">Todas</option><option value="DRAFT">Borradores</option><option value="VALIDATED">Validadas</option><option value="REVIEW_REQUIRED">Requieren revisión</option><option value="VERIFIED">Verificadas</option></select></label><div id="chat-editor"></div><div id="chatApprovals"></div><div id="chat-measurement"></div><button type="button" class="secondary" id="chatplans">Abrir todas las tareas</button></section>'+
 '<section class="workspace-pane" role="tabpanel" id="panel-memory" aria-labelledby="tab-memory" hidden><div id="workspace-memory"><p class="muted">Recuperando memoria local…</p></div></section>'+
 '<section class="workspace-pane" role="tabpanel" id="panel-files" aria-labelledby="tab-files" hidden><div id="workspace-documents"></div><div class="section"><h3>Investigación de palabras clave</h3><div id="research-meta" class="muted"></div><label class="upload-label">CSV, TSV o JSON<input id="chatfile" type="file" multiple accept=".csv,.tsv,.json,text/csv,text/tab-separated-values,application/json"></label><button type="button" class="secondary" id="chatimport">Incorporar estudios</button><button type="button" class="secondary" id="openlibrary">Abrir biblioteca</button><p class="muted" id="attachstatus">Las palabras clave se añaden al estudio y el archivo completo se guarda en la biblioteca, sin acceso para la IA.</p></div></section>'+
 '<section class="workspace-pane" role="tabpanel" id="panel-follow" aria-labelledby="tab-follow" hidden><div id="workspace-business"></div><div id="workspace-sources"></div><div id="workspace-experiments"></div><div id="workspace-knowledge"></div><div id="workspace-learning"></div><div id="workspace-cro"></div><div id="workspace-seo"></div><div id="workspace-follow"></div><div class="row section">'+button('Configurar revisiones','openreviews','secondary')+button('Auditar medición','openmeasurement','secondary')+'</div></section></aside></div>';
 const el=$('#messages'),form=$('#chatForm'),prompt=$('#prompt'),send=$('#send'),state=$('#chat-state');
 let historyReady=false,recoveryChecked=false;
 let panelsReady=false;
 const panels=AltamiraView.lazyPanels(loadPanel,valid);
 const panel=(name,focus=false)=>{if(!valid()||!workspaceTabs[name])return;selectedPanel.set(cid,name);for(const key of Object.keys(workspaceTabs)){const active=key===name;$('#panel-'+key).hidden=!active;const tab=$('#tab-'+key);tab.setAttribute('aria-selected',String(active));tab.tabIndex=active?0:-1;if(active&&focus)tab.focus()}if(panelsReady)void panels.show(name)};
 panel(selectedPanel.get(cid)||'context');content.querySelectorAll('[data-panel]').forEach(b=>{b.onclick=()=>panel(b.dataset.panel);b.onkeydown=ev=>{const keys=Object.keys(workspaceTabs),i=keys.indexOf(b.dataset.panel);let j;if(ev.key==='ArrowRight')j=(i+1)%keys.length;else if(ev.key==='ArrowLeft')j=(i+keys.length-1)%keys.length;else if(ev.key==='Home')j=0;else if(ev.key==='End')j=keys.length-1;else return;ev.preventDefault();panel(keys[j],true)}});
 const localAdsReview=message=>/^\s*\/revisar-ads(?:\s|$)/i.test(message);
 const rememberPrompt=()=>{draftMessages.set(cid,prompt.value);busy()};
 prompt.value=draftMessages.get(cid)||'';prompt.oninput=rememberPrompt;
 content.querySelectorAll('.suggestion').forEach(b=>b.onclick=()=>{prompt.value=b.dataset.prompt;rememberPrompt();prompt.focus()});
 on('openfiles',()=>{panel('files',true);if(matchMedia('(max-width: 1050px)').matches)$('#panel-files').scrollIntoView({block:'start',behavior:'smooth'})});
 on('openreviews',()=>go('reviews'));on('openmeasurement',()=>go('measurement'));on('chatplans',()=>go('tasks'));
 let drawn=null;
 function draw(){
  if(!valid())return;const rows=history[cid]||[];
  const pending=()=>{el.querySelector('.pending')?.remove();if(activeChats.has(cid))el.insertAdjacentHTML('beforeend','<div class="message bot pending" role="status"><div class="msg-label">Altamira</div><div>Consulta en curso. Puedes cambiar de cliente sin repetirla.</div></div>')};
  // Same conversation: keep opened cards and the reading position.
  const snapshot=JSON.stringify(rows);if(snapshot===drawn)return pending();drawn=snapshot;
  el.parentElement.classList.toggle('is-empty',!rows.length);
  el.innerHTML=rows.length?rows.map(x=>'<div class="message '+(x.role==='user'?'user':'bot')+'"><div class="msg-label">'+(x.role==='user'?'Tú':'Altamira')+'</div>'+(x.role==='assistant'?receiptCard(x.receipt)+'<div class="answer-text">'+AltamiraView.chatText(x.content)+'</div>':'<div class="user-text">'+esc(x.content)+'</div>')+referenceCards(x.references)+(x.turn_id?'<details><summary>Trazabilidad del turno</summary><button type="button" class="secondary" data-turn-id="'+esc(x.turn_id)+'">Ver fuentes y herramientas</button><div class="evidence-content"></div></details>':'')+'</div>').join(''):'<div class="chat-welcome"><h2>¿Qué revisamos en '+esc(c().name)+'?</h2><p>Escribe tu petición o parte de una de estas. Ningún cambio llega a Google Ads sin tu aprobación o una delegación tuya.</p></div>';
  el.querySelectorAll('.message').forEach((node,index)=>{
   const receipt=rows[index].receipt;if(!receipt)return;
   const copy=node.querySelector('[data-copy-turn]');
   copy.onclick=()=>run(copy,async()=>{await navigator.clipboard.writeText(receipt.summary);notify('Resumen copiado')});
   node.querySelector('[data-export-turn]').onclick=()=>{
    const link=document.createElement('a');link.download='turno-'+receipt.turn_id+'.json';
    link.href=URL.createObjectURL(new Blob([JSON.stringify(receipt,null,2)],{type:'application/json'}));
    link.click();setTimeout(()=>URL.revokeObjectURL(link.href),1000);
   };
  });
  wireEvidence(el,cid,mine);pending();
  const asked=el.querySelectorAll('.message.user');el.scrollTop=asked.length?asked[asked.length-1].offsetTop:0
 }
 function busy(){
  if(!valid())return;const active=activeChats.has(cid);
  const canSend=boot.ai||localAdsReview(prompt.value);
  send.disabled=active||!canSend||!historyReady||!recoveryChecked;send.textContent=active?'Analizando…':'Enviar';$('#clearchat').disabled=active;
  state.textContent=active?'Trabajo en segundo plano. Los resultados se recuperan desde el servidor.':!canSend?'Usa Revisión de optimización para consultar Ads sin proveedor de IA.':!historyReady?'No se ha recuperado el historial. Pulsa Actualizar contexto.':'';
 }
 async function refreshContext(){
  try{
   const ctx=await api('/api/context?client='+encodeURIComponent(cid));if(!valid())return;
   const d=ctx.latest_diagnosis,m=d?.current||{},pending=ctx.pending_proposals.total;
   $('#count-actions').textContent=pending?' '+pending:'';$('#count').textContent=pending||'';
   $('#context-summary').innerHTML='<div class="mini-stats"><div><small>Propuestas pendientes</small><strong>'+esc(pending)+'</strong></div><div><small>Último diagnóstico</small><strong>'+esc(AltamiraView.when(d?.period?.[1])||'—')+'</strong></div></div>'+(d?'<div class="source-period">Diagnóstico guardado · '+esc(d.period?.map(AltamiraView.when).join(' a ')||'Sin periodo')+'</div><div class="mini-stats"><div><small>Clics</small><strong>'+esc(m.clicks??'—')+'</strong></div><div><small>Conversiones Ads</small><strong>'+esc(m.conversions??'—')+'</strong></div></div>':'<p class="muted">Sin diagnóstico guardado. Ejecuta uno para que el asistente disponga de evidencia.</p>');
   $('#research-meta').textContent=ctx.research.available?ctx.research.rows+' palabras clave · '+(AltamiraView.when(ctx.research.modified_at)||'fecha desconocida'):'Sin estudio importado.';
   const host=$('#shared-context');
   host.innerHTML='<h3>Evidencia guardada</h3><p class="muted">No representa el estado remoto actual ni autoriza acciones.</p>'+(ctx.legacy_excluded?'<p class="note">'+esc(ctx.legacy_excluded)+' registros heredados sin cuenta confirmada.</p><button type="button" class="secondary" id="context-legacy">Revisar registros sin cuenta</button><div id="legacy-records"></div>':'')+referenceCards(ctx.references)+onboardingPanel(ctx);
   wireEvidence(host,cid,mine);host.querySelectorAll('[data-step]').forEach(b=>b.onclick=()=>b.dataset.step==='diagnose'?$('#chat-diagnose').click():b.dataset.step==='research'?panel('files'):go(b.dataset.step));on('context-legacy',ev=>run(ev.currentTarget,()=>showLegacyContext(cid,mine)));
  }catch(e){if(valid())err($('#shared-context'),e)}
 }
 async function refreshHistory(){
  try{const h=await api('/api/chat/history?client='+encodeURIComponent(cid));if(valid()){history[cid]=h;historyReady=true;draw();busy()}}catch(e){if(valid()){historyReady=false;drawn=null;err(el,e);busy()}}
 }
 async function refreshFollow(){
  const host=$('#workspace-follow');
  try{const r=await api('/api/reviews?client='+encodeURIComponent(cid));if(!valid())return;const latest=r.runs?.[0],mon=latest?.result?.monitor;
   host.innerHTML='<h3>Revisiones programadas</h3><p class="muted">'+(r.schedule.enabled?'Activas · cada '+esc(r.schedule.interval_days)+' día(s)':'Desactivadas')+'</p><p>Próxima: '+esc(r.schedule.next_due||'—')+'</p>'+(latest?'<h3>Última revisión</h3><p>'+esc(latest.status)+' · '+esc(latest.started)+'</p>'+(mon?.flags||[]).map(f=>'<p class="warning">'+esc(f.message)+'</p>').join(''):'<p class="muted">Aún no hay resultados guardados.</p>')+'<p class="muted">El servidor local debe permanecer encendido.</p>';
  }catch(e){if(valid())err(host,e)}
 }
 async function loadPanel(name){
  if(!valid())return;
  if(name==='context')return refreshContext();
  if(name==='actions')return Promise.allSettled([chatApprovals(cid,mine),measurementCards($('#chat-measurement'),cid,mine,true)]);
  if(name==='files')return workspaceDocuments(cid,mine);
  if(name==='memory')return workspaceMemory(cid,mine);
  if(name==='follow')return Promise.allSettled([workspaceLearning(cid,mine,refreshContext),workspaceSEO(cid,mine,refreshContext),workspaceCRO(cid,mine,refreshContext),workspaceBusiness(cid,mine,refreshContext),workspaceSources(cid,mine,refreshContext),workspaceExperiments(cid,mine,refreshContext),workspaceKnowledge(cid,mine,refreshContext),refreshFollow()]);
 }
 async function refreshPanels(){
  if(!valid())return;
  panelsReady=true;panels.invalidate(Object.keys(workspaceTabs));
  const active=selectedPanel.get(cid)||'context';
  await Promise.allSettled([...new Set(['context',active])].map(name=>panels.show(name)));
 }
 async function refreshTask(){
  const host=$('#pending-task');
  try{const task=await api('/api/chat/task?client='+encodeURIComponent(cid));if(!valid())return;
   host.hidden=!task||!task.replies.length;if(host.hidden)return;
   host.innerHTML='<div><strong>'+esc(task.label)+'</strong><span>'+esc(task.title)+'</span></div><div class="row">'+task.replies.map((r,i)=>'<button type="button" class="'+(i?'secondary':'primary')+'">'+esc(r.label)+'</button>').join('')+'</div>';
   host.querySelectorAll('button').forEach((b,i)=>b.onclick=()=>ask(task.replies[i].message));
  }catch{if(valid())host.hidden=true}
 }
 on('workspace-refresh',ev=>run(ev.currentTarget,async()=>{await Promise.allSettled([refreshHistory(),refreshPanels(),refreshTask()]);if(valid()){try{const job=await api('/api/chat/jobs?client='+encodeURIComponent(cid));if(!valid())return;recoveryChecked=true;if(job&&!activeChats.has(cid))track(Promise.resolve(job));busy();notify('Contexto local actualizado')}catch(e){notify(e.message,true)}}}));
 on('chat-diagnose',ev=>run(ev.currentTarget,async()=>{
  const done=await api('/api/diagnose',{client:cid,days:Number($('#chat-diagnostic-days').value)});if(!valid())return;await refreshContext();if(!valid())return;
  const b=[...$('#shared-context').querySelectorAll('[data-context-id]')].find(x=>x.dataset.contextId===done.id);if(b){b.parentElement.open=true;b.click()}notify('Diagnóstico guardado')
 }));
 $('#proposal-status').onchange=()=>chatApprovals(cid,mine);
 on('chat-create',()=>proposalEditor($('#chat-editor'),cid,mine,async()=>{await chatApprovals(cid,mine);await refreshContext()}));
 on('chatimport',ev=>run(ev.currentTarget,async()=>{
  const files=[...$('#chatfile').files];if(!files.length)throw Error('Selecciona uno o varios estudios CSV, TSV o JSON.');
  if(!window.confirm('¿Incorporar estos estudios a '+c().name+' para consulta por la IA? No adjuntes información personal ni credenciales.'))return;
  let imported=0;for(const f of files){if(!valid())throw Error('Cliente cambiado.');const raw=await readStudyFile(f,studyMaxChars());if(!valid())throw Error('Cliente cambiado.');const r=await importResearch(cid,raw,f.name,true,f);imported=r.rows;}
  if(valid()){$('#attachstatus').textContent=files.length+' archivo(s) incorporado(s) · '+imported+' filas en el estudio';$('#chatfile').value='';await refreshContext();notify('Investigación disponible para el asistente')}
 }));
 on('openlibrary',()=>go('research'));
 on('clearchat',ev=>{if(activeChats.has(cid))return;if(window.confirm('¿Borrar solo el historial del chat de este cliente? La evidencia se conserva.'))run(ev.currentTarget,async()=>{await api('/api/chat/clear',{client:cid});await refreshHistory()})});
 // One task per client in the UI, with the persisted server job as authority.
 // Do not append fabricated errors/results to the conversation. History is re-read after completion.
 async function track(jobPromise){
  if(activeChats.has(cid))return;const token={};activeChats.set(cid,token);busy();draw();
  try{const job=await jobPromise;const result=await waitChatJob(cid,job);
   if(result.memory_changes?.length)selectedPanel.set(cid,'memory');
   if(result.changes?.length||result.plans?.length||result.measurement_changes?.length){selectedPanel.set(cid,'actions');if(valid())$('#proposal-status').value=result.autonomous?.length?'':'PENDING';}
  }catch(e){if(current===cid&&page==='assistant')notify(e.message,true)}
  finally{
   if(activeChats.get(cid)===token)activeChats.delete(cid);
   if(current===cid&&page==='assistant'){if(valid()){busy();panelsReady=false;panel(selectedPanel.get(cid)||'context');await Promise.allSettled([refreshHistory(),refreshPanels(),refreshTask()]);if(valid())busy()}else go('assistant')}
  }
 }
 function ask(q,execute_validated=false){
  if(!valid()||activeChats.has(cid)||!historyReady||!recoveryChecked)return;
  $('#pending-task').hidden=true;history[cid]??=[];history[cid].push({role:'user',content:q});
  track(api('/api/chat/jobs',{client:cid,message:q,execute_validated}));
 }
 form.onsubmit=ev=>{
  ev.preventDefault();if(!valid()||activeChats.has(cid)||!historyReady||!recoveryChecked)return;
  const q=prompt.value.trim();if(!q||(!boot.ai&&!localAdsReview(q)))return;
  const execute_validated=!localAdsReview(q)&&$('#chat-auto-run').checked;
  if(execute_validated&&!window.confirm('¿Autorizas ejecución real en Google Ads de las propuestas elegibles de esta petición?'))return;
  $('#chat-auto-run').checked=false;draftMessages.delete(cid);prompt.value='';
  ask(q,execute_validated);
 };
 await Promise.allSettled([refreshHistory(),refreshPanels(),refreshTask()]);
 if(!valid())return;
 try{const job=await api('/api/chat/jobs?client='+encodeURIComponent(cid));if(!valid())return;recoveryChecked=true;if(job&&!activeChats.has(cid))track(Promise.resolve(job))}catch(e){if(valid())notify(e.message,true)}
 busy();
}
const businessStages={received:'Solicitudes',qualified:'Cualificadas',booked:'Citas',customers:'Nuevos clientes'};
const businessHeader='fecha;solicitudes;cualificadas;citas;nuevos clientes;solicitudes ads;cualificadas ads;citas ads;clientes ads;cobertura;atribucion;cohorte';
function businessFunnel(f){return f?'<div class="biz-funnel">'+Object.entries(businessStages).map(([k,label])=>'<div><small>'+esc(label)+'</small><strong>'+esc(f[k])+'</strong></div>').join('')+'</div>':'<p class="muted">No hay cobertura suficiente para obtener un total fiable.</p>'}
function businessRowDetail(r){
 const paid=Object.fromEntries(Object.keys(businessStages).map(k=>[k,r['ads_'+k]]));
 return businessFunnel(r)+'<p class="muted">Google Ads</p>'+(paid.received===null?'<p class="muted">No hay atribución disponible.</p>':businessFunnel(paid))+
 '<p class="muted">'+esc(r.coverage==='complete'?'Completa':'Parcial')+' · '+esc(r.attribution==='complete'?'Atribución completa':'Atribución desconocida')+' · '+esc(r.cohort==='closed'?'Cerrada':'Abierta')+'</p>';
}
function businessComparison(r){
 const show=(label,w)=>'<section class="biz-window"><h4>'+label+' · '+esc(w.period.join(' → '))+'</h4><p class="muted">'+esc(w.days_recorded)+'/'+esc(w.days_expected)+' días registrados · '+(w.coverage_complete?'Cobertura completa':'Cobertura incompleta')+' · '+(w.cohorts_closed?'Cohortes cerradas':'Cohortes abiertas o sin confirmar')+'</p>'+
 '<h4>Todos los canales</h4>'+businessFunnel(w.total_funnel)+'<h4>Solicitudes registradas de Google Ads</h4>'+businessFunnel(w.google_ads_funnel)+
 '<p>Informe Ads: '+esc(w.ads_report.cost_eur??'—')+' € · '+esc(w.ads_report.reported_conversions??'—')+' conversiones · '+esc(w.ads_report.clicks??'—')+' clics.</p>'+
 '<div class="biz-funnel">'+[['Coste/solicitud Ads',w.period_cost_per_recorded_ads_inquiry_eur],['Coste/cualificada Ads',w.period_cost_per_qualified_eur],['Coste/cita Ads',w.period_cost_per_booked_eur],['Coste/cliente Ads',w.period_cost_per_customer_eur]].map(([k,v])=>'<div><small>'+esc(k)+'</small><strong>'+esc(v===null?'—':money(v))+'</strong></div>').join('')+'</div>'+
 '<p class="muted">Costes orientativos por periodo, no CPA atribuido. '+(!w.attribution_complete?'Atribución incompleta; no se calculan costes reales por canal.':'')+(!w.cohorts_closed?'Las etapas posteriores están abiertas; no se calculan sus costes.':'')+'</p></section>';
 return '<p class="'+(r.stale?'warning':'muted')+'">'+(r.stale?'Hay versiones nuevas de las cohortes: pulsa Conciliar de nuevo. ':'')+esc(r.status==='COMPLETE'?'Cobertura conciliada':'Conciliación incompleta')+' · '+esc(r.timezone)+'</p>'+show('Actual',r.current)+show('Anterior',r.previous)+'<p class="note">'+esc(r.note)+'</p>';
}
async function workspaceBusiness(cid,mine,refreshContext){
 const host=$('#workspace-business'),valid=()=>mine===seq&&cid===current&&host?.isConnected;if(!valid())return;
 try{
  const [data,scans]=await Promise.all([api('/api/business?client='+encodeURIComponent(cid)),api('/api/learning/history?client='+encodeURIComponent(cid))]);if(!valid())return;
  const ready=scans.items.filter(r=>r.status==='COMPLETE'),latest=data.summary.latest;
  host.innerHTML='<div class="section-head"><h2>Resultados comerciales</h2></div><p class="muted">'+esc(data.summary.recorded_days)+' cohortes registradas. Solo agregados diarios desduplicados; cada resultado conserva su historial.</p>'+
  '<details><summary>Registrar o importar cohortes</summary><form class="form biz-entry" id="biz-form"><label>Zona horaria de las fechas<input name="timezone" required value="Europe/Madrid"></label><label>Origen<select name="source"><option value="consolidated">Consolidado de canales</option><option value="crm_aggregate">CRM agregado</option><option value="manual">Registro manual</option></select></label><label>Formato<select name="mode"><option value="csv">CSV de cohortes</option><option value="day">Una cohorte diaria</option></select></label>'+
  '<div id="biz-csv"><label>CSV agregado<textarea name="csv" rows="5" spellcheck="false" placeholder="'+esc(businessHeader)+'"></textarea></label><label>O seleccionar archivo CSV<input type="file" id="biz-file" accept=".csv,.tsv,text/csv,text/tab-separated-values"></label>'+button('Rellenar cabecera','biz-template','secondary')+'</div>'+
  '<div id="biz-day" hidden><label>Fecha de primera solicitud<input type="date" name="day"></label><div class="biz-fields">'+Object.entries(businessStages).map(([k,v])=>'<label>'+esc(v)+'<input type="number" step="1" min="0" name="'+esc(k)+'"></label>').join('')+Object.entries(businessStages).map(([k,v])=>'<label>'+esc(v)+' Ads<input type="number" step="1" min="0" name="ads_'+esc(k)+'"></label>').join('')+'</div><label>Cobertura<select name="coverage"><option value="partial">Parcial</option><option value="complete">Completa</option></select></label><label>Atribución Ads<select name="attribution"><option value="unknown">Desconocida</option><option value="complete">Completa</option></select></label><label>Cohorte<select name="cohort"><option value="open">Abierta</option><option value="closed">Cerrada</option></select></label></div>'+
  '<p class="note">Una fila por día de primera solicitud, etapas acumuladas. No adjuntes nombres, emails, teléfonos ni identificadores. Si no conoces el canal, deja las cuatro columnas Ads vacías y usa atribución desconocida. Registra incluso los días completos con cero solicitudes.</p><button class="primary" type="submit">Previsualizar importación</button></form><div id="biz-preview"></div></details>'+
  (data.days.length?'<details><summary>Cohortes recientes y versiones</summary><div class="biz-days">'+data.days.slice(0,14).map(r=>'<details class="approval-card"><summary>'+esc(r.day)+' · v'+esc(r.version)+' · '+esc(r.received)+' solicitudes · '+esc(r.coverage==='complete'?'Completa':'Parcial')+'</summary>'+businessFunnel(r)+'<button type="button" class="secondary biz-versions" data-day="'+esc(r.day)+'">Ver versiones</button><div class="biz-version-list"></div></details>').join('')+'</div></details>':'')+
  '<h3>Conciliar con Ads</h3>'+(ready.length?'<label>Captura Ads completa<select id="biz-scan">'+ready.map(s=>'<option value="'+esc(s.id)+'">'+esc(s.period.join(' → '))+' · '+esc(s.days)+' días</option>').join('')+'</select></label><div class="row">'+button('Conciliar de nuevo','biz-reconcile')+'</div>':'<p class="muted">Ejecuta primero un análisis de oportunidades de Ads.</p>')+
  '<div id="biz-comparison">'+(latest?businessComparison(latest):'<p class="muted">Sin conciliación guardada.</p>')+'</div>'+
  (data.comparisons.length?'<label>Historial<select id="biz-history">'+data.comparisons.map(r=>'<option value="'+esc(r.id)+'">'+esc(r.created.slice(0,10))+' · '+esc(r.current.period.join(' → '))+'</option>').join('')+'</select></label><div class="row">'+button('Ver detalle','biz-open','secondary')+button('Analizar con IA','biz-ask','secondary')+'</div>':'')+'<hr>';
  const form=$('#biz-form'),f=form.elements,preview=$('#biz-preview');
  function mode(){const csv=f.mode.value==='csv';$('#biz-csv').hidden=!csv;$('#biz-day').hidden=csv;preview.innerHTML=''}
  f.mode.onchange=mode;
  form.oninput=()=>{preview.innerHTML=''};
  on('biz-template',()=>{f.csv.value=businessHeader+'\n';preview.innerHTML='';f.csv.focus()});
  $('#biz-file').onchange=async ev=>{try{const file=ev.target.files[0];if(!file)return;if(file.size>250000)throw Error('Archivo demasiado grande.');const text=await file.text();if(valid()){f.csv.value=text;preview.innerHTML=''}}catch(e){notify(e.message,true)}};
  form.onsubmit=ev=>{ev.preventDefault();run(ev.submitter,async()=>{
   const payload={client:cid,source:f.source.value,timezone:f.timezone.value};
   if(f.mode.value==='csv')payload.csv=f.csv.value;
   else{const row={day:f.day.value,coverage:f.coverage.value,attribution:f.attribution.value,cohort:f.cohort.value};
    for(const k of Object.keys(businessStages)){row[k]=f[k].value;row['ads_'+k]=f['ads_'+k].value}payload.rows=[row]}
   const result=await api('/api/business/preview',payload);if(!valid())return;
   preview.innerHTML='<h4>Revisar antes de guardar</h4><p>'+esc(result.counts.new)+' nuevos · '+esc(result.counts.revision)+' revisiones · '+esc(result.counts.unchanged)+' sin cambios</p><div class="biz-preview-list">'+result.rows.map(r=>'<details><summary>'+esc(r.day)+' · '+esc(r.action==='revision'?'Nueva versión':r.action==='new'?'Nuevo':'Sin cambios')+'</summary>'+(r.previous?'<p>Anterior (v'+esc(r.previous.version)+')</p>'+businessRowDetail(r.previous):'')+'<p>Propuesto</p>'+businessRowDetail(r.data)+'</details>').join('')+'</div><label class="checkline"><input type="checkbox" id="biz-reviewed"> He consolidado y desduplicado los canales. No hay información identificativa; los agregados serán consultables por la IA de este cliente.</label>'+button('Guardar versiones','biz-commit');
   on('biz-commit',ev=>run(ev.currentTarget,async()=>{if(!$('#biz-reviewed').checked)throw Error('Confirma los agregados antes de guardarlos.');await api('/api/business/commit',{...payload,fingerprint:result.fingerprint,reviewed:true});if(valid()){notify('Cohortes guardadas');await workspaceBusiness(cid,mine,refreshContext);await refreshContext()}}));
  })};
  on('biz-reconcile',ev=>run(ev.currentTarget,async()=>{await api('/api/business/reconcile',{client:cid,scan_id:$('#biz-scan').value});if(valid()){await workspaceBusiness(cid,mine,refreshContext);await refreshContext();notify('Conciliación guardada')}}));
  on('biz-open',ev=>run(ev.currentTarget,async()=>{const r=await api('/api/business/get?'+new URLSearchParams({client:cid,id:$('#biz-history').value}));if(valid())$('#biz-comparison').innerHTML=businessComparison(r)}));
  on('biz-ask',()=>{if(!valid())return;const p=$('#prompt');p.value='Analiza la conciliación comercial '+$('#biz-history').value+'. Contrasta oportunidades con solicitudes reales, cobertura, atribución y maduración. Propón un plan sin dar por verificada la medición.';draftMessages.set(cid,p.value);p.focus()});
  host.querySelectorAll('.biz-versions').forEach(b=>b.onclick=()=>run(b,async()=>{const r=await api('/api/business/versions?'+new URLSearchParams({client:cid,day:b.dataset.day}));if(valid())b.parentElement.querySelector('.biz-version-list').innerHTML=r.items.map(v=>'<p class="muted">v'+esc(v.version)+' · '+esc(v.created)+' · '+esc(v.timezone)+'</p>'+businessRowDetail(v)).join('')}));
 }catch(e){if(valid())err(host,e)}
}
const learningLabels={critical:'Crítica',high:'Alta',review:'Revisar',COMPLETE:'Completo',PARTIAL:'Parcial',OBSERVED:'Observado',INCONCLUSIVE:'No concluyente',VERIFIED:'Verificado',APPLYING:'Intento registrado',APPLIED:'Aplicado sin verificación',REVIEW_REQUIRED:'Revisión necesaria'};
function learnMetric(m){return m?'<span>'+esc(m.clicks)+' clics · '+esc(m.cost)+' € · '+esc(m.conversions)+' conv. Ads · CPA '+esc(m.cpa??'—')+'</span>':'<span class="muted">Sin datos devueltos</span>'}
function learningScan(r){
 const x=r.result||r,items=x.opportunities||[],count=r.total_opportunities??items.length;
 return '<p class="muted">'+esc(learningLabels[r.status]||r.status)+' · '+esc(x.period?.join(' → ')||'—')+'</p><p class="muted">Anterior: '+esc(x.previous_period?.join(' → ')||'—')+(x.lag_days!==undefined?' · desfase '+esc(x.lag_days)+' días':'')+'</p>'+
 '<h3>'+esc(count)+' oportunidades detectadas</h3>'+((x.errors&&Object.keys(x.errors).length)?'<p class="warning">Informes incompletos. No se generan recomendaciones con cobertura insuficiente.</p>':'')+
 (items.length?items.map(o=>'<article class="approval-card"><span class="chip">'+esc(learningLabels[o.priority]||o.priority)+'</span><h4>'+esc(o.campaign)+' · '+esc(o.campaign_id)+'</h4><p>'+esc(o.message)+'</p><div class="learn-metrics"><small>Periodo actual</small>'+learnMetric(o.current)+'<small>Periodo anterior</small>'+learnMetric(o.previous)+'</div><p>'+esc(o.next_step)+'</p></article>').join(''):'<p class="muted">No hay señales suficientes en los informes disponibles. No significa que todo esté optimizado.</p>')+
 '<p class="note">Indicadores de diagnóstico, no órdenes de ejecución. Comparaciones de Ads, no leads confirmados.</p>';
}
function learningChange(r){
 const ev=r.evaluation;
 return '<h4>'+esc((r.actions||[]).join(' · ')||'Cambio con alcance desconocido')+'</h4><p class="muted">'+esc(learningLabels[r.state]||r.state)+' · '+esc(r.started||'—')+'</p>'+
 (ev?'<span class="chip">'+esc(learningLabels[ev.status]||ev.status)+'</span><p>'+esc(ev.reason||'Comparación observada; no demuestra que el cambio causó el resultado.')+'</p><p class="muted">Antes: '+esc(ev.before_period.join(' → '))+' · Después: '+esc(ev.after_period.join(' → '))+'</p>'+ev.campaigns.map(m=>'<div class="learn-metrics"><small>Campaña '+esc(m.campaign_id)+' · Antes</small>'+learnMetric(m.before)+'<small>Después</small>'+learnMetric(m.after)+(m.cpa_delta_pct!==null&&ev.status==='OBSERVED'?'<p>Variación CPA Ads: '+esc(m.cpa_delta_pct)+' %</p>':'')+'</div>').join(''):'<p class="muted">'+(r.state==='VERIFIED'?'Pendiente de maduración: estabilización, al menos 14 días comparables y desfase de conversiones.':'Sin evaluación de eficacia: la ejecución no está verificada.')+'</p>')+(r.operator_review?'<p class="note">Inspección declarada por el operador: '+esc(r.operator_review.note)+' · '+esc(r.operator_review.created)+'. No certifica aplicación.</p>':'');
}
async function workspaceLearning(cid,mine,refreshContext){
 const host=$('#workspace-learning'),valid=()=>mine===seq&&cid===current&&host?.isConnected;if(!valid())return;
 try{
  const [data,history]=await Promise.all([api('/api/learning?client='+encodeURIComponent(cid)),api('/api/learning/history?client='+encodeURIComponent(cid))]);if(!valid())return;
  const displayed=[...data.recent_changes,...(data.attention||[]).filter(r=>!data.recent_changes.some(x=>x.id===r.id))];
  host.innerHTML='<div class="section-head"><h2>Oportunidades e impacto</h2></div><p class="muted">Revisión local sin IA ni cambios en Ads. Se guarda por cliente y cuenta.</p><div class="row"><label>Periodo<select id="learn-days"><option value="7">7 días</option><option value="14" selected>14 días</option><option value="28">28 días</option></select></label>'+button('Analizar ahora','learn-scan')+'</div><div id="learn-scan-result">'+(data.latest?learningScan(data.latest):'<p class="muted">Todavía no hay análisis. Puedes iniciar uno o activar revisiones periódicas.</p>')+'</div>'+
  (history.items.length?'<label>Historial de análisis<select id="learn-history">'+history.items.map(x=>'<option value="'+esc(x.id)+'">'+esc(x.day)+' · '+esc(x.days)+' días · '+esc(learningLabels[x.status]||x.status)+'</option>').join('')+'</select></label><div class="row">'+button('Ver detalle','learn-open','secondary')+button('Contrastar con IA','learn-ask','secondary')+'</div>':'')+
  '<h3>Seguimiento de cambios</h3><p class="muted">'+esc(data.pending_count)+' verificados pendientes de evaluación · '+esc(data.uncertain_count||0)+' intentos inciertos sin inspección registrada.</p>'+(displayed.length?displayed.map(r=>'<details class="approval-card"><summary>'+esc((r.actions||[]).join(', ')||'Cambio')+' · '+esc(learningLabels[r.evaluation?.status||r.state]||r.state)+'</summary>'+learningChange(r)+'<button type="button" class="secondary learn-change-ask" data-id="'+esc(r.id)+'">Contrastar con IA</button>'+
  (r.evaluation?.status==='OBSERVED'?'<button type="button" class="secondary learn-draft" data-id="'+esc(r.id)+'">Guardar aprendizaje como borrador</button>':'')+
  (r.state!=='VERIFIED'&&!r.operator_review?'<details><summary>Registrar inspección manual</summary><form class="form learn-review" data-id="'+esc(r.id)+'"><p class="note">Comprueba el estado remoto de '+(r.campaigns?.length?'las campañas afectadas':'toda la cuenta (alcance no confirmado)')+'. Esto solo registra tu inspección y levanta el bloqueo de seguimiento de este intento. No verifica ejecución, no repite cambios ni concede delegaciones.</p><label>Resultado de la inspección<textarea name="note" required maxlength="800" rows="3"></textarea></label><label class="checkline"><input type="checkbox" name="reviewed" required> He comprobado recursos y estado remoto.</label><label>Escribe REVISADO '+esc(r.id)+'<input name="confirm" required></label><button class="secondary" type="submit">Registrar inspección</button></form></details>':'')+'</details>').join(''):'<p class="muted">Los cambios nuevos aparecerán al ejecutarse mediante el motor.</p>')+'<hr>';
  on('learn-scan',ev=>run(ev.currentTarget,async()=>{const days=Number($('#learn-days').value);await api('/api/learning/scan',{client:cid,days});if(valid()){await workspaceLearning(cid,mine,refreshContext);await workspaceBusiness(cid,mine,refreshContext);await workspaceMemory(cid,mine);await refreshContext();notify('Análisis guardado')}}));
  if($('#learn-open'))on('learn-open',ev=>run(ev.currentTarget,async()=>{const record=await api('/api/learning/get?'+new URLSearchParams({client:cid,kind:'scans',id:$('#learn-history').value}));if(valid())$('#learn-scan-result').innerHTML=learningScan(record)}));
  const ask=(kind,id)=>{if(!valid())return;const p=$('#prompt');p.value='Revisa la evidencia '+kind+' '+id+'. Contrástala con los objetivos y la configuración actual. Propón próximos pasos y, si hay observaciones suficientes, prepara un borrador de aprendizaje. No atribuyas causalidad.';draftMessages.set(cid,p.value);p.focus()};
  if($('#learn-ask'))on('learn-ask',()=>ask('learning_scan',$('#learn-history').value));
  host.querySelectorAll('.learn-change-ask').forEach(b=>b.onclick=()=>ask('learning_change',b.dataset.id));
  host.querySelectorAll('.learn-draft').forEach(b=>b.onclick=()=>run(b,async()=>{
   const r=await api('/api/learning/draft',{client:cid,id:b.dataset.id});
   if(valid()){notify('Registro de memoria: '+r.status);await workspaceMemory(cid,mine);await refreshContext();$('#tab-memory')?.click()}
  }));
  host.querySelectorAll('.learn-review').forEach(f=>f.onsubmit=ev=>{
   ev.preventDefault();run(ev.submitter,async()=>{
    await api('/api/learning/review',{client:cid,id:f.dataset.id,note:f.elements.note.value,reviewed:f.elements.reviewed.checked,confirm:f.elements.confirm.value});
    if(valid()){notify('Inspección registrada. No se modificó Ads.');await workspaceLearning(cid,mine,refreshContext);await refreshContext()}
   });
  });
 }catch(e){if(valid())err(host,e)}
}
const memoryCategories={goal:'Objetivo',decision:'Decisión',hypothesis:'Hipótesis',experiment:'Experimento',learning:'Aprendizaje'};
const memoryMetrics={confirmed_leads:'Leads confirmados',ads_conversions:'Conversiones Ads',ads_cpa_eur:'CPA Ads (€)',ads_cvr_pct:'CVR Ads (%)',cost_eur:'Coste (€)',ctr_pct:'CTR (%)',organic_clicks:'Clics orgánicos',other:'Otra métrica'};
const memoryStates={DRAFT:'Pendiente de confirmar',CONFIRMED:'Vigente',SUPERSEDED:'Sustituida',ARCHIVED:'Archivada',REJECTED:'Rechazada'};
function memoryDetail(item){
 const values=[['Línea base',item.baseline],['Objetivo',item.target],['Observado (declarado)',item.observed]].filter(x=>x[1]!==null&&x[1]!==undefined);
 return '<div class="memory-meta"><span class="chip">'+esc(memoryCategories[item.category]||item.category)+'</span><span class="chip">'+esc(memoryStates[item.status]||item.status)+' · v'+esc(item.version)+'</span></div><h3>'+esc(item.title)+'</h3><div class="memory-statement">'+esc(item.statement)+'</div>'+
 (item.metric?'<p class="muted">'+esc(memoryMetrics[item.metric]||item.metric)+'</p>':'')+(values.length?'<div class="mini-stats memory-stats">'+values.map(([k,v])=>'<div><small>'+esc(k)+'</small><strong>'+esc(v)+'</strong></div>').join('')+'</div>':'')+
 (item.period_start?'<p class="muted">Periodo observado: '+esc(item.period_start)+' → '+esc(item.period_end)+'</p>':'')+(item.review_on?'<p>Revisión prevista: '+esc(item.review_on)+'</p>':'')+
 '<p class="muted">Origen: '+esc(item.source==='assistant'?'IA · '+(item.origin?.provider||'')+' / '+(item.origin?.model||''):item.source==='engine'?'Motor local · evidencia observada':'Operador')+' · '+esc(item.updated?.slice(0,10)||'')+'</p>'+
 '<details><summary>Referencias y versión</summary><p class="muted">ID: '+esc(item.id)+' · Familia: '+esc(item.family)+'</p>'+(item.parent?'<p class="muted">Versión anterior: '+esc(item.parent)+'</p>':'')+(item.evidence?.length?'<ul>'+item.evidence.map(r=>'<li>'+esc(r.kind)+' · '+esc(r.id)+'</li>').join('')+'</ul>':'<p class="muted">Sin referencias adjuntas.</p>')+'<p class="note">'+esc(item.note)+'</p></details>';
}
async function workspaceMemory(cid,mine){
 const host=$('#workspace-memory'),valid=()=>mine===seq&&cid===current&&host?.isConnected;if(!valid())return;
 try{
  const result=await api('/api/memory?client='+encodeURIComponent(cid));if(!valid())return;
  const items=result.items||[],drafts=items.filter(x=>x.status==='DRAFT').length;
  $('#count-memory').textContent=drafts?' '+drafts:'';
  host.innerHTML='<div class="section-head"><h2>Memoria estratégica</h2>'+button('Nuevo','memory-new','secondary')+'</div><p class="muted">'+esc(result.brief.confirmed_count)+' registros vigentes · '+esc(drafts)+' por revisar. Independiente del modelo y del historial del chat.</p>'+
   '<div class="row section"><label>Estado <select id="memory-filter"><option value="current">Vigentes y borradores</option><option value="CONFIRMED">Vigentes</option><option value="DRAFT">Borradores</option><option value="all">Todo el historial</option></select></label>'+button('Exportar JSON','memory-export','secondary')+'</div><div id="memory-editor"></div><div id="memory-list"></div>';
  const list=$('#memory-list'),editor=$('#memory-editor'),filter=$('#memory-filter');
  const renderList=()=>{
   if(!valid())return;
   const displayed=items.filter(x=>filter.value==='all'||(filter.value==='current'?['CONFIRMED','DRAFT'].includes(x.status):x.status===filter.value));
   list.innerHTML=displayed.length?displayed.map((r,i)=>'<article class="approval-card memory-card">'+memoryDetail(r)+(r.status==='DRAFT'?'<button type="button" class="primary memory-transition" data-i="'+i+'" data-action="confirm">Confirmar versión</button><button type="button" class="secondary memory-transition" data-i="'+i+'" data-action="reject">Rechazar borrador</button>':r.status==='CONFIRMED'?'<button type="button" class="secondary memory-revise" data-i="'+i+'">Preparar nueva versión</button><button type="button" class="secondary memory-transition" data-i="'+i+'" data-action="archive">Archivar</button>':'')+(r.status==='CONFIRMED'?'<button type="button" class="secondary memory-ask" data-i="'+i+'">Consultar en chat</button>':'')+'</article>').join(''):'<p class="muted">No hay registros en esta vista. Guarda un objetivo o pide al asistente que prepare una memoria.</p>';
   list.querySelectorAll('.memory-transition').forEach(b=>b.onclick=()=>run(b,async()=>{
    if(!valid())return;const r=displayed[Number(b.dataset.i)],action=b.dataset.action,phrase={confirm:'CONFIRMAR ',archive:'ARCHIVAR ',reject:'RECHAZAR '}[action]+r.id;
    if(!window.confirm(({confirm:'¿Confirmas como memoria vigente esta versión exacta? Revisa el contenido, la procedencia y que no contenga datos personales. No concede permisos ni certifica resultados.',archive:'¿Archivar esta versión? Se conserva el historial.',reject:'¿Rechazar este borrador? Se conserva el historial.'})[action]+'\n'+r.title+' · v'+r.version))return;
    await api('/api/memory/transition',{client:cid,id:r.id,action,confirm:phrase,reviewed:true});
    if(valid()){notify('Memoria actualizada');await workspaceMemory(cid,mine)}
   }));
   list.querySelectorAll('.memory-revise').forEach(b=>b.onclick=()=>showForm(displayed[Number(b.dataset.i)]));
   list.querySelectorAll('.memory-ask').forEach(b=>b.onclick=()=>{if(!valid())return;const r=displayed[Number(b.dataset.i)],p=$('#prompt');p.value='Revisa la memoria estratégica «'+r.title+'» (ID '+r.id+') junto con las evidencias actuales. Propón próximos pasos y no ejecutes cambios sin aprobación.';draftMessages.set(cid,p.value);p.focus()});
  };
  function showForm(parent=null){
   if(!valid())return;const r=parent||{};
   editor.innerHTML='<form class="form memory-form section" id="memory-form"><h3>'+esc(parent?'Nueva versión de '+parent.title:'Nueva entrada de memoria')+'</h3><label>Tipo<select name="category" '+(parent?'disabled':'')+'>'+Object.entries(memoryCategories).map(([v,label])=>'<option value="'+esc(v)+'">'+esc(label)+'</option>').join('')+'</select></label><label>Título<input name="title" maxlength="120" required value="'+esc(r.title||'')+'"></label><label>Contexto, hipótesis o decisión<textarea name="statement" maxlength="1600" rows="4" required>'+esc(r.statement||'')+'</textarea></label><label>Métrica<select name="metric"><option value="">Sin métrica numérica</option>'+Object.entries(memoryMetrics).map(([v,label])=>'<option value="'+esc(v)+'">'+esc(label)+'</option>').join('')+'</select></label><div class="memory-fields"><label>Línea base<input name="baseline" type="number" min="0" step="any" value="'+esc(r.baseline??'')+'"></label><label>Objetivo<input name="target" type="number" min="0" step="any" value="'+esc(r.target??'')+'"></label><label>Observado<input name="observed" type="number" min="0" step="any" value="'+esc(r.observed??'')+'"></label></div><div class="memory-fields"><label>Inicio observado<input name="period_start" type="date" value="'+esc(r.period_start||'')+'"></label><label>Fin observado<input name="period_end" type="date" value="'+esc(r.period_end||'')+'"></label><label>Revisar el<input name="review_on" type="date" value="'+esc(r.review_on||'')+'"></label></div><label>Referencias (opcional, una por línea: tipo:ID)<textarea name="evidence" rows="2" placeholder="diagnosis:ID&#10;work:ID">'+esc((r.evidence||[]).map(x=>x.kind+':'+x.id).join('\n'))+'</textarea><small>Tipos: diagnosis, work, plans, document, memory, review, learning_scan, learning_change, business_comparison, seo_scan, cro_scan. Requeridas si registras un valor observado.</small></label><label class="checkline"><input type="checkbox" name="reviewed" required> He revisado que no incluye datos personales, clínicos ni secretos.</label><div class="row"><button class="primary" type="submit">Guardar borrador</button>'+button('Cancelar','memory-cancel','secondary')+'</div><p class="muted">El borrador no se incorpora al contexto de IA hasta confirmar. La versión anterior se conserva.</p></form>';
   const f=$('#memory-form');f.elements.category.value=r.category||'goal';f.elements.metric.value=r.metric||'';
   on('memory-cancel',()=>editor.innerHTML='');
   f.onsubmit=ev=>{ev.preventDefault();run(ev.submitter,async()=>{
    if(!valid())return;const v=f.elements,body={client:cid,category:v.category.value,title:v.title.value,statement:v.statement.value,reviewed:v.reviewed.checked,evidence:[]};
    if(parent)body.parent=parent.id;if(v.metric.value)body.metric=v.metric.value;
    for(const k of ['baseline','target','observed'])if(v[k].value!=='')body[k]=Number(v[k].value);
    for(const k of ['period_start','period_end','review_on'])if(v[k].value)body[k]=v[k].value;
    for(const line of v.evidence.value.split('\n').map(x=>x.trim()).filter(Boolean)){const i=line.indexOf(':');if(i<1)throw Error('Escribe cada referencia como tipo:ID.');body.evidence.push({kind:line.slice(0,i).trim(),id:line.slice(i+1).trim()})}
    await api('/api/memory/prepare',body);if(valid()){notify('Borrador de memoria guardado');await workspaceMemory(cid,mine)}
   })};
  }
  on('memory-new',()=>showForm());filter.onchange=renderList;
  on('memory-export',ev=>run(ev.currentTarget,async()=>{const out=await api('/api/memory/export?client='+encodeURIComponent(cid));if(!valid())return;const url=URL.createObjectURL(new Blob([JSON.stringify(out,null,2)],{type:'application/json'}));const a=document.createElement('a');a.href=url;a.download='altamira-memory-'+cid+'.json';document.body.appendChild(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),2000)}));
  renderList();
 }catch(e){if(valid())err(host,e)}
}

// Límite del estudio definido por el servidor (engine.RESEARCH_MAX_CHARS).
function studyMaxChars(){return boot?.limits?.research_chars||8*1024*1024}
async function readStudyFile(file,max){
 if(file.size>max)throw Error('Archivo demasiado grande. Máximo '+Math.round(max/1000)+' KB.');
 const bytes=await file.arrayBuffer(),b=new Uint8Array(bytes);
 let raw=new TextDecoder('utf-8').decode(bytes);
 if(b[0]===255&&b[1]===254)raw=new TextDecoder('utf-16le').decode(bytes);
 else if(b[0]===254&&b[1]===255)raw=new TextDecoder('utf-16be').decode(bytes);
 else if(raw.includes('�'))raw=new TextDecoder('windows-1252').decode(bytes);
 return raw
}
async function workspaceDocuments(cid,mine){
 const host=$('#workspace-documents'),valid=()=>mine===seq&&cid===current&&host?.isConnected;if(!valid())return;
 try{
  const result=await api('/api/documents?client='+encodeURIComponent(cid));if(!valid())return;
  $('#count-files').textContent=result.items.length?' '+result.items.length:'';
  host.innerHTML='<h2>Documentos de trabajo</h2><p class="muted">Briefings, estrategia o notas de este cliente. Solo los documentos habilitados pueden consultarse por IA.</p><div id="doc-list">'+(result.items.length?result.items.map((d,i)=>'<details class="approval-card doc-card"><summary>'+esc(d.title)+' <span class="chip">'+(d.shared?'IA habilitada':'Solo local')+'</span></summary><p class="muted">'+esc(d.category)+' · '+esc(d.chars)+' caracteres · '+esc(d.created.slice(0,10))+'</p><button type="button" class="secondary doc-read" data-i="'+i+'">Leer documento</button><button type="button" class="secondary doc-share" data-i="'+i+'">'+(d.shared?'Retirar acceso IA':'Permitir acceso IA')+'</button><button type="button" class="secondary doc-ask" data-i="'+i+'" '+(!d.shared?'disabled':'')+'>Consultar en el chat</button><div class="doc-preview"></div></details>').join(''):'<p class="muted">Sin documentos de texto.</p>')+'</div><details class="section"><summary>Añadir referencia de texto</summary><form class="form" id="doc-form"><label>Título<input name="title" maxlength="120" required></label><label>Categoría<select name="category"><option value="briefing">Briefing</option><option value="strategy">Estrategia</option><option value="research">Investigación</option><option value="notes">Notas</option></select></label><label>Archivo opcional (.md, .txt, .pdf, .docx)<input type="file" id="doc-file" accept=".md,.txt,.pdf,.docx,text/plain,text/markdown,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document"></label><label>Contenido<textarea name="content" required maxlength="40000" rows="5"></textarea></label><label class="checkline"><input type="checkbox" name="reviewed" required> He revisado que no contiene datos personales, clínicos ni claves.</label><label class="checkline"><input type="checkbox" name="shared"> Permitir lectura por la IA configurada</label><button type="submit" class="primary">Guardar referencia</button></form></details>';
  const f=$('#doc-form');$('#doc-file').onchange=async ev=>{try{const file=ev.target.files[0];if(!file)return;const kind=file.name.split('.').pop().toLowerCase();let raw;
  if(['pdf','docx'].includes(kind)){
   if(file.size>3*1024*1024)throw Error('Máximo 3 MiB.');
   if(!window.confirm('Confirma que el documento no contiene datos identificativos, clínicos ni secretos. La extracción será local.'))return;
   const data=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(String(reader.result).split(',')[1]);reader.onerror=()=>reject(Error('No se pudo leer archivo.'));reader.readAsDataURL(file)});
   if(!valid())return;raw=(await api('/api/documents/extract',{client:cid,kind,data,reviewed:true})).text;
  }else if(['md','txt'].includes(kind))raw=await readStudyFile(file,160000);else throw Error('Formato no admitido.');
  f.elements.reviewed.checked=false;f.elements.shared.checked=false;if(!valid())return;if(raw.length>40000)throw Error('Divide el documento: máximo 40.000 caracteres.');f.elements.content.value=raw;if(!f.elements.title.value)f.elements.title.value=file.name.slice(0,120)}catch(e){if(valid())notify(e.message,true)}};
  f.elements.content.oninput=()=>{f.elements.reviewed.checked=false;f.elements.shared.checked=false};
  f.onsubmit=ev=>{ev.preventDefault();run(ev.submitter,async()=>{const fields=f.elements;await api('/api/documents/add',{client:cid,title:fields.title.value,category:fields.category.value,content:fields.content.value,reviewed:fields.reviewed.checked,shared:fields.shared.checked});if(valid()){notify('Referencia guardada');await workspaceDocuments(cid,mine)}})};
  host.querySelectorAll('.doc-read').forEach(b=>b.onclick=()=>run(b,async()=>{const d=result.items[Number(b.dataset.i)],target=b.closest('.doc-card').querySelector('.doc-preview');async function load(offset=0){const r=await api('/api/documents/get?'+new URLSearchParams({client:cid,id:d.id,offset}));if(!valid())return;target.innerHTML='<pre>'+esc(r.text)+'</pre><div class="row">'+(offset?'<button type="button" class="secondary doc-prev">Anterior</button>':'')+(r.next_cursor!==null?'<button type="button" class="secondary doc-next">Siguiente</button>':'')+'</div>';const prev=target.querySelector('.doc-prev'),next=target.querySelector('.doc-next');if(prev)prev.onclick=()=>run(prev,()=>load(Math.max(0,offset-4500)));if(next)next.onclick=()=>run(next,()=>load(r.next_cursor))}await load()}));
  host.querySelectorAll('.doc-share').forEach(b=>b.onclick=()=>run(b,async()=>{const d=result.items[Number(b.dataset.i)];if(!d.shared&&!window.confirm('¿Confirmas que esta referencia no contiene datos personales, clínicos ni secretos y permites su lectura por IA?'))return;await api('/api/documents/share',{client:cid,id:d.id,shared:!d.shared,reviewed:!d.shared});if(valid())await workspaceDocuments(cid,mine)}));
  host.querySelectorAll('.doc-ask').forEach(b=>b.onclick=()=>{if(!valid())return;const d=result.items[Number(b.dataset.i)],p=$('#prompt');p.value='Analiza la referencia «'+d.title+'» (ID '+d.id+') y contrástala con el contexto real del cliente. Propón un plan, sin ejecutar cambios.';draftMessages.set(cid,p.value);p.focus()});
 }catch(e){if(valid())err(host,e)}
}
function template(){const domain=c().domain;return {name:'Search | '+c().services[0]+' | Madrid',monthly_budget:c().monthly_cap||100,max_cpc:1,landing:'https://'+domain+'/',geo_ids:c().geo_ids,negatives:[],groups:[{name:c().services[0],keywords:[{text:c().services[0].toLowerCase(),match:'PHRASE'}],headlines:['Solicita información','Atención profesional','Consulta disponibilidad'],descriptions:['Conoce nuestros servicios y contacta para consultar disponibilidad.','Infórmate de las opciones disponibles y solicita una cita.']}]}}
async function drafts(){
 const mine=seq;content.innerHTML=title('Borradores','Planifica, valida y crea campañas únicamente en estado pausado.',button('Nuevo borrador','newdraft'))+'<div class="note">Una validación no cambia la cuenta. Crear requiere validación previa, nombre exacto de confirmación y escritura habilitada en .env.</div><div id="editor"></div><div id="list"><div class="empty">Cargando borradores…</div></div>';
 on('newdraft',()=>{ $('#editor').innerHTML='<div class="card section"><h2>Configuración Search</h2><p class="muted">Edita el JSON de ejemplo o utiliza el asistente IA. Comprueba dominio, zonas, presupuesto y anuncios.</p><form class="form" id="planForm"><label>Borrador JSON<textarea id="planjson" class="code" spellcheck="false" required></textarea></label><div class="row"><button class="primary">Guardar borrador</button><button type="button" class="secondary" id="cancel">Cancelar</button></div></form></div>';$('#planjson').value=JSON.stringify(template(),null,2);on('cancel',()=>$('#editor').innerHTML='');$('#planForm').onsubmit=ev=>{ev.preventDefault();run(ev.submitter,async()=>{const plan=JSON.parse($('#planjson').value);await createDraft('/api/plans/create',{plan});go('drafts')})}});
 try{const rows=await api('/api/plans?client='+encodeURIComponent(current));if(mine!==seq)return;$('#list').innerHTML=rows.length?rows.map(r=>'<details class="card draft"><summary>'+esc(r.plan.name)+' <span class="chip">'+esc(r.status)+'</span></summary><p class="muted">'+esc(r.plan.landing)+' · '+esc(r.plan.monthly_budget)+' €/mes · '+esc(r.plan.daily_budget)+' €/día · '+r.plan.groups.length+' grupos</p><pre>'+esc(JSON.stringify(r.plan,null,2))+'</pre>'+(r.result?'<pre>'+esc(JSON.stringify(r.result,null,2))+'</pre>':'')+'<div class="row">'+(['DRAFT','VALIDATED'].includes(r.status)?'<button class="secondary validate" data-id="'+r.id+'">Validar con Google</button>':'')+(r.status==='VALIDATED'?'<button class="danger apply" data-id="'+r.id+'" '+(!boot.write?'disabled':'')+'>Crear pausada</button>':'')+'</div></details>').join(''):'<div class="card empty">Todavía no hay borradores. Crea uno o pídelo al asistente.</div>';
 document.querySelectorAll('.validate').forEach(b=>b.onclick=()=>run(b,async()=>{await api('/api/plans/validate',{id:b.dataset.id});notify('Validación correcta; sin cambios en Ads');go('drafts')}));
 document.querySelectorAll('.apply').forEach(b=>b.onclick=()=>{const r=rows.find(x=>x.id===b.dataset.id);const confirm=window.prompt('Para crear la campaña PAUSADA escribe el nombre exacto:\n'+r.plan.name);if(confirm!==r.plan.name)return;run(b,async()=>{const result=await api('/api/plans/apply',{id:r.id,confirm});notify(result.status);go('drafts')})});
 }catch(e){if(mine===seq)err($('#list'),e)}
}
const auditNames={'ai.chat':'Consulta al asistente','diagnosis.complete':'Diagnóstico guardado','optimization.draft':'Propuesta guardada','research.import':'Estudio importado','autonomy.apply':'Delegación ejecutada','autonomy.blocked':'Delegación bloqueada','autonomy.grant':'Delegación autorizada','autonomy.revoke':'Delegación revocada','bidding.attempt':'Cambio de puja','budget.consent':'Consentimiento de presupuesto','business.source.commit':'Datos comerciales guardados','chat.validate_apply':'Validación y ejecución','documents.add':'Documento añadido','documents.share':'Acceso de la IA a un documento','draft.create':'Campaña guardada','experiment.propose':'Experimento propuesto','knowledge.approve':'Aprendizaje aprobado','measurement.approval':'Medición aprobada','measurement.invalidate':'Medición invalidada','measurement.propose':'Cambio de medición propuesto','measurement.workspace.create':'Borrador creado en Tag Manager','measurement.workspace.version':'Versión creada en Tag Manager','memory.prepare':'Memoria preparada','memory.transition':'Memoria actualizada','profile.update':'Perfil actualizado','proposal.revise':'Propuesta revisada','settings.update':'Configuración actualizada','recovery.review_required':'Requiere revisión tras un corte'};
function auditDetail(raw){
 let d;try{d=JSON.parse(raw)}catch{return esc(raw)}
 if(!d||typeof d!=='object')return esc(raw);
 const tools=(d.tools||[]).map(x=>String(x).replace(/:ok$/,'').replace(/:error$/,' (error)'));
 return (tools.length?esc(tools.join(', ')):'')+'<details><summary>Registro completo</summary><pre>'+esc(JSON.stringify(d,null,2))+'</pre></details>'
}
async function audit(){const mine=seq;content.innerHTML=title('Historial','Registro local de borradores, validaciones y operaciones.')+'<div class="tablewrap" id="audit"><div class="empty">Cargando historial…</div></div>';try{const rows=await api('/api/audit?client='+encodeURIComponent(current));if(mine!==seq)return;$('#audit').innerHTML=rows.length?'<table><thead><tr><th>Fecha</th><th>Operación</th><th>Detalle</th></tr></thead><tbody>'+rows.map(x=>'<tr><td>'+esc(new Date(x.created).toLocaleString('es-ES'))+'</td><td>'+esc(auditNames[x.action]||x.action)+'</td><td class="wide">'+auditDetail(x.detail)+'</td></tr>').join('')+'</tbody></table>':'<div class="empty">No hay operaciones registradas.</div>'}catch(e){if(mine===seq)err($('#audit'),e)}}
function settings(){content.innerHTML=title('Configuración','Ajustes comerciales y permisos para '+c().name)+'<div class="split"><div class="card"><h2>Cliente</h2><form class="form section" id="settingsForm"><label>Dominio autorizado<input id="domain" required value="'+esc(c().domain)+'"><small>Confirma el dominio de producción (sin https://).</small></label><label>Techo mensual del cliente (€/mes)<input id="budget" type="number" step=".01" min=".01" value="'+esc(c().monthly_cap??'')+'"><small>Control agregado estimado para aumentos, activación y pujas; no es un límite de facturación de Google.</small></label><label>IDs geográficos permitidos<input id="geo" value="'+esc(c().geo_ids.join(', '))+'" placeholder="IDs de Google separados por comas"><small>Verifica la región y el tipo de ubicación antes de guardar.</small></label><div class="row"><button class="primary">Guardar</button>'+button('Consultar IDs Madrid','geosearch','secondary')+'</div></form><div id="geodata"></div></div><div class="card"><h2>Credenciales</h2><p class="muted section">Edita el archivo .env en el directorio del programa y reinícialo. El navegador no recibe ninguna clave.</p><pre>AI_PROVIDER=openrouter o local o compatible\nAI_MODEL / AI_BASE_URL (según proveedor)\nOPENROUTER_API_KEY y OPENROUTER_MODEL (si OpenRouter)\nGOOGLE_CLIENT_ID\nGOOGLE_CLIENT_SECRET\nGOOGLE_REFRESH_TOKEN\n'+esc(current.toUpperCase())+'_ADS_CUSTOMER_ID</pre><p class="muted">ALLOW_ADS_WRITE=false por defecto.</p></div></div>';
 $('#settingsForm').onsubmit=ev=>{ev.preventDefault();run(ev.submitter,async()=>{const r=await api('/api/settings',{domain:$('#domain').value.trim(),monthly_cap:$('#budget').value?Number($('#budget').value):null,geo_ids:$('#geo').value.split(',').map(x=>x.trim()).filter(Boolean)});const target=boot.clients.find(x=>x.id===r.id);if(target)Object.assign(target,r);if(current===r.id){notify('Configuración guardada');go('settings')}})};
 on('geosearch',ev=>{ev.preventDefault();run(ev.currentTarget,async()=>{const r=await api('/api/report',{kind:'geo',days:30});$('#geodata').innerHTML=table(r.rows,'geo')})});
}
const pathFor=(path)=>path+'?client='+encodeURIComponent(current);
function auditView(a){
 const m=a.current,prev=a.previous;const grid=m?'<div class="grid kpi-grid">'+metric('Coste',fmt(m.cost),'Moneda de la cuenta')+metric('Conversiones Ads',fmt(m.conversions),'No equivale a leads reales')+metric('CPA',m.cpa===null?'—':fmt(m.cpa),'Coste por conversión')+metric('Tasa de conversión',m.cvr_pct===null?'—':fmt(m.cvr_pct)+'%',fmt(m.clicks)+' clics')+metric('CTR',m.ctr_pct===null?'—':fmt(m.ctr_pct)+'%',fmt(m.impressions)+' impresiones')+metric('CPC',m.cpc===null?'—':fmt(m.cpc),'Coste por clic')+'</div>':'<div class="note">Rendimiento no disponible.</div>';
 const comparison=prev&&m?'<div class="card section"><h2>Comparación con periodo anterior</h2><p class="muted">'+esc(a.previous_period.join(' → '))+'</p><div class="comparison">'+['cost','clicks','conversions','cpa','cvr_pct'].map((k,i)=>'<div><strong>'+['Coste','Clics','Conversiones','CPA','CVR %'][i]+'</strong><span>'+esc(prev[k]??'—')+' → '+esc(m[k]??'—')+'</span></div>').join('')+'</div></div>':'';
 const flags='<div class="section"><h2>Hallazgos y prioridades</h2>'+a.flags.map(f=>'<div class="finding"><span class="severity '+esc(f.level)+'">'+esc(f.level)+'</span><div><strong>'+esc(f.section)+'</strong><p>'+esc(f.message)+'</p><small>'+esc(f.detail||'')+'</small></div></div>').join('')+'</div>';
 const cand=a.candidates.length?'<div class="card section"><h2>Keywords candidatas a revisión</h2>'+a.candidates.map(x=>'<div class="finding"><div><strong>'+esc(x.keyword.text)+'</strong><p>'+esc(x.campaign.name)+' · '+fmt(x.metrics.cost)+' gastados · '+fmt(x.metrics.clicks)+' clics</p><p class="muted">'+esc(x.reason)+'</p></div><button class="secondary candidate" data-resource="'+esc(x.criterion)+'">Proponer pausa</button></div>').join('')+'</div>':'';
 const term=a.data.term_performance||[];const terms='<details class="card section"><summary>Términos de búsqueda locales · '+term.length+'</summary><p class="muted">No se envían a ningún proveedor de IA. '+(a.term_retention?'Los términos nuevos solo se muestran en la captura local actual; el diagnóstico guarda métricas agregadas ('+esc(a.term_retention.rows_received)+' filas). ':'Histórico anterior, guardado localmente. ')+'Revisa relevancia y retraso antes de excluir.</p><div class="tablewrap"><table><thead><tr><th>Término</th><th>Campaña</th><th>Coste</th><th>Conv.</th><th>Acción</th></tr></thead><tbody>'+term.map((r,i)=>'<tr><td>'+esc(r.searchTermView?.searchTerm)+'</td><td>'+esc(r.campaign?.name)+'</td><td>'+fmt(Number(r.metrics?.costMicros||0)/1e6)+'</td><td>'+fmt(Number(r.metrics?.conversions||0))+'</td><td><button class="secondary term-review" data-i="'+i+'">Proponer negativa exacta</button></td></tr>').join('')+'</tbody></table></div></details>';
 const datasets='<details class="card section"><summary>Datos e informes de soporte</summary>'+Object.entries(a.data).filter(([k])=>k!=='term_performance').map(([k,v])=>'<details><summary>'+esc(k)+' ('+v.length+')</summary><pre>'+esc(JSON.stringify(v,null,2))+'</pre></details>').join('')+'<h3>Consultas no disponibles</h3><pre>'+esc(JSON.stringify(a.errors,null,2))+'</pre></details>';
 return '<p class="muted">Periodo '+esc(a.period.join(' → '))+' · desfase excluido: '+a.lag_days+' días · '+esc(new Date(a.generated_at).toLocaleString('es-ES'))+'</p>'+grid+comparison+flags+cand+terms+datasets;
}
async function intel(){
 const cid=current,mine=seq;content.innerHTML=title('Diagnóstico','Auditoría real, comparación temporal y oportunidades de optimización.')+'<div class="card row"><label>Días <select id="range"><option>7</option><option selected>30</option><option>60</option><option>90</option></select></label>'+button('Ejecutar auditoría','diagnose')+button('Abrir asistente','intelchat','secondary')+'</div><div id="diag" class="section"><div class="empty">Ejecuta un diagnóstico para consultar Google Ads.</div></div>';
 on('intelchat',()=>go('assistant'));
 const display=async rec=>{const a=rec.live_terms?{...rec.payload,data:{...rec.payload.data,term_performance:rec.live_terms}}:rec.payload,result=await api('/api/context/query',{client:cid,tool:'get_diagnosis',arguments:{diagnosis_id:rec.id}});if(mine!==seq||cid!==current)return;$('#diag').innerHTML='<div class="card evidence-content" id="diagnosis-readable">'+AltamiraView.diagnosis(result)+'</div><details class="card section"><summary>Herramientas avanzadas de revisión manual</summary>'+auditView(a)+'</details>';wireDiagnosis($('#diagnosis-readable'),result,cid,mine);
 document.querySelectorAll('.candidate').forEach(b=>b.onclick=()=>makeManual(b,{type:'pause_keyword',target:b.dataset.resource,reason:'Revisión manual de candidato; validar intención y retraso de conversiones.'}));
 document.querySelectorAll('.term-review').forEach(b=>b.onclick=()=>{const t=a.data.term_performance[Number(b.dataset.i)];const r=a.data.campaign_config?.find(x=>String(x.campaign.id)===String(t.campaign.id));if(!r)return notify('No se encontró campaña en inventario',true);if(!window.confirm('¿Confirmas que el término es irrelevante y no contiene datos personales? Se guardará una negativa exacta, sin ejecutar.'))return;makeManual(b,{type:'add_negative',target:r.campaign.resourceName,text:t.searchTermView.searchTerm,match:'EXACT',reason:'Término revisado y confirmado por el operador como irrelevante.'})});
 };
 on('diagnose',ev=>run(ev.currentTarget,async()=>{$('#diag').innerHTML='<div class="empty">Consultando múltiples informes de Google Ads…</div>';try{const r=await api('/api/diagnose',{client:cid,days:Number($('#range').value)});await display(r);if(mine===seq)notify('Diagnóstico guardado')}catch(e){if(mine===seq)err($('#diag'),e)}}));
 try{const rows=await api(pathFor('/api/work'));if(mine===seq){const prev=rows.find(x=>x.kind==='diagnosis'&&x.payload._context_customer);if(prev)await display(prev)}}catch(e){if(mine===seq)err($('#diag'),e)}
}
async function makeManual(btn,a){await run(btn,async()=>{await createDraft('/api/work/create',{plan:{title:'Revisión '+a.type+' '+new Date().toISOString().slice(0,16),objective:'Limitar tráfico sin valor según revisión del operador',evaluation:'Comparar rendimiento con dos ciclos de conversión comparables; revisar volumen y CPA.',actions:[a]}});go('optimize')})}
async function optimize(){
 const mine=seq;content.innerHTML=title('Planes de optimización','Cambios en campañas existentes · revisión previa y validación API.')+'<div class="note">Solo Search. Activación y puja autónomas mediante delegación específica; aumentos con autorización explícita. Nunca se borran recursos. Nuevas keywords y RSA de optimización se crean pausados.</div><div class="row">'+button('Pedir plan a la IA','optchat')+button('Nuevo plan manual','optmanual','secondary')+'</div><div id="opteditor"></div><div id="optlist" class="section"><div class="empty">Cargando planes…</div></div>';
 on('optchat',()=>go('assistant'));on('optmanual',()=>{$('#opteditor').innerHTML='<div class="card section"><h2>Acciones estructuradas</h2><p class="muted">Usa IDs reales de los informes y tipos admitidos: pause_campaign, disable_partners, reduce_budget, increase_budget (daily_eur), enable_campaign, change_bidding (strategy, target_cpa), create_ad_group (name, cpc_eur), pause_ad_group, enable_ad_group, enable_keyword, enable_ad, set_group_cpc/set_keyword_cpc (cpc_eur), set_manual_cpc, add_group_negative, pause_keyword, add_negative, add_keyword, add_rsa, pause_ad, edit_rsa, create_asset_link, link_asset, pause_asset_link, enable_asset_link, set_geo_presence, add_location, exclude_location, pause_location, enable_location, set_search_partners, add_schedule_windows, pause_schedule_window, enable_schedule_window, set_criterion_bid, set_campaign_lead_goals.</p><form id="optform" class="form"><textarea class="code" id="optjson" required></textarea><button class="primary">Guardar propuesta</button></form></div>';$('#optjson').value=JSON.stringify({title:'Plan de optimización',objective:'Mejorar calidad de tráfico',evaluation:'Revisar CPA y leads en dos ciclos de conversión',actions:[{type:'add_negative',target:'customers/ID/campaigns/ID',text:'ejemplo',match:'EXACT',reason:'Explicar evidencia'}]},null,2);$('#optform').onsubmit=ev=>{ev.preventDefault();run(ev.submitter,async()=>{await createDraft('/api/work/create',{plan:JSON.parse($('#optjson').value)});go('optimize')})}});
 try{const rows=(await api(pathFor('/api/work'))).filter(r=>r.kind==='optimization');if(mine!==seq)return;$('#optlist').innerHTML=rows.length?rows.map(r=>'<details class="card draft" open><summary>'+esc(r.payload.title)+' <span class="chip">'+esc(r.status)+'</span></summary><p><strong>Objetivo:</strong> '+esc(r.payload.objective)+'</p><p class="muted">'+esc(r.payload.evaluation)+'</p>'+r.payload.actions.map(a=>'<div class="finding"><span class="severity review">'+esc(a.type)+'</span><div><strong>'+esc(a.text||a.target)+'</strong><p>'+esc(a.daily_eur?'Nuevo promedio diario: '+a.daily_eur+' €':a.strategy||'')+'</p><p>'+esc(a.reason)+'</p></div></div>').join('')+(r.result?'<details><summary>Validación, diferencias y respuesta</summary><pre>'+esc(JSON.stringify(r.result,null,2))+'</pre></details>':'')+'<div class="row">'+(['DRAFT','VALIDATED'].includes(r.status)?'<button class="secondary optvalidate" data-id="'+r.id+'">Validar API</button>':'')+(r.status==='VALIDATED'?'<button class="danger optapply" data-id="'+r.id+'" '+(!boot.write?'disabled':'')+'>'+ (r.payload.actions.some(a=>a.type==='increase_budget')?'Autorizar aumento':'Aprobar y aplicar')+'</button>':'')+'</div></details>').join(''):'<div class="card empty">Todavía no hay propuestas. Pide al asistente un diagnóstico y plan ejecutable.</div>';
 document.querySelectorAll('.optvalidate').forEach(b=>b.onclick=()=>run(b,async()=>{await api('/api/work/validate',{id:b.dataset.id});notify('Validación sin mutaciones correcta');go('optimize')}));
 document.querySelectorAll('.optapply').forEach(b=>b.onclick=()=>{const r=rows.find(x=>x.id===b.dataset.id);const increase=r.payload.actions.some(a=>a.type==='increase_budget');const expected=(increase?'AUTORIZO AUMENTO ':'')+r.payload.title;const d=r.result?.diff?.[0];const detail=increase?'Aumento de '+d?.before+' a '+d?.after+' EUR/día. Proyección mensual agregada: '+r.result?.exposure?.monthly_estimate+' EUR. Google puede gastar más que el promedio diario.\n':'';const confirm=window.prompt(detail+'Escribe exactamente para ejecutar cambios reales:\n'+expected);if(confirm!==expected)return;run(b,async()=>{try{const r=await api('/api/work/apply',{id:b.dataset.id,confirm,fingerprint:r.result?.fingerprint});notify(r.status)}finally{go('optimize')}})});
 }catch(e){if(mine===seq)err($('#optlist'),e)}
}
function researchPage(){
 const mine=seq;content.innerHTML=title('Investigación y CRO','Datos de Google, estudios locales y auditoría de landings.')+'<div class="card" id="research-library"><p class="muted">Recuperando la biblioteca…</p></div><div class="split section"><div class="card"><h2>Keyword Planner</h2><p class="muted">Necesita ubicaciones configuradas y acceso compatible. Estimaciones, no conversiones.</p><form class="form section" id="kwform"><label>Semillas separadas por coma<textarea id="seeds" required></textarea></label><button class="primary">Consultar ideas</button></form></div><div class="card"><h2>SEO técnico / CRO</h2><p class="muted">Comprobación de HTML de páginas HTTPS autorizadas. Configura tus landings en Perfil estratégico.</p>'+button('Auditar landings','seo')+'</div></div><div class="card section"><h2>Contraste con Google Ads</h2><p class="muted">Compara las palabras clave del estudio con la cuenta. Importar aquí un CSV o JSON sustituye esa lista; el archivo completo queda en la biblioteca.</p><div class="row"><input type="file" id="csvfile" accept=".csv,.json,text/csv,application/json">'+button('Importar','csvimport','secondary')+button('Contrastar con Google Ads','studycompare')+button('Cruzar fuentes y guardar captura','semcapture','secondary')+button('Última captura','semreplay','secondary')+'</div></div><div class="card section"><h2>Analítica orgánica</h2><p class="muted">Requiere propiedades y scopes correspondientes.</p><div class="row">'+button('Consultar GA4','ga4read','secondary')+button('Consultar Search Console','gscread','secondary')+'</div></div><div id="researchresult" class="section"></div>';
 researchLibrary($('#research-library'),current,mine);
 $('#seeds').value=c().services.join(', ');$('#kwform').onsubmit=ev=>{ev.preventDefault();run(ev.submitter,async()=>{const r=await api('/api/keyword-ideas',{seeds:$('#seeds').value.split(',').map(x=>x.trim()).filter(Boolean)});if(mine!==seq)return;$('#researchresult').innerHTML='<div class="card"><h2>Ideas de palabras clave</h2><p class="muted">'+esc(r.note)+'</p><div class="tablewrap"><table><thead><tr><th>Keyword</th><th>Búsquedas mensuales</th><th>Competencia</th><th>Puja inferior/superior</th></tr></thead><tbody>'+r.rows.map(x=>'<tr><td>'+esc(x.text)+'</td><td>'+esc(x.metrics.avgMonthlySearches??'—')+'</td><td>'+esc(x.metrics.competition??'—')+'</td><td>'+fmt(Number(x.metrics.lowTopOfPageBidMicros||0)/1e6)+' / '+fmt(Number(x.metrics.highTopOfPageBidMicros||0)/1e6)+'</td></tr>').join('')+'</tbody></table></div></div>'})};
 for(const id of ['semcapture','semreplay'])on(id,ev=>run(ev.currentTarget,async()=>{
  const result=await api('/api/research/compare',id==='semcapture'?{days:30,evidence:true}:{snapshot:null});
  if(mine!==seq)return;
  const host=$('#researchresult');renderSnapshot(host,result.snapshot);host.scrollIntoView({block:'start'});
 }));
 on('studycompare',ev=>run(ev.currentTarget,async()=>{const host=$('#researchresult');host.innerHTML='<div class="empty">Comparando el estudio con Google Ads…</div>';try{const r=await api('/api/research/compare',{days:30});if(mine===seq){host.innerHTML=studyComparison(r);host.scrollIntoView({block:'start'})}}catch(e){if(mine===seq)err(host,e)}}));
 on('csvimport',ev=>run(ev.currentTarget,async()=>{const f=$('#csvfile').files[0];if(!f)throw Error('Selecciona un CSV o JSON.');if(f.size>studyMaxChars())throw Error('Estudio demasiado grande. Máximo '+Math.round(studyMaxChars()/1048576)+' MB.');if(!window.confirm('¿Sustituir el estudio del cliente actual?'))return;const csv=await f.text();if(mine!==seq)throw Error('Cliente cambiado.');const r=await importResearch(current,csv,f.name,false,f);if(mine===seq)researchLibrary($('#research-library'),current,mine);notify('Importadas '+r.rows+' filas · '+r.recognized_keywords+' keywords reconocidas')}));for(const [id,path] of [['ga4read','/api/ga4'],['gscread','/api/gsc']])on(id,ev=>run(ev.currentTarget,async()=>{const r=await api(path,{days:30});if(mine===seq)$('#researchresult').innerHTML='<div class="card"><pre>'+esc(JSON.stringify(r,null,2))+'</pre></div>'}));
 const deep=document.createElement('div');deep.className='card section';deep.innerHTML='<h2>Auditoría avanzada</h2><div class="row">'+button('SEO e indexación','seo-advanced')+button('Quality Score','sem-quality','secondary')+button('Ritmo y alertas Ads','sem-monitor','secondary')+'</div><div id="deep-result"></div>';content.appendChild(deep);
 for(const [id,path] of [['seo-advanced','/api/seo/advanced'],['sem-quality','/api/sem/quality'],['sem-monitor','/api/sem/monitor']])on(id,ev=>run(ev.currentTarget,async()=>{const r=await api(path,{client:current,days:id==='seo-advanced'?28:7});if(mine!==seq)return;const host=$('#deep-result');
 if(id==='seo-advanced')host.innerHTML='<h3>Landings e indexación</h3>'+rowsReadable(r.pages,[['URL',x=>x.url],['HTTP',x=>x.live?.status],['Indexación',x=>x.index?.indexed?.coverageState],['Observaciones',x=>[...x.observations,x.live_error,x.index_error].filter(Boolean).join(' · ')]])+'<h3>Tendencias por página</h3>'+rowsReadable(r.trends?.pages,[['URL',x=>x.url],['Clics actuales',x=>x.current.clicks],['Clics previos',x=>x.previous?.clicks],['Observaciones',x=>x.observations.join(' · ')]])+detailsJSON(r);
 else if(id==='sem-quality')host.innerHTML=rowsReadable(r.rows,[['Keyword',x=>x.keyword.text],['Quality Score',x=>x.quality.qualityScore],['Revisar',x=>x.review.join(', ')]])+'<p class="note">'+esc(r.note)+'</p>'+detailsJSON(r);
 else host.innerHTML=(r.pacing?'<p>Gasto mensual '+esc(r.pacing.spent)+' € / '+esc(r.pacing.cap)+' €</p>':'')+(r.flags||[]).map(x=>'<p class="warning">'+esc(x.message)+'</p>').join('')+detailsJSON(r);
 }));
 on('seo',ev=>run(ev.currentTarget,async()=>{const r=await api('/api/seo',{});if(mine===seq)$('#researchresult').innerHTML=r.rows.map(x=>'<div class="card section"><h2>'+esc(x.url)+'</h2><pre>'+esc(JSON.stringify(x,null,2))+'</pre></div>').join('')}));
}
async function strategy(){
 const mine=seq;try{const p=await api(pathFor('/api/profile'));if(mine!==seq)return;const wrap=document.createElement('div');wrap.className='card section';wrap.innerHTML='<h2>Perfil estratégico</h2><p class="muted">Contexto persistente que el asistente utiliza para decidir.</p><form class="form section" id="strategyForm"><label>Objetivo de lead<input id="lead" value="'+esc(p.lead_goal)+'"></label><label>CPA objetivo (EUR)<input id="targetcpa" type="number" step=".01" min=".01" value="'+esc(p.target_cpa??'')+'"></label><label>Días de retraso de conversiones<input id="lag" type="number" min="0" max="30" value="'+p.conversion_lag_days+'"></label><label>Mínimo de clics para candidatos<input id="minclicks" type="number" min="5" max="500" value="'+p.min_clicks+'"></label><label class="row"><input type="checkbox" id="measured" '+(p.verified_measurement?'checked':'')+'> Medición de leads comprobada por el operador</label><label>Acciones Ads de lead real verificadas (una por línea)<textarea id="lead-actions" placeholder="customers/1234567890/conversionActions/123">'+esc((p.approved_lead_actions||[]).join('\n'))+'</textarea><small>Copiar el nombre de recurso completo desde Medición. Solo envíos exitosos, reservas o leads confirmados; no page_view ni clics. Cambiar propiedad o ID de Ads requiere reconfirmar.</small></label><p class="note">'+esc(p.automation_measurement_ready?'Declaración vinculada a la configuración actual. Se comprobarán los objetivos reales antes de activar o cambiar puja.':'Activación/pujas automáticas bloqueadas hasta confirmar acciones y cuenta.')+'</p><label>Contexto comercial: servicios, prioridades, disponibilidad y restricciones<textarea id="notes">'+esc(p.notes)+'</textarea></label><label>Landings HTTPS autorizadas, una por línea<textarea id="landings">'+esc(p.landing_urls.join('\n'))+'</textarea></label><label>GA4 Property ID<input id="ga4" value="'+esc(p.ga4_property)+'"></label><label>Search Console property<input id="gsc" value="'+esc(p.gsc_site)+'"></label><label>GTM Account ID<input id="gtmaccount" value="'+esc(p.gtm_account)+'"></label><label>GTM Container ID numérico<input id="gtmcontainer" value="'+esc(p.gtm_container)+'"></label><button class="primary">Guardar perfil</button></form>';content.appendChild(wrap);$('#strategyForm').onsubmit=ev=>{ev.preventDefault();run(ev.submitter,async()=>{const r=await api('/api/profile',{lead_goal:$('#lead').value,target_cpa:$('#targetcpa').value?Number($('#targetcpa').value):null,conversion_lag_days:Number($('#lag').value),min_clicks:Number($('#minclicks').value),verified_measurement:$('#measured').checked,approved_lead_actions:$('#lead-actions').value.split('\n').map(s=>s.trim()).filter(Boolean),notes:$('#notes').value,landing_urls:$('#landings').value.split('\n').map(x=>x.trim()).filter(Boolean),ga4_property:$('#ga4').value,gsc_site:$('#gsc').value,gtm_account:$('#gtmaccount').value,gtm_container:$('#gtmcontainer').value});if(mine===seq){Object.assign(c(),r);notify('Perfil guardado')}})}}catch(e){notify(e.message,true)}
}
async function autonomy(){
 const mine=seq;content.innerHTML=title('Delegación','Autoriza una acción autónoma por campaña, válida durante 7 días.')+'<div class="note">Una autorización no permite subir presupuestos ni eliminar recursos. Un aumento siempre exige un consentimiento independiente. Las pujas tienen controles de conversión, CPA y enfriamiento; la activación exige anuncios aprobados y segmentación autorizada.</div><div class="split section"><div class="card"><h2>Autorizar una acción</h2><form class="form" id="grantform"><label>Campaña Search<select id="granttarget" required><option value="">Cargando inventario…</option></select></label><label>Acción<select id="grantaction"><option value="enable_campaign">Activar campaña</option><option value="change_bidding">Modificar estrategia de puja</option></select></label><label>Presupuesto medio diario máximo (EUR)<input type="number" id="grantmax" min=".01" step=".01" required></label><button class="primary" '+(!boot.write?'disabled':'')+'>Delegar acción</button></form></div><div id="grantlist" class="card"></div></div>';
 try{const [inventory,grants]=await Promise.all([api('/api/detail',{kind:'campaign_config',days:30}),api(pathFor('/api/autonomy'))]);if(mine!==seq)return;
 $('#granttarget').innerHTML='<option value="">Selecciona campaña</option>'+inventory.rows.filter(r=>r.campaign.advertisingChannelType==='SEARCH').map(r=>'<option value="'+esc(r.campaign.resourceName)+'">'+esc(r.campaign.name)+' · '+esc(r.campaign.status)+' · '+fmt(Number(r.campaignBudget?.amountMicros||0)/1e6)+' €/día</option>').join('');
 $('#grantlist').innerHTML='<h2>Autorizaciones</h2>'+(grants.length?grants.map(g=>'<div class="approval-card"><strong>'+esc(g.action==='enable_campaign'?'Activar campaña':'Cambiar estrategia de puja')+'</strong> <span class="chip">'+esc(g.status==='ACTIVE'&&new Date(g.expires)<new Date()?'CADUCADA':g.status)+'</span><p>'+esc(g.target)+' · '+esc(g.max_daily)+' €/día</p><p class="muted">Vence '+esc(new Date(g.expires).toLocaleString('es-ES'))+'</p>'+(g.status==='ACTIVE'?'<button class="secondary revoke" data-id="'+esc(g.id)+'">Revocar</button>':'')+'</div>').join(''):'<div class="empty">No hay acciones delegadas.</div>');
 document.querySelectorAll('.revoke').forEach(b=>b.onclick=()=>run(b,async()=>{await api('/api/autonomy/revoke',{id:b.dataset.id});go('autonomy')}));
 $('#grantform').onsubmit=ev=>{ev.preventDefault();const target=$('#granttarget').value,action=$('#grantaction').value,max_daily=$('#grantmax').value;if(window.prompt('Autorizas una ejecución autónoma de '+action+' sobre '+target+' hasta '+max_daily+' EUR/día, durante 7 días. Escribe DELEGAR.')!=='DELEGAR')return;run(ev.submitter,async()=>{await api('/api/autonomy/grant',{target,action,max_daily,confirm:'DELEGAR'});notify('Delegación guardada');go('autonomy')})}
 }catch(e){if(mine===seq)err($('#grantlist'),e)}
}

function studyComparison(r){
 const money=v=>v==null?null:fmt(v)+' '+(r.currency||''),study=x=>x.study_cpc==null?null:fmt(x.study_cpc)+' '+(x.study_cpc_currency||'(moneda sin indicar)'),where=x=>(x.placements||[]).map(p=>(p.campaign||p.campaign_id)+' / '+(p.ad_group||p.ad_group_id)).join(' · ');
 const kw=['Palabra clave',x=>x.keyword],vol=['Búsquedas/mes',x=>x.volume],scpc=['CPC del estudio',study],cost=['Coste',x=>money(x.cost)],clicks=['Clics',x=>x.clicks],conv=['Conversiones',x=>x.conversions],place=['Dónde',where],intent=['Intención',x=>x.intent];
 const part=(key,name,help,cols)=>{const n=r.counts[key];return n?'<details class="card section"'+(['opportunities','spend_without_conversions'].includes(key)?' open':'')+'><summary>'+esc(name)+' · '+n+'</summary><p class="muted">'+esc(help)+(n>r[key].length?' Se muestran '+r[key].length+'.':'')+'</p>'+rowsReadable(r[key],cols)+'</details>':''};
 return '<h2>Estudio frente a Google Ads · '+r.days+' días</h2><p>'+esc(r.counts.study)+' palabras en el estudio · '+esc(r.counts.bought)+' también en Google Ads ('+esc(r.counts.active)+' activas)</p>'+datasetLine(r.dataset)+(r.complete?'':'<p class="warning">Comparación parcial. '+esc([...Object.entries(r.errors).map(([k,v])=>k+': '+v),...r.partial_sources.map(k=>k+': lista cortada por tamaño')].join(' · '))+'</p>')+
  part('opportunities','Oportunidades sin comprar','Candidatas del estudio sin palabra propia en Google Ads. SEO explícito y no priorizar quedan fuera; UNKNOWN exige revisión. Si otra más amplia la cubre, se indica.',[kw,['Canal del estudio',x=>x.recommended_channel],vol,['Ya la cubre',x=>(x.covered_by||[]).join(', ')||'No'],scpc,intent,['KD',x=>x.kd]])+
  part('spend_without_conversions','Gasto sin conversiones','Solo colocaciones activas, con clics suficientes y ninguna conversión registrada. Comprueba antes la medición.',[kw,cost,clicks,vol,place])+
  part('cpc_above_study','Pagas bastante más que el estudio','CPC real superior a 1,5 veces el estimado, en la misma moneda.',[kw,['CPC real',x=>money(x.cpc)],scpc,cost,place])+
  part('against_study','Activas en contra del estudio','El estudio las descarta o su intención no es comercial.',[kw,['Decisión',x=>x.decision],intent,cost,conv,place])+
  part('blocked_by_negatives','Bloqueadas por tus negativas','Palabras compradas o cubiertas que una negativa impide mostrar.',[kw,vol,['Negativas',x=>x.negatives.join(', ')],['Campañas',x=>x.campaigns.join(', ')]])+
  part('paused','En pausa','Evidencia histórica del periodo. No compiten ahora.',[kw,vol,intent,clicks,conv,cost,place])+
  part('performing','Con conversiones','Del estudio y ya con resultados registrados.',[kw,conv,['CPA',x=>money(x.cpa)],cost,vol])+
  part('not_in_study','Con gasto y fuera del estudio','El estudio no las incluye; no significa que no sirvan.',[kw,['Campaña',x=>x.campaign],cost,clicks,conv])+
  part('converting_terms_not_bought','Búsquedas reales que convierten','Lo que escribieron los usuarios y aún no es palabra clave. No se envía a la IA.',[['Búsqueda',x=>x.term],conv,cost,['En el estudio',x=>x.in_study?'Sí':'No']])+'<p class="note">'+esc(r.note)+'</p>'
}
function rowsReadable(items,cols){
 if(!items?.length)return '<p class="muted">Sin filas disponibles.</p>';
 return '<div class="tablewrap"><table><thead><tr>'+cols.map(c=>'<th>'+esc(c[0])+'</th>').join('')+'</tr></thead><tbody>'+items.map(x=>'<tr>'+cols.map(c=>'<td>'+esc(c[1](x)??'—')+'</td>').join('')+'</tr>').join('')+'</tbody></table></div>'
}
function detailsJSON(x){return '<details><summary>Datos técnicos completos</summary><pre>'+esc(JSON.stringify(x,null,2))+'</pre></details>'}
function measurementOnboardingView(r){
 const chip=x=>'<span class="chip">'+esc(x)+'</span>';
 return '<h3>Alta de cliente: GTM → Preview → publicación → evento → evento clave → conversión Ads</h3>'+
  '<p class="muted">Evento '+esc(r.event)+' · señal '+esc(r.signal_event)+' · '+esc(r.period_days)+' días · verificados: '+esc((r.verified||[]).length)+'/6</p>'+
  (r.steps||[]).map((x,i)=>'<p><strong>'+(i+1)+'. '+esc(x.name)+'</strong> '+chip(x.state)+(r.next_step&&r.next_step.key===x.key?' <span class="chip">siguiente</span>':'')+
   '<br>'+esc(x.detail)+'<br><span class="muted">Qué hacer: '+esc(x.action)+'</span></p>').join('')+
  '<p class="note">'+esc(r.note)+'</p>'+detailsJSON(r)
}
function measurementAdsConversionsView(r){
 if(r.state==='error')return '<h3>Conversiones de Ads (GA4)</h3><p class="warning">No se pudo leer: '+esc(r.detail)+'</p>'
 if(r.state==='no_rows')return '<h3>Conversiones de Ads (GA4)</h3><p class="muted">La cuenta no tiene conversiones de origen GA4. La API no puede crearlas: crea el evento clave en GA4 y usa Importar en Google Ads.</p>'+(r.manual_steps||[]).map(x=>'<p class="muted">'+esc(x)+'</p>').join('')
 return '<h3>Conversiones de Ads (GA4)</h3>'+
  rowsReadable(r.rows||[],[['Nombre',x=>x.name],['EventoGA4',x=>x.event_name],['Estado',x=>x.status],['Principal',x=>String(x.primary_for_goal)],['Tipo',x=>x.type],['Conversiones',x=>x.evidence?.conversions??(x.evidence?.error||'no comprobado')]])+
  '<h4>Conversiones principales actuales</h4>'+((r.primaries||[]).length?rowsReadable(r.primaries,[['Nombre',x=>x.name],['Evento',x=>x.event_name],['ID',x=>x.id]]):'<p class="muted">Ninguna.</p>')+
  '<h4>Pasos manuales (crear la conversión)</h4>'+(r.manual_steps||[]).map(x=>'<p class="muted">'+esc(x)+'</p>').join('')+
  '<p class="note">'+esc(r.note)+'</p>'+detailsJSON(r)
}
function measurementAuditView(r){
 const summary=Object.entries(r.summary||{}).map(([k,v])=>esc(k)+': '+esc(v)).join(' · ');
 return '<h3>Auditoría GA4 ('+esc(r.period_days)+' días · evento '+esc(r.lead_event)+')</h3><p class="muted">'+summary+'</p>'+
  rowsReadable(r.findings||[],[['Comprobación',x=>x.name],['Estado',x=>x.state],['Detalle',x=>x.detail]])+
  ((r.manual_review||[]).length?'<h4>Revisión manual en Google</h4>'+r.manual_review.map(x=>'<p><strong>'+esc(x.finding)+'</strong> — '+esc(x.why)+'<br><span class="muted">Qué hacer: '+esc(x.action)+'</span></p>').join(''):'<p class="note">Nada pendiente de revisión manual.</p>')+
  '<p class="note">'+esc(r.note)+'</p>'+detailsJSON(r)
}
function measurementTitle(item){
 const titles={ga4_web_stream:'Flujo web GA4: ',ga4_event_rule:'Regla GA4: ',ga4_key_event:'Evento clave GA4: ',gtm_publish:'Publicar GTM versión ',
  ga4_custom_dimension:'Dimensión personalizada GA4: ',ga4_ads_link:'Vínculo con Google Ads: ',
  ads_ga4_conversion:'Conversión de Ads (GA4): '};
 return (titles[item.kind]||'Cambio de medición: ')+item.value
}
function measurementDetail(item,d){
 if(item.kind==='ga4_key_event')return '<p>Eventos observados: '+esc(d.observed_count)+' · '+esc(d.period)+'</p>'
 if(item.kind==='gtm_publish')return '<p>Versión publicada '+esc(d.live_version)+' → '+esc(d.target_version)+'</p>'+rowsReadable(d.changes,[['Tipo',x=>x.entity],['Nombre',x=>x.name],['Cambio',x=>x.operation]])
 if(item.kind==='ga4_custom_dimension')return '<p>'+esc(d.operation==='create'?'Crear':'Actualizar')+' '+esc(d.parameter_name)+' · alcance '+esc(d.scope)+' · nombre visible '+esc(d.display_name)+'</p>'+
  '<p>Personalización publicitaria: campo no aplicable (disallowAdsPersonalization solo está documentado para alcance USER; no se envía)</p>'+
  (d.values_warning?'<p class="warning">'+esc(d.values_warning)+'</p>':'')
 if(item.kind==='ads_ga4_conversion')return '<p>'+esc(d.operation==='enable'?'Habilitar (importar)':'Marcar como principal')+' · '+esc(d.action?.name)+' · estado actual '+esc(d.action?.status)+' · evento '+esc(d.action?.event_name||'—')+'</p>'+
  '<p>Se enviará: <code>'+esc(d.diff?.updateMask)+'</code> sobre <code>'+esc(d.diff?.update?.resourceName)+'</code>, primero con validateOnly y sin tocar ninguna otra conversión.</p>'+
  '<p>Conversiones registradas en el periodo: '+esc(d.evidence?.conversions??'no comprobado')+'</p>'+
  (d.impact?'<h4>Efecto en objetivos y campañas</h4><p>Objetivo '+esc(d.impact.category)+'/'+esc(d.impact.origin)+' · campañas afectadas: '+esc((d.impact.affected_campaigns||[]).length)+'</p>'+
    rowsReadable(d.impact.affected_campaigns||[],[['Campaña',x=>x.name],['ID',x=>x.id]])+
    '<p class="note">'+esc(d.impact.note)+'</p>':'')+
  (d.warnings||[]).map(x=>'<p class="note">'+esc(x)+'</p>').join('')+
  '<h4>Pasos manuales en Google (la API no puede crearla)</h4>'+ (d.manual_steps||[]).map(x=>'<p class="muted">'+esc(x)+'</p>').join('')
 if(item.kind==='ga4_ads_link')return '<p>'+esc(d.operation==='create'?'Crear vínculo':'Desactivar personalización del vínculo')+' · cuenta '+esc(d.customer_id)+'</p><p>Personalización publicitaria: '+(d.ads_personalization_enabled?'activada':'desactivada')+'</p>'
 return detailsJSON(d)
}
async function measurementCards(host,cid,mine,compact=false){
 try{
 const r=await api('/api/measurement/changes?client='+encodeURIComponent(cid));if(mine!==seq||cid!==current||!host.isConnected)return;
 host.innerHTML='<h2>Propuestas de medición</h2><p class="muted">No se ejecutan desde la IA ni desde revisiones programadas. Revisa Google antes de aprobar.</p>';
 if(!r.items.length){host.insertAdjacentHTML('beforeend','<p class="muted">No hay cambios de medición preparados.</p>');return}
 for(const item of r.items.slice(0,compact?5:50)){
 const box=document.createElement('article');box.className='approval-card';const d=item.diff;
 box.innerHTML='<div class="section-head"><strong>'+esc(measurementTitle(item))+'</strong><span class="chip">'+esc(item.status)+'</span></div>'+
 measurementDetail(item,d)+
 (d.blockers||[]).map(x=>'<p class="warning">'+esc(x)+'</p>').join('')+'<p class="note">'+esc(d.note)+'</p>'+
 (item.result?detailsJSON(item.result):'');
 if(item.status==='VALIDATED'){
 const enabled=item.kind==='gtm_publish'?r.gtm_publish:(item.kind==='ads_ga4_conversion'?r.ads_conversion_write:r.ga4_write);
 box.insertAdjacentHTML('beforeend','<label class="row"><input type="checkbox" class="checked-preview" '+(!enabled?'disabled':'')+'> He verificado éxito real/Preview, consentimiento, destinos y ausencia de datos personales en Google.</label><label>Escribe exactamente '+esc(item.confirmation)+'<input class="measure-confirm" autocomplete="off" '+(!enabled?'disabled':'')+'></label><button type="button" class="danger measure-approve" '+(!enabled?'disabled':'')+'>Aprobar cambio exacto</button>'+(!enabled?'<p class="muted">Escritura deshabilitada en .env.</p>':'')+'<p class="muted">Validación válida durante 30 minutos. Se comprobará el estado remoto de nuevo.</p>');
 const btn=box.querySelector('.measure-approve');btn.onclick=()=>run(btn,async()=>{if(mine!==seq||cid!==current)return;try{
 const result=await api('/api/measurement/approve',{client:cid,id:item.id,fingerprint:item.fingerprint,confirm:box.querySelector('.measure-confirm').value,reviewed:box.querySelector('.checked-preview').checked});
 notify('Resultado: '+result.status);await measurementCards(host,cid,mine,compact)
 }catch(e){await measurementCards(host,cid,mine,compact);notify(e.message,true)}});
 }
 host.appendChild(box);
 }
 }catch(e){if(mine===seq&&host.isConnected)err(host,e)}
}
async function measurementPage(){
 const cid=current,mine=seq;
 content.innerHTML=title('Medición','Inventario de solo lectura, borrador de workspace GTM y cambios controlados.')+
 '<div class="card"><h2>Inventario de medición</h2><p class="muted">Qué está instalado, qué se ha observado y qué se propone. Solo lectura y sin proveedor de IA.</p><div class="row">'+button('Cargar inventario','measure-inventory')+button('Auditar medición','measure-audit','secondary')+button('Auditar GA4','measure-ga4-audit','secondary')+button('Conversiones Ads (GA4)','measure-ads-conversions','secondary')+button('Alta de cliente','measure-onboarding','secondary')+button('Versiones GTM','measure-versions','secondary')+button('Workspaces GTM','measure-workspaces','secondary')+'</div><div id="measure-result"></div></div>'+
 '<div class="pair section"><div class="card"><h2>Borrador en Tag Manager</h2><p class="muted">Plantilla tipada: etiqueta de evento GA4 disparada por una señal de éxito existente, reutilizando la etiqueta de Google. La señal de éxito y el nombre del evento GA4 son campos distintos. La escritura solo puede ir al sandbox declarado en la configuración del cliente (cuenta, contenedor, workspace de prueba y destino); no se puede saltar desde aquí.</p><form class="form" id="measure-ws-form"><label>Workspace de prueba (ID)<input id="measure-ws-id" required placeholder="1"></label><label>Nombre de la etiqueta<input id="measure-ws-tag" required placeholder="GA4 - generate_lead"></label><label>Señal de éxito (evento de capa de datos)<input id="measure-ws-signal" required placeholder="lead_form_success"></label><label>Nombre del evento GA4 que envía la etiqueta<input id="measure-ws-event" required placeholder="generate_lead"></label><button class="primary">Preparar borrador</button></form><div id="measure-ws-draft"></div></div>'+
 '<div class="card"><h2>Preparar cambio de medición</h2><form class="form" id="measure-form"><label>Acción<select id="measure-kind"><option value="ga4_web_stream">Crear primer flujo web GA4</option><option value="ga4_event_rule">Crear regla de evento GA4 (señal de éxito)</option><option value="ga4_key_event">Marcar evento de éxito como clave</option><option value="ga4_custom_dimension">Crear dimensión personalizada (lista permitida)</option><option value="ga4_ads_link">Vincular Google Ads sin personalización publicitaria</option><option value="ads_ga4_conversion">Habilitar o marcar como principal una conversión de Ads (GA4)</option><option value="gtm_publish">Publicar versión GTM existente</option></select></label><label id="measure-value-label">Nombre del evento o valor<input id="measure-value" required placeholder="generate_lead"></label><div class="row"><button type="button" class="secondary" id="measure-candidate">Comprobar candidato GA4</button><button class="primary">Preparar y verificar</button></div></form><div id="measure-candidate-out"></div><p class="muted">No se realizan cambios hasta aprobar la propuesta. Crear una regla de evento, recibir el evento desde la web, marcarlo como clave e importarlo en Ads son operaciones distintas.</p></div></div>'+
 '<div class="card section"><h2>Plan maestro de medición</h2><p class="muted">Auditoría de infraestructura y selección explícita de eventos. Guardar el plan no modifica Google.</p><div class="row">'+button('Auditar infraestructura','measure-infra-audit','secondary')+button('Actualizar planes','measure-plan-list','secondary')+button('Cruce GSC + GA4','measure-organic','secondary')+'</div><form class="form" id="measure-plan-form"><div id="measure-plan-catalog"></div><button class="primary">Crear plan local</button></form><div id="measure-plan-history"></div><div id="measure-plan-out"></div></div>'+
 '<div class="card section" id="measure-changes"></div>';
 const result=$('#measure-result'),wsDraft=$('#measure-ws-draft'),host=$('#measure-changes');
 const planOut=$('#measure-plan-out'),planHistory=$('#measure-plan-history'),planCatalog=$('#measure-plan-catalog');
 const renderPlan=r=>{
  if(mine!==seq||cid!==current)return;
  planOut.innerHTML='<h3>Plan '+esc(r.id)+'</h3>'+rowsReadable(r.plan.events,[['Evento',x=>x.ga4_event],['Señal',x=>x.signal],['Clase',x=>x.classification],['Estado',x=>x.status],['Recibidos',x=>x.observed_count],['Objetivo',x=>x.objective],['Prueba',x=>x.condition]])+'<p class="note">'+esc(r.plan.note)+'</p>'+detailsJSON(r);
  const check=document.createElement('button');check.type='button';check.className='secondary';check.textContent='Comprobar recorrido actual';check.onclick=()=>run(check,async()=>{const x=await api('/api/measurement/plan/progress',{client:cid,id:r.id,days:30});if(mine===seq&&cid===current){const c=x.certification;const cols=[['Comprobación',v=>v.label],['Evidencia',v=>v.status],['Siguiente paso',v=>v.next_step]];planOut.insertAdjacentHTML('beforeend',(c?'<section class="approval-card"><h3>Preparación para certificación · '+esc(c.status)+'</h3><p class="note">'+esc(c.note)+'</p>'+rowsReadable(c.checks,cols)+c.events.map(v=>'<h4>'+esc(v.event)+'</h4>'+rowsReadable(v.checks,cols)).join('')+'</section>':'')+detailsJSON(x))}});planOut.appendChild(check);
  const pilot=document.createElement('section');pilot.className='approval-card';planOut.appendChild(pilot);
  pilot.innerHTML='<h3>Piloto de medición · evidencia local</h3><p class="note">Usa un entorno de pruebas aislado. No envíes datos personales ni simules clics de anuncios. El SHA del despliegue y los hashes de artefactos son declaraciones del operador, no una certificación ni permiso de Ads.</p><label>SHA completo del despliegue web vigente (revisar antes de revalidar)<input class="pilot-rev" autocomplete="off" placeholder="40 o 64 caracteres hexadecimales"></label><label class="row"><input type="checkbox" class="pilot-review"> He revisado el entorno aislado y los activos.</label><label>Escribe INICIAR PILOTO '+esc(r.id)+'<input class="pilot-confirm" autocomplete="off"></label><div class="row"><button type="button" class="secondary pilot-start">Iniciar piloto</button><button type="button" class="secondary pilot-history">Ver historial</button></div><div class="pilot-list"></div><div class="pilot-out"></div>';
  const pilotRev=()=>pilot.querySelector('.pilot-rev').value.trim(), pilotOut=pilot.querySelector('.pilot-out');
  const currentPlan=()=>mine===seq&&cid===current&&pilot.isConnected;
  const showPilot=x=>{
   if(!currentPlan())return;
   pilotOut.innerHTML='<h4>Piloto '+esc(x.id)+' · '+esc(x.status)+'</h4><p>Certificación: '+esc(x.certification)+' · caduca '+esc(x.expires)+'</p><p class="note">'+esc(x.note||'')+'</p>'+detailsJSON(x);
   if(['STALE','STALE_SCOPE','EXPIRED'].includes(x.status)||!x.cases)return;
   const captures=x.runtime||[];
   if(captures.length)pilotOut.insertAdjacentHTML('beforeend','<h4>Capturas offline del navegador</h4>'+rowsReadable(captures,[['Evento',v=>v.event],['Resultado QA',v=>v.report.status],['Recepción Google',v=>v.report.google_receipt],['Certificación',v=>v.report.certification]])+captures.map(v=>'<p class="note">'+esc(v.report.note)+'</p>'+rowsReadable(v.report.scenarios,[['Escenario',y=>y.scenario],['Resultado',y=>y.status],['Intentos GA4 propios',y=>y.counts.correct],['Hallazgos',y=>y.findings.join(', ')]])).join(''));
   pilotOut.insertAdjacentHTML('beforeend','<p class="note">Captura automática local: ejecuta el CLI de medición con una exportación estática de confianza y un perfil de selectores. No envía eventos a Google. Consulta el protocolo en docs/MEASUREMENT_INFRASTRUCTURE.md.</p>');
   const existing=new Map((x.results||[]).map(v=>[v.case_id,v]));
   pilotOut.insertAdjacentHTML('beforeend',rowsReadable(x.cases,[['Prueba',v=>v.label],['Resultado',v=>existing.get(v.id)?.verdict||'PENDIENTE'],['Fuente',v=>existing.get(v.id)?.source||'—']])+'<button type="button" class="secondary pilot-check">Revalidar configuración actual</button>');
   const b=pilotOut.querySelector('.pilot-check');b.onclick=()=>run(b,async()=>showPilot(await api('/api/measurement/pilot/revalidate',{client:cid,id:x.id,web_revision:pilotRev()})));
   const pending=x.cases.filter(v=>!existing.has(v.id));if(!pending.length)return;
   pilotOut.insertAdjacentHTML('beforeend','<label>Prueba realizada<select class="pilot-case">'+pending.map(v=>'<option value="'+esc(v.id)+'">'+esc(v.label)+'</option>').join('')+'</select></label><label>Resultado<select class="pilot-verdict"><option value="PASS">PASS</option><option value="FAIL">FAIL</option></select></label><label>SHA-256 del artefacto saneado<input class="pilot-hash" autocomplete="off"></label><label class="row"><input type="checkbox" class="pilot-result-reviewed"> He revisado evidencia sin PII y confirmo el resultado.</label><label>Escribe '+esc(x.confirmation)+'<input class="pilot-result-confirm" autocomplete="off"></label><button type="button" class="secondary pilot-record">Registrar resultado inmutable</button>');
   const save=pilotOut.querySelector('.pilot-record');save.onclick=()=>run(save,async()=>showPilot(await api('/api/measurement/pilot/result',{client:cid,id:x.id,web_revision:pilotRev(),case_id:pilotOut.querySelector('.pilot-case').value,verdict:pilotOut.querySelector('.pilot-verdict').value,artifact_sha256:pilotOut.querySelector('.pilot-hash').value.trim(),reviewed:pilotOut.querySelector('.pilot-result-reviewed').checked,confirm:pilotOut.querySelector('.pilot-result-confirm').value})));
  };
  const startPilot=pilot.querySelector('.pilot-start');startPilot.onclick=()=>run(startPilot,async()=>showPilot(await api('/api/measurement/pilot/start',{client:cid,plan_id:r.id,web_revision:pilotRev(),reviewed:pilot.querySelector('.pilot-review').checked,confirm:pilot.querySelector('.pilot-confirm').value})));
  const historyPilot=pilot.querySelector('.pilot-history');historyPilot.onclick=()=>run(historyPilot,async()=>{
   const data=await api('/api/measurement/pilots?client='+encodeURIComponent(cid)+'&plan_id='+encodeURIComponent(r.id));if(!currentPlan())return;
   const host=pilot.querySelector('.pilot-list');host.innerHTML='';
   if(!(data.items||[]).length){host.textContent='No hay pilotos guardados.';return}
   for(const x of data.items){const b=document.createElement('button');b.type='button';b.className='secondary';b.textContent=x.started+' · '+x.status;b.onclick=()=>{pilot.querySelector('.pilot-rev').value='';showPilot(x)};host.appendChild(b)}
  });
  const batch=document.createElement('button');batch.type='button';batch.className='secondary';batch.textContent='Preparar diff GTM de todo el plan';
  batch.onclick=()=>run(batch,async()=>{
   const d=await api('/api/measurement/plan/gtm/diff',{client:cid,id:r.id,events:r.plan.events.map(x=>x.id)});
   if(mine!==seq||cid!==current)return;
   const box=document.createElement('section');box.className='approval-card';planOut.appendChild(box);
   box.innerHTML='<h3>Diff GTM · '+esc(d.status)+'</h3><p>Workspace '+esc(d.workspace)+' · destino '+esc(d.destination)+'</p>'+rowsReadable(d.create,[['Entidad',x=>x.entity],['Nombre',x=>x.body.name],['Tipo',x=>x.body.type]])+
    rowsReadable(d.reuse,[['Reutilizar',x=>x.name],['ID',x=>x.id]])+
    (d.blockers||[]).map(x=>'<p class="warning">'+esc(x)+'</p>').join('')+(d.warnings||[]).map(x=>'<p class="note">'+esc(x)+'</p>').join('')+detailsJSON(d);
   if(d.status==='DRAFT'){
    box.insertAdjacentHTML('beforeend','<label class="row"><input type="checkbox" class="batch-review"> He revisado el diff exacto.</label><label class="row"><input type="checkbox" class="batch-signals"> He verificado las señales de la web y la ausencia de datos personales.</label><label class="row"><input type="checkbox" class="batch-consent"> He revisado el consentimiento y la ausencia de duplicidades.</label><label>Escribe '+esc(d.confirmation)+'<input class="batch-confirm" autocomplete="off"></label><button type="button" class="danger batch-create">Crear en workspace autorizado</button>');
    const b=box.querySelector('.batch-create');
    b.onclick=()=>run(b,async()=>{
     const x=await api('/api/measurement/plan/gtm/create',{client:cid,id:r.id,events:d.events,fingerprint:d.fingerprint,confirm:box.querySelector('.batch-confirm').value,reviewed:box.querySelector('.batch-review').checked,signals_reviewed:box.querySelector('.batch-signals').checked,consent_reviewed:box.querySelector('.batch-consent').checked});
     if(mine===seq&&cid===current){box.insertAdjacentHTML('beforeend','<p class="note">'+esc(x.status)+' · '+esc(x.note)+'</p>'+detailsJSON(x));b.disabled=true}
    });
   }
  });planOut.appendChild(batch);
  const compile=document.createElement('button');compile.type='button';compile.className='secondary';compile.textContent='Inspeccionar para compilación temporal';
  compile.onclick=()=>run(compile,async()=>{
   const d=await api('/api/measurement/plan/gtm/compile/inspect',{client:cid});if(mine!==seq||cid!==current)return;
   const box=document.createElement('section');box.className='approval-card';planOut.appendChild(box);
   box.innerHTML='<p class="note">'+esc(d.note)+'</p>'+detailsJSON(d);
   if(!d.blocked){
    box.insertAdjacentHTML('beforeend','<label class="row"><input type="checkbox" class="compile-review"> He revisado el workspace.</label><label>Escribe '+esc(d.confirmation)+'<input class="compile-confirm" autocomplete="off"></label><button type="button" class="secondary compile-send">Compilar sin publicar</button>');
    const b=box.querySelector('.compile-send');b.onclick=()=>run(b,async()=>{const x=await api('/api/measurement/plan/gtm/compile',{client:cid,fingerprint:d.fingerprint,confirm:box.querySelector('.compile-confirm').value,reviewed:box.querySelector('.compile-review').checked});if(mine===seq&&cid===current)box.insertAdjacentHTML('beforeend',detailsJSON(x))});
   }
  });planOut.appendChild(compile);
  for(const event of r.plan.events.filter(x=>x.status==='PROPOSED')){
   const btn=document.createElement('button');btn.type='button';btn.className='secondary';btn.textContent='Preparar '+event.ga4_event+' en editor GTM';
   btn.onclick=()=>run(btn,async()=>{
    const x=await api('/api/measurement/plan/event',{client:cid,id:r.id,event:event.id});
    if(mine!==seq||cid!==current)return;
    $('#measure-ws-id').value=x.spec.workspace_id;$('#measure-ws-tag').value=x.spec.tag_name;$('#measure-ws-signal').value=x.spec.signal_event;$('#measure-ws-event').value=x.spec.ga4_event_name;
    planOut.insertAdjacentHTML('beforeend','<p class="note">Editor GTM rellenado. Revisa la señal en la web, el diff y el destino antes de crear.</p>'+detailsJSON(x.draft));
    $('#measure-ws-form').scrollIntoView({block:'center'});
   });planOut.appendChild(btn);
  }
 };
 const refreshPlans=async()=>{
  const r=await api('/api/measurement/plans?client='+encodeURIComponent(cid));if(mine!==seq||cid!==current)return;
  if(!planCatalog.childElementCount)planCatalog.innerHTML=r.catalog.map(x=>'<label class="row"><input type="checkbox" name="measurement-event" value="'+esc(x.event)+'">'+esc(x.event)+' · '+esc(x.classification)+' · '+esc(x.objective)+'</label>').join('');
  planHistory.replaceChildren();
  for(const p of r.items){const b=document.createElement('button');b.type='button';b.className='secondary';b.textContent=p.created.slice(0,16)+' · '+p.events.join(', ');b.onclick=()=>run(b,async()=>renderPlan(await api('/api/measurement/plan?client='+encodeURIComponent(cid)+'&id='+encodeURIComponent(p.id))));planHistory.appendChild(b)}
 };
 on('measure-plan-list',ev=>run(ev.currentTarget,refreshPlans));
 on('measure-infra-audit',ev=>run(ev.currentTarget,async()=>{const r=await api('/api/measurement/infrastructure/audit',{client:cid,days:30});if(mine===seq&&cid===current)planOut.innerHTML='<h3>Infraestructura · solo lectura</h3>'+detailsJSON(r)}));
 $('#measure-organic').onclick=ev=>run(ev.currentTarget,async()=>{const r=await api('/api/measurement/organic',{client:cid,days:28});if(mine===seq&&cid===current)planOut.innerHTML='<h3>Search Console + GA4</h3>'+rowsReadable(r.pages,[['Página',x=>x.url],['Clics',x=>x.gsc?.clicks??'—'],['Impresiones',x=>x.gsc?.impressions??'—'],['Sesiones',x=>x.ga4?.sessions??'—'],['Eventos clave',x=>x.ga4?.keyEvents??'—']])+ '<p class="note">'+esc(r.note)+'</p>'+detailsJSON(r)});
 $('#measure-plan-form').onsubmit=ev=>{ev.preventDefault();run(ev.submitter,async()=>{const events=[...planCatalog.querySelectorAll('input:checked')].map(x=>x.value);const r=await api('/api/measurement/plan',{client:cid,events,days:30});if(mine===seq&&cid===current){renderPlan(r);await refreshPlans()}})};
 try{await refreshPlans()}catch(e){if(mine===seq&&cid===current)planOut.textContent='Planes no disponibles; puedes continuar usando el editor de medición.'}
 if(mine!==seq||cid!==current)return;
 let wsAuth={workspace_write:false,publish:false,test_workspace:''};
 try{wsAuth=await api('/api/measurement/workspace/authorization?client='+encodeURIComponent(cid))}catch(e){}
 if(mine!==seq||cid!==current)return;
 on('measure-inventory',ev=>run(ev.currentTarget,async()=>{
 const r=await api('/api/measurement/inventory?client='+encodeURIComponent(cid)+'&days=30');if(mine!==seq||cid!==current)return;
 result.innerHTML=AltamiraView.measurementInventory(r)
 }));
 for(const [id,path] of [['measure-audit','/api/measurement'],['measure-versions','/api/measurement/versions'],['measure-workspaces','/api/measurement/workspaces']])on(id,ev=>run(ev.currentTarget,async()=>{
 const r=await api(path,{client:cid,days:30});if(mine!==seq)return;
 if(path==='/api/measurement'){
 const events=r.data?.ga4_key_events?.rows||[];
 result.innerHTML='<h3>Acciones de conversión Ads</h3>'+rowsReadable(r.actions,[['Acción',x=>x.name],['Recurso',x=>x.resourceName],['Categoría',x=>x.category],['Estado',x=>x.status],['Primaria',x=>String(x.primaryForGoal??'—')],['Conversiones observadas',x=>x.observed?.conversions]])+'<h3>Eventos clave GA4</h3>'+rowsReadable(events,[['Evento',x=>x.eventName],['Recuento',x=>x.countingMethod]])+'<p class="note">'+esc(r.note)+'</p>'+Object.entries(r.errors||{}).map(([k,v])=>'<p class="warning">'+esc(k)+': '+esc(v)+'</p>').join('')+detailsJSON(r);
 }else result.innerHTML=rowsReadable(r.rows,[['ID',x=>x.containerVersionId||x.workspaceId],['Nombre',x=>x.name]])+(r.truncated?'<p class="muted">Lista parcial.</p>':'');
 }));
 $('#measure-ws-form').onsubmit=ev=>{ev.preventDefault();run(ev.submitter,async()=>{
 const d=await api('/api/measurement/workspace/draft',{client:cid,workspace_id:$('#measure-ws-id').value.trim(),tag_name:$('#measure-ws-tag').value.trim(),signal_event:$('#measure-ws-signal').value.trim(),ga4_event_name:$('#measure-ws-event').value.trim()});
 if(mine!==seq||cid!==current)return;
 wsDraft.innerHTML='<article class="approval-card"><div class="section-head"><strong>Borrador</strong><span class="chip">'+esc(d.status)+'</span></div>'+
 '<p>Workspace '+esc(d.workspace?.workspace_id)+' · señal '+esc(d.signal_event)+' · evento GA4 '+esc(d.ga4_event_name)+' · destino '+esc(d.destination?.id||'pendiente')+(d.destination?.source?' ('+esc(d.destination.source)+')':'')+'</p>'+
 '<h4>Se creará</h4>'+rowsReadable(d.create,[['Entidad',x=>x.entity],['Nombre',x=>x.name],['Tipo',x=>x.type],['Evento',x=>x.event_name],['Destino',x=>x.destination]])+
 '<h4>Se reutiliza</h4>'+rowsReadable(d.reuse,[['Entidad',x=>x.entity],['Nombre',x=>x.name],['ID',x=>x.id]])+
 (d.conflicts||[]).map(x=>'<p class="warning">'+esc(x)+'</p>').join('')+'<p class="note">'+esc(d.note)+'</p></article>';
 if(d.status==='DRAFT'){
 const enabled=wsAuth.workspace_write;
 wsDraft.insertAdjacentHTML('beforeend','<label class="row"><input type="checkbox" class="ws-reviewed" '+(!enabled?'disabled':'')+'> He revisado el diff, el consentimiento y el destino.</label><label>Escribe exactamente '+esc(d.confirmation)+'<input class="ws-confirm" autocomplete="off" '+(!enabled?'disabled':'')+'></label><div class="row"><button type="button" class="danger ws-create" '+(!enabled?'disabled':'')+'>Crear en workspace de prueba</button><button type="button" class="secondary ws-preview">Comprobar workspace (estático)</button></div>'+(!enabled?'<p class="muted">Edición de workspace deshabilitada (ALLOW_GTM_WORKSPACE_WRITE).</p>':''));
 const btn=wsDraft.querySelector('.ws-create'),pv=wsDraft.querySelector('.ws-preview');
 if(btn)btn.onclick=()=>run(btn,async()=>{
 const out=await api('/api/measurement/workspace/create',{client:cid,workspace_id:d.workspace.workspace_id,tag_name:d.tag_name,signal_event:d.signal_event,ga4_event_name:d.ga4_event_name,fingerprint:d.fingerprint,confirm:wsDraft.querySelector('.ws-confirm').value,reviewed:wsDraft.querySelector('.ws-reviewed').checked});
 if(mine===seq){notify('Resultado: '+out.status);wsDraft.insertAdjacentHTML('beforeend',detailsJSON(out))}
 });
 if(pv)pv.onclick=()=>run(pv,async()=>{const out=await api('/api/measurement/workspace/inspection',{client:cid,workspace_id:d.workspace.workspace_id});if(mine===seq)wsDraft.insertAdjacentHTML('beforeend',detailsJSON(out))});
 }
 });};
 on('measure-candidate',ev=>run(ev.currentTarget,async()=>{
 const r=await api('/api/measurement/candidate?client='+encodeURIComponent(cid)+'&event='+encodeURIComponent($('#measure-value').value.trim()));if(mine!==seq||cid!==current)return;
 $('#measure-candidate-out').innerHTML='<p>Estado: '+esc(r.state)+(r.observed_count!=null?' · observados '+esc(r.observed_count):'')+(r.reason?' · '+esc(r.reason):'')+'</p>'+rowsReadable(r.operations||[],[['Operación',x=>x.name],['Requisito',x=>x.requirement],['Nota',x=>x.note]])+(r.note?'<p class="note">'+esc(r.note)+'</p>':'')
 }));
 on('measure-onboarding',ev=>run(ev.currentTarget,async()=>{
 const r=await api('/api/measurement/onboarding?client='+encodeURIComponent(cid)+'&days=30');if(mine!==seq||cid!==current)return;
 result.innerHTML=measurementOnboardingView(r)
 }));
 on('measure-ads-conversions',ev=>run(ev.currentTarget,async()=>{
 const r=await api('/api/measurement/ads/conversions?client='+encodeURIComponent(cid)+'&days=30');if(mine!==seq||cid!==current)return;
 result.innerHTML=measurementAdsConversionsView(r)
 }));
 on('measure-ga4-audit',ev=>run(ev.currentTarget,async()=>{
 const r=await api('/api/measurement/ga4/audit?client='+encodeURIComponent(cid)+'&days=30');if(mine!==seq||cid!==current)return;
 result.innerHTML=measurementAuditView(r)
 }));
 const kindHints={ga4_key_event:['Nombre del evento o valor','generate_lead'],ga4_custom_dimension:['Dimensión de la lista permitida','EVENT:formulario'],ga4_ads_link:['ID de la cuenta de Ads del cliente','1234567890'],ads_ga4_conversion:['ID de conversión de Ads o evento GA4','form_submit'],gtm_publish:['ID de versión GTM','6']};
 const syncKind=()=>{const hint=kindHints[$('#measure-kind').value]||['Valor',''];const label=$('#measure-value-label');if(label&&label.firstChild)label.firstChild.textContent=hint[0];$('#measure-value').placeholder=hint[1]};
 $('#measure-kind').onchange=syncKind;syncKind();
 $('#measure-form').onsubmit=ev=>{ev.preventDefault();run(ev.submitter,async()=>{await api('/api/measurement/prepare',{client:cid,kind:$('#measure-kind').value,value:$('#measure-value').value.trim()});if(mine===seq)await measurementCards(host,cid,mine)})};
 await measurementCards(host,cid,mine)
}
async function reviewsPage(){
 const cid=current,mine=seq;content.innerHTML=title('Revisiones','Monitorización y propuestas con el servidor local encendido.')+'<div class="split"><div class="card" id="review-config"><p>Cargando programación…</p></div><div class="card" id="review-results"></div></div>';
 async function load(){
 const r=await api('/api/reviews?client='+encodeURIComponent(cid));if(mine!==seq||cid!==current)return;const s=r.schedule;
 $('#review-config').innerHTML='<form class="form" id="review-form"><label class="row"><input type="checkbox" id="review-enabled" '+(s.enabled?'checked':'')+'> Activar revisiones periódicas</label><label>Frecuencia<select id="review-interval"><option value="1">Diaria</option><option value="7">Semanal</option></select></label><label>Periodo de análisis (días)<input id="review-days" type="number" min="7" max="90" value="'+esc(s.lookback)+'"></label><label>Modo<select id="review-mode"><option value="monitor">Monitor determinista (solo lectura)</option><option value="ai">Monitor + propuestas de IA (consume créditos)</option></select></label><label class="row"><input type="checkbox" id="review-delegated" '+(s.apply_authorized?'checked':'')+'> Permitir solo delegaciones Ads específicas y vigentes</label><button class="primary">Guardar programación</button></form><p class="muted">Próxima revisión: '+esc(s.next_due||'—')+' · '+esc(r.note)+'</p><div class="row">'+button('Revisar ahora','review-now','secondary')+button('Actualizar resultados','review-reload','secondary')+'</div>';
 if(s.provider_reauthorization_required)$('#review-config').insertAdjacentHTML('afterbegin','<p class="warning">Proveedor o modelo cambiado: confirma de nuevo la programación antes de ejecutar IA.</p>');
 $('#review-interval').value=String(s.interval_days);$('#review-mode').value=s.mode;
 $('#review-form').onsubmit=ev=>{ev.preventDefault();run(ev.submitter,async()=>{const enabled=$('#review-enabled').checked,mode=$('#review-mode').value,apply_authorized=$('#review-delegated').checked&&enabled;
 if(enabled&&mode==='ai'&&!window.confirm('¿Autorizas el uso programado del proveedor de IA actualmente configurado, con posibles costes según el proveedor?'))return;
 if(apply_authorized&&!window.confirm('¿Autorizas que las revisiones programadas utilicen solo delegaciones Ads específicas, con los límites existentes?'))return;
 await api('/api/reviews/configure',{client:cid,enabled,interval_days:Number($('#review-interval').value),lookback:Number($('#review-days').value),mode,apply_authorized,confirm:enabled&&mode==='ai'?'AUTORIZO REVISION IA':'',delegated_confirm:apply_authorized?'AUTORIZO DELEGACIONES PROGRAMADAS':''});await load()})};
 on('review-now',ev=>run(ev.currentTarget,async()=>{await api('/api/reviews/run',{client:cid});notify('Revisión iniciada; actualiza resultados para seguirla.');await load()}));
 on('review-reload',ev=>run(ev.currentTarget,load));
 $('#review-results').innerHTML='<h2>Historial y alertas</h2>'+(!r.runs.length?'<p class="muted">Sin revisiones ejecutadas.</p>':r.runs.map(x=>{const mon=x.result?.monitor||{};return '<article class="approval-card"><strong>'+esc(x.started)+' · '+esc(x.status)+'</strong>'+((mon.flags||[]).map(f=>'<p class="warning">'+esc(f.level)+': '+esc(f.message)+'</p>').join(''))+(mon.pacing?'<p>Gasto del mes: '+esc(mon.pacing.spent)+' € / '+esc(mon.pacing.cap)+' €</p>':'')+((x.result?.review?.campaigns||[]).map(d=>'<p class="review-decision"><strong>'+esc(({MANTENER:'Mantener',INVESTIGAR:'Investigar',AJUSTAR:'Ajustar'})[d.decision]||d.decision)+'</strong> · '+esc(d.campaign)+'. '+esc((d.reasons||[]).join(' '))+'</p>').join(''))+(x.result?.ai?.answer?'<div class="message bot">'+esc(x.result.ai.answer)+'</div>':'')+(x.result?detailsJSON(x.result):'')+'</article>'}).join(''));
 }try{await load()}catch(e){if(mine===seq)err($('#review-config'),e)}
}
function render(){({overview,assistant,campaigns,tasks:tasksPage,drafts:()=>tasksPage('plans'),history:audit,settings:()=>{settings();strategy()},measurement:measurementPage,reviews:reviewsPage,intel,optimize:()=>tasksPage('work'),research:researchPage,autonomy}[page])()}
function setRuntime(state){boot.runtime=state;boot.write=boot.configuredWrite&&!state.frozen;refreshHeader()}
async function changeRuntime(){const btn=$('#runtime-stop');await run(btn,async()=>{const state=await api('/api/runtime');setRuntime(state);if(state.frozen){const confirmation=window.prompt('Rearmar no restaura delegaciones ni escrituras programadas. Escribe REARMAR ESCRITURAS para permitir nuevas aprobaciones.');if(confirmation!=='REARMAR ESCRITURAS')return;setRuntime(await api('/api/runtime/rearm',{epoch:state.epoch,confirm:confirmation}));notify('Rearmado. No se han restaurado autorizaciones.')}else{setRuntime(await api('/api/runtime/stop',{}));notify('Parada activa para todos los clientes. Revisa peticiones ya enviadas.')}go(page)})}
async function init(){try{boot=await api('/api/bootstrap');boot.configuredWrite=boot.write;boot.write=boot.configuredWrite&&!boot.runtime?.frozen;$('#runtime-stop').onclick=changeRuntime;current=boot.clients[0].id;$('#client').innerHTML=boot.clients.map(x=>'<option value="'+esc(x.id)+'">'+esc(x.name)+'</option>').join('');$('#client').onchange=ev=>{current=ev.target.value;go(page)};document.querySelectorAll('#nav button').forEach(b=>b.onclick=()=>go(b.dataset.page));go('assistant')}catch(e){err(content,e)}}
init();

function seoMetrics(m){
 if(!m)return 'Sin fila disponible';
 return ['Clics '+m.clicks,'Impresiones '+m.impressions,'CTR '+(100*m.ctr).toFixed(2)+'%','Posición '+Number(m.position).toFixed(1)].map(esc).join(' · ');
}
function seoScan(record){
 const r=record.result||record;
 const rows=(r.opportunities||[]), keywords=r.keywords||[], overlaps=r.overlap||[];
 const period=items=>esc((items||[]).join(' → '));
 const detail=(title,items,render)=>'<details><summary>'+esc(title)+' ('+esc(items.length)+')</summary>'+items.slice(0,100).map(render).join('')+(items.length>100?'<p class="muted">Vista de las primeras 100 filas. El asistente puede consultar todas por páginas.</p>':'')+'</details>';
 const pageRow=x=>'<div class="approval-card"><strong>'+esc(x.term?x.term+' · ':'')+esc(x.url)+'</strong><p>'+seoMetrics(x.current)+'</p><p class="muted">Anterior: '+seoMetrics(x.previous)+'</p>'+x.observations.map(y=>'<p class="note">'+esc(y)+'</p>').join('')+'</div>';
 return '<div class="approval-card"><h3>'+esc(record.status==='COMPLETE'?'Análisis SEO guardado':'Análisis SEO parcial')+'</h3><p class="muted">'+period(r.period)+' · anterior '+period(r.previous_period)+'</p><p><strong>Propiedad:</strong> '+seoMetrics(r.site?.current)+'</p><p class="muted">Anterior: '+seoMetrics(r.site?.previous)+'</p>'+
 Object.entries(r.errors||{}).map(([k,v])=>'<p class="note">'+esc(k)+': '+esc(v)+'</p>').join('')+
 '<p>Oportunidades por página: '+esc(r.opportunity_count??rows.length)+' · Términos/páginas: '+esc(r.keyword_rows??keywords.length)+' · Solapamientos: '+esc(r.overlap_count??overlaps.length)+'</p>'+
 (record.result?detail('Oportunidades',rows,pageRow)+detail('Todas las páginas observadas',r.pages||[],pageRow)+detail('Palabras clave aprobadas',keywords,pageRow)+detail('Posible solapamiento',overlaps,x=>'<div class="approval-card"><strong>'+esc(x.term)+'</strong><p>'+esc(x.note)+'</p>'+x.pages.map(y=>'<p>'+esc(y.url)+' · '+seoMetrics(y)+'</p>').join('')+'</div>'):'')+
 '<details><summary>Cobertura de las consultas</summary><pre>'+esc(JSON.stringify(r.coverage,null,2))+'</pre></details><p class="muted">'+esc(r.note||'')+'</p></div>';
}
async function workspaceSEO(cid,mine,refreshContext){
 const host=$('#workspace-seo'),valid=()=>mine===seq&&cid===current&&host?.isConnected;if(!valid())return;
 try{
  const data=await api('/api/seo/monitor?client='+encodeURIComponent(cid));if(!valid())return;
  host.innerHTML='<div class="section-head"><h2>SEO continuo</h2></div><p class="muted">Histórico de Search Console independiente de Ads y del proveedor IA. Solo lectura.</p>';
  if(!data.configured){host.innerHTML+='<p class="note">Configura la propiedad Search Console del dominio en el perfil del cliente.</p><hr>';return}
  host.innerHTML+='<details><summary>Palabras clave del estudio ('+esc(data.term_count)+')</summary><form id="seo-vocab" class="form"><label>Hasta 40 términos, uno por línea<textarea name="terms" rows="5">'+esc(data.terms.join('\n'))+'</textarea></label><p class="muted">Solo palabras del estudio autorizadas para IA. Google se consulta por coincidencia exacta de estos términos; no se guardan búsquedas libres. Quitar un término lo oculta en nuevas consultas de evidencia; no borra mensajes históricos.</p><label class="checkline"><input type="checkbox" name="reviewed" required> He revisado que no incluyen datos personales, clínicos ni secretos y autorizo su análisis por IA.</label><button type="submit" class="secondary">Guardar vocabulario</button></form></details><div class="row"><label>Periodo<select id="seo-days"><option value="7">7 días</option><option value="14">14 días</option><option value="28" selected>28 días</option></select></label>'+button('Analizar SEO','seo-scan')+'</div><div id="seo-result">'+(data.latest?seoScan(data.latest):'<p class="muted">Aún no hay análisis.</p>')+'</div>'+
  (data.history.length?'<label>Historial<select id="seo-history">'+data.history.map(x=>'<option value="'+esc(x.id)+'">'+esc(x.day)+' · '+esc(x.days)+' días · '+esc(x.status)+'</option>').join('')+'</select></label><div class="row">'+button('Ver detalle','seo-open','secondary')+button('Contrastar con IA','seo-ask','secondary')+'</div>':'')+'<hr>';
  $('#seo-vocab').onsubmit=ev=>{
   ev.preventDefault();const f=ev.currentTarget;
   run(ev.submitter,async()=>{await api('/api/seo/monitor/keywords',{client:cid,terms:f.elements.terms.value.split(/\r?\n/).map(x=>x.trim()).filter(Boolean),reviewed:f.elements.reviewed.checked});if(valid()){await workspaceSEO(cid,mine,refreshContext);await refreshContext();notify('Vocabulario guardado')}});
  };
  on('seo-scan',ev=>run(ev.currentTarget,async()=>{const r=await api('/api/seo/monitor/scan',{client:cid,days:Number($('#seo-days').value)});if(valid()){await workspaceSEO(cid,mine,refreshContext);await refreshContext();if(valid()){$('#seo-history').value=r.id;$('#seo-result').innerHTML=seoScan(r);notify('Análisis SEO guardado')}}}));
  if($('#seo-open'))on('seo-open',ev=>run(ev.currentTarget,async()=>{const r=await api('/api/seo/monitor/get?'+new URLSearchParams({client:cid,id:$('#seo-history').value}));if(valid())$('#seo-result').innerHTML=seoScan(r)}));
  if($('#seo-ask'))on('seo-ask',()=>{if(!valid())return;const p=$('#prompt');p.value='Analiza la evidencia seo_scan '+$('#seo-history').value+' con get_seo_scan. Prioriza mejoras de páginas, términos aprobados y posibles solapamientos, contrastando intención, estacionalidad, indexación y objetivos. Propón un plan SEO/SEM/CRO sin modificar la web ni inferir causalidad.';draftMessages.set(cid,p.value);p.focus()});
 }catch(e){if(valid())err(host,e)}
}

function croView(record){
 const r=record.result||record, val=v=>v===null||v===undefined?'Sin fila':esc(v);
 const paid=p=>p.ads?'<p>Search Ads · '+esc(p.ads.metrics.clicks)+' clics · '+esc(p.ads.metrics.cost)+' € · '+esc(p.ads.metrics.conversions)+' conversiones Ads</p>':'<p class="muted">Ads: sin fila disponible</p>';
 const groups=p=>'<details><summary>Configuración RSA y keywords ('+esc(p.groups.length)+' grupos asociados)</summary>'+p.groups.map(g=>'<div class="approval-card"><p>Campaña '+esc(g.campaign_id)+' ('+esc(g.campaign_status)+') · Grupo '+esc(g.group_id)+' ('+esc(g.group_status)+')</p><p>'+g.keywords.map(k=>esc(k.text)+' ('+esc(k.match)+')').join(' · ')+'</p><p>'+g.ads.map(a=>'RSA '+esc(a.ad_id)+' · '+esc(a.approval)).join(' · ')+'</p></div>').join('')+'<p class="muted">Configuración observada, no atribución del clic a una keyword o RSA.</p></details>';
 return '<div class="approval-card"><h3>'+esc(record.status==='COMPLETE'?'Análisis integrado guardado':'Análisis integrado parcial')+'</h3><p class="muted">'+esc((r.period||[]).join(' → '))+'</p><p>'+esc(r.page_count??r.pages?.length??0)+' páginas · '+esc(r.action_count??r.pages?.reduce((a,p)=>a+p.actions.length,0)??0)+' señales de revisión</p>'+
 Object.entries(r.errors||{}).map(([k,v])=>'<p class="note">'+esc(k)+': '+esc(v)+'</p>').join('')+
 (record.result?'<p class="muted">Evento específico: '+esc(r.lead_event||'No configurado')+' · Medición confirmada al capturar: '+esc(r.measurement_confirmed_at_capture?'Sí':'No')+'</p>'+
 '<h4>Resultados observados por servicio</h4>'+r.services.map(s=>'<div class="approval-card"><strong>'+esc(s.service)+'</strong><p>Ads: '+val(s.ads_clicks_observed)+' clics · '+val(s.ads_cost_observed_eur)+' € · '+val(s.ads_conversions_observed)+' conversiones ('+esc(s.ads_observed_pages)+'/'+esc(s.mapped_pages)+' páginas)</p><p>GSC: '+val(s.gsc_clicks_observed)+' clics ('+esc(s.gsc_observed_pages)+'/'+esc(s.mapped_pages)+' páginas)</p>'+Object.entries(s.ga4_channels).map(([k,m])=>'<p>'+esc(k)+': '+val(m.sessions)+' sesiones · '+esc(m.observed_pages)+'/'+esc(s.mapped_pages)+' páginas</p>').join('')+'</div>').join('')+
 '<h4>Detalle por página</h4>'+r.pages.map(p=>'<details class="approval-card"><summary>'+esc(p.service)+' · '+esc(p.url)+' · '+esc(p.actions.length)+' revisiones</summary>'+paid(p)+'<p>GSC · '+seoMetrics(p.gsc)+'</p>'+
 (p.ga4?Object.entries(p.ga4).map(([ch,m])=>'<p>GA4 '+esc(ch)+' · '+esc(m.sessions)+' sesiones · '+esc(m.engaged_sessions)+' con interacción · '+esc(m.all_key_events)+' eventos clave globales'+(m.lead_event_session_rate_pct!==null?' · '+esc(m.lead_event_session_rate_pct.toFixed(2))+'% sesiones con evento específico':' · tasa específica no disponible')+'</p>').join(''):'<p class="muted">GA4: sin fila disponible</p>')+
 p.actions.map(a=>'<p class="'+(a.priority==='critical'?'error':'note')+'">'+esc(a.message)+'</p>').join('')+groups(p)+
 (p.technical?'<details><summary>Comprobación de HTML</summary><pre>'+esc(JSON.stringify(p.technical,null,2))+'</pre></details>':'')+
 (p.ads?'<details><summary>Campañas por URL</summary><pre>'+esc(JSON.stringify(p.ads.campaigns,null,2))+'</pre></details>':'')+'</details>').join(''):'')+
 '<details><summary>Cobertura y límites</summary><pre>'+esc(JSON.stringify(r.coverage,null,2))+'</pre></details><p class="muted">'+esc(r.note||'')+'</p></div>';
}
async function workspaceCRO(cid,mine,refreshContext){
 const host=$('#workspace-cro'),valid=()=>mine===seq&&cid===current&&host?.isConnected;if(!valid())return;
 try{
  const data=await api('/api/cro?client='+encodeURIComponent(cid));if(!valid())return;
  const entry=x=>'<div class="form cro-entry"><label>Servicio<select name="service">'+data.services.map(s=>'<option value="'+esc(s)+'" '+(s===x.service?'selected':'')+'>'+esc(s)+'</option>').join('')+'</select></label><label>URL pública<input name="url" type="url" required placeholder="https://…" value="'+esc(x.url||'')+'"></label><button type="button" class="secondary cro-remove">Quitar del mapa</button></div>';
  host.innerHTML='<div class="section-head"><h2>Captación por servicio</h2></div><p class="muted">Integra Search Ads, Search Console y GA4 mediante URLs aprobadas. Solo lectura remota.</p><details '+(!data.configured?'open':'')+'><summary>Mapa de servicios y landings ('+esc(data.page_count)+')</summary><form id="cro-config" class="form"><p>Asigna cada landing pública a un servicio. Las rutas deben coincidir exactamente con las fuentes; no se fusionan hosts, parámetros ni barras finales.</p><div id="cro-entries">'+data.config.pages.map(entry).join('')+'</div><button type="button" class="secondary" id="cro-add">Añadir página</button><label class="checkline"><input type="checkbox" name="ga4" '+(data.config.ga4_domain_confirmed?'checked':'')+'> Confirmo que la propiedad GA4 corresponde exclusivamente a estas rutas del dominio (sin mezcla de otros sitios).</label><label>Evento GA4 específico de éxito (opcional)<input name="lead_event" maxlength="40" placeholder="generate_lead" value="'+esc(data.config.lead_event||'')+'"></label><p class="muted">La tasa específica solo se consulta si la medición está confirmada en el perfil; no equivale a clientes reales. Cambiar mapa o conexión oculta análisis previos del mapa anterior, sin borrarlos de SQLite.</p><label class="checkline"><input name="reviewed" type="checkbox" required> Confirmo que las URLs son públicas, no contienen información personal y corresponden a los servicios seleccionados.</label><button class="secondary" type="submit">Guardar mapa</button></form></details>'+
 (data.configured?'<div class="row"><label>Periodo<select id="cro-days"><option value="7">7 días</option><option value="14">14 días</option><option value="28" selected>28 días</option></select></label>'+button('Analizar captación','cro-scan')+'</div><label class="checkline"><input type="checkbox" id="cro-html"> Comprobar HTML de hasta 5 páginas públicas</label><div id="cro-result">'+(data.latest?croView(data.latest):'<p class="muted">Todavía no hay análisis.</p>')+'</div>':'<p class="note">Guarda al menos una URL para capturar datos.</p>')+
 (data.history.length?'<label>Historial<select id="cro-history">'+data.history.map(x=>'<option value="'+esc(x.id)+'">'+esc(x.created.slice(0,10))+' · '+esc(x.days)+' días · '+esc(x.status)+'</option>').join('')+'</select></label><div class="row">'+button('Ver detalle','cro-open','secondary')+button('Plan con IA','cro-ask','secondary')+'</div>':'')+'<hr>';
  const entries=$('#cro-entries');
  entries.onclick=ev=>{const b=ev.target.closest('.cro-remove');if(b)b.closest('.cro-entry').remove()};
  on('cro-add',()=>{if(entries.children.length>=20){notify('Máximo 20 páginas',true);return}entries.insertAdjacentHTML('beforeend',entry({}));entries.lastElementChild.querySelector('[name=url]').focus()});
  $('#cro-config').onsubmit=ev=>{
   ev.preventDefault();const f=ev.currentTarget, pages=[...entries.children].map(x=>({service:x.querySelector('[name=service]').value,url:x.querySelector('[name=url]').value.trim()}));
   run(ev.submitter,async()=>{await api('/api/cro/config',{client:cid,pages,ga4_domain_confirmed:f.elements.ga4.checked,lead_event:f.elements.lead_event.value.trim(),reviewed:f.elements.reviewed.checked});if(valid()){await workspaceCRO(cid,mine,refreshContext);await refreshContext();notify('Mapa de captación guardado')}});
  };
  if($('#cro-scan'))on('cro-scan',ev=>run(ev.currentTarget,async()=>{const r=await api('/api/cro/scan',{client:cid,days:Number($('#cro-days').value),audit_pages:$('#cro-html').checked});if(valid()){await workspaceCRO(cid,mine,refreshContext);await refreshContext();if(valid()){$('#cro-history').value=r.id;$('#cro-result').innerHTML=croView(r);notify('Análisis guardado')}}}));
  if($('#cro-open'))on('cro-open',ev=>run(ev.currentTarget,async()=>{const r=await api('/api/cro/get?'+new URLSearchParams({client:cid,id:$('#cro-history').value}));if(valid())$('#cro-result').innerHTML=croView(r)}));
  if($('#cro-ask'))on('cro-ask',()=>{if(!valid())return;const p=$('#prompt');p.value='Contrasta cro_scan '+$('#cro-history').value+' con get_cro_scan, estudios, medición y verdad comercial guardada. Prioriza por servicio: hipótesis sobre keywords, anuncios, SEO, landing y CRO; separa evidencia, incertidumbres, acciones concretas y criterios de éxito. No cambies la web ni uses la evidencia como autorización de Ads.';draftMessages.set(cid,p.value);p.focus()});
 }catch(e){if(valid())err(host,e)}
}

async function workspaceSources(cid,mine,refreshContext){
 const host=$('#workspace-sources'),valid=()=>mine===seq&&cid===current&&host?.isConnected;if(!valid())return;
 try{
  const {configured}=await api('/api/business/source?client='+encodeURIComponent(cid));if(!valid())return;
  host.innerHTML='<details><summary>Conectar resultados comerciales · Supabase</summary><p class="muted">Solo vista de cohortes agregadas, sin registros individuales. Revisa y confirma cada importación.</p>'+
  (configured?'<form id="source-form" class="form"><label>Desde<input name="start" type="date" required></label><label>Hasta<input name="end" type="date" required></label><label>Zona horaria<input name="timezone" value="Europe/Madrid" required></label><button type="submit" class="secondary">Consultar origen</button></form><div id="source-preview"></div>':'<p class="note">Configura las variables BUSINESS_SUPABASE del cliente y la vista autorizada. También puedes importar un contrato JSON mediante business_sync.py o usar CSV arriba.</p>')+'</details><hr>';
  if(!configured)return;
  const form=$('#source-form'),preview=$('#source-preview');
  form.oninput=()=>{preview.innerHTML=''};
  form.onsubmit=ev=>{ev.preventDefault();run(ev.submitter,async()=>{
   const args={client:cid,...Object.fromEntries(new FormData(form))};
   const r=await api('/api/business/source/preview',args);if(!valid())return;
   preview.innerHTML='<p>'+esc(r.counts.new)+' nuevos · '+esc(r.counts.revision)+' revisiones · '+esc(r.counts.unchanged)+' sin cambios</p><p>Días sin registro: '+esc(r.missing_days.join(', ')||'Ninguno')+'</p>'+
   '<div class="biz-preview-list">'+r.rows.map(x=>'<details><summary>'+esc(x.day)+' · '+esc(x.action)+'</summary>'+(x.previous?'<p>Anterior:</p>'+businessRowDetail(x.previous):'')+'<p>Nuevo:</p>'+businessRowDetail(x.data)+'</details>').join('')+'</div><label class="checkline"><input id="source-reviewed" type="checkbox"> Confirmo cobertura, origen, deduplicación y ausencia de datos identificativos.</label>'+button('Guardar importación','source-commit');
   on('source-commit',ev=>run(ev.currentTarget,async()=>{if(!$('#source-reviewed').checked)throw Error('Confirma los agregados.');await api('/api/business/source/commit',{...args,fingerprint:r.fingerprint,reviewed:true});if(valid()){await workspaceBusiness(cid,mine,refreshContext);await workspaceSources(cid,mine,refreshContext);await refreshContext();notify('Origen importado')}}));
  })};
 }catch(e){if(valid())err(host,e)}
}

function experimentDetail(r){
 const x=r.captures?.[0],p=r.plan;
 return '<p><strong>'+esc(p.metric==='CPA'?'Mejora CPA (%)':'Aumento absoluto de conversiones')+': '+esc(p.goal)+'</strong> · '+esc(p.start)+' → '+esc(p.end)+'</p><p>'+esc(p.hypothesis)+'</p><p class="muted">Variable: '+esc(p.variable)+' · Control '+esc(p.control_campaign)+' · Reparto control '+esc(p.split)+'% · Mínimos por brazo: '+esc(p.min_clicks)+' clics, '+esc(p.min_conversions)+' conversiones · Desfase '+esc(p.lag_days)+' días · Alerta '+esc(p.spend_alert)+' € (no limita gasto).</p>'+
 (r.binding?'<p>Experimento Ads '+esc(r.binding.native_id)+' · Tratamiento '+esc(r.binding.treatment.campaign)+'</p>':'')+
 (x?'<p><strong>'+esc(x.status)+'</strong> · '+esc(x.created)+'</p><p>'+esc(x.reason)+'</p><p>Gasto total: '+esc(x.spend_eur??'No disponible')+' € '+(x.spend_alert?'· Alerta de gasto':'')+'</p><pre>'+esc(JSON.stringify({metrics:x.metrics,interval:x.interval,p_value:x.p_value,interference:x.interference},null,2))+'</pre><p class="muted">'+esc(x.note)+'</p>':'<p class="muted">Sin captura nativa.</p>');
}
async function workspaceExperiments(cid,mine,refreshContext){
 const host=$('#workspace-experiments'),valid=()=>mine===seq&&cid===current&&host?.isConnected;if(!valid())return;
 try{
  const {items}=await api('/api/experiments?client='+encodeURIComponent(cid));if(!valid())return;
  host.innerHTML='<details><summary>Experimentos controlados ('+items.length+')</summary><p class="muted">Registra antes del inicio. Vincula un experimento Search personalizado existente; protege ambos brazos de automatizaciones y recoge resultados nativos. No crea, promociona ni detiene experimentos en Ads.</p><details><summary>Registrar hipótesis</summary><form id="exp-form" class="form"><label>Título<input name="title" maxlength="120" required></label><label>Hipótesis<textarea name="hypothesis" maxlength="500" required></textarea></label><label>Única variable<input name="variable" maxlength="500" required></label><label>ID campaña control<input name="control_campaign" pattern="[0-9]+" required></label><label>Métrica<select name="metric"><option value="CPA">CPA</option><option value="CONVERSIONS">Conversiones absolutas (reparto 50/50)</option></select></label><label>Mejora mínima (porcentaje CPA o número de conversiones)<input name="goal" type="number" step="any" min=".01" required></label><label>Inicio<input name="start" type="date" required></label><label>Fin (14, 28 o 42 días inclusive)<input name="end" type="date" required></label>'+
  [['min_clicks','Clics mínimos por brazo',100],['min_conversions','Conversiones mínimas por brazo',20],['split','Reparto control %',50],['lag_days','Desfase días',7],['spend_alert','Alerta de gasto EUR','']].map(([n,l,v])=>'<label>'+esc(l)+'<input name="'+n+'" type="number" step="1" value="'+v+'" required></label>').join('')+
  '<label class="checkline"><input name="reviewed" type="checkbox" required> Confirmo hipótesis, variable única, muestra y ausencia de datos personales.</label><button class="primary" type="submit">Guardar protocolo</button></form></details>'+
  items.map(r=>'<details class="approval-card" data-exp="'+esc(r.id)+'"><summary>'+esc(r.plan.title)+' · '+esc(r.status)+'</summary><div class="exp-result">'+experimentDetail(r)+'</div><button class="secondary exp-detail">Ver capturas</button> <button class="secondary exp-ask">Contrastar con IA</button>'+
  (r.status==='PROPOSED'?'<button class="secondary exp-register">Revisar y registrar protocolo</button>':r.status==='DRAFT'?'<form class="form exp-bind"><label>ID experimento nativo<input name="native_id" pattern="[0-9]+" required></label><label class="checkline"><input name="reviewed" type="checkbox" required> Confirmo vinculación local al protocolo (solo lectura en Ads).</label><button type="submit" class="secondary">Vincular</button></form>':r.status==='BOUND'?'<button class="secondary exp-capture">Actualizar informe</button>':'')+
  (r.status!=='ARCHIVED'?'<button class="secondary exp-archive">Archivar y liberar protección local</button>':'')+'</details>').join('')+'</details><hr>';
  const refresh=async()=>{if(valid()){await workspaceExperiments(cid,mine,refreshContext);await refreshContext();notify('Experimento guardado')}};
  $('#exp-form').onsubmit=ev=>{ev.preventDefault();run(ev.submitter,async()=>{const f=ev.target,p=Object.fromEntries(new FormData(f));p.reviewed=f.elements.reviewed.checked;await api('/api/experiments/prepare',{...p,client:cid});await refresh()})};
  host.querySelectorAll('[data-exp]').forEach(card=>{const id=card.dataset.exp,find=s=>card.querySelector(s);
   find('.exp-detail').onclick=ev=>run(ev.currentTarget,async()=>{const r=await api('/api/experiments/get?'+new URLSearchParams({client:cid,id}));if(valid())find('.exp-result').innerHTML=experimentDetail(r)});
   find('.exp-ask').onclick=()=>{if(!valid())return;const p=$('#prompt');p.value='Revisa el experimento '+id+' mediante get_experiment. Contrasta hipótesis, muestra, intervalo, calidad comercial y cambios externos. Propón un siguiente paso sin mutaciones.';draftMessages.set(cid,p.value);p.focus()};
   if(find('.exp-register'))find('.exp-register').onclick=ev=>{if(!window.confirm('Confirma el protocolo y la protección local de la campaña. ¿Registrar?'))return;run(ev.currentTarget,async()=>{await api('/api/experiments/register',{client:cid,id,confirm:id});await refresh()})};
   if(find('.exp-bind'))find('.exp-bind').onsubmit=ev=>{ev.preventDefault();run(ev.submitter,async()=>{const n=ev.target.elements.native_id.value;await api('/api/experiments/bind',{client:cid,id,native_id:n,confirm:id+':'+n});await refresh()})};
   if(find('.exp-capture'))find('.exp-capture').onclick=ev=>run(ev.currentTarget,async()=>{const r=await api('/api/experiments/capture',{client:cid,id});if(valid())find('.exp-result').innerHTML=experimentDetail(r)});
   if(find('.exp-archive'))find('.exp-archive').onclick=ev=>{if(!window.confirm('Esto libera la protección LOCAL. No detiene el experimento en Google Ads. ¿Continuar?'))return;run(ev.currentTarget,async()=>{await api('/api/experiments/archive',{client:cid,id,confirm:id});await refresh()})};
  });
 }catch(e){if(valid())err(host,e)}
}
async function workspaceKnowledge(cid,mine,refreshContext){
 const host=$('#workspace-knowledge'),valid=()=>mine===seq&&cid===current&&host?.isConnected;if(!valid())return;
 try{
  const {items}=await api('/api/knowledge?client='+encodeURIComponent(cid));if(!valid())return;
  host.innerHTML='<details><summary>Conocimiento oficial ('+items.length+' fuentes)</summary><p class="muted">Catálogo común; las comprobaciones detectan diferencias de huella, no interpretan automáticamente la documentación ni alteran reglas de ejecución.</p>'+
   items.map(r=>'<details class="approval-card" data-knowledge="'+esc(r.id)+'"><summary>'+esc(r.id)+' · '+esc(r.status)+'</summary><p><a href="'+esc(r.url)+'" target="_blank" rel="noopener noreferrer">Abrir documentación oficial</a></p><p>Versión '+esc(r.approved.version)+' · Revisada '+esc(r.approved.reviewed)+'</p><p>'+esc(r.approved.summary)+'</p><p>Última comprobación: '+esc(r.check?.checked||'Pendiente')+'</p><button class="secondary knowledge-check">Comprobar fuente</button>'+
   (r.status==='NEEDS_REVIEW'?'<form class="form knowledge-approve"><label>Resumen revisado<textarea name="summary" maxlength="2000" required>'+esc(r.approved.summary)+'</textarea></label><p class="muted">Huella '+esc(r.check.digest)+'</p><label class="checkline"><input name="reviewed" type="checkbox" required> He leído la fuente oficial y confirmo este resumen para esta huella.</label><button type="submit" class="secondary">Guardar nueva versión</button></form>':'')+'</details>').join('')+'</details><hr>';
  const refresh=async()=>{if(valid()){await workspaceKnowledge(cid,mine,refreshContext);await refreshContext()}};
  host.querySelectorAll('[data-knowledge]').forEach(card=>{const id=card.dataset.knowledge,r=items.find(x=>x.id===id);
   card.querySelector('.knowledge-check').onclick=ev=>run(ev.currentTarget,async()=>{await api('/api/knowledge/check',{client:cid,id});await refresh()});
   const form=card.querySelector('.knowledge-approve');if(form)form.onsubmit=ev=>{ev.preventDefault();run(ev.submitter,async()=>{await api('/api/knowledge/approve',{client:cid,id,digest:r.check.digest,summary:form.elements.summary.value,reviewed:form.elements.reviewed.checked});await refresh()})};
  });
 }catch(e){if(valid())err(host,e)}
}
