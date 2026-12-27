"""Provider-independent opportunity scans and observational change follow-up.

Read-only Ads reports; no execution path, no LLM, no raw search terms.
Journal entries are recorded in the same SQLite transaction as execution states.
"""
from contextlib import closing
from datetime import datetime, timezone, timedelta, date
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo
import hashlib
import json
import re
import threading
import uuid
from altamira.core import engine as e
from altamira.ads import optimization as o
from altamira.ai import turn_store

NOTE = ("Comparación observacional, no prueba causal ni autorización. "
        "La medición puede cambiar, existir cambios externos y conversiones tardías; "
        "conversiones Ads no equivalen automáticamente a leads confirmados.")
LIMIT=500
FOLLOW_DAYS=14
MAX_FOLLOWUPS=3
_LOCK=threading.Lock()
SCHEMA=(
"""CREATE TABLE IF NOT EXISTS learning_scans(
 id TEXT PRIMARY KEY, client TEXT NOT NULL, customer TEXT NOT NULL,
 created TEXT NOT NULL, day TEXT NOT NULL, days INTEGER NOT NULL,
 profile TEXT NOT NULL, status TEXT NOT NULL, result TEXT NOT NULL,
 UNIQUE(client,customer,day,days,profile))""",
"""CREATE TABLE IF NOT EXISTS learning_changes(
 id TEXT PRIMARY KEY, client TEXT NOT NULL, customer TEXT NOT NULL,
 started TEXT NOT NULL, finished TEXT, state TEXT NOT NULL,
 campaigns TEXT NOT NULL, actions TEXT NOT NULL, profile TEXT NOT NULL,
 evaluation TEXT)""",
"""CREATE TABLE IF NOT EXISTS learning_reviews(
 id TEXT PRIMARY KEY, client TEXT NOT NULL, customer TEXT NOT NULL,
 created TEXT NOT NULL, state TEXT NOT NULL, note TEXT NOT NULL)""")

def now():return datetime.now(timezone.utc)
def scope(c):return c['id'],turn_store.customer(c)
def ensure(d):
    # execute, not executescript: callers may already hold a write transaction.
    for sql in SCHEMA:d.execute(sql)

def _profile(c):
    p=o.profile(c)
    keys=('verified_measurement','approved_lead_actions','conversion_lag_days','min_clicks','target_cpa','lead_goal','ga4_property','gtm_account','gtm_container')
    return hashlib.sha256(json.dumps({k:p[k] for k in keys},sort_keys=True,default=str).encode()).hexdigest()

def _cid(value):
    return str(value) if re.fullmatch(r'[0-9]{1,20}',str(value)) else None

def record_attempt(d,c,ident,validation):
    """Call before mutation, within APPLYING state transaction. Unknown scope
    (legacy validation without IDs) is kept as a possible confounder for ALL campaigns."""
    ensure(d)
    diffs=(validation or {}).get('diff') or []
    ids=[_cid(x.get('campaign_id')) for x in diffs]
    campaigns=sorted(set(ids)) if ids and all(ids) else []
    actions=sorted({str(x.get('action','unknown')) for x in diffs})
    d.execute('INSERT INTO learning_changes VALUES(?,?,?,?,NULL,?,?,?,?,NULL)',
              (ident,*scope(c),now().isoformat(),'APPLYING',json.dumps(campaigns),json.dumps(actions),_profile(c)))

def record_outcome(d,c,ident,state):
    if state not in ('APPLIED','VERIFIED','REVIEW_REQUIRED'):return
    ensure(d)
    d.execute('UPDATE learning_changes SET state=?,finished=? WHERE id=? AND client=? AND customer=?',
              (state,now().isoformat(),ident,*scope(c)))

def _safe(v):
    from altamira.evidence.context_service import sanitize
    return sanitize(v)

def _number(value):
    try:
        # Missing protobuf scalar fields legitimately mean zero; invalid values do not.
        n=Decimal(str(value))
        if not n.is_finite() or not 0<=n<=Decimal('1e18'):raise ValueError()
        return n
    except (InvalidOperation,ValueError,TypeError):
        raise e.Problem('Métrica Ads inválida; comparación cancelada.') from None

