"""Google measurement connectors, read-only and scoped to configured client IDs."""
import re
import urllib.parse
from altamira.core import engine as e

ADMIN='https://analyticsadmin.googleapis.com/v1beta/'
# Enhanced measurement, data retention and Google Signals only exist in v1alpha.
# https://developers.google.com/analytics/devguides/config/admin/v1/rest/v1alpha/properties.dataStreams/getEnhancedMeasurementSettings
ALPHA='https://analyticsadmin.googleapis.com/v1alpha/'
GTM='https://tagmanager.googleapis.com/tagmanager/v2/'

def numeric(value,label):
    if not re.fullmatch(r'\d{1,32}',str(value)):raise e.Problem('Configura '+label+'.')
    return str(value)

def get(url):
    return e.request(url,headers={'Authorization':'Bearer '+e.token()})

def key_events(c):
    prop=numeric(c.get('ga4_property',''),'GA4 Property ID')
    base=ADMIN+'properties/'+prop+'/keyEvents'
    rows=[];cursor='';seen=set()
    for _ in range(10):
        params={'pageSize':100}
        if cursor:params['pageToken']=cursor
        out=get(base+'?'+urllib.parse.urlencode(params))
        rows.extend({k:r[k] for k in ('name','eventName','countingMethod','custom','createTime') if k in r} for r in out.get('keyEvents',[]))
        cursor=out.get('nextPageToken','')
        if not cursor:break
        if cursor in seen:raise e.Problem('Paginación GA4 Admin repetida.')
        seen.add(cursor)
    return {'rows':rows,'truncated':bool(cursor),'note':'Eventos clave registrados. No demuestra recepción ni calidad de leads.'}

def data_streams(c):
    """Data streams of the client's GA4 property (Admin API v1beta, read-only).

    ``webStreamData.measurementId`` is the only authoritative ``G-XXXX`` value:
    the numeric property ID is never a measurement destination. The stream's
    ``defaultUri`` is what makes it possible to attribute the stream to the
    client's own domain.
    https://developers.google.com/analytics/devguides/config/admin/v1/rest/v1beta/properties.dataStreams/list
    """
    prop=numeric(c.get('ga4_property',''),'GA4 Property ID')
    base=ADMIN+'properties/'+prop+'/dataStreams'
    rows=[];cursor='';seen=set()
    for _ in range(10):
        params={'pageSize':200}
        if cursor:params['pageToken']=cursor
        out=get(base+'?'+urllib.parse.urlencode(params))
        for row in out.get('dataStreams',[]):
            if not isinstance(row,dict):continue
            web=row.get('webStreamData') or {}
            rows.append({'stream':str(row.get('name','')),'display_name':str(row.get('displayName',''))[:120],
                         'type':str(row.get('type','')),'measurement_id':str(web.get('measurementId','')),
                         'default_uri':str(web.get('defaultUri',''))})
        cursor=out.get('nextPageToken','')
        if not cursor:break
        if cursor in seen:raise e.Problem('Paginación de flujos GA4 repetida.')
        seen.add(cursor)
    return {'rows':rows,'truncated':bool(cursor)}


def host(value):
    """Normalized hostname of a domain or URL, ignoring ``www.`` and case."""
    text=str(value or '').strip().lower()
    if not text:return ''
    parts=urllib.parse.urlsplit(text if '://' in text else 'https://'+text)
    hostname=(parts.hostname or '').lower()
    return hostname[4:] if hostname.startswith('www.') else hostname


