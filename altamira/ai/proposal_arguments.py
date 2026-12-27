"""Decode a native tool argument without interpreting prose as a command."""
import json
from altamira.core import engine as e
from altamira.ads import optimization as o

FIELDS={'title','objective','evaluation','actions'}
ACTION_FIELDS={'type','target','reason','text','match','daily_eur','strategy','target_cpa','landing','headlines','descriptions','name','cpc_eur'}|o.aa.FIELDS|o.ca.FIELDS

def parse(c,args):
    if not isinstance(args,dict) or set(args)!={'plan'}:
        raise e.Problem('propose_changes requiere exactamente {"plan": {"title": ..., "objective": ..., "evaluation": ..., "actions": [...]}}.')
    plan=args['plan']
    # Some compatible providers serialize nested objects as a JSON string.
    # Decode once, purely as JSON. No markdown extraction, coercion or guess.
    if isinstance(plan,str):
        if len(plan)>45000:raise e.Problem('plan excede el tamaño autorizado.')
        try:plan=json.loads(plan)
        except (ValueError,TypeError):
            raise e.Problem('plan debe ser un objeto JSON; no texto libre ni Markdown.') from None
    if not isinstance(plan,dict) or set(plan)!=FIELDS:
        raise e.Problem('plan debe incluir exactamente title, objective, evaluation y actions; no contenido narrativo.')
    if not isinstance(plan['actions'],list) or not 1<=len(plan['actions'])<=20:
        raise e.Problem('plan.actions necesita de 1 a 20 operaciones concretas. Si ninguna es justificable, explica los pasos sin fabricar un borrador.')
    for i,action in enumerate(plan['actions'],1):
        if not isinstance(action,dict) or set(action)-ACTION_FIELDS or not {'type','target','reason'}<=set(action):
            raise e.Problem(f'plan.actions[{i-1}] requiere type, target, reason y solo campos soportados por el esquema.')
    return o.action_plan(c,plan)
