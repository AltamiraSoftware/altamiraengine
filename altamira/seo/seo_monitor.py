"""Read-only, local Search Console snapshots, independent of AI and Ads."""
import hashlib
import json
import math
import threading
import unicodedata
import uuid
from contextlib import closing
from datetime import datetime, timedelta, timezone
from urllib.parse import quote
from zoneinfo import ZoneInfo
from altamira.core import engine as e
from altamira.ads import optimization as o
from altamira.seo import seo_intelligence as seo

NOTE = ('Datos finales de búsqueda web (hora de California), no atribución causal. '
        'Los totales proceden de una consulta por propiedad. Las filas por página y término '
        'son una muestra de Google; ausencia de fila no significa cero. Las alertas son '
        'heurísticas para revisión, no órdenes de modificar contenidos o campañas.')
_LOCK = threading.RLock()
DAYS = (7, 14, 28)
DATASETS = ('opportunities', 'pages', 'keywords', 'overlap')
LIMIT = 1000


def scope(c):
    site = o.profile(c)['gsc_site']
    host = c['domain'].removeprefix('www.')
    if site not in ('sc-domain:'+host, 'https://'+host+'/', 'https://www.'+host+'/'):
        raise e.Problem('Configura una propiedad Search Console del dominio del cliente.')
    return c['id'], site


def _exists(d, table):
    return bool(d.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(table,)).fetchone())


def _schema(d):
    d.execute('''CREATE TABLE IF NOT EXISTS seo_vocab(client TEXT NOT NULL, property TEXT NOT NULL,
              terms TEXT NOT NULL, PRIMARY KEY(client,property))''')
    d.execute('''CREATE TABLE IF NOT EXISTS seo_scans(id TEXT PRIMARY KEY, client TEXT NOT NULL,
              property TEXT NOT NULL, day TEXT NOT NULL, days INTEGER NOT NULL, binding TEXT NOT NULL,
              created TEXT NOT NULL, status TEXT NOT NULL, result TEXT NOT NULL,
              UNIQUE(client,property,day,days,binding))''')


def _terms(d, key):
    if not _exists(d,'seo_vocab'):return []
    r = d.execute('SELECT terms FROM seo_vocab WHERE client=? AND property=?',key).fetchone()
    return json.loads(r['terms']) if r else []


def vocabulary(db,c):
    key = scope(c)
    with closing(db()) as d:
        return _terms(d,key)


def _normalized(s):
    return ' '.join(unicodedata.normalize('NFC',s).split())


def configure(db,c,terms,reviewed):
    from altamira.evidence.client_documents import _safe
    if reviewed is not True:
        raise e.Problem('Confirma que son términos de estudio sin datos personales.')
    if not isinstance(terms,list) or len(terms)>40:
        raise e.Problem('Máximo 40 palabras clave aprobadas.')
    clean = {}
    for term in terms:
        if not isinstance(term,str) or not 1<=len(term)<=80 or any(unicodedata.category(x).startswith('C') for x in term):
            raise e.Problem('Término inválido (máximo 80 caracteres).')
        term = _normalized(term)
        if not term or '@' in term or '://' in term or _safe(term)!=term:
            raise e.Problem('No incluyas contactos, URLs ni credenciales.')
        clean.setdefault(term.casefold(),term)
    key = scope(c)
    with _LOCK, closing(db()) as d, d:
        _schema(d)
        d.execute('INSERT OR REPLACE INTO seo_vocab VALUES(?,?,?)',(*key,json.dumps(list(clean.values()),ensure_ascii=False)))
    return {'terms':list(clean.values())}


def _binding(terms):
    return hashlib.sha256(json.dumps(terms,ensure_ascii=False).encode()).hexdigest()


def _regex(terms):
    # RE2 literal alternatives anchored to whole approved terms.
    return '(?i)^(?:'+'|'.join(''.join(('\\' if ch in r'\.^$|?*+()[]{}' else '')+ch for ch in t) for t in terms)+')$'


def _metrics(row):
    out={}
    for k in ('clicks','impressions','ctr','position'):
        v=row[k]
        if isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) or v<0:
            raise ValueError('invalid metric')
        out[k]=v
    if out['ctr']>1 or out['clicks']>out['impressions'] or (out['impressions'] and out['position']<1):
        raise ValueError('invalid metric range')
    return out


