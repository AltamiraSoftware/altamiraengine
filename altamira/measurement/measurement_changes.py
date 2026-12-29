"""Explicit, account-bound measurement proposals. No deletes or automatic writes.
Only marks an observed successful lead event as GA4 key event, or publishes an
already-created GTM version with narrowly supported changes, after human review.
"""
import hashlib
import json
from contextlib import closing
import re
import uuid
from datetime import datetime,timezone,timedelta
from urllib.parse import urlencode
from altamira.core import engine as e
from altamira.measurement import measurement as m
from altamira.measurement import measurement_ads_conversions as mads
from altamira.ai import turn_store

TTL=timedelta(minutes=30)
SUCCESS_EVENTS={'generate_lead','form_submit_success','contact_form_success','lead_confirmed','appointment_booked','booking_confirmed','form_success','contact_success'}

# Only these custom dimensions can ever be created from the assistant: a fixed,
# allowlisted list of non-personal, non-health EVENT-scope parameters. Anything
# else — and especially a USER-scope dimension — is rejected before any remote
# call, because that is where personal data ends up.
ALLOWED_CUSTOM_DIMENSIONS={
    'EVENT:formulario':'Formulario',
    'EVENT:tipo_pagina':'Tipo de página',
    'EVENT:modalidad':'Modalidad',
    'EVENT:canal_contacto':'Canal de contacto',
}
_DIMENSION_VALUE=re.compile(r'^(EVENT):([a-z][a-z0-9_]{1,40})$')
# 'EVENT:servicio_solicitado' queda fuera de los pilotos: un nombre permitido puede
# transportar información de salud si la web envía el servicio o el motivo concreto.
VALUES_WARNING=('El nombre está en la lista permitida, pero los VALORES los envía la web: si el sitio puede '
                'incluir servicio, motivo de consulta o cualquier dato personal o de salud en ese parámetro, '
                'no se crea la dimensión.')

def now():return datetime.now(timezone.utc)
def stamp():return now().isoformat()
def digest(value):return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()).hexdigest()

def scope(c):
    return {'customer':turn_store.customer(c),'ga4':str(c.get('ga4_property','')),'gtm_account':str(c.get('gtm_account','')),'gtm_container':str(c.get('gtm_container',''))}

def parent(c):
    return 'accounts/'+m.numeric(c.get('gtm_account',''),'GTM Account ID')+'/containers/'+m.numeric(c.get('gtm_container',''),'GTM Container ID')

def gtm_versions(c):
    out=m.get(m.GTM+parent(c)+'/version_headers?includeDeleted=false')
    return {'rows':[{k:r[k] for k in ('containerVersionId','name','numTags','numTriggers','numVariables') if k in r}
                    for r in out.get('containerVersionHeader',[])[:100] if not r.get('deleted')],
            'truncated':bool(out.get('nextPageToken')) or len(out.get('containerVersionHeader',[]))>100}

def gtm_workspaces(c):
    out=m.get(m.GTM+parent(c)+'/workspaces')
    return {'rows':[{k:r[k] for k in ('workspaceId','name') if k in r} for r in out.get('workspace',[])[:100]],
            'truncated':bool(out.get('nextPageToken')) or len(out.get('workspace',[]))>100,
            'note':'Solo inventario. Crear versión consume el workspace en Google; esta herramienta no lo hace.'}

def _version(c,ident=None):
    base=parent(c)
    url=m.GTM+base+('/versions:live' if ident is None else '/versions/'+m.numeric(ident,'ID de versión'))
    raw=m.get(url)
    if not isinstance(raw,dict) or raw.get('deleted') or raw.get('path')!=base+'/versions/'+str(raw.get('containerVersionId','')) or not raw.get('fingerprint'):
        raise e.Problem('Versión GTM no verificable.')
    if ident is not None and str(raw['containerVersionId'])!=str(ident):raise e.Problem('Versión GTM no coincide.')
    # Publication is restricted to the authorized sandbox container, not any container.
    account=str(c.get('gtm_account',''));container=str(c.get('gtm_container',''))
    if str(raw.get('accountId',account))!=account or str(raw.get('containerId',container))!=container:
        raise e.Problem('La versión no pertenece al contenedor de prueba autorizado.')
    if ident is not None and str(ident) not in {str(r['containerVersionId']) for r in gtm_versions(c)['rows']}:
        raise e.Problem('La versión no figura en el contenedor autorizado; no se publica.')
    return raw

