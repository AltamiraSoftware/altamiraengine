"""Local, immutable study captures. One finding per normalized term, no cross-grain sums."""
from collections import defaultdict
from contextlib import closing
import json
from urllib.parse import urlsplit
import uuid

from altamira.ads import keyword_guard as kg, optimization as o, research_ads, sem_candidates
from altamira.ai import turn_store
from altamira.business import business
from altamira.core import engine as e
from altamira.evidence import evidence_flow as flow
from altamira.seo import cro_intelligence as cro

VERSION = 'sem-2'


def url_key(value):
    try:
        u = urlsplit(value)
        if u.scheme == 'https' and u.hostname and not (u.username or u.password or u.port or u.query or u.fragment):
            return 'https://' + u.hostname.lower() + (u.path or '/')
    except ValueError:
        pass
    return None


def decide(x,minimum,complete):
    """All inputs to this rule are safe to share and can be replayed offline."""
    if x['ambiguous']:return 'ABSTENER','Landing o filas de estudio ambiguas'
    if not x['exact']:return 'ABSTENER','Coincidencia probable, no literal'
    if not complete:return 'ABSTENER','Ads parcial o no disponible'
    # sem-1 receipts have no placement states and retain their original semantics.
    states=set(x.get('placement_states',[]))
    if 'UNKNOWN' in states:return 'ABSTENER','Estado de colocación sin confirmar'
    if states=={'PAUSED'}:return 'HISTORICO','Solo colocaciones pausadas; métricas históricas, no gasto activo'
    if len(states)>1:return 'ABSTENER','Historial mixto: separar colocaciones activas y pausadas'
    if x['blocked']:return 'NEGATIVA',None
    if x['placements'] and x['clicks'] is None:return 'ABSTENER','Sin métricas completas de todas las colocaciones'
    if (x['clicks'] or 0)>=minimum and x['conversions']==0:return 'SIN_CONVERSIONES',None
    if x['excluded'] or x['channel'] in ('SEO','EXCLUDED'):return 'ABSTENER','Fuera del canal SEM'
    organic=any((n or 0)>0 for n in x['organic_clicks'])
    if (x['intent'] or 0)>=2 and (x['volume'] or 0)>0 and (organic or (x['conversions'] or 0)>0):return 'DEMANDA',None
    return 'ABSTENER','Muestra insuficiente o demanda sin corroborar'


def evaluate(data):
    if data['version'] not in ('sem-1',VERSION):raise e.Problem('Versión de reglas no disponible.')
    findings = []
    for key, row in sorted(data['terms'].items()):
        estimate = row['estimate']
        paid = row['bought']
        metrics = [p['metrics'] for p in paid]
        exact = all(kg.canonical(x['text']) == kg.canonical(estimate['keyword']) for x in paid)
        observed = bool(metrics) and all(m and m.get('clicks') is not None and m.get('conversions') is not None for m in metrics)
        clicks = sum(int(m['clicks']) for m in metrics) if observed else None
        conversions = sum(float(m['conversions']) for m in metrics) if observed else None
        urls = {url_key(x['url']) for x in row['organic']}
        for x in row['originals']:
            link=x['landing']
            if link:
                if link.startswith('/') and not link.startswith('//'):link='https://'+data['domain']+link
                urls.add(url_key(link))
        operands = {'ambiguous':len(urls)>1 or None in urls or len(row['originals'])>1,
                    'exact':exact,'placements':len(paid),'blocked':bool(row['negatives']),
                    'clicks':clicks,'conversions':conversions,'intent':estimate['intent_level'],
                    'volume':estimate['volume'],'excluded':estimate['excluded'],'channel':estimate['recommended_channel'],
                    'organic_clicks':[q.get('clicks') for q in row['organic'] if kg.canonical(q.get('query',q['study_term']))==kg.canonical(estimate['keyword'])]}
        status={}
        if data['version']==VERSION:
            states=[p.get('state','ACTIVE' if p.get('active') else 'UNKNOWN') for p in paid]
            operands['placement_states']=states
            status['state']='NOT_BOUGHT' if not states else states[0] if len(set(states))==1 else 'MIXED'
        rule,reason = decide(operands,data['min_clicks'],data['ads']['complete'])
        findings.append({**status,'key':key,'keyword':estimate['keyword'],'rule':rule,'operands':operands,
                         'reason':reason,'clicks':clicks,'conversions':conversions,
                         'match':('exacta' if exact else 'probable') if paid else 'sin compra observada',
                         'landing':next(iter(urls)) if len(urls)==1 else None})
    return sorted(findings,key=lambda x:('NEGATIVA','SIN_CONVERSIONES','DEMANDA','ABSTENER','HISTORICO').index(x['rule']))


