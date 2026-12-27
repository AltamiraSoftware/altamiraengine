"""Bounded SEO evidence: indexed status, page-level GSC trends, live HTML.
No raw search terms, arbitrary crawling, indexing requests or site mutations.
"""
import math
from urllib.parse import urlsplit,quote
from altamira.core import engine as e
from altamira.ads import optimization as o

GSC='https://searchconsole.googleapis.com/'

def property_url(c,url):
    url=o.landing(c,url)
    site=o.profile(c)['gsc_site']
    host=c['domain'].removeprefix('www.')
    if site=='sc-domain:'+host:return site,url
    if site not in ('https://'+host+'/','https://www.'+host+'/'):
        raise e.Problem('Configura propiedad GSC autorizada del cliente.')
    if not url.startswith(site):raise e.Problem('URL fuera del prefijo de la propiedad GSC.')
    return site,url

def inspect(c,url):
    site,url=property_url(c,url)
    result=e.request(GSC+'v1/urlInspection/index:inspect',
        {'inspectionUrl':url,'siteUrl':site,'languageCode':'es-ES'},
        {'Authorization':'Bearer '+e.token()})
    record=result.get('inspectionResult',{}).get('indexStatusResult')
    if not isinstance(record,dict):raise e.Problem('Google no devolvió estado de indexación.')
    fields=('verdict','coverageState','robotsTxtState','indexingState','lastCrawlTime','pageFetchState','googleCanonical','userCanonical','crawledAs')
    out={k:record[k] for k in fields if k in record}
    # Avoid exposing query strings, paths on other domains, or referrers to AI.
    for key in ('googleCanonical','userCanonical'):
        if key in out:
            try:out[key]=o.landing(c,out[key])
            except e.Problem:out[key]='fuera del dominio autorizado o con parámetros'
    return {'url':url,'indexed':out,'note':'Versión conocida por Google, no prueba en vivo ni solicitud de indexación.'}

def _report(c,days,offset):
    site=o.profile(c)['gsc_site']
    # Validate property against the configured domain, not an arbitrary supplied URL.
    host=c['domain'].removeprefix('www.')
    if site not in ('sc-domain:'+host,'https://'+host+'/','https://www.'+host+'/'):
        raise e.Problem('Configura propiedad GSC autorizada.')
    a,b=o.date_window(days,offset)
    out=e.request(GSC+'webmasters/v3/sites/'+quote(site,safe='')+'/searchAnalytics/query',
        {'startDate':a,'endDate':b,'dimensions':['page'],'rowLimit':250,'dataState':'final'},
        {'Authorization':'Bearer '+e.token()})
    rows={}
    for row in out.get('rows',[]):
        keys=row.get('keys',[])
        if len(keys)!=1:continue
        try:url=o.landing(c,keys[0])
        except e.Problem:continue
        vals={k:float(row.get(k,0)) for k in ('clicks','impressions','ctr','position')}
        if not all(math.isfinite(x) and x>=0 for x in vals.values()):continue
        rows[url]=vals
    return {'period':[a,b],'rows':rows,'truncated':len(out.get('rows',[]))>=250,
            'omitted':len(out.get('rows',[]))-len(rows)}

def trends(c,days=28):
    current=_report(c,days,3);previous=_report(c,days,days+3)
    items=[]
    for url,cur in current['rows'].items():
        old=previous['rows'].get(url);flags=[]
        # Heuristic review candidates, never a universal CTR or ranking target.
        if cur['impressions']>=100 and 4<=cur['position']<=20 and cur['ctr']<.02:
            flags.append('Revisar intención, título y snippet; CTR bajo en esta muestra.')
        if old and min(old['impressions'],cur['impressions'])>=100:
            if cur['position']-old['position']>=3:flags.append('Posición media empeoró ≥3; revisar composición de consultas y competencia.')
            if old['clicks']>=20 and cur['clicks']<=.7*old['clicks']:flags.append('Clics disminuyeron ≥30%; comprobar estacionalidad e indexación.')
        items.append({'url':url,'current':cur,'previous':old,'observations':flags})
    items.sort(key=lambda r:(bool(r['observations']),r['current']['impressions']),reverse=True)
    return {'period':current['period'],'previous_period':previous['period'],'pages':items[:50],
            'coverage':{'current_rows':len(current['rows']),'previous_rows':len(previous['rows']),
                        'truncated':current['truncated'] or previous['truncated'],'omitted':current['omitted']+previous['omitted']},
            'note':'Páginas, no totales del sitio. Sin consultas individuales. Ausencia de fila no significa cero; posición media/CTR dependen de la mezcla de búsquedas.'}

def audit(c,days=28,*,index_limit=3):
    if type(index_limit)!=int or not 0<=index_limit<=5:raise e.Problem('Máximo 5 inspecciones por auditoría.')
    result={'trends':None,'pages':[],'errors':{}}
    try:result['trends']=trends(c,days)
    except e.Problem as ex:result['errors']['trends']=str(ex)
    urls=list(dict.fromkeys(o.profile(c)['landing_urls'] or ['https://'+c['domain']+'/']))[:8]
    for i,url in enumerate(urls):
        page={'url':url,'observations':[]}
        try:
            live=o.check_landing(c,url);page['live']=live
            if live['status']!=200:page['observations'].append('HTTP final no 200.')
            if not live.get('title'):page['observations'].append('Title no detectado.')
            if len(live.get('h1',[]))!=1:page['observations'].append('Revisar encabezado principal.')
            if not live.get('description'):page['observations'].append('Meta description no detectada.')
            if 'noindex' in live.get('robots','').lower():page['observations'].append('Meta robots contiene noindex.')
            if live.get('canonical') and live['canonical']!=live.get('final_url'):page['observations'].append('Canonical distinto de URL final; revisar intención de consolidación.')
            if not live.get('contact_links') and not live.get('forms'):page['observations'].append('No se detectó CTA de contacto en HTML estático; comprobar render.')
        except e.Problem as ex:page['live_error']=str(ex)
        if i<index_limit and o.profile(c)['gsc_site']:
            try:
                page['index']=inspect(c,url)
                if page['index']['indexed'].get('verdict')!='PASS':page['observations'].append('Revisar estado indexado en Search Console.')
            except e.Problem as ex:page['index_error']=str(ex)
        result['pages'].append(page)
    result['note']='Auditoría de lectura; no modifica web ni solicita indexación. HTML estático no demuestra conversión.'
    return result