ENTITIES={'tag':'tagId','trigger':'triggerId','variable':'variableId','folder':'folderId','builtInVariable':'type',
          'customTemplate':'templateId','zone':'zoneId','client':'clientId','transformation':'transformationId'}
SAFE_TAGS={'gaawe','googtag','gaawc'}
SAFE_TRIGGERS={'customEvent','pageview','domReady','windowLoaded'}
def _entities(raw,key,idkey):
    result={}
    for entity in raw.get(key,[]):
        ident=str(entity.get(idkey,''))
        if not ident or ident in result:raise e.Problem('Inventario GTM ambiguo.')
        result[ident]=entity
    return result

def _entity_content(entity):
    # GTM may replace administrative fingerprints/path when versioning an unchanged entity.
    return {k:v for k,v in entity.items() if k not in ('path','fingerprint','tagManagerUrl','workspaceId','accountId','containerId')}

def compare_versions(c,ident):
    live=_version(c);target=_version(c,ident)
    if live['containerVersionId']==target['containerVersionId']:raise e.Problem('Esa versión ya está publicada.')
    changes=[];blockers=[]
    # No hidden changes to unknown resource collections or container configuration.
    meta={'path','accountId','containerId','containerVersionId','name','description','deleted','fingerprint','tagManagerUrl'}
    for key in set(live)|set(target):
        if key in meta or key in ENTITIES:continue
        if key=='container':
            if _entity_content(live.get(key,{ }))!=_entity_content(target.get(key,{ })):blockers.append('Configuración del contenedor modificada.')
        elif live.get(key)!=target.get(key):blockers.append('Campo de versión no soportado: '+key)
    for key,idkey in ENTITIES.items():
        before=_entities(live,key,idkey);after=_entities(target,key,idkey)
        if set(before)-set(after):blockers.append('Eliminación de entidades '+key+' bloqueada.')
        for eid,value in after.items():
            previous=before.get(eid)
            if previous is not None and _entity_content(previous)==_entity_content(value):continue
            changes.append({'entity':key,'id':eid,'operation':'add' if previous is None else 'change',
                            'name':str(value.get('name',''))[:100],'type':str(value.get('type',''))[:80]})
            if key=='tag':
                if value.get('type') not in SAFE_TAGS or (previous and previous.get('type')!=value.get('type')):
                    blockers.append('Etiqueta de tipo no admitido o cambio de tipo.')
                # Disabling an existing tag also changes collection; require manual review outside this tool.
                if previous and value.get('paused') is True and previous.get('paused') is not True: blockers.append('Desactivación de etiqueta bloqueada.')
            elif key=='trigger':
                if value.get('type') not in SAFE_TRIGGERS or (previous and previous.get('type')!=value.get('type')):
                    blockers.append('Activador no admitido o cambio de tipo.')
            else:blockers.append('Cambio en '+key+' requiere revisión y publicación manual en GTM.')
    if not changes:blockers.append('No se detectó un cambio de medición compatible.')
    if len(changes)>25:blockers.append('Demasiados cambios para una revisión segura.')
    return {'live_version':str(live['containerVersionId']),'target_version':str(target['containerVersionId']),
            'live_digest':digest(live),'target_digest':digest(target),'remote_fingerprint':target['fingerprint'],
            'changes':changes[:25],'blockers':list(dict.fromkeys(blockers)),
            'note':'Resumen sin código ni parámetros. Revisa los valores exactos, Preview, consentimiento, destinos y ausencia de PII en Google Tag Manager antes de aprobar.'}