def capture(db,c,days):
    account = e.customer(c)
    before = research_ads.dataset(c,db)
    raw = {}
    result = research_ads.compare(c,days,db,capture=raw)
    profile = o.profile(c)
    period = list(o.date_window(days))
    data = {'version':VERSION,'captured':turn_store.now(),'market':c.get('location'),'study':before,
            'domain':c['domain'],'min_clicks':profile['min_clicks'],'ads':{k:result[k] for k in ('currency','coverage','partial_sources','complete')},
            'terms':{},'gsc':{'status':'NOT_CONFIGURED','period':list(o.date_window(days,3))},
            'ga4':{'status':'NOT_CONFIGURED','period':period}}
    data['ads'].update(period=period,errors=sorted(result['errors']))
    owners = [n for n,s in enumerate(before['sources']) for _ in range(s['rows'])]
    path = e.ROOT/'research'/(c['id']+'.csv')
    originals = defaultdict(list)
    for i,x in enumerate(e.parse_research(c,path.read_text(encoding='utf-8-sig'))):
        originals[kg.accentless(x['keyword'])].append({'row':i+1,'source':owners[i] if i<len(owners) else None,
                                                       'keyword':x['keyword'],'landing':x['landing']})
    if research_ads.dataset(c,db)!=before or result['dataset']!=before:raise e.Problem('El estudio cambió. Repite el contraste.')
    performance = defaultdict(list)
    for x in raw['performance']:performance[x['adGroupCriterion']['resourceName']].append(x.get('metrics'))
    for key,estimate in raw['study'].items():
        paid, blocked = [], []
        for p in raw['bought'].get(key,[]):
            values = performance[p['resource']]
            paid.append({k:p[k] for k in ('text','resource','match','active','state')} | {'metrics':values[0] if len(values)==1 else None})
            for cid,gid,n in raw['negatives']:
                if cid in ('*',p['campaign_id']) and gid in (None,p['ad_group_id']) and kg.blocks(n,p['keyword']):
                    blocked.append({'campaign':cid,'group':gid,'negative':n,'resource':p['resource']})
        data['terms'][key] = {'estimate':estimate,'originals':originals[key],'bought':paid,'negatives':blocked,
                              'search_terms':[],'organic':[],'probable_service':sem_candidates.service(estimate,c.get('services',[]))}
    for x in raw['terms']:
        term = x.get('searchTermView',{}).get('searchTerm') or ''
        key = kg.accentless(term)
        if key in data['terms']:
            data['terms'][key]['search_terms'].append({'text':term,'metrics':x.get('metrics'),'group':x.get('adGroup',{}).get('id')})
    if profile.get('gsc_site'):
        try:
            g = flow.search_console(c,days,[x['keyword'] for x in raw['study'].values()],snapshot=True)
            for x in g['data']['study_terms']:data['terms'][kg.accentless(x['study_term'])]['organic'].append(x)
            data['gsc'].update(status='PARTIAL' if g['coverage'].get('page_limit_reached') else 'OBSERVED' if g['data']['study_terms'] else 'NO_MATCH',
                               coverage=g['coverage'],pages=g['data']['pages'])
        except (e.Problem,TypeError,KeyError,ValueError,IndexError):data['gsc']['status']='UNAVAILABLE'
    settings = cro.config(db,c)
    pages = {p['url']:p['service'] for p in settings['pages'] if p['service'] in c.get('services',[])}
    if pages and settings['ga4_domain_confirmed']:
        try:
            rows,coverage = cro._ga4(c,period,settings,set(pages))
            partial = any(coverage.get(k) for k in ('at_limit','thresholded','other_row','sampled','truncated','unmapped_rows'))
            data['ga4'].update(status='PARTIAL' if partial else 'OBSERVED' if rows else 'NO_ROWS',
                               coverage=coverage,by_landing=rows,services=pages,event=settings['lead_event'])
        except (e.Problem,TypeError,KeyError,ValueError):data['ga4']['status']='UNAVAILABLE'
    daily = [{k:x[k] for k in ('day','received','coverage','cohort','version','source','timezone','created')}
             for x in business.daily(db,c,days+1) if period[0]<=x['day']<=period[1]]
    complete = len(daily)==days and all(x['coverage']=='complete' for x in daily)
    data['business'] = {'scope':'cuenta','period':period,'rows':daily,'status':'COMPLETE' if complete else 'PARTIAL' if daily else 'NO_ROWS'}
    snapshot = {'id':uuid.uuid4().hex,'input':data,'findings':evaluate(data)}
    if e.customer(c)!=account:raise e.Problem('Cambio de cuenta durante la captura.')
    with closing(db()) as d,d:
        d.execute('CREATE TABLE IF NOT EXISTS sem_snapshots(id TEXT PRIMARY KEY, client TEXT NOT NULL, customer TEXT NOT NULL, payload TEXT NOT NULL)')
        d.execute('INSERT INTO sem_snapshots VALUES(?,?,?,?)',(snapshot['id'],c['id'],account,json.dumps(snapshot,allow_nan=False)))
    return {**result,'snapshot':snapshot}


def portable(snapshot,keywords):
    data=snapshot['input']
    selected={kg.accentless(k) for k in keywords}
    rows=[{k:x[k] for k in ('rule','reason','operands')} for x in snapshot['findings'] if x['key'] in selected]
    return {'version':data['version'],'captured':data['captured'],'period':data['ads']['period'],
            'study':data['study']['study_sha256'],'minimum':data['min_clicks'],'complete':data['ads']['complete'],
            'currency':data['ads']['currency'],'coverage':data['ads']['coverage'],'observations':rows}


def load(db,c,ident=None):
    with closing(db()) as d:
        if d.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='sem_snapshots'").fetchone():
            row=d.execute('SELECT payload FROM sem_snapshots WHERE client=? AND customer=? AND (? IS NULL OR id=?) ORDER BY rowid DESC LIMIT 1',
                          (c['id'],e.customer(c),ident,ident)).fetchone()
            if row:return json.loads(row[0])
    raise e.Problem('Sin captura en esta cuenta.')
