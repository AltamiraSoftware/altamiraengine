"""Read-only, client-scoped aggregate ingestion. No CRM records or service keys."""
import base64, json, re, urllib.request, urllib.parse
from datetime import timedelta
from pathlib import Path
from altamira.business import business
from altamira.core import engine as e

FORMAT='altamira-business-cohorts-v1'
VIEW='altamira_marketing_cohorts_v1'

def _role(token):
    try:return json.loads(base64.urlsafe_b64decode(token.split('.')[1]+'==='))['role']
    except Exception:return None

def config(c):
    prefix=c['id'].upper()+'_BUSINESS_SUPABASE_'
    return tuple(e.env(prefix+k) for k in ('PROJECT_REF','PUBLISHABLE_KEY','ACCESS_TOKEN'))

def configured(c):
    return all(config(c))

def _period(start,end):
    a,b=business._date(start),business._date(end)
    if a>b or (b-a).days>=business.MAX_ROWS:raise e.Problem('Periodo de hasta 366 días.')
    return a,b

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):raise e.Problem('Redirección de origen bloqueada.')

def _get(url,headers):
    # No proxies or redirect forwarding of credentials.
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
    try:
        with opener.open(urllib.request.Request(url,headers=headers),timeout=15) as response:
            raw=response.read(500001)
            if len(raw)>500000:raise e.Problem('Exportación demasiado grande.')
            return json.loads(raw)
    except Exception:raise e.Problem('Origen agregado no disponible o respuesta inválida. Revisa permisos y token.') from None

def supabase(c,start,end,tz):
    a,b=_period(start,end);business._timezone(tz);ref,key,token=config(c)
    if not re.fullmatch(r'[a-z0-9]{20}',ref) or not (key.startswith('sb_publishable_') or _role(key)=='anon') or _role(token)!='authenticated' or any('\n' in x or '\r' in x for x in (key,token)):
        raise e.Problem('Configura referencia Supabase, clave publishable/anon y JWT de usuario autenticado; no service_role.')
    url='https://'+ref+'.supabase.co/rest/v1/'+VIEW+'?'+urllib.parse.urlencode([('select',','.join(business.FIELDS)),('day','gte.'+str(a)),('day','lte.'+str(b)),('order','day.asc'),('limit','367')])
    rows=_get(url,{'apikey':key,'Authorization':'Bearer '+token,'Accept':'application/json'})
    return {'format':FORMAT,'client':c['id'],'customer':business._scope(c)[1],'timezone':tz,'source':'crm_aggregate','period':[str(a),str(b)],'rows':rows}

def normalize(c,envelope):
    if not isinstance(envelope,dict) or set(envelope)!={'format','client','customer','timezone','source','period','rows'} or envelope['format']!=FORMAT or envelope['client']!=c['id'] or envelope['customer']!=business._scope(c)[1] or envelope['source'] not in ('crm_aggregate','consolidated'):
        raise e.Problem('Contrato agregado o cuenta incorrectos.')
    p=envelope['period']
    if not isinstance(p,list) or len(p)!=2:raise e.Problem('Periodo inválido.')
    a,b=_period(*p)
    body={k:envelope[k] for k in ('source','timezone','rows')}
    _,_,_,data=business._batch(c,body)
    if any(not str(a)<=r['day']<=str(b) for r in data):raise e.Problem('Cohorte fuera del periodo solicitado.')
    covered={r['day'] for r in data}
    missing=[str(a+timedelta(days=i)) for i in range((b-a).days+1) if str(a+timedelta(days=i)) not in covered]
    body['rows']=data
    return body,missing

def from_file(c,path):
    path=Path(path)
    if path.stat().st_size>500000:raise e.Problem('Exportación demasiado grande.')
    try:obj=json.loads(path.read_text(encoding='utf-8-sig'))
    except (ValueError,UnicodeError):raise e.Problem('Exportación JSON inválida.') from None
    normalize(c,obj)
    return obj

def preview(db,c,envelope):
    body,missing=normalize(c,envelope)
    p=business.preview(db,c,body)
    p['missing_days']=missing
    p['business_fingerprint']=p['fingerprint']
    p['fingerprint']=business._hash([envelope['format'],envelope['period'],p['fingerprint'],missing])
    return p

def commit(db,c,envelope,fingerprint,reviewed):
    p=preview(db,c,envelope)
    if fingerprint!=p['fingerprint'] or reviewed is not True:raise e.Problem('Revisa la vista previa exacta; el origen puede haber cambiado.')
    body,_=normalize(c,envelope)
    return {**business.commit(db,c,{**body,'fingerprint':p['business_fingerprint'],'reviewed':True}),'missing_days':p['missing_days']}
