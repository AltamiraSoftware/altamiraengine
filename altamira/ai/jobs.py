"""Persisted local chat jobs. A restart never repeats a potentially executed job."""
import json
from contextlib import closing
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from altamira.core import engine as e
from altamira.ai import turn_store

_POOL=ThreadPoolExecutor(max_workers=2,thread_name_prefix='altamira-chat')
_LOCK=threading.Lock()

def now():return datetime.now(timezone.utc).isoformat()

def ensure(db):
    with closing(db()) as d,d:
        d.execute("""CREATE TABLE IF NOT EXISTS chat_jobs (
            id TEXT PRIMARY KEY, client TEXT NOT NULL, customer TEXT NOT NULL,
            status TEXT NOT NULL, created TEXT NOT NULL, updated TEXT NOT NULL,
            result TEXT, error TEXT)""")

def recover(db):
    ensure(db)
    with closing(db()) as d,d:
        d.execute("UPDATE chat_jobs SET status='INTERRUPTED',updated=?,error=? WHERE status IN ('QUEUED','RUNNING')",
                  (now(),'Servidor reiniciado. Revisa historial y propuestas; no se repetirá automáticamente.'))

def get(db,c,ident=None):
    ensure(db)
    with closing(db()) as d,d:
        if ident:
            r=d.execute('SELECT * FROM chat_jobs WHERE id=? AND client=? AND customer=?',(ident,c['id'],turn_store.customer(c))).fetchone()
            if not r:raise e.Problem('Trabajo no encontrado para esta cuenta.')
        else:
            r=d.execute("SELECT * FROM chat_jobs WHERE client=? AND customer=? AND status IN ('QUEUED','RUNNING') ORDER BY created DESC,rowid DESC LIMIT 1",(c['id'],turn_store.customer(c))).fetchone()
        if not r:return None
    item=dict(r)
    item.pop('customer',None)
    item['result']=json.loads(item['result']) if item['result'] else None
    return item

def update(db,ident,status,*,result=None,error=None):
    with closing(db()) as d,d:d.execute('UPDATE chat_jobs SET status=?,updated=?,result=?,error=? WHERE id=?',
                              (status,now(),json.dumps(result,ensure_ascii=False) if result is not None else None,error,ident))

def submit(db,c,message,execute_validated,run):
    ensure(db);account=turn_store.customer(c);cid=c['id']
    with _LOCK,closing(db()) as d,d:
        d.execute('BEGIN IMMEDIATE')
        if d.execute("SELECT 1 FROM chat_jobs WHERE client=? AND status IN ('QUEUED','RUNNING')",(cid,)).fetchone():
            raise e.Problem('Ya hay una consulta en curso para este cliente. Recupera el trabajo pendiente.')
        ident=uuid.uuid4().hex;stamp=now()
        d.execute('INSERT INTO chat_jobs VALUES(?,?,?,?,?,?,NULL,NULL)',(ident,cid,account,'QUEUED',stamp,stamp))
    def worker():
        update(db,ident,'RUNNING')
        try:
            fresh=e.client(cid)
            if turn_store.customer(fresh)!=account:raise e.Problem('Cuenta cambiada; trabajo cancelado antes de iniciar.')
            result=run(fresh,message,execute_validated=execute_validated)
            update(db,ident,'COMPLETE',result=result)
        except e.Problem as ex:
            from altamira.evidence.context_service import sanitize
            update(db,ident,'ERROR',error=sanitize(str(ex))[:600])
        except Exception:
            update(db,ident,'ERROR',error='No se completó el trabajo. Revisa el historial y los cambios guardados; no se repetirá automáticamente.')
    try:_POOL.submit(worker)
    except Exception:
        update(db,ident,'ERROR',error='No se pudo iniciar el trabajador.')
        raise
    return get(db,c,ident)
