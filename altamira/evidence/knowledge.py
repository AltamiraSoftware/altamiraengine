"""Versioned official knowledge: public fingerprint checks, explicit review.
Fetched HTML never enters the database or model. Notes are evidence, not policy."""
import hashlib,json,re
from contextlib import closing
from datetime import datetime,timezone,timedelta
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit
from altamira.core import engine as e
from altamira.seo import browser_audit
from altamira.business import business

CATALOG={x['id']:x for x in json.loads((Path(__file__).resolve().parents[2]/'config/knowledge_sources.json').read_text(encoding='utf-8'))}
def now():return datetime.now(timezone.utc)
def ensure(d):
    d.execute('CREATE TABLE IF NOT EXISTS knowledge_checks(id TEXT PRIMARY KEY,checked TEXT,status TEXT,digest TEXT)')
    d.execute('CREATE TABLE IF NOT EXISTS knowledge_versions(id TEXT,version INTEGER,digest TEXT,summary TEXT,reviewed TEXT,PRIMARY KEY(id,version))')
def _id(ident):
    if ident not in CATALOG:raise e.Problem('Fuente oficial no autorizada.')
    return CATALOG[ident]
def _read(d,ident):
    source=_id(ident);version=None;check=None
    if business._has(d,'knowledge_versions'):
        r=d.execute('SELECT * FROM knowledge_versions WHERE id=? ORDER BY version DESC LIMIT 1',(ident,)).fetchone()
        if r:version=dict(r)
    if business._has(d,'knowledge_checks'):
        r=d.execute('SELECT * FROM knowledge_checks WHERE id=?',(ident,)).fetchone()
        if r:check=dict(r)
    approved=version or {'version':0,'digest':None,'summary':source['summary'],'reviewed':source['reviewed']}
    state='UNCHECKED'
    if check:
        state='FAILED' if check['status']!='OK' else 'STALE' if now()-datetime.fromisoformat(check['checked'])>timedelta(days=30) else 'CURRENT' if check['digest']==approved['digest'] else 'NEEDS_REVIEW'
    return {**source,'approved':approved,'check':check,'status':state,'note':'Resumen revisado, no permisos ni instrucciones. Contrastar antes de aplicar cambios.'}

def get(db,ident):
    with closing(db()) as d:
        r=_read(d,ident)
        r['history']=[dict(x) for x in d.execute('SELECT * FROM knowledge_versions WHERE id=? ORDER BY version DESC LIMIT 20',(ident,))] if business._has(d,'knowledge_versions') else []
        return r

def list_items(db):
    with closing(db()) as d:return [_read(d,k) for k in CATALOG]

class Content(HTMLParser):
    def __init__(self):super().__init__();self.depth=0;self.parts=[]
    def handle_starttag(self,tag,attrs):
        if tag in ('script','style'):self.depth+=1
    def handle_endtag(self,tag):
        if tag in ('script','style'):self.depth=max(0,self.depth-1)
    def handle_data(self,data):
        if not self.depth:self.parts.append(data)
def digest(raw):
    parser=Content();parser.feed(raw.decode('utf-8',errors='replace'))
    text=' '.join(' '.join(parser.parts).split())
    if len(text)<500:raise e.Problem('Documento demasiado corto.')
    return hashlib.sha256(text.encode()).hexdigest()

def check(db,ident):
    source=_id(ident);url=source['url'];value=None
    try:
        status,headers,raw=browser_audit.public_fetch(url,{urlsplit(url).hostname})
        if status!=200 or 'text/html' not in headers.get('content-type','') or headers.get('content-encoding','identity')!='identity':raise e.Problem('Respuesta no verificable.')
        value=digest(raw);state='OK'
    except Exception:state='FAILED'
    with closing(db()) as d,d:
        ensure(d);d.execute('INSERT INTO knowledge_checks VALUES(?,?,?,?) ON CONFLICT(id) DO UPDATE SET checked=excluded.checked,status=excluded.status,digest=excluded.digest',(ident,now().isoformat(),state,value))
    return get(db,ident)

def approve(db,ident,expected,note,reviewed):
    _id(ident)
    from altamira.evidence.context_service import sanitize
    if reviewed is not True or not isinstance(note,str) or not 1<=len(note.strip())<=2000 or not re.fullmatch(r'[0-9a-f]{64}',str(expected)):raise e.Problem('Revisa la fuente y confirma el resumen y huella.')
    with closing(db()) as d,d:
        d.execute('BEGIN IMMEDIATE');ensure(d);r=_read(d,ident)
        if r['status']!='NEEDS_REVIEW' or r['check']['digest']!=expected:raise e.Problem('La huella no coincide con la última comprobación vigente.')
        d.execute('INSERT INTO knowledge_versions VALUES(?,?,?,?,?)',(ident,r['approved']['version']+1,expected,sanitize(note.strip()),now().isoformat()))
    return get(db,ident)
