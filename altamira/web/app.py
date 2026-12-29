"""Loopback-only local web application. Run: python app.py"""
import base64, json, os, re, sqlite3, uuid, secrets, threading, traceback
from contextlib import contextmanager, closing
from datetime import datetime, timezone, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs
from pathlib import Path
from altamira.core import file_lock
from altamira.ads import campaign_verification as cv
from altamira.ads import research_ads, sem_candidates
from altamira.evidence import sem_snapshot
from altamira.core import engine as e
from altamira.ads import optimization as o
from altamira.ai import answer_check
from altamira.ai import assistant as ai
from altamira.ai import ai_provider as providers
from altamira.evidence import strategic_memory as sm
from altamira.measurement import measurement as measurement_api
from altamira.measurement import conversion_contract
from altamira.measurement import measurement_changes as mc
from altamira.measurement import measurement_gate as mg
from altamira.measurement import measurement_ga4_audit as ga4_audit
from altamira.measurement import measurement_onboarding as onboarding
from altamira.measurement import measurement_ads_conversions as ads_conversions
from altamira.measurement import measurement_inventory as mi
from altamira.measurement import measurement_workspace as mw
from altamira.measurement import measurement_plan as mp
from altamira.measurement import measurement_pilot as pilot
from altamira.measurement import measurement_provision as provision
from altamira.seo import seo_intelligence as seo_intel
from altamira.ads import sem_intelligence as sem
from altamira.evidence import learning
from altamira.seo import seo_monitor
from altamira.seo import cro_intelligence as cro
from altamira.business import business
from altamira.business import business_sources as sources
from altamira.ads import experiments
from altamira.evidence import knowledge
from altamira.ops import scheduler
from altamira.evidence import client_documents as docs
from altamira.evidence import active_study
from altamira.evidence import research_archive
from altamira.evidence import document_extract
import hashlib
from altamira.ai import jobs
from altamira.ai import tasks
from altamira.core import runtime_control as control
from altamira.ai import ai_usage
from altamira.ads import search_actions as sa
from altamira.ads import policy
from altamira.ads import draft_store
from altamira.evidence import evidence_flow
from altamira.evidence import evidence_policy
from altamira.evidence.context_service import ContextService, sanitize
from altamira.ai import turn_store as turns, turn_receipt
from altamira.evidence import context_legacy as legacy
from altamira.ads.proposal_service import ProposalService
ROOT=e.ROOT

# Tope de cuerpo por ruta. Por defecto 500.000 bytes; solo estas rutas necesitan
# más: la extracción de documentos (base64) y la importación de estudios. El JSON
# puede duplicar el tamaño del texto (comillas y barras escapadas), de ahí el margen.
BODY_LIMITS={'/api/documents/extract':4250000,
             '/api/research/import':e.RESEARCH_MAX_CHARS*4,
             '/api/research/archive/preview':e.RESEARCH_MAX_CHARS*2,
             '/api/research/archive/commit':e.RESEARCH_MAX_CHARS*2}
DATA=ROOT/'data'; DATA.mkdir(exist_ok=True,mode=0o700)
DB=DATA/'marketing.sqlite3'
LOCK=threading.RLock()
CHAT_LOCKS={}
CHAT_LOCKS_GUARD=threading.Lock()
SESSION=secrets.token_urlsafe(32)
PORT=int(e.env('PORT') or '8765')
HOSTS={f'127.0.0.1:{PORT}',f'localhost:{PORT}'}
ORIGINS={'http://'+h for h in HOSTS}

def now():return datetime.now(timezone.utc).isoformat()
def db():
    # Keep the connection factory contract used by domain services.
    # A connection's transaction context does not close it.
    d=sqlite3.connect(DB,timeout=10)
    try:
        d.row_factory=sqlite3.Row
        if not wal_supported() and d.execute('PRAGMA journal_mode').fetchone()[0].lower()=='wal':
            raise e.Problem('La versión SQLite actual no cumple el requisito seguro de WAL. Actualiza SQLite antes de abrir esta base WAL con workers concurrentes.')
        d.execute('PRAGMA synchronous=FULL')
        d.execute('PRAGMA foreign_keys=ON')
        return d
    except BaseException:
        d.close()
        raise

def wal_supported(version=None):
    # SQLite's WAL-reset race can corrupt databases in older releases.
    # Require a documented fixed release (or its documented backport series).
    # https://sqlite.org/wal.html#the_wal_reset_bug
    v=sqlite3.sqlite_version_info if version is None else version
    return v>=(3,51,3) or (v[:2]==(3,44) and v[2]>=6) or (v[:2]==(3,50) and v[2]>=7)

def configure_database():
    # Journal mode is persistent. Change it once under the instance lock,
    # before serving HTTP or starting background workers.
    with closing(db()) as d:
        mode=d.execute('PRAGMA journal_mode').fetchone()[0].lower()
        if not wal_supported():
            if mode=='wal':
                raise e.Problem('La versión SQLite actual no cumple el requisito seguro de WAL. Actualiza SQLite antes de abrir esta base WAL con workers concurrentes.')
            return mode
        mode=d.execute('PRAGMA journal_mode=WAL').fetchone()[0].lower()
        if mode!='wal':raise e.Problem('No se pudo activar WAL en la base local. Comprueba permisos y almacenamiento.')
        return mode
with closing(db()) as d,d:
    d.executescript('''CREATE TABLE IF NOT EXISTS plans(id TEXT PRIMARY KEY, client TEXT NOT NULL, payload TEXT NOT NULL, status TEXT NOT NULL, created TEXT NOT NULL, result TEXT);
    CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY, client TEXT, action TEXT, detail TEXT, created TEXT);
    CREATE TABLE IF NOT EXISTS work_items(id TEXT PRIMARY KEY, client TEXT NOT NULL, kind TEXT NOT NULL, payload TEXT NOT NULL, status TEXT NOT NULL, created TEXT NOT NULL, result TEXT);
    CREATE TABLE IF NOT EXISTS chat_messages(id INTEGER PRIMARY KEY, client TEXT NOT NULL, role TEXT NOT NULL, content TEXT NOT NULL, created TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS auto_grants(id TEXT PRIMARY KEY, client TEXT NOT NULL, customer TEXT NOT NULL, target TEXT NOT NULL, action TEXT NOT NULL, max_daily TEXT NOT NULL, expires TEXT NOT NULL, status TEXT NOT NULL, used TEXT);''')
os.chmod(DB,0o600)

def audit(cid,action,detail):
    with closing(db()) as d,d:d.execute('INSERT INTO audit(client,action,detail,created) VALUES(?,?,?,?)',(cid,action,str(detail)[:2000],now()))
def row(r):
    return {'id':r['id'],'client':r['client'],'plan':json.loads(r['payload']),'status':r['status'],'created':r['created'],'result':json.loads(r['result']) if r['result'] else None}
def save_plan(c,p,**choice):
    i,outcome=draft_store.add(db,c,'plans',e.validate_plan(c,p),**choice)
    if outcome!='SAME':audit(c['id'],'draft.create',i)
    return {**get_plan(c,i),'outcome':outcome}
def get_plan(c,i):
    with closing(db()) as d,d:r=d.execute('SELECT * FROM plans WHERE id=? AND client=?',(i,c['id'])).fetchone()
    if not r:raise e.Problem('Borrador no encontrado en este cliente.')
    rec=row(r);check_record_account(c,rec)
    return rec
def check_record_account(c,rec,*,require=False):
    payload=rec.get('plan',rec.get('payload',{}))
    account=payload.get('_context_customer')
    if rec['client']!=c['id'] or (account and account!=turns.customer(c)):
        raise e.Problem('El registro pertenece a otra cuenta; no se puede reutilizar en la cuenta actual.')
    if require and not account:
        raise e.Problem('Registro heredado sin cuenta confirmada: vincúlalo explícitamente antes de validar o aplicar.')
def set_state(c,i,state,result=None):
    with closing(db()) as d,d:d.execute('UPDATE plans SET status=?,result=? WHERE client=? AND id=?',(state,json.dumps(result,ensure_ascii=False) if result is not None else None,c['id'],i))
    audit(c['id'],'draft.'+state.lower(),i)
def list_plans(c):
    with closing(db()) as d,d:return [row(r) for r in d.execute('SELECT * FROM plans WHERE client=? ORDER BY created DESC,rowid DESC',(c['id'],)) if not json.loads(r['payload']).get('_context_customer') or json.loads(r['payload'])['_context_customer']==turns.customer(c)][:100]
def public_client(c):
    return {**{k:v for k,v in c.items() if k!='measurement_binding'},'verified_measurement':mg.ready(c),'measurement_declared_by_operator':c.get('verified_measurement') is True,'automation_measurement_ready':mg.ready(c)}

def update_settings(c,body):
    if not isinstance(body,dict):raise e.Problem('Configuración inválida.')
    cap=body.get('monthly_cap')
    cap=float(e.money(cap,'Techo mensual')) if cap is not None else None
    geo=body.get('geo_ids',[])
    import re
    if not isinstance(geo,list) or len(geo)>20 or any(not re.fullmatch(r'\d+',str(x)) for x in geo):raise e.Problem('IDs geográficos inválidos.')
    geo=list(dict.fromkeys(str(x) for x in geo))
    domain=body.get('domain',c['domain'])
    if not isinstance(domain,str) or not re.fullmatch(r'[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}',domain):raise e.Problem('Dominio inválido.')
    with mutation_lock():
        allc=e.clients()
        for item in allc:
            if item['id']==c['id']:
                if item['domain']!=domain.lower():item.update(verified_measurement=False,measurement_binding='')
                item.update(monthly_cap=cap,geo_ids=geo,domain=domain.lower())
        tmp=ROOT/'clients.local.tmp';tmp.write_text(json.dumps(allc,ensure_ascii=False,indent=2),encoding='utf-8');os.chmod(tmp,0o600);tmp.replace(ROOT/'clients.local.json')
        audit(c['id'],'settings.update','Presupuesto, dominio y geo')
    return public_client(e.client(c['id']))

def work_row(r):
    return {'id':r['id'],'client':r['client'],'kind':r['kind'],'payload':json.loads(r['payload']),'status':r['status'],'created':r['created'],'result':json.loads(r['result']) if r['result'] else None}
def save_changes(c,payload,**choice):
    i,outcome=draft_store.add(db,c,'work',payload,**choice)
    if outcome!='SAME':audit(c['id'],'optimization.draft',i)
    return {**get_work(c,i),'outcome':outcome}
