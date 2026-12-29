"""Typed, additive GTM provisioning from a saved Measurement Plan.

Only the explicitly declared sandbox can be changed. All payloads are generated
server-side from the event catalog and the client's verified GA4 stream. The
operator reviews the diff and confirms that the web emits the signals, the CMP
is ready, and no personal data is sent. No arbitrary code, delete, publish or
automatic remote retry. A compiled version is not a browser Preview.
"""
import copy
import json
import re
import uuid
from contextlib import closing
from urllib.parse import quote

from altamira.core import engine as e, runtime_control as control
from altamira.measurement import measurement as m
from altamira.measurement import measurement_changes as mc
from altamira.measurement import measurement_workspace as mw
from altamira.measurement import measurement_plan as mp

TYPES = {'variable': ('variables','variableId'), 'trigger': ('triggers','triggerId'), 'tag': ('tags','tagId')}
DEST_NAME = 'AME - GA4 Measurement ID'
BASE_NAME = 'AME - Google tag'
PAGE_NAME = 'AME - Page view'
MAX_WORKSPACES = 5
ADMIN_FIELDS = {'path','accountId','containerId','workspaceId','tagManagerUrl','fingerprint'}


def _param(key, value):
    return {'type':'template','key':key,'value':value}


def _params(obj):
    out = {}
    for p in obj.get('parameter', []) or []:
        if not isinstance(p, dict) or not isinstance(p.get('key'), str) or p['key'] in out:
            return {}
        out[p['key']] = p.get('value') if str(p.get('type','')).lower() == 'template' else None
    return out


def _consent():
    # Additional analytics_storage requirement. The CMP must separately set the
    # defaults/updates; this is not a legal or runtime consent certification.
    return {'consentStatus':'needed','consentType':{'type':'list','list':[{'type':'template','value':'analytics_storage'}]}}


def _content(row):
    return {k:v for k,v in row.items() if k not in ADMIN_FIELDS}


def _entity_digest(row):
    return mw.digest(_content(row))


def _snapshot_digest(raw):
    return mw.digest({k: sorted([_content(x) for x in raw.get(k, [])], key=lambda x: str(x.get(TYPES[k][1],'')))
                      for k in TYPES})


def _ident(c):
    return mw._target_workspace(c, {'workspace_id': str(c.get('gtm_test_workspace') or '')})


def _path(c, ident):
    return mc.parent(c) + '/workspaces/' + ident


def _listed(base, key):
    collection, id_field = TYPES[key]
    out, cursor, seen = [], '', set()
    for _ in range(3):
        data = m.get(m.GTM + base + '/' + collection + ('?pageToken=' + quote(cursor,safe='') if cursor else ''))
        if not isinstance(data, dict):
            raise e.Problem('Inventario GTM inválido.')
        for item in data.get(key, []) or []:
            ident = str(item.get(id_field,'')) if isinstance(item,dict) else ''
            if not ident.isdigit() or ident in seen:
                raise e.Problem('Inventario GTM ambiguo.')
            if item.get('path') != base + '/' + collection + '/' + ident:
                raise e.Problem('Entidad GTM fuera del workspace.')
            seen.add(ident)
            out.append(item)
        cursor = data.get('nextPageToken') or ''
        if not cursor:
            if len(out) > 250:
                raise e.Problem('Inventario GTM demasiado grande para una revisión segura.')
            return out
    raise e.Problem('Inventario GTM incompleto; no se puede preparar una escritura.')


