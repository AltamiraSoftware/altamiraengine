"""Opt-in local daily/weekly reviews. Durable claim, at most one run per slot.
The scheduler never replays missed or uncertain runs; monitor mode is read-only.
"""
import json
import threading
import time
import uuid
from datetime import datetime, timezone, timedelta
from contextlib import closing
from altamira.core import engine as e
from altamira.ai import ai_provider as providers
from altamira.ai import turn_store
from altamira.core import runtime_control as control

_LOCK=threading.Lock()

# Evidence that needs human review keeps its proposals out of delegated
# execution (evidence_policy). Tell the model, so it does not lose the
# delegation by consulting an unrelated source.
DELEGATED_HINT=('El motor local puede ejecutar activaciones o cambios de puja ya delegados; tú solo guardas la propuesta, una acción por propuesta. '
                'Consulta list_delegations y usa lecturas estructuradas de Ads y medición. Si consultas webs, documentos, estudios o propuestas antiguas, los cambios de este turno quedarán pendientes de aprobación manual.')

def now():return datetime.now(timezone.utc)
def iso(t=None):return (t or now()).isoformat()

def ensure(db):
    with closing(db()) as d,d:
        d.executescript("""CREATE TABLE IF NOT EXISTS review_schedules(
        client TEXT PRIMARY KEY, customer TEXT NOT NULL, enabled INTEGER NOT NULL,
        interval_days INTEGER NOT NULL, lookback INTEGER NOT NULL, mode TEXT NOT NULL,
        apply_authorized INTEGER NOT NULL, next_due TEXT NOT NULL, updated TEXT NOT NULL, provider_binding TEXT NOT NULL DEFAULT '');
        CREATE TABLE IF NOT EXISTS review_runs(id TEXT PRIMARY KEY, client TEXT NOT NULL,
        customer TEXT NOT NULL, slot TEXT NOT NULL, started TEXT NOT NULL, finished TEXT,
        status TEXT NOT NULL, result TEXT, UNIQUE(client,customer,slot));""")
        d.execute('BEGIN IMMEDIATE')
        if 'provider_binding' not in {r[1] for r in d.execute('PRAGMA table_info(review_schedules)')}:
            d.execute("ALTER TABLE review_schedules ADD COLUMN provider_binding TEXT NOT NULL DEFAULT ''")

def _binding():
    try:return providers.configured().binding()
    except e.Problem:return None

def config(db,c):
    ensure(db)
    with closing(db()) as d:
        r=d.execute('SELECT * FROM review_schedules WHERE client=? AND customer=?',(c['id'],turn_store.customer(c))).fetchone()
        runs=[dict(row) for row in d.execute('SELECT id,slot,started,finished,status,result FROM review_runs WHERE client=? AND customer=? ORDER BY started DESC,rowid DESC LIMIT 20',(c['id'],turn_store.customer(c)))]
    for run in runs:run['result']=json.loads(run['result']) if run['result'] else None
    setting=dict(r) if r else {'enabled':False,'interval_days':1,'lookback':7,'mode':'monitor','apply_authorized':False,'next_due':None}
    setting.pop('customer',None)
    binding=setting.pop('provider_binding','')
    setting['provider_reauthorization_required']=bool(setting['enabled'] and setting['mode']=='ai' and (not binding or binding!=_binding()))
    return {'schedule':setting,'runs':runs,'note':'Servidor local encendido. Los trabajos omitidos no se reejecutan en cadena; sin delegación no se muta Ads.'}

def configure(db,c,body):
    enabled=body.get('enabled')
    interval=body.get('interval_days',1);days=body.get('lookback',7);mode=body.get('mode','monitor')
    apply=body.get('apply_authorized',False)
    if type(enabled)!=bool or type(interval)!=int or interval not in (1,7) or type(days)!=int or not 7<=days<=90 or mode not in ('monitor','ai') or type(apply)!=bool:
        raise e.Problem('Configuración de revisión inválida.')
    if mode=='ai' and enabled and body.get('confirm')!='AUTORIZO REVISION IA':raise e.Problem('Confirma el uso programado del proveedor de IA configurado.')
    if apply and (mode!='ai' or not enabled or body.get('delegated_confirm')!='AUTORIZO DELEGACIONES PROGRAMADAS'):raise e.Problem('Consentimiento de delegaciones programadas requerido.')
    binding=providers.configured().binding() if enabled and mode=='ai' else ''
    account=turn_store.customer(c)
    if enabled and not account:raise e.Problem('Configura Customer ID antes de programar revisiones.')
    ensure(db)
    with closing(db()) as d,d:
        d.execute('BEGIN IMMEDIATE')
        if apply:control.check_on(d)
        if enabled and d.execute("SELECT 1 FROM review_runs WHERE client=? AND status='RUNNING'",(c['id'],)).fetchone():raise e.Problem('Revisión en curso; puedes desactivarla, no sustituirla todavía.')
        d.execute('INSERT OR REPLACE INTO review_schedules(client,customer,enabled,interval_days,lookback,mode,apply_authorized,next_due,updated,provider_binding) VALUES(?,?,?,?,?,?,?,?,?,?)',
                  (c['id'],account,int(enabled),interval,days,mode,int(apply),iso(now()+timedelta(days=interval)),iso(),binding))
    return config(db,c)

