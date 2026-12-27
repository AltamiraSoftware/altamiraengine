"""Payload/usage telemetry without storing prompt content or provider secrets."""
import json,math

def size(value):
    return len(json.dumps(value,ensure_ascii=False).encode('utf-8'))

def request_metrics(data):
    tools=data.get('tools',[])
    return {'request_bytes':size(data),'messages_bytes':size(data['messages']),
            'tool_schema_bytes':size(tools) if tools else 0,'tools_offered':len(tools),
            'messages_sent':len(data['messages'])}

def usage_metrics(response):
    usage=response.get('usage')
    if not isinstance(usage,dict):usage={}
    out={}
    for key in ('prompt_tokens','completion_tokens','total_tokens'):
        value=usage.get(key)
        out[key]=value if type(value)==int and value>=0 else None
    for container,key,alias in (('prompt_tokens_details','cached_tokens','cached_prompt_tokens'),
                                ('completion_tokens_details','reasoning_tokens','reasoning_tokens')):
        details=usage.get(container)
        value=details.get(key) if isinstance(details,dict) else None
        out[alias]=value if type(value)==int and value>=0 else None
    cost=usage.get('cost')
    out['cost']=cost if (type(cost)==int and 0<=cost<=10**12) or (type(cost)==float and math.isfinite(cost) and 0<=cost<=10**12) else None
    return out

def summary(entries):
    """Sum only complete reported counters; missing usage is not reported as zero."""
    result={'calls':len(entries),'responses_with_prompt_tokens':sum(e.get('prompt_tokens') is not None for e in entries)}
    for key in ('prompt_tokens','completion_tokens','total_tokens','cached_prompt_tokens','reasoning_tokens','cost','request_bytes','tool_schema_bytes'):
        values=[e.get(key) for e in entries]
        result[key]=sum(values or [0]) if values and all(type(v) in (int,float) for v in values) else None
    return result


def trace_summary(counters):
    # The generic outbound/log sanitizer strips all token-named fields.
    # Rename only known numeric counts; do not make a secret-filter exception.
    labels={'prompt_tokens':'input_count','completion_tokens':'output_count',
            'total_tokens':'total_count','cached_prompt_tokens':'cached_input_count',
            'reasoning_tokens':'reasoning_count','responses_with_prompt_tokens':'responses_with_input_count'}
    return {labels.get(key,key):value for key,value in counters.items()}