def capture(c):
    ident = _ident(c)
    base = _path(c, ident)
    destination = mp.web_stream(c)
    if destination.get('state') != 'MATCHED' or destination.get('measurement_id') != str(c.get('gtm_test_destination') or ''):
        raise e.Problem('El flujo GA4 no coincide de forma inequívoca con el destino de prueba autorizado.')
    listing = mc.gtm_workspaces(c)
    workspaces = [str(x['workspaceId']) for x in listing['rows']]
    if listing.get('truncated') or len(workspaces) > MAX_WORKSPACES or ident not in workspaces:
        raise e.Problem('Lista de workspaces incompleta o sandbox no encontrado.')
    status = m.get(m.GTM + base + '/status')
    if not isinstance(status,dict) or status.get('mergeConflict'):
        raise e.Problem('Workspace con conflictos de sincronización.')
    other = []
    for ws in workspaces:
        if ws == ident:
            continue
        ws = m.numeric(ws,'workspace')
        s = m.get(m.GTM + _path(c,ws) + '/status')
        if not isinstance(s,dict) or s.get('workspaceChange') or s.get('mergeConflict'):
            other.append(ws)
    target = m.get(m.GTM + base)
    if target.get('path') != base or str(target.get('workspaceId')) != ident or not target.get('fingerprint'):
        raise e.Problem('Identidad del workspace no verificable.')
    raw = {k:_listed(base,k) for k in TYPES}
    live = mc._version(c)
    # A missing published snapshot is not the same as an empty one.
    if any(len(live.get(k,[])) > 250 for k in TYPES):
        raise e.Problem('Versión publicada demasiado grande.')
    from altamira.measurement import measurement_admin as admin
    rules=admin.list_rules(destination['stream'])
    return {'ga4_rule_destinations':sorted({x.get('destinationEvent','') for x in rules}),
            'workspace':ident,'workspace_fingerprint':target['fingerprint'],
            'destination':destination['measurement_id'],'stream':destination['stream'],
            'target':raw,'live':live,'other_dirty':sorted(other)}


def _trigger_body(signal):
    return {'name':'AME - Event - '+signal,'type':'customEvent',
            'customEventFilter':[{'type':'equals','parameter':[_param('arg0','{{_event}}'),_param('arg1',signal)]}],
            'parameter':[_param('eventName',signal)]}


def _trigger_matches(row, signal):
    if row.get('type') != 'customEvent' or row.get('filter') or row.get('autoEventFilter'):
        return False
    filters = row.get('customEventFilter') or []
    return (len(filters) == 1 and str(filters[0].get('type','')).lower() == 'equals'
            and _params(filters[0]) == {'arg0':'{{_event}}','arg1':signal}
            and _params(row).get('eventName',signal) == signal)


def _literal_destination(row, variables, key):
    value = _params(row).get(key)
    if isinstance(value,str) and re.fullmatch(r'G-[A-Z0-9]{4,20}',value):
        return value
    if isinstance(value,str) and value.startswith('{{') and value.endswith('}}'):
        matches = [v for v in variables if v.get('name') == value[2:-2] and v.get('type') == 'c']
        if len(matches) == 1 and not any(matches[0].get(k) for k in ('formatValue','enablingTriggerId','disablingTriggerId','scheduleStartMs','scheduleEndMs')):
            return _params(matches[0]).get('value')
    return None


def _existing_event(row):
    return _params(row).get('eventName') if row.get('type') == 'gaawe' else None


def _simple_active(row):
    return not any(row.get(k) for k in ('paused','liveOnly','blockingTriggerId','scheduleStartMs','scheduleEndMs','setupTag','teardownTag'))


def _tag_body(name, event, variable):
    return {'name':name,'type':'gaawe','parameter':[_param('eventName',event),_param('measurementIdOverride','{{'+variable+'}}')],
            'tagFiringOption':'oncePerEvent','consentSettings':_consent()}


