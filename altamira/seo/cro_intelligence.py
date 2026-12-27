"""Client-approved service/landing map and read-only cross-channel evidence.

No visitor identifiers, search terms, arbitrary URL crawls or remote writes.
Source periods share date labels, not necessarily UTC instants or attribution.
"""
import hashlib
import json
import re
import threading
import uuid
from contextlib import closing
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo
from altamira.core import engine as e
from altamira.ads import optimization as o
from altamira.evidence import learning
from altamira.seo import seo_monitor as seo
from altamira.evidence.client_documents import _safe

LIMIT=500
CHANNELS=('Organic Search','Paid Search','Cross-network')
NOTE=('Observación por servicio y URL aprobada, no atribución ni prueba causal. '
      'Ads usa URL final declarada; GSC página canónica; GA4 ruta de entrada y canal de sesión. '
      'Las fechas comparten etiquetas, no necesariamente horas de inicio/fin. '
      'No sumar clics a sesiones ni convertir eventos clave en leads. '
      'Una fila ausente no equivale a cero. No autoriza cambios.')
_LOCK=threading.RLock()


def _hash(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()


def scope(c):
    p=o.profile(c)
    return c['id'],_hash([c['domain'],learning.scope(c)[1],p['ga4_property'],p['gsc_site']])


def _has(d,table):
    return bool(d.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(table,)).fetchone())


def _schema(d):
    d.execute('''CREATE TABLE IF NOT EXISTS cro_maps(client TEXT NOT NULL, binding TEXT NOT NULL,
              config TEXT NOT NULL, PRIMARY KEY(client,binding))''')
    d.execute('''CREATE TABLE IF NOT EXISTS cro_scans(id TEXT PRIMARY KEY, client TEXT NOT NULL,
              binding TEXT NOT NULL, mapping TEXT NOT NULL, day TEXT NOT NULL, days INTEGER NOT NULL,
              options TEXT NOT NULL, created TEXT NOT NULL, status TEXT NOT NULL, result TEXT NOT NULL,
              UNIQUE(client,binding,mapping,day,days,options))''')


def _config(d,key):
    if not _has(d,'cro_maps'):return {'pages':[],'ga4_domain_confirmed':False,'lead_event':None}
    row=d.execute('SELECT config FROM cro_maps WHERE client=? AND binding=?',key).fetchone()
    return json.loads(row['config']) if row else {'pages':[],'ga4_domain_confirmed':False,'lead_event':None}


def config(db,c):
    with closing(db()) as d:return _config(d,scope(c))


def _url(c,value):
    url=o.landing(c,value)
    path=urlsplit(url).path or '/'
    # Explicit, public website paths only; do not strip/merge parameters,
    # fragments, percent-encoded paths or trailing slash variants.
    if not re.fullmatch(r'/[A-Za-z0-9_./~-]*',path) or '//' in path or any(x in ('.','..') for x in path.split('/')) or _safe(url)!=url:
        raise e.Problem('Usa una URL pública literal, sin parámetros ni datos privados.')
    if any(x.lower() in ('admin','dashboard','paciente','pacientes','patient','patients','login','account','cuenta','private','api','checkout') for x in path.split('/')):
        raise e.Problem('No incluyas rutas privadas.')
    if urlsplit(url).netloc not in (c['domain'].removeprefix('www.'),'www.'+c['domain'].removeprefix('www.')):
        raise e.Problem('Host no autorizado.')
    return url if urlsplit(url).path else url+'/'