def web_measurement_id(c):
    """Measurement ID of the client's own GA4 *web* stream, checked by domain.

    States are explicit so nothing is reported as verified by default:
    ``ok`` (one web stream of the property belongs to the client domain),
    ``no_web_stream``, ``domain_mismatch``, ``domain_unverified`` (stream
    without ``defaultUri``), ``ambiguous`` (several candidate streams) and
    ``error``. Only ``ok`` yields a usable measurement ID.
    """
    base={'measurement_id':'','stream':'','source':'','web_streams':0,'detail':''}
    domain=host(c.get('domain',''))
    if not domain:return {**base,'status':'domain_unverified','detail':'Configura el dominio del cliente.'}
    try:
        rows=data_streams(c)['rows']
    except e.APIProblem as ex:
        return {**base,'status':'error','detail':ex.reason}
    except e.Problem as ex:
        return {**base,'status':'error','detail':str(ex)[:200]}
    web=[r for r in rows if r['type']=='WEB_DATA_STREAM']
    if not web:return {**base,'status':'no_web_stream','detail':'La propiedad GA4 no tiene flujo de datos web.'}
    named=[r for r in web if not r['default_uri']]
    matching=[r for r in web if r['default_uri'] and host(r['default_uri'])==domain]
    base={**base,'web_streams':len(web)}
    if named and not matching:
        return {**base,'status':'domain_unverified',
                'detail':'El flujo web no declara dominio (defaultUri); no se puede comprobar que sea del cliente.'}
    if not matching:
        return {**base,'status':'domain_mismatch',
                'detail':'Ningún flujo web de la propiedad corresponde al dominio '+domain+'.'}
    ids={r['measurement_id'] for r in matching if r['measurement_id']}
    if not ids:
        return {**base,'status':'ambiguous','detail':'El flujo web del cliente no expone Measurement ID.'}
    if len(ids)>1:
        return {**base,'status':'ambiguous','detail':'Varios flujos web del dominio con Measurement ID distinto.'}
    chosen=next(r for r in matching if r['measurement_id'])
    return {'status':'ok','measurement_id':chosen['measurement_id'],'stream':chosen['stream'],
            'source':'flujo web GA4 '+(chosen['display_name'] or chosen['stream'].rsplit('/',1)[-1]),
            'web_streams':len(web),'detail':''}


# A custom dimension or event parameter carrying any of these tokens would store
# personal or health data in GA4, which is prohibited in this project.
PII_TOKENS = ('email', 'correo', 'mail', 'phone', 'telefono', 'tlfn', 'movil', 'whatsapp',
              'nombre', 'name', 'apellido', 'surname', 'dni', 'nif', 'nie', 'pasaporte',
              'iban', 'tarjeta', 'card', 'direccion', 'address', 'paciente', 'patient',
              'historia', 'diagnos', 'sintoma', 'symptom', 'salud', 'health', 'medicacion',
              'treatment', 'consulta_texto', 'mensaje', 'message', 'comentario')
_NAME_TAG = re.compile(r'[^a-z0-9]+')


def looks_personal(value):
    """Tokens of a name/parameter that suggest personal or health data."""
    tokens = [t for t in _NAME_TAG.split(str(value or '').lower()) if t]
    return [t for t in tokens if any(t.startswith(k) for k in PII_TOKENS)]


def stream_id(row):
    """Numeric data stream id from ``properties/{p}/dataStreams/{id}``."""
    return numeric(str(row.get('stream','')).rsplit('/',1)[-1],'GA4 Data Stream ID')


def enhanced_measurement(c, data_stream):
    """Enhanced measurement of one web stream (Admin API v1alpha, read-only).

    ``formInteractionsEnabled`` is what makes ``form_submit`` observable at all: a
    GA4 form event cannot be received while form interactions stay disabled.
    """
    prop=numeric(c.get('ga4_property',''),'GA4 Property ID')
    url=ALPHA+'properties/'+prop+'/dataStreams/'+stream_id({'stream':data_stream})+'/enhancedMeasurementSettings'
    out=get(url)
    keys=('streamEnabled','formInteractionsEnabled','pageChangesEnabled','siteSearchEnabled',
          'scrollsEnabled','outboundClicksEnabled','videoEngagementEnabled','fileDownloadsEnabled')
    return {k:(out.get(k) is True) for k in keys}


def data_retention(c):
    """Event/user data retention of the property (Admin API v1alpha, read-only)."""
    prop=numeric(c.get('ga4_property',''),'GA4 Property ID')
    out=get(ALPHA+'properties/'+prop+'/dataRetentionSettings')
    return {'event_data_retention':str(out.get('eventDataRetention','')),
            'user_data_retention':str(out.get('userDataRetention','')),
            'reset_user_data_on_new_activity':out.get('resetUserDataOnNewActivity') is True}


