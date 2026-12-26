"""Google measurement connectors, read-only and scoped to configured client IDs."""
import re
import urllib.parse
import engine as e

ADMIN='https://analyticsadmin.googleapis.com/v1beta/'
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
    import optimization as o
    from context_service import sanitize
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
    from ai_provider import public_status
    provider=public_status();check('ai_provider',provider['configured']);checks[-1]['provider']=provider['provider']
    return {'checks':checks,'live':live,'ads_access_level':'not_verified','note':'Solo lectura. El proveedor IA se comprueba por configuración; acceso Explorer/Basic debe confirmarse en Cloud Console.'}