def configure(db,c,body):
    if set(body)-{'pages','ga4_domain_confirmed','lead_event','reviewed'} or body.get('reviewed') is not True:
        raise e.Problem('Confirma que las páginas son públicas y pertenecen a los servicios del cliente.')
    entries=body.get('pages')
    if not isinstance(entries,list) or len(entries)>20:raise e.Problem('Máximo 20 páginas por cliente.')
    if type(body.get('ga4_domain_confirmed',False)) is not bool:raise e.Problem('Confirmación GA4 inválida.')
    pages=[];paths=set();urls=set()
    for entry in entries:
        if not isinstance(entry,dict) or set(entry)!={'service','url'} or entry['service'] not in c.get('services',[]):
            raise e.Problem('Selecciona un servicio existente del cliente.')
        url=_url(c,entry['url']);path=urlsplit(url).path
        if url in urls or path in paths:raise e.Problem('Cada URL y ruta de entrada solo puede asignarse a un servicio.')
        urls.add(url);paths.add(path)
        pages.append({'service':entry['service'],'url':url})
    event=body.get('lead_event') or None
    if event and (not isinstance(event,str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,39}',event) or event in ('page_view','session_start','first_visit','scroll','click','user_engagement','view_search_results','form_submit','form_start','file_download') or _safe(event)!=event):
        raise e.Problem('Introduce un evento de éxito específico, no una interacción genérica.')
    value={'pages':sorted(pages,key=lambda x:(x['service'],x['url'])),
           'ga4_domain_confirmed':body.get('ga4_domain_confirmed',False),'lead_event':event}
    with _LOCK, closing(db()) as d,d:
        _schema(d)
        d.execute('INSERT OR REPLACE INTO cro_maps VALUES(?,?,?)',(*scope(c),json.dumps(value,ensure_ascii=False)))
    return value


def _cid(value):
    if not re.fullmatch(r'[0-9]{1,20}',str(value)):raise ValueError('invalid resource')
    return str(value)


def _ads(c,period,urls):
    tz=learning._account(c)
    a,b=period
    query=f"""SELECT campaign.id, landing_page_view.unexpanded_final_url,
    metrics.clicks, metrics.impressions, metrics.cost_micros, metrics.conversions
    FROM landing_page_view WHERE segments.date BETWEEN '{a}' AND '{b}'
    AND campaign.advertising_channel_type = 'SEARCH'
    ORDER BY metrics.cost_micros DESC LIMIT {LIMIT}"""
    rows=e.query(c,query,LIMIT)
    seen=set();out={};omitted=0
    for row in rows:
        try:url=_url(c,row['landingPageView']['unexpandedFinalUrl'])
        except (e.Problem,ValueError,TypeError,KeyError):omitted+=1;continue
        if url not in urls:omitted+=1;continue
        cid=_cid(row['campaign']['id'])
        if (url,cid) in seen:raise ValueError('duplicate Ads row')
        seen.add((url,cid))
        if not isinstance(row.get('metrics'),dict):raise ValueError('missing metrics')
        metrics={k:learning._number(row['metrics'].get(k,0)) for k in ('clicks','impressions','costMicros','conversions')}
        out.setdefault(url,[]).append({'campaign_id':cid,'metrics':metrics})
    result={}
    for url,items in out.items():
        total={k:sum(r['metrics'][k] for r in items) for k in ('clicks','impressions','costMicros','conversions')}
        result[url]={'metrics':learning._metrics({'metrics':total}),'campaigns':[
            {'campaign_id':r['campaign_id'],'metrics':learning._metrics(r)} for r in items]}
    return result,{'rows':len(rows),'unmapped_rows':omitted,'at_limit':len(rows)>=LIMIT,'timezone':str(tz),'currency':'EUR'}


def _inventory(c,urls):
    # Connect configured keywords to a page only if ALL returned enabled RSA URL
    # sets in the group point to the same approved URL. Other ad types, keyword
    # final URL overrides and routing at delivery can differ: not attribution.
    ads=e.query(c,"SELECT campaign.id, campaign.status, ad_group.id, ad_group.status, ad_group_ad.status, ad_group_ad.ad.id, ad_group_ad.ad.final_urls, ad_group_ad.ad.final_mobile_urls, ad_group_ad.policy_summary.approval_status FROM ad_group_ad WHERE campaign.advertising_channel_type = 'SEARCH' AND campaign.status != REMOVED AND ad_group.status != REMOVED AND ad_group_ad.status = ENABLED AND ad_group_ad.ad.type = RESPONSIVE_SEARCH_AD LIMIT 500",500)
    keywords=e.query(c,"SELECT campaign.id, ad_group.id, ad_group_criterion.status, ad_group_criterion.negative, ad_group_criterion.keyword.text, ad_group_criterion.keyword.match_type, ad_group_criterion.final_urls, ad_group_criterion.final_mobile_urls FROM ad_group_criterion WHERE campaign.advertising_channel_type = 'SEARCH' AND campaign.status != REMOVED AND ad_group.status != REMOVED AND ad_group_criterion.status = ENABLED AND ad_group_criterion.type = KEYWORD LIMIT 1000",1000)
    coverage={'ads_rows':len(ads),'keyword_rows':len(keywords),'at_limit':len(ads)>=500 or len(keywords)>=1000,
              'unresolved_groups':0}
    if coverage['at_limit']:return {},coverage
    groups={}
    for row in ads:
        ad=row.get('adGroupAd',{})
        if ad.get('status')!='ENABLED':continue
        key=(_cid(row['campaign']['id']),_cid(row['adGroup']['id']))
        g=groups.setdefault(key,{'urls':set(),'unknown':False,'ads':[], 'campaign_status':row['campaign'].get('status','UNKNOWN'),'group_status':row['adGroup'].get('status','UNKNOWN')})
        raw=(ad.get('ad',{}).get('finalUrls') or [])+(ad.get('ad',{}).get('finalMobileUrls') or [])
        if not isinstance(raw,list) or not raw:g['unknown']=True;continue
        for u in raw:
            try:page=_url(c,u)
            except (e.Problem,ValueError,TypeError):g['unknown']=True;continue
            if page not in urls:g['unknown']=True
            else:g['urls'].add(page)
        status=ad.get('policySummary',{}).get('approvalStatus')
        approval=status if status in ('APPROVED','APPROVED_LIMITED','DISAPPROVED','UNDER_REVIEW','UNKNOWN','UNSPECIFIED') else 'UNKNOWN'
        g['ads'].append({'ad_id':_cid(ad['ad']['id']),'approval':approval})
    matched={}
    for (cid,gid),g in groups.items():
        if g['unknown'] or len(g['urls'])!=1:coverage['unresolved_groups']+=1;continue
        matched[(cid,gid)]={'campaign_id':cid,'group_id':gid,'url':next(iter(g['urls'])),'campaign_status':g['campaign_status'],'group_status':g['group_status'],'ads':g['ads'],'keywords':[]}
    for row in keywords:
        criterion=row.get('adGroupCriterion',{})
        if criterion.get('negative') or criterion.get('status')!='ENABLED':continue
        g=matched.get((_cid(row['campaign']['id']),_cid(row['adGroup']['id'])))
        if not g:continue
        overrides=(criterion.get('finalUrls') or [])+(criterion.get('finalMobileUrls') or [])
        if overrides:
            try:
                if any(_url(c,u)!=g['url'] for u in overrides):continue
            except (e.Problem,ValueError,TypeError):continue
        kw=criterion.get('keyword',{});term=kw.get('text');match=kw.get('matchType')
        if isinstance(term,str) and 0<len(term)<=80 and _safe(term)==term and match in ('EXACT','PHRASE','BROAD'):
            g['keywords'].append({'text':term,'match':match})
    out={}
    for g in matched.values():out.setdefault(g['url'],[]).append(g)
    return out,coverage


def _ga4(c,period,settings,urls):
    prop=str(o.profile(c)['ga4_property'])
    if not re.fullmatch(r'\d+',prop) or not settings['ga4_domain_confirmed']:
        raise e.Problem('Confirma que GA4 mide exclusivamente las rutas del dominio aprobado.')
    dimensions=['landingPage','sessionDefaultChannelGroup']
    metrics=['sessions','engagedSessions','keyEvents','sessionKeyEventRate']
    lead_metric=None
    if settings['lead_event'] and o.profile(c)['verified_measurement']:
        lead_metric='sessionKeyEventRate:'+settings['lead_event'];metrics.append(lead_metric)
    paths={urlsplit(url).path:url for url in urls}
    payload={'dateRanges':[{'startDate':period[0],'endDate':period[1]}],
             'dimensions':[{'name':k} for k in dimensions],'metrics':[{'name':k} for k in metrics],
             'dimensionFilter':{'andGroup':{'expressions':[
               {'filter':{'fieldName':'landingPage','inListFilter':{'values':sorted(paths),'caseSensitive':True}}},
               {'filter':{'fieldName':'sessionDefaultChannelGroup','inListFilter':{'values':list(CHANNELS),'caseSensitive':True}}}
             ]}},'limit':str(LIMIT),'returnPropertyQuota':True}
    endpoint=f'https://analyticsdata.googleapis.com/v1beta/properties/{prop}:runReport'
    headers={'Authorization':'Bearer '+e.token()}
    event_error=False
    try:response=e.request(endpoint,payload,headers)
    except e.Problem:
        if not lead_metric:raise
        # A specific event may not be registered/compatible. Keep the aggregate
        # report and expose the missing rate, never replace it with all events.
        event_error=True;metrics.remove(lead_metric)
        payload['metrics']=[{'name':k} for k in metrics]
        response=e.request(endpoint,payload,headers)
    dh=[x['name'] for x in response.get('dimensionHeaders',[])]
    mh=[x['name'] for x in response.get('metricHeaders',[])]
    if set(dh)!=set(dimensions) or len(dh)!=len(dimensions) or set(mh)!=set(metrics) or len(mh)!=len(metrics):
        raise ValueError('unexpected GA4 report schema')
    rows=response.get('rows',[])
    if not isinstance(rows,list) or len(rows)>LIMIT:raise ValueError('invalid GA4 rows')
    result={};omitted=0
    for row in rows:
        dv=[x['value'] for x in row['dimensionValues']];mv=[x['value'] for x in row['metricValues']]
        if len(dv)!=len(dh) or len(mv)!=len(mh):raise ValueError('invalid GA4 row')
        dim=dict(zip(dh,dv));m=dict(zip(mh,mv))
        url=paths.get(dim['landingPage']);channel=dim['sessionDefaultChannelGroup']
        if not url or channel not in CHANNELS:omitted+=1;continue
        if channel in result.get(url,{}):raise ValueError('duplicate GA4 row')
        m={k:learning._number(v) for k,v in m.items()}
        if (m['sessions']!=int(m['sessions']) or m['engagedSessions']!=int(m['engagedSessions'])
            or m['engagedSessions']>m['sessions'] or any(v>1 for k,v in m.items() if k.startswith('sessionKeyEventRate'))):
            raise ValueError('invalid GA4 rate or count')
        result.setdefault(url,{})[channel]={'sessions':int(m['sessions']),'engaged_sessions':int(m['engagedSessions']),
            'all_key_events':float(m['keyEvents']),'all_key_event_session_rate_pct':float(m['sessionKeyEventRate']*100),
            'lead_event_session_rate_pct':float(m[lead_metric]*100) if lead_metric in m else None}
    meta=response.get('metadata',{})
    count=int(response['rowCount']) if 'rowCount' in response else None
    if count is not None and count<len(rows):raise ValueError('invalid GA4 rowCount')
    tz=meta.get('timeZone')
    try:tz=str(ZoneInfo(tz))
    except (ValueError,TypeError,KeyError):tz=None
    coverage={'rows':len(rows),'unmapped_rows':omitted,'at_limit':len(rows)>=LIMIT or (count is not None and count>len(rows)),
              'row_count_known':count is not None,'timezone':tz,'thresholded':bool(meta.get('subjectToThresholding')),
              'other_row':bool(meta.get('dataLossFromOtherRow')),
              'sampled':bool(meta.get('samplingMetadatas')),'truncated':bool(meta.get('dataTruncationReasons') or meta.get('schemaRestrictionResponse')),
              'lead_rate_unavailable':event_error}
    return result,coverage


def _gsc(c,period,urls):
    _,site=seo.scope(c)
    data,coverage=seo._report(c,site,period,'pages',[],{'Authorization':'Bearer '+e.token()})
    return {u:m for u,m in data.items() if u in urls},{**coverage,'timezone':'America/Los_Angeles','unmapped_rows':sum(u not in urls for u in data)}


def _audit(c,url):
    r=o.check_landing(c,url)
    final=r.get('final_url')
    canonical=r.get('canonical')
    return {'status':r['status'],'redirected':final!=url,'canonical_matches':canonical==final if canonical else None,
            'has_title':bool(r.get('title')),'h1_count':len(r.get('h1',[])),'has_description':bool(r.get('description')),
            'noindex':'noindex' in str(r.get('robots','')).lower(),'forms':r.get('forms',0),'contact_links':r.get('contact_links',0),
            'note':'HTML estático: no acredita funcionamiento de formulario, aprobación, accesibilidad ni conversiones.'}


def _actions(page,profile,coverage):
    actions=[]
    def add(priority,code,message):actions.append({'priority':priority,'code':code,'message':message})
    ads=(page['ads'] or {}).get('metrics')
    gsc=page['gsc'];ga=page['ga4'];html=page['technical']
    ads_ok=not coverage.get('ads',{}).get('at_limit')
    ga_cov=coverage.get('ga4',{})
    ga_ok=not any(ga_cov.get(x) for x in ('at_limit','thresholded','other_row','sampled','truncated')) and ga_cov.get('row_count_known') and ga_cov.get('timezone')
    gsc_ok=not coverage.get('gsc',{}).get('at_limit')
    if html:
        if html['status']!=200:add('critical','http','Comprobar el HTTP final y corregir el destino antes de dirigir tráfico.')
        if html['redirected']:add('review','redirect','Verificar que la redirección preserve intención y medición.')
        if html['noindex'] or html['canonical_matches'] is False:add('high','index','Revisar noindex/canonical según la estrategia SEO de esta página.')
        if not html['has_title'] or html['h1_count']!=1 or not html['has_description']:add('review','content','Revisar title, H1 y descripción; no son prueba de calidad comercial.')
        if not html['forms'] and not html['contact_links']:add('review','cta','Comprobar CTA y formulario en navegador; HTML estático no detectó contacto.')
    if ads and ads_ok and ads['clicks']>=profile['min_clicks'] and not ads['conversions']:
        if not profile['verified_measurement']:add('critical','measurement','Auditar éxito real y objetivos primarios antes de optimizar pujas.')
        elif profile['target_cpa'] and ads['cost']>=2*float(profile['target_cpa']):
            add('high','paid_review','Gasto ≥2× CPA objetivo sin conversiones Ads; revisar intención, negativas, RSA y landing. No pausar automáticamente.')
        else:add('review','paid_review','Tráfico sin conversiones Ads; contrastar intención y calidad de señal.')
    if gsc and gsc_ok and gsc['impressions']>=100 and 4<=gsc['position']<=20 and gsc['ctr']<.02:
        add('review','organic_ctr','Revisar intención, snippet y SERP: CTR orgánico bajo en esta muestra.')
    if ga and ga_ok:
        for channel,m in ga.items():
            if m['sessions']>=30 and m['engaged_sessions']/m['sessions']<.3:
                add('review','engagement','Baja proporción de sesiones con interacción en '+channel+'; revisar experiencia móvil y mensaje. No demuestra fallo CRO.')
            if m['sessions']>=30 and m['lead_event_session_rate_pct']==0:
                add('high','lead_signal','Sin sesiones con el evento específico en '+channel+'; comprobar recepción y recorrido antes de concluir ausencia de leads.')
    if ga and ga_ok:
        paid=ga.get('Paid Search');organic=ga.get('Organic Search')
        if ads and ads_ok and ads['clicks']>=profile['min_clicks'] and not ads['conversions'] and paid and paid['sessions']>=30 and paid['engaged_sessions']/paid['sessions']<.3:
            add('high','paid_landing_hypothesis','Search Ads sin conversiones y poca interacción en Paid Search. Contrastar coherencia keyword/RSA/landing, móvil y medición; Paid Search GA4 puede incluir otras plataformas.')
        if paid and organic and min(paid['sessions'],organic['sessions'])>=30:
            a,b=paid['lead_event_session_rate_pct'],organic['lead_event_session_rate_pct']
            if a is not None and b is not None and abs(a-b)>=10:
                add('review','channel_gap','Diferencia ≥10 puntos en la tasa del evento específico entre Paid Search y Organic Search. Comparar intención, mensaje y recorrido; audiencias distintas, no causalidad.')
    if any(a['approval'] in ('DISAPPROVED','APPROVED_LIMITED') for g in page['groups'] for a in g['ads']):
        add('high','policy','RSA con limitación o desaprobación: revisar política y destino, no eludirla.')
    return actions


def _service_summaries(pages):
    out=[]
    for service in sorted({p['service'] for p in pages}):
        rows=[p for p in pages if p['service']==service]
        ads=[p['ads']['metrics'] for p in rows if p['ads']]
        gsc=[p['gsc'] for p in rows if p['gsc']]
        channels={}
        for channel in CHANNELS:
            ga=[p['ga4'][channel] for p in rows if p['ga4'] and channel in p['ga4']]
            channels[channel]={'observed_pages':len(ga),'sessions':sum(x['sessions'] for x in ga) if ga else None,
                               'all_key_events':sum(x['all_key_events'] for x in ga) if ga else None}
        out.append({'service':service,'mapped_pages':len(rows),'ads_observed_pages':len(ads),'gsc_observed_pages':len(gsc),
                    'ads_clicks_observed':sum(x['clicks'] for x in ads) if ads else None,
                    'ads_cost_observed_eur':round(sum(x['cost'] for x in ads),2) if ads else None,
                    'ads_conversions_observed':round(sum(x['conversions'] for x in ads),3) if ads else None,
                    'gsc_clicks_observed':sum(x['clicks'] for x in gsc) if gsc else None,
                    'ga4_channels':channels,'actions':sum(len(x['actions']) for x in rows)})
    return out


def _record(r):
    return {'id':r['id'],'kind':'cro_scan','status':r['status'],'created':r['created'],'days':r['days'],'result':json.loads(r['result'])}


def compact(record):
    r=record['result']
    return {**{k:v for k,v in record.items() if k!='result'},'period':r['period'],'coverage':r['coverage'],
            'errors':r['errors'],'page_count':len(r['pages']),'action_count':sum(len(p['actions']) for p in r['pages']),
            'services':sorted({p['service'] for p in r['pages']}),'note':NOTE}


def get(db,c,ident):
    key=scope(c)
    with closing(db()) as d:
        if not _has(d,'cro_scans'):raise e.Problem('Análisis CRO no encontrado.')
        r=d.execute('SELECT * FROM cro_scans WHERE client=? AND binding=? AND mapping=? AND id=?',(*key,_hash(_config(d,key)),ident)).fetchone()
        if not r:raise e.Problem('Análisis CRO no encontrado en el mapa actual.')
        return _record(r)


def history(db,c,limit=20):
    key=scope(c)
    with closing(db()) as d:
        if not _has(d,'cro_scans'):return []
        return [compact(_record(r)) for r in d.execute('SELECT * FROM cro_scans WHERE client=? AND binding=? AND mapping=? ORDER BY created DESC,rowid DESC LIMIT ?',(*key,_hash(_config(d,key)),limit))]


def summary(db,c):
    settings=config(db,c);items=history(db,c,1)
    return {'configured':bool(settings['pages']),'page_count':len(settings['pages']),
            'latest':items[0] if items else None,'note':NOTE}


def scan(db,c,days=28,*,audit_pages=False,now=None):
    if type(days)!=int or days not in (7,14,28) or type(audit_pages)!=bool:raise e.Problem('Periodo CRO: 7, 14 o 28 días.')
    stamp=now or datetime.now(timezone.utc)
    day=stamp.astimezone(ZoneInfo('America/Los_Angeles')).date()
    profile=o.profile(c)
    end=day-timedelta(days=max(4,profile['conversion_lag_days']+1))
    period=[(end-timedelta(days=days-1)).isoformat(),end.isoformat()]
    options=_hash([audit_pages,period,profile['verified_measurement'],profile['min_clicks'],profile['target_cpa']])
    with _LOCK:
        key=scope(c);settings=config(db,c)
        if not settings['pages']:raise e.Problem('Configura primero el mapa de servicios y URLs públicas.')
        # Services can change in the client profile. Never reuse obsolete map entries.
        if any(p['service'] not in c.get('services',[]) for p in settings['pages']):raise e.Problem('Revisa el mapa: cambiaron los servicios del cliente.')
        identity=(*key,_hash(settings),day.isoformat(),days,options)
        with closing(db()) as d,d:
            _schema(d)
            old=d.execute('SELECT * FROM cro_scans WHERE client=? AND binding=? AND mapping=? AND day=? AND days=? AND options=?',identity).fetchone()
            if old and old['status']=='COMPLETE':return _record(old)
        urls={x['url'] for x in settings['pages']}
        result={'period':period,'pages':[],'coverage':{},'errors':{},'measurement_confirmed_at_capture':profile['verified_measurement'],
                'lead_event':settings['lead_event'],'note':NOTE}
        datasets={}
        def collect(name,fn):
            try:
                data,coverage=fn();datasets[name]=data;result['coverage'][name]=coverage
            except (e.Problem,ValueError,TypeError,KeyError,AttributeError,OSError):
                result['errors'][name]='Fuente no disponible o respuesta no verificable; revisar configuración y permisos.'
        collect('ads',lambda:_ads(c,period,urls))
        collect('inventory',lambda:_inventory(c,urls))
        collect('ga4',lambda:_ga4(c,period,settings,urls))
        collect('gsc',lambda:_gsc(c,period,urls))
        technical={}
        if audit_pages:
            ordered=sorted(urls,key=lambda u:(-datasets.get('ads',{}).get(u,{}).get('metrics',{}).get('clicks',0),u))
            for u in ordered[:5]:
                try:technical[u]=_audit(c,u)
                except (e.Problem,ValueError,TypeError,KeyError,OSError):result['errors']['html:'+u]='No se pudo verificar el HTML.'
            result['coverage']['html']={'checked':len(technical),'requested':min(5,len(urls)),'not_requested':max(0,len(urls)-5)}
        for entry in settings['pages']:
            url=entry['url']
            page={**entry,'ads':datasets.get('ads',{}).get(url),'gsc':datasets.get('gsc',{}).get(url),
                  'ga4':datasets.get('ga4',{}).get(url),'groups':datasets.get('inventory',{}).get(url,[]),'technical':technical.get(url)}
            page['actions']=_actions(page,profile,result['coverage']);result['pages'].append(page)
        result['services']=_service_summaries(result['pages'])
        for coverage in result['coverage'].values():
            if any(coverage.get(k) for k in ('at_limit','thresholded','other_row','sampled','truncated','lead_rate_unavailable')):result['errors'].setdefault('coverage','Hay señales de cobertura limitada; no extrapolar.')
        if 'ga4' in result['coverage'] and (not result['coverage']['ga4']['timezone'] or not result['coverage']['ga4']['row_count_known']):
            result['errors']['ga4_metadata']='Zona horaria o número de filas no verificable.'
        if result['coverage'].get('gsc',{}).get('omitted'):result['errors']['gsc_coverage']='Filas no verificables en GSC.'
        status='PARTIAL' if result['errors'] else 'COMPLETE'
        ident=old['id'] if old else uuid.uuid4().hex
        with closing(db()) as d,d:
            fresh=e.client(c['id'])
            if scope(fresh)!=key or _hash(_config(d,key))!=identity[2] or o.profile(fresh)!=profile or fresh.get('services')!=c.get('services'):
                raise e.Problem('La configuración cambió durante la captura.')
            d.execute('INSERT OR REPLACE INTO cro_scans VALUES(?,?,?,?,?,?,?,?,?,?)',
                      (ident,*identity,stamp.isoformat(),status,json.dumps(result,ensure_ascii=False)))
        return get(db,c,ident)
