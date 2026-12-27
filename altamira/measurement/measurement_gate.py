"""Operator-declared lead actions, bound to account/measurement configuration.

This is a local execution gate, not certification of actual received leads.
Google goal configuration and enabled primary actions are re-read before
delegation; custom goals are deliberately outside the automated scope.
"""
import hashlib,json,re
from altamira.core import engine as e

LEAD_CATEGORIES={'SUBMIT_LEAD_FORM','BOOK_APPOINTMENT','QUALIFIED_LEAD','CONVERTED_LEAD','PHONE_CALL_LEAD','CONTACT'}
_RESOURCE=re.compile(r'customers/[0-9]{10}/conversionActions/[0-9]{1,20}')

def resources(values):
    if not isinstance(values,list) or len(values)>30 or any(not isinstance(v,str) or not _RESOURCE.fullmatch(v) for v in values):
        raise e.Problem('Introduce nombres de recurso completos de conversiones Ads (máximo 30).')
    return sorted(set(values))

def binding(c,actions):
    customer=e.customer(c)
    return hashlib.sha256(json.dumps([customer,c.get('domain','').lower(),str(c.get('ga4_property','')),str(c.get('gtm_account','')),str(c.get('gtm_container','')),sorted(actions)],ensure_ascii=True,separators=(',',':')).encode()).hexdigest()

def ready(c):
    try:
        approved=resources(c.get('approved_lead_actions',[]))
        return c.get('verified_measurement') is True and bool(approved) and c.get('measurement_binding')==binding(c,approved)
    except e.Problem:return False

def declare(c,actions,verified):
    approved=resources(actions)
    if verified is not True:return {'verified_measurement':False,'approved_lead_actions':approved,'measurement_binding':''}
    if not approved:raise e.Problem('Selecciona las acciones Ads de lead real que has comprobado antes de certificar la medición.')
    return {'verified_measurement':True,'approved_lead_actions':approved,'measurement_binding':binding(c,approved)}

def valid_goal_pair(g):
    return isinstance(g,dict) and all(isinstance(g.get(k),str) and g[k] and g[k] not in ('UNKNOWN','UNSPECIFIED') for k in ('category','origin'))

def complete_goals(goals):
    # Unknown fields, duplicates and malformed values cannot silently become
    # non-biddable. Only the live reader normalizes a documented default.
    return (bool(goals) and all(valid_goal_pair(g) and type(g.get('biddable')) is bool for g in goals)
            and len({(g['category'],g['origin']) for g in goals})==len(goals))

def check(c,target,read):
    if not ready(c):raise e.Problem('Medición no confirmada para la cuenta y las acciones Ads actuales. Revisa el perfil.')
    config=read(c,'goal_config')
    matched=[r.get('conversionGoalCampaignConfig',{}) for r in config if r.get('conversionGoalCampaignConfig',{}).get('campaign')==target]
    if len(config)>=500 or len(matched)!=1 or matched[0].get('customConversionGoal') or matched[0].get('goalConfigLevel') not in ('CUSTOMER','CAMPAIGN'):
        raise e.Problem('Configuración de objetivos de campaña incompleta o personalizada; revisión manual.')
    customer_level=matched[0]['goalConfigLevel']=='CUSTOMER'
    rows=read(c,'account_goals' if customer_level else 'goals')
    key='customerConversionGoal' if customer_level else 'campaignConversionGoal'
    if len(rows)>=(100 if customer_level else 500):raise e.Problem('Objetivos posiblemente truncados.')
    goals=[r.get(key,{}) for r in rows if customer_level or r.get(key,{}).get('campaign')==target]
    if not complete_goals(goals):raise e.Problem('Inventario de objetivos incompleto, duplicado o con campos no confirmados.')
    pairs={(g.get('category'),g.get('origin')) for g in goals if g.get('biddable') is True}
    if not pairs or any(a not in LEAD_CATEGORIES or not b or b in ('UNKNOWN','UNSPECIFIED') for a,b in pairs):
        raise e.Problem('La campaña puja por objetivos sin validar, no comerciales o desconocidos.')
    rows=e.report(c,'conversions')
    if len(rows)>=100:raise e.Problem('Acciones de conversión posiblemente truncadas.')
    approved=set(resources(c['approved_lead_actions']))
    observed=set();matched_pairs=set()
    for row in rows:
        a=row.get('conversionAction',{})
        pair=(a.get('category'),a.get('origin'))
        # Only enabled primary actions in biddable category/origin pairs.
        if a.get('status')!='ENABLED' or a.get('primaryForGoal') is not True:continue
        if not pair[0] or not pair[1]:raise e.Problem('Acción primaria de origen o categoría no verificable.')
        if pair not in pairs:continue
        resource=a.get('resourceName')
        if resource not in approved or resource in observed:raise e.Problem('Acción primaria pujable no confirmada o duplicada. Revisa los IDs de lead.')
        observed.add(resource);matched_pairs.add(pair)
    if not observed or matched_pairs!=pairs:raise e.Problem('No hay correspondencia completa entre objetivos pujables y acciones de lead confirmadas.')
    return {'goal_level':matched[0]['goalConfigLevel'],'approved_actions':sorted(observed)}