def _report(c,site,period,kind,terms,headers):
    dimensions={'site':[],'pages':['page'],'keywords':['query','page']}[kind]
    aggregation='byProperty' if kind=='site' else 'byPage'
    payload={'startDate':period[0],'endDate':period[1],'type':'web','dataState':'final',
             'dimensions':dimensions,'aggregationType':aggregation,'rowLimit':1 if kind=='site' else LIMIT}
    if kind=='keywords':
        payload['dimensionFilterGroups']=[{'filters':[{'dimension':'query','operator':'includingRegex','expression':_regex(terms)}]}]
    response=e.request(seo.GSC+'webmasters/v3/sites/'+quote(site,safe='')+'/searchAnalytics/query',payload,headers)
    if response.get('responseAggregationType',aggregation)!=aggregation:
        raise ValueError('unexpected aggregation')
    rows=response.get('rows',[])
    if not isinstance(rows,list) or len(rows)>payload['rowLimit']:
        raise ValueError('unexpected rows')
    result={}; omitted=0
    approved={t.casefold():t for t in terms}
    for row in rows:
        try:
            keys=row.get('keys',[])
            if not isinstance(keys,list) or len(keys)!=len(dimensions):raise ValueError()
            if kind=='site':key='site'
            else:
                _,url=seo.property_url(c,keys[-1])
                from altamira.evidence.client_documents import _safe
                if _safe(url)!=url:raise ValueError()
                if kind=='keywords':
                    term=approved.get(_normalized(keys[0]).casefold())
                    if term is None:raise ValueError()
                    key=(term,url)
                else:key=url
            metric=_metrics(row)
        except (e.Problem,ValueError,TypeError,KeyError,AttributeError):
            if kind=='site':raise ValueError('invalid totals') from None
            omitted+=1
            continue
        if key in result:raise ValueError('duplicate key')
        result[key]=metric
    return result, {'returned':len(rows),'accepted':len(result),'omitted':omitted,'at_limit':kind!='site' and len(rows)==LIMIT}


def _observations(cur,old):
    flags=[]
    if not cur:return flags
    if cur['impressions']>=100 and 4<=cur['position']<=20 and cur['ctr']<.02:
        flags.append('Revisar intención, title y snippet: CTR bajo en esta muestra.')
    if old and min(cur['impressions'],old['impressions'])>=100:
        if old['clicks']>=20 and cur['clicks']<=.7*old['clicks']:
            flags.append('Clics -30% o más: contrastar estacionalidad e indexación.')
        if cur['position']-old['position']>=3:
            flags.append('Posición media empeoró 3 o más: revisar mezcla de búsquedas.')
        if old['clicks']>=20 and cur['clicks']>=1.3*old['clicks']:
            flags.append('Clics +30% o más: investigar qué puede estar funcionando.')
    return flags


def _compare(cur,old,kind):
    items=[]
    for key in cur.keys()|old.keys():
        row={'url':key[-1] if kind=='keywords' else key,'current':cur.get(key),'previous':old.get(key)}
        if kind=='keywords':row['term']=key[0]
        row['observations']=_observations(row['current'],row['previous'])
        items.append(row)
    return sorted(items,key=lambda r:(-bool(r['observations']),-(r['current'] or {}).get('impressions',0),r['url'],r.get('term','')))


def _overlap(rows):
    groups={}
    for row in rows:
        if row['current'] and row['current']['impressions']>=20:
            groups.setdefault(row['term'],[]).append(row)
    out=[]
    for term,group in sorted(groups.items()):
        group.sort(key=lambda r:r['current']['impressions'],reverse=True)
        if len(group)>=2 and group[1]['current']['impressions']>=.2*sum(x['current']['impressions'] for x in group):
            out.append({'term':term,'pages':[{'url':x['url'],**x['current']} for x in group[:5]],
                        'note':'Posible solapamiento de intención; no demuestra canibalización. Revisar SERP y objetivo de cada página.'})
    return out


def _record(r):
    return {'id':r['id'],'kind':'seo_scan','status':r['status'],'created':r['created'],'day':r['day'],'days':r['days'],
            'property':r['property'],'result':json.loads(r['result'])}