def _metrics(row):
    m=row.get('metrics')
    if not isinstance(m,dict):raise e.Problem('Métricas no presentes; comparación cancelada.')
    values={k:_number(m.get(k,0)) for k in ('clicks','impressions','costMicros','conversions')}
    clicks,impressions=values['clicks'],values['impressions']
    if clicks!=int(clicks) or impressions!=int(impressions):raise e.Problem('Conteo Ads inválido.')
    cost=values['costMicros']/1000000;conv=values['conversions']
    return {'clicks':int(clicks),'impressions':int(impressions),'cost':round(float(cost),2),
            'conversions':float(conv),'cpa':round(float(cost/conv),2) if conv else None,
            'cvr_pct':round(float(100*conv/clicks),4) if clicks else None,
            'ctr_pct':round(float(100*clicks/impressions),4) if impressions else None}

def _window(end,days):
    return [(end-timedelta(days=days-1)).isoformat(),end.isoformat()]

def _account(c):
    if not scope(c)[1]:raise e.Problem('Configura Customer ID antes de analizar oportunidades.')
    rows=e.report(c,'account')
    if len(rows)!=1:raise e.Problem('Cuenta Ads no confirmada.')
    a=rows[0].get('customer',{})
    if str(a.get('id'))!=scope(c)[1] or a.get('currencyCode')!='EUR':
        raise e.Problem('Cuenta EUR no confirmada.')
    try:return ZoneInfo(a['timeZone'])
    except (KeyError,ValueError,TypeError):raise e.Problem('Zona horaria Ads no confirmada.') from None

def _report(c,period):
    a,b=period
    rows=e.query(c,f"SELECT campaign.id, campaign.name, campaign.status, metrics.impressions, metrics.clicks, metrics.cost_micros, metrics.conversions FROM campaign WHERE segments.date BETWEEN '{a}' AND '{b}' LIMIT {LIMIT}",LIMIT)
    if len(rows)>=LIMIT:raise e.Problem('Informe posiblemente truncado; no se generan recomendaciones.')
    out={}
    for row in rows:
        cam=row.get('campaign',{});cid=_cid(cam.get('id'))
        if not cid or cid in out:raise e.Problem('Cobertura o identificador de campaña no verificable.')
        out[cid]={'id':cid,'name':_safe(str(cam.get('name',''))[:180]),'status':cam.get('status','UNKNOWN'),'metrics':_metrics(row)}
    return out

def opportunities(current,previous,p):
    result=[]
    def add(row,code,priority,message,next_step):
        cid=row['id'];prev=previous.get(cid)
        result.append({'campaign_id':cid,'campaign':row['name'],'code':code,'priority':priority,'message':message,'next_step':next_step,
                       'current':row['metrics'],'previous':prev['metrics'] if prev else None})
    for cid,row in current.items():
        if row['status']!='ENABLED':continue
        m=row['metrics'];old=previous.get(cid,{}).get('metrics')
        if m['clicks']>=p['min_clicks'] and not m['conversions']:
            if not p['verified_measurement']:
                add(row,'verify_measurement','critical','Tráfico sin conversiones Ads y medición no confirmada.','Auditar acciones primarias, formulario/cita y recepción real; no optimizar puja por conversiones.')
            elif p['target_cpa'] and m['cost']>=2*float(p['target_cpa']):
                add(row,'zero_conversions','high','Gasto ≥ 2× CPA objetivo, muestra mínima de clics, sin conversiones reportadas.','Revisar intención, negativas, anuncios y landing; no pausar por esta señal sola.')
            else:
                add(row,'zero_conversions','review','Tráfico suficiente para revisar, sin conversiones reportadas.','Verificar señal y calidad de tráfico; falta evidencia económica para una decisión.')
        if old is None:continue
        if old['cost']>=10 and m['cost']>=1.5*old['cost']:
            add(row,'cost_growth','review','Coste subió al menos 50% frente al periodo comparable.','Contrastar ritmo de gasto, volumen y cambios en la campaña; no aumentar presupuesto.')
        if p['verified_measurement'] and min(m['conversions'],old['conversions'])>=10 and old['cpa'] and m['cpa'] and m['cpa']>=1.3*old['cpa']:
            add(row,'cpa_growth','high','CPA Ads subió al menos 30%, con ≥10 conversiones por periodo.','Comprobar mezcla de tráfico y cambios recientes; no atribuir causalidad.')
    order={'critical':0,'high':1,'review':2}
    return sorted(result,key=lambda r:(order[r['priority']],-r['current']['cost'],r['campaign_id'],r['code']))

