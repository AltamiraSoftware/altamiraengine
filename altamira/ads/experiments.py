"""Preregistered Search experiments, read-only native evidence, local protection."""
import json, math, re, uuid
from contextlib import closing
from datetime import date, timedelta
from altamira.core import engine as e
from altamira.evidence import learning
from altamira.ads import optimization as o
from altamira.business import business

def _ensure(d):
    d.execute("""CREATE TABLE IF NOT EXISTS experiment_plans(id TEXT PRIMARY KEY,client TEXT,customer TEXT,created TEXT,status TEXT,payload TEXT,binding TEXT)""")
    d.execute("""CREATE TABLE IF NOT EXISTS experiment_captures(id TEXT PRIMARY KEY,plan_id TEXT,created TEXT,payload TEXT)""")

def _scope(c):return business._scope(c)
def _number(v,lo,hi):
    if isinstance(v,bool):raise e.Problem('Valor numérico inválido.')
    try:n=float(v)
    except (ValueError,TypeError):raise e.Problem('Valor numérico inválido.') from None
    if not math.isfinite(n) or not lo<=n<=hi:raise e.Problem('Valor fuera de límites.')
    return n

def _id(v):
    if not re.fullmatch(r'[0-9]{1,20}',str(v)):raise e.Problem('ID numérico requerido.')
    return str(v)

def _present(r):
    return {'id':r['id'],'created':r['created'],'status':r['status'],'plan':json.loads(r['payload']),'binding':json.loads(r['binding']) if r['binding'] else None}

def _get(d,c,ident):
    if not business._has(d,'experiment_plans'):raise e.Problem('Experimento no encontrado.')
    r=d.execute('SELECT * FROM experiment_plans WHERE id=? AND client=? AND customer=?',(ident,*_scope(c))).fetchone()
    if not r:raise e.Problem('Experimento no encontrado.')
    return _present(r)

def get(db,c,ident):
    with closing(db()) as d:
        r=_get(d,c,ident)
        r['captures']=[{'id':x['id'],'created':x['created'],**json.loads(x['payload'])} for x in d.execute('SELECT * FROM experiment_captures WHERE plan_id=? ORDER BY created DESC,rowid DESC LIMIT 10',(ident,))]
        return r

def list_items(db,c):
    with closing(db()) as d:
        if not business._has(d,'experiment_plans') or not learning.scope(c)[1]:return []
        return [_present(r) for r in d.execute('SELECT * FROM experiment_plans WHERE client=? AND customer=? ORDER BY created DESC,rowid DESC LIMIT 100',_scope(c))]

def prepare(db,c,body,*,assistant=False):
    if not assistant and body.get('reviewed') is not True:raise e.Problem('Confirma hipótesis, variable única y ausencia de datos personales.')
    from altamira.evidence.context_service import sanitize
    p={}
    for k in ('title','hypothesis','variable'):
        v=body.get(k)
        if not isinstance(v,str) or not 1<=len(v.strip())<=500:raise e.Problem('Completa título, hipótesis y variable única.')
        p[k]=sanitize(v.strip())
    p['control_campaign']=_id(body.get('control_campaign'))
    p['metric']=body.get('metric')
    if p['metric'] not in ('CPA','CONVERSIONS'):raise e.Problem('Métrica no soportada.')
    p['goal']=_number(body.get('goal'),0.01,100 if p['metric']=='CPA' else 1000000)
    for k,lo,hi in [('min_clicks',1,10000000),('min_conversions',1,1000000),('split',10,90),('lag_days',0,90)]:
        n=_number(body.get(k),lo,hi)
        if n!=int(n):raise e.Problem('Se requieren enteros.')
        p[k]=int(n)
    if p['metric']=='CONVERSIONS' and p['split']!=50:raise e.Problem('Para mejora absoluta de conversiones usa reparto 50/50.')
    p['spend_alert']=_number(body.get('spend_alert'),0.01,1000000)
    start=business._date(body.get('start'));end=business._date(body.get('end'))
    today=learning.now().date()
    if start<=today or (end-start).days+1 not in (14,28,42):raise e.Problem('Registra antes del inicio, duración 14, 28 o 42 días.')
    p.update(start=start.isoformat(),end=end.isoformat(),profile=learning._profile(c))
    ident=uuid.uuid4().hex
    with closing(db()) as d,d:
        d.execute('BEGIN IMMEDIATE');_ensure(d)
        if d.execute("SELECT COUNT(*) FROM experiment_plans WHERE client=? AND customer=? AND status IN ('PROPOSED','DRAFT','BOUND')",_scope(c)).fetchone()[0]>=30:raise e.Problem('Archiva protocolos antiguos antes de agregar más.')
        # One protected experiment for each arm; checked again during binding.
        if not assistant and any(p['control_campaign'] in protected(_present(row)) for row in d.execute("SELECT * FROM experiment_plans WHERE client=? AND customer=? AND status IN ('DRAFT','BOUND')",_scope(c))):raise e.Problem('Campaña protegida por otro experimento.')
        d.execute('INSERT INTO experiment_plans VALUES(?,?,?,?,?,?,NULL)',(ident,*_scope(c),learning.now().isoformat(),'PROPOSED' if assistant else 'DRAFT',json.dumps(p)))
    return get(db,c,ident)

