"""Ephemeral continuation of provider-generated protocol fields.

Never used for persisted chat, tool evidence, final synthesis or a different
provider/model. Provider blocks are opaque to the agent; the local executor
only interprets validated native function calls.
"""
from copy import deepcopy
import json,re
from altamira.core import engine as e

MAX_BYTES=1_000_000

class ContinuityError(e.Problem):
    """Fail closed without echoing any provider fields."""
    CAUSES={'unsafe_text','credential_match','size_limit','replay_mismatch','foreign_turn','invalid_metadata'}
    def __init__(self, message, *, cause='invalid_metadata', rule=''):
        super().__init__(message)
        self.cause = cause if cause in self.CAUSES else 'invalid_metadata'
        self.rule = rule if isinstance(rule,str) and re.fullmatch(r'[a-z0-9_]{1,40}',rule) else ''

def _google_signature(obj):
    extra=obj.get('extra_content')
    google=extra.get('google') if isinstance(extra,dict) else None
    if not isinstance(google,dict) or 'thought_signature' not in google:return {}
    value=google['thought_signature']
    if not isinstance(value,str) or not value:raise ContinuityError('Metadatos de continuidad del proveedor inválidos.',cause='invalid_metadata',rule='thought_signature')
    return {'extra_content':{'google':{'thought_signature':value}}}

def _require_safe_text(value):
    from altamira.evidence.context_service import sanitize,phone_only_redaction
    if not isinstance(value,str):
        raise ContinuityError('Continuidad de IA bloqueada por datos no aptos para reenvío. Se utilizará una síntesis limpia.',cause='unsafe_text',rule='reasoning_text')
    scrubbed=sanitize(value)
    if scrubbed==value or phone_only_redaction(value):return
    raise ContinuityError('Continuidad de IA bloqueada por datos no aptos para reenvío. Se utilizará una síntesis limpia.',cause='unsafe_text',rule='reasoning_text')

def _fields(message,provider):
    fields=_google_signature(message)
    # OpenRouter prefers the ordered reasoning_details array over aliases.
    # Otherwise use the single returned field recognized by the provider.
    details=message.get('reasoning_details')
    if provider.name=='openrouter' and details is not None:
        if not isinstance(details,list) or any(not isinstance(x,dict) for x in details):
            raise ContinuityError('Metadatos de continuidad del proveedor inválidos.',cause='invalid_metadata',rule='thought_signature')
        if details:
            for block in details:
                for k in ('text','summary'):
                    if k in block and block[k] is not None:_require_safe_text(block[k])
            fields['reasoning_details']=deepcopy(details)
    if 'reasoning_details' not in fields:
        keys=('reasoning','reasoning_content') if provider.name=='openrouter' else ('reasoning_content',)
        for k in keys:
            value=message.get(k)
            if value is not None and value!='':
                _require_safe_text(value);fields[k]=value;break
    return fields

def _same_json(raw,scrubbed):
    try:return json.loads(raw)==json.loads(scrubbed)
    except (ValueError,TypeError):return raw==scrubbed

class TurnContinuity:
    def __init__(self,provider):
        self._provider=provider
        self._model=provider.model
        self._entries=[]
        self._size=0

    def capture(self,message,visible):
        """Called only for a valid current provider response kept in this loop."""
        fields=_fields(message,self._provider)
        calls=message.get('tool_calls') or []
        per_call=[_google_signature(call) for call in calls]
        if not fields and not any(per_call):return
        raw=json.dumps([fields,per_call],ensure_ascii=False,allow_nan=False)
        from altamira.evidence.context_service import configured_sensitive_values
        secrets=configured_sensitive_values()
        def contains_secret(value):
            if isinstance(value,str):return any(secret in value for secret in secrets)
            if isinstance(value,dict):return any(contains_secret(k) or contains_secret(v) for k,v in value.items())
            if isinstance(value,list):return any(contains_secret(v) for v in value)
            return False
        if contains_secret([fields,per_call]):
            raise ContinuityError('Continuidad de IA bloqueada por coincidencia con una credencial configurada.',cause='credential_match',rule='configured_secret')
        size=len(raw.encode())
        if self._size+size>MAX_BYTES:raise ContinuityError('Continuidad de IA demasiado extensa; se utilizará una síntesis limpia.',cause='size_limit',rule='max_bytes')
        self._size+=size
        # Keep association by object identity, not tool id or historical text.
        self._entries.append((visible,fields,per_call,deepcopy(calls),message.get('content')))

    def attach(self,provider,model,source,wire,payload):
        if provider is not self._provider or model!=self._model or not payload.get('tools'):
            raise ContinuityError('Continuidad de IA fuera de su proveedor, modelo o turno de herramientas.',cause='foreign_turn',rule='provider_or_model')
        by_object={id(original):(original,fields,per_call,calls,content)
                   for original,fields,per_call,calls,content in self._entries}
        for original,target in zip(source,wire,strict=True):
            entry=by_object.get(id(original))
            if not entry or entry[0] is not original:continue
            _,fields,per_call,calls,content=entry
            if target['role']!='assistant' or len(target.get('tool_calls',[]))!=len(calls):
                raise ContinuityError('Historial de continuidad de IA no coincide.',cause='replay_mismatch',rule='assistant_shape')
            # Exact signed arguments are replayed only if the existing privacy
            # scrubber did not remove/change their semantic content.
            for old,new,extra in zip(calls,target.get('tool_calls',[]),per_call,strict=True):
                arg=old['function']['arguments']
                if (old['id']!=new['id'] or old['function']['name']!=new['function']['name']
                        or not _same_json(arg,new['function']['arguments'])):
                    raise ContinuityError('Continuidad de IA interrumpida por argumentos modificados o redactados.',cause='replay_mismatch',rule='tool_arguments')
                new['function']['arguments']=arg
                new.update(deepcopy(extra))
            if isinstance(content,str):
                # text_content() strips leading/trailing whitespace only.
                if content.strip()!=target['content'].strip():
                    raise ContinuityError('Continuidad de IA interrumpida por contenido redactado.',cause='replay_mismatch',rule='message_content')
                target['content']=content
            elif content is None and not target['content']:target['content']=None
            elif not isinstance(content,str):
                raise ContinuityError('Formato de contenido no compatible con continuidad de IA.',cause='invalid_metadata',rule='content_shape')
            target.update(deepcopy(fields))