def _row(r):
    r=dict(r);r.pop('client',None);r.pop('customer',None);r.pop('profile',None)
    for k in ('campaigns','actions','evaluation','result'):
        if k in r and r[k] is not None:r[k]=json.loads(r[k])
    if 'campaigns' in r:r['campaigns']=[{'campaign_id':v} for v in r['campaigns']]
    if r.get('reviewed_at'):
        r['operator_review']={'created':r.pop('reviewed_at'),'state':r.pop('reviewed_state'),'note':r.pop('review_note')}
    else:
        for k in ('reviewed_at','reviewed_state','review_note'):r.pop(k,None)
        if 'campaigns' in r:r['operator_review']=None
    return r

def _has(d,table):
    return bool(d.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(table,)).fetchone())

def _select(d,table):
    if table=='learning_changes' and _has(d,'learning_reviews'):
        return ('SELECT t.*,r.created AS reviewed_at,r.state AS reviewed_state,r.note AS review_note '
                'FROM learning_changes t LEFT JOIN learning_reviews r ON r.id=t.id AND r.client=t.client AND r.customer=t.customer AND r.state=t.state')
    return 'SELECT t.* FROM '+table+' t'

def list_items(db,c,kind,limit=100):
    table={'scans':'learning_scans','changes':'learning_changes'}.get(kind)
    if not table:raise e.Problem('Tipo de aprendizaje inválido.')
    with closing(db()) as d:
        if not d.execute('SELECT 1 FROM sqlite_master WHERE type=? AND name=?',('table',table)).fetchone():return []
        sort='created' if kind=='scans' else 'started'
        # Bound local list; summary does not contain every complete snapshot.
        rows=d.execute(_select(d,table)+f' WHERE t.client=? AND t.customer=? ORDER BY t.{sort} DESC LIMIT ?',(*scope(c),limit)).fetchall()
    return [_safe(_row(r)) for r in rows]

def get(db,c,kind,ident):
    table={'scans':'learning_scans','changes':'learning_changes'}.get(kind)
    if not table or not isinstance(ident,str) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,100}',ident):raise e.Problem('Identificador no válido.')
    with closing(db()) as d:
        if not d.execute('SELECT 1 FROM sqlite_master WHERE type=? AND name=?',('table',table)).fetchone():raise e.Problem('Evidencia no encontrada.')
        r=d.execute(_select(d,table)+' WHERE t.id=? AND t.client=? AND t.customer=?',(ident,*scope(c))).fetchone()
        if not r:raise e.Problem('Evidencia no encontrada en esta cuenta.')
        return _safe(_row(r))

def _summary(r,kind,*,compact=False):
    if kind=='scans':
        data=r['result']
        return {k:r[k] for k in ('id','day','days','status','created')}|{'kind':'learning_scan'}|{'period':data.get('period'),'previous_period':data.get('previous_period'),'opportunities':data.get('opportunities',[])[:5],'total_opportunities':len(data.get('opportunities',[])),'errors':data.get('errors',{}),'lag_days':data.get('lag_days'),'coverage':data.get('coverage'),'measurement_confirmed_by_operator':data.get('measurement_confirmed_by_operator')}
    result={k:r[k] for k in ('id','started','finished','state','campaigns','actions','evaluation','operator_review')}|{'kind':'learning_change','status':r['state'],'created':r['started']}
    if compact and result['evaluation']:
        ev=result['evaluation'];result['evaluation']={**ev,'campaigns':ev['campaigns'][:3],'total_campaigns':len(ev['campaigns'])}
    return result

def summary(db,c,*,compact=False):
    scans=list_items(db,c,'scans',1);changes=list_items(db,c,'changes',5)
    pending=0;attention=[];uncertain_count=0
    with closing(db()) as d:
        if _has(d,'learning_changes'):
            pending=d.execute("SELECT COUNT(*) FROM learning_changes WHERE client=? AND customer=? AND state='VERIFIED' AND evaluation IS NULL",scope(c)).fetchone()[0]
            where=" WHERE t.client=? AND t.customer=? AND t.state!='VERIFIED' AND t.evaluation IS NULL"
            # Old unresolved attempts must not disappear behind recent records.
            if _has(d,'learning_reviews'):where+=' AND r.id IS NULL'
            query=_select(d,'learning_changes')+where
            uncertain_count=d.execute('SELECT COUNT(*) FROM ('+query+')',scope(c)).fetchone()[0]
            attention=[_safe(_row(r)) for r in d.execute(query+' ORDER BY t.started ASC LIMIT 5',scope(c))]
    return {'latest':_summary(scans[0],'scans') if scans else None,
            'recent_changes':[_summary(r,'changes',compact=compact) for r in changes],
            'attention':[_summary(r,'changes',compact=compact) for r in attention],
            'pending_count':pending,'uncertain_count':uncertain_count,'note':NOTE}