def google_signals(c):
    """Google Signals state of the property (Admin API v1alpha, read-only)."""
    prop=numeric(c.get('ga4_property',''),'GA4 Property ID')
    out=get(ALPHA+'properties/'+prop+'/googleSignalsSettings')
    return {'state':str(out.get('state','')),'consent':str(out.get('consent',''))}


def custom_dimensions(c):
    """Custom dimensions of the property (Admin API v1beta, read-only)."""
    prop=numeric(c.get('ga4_property',''),'GA4 Property ID')
    base=ADMIN+'properties/'+prop+'/customDimensions'
    rows=[];cursor='';seen=set()
    for _ in range(10):
        params={'pageSize':200}
        if cursor:params['pageToken']=cursor
        out=get(base+'?'+urllib.parse.urlencode(params))
        for row in out.get('customDimensions',[]):
            if not isinstance(row,dict):continue
            rows.append({'name':str(row.get('name','')),'display_name':str(row.get('displayName',''))[:120],
                         'parameter_name':str(row.get('parameterName',''))[:120],
                         'scope':str(row.get('scope','')),
                         'disallow_ads_personalization':row.get('disallowAdsPersonalization') is True,
                         'description':str(row.get('description',''))[:200]})
        cursor=out.get('nextPageToken','')
        if not cursor:break
        if cursor in seen:raise e.Problem('Paginación de dimensiones personalizadas repetida.')
        seen.add(cursor)
    return {'rows':rows,'truncated':bool(cursor)}


def ads_links(c):
    """Links to Ads of the property, limited to the client's own customer id.

    Every other account is never surfaced: only whether *this* client's Ads id is
    linked, and whether audience/remarketing personalization is enabled for it.
    """
    prop=numeric(c.get('ga4_property',''),'GA4 Property ID');customer=e.customer(c)
    base=ADMIN+'properties/'+prop+'/googleAdsLinks'
    cursor='';seen=set();matches=[];total=0
    for _ in range(10):
        params={'pageSize':200}
        if cursor:params['pageToken']=cursor
        out=get(base+'?'+urllib.parse.urlencode(params))
        for row in out.get('googleAdsLinks',[]):
            if not isinstance(row,dict):continue
            total+=1
            if str(row.get('customerId','')).replace('-','')==customer:
                matches.append({'name':str(row.get('name','')),
                                'ads_personalization_enabled':row.get('adsPersonalizationEnabled') is True,
                                'can_manage_clients':row.get('canManageClients') is True})
        cursor=out.get('nextPageToken','')
        if not cursor:break
        if cursor in seen:raise e.Problem('Paginación de vínculos GA4 repetida.')
        seen.add(cursor)
    return {'rows':matches,'other_links':max(0,total-len(matches)),'truncated':bool(cursor)}


def ads_link(c):
    """Only report the direct link to this client's Ads ID; never expose other accounts."""
    prop=numeric(c.get('ga4_property',''),'GA4 Property ID');customer=e.customer(c)
    base=ADMIN+'properties/'+prop+'/googleAdsLinks';cursor='';seen=set();matches=[]
    for _ in range(10):
        params={'pageSize':100}
        if cursor:params['pageToken']=cursor
        result=get(base+'?'+urllib.parse.urlencode(params))
        for row in result.get('googleAdsLinks',[]):
            if str(row.get('customerId','')).replace('-','')==customer:
                matches.append({k:row[k] for k in ('adsPersonalizationEnabled','canManageClients') if k in row})
        cursor=result.get('nextPageToken','')
        if not cursor:break
        if cursor in seen:raise e.Problem('Paginación de vínculos GA4 repetida.')
        seen.add(cursor)
    if len(matches)==1 and not cursor:return {'status':'direct_link_found',**matches[0]}
    return {'status':'incomplete_or_ambiguous' if cursor or len(matches)>1 else 'no_direct_link_found'}


