"""Aggregate commercial cohorts, versioned imports, local reconciliation.

No personal fields, click IDs, customer-level records, network calls or mutation
permissions. Days are first-contact cohorts, not dates of later funnel events.
"""
import csv
import hashlib
import io
import json
import re
import unicodedata
import uuid
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from altamira.core import engine as e
from altamira.ai import turn_store

STAGES=('received','qualified','booked','customers')
PAID=tuple('ads_'+k for k in STAGES)
FIELDS=('day',*STAGES,*PAID,'coverage','attribution','cohort')
SOURCES=('manual','crm_aggregate','consolidated')
MAX_ROWS=366
NOTE=("Cohortes agregadas por fecha de primera solicitud, declaradas por el operador. "
      "No contienen identidad ni emparejamiento de clics. El gasto y las conversiones Ads "
      "pueden corresponder a fechas de interacción, no de solicitud; los cocientes por periodo "
      "son orientativos, no CPA atribuido, ni certificación de la medición ni autorización.")
SCHEMA=(
"""CREATE TABLE IF NOT EXISTS business_daily(
 id TEXT PRIMARY KEY, client TEXT NOT NULL, customer TEXT NOT NULL, day TEXT NOT NULL,
 version INTEGER NOT NULL, timezone TEXT NOT NULL, source TEXT NOT NULL,
 payload TEXT NOT NULL, created TEXT NOT NULL, UNIQUE(client,customer,day,version))""",
"""CREATE TABLE IF NOT EXISTS business_comparisons(
 id TEXT PRIMARY KEY, client TEXT NOT NULL, customer TEXT NOT NULL, scan_id TEXT NOT NULL,
 fingerprint TEXT NOT NULL, created TEXT NOT NULL, result TEXT NOT NULL,
 UNIQUE(client,customer,scan_id,fingerprint))""")

def now():return datetime.now(timezone.utc)
def scope(c):return c['id'],turn_store.customer(c)
def _scope(c):
    account=scope(c)
    if not re.fullmatch(r'[0-9]{10}',account[1]):raise e.Problem('Configura el Customer ID antes de registrar resultados comerciales.')
    return account
def _has(d,table):return bool(d.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(table,)).fetchone())
def _ensure(d):
    for sql in SCHEMA:d.execute(sql)
def _hash(value):return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
def _key(value):
    return re.sub(r'[^a-z0-9]','',unicodedata.normalize('NFKD',str(value)).encode('ascii','ignore').decode().casefold())
ALIASES={
 'day':('day','date','fecha','dia','fecha solicitud','fecha primer contacto'),
 'received':('received','leads','solicitudes','recibidas','solicitudes recibidas','total leads'),
 'qualified':('qualified','cualificados','cualificadas','leads cualificados'),
 'booked':('booked','citas','reservas','citas reservadas'),
 'customers':('customers','clientes','nuevos clientes','clientes nuevos'),
 'ads_received':('ads received','ads leads','leads ads','solicitudes ads','recibidas ads'),
 'ads_qualified':('ads qualified','cualificados ads','cualificadas ads'),
 'ads_booked':('ads booked','citas ads','reservas ads'),
 'ads_customers':('ads customers','clientes ads','nuevos clientes ads'),
 'coverage':('coverage','cobertura'),
 'attribution':('attribution','atribucion'),
 'cohort':('cohort','cohorte','estado cohorte'),
}
HEADER={_key(term):field for field,terms in ALIASES.items() for term in (field,*terms)}

def _timezone(value):
    if not isinstance(value,str) or not re.fullmatch(r'[A-Za-z0-9_+/-]{1,60}',value):raise e.Problem('Zona horaria IANA inválida.')
    try:return ZoneInfo(value)
    except (ValueError,TypeError,KeyError):raise e.Problem('Zona horaria IANA inválida.') from None

def _date(value):
    if not isinstance(value,str):raise e.Problem('Fecha inválida. Usa AAAA-MM-DD o DD/MM/AAAA.')
    try:
        if re.fullmatch(r'\d{4}-\d{2}-\d{2}',value):return date.fromisoformat(value)
        if re.fullmatch(r'\d{2}/\d{2}/\d{4}',value):return datetime.strptime(value,'%d/%m/%Y').date()
    except ValueError:pass
    raise e.Problem('Fecha inválida. Usa AAAA-MM-DD o DD/MM/AAAA.')

def _count(v,optional=False):
    if optional and v in (None,''):return None
    if isinstance(v,str) and re.fullmatch(r'[0-9]{1,6}',v.strip()):v=int(v.strip())
    if type(v)!=int or not 0<=v<=100000:raise e.Problem('Los conteos deben ser enteros de 0 a 100.000; no incluyas datos individuales.')
    return v