def compact(record):
    r=record['result']
    return {**{k:v for k,v in record.items() if k!='result'},'period':r['period'],'previous_period':r['previous_period'],
            'site':r['site'],'coverage':r['coverage'],'errors':r['errors'],
            'opportunity_count':len(r['opportunities']),'overlap_count':len(r['overlap']),
            'keyword_rows':len(r['keywords']),'note':NOTE}


def _visible(record,terms):
    approved=set(terms)
    for k in ('keywords','overlap'):
        record['result'][k]=[r for r in record['result'][k] if r['term'] in approved]
    return record


def get(db,c,ident):
    key=scope(c)
    with closing(db()) as d:
        if not _exists(d,'seo_scans'):raise e.Problem('Análisis SEO no encontrado en esta propiedad.')
        r=d.execute('SELECT * FROM seo_scans WHERE client=? AND property=? AND id=?',(*key,ident)).fetchone()
        if not r:raise e.Problem('Análisis SEO no encontrado en esta propiedad.')
        return _visible(_record(r),_terms(d,key))


def history(db,c,limit=20):
    try:key=scope(c)
    except e.Problem:return []
    with closing(db()) as d:
        if not _exists(d,'seo_scans'):return []
        terms=_terms(d,key)
        return [compact(_visible(_record(r),terms)) for r in d.execute('SELECT * FROM seo_scans WHERE client=? AND property=? ORDER BY created DESC,rowid DESC LIMIT ?',(*key,limit))]


def summary(db,c):
    try:scope(c)
    except e.Problem:return {'configured':False,'latest':None,'term_count':0,'note':NOTE}
    records=history(db,c,1)
    return {'configured':True,'latest':records[0] if records else None,'term_count':len(vocabulary(db,c)),'note':NOTE}


def scan(db,c,days=28,*,now=None):
    if type(days)!=int or days not in DAYS:raise e.Problem('Periodo SEO: 7, 14 o 28 días.')
    key=scope(c)
    stamp=now or datetime.now(timezone.utc)
    day=stamp.astimezone(ZoneInfo('America/Los_Angeles')).date()
    end=day-timedelta(days=4)
    start=end-timedelta(days=days-1)
    current=[start.isoformat(),end.isoformat()]
    previous=[(start-timedelta(days=days)).isoformat(),(start-timedelta(days=1)).isoformat()]
    with _LOCK:
        terms=vocabulary(db,c);binding=_binding(terms)
        identity=(*key,day.isoformat(),days,binding)
        with closing(db()) as d,d:
            _schema(d)
            old=d.execute('SELECT * FROM seo_scans WHERE client=? AND property=? AND day=? AND days=? AND binding=?',identity).fetchone()
            if old and old['status']=='COMPLETE':return _record(old)
        result={'period':current,'previous_period':previous,'site':{},'coverage':{},'errors':{},
                'pages':[],'keywords':[],'opportunities':[],'overlap':[],'note':NOTE}
        headers={'Authorization':'Bearer '+e.token()}
        for kind in ('site','pages','keywords'):
            if kind=='keywords' and not terms:continue
            reports={}
            for label,period in [('current',current),('previous',previous)]:
                try:
                    reports[label],result['coverage'][kind+'.'+label]=_report(c,key[1],period,kind,terms,headers)
                except (e.Problem,ValueError,TypeError,KeyError,AttributeError):
                    # Google errors can include query/URL details; never persist response text.
                    result['errors'][kind+'.'+label]='No disponible: revisa permisos, propiedad y respuesta de Google.'
            if kind=='site':
                result['site']={k:reports.get(k,{}).get('site') for k in ('current','previous')}
            elif len(reports)==2:
                result[kind]=_compare(reports['current'],reports['previous'],kind)
        result['opportunities']=[r for r in result['pages'] if r['observations']]
        result['overlap']=_overlap(result['keywords'])
        status='PARTIAL' if result['errors'] else 'COMPLETE'
        ident=old['id'] if old else uuid.uuid4().hex
        with closing(db()) as d,d:
            _schema(d)
            # Refuse to save under a property/consent changed while the requests ran.
            if scope(e.client(c['id']))!=key or _binding(_terms(d,key))!=binding:
                raise e.Problem('Propiedad o vocabulario cambiaron durante el análisis.')
            d.execute('INSERT OR REPLACE INTO seo_scans VALUES(?,?,?,?,?,?,?,?,?)',
                      (ident,*identity,stamp.isoformat(),status,json.dumps(result,ensure_ascii=False)))
        return get(db,c,ident)
