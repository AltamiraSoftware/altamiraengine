"""Loopback-only local web application. Run: python app.py"""
import json, os, sqlite3, uuid, secrets, threading, traceback
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs
from pathlib import Path
import engine as e
ROOT=e.ROOT
DATA=ROOT/'data'; DATA.mkdir(exist_ok=True,mode=0o700)
DB=DATA/'marketing.sqlite3'
LOCK=threading.RLock()
SESSION=secrets.token_urlsafe(32)
PORT=int(e.env('PORT') or '8765')
HOSTS={f'127.0.0.1:{PORT}',f'localhost:{PORT}'}
ORIGINS={'http://'+h for h in HOSTS}

def now():return datetime.now(timezone.utc).isoformat()
def db():
    d=sqlite3.connect(DB,timeout=10); d.row_factory=sqlite3.Row;return d
with db() as d:
    d.executescript('''CREATE TABLE IF NOT EXISTS plans(id TEXT PRIMARY KEY, client TEXT NOT NULL, payload TEXT NOT NULL, status TEXT NOT NULL, created TEXT NOT NULL, result TEXT);
    CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY, client TEXT, action TEXT, detail TEXT, created TEXT);''')
os.chmod(DB,0o600)

def audit(cid,action,detail):
    with db() as d:d.execute('INSERT INTO audit(client,action,detail,created) VALUES(?,?,?,?)',(cid,action,str(detail)[:2000],now()))
def row(r):
    return {'id':r['id'],'client':r['client'],'plan':json.loads(r['payload']),'status':r['status'],'created':r['created'],'result':json.loads(r['result']) if r['result'] else None}
def save_plan(c,p):
    p=e.validate_plan(c,p); i=uuid.uuid4().hex
    with db() as d:d.execute('INSERT INTO plans VALUES(?,?,?,?,?,NULL)',(i,c['id'],json.dumps(p,ensure_ascii=False),'DRAFT',now()))
    audit(c['id'],'draft.create',i)
    return get_plan(c,i)
def get_plan(c,i):
    with db() as d:r=d.execute('SELECT * FROM plans WHERE id=? AND client=?',(i,c['id'])).fetchone()
    if not r:raise e.Problem('Borrador no encontrado en este cliente.')
    return row(r)
def set_state(c,i,state,result=None):
    with db() as d:d.execute('UPDATE plans SET status=?,result=? WHERE client=? AND id=?',(state,json.dumps(result,ensure_ascii=False) if result is not None else None,c['id'],i))
    audit(c['id'],'draft.'+state.lower(),i)
