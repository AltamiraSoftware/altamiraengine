"""Encrypted, allowlisted recovery of local account wiring, never credentials.

Restore into a *new* directory for human review, never the active installation.
No free-text profile notes, provider endpoints, research or OAuth secrets.
"""
import argparse
import getpass
import json
import os
import re
from pathlib import Path

from altamira.ops import backup
from altamira.core import engine as e
from altamira.ads import optimization as o
from altamira.measurement import measurement_gate as mg

MAGIC=b'ALTAMIRA-CONFIG-1\x00'
MAX_BYTES=1024*1024
FLAGS={'ALLOW_ADS_WRITE':'false','ALLOW_MEASUREMENT_WRITE':'false',
       'ALLOW_GTM_PUBLISH':'false','ALLOW_BROWSER':'false','AI_ALLOW_REMOTE_COMPATIBLE':'false'}
BASE_FIELDS=('id','name','domain','sector','location','services','monthly_cap','geo_ids')


def _digits(value,pattern):
    value=str(value or '')
    if value and not re.fullmatch(pattern,value):
        raise ValueError('Identificador de configuración inválido.')
    return value


def _profile(raw,baseline):
    # Identity/copy comes from the reviewed committed baseline, not arbitrary
    # free text in a local profile. Restore wiring and typed business limits.
    c={k:baseline[k] for k in BASE_FIELDS}
    domain=raw.get('domain',c['domain'])
    if not isinstance(domain,str) or not re.fullmatch(r'[A-Za-z0-9.-]+\.[A-Za-z]{2,}',domain):
        raise ValueError('Dominio de cliente inválido.')
    c['domain']=domain.lower()
    for name in ('monthly_cap','target_cpa'):
        value=raw.get(name,c.get(name))
        c[name]=float(e.money(value,name)) if value is not None else None
    geo=raw.get('geo_ids',[])
    if not isinstance(geo,list) or len(geo)>20:raise ValueError('IDs geográficos inválidos.')
    c['geo_ids']=list(dict.fromkeys(_digits(x,r'[0-9]{1,20}') for x in geo))
    if '' in c['geo_ids']:raise ValueError('ID geográfico vacío.')
    for field in ('ga4_property','gtm_account','gtm_container'):
        c[field]=_digits(raw.get(field),r'[0-9]{1,32}')
    if bool(c['gtm_account'])!=bool(c['gtm_container']):raise ValueError('IDs GTM incompletos.')
    site=raw.get('gsc_site','')
    root=domain.lower().removeprefix('www.')
    if site not in ('','sc-domain:'+root,'https://'+root+'/','https://www.'+root+'/'):
        raise ValueError('Propiedad GSC no corresponde al dominio.')
    c['gsc_site']=site
    urls=raw.get('landing_urls',[])
    if not isinstance(urls,list) or len(urls)>8:raise ValueError('Landings inválidas.')
    # Same exact HTTPS/domain rules as the application, no query/fragment.
    c['landing_urls']=[o.landing(c,url) for url in urls]
    for field,lo,hi,default in [('conversion_lag_days',0,30,3),('min_clicks',5,500,30)]:
        value=raw.get(field,default)
        if type(value) is not int or not lo<=value<=hi:raise ValueError('Límite de perfil inválido.')
        c[field]=value
    c['approved_lead_actions']=mg.resources(raw.get('approved_lead_actions',[]))
    c['verified_measurement']=False
    c['measurement_binding']=''
    return c


def snapshot(current,baseline,env):
    if not isinstance(current,list) or not isinstance(baseline,list):
        raise ValueError('Configuración de clientes inválida.')
    base={c['id']:c for c in baseline}
    if not base or any(not re.fullmatch(r'[a-z][a-z0-9_]{0,30}',ident) for ident in base):
        raise ValueError('Identificador de cliente inválido.')
    indexed={c['id']:c for c in current}
    if len(indexed)!=len(current) or set(indexed)!=set(base):
        raise ValueError('Los clientes no coinciden con la plantilla de esta instalación; revisa manualmente.')
    clients=[_profile(indexed[ident],c) for ident,c in base.items()]
    variables=dict(FLAGS)
    variables['GOOGLE_ADS_API_VERSION']=_digits(env('GOOGLE_ADS_API_VERSION') or 'v26',r'v[0-9]{1,3}')
    variables['GOOGLE_ADS_LOGIN_CUSTOMER_ID']=_digits((env('GOOGLE_ADS_LOGIN_CUSTOMER_ID') or '').replace('-',''),r'[0-9]{10}')
    for ident in base:
        prefix=ident.upper()
        variables[prefix+'_ADS_CUSTOMER_ID']=_digits((env(prefix+'_ADS_CUSTOMER_ID') or '').replace('-',''),r'[0-9]{10}')
        variables[prefix+'_BUSINESS_SUPABASE_PROJECT_REF']=_digits(env(prefix+'_BUSINESS_SUPABASE_PROJECT_REF'),r'[a-z0-9]{20}')
    return {'version':1,'clients':clients,'env':variables}