def key_preview(c,event):
    if event not in SUCCESS_EVENTS:raise e.Problem('Solo nombres genéricos de éxito de lead admitidos; clics, page_view y datos clínicos no son conversiones certificables.')
    prop=m.numeric(c.get('ga4_property',''),'GA4 Property ID')
    current=m.key_events(c)
    if current['truncated']:raise e.Problem('Inventario GA4 incompleto.')
    if any(x.get('eventName')==event for x in current['rows']):raise e.Problem('El evento ya está marcado como clave.')
    out=e.request('https://analyticsdata.googleapis.com/v1beta/properties/'+prop+':runReport',
                  {'dateRanges':[{'startDate':'30daysAgo','endDate':'yesterday'}],'dimensions':[{'name':'eventName'}],
                   'metrics':[{'name':'eventCount'}],'dimensionFilter':{'filter':{'fieldName':'eventName','stringFilter':{'matchType':'EXACT','value':event,'caseSensitive':True}}},
                   'limit':'5','returnPropertyQuota':True},{'Authorization':'Bearer '+e.token()})
    rows=out.get('rows',[])
    if len(rows)!=1 or rows[0].get('dimensionValues',[{}])[0].get('value')!=event:
        raise e.Problem('Evento no encontrado de forma inequívoca en GA4 en 30 días.')
    try:count=int(rows[0]['metricValues'][0]['value'])
    except (ValueError,TypeError,KeyError,IndexError):raise e.Problem('Evento sin recuento verificable.') from None
    if count<=0:raise e.Problem('Sin recepción observada del evento.')
    return {'event':event,'observed_count':count,'period':'30 días completos','countingMethod':'ONCE_PER_EVENT',
            'inventory_digest':digest(sorted(current['rows'],key=lambda x:x.get('name',''))),
            'note':'El recuento no certifica que sea un lead. Comprueba éxito real, deduplicación, consentimiento y ausencia de datos personales antes de aprobar.'}

SCOPE_REQUIREMENTS = {
    'inventory': ('tagmanager.readonly', 'analytics.readonly'),
    'gtm_workspace_edit': ('tagmanager.edit.containers',),
    'gtm_create_version': ('tagmanager.edit.containerversions',),
    'gtm_publish': ('tagmanager.publish',),
    'ga4_key_event': ('analytics.edit',),
    'ga4_web_stream': ('analytics.edit',),
    'ga4_event_rule': ('analytics.edit',),
    'ga4_custom_dimension': ('analytics.edit',),
    'ga4_ads_link': ('analytics.edit',),
    'ads_conversion_import': ('ads.edit',),
}

# Creating an event rule, receiving the event from the web, marking it as key and
# importing it into Ads are four different operations. A granted OAuth scope does
# not by itself demonstrate effective permission over the resource.
OPERATIONS = (
    ('ga4_event_rule', 'Crear o ajustar una regla de evento en GA4', 'analytics.edit', 'Propuesta supervisada para dos señales de éxito; alternativa a la emisión directa en GTM.'),
    ('web_delivery', 'Recibir el evento desde la web', 'Despliegue en la web', 'Requiere comprobar recepción real; un disparo no la demuestra.'),
    ('ga4_key_event', 'Marcar el evento como clave', 'analytics.edit', 'Reutiliza ga4_key_event y ALLOW_MEASUREMENT_WRITE.'),
    ('ads_import', 'Importar la conversión en Ads', 'ads.edit', 'Fuera de alcance en esta rama; no se cambian objetivos de Ads.'),
)


