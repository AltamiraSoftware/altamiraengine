/* Pure, dependency-free presentation. The backend remains the authorization authority. */
(function (root, factory) {
  'use strict';
  const view = factory();
  if (typeof module === 'object' && module.exports) module.exports = view;
  if (root) root.AltamiraView = view;
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  const esc = value => String(value == null ? '' : value).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const object = value => value !== null && typeof value === 'object' && !Array.isArray(value);
  const list = value => Array.isArray(value) ? value : [];
  const states = {DRAFT:'Borrador',VALIDATED:'Validada',APPLYING:'Aplicación en curso',CREATED_PAUSED:'Campaña creada en pausa · pendiente de comprobar',VERIFIED_PAUSED:'Campaña creada en pausa y comprobada',APPLIED:'Aplicada · pendiente de verificación',VERIFIED:'Verificada según el registro',REVIEW_REQUIRED:'Requiere revisión',FAILED:'Fallida',ERROR:'Error',RUNNING:'En curso',COMPLETED:'Completado',SUCCESS:'Completado',OK:'Correcto',PAUSED:'Pausada',ENABLED:'Habilitada'};
  const actions = {pause_campaign:'Pausar campaña',enable_campaign:'Habilitar campaña',disable_partners:'Desactivar redes adicionales',reduce_budget:'Reducir presupuesto',increase_budget:'Aumentar presupuesto',change_bidding:'Cambiar estrategia de puja',add_negative:'Añadir palabra clave negativa',pause_keyword:'Pausar palabra clave',add_keyword:'Añadir palabra clave',add_rsa:'Añadir anuncio adaptable de búsqueda (RSA)',pause_ad:'Pausar anuncio',create_ad_group:'Crear grupo pausado',pause_ad_group:'Pausar grupo',enable_ad_group:'Habilitar grupo',enable_keyword:'Habilitar palabra clave',enable_ad:'Habilitar RSA',set_group_cpc:'Ajustar CPC de grupo',set_keyword_cpc:'Ajustar CPC de palabra clave',set_manual_cpc:'Cambiar a CPC manual (campaña pausada)',add_group_negative:'Añadir negativa de grupo',edit_rsa:'Editar RSA existente',create_asset_link:'Crear extensión pausada',link_asset:'Vincular extensión existente (pausada)',pause_asset_link:'Pausar vínculo de extensión',enable_asset_link:'Habilitar vínculo de extensión',set_geo_presence:'Ubicación: solo presencia',add_location:'Añadir ubicación autorizada',exclude_location:'Excluir ubicación',pause_location:'Pausar ubicación positiva',enable_location:'Habilitar ubicación positiva',set_search_partners:'Configurar socios de búsqueda',add_schedule_windows:'Añadir programación horaria',pause_schedule_window:'Pausar franja horaria',enable_schedule_window:'Habilitar franja horaria',set_criterion_bid:'Ajustar multiplicador de puja',set_campaign_lead_goals:'Configurar objetivos de lead por campaña'};
  const labels = {asset_type:'Tipo de recurso',asset_resource:'Recurso publicitario',price_type:'Tipo de precio',price_qualifier:'Calificador',language_code:'Idioma',offerings:'Ofertas de precio',amount_eur:'Importe EUR',promotion_target:'Servicio en promoción',discount_percent:'Descuento (%)',discount_eur:'Descuento (EUR)',start_date:'Inicio promoción',end_date:'Fin promoción',phoneNumber:'Teléfono comercial',priceOfferings:'Ofertas',percentOff:'Descuento (micros; 1.000.000 = 100%)',amountMicros:'Importe en micros',finalUrl:'Destino',geo_id:'ID geográfico',search_partners:'Socios de búsqueda',windows:'Ventanas horarias',day:'Día',start:'Inicio',end:'Fin',time_zone:'Zona horaria',bid_modifier:'Multiplicador de puja',lead_actions:'Acciones de lead seleccionadas',enabled_positive_ids:'Ubicaciones positivas habilitadas',enabled_windows:'Franjas habilitadas',new_windows:'Franjas nuevas',goal_level:'Nivel de objetivos',biddable:'Pujable',estimated_max_known_cpc:'CPC máximo estimado con ajustes conocidos',headline_pins:'Fijación de titulares',description_pins:'Fijación de descripciones',pinnedField:'Posición fijada',path1:'Ruta visible 1',path2:'Ruta visible 2',finalMobileUrls:'URL móvil',asset_type:'Tipo de extensión',asset_resource:'ID de recurso reutilizado',field_type:'Tipo de vínculo',asset:'Recurso publicitario',parent:'Campaña o grupo',header:'Cabecera',values:'Valores',destinations:'Destinos comprobados',requires_live_gate:'Requiere controles de servicio',cpc_eur:'CPC (EUR)',id:'ID',name:'Nombre',status:'Estado',campaign:'Campaña',adGroup:'Grupo de anuncios',adGroupAd:'Anuncio',adGroupCriterion:'Criterio',keyword:'Palabra clave',keywords:'Palabras clave',text:'Texto',match:'Concordancia',matchType:'Concordancia',headlines:'Titulares',descriptions:'Descripciones',responsiveSearchAd:'Anuncio adaptable de búsqueda (RSA)',finalUrls:'URL de destino',landing:'Página de destino',reason:'Justificación',target:'Recurso',strategy:'Estrategia',target_cpa:'CPA objetivo',daily_eur:'Presupuesto diario (EUR)',monthly_budget:'Presupuesto mensual (EUR)',max_cpc:'CPC máximo (EUR)',negatives:'Palabras clave negativas',geo_ids:'Ubicaciones (ID)',impressions:'Impresiones',clicks:'Clics',cost:'Coste',costMicros:'Coste',conversions:'Conversiones',allConversions:'Todas las conversiones',all_conversions:'Todas las conversiones',ctr:'CTR',ctr_pct:'CTR (%)',cpc:'CPC',averageCpc:'CPC medio',cpa:'CPA',costPerConversion:'Coste por conversión',cvr_pct:'Tasa de conversión (%)',date:'Fecha',metrics:'Métricas',segments:'Segmentos',account:'Cuenta',currencyCode:'Moneda',currency_code:'Moneda',daily:'Exposición diaria',monthly_estimate:'Exposición mensual estimada',cap:'Techo mensual',targetSearchNetwork:'Red de búsqueda adicional',targetPartnerSearchNetwork:'Partners de búsqueda',targetContentNetwork:'Red de contenido',message:'Mensaje',severity:'Gravedad',period:'Periodo',start:'Inicio',end:'Fin',from:'Desde',to:'Hasta',count:'Recuento',resourceName:'Nombre técnico del recurso',goal_config:'Configuración de objetivos',measurement_actions:'Acciones de conversión auditadas',effective_goals:'Objetivos efectivos por campaña',ads_link:'Vinculación directa GA4–Ads',auto_tagging:'Etiquetado automático',effective_goals_coverage:'Fuentes de objetivos incompletas',measurement_actions_received:'Acciones de conversión recibidas',ga4_events:'Eventos GA4 agregados (muestra)',ga4_key_events:'Eventos clave GA4 (muestra)',gtm_tags:'Etiquetas GTM (muestra)',gtm_triggers:'Activadores GTM (muestra)',ads_period:'Periodo Ads',ga4_period:'Periodo de eventos GA4',measurement_declared_at_capture:'Declaración de medición en la captura',ga4_coverage:'Cobertura GA4',gtm_counts:'Recuento GTM',seo:'Captura SEO',cro:'Captura CRO'};
  const label = key => labels[key] || String(key).replace(/([a-z])([A-Z])/g,'$1 $2').replace(/_/g,' ');
  const stateName = code => states[code] || String(code ?? '');
  const tone = code => ['DRAFT','VALIDATED','REVIEW_REQUIRED','APPLYING','APPLIED','CREATED_PAUSED','RUNNING'].includes(code) ? ' wait' : ['VERIFIED','VERIFIED_PAUSED'].includes(code) ? ' good' : ['FAILED','ERROR'].includes(code) ? ' bad' : '';
  const when = v => { if (/^\d{4}-\d\d-\d\d$/.test(v ?? '')) { const [y,m,d] = v.split('-').map(Number); return new Date(y,m-1,d).toLocaleDateString('es-ES',{day:'numeric',month:'short',year:'numeric'}); }
    const d = /^\d{4}-\d\d-\d\dT/.test(v ?? '') ? new Date(v) : null; return d && !isNaN(d) ? d.toLocaleString('es-ES',{day:'numeric',month:'short',year:'numeric',hour:'2-digit',minute:'2-digit'}) : v; };
  const status = code => '<span class="chip'+tone(code)+'">'+esc(states[code] || 'Estado registrado')+' <small>('+esc(code == null ? 'Sin estado' : code)+')</small></span>';
  function value(v) {
    if (v == null) return '—';
    if (typeof v === 'boolean') return v ? 'Sí (true)' : 'No (false)';
    if (Array.isArray(v)) return v.length ? '<ul>'+v.map(x => '<li>'+value(x)+'</li>').join('')+'</ul>' : 'Sin elementos';
    if (object(v)) return Object.keys(v).length ? '<dl>'+Object.entries(v).map(([k,x]) => '<dt>'+esc(label(k))+'</dt><dd>'+value(x)+'</dd>').join('')+'</dl>' : 'Sin campos';
    return esc(v);
  }
  function advanced(data) {
    let raw;
    try { raw = JSON.stringify(data, null, 2); } catch (_) { raw = 'Detalle no serializable.'; }
    return '<details class="advanced"><summary>Detalles avanzados · JSON</summary><pre>'+esc(raw)+'</pre></details>';
  }
  const section = (title, body) => '<section><h4>'+esc(title)+'</h4>'+body+'</section>';
  function fields(data, keys) {
    return '<dl>'+keys.filter(k => data[k] != null).map(k => '<dt>'+esc(label(k))+'</dt><dd>'+value(data[k])+'</dd>').join('')+'</dl>';
  }
  function table(head, body) {
    return '<div class="table-wrap"><table><thead><tr>'+head.map(h => '<th scope="col">'+esc(h)+'</th>').join('')+'</tr></thead><tbody>'+body.map(row => '<tr>'+row.map(cell => '<td>'+cell+'</td>').join('')+'</tr>').join('')+'</tbody></table></div>';
  }
  function proposalContext(record) {
    const payload = object(record.payload) ? record.payload : {};
    const targets = [...new Set(list(payload.actions).filter(object).map(a => a.target).filter(t => typeof t === 'string' && t))];
    const label = 'Propuesta ' + (record.title ?? payload.title ?? payload.name ?? record.id ?? '—');
    const resource = targets.length === 1 ? targets[0] : (typeof payload.landing === 'string' && targets.length === 0 ? payload.landing : null);
    return resource ? label + ' · ' + resource : label;
  }
  function showProposalFailure(host, record, action, message) {
    // Reload can reorder or hide rows. Attach the alert only to the same record.
    const card = Array.from(host.querySelectorAll('.proposal-card')).find(node =>
      node.dataset.proposalId === String(record.id) && node.dataset.proposalKind === String(record.kind));
    const target = card || host;
    target.querySelector(':scope > [data-proposal-action-error]')?.remove();
    const saved = card?.querySelector('[data-validation-message]')?.textContent;
    if ((action === 'validate' || action === 'validate-apply') && saved === message) return;
    target.insertAdjacentHTML('beforeend',error(message,{context:proposalContext(record),transient:true}));
  }
  function proposal(record, {write = false, index = 0} = {}) {
    const r = record || {}, p = object(r.payload) ? r.payload : {}, result = object(r.result) ? r.result : {}, facts = object(r.facts) ? r.facts : {};
    const aa = list(p.actions).filter(object), diff = list(result.diff || result.validated_diff).filter(object);
    const increase = r.requires_budget_consent === true || aa.some(a => a && a.type === 'increase_budget') || diff.some(d => d && d.action === 'increase_budget');
    const review = r.requires_diff_review === true || aa.some(a => ['set_manual_cpc','enable_ad_group','enable_keyword','enable_ad','set_group_cpc','set_keyword_cpc','add_group_negative','add_negative','edit_rsa','create_asset_link','link_asset','pause_asset_link','enable_asset_link','set_geo_presence','add_location','exclude_location','pause_location','enable_location','set_search_partners','add_schedule_windows','pause_schedule_window','enable_schedule_window','set_criterion_bid','set_campaign_lead_goals'].includes(a.type));
    let html = '<article class="approval-card proposal-card" data-proposal-id="'+esc(r.id ?? '')+'" data-proposal-kind="'+esc(r.kind ?? '')+'"><div class="section-head"><strong>'+esc(r.title ?? p.title ?? p.name ?? 'Propuesta')+'</strong>'+status(r.status)+'</div>';
    html += '<p class="muted">'+esc(when(r.created) ?? 'Sin fecha')+' · ID '+esc(r.id ?? '—')+'</p>';
    const snapshot=list(p.evidence?.keywords).find(x=>x?.snapshot)?.snapshot;
    if(snapshot)html+='<button type="button" class="secondary open-snapshot" data-snapshot="'+esc(snapshot)+'">Ver captura de esta revisión</button><div class="snapshot-result"></div>';
    if (p.revision_of) html += '<p class="muted">Revisión '+esc(p.revision)+' · sustituye '+esc(p.revision_of)+'</p>';
    if (r.status==='SUPERSEDED') html += '<p class="note">Sustituida por '+esc(result.superseded_by||'una revisión')+'; no ejecutable.</p>';
    if (p.objective != null) html += section('Objetivo', value(p.objective));
    if (p.evaluation != null) html += section('Evaluación', value(p.evaluation));
    if (aa.length) html += section('Acciones propuestas','<ol>'+aa.map(a => '<li><strong>'+esc(actions[a.type] || a.type || 'Acción sin especificar')+'</strong>'+fields(a,['target','reason','name','cpc_eur','text','match','daily_eur','strategy','target_cpa','landing','headlines','descriptions','asset_type','asset_resource','description1','description2','header','values','price_type','price_qualifier','language_code','offerings','promotion_target','discount_percent','discount_eur','start_date','end_date'])+'</li>').join('')+'</ol>');
    const lines = items => '<ul>'+list(items).map(x => '<li>'+esc(x)+'</li>').join('')+'</ul>';
    // For a created campaign, what Google holds matters more than what was drafted.
    if (object(result.verification) && list(facts.verification_lines).length) {
      const v = result.verification, wrong = list(v.checks).filter(x => object(x) && x.ok !== true && !x.informative);
      html += section('Comprobado en Google Ads'+(v.checked_at ? ' · '+when(v.checked_at) : ''),lines(facts.verification_lines));
      if (wrong.length) html += table(['Elemento','Aprobado','En Google Ads'],wrong.map(x => [esc(x.item),value(x.expected),x.ok == null ? 'Sin comprobar'+(x.reason ? ': '+esc(x.reason) : '') : value(x.found)]));
      const waiting = list(object(v.eligibility) ? v.eligibility.pending : []);
      if (waiting.length) html += '<details class="evidence"><summary>Revisión de políticas: por resolver ('+esc(waiting.length)+')</summary>'+lines(waiting.map(x => x.item+' · '+({DISAPPROVED:'rechazado',PENDING_REVIEW:'en revisión',LIMITED:'aprobado con restricciones',ELIGIBILITY_UNKNOWN:'sin comprobar'}[x.state] || x.state)+(list(x.topics).length ? ' · '+x.topics.join(', ') : '')))+'</details>';
      if (object(result.exemption) || object(v.eligibility) && v.eligibility.state !== 'ELIGIBLE') html += '<p class="muted">Crear la campaña o aceptar una exención no equivale a que Google apruebe los anuncios.</p>';
    } else if (result.verification != null) html += section('Comprobación guardada',value(result.verification));
    if (result.verification_error != null) html += '<p class="warning">'+esc(result.verification_error)+'</p>';
    if (r.kind === 'plans' || Array.isArray(p.groups)) {
      html += section('Configuración de campaña', fields(p,['name','monthly_budget','max_cpc','landing','geo_ids','negatives']));
      html += list(p.groups).filter(object).map(g => section('Grupo: '+(g.name ?? 'Sin nombre'),fields({...g,keywords:list(g.keywords).map(k => object(k) ? k.text+' · '+({PHRASE:'frase',EXACT:'exacta',BROAD:'amplia'}[k.match] || k.match) : k)},['landing','keywords','headlines','descriptions']))).join('');
    }
    if (list(facts.actions).length) html += '<details class="evidence"><summary>Acciones y requisitos</summary>'+lines(facts.actions.map(a=>[a.action,a.resource,a.expected,'Evidencia: '+(a.evidence.join(' · ')||'sin referencia'),...a.missing].join(' · ')))+'</details>';
    if (list(facts.goal_lines).length) html += section('Objetivos de conversión',lines(facts.goal_lines));
    if (list(facts.keyword_lines).length) html += '<details class="evidence"><summary>Por qué estas keywords ('+esc(facts.keyword_lines.length)+')</summary>'+lines(facts.keyword_lines.map(x => x.replaceAll('**','')))+(list(facts.excluded_lines).length ? '<p class="muted">El resto del estudio</p>'+lines(facts.excluded_lines) : '')+'</details>';
    if (diff.length) html += section('Diferencias validadas',table(['Acción','Campaña / recurso','Antes','Después','Justificación'],diff.map(d => [esc(actions[d.action] || d.action),value(d.campaign)+(d.campaign_status != null ? ' · '+value(d.campaign_status) : '')+'<br>'+value(d.target),value(d.before),value(d.after),value(d.reason)+(list(d.warnings).length ? value(d.warnings) : '')])));
    if (result.exposure != null) html += section('Exposición presupuestaria',value(result.exposure)+'<p class="muted">Estimación conservadora; no es un límite de facturación de Google Ads.</p>');
    if (result.validation_error != null) html += error(result.validation_error,{context:proposalContext(r),validation:true})+'<p class="muted">Revisa el recurso, el campo indicado y los permisos. Corrige o prepara otra propuesta antes de volver a validar; validar no modifica Ads.</p>';
    if (object(result.policy)) html += '<p class="warning">Google rechaza '+esc(result.policy.violations)+' textos por política ('+esc(list(result.policy.policies).join('; '))+'); en '+esc(result.policy.exemptible)+' admite solicitar exención.</p>';
    if (object(result.exemption)) html += '<p class="warning">Esta campaña lleva una solicitud de exención autorizada. Aplicarla la envía a Google junto con la campaña pausada.</p>';
    if (result.message != null) html += section('Resultado registrado',value(result.message));
    if (review) html += '<p class="warning">Requiere revisar el diff vigente y confirmarlo individualmente. No se ejecuta mediante autorización general del chat ni delegación de campaña.</p>';
    if (increase) html += '<p class="warning">Aumento de presupuesto: requiere consentimiento humano explícito y exacto tras revisar las diferencias. La validación no autoriza la ejecución.</p>';
    if (r.status === 'REVIEW_REQUIRED') html += '<p class="warning">El resultado requiere revisión. No se ha confirmado que todos los cambios estén aplicados correctamente; consulta las evidencias antes de actuar.</p>';
    if (['DRAFT','VALIDATED'].includes(r.status)) html += '<p class="muted">Este estado no acredita aplicación de cambios en Google Ads.</p>';
    if (r.status === 'APPLIED') html += '<p class="muted">Aplicación registrada; no equivale a verificación actual.</p>';
    if (r.execution_note != null) html += '<p class="muted">'+esc(r.execution_note)+'</p>';
    if (r.legacy) html += '<p class="warning">Registro histórico sin atribución confirmada. Acciones no disponibles.</p>';
    const disabled = write === true ? '' : ' disabled', data = ' data-i="'+esc(index)+'"';
    if (!r.legacy && ['DRAFT','VALIDATED'].includes(r.status)) {
      html += '<div class="actions"><button type="button" class="secondary chat-validate"'+data+'>Validar en Google · sin cambios</button><button type="button" class="secondary chat-revise"'+data+'>Editar borrador</button>';
      if (object(result.policy) || object(result.exemption)) html += '<button type="button" class="secondary chat-policy"'+data+'>Revisar infracciones de política</button>';
      if (!increase && !review && !object(result.exemption)) html += '<button type="button" class="primary chat-run"'+data+disabled+'>Autorizar validación y ejecución</button>';
      if (r.status === 'VALIDATED') {
        // Never reconstruct, trim, or prefill the backend's exact consent phrase.
        if (typeof r.confirmation === 'string') html += '<label>Escribe exactamente: <code>'+esc(r.confirmation)+'</code><input class="chat-confirm"'+data+' type="text" autocomplete="off"'+disabled+'></label><button type="button" class="danger chat-apply"'+data+disabled+'>Aplicar con confirmación exacta</button>';
        else html += '<p class="warning">Confirmación exacta no disponible; no se ofrece aplicación directa.</p>';
      }
      html += '</div>';
      if (write !== true) html += '<p class="muted">Solo lectura: la ejecución está desactivada.</p>';
    }
    if (r.verifiable === true) html += '<div class="actions"><button type="button" class="secondary chat-verify" data-i="'+esc(index)+'">Volver a comprobar en Google Ads · solo lectura</button></div>';
    return html + advanced(r)+'</article>';
  }
  function metadata(r) {
    return '<p class="muted">ID: '+esc(r.id ?? '—')+' · Fecha guardada: '+esc(r.created ?? '—')+' · Generado: '+esc(r.generated_at ?? '—')+' · Fuente: '+esc(r.source ?? '—')+'</p>'+(r.period != null ? section('Periodo',value(r.period)) : '')+'<p class="muted">Evidencia histórica guardada; no representa el estado actual de Google Ads.</p>';
  }
  function diagnosis(result) {
    const r = result || {}, current = object(r.current) ? r.current : {}, previous = object(r.previous) ? r.previous : {};
    const keys = Array.from(new Set([...Object.keys(current),...Object.keys(previous)]));
    let html = '<article class="diagnosis"><h3>'+ (r.scope==='measurement'?'Diagnóstico de medición guardado':'Diagnóstico guardado')+'</h3>'+metadata(r);
    if(r.scope!=='measurement'||keys.length) html += section('Indicadores',table(['Indicador','Periodo guardado','Periodo anterior'],keys.map(k => [esc(label(k)),value(current[k]),value(previous[k])])));
    if (r.previous_period != null) html += section('Periodo anterior',value(r.previous_period));
    if (r.lag_days != null) html += '<p>Retraso de conversión considerado (días): '+value(r.lag_days)+'</p>';
    html += section('Señales detectadas', rows(Array.isArray(r.flags) ? {items:r.flags} : r.flags || {items:[]}));
    if (object(r.integrated)) {
      const m = r.integrated, sourceNames = {conversions:'Acciones de conversión Ads',goals:'Objetivos de campaña',goal_config:'Configuración efectiva de objetivos',account_goals:'Objetivos de cuenta',conversion_breakdown:'Desglose de conversiones',ga4:'GA4 Data',ga4_key_events:'GA4 Admin',gtm_live:'Tag Manager publicado',ga4_metadata:'Metadatos GA4',campaign_config:'Campañas',ads_link:'Vinculación directa GA4–Ads',auto_tagging:'Etiquetado automático'};
      const sourceStates = {read_ok:'Leído en la captura',error:'Error de lectura',not_available:'No disponible'};
      html += section('Medición y cobertura multicanal',
        '<p class="muted">Evidencia guardada, no conexión en vivo ni validación de recepción de leads.</p>'+
        table(['Fuente','Estado en la captura'],Object.entries(m.sources || {}).map(([key,state])=>[esc(sourceNames[key] || label(key)),esc(sourceStates[state] || state)]))+
        fields(m,['ads_period','ga4_period','measurement_declared_at_capture','measurement_actions_received','ga4_coverage','gtm_counts','ads_link','auto_tagging','effective_goals_coverage','seo','cro','errors']));
    }
    html += section('Datos disponibles','<ul>'+Object.entries(r.datasets || {}).map(([key,count]) => '<li><button type="button" class="secondary" data-dataset="'+esc(key)+'">'+esc(label(key))+' ('+esc(count)+')</button></li>').join('')+'</ul>');
    if (r.candidates) html += section('Candidatos guardados',rows(r.candidates));
    if (r.errors && Object.keys(r.errors).length) html += section('Incidencias de fuentes',value(r.errors));
    if (r.term_summary != null) html += section('Resumen de términos',value(r.term_summary));
    if (r.term_retention?.stored_raw === false) html += '<p class="muted">Términos: '+esc(r.term_retention.rows_received)+' filas capturadas; solo se conservan métricas agregadas. Para revisar términos individuales, ejecuta una captura local nueva.</p>';
    return html+advanced(r)+'</article>';
  }
  function flatten(data, prefix = '', out = Object.create(null)) {
    if (object(data) && Object.keys(data).length) {
      Object.entries(data).forEach(([k,v]) => flatten(v,prefix ? prefix+'.'+k : k,out));
    } else out[prefix || 'value'] = data;
    return out;
  }
  function currencyFor(page, items) {
    return page.currency_code ?? page.currencyCode ?? page.currency ?? page.account?.currencyCode ?? items.find(x => x && (x.customer?.currencyCode || x.account?.currencyCode))?.customer?.currencyCode ?? items.find(x => x && x.account?.currencyCode)?.account?.currencyCode;
  }
  function metric(v, key, currency) {
    const leaf = key.split('.').pop();
    const micros = ['costMicros','averageCpc','costPerConversion','amountMicros','targetCpaMicros'].includes(leaf);
    if (micros && v !== null && v !== '' && v !== undefined && Number.isFinite(Number(v))) {
      const n = Number(v)/1000000;
      let amount = n.toLocaleString('es-ES',{maximumFractionDigits:6});
      if (currency) {
        try { amount = n.toLocaleString('es-ES',{style:'currency',currency,maximumFractionDigits:6}); }
        catch (_) { amount += ' '+currency; }
      } else amount += ' (moneda de la cuenta no indicada)';
      return esc(amount);
    }
    return value(v);
  }
  function rows(page) {
    const outer = page || {}, p = object(outer.rows) ? outer.rows : outer;
    const items = Array.isArray(p) ? p : list(p.items), flat = items.map(x => flatten(x));
    const columns = Array.from(new Set(flat.flatMap(x => Object.keys(x)))), currency = currencyFor(outer,items);
    const heading = k => k.split('.').map(label).join(' · ');
    let html = '<div class="dataset-page">';
    if (outer.available === false) html += '<p class="warning">Dataset no disponible en este diagnóstico guardado.</p>';
    html += '<p class="muted">Total: '+esc(p.total ?? items.length)+' · Desplazamiento (offset): '+esc(p.offset ?? 0)+' · Límite: '+esc(p.limit ?? items.length)+'</p>';
    if (outer.dataset != null) html += '<p>Dataset: '+esc(outer.dataset)+'</p>';
    if (p.source || outer.source) html += '<p class="muted">Fuente: '+esc(p.source ?? outer.source)+'</p>';
    html += items.length ? table(columns.map(heading),flat.map(x => columns.map(k => metric(x[k],k,currency)))) : '<p>Sin filas en esta página.</p>';
    if (p.has_more === true || p.next_cursor != null || p.next_offset != null) html += '<p class="muted">Hay más resultados; se muestran solo los datos de esta página.</p>';
    return html+'</div>';
  }
  function evidenceIDs(e) {
    if (!object(e) && !Array.isArray(e)) return value(e);
    const found = [];
    function walk(v, path) {
      if (Array.isArray(v)) v.forEach(x => walk(x,path));
      else if (object(v)) Object.entries(v).forEach(([k,x]) => walk(x,path ? path+'.'+k : k));
      else if (/(^|[._])(id|ids)$|_id$|^references\./.test(path)) found.push(esc(path)+': '+value(v));
    }
    walk(e,'');
    return found.length ? found.join('<br>') : 'Sin ID de evidencia registrado';
  }
  function trace(result) {
    const r = result || {};
    const telemetry = list(r.tools).find(t => t.tool === 'provider_usage' && t.status === 'ok')?.evidence;
    const u = telemetry?.usage;
    const fields = [['Llamadas al proveedor', u?.calls], ['Tokens de entrada', u?.input_count], ['Tokens de salida', u?.output_count], ['Tokens en caché', u?.cached_input_count], ['Bytes de solicitudes JSON', u?.request_bytes], ['Bytes de esquemas de herramientas', u?.tool_schema_bytes]];
    const routing = telemetry?.routing;
    const count = list(telemetry?.tools_offered_per_call).map(n => n == null ? '—' : value(n)).join(' → ');
    const usage = object(u) ? section('Consumo IA del turno',table(['Indicador','Valor'],fields.map(([k,v])=>[esc(k),v == null ? 'No informado' : value(v)]))+(object(routing) ? '<p class="muted">Enrutamiento: '+value(routing.mode)+' · Grupos iniciales: '+value(list(routing.initial_groups).join(', '))+' · Grupos finales: '+value(list(routing.final_groups).join(', '))+' · Catálogo: '+value(routing.catalog_tools)+' · Mensajes antiguos omitidos: '+value(routing.history_messages_omitted)+'</p>' : '')+(count ? '<p class="muted">Herramientas ofrecidas por llamada: '+count+'</p>' : '')+'<p class="muted">Contadores informados por el proveedor; bytes no equivalen a tokens ni coste facturado. Un contador incompleto no se presenta como cero.</p>') : '';
    return '<article class="trace"><h3>Traza del turno</h3>'+metadata(r)+(r.status != null ? status(r.status) : '')+usage+table(['Herramienta','Estado registrado','Fecha','IDs de evidencia'],list(r.tools).map(t => [esc(t.tool),status(t.status),value(t.created),evidenceIDs(t.evidence)]))+(list(r.references).length ? section('Referencias guardadas',evidenceIDs(r.references)) : '')+advanced(r)+'</article>';
  }
  function error(message,{context,validation=false,transient=false}={}) {
    return '<div class="error" role="alert"'+(transient?' data-proposal-action-error':'')+'><strong>No se pudo completar la operación.</strong>'
      +(context?'<p class="muted">'+esc(context)+'</p>':'')
      +'<p'+(validation?' data-validation-message':'')+'>'+esc(message == null ? 'No se ha recibido un detalle adicional.' : message)+'</p></div>';
  }
  function measurementInventory(data) {
    const d = object(data) ? data : {}, gtm = object(d.gtm) ? d.gtm : {}, ga4 = object(d.ga4) ? d.ga4 : {}, ads = object(d.ads) ? d.ads : {};
    const stateNames = {comprobado:'Comprobado', pendiente:'Pendiente', conflicto:'En conflicto'};
    const entities = (snapshot) => {
      if (!object(snapshot)) return '<p class="warning">Sin datos de contenedor.</p>';
      let out = '';
      if (list(snapshot.tags).length) out += '<h5>Etiquetas</h5>'+table(['Nombre','Tipo','Estado','Activadores','Destino GA4','Variables'],list(snapshot.tags).map(t => [esc(t.name),esc(t.type_label||t.type),t.paused?'En pausa':'Activa',esc(list(t.firingTriggerId).join(', ')),esc(t.measurement_id||'—'),esc(list(t.referenced_variables).join(', '))]));
      if (list(snapshot.triggers).length) out += '<h5>Activadores</h5>'+table(['Nombre','Tipo','Eventos'],list(snapshot.triggers).map(t => [esc(t.name),esc(t.type_label||t.type),esc([...list(t.event_names),...list(t.regex_patterns)].join(', ')||t.event_name||'—')]));
      if (list(snapshot.variables).length) out += '<h5>Variables</h5>'+table(['Nombre','Tipo'],list(snapshot.variables).map(v => [esc(v.name),esc(v.type_label||v.type)]));
      if (snapshot.truncated) out += '<p class="muted">Lista parcial: se alcanzó el límite de lectura.</p>';
      return out || '<p class="muted">Sin etiquetas, activadores ni variables.</p>';
    };
    let html = '<article class="diagnosis measurement-inventory"><h3>Inventario de medición · solo lectura</h3>';
    html += '<p class="muted">Generado: '+esc(d.generated_at ?? '—')+' · Periodo: '+esc(d.period_days ?? '—')+' días · No requiere proveedor de IA.</p>';
    const pub = object(gtm.published) ? gtm.published : null;
    html += section('GTM · versión publicada y workspaces',
      '<p>Cuenta: '+esc(gtm.account || '—')+' · Contenedor: '+esc(gtm.container || '—')+'</p>'+
      (pub ? '<p><strong>Publicado</strong> · versión '+esc(pub.version)+' · '+esc(pub.name)+' · etiquetas '+esc(pub.counts?.tags)+' · activadores '+esc(pub.counts?.triggers)+' · variables '+esc(pub.counts?.variables)+'</p>'+entities(pub)
           : '<p class="warning">'+esc(gtm.errors?.published || gtm.errors?.config || 'Sin versión publicada legible.')+'</p>')+
      list(object(gtm.workspaces) ? gtm.workspaces.rows : []).map(w => '<details class="advanced"><summary>Workspace '+esc(w.name||w.workspace_id)+' (sin publicar)</summary>'+(w.error ? '<p class="warning">'+esc(w.error)+'</p>' : entities(w))+'</details>').join('')+
      (object(gtm.workspaces) && gtm.workspaces.truncated ? '<p class="muted">Lista de workspaces parcial.</p>' : '')+
      '<p class="muted">Publicado, en workspace y borrador local son estados distintos. No se vuelca código personalizado ni valores de parámetros.</p>');
    const observed = object(ga4.observed) ? ga4.observed : {};
    const obsStatus = {rows:'Eventos observados', zero:'Eventos con recuento cero', no_rows:'Sin filas en el periodo', error:'Fallo de consulta'}[observed.status] || 'No disponible';
    html += section('GA4 · eventos observados, eventos clave y Ads',
      '<p>Propiedad: '+esc(ga4.property || '—')+' · Lectura: '+esc(observed.read_at ?? '—')+'</p>'+
      '<p class="muted">Observado: '+esc(obsStatus)+(observed.status==='error'&&observed.detail?' · '+esc(observed.detail):'')+'. Cero, ausencia de filas y fallo de consulta no son lo mismo.</p>'+
      (list(observed.rows).length ? table(['Evento','Eventos','Eventos clave'],list(observed.rows).map(e => [esc(e.event),esc(e.eventCount),esc(e.keyEvents)])) : '')+
      (list(object(ga4.key_events) ? ga4.key_events.rows : []).length ? '<h5>Eventos clave registrados (Admin API)</h5>'+table(['Evento','Recuento'],list(ga4.key_events.rows).map(e => [esc(e.eventName),esc(e.countingMethod)])) : '<p class="muted">Sin eventos clave legibles.</p>'));
    html += section('Acciones de conversión Ads', list(ads.rows).length ? table(['Acción','Recurso','Categoría','Estado','Primaria'],list(ads.rows).map(a => [esc(a.name),esc(a.resourceName),esc(a.category),esc(a.status),a.primaryForGoal?'Sí':'No'])) : '<p class="muted">'+esc(ads.detail || 'Sin acciones legibles.')+'</p>');
    const chain = object(d.diagnostic_chain) ? d.diagnostic_chain : {};
    html += section('Cadena señal → activador → etiqueta → destino → observado → clave → Ads',
      (chain.destination_event ? '<p>Señal '+esc(chain.event_name)+' → evento GA4 '+esc(chain.destination_event)+(chain.destination_event_source?' · '+esc(chain.destination_event_source):'')+'</p>' : '')+
      (list(chain.steps).length ? '<ol class="measurement-chain">'+list(chain.steps).map(s => '<li><strong>'+esc(s.name)+'</strong> <span class="chip">'+esc(stateNames[s.state]||s.state)+'</span><br><span class="muted">'+esc(s.detail)+'</span></li>').join('')+'</ol>' : '<p class="muted">Sin cadena disponible.</p>')+
      '<p class="muted">'+esc(chain.note || 'El inventario por sí solo no certifica el recorrido.')+'</p>');
    if (list(d.local_drafts).length) html += section('Borradores locales (sin escribir en Google)', table(['Tipo','Valor','Estado'],list(d.local_drafts).map(x => [esc(x.kind),esc(x.value),esc(x.status)])));
    html += '<p class="note">'+esc(d.note ?? '')+'</p>'+advanced(d);
    return html+'</article>';
  }
  // Safe, intentionally limited Markdown for model answers. Never interpret HTML,
  // links, images, JS or remote embeds; only generate fixed structural tags.
  function chatText(text) {
    const lines=String(text??'').replace(/\r\n?/g,'\n').split('\n');
    const inline=v=>esc(v).replace(/`([^`\n]+)`|\*\*([^*\n]+)\*\*/g,(_,code,bold)=>code!==undefined?'<code>'+code+'</code>':'<strong>'+bold+'</strong>');
    const cells=line=>line.trim().replace(/^\||\|$/g,'').split('|').map(v=>v.trim());
    const separator=line=>line && line.includes('|') && cells(line).every(v=>/^:?-{3,}:?$/.test(v));
    let out='',i=0;
    while(i<lines.length){
      const l=lines[i];
      if(!l.trim()){i++;continue}
      if(/^\s*```/.test(l)){
        const block=[];i++;while(i<lines.length&&!/^\s*```/.test(lines[i]))block.push(lines[i++]);
        if(i<lines.length)i++;out+='<pre><code>'+esc(block.join('\n'))+'</code></pre>';continue
      }
      const heading=l.match(/^\s*(#{1,6})\s+(.+)$/);
      if(heading){const level=Math.min(4,heading[1].length+2);out+='<h'+level+'>'+inline(heading[2])+'</h'+level+'>';i++;continue}
      if(l.includes('|')&&separator(lines[i+1])){
        const header=cells(l),rows=[];i+=2;
        while(i<lines.length&&lines[i].includes('|')&&lines[i].trim()&&cells(lines[i]).length===header.length)rows.push(cells(lines[i++]));
        out+='<div class="table-wrap"><table><thead><tr>'+header.map(v=>'<th>'+inline(v)+'</th>').join('')+'</tr></thead><tbody>'+rows.map(r=>'<tr>'+r.map(v=>'<td>'+inline(v)+'</td>').join('')+'</tr>').join('')+'</tbody></table></div>';continue
      }
      const bullet=l.match(/^\s*([-*]|\d+\.)\s+(.+)$/);
      if(bullet){
        const ordered=/\d/.test(bullet[1]),tag=ordered?'ol':'ul';out+='<'+tag+'>';
        while(i<lines.length){const match=lines[i].match(/^\s*([-*]|\d+\.)\s+(.+)$/);if(!match||/\d/.test(match[1])!==ordered)break;out+='<li>'+inline(match[2])+'</li>';i++}
        out+='</'+tag+'>';continue
      }
      out+='<p>'+inline(l)+'</p>';i++;
    }
    return out;
  }
  // Per-workspace lazy load with shared in-flight promises and revision
  // counters: a refresh during a request queues one fresh read, never a write.
  function lazyPanels(load, valid) {
    const versions=new Map(), ready=new Map(), pending=new Map();
    const version=k=>versions.get(k)||0;
    async function show(k) {
      if(!valid() || ready.get(k)===version(k))return;
      if(pending.has(k)) {
        try{await pending.get(k)}catch(_){}
        if(valid() && ready.get(k)!==version(k))return show(k);
        return;
      }
      const v=version(k);
      const job=Promise.resolve().then(()=>valid()&&load(k));
      pending.set(k,job);
      try { await job; if(valid())ready.set(k,v); }
      catch (_) { if(valid())ready.set(k,v); } // panel renderer shows its error; refresh retries
      finally { if(pending.get(k)===job)pending.delete(k); }
    }
    function invalidate(keys) { for(const k of keys)versions.set(k,version(k)+1); }
    return Object.freeze({show,invalidate});
  }
  return Object.freeze({proposal,diagnosis,rows,trace,error,chatText,lazyPanels,measurementInventory,showProposalFailure,when,stateName});
});