def _encode(data,password):
    AESGCM,_=backup.crypto()
    plain=json.dumps(data,ensure_ascii=False,allow_nan=False).encode()
    if len(plain)>MAX_BYTES:raise ValueError('Configuración demasiado grande.')
    salt=os.urandom(16);nonce=os.urandom(12);header=MAGIC+salt+nonce
    return header+AESGCM(backup.key(password,salt)).encrypt(nonce,plain,header)


def _write(dest,raw):
    fd=os.open(dest,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    try:
        with os.fdopen(fd,'wb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
    except BaseException:
        os.unlink(dest);raise


def create(destination,password,*,current,baseline,env):
    _write(destination,_encode(snapshot(current,baseline,env),password))


def _read(source,password,baseline):
    AESGCM,_=backup.crypto()
    path=Path(source)
    if path.stat().st_size>MAX_BYTES+1024:raise ValueError('Copia de configuración demasiado grande.')
    raw=path.read_bytes();n=len(MAGIC)
    if not raw.startswith(MAGIC) or len(raw)<n+44:raise ValueError('Formato de configuración inválido.')
    header=raw[:n+28];salt=raw[n:n+16];nonce=raw[n+16:n+28]
    data=json.loads(AESGCM(backup.key(password,salt)).decrypt(nonce,raw[n+28:],header))
    if not isinstance(data,dict) or data.get('version')!=1 or not isinstance(data.get('env'),dict):
        raise ValueError('Versión de configuración no admitida.')
    # Rebuild the allowlist and force safety flags even when restoring.
    return snapshot(data['clients'],baseline,lambda k:data['env'].get(k,''))


def verify(source,password,baseline):
    _read(source,password,baseline)
    return True


def restore(source,destination,password,baseline):
    data=_read(source,password,baseline)
    dest=Path(destination)
    # No existing directory, symlink or active installation can be overwritten.
    dest.mkdir(mode=0o700,parents=False,exist_ok=False)
    try:
        _write(dest/'clients.local.json',json.dumps(data['clients'],ensure_ascii=False,indent=2).encode()+b'\n')
        line='# Revisar y fusionar manualmente con .env; no contiene credenciales.\n'
        _write(dest/'.env.restore.example',(line+'\n'.join(k+'='+v for k,v in sorted(data['env'].items()))+'\n').encode())
    except BaseException:
        for name in ('clients.local.json','.env.restore.example'):
            (dest/name).unlink(missing_ok=True)
        dest.rmdir()
        raise


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['create','verify','restore'])
    parser.add_argument('file',type=Path)
    parser.add_argument('--destination',type=Path)
    args=parser.parse_args()
    if args.action=='restore' and not args.destination:parser.error('Indica un directorio nuevo con --destination.')
    password=getpass.getpass('Frase de contraseña de la copia: ')
    try:
        baseline=json.loads((e.ROOT/'config/clients.json').read_text(encoding='utf-8'))
        if args.action=='create':
            if password!=getpass.getpass('Repite la frase: '):raise ValueError('Las frases no coinciden.')
            create(args.file,password,current=e.clients(),baseline=baseline,env=e.env)
            print('Copia cifrada de configuración permitida creada; sin credenciales.')
        elif args.action=='verify':
            verify(args.file,password,baseline);print('Configuración autenticada y validada.')
        else:
            restore(args.file,args.destination,password,baseline)
            print('Configuración en directorio nuevo; revisa y vuelve a autorizar medición y escrituras. No se modificó la instalación.')
    except Exception:
        # Field values and cryptographic failures are never printed.
        parser.exit(1,'No se completó: revisa la contraseña, la plantilla, los IDs y que el destino no exista.\n')


if __name__=='__main__':main()
