"""Persistent, global emergency stop. Permit generation is scoped to an operation.

A reservation orders the last local check with the stop transaction; requests
already reserved/dispatched are not cancelable. No network I/O under the DB lock.
"""
from contextlib import closing,contextmanager
from contextvars import ContextVar
from datetime import datetime,timezone
from functools import wraps
from urllib.parse import urlsplit

_permit=ContextVar('remote_write_permit',default=None)
# Every switch that can let a remote write leave this machine. Recovery turns
# all of them off and preflight reports all of them; add new ones only here.
WRITE_FLAGS=('ALLOW_ADS_WRITE','ALLOW_ADS_CONVERSION_WRITE','ALLOW_MEASUREMENT_WRITE',
             'ALLOW_GTM_WORKSPACE_WRITE','ALLOW_GTM_CREATE_VERSION','ALLOW_GTM_PUBLISH')
GOOGLE_WRITE_HOSTS=('googleads.googleapis.com','analyticsadmin.googleapis.com','tagmanager.googleapis.com')

def _problem(message):
    from altamira.core.engine import Problem
    return Problem(message)

def stamp():return datetime.now(timezone.utc).isoformat()

def ensure_on(d):
    d.execute("""CREATE TABLE IF NOT EXISTS runtime_control(
      singleton INTEGER PRIMARY KEY CHECK(singleton=1), frozen INTEGER NOT NULL,
      epoch INTEGER NOT NULL, updated TEXT NOT NULL)""")
    d.execute("INSERT OR IGNORE INTO runtime_control VALUES(1,0,0,?)",(stamp(),))

def status(db):
    with closing(db()) as d,d:
        ensure_on(d)
        r=d.execute('SELECT frozen,epoch,updated FROM runtime_control WHERE singleton=1').fetchone()
        return {'frozen':bool(r[0]),'epoch':r[1],'updated':r[2]}

def transition(db,*,freeze,epoch=None,confirm=None):
    if not freeze and (confirm!='REARMAR ESCRITURAS' or type(epoch) is not int):
        raise _problem('Rearme humano explícito y generación vigente obligatorios.')
    with closing(db()) as d,d:
        d.execute('BEGIN IMMEDIATE')
        ensure_on(d)
        old=d.execute('SELECT frozen,epoch FROM runtime_control WHERE singleton=1').fetchone()
        if not freeze and (not old[0] or old[1]!=epoch):raise _problem('Estado de parada cambiado; actualiza el panel.')
        updated=stamp(); generation=old[1]+1
        d.execute('UPDATE runtime_control SET frozen=?,epoch=?,updated=? WHERE singleton=1',(int(freeze),generation,updated))
        if freeze:
            tables={r[0] for r in d.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if 'auto_grants' in tables:d.execute("UPDATE auto_grants SET status='REVOKED' WHERE status='ACTIVE'")
            if 'review_schedules' in tables:d.execute('UPDATE review_schedules SET apply_authorized=0,updated=? WHERE apply_authorized=1',(updated,))
        d.execute('INSERT INTO audit(client,action,detail,created) VALUES(?,?,?,?)',('__global__','runtime.stop' if freeze else 'runtime.rearm','Generación '+str(generation),updated))
        return {'frozen':freeze,'epoch':generation,'updated':updated}

def current_epoch():
    permit=_permit.get()
    return permit[1] if permit else None

@contextmanager
def operation(db,*,epoch=None):
    if _permit.get() is not None:
        yield
        return
    token=_permit.set((db,status(db)['epoch'] if epoch is None else epoch))
    try:yield
    finally:_permit.reset(token)

def check_on(d):
    ensure_on(d)
    row=d.execute('SELECT frozen,epoch FROM runtime_control WHERE singleton=1').fetchone()
    epoch=current_epoch()
    if row[0] or (epoch is not None and row[1]!=epoch):
        raise _problem('Parada de emergencia activa o autorización anterior invalidada. No se enviará una nueva mutación.')

def require(db):
    with closing(db()) as d,d:check_on(d)

def permitted(db):
    try:require(db);return True
    except Exception:return False

def scoped(db,*,write=False):
    """db is a late-bound connection factory, including in tests."""
    def decorate(fn):
        @wraps(fn)
        def wrapper(*args,**kwargs):
            with operation(db):
                if write:require(db)
                return fn(*args,**kwargs)
        return wrapper
    return decorate

def _removes(value):
    """Removal, as an operation or as a target status, at any depth of an Ads request."""
    if isinstance(value,dict):return any(k=='remove' or (k=='status' and v=='REMOVED') or _removes(v) for k,v in value.items())
    return isinstance(value,(list,tuple)) and any(_removes(v) for v in value)

_exemption=ContextVar('policy_exemption',default=None)

@contextmanager
def exemption(request):
    """Permit for one authorized request; the caller got it from policy.authorized."""
    if not request:
        yield;return
    mark=_exemption.set(request['id'])
    try:yield
    finally:_exemption.reset(mark)

def _asks_exemption(data):
    if isinstance(data,dict):
        return any(k in ('exemptPolicyViolationKeys','policyValidationParameter','ignorablePolicyTopics') or _asks_exemption(v) for k,v in data.items())
    return isinstance(data,list) and any(_asks_exemption(v) for v in data)

def require_transport(url,data,method):
    """Called after quota wait and immediately before the HTTP request."""
    u=urlsplit(url)
    verb=(method or ('POST' if data is not None else 'GET')).upper()
    if verb=='GET':return
    # No permit, approval or validateOnly makes a removal acceptable.
    if u.hostname in GOOGLE_WRITE_HOSTS and (verb=='DELETE' or u.path.endswith((':archive',':delete')) or (
            u.path.endswith(':mutate') and _removes(data))):
        raise _problem('Eliminación remota prohibida: el motor solo pausa o desactiva recursos.')
    # Resending with these fields is the exemption request itself, dry run included.
    if u.hostname=='googleads.googleapis.com' and _exemption.get() is None and _asks_exemption(data):
        raise _problem('Solicitud de exención de política sin autorización específica del operador.')
    if u.hostname=='googleads.googleapis.com':
        if u.path.endswith((':searchStream',':search',':generateKeywordIdeas')):return
        if u.path.endswith(':mutate') and isinstance(data,dict) and data.get('validateOnly') is True:return
    elif u.hostname not in ('analyticsadmin.googleapis.com','tagmanager.googleapis.com'):
        return
    permit=_permit.get()
    if permit is None:raise _problem('Mutación remota fuera de una operación autorizada por el motor.')
    # An immediate transaction serializes this reservation with stop/rearm.
    with closing(permit[0]()) as d,d:
        d.execute('BEGIN IMMEDIATE')
        check_on(d)