def build_diff(c, record, events, snap):
    chosen = mp.selected_events(events)
    if record['plan']['scope'] != mp.scope(c):
        raise e.Problem('Plan de otra configuración.')
    rows = {r['id']:r for r in record['plan']['events']}
    if any(key not in rows for key in chosen):
        raise e.Problem('Evento no incluido en el plan maestro.')
    target, live = snap['target'], snap['live']
    mid = snap['destination']
    if not re.fullmatch(r'G-[A-Z0-9]{4,20}',mid) or mid != str(c.get('gtm_test_destination') or ''):
        raise e.Problem('Destino de prueba no autorizado.')
    add, reuse, blockers, warnings = [], [], [], []
    if snap['other_dirty']:
        blockers.append('Otros workspaces tienen cambios/conflictos. Revisión humana antes de provisionar.')
    # Same name is not proof of semantic equality, and IDs are scoped to one workspace.
    def operation(key, entity, body, depends=None):
        if any(x.get('name') == body['name'] for x in target.get(entity,[])):
            blockers.append('Nombre existente con contenido distinto: '+body['name'])
        add.append({'key':key,'entity':entity,'body':body,'trigger_ref':depends})

    def use(key, entity, item):
        ident = str(item.get(TYPES[entity][1],''))
        if not ident.isdigit():
            blockers.append('ID no verificable para '+key)
        reuse.append({'key':key,'entity':entity,'id':ident,'name':item.get('name','')})

    base_tags = [t for t in target['tag'] if t.get('type') in ('googtag','gaawc')]
    live_base = [t for t in live.get('tag',[]) if t.get('type') in ('googtag','gaawc')]
    if len(base_tags) == 1:
        tag = base_tags[0]
        dest = _literal_destination(tag,target['variable'],'tagId') or _literal_destination(tag,target['variable'],'measurementIdOverride')
        if dest != mid or not _simple_active(tag) or not tag.get('firingTriggerId'):
            blockers.append('Etiqueta base ambigua, no activa o con otro destino.')
        else:
            use('base','tag',tag)
            warnings.append('Revisa el orden de inicialización y consentimiento de la etiqueta base reutilizada.')
    elif base_tags or live_base or any(t.get('type') == 'gaawe' for t in target['tag']+live.get('tag',[])):
        blockers.append('No se puede resolver una única etiqueta base en el workspace.')
    else:
        # Official GTM developer guide supports a PAGEVIEW trigger and googtag/tagId.
        # This is deliberately a sandbox draft; check initialization/CMP before publishing.
        if any((x.get('data') or {}).get('direct_gtag_hint') or (x.get('data') or {}).get('ga4_ids')
               for x in record.get('evidence',{}).get('web',[])):
            blockers.append('HTML con medición directa: descarta duplicidades antes de añadir la etiqueta base.')
        operation('page','trigger',{'name':PAGE_NAME,'type':'pageview'})
        operation('base','tag',{'name':BASE_NAME,'type':'googtag','parameter':[_param('tagId',mid)],
                                 'tagFiringOption':'oncePerLoad','consentSettings':_consent()},'page')
        warnings.append('Etiqueta base con activador pageview: revisa inicio, actualización CMP y primera navegación en Preview.')

    needs = []
    for event in chosen:
        signal = mp.CATALOG[event][0]
        row = rows[event]
        if event in snap.get('ga4_rule_destinations',[]):
            blockers.append('GA4 ya tiene una regla para '+event+'; no dupliques el evento desde GTM.')
            continue
        if row.get('existing_alternatives'):
            blockers.append('Existe una alternativa de medición para '+event+'; no dupliques el objetivo.')
            continue
        existing = [t for t in target['tag'] if _existing_event(t) == event]
        published = [t for t in live.get('tag',[]) if _existing_event(t) == event]
        # Dynamic/unknown GA4 names can hide a duplicate and are not rewritten.
        if any(t.get('type') == 'gaawe' and (not isinstance(_existing_event(t),str) or
                not re.fullmatch(r'[a-z][a-z0-9_]{1,40}',_existing_event(t))) for t in target['tag']+live.get('tag',[])):
            blockers.append('Hay una etiqueta GA4 con nombre de evento dinámico/no verificable.')
        triggers = [t for t in target['trigger'] if _trigger_matches(t,signal)]
        if len(triggers)>1:
            blockers.append('Varios activadores exactos para '+signal)
            continue
        if existing or published:
            # Reuse only a unique, active, same-destination tag with exactly this trigger.
            good = len(existing)==1 and len(triggers)==1 and len(published)<=1 and _simple_active(existing[0])
            if good:
                good = (_literal_destination(existing[0],target['variable'],'measurementIdOverride') == mid
                        and [str(x) for x in existing[0].get('firingTriggerId',[])] == [str(triggers[0]['triggerId'])]
                        and (not published or str(published[0]['tagId']) == str(existing[0]['tagId'])))
            if good:
                use('trigger:'+event,'trigger',triggers[0])
                use('event:'+event,'tag',existing[0])
                warnings.append('Evento existente reutilizado: revisa sus parámetros y consentimiento.')
            else:
                blockers.append('Evento '+event+' existente con configuración no equivalente o fuera del workspace.')
            continue
        if row.get('status') in ('REVIEW_EXISTING','CONFIGURED_STATIC'):
            blockers.append('El plan ya observó '+event+'; revisa la instrumentación existente antes de duplicarla.')
            continue
        if triggers:
            use('trigger:'+event,'trigger',triggers[0])
        else:
            operation('trigger:'+event,'trigger',_trigger_body(signal))
        needs.append(event)

    # A single typed constant is shared by all new event tags. No arbitrary
    # Data Layer parameters are sent. Existing differently configured variables
    # with our name block rather than being overwritten.
    if needs:
        variables = [v for v in target['variable'] if v.get('name') == DEST_NAME]
        if variables:
            if (len(variables) != 1 or variables[0].get('type') != 'c'
                    or _params(variables[0]) != {'value':mid}
                    or any(variables[0].get(k) for k in ('formatValue','enablingTriggerId','disablingTriggerId','scheduleStartMs','scheduleEndMs'))):
                blockers.append('Variable de destino existente no equivalente.')
            else:
                use('destination','variable',variables[0])
        else:
            operation('destination','variable',{'name':DEST_NAME,'type':'c','parameter':[_param('value',mid)]})
        for event in needs:
            operation('event:'+event,'tag',_tag_body('AME - GA4 - '+event,event,DEST_NAME),'trigger:'+event)
    order = {'variable':0,'trigger':1,'tag':2}
    add.sort(key=lambda x:order[x['entity']])
    if len(add)>25:
        blockers.append('Demasiadas entidades para una revisión segura.')
    fingerprint = mw.digest({'scope':mp.scope(c),'plan':record['fingerprint'],'events':chosen,
          'workspace':snap['workspace'],'workspace_fingerprint':snap['workspace_fingerprint'],
          'stream':snap['stream'],'target':_snapshot_digest(target),'live':_snapshot_digest(live),
          'live_version':(live.get('containerVersionId'),live.get('fingerprint')),
          'other_dirty':snap['other_dirty'],'ga4_rule_destinations':snap.get('ga4_rule_destinations',[]),'create':add,'reuse':reuse,'blockers':sorted(set(blockers))})
    return {'plan_id':record['id'],'workspace':snap['workspace'],'events':chosen,'destination':mid,
            'create':add,'reuse':reuse,'blockers':list(dict.fromkeys(blockers)),'warnings':list(dict.fromkeys(warnings)),
            'fingerprint':fingerprint,'status':'BLOCKED' if blockers else 'DRAFT' if add else 'NO_CHANGES',
            'confirmation':'CREAR PLAN GTM '+snap['workspace'],
            'note':'Diff aditivo, solo sandbox. Revisión de señales, CMP, privacidad y disparo real pendiente. No publica.'}