def recover(db):
    ensure(db)
    with closing(db()) as d,d:
        d.execute("UPDATE review_runs SET status='INTERRUPTED',finished=?,result=? WHERE status='RUNNING'",
                  (iso(),json.dumps({'message':'Servidor reiniciado. No se repite automáticamente una revisión incierta.'})))

def claim(db,c,*,manual=False,at=None):
    ensure(db);at=at or now();date=iso(at);account=turn_store.customer(c)
    with _LOCK,closing(db()) as d,d:
        d.execute('BEGIN IMMEDIATE')
        row=d.execute('SELECT * FROM review_schedules WHERE client=? AND customer=?',(c['id'],account)).fetchone()
        if not row or not row['enabled']:return None
        if row['mode']=='ai' and (not row['provider_binding'] or row['provider_binding']!=_binding()):return None
        if not manual and row['next_due']>date:return None
        if d.execute("SELECT 1 FROM review_runs WHERE client=? AND status='RUNNING'",(c['id'],)).fetchone():return None
        # Manual run is a distinct operator request; no catch-up/replay for scheduled slots.
        slot='manual:'+uuid.uuid4().hex if manual else row['next_due']
        ident=uuid.uuid4().hex
        d.execute('INSERT INTO review_runs VALUES(?,?,?,?,?,NULL,?,NULL)',(ident,c['id'],account,slot,date,'RUNNING'))
        if not manual:d.execute('UPDATE review_schedules SET next_due=? WHERE client=? AND customer=?',
                                 (iso(at+timedelta(days=row['interval_days'])),c['id'],account))
        return {**dict(row),'id':ident}

def finish(db,ident,status,result):
    with closing(db()) as d,d:d.execute('UPDATE review_runs SET finished=?,status=?,result=? WHERE id=?',(iso(),status,json.dumps(result,ensure_ascii=False),ident))

def run_claim(db,claim,run_chat,monitor,followup=None):
    from altamira.evidence.context_service import sanitize
    try:
        c=e.client(claim['client'])
        if turn_store.customer(c)!=claim['customer']:raise e.Problem('Cuenta cambiada; revisión cancelada.')
        # Re-read opt-in status to fail closed if configuration changed after claim.
        setting=config(db,c)['schedule']
        if not setting['enabled'] or setting.get('provider_reauthorization_required') or setting.get('updated')!=claim['updated']:raise e.Problem('Programación cambiada; revisión cancelada.')
        result={'monitor':monitor(c,claim['lookback'])}
        if claim['mode']!='ai' and followup:
            # Same planned evidence as the chat; a failure never hides the monitor.
            try:result['review']=followup(c,claim['lookback'])
            except e.Problem as ex:result['review']={'campaigns':[],'pending':['Seguimiento no disponible: '+str(ex)[:300]],'sources':{}}
        if claim['mode']=='ai':
            if claim.get('provider_binding')!=_binding():raise e.Problem('Proveedor cambiado; confirma otra vez la revisión programada.')
            msg=f"Revisión programada de {claim['lookback']} días. Analiza evidencia actual y guardada; propone cambios justificados, no inventes medición. No aumentes presupuesto ni publiques medición."
            learning_status=result['monitor'].get('learning',{}).get('status')
            cro_status=result['monitor'].get('cro_monitor',{}).get('status')
            learning_ok=(learning_status is None or learning_status=='COMPLETE') and (cro_status is None or cro_status=='COMPLETE') and not result['monitor'].get('errors')
            if not learning_ok:msg+=' El nuevo análisis de oportunidades o de captación está incompleto; no ejecutar cambios delegados en esta revisión.'
            elif claim['apply_authorized']:msg+=' '+DELEGATED_HINT
            def authorized(fresh):
                setting=config(db,fresh)['schedule']
                return bool(learning_ok and setting['enabled'] and not setting.get('provider_reauthorization_required') and claim.get('provider_binding')==_binding() and setting['apply_authorized'] and setting.get('updated')==claim['updated'] and turn_store.customer(fresh)==claim['customer'])
            r=run_chat(c,msg,scheduled=True,apply_authorized=bool(claim['apply_authorized'] and learning_ok),authorization_check=authorized)
            if r.get('review'):result['review']=r['review']
            result['ai']={'answer':r.get('answer'),'turn_id':r.get('turn_id'),'changes':r.get('changes',[]),'autonomous':r.get('autonomous',[]),'completion':r.get('completion')}
        finish(db,claim['id'],'COMPLETE',sanitize(result))
    except Exception as ex:
        finish(db,claim['id'],'ERROR',{'error':sanitize(str(ex))[:500] if isinstance(ex,e.Problem) else 'Revisión interrumpida; no se repetirá automáticamente.'})

def start(db,run_chat,monitor,followup=None):
    recover(db)
    def loop():
        while True:
            try:
                for c in e.clients():
                    record=claim(db,c)
                    if record:run_claim(db,record,run_chat,monitor,followup)
            except Exception:
                # A DB or config failure never launches work without a durable claim.
                pass
            time.sleep(30)
    thread=threading.Thread(target=loop,daemon=True,name='altamira-reviews');thread.start()
    return thread