def register(db,c,ident,confirm):
    with closing(db()) as d,d:
        d.execute('BEGIN IMMEDIATE');r=_get(d,c,ident)
        if r['status']!='PROPOSED' or confirm!=ident:raise e.Problem('Confirma el protocolo propuesto por IA.')
        p=r['plan']
        if learning.now().date()>=date.fromisoformat(p['start']) or learning._profile(c)!=p['profile']:raise e.Problem('El perfil o la fecha cambió; prepara un protocolo nuevo.')
        if any(p['control_campaign'] in protected(_present(row)) for row in d.execute("SELECT * FROM experiment_plans WHERE client=? AND customer=? AND status IN ('DRAFT','BOUND')",_scope(c))):raise e.Problem('Campaña protegida por otro experimento.')
        d.execute("UPDATE experiment_plans SET status='DRAFT' WHERE id=?",(ident,))
    return get(db,c,ident)

def native(c,native_id):
    ident=_id(native_id);customer=_scope(c)[1]
    rows=e.query(c,f"SELECT experiment.experiment_id, experiment.name, experiment.type, experiment.status, experiment.start_date, experiment.end_date FROM experiment WHERE experiment.experiment_id = {ident} LIMIT 2",2)
    if len(rows)!=1:raise e.Problem('Experimento nativo no verificable.')
    r=rows[0].get('experiment',{})
    if str(r.get('experimentId'))!=ident or r.get('type')!='SEARCH_CUSTOM':raise e.Problem('Solo experimentos Search personalizados verificables.')
    resource=f'customers/{customer}/experiments/{ident}'
    arms=e.query(c,f"SELECT experiment_arm.experiment, experiment_arm.control, experiment_arm.campaigns, experiment_arm.traffic_split FROM experiment_arm WHERE experiment_arm.experiment = '{resource}' LIMIT 3",3)
    if len(arms)!=2:raise e.Problem('Se requieren exactamente dos brazos.')
    mapped={}
    for row in arms:
        a=row.get('experimentArm',{});cs=a.get('campaigns',[])
        if a.get('experiment')!=resource or not isinstance(cs,list) or len(cs)!=1 or not str(cs[0]).startswith(f'customers/{customer}/campaigns/'):raise e.Problem('Brazos no verificables.')
        role='control' if a.get('control') is True else 'treatment'
        if role in mapped:raise e.Problem('Brazos duplicados.')
        mapped[role]={'campaign':_id(cs[0].rsplit('/',1)[-1]),'split':_number(a.get('trafficSplit'),1,99)}
    if mapped['control']['campaign']==mapped['treatment']['campaign'] or sum(x['split'] for x in mapped.values())!=100:raise e.Problem('Brazos incoherentes.')
    return {'native_id':ident,'status':r.get('status'),'start':r.get('startDate'),'end':r.get('endDate'),**mapped}

def _matches(p,b):
    return b['start']==p['start'] and b['end']==p['end'] and b['control']['campaign']==p['control_campaign'] and b['control']['split']==p['split']

def bind(db,c,ident,native_id,confirm):
    with closing(db()) as d,d:
        d.execute('BEGIN IMMEDIATE');r=_get(d,c,ident)
        if r['status']!='DRAFT' or confirm!=ident+':'+str(native_id):raise e.Problem('Confirma los IDs exactos del plan y experimento nativo.')
        tz=learning._account(c);b=native(c,native_id)
        if learning.now().astimezone(tz).date()>=date.fromisoformat(r['plan']['start']) or b['status'] not in ('SETUP','INITIATED','ENABLED') or not _matches(r['plan'],b):raise e.Problem('No coincide con el protocolo registrado antes del inicio.')
        for row in d.execute("SELECT * FROM experiment_plans WHERE client=? AND customer=? AND status IN ('DRAFT','BOUND') AND id!=?",(*_scope(c),ident)):
            other=_present(row);ids=protected(other)
            if ids & protected({'plan':r['plan'],'binding':b}):raise e.Problem('Campaña ya protegida.')
        d.execute("UPDATE experiment_plans SET status='BOUND',binding=? WHERE id=?",(json.dumps(b),ident))
    return get(db,c,ident)

def protected(r):
    b=r['binding'];return {r['plan']['control_campaign'],b['treatment']['campaign']} if b else {r['plan']['control_campaign']}

def blocked(db,c,campaign):
    with closing(db()) as d:
        if not business._has(d,'experiment_plans'):return None
        for row in d.execute("SELECT * FROM experiment_plans WHERE client=? AND customer=? AND status IN ('DRAFT','BOUND')",learning.scope(c)):
            r=_present(row)
            if campaign is None or str(campaign) in protected(r):return r['id']

def archive(db,c,ident,confirm):
    if confirm!=ident:raise e.Problem('Confirma el ID para liberar la protección local; no detiene Google Ads.')
    with closing(db()) as d,d:
        _get(d,c,ident);d.execute("UPDATE experiment_plans SET status='ARCHIVED' WHERE id=?",(ident,))
    return get(db,c,ident)

