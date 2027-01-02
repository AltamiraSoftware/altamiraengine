"""Stateless, explicit AI provider selection. No provider-owned conversation IDs."""
from dataclasses import dataclass,field
import hashlib,json,re
from urllib.parse import urlsplit,urlunsplit
from altamira.core import engine as e
from altamira.ai import ai_usage

@dataclass(frozen=True)
class Provider:
    name:str
    model:str
    endpoint:str
    key:str=field(repr=False)
    fallback:str=''
    tools:bool=True
    max_output:int=8000
    timeout:int=120
    effort:str='off'
    token_parameter:str='max_tokens'
    require_parameters:bool=True

    def binding(self):
        # No secret is stored; an endpoint/model/fallback change requires renewed
        # scheduled consent. Interactive configuration is operator-controlled.
        return hashlib.sha256(json.dumps([self.name,self.endpoint,self.model,self.fallback,self.tools,self.token_parameter,self.require_parameters]).encode()).hexdigest()

    def ask(self,messages,payload=None,*,selected=None,synthesis=False,continuity=None,metrics=None,clean_retry=False):
        from altamira.evidence.context_service import outbound_messages
        payload=dict(payload or {})
        if set(payload)-{'tools','tool_choice'}:raise e.Problem('Parámetros de IA no autorizados.')
        if not self.tools:payload={}
        if self.name!='openrouter':payload.pop('tool_choice',None) # default auto, compatible servers differ
        if selected and selected not in (self.model,self.fallback):raise e.Problem('Modelo no configurado para este proveedor.')
        data={'model':selected or self.model,'messages':outbound_messages(messages),self.token_parameter:self.max_output,**payload}
        if continuity is not None and not synthesis and payload.get('tools'):
            continuity.attach(self,selected or self.model,messages,data['messages'],payload)
        headers={'Authorization':'Bearer '+self.key} if self.key else {}
        if self.name=='openrouter':
            data['provider']={'data_collection':'deny','zdr':True}
            if payload.get('tools'):data['provider']['require_parameters']=self.require_parameters
            headers['X-Title']='Altamira Marketing Engine'
            if self.effort!='off':data['reasoning']={'effort':'minimal','exclude':True} if synthesis or clean_retry else {'effort':self.effort}
        # Never pass cloud credentials to a local or alternate provider; never
        # allow HTTP redirects or automatic proxying of prompts.
        if metrics is not None:metrics.update(ai_usage.request_metrics(data))
        response=e.request(self.endpoint,data,headers,timeout=self.timeout,strict_destination=True)
        if metrics is not None:metrics.update(ai_usage.usage_metrics(response))
        return response

def _integer(name,default,low,high):
    raw=e.env(name)
    if not raw:return default
    if not raw.isdigit() or not low<=int(raw)<=high:raise e.Problem('Valor inválido en '+name+'.')
    return int(raw)

def _endpoint(raw,local):
    try:
        p=urlsplit(raw.rstrip('/'))
        if p.username or p.password or p.query or p.fragment or not p.hostname or p.port==0:
            raise ValueError()
        if not re.fullmatch(r'(?:/[a-zA-Z0-9._~-]+)*',p.path) or any(x in ('.','..') for x in p.path.split('/')):
            raise ValueError()
        if local:
            if p.scheme not in ('http','https') or p.hostname not in ('localhost','127.0.0.1','::1'):raise ValueError()
            host='127.0.0.1' if p.hostname=='localhost' else ('[::1]' if p.hostname=='::1' else p.hostname)
            netloc=host+(':'+str(p.port) if p.port else '')
        else:
            if p.scheme!='https' or not re.fullmatch(r'[A-Za-z0-9.-]+',p.hostname) or p.hostname in ('localhost','127.0.0.1'):
                raise ValueError()
            netloc=p.netloc
        path=p.path.rstrip('/')
        if path.endswith('/chat/completions'):raise ValueError()
        return urlunsplit((p.scheme,netloc,path+'/chat/completions','',''))
    except (ValueError,TypeError):
        raise e.Problem('AI_BASE_URL inválida. Usa base loopback local o HTTPS remoto, sin claves, consultas ni /chat/completions.') from None

def configured():
    name=(e.env('AI_PROVIDER') or 'openrouter').lower()
    if name not in ('openrouter','local','compatible'):raise e.Problem('AI_PROVIDER debe ser openrouter, local o compatible.')
    tools=(e.env('AI_TOOLS') or 'true').lower()
    if tools not in ('true','false'):raise e.Problem('AI_TOOLS debe ser true o false.')
    if name=='openrouter':
        key=e.need('OPENROUTER_API_KEY');model=e.env('AI_MODEL') or e.need('OPENROUTER_MODEL')
        endpoint='https://openrouter.ai/api/v1/chat/completions'
        fallback=e.env('AI_FALLBACK_MODEL') or e.env('OPENROUTER_FALLBACK_MODEL')
        effort=e.env('OPENROUTER_REASONING_EFFORT') or 'low'
        if effort not in ('off','minimal','low','medium','high'):raise e.Problem('OPENROUTER_REASONING_EFFORT inválido.')
    else:
        model=e.need('AI_MODEL');key=e.env('AI_LOCAL_API_KEY') if name=='local' else e.env('AI_API_KEY');fallback=e.env('AI_FALLBACK_MODEL');effort='off'
        if name=='compatible' and e.env('AI_ALLOW_REMOTE_COMPATIBLE').lower()!='true':
            raise e.Problem('Para un proveedor HTTPS alternativo confirma AI_ALLOW_REMOTE_COMPATIBLE=true en .env; enviará contexto autorizado.')
        if name=='compatible' and not key:raise e.Problem('Falta AI_API_KEY del proveedor compatible.')
        endpoint=_endpoint(e.env('AI_BASE_URL') or ('http://127.0.0.1:11434/v1' if name=='local' else ''),name=='local')
    if len(model)>200 or len(fallback)>200 or any(ord(ch)<32 for ch in model+fallback):raise e.Problem('Identificador de modelo inválido.')
    param=e.env('AI_TOKEN_PARAMETER') or 'max_tokens'
    if param not in ('max_tokens','max_completion_tokens'):raise e.Problem('AI_TOKEN_PARAMETER inválido.')
    required=(e.env('OPENROUTER_REQUIRE_PARAMETERS') or 'true').lower() if name=='openrouter' else 'true'
    if required not in ('true','false'):raise e.Problem('OPENROUTER_REQUIRE_PARAMETERS debe ser true o false.')
    return Provider(name,model,endpoint,key,fallback,tools=='true',
                    _integer('AI_MAX_OUTPUT_TOKENS',2500 if name=='local' else 8000,256,16000),
                    _integer('AI_TIMEOUT_SECONDS',180 if name=='local' else 120,15,600),effort,param,required=='true')

def public_status():
    try:
        p=configured()
        return {'configured':True,'provider':p.name,'model':p.model,'tools':p.tools,'local':p.name=='local'}
    except e.Problem as ex:
        return {'configured':False,'provider':(e.env('AI_PROVIDER') or 'openrouter')[:20],'model':'','tools':False,'local':False,'detail':str(ex)}