def ga4_candidate(c,event):
    """Observed event -> candidate. Structured, non-raising, strictly read-only.

    Returns the state, the observed count and the minimal scope needed, so the
    operator can decide whether to prepare a ``ga4_key_event`` change.
    """
    base={'event':event,'already_key':False,'observed_count':None,
          'required_scope':list(SCOPE_REQUIREMENTS['ga4_key_event']),
          'operations':[{'key':k,'name':n,'requirement':r,'note':d} for k,n,r,d in OPERATIONS]}
    if event not in SUCCESS_EVENTS:
        return {**base,'state':'not_eligible',
                'reason':'Solo nombres genéricos de éxito de lead; clics, page_view y datos clínicos no son conversiones certificables.'}
    try:
        prop=m.numeric(c.get('ga4_property',''),'GA4 Property ID')
        current=m.key_events(c)
    except e.Problem as ex:
        return {**base,'state':'pending_evidence','reason':str(ex)[:200]}
    if any(x.get('eventName')==event for x in current['rows']):
        return {**base,'already_key':True,'state':'already_key',
                'reason':'El evento ya está marcado como clave; no se duplica.'}
    try:
        detail=key_preview(c,event)
    except e.Problem as ex:
        return {**base,'state':'pending_evidence','reason':str(ex)[:200]}
    return {**base,'state':'candidate','observed_count':detail['observed_count'],'period':detail['period'],
            'note':'Candidato verificado en lectura. Marcar como clave es una operación distinta de recibir el evento o importarlo en Ads.'}


def preview(c,kind,value):
    if kind=='ga4_key_event':
        detail=key_preview(c,value)
        # Recounts can increase naturally between validation and approval.
        bound={k:v for k,v in detail.items() if k!='observed_count'}
    elif kind in ('ga4_web_stream','ga4_event_rule'):
        from altamira.measurement import measurement_admin as admin
        detail=admin.stream_preview(c,value) if kind=='ga4_web_stream' else admin.rule_preview(c,value)
        bound={k:v for k,v in detail.items() if k!='source_observed'}
    elif kind=='gtm_publish':
        detail=compare_versions(c,value);bound=detail
    elif kind=='ga4_custom_dimension':
        detail=dimension_preview(c,value);bound=detail
    elif kind=='ga4_ads_link':
        detail=ads_link_preview(c,value);bound=detail
    elif kind=='ads_ga4_conversion':
        detail=mads.plan(c,value);bound={'operation':detail['operation'],'action':detail['action'],
                                        'diff':detail['diff']}
    else:raise e.Problem('Tipo de cambio de medición no autorizado.')
    return detail,digest({'scope':scope(c),'kind':kind,'value':value,'diff':bound})


def dimension_preview(c,value):
    """Validate an allowlisted custom dimension. Read-only; never creates it."""
    prop=m.numeric(c.get('ga4_property',''),'GA4 Property ID')
    if not isinstance(value,str):raise e.Problem('Identificador de dimensión inválido.')
    match=_DIMENSION_VALUE.fullmatch(value)
    if not match:raise e.Problem('Formato de dimensión inválido: usa EVENT:<nombre_en_minusculas>.')
    scope_id,parameter=match.group(1),match.group(2)
    key=scope_id+':'+parameter
    if key not in ALLOWED_CUSTOM_DIMENSIONS:
        raise e.Problem('Dimensión fuera de la lista permitida. Permitidas: '+', '.join(sorted(ALLOWED_CUSTOM_DIMENSIONS))+'.')
    if m.looks_personal(parameter):
        raise e.Problem('La dimensión sugiere datos personales o de salud; no se crea.')
    current=m.custom_dimensions(c)
    if current['truncated']:raise e.Problem('Inventario de dimensiones incompleto; no se puede garantizar que no exista.')
    if any(r['parameter_name']==parameter and r['scope'].upper()==scope_id for r in current['rows']):
        raise e.Problem('La dimensión ya existe en la propiedad; no se duplica.')
    return {'operation':'create','property':'properties/'+prop,'parameter_name':parameter,
            'display_name':ALLOWED_CUSTOM_DIMENSIONS[key],'scope':scope_id,
            'ads_personalization_field':None,'existing_count':len(current['rows']),
            'values_warning':VALUES_WARNING,
            'note':('Dimensión de alcance de evento. disallowAdsPersonalization solo está documentado para el '
                    'alcance USER, así que NO se envía ni se da por aplicado en una dimensión EVENT. El valor del '
                    'parámetro lo envía la web; aquí solo se declara el contenedor.')}