def list_plans(c):
    with db() as d:return [row(r) for r in d.execute('SELECT * FROM plans WHERE client=? ORDER BY created DESC LIMIT 100',(c['id'],))]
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
    with LOCK:
        allc=e.clients()
        for item in allc:
            if item['id']==c['id']:item.update(monthly_cap=cap,geo_ids=geo,domain=domain.lower())
        tmp=ROOT/'clients.local.tmp';tmp.write_text(json.dumps(allc,ensure_ascii=False,indent=2));os.chmod(tmp,0o600);tmp.replace(ROOT/'clients.local.json')
        audit(c['id'],'settings.update','Presupuesto, dominio y geo')
    return e.client(c['id'])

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
            if u.path in ('/','/style.css','/app.js'):
                file={'/':'index.html','/style.css':'style.css','/app.js':'app.js'}[u.path]
                typ={'index.html':'text/html','style.css':'text/css','app.js':'text/javascript'}[file]
                return self.send((ROOT/'static'/file).read_bytes(),content_type=typ+'; charset=utf-8')
            if u.path=='/api/bootstrap':
                cs=e.clients()
                return self.send({'clients':[dict(c,configured=bool(e.env(c['id'].upper()+'_ADS_CUSTOMER_ID'))) for c in cs], 'token':SESSION,'ai':bool(e.env('OPENROUTER_API_KEY') and e.env('OPENROUTER_MODEL')),'model':e.env('OPENROUTER_MODEL'),'google':all(e.env(k) for k in ('GOOGLE_CLIENT_ID','GOOGLE_CLIENT_SECRET','GOOGLE_REFRESH_TOKEN')),'write':e.env('ALLOW_ADS_WRITE').lower()=='true'})
            c=e.client(q.get('client',[''])[0])
            if u.path=='/api/plans':return self.send(list_plans(c))
            if u.path=='/api/audit':
                with db() as d:rows=[dict(r) for r in d.execute('SELECT action,detail,created FROM audit WHERE client=? ORDER BY id DESC LIMIT 100',(c['id'],))]
                return self.send(rows)
            return self.send({'error':'Ruta no encontrada'},404)
        except e.Problem as ex:self.send({'error':str(ex)},400)
        except Exception:self.send({'error':'Error local inesperado.'},500)
    def do_POST(self):
        try:
            self.guard(True)
            n=int(self.headers.get('Content-Length','0'))
            if not 0<n<=500000:raise e.Problem('Petición demasiado grande o vacía.')
            body=json.loads(self.rfile.read(n)); c=e.client(body.get('client')); path=urlsplit(self.path).path
            if path=='/api/report':return self.send({'rows':e.report(c,body.get('kind','campaigns'),body.get('days',30))})
            if path=='/api/chat':
                result=e.chat(c,body.get('messages'),save_plan);audit(c['id'],'ai.chat',', '.join(x['tool']+':'+x['status'] for x in result['trace']));return self.send(result)
            if path=='/api/settings':return self.send(update_settings(c,body))
            if path=='/api/plans/create':return self.send(save_plan(c,body.get('plan')))
            if path=='/api/plans/validate':
                with LOCK:
                    i=body.get('id'); rec=get_plan(c,i)
                    if rec['status'] not in ('DRAFT','VALIDATED'):raise e.Problem('Estado no validable.')
                    e.validate_remote(c,rec['plan']);set_state(c,i,'VALIDATED',{'message':'Validación API correcta; no se modificó Google Ads.'})
                    return self.send(get_plan(c,i))
            if path=='/api/plans/apply':
                with LOCK:
                    i=body.get('id');rec=get_plan(c,i)
                    if rec['status']!='VALIDATED' or body.get('confirm')!=rec['plan']['name']:raise e.Problem('Se requiere validación y confirmación exacta del nombre.')
                    if e.env('ALLOW_ADS_WRITE').lower()!='true':raise e.Problem('Escritura desactivada.')
                    # Check before placing pending marker; prevent retry on uncertain outcome.
                    e.validate_plan(c,rec['plan']);set_state(c,i,'APPLYING')
                    try:
                        result=e.apply_remote(c,rec['plan'])
                    except Exception:
                        set_state(c,i,'REVIEW_REQUIRED',{'message':'No se confirmó la ejecución. Comprueba el inventario antes de volver a crear una campaña.'})
                        raise
                    set_state(c,i,'CREATED_PAUSED',result)
                    try:
                        inv=e.report(c,'inventory')
                        matches=[x for x in inv if x.get('campaign',{}).get('name')==rec['plan']['name']]
                        state='VERIFIED_PAUSED' if len(matches)==1 and matches[0]['campaign'].get('status')=='PAUSED' else 'REVIEW_REQUIRED'
                        set_state(c,i,state,{'mutation':result,'verification':matches})
                    except e.Problem:pass
                    return self.send(get_plan(c,i))
            return self.send({'error':'Ruta no encontrada'},404)
        except (e.Problem,ValueError,TypeError,KeyError) as ex:self.send({'error':str(ex)[:1000]},400)
        except Exception:self.send({'error':'Error local inesperado. Consulta la configuración o el historial.'},500)

if __name__=='__main__':
    print(f'Altamira Marketing Engine · http://127.0.0.1:{PORT}',flush=True)
    ThreadingHTTPServer(('127.0.0.1',PORT),Handler).serve_forever()