def scheduled_block(db,c,campaign_id):
    """Scheduled optimizations must not churn an unassessed campaign.
    Explicit operator approval still uses the original execution gates.
    """
    with closing(db()) as d:
        if not d.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='learning_changes'").fetchone():return None
        rows=d.execute(_select(d,'learning_changes')+" WHERE t.client=? AND t.customer=? AND t.evaluation IS NULL",scope(c))
        for r in rows:
            if 'reviewed_at' in r.keys() and r['reviewed_at']:continue
            ids=json.loads(r['campaigns']);actions=json.loads(r['actions'])
            if ids and campaign_id not in ids:continue
            if r['state']=='VERIFIED' and actions and set(actions)<= {'add_keyword','add_rsa'}:continue
            return {'id':r['id'],'state':r['state'],'message':'Seguimiento o ejecución previa pendiente de revisión; no se repite automáticamente. Revisa la evidencia y, si procede, aprueba personalmente.'}
    return None

def review_uncertain(db,c,ident,confirm,reviewed,note):
    """Human acknowledgement of a remote inspection, not proof of mutation.
    The service must hold its mutation lock. No grant or proposal is altered."""
    if not isinstance(ident,str) or confirm!='REVISADO '+ident or reviewed is not True:
        raise e.Problem('Confirma que has inspeccionado el estado remoto de esta operación exacta.')
    from altamira.evidence.client_documents import _safe as redact
    note=redact(e.txt(note,800,'Resultado de inspección'))
    with closing(db()) as d,d:
        ensure(d)
        d.execute('BEGIN IMMEDIATE')
        row=d.execute("SELECT * FROM learning_changes WHERE id=? AND client=? AND customer=?",(ident,*scope(c))).fetchone()
        if not row or row['state'] not in ('APPLYING','APPLIED','REVIEW_REQUIRED') or row['evaluation']:
            raise e.Problem('No hay intento incierto revisable en esta cuenta.')
        if d.execute('SELECT 1 FROM learning_reviews WHERE id=?',(ident,)).fetchone():
            raise e.Problem('Esta inspección ya está registrada.')
        d.execute('INSERT INTO learning_reviews VALUES(?,?,?,?,?,?)',(ident,*scope(c),now().isoformat(),row['state'],note))
    return get(db,c,'changes',ident)

def prepare_observation(db,c,ident):
    """Provider-independent exact evidence -> one unconfirmed memory draft.
    No subjective recommendations or permissions are authored here."""
    from altamira.evidence import strategic_memory as sm
    r=get(db,c,'changes',ident);ev=r['evaluation']
    if r['state']!='VERIFIED' or not ev or ev['status']!='OBSERVED':
        raise e.Problem('No hay una comparación observada suficiente para este aprendizaje.')
    comparisons=ev['campaigns']
    if not comparisons:raise e.Problem('No hay métricas comparables.')
    lines=[]
    for x in comparisons[:3]:
        a,b=x['before'],x['after']
        lines.append('Campaña '+x['campaign_id']+': CPA Ads '+str(a['cpa'])+' → '+str(b['cpa'])+' EUR; conversiones '+str(a['conversions'])+' → '+str(b['conversions'])+'; clics '+str(a['clicks'])+' → '+str(b['clicks'])+'.')
    body={'category':'learning','title':'Resultado observado · '+', '.join(r['actions'])[:80],
          'statement':('Comparación '+ ' / '.join(ev['before_period'])+' frente a '+ ' / '.join(ev['after_period'])+'. '+ ' '.join(lines)+
                       (' Consulta todas las '+str(len(comparisons))+' campañas en la evidencia.' if len(comparisons)>3 else '')+
                       ' No demuestra causalidad, ni leads confirmados ni autoriza nuevas acciones.'),
          'evidence':[{'kind':'learning_change','id':ident}],
          'period_start':ev['after_period'][0],'period_end':ev['after_period'][1]}
    if len(comparisons)==1:
        a,b=comparisons[0]['before'],comparisons[0]['after']
        body.update(metric='ads_cpa_eur',baseline=a['cpa'],observed=b['cpa'])
    return sm.prepare(db,c,body,engine_observation=True,origin={'learning_change_id':ident})