def ads_link_preview(c,value):
    """Validate linking this client's own Ads account with personalization off."""
    prop=m.numeric(c.get('ga4_property',''),'GA4 Property ID')
    customer=e.customer(c)
    if str(value or '').replace('-','')!=customer:
        raise e.Problem('Solo se puede vincular la cuenta de Google Ads del cliente configurado.')
    current=m.ads_links(c)
    if current['truncated']:raise e.Problem('Inventario de vínculos incompleto; no se puede garantizar el estado.')
    if len(current['rows'])>1:raise e.Problem('Hay más de un vínculo a la misma cuenta; revisa duplicados en GA4 antes de continuar.')
    if not current['rows']:
        return {'operation':'create','property':'properties/'+prop,'customer_id':customer,
                'ads_personalization_enabled':False,'other_links_not_shown':current['other_links'],
                'note':('El vínculo se crea con adsPersonalizationEnabled=false de forma explícita: la API lo '
                        'activa por defecto si el campo no se envía.')}
    link=current['rows'][0]
    if link['ads_personalization_enabled'] is False:
        raise e.Problem('El vínculo ya existe con la personalización publicitaria desactivada; no hay cambio que aplicar.')
    return {'operation':'update','property':'properties/'+prop,'customer_id':customer,
            'resource':link['name'],'ads_personalization_enabled':False,
            'note':'Se desactiva la personalización publicitaria del vínculo existente. No se crea ni se elimina nada.'}

def ensure(db):
    with closing(db()) as d,d:d.execute("""CREATE TABLE IF NOT EXISTS measurement_changes(
        id TEXT PRIMARY KEY, client TEXT NOT NULL, scope TEXT NOT NULL, kind TEXT NOT NULL,
        value TEXT NOT NULL, diff TEXT NOT NULL, fingerprint TEXT NOT NULL, status TEXT NOT NULL,
        created TEXT NOT NULL, result TEXT)""")

def present(r):
    item=dict(r);item.pop('scope',None);item['diff']=json.loads(item['diff']);item['diff'].pop('remote_fingerprint',None)
    item['result']=json.loads(item['result']) if item['result'] else None
    confirmations={'ga4_web_stream':'CREAR FLUJO ','ga4_event_rule':'CREAR REGLA ','ga4_key_event':'CREAR EVENTO ','gtm_publish':'PUBLICAR VERSION ',
                   'ga4_custom_dimension':'CREAR DIMENSION ','ga4_ads_link':'VINCULAR ADS ',
                   'ads_ga4_conversion':'CONVERSION ADS '}
    item['confirmation']=confirmations.get(item['kind'],'APLICAR ')+item['value']
    return item

def list_changes(db,c):
    ensure(db)
    with closing(db()) as d,d:
        return [present(r) for r in d.execute('SELECT * FROM measurement_changes WHERE client=? AND scope=? ORDER BY created DESC,rowid DESC LIMIT 50',(c['id'],json.dumps(scope(c),sort_keys=True)))]