def save_work(c,kind,payload,status='DRAFT'):
    if kind=='optimization' and status=='DRAFT':return save_changes(c,payload)
    i=uuid.uuid4().hex
    payload={**payload,'_context_customer':turns.customer(c)}
    if kind=='diagnosis' and isinstance(payload.get('data'),dict) and 'term_performance' in payload['data']:
        # Raw queries may contain names, symptoms or other private text. Keep
        # only their aggregate and coverage; the explicit local diagnosis
        # endpoint can show the fresh rows in memory for manual review.
        data=dict(payload['data']);terms=data.pop('term_performance')
        payload['data']=data
        payload['term_retention']={'stored_raw':False,'rows_received':len(terms),'source':'live diagnosis; aggregate only'}
    with closing(db()) as d,d:d.execute('INSERT INTO work_items VALUES(?,?,?,?,?,?,NULL)',(i,c['id'],kind,json.dumps(payload,ensure_ascii=False),status,now()))
    audit(c['id'],kind+'.'+status.lower(),i)
    return get_work(c,i)
def get_work(c,i):
    with closing(db()) as d,d:r=d.execute('SELECT * FROM work_items WHERE id=? AND client=?',(i,c['id'])).fetchone()
    if not r:raise e.Problem('Elemento no encontrado.')
    rec=work_row(r);check_record_account(c,rec)
    return rec
def work_state(c,i,status,result=None):
    with closing(db()) as d,d:
        d.execute('UPDATE work_items SET status=?,result=? WHERE client=? AND id=?',(status,json.dumps(result,ensure_ascii=False) if result is not None else None,c['id'],i))
        if status=='APPLYING':learning.record_attempt(d,c,i,result)
        elif status in ('APPLIED','VERIFIED','REVIEW_REQUIRED'):learning.record_outcome(d,c,i,status)
    audit(c['id'],'optimization.'+status.lower(),i)
def get_chat(c):
    return turns.history(db,c)
def add_chat(c,role,content):
    with closing(db()) as d,d:
        return d.execute('INSERT INTO chat_messages(client,role,content,created) VALUES(?,?,?,?)',(c['id'],role,content,now())).lastrowid
def save_profile(c,body):
    p=o.profile(c)
    import re
    p['target_cpa']=float(e.money(body['target_cpa'],'CPA objetivo')) if body.get('target_cpa') is not None else None
    for field,lo,hi in [('conversion_lag_days',0,30),('min_clicks',5,500)]:
        v=body.get(field)
        if type(v)!=int or not lo<=v<=hi:raise e.Problem('Valor inválido: '+field)
        p[field]=v
    for field in ('lead_goal','notes'):
        v=body.get(field,'')
        if not isinstance(v,str) or len(v)>3000:raise e.Problem('Texto demasiado largo.')
        p[field]=v
    p['verified_measurement']=body.get('verified_measurement') is True
    p['landing_urls']=[o.landing(c,x) for x in body.get('landing_urls',[])[:8]]
    prop=str(body.get('ga4_property','')).strip()
    if prop and not re.fullmatch(r'\d+',prop):raise e.Problem('GA4 Property ID inválido.')
    p['ga4_property']=prop
    site=str(body.get('gsc_site','')).strip()
    if site and site not in ('sc-domain:'+c['domain'].removeprefix('www.'),'https://'+c['domain']+'/','https://'+c['domain'].removeprefix('www.')+'/','https://www.'+c['domain'].removeprefix('www.')+'/'):raise e.Problem('Propiedad GSC no corresponde al dominio.')
    p['gsc_site']=site
    for key in ('gtm_account','gtm_container'):
        value=str(body.get(key,p.get(key,''))).strip()
        if value and not re.fullmatch(r'\d{1,32}',value):raise e.Problem('ID numérico inválido: '+key)
        p[key]=value
    if bool(p['gtm_account'])!=bool(p['gtm_container']):raise e.Problem('Configura ambos IDs de GTM o deja ambos vacíos.')
    # The measurement sandbox (GTM workspace + expected Measurement ID) is operator
    # configuration, never a model tool: it is what authorizes the write target.
    workspace=str(body.get('gtm_test_workspace',p.get('gtm_test_workspace',''))).strip()
    if workspace and not re.fullmatch(r'\d{1,32}',workspace):raise e.Problem('gtm_test_workspace debe ser un ID numérico de workspace GTM.')
    destination=str(body.get('gtm_test_destination',p.get('gtm_test_destination',''))).strip()
    if destination and not re.fullmatch(r'G-[A-Z0-9]{4,20}',destination):raise e.Problem('gtm_test_destination debe ser un Measurement ID con formato G-XXXX.')
    if bool(workspace)!=bool(destination):raise e.Problem('Declara el workspace de prueba y su Measurement ID esperado, o deja ambos vacíos.')
    if workspace and not (p['gtm_account'] and p['gtm_container']):raise e.Problem('El workspace de prueba requiere GTM Account ID y Container ID.')
    p['gtm_test_workspace']=workspace
    p['gtm_test_destination']=destination
    if workspace!=str(c.get('gtm_test_workspace','')) or destination!=str(c.get('gtm_test_destination','')):
        p['verified_measurement']=False
    if any(p.get(key,'')!=c.get(key,'') for key in ('ga4_property','gtm_account','gtm_container')):p['verified_measurement']=False
    p.pop('automation_measurement_ready',None);p.pop('measurement_declared_by_operator',None)
    approved=body.get('approved_lead_actions',c.get('approved_lead_actions',[]))
    # Only the operator's profile save can grant this declaration; no model tool.
    p.update(mg.declare({**c,**p},approved,p['verified_measurement']))
    p['strategy_notes']=p.pop('notes')
    with mutation_lock():
        allc=e.clients()
        for item in allc:
            if item['id']==c['id']:item.update(p)
        tmp=ROOT/'clients.local.tmp';tmp.write_text(json.dumps(allc,ensure_ascii=False,indent=2),encoding='utf-8');os.chmod(tmp,0o600);tmp.replace(ROOT/'clients.local.json')
    audit(c['id'],'profile.update','Estrategia comercial y medición')
    return public_client(e.client(c['id']))
@contextmanager
def mutation_lock():
    # Serialize all service and CLI writes on this Linux local installation.
    with LOCK, (DATA/'mutation.lock').open('a') as lock:
        os.chmod(DATA/'mutation.lock',0o600)
        file_lock.acquire(lock)
        try:yield
        finally:file_lock.release(lock)

@contextmanager
def chat_lock(c):
    """Serialize a client's history only, without holding the Ads mutation lock."""
    key=c['id']
    with CHAT_LOCKS_GUARD:local=CHAT_LOCKS.setdefault(key,threading.RLock())
    name=hashlib.sha256(key.encode()).hexdigest()[:24]+'.chat.lock'
    with local,(DATA/name).open('a') as lock:
        os.chmod(lock.name,0o600);file_lock.acquire(lock)
        try:yield
        finally:file_lock.release(lock)

def revise_proposal(c,kind,ident,plan):
    """Immutable historical revision. Old validation and approvals never transfer."""
    if kind not in ('work','plans'):raise e.Problem('Tipo de propuesta inválido.')
    table='work_items' if kind=='work' else 'plans'
    with mutation_lock():
        c=e.client(c['id'])
        old=get_work(c,ident) if kind=='work' else get_plan(c,ident)
        check_record_account(c,old,require=True)
        if old['status'] not in ('DRAFT','VALIDATED') or (kind=='work' and old['kind']!='optimization'):raise e.Problem('Solo se revisan borradores pendientes.')
        previous=old.get('payload',old.get('plan'))
        if kind=='plans' and isinstance(plan,dict):
            # An edited form does not carry them; the meaning of the draft is kept, not lost.
            plan={**{k:previous[k] for k in ('conversion','evidence') if previous.get(k)},**plan}
        normalized=o.action_plan(c,plan) if kind=='work' else e.validate_plan(c,plan)
        if kind=='plans':sem_candidates.check_alternatives(db,c,previous,normalized)
        new_id=uuid.uuid4().hex
        normalized.update(_context_customer=turns.customer(c),revision_of=ident,revision=int(previous.get('revision',1))+1)
        with closing(db()) as d,d:
            if kind=='work':
                d.execute('INSERT INTO work_items VALUES(?,?,?,?,?,?,NULL)',(new_id,c['id'],'optimization',json.dumps(normalized,ensure_ascii=False),'DRAFT',now()))
            else:
                d.execute('INSERT INTO plans VALUES(?,?,?,?,?,NULL)',(new_id,c['id'],json.dumps(normalized,ensure_ascii=False),'DRAFT',now()))
            historical=dict(old.get('result') or {},superseded_by=new_id)
            d.execute('UPDATE '+table+' SET status=?,result=? WHERE client=? AND id=?',('SUPERSEDED',json.dumps(historical,ensure_ascii=False),c['id'],ident))
        audit(c['id'],'proposal.revise',ident+' -> '+new_id)
        return get_work(c,new_id) if kind=='work' else get_plan(c,new_id)


def grants(c):
    with closing(db()) as d,d:return [dict(r) for r in d.execute('SELECT * FROM auto_grants WHERE client=? AND customer=? ORDER BY expires DESC,rowid DESC LIMIT 100',(c['id'],turns.customer(c)))]

@control.scoped(lambda:db(),write=True)
def issue_grant(c,body):
    target=o.resource(c,body.get('target'),'campaigns')
    action=body.get('action')
    if action not in ('enable_campaign','change_bidding'):raise e.Problem('Acción no delegable.')
    if body.get('confirm')!='DELEGAR':raise e.Problem('Confirmación de delegación obligatoria.')
    maxdaily=e.money(body.get('max_daily'),'Máximo diario autorizado')
    if maxdaily*o.Decimal('30.4')>e.money(c.get('monthly_cap'),'Techo mensual'):raise e.Problem('Máximo diario supera techo mensual.')
    with mutation_lock():
        rows=o.read(c,'campaign_config')
        if len(rows)>=500 or not any(r['campaign']['resourceName']==target and r['campaign'].get('advertisingChannelType')=='SEARCH' for r in rows):raise e.Problem('Campaña Search no verificable.')
        i=uuid.uuid4().hex;expires=(datetime.now(timezone.utc)+timedelta(days=7)).isoformat()
        with closing(db()) as d,d:
            d.execute("BEGIN IMMEDIATE")
            control.check_on(d)
            d.execute("UPDATE auto_grants SET status='REVOKED' WHERE client=? AND target=? AND action=? AND status='ACTIVE'",(c['id'],target,action))
            d.execute('INSERT INTO auto_grants VALUES(?,?,?,?,?,?,?,?,NULL)',(i,c['id'],e.customer(c),target,action,str(maxdaily),expires,'ACTIVE'))
        audit(c['id'],'autonomy.grant',f'{action} {target} hasta {maxdaily} EUR/día; vence {expires}')
    return grants(c)

def revoke_grant(c,i):
    with mutation_lock(),closing(db()) as d,d:
        d.execute("UPDATE auto_grants SET status='REVOKED' WHERE client=? AND customer=? AND id=? AND status='ACTIVE'",(c['id'],turns.customer(c),i))
    audit(c['id'],'autonomy.revoke',i)
    return grants(c)

