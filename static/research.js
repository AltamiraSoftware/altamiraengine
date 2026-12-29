'use strict';
// Research library: immutable originals, versions, coverage and contradictions.
// Nothing here reaches the AI until the operator allows one reviewed version.
const entityNames={keyword:['palabra clave','palabras clave'],phase:['fase','fases'],task:['tarea pendiente','tareas pendientes'],competitor:['competidor','competidores'],serp:['SERP','SERP'],page:['página','páginas'],ad:['anuncio observado','anuncios observados'],cluster:['grupo temático','grupos temáticos'],source:['fuente','fuentes'],decision:['decisión','decisiones'],hypothesis:['hipótesis','hipótesis'],observation:['observación','observaciones'],conflict:['conflicto declarado','conflictos declarados'],section:['apartado','apartados']};
const coverageNames={complete:['Interpretado entero','good'],partial:['Con partes sin interpretar','wait'],truncated:['Índice incompleto','wait'],not_indexed:['Solo original','wait']};
const contextNames={obtained_at:'fecha de los datos',date:'fecha',fecha:'fecha',device:'dispositivo',country:'país',database:'base de datos',market:'mercado',language:'idioma',location:'ubicación',currency:'moneda'};
const entityCount=counts=>Object.entries(counts||{}).map(([k,n])=>n+' '+(entityNames[k]?.[n===1?0:1]||k)).join(' · ')||'Sin elementos reconocidos';
const dataAge=v=>v.obtained_at?'Datos del '+AltamiraView.when(v.obtained_at)+(v.age_days>90?' · hace '+v.age_days+' días':''):'Sin fecha de los datos';
const phaseList=phases=>phases.length?'<table><thead><tr><th scope="col">Fase</th><th scope="col">Estado en el estudio</th></tr></thead><tbody>'+phases.map(p=>'<tr><td>'+esc(p.phase)+'</td><td>'+esc(p.status??'Sin estado')+'</td></tr>').join('')+'</tbody></table>':'';
const pointerList=(title,items,total)=>total?'<details><summary>'+esc(title)+' ('+esc(total)+')</summary><ul>'+items.map(p=>'<li><code>'+esc(p)+'</code></li>').join('')+(total>items.length?'<li>y '+esc(total-items.length)+' más</li>':'')+'</ul></details>':'';
function fileBase64(file){
 return new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(String(reader.result).split(',')[1]||'');reader.onerror=()=>reject(Error('No se pudo leer el archivo.'));reader.readAsDataURL(file)});
}
function conflictRow(x,i,artifact){
 const why=x.context_differs.length?'Distinto contexto: '+x.context_differs.map(k=>contextNames[k]||k).join(', '):'Mismo contexto declarado';
 return '<details class="approval-card library-conflict"><summary>'+esc(x.label)+' · '+esc(x.field)+' <small>'+esc(x.observations.map(o=>o.value).join(' / '))+'</small> '+(x.resolution?'<span class="chip good">Decidido</span>':'<span class="chip wait">Sin decidir</span>')+'</summary><p class="muted">'+esc(why)+'</p>'+
  '<div class="tablewrap"><table><thead><tr><th scope="col">Versión</th><th scope="col">Valor</th><th scope="col">Contexto</th><th scope="col">Apartado</th></tr></thead><tbody>'+x.observations.map(o=>'<tr><td>'+esc(o.version)+'</td><td>'+esc(o.value)+'</td><td>'+esc(Object.entries(o.context).map(([k,v])=>(contextNames[k]||k)+': '+v).join(', ')||'—')+'</td><td><code>'+esc(o.source_pointer)+'</code></td></tr>').join('')+'</tbody></table></div>'+
  (x.resolution?'<p><strong>Decisión:</strong> '+esc(x.resolution.decision)+(x.resolution.chosen_version?' (versión '+esc(x.resolution.chosen_version)+')':'')+'</p>':'')+
  (artifact?'<form class="form library-resolve" data-i="'+i+'"><label>Versión que usarás<select name="chosen"><option value="">Ninguna en particular</option>'+[...new Set(x.observations.map(o=>o.version))].map(v=>'<option>'+esc(v)+'</option>').join('')+'</select></label><label>Motivo<input name="decision" required minlength="3" maxlength="1000"></label><button type="submit" class="secondary">Registrar decisión</button></form>':'')+'</details>';
}
function libraryPreview(p,name){
 const pick=p.target?'<label>Guardar como<select name="target"><option value="'+esc(p.target.id)+'">Versión '+esc(p.target.version+1)+' de «'+esc(p.target.title)+'»</option><option value="new">Investigación aparte</option></select></label>':'';
 return '<div class="approval-card library-preview"><h3>'+esc(p.filename)+'</h3><p>'+esc(p.indexed?entityCount(p.entities):'El original se conserva, pero no se puede leer su texto en este equipo.')+'</p>'+
  '<p class="muted">'+esc(Math.max(1,Math.round(p.size/1024)))+' KB · '+esc(p.provider||'Proveedor no declarado')+' · huella <code>'+esc(p.sha256.slice(0,12))+'</code></p>'+
  (p.identity==='NOT_DECLARED'?'<p class="warning">El archivo no declara a qué negocio pertenece. Comprueba que es de '+esc(name)+'.</p>':'')+
  p.warnings.map(w=>'<p class="warning">'+esc(w)+'</p>').join('')+
  (p.index_truncated?'<p class="warning">El archivo supera el límite del índice. El original se guarda entero, pero la búsqueda no lo cubre todo.</p>':'')+
  phaseList(p.phases)+pointerList('Partes sin interpretar, conservadas en el original',p.uninterpreted,p.uninterpreted_count)+
  pointerList('Fragmentos reservados a este equipo: posibles datos personales o búsquedas reales',p.restricted,p.restricted_count)+pointerList('Referencias a fuentes que no aparecen en el archivo',p.broken_references,p.broken_references.length)+
  (p.duplicates?'<p class="muted">'+esc(p.duplicates)+' elementos repetidos; se conservan todos.</p>':'')+
  (p.changes?'<p>Frente a la versión '+esc(p.target.version)+': '+esc(p.changes.added)+' nuevos, '+esc(p.changes.missing)+' que ya no aparecen y '+esc(p.changes.conflict_count)+' valores distintos. La versión anterior se conserva.</p>'+p.changes.conflicts.map(x=>conflictRow(x)).join(''):'')+
  (p.duplicate_of?'<p class="note">Este archivo ya está guardado como versión '+esc(p.duplicate_of.version)+' de «'+esc(p.duplicate_of.title)+'». No se creará otra copia.</p><button type="button" class="secondary library-cancel">Cerrar</button></div>':
  '<form class="form library-save">'+pick+'<label>Título<input name="title" maxlength="120" required value="'+esc(p.title)+'"></label><label>Fecha en que se obtuvieron los datos<input type="date" name="obtained" value="'+esc(p.obtained_at||'')+'"><small>Déjala vacía si no la conoces.</small></label>'+
  (p.study_rows?'<label>Contraste con Google Ads<select name="study"><option value="">No cambiar el estudio actual</option><option value="append">Añadir sus '+esc(p.study_rows)+' palabras clave</option><option value="replace">Sustituir el estudio por estas '+esc(p.study_rows)+'</option></select></label>':'')+
  '<label class="checkline"><input type="checkbox" name="reviewed" required> He revisado que es de '+esc(name)+' y que no contiene datos personales, clínicos ni claves.</label><label class="checkline"><input type="checkbox" name="shared"> Permitir que la IA configurada lea esta versión</label><div class="row"><button type="submit" class="primary">Guardar investigación</button><button type="button" class="secondary library-cancel">Descartar</button></div></form></div>');
}
function libraryItem(a,i,dataset){
 const used=v=>(dataset?.sources||[]).some(s=>s.artifact_id===a.artifact_id&&s.version===v);
 const v=a.versions[0],[label,tone]=coverageNames[v.coverage.state]||[v.coverage.state,''];
 return '<details class="approval-card library-item" data-i="'+i+'"><summary>'+esc(a.title)+' <small>versión '+esc(v.version)+' · '+esc(dataAge(v))+'</small> <span class="chip'+(a.versions.some(x=>x.shared)?' good':'')+'">'+(v.shared?'IA habilitada':a.versions.some(x=>x.shared)?'IA: versión '+esc(a.versions.find(x=>x.shared).version):'Solo local')+'</span></summary>'+
  '<p>'+esc(entityCount(v.coverage.entities))+'</p><p><span class="chip '+tone+'">'+esc(label)+'</span></p>'+phaseList(v.phases)+pointerList('Partes sin interpretar',v.coverage.uninterpreted,v.coverage.uninterpreted_count)+
  '<div class="tablewrap"><table><thead><tr><th scope="col">Versión</th><th scope="col">Archivo</th><th scope="col">Datos</th><th scope="col">Importada</th><th scope="col">Acciones</th></tr></thead><tbody>'+a.versions.map(x=>'<tr><td>'+esc(x.version)+'</td><td>'+esc(x.filename)+'</td><td>'+esc(x.obtained_at?AltamiraView.when(x.obtained_at):'—')+'</td><td>'+esc(AltamiraView.when(x.imported_at))+'</td><td><button type="button" class="secondary library-open" data-v="'+esc(x.version)+'">Leer</button> <button type="button" class="secondary library-download" data-v="'+esc(x.version)+'">Descargar original</button> '+(used(x.version)?'<span class="chip good">En el contraste</span> ':'<button type="button" class="secondary library-activate" data-v="'+esc(x.version)+'">Usar en el contraste</button> ')+(x.shared?'':'<button type="button" class="secondary library-share" data-v="'+esc(x.version)+'">Permitir IA</button>')+'</td></tr>').join('')+'</tbody></table></div>'+
  '<div class="row"><button type="button" class="secondary library-conflicts">Ver contradicciones</button>'+(a.versions.some(x=>x.shared)?'<button type="button" class="secondary library-withdraw">Retirar acceso IA</button><button type="button" class="secondary library-ask">Consultar en el chat</button>':'')+'</div><div class="library-detail" aria-live="polite"></div></details>';
}
function libraryResults(r){
 if(!r.items.length)return '<p class="muted">Sin coincidencias en la última versión de cada investigación.</p>';
 return '<p class="muted">'+esc(r.total)+' resultados. Estimaciones y observaciones de su fecha, no datos en vivo.</p><div class="tablewrap"><table><thead><tr><th scope="col">Elemento</th><th scope="col">Tipo</th><th scope="col">Datos</th><th scope="col">Procedencia</th></tr></thead><tbody>'+r.items.map(x=>'<tr><td class="wide"><strong>'+esc(x.label)+'</strong>'+(x.observed_in?'<br><small>De '+esc(entityNames[x.observed_in.kind][0])+' «'+esc(x.observed_in.label)+'», no del cliente</small>':'')+(x.phase?'<br><small>Fase '+esc(x.phase)+'</small>':'')+(x.other_observations||[]).map(o=>'<br><small class="library-differs">'+esc(o.field)+': '+esc(o.observations.map(z=>z.value+' (v'+z.version+')').join(' / '))+'</small>').join('')+'</td><td>'+esc(entityNames[x.kind]?.[0]||x.kind)+'</td><td class="wide">'+esc(Object.entries(x.data).filter(([,v])=>v===null||typeof v!=='object').slice(0,8).map(([k,v])=>k+': '+(v??'desconocido')).join(' · '))+'</td><td>'+esc(x.reference.title)+' v'+esc(x.reference.version)+'<br><small>'+esc(x.reference.obtained_at?AltamiraView.when(x.reference.obtained_at):'Sin fecha')+' · <code>'+esc(x.reference.source_pointer)+'</code></small></td></tr>').join('')+'</tbody></table></div>'+(r.next_cursor!==null?'<button type="button" class="secondary library-more">Más resultados</button>':'');
}
// The comparison always names the archived version behind its rows.
function renderSnapshot(host,snapshot){
 const {input:d,findings}=snapshot;
 const states={ACTIVE:'Activa',PAUSED:'Pausada',MIXED:'Colocaciones mixtas',UNKNOWN:'Estado sin confirmar',NOT_BOUGHT:'Sin compra observada'};
 const rules={HISTORICO:'Evidencia histórica',NEGATIVA:'Revisar negativa en la misma ubicación',SIN_CONVERSIONES:'Revisar medición y gasto · ≥ '+d.min_clicks+' clics, 0 conversiones',DEMANDA:'Priorizar demanda · intención comercial, volumen y clic orgánico o conversión Ads',ABSTENER:'Falta evidencia'};
 const detail=x=>'<pre>'+esc(JSON.stringify(x,null,2))+'</pre>';
 host.innerHTML='<section class="card"><h2>Evidencia SEM · '+esc(d.version)+'</h2>'+datasetLine(d.study)+
  '<p>'+esc(d.captured)+' · '+esc(d.market||'Mercado sin indicar')+' · '+esc(snapshot.id)+'</p><p>Ads: '+(d.ads.complete?'lectura completa':'parcial')+' · Search Console: '+esc(d.gsc.status)+' · GA4: '+esc(d.ga4.status)+' · Solicitudes: '+esc(d.business.status)+'</p>'+
  '<p>GA4 corresponde a la landing y al canal; las solicitudes, a la cuenta. No se asignan a una keyword. Los periodos pueden diferir.</p>'+
  '<details><summary>Fuentes, periodos y cobertura</summary>'+detail({Ads:d.ads,GSC:d.gsc,GA4:d.ga4,solicitudes:d.business})+'</details>'+
  '<label>Buscar consulta, servicio o landing<input type="search"></label><div class="sem-list"></div></section>';
 const input=host.querySelector('input'),list=host.querySelector('.sem-list');
 function draw(){
  const filtered=findings.filter(x=>[x.keyword,x.landing,d.terms[x.key].probable_service].join(' ').toLowerCase().includes(input.value.toLowerCase()));
  list.innerHTML='<p>'+filtered.length+' resultados · se muestran hasta 100</p>'+filtered.slice(0,100).map(x=>{
   const row=d.terms[x.key],landing=x.landing;
   return '<details class="approval-card"><summary>'+esc(x.keyword)+(states[x.state]?' · '+states[x.state]:'')+' · '+esc(rules[x.rule])+'</summary><p>'+esc(x.reason||x.match)+' · Clics Ads: '+esc(x.clicks??'sin dato')+' · Conversiones: '+esc(x.conversions??'sin dato')+'</p><p>Servicio probable: '+esc(row.probable_service||'ambiguo o desconocido')+' · '+esc(landing||'sin landing única')+'</p>'+detail({estimación:row.estimate,originales:row.originals,compradas:row.bought,términos:row.search_terms,negativas:row.negatives,orgánicas:row.organic,GA4_landing:landing?d.ga4.by_landing?.[landing]??null:null})+'</details>';
  }).join('');
 }
 input.oninput=draw;draw();
}