def stage(db,c,kind,value):
    if not isinstance(value,str):raise e.Problem('Identificador inválido.')
    ensure(db)
    if kind in ('ga4_web_stream','ga4_event_rule'):
        with closing(db()) as d:
            if d.execute("SELECT 1 FROM measurement_changes WHERE client=? AND scope=? AND kind=? AND value=? AND status IN ('APPLYING','REVIEW_REQUIRED')",(c['id'],json.dumps(scope(c),sort_keys=True),kind,value)).fetchone():
                raise e.Problem('Resultado anterior incierto: requiere reconciliación manual antes de repetir.')
    detail,fp=preview(c,kind,value)
    ident=uuid.uuid4().hex
    status='BLOCKED' if detail.get('blockers') else 'VALIDATED'
    with closing(db()) as d,d:
        d.execute('INSERT INTO measurement_changes VALUES(?,?,?,?,?,?,?,?,?,NULL)',
                  (ident,c['id'],json.dumps(scope(c),sort_keys=True),kind,value,json.dumps(detail,ensure_ascii=False),fp,status,stamp()))
        return present(d.execute('SELECT * FROM measurement_changes WHERE id=?',(ident,)).fetchone())

def _state(db,ident,status,result=None):
    with closing(db()) as d,d:d.execute('UPDATE measurement_changes SET status=?,result=? WHERE id=?',(status,json.dumps(result,ensure_ascii=False) if result is not None else None,ident))

# Each staged kind has exactly one write permission, all disabled by default.
KIND_FLAGS={'ga4_web_stream':'ALLOW_MEASUREMENT_WRITE','ga4_event_rule':'ALLOW_MEASUREMENT_WRITE','ga4_key_event':'ALLOW_MEASUREMENT_WRITE','ga4_custom_dimension':'ALLOW_MEASUREMENT_WRITE',
            'ga4_ads_link':'ALLOW_MEASUREMENT_WRITE','gtm_publish':'ALLOW_GTM_PUBLISH',
            # Promoting or enabling a conversion changes bidding on real goals: it has
            # its own permission, separate from the general Ads write flag.
            'ads_ga4_conversion':'ALLOW_ADS_CONVERSION_WRITE'}


def _execute(c,item,detail):
    """Perform the approved remote write. Returns ``(verified, evidence)``."""
    prop=m.numeric(c.get('ga4_property',''),'GA4 Property ID')
    headers={'Authorization':'Bearer '+e.token()}
    if item['kind'] in ('ga4_web_stream','ga4_event_rule'):
        from altamira.measurement import measurement_admin as admin
        return (admin.execute_stream if item['kind']=='ga4_web_stream' else admin.execute_rule)(c,detail,headers)
    if item['kind']=='ga4_key_event':
        e.request(m.ADMIN+'properties/'+prop+'/keyEvents',{'eventName':item['value'],'countingMethod':'ONCE_PER_EVENT'},headers)
        return any(x.get('eventName')==item['value'] for x in m.key_events(c)['rows']),{}
    if item['kind']=='ga4_custom_dimension':
        # disallowAdsPersonalization is documented for USER-scope dimensions only: it is
        # not sent for an EVENT dimension and it is never reported as applied.
        body={'parameterName':detail['parameter_name'],'displayName':detail['display_name'],
              'scope':detail['scope']}
        e.request(m.ADMIN+'properties/'+prop+'/customDimensions',body,headers)
        after=m.custom_dimensions(c)
        found=[r for r in after['rows'] if r['parameter_name']==detail['parameter_name']
               and r['scope'].upper()==detail['scope']]
        verified=(bool(found) and not after['truncated']
                  and found[0]['display_name']==detail['display_name'])
        return verified,{'read_back':[{'parameter_name':r['parameter_name'],'scope':r['scope'],
                                       'display_name':r['display_name'],
                                       'ads_personalization_field':'no aplicable a alcance EVENT'} for r in found]}
    if item['kind']=='ads_ga4_conversion':
        # validateOnly first: a dry run must pass before the real mutation is sent.
        mads.mutate(c,detail['diff'],validate_only=True)
        mads.mutate(c,detail['diff'],validate_only=False)
        expected={'status':'ENABLED'} if detail['operation']=='enable' else {'primary_for_goal':True}
        ok,read_back=mads.verify(c,detail['action']['resource_name'],expected)
        return ok,{'read_back':read_back,'operation':detail['operation']}
    if item['kind']=='ga4_ads_link':
        if detail['operation']=='create':
            body={'customerId':detail['customer_id'],'adsPersonalizationEnabled':False}
            e.request(m.ADMIN+'properties/'+prop+'/googleAdsLinks',body,headers)
        else:
            # Admin API requires updateMask on the patch: without it Google rejects the call.
            e.request(m.ADMIN+detail['resource']+'?'+urlencode({'updateMask':'adsPersonalizationEnabled'}),
                      {'adsPersonalizationEnabled':False},headers,method='PATCH')
        after=m.ads_links(c)
        ok=len(after['rows'])==1 and after['rows'][0]['ads_personalization_enabled'] is False and not after['truncated']
        return ok,{'read_back':[{'ads_personalization_enabled':x['ads_personalization_enabled']} for x in after['rows']]}
    url=m.GTM+parent(c)+'/versions/'+item['value']+':publish?'+urlencode({'fingerprint':detail['remote_fingerprint']})
    response=e.request(url,headers=headers,method='POST')
    return (not response.get('compilerError') and str(_version(c)['containerVersionId'])==item['value']),{}