def _state(v,allowed,field):
    options={_key(k):val for val,aliases in allowed.items() for k in (val,*aliases)}
    if not isinstance(v,str) or _key(v) not in options:raise e.Problem('Estado inválido de '+field+'.')
    return options[_key(v)]

def _normalize(raw,tz):
    if not isinstance(raw,dict) or set(raw)-set(FIELDS):raise e.Problem('Solo se admiten columnas agregadas autorizadas; no se guardan otras columnas.')
    day=_date(raw.get('day'))
    if day>now().astimezone(tz).date():raise e.Problem('No se admiten cohortes futuras.')
    out={'day':day.isoformat()}
    for key in STAGES:out[key]=_count(raw.get(key))
    for key in PAID:out[key]=_count(raw.get(key),True)
    out['coverage']=_state(raw.get('coverage'),{'complete':('completa','completo'),'partial':('parcial',)},'cobertura')
    out['attribution']=_state(raw.get('attribution'),{'complete':('completa','completo'),'unknown':('desconocida','desconocido','incompleta')},'atribución')
    out['cohort']=_state(raw.get('cohort'),{'closed':('cerrada','cerrado'),'open':('abierta','abierto')},'cohorte')
    if day==now().astimezone(tz).date() and out['coverage']=='complete':raise e.Problem('El día actual aún no está completo; regístralo como parcial.')
    counts=[out[k] for k in STAGES];ads=[out[k] for k in PAID]
    if any(a<b for a,b in zip(counts,counts[1:])):raise e.Problem('Las etapas acumuladas de una cohorte deben ser decrecientes.')
    if any(v is None for v in ads):
        if out['attribution']=='complete' or any(v is not None for v in ads):raise e.Problem('Indica las cuatro etapas Ads o déjalas todas vacías con atribución desconocida.')
    else:
        if any(p>t for p,t in zip(ads,counts)) or any(a<b for a,b in zip(ads,ads[1:])) or any(a-p<b-q for (a,b),(p,q) in zip(zip(counts,counts[1:]),zip(ads,ads[1:]))):
            raise e.Problem('El embudo Google Ads y el resto de solicitudes deben ser subconjuntos coherentes del embudo total.')
    if out['coverage']=='partial' and out['cohort']=='closed':raise e.Problem('No cierres una cohorte con cobertura parcial.')
    return out

def _parse(csv_text):
    if not isinstance(csv_text,str) or not csv_text.strip() or len(csv_text)>250000:raise e.Problem('CSV vacío o demasiado grande.')
    text=csv_text.lstrip('\ufeff')
    try:
        dialect=csv.Sniffer().sniff(text[:4096],delimiters=',;\t')
        rows=csv.reader(io.StringIO(text,newline=''),dialect,strict=True)
        headers=next(rows)
        fields=[HEADER.get(_key(v)) for v in headers]
        if None in fields or len(fields)!=len(set(fields)):raise e.Problem('El CSV contiene columnas desconocidas o duplicadas. Exporta únicamente agregados del embudo.')
        data=[]
        for row in rows:
            if not any(x.strip() for x in row):continue
            if len(row)!=len(fields) or len(data)>=MAX_ROWS:raise e.Problem('CSV con filas irregulares o más de 366 días.')
            data.append(dict(zip(fields,[v.strip() for v in row])))
        return data
    except (csv.Error,StopIteration):raise e.Problem('CSV no interpretable; usa cabeceras y delimitador coma, punto y coma o tabulador.') from None

def _batch(c,body):
    account=_scope(c)
    if not isinstance(body,dict) or set(body)-{'source','timezone','rows','csv','fingerprint','reviewed'}:raise e.Problem('Campos de importación inválidos.')
    source=body.get('source')
    if source not in SOURCES:raise e.Problem('Selecciona el origen de los agregados.')
    tz=_timezone(body.get('timezone'))
    if ('rows' in body)==('csv' in body):raise e.Problem('Envía filas agregadas o CSV, no ambos.')
    raw=_parse(body['csv']) if 'csv' in body else body['rows']
    if not isinstance(raw,list) or not 1<=len(raw)<=MAX_ROWS:raise e.Problem('Introduce entre 1 y 366 días.')
    data=sorted((_normalize(x,tz) for x in raw),key=lambda x:x['day'])
    if len({x['day'] for x in data})!=len(data):raise e.Problem('Un día por cohorte; consolida canales antes de importar.')
    return account,source,tz.key,data

def _latest(d,account,start=None,end=None):
    if not _has(d,'business_daily'):return []
    sql="SELECT a.* FROM business_daily a JOIN (SELECT day,MAX(version) AS version FROM business_daily WHERE client=? AND customer=? GROUP BY day) b ON a.day=b.day AND a.version=b.version WHERE a.client=? AND a.customer=?"
    params=(*account,*account)
    if start:sql+=' AND a.day>=?';params+= (start,)
    if end:sql+=' AND a.day<=?';params+= (end,)
    return d.execute(sql+' ORDER BY a.day DESC',params).fetchall()