@control.scoped(lambda:db(),write=True)
def apply_work(c,rec,*,budget_consent=False,reviewed_diff=False):
    # Caller holds mutation lock and has checked human or delegated approval.
    check_record_account(c,rec,require=True)
    if rec['status']!='VALIDATED':raise e.Problem('Validación requerida.')
    stamp=rec['result']['fingerprint']
    work_state(c,rec['id'],'APPLYING',rec['result'])
    for a in rec['payload']['actions']:
        if a['type']=='change_bidding':audit(c['id'],'bidding.attempt',a['target'])
    try:res=o.execute(c,rec['payload'],stamp,budget_consent=budget_consent,**({'reviewed_diff':True} if reviewed_diff else {}))
    except Exception:
        work_state(c,rec['id'],'REVIEW_REQUIRED',{'message':'No reintentar sin inspeccionar el estado actual. La operación pudo fallar antes o después del envío.'});raise
    work_state(c,rec['id'],'APPLIED',{'response':res,'validated_diff':rec['result']['diff']})
    try:
        checked=o.verify(c,rec['payload'],res,**({'validated_diff':rec['result']['diff']} if any(a['type'] in (o.aa.TYPES|o.ca.TYPES) for a in rec['payload']['actions']) else {}))
        work_state(c,rec['id'],'VERIFIED' if checked['all_verified'] else 'REVIEW_REQUIRED',{'response':res,'validated_diff':rec['result']['diff'],'verification':checked})
    except e.Problem:pass
    return get_work(c,rec['id'])

def validate_saved(c,kind,rec):
    check_record_account(c,rec,require=True)
    if rec['status'] not in ('DRAFT','VALIDATED'):raise e.Problem('Estado no validable.')
    i=rec['id']
    if kind=='work' and rec['kind']!='optimization':raise e.Problem('No es una propuesta de optimización.')
    state=work_state if kind=='work' else set_state
    try:
        if kind=='work':validation=o.validate(c,rec['payload'])
        else:
            landing=o.check_landing(c,rec['plan']['landing'])
            if landing['status']!=200:raise e.Problem('Landing final HTTP '+str(landing['status'])+'; corrige la URL.')
            for url in {g.get('landing',rec['plan']['landing']) for g in rec['plan']['groups']}-{rec['plan']['landing']}:
                if o.check_landing(c,url)['status']!=200:raise e.Problem('Landing específica de grupo no disponible.')
            goals=conversion_contract.gate(c,rec['plan'].get('conversion'))
            exempt,fields=policy.authorized(db,c,rec,('AUTHORIZED','VALIDATED'))
            with control.exemption(exempt):e.validate_remote(c,rec['plan'],**({'exemption':fields} if exempt else {}))
            validation={'message':'Validación API correcta; no se modificó Google Ads.','customer_id':e.customer(c),'schema_version':3,'validated_plan':policy.digest(rec['plan']),'landing':landing,'goals':goals}
            if exempt:
                policy.advance(db,exempt,'VALIDATED')
                validation['exemption']={'id':exempt['id'],'fingerprint':exempt['fingerprint'],'expires':exempt['expires']}
                audit(c['id'],'policy.exemption.validated',i+' '+exempt['id'])
    except Exception as ex:
        failure={'validation_error':str(ex)[:1000] if isinstance(ex,e.Problem) else 'Validación interrumpida; no se ha aplicado el cambio.'}
        found=getattr(ex,'errors',())
        if policy.violations(found):
            sent=getattr(ex,'operations',None) or (e.operations(c,rec['plan']) if kind=='plans' else [])
            run=policy.record(db,c,kind,rec,found,sent)
            failure['policy']=policy.summary(found,run)
            audit(c['id'],'policy.rejected',i+' '+str(failure['policy']['violations'])+' infracciones')
        state(c,i,'DRAFT',failure)
        raise
    state(c,i,'VALIDATED',validation)
    return get_work(c,i) if kind=='work' else get_plan(c,i)

@control.scoped(lambda:db(),write=True)
def apply_campaign(c,rec):
    check_record_account(c,rec,require=True)
    if rec['status']!='VALIDATED':raise e.Problem('Validación requerida.')
    if e.env('ALLOW_ADS_WRITE').lower()!='true':raise e.Problem('Escritura desactivada.')
    i=rec['id'];validation=rec.get('result') or {}
    if validation.get('customer_id')!=e.customer(c) or validation.get('schema_version')!=3:raise e.Problem('Cuenta cambiada o validación antigua; valida de nuevo.')
    if validation.get('validated_plan') and validation['validated_plan']!=policy.digest(rec['plan']):
        raise e.Problem('Cambió la revisión validada; valida de nuevo.')
    e.validate_plan(c,rec['plan'])
    landing=o.check_landing(c,rec['plan']['landing'])
    if landing['status']!=200:raise e.Problem('Landing final no disponible.')
    for url in {g.get('landing',rec['plan']['landing']) for g in rec['plan']['groups']}-{rec['plan']['landing']}:
        if o.check_landing(c,url)['status']!=200:raise e.Problem('Landing específica de grupo no disponible.')
    conversion_contract.gate(c,rec['plan'].get('conversion'),validation.get('goals'))
    exempt=fields=None
    if validation.get('exemption'):
        exempt,fields=policy.authorized(db,c,rec,('VALIDATED',))
        if not exempt or exempt['fingerprint']!=validation['exemption']['fingerprint']:raise e.Problem('La exención autorizada ha caducado o ya no es válida. Vuelve a prepararla y a validar.')
    set_state(c,i,'APPLYING',validation)
    if exempt:
        policy.advance(db,exempt,'SENDING');audit(c['id'],'policy.exemption.sending',i+' '+exempt['id'])
    try:
        with control.exemption(exempt):result=e.apply_remote(c,rec['plan'],**({'exemption':fields} if exempt else {}))
        policy.advance(db,exempt,'SENT')
    except Exception:
        policy.advance(db,exempt,'UNCERTAIN')
        set_state(c,i,'REVIEW_REQUIRED',{'message':'No se confirmó la ejecución. Comprueba el inventario antes de volver a crear una campaña.'})
        raise
    set_state(c,i,'CREATED_PAUSED',result)
    return verify_campaign(c,get_plan(c,i))

def verify_campaign(c,rec):
    """Read the created campaign again and record what Google holds. Never writes to Ads."""
    check_record_account(c,rec,require=True)
    if rec['status'] not in cv.VERIFIABLE:raise e.Problem('Solo se comprueban campañas ya enviadas a Google Ads.')
    result=dict(rec.get('result') or {});result={'mutation':result} if 'mutateOperationResponses' in result else result
    try:target=cv.created(c,rec['plan'],result)
    except e.Problem as ex:target=None;result['verification_error']=str(ex)[:300]
    else:result.pop('verification_error',None)
    if not target:
        if 'verification_error' not in result:result['verification_error']='No se encuentra en Google Ads una única campaña con este nombre. No la vuelvas a crear sin revisar la cuenta.'
        state=rec['status'] if rec['status']=='CREATED_PAUSED' and 'mutation' in result else 'REVIEW_REQUIRED'
    else:
        found=cv.verify(c,rec['plan'],target);result['verification']=found
        state=found['state']
        # Activated later through its own approval: that is a fact, not a mismatch of this draft.
        if found['different']==['Estado'] and found['campaign_status']=='ENABLED' and rec['status']=='VERIFIED_PAUSED':state='VERIFIED_PAUSED'
    set_state(c,rec['id'],state,result)
    return get_plan(c,rec['id'])

@control.scoped(lambda:db(),write=True)
def execute_validated_record(c,kind,rec,*,budget_fingerprint=None,delegated=False,reviewed_fingerprint=None):
    """Single execution gate; caller holds mutation_lock.

    Human approval and one-shot delegation are resolved by the service, never
    by a field generated by the model. Low-level executors revalidate remotely.
    """
    check_record_account(c,rec,require=True)
    if e.env('ALLOW_ADS_WRITE').lower()!='true':raise e.Problem('Escritura desactivada.')
    if rec['status']!='VALIDATED':raise e.Problem('Validación requerida.')
    if kind=='plans':return apply_campaign(c,rec)
    if kind!='work' or rec.get('kind')!='optimization':raise e.Problem('Tipo no ejecutable.')
    diffs=(rec.get('result') or {}).get('diff',[])
    if any(experiments.blocked(db,c,d.get('campaign_id')) for d in diffs):
        raise e.Problem('Campaña protegida por experimento local. Revisa y libera el protocolo si corresponde.')
    actions={a['type'] for a in rec['payload']['actions']}
    restricted=bool(actions & {'enable_campaign','change_bidding'})
    if restricted and not delegated:raise e.Problem('Activación y puja requieren delegación y preflight.')
    increase='increase_budget' in actions
    if increase and (delegated or not budget_fingerprint or budget_fingerprint!=rec['result'].get('fingerprint')):
        raise e.Problem('Aumento de presupuesto exige consentimiento específico sobre el diff.')
    reviewed=bool(actions & sa.DIFF_REQUIRED)
    if reviewed and (delegated or not reviewed_fingerprint or reviewed_fingerprint!=rec['result'].get('fingerprint')):
        raise e.Problem('Esta acción Search exige aprobación individual posterior al diff vigente.')
    return apply_work(c,rec,budget_consent=increase,reviewed_diff=reviewed)

@control.scoped(lambda:db(),write=True)
def approve_saved(c,kind,rec,confirm,fingerprint):
    if rec['status']!='VALIDATED':raise e.Problem('Validación requerida.')
    if kind=='plans':
        if confirm!=rec['plan']['name']:raise e.Problem('Confirmación exacta requerida.')
        granted=(rec.get('result') or {}).get('exemption')
        if granted and fingerprint!=granted['fingerprint']:raise e.Problem('Este borrador incluye una solicitud de exención: confirma su huella exacta en la tarjeta.')
        return execute_validated_record(c,kind,rec)
    if kind!='work' or rec.get('kind')!='optimization':raise e.Problem('Tipo no ejecutable.')
    actions={a['type'] for a in rec['payload']['actions']}
    increase='increase_budget' in actions
    required=('AUTORIZO AUMENTO ' if increase else '')+rec['payload']['title']
    if confirm!=required:raise e.Problem('Confirmación exacta requerida.')
    if not fingerprint or fingerprint!=(rec.get('result') or {}).get('fingerprint'):raise e.Problem('Confirma la versión exacta del diff validado.')
    if e.env('ALLOW_ADS_WRITE').lower()!='true':raise e.Problem('Escritura desactivada.')
    if actions & {'enable_campaign','change_bidding'}:return apply_delegated(c,rec,expected_fingerprint=fingerprint)
    if increase:audit(c['id'],'budget.consent',rec['id']+' '+fingerprint)
    return execute_validated_record(c,kind,rec,budget_fingerprint=fingerprint if increase else None,reviewed_fingerprint=fingerprint)