def preview(db,c,ident,events):
    record = mp.get(db,c,ident)
    return build_diff(c,record,events,capture(c))


def _ensure(d):
    d.execute("""CREATE TABLE IF NOT EXISTS measurement_plan_runs(
       id TEXT PRIMARY KEY, client TEXT NOT NULL, scope_sha TEXT NOT NULL, plan TEXT NOT NULL,
       workspace TEXT NOT NULL, fingerprint TEXT NOT NULL, status TEXT NOT NULL,
       created TEXT NOT NULL, detail TEXT NOT NULL,
       UNIQUE(client,scope_sha,fingerprint))""")


def _record(db,c,plan_id,diff):
    with closing(db()) as d,d:
        _ensure(d)
        sha = mw.digest(mp.scope(c))
        waiting = d.execute("SELECT id FROM measurement_plan_runs WHERE client=? AND scope_sha=? AND workspace=? AND status IN ('APPLYING','REVIEW_REQUIRED')",
                            (c['id'],sha,diff['workspace'])).fetchone()
        if waiting:
            raise e.Problem('Existe una escritura pendiente de revisión; inspecciona el workspace antes de continuar.')
        ident = uuid.uuid4().hex
        d.execute('INSERT OR IGNORE INTO measurement_plan_runs VALUES(?,?,?,?,?,?,?,?,?)',
                  (ident,c['id'],sha,plan_id,diff['workspace'],diff['fingerprint'],'APPLYING',mp.now(),json.dumps({'created':[]})))
        if d.execute('SELECT id FROM measurement_plan_runs WHERE id=?',(ident,)).fetchone() is None:
            raise e.Problem('Este diff ya fue utilizado. Vuelve a preparar la configuración.')
        return ident