def _local_date(stamp,tz):return datetime.fromisoformat(stamp).astimezone(tz).date()

def _periods(r,tz,lag):
    start=_local_date(r['started'],tz);finish=_local_date(r['finished'],tz)
    # Omit execution date(s) and allow time for delivery/bidding to settle.
    settle=max(7,2*lag) if 'change_bidding' in json.loads(r['actions']) else 7
    length=max(FOLLOW_DAYS,2*lag) if 'change_bidding' in json.loads(r['actions']) else FOLLOW_DAYS
    after=finish+timedelta(days=settle+1)
    return _window(start-timedelta(days=1),length),_window(after+timedelta(days=length-1),length),settle

def _overlap(d,c,r,tz,baseline,post,ids):
    # Include uncertain attempts, unknown campaign mappings, and changes during
    # stabilization. External changes cannot be ruled out.
    rows=d.execute('SELECT * FROM learning_changes WHERE client=? AND customer=? AND id!=?',(*scope(c),r['id']))
    matches=[]
    for other in rows:
        other_ids=set(json.loads(other['campaigns']))
        if ids and other_ids and not ids&other_ids:continue
        start=_local_date(other['started'],tz).isoformat()
        end=_local_date(other['finished'],tz).isoformat() if other['finished'] else '9999-12-31'
        if start<=post[1] and end>=baseline[0]:matches.append(other['id'])
    return matches[:20]

def _evaluate(db,c,tz,today,cache,account,binding):
    result=[]
    with closing(db()) as d:
        rows=d.execute("SELECT * FROM learning_changes WHERE client=? AND customer=? AND state='VERIFIED' AND evaluation IS NULL ORDER BY started",scope(c)).fetchall()
    p=o.profile(c);lag=p['conversion_lag_days']
    for r in rows:
        if len(result)>=MAX_FOLLOWUPS:break
        before,after,settle=_periods(r,tz,lag)
        if date.fromisoformat(after[1])>=today-timedelta(days=lag):continue
        ids=set(json.loads(r['campaigns']));actions=json.loads(r['actions'])
        base={'before_period':before,'after_period':after,'settle_days':settle,'lag_days':lag,'evaluated_at':now().isoformat(),'note':NOTE}
        reason=None;comparisons=[];descriptive=False
        if not ids:reason='No hay identificadores de campaña fiables en el diff histórico.'
        elif r['profile']!=_profile(c) or not p['verified_measurement']:reason='Medición no confirmada o perfil de medición/objetivo modificado desde el cambio.'
        elif set(actions)<= {'add_keyword','add_rsa'}:reason='Alta pausada: no hay efecto de entrega directamente atribuible.'
        elif any(a in ('pause_campaign','enable_campaign') for a in actions):
            reason='Cambio de entrega: comparación descriptiva, no evaluación de eficacia comparable.';descriptive=True
        if reason is None or descriptive:
            try:
                for period in (before,after):
                    key=tuple(period)
                    if key not in cache:cache[key]=_report(c,period)
                a,b=(cache[tuple(x)] for x in (before,after))
                for cid in sorted(ids):
                    old=a.get(cid,{}).get('metrics');new=b.get(cid,{}).get('metrics')
                    comparisons.append({'campaign_id':cid,'before':old,'after':new,
                        'cpa_delta_pct':round(100*(new['cpa']/old['cpa']-1),2) if old and new and old['cpa'] and new['cpa'] and min(old['conversions'],new['conversions'])>=10 else None})
                if reason is None and any(not x['before'] or not x['after'] or min(x['before']['clicks'],x['after']['clicks'])<p['min_clicks'] or min(x['before']['conversions'],x['after']['conversions'])<10 for x in comparisons):
                    reason='Muestra insuficiente o campaña ausente en algún periodo; no interpretar ausencia como cero.'
            except e.Problem as ex:
                # A failed report is retryable on another scan, not an outcome.
                result.append({'id':r['id'],'status':'ERROR','error':_safe(str(ex))[:300]});continue
        if scope(c)!=account or _profile(e.client(c['id']))!=binding:raise e.Problem('Cuenta o perfil cambiado durante el seguimiento.')
        with closing(db()) as d,d:
            d.execute('BEGIN IMMEDIATE')
            overlap=_overlap(d,c,r,tz,before,after,ids)
            if overlap:reason='Otros cambios locales (incluidos intentos inciertos) afectan a la ventana de comparación.'
            if reason:
                for comparison in comparisons:comparison['cpa_delta_pct']=None
            ev={**base,'status':'INCONCLUSIVE' if reason else 'OBSERVED','reason':reason,'overlap_ids':overlap,'campaigns':comparisons}
            d.execute("UPDATE learning_changes SET evaluation=? WHERE id=? AND client=? AND customer=? AND state='VERIFIED' AND evaluation IS NULL",(json.dumps(_safe(ev),ensure_ascii=False),r['id'],*scope(c)))
        outcome={'id':r['id'],'status':ev['status']}
        if ev['status']=='OBSERVED':
            try:outcome['memory_draft_id']=prepare_observation(db,c,r['id'])['id']
            except e.Problem as ex:outcome['memory_draft_error']=_safe(str(ex))[:300]
        result.append(outcome)
    return result