@control.scoped(lambda:db(),write=True)
def validate_apply(c,kind,rec,*,explicit=False):
    # This route is authorized by the operator's UI gesture, never by model text.
    if e.env('ALLOW_ADS_WRITE').lower()!='true':raise e.Problem('Escritura desactivada.')
    if kind=='work':
        types={a['type'] for a in rec['payload']['actions']}
        if types & sa.DIFF_REQUIRED:raise e.Problem('Valida primero y confirma el diff Search específico.')
        if 'increase_budget' in types:raise e.Problem('Aumento de presupuesto: valida primero y consiente el diff específico.')
        if types & {'enable_campaign','change_bidding'}:
            if not explicit:raise e.Problem('Activación y puja requieren delegación específica.')
            # Caller already holds the process/file lock; use the same preflight as delegated execution.
            return apply_delegated(c,rec)
    if kind=='plans' and ((rec.get('result') or {}).get('exemption') or policy.authorized(db,c,rec)[0]):raise e.Problem('Borrador con solicitud de exención: valida primero y confirma en su tarjeta.')
    # A prior valid diff is the version approved by the operator. Execution
    # still re-reads, revalidates and compares it; refreshing it here would
    # both duplicate calls and silently replace an already approved diff.
    if rec['status']=='DRAFT':rec=validate_saved(c,kind,rec)
    audit(c['id'],'chat.validate_apply',rec['id'])
    return execute_validated_record(c,kind,rec)

@control.scoped(lambda:db())
def execute_chat_drafts(c,result):
    outcomes=[]
    for kind,key in (('work','changes'),('plans','plans')):
        for i in result.get(key,[]):
            if any(x['id']==i for x in result.get('autonomous',[])):continue
            with mutation_lock():
                c=e.client(c['id'])
                rec=get_work(c,i) if kind=='work' else get_plan(c,i)
                if rec['status'] not in ('DRAFT','VALIDATED'):continue
                try:
                    if kind=='plans' and any(x.get('origin')!='ESTUDIO' or x.get('against') for x in (rec['plan'].get('evidence') or {}).get('keywords',[])):
                        raise e.Problem('Hipótesis fuera de la selección SEM. Revisa y confirma personalmente en la tarjeta.')
                    if kind=='work' and any(a['type']=='increase_budget' for a in rec['payload']['actions']):
                        done=validate_saved(c,kind,rec) if rec['status']=='DRAFT' else rec
                        outcomes.append({'id':i,'status':done['status'],'message':'Aumento validado, pendiente de consentimiento humano sobre el diff. No aplicado.'})
                        continue
                    if kind=='work' and any(a['type'] in sa.DIFF_REQUIRED for a in rec['payload']['actions']):
                        done=validate_saved(c,kind,rec) if rec['status']=='DRAFT' else rec
                        outcomes.append({'id':i,'status':done['status'],'message':'Diff Search validado; requiere confirmación individual. No aplicado.'})
                        continue
                    done=validate_apply(c,kind,rec)
                    found=(done.get('result') or {}).get('verification') if kind=='plans' else None
                    outcomes.append({'id':i,'status':done['status'],**({'message':'. '.join(cv.describe(found))} if found else {})})
                except e.Problem as ex:
                    current=get_work(c,i) if kind=='work' else get_plan(c,i)
                    outcomes.append({'id':i,'status':current['status'],'message':str(ex)[:1000]})
    return outcomes

@control.scoped(lambda:db(),write=True)
def apply_delegated(c,rec,*,expected_fingerprint=None):
    check_record_account(c,rec,require=True)
    i=rec['id'];acts=rec['payload'].get('actions',[])
    if rec['status'] not in ('DRAFT','VALIDATED') or rec['kind']!='optimization' or len(acts)!=1:raise e.Problem('Estado no delegable.')
    a=acts[0]
    if experiments.blocked(db,c,a['target'].rsplit('/',1)[-1]):raise e.Problem('Campaña protegida por experimento local.')
    if a['type'] not in ('enable_campaign','change_bidding'):raise e.Problem('Acción no delegable.')
    if e.env('ALLOW_ADS_WRITE').lower()!='true':raise e.Problem('Escritura desactivada.')
    with closing(db()) as d,d:
        grant=d.execute("SELECT * FROM auto_grants WHERE client=? AND customer=? AND target=? AND action=? AND status='ACTIVE' AND expires>? ORDER BY expires DESC,rowid DESC LIMIT 1",(c['id'],e.customer(c),a['target'],a['type'],now())).fetchone()
        recent=d.execute("SELECT 1 FROM audit WHERE client=? AND detail=? AND action='bidding.attempt' AND created>? LIMIT 1",(c['id'],a['target'],(datetime.now(timezone.utc)-timedelta(days=14)).isoformat())).fetchone()
    if not grant:raise e.Problem('Falta delegación específica para esta campaña y acción.')
    if a['type']=='change_bidding' and recent:raise e.Problem('Enfriamiento local de 14 días desde la última puja.')
    # Reuse only the saved diff, never its inventory. The execution gate
    # recaptures and revalidates it against the current remote state.
    validation=o.validate(c,rec['payload']) if rec['status']=='DRAFT' else rec['result']
    if expected_fingerprint is not None and validation['fingerprint']!=expected_fingerprint:
        work_state(c,i,'DRAFT',{'validation_error':'Estado remoto cambió; valida y confirma de nuevo.'})
        raise e.Problem('Diff modificado; valida de nuevo.')
    evidence=o.autonomous_preflight(c,rec['payload'],dict(grant),o.inventory(c,rec['payload'],preflight=True))
    work_state(c,i,'VALIDATED',{**validation,'delegation':grant['id'],'preflight':evidence})
    with closing(db()) as d,d:
        d.execute("BEGIN IMMEDIATE")
        control.check_on(d)
        claimed=d.execute("UPDATE auto_grants SET status='USED',used=? WHERE id=? AND status='ACTIVE' AND expires>?",(now(),grant['id'],now())).rowcount
    if claimed!=1:raise e.Problem('Delegación caducada o ya utilizada.')
    audit(c['id'],'autonomy.apply',f"{i} · {grant['id']} · {a['type']}")
    return execute_validated_record(c,'work',get_work(c,i),delegated=True)

@control.scoped(lambda:db())
def auto_apply(c,ids,*,authorization_check=None,scheduled=False):
    results=[]
    for i in ids:
        with mutation_lock():
            c=e.client(c['id']);rec=get_work(c,i)
            if authorization_check and not authorization_check(c):break
            acts=rec['payload'].get('actions',[])
            if rec['status'] not in ('DRAFT','VALIDATED') or rec['kind']!='optimization' or len(acts)!=1 or acts[0]['type'] not in ('enable_campaign','change_bidding'):continue
            if e.env('ALLOW_ADS_WRITE').lower()!='true':continue
            try:
                if scheduled or authorization_check:
                    blocked=learning.scheduled_block(db,c,acts[0]['target'].rsplit('/',1)[-1])
                    if blocked:raise e.Problem(blocked['message']+' Referencia: '+blocked['id'])
                done=apply_delegated(c,rec);results.append({'id':i,'status':done['status']})
            except Exception as ex:
                if isinstance(ex,e.Problem) and str(ex).startswith('Falta delegación específica'):continue
                audit(c['id'],'autonomy.blocked',f'{i}: {str(ex)[:500]}')
                results.append({'id':i,'status':get_work(c,i)['status'],'message':str(ex)[:500]})
    return results

def validate_from_chat(c,kind,ident):
    with mutation_lock():
        account=turns.customer(c)
        c=e.client(c['id'])
        if turns.customer(c)!=account:raise e.Problem('Cuenta cambiada.')
        return validate_saved(c,kind,get_work(c,ident) if kind=='work' else get_plan(c,ident))

def invalidate_measurement(c):
    # Caller holds mutation lock; never inherit certification following a possible remote write.
    allc=e.clients()
    for item in allc:
        if item['id']==c['id']:item.update(verified_measurement=False,measurement_binding='')
    tmp=ROOT/'clients.local.tmp';tmp.write_text(json.dumps(allc,ensure_ascii=False,indent=2),encoding='utf-8');os.chmod(tmp,0o600);tmp.replace(ROOT/'clients.local.json')
    audit(c['id'],'measurement.invalidate','Cambio de medición; verificar de nuevo.')

def stage_measurement(c,kind,value):
    expected=mc.scope(c)
    with mutation_lock():
        fresh=e.client(c['id'])
        if mc.scope(fresh)!=expected:raise e.Problem('Configuración de medición cambió durante la petición.')
        r=mc.stage(db,fresh,kind,value)
        audit(c['id'],'measurement.propose',r['id'])
        return r

def stage_memory(c,entry,*,turn_id=None):
    operator=turn_id is None
    with mutation_lock():
        fresh=e.client(c['id'])
        if sm.scope(fresh)!=sm.scope(c):raise e.Problem('Cuenta cambiada.')
        status=providers.public_status()
        result=sm.prepare(db,fresh,entry,assistant=not operator,origin={'turn_id':turn_id,'provider':status['provider'],'model':status['model']} if not operator else None)
        audit(c['id'],'memory.prepare',result['id'])
        return result

def stage_experiment(c,protocol):
    with mutation_lock():
        fresh=e.client(c['id'])
        if turns.customer(fresh)!=turns.customer(c):raise e.Problem('Cuenta cambiada.')
        r=experiments.prepare(db,fresh,protocol,assistant=True)
        audit(c['id'],'experiment.propose',r['id'])
        return r

