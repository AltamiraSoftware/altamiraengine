// Google Ads policy rejections: what was rejected, why, and the supervised request.
const policyStates={PREPARED:'Preparada, sin autorizar',AUTHORIZED:'Autorizada: se enviará al validar',VALIDATED:'Aceptada en la validación',SENDING:'En envío',SENT:'Enviada con la campaña',UNCERTAIN:'Resultado sin confirmar',SUPERSEDED:'Sustituida',CANCELLED:'Cancelada',EXPIRED:'Caducada'};
function policyPanel(r){
 if(r.decision==='NOT_RECORDED')return '<p class="note">'+esc(r.reason)+'</p>';
 const x=r.exemption,marks={OK:'Correcto',REVIEW:'Revisar',BLOCK:'Impide la solicitud'};
 let html='<h4>Infracciones de política ('+esc(r.findings.length)+')</h4><ul class="policy-findings">'+r.findings.map(f=>'<li><strong>'+esc('Op. '+(f.operation??'—')+' · '+(f.resource||f.operation_type)+' · '+f.label)+'</strong> <span class="chip '+(f.exemptible?'wait':'bad')+'">'+(f.exemptible?'Exención posible':'Hay que cambiarlo')+'</span><br><small>'+esc(f.policy)+(f.description?' · '+esc(f.description):'')+'</small></li>').join('')+'</ul>'+
  '<h4>Auditoría de cumplimiento</h4><ul class="policy-checks">'+r.checks.map(k=>'<li><span class="chip '+({OK:'good',REVIEW:'wait',BLOCK:'bad'}[k.state])+'">'+marks[k.state]+'</span> '+esc(k.text)+(k.items.length&&k.state!=='OK'?'<br><small>'+esc(k.items.join(' · '))+'</small>':'')+'</li>').join('')+'</ul><p class="note">'+esc(r.note)+'</p>';
 if(r.decision!=='REVIEWABLE')return html+'<p class="warning">No se puede solicitar exención para esta revisión. Edita el borrador: cambia o quita los textos señalados.</p>';
 if(x)html+='<p><strong>Solicitud:</strong> '+esc(policyStates[x.status]||x.status)+(x.expires?' · caduca '+esc(AltamiraView.when(x.expires)):'')+' · <code>'+esc(x.fingerprint.slice(0,12))+'</code></p>';
 if(x&&x.status==='PREPARED')return html+'<form class="form policy-authorize"><p>Autorizas enviar a Google las claves de estas '+esc(r.findings.length)+' infracciones, solo con esta revisión y durante 24 horas. Todavía no se envía nada: el envío ocurre cuando pulses <strong>Validar en Google</strong>.</p><label>Escribe exactamente: <code>'+esc(r.confirmation)+'</code><input name="confirm" autocomplete="off" required></label><button class="danger" type="submit">Autorizar solicitud de exención</button> <button class="secondary policy-cancel" type="button">Cancelar</button></form>';
 if(x&&['AUTHORIZED','VALIDATED'].includes(x.status))return html+'<button class="secondary policy-cancel" type="button">Cancelar exención</button>';
 if(x&&['SENDING','SENT','UNCERTAIN'].includes(x.status))return html;
 return html+'<form class="form policy-prepare"><h4>Preparar solicitud</h4>'+Object.entries(r.declarations).map(([k,v])=>'<label class="checkline"><input type="checkbox" name="'+esc(k)+'"> '+esc(v)+'</label>').join('')+'<label>Por qué procede (registro local; Google no lo recibe)<textarea name="justification" minlength="20" maxlength="500" rows="3" required></textarea></label><button class="secondary" type="submit">Preparar sin enviar</button></form>';
}
async function policyReview(host,cid,mine,rec,reload){
 const valid=()=>mine===seq&&cid===current&&host.isConnected;
 host.innerHTML='<p class="muted">Leyendo infracciones guardadas…</p>';
 const draw=r=>{
  if(!valid())return;host.innerHTML=policyPanel(r);
  const send=(path,body)=>api('/api/policy/'+path,{client:cid,id:rec.id,...body});
  const prepare=host.querySelector('.policy-prepare'),allow=host.querySelector('.policy-authorize'),cancel=host.querySelector('.policy-cancel');
  if(prepare)prepare.onsubmit=ev=>{ev.preventDefault();run(ev.submitter,async()=>draw(await send('prepare',{declarations:Object.fromEntries(Object.keys(r.declarations).map(k=>[k,prepare.elements[k].checked])),justification:prepare.elements.justification.value})))};
  if(allow)allow.onsubmit=ev=>{ev.preventDefault();run(ev.submitter,async()=>{draw(await send('authorize',{fingerprint:r.exemption.fingerprint,confirm:allow.elements.confirm.value}));notify('Exención autorizada. No se ha enviado nada todavía.')})};
  if(cancel)cancel.onclick=()=>run(cancel,async()=>{await send('cancel',{});notify('Solicitud cancelada');await reload()});
 };
 try{draw(await api('/api/policy?'+new URLSearchParams({client:cid,id:rec.id,kind:rec.kind})))}catch(e){if(valid())err(host,e)}
}
