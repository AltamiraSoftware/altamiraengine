"""Narrow GA4 Admin additions. Prepare locally, write only via the existing
measurement_changes approval gate. No property deletion, collection changes,
personal data, or conversion promotion."""
import re
from urllib.parse import urlencode

from altamira.core import engine as e
from altamira.measurement import measurement as m
from altamira.measurement import measurement_plan as mp

# Only a success signal may become a new success event. This is an alternative
# to emitting the final GA4 event directly in GTM, not a second emission path.
RULES = {'generate_lead':'lead_form_success', 'appointment_booked':'booking_confirmed'}


def stream_preview(c, value):
    prop = m.numeric(c.get('ga4_property'), 'GA4 Property ID')
    domain = m.host(c.get('domain'))
    if not domain or value != domain or not re.fullmatch(r'[a-z0-9][a-z0-9.-]+\.[a-z0-9]+', domain):
        raise e.Problem('Indica exactamente el dominio configurado del cliente, sin www.')
    inventory = m.data_streams(c)
    if inventory['truncated'] or inventory['rows']:
        raise e.Problem('Solo se crea el primer flujo de una propiedad vacía. Revisa los flujos existentes.')
    return {'operation':'create', 'property':'properties/'+prop, 'domain':domain,
            'payload':{'type':'WEB_DATA_STREAM','displayName':domain[:100],
                       'webStreamData':{'defaultUri':'https://'+domain}},
            'note':'Confirma que esta propiedad pertenece al cliente. Crear el flujo no instala Google tag ni demuestra consentimiento o recepción.'}


def list_rules(stream):
    if not re.fullmatch(r'properties/[0-9]+/dataStreams/[0-9]+',str(stream)):
        raise e.Problem('Flujo no verificable.')
    base = m.ALPHA+stream+'/eventCreateRules'
    rows, seen, token = [], set(), ''
    for _ in range(5):
        out = m.get(base+'?'+urlencode({'pageSize':200, **({'pageToken':token} if token else {})}))
        for item in out.get('eventCreateRules', []):
            name = item.get('name','') if isinstance(item,dict) else ''
            if not name.startswith(stream+'/eventCreateRules/') or name in seen:
                raise e.Problem('Inventario de reglas GA4 ambiguo.')
            seen.add(name)
            rows.append(item)
        token = out.get('nextPageToken') or ''
        if not token:
            return rows
    raise e.Problem('Inventario de reglas GA4 incompleto.')


def _rule_payload(event):
    return {'destinationEvent':event,
            'eventConditions':[{'field':'eventName','comparisonType':'EQUALS','value':RULES[event]}],
            'sourceCopyParameters':False}


def rule_preview(c, value):
    if value not in RULES:
        raise e.Problem('Reglas admitidas: generate_lead o appointment_booked, desde señal de éxito inequívoca.')
    stream = mp.web_stream(c)
    if stream['state'] != 'MATCHED':
        raise e.Problem('Primero verifica el flujo web del cliente.')
    path = stream['stream']
    rules = list_rules(path)
    if any(x.get('destinationEvent') == value for x in rules):
        raise e.Problem('Ya existe una regla para el evento de destino.')
    # This proposal requires evidence of the exact source event on the own stream.
    prop = m.numeric(c.get('ga4_property'),'GA4 Property ID')
    source = RULES[value]
    out = e.request('https://analyticsdata.googleapis.com/v1beta/properties/'+prop+':runReport',
        {'dateRanges':[{'startDate':'30daysAgo','endDate':'yesterday'}],
         'dimensions':[{'name':'eventName'}],'metrics':[{'name':'eventCount'}],
         'dimensionFilter':{'andGroup':{'expressions':[
             {'filter':{'fieldName':'streamId','stringFilter':{'matchType':'EXACT','value':path.rsplit('/',1)[-1]}}},
             {'filter':{'fieldName':'eventName','inListFilter':{'values':[source,value],'caseSensitive':True}}}]}},
         'limit':'5'}, {'Authorization':'Bearer '+e.token()})
    if [x.get('name') for x in out.get('dimensionHeaders',[])] != ['eventName'] or [
            x.get('name') for x in out.get('metricHeaders',[])] != ['eventCount']:
        raise e.Problem('Esquema de eventos GA4 no verificable.')
    counts={}
    for row in out.get('rows',[]):
        try:
            name=row['dimensionValues'][0]['value']; count=int(row['metricValues'][0]['value'])
        except (IndexError,KeyError,TypeError,ValueError):
            raise e.Problem('Recuento GA4 no verificable.') from None
        if name in counts or name not in (source,value) or count<0:
            raise e.Problem('Respuesta GA4 ambigua.')
        counts[name]=count
    if counts.get(source,0)<=0 or value in counts:
        raise e.Problem('Se requiere señal observada y destino no observado; revisa la instrumentación.')
    from altamira.measurement import measurement_inventory as mi
    published=mi.gtm_published(c)
    workspaces=mi.gtm_workspaces(c)
    if workspaces.get('truncated') or published.get('truncated') or any(
            x.get('truncated') or x.get('error') for x in workspaces.get('rows',[])):
        raise e.Problem('Inventario GTM incompleto.')
    for snap in [published,*workspaces.get('rows',[])]:
        for tag in snap.get('tags',[]):
            if tag.get('type')=='gaawe' and (not tag.get('event_name') or tag.get('event_name')==value):
                raise e.Problem('GTM ya emite el destino o tiene un nombre dinámico: riesgo de duplicación.')
    keys=m.key_events(c)
    if keys['truncated'] or any(x.get('eventName')==value for x in keys['rows']):
        raise e.Problem('El evento de destino ya está registrado como clave o inventario incompleto.')
    from altamira.measurement import measurement_changes as mc
    return {'operation':'create','stream':path,'payload':_rule_payload(value),
            'source_observed':counts[source],
            'inventory_digest':mc.digest({'rules':sorted(rules,key=lambda x:x['name']),
                                          'published':published,'workspaces':workspaces,'keys':keys}),
            'note':'Alternativa a emitir directamente el evento final en GTM. No copia parámetros no internos. '
                   'Confirma que la señal indica éxito real, que no hay otro emisor directo ni duplicación, y revisa PII y consentimiento. No marca el evento clave.'}


def execute_stream(c, detail, headers):
    result=e.request(m.ADMIN+detail['property']+'/dataStreams',detail['payload'],headers,method='POST')
    name=result.get('name','')
    fresh=mp.web_stream(c)
    return (fresh['state']=='MATCHED' and fresh['stream']==name and bool(name),
            {'stream':fresh['stream'],'measurement_id':fresh['measurement_id']})


def execute_rule(c, detail, headers):
    stream=detail['stream']
    result=e.request(m.ALPHA+stream+'/eventCreateRules',detail['payload'],headers,method='POST')
    name=result.get('name','')
    after=list_rules(stream)
    matches=[x for x in after if x.get('destinationEvent')==detail['payload']['destinationEvent']]
    expected=detail['payload']
    ok=len(matches)==1 and bool(name) and matches[0].get('name')==name
    if ok:
        row=matches[0]
        conditions=row.get('eventConditions') or []
        ok=(len(conditions)==1 and all(conditions[0].get(k)==v for k,v in expected['eventConditions'][0].items())
            and not conditions[0].get('negated') and not row.get('sourceCopyParameters') and not row.get('parameterMutations'))
    return ok, {'rule':name if ok else None,'runtime':'NOT_TESTED'}