@control.scoped(lambda:db())
def run_chat(c,message,*,execute_validated=False,apply_authorized=True,scheduled=False,authorization_check=None):
    """One persisted lifecycle for HTTP and scheduled CLI reviews; no mutation retries."""
    with chat_lock(c):
        account=turns.customer(c)
        c=e.client(c['id'])
        if turns.customer(c)!=account:raise e.Problem('La cuenta cambió antes de iniciar el chat.')
        message_id=add_chat(c,'user',message)
        turn_id=turns.start(db,c,message_id)
        result={};references=[];assistant_id=None;stage='model'
        try:
            history=get_chat(c)
            if scheduled and apply_authorized:history=evidence_policy.isolate_history(db,c,history)
            result=ai.chat(c,history,save_plan,save_changes,lambda c,d:save_work(c,'diagnosis',d,'COMPLETE'),validate_draft=validate_from_chat,prepare_measurement=None if scheduled else stage_measurement,prepare_memory=lambda c,entry:stage_memory(c,entry,turn_id=turn_id),prepare_experiment=None if scheduled else stage_experiment,revise=None if scheduled else revise_proposal,context_service=ContextService(db,c),record_tool=lambda tool,status,out:turns.event(db,c,turn_id,tool,status,out))
            stage='execution'
            if turns.customer(e.client(c['id']))!=account:raise e.Problem('Cuenta cambiada durante el turno; ninguna ejecución autorizada.')
            # Classify live and recovered text sources at the backend, not
            # according to any model-generated authority claim. Local exact
            # commands use only the operator request and freshly read inventory.
            review_sources=evidence_policy.review_sources(result.get('trace',[]))
            if result.get('completion')!='local':
                review_sources=sorted(set(review_sources+evidence_policy.history_sources(db,c,history)))
            document_turn=bool(review_sources)
            if document_turn:
                turns.event(db,c,turn_id,'evidence_gate','ok',{'review_required':True,'sources':review_sources})
            memory_turn=any(x.get('tool') in ('prepare_strategic_memory','prepare_experiment') for x in result.get('trace',[]))
            read_only_turn=ai.flow.preview_only(message) or ai.integrated.read_only(message) or result.get('read_only') is True
            write_permitted=control.permitted(db)
            eligible=write_permitted and not read_only_turn and not document_turn and not memory_turn and (result.get('completion')=='model' or (not scheduled and result.get('completion')=='local'))
            result['autonomous']=(auto_apply(c,result['changes'],authorization_check=authorization_check,scheduled=scheduled) if scheduled or authorization_check else auto_apply(c,result['changes'])) if apply_authorized and eligible else []
            if apply_authorized and execute_validated and eligible:
                result['autonomous']+=execute_chat_drafts(c,result)
            # Persist execution outcomes before formatting/rendering. A later error
            # must not erase evidence or trigger a repeated mutation.
            turns.event(db,c,turn_id,'execution_result','ok',{'autonomous':result['autonomous']})
            stage='presentation'
            turn_receipt.record_sem(db,c,turn_id,result.pop('preview_proof',None))
            if result['autonomous']:
                result['answer']+='\n\n**Estado devuelto por el motor local** (no generado por la IA):\n'+'\n'.join(
                    '- '+str(r.get('id',''))+' · '+answer_check.state(r.get('status','REVIEW_REQUIRED'))+
                    (' — '+sanitize(str(r['message'])) if r.get('message') else '') for r in result['autonomous'])
            if not write_permitted:
                result['answer']+='\n\nParada de emergencia activa o autorización invalidada durante el turno. No se han iniciado nuevas ejecuciones automáticas.'
            if document_turn and not read_only_turn:
                result['answer']+='\n\nEsta consulta ha utilizado evidencia que exige revisión humana (incluido texto externo o histórico). Los cambios preparados requieren revisión y aprobación individual; no se han ejecutado automáticamente.'
            if read_only_turn and not result.get('read_only'):
                result['answer']+='\n\nTu solicitud de solo lectura bloquea la ejecución automática de cualquier propuesta de este turno.'
            if memory_turn:
                result['answer']+='\n\nLa memoria o protocolo propuesto requiere confirmación manual. No se han ejecutado cambios Ads automáticamente en este turno.'
            if scheduled:result['answer']='[Revisión programada] '+result['answer']
            references=result.setdefault('references',[])
            for kind,key in (('plans','plans'),('work','changes'),('diagnosis','audits')):
                for ident in result.get(key,[]):
                    rec=get_plan(c,ident) if kind=='plans' else get_work(c,ident)
                    references.append({'id':ident,'kind':kind,'status':rec['status'],'created':rec['created'],'relation':'created'})
            for ident in result.get('memory_changes',[]):
                rec=sm.get(db,c,ident)
                references.append({'id':ident,'kind':'memory','status':rec['status'],'created':rec['created'],'relation':'created'})
            # Collapse repeated references to the same saved record; keep
            # metadata and relation=created when the turn saved it.
            unique={}
            for ref in references:
                key=(ref.get('kind'),ref.get('id'))
                if all(key):unique[key]={**unique.get(key,{}),**ref}
            references[:]=list(unique.values())
            for ref in references:
                if ref['kind'] in ('plans','campaign','optimization','work'):
                    try:record=ProposalService(db,c).get(ref['id'])
                    except e.Problem:continue
                    if ref['kind'] in ('plans','campaign'):turn_receipt.record_sem(db,c,turn_id,record['payload'].get('evidence'))
                    ref.update(revision=record['payload'].get('revision',1),status=record['status'])
            result['turn_id']=turn_id
            assistant_id=add_chat(c,'assistant',result['answer'])
            result['usage']=ai_usage.summary(result.get('model_info',[]))
            if result.get('model_info'):
                model_info=result['model_info']
                turns.event(db,c,turn_id,'provider_usage','ok',{'usage':ai_usage.trace_summary(result['usage']),'routing':result.get('routing'),
                            'tools_offered_per_call':[m.get('tools_offered') for m in model_info]})
            turns.event(db,c,turn_id,'turn_result','ok',{'references':references,'autonomous':result['autonomous'],'model_info':result.get('model_info',[])})
            turns.finish(db,c,turn_id,result.get('completion','model').upper(),references,assistant_id)
            result['receipt']=turn_receipt.export(turns.get(db,c,turn_id))
            audit(c['id'],'ai.chat',json.dumps({'turn_id':turn_id,'tools':[x['tool']+':'+x['status'] for x in result['trace']],'attempts':len(result.get('model_info',[]))},ensure_ascii=False))
            return result
        except Exception:
            # Best effort if SQLite itself failed. Do not mask the original error,
            # log raw exception text or retry the model/executor.
            try:turns.event(db,c,turn_id,'turn_error','error',{'stage':stage,'references':references,'autonomous':result.get('autonomous',[])})
            except Exception:pass
            try:turns.finish(db,c,turn_id,'ERROR',references,assistant_id)
            except Exception:pass
            raise

class Server(ThreadingHTTPServer):
    # The default backlog (5) makes Windows refuse connections with a few tabs open.
    request_queue_size=128

