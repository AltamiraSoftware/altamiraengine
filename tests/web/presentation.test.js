'use strict';
const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const view = require('../../static/presentation.js');
const base = {id:0,kind:'work',title:'Propuesta profesional',status:'VALIDATED',created:'2026-12-20',payload:{objective:'Captar solicitudes',evaluation:'Evaluar conversiones',actions:[{type:'reduce_budget',daily_eur:'8',target:'customers/1/campaigns/2',reason:'Ajustar inversión'}]},result:{},confirmation:'  Título & exacto  '};
const main = html => html.replace(/<details\b[\s\S]*?<\/details>/g,'');
const button = (html,cls) => html.match(new RegExp('<(?:button|input)[^>]*class="[^"]*\\b'+cls+'\\b[^"]*"[^>]*>'))?.[0];
test('Node and browser expose the same dependency-free API', () => {
  const context = {};
  vm.runInNewContext(fs.readFileSync(require.resolve('../../static/presentation.js'),'utf8'),context);
  assert.deepEqual(Object.keys(context.AltamiraView),Object.keys(view));
  assert.equal(typeof context.AltamiraView.proposal(base),'string');
});
test('all renderers escape external text including attributes and advanced JSON', () => {
  const attack = '\"><img src=x onerror=alert(1)><script>bad()</script>&\'';
  const samples = [view.proposal({...base,title:attack,id:attack,created:attack,status:attack,confirmation:attack,execution_note:attack,payload:{objective:attack,actions:[{type:attack,target:attack,headlines:[attack]}]},result:{diff:[{action:attack,before:attack,after:{[attack]:attack}}]}},{index:attack}),view.diagnosis({id:attack,current:{[attack]:attack},flags:{items:[{message:attack}]},datasets:{[attack]:1}}),view.rows({items:[{[attack]:attack}]}),view.trace({tools:[{tool:attack,status:attack,evidence:{id:attack}}]}),view.error(attack)];
  for (const html of samples) {
    assert.ok(!html.includes('<img'));
    assert.ok(!html.includes('<script'));
    assert.ok(html.includes('&lt;'));
    const tags = (html.match(/<[^>]+>/g) || []).map(tag => tag.replace(/"[^"]*"|'[^']*'/g,'""')).join('');
    assert.ok(!/\son\w+=/.test(tags));
  }
});
test('draft and validated action matrix obeys strict write permission', () => {
  for (const state of ['DRAFT','VALIDATED']) for (const write of [false,true]) {
    const html = main(view.proposal({...base,status:state},{write,index:7}));
    assert.match(button(html,'chat-validate'),/data-i="7"/);
    assert.ok(!button(html,'chat-validate').includes('disabled'));
    assert.equal(button(html,'chat-run').includes('disabled'),!write);
    assert.equal(!!button(html,'chat-apply'),state==='VALIDATED');
    if (state==='VALIDATED') {
      assert.equal(button(html,'chat-apply').includes('disabled'),!write);
      assert.equal(button(html,'chat-confirm').includes('disabled'),!write);
      assert.ok(html.includes('<code>  Título &amp; exacto  </code>'));
      assert.ok(!button(html,'chat-confirm').includes('value='));
    }
  }
  assert.match(button(view.proposal(base,{write:'true'}),'chat-apply'),/disabled/);
});
test('legacy and terminal states offer no mutation controls', () => {
  for (const status of ['APPLIED','VERIFIED','REVIEW_REQUIRED','FAILED','UNKNOWN']) {
    assert.ok(!/class="[^\"]*chat-(validate|run|confirm|apply)/.test(main(view.proposal({...base,status},{write:true}))));
  }
  assert.ok(!main(view.proposal({...base,legacy:true},{write:true})).includes('chat-'));
});
test('budget increases never offer shortcut and require exact backend confirmation', () => {
  for (const override of [{requires_budget_consent:true},{payload:{actions:[{type:'increase_budget'}]}},{result:{validated_diff:[{action:'increase_budget',before:1,after:2}]}}]) {
    const html = main(view.proposal({...base,...override},{write:true}));
    assert.ok(!button(html,'chat-run'));
    assert.ok(button(html,'chat-confirm'));
    assert.ok(button(html,'chat-apply'));
    assert.match(html,/consentimiento humano explícito/);
  }
  assert.ok(!button(view.proposal({...base,confirmation:undefined},{write:true}),'chat-apply'));
});
test('real optimization diff and validated_diff preserve zero and falsy values', () => {
  for (const key of ['diff','validated_diff']) {
    const html = main(view.proposal({...base,result:{[key]:[{action:'disable_partners',campaign:'Search',target:'customers/1/campaigns/2',before:0,after:false,reason:''},{action:'add_keyword',before:null,after:{text:'consulta',matchType:'EXACT'}},{action:'add_rsa',before:'No existe',after:{responsiveSearchAd:{headlines:[{text:'Solicita información'}]}}}],exposure:{daily:'0',monthly_estimate:'0',cap:'100'}}}));
    assert.match(html,/<td>0<\/td><td>No \(false\)<\/td><td><\/td>/);
    assert.match(html,/Desactivar redes adicionales/);
    assert.match(html,/Solicita información/);
    assert.match(html,/Techo mensual/);
    assert.ok(!html.includes('{"'));
  }
});
test('plan groups keywords and RSA are readable before advanced details', () => {
  const html = main(view.proposal({...base,kind:'plans',payload:{name:'Search',monthly_budget:100,groups:[{name:'Fisioterapia',keywords:[{text:'fisioterapia madrid',match:'PHRASE'}],headlines:['Consulta disponibilidad'],descriptions:['Solicita información']} ]}}));
  for (const text of ['Fisioterapia','fisioterapia madrid · frase','Consulta disponibilidad','Solicita información']) assert.ok(html.includes(text));
});
test('REVIEW_REQUIRED communicates uncertainty, not successful verification', () => {
  const html = main(view.proposal({...base,status:'REVIEW_REQUIRED',execution_note:'APPLIED no equivale a verificación actual.'}));
  assert.match(html,/Requiere revisión/);
  assert.match(html,/REVIEW_REQUIRED/);
  assert.match(html,/No se ha confirmado/);
  assert.ok(!html.includes('Verificada según el registro'));
});
test('diagnosis renders saved KPI comparison, paged flags and all dataset counts', () => {
  const html = main(view.diagnosis({id:3,created:'2026-12-20',generated_at:'2026-12-19',period:{from:'2026-11-01',to:'2026-11-30'},source:'work_items',current:{clicks:0,cost:10,cpa:null},previous:{clicks:4,cost:20},flags:{items:[{message:'Revisar medición'}],total:9,offset:0,limit:5,has_more:true},datasets:{campaign_performance:10,ads:0},candidates:{items:[],total:0,limit:5}}));
  for (const text of ['work_items','2026-11-01','Periodo anterior','Revisar medición','Total: 9','Límite: 5','data-dataset="ads"','(0)','data-dataset="campaign_performance"','no representa el estado actual']) assert.ok(html.includes(text),text);
  assert.match(html,/<td>Clics<\/td><td>0<\/td><td>4<\/td>/);
});
test('rows flatten heterogeneous dictionaries, convert micros using account currency and retain paging', () => {
  const html = view.rows({dataset:'campaign_performance',currency_code:'USD',rows:{items:[{campaign:{name:'Search',status:'PAUSED'},metrics:{costMicros:'1250000',impressions:0,clicks:2}},{adGroup:{name:'Grupo'},metrics:{costMicros:'0',conversions:false}}],total:30,offset:10,limit:2,next_cursor:'opaque'}});
  for (const text of ['Campaña · Nombre','Métricas · Coste','Impresiones','1,25','US$','Total: 30','offset): 10','Límite: 2','Hay más resultados','No (false)']) assert.ok(html.includes(text),text);
  assert.ok(!html.includes('opaque'));
  assert.ok(!html.includes('{"'));
  assert.ok(!html.includes('<button'));
  assert.match(view.rows({items:[],total:0,offset:0,limit:10}),/Sin filas/);
  assert.match(view.rows({items:[{costMicros:1000000}]}),/moneda de la cuenta no indicada/);
  assert.match(view.rows({available:false,rows:{items:[],total:0}}),/no disponible/);
});
test('trace follows turn_store tools and evidence IDs, JSON only in details', () => {
  const html = view.trace({id:'turn-1',status:'COMPLETED',tools:[{tool:'get_diagnosis',status:'OK',created:'2026-12-20',evidence:{diagnosis_id:0,proposal_id:4,note:'not a current authorization'}}],references:[{kind:'plans',id:7}]});
  assert.match(main(html),/get_diagnosis/);
  assert.match(main(html),/diagnosis_id: 0/);
  assert.match(main(html),/proposal_id: 4/);
  assert.match(main(html),/id: 7/);
  assert.ok(!main(html).includes('not a current authorization'));
  assert.match(html,/<details[^>]*>[\s\S]*<pre>/);
  assert.ok(!main(html).includes('<pre>'));
});
test('model answer formatting is readable and never interprets untrusted HTML or links', () => {
  const html=view.chatText('## Estrategia\n\n**Prioridad**: `lead`\n- Revisar\n- Validar\n\n| Acción | Estado |\n| --- | --- |\n| Pausar | Pendiente |\n\n<script>alert(1)</script>\n[enlace](javascript:alert(1))\n```html\n<img src=x onerror=alert(1)>\n```');
  assert.match(html,/<h4>Estrategia<\/h4>/);
  assert.match(html,/<strong>Prioridad<\/strong>/);
  assert.match(html,/<ul><li>Revisar<\/li><li>Validar<\/li><\/ul>/);
  assert.match(html,/<th>Acción<\/th>/);
  assert.ok(html.includes('&lt;script&gt;'));
  assert.ok(html.includes('&lt;img'));
  assert.ok(!/<script|<img|<a\b/.test(html));
});
test('integrated saved diagnosis distinguishes source coverage from measurement certification', () => {
  const html = main(view.diagnosis({integrated:{sources:{ga4:'read_ok',gtm_live:'error',ga4_metadata:'not_available'},measurement_declared_at_capture:false,measurement_actions_received:10,ga4_period:['2026-11-22','2026-12-21'],ga4_coverage:{rows:5},gtm_counts:{tags:0}},datasets:{ga4_events:5,gtm_tags:0}}));
  for (const t of ['Medición y cobertura multicanal','GA4 Data','Leído en la captura','Tag Manager publicado','Error de lectura','No disponible','no conexión en vivo','No (false)','data-dataset="ga4_events"','data-dataset="gtm_tags"']) assert.ok(html.includes(t),t);
  assert.ok(!html.includes('<script'));
});
test('measurement diagnosis labels its scope and keeps effective goal dataset accessible', () => {
  const html = main(view.diagnosis({scope:'measurement',current:null,integrated:{sources:{ads_link:'read_ok',auto_tagging:'read_ok'},ads_link:{status:'direct_link_found'},auto_tagging:{enabled:false},effective_goals_coverage:[]},datasets:{effective_goals:2}}));
  for(const text of ['Diagnóstico de medición guardado','Vinculación directa GA4–Ads','Etiquetado automático','direct_link_found','No (false)','Objetivos efectivos por campaña','data-dataset="effective_goals"']) assert.ok(html.includes(text),text);
  assert.ok(!html.includes('Periodo guardado'));
});
test('turn usage shows measured counters and unknowns, with escaped routing', () => {
  const html=view.trace({tools:[{tool:'provider_usage',status:'ok',evidence:{usage:{calls:2,input_count:null,output_count:0,request_bytes:2000},routing:{mode:'<script>',initial_groups:['ads'],final_groups:['ads','seo'],catalog_tools:55,history_messages_omitted:2},tools_offered_per_call:[10,16]}}]});
  assert.match(main(html),/Consumo IA del turno/);
  assert.match(main(html),/No informado/);
  assert.match(main(html),/Tokens de salida<\/td><td>0/);
  assert.match(main(html),/10 → 16/);
  assert.ok(!html.includes('<script>'));
  assert.ok(!view.trace({tools:[]}).includes('Consumo IA del turno'));
});
test('new CPC and serving actions have human diff review, never a shortcut', () => {
  for (const type of ['set_group_cpc','set_keyword_cpc','enable_ad','enable_ad_group','enable_keyword','set_manual_cpc','add_group_negative','add_negative']) {
    const html=view.proposal({id:'search',kind:'work',status:'VALIDATED',payload:{title:'Test',actions:[{type,cpc_eur:0.8}]},confirmation:'Test'},{write:true});
    assert.ok(!button(html,'chat-run'));
    assert.ok(button(html,'chat-apply'));
    assert.match(main(html),/Requiere revisar el diff/);
  }
});
test('workspace loads only displayed panels and deduplicates reads', async () => {
  const calls=[];let release;
  const loader=view.lazyPanels(k=>{calls.push(k);if(k==='actions'&&calls.filter(x=>x===k).length===1)return new Promise(r=>release=r)},()=>true);
  await loader.show('context');
  assert.deepEqual(calls,['context']);
  const a=loader.show('actions'), b=loader.show('actions');
  await Promise.resolve();
  assert.deepEqual(calls,['context','actions']);
  release();await Promise.all([a,b]);
  await loader.show('actions');
  assert.deepEqual(calls,['context','actions']);
  loader.invalidate(['context','actions','memory']);
  await loader.show('context');
  assert.deepEqual(calls,['context','actions','context']);
  await loader.show('memory');
  assert.deepEqual(calls,['context','actions','context','memory']);
});
test('refresh during an in-flight load schedules exactly one fresh requested read', async () => {
  const calls=[];let release;
  const loader=view.lazyPanels(k=>{calls.push(k);if(calls.length===1)return new Promise(r=>release=r)},()=>true);
  const old=loader.show('context');await Promise.resolve();
  loader.invalidate(['context']);
  const refresh=loader.show('context'), duplicate=loader.show('context');
  release();await Promise.all([old,refresh,duplicate]);
  assert.deepEqual(calls,['context','context']);
});
test('invalidated hidden panels do not reload until displayed again', async () => {
  const calls=[];let release,valid=true;
  const loader=view.lazyPanels(k=>{calls.push(k);if(calls.length===1)return new Promise(r=>release=r)},()=>valid);
  const old=loader.show('follow');await Promise.resolve();
  loader.invalidate(['follow']);release();await old;
  assert.deepEqual(calls,['follow']);
  valid=false;await loader.show('follow');
  assert.deepEqual(calls,['follow']);
});
test('guided Search editor emits CPC and group landing without requiring JSON', () => {
  const context={esc:v=>String(v),c:()=>({domain:'example.com'})};
  vm.createContext(context);
  vm.runInContext(fs.readFileSync(require.resolve('../../static/tasks.js'),'utf8'),context);
  assert.match(vm.runInContext('actionFields()',context),/set_keyword_cpc/);
  assert.match(vm.runInContext('groupFields()',context),/group_landing/);
  const elem=(values,children={})=>({querySelector:selector=>{const key=selector.match(/name="([^"]+)"/)?.[1];return Object.hasOwn(values,key)?{value:values[key]}:null},querySelectorAll:selector=>children[selector]||[]});
  const action=elem({type:'set_group_cpc',target:'customers/1111111111/adGroups/12',reason:'Revisión',cpc_eur:'0.80'});
  context.form=elem({title:'CPC',objective:'Ajustar',evaluation:'Comparar'},{'.task-action':[action]});
  const p=vm.runInContext('collectProposal(form,"work")',context);
  assert.equal(p.actions[0].cpc_eur,'0.80');
  const group=elem({group_name:'Grupo',group_landing:'https://example.com/servicio',keywords:'fisio',match:'EXACT',headlines:'Uno\nDos\nTres',descriptions:'Primera\nSegunda'});
  context.form=elem({name:'Search',monthly_budget:'60',max_cpc:'0.50',landing:'https://example.com/',geo_ids:'1',negatives:''},{'.task-group':[group]});
  const campaign=vm.runInContext('collectProposal(form,"plans")',context);
  assert.equal(campaign.groups[0].landing,'https://example.com/servicio');
});

test('advanced creative actions always require individual reviewed diff', () => {
  for (const type of ['edit_rsa','create_asset_link','link_asset','pause_asset_link','enable_asset_link']) {
    const record = {id:'p',status:'DRAFT',payload:{title:'Creatividad',actions:[{type,target:'customers/123/campaigns/12',reason:'Evidencia'}]}};
    const draft = view.proposal(record,{write:true});
    assert.ok(!draft.includes('chat-run'));
    assert.match(draft,/confirmarlo individualmente/);
    const validated = view.proposal({...record,status:'VALIDATED',confirmation:'APROBAR p xyz'},{write:true});
    assert.match(validated,/APROBAR p xyz/);
    assert.ok(!validated.includes('chat-run'));
  }
});
test('guided creative editor collects complete pin lists, path clears and snippets', () => {
  const context={esc:v=>String(v),c:()=>({domain:'example.com'})};
  vm.createContext(context);
  vm.runInContext(fs.readFileSync(require.resolve('../../static/tasks.js'),'utf8'),context);
  assert.match(vm.runInContext('creativeFields("edit_rsa")',context),/headline_pins/);
  assert.match(vm.runInContext('creativeFields("create_asset_link")',context),/STRUCTURED_SNIPPET/);
  const elem=(v,children={})=>({querySelector:selector=>{const key=selector.match(/name="([^"]+)"/)?.[1];return Object.hasOwn(v,key)?{value:v[key]}:null},querySelectorAll:s=>children[s]||[]});
  const action=elem({type:'edit_rsa',target:'customers/1111111111/adGroupAds/12~15',reason:'Revisar',headlines:'Uno\nDos\nTres',headline_pins:'HEADLINE_1\nNONE\nNONE',path1:'-',path2:'-'});
  context.form=elem({title:'RSA',objective:'Lead',evaluation:'Comparar'},{'.task-action':[action]});
  const a=vm.runInContext('collectProposal(form,"work")',context).actions[0];
  assert.equal(a.path1,'');assert.equal(a.path2,'');
  assert.equal(a.headline_pins.join(','),'HEADLINE_1,NONE,NONE');
  assert.equal(a.headlines.length,3);
  const snippet=elem({type:'create_asset_link',target:'customers/1111111111/campaigns/12',reason:'Revisar',asset_type:'STRUCTURED_SNIPPET',header:'Servicios',values:'Uno\nDos\nTres',text:'',landing:''});
  context.form=elem({title:'Asset',objective:'Lead',evaluation:'Comparar'},{'.task-action':[snippet]});
  const b=vm.runInContext('collectProposal(form,"work")',context).actions[0];
  assert.equal(b.asset_type,'STRUCTURED_SNIPPET');assert.equal(b.values.length,3);assert.ok(!('text' in b));
});
test('advanced campaign configuration always requires its own diff and guided structured fields', () => {
  for (const type of ['set_geo_presence','add_location','exclude_location','pause_location','enable_location','set_search_partners','add_schedule_windows','pause_schedule_window','enable_schedule_window','set_criterion_bid','set_campaign_lead_goals']) {
    const record={id:'cfg',status:'VALIDATED',confirmation:'AUTORIZO cfg',payload:{title:'Configuración',actions:[{type,target:'customers/123/campaigns/12',reason:'Evidencia'}]}};
    const html=view.proposal(record,{write:true});assert.ok(!html.includes('chat-run'));assert.match(html,/AUTORIZO cfg/);
  }
  const context={esc:v=>String(v),c:()=>({domain:'example.com'})};vm.createContext(context);
  vm.runInContext(fs.readFileSync(require.resolve('../../static/tasks.js'),'utf8'),context);
  assert.match(vm.runInContext('campaignSettingsFields("add_schedule_windows")',context),/windows/);
  const elem=(v,children={})=>({querySelector:selector=>{const key=selector.match(/name="([^"]+)"/)?.[1];return Object.hasOwn(v,key)?{value:v[key]}:null},querySelectorAll:s=>children[s]||[]});
  const base={target:'customers/1111111111/campaigns/12',reason:'Revisión'};
  const schedule=elem({...base,type:'add_schedule_windows',windows:'MONDAY 09:00-17:00\nTUESDAY 10:15-16:45'});
  context.form=elem({title:'Horario',objective:'Lead',evaluation:'Comparar'},{'.task-action':[schedule]});
  const a=vm.runInContext('collectProposal(form,"work")',context).actions[0];
  assert.equal(a.windows.length,2);assert.equal(a.windows[1].start,'10:15');
  const partners=elem({...base,type:'set_search_partners',search_partners:'false'});
  context.form=elem({title:'Red',objective:'Lead',evaluation:'Comparar'},{'.task-action':[partners]});
  assert.equal(vm.runInContext('collectProposal(form,"work")',context).actions[0].search_partners,false);
  const leads=elem({...base,type:'set_campaign_lead_goals',lead_actions:'customers/1111111111/conversionActions/99'});
  context.form=elem({title:'Metas',objective:'Lead',evaluation:'Comparar'},{'.task-action':[leads]});
  assert.equal(vm.runInContext('collectProposal(form,"work")',context).actions[0].lead_actions.length,1);
});
test('guided asset editor parses Spanish pricing and exposes the draft terms for review', () => {
  const context={esc:v=>String(v),c:()=>({domain:'example.com'})};
  vm.createContext(context);
  vm.runInContext(fs.readFileSync(require.resolve('../../static/tasks.js'),'utf8'),context);
  assert.match(vm.runInContext('assetCreationFields("PRICE")',context),/name="offerings"/);
  assert.doesNotMatch(vm.runInContext('assetCreationFields("CALL")',context),/name="phone_number"/);
  assert.doesNotMatch(vm.runInContext('creativeFields("create_asset_link")',context),/>IMAGE</);
  assert.match(vm.runInContext('creativeFields("link_asset")',context),/>IMAGE</);
  const elem=(v,children={})=>({querySelector:selector=>{
    const key=selector.match(/name="([^"]+)"/)?.[1];
    return Object.hasOwn(v,key)?{value:v[key]}:null;
  },querySelectorAll:s=>children[s]||[]});
  const price=elem({type:'create_asset_link',target:'customers/1111111111/campaigns/12',reason:'Precios confirmados',asset_type:'PRICE',language_code:'es',price_type:'SERVICES',offerings:'Consulta | Primera sesión | 45,50 | https://example.com/consulta | PER_HOUR'});
  context.form=elem({title:'Tarifas',objective:'Lead',evaluation:'Comparar'},{'.task-action':[price]});
  const draft=vm.runInContext('collectProposal(form,"work")',context);
  assert.equal(draft.actions[0].offerings[0].amount_eur,45.5);
  assert.equal(draft.actions[0].offerings[0].unit,'PER_HOUR');
  const html=view.proposal({id:'asset',status:'DRAFT',payload:draft},{write:true});
  assert.match(html,/Primera sesión/);
  assert.match(html,/45\.5/);
  assert.doesNotMatch(html,/chat-run/);
});
test('measurement inventory renders states and chain, and escapes external text', () => {
  const attack = '"><img src=x onerror=alert(1)>&';
  const data = {
    generated_at:'2026-12-26T00:00:00+00:00', period_days:30,
    gtm:{account:'6000000001',container:'7000000001',
      published:{state:'published',version:'5',name:attack,counts:{tags:1,triggers:1,variables:1},
        tags:[{name:attack,type:'gaawe',type_label:'Etiqueta de evento GA4',paused:false,firingTriggerId:['2'],referenced_variables:['GA4 - Measurement ID']}],
        triggers:[{name:'lead_form_success',type:'customEvent',type_label:'Evento personalizado',event_name:'lead_form_success'}],
        variables:[{name:'GA4 - Measurement ID',type:'c',type_label:'Constante'}],truncated:false},
      workspaces:{rows:[{state:'workspace',workspace_id:'9',name:attack,counts:{tags:0,triggers:0,variables:0},tags:[],triggers:[],variables:[],truncated:false}],truncated:false},
      errors:{}},
    ga4:{property:'123456789',observed:{status:'rows',read_at:'x',rows:[{event:'generate_lead',eventCount:9,keyEvents:0}]},
      key_events:{status:'rows',rows:[{eventName:'form_submit',countingMethod:'ONCE_PER_EVENT'}]}},
    ads:{rows:[{name:'form_submit',resourceName:'customers/1/conversionActions/99',category:'SUBMIT_LEAD_FORM',status:'ENABLED',primaryForGoal:true}]},
    diagnostic_chain:{event_name:'lead_form_success',destination_event:'generate_lead',steps:[
      {key:'web_signal',name:'Señal web',state:'pendiente',detail:attack},
      {key:'observed',name:'Evento observado',state:'comprobado',detail:'ok'},
      {key:'key_event',name:'Evento clave',state:'conflicto',detail:'no'}]},
    local_drafts:[{kind:'ga4_key_event',value:'generate_lead',status:'VALIDATED'}],
    note:attack, states:{published:'Versión publicada'}
  };
  const html = view.measurementInventory(data);
  assert.ok(html.includes('Inventario de medición'));
  assert.ok(!html.includes('<img'));
  assert.ok(!html.includes('<script'));
  const tags = (html.match(/<[^>]+>/g) || []).map(tag => tag.replace(/"[^"]*"|'[^']*'/g,'""')).join('');
  assert.ok(!/\son\w+=/.test(tags));
  assert.match(html,/Comprobado/);
  assert.match(html,/En conflicto/);
  assert.match(html,/Pendiente/);
  assert.match(html,/lead_form_success/);
  assert.match(html,/GA4 - Measurement ID/);
  assert.match(html,/Versión publicada/);
  assert.match(html,/generate_lead/);
});

test('failed revalidation keeps one persisted alert with the exact proposal resource', () => {
  const message='Fixture campo target: campaña no accesible';
  const record={...base,id:'second',kind:'work',status:'DRAFT',title:'Propuesta de pausa',
    payload:{actions:[{type:'pause_campaign',target:'customers/1111111111/campaigns/12'}]},
    result:{validation_error:message}};
  const html=main(view.proposal(record,{write:true,index:1}));
  assert.match(html,/data-proposal-id="second" data-proposal-kind="work"/);
  assert.equal((html.match(/role="alert"/g)||[]).length,1);
  assert.match(html,/customers\/1111111111\/campaigns\/12/);
  assert.match(html,/data-validation-message>Fixture campo target: campaña no accesible/);
  assert.ok(!button(html,'chat-apply'));
  assert.doesNotMatch(html,/Diferencias validadas/);

  const appended=[];
  const wrong={dataset:{proposalId:'other',proposalKind:'work'},querySelector:()=>null,
    insertAdjacentHTML:(...args)=>appended.push(['wrong',...args])};
  const correct={dataset:{proposalId:'second',proposalKind:'work'},querySelector:key=>
    key==='[data-validation-message]'?{textContent:message}:null,
    insertAdjacentHTML:(...args)=>appended.push(['correct',...args])};
  const host={querySelectorAll:()=>[wrong,correct],querySelector:()=>null,
    insertAdjacentHTML:(...args)=>appended.push(['host',...args])};
  view.showProposalFailure(host,record,'validate',message);
  assert.deepEqual(appended,[]);
  view.showProposalFailure(host,record,'apply','Confirmación caducada');
  assert.equal(appended.length,1);
  assert.equal(appended[0][0],'correct');
  assert.match(appended[0][2],/Confirmación caducada/);
});

test('missing proposal card falls back to the list and escapes the transient error', () => {
  const appended=[];
  const host={querySelectorAll:()=>[],querySelector:()=>null,
    insertAdjacentHTML:(...args)=>appended.push(args)};
  view.showProposalFailure(host,{id:'work-1',kind:'work',title:'<script>'},'validate','<img>');
  assert.equal(appended.length,1);
  assert.match(appended[0][1],/data-proposal-action-error/);
  assert.match(appended[0][1],/&lt;script&gt;/);
  assert.match(appended[0][1],/&lt;img&gt;/);
  assert.doesNotMatch(appended[0][1],/<img>/);
});

test('draft card shows advisory notes and the actual keyword explanation', () => {
  const html=view.proposal({id:'p',kind:'plans',status:'DRAFT',payload:{groups:[]},
    facts:{policy_notes:['Revisa <texto>'],negative_note:'Origen sin documentar',keyword_lines:['«a»: sin justificación registrada']}});
  assert.match(html,/Revisa &lt;texto&gt;/);
  assert.match(html,/Origen sin documentar/);
  assert.match(html,/Por qué estas keywords \(1\)<\/summary><ul><li>«a»: sin justificación registrada<\/li>/);
});

test('campaign card separates configuration, policy review and what could not be read', () => {
  const html = view.proposal({id:'p1',kind:'plans',status:'REVIEW_REQUIRED',verifiable:true,title:'C',payload:{name:'C',groups:[]},
    facts:{goal_lines:['Objetivo en Google Ads: heredado de la cuenta <b>'],keyword_lines:['«a»: **hipótesis**'],excluded_lines:['167 fuera'],verification_lines:['Configuración: distinta de la aprobada en Negativas']},
    result:{verification:{checked_at:'2026-12-27T10:00:00+00:00',checks:[{item:'Nombre',ok:true,expected:'C',found:'C'},{item:'Negativas',ok:false,expected:['x'],found:[]},{item:'Anuncios',ok:null,reason:'Sin permiso'},{item:'Objetivos de conversión',ok:null,informative:true}],
      eligibility:{state:'DISAPPROVED',pending:[{item:'Keyword «a»',state:'DISAPPROVED',topics:['HEALTH']}]}}}});
  assert.match(html,/heredado de la cuenta &lt;b&gt;/);
  assert.match(html,/Por qué estas keywords \(1\)/);
  assert.match(html,/<td>Negativas<\/td>/);
  assert.match(html,/Sin comprobar: Sin permiso/);
  assert.doesNotMatch(html,/<td>Nombre<\/td>|<td>Objetivos de conversión<\/td>/);
  assert.match(html,/Keyword «a» · rechazado · HEALTH/);
  assert.match(html,/no equivale a que Google apruebe/);
  assert.match(html,/chat-verify/);
  assert.doesNotMatch(view.proposal({id:'p2',kind:'plans',status:'DRAFT',payload:{groups:[]}}),/chat-verify/);
});