def _present(r):
    return {**json.loads(r['payload']),'id':r['id'],'version':r['version'],'timezone':r['timezone'],'source':r['source'],'created':r['created']}

def _preview(d,account,source,tz,data):
    prior={r['day']:r for r in _latest(d,account,data[0]['day'],data[-1]['day'])}
    items=[]
    for item in data:
        old=prior.get(item['day']);same=bool(old and old['source']==source and old['timezone']==tz and json.loads(old['payload'])==item)
        items.append({'day':item['day'],'action':'unchanged' if same else 'revision' if old else 'new','previous_version':old['version'] if old else None,'previous_id':old['id'] if old else None,'previous':_present(old) if old else None,'data':item})
    fp=_hash([account,source,tz,items])
    return {'fingerprint':fp,'source':source,'timezone':tz,'rows':items,'counts':{x:sum(y['action']==x for y in items) for x in ('new','revision','unchanged')},'note':NOTE}

def preview(db,c,body):
    account,source,tz,data=_batch(c,body)
    with closing(db()) as d:return _preview(d,account,source,tz,data)

def commit(db,c,body):
    account,source,tz,data=_batch(c,body)
    if body.get('reviewed') is not True:raise e.Problem('Confirma que son cohortes consolidadas, desduplicadas y sin datos identificativos.')
    with closing(db()) as d,d:
        d.execute('BEGIN IMMEDIATE');_ensure(d)
        p=_preview(d,account,source,tz,data)
        if body.get('fingerprint')!=p['fingerprint']:raise e.Problem('La vista previa cambió; revisa la importación de nuevo.')
        ids=[]
        for row in p['rows']:
            if row['action']=='unchanged':continue
            ident=uuid.uuid4().hex;ids.append(ident)
            d.execute('INSERT INTO business_daily VALUES(?,?,?,?,?,?,?,?,?)',(ident,*account,row['day'],(row['previous_version'] or 0)+1,tz,source,json.dumps(row['data'],sort_keys=True),now().isoformat()))
    return {'counts':p['counts'],'ids':ids,'note':NOTE}

def daily(db,c,limit=28):
    with closing(db()) as d:return [_present(r) for r in _latest(d,scope(c))[:limit]]

def versions(db,c,day):
    day=_date(day).isoformat()
    with closing(db()) as d:
        if not _has(d,'business_daily'):return []
        return [_present(r) for r in d.execute('SELECT * FROM business_daily WHERE client=? AND customer=? AND day=? ORDER BY version DESC LIMIT 100',(*scope(c),day))]

def _days(period):
    a,b=map(_date,period);length=(b-a).days+1
    if not 1<=length<=90:raise e.Problem('Ventana de conciliación inválida.')
    return [(a+timedelta(days=i)).isoformat() for i in range(length)]

def _period(period,daily_rows,ads_rows,tz):
    days=_days(period);selected={r['day']:r for r in daily_rows if r['day'] in days}
    observed=[selected[day] for day in days if day in selected]
    # Do not present partial totals as account totals. Keep counts & explicit coverage.
    full=len(observed)==len(days) and all(r['coverage']=='complete' and r['timezone']==tz for r in observed)
    paid=full and all(r['attribution']=='complete' for r in observed)
    closed=full and all(r['cohort']=='closed' for r in observed)
    total={k:sum(r[k] for r in observed) for k in STAGES} if full else None
    attributed={k:sum(r['ads_'+k] for r in observed) for k in STAGES} if paid else None
    cost=round(sum(r['metrics']['cost'] for r in ads_rows),2) if ads_rows else None
    conv=sum(r['metrics']['conversions'] for r in ads_rows) if ads_rows else None
    clicks=sum(r['metrics']['clicks'] for r in ads_rows) if ads_rows else None
    def per(k):
        return round(cost/attributed[k],2) if attributed and attributed[k]>0 and cost is not None and (k=='received' or closed) else None
    return {'period':period,'days_expected':len(days),'days_recorded':len(observed),'missing_days':[x for x in days if x not in selected],
            'partial_days':[r['day'] for r in observed if r['coverage']!='complete'],
            'timezone_mismatch_days':[r['day'] for r in observed if r['timezone']!=tz],
            'unknown_attribution_days':[r['day'] for r in observed if r['attribution']!='complete'],
            'open_cohort_days':[r['day'] for r in observed if r['cohort']!='closed'],
            'coverage_complete':full,'attribution_complete':paid,'cohorts_closed':closed,
            'total_funnel':total,'google_ads_funnel':attributed,
            'ads_report':{'cost_eur':cost,'reported_conversions':conv,'clicks':clicks,'campaign_rows':len(ads_rows)},
            'period_cost_per_recorded_ads_inquiry_eur':per('received'),'period_cost_per_qualified_eur':per('qualified'),'period_cost_per_booked_eur':per('booked'),'period_cost_per_customer_eur':per('customers'),
            'qualification_rate_pct':round(100*total['qualified']/total['received'],2) if closed and total and total['received'] else None,
            'revision_ids':[r['id'] for r in observed]}