class Handler(BaseHTTPRequestHandler):
    def log_message(self,fmt,*args):pass
    def send(self,data,status=200,content_type='application/json; charset=utf-8'):
        b=data if isinstance(data,bytes) else json.dumps(data,ensure_ascii=False).encode()
        self.send_response(status);self.send_header('Content-Type',content_type);self.send_header('Content-Length',str(len(b)));self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff');self.send_header('X-Frame-Options','DENY');self.send_header('Referrer-Policy','no-referrer'); self.send_header('Content-Security-Policy',"default-src 'self'; style-src 'self'; script-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'");self.end_headers();self.wfile.write(b)
    def guard(self,post=False):
        if self.headers.get('Host') not in HOSTS:raise e.Problem('Host no permitido.')
        if post and (self.headers.get('Origin') not in ORIGINS or not secrets.compare_digest(self.headers.get('X-Local-Token',''),SESSION)):raise e.Problem('Solo se aceptan operaciones desde el panel local.')
    def do_GET(self):
        try:
            self.guard();u=urlsplit(self.path);q=parse_qs(u.query)
            if u.path in ('/','/style.css','/app.js','/presentation.js','/tasks.js','/research.js','/policy.js'):
                file={'/':'index.html','/style.css':'style.css','/app.js':'app.js','/presentation.js':'presentation.js','/tasks.js':'tasks.js','/research.js':'research.js','/policy.js':'policy.js'}[u.path]
                typ='text/html' if file=='index.html' else 'text/css' if file=='style.css' else 'text/javascript'
                return self.send((ROOT/'static'/file).read_bytes(),content_type=typ+'; charset=utf-8')
            if u.path=='/api/runtime':return self.send(control.status(db))
            if u.path=='/api/bootstrap':
                cs=e.clients();provider=providers.public_status()
                return self.send({'clients':[dict(public_client(c),configured=bool(e.env(c['id'].upper()+'_ADS_CUSTOMER_ID'))) for c in cs], 'token':SESSION,'ai':provider['configured'],'model':provider['model'],'ai_provider':provider,'google':all(e.env(k) for k in ('GOOGLE_CLIENT_ID','GOOGLE_CLIENT_SECRET','GOOGLE_REFRESH_TOKEN')),'write':e.env('ALLOW_ADS_WRITE').lower()=='true','limits':{'research_chars':e.RESEARCH_MAX_CHARS},'runtime':control.status(db)})
            c=e.client(q.get('client',[''])[0])
            if u.path=='/api/proposals':
                args={k:v[0] for k,v in q.items() if k!='client'}
                for key in ('cursor','offset','limit'):
                    if key in args:
                        try:args[key]=int(args[key])
                        except ValueError:raise e.Problem('Paginación inválida.') from None
                if 'include_legacy' in args:
                    if args['include_legacy'] not in ('true','false'):raise e.Problem('Filtro histórico inválido.')
                    args['include_legacy']=args['include_legacy']=='true'
                return self.send(ProposalService(db,c).list(args))
            if u.path=='/api/policy':
                ident=q.get('id',[''])[0];kind=q.get('kind',['plans'])[0]
                if kind not in ('plans','work'):raise e.Problem('Tipo de propuesta inválido.')
                return self.send(policy.review(db,c,kind,get_plan(c,ident) if kind=='plans' else get_work(c,ident)))
            if u.path=='/api/proposals/get':
                return self.send(ProposalService(db,c).get(q.get('id',[''])[0],q.get('kind',[''])[0]))
            if u.path=='/api/experiments':return self.send({'items':experiments.list_items(db,c)})
            if u.path=='/api/experiments/get':return self.send(experiments.get(db,c,q.get('id',[''])[0]))
            if u.path=='/api/knowledge':return self.send({'items':knowledge.list_items(db)})
            if u.path=='/api/business/source':return self.send({'configured':sources.configured(c)})
            if u.path=='/api/cro':
                return self.send({**cro.summary(db,c),'config':cro.config(db,c),'history':cro.history(db,c),'services':c.get('services',[])})
            if u.path=='/api/cro/get':return self.send(cro.get(db,c,q.get('id',[''])[0]))
            if u.path=='/api/seo/monitor':
                info=seo_monitor.summary(db,c)
                return self.send({**info,'terms':seo_monitor.vocabulary(db,c) if info['configured'] else [],'history':seo_monitor.history(db,c)})
            if u.path=='/api/seo/monitor/get':return self.send(seo_monitor.get(db,c,q.get('id',[''])[0]))
            if u.path=='/api/business':return self.send({'summary':business.summary(db,c),'days':business.daily(db,c),'comparisons':[business.compact(r) for r in business.comparisons(db,c)]})
            if u.path=='/api/business/get':return self.send(business.get(db,c,q.get('id',[''])[0]))
            if u.path=='/api/business/versions':return self.send({'items':business.versions(db,c,q.get('day',[''])[0])})
            if u.path=='/api/learning':return self.send(learning.summary(db,c))
            if u.path=='/api/learning/history':return self.send({'items':[learning._summary(r,'scans') for r in learning.list_items(db,c,'scans',10)]})
            if u.path=='/api/learning/get':return self.send(learning.get(db,c,q.get('kind',[''])[0],q.get('id',[''])[0]))
            if u.path=='/api/memory':return self.send({'items':sm.list_items(db,c),'brief':sm.brief(db,c)})
            if u.path=='/api/memory/get':return self.send(sm.get(db,c,q.get('id',[''])[0]))
            if u.path=='/api/memory/export':return self.send(sm.export(db,c))
            if u.path=='/api/documents':return self.send({'items':docs.list_docs(db,c)})
            if u.path=='/api/documents/get':
                try:offset=int(q.get('offset',['0'])[0])
                except ValueError:raise e.Problem('Posición inválida.') from None
                return self.send(docs.get(db,c,q.get('id',[''])[0],offset))
            if u.path=='/api/research/archive':return self.send({'items':research_archive.list_artifacts(db,c),'dataset':research_archive.dataset(db,c,ROOT)})
            if u.path in ('/api/research/archive/section','/api/research/archive/original','/api/research/archive/conflicts','/api/research/archive/search'):
                ident=q.get('id',[''])[0]
                try:version=int(q['version'][0]) if 'version' in q else None;offset=int(q.get('offset',['0'])[0])
                except ValueError:raise e.Problem('Posición inválida.') from None
                if u.path.endswith('/conflicts'):return self.send(research_archive.conflicts(db,c,ident,limit=100))
                if u.path.endswith('/section'):return self.send(research_archive.section(db,c,ident,version,q.get('pointer',[''])[0],offset))
                if u.path.endswith('/original'):
                    name,raw=research_archive.original(db,c,ident,version)
                    return self.send({'filename':name,'data':base64.b64encode(raw).decode()})
                if not 0<=offset<=research_archive.MAX_ENTITIES*research_archive.MAX_VERSIONS or len(q.get('q',[''])[0])>200 or q.get('kind',['keyword'])[0] not in research_archive.KINDS:raise e.Problem('Búsqueda inválida.')
                return self.send(research_archive.search(db,c,{'query':q.get('q',[''])[0],'versions':'all' if q.get('all',[''])[0]=='1' else 'latest','offset':offset,'limit':20,
                                                               **({'artifact_id':ident} if ident else {}),**({'kind':q['kind'][0]} if 'kind' in q else {}),**({'phase':q['phase'][0][:200]} if 'phase' in q else {})}))
            if u.path=='/api/context':return self.send(ContextService(db,c).summary())
            if u.path=='/api/context/legacy':
                try:cursor=int(q.get('cursor',['0'])[0])
                except ValueError:raise e.Problem('Cursor inválido.') from None
                return self.send(legacy.list_unassigned(db,c,cursor))
            if u.path=='/api/chat/jobs':return self.send(jobs.get(db,c,q.get('id',[None])[0]))
            if u.path=='/api/chat/turn':return self.send(turns.get(db,c,q.get('id',[''])[0]))
            if u.path=='/api/plans':return self.send(list_plans(c))
            if u.path=='/api/work':
                with closing(db()) as d,d:rows=[work_row(r) for r in d.execute('SELECT * FROM work_items WHERE client=? ORDER BY created DESC,rowid DESC',(c['id'],)) if not json.loads(r['payload']).get('_context_customer') or json.loads(r['payload'])['_context_customer']==turns.customer(c)][:50]
                return self.send(rows)
            if u.path=='/api/chat/history':return self.send(turn_receipt.history(db,c))
            if u.path=='/api/chat/task':return self.send(tasks.public(tasks.latest(db,c)))
            if u.path=='/api/measurement/changes':return self.send({'items':mc.list_changes(db,c),'ga4_write':e.env('ALLOW_MEASUREMENT_WRITE').lower()=='true' and control.permitted(db),'gtm_create_version':e.env('ALLOW_GTM_CREATE_VERSION').lower()=='true' and control.permitted(db),'gtm_publish':e.env('ALLOW_GTM_PUBLISH').lower()=='true' and control.permitted(db),'ads_write':e.env('ALLOW_ADS_WRITE').lower()=='true' and control.permitted(db),'ads_conversion_write':e.env('ALLOW_ADS_CONVERSION_WRITE').lower()=='true' and control.permitted(db)})
            if u.path=='/api/measurement/onboarding':
                try:onb_days=int(q.get('days',['30'])[0] or '30')
                except ValueError:raise e.Problem('Periodo inválido.') from None
                if not 1<=onb_days<=180:raise e.Problem('Periodo fuera de rango (1-180 días).')
                onb_event=str(q.get('event',['form_submit'])[0] or 'form_submit').strip()
                onb_signal=str(q.get('signal_event',['lead_form_success'])[0] or 'lead_form_success').strip()
                for value in (onb_event,onb_signal):
                    if not re.fullmatch(r'[a-z][a-z0-9_]{1,40}',value):raise e.Problem('Nombre de evento inválido.')
                return self.send(onboarding.onboarding(c,onb_days,event=onb_event,signal_event=onb_signal,
                                                       workspace_id=q.get('workspace_id',[None])[0],db=db))
            if u.path=='/api/measurement/ads/conversions':
                try:days=int(q.get('days',['30'])[0] or '30')
                except ValueError:raise e.Problem('Periodo inválido.') from None
                if not 1<=days<=90:raise e.Problem('Periodo fuera de rango (1-90 días).')
                return self.send(ads_conversions.inventory(c,days))
            if u.path=='/api/measurement/plan/runs':return self.send({'items':provision.runs(db,c)})
            if u.path=='/api/measurement/pilots':return self.send({'items':pilot.list_pilots(db,c,q.get('plan_id',[''])[0])})
            if u.path=='/api/measurement/plans':return self.send({'catalog':mp.catalog(),'items':mp.list_plans(db,c)})
            if u.path=='/api/measurement/plan':return self.send(mp.get(db,c,q.get('id',[''])[0]))
            if u.path=='/api/measurement/workspace/writes':return self.send({'items':mw.list_writes(db,c)})
            if u.path=='/api/measurement/inventory':
                return self.send(mi.inventory(c,int(q.get('days',['30'])[0] or '30'),
                    drafts=mc.list_changes(db,c), configured_event=cro.config(db,c).get('lead_event')))
            if u.path=='/api/measurement/ga4/audit':
                try:days=int(q.get('days',['30'])[0] or '30')
                except ValueError:raise e.Problem('Periodo inválido.') from None
                if not 1<=days<=180:raise e.Problem('Periodo fuera de rango (1-180 días).')
                event=str(q.get('lead_event',['form_submit'])[0] or 'form_submit').strip()
                if not re.fullmatch(r'[a-z][a-z0-9_]{1,40}',event):raise e.Problem('Nombre de evento inválido.')
                return self.send(ga4_audit.audit(c,days,lead_event=event))
            if u.path=='/api/measurement/gtm/workspace':return self.send(mi.gtm_workspace_contents(c,q.get('workspace_id',[''])[0]))
            if u.path=='/api/measurement/workspace/authorization':return self.send(mw.authorization(c))
            if u.path=='/api/measurement/candidate':return self.send(mc.ga4_candidate(c,q.get('event',[''])[0]))
            if u.path=='/api/reviews':return self.send(scheduler.config(db,c))
            if u.path=='/api/health':return self.send(measurement_api.health(c))
            if u.path=='/api/profile':return self.send(o.profile(c))
            if u.path=='/api/autonomy':return self.send(grants(c))
            if u.path=='/api/audit':
                with closing(db()) as d,d:rows=[dict(r) for r in d.execute('SELECT action,detail,created FROM audit WHERE client=? ORDER BY id DESC LIMIT 100',(c['id'],))]
                return self.send(rows)
            return self.send({'error':'Ruta no encontrada'},404)
        except e.Problem as ex:self.send({'error':str(ex)},400)
        except Exception:self.send({'error':'Error local inesperado.'},500)
    @control.scoped(lambda:db())
    def do_POST(self):
        try:
            self.guard(True)
            path=urlsplit(self.path).path
            n=int(self.headers.get('Content-Length','0'))
            if not 0<n<=BODY_LIMITS.get(path,500000):raise e.Problem('Petición demasiado grande o vacía.')
            body=json.loads(self.rfile.read(n))
            if path=='/api/runtime/stop':return self.send(control.transition(db,freeze=True))
            if path=='/api/runtime/rearm':return self.send(control.transition(db,freeze=False,epoch=body.get('epoch'),confirm=body.get('confirm')))
            c=e.client(body.get('client'))
            if path=='/api/report':return self.send({'rows':e.report(c,body.get('kind','campaigns'),body.get('days',30))})
            if path.startswith('/api/experiments/'):
                with mutation_lock():
                    fresh=e.client(c['id'])
                    if turns.customer(fresh)!=turns.customer(c):raise e.Problem('Cuenta cambiada.')
                    if path=='/api/experiments/prepare':r=experiments.prepare(db,fresh,body)
                    elif path=='/api/experiments/register':r=experiments.register(db,fresh,body.get('id'),body.get('confirm'))
                    elif path=='/api/experiments/bind':r=experiments.bind(db,fresh,body.get('id'),body.get('native_id'),body.get('confirm'))
                    elif path=='/api/experiments/capture':r=experiments.capture(db,fresh,body.get('id'))
                    elif path=='/api/experiments/archive':r=experiments.archive(db,fresh,body.get('id'),body.get('confirm'))
                    else:raise e.Problem('Ruta de experimento no autorizada.')
                    audit(c['id'],'experiment.'+path.rsplit('/',1)[-1],r['id'])
                    return self.send(r)
            if path=='/api/knowledge/check':return self.send(knowledge.check(db,body.get('id')))
            if path=='/api/knowledge/approve':
                with mutation_lock():
                    r=knowledge.approve(db,body.get('id'),body.get('digest'),body.get('summary'),body.get('reviewed'))
                    audit(c['id'],'knowledge.approve',r['id']+' v'+str(r['approved']['version']))
                    return self.send(r)
            if path in ('/api/business/source/preview','/api/business/source/commit'):
                with mutation_lock():
                    fresh=e.client(c['id'])
                    if turns.customer(fresh)!=turns.customer(c):raise e.Problem('Cuenta cambiada.')
                    envelope=sources.supabase(fresh,body.get('start'),body.get('end'),body.get('timezone'))
                    if path.endswith('/preview'):return self.send(sources.preview(db,fresh,envelope))
                    r=sources.commit(db,fresh,envelope,body.get('fingerprint'),body.get('reviewed'))
                    audit(c['id'],'business.source.commit',str(r['counts']))
                    return self.send(r)
            if path=='/api/cro/config':
                with mutation_lock():
                    c=e.client(c['id'])
                    return self.send(cro.configure(db,c,{k:v for k,v in body.items() if k!='client'}))
            if path=='/api/cro/scan':return self.send(cro.scan(db,c,body.get('days',28),audit_pages=body.get('audit_pages',False)))
            if path=='/api/seo/monitor/scan':return self.send(seo_monitor.scan(db,c,body.get('days',28)))
            if path=='/api/seo/monitor/keywords':
                with mutation_lock():
                    c=e.client(c['id'])
                    return self.send(seo_monitor.configure(db,c,body.get('terms'),body.get('reviewed')))
            if path=='/api/business/preview':return self.send(business.preview(db,c,{k:v for k,v in body.items() if k!='client'}))
            if path=='/api/business/commit':
                with mutation_lock():
                    c=e.client(c['id'])
                    return self.send(business.commit(db,c,{k:v for k,v in body.items() if k!='client'}))
            if path=='/api/business/reconcile':return self.send(business.reconcile(db,c,body.get('scan_id')))
            if path=='/api/learning/scan':return self.send(learning.scan(db,c,body.get('days',14)))
            if path=='/api/learning/review':
                with mutation_lock():
                    c=e.client(c['id'])
                    return self.send(learning.review_uncertain(db,c,body.get('id'),body.get('confirm'),body.get('reviewed'),body.get('note')))
            if path=='/api/learning/draft':
                with mutation_lock():
                    c=e.client(c['id'])
                    return self.send(learning.prepare_observation(db,c,body.get('id')))
            if path=='/api/memory/prepare':return self.send(stage_memory(c,{k:v for k,v in body.items() if k!='client'}))
            if path=='/api/memory/transition':
                with mutation_lock():
                    result=sm.transition(db,e.client(c['id']),body.get('id'),body.get('action'),body.get('confirm'),body.get('reviewed'))
                    audit(c['id'],'memory.transition',result['id']+' '+result['status'])
                    return self.send(result)
            if path=='/api/documents/extract':return self.send(document_extract.extract(body))
            if path=='/api/documents/add':
                with mutation_lock():
                    fresh=e.client(c['id'])
                    if docs.scope(fresh)!=docs.scope(c):raise e.Problem('La cuenta ha cambiado.')
                    result=docs.add(db,fresh,body)
                    audit(c['id'],'documents.add',result['id'])
                return self.send(result)
            if path=='/api/documents/share':
                with mutation_lock():
                    result=docs.share(db,e.client(c['id']),body.get('id'),body.get('shared'),body.get('reviewed'))
                    audit(c['id'],'documents.share',result['id']+' '+str(result['shared']))
                return self.send(result)
            if path=='/api/context/query':return self.send(ContextService(db,c).query(body.get('tool'),body.get('arguments',{})))
            if path=='/api/context/attribute':
                with mutation_lock():
                    result=legacy.attribute(db,e.client(c['id']),body)
                return self.send(result)
            if path in ('/api/chat','/api/chat/jobs'):
                message=body.get('message')
                if message is None:
                    supplied=body.get('messages') or []
                    message=supplied[-1].get('content') if supplied else None
                if not isinstance(message,str) or not 1<=len(message.strip())<=10000:raise e.Problem('Mensaje inválido.')
                if path=='/api/chat/jobs':
                    epoch=control.current_epoch()
                    def run_queued(*args,**kwargs):
                        with control.operation(db,epoch=epoch):return run_chat(*args,**kwargs)
                    return self.send(jobs.submit(db,c,message,body.get('execute_validated') is True,run_queued),202)
                return self.send(run_chat(c,message,execute_validated=body.get('execute_validated') is True))
            if path=='/api/chat/clear':
                # SQLite may reuse message rowids after DELETE. Keep audit turns,
                # but detach message links so a new conversation cannot inherit them.
                if jobs.get(db,c):raise e.Problem('Espera al trabajo en curso antes de limpiar la conversación.')
                with chat_lock(c):
                    turns.ensure(db)
                    with closing(db()) as d,d:
                        d.execute('BEGIN IMMEDIATE')
                        account=turns.customer(c)
                        d.execute('''DELETE FROM chat_messages WHERE client=? AND id IN (
                          SELECT user_message FROM chat_turns WHERE client=? AND customer=?
                          UNION SELECT assistant_message FROM chat_turns WHERE client=? AND customer=?)''',(c['id'],c['id'],account,c['id'],account))
                        d.execute('UPDATE chat_turns SET user_message=NULL,assistant_message=NULL WHERE client=? AND customer=?',(c['id'],account))
                return self.send({'ok':True})
            if path=='/api/health':return self.send(measurement_api.health(c,live=True))
            if path=='/api/measurement':return self.send(o.measurement_audit(c,body.get('days',30)))
            if path=='/api/measurement/versions':return self.send(mc.gtm_versions(c))
            if path=='/api/measurement/workspaces':return self.send(mc.gtm_workspaces(c))
            if path=='/api/measurement/prepare':return self.send(stage_measurement(c,body.get('kind'),body.get('value')))
            if path=='/api/measurement/approve':
                with mutation_lock():
                    control.require(db)
                    c=e.client(c['id'])
                    result=mc.approve(db,c,body.get('id'),body.get('fingerprint'),body.get('confirm'),body.get('reviewed'),invalidate_measurement)
                    audit(c['id'],'measurement.approval',result['id']+' '+result['status'])
                    return self.send(result)
            if path=='/api/measurement/organic':
                from altamira.measurement import measurement_organic as organic
                return self.send(organic.report(c,body.get('days',28)))
            if path in ('/api/measurement/pilot/start','/api/measurement/pilot/revalidate','/api/measurement/pilot/result'):
                with mutation_lock():
                    fresh=e.client(c['id'])
                    if path.endswith('/start'):
                        result=pilot.start(db,fresh,body.get('plan_id'),body.get('web_revision'),
                                           reviewed=body.get('reviewed'),confirm=body.get('confirm'))
                    elif path.endswith('/result'):
                        result=pilot.record_result(db,fresh,body.get('id'),body.get('web_revision'),
                                                   case_id=body.get('case_id'),verdict=body.get('verdict'),
                                                   artifact_sha256=body.get('artifact_sha256'),
                                                   reviewed=body.get('reviewed'),confirm=body.get('confirm'))
                    else:
                        result=pilot.revalidate(db,fresh,body.get('id'),body.get('web_revision'))
                    audit(c['id'],'measurement.pilot.'+path.rsplit('/',1)[-1],result['id']+' '+result['status'])
                    return self.send(result)
            if path=='/api/measurement/plan/progress':
                from altamira.measurement import measurement_progress as progress
                return self.send(progress.read(db,c,body.get('id'),body.get('days',30)))
            if path=='/api/measurement/infrastructure/audit':return self.send(mp.discover(c,body.get('days',30)))
            if path=='/api/measurement/plan':
                values=mp.selected_events(body.get('events'))
                evidence=mp.discover(c,body.get('days',30))
                with mutation_lock():
                    fresh=e.client(c['id'])
                    result=mp.save(db,fresh,values,evidence)
                    audit(c['id'],'measurement.plan',result['id'])
                    return self.send(result)
            if path=='/api/measurement/plan/gtm/diff':return self.send(provision.preview(db,c,body.get('id'),body.get('events')))
            if path=='/api/measurement/plan/gtm/create':
                with mutation_lock():
                    control.require(db)
                    fresh=e.client(c['id'])
                    result=provision.apply(db,fresh,body.get('id'),body.get('events'),fingerprint=body.get('fingerprint'),
                         confirm=body.get('confirm'),reviewed=body.get('reviewed'),
                         signals_reviewed=body.get('signals_reviewed'),consent_reviewed=body.get('consent_reviewed'))
                    audit(c['id'],'measurement.plan.gtm',result['id']+' '+result['status'])
                    return self.send(result)
            if path=='/api/measurement/plan/gtm/compile/inspect':return self.send(provision.inspect_compile(c))
            if path=='/api/measurement/plan/gtm/compile':
                with mutation_lock():
                    control.require(db)
                    result=provision.quick_preview(db,e.client(c['id']),fingerprint=body.get('fingerprint'),
                                      confirm=body.get('confirm'),reviewed=body.get('reviewed'))
                    audit(c['id'],'measurement.plan.compile',result['status'])
                    return self.send(result)
            if path=='/api/measurement/plan/event':
                spec=mp.event_spec(db,c,body.get('id'),body.get('event'))
                return self.send({'spec':spec,'draft':mw.draft(c,spec)})
            if path=='/api/measurement/workspace/draft':return self.send(mw.draft(c,{k:v for k,v in body.items() if k!='client'}))
            if path=='/api/measurement/workspace/inspection':return self.send(mw.inspection(c,body.get('workspace_id')))
            if path=='/api/measurement/workspace/create':
                with mutation_lock():
                    control.require(db)
                    fresh=e.client(c['id'])
                    result=mw.create(fresh,{k:v for k,v in body.items() if k in ('kind','workspace_id','tag_name','signal_event','ga4_event_name','event_name','trigger_name')},
                                     fingerprint=body.get('fingerprint'),confirm=body.get('confirm'),reviewed=body.get('reviewed'),db=db)
                    audit(c['id'],'measurement.workspace.create',result['status']+' '+result['workspace_id'])
                    return self.send(result)
            if path=='/api/measurement/workspace/version':
                with mutation_lock():
                    control.require(db)
                    result=mw.create_version(e.client(c['id']),body.get('workspace_id'),name=body.get('name'),
                                             fingerprint=body.get('fingerprint'),confirm=body.get('confirm'),reviewed=body.get('reviewed'),db=db)
                    audit(c['id'],'measurement.workspace.version',result['version_id'])
                    return self.send(result)
            if path=='/api/seo/inspect':return self.send(seo_intel.inspect(c,body.get('url')))
            if path=='/api/seo/advanced':return self.send(seo_intel.audit(c,body.get('days',28),index_limit=body.get('index_limit',3)))
            if path=='/api/sem/quality':return self.send(sem.quality(c))
            if path=='/api/sem/monitor':return self.send(sem.monitor(c,body.get('days',7)))
            if path=='/api/reviews/configure':
                with mutation_lock():return self.send(scheduler.configure(db,e.client(c['id']),body))
            if path=='/api/reviews/run':
                record=scheduler.claim(db,c,manual=True)
                if not record:raise e.Problem('Activa una revisión o espera a que termine la anterior.')
                threading.Thread(target=scheduler.run_claim,args=(db,record,run_chat,continuous_monitor,review_followup),daemon=True).start()
                return self.send({'id':record['id'],'status':'RUNNING'},202)
            if path=='/api/profile':return self.send(save_profile(c,body))
            if path=='/api/autonomy/grant':return self.send(issue_grant(c,body))
            if path=='/api/autonomy/revoke':return self.send(revoke_grant(c,body.get('id')))
            if path=='/api/diagnose':
                diagnosis=o.diagnosis(c,body.get('days',30))
                record=save_work(c,'diagnosis',diagnosis,'COMPLETE')
                if 'term_performance' in diagnosis.get('data',{}):
                    record['live_terms']=diagnosis['data']['term_performance']
                return self.send(record)
            if path=='/api/detail':return self.send({'rows':o.read(c,body.get('kind'),body.get('days',30))})
            if path=='/api/keyword-ideas':return self.send(o.kwideas(c,body.get('seeds')))
            if path=='/api/seo':return self.send({'rows':o.seo(c)})
            if path=='/api/ga4':return self.send(o.ga4(c,body.get('days',30)))
            if path=='/api/gsc':return self.send(o.gsc(c,body.get('days',30)))
            if path=='/api/research/import':
                # One gate for every import: the file is checked and archived first, and
                # only then does its reviewed version become the study in use.
                raw=body.get('csv',body.get('json'));original=body.get('original')
                if not isinstance(raw,str) or not raw.strip() or len(raw)>e.RESEARCH_MAX_CHARS:raise e.Problem('Estudio vacío o demasiado grande (máximo '+str(e.RESEARCH_MAX_CHARS//(1024*1024))+' MB de texto).')
                if type(body.get('append',False)) is not bool:raise e.Problem('Destino del estudio inválido.')
                try:content=raw.encode('utf-8') if original is None else base64.b64decode(original,validate=True)
                except (ValueError,TypeError):raise e.Problem('Archivo original no interpretable. No se ha importado nada.') from None
                args=(body.get('filename'),content);opts={'column_map':body.get('column_map')}
                if body.get('preview') is True:
                    seen,rows,withheld=research_archive.admit(db,c,*args,reviewed=True,**opts)
                    return self.send({'rows':len(rows),'recognized_keywords':sum(bool(r['keyword'].strip()) for r in rows),'columns':e.research_headers(raw),'identity':seen['summary']['identity'],'withheld_rows':withheld})
                with mutation_lock():
                    fresh=e.client(c['id'])
                    seen,rows,withheld=research_archive.admit(db,fresh,*args,reviewed=body.get('reviewed'),**opts)
                    # Checks the combined size before the archive or the table change.
                    active_study.merge(fresh,rows,active_study.UNLINKED,append=body.get('append') is True,root=ROOT)
                    kept=research_archive.store(db,fresh,seen,shared=False)
                    merged,origins=active_study.merge(fresh,rows,{**kept,'title':kept['title'],'obtained_at':seen['obtained']},append=body.get('append') is True,root=ROOT)
                    linked=active_study.save(fresh,merged,origins,ROOT)
                    if kept['created']:audit(c['id'],'research.archive',kept['artifact_id']+' v'+str(kept['version']))
                    audit(c['id'],'research.import',str(len(merged))+' filas · '+kept['artifact_id']+' v'+str(kept['version']))
                return self.send({'rows':len(merged),'recognized_keywords':sum(bool(r['keyword'].strip()) for r in merged),'withheld_rows':withheld,'format':'json' if seen['kind']=='json' else 'csv',
                                  'archive':{k:kept[k] for k in ('artifact_id','version','created')},'dataset':linked})
            if path=='/api/research/archive/preview':return self.send(research_archive.preview(db,c,body))
            if path=='/api/research/archive/commit':
                if body.get('study') not in (None,'append','replace'):raise e.Problem('Destino del estudio inválido.')
                with mutation_lock():
                    fresh=e.client(c['id'])
                    result=research_archive.commit(db,fresh,body)
                    if result['created']:audit(c['id'],'research.archive',result['artifact_id']+' v'+str(result['version']))
                    if body.get('study'):
                        try:
                            linked=research_archive.activate(db,fresh,result['artifact_id'],result['version'],append=body['study']=='append',root=ROOT)
                            result.update(study_rows=linked['rows'],withheld_rows=linked['withheld_rows'],dataset=linked)
                            audit(c['id'],'research.activate',result['artifact_id']+' v'+str(result['version'])+' · '+str(linked['rows'])+' filas')
                        except e.Problem as ex:result['study_error']=str(ex)[:500]
                return self.send(result)
            if path=='/api/research/archive/activate':
                if body.get('study') not in ('append','replace'):raise e.Problem('Destino del estudio inválido.')
                with mutation_lock():
                    result=research_archive.activate(db,e.client(c['id']),body.get('id'),body.get('version'),append=body['study']=='append',root=ROOT)
                    audit(c['id'],'research.activate',str(body['id'])+' v'+str(body['version'])+' · '+str(result['rows'])+' filas')
                return self.send(result)
            if path=='/api/research/archive/share':
                with mutation_lock():
                    result=research_archive.share(db,e.client(c['id']),body.get('id'),body.get('version'),body.get('shared'),body.get('reviewed'))
                    audit(c['id'],'research.share',result['artifact_id']+' '+str(result['shared']))
                return self.send(result)
            if path=='/api/research/archive/resolve':
                with mutation_lock():
                    result=research_archive.resolve(db,e.client(c['id']),body)
                    audit(c['id'],'research.resolve',str(body.get('artifact_id'))+' '+str(body.get('field'))[:80])
                return self.send(result)
            if path=='/api/research/compare':
                if 'snapshot' in body:return self.send({'snapshot':sem_snapshot.load(db,c,body['snapshot'])})
                if body.get('evidence') is True:return self.send(sem_snapshot.capture(db,c,body.get('days',30)))
                return self.send(research_ads.compare(c,body.get('days',30),db))
            if path=='/api/proposals/revise':return self.send(revise_proposal(c,body.get('kind'),body.get('id'),body.get('plan')))
            if path=='/api/work/create':return self.send(save_changes(c,o.action_plan(c,body.get('plan')),separate=body.get('separate') is True))
            if path=='/api/work/validate':
                with mutation_lock():
                    c=e.client(c['id']);return self.send(validate_saved(c,'work',get_work(c,body.get('id'))))
            if path=='/api/work/apply':
                with mutation_lock():
                    c=e.client(c['id']);rec=get_work(c,body.get('id'))
                    return self.send(approve_saved(c,'work',rec,body.get('confirm'),body.get('fingerprint')))
            if path=='/api/settings':return self.send(update_settings(c,body))
            if path in ('/api/policy/prepare','/api/policy/authorize','/api/policy/cancel'):
                with mutation_lock():
                    c=e.client(c['id']);rec=get_plan(c,body.get('id'));check_record_account(c,rec,require=True);step=path.rsplit('/',1)[1]
                    out=policy.prepare(db,c,rec,body) if step=='prepare' else policy.authorize(db,c,rec,body) if step=='authorize' else policy.cancel(db,c,rec)
                    if step=='cancel' and rec['status']=='VALIDATED' and (rec.get('result') or {}).get('exemption'):set_state(c,rec['id'],'DRAFT',{'message':'Exención cancelada; vuelve a validar el borrador.'})
                    audit(c['id'],'policy.exemption.'+step,rec['id']+' '+str((out['exemption'] or {}).get('id')))
                return self.send(out)
            if path=='/api/plans/create':return self.send(save_plan(c,body.get('plan'),separate=body.get('separate') is True))
            if path=='/api/plans/validate':
                with mutation_lock():
                    c=e.client(c['id']);return self.send(validate_saved(c,'plans',get_plan(c,body.get('id'))))
            if path=='/api/plans/verify':
                with mutation_lock():return self.send(verify_campaign(c,get_plan(c,body.get('id'))))
            if path=='/api/plans/apply':
                with mutation_lock():
                    c=e.client(c['id']);rec=get_plan(c,body.get('id'))
                    return self.send(approve_saved(c,'plans',rec,body.get('confirm'),body.get('fingerprint')))
            if path in ('/api/work/validate-apply','/api/plans/validate-apply'):
                kind='work' if '/work/' in path else 'plans'
                with mutation_lock():
                    c=e.client(c['id']);rec=get_work(c,body.get('id')) if kind=='work' else get_plan(c,body.get('id'))
                    name=rec['payload']['title'] if kind=='work' else rec['plan']['name']
                    if body.get('confirm')!=name:raise e.Problem('Confirmación exacta requerida.')
                    return self.send(validate_apply(c,kind,rec,explicit=True))
            return self.send({'error':'Ruta no encontrada'},404)
        except (e.Problem,ValueError,TypeError,KeyError) as ex:self.send({'error':str(ex)[:1000]},400)
        except Exception:self.send({'error':'Error local inesperado. Consulta la configuración o el historial.'},500)

def continuous_monitor(c,days):
    result=sem.monitor(c,days)
    result['experiments']=experiments.monitor(db,c)
    try:
        scan=learning.scan(db,c,7 if days<=7 else 14 if days<=14 else 28)
        result['learning']={'id':scan['id'],'status':scan['status'],'opportunities':len(scan['result']['opportunities']),'followups':scan['result']['followups'],'business_comparison':scan.get('business_comparison')}
    except e.Problem as ex:result['learning']={'status':'ERROR','error':sanitize(str(ex))[:300]}
    if seo_monitor.summary(db,c)['configured']:
        try:
            record=seo_monitor.scan(db,c,7 if days<=7 else 14 if days<=14 else 28)
            result['seo_monitor']=seo_monitor.compact(record)
        except e.Problem:result['seo_monitor']={'status':'ERROR','error':'Revisión GSC no disponible.'}
    if cro.summary(db,c)['configured']:
        try:result['cro_monitor']=cro.compact(cro.scan(db,c,7 if days<=7 else 14 if days<=14 else 28))
        except e.Problem:result['cro_monitor']={'status':'ERROR','error':'Revisión integrada no disponible.'}
    return result

def review_followup(c,days):
    return evidence_flow.followup(db,c,days)

@contextmanager
def server_instance_lock():
    with (DATA/'server.lock').open('a') as lock:
        os.chmod(DATA/'server.lock',0o600)
        try:file_lock.acquire(lock,blocking=False)
        except BlockingIOError:raise e.Problem('Ya hay una instancia utilizando esta carpeta de datos.')
        try:yield
        finally:file_lock.release(lock)

def recover_interrupted_mutations():
    """Never replay an uncertain write after restart; preserve evidence."""
    note='Ejecución interrumpida. Inspecciona el estado remoto antes de preparar otro cambio; no se ha reintentado.'
    with mutation_lock(),closing(db()) as d,d:
        tables={r[0] for r in d.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for table in ('plans','work_items','measurement_changes','measurement_workspace_writes'):
            if table not in tables:continue
            for r in d.execute(f"SELECT id,client,result FROM {table} WHERE status='APPLYING'").fetchall():
                try:prior=json.loads(r['result']) if r['result'] else None
                except ValueError:prior=None
                d.execute(f"UPDATE {table} SET status='REVIEW_REQUIRED',result=? WHERE id=?",
                          (json.dumps({'message':note,'previous_result':prior},ensure_ascii=False),r['id']))
                d.execute('INSERT INTO audit(client,action,detail,created) VALUES(?,?,?,?)',(r['client'],'recovery.review_required',table+':'+r['id'],now()))
        if 'learning_changes' in tables:
            d.execute("UPDATE learning_changes SET state='REVIEW_REQUIRED',finished=? WHERE state='APPLYING'",(now(),))
        if 'chat_turns' in tables:
            d.execute("UPDATE chat_turns SET status='INTERRUPTED',completed=? WHERE status='RUNNING'",(now(),))

def main():
    with server_instance_lock():
        journal=configure_database()
        if journal!='wal':print('SQLite: modo '+journal+'; WAL requiere una versión corregida (3.51.3+ o backport oficial).',flush=True)
        server=Server(('127.0.0.1',PORT),Handler)
        recover_interrupted_mutations()
        jobs.recover(db)
        tasks.recover(db)
        scheduler.start(db,run_chat,continuous_monitor,review_followup)
        print(f'Altamira Marketing Engine · http://127.0.0.1:{PORT}',flush=True)
        server.serve_forever()


if __name__=='__main__':main()
