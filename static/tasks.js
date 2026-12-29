'use strict';
// Shared task creation and list views. All writes still use existing guarded APIs.
const taskActions={pause_campaign:'Pausar campaña',enable_campaign:'Activar campaña',disable_partners:'Desactivar redes adicionales',reduce_budget:'Reducir presupuesto',increase_budget:'Aumentar presupuesto',change_bidding:'Cambiar puja',pause_keyword:'Pausar palabra clave',add_negative:'Añadir negativa',add_keyword:'Añadir palabra clave',add_rsa:'Añadir anuncio RSA pausado',pause_ad:'Pausar anuncio',create_ad_group:'Crear grupo pausado',pause_ad_group:'Pausar grupo',enable_ad_group:'Habilitar grupo',enable_keyword:'Habilitar palabra clave',enable_ad:'Habilitar RSA',set_group_cpc:'Ajustar CPC de grupo',set_keyword_cpc:'Ajustar CPC de keyword',set_manual_cpc:'Cambiar a CPC manual (campaña pausada)',add_group_negative:'Añadir negativa de grupo',edit_rsa:'Editar RSA existente',create_asset_link:'Crear extensión pausada',link_asset:'Vincular extensión existente (pausada)',pause_asset_link:'Pausar vínculo de extensión',enable_asset_link:'Habilitar vínculo de extensión',set_geo_presence:'Ubicación: solo presencia',add_location:'Añadir ubicación autorizada',exclude_location:'Excluir ubicación',pause_location:'Pausar ubicación positiva',enable_location:'Habilitar ubicación positiva',set_search_partners:'Configurar socios de búsqueda',add_schedule_windows:'Añadir programación horaria',pause_schedule_window:'Pausar franja horaria',enable_schedule_window:'Habilitar franja horaria',set_criterion_bid:'Ajustar multiplicador de puja',set_campaign_lead_goals:'Configurar objetivos de lead por campaña'};
const formLines=value=>String(value||'').split('\n').map(s=>s.trim()).filter(Boolean);
function field(label,name,value='',extra=''){
 return '<label>'+esc(label)+'<input name="'+name+'" value="'+esc(value)+'" '+extra+'></label>';
}
function multiline(label,name,value='',extra=''){
 return '<label>'+esc(label)+'<textarea name="'+name+'" '+extra+'>'+esc(value)+'</textarea></label>';
}
function groupFields(g={}){
 return '<fieldset class="task-group"><legend>Grupo de anuncios</legend>'+field('Nombre del grupo','group_name',g.name||'','required maxlength="100"')+field('Landing específica (opcional)','group_landing',g.landing||'','type="url"')+multiline('Palabras clave, una por línea','keywords',(g.keywords||[]).map(k=>k.text).join('\n'),'required')+'<label>Concordancia<select name="match"><option value="PHRASE">De frase</option><option value="EXACT">Exacta</option></select></label>'+multiline('Titulares, uno por línea (3–15; máximo 30 caracteres cada uno)','headlines',(g.headlines||[]).join('\n'),'required')+multiline('Descripciones, una por línea (2–4; máximo 90 caracteres cada una)','descriptions',(g.descriptions||[]).join('\n'),'required')+'<button type="button" class="secondary remove-row">Quitar grupo</button></fieldset>';
}
function actionFields(){
 return '<fieldset class="task-action"><legend>Acción propuesta</legend><label>Tipo<select name="type">'+Object.entries(taskActions).map(([v,label])=>'<option value="'+v+'">'+label+'</option>').join('')+'</select></label>'+field('Recurso de Google Ads (resourceName completo)','target','','required placeholder="customers/…/campaigns/…"')+multiline('Justificación y evidencia','reason','','required maxlength="800"')+'<div class="action-extra"></div><button type="button" class="secondary remove-row">Quitar acción</button></fieldset>';
}
function updateActionFields(row){
 const type=row.querySelector('[name="type"]').value,box=row.querySelector('.action-extra');
 box.innerHTML=(type==='create_ad_group'?field('Nombre del grupo','name','','required maxlength="100"'):'')+(['create_ad_group','set_group_cpc','set_keyword_cpc'].includes(type)?field(type==='create_ad_group'?'CPC EUR (obligatorio solo en Manual CPC)':'Nuevo CPC EUR','cpc_eur','','type="number" min=".01" step=".01"'+(type==='create_ad_group'?'':' required')):'')+(['reduce_budget','increase_budget'].includes(type)?field('Nuevo promedio diario (EUR)','daily_eur','','type="number" step=".01" min=".01" required'):'')+(['add_keyword','add_negative','add_group_negative'].includes(type)?field('Palabra clave','text','','required maxlength="80"')+'<label>Concordancia<select name="match"><option value="EXACT">Exacta</option><option value="PHRASE">De frase</option></select></label>':'')+(type==='change_bidding'?'<label>Estrategia<select name="strategy"><option value="MAXIMIZE_CONVERSIONS">Maximizar conversiones</option><option value="TARGET_CPA">CPA objetivo</option></select></label>'+field('CPA objetivo (solo con TARGET_CPA)','target_cpa','','type="number" min=".01" step=".01"'):'')+(type==='add_rsa'?field('Landing HTTPS autorizada','landing','https://'+c().domain+'/','type="url" required')+multiline('Titulares, uno por línea (3–15; máximo 30 caracteres)','headlines','','required')+multiline('Descripciones, una por línea (2–4; máximo 90 caracteres)','descriptions','','required'):'')+creativeFields(type)+campaignSettingsFields(type);
 const assetSelector=box.querySelector('[name="asset_type"]');
 if(type==='create_asset_link' && assetSelector){
  assetSelector.onchange=()=>{box.querySelector('.asset-extra').innerHTML=assetCreationFields(assetSelector.value)};
 }

}
function creativeFields(type){
 if(type==='edit_rsa')return multiline('Lista completa de titulares (vacía = conservar)','headlines')+multiline('Pins de titulares, uno por línea (NONE, HEADLINE_1/2/3; vacío = conservar)','headline_pins')+multiline('Lista completa de descripciones (vacía = conservar)','descriptions')+multiline('Pins de descripciones (NONE, DESCRIPTION_1/2)','description_pins')+field('Nueva landing (opcional)','landing','','type="url"')+field('Ruta 1 (opcional; escribe - para limpiar)','path1')+field('Ruta 2 (opcional; escribe - para limpiar)','path2');
 const types='<label>Tipo de recurso<select name="asset_type"><option>SITELINK</option><option>CALLOUT</option><option>STRUCTURED_SNIPPET</option><option>CALL</option><option>PRICE</option><option>PROMOTION</option>'+(type==='link_asset'?'<option>IMAGE</option>':'')+'</select></label>';
 if(type==='link_asset')return types+field('Recurso existente customers/…/assets/…','asset_resource','','required');
 if(type==='create_asset_link')return types+'<div class="asset-extra">'+assetCreationFields('SITELINK')+'</div>';
 return '';
}
function assetCreationFields(type){
 const landing=()=>field('URL de destino','landing','','type="url" required');
 if(type==='SITELINK')return field('Texto del enlace','text','','required maxlength="25"')+landing()+field('Descripción 1','description1','','maxlength="35"')+field('Descripción 2','description2','','maxlength="35"');
 if(type==='CALLOUT')return field('Texto destacado','text','','required maxlength="25"');
 if(type==='STRUCTURED_SNIPPET')return field('Cabecera estructurada oficial','header','','required')+multiline('Valores (3–10, uno por línea)','values','','required');
 if(type==='CALL')return '<p class="muted">Usa el teléfono comercial autorizado de este cliente, configurado en .env.</p>';
 const language=field('Idioma (p. ej. es)','language_code','es','required');
 if(type==='PRICE')return language+field('Tipo de precio (p. ej. SERVICES)','price_type','','required')+field('Calificador (FROM, UP_TO, AVERAGE)','price_qualifier')+multiline('Ofertas (3–8): cabecera | descripción | importe EUR | URL HTTPS | unidad opcional (PER_HOUR…)','offerings','','required');
 if(type==='PROMOTION')return language+field('Servicio en promoción','promotion_target','','required maxlength="20"')+landing()+field('Descuento porcentual (o importe EUR)','discount_percent','','type="number" step=".01" min=".01" max="99.99"')+field('Descuento EUR (o porcentaje)','discount_eur','','type="number" step=".01" min=".01"')+field('Inicio promoción','start_date','','required type="date"')+field('Fin promoción','end_date','','required type="date"');
 return '';
}
function campaignSettingsFields(type){
 if(['add_location','exclude_location'].includes(type))return field('ID geográfico de Google (alta positiva requiere perfil autorizado)','geo_id','','required inputmode="numeric"');
 if(type==='set_search_partners')return '<label>Socios de búsqueda<select name="search_partners"><option value="false">Desactivar</option><option value="true">Habilitar (revisión específica)</option></select></label>';
 if(type==='add_schedule_windows')return multiline('Una franja por línea: MONDAY 09:00-17:00. Zona de la cuenta. Usa MONDAY…SUNDAY, paso 15 min.','windows','','required');
 if(type==='set_criterion_bid')return field('Multiplicador (0,80–1,20; 1,00 sin ajuste)','bid_modifier','','required type="number" step=".01" min=".8" max="1.2"');
 if(type==='set_campaign_lead_goals')return multiline('Acciones de conversión certificadas, resourceName completo por línea','lead_actions','','required');
 return '';
}
function scheduleLines(value){
 return formLines(value).map(line=>{const m=line.match(/^(MONDAY|TUESDAY|WEDNESDAY|THURSDAY|FRIDAY|SATURDAY|SUNDAY)\s+(\d\d:\d\d)\s*-\s*(\d\d:\d\d)$/i);if(!m)throw Error('Formato horario: MONDAY 09:00-17:00');return {day:m[1].toUpperCase(),start:m[2],end:m[3]}});
}
function priceLines(value){
 return formLines(value).map(line=>{const parts=line.split('|').map(v=>v.trim());if(parts.length<4||parts.length>5||parts.slice(0,4).some(v=>!v)||!/^\d+(?:[.,]\d{1,2})?$/.test(parts[2]))throw Error('Formato precio: cabecera | descripción | importe EUR | URL | unidad opcional');return {header:parts[0],description:parts[1],amount_eur:Number(parts[2].replace(',','.')),landing:parts[3],...(parts[4]?{unit:parts[4]}:{})}});
}
function collectProposal(form,kind){
 const val=(root,key)=>root.querySelector('[name="'+key+'"]').value.trim();
 if(kind==='plans')return {name:val(form,'name'),monthly_budget:val(form,'monthly_budget'),max_cpc:val(form,'max_cpc'),landing:val(form,'landing'),geo_ids:val(form,'geo_ids').split(',').map(s=>s.trim()).filter(Boolean),negatives:formLines(val(form,'negatives')),groups:[...form.querySelectorAll('.task-group')].map(g=>({name:val(g,'group_name'),...(val(g,'group_landing')?{landing:val(g,'group_landing')}:{ }),keywords:formLines(val(g,'keywords')).map(text=>({text,match:val(g,'match')})),headlines:formLines(val(g,'headlines')),descriptions:formLines(val(g,'descriptions'))}))};
 return {title:val(form,'title'),objective:val(form,'objective'),evaluation:val(form,'evaluation'),actions:[...form.querySelectorAll('.task-action')].map(row=>{const a={type:val(row,'type'),target:val(row,'target'),reason:val(row,'reason')};for(const key of ['name','cpc_eur','daily_eur','text','match','strategy','target_cpa','landing','headlines','descriptions','headline_pins','description_pins','path1','path2','asset_type','asset_resource','description1','description2','header','values','geo_id','search_partners','windows','bid_modifier','lead_actions','language_code','price_type','price_qualifier','offerings','promotion_target','discount_percent','discount_eur','start_date','end_date'])if(row.querySelector('[name="'+key+'"]')){const v=val(row,key);if(v)a[key]=key==='search_partners'?v==='true':['discount_percent','discount_eur'].includes(key)?Number(v):key==='windows'?scheduleLines(v):key==='offerings'?priceLines(v):(['headlines','descriptions','headline_pins','description_pins','values','lead_actions'].includes(key)?formLines(v):(['path1','path2'].includes(key)&&v==='-'?'':v))}return a})};
}
function proposalEditor(host,cid,mine,onSaved,kind='work'){
 if(mine!==seq||cid!==current)return;
 const base=template();
 host.innerHTML='<section class="card section"><h2>Nueva propuesta local</h2><p class="muted">Guardar no modifica Google Ads. Todos los datos pasan por las validaciones existentes del servidor.</p><label>Tipo de propuesta<select class="editor-kind"><option value="work">Optimizar campañas existentes</option><option value="plans">Crear campaña Search pausada</option></select></label><form class="form section" id="proposal-form"><div class="guided-fields">'+(kind==='plans'?field('Nombre de campaña','name','','required maxlength="100"')+field('Presupuesto mensual (EUR)','monthly_budget','','required type="number" step=".01" min=".01"')+field('CPC máximo (EUR)','max_cpc','','required type="number" step=".01" min=".01"')+field('Landing HTTPS','landing','https://'+c().domain+'/','required type="url"')+field('IDs geográficos autorizados, separados por comas','geo_ids',c().geo_ids.join(', '),'required')+multiline('Negativas de frase, una por línea (opcional)','negatives')+'<div class="editor-rows">'+groupFields()+'</div><button type="button" class="secondary add-row">Añadir grupo</button>':field('Título','title','','required maxlength="120"')+multiline('Objetivo','objective','','required maxlength="800"')+multiline('Cómo evaluar el resultado','evaluation','','required maxlength="800"')+'<div class="editor-rows">'+actionFields()+'</div><button type="button" class="secondary add-row">Añadir acción</button>')+'</div><details class="advanced-editor"><summary>Modo avanzado JSON (opcional)</summary><label class="approval-confirm"><input type="checkbox" name="advanced"> Usar este JSON en lugar del formulario</label><textarea class="code" name="json" aria-label="Propuesta JSON avanzada"></textarea><p class="muted">Cambiar a modo avanzado copia los campos actuales; no autoriza ni ejecuta.</p></details><div class="row"><button class="primary" type="submit">Guardar propuesta</button><button type="button" class="secondary cancel-editor">Cancelar</button></div><div class="editor-error" role="alert"></div></form></section>';
 const form=host.querySelector('form'),select=host.querySelector('.editor-kind');select.value=kind;
 select.onchange=()=>proposalEditor(host,cid,mine,onSaved,select.value);
 const wire=()=>{host.querySelectorAll('.remove-row').forEach(b=>b.onclick=()=>b.closest('fieldset').remove());host.querySelectorAll('.task-action').forEach(row=>{const s=row.querySelector('[name="type"]');if(!s.onchange){s.onchange=()=>updateActionFields(row);updateActionFields(row)}})};wire();
 host.querySelector('.add-row').onclick=()=>{const rows=host.querySelector('.editor-rows');if(rows.children.length>=(kind==='plans'?8:20)){notify('Se alcanzó el máximo de grupos o acciones.',true);return}rows.insertAdjacentHTML('beforeend',kind==='plans'?groupFields():actionFields());wire()};
 host.querySelector('.cancel-editor').onclick=()=>host.replaceChildren();
 form.querySelector('[name="advanced"]').onchange=ev=>{const active=ev.target.checked;if(active)form.querySelector('[name="json"]').value=JSON.stringify(collectProposal(form,kind),null,2);form.querySelector('.guided-fields').querySelectorAll('input,textarea,select').forEach(el=>el.disabled=active)};
 form.onsubmit=ev=>{ev.preventDefault();run(ev.submitter,async()=>{if(mine!==seq||cid!==current)return;try{const plan=form.querySelector('[name="advanced"]').checked?JSON.parse(form.querySelector('[name="json"]').value):collectProposal(form,kind);const saved=await api('/api/'+kind+'/create',{client:cid,plan});await api('/api/proposals/get?'+new URLSearchParams({client:cid,id:saved.id,kind}));if(mine!==seq||cid!==current)return;notify('Propuesta guardada; sin cambios en Ads');host.replaceChildren();await onSaved();count()}catch(e){if(mine===seq)form.querySelector('.editor-error').innerHTML=AltamiraView.error(e.message)}})};
}
function revisionEditor(host,cid,mine,reload,rec){
 const payload=structuredClone(rec.payload);delete payload.revision;delete payload.revision_of;delete payload.daily_budget;
 const labels={cpc_eur:'CPC (EUR)',name:'Nombre',title:'Título',objective:'Objetivo',evaluation:'Evaluación',monthly_budget:'Presupuesto mensual',max_cpc:'CPC máximo',landing:'Landing',geo_ids:'Ubicaciones',negatives:'Negativas',groups:'Grupos',keywords:'Palabras clave',headlines:'Titulares',descriptions:'Descripciones',actions:'Acciones',type:'Tipo de acción',target:'Recurso',reason:'Justificación',text:'Texto',match:'Concordancia',daily_eur:'Presupuesto diario',strategy:'Estrategia',target_cpa:'CPA objetivo'};
 host.innerHTML='<form class="form"><h3>Editar propuesta</h3><p class="muted">Se guarda una revisión nueva; la anterior queda en el historial y pierde su autorización. No modifica Ads.</p><div class="revision-fields"></div><div class="row"><button class="primary">Guardar revisión</button><button type="button" class="secondary cancel-revision">Cancelar</button></div><div role="alert" class="revision-error"></div></form>';
 const form=host.querySelector('form'),fields=form.querySelector('.revision-fields');
 const bind=(parent,obj,key,label)=>{
   const value=obj[key];
   if(value&&typeof value==='object'){
     const group=document.createElement('fieldset'),legend=document.createElement('legend');legend.textContent=label;group.appendChild(legend);parent.appendChild(group);
     let removeLabel;
     if(rec.kind==='plans'&&Array.isArray(value)){
       if(key==='groups'&&obj===payload)removeLabel='Quitar grupo';
       if(key==='keywords'&&payload.groups.includes(obj))removeLabel='Quitar palabra clave';
     }
     const render=()=>{
       group.replaceChildren(legend);
       for(const k of Object.keys(value)){
         const item=bind(group,value,k,labels[k]||(Array.isArray(value)?'Elemento '+(Number(k)+1):k));
         if(!removeLabel)continue;
         const remove=document.createElement('button');
         remove.type='button';
         remove.className='secondary';
         remove.textContent=removeLabel;
         remove.setAttribute('aria-label',removeLabel+' '+(Number(k)+1));
         remove.disabled=value.length===1;
         remove.onclick=()=>{
           value.splice(Number(k),1);
           render();
           const remaining=group.children[Math.min(Number(k)+1,value.length)];
           remaining.querySelector('textarea').focus();
         };
         item.appendChild(remove);
       }
     };
     render();
     return group;
   }
   const wrap=document.createElement('label');wrap.textContent=label;const input=document.createElement('textarea');input.rows=2;input.value=String(value??'');input.oninput=()=>{obj[key]=typeof value==='number'?Number(input.value):input.value};wrap.appendChild(input);parent.appendChild(wrap)
 };
 for(const key of Object.keys(payload))bind(fields,payload,key,labels[key]||key);
 form.querySelector('.cancel-revision').onclick=()=>host.remove();
 form.onsubmit=ev=>{ev.preventDefault();run(ev.submitter,async()=>{if(mine!==seq||cid!==current)return;try{await api('/api/proposals/revise',{client:cid,kind:rec.kind,id:rec.id,plan:payload});host.remove();await reload();count();notify('Revisión guardada. Valida de nuevo.')}catch(e){form.querySelector('.revision-error').textContent=e.message}})}
}
async function tasksPage(defaultKind=''){
 const cid=current,mine=seq;content.innerHTML=title('Propuestas','Campañas nuevas y optimizaciones, con el mismo estado, evidencia y controles.')+'<div class="card"><div class="row"><label>Tipo<select id="task-kind"><option value="">Todos</option><option value="plans">Campañas nuevas</option><option value="work">Optimización</option></select></label><label>Estado<select id="task-status"><option value="PENDING">Pendientes</option><option value="">Todos</option>'+['DRAFT','VALIDATED','APPLYING','APPLIED','VERIFIED','CREATED_PAUSED','VERIFIED_PAUSED','REVIEW_REQUIRED','SUPERSEDED'].map(s=>'<option>'+s+'</option>').join('')+'</select></label><label class="row"><input type="checkbox" id="task-legacy" aria-describedby="task-legacy-hint" disabled> Mostrar históricos sin cuenta (solo lectura)</label>'+button('Nueva propuesta','new-task')+'</div><p class="muted" id="task-legacy-hint">Para ver históricos sin cuenta, sal de Pendientes y activa la casilla. Verlos no los atribuye a ninguna cuenta.</p></div><div id="task-editor"></div><div id="task-list" class="section"></div><div id="task-pagination" class="row"></div>';
 $('#task-kind').value=defaultKind;
 const kind=$('#task-kind'),status=$('#task-status'),legacy=$('#task-legacy');
 const syncHistoryFilter=()=>{
  legacy.disabled=status.value==='PENDING';
  if(legacy.disabled)legacy.checked=false;
 };
 let latestLoad=0;
 const load=async(offset=0)=>{
  if(mine!==seq||cid!==current)return;
  syncHistoryFilter();
  const ticket=++latestLoad;
  const fresh=()=>mine===seq&&cid===current&&ticket===latestLoad;
  const args=new URLSearchParams({client:cid,limit:10,offset,include_legacy:legacy.checked});
  if(kind.value)args.set('kind',kind.value);
  if(status.value)args.set('status',status.value);
  try{
   const result=await api('/api/proposals?'+args);
   if(!fresh())return;
   renderProposals($('#task-list'),result.items,cid,mine,()=>load(offset));
   $('#task-pagination').innerHTML='<p>'+result.total+' propuestas · página '+(Math.floor(offset/10)+1)+'</p>'
     +(offset?button('Anterior','tasks-prev','secondary'):'')
     +(result.next_cursor!==null?button('Siguiente','tasks-next','secondary'):'');
   on('tasks-prev',ev=>run(ev.currentTarget,()=>load(Math.max(0,offset-10))));
   on('tasks-next',ev=>run(ev.currentTarget,()=>load(result.next_cursor)));
  }catch(e){if(fresh())err($('#task-list'),e)}
 };
 for(const filter of [kind,status,legacy])filter.onchange=()=>load();
 on('new-task',()=>proposalEditor($('#task-editor'),cid,mine,load,$('#task-kind').value||'work'));await load();
}
function onboardingPanel(ctx){
 const client=c(),steps=[['Conexiones configuradas',boot.google&&client.configured&&boot.ai,'settings','Configurar conexiones (no acredita acceso)'],['Objetivo comercial',Boolean(client.lead_goal),'settings','Definir objetivo'],['Medición comprobada',client.verified_measurement===true,'settings','Revisar medición con pruebas reales'],['Límite presupuestario',client.monthly_cap!==null,'settings','Configurar límite'],['Geografías autorizadas',client.geo_ids.length>0,'settings','Configurar geografías'],['Investigación local',ctx.research.available,'research','Incorporar investigación'],['Primera auditoría guardada',Boolean(ctx.latest_diagnosis),'diagnose','Ejecutar diagnóstico desde el chat']];
 return '<details class="section onboarding"><summary>Guía de preparación · '+steps.filter(s=>s[1]).length+' / '+steps.length+'</summary><ol>'+steps.map(([name,done,target,label])=>'<li><strong>'+esc(name)+'</strong><span> · '+(done?'Registrado':'Pendiente')+'</span><button type="button" class="secondary onboarding-step" data-step="'+target+'">'+esc(label)+'</button></li>').join('')+'</ol><p class="muted">Configuración y memoria no autorizan cambios. CTR: clics / impresiones. CVR: conversiones / clics. CPA: coste / conversión de Ads; no demuestra clientes reales.</p></details>';
}