def reconcile(db,c,scan_id):
    """Reuse exact immutable complete snapshots from the existing Ads scan."""
    from altamira.evidence import learning
    account=_scope(c);scan=learning.get(db,c,'scans',scan_id)
    if scan['status']!='COMPLETE':raise e.Problem('Necesitas una captura Ads completa; no se convierte un error en cero.')
    data=scan['result'];tz=data['timezone']
    periods=(data['period'],data['previous_period'])
    with closing(db()) as d,d:
        d.execute('BEGIN IMMEDIATE');_ensure(d)
        raw=_latest(d,account,periods[1][0],periods[0][1]);rows=[_present(r) for r in raw]
        fp=_hash([scan['id'],[r['id'] for r in rows]])
        old=d.execute('SELECT * FROM business_comparisons WHERE client=? AND customer=? AND scan_id=? AND fingerprint=?',(*account,scan_id,fp)).fetchone()
        if old:return _comparison(old)|{'stale':False}
        current=_period(periods[0],rows,data['current_campaigns'],tz);previous=_period(periods[1],rows,data['previous_campaigns'],tz)
        result={'current':current,'previous':previous,'timezone':tz,'scan_id':scan_id,'ads_scan_created':scan['created'],
                'status':'COMPLETE' if all(x['coverage_complete'] and x['attribution_complete'] and x['ads_report']['campaign_rows'] for x in (current,previous)) else 'INCOMPLETE',
                'note':NOTE}
        ident=uuid.uuid4().hex;stamp=now().isoformat()
        d.execute('INSERT INTO business_comparisons VALUES(?,?,?,?,?,?,?)',(ident,*account,scan_id,fp,stamp,json.dumps(result,ensure_ascii=False)))
        return {'id':ident,'kind':'business_comparison','created':stamp,**result,'stale':False}

def _comparison(r):
    return {'id':r['id'],'kind':'business_comparison','created':r['created'],**json.loads(r['result'])}

def _fresh(d,c,r):
    expected=set(r['current']['revision_ids']+r['previous']['revision_ids'])
    a=r['previous']['period'][0];b=r['current']['period'][1]
    actual={x['id'] for x in _latest(d,scope(c),a,b)}
    return {**r,'stale':expected!=actual}

def comparisons(db,c,limit=10):
    with closing(db()) as d:
        if not _has(d,'business_comparisons'):return []
        return [_fresh(d,c,_comparison(r)) for r in d.execute('SELECT * FROM business_comparisons WHERE client=? AND customer=? ORDER BY created DESC,rowid DESC LIMIT ?',(*scope(c),limit))]

def get(db,c,ident):
    if not isinstance(ident,str) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,100}',ident):raise e.Problem('Identificador de conciliación inválido.')
    with closing(db()) as d:
        if not _has(d,'business_comparisons'):raise e.Problem('Conciliación no encontrada.')
        r=d.execute('SELECT * FROM business_comparisons WHERE id=? AND client=? AND customer=?',(ident,*scope(c))).fetchone()
        if not r:raise e.Problem('Conciliación no encontrada en esta cuenta.')
        return _fresh(d,c,_comparison(r))

def compact(r):
    def window(x):
        return {k:v for k,v in x.items() if k not in ('revision_ids','missing_days','partial_days','timezone_mismatch_days','unknown_attribution_days','open_cohort_days')}|{'missing_count':len(x['missing_days']),'partial_count':len(x['partial_days']),'timezone_mismatch_count':len(x['timezone_mismatch_days']),'unknown_attribution_count':len(x['unknown_attribution_days']),'open_cohort_count':len(x['open_cohort_days'])}
    return {**r,'current':window(r['current']),'previous':window(r['previous'])}

def summary(db,c):
    with closing(db()) as d:
        ledger=_latest(d,scope(c))
        latest=[_present(r) for r in ledger[:7]]
    comp=comparisons(db,c,1)
    return {'recorded_days':len(ledger),'recent_days':latest,'latest':compact(comp[0]) if comp else None,'note':NOTE}

def capture_if_available(db,c,scan):
    """Automatic local join on a complete Ads capture, no additional Google query."""
    if scan['status']!='COMPLETE':return None
    with closing(db()) as d:
        if not _has(d,'business_daily') or not d.execute('SELECT 1 FROM business_daily WHERE client=? AND customer=? LIMIT 1',scope(c)).fetchone():return None
    return reconcile(db,c,scan['id'])