def auto_tagging(c):
    rows=e.query(c,'SELECT customer.id, customer.auto_tagging_enabled FROM customer LIMIT 1',1)
    if len(rows)!=1 or str(rows[0].get('customer',{}).get('id'))!=e.customer(c):
        raise e.Problem('Cuenta para etiquetado automático no verificable.')
    value=rows[0]['customer'].get('autoTaggingEnabled')
    return {'enabled':value if type(value)==bool else None}


def gtm_live(c):
    account=numeric(c.get('gtm_account',''),'GTM Account ID numérico')
    container=numeric(c.get('gtm_container',''),'GTM Container ID numérico (no GTM-XXXX)')
    result=get(GTM+f'accounts/{account}/containers/{container}/versions:live')
    # Allowlist inventory metadata, never custom HTML, tag parameters, variables
    # or values (which may contain secrets or personal data).
    def safe(rows,keys):
        return [{k:r[k] for k in keys if k in r} for r in rows[:250] if isinstance(r,dict)]
    tags=result.get('tag',[]);triggers=result.get('trigger',[]);variables=result.get('variable',[])
    return {'version':result.get('containerVersionId'),'name':result.get('name'),
            'tags':safe(tags,('tagId','name','type','firingTriggerId','blockingTriggerId','paused')),
            'triggers':safe(triggers,('triggerId','name','type')),
            'variables':safe(variables,('variableId','name','type')),
            'counts':{'tags':len(tags),'triggers':len(triggers),'variables':len(variables)},
            'truncated':any(len(x)>250 for x in (tags,triggers,variables)),
            'note':'Versión publicada; inventario sin código ni parámetros. No prueba disparo, consentimiento ni recepción de eventos.'}

def health(c, *, live=False):
    from altamira.ads import optimization as o
    from altamira.evidence.context_service import sanitize
    checks=[]
    def check(name,configured,fn=None):
        row={'service':name,'status':'not_configured' if not configured else 'configured'}
        if configured and live and fn:
            try:row['evidence']=fn();row['status']='ok'
            except e.APIProblem as ex:row.update(status=ex.reason,detail=sanitize(str(ex)))
            except e.Problem as ex:row.update(status='error',detail=sanitize(str(ex)))
        checks.append(row)
        return row['status']
    oauth=all(e.env(k) for k in ('GOOGLE_CLIENT_ID','GOOGLE_CLIENT_SECRET','GOOGLE_REFRESH_TOKEN'))
    state=check('oauth',oauth,lambda: {'access_token_available':bool(e.token())})
    can_probe=not live or state=='ok'
    def account():
        rows=e.report(c,'account')
        if not rows:raise e.Problem('Google Ads no devolvió cuenta.')
        return {'currency':rows[0].get('customer',{}).get('currencyCode'),'account_readable':True}
    check('google_ads',oauth and bool(e.env(c['id'].upper()+'_ADS_CUSTOMER_ID')),account if can_probe else None)
    check('ga4_data',oauth and bool(c.get('ga4_property')),(lambda: {'rows':len(o.ga4(c,7).get('rows',[]))}) if can_probe else None)
    check('ga4_admin',oauth and bool(c.get('ga4_property')),(lambda: {'key_events':len(key_events(c)['rows'])}) if can_probe else None)
    check('gtm',oauth and bool(c.get('gtm_account') and c.get('gtm_container')),(lambda: {'counts':gtm_live(c)['counts']}) if can_probe else None)
    check('gsc',oauth and bool(c.get('gsc_site')),(lambda: {'rows':len(o.gsc(c,7).get('rows',[]))}) if can_probe else None)
    from altamira.ai.ai_provider import public_status
    provider=public_status();check('ai_provider',provider['configured']);checks[-1]['provider']=provider['provider']
    return {'checks':checks,'live':live,'ads_access_level':'not_verified','note':'Solo lectura. El proveedor IA se comprueba por configuración; acceso Explorer/Basic debe confirmarse en Cloud Console.'}