def approve(db,c,ident,fp,confirm,reviewed,invalidate):
    """Caller must hold the shared mutation lock. Never call from LLM/scheduler."""
    ensure(db)
    with closing(db()) as d,d:r=d.execute('SELECT * FROM measurement_changes WHERE id=? AND client=? AND scope=?',(ident,c['id'],json.dumps(scope(c),sort_keys=True))).fetchone()
    if not r or r['status']!='VALIDATED':raise e.Problem('Propuesta no validada para esta cuenta.')
    item=present(r)
    if not fp or fp!=item['fingerprint'] or confirm!=item['confirmation'] or reviewed is not True:raise e.Problem('Revisa el diff exacto y confirma la comprobación manual.')
    if item['kind'] in ('ga4_web_stream','ga4_event_rule'):
        with closing(db()) as d:
            if d.execute("SELECT 1 FROM measurement_changes WHERE client=? AND scope=? AND kind=? AND value=? AND id<>? AND status IN ('APPLYING','REVIEW_REQUIRED')",(c['id'],json.dumps(scope(c),sort_keys=True),item['kind'],item['value'],ident)).fetchone():
                raise e.Problem('Resultado anterior incierto: requiere reconciliación manual antes de repetir.')
    flag=KIND_FLAGS.get(item['kind'])
    if not flag:raise e.Problem('Tipo de cambio de medición no autorizado.')
    if e.env(flag).lower()!='true':raise e.Problem('Escritura deshabilitada: '+flag)
    if now()-datetime.fromisoformat(item['created'])>TTL:_state(db,ident,'STALE');raise e.Problem('Validación caducada; prepara otra.')
    try:detail,new_fp=preview(c,item['kind'],item['value'])
    except e.Problem:_state(db,ident,'STALE');raise
    if fp!=new_fp or detail.get('blockers'):_state(db,ident,'STALE');raise e.Problem('El estado remoto ha cambiado. Prepara otra propuesta.')
    # Never leave previous measurement certification valid after a potential change.
    invalidate(c)
    _state(db,ident,'APPLYING')
    try:
        verified,evidence=_execute(c,item,detail)
        _state(db,ident,'VERIFIED' if verified else 'REVIEW_REQUIRED',
               {'verified':verified,'measurement_certified':False,**evidence})
    except Exception:
        _state(db,ident,'REVIEW_REQUIRED',{'message':'Resultado remoto incierto; no reintentar sin inspeccionar el estado actual.'})
        raise e.Problem('Resultado incierto. Revisa Google antes de otra acción.') from None
    with closing(db()) as d,d:return present(d.execute('SELECT * FROM measurement_changes WHERE id=?',(ident,)).fetchone())