def _finish(db,ident,status,detail):
    with closing(db()) as d,d:
        d.execute('UPDATE measurement_plan_runs SET status=?,detail=? WHERE id=?',(status,json.dumps(detail,ensure_ascii=False),ident))


def runs(db,c):
    with closing(db()) as d,d:
        _ensure(d)
        rows = d.execute('SELECT * FROM measurement_plan_runs WHERE client=? AND scope_sha=? ORDER BY created DESC LIMIT 50',
                         (c['id'],mw.digest(mp.scope(c)))).fetchall()
        return [{**dict(r),'detail':json.loads(r['detail'])} for r in rows]


def _verify(expected, actual):
    """Check all submitted fields, not just name/type. Normalize enum casing
    and parameter order as the REST API may canonicalize them."""
    def norm(x):
        if isinstance(x,dict):
            return {k:(str(v).lower() if k in ('type','consentStatus','tagFiringOption') and isinstance(v,str) else norm(v))
                    for k,v in x.items()}
        if isinstance(x,list):
            items = [norm(v) for v in x]
            if all(isinstance(v,dict) and 'key' in v for v in items):
                return sorted(items,key=lambda v:v['key'])
            return items
        return x
    for k,v in expected.items():
        if norm(actual.get(k)) != norm(v):
            return False
    return not any(actual.get(k) for k in ('paused','liveOnly','blockingTriggerId','scheduleStartMs','scheduleEndMs','setupTag','teardownTag'))


