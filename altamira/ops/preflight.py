"""Offline-only readiness checklist. Never opens network or writes SQLite."""
import importlib.util,json,os,sqlite3,sys,stat,shutil
from contextlib import closing
from pathlib import Path
from altamira.core import engine as e
from altamira.core.runtime_control import WRITE_FLAGS

def check():
    root=e.ROOT;db=root/'data/marketing.sqlite3';env=root/'.env'
    out={'python':sys.version.split()[0],'sqlite':sqlite3.sqlite_version,'write_flags':{k:e.env(k).lower()=='true' for k in WRITE_FLAGS},
         'credentials_defined':{k:bool(e.env(k)) for k in ('GOOGLE_CLIENT_ID','GOOGLE_CLIENT_SECRET','GOOGLE_REFRESH_TOKEN')},
         'optional':{'cryptography':bool(importlib.util.find_spec('cryptography')),'pdftotext':bool(shutil.which('pdftotext') and shutil.which('prlimit')),'playwright':bool(importlib.util.find_spec('playwright'))}}
    # POSIX mode bits say nothing about Windows ACLs: report unknown, not False.
    out['env_private']=None if os.name=='nt' else bool(env.is_file() and not (stat.S_IMODE(env.stat().st_mode)&0o077))
    out['database']='MISSING'
    if db.is_file():
        try:
            with closing(sqlite3.connect(db.resolve().as_uri()+'?mode=ro',uri=True)) as d:
                out['database']='OK' if d.execute('PRAGMA quick_check').fetchone()[0]=='ok' else 'CORRUPT'
                out['database_journal_mode']=d.execute('PRAGMA journal_mode').fetchone()[0]
        except sqlite3.Error:out['database']='UNREADABLE'
    out['clients']=[]
    for c in e.clients():
        cid=c['id'];prefix=cid.upper()
        out['clients'].append({'id':cid,'ads_id_configured':bool(e.env(prefix+'_ADS_CUSTOMER_ID')),'ga4_configured':bool(c.get('ga4_property')),'gsc_configured':bool(c.get('gsc_site')),'gtm_configured':bool(c.get('gtm_account') and c.get('gtm_container')),'measurement_declared':bool(c.get('verified_measurement')),'aggregate_source_configured':all(e.env(prefix+'_BUSINESS_SUPABASE_'+k) for k in ('PROJECT_REF','PUBLISHABLE_KEY','ACCESS_TOKEN'))})
    out['note']='Presencia de campos solamente. No demuestra conexión, scopes, medición, navegador ni permisos reales. No imprimir valores.'
    return out
if __name__=='__main__':print(json.dumps(check(),ensure_ascii=False,indent=2))