STAT={'CPA':('cost_per_conversion_change_point_estimate','cost_per_conversion_p_value','cost_per_conversion_margin_of_error'),'CONVERSIONS':('conversions_absolute_change_point_estimate','conversions_absolute_change_p_value','conversions_absolute_change_margin_of_error')}
def camel(s):
    first,*rest=s.split('_');return first+''.join(x.title() for x in rest)

def evaluate(p,m,mature,valid):
    out={'status':'INCONCLUSIVE','reason':'No demuestra el objetivo; no promover ni modificar por este resultado.'}
    if not valid:out['reason']='Configuración, medición o interferencias no verificadas.';return out
    if not mature:out.update(status='INTERIM',reason='Ventana o desfase de conversiones pendiente.');return out
    try:
        # Absent statistical fields (including zero omitted by API) are not evidence.
        clicks=[_number(m.get(k),0,1e15) for k in ('clicks','controlClicks')]
        conv=[_number(m.get(k),0,1e15) for k in ('conversions','controlConversions')]
        point,pv,margin=(_number(m.get(camel(k)),-1e12 if i==0 else 0,1 if i==1 else 1e12) for i,k in enumerate(STAT[p['metric']]))
    except e.Problem:out['reason']='Estadísticas nativas o muestra no disponibles.';return out
    out.update(point=point,p_value=pv,margin=margin,interval=[point-margin,point+margin])
    if min(clicks)<p['min_clicks'] or min(conv)<p['min_conversions']:
        out['reason']='Muestra mínima preregistrada no alcanzada.';return out
    wins=point+margin<=-p['goal']/100 if p['metric']=='CPA' else point-margin>=p['goal']
    if pv<=.05 and wins:out.update(status='REVIEW_CANDIDATE',reason='Candidato estadístico y práctico a revisión humana; comprobar calidad comercial e interferencias externas.')
    return out

def capture(db,c,ident):
    r=get(db,c,ident);p=r['plan']
    if r['status']!='BOUND':raise e.Problem('Vincula primero el experimento nativo.')
    tz=learning._account(c);today=learning.now().astimezone(tz).date();a=date.fromisoformat(p['start']);b=date.fromisoformat(p['end']);end=min(b,today-timedelta(days=1))
    remote=native(c,r['binding']['native_id'])
    valid=_matches(p,remote) and all(remote[k]==r['binding'][k] for k in ('control','treatment')) and remote['status']=='ENABLED' and o.profile(c)['verified_measurement'] is True and learning._profile(c)==p['profile']
    with closing(db()) as d:
        overlap=learning._overlap(d,c,{'id':''},tz,[p['start']], [None,p['end']],protected(r)) if business._has(d,'learning_changes') else []
    m={}
    if end>=a:
        fields=('clicks','control_clicks','conversions','control_conversions','cost_micros','control_cost_micros',*STAT[p['metric']])
        rows=e.query(c,'SELECT experiment.experiment_id, '+', '.join('metrics.'+k for k in fields)+f" FROM experiment WHERE experiment.experiment_id = {_id(remote['native_id'])} AND segments.date BETWEEN '{a}' AND '{end}' LIMIT 2",2)
        if len(rows)==1 and str(rows[0].get('experiment',{}).get('experimentId'))==remote['native_id']:m={k:v for k,v in rows[0].get('metrics',{}).items() if k in {camel(x) for x in fields}}
        elif rows:raise e.Problem('Informe nativo ambiguo.')
    lag=max(p['lag_days'],int(o.profile(c)['conversion_lag_days']))
    ev=evaluate(p,m,today>b+timedelta(days=lag),valid and not overlap)
    try:spend=sum(_number(m[k],0,1e18) for k in ('costMicros','controlCostMicros'))/1e6
    except (e.Problem,KeyError):spend=None
    ev.update(period=[str(a),str(end)] if end>=a else None,metrics=m,remote=remote,interference=overlap,spend_eur=spend,spend_alert=spend is not None and spend>=p['spend_alert'],note='Alerta de gasto, no límite de Google. No descarta cambios externos. No autoriza ejecución.')
    with closing(db()) as d,d:
        d.execute('BEGIN IMMEDIATE')
        if _get(d,c,ident)['status']!='BOUND':raise e.Problem('El plan cambió durante la captura.')
        d.execute('INSERT INTO experiment_captures VALUES(?,?,?,?)',(uuid.uuid4().hex,ident,learning.now().isoformat(),json.dumps(ev)))
    return get(db,c,ident)

def monitor(db,c):
    result=[]
    for r in [x for x in list_items(db,c) if x['status']=='BOUND'][:2]:
        try:
            v=capture(db,c,r['id']);result.append({'id':r['id'],'status':v['captures'][0]['status'],'spend_alert':v['captures'][0]['spend_alert']})
        except Exception:result.append({'id':r['id'],'status':'ERROR','message':'Captura no verificable.'})
    return result