def apply(db,c,ident,events,*,fingerprint,confirm,reviewed,signals_reviewed,consent_reviewed):
    if not mw._flag('ALLOW_GTM_WORKSPACE_WRITE'):
        raise e.Problem('Escritura de workspace deshabilitada.')
    control.require(db)
    if reviewed is not True or signals_reviewed is not True or consent_reviewed is not True:
        raise e.Problem('Revisa diff, señales reales y consentimiento antes de escribir.')
    record = mp.get(db,c,ident)
    before = capture(c)
    diff = build_diff(c,record,events,before)
    if diff['status'] != 'DRAFT' or fingerprint != diff['fingerprint'] or confirm != diff['confirmation']:
        raise e.Problem('Diff bloqueado, cambiado o no autorizado.')
    run = _record(db,c,ident,diff)
    ids = {x['key']:x['id'] for x in diff['reuse']}
    base = m.GTM + _path(c,diff['workspace'])
    created = []
    try:
        # Every mutation passes the existing transport permit and stop.
        for op in diff['create']:
            body = copy.deepcopy(op['body'])
            if op['trigger_ref']:
                body['firingTriggerId'] = [ids[op['trigger_ref']]]
            collection,id_field = TYPES[op['entity']]
            result = mw._gtm_post(base+'/'+collection,body)
            remote_id = str(result.get(id_field,''))
            if not remote_id.isdigit():
                raise e.Problem('Google no devolvió ID verificable.')
            ids[op['key']] = remote_id
            created.append({'key':op['key'],'entity':op['entity'],'id':remote_id,'name':body['name']})
            _finish(db,run,'APPLYING',{'created':created})
            actual = m.get(base+'/'+collection+'/'+remote_id)
            if actual.get('path') != _path(c,diff['workspace'])+'/'+collection+'/'+remote_id or not _verify(body,actual):
                raise e.Problem('No coincide la entidad creada.')
        after = capture(c)
        # Ensure nothing else changed, including the published container.
        if (after['destination'] != before['destination'] or after['stream'] != before['stream']
                or after['other_dirty'] or after.get('ga4_rule_destinations',[])!=before.get('ga4_rule_destinations',[])
                or _snapshot_digest(after['live']) != _snapshot_digest(before['live'])
                or any(after['live'].get(k) != before['live'].get(k) for k in ('containerVersionId','fingerprint'))):
            raise e.Problem('Cambió el entorno durante la creación.')
        for entity,(_,field) in TYPES.items():
            previous = {str(r[field]):_entity_digest(r) for r in before['target'][entity]}
            current = {str(r[field]):_entity_digest(r) for r in after['target'][entity]}
            expected = set(previous) | {r['id'] for r in created if r['entity']==entity}
            if set(current) != expected or any(current.get(k)!=v for k,v in previous.items()):
                raise e.Problem('El workspace cambió fuera del diff.')
        # Re-read all new entities again in final snapshot, catching concurrent edits.
        for op in diff['create']:
            entity = op['entity']
            field = TYPES[entity][1]
            body = copy.deepcopy(op['body'])
            if op['trigger_ref']:
                body['firingTriggerId']=[ids[op['trigger_ref']]]
            actual = next(r for r in after['target'][entity] if str(r[field])==ids[op['key']])
            if not _verify(body,actual):
                raise e.Problem('La configuración final no coincide.')
        result = {'id':run,'status':'WORKSPACE_CREATED','created':created,'published':False,
                  'note':'Entidades releídas en workspace; no prueba de ejecución en navegador.'}
        _finish(db,run,'WORKSPACE_CREATED',result)
        return result
    except Exception:
        result = {'id':run,'status':'REVIEW_REQUIRED','created':created,'published':False,
                  'note':'Resultado parcial/incierto. No reintentar sin inspeccionar y reconciliar el workspace.'}
        _finish(db,run,'REVIEW_REQUIRED',result)
        return result


def inspect_compile(c):
    snap = capture(c)
    fp = mw.digest({'scope':mp.scope(c),'workspace':snap['workspace'],'remote':snap['workspace_fingerprint'],
                   'target':_snapshot_digest(snap['target']),'live':_snapshot_digest(snap['live']),
                   'live_version':(snap['live'].get('containerVersionId'),snap['live'].get('fingerprint')),
                   'other_dirty':snap['other_dirty']})
    return {'workspace':snap['workspace'],'fingerprint':fp,'blocked':bool(snap['other_dirty']),
            'confirmation':'COMPILAR WORKSPACE '+snap['workspace'],
            'note':'Compilación temporal mediante quick_preview; no publica ni demuestra disparo real.'}


def quick_preview(db,c,*,fingerprint,confirm,reviewed):
    if not mw._flag('ALLOW_GTM_CREATE_VERSION'):
        raise e.Problem('Compilación temporal deshabilitada: requiere permiso de versión GTM.')
    control.require(db)
    current = inspect_compile(c)
    if current['blocked'] or fingerprint != current['fingerprint'] or confirm != current['confirmation'] or reviewed is not True:
        raise e.Problem('Revisa la inspección actual y confirma la compilación.')
    result = e.request(m.GTM+_path(c,current['workspace'])+':quick_preview',headers={'Authorization':'Bearer '+e.token()},method='POST')
    sync = result.get('syncStatus')
    ok = isinstance(sync,dict) and not sync.get('mergeConflict') and not sync.get('syncError') and not result.get('compilerError') and isinstance(result.get('containerVersion'),dict) and bool(result['containerVersion'])
    return {'status':'COMPILED' if ok else 'REVIEW_REQUIRED','workspace':current['workspace'],
            'compiler_error':result.get('compilerError') is True,'sync_error':not isinstance(sync,dict) or bool(sync.get('mergeConflict') or sync.get('syncError')),
            'published':False,'runtime':'NOT_TESTED','note':'Versión temporal, no publicación ni prueba Tag Assistant.'}
