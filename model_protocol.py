"""Recognize malformed model tool output without ever turning text into commands."""
import re
import unicodedata

# NFKC maps fullwidth bars used in some leaked tool templates to ASCII.
# These are delimiters, not ordinary mentions of tool names.
_MARKUP=re.compile(r'<\s*(?:\\?/\s*)?\|\s*(?:DSML|tool_calls?_section_(?:begin|end)|tool_call_(?:begin|end)|function_call)\s*\|'
                   r'|<\s*/?\s*(?:tool_call(?:s)?|tool_use|function_call)\b'
                   r'|\[TOOL_CALLS\]|<\s*function\s*=',re.I)

def has_tool_markup(text):
    return isinstance(text,str) and bool(_MARKUP.search(unicodedata.normalize('NFKC',text)))

def text_content(message):
    content=message.get('content')
    if isinstance(content,str):return content.strip()
    if isinstance(content,list):
        return '\n'.join(x['text'] for x in content if isinstance(x,dict) and x.get('type') in ('text','output_text') and isinstance(x.get('text'),str)).strip()
    return ''

def protocol_issue(message,finish):
    if not isinstance(message,dict):return 'Mensaje del proveedor inválido.'
    if has_tool_markup(text_content(message)):
        return 'El proveedor devolvió marcadores internos de herramientas en texto, no llamadas estructuradas.'
    calls=message.get('tool_calls')
    if message.get('function_call') or (finish in ('tool_calls','function_call') and not calls):
        return 'El proveedor indicó una llamada sin herramientas estructuradas válidas.'
    if calls is not None and (not isinstance(calls,list) or len(calls)>12 or any(
        not isinstance(call,dict) or not isinstance(call.get('id'),str) or not call['id']
        or call.get('type','function')!='function' or not isinstance(call.get('function'),dict)
        or not isinstance(call['function'].get('name'),str) or not call['function']['name']
        or not isinstance(call['function'].get('arguments'),str) for call in calls)):
        return 'Respuesta de herramientas inválida o demasiado extensa.'
    if calls and len({call['id'] for call in calls})!=len(calls):
        return 'El proveedor repitió identificadores de llamadas en un mismo mensaje.'
    return None