def _attach_business(db,c,scan):
    from altamira.business import business
    try:
        comp=business.capture_if_available(db,c,scan)
        if comp:scan['business_comparison']={'id':comp['id'],'status':comp['status']}
    except e.Problem as ex:scan['business_comparison']={'status':'ERROR','error':_safe(str(ex))[:300]}
    return scan

def scan(db,c,days=14,*,at=None):
    if type(days)!=int or days not in (7,14,28):raise e.Problem('Usa 7, 14 o 28 días de comparación.')
    account=scope(c);binding=_profile(c);p=o.profile(c)
    at=at or now()
    with _LOCK:
        tz=_account(c);today=at.astimezone(tz).date();lag=p['conversion_lag_days']
        current=_window(today-timedelta(days=lag+1),days)
        previous=_window(date.fromisoformat(current[0])-timedelta(days=1),days)
        with closing(db()) as d,d:
            ensure(d)
            existing=d.execute("SELECT * FROM learning_scans WHERE client=? AND customer=? AND day=? AND days=? AND profile=?",(*account,today.isoformat(),days,binding)).fetchone()
        if existing and existing['status']=='COMPLETE':return _attach_business(db,c,_row(existing))
        errors={};a=b={};cache={}
        for name,period in (('current',current),('previous',previous)):
            try:cache[tuple(period)]=_report(c,period)
            except e.Problem as ex:errors[name]=_safe(str(ex))[:300]
        a=cache.get(tuple(current),{});b=cache.get(tuple(previous),{})
        if scope(c)!=account or _profile(e.client(c['id']))!=binding:raise e.Problem('Cuenta o perfil cambiado durante el análisis.')
        flags=opportunities(a,b,p) if not errors else []
        followups=_evaluate(db,c,tz,today,cache,account,binding) if not errors else []
        if scope(c)!=account:raise e.Problem('Cuenta cambiada durante el análisis.')
        data={'period':current,'previous_period':previous,'lag_days':lag,'currency':'EUR','timezone':str(tz),'measurement_confirmed_by_operator':p['verified_measurement'],
              'opportunities':flags[:100],'opportunities_truncated':len(flags)>100,'coverage':{'current_campaigns':len(a),'previous_campaigns':len(b)},
              'current_campaigns':list(a.values()),'previous_campaigns':list(b.values()),'followups':followups,'errors':errors,'note':NOTE}
        status='PARTIAL' if errors or any(x['status']=='ERROR' for x in followups) else 'COMPLETE'
        ident=existing['id'] if existing else uuid.uuid4().hex
        with closing(db()) as d,d:
            d.execute('INSERT INTO learning_scans VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(client,customer,day,days,profile) DO UPDATE SET created=excluded.created,status=excluded.status,result=excluded.result',
                      (ident,*account,now().isoformat(),today.isoformat(),days,binding,status,json.dumps(_safe(data),ensure_ascii=False)))
            row=d.execute("SELECT * FROM learning_scans WHERE client=? AND customer=? AND day=? AND days=? AND profile=?",(*account,today.isoformat(),days,binding)).fetchone()
        return _attach_business(db,c,_row(row))