function datasetLine(d){
 if(!d||d.state==='ABSENT')return '<p class="muted">El contraste con Google Ads no tiene ningún estudio activo.</p>';
 const names=(d.sources||[]).map(s=>s.artifact_id?'«'+s.title+'» versión '+s.version+' ('+(s.obtained_at?'datos del '+AltamiraView.when(s.obtained_at):'sin fecha de datos')+', '+s.rows+' filas)'+(s.newer_version?' · hay una versión '+s.newer_version:''):s.rows+' filas sin versión vinculada');
 return '<p class="'+(d.state==='LINKED'?'dataset-line':'warning dataset-line')+'"><strong>Contraste con Google Ads:</strong> '+esc(names.join(' + '))+(d.note?(names.length?'. ':'')+esc(d.note):'')+'</p>';
}
async function researchLibrary(host,cid,mine){
 const valid=()=>mine===seq&&cid===current&&host.isConnected,name=c().name,q=s=>host.querySelector(s);
 const link=(path,args)=>'/api/research/archive'+path+'?'+new URLSearchParams({client:cid,...args});
 let items,dataset;
 try{({items,dataset}=await api(link('',{})))}catch(e){if(valid())err(host,e);return}
 if(!valid())return;
 host.innerHTML='<h2>Biblioteca de investigación</h2><p class="muted">Guarda el archivo completo tal como llega: JSON maestro, CSV, TSV, Markdown, TXT, DOCX o PDF. Cada actualización es una versión nueva y las anteriores no se pierden.</p><div class="row section"><input type="file" class="library-file" aria-label="Archivo de investigación" accept=".json,.csv,.tsv,.md,.txt,.pdf,.docx"><button type="button" class="primary library-review">Revisar archivo</button></div><div class="library-draft" aria-live="polite"></div>'+datasetLine(dataset)+
  (items.length?'<form class="row section library-search"><label>Buscar<input name="q" maxlength="200" placeholder="Palabra clave, competidor, fase…"></label><label>Tipo<select name="kind"><option value="">Todos</option>'+Object.entries(entityNames).map(([k,v])=>'<option value="'+k+'">'+esc(v[1][0].toUpperCase()+v[1].slice(1))+'</option>').join('')+'</select></label><button type="submit" class="secondary">Buscar</button></form><div class="library-results" aria-live="polite"></div><div class="section">'+items.map((a,i)=>libraryItem(a,i,dataset)).join('')+'</div>':'<p class="empty">Aún no hay investigaciones guardadas de '+esc(name)+'.</p>');
 let picked=null;
 async function review(extra={}){
  const body={client:cid,filename:picked.name,data:picked.data,...extra},p=await api('/api/research/archive/preview',body);if(!valid())return;
  q('.library-draft').innerHTML=libraryPreview(p,name);
  q('.library-cancel').onclick=()=>{q('.library-draft').innerHTML='';picked=null};
  const f=q('.library-save');if(!f)return;const el=f.elements;
  if(el.target){el.target.value=extra.artifact_id||p.target.id;el.target.onchange=()=>run(el.target,()=>review({artifact_id:el.target.value}))}
  else if(extra.artifact_id==='new')body.artifact_id='new';
  f.onsubmit=ev=>{ev.preventDefault();run(ev.submitter,async()=>{
   // Title or date edits change what is saved, so the server previews again.
   const final={...body,title:el.title.value,...(el.obtained.value?{obtained_at:el.obtained.value}:{}),...(el.target?{artifact_id:el.target.value}:{})};
   const again=await api('/api/research/archive/preview',final);if(!valid())return;
   const saved=await api('/api/research/archive/commit',{...final,fingerprint:again.fingerprint,reviewed:el.reviewed.checked,shared:el.shared.checked,...(el.study?.value?{study:el.study.value}:{})});if(!valid())return;
   notify(saved.study_error?'Investigación guardada, pero el contraste no se actualizó: '+saved.study_error:'Investigación guardada · versión '+saved.version+(saved.study_rows?' · '+saved.study_rows+' palabras en el contraste':''),Boolean(saved.study_error));
   await researchLibrary(host,cid,mine);
  })};
 }
 q('.library-review').onclick=ev=>run(ev.currentTarget,async()=>{
  const file=q('.library-file').files[0];if(!file)throw Error('Selecciona un archivo.');
  if(file.size>studyMaxChars())throw Error('Archivo demasiado grande. Máximo '+Math.round(studyMaxChars()/1048576)+' MB.');
  picked={name:file.name,data:await fileBase64(file)};if(valid())await review();
 });
 const form=q('.library-search');
 if(form)form.onsubmit=ev=>{ev.preventDefault();const search=async offset=>{const el=form.elements,r=await api(link('/search',{q:el.q.value,offset,...(el.kind.value?{kind:el.kind.value}:{})}));if(!valid())return;q('.library-results').innerHTML=libraryResults(r);const more=q('.library-more');if(more)more.onclick=()=>run(more,()=>search(r.next_cursor))};run(ev.submitter,()=>search(0))};
 host.querySelectorAll('.library-item').forEach(card=>{
  const a=items[Number(card.dataset.i)],id=a.artifact_id,detail=card.querySelector('.library-detail'),each=(s,fn)=>card.querySelectorAll(s).forEach(b=>b.onclick=()=>run(b,()=>fn(Number(b.dataset.v),b)));
  async function open(version,pointer='',offset=0){
   const r=await api(link('/section',{id,version,pointer,offset}));if(!valid())return;
   const parent=pointer.replace(/\/[^/]*$/,''),entries=r.value!==null&&typeof r.value==='object'?Object.entries(r.value):null;
   const child=(k,v)=>v?.pointer!==undefined&&v.type?v.pointer:pointer+'/'+String(Array.isArray(r.value)?Number(k)+offset:k).replace(/~/g,'~0').replace(/\//g,'~1');
   detail.innerHTML='<h4>Versión '+esc(version)+' · '+(pointer?'<code>'+esc(pointer)+'</code>':'Contenido')+'</h4>'+(entries?'<dl>'+entries.map(([k,v])=>'<dt>'+esc(Array.isArray(r.value)?Number(k)+offset+1:k)+'</dt><dd>'+(v!==null&&typeof v==='object'?'<button type="button" class="secondary library-into" data-p="'+esc(child(k,v))+'">'+esc(v.type&&v.pointer!==undefined?'Abrir · '+v.items+' elementos':JSON.stringify(v).slice(0,160))+'</button>':esc(v??'desconocido (null)'))+'</dd>').join('')+'</dl>':'<pre>'+esc(r.value)+'</pre>')+'<div class="row">'+(pointer?'<button type="button" class="secondary library-up">Subir un nivel</button>':'')+(offset?'<button type="button" class="secondary library-first">Volver al principio</button>':'')+(r.next_cursor!==null?'<button type="button" class="secondary library-next">Siguiente</button>':'')+'</div>';
   detail.querySelectorAll('.library-into').forEach(b=>b.onclick=()=>run(b,()=>open(version,b.dataset.p)));
   for(const [s,args] of [['.library-up',[version,parent]],['.library-first',[version,pointer]],['.library-next',[version,pointer,r.next_cursor]]]){const b=detail.querySelector(s);if(b)b.onclick=()=>run(b,()=>open(...args))}
  }
  each('.library-open',v=>open(v));
  each('.library-download',async v=>{const r=await api(link('/original',{id,version:v}));if(!valid())return;const bytes=Uint8Array.from(atob(r.data),x=>x.charCodeAt(0)),url=URL.createObjectURL(new Blob([bytes])),el=document.createElement('a');el.href=url;el.download=r.filename;el.click();setTimeout(()=>URL.revokeObjectURL(url),1000)});
  each('.library-activate',async v=>{if(!window.confirm('¿Sustituir el estudio que se compara con Google Ads por la versión '+v+' de «'+a.title+'»?'))return;const r=await api('/api/research/archive/activate',{client:cid,id,version:v,study:'replace'});if(valid()){notify('Contraste vinculado a la versión '+v+' · '+r.rows+' filas'+(r.withheld_rows?' · '+r.withheld_rows+' reservadas':''));await researchLibrary(host,cid,mine)}});
  each('.library-share',async v=>{if(!window.confirm('¿Confirmas que la versión '+v+' no contiene datos personales, clínicos ni claves y permites que la IA configurada la lea? Los fragmentos reservados seguirán solo en este equipo.'))return;await api('/api/research/archive/share',{client:cid,id,version:v,shared:true,reviewed:true});if(valid())await researchLibrary(host,cid,mine)});
  each('.library-withdraw',async()=>{await api('/api/research/archive/share',{client:cid,id,shared:false});if(valid())await researchLibrary(host,cid,mine)});
  each('.library-ask',async()=>{draftMessages.set(cid,'Consulta la investigación archivada «'+a.title+'» (ID '+id+'). Resume sus fases, tareas pendientes y contradicciones, y contrástala con el contexto real del cliente. No prepares cambios.');go('assistant')});
  const showConflicts=r=>{detail.innerHTML='<h4>Contradicciones</h4>'+(r.total?'<p class="muted">'+esc(r.unresolved)+' sin decidir de '+esc(r.total)+'. Decidir no borra ninguna observación.</p>'+r.items.map((x,i)=>conflictRow(x,i,id)).join(''):'<p class="muted">No hay valores distintos para un mismo dato.</p>');
   detail.querySelectorAll('.library-resolve').forEach(f=>f.onsubmit=ev=>{ev.preventDefault();run(ev.submitter,async()=>{const x=r.items[Number(f.dataset.i)],out=await api('/api/research/archive/resolve',{client:cid,artifact_id:id,kind:x.kind,ekey:x.ekey,field:x.field,chosen_version:f.elements.chosen.value?Number(f.elements.chosen.value):null,decision:f.elements.decision.value});if(valid()){notify('Decisión registrada');showConflicts(out)}})})};
  each('.library-conflicts',async()=>{const r=await api(link('/conflicts',{id}));if(valid())showConflicts(r)});
 });
}
