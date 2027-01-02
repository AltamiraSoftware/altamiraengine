"""Fresh, read-only measurement audit independent of the language model.

Describe effective goal configuration, not actual lead quality or authorization.
The execution gate rechecks complete live goal data separately.
"""
import re
from datetime import datetime, timezone

from altamira.ai import tool_router as routing
from altamira.core import engine as e
from altamira.ads import optimization as o
from altamira.evidence import integrated_audit as integrated
from altamira.measurement import measurement as measurement_api
from altamira.measurement import measurement_gate as mg
from altamira.evidence.context_service import sanitize

CAPS={'campaign_config':500,'goal_config':500,'goals':500,'account_goals':100,'conversions':100}


def requested(text):
    n=integrated.normalize(text)
    if routing.excludes_measurement(text) or re.search(r'\b(?:inventario (?!de (?:acciones|conversiones|objetivos|eventos))|presupuestos?|recomendaciones|remarketing|techo|estado (?:real |actual )?de (?:mis |las )?campanas|anuncios?|negativas?|rendimiento|gasto|segmentacion)\b',n):return False
    return (integrated.read_only(text) and bool(re.search(r'\b(?:auditoria|audita|diagnostico|diagnostica|revisa|comprueba)\b',n))
            and bool(re.search(r'\b(?:medicion|conversiones|objetivos efectivos)\b',n))
            and bool(re.search(r'\b(?:ads|campanas?|ga4|medicion)\b',n))
            and not bool(re.search(r'\b(?:seo|gsc|search console|keywords|palabras clave|rsa)\b',n)))


def pair(row):
    return row.get('category'),row.get('origin')


def goal_rows(goals,actions):
    result=[]
    for g in goals:
        category,origin=pair(g)
        primaries=[{'resourceName':a.get('resourceName'),'name':a.get('name')} for a in actions
                   if pair(a)==(category,origin) and a.get('status')=='ENABLED' and a.get('primaryForGoal') is True]
        state=('not_biddable' if g.get('biddable') is False else 'unknown' if g.get('biddable') is not True else
               'biddable_primary' if primaries else 'biddable_without_enabled_primary')
        result.append({'category':category,'origin':origin,'biddable':g.get('biddable'),'biddable_source':g.get('biddableSource','explicit' if type(g.get('biddable')) is bool else 'unknown'),'state':state,'enabled_primaries':primaries})
    return result


def effective(c,m):
    data=m['data'];errors=m['errors'];actions=m['actions']
    missing={k for k in CAPS if k not in data or k in errors or len(data[k])>=CAPS[k]}
    account=goal_rows([r.get('customerConversionGoal',{}) for r in data.get('account_goals',[])],actions)
    result=[]
    for row in data.get('campaign_config',[]):
        cam=row.get('campaign',{});target=cam.get('resourceName')
        config=[r['conversionGoalCampaignConfig'] for r in data.get('goal_config',[])
                if r.get('conversionGoalCampaignConfig',{}).get('campaign')==target]
        entry={'campaign':{k:cam.get(k) for k in ('id','resourceName','name','status')},'goal_level':None,
               'goals':[],'issues':[],'effective_primary_actions':[],'review':'INCOMPLETE'}
        result.append(entry)
        if not target or 'goal_config' in missing or len(config)!=1:
            entry['issues'].append('Configuración de objetivos ausente, ambigua o limitada.');continue
        cfg=config[0];level=cfg.get('goalConfigLevel');entry['goal_level']=level
        if cfg.get('customConversionGoal'):
            entry['review']='CUSTOM_REVIEW';entry['issues'].append('Objetivo personalizado: puede incluir secundarias en puja; revisar manualmente.');continue
        source={'CUSTOMER':'account_goals','CAMPAIGN':'goals'}.get(level)
        if not source or source in missing or 'conversions' in missing or 'campaign_config' in missing:
            entry['issues'].append('Fuentes efectivas incompletas o posiblemente truncadas.');continue
        key='customerConversionGoal' if level=='CUSTOMER' else 'campaignConversionGoal'
        goals=[r.get(key,{}) for r in data[source] if level=='CUSTOMER' or r.get(key,{}).get('campaign')==target]
        entry['goals']=goal_rows(goals,actions)
        if not mg.complete_goals(goals):
            entry['issues'].append('Inventario de objetivos vacío, duplicado o con campos no confirmados.');continue
        primaries=[a for g in entry['goals'] if g['biddable'] is True for a in g['enabled_primaries']]
        entry['effective_primary_actions']=primaries
        for g in entry['goals']:
            if g['biddable'] is not True:continue
            label=f"{g['category']}/{g['origin']}"
            if g['state']=='biddable_without_enabled_primary':entry['issues'].append(label+': pujable sin primaria habilitada; revisar si debe excluirse, no promover proxies.')
            if g['category'] not in mg.LEAD_CATEGORIES or g['origin'] in ('UNKNOWN','UNSPECIFIED'):
                entry['issues'].append(label+': categoría/origen fuera de la automatización de leads.')
        if not primaries:entry['issues'].append('Sin acción primaria habilitada en objetivos pujables.')
        if any(not a.get('resourceName') for a in primaries):entry['issues'].append('Acción primaria sin recurso verificable.')
        if mg.ready(c) and any(a.get('resourceName') not in c['approved_lead_actions'] for a in primaries):
            entry['issues'].append('Primaria pujable que no está en la declaración del operador.')
        entry['review']='REVIEW_REQUIRED' if entry['issues'] else 'CONFIG_READ_OK'
    return {'campaigns':result,'account_goals':account,'incomplete_sources':sorted(missing),
            'note':'Configuración leída; no prueba recepción, atribución, calidad de leads ni autoriza ejecución.'}


def run(c,text,save_diagnosis,record_tool=None):
    dm=re.search(r'(\d{1,2})\s*dias',integrated.normalize(text))
    days=max(1,min(90,int(dm.group(1)))) if dm else 30
    stamp=datetime.now(timezone.utc).isoformat();r={'answer':'','trace':[],'plans':[],'changes':[],'audits':[],
        'completion':'local','model_info':[],'references':[],'read_only':True}
    def event(tool,status,out):
        out=sanitize(out);r['trace'].append({'tool':tool,'status':status,**({'detail':out.get('error')} if status=='error' else {})})
        if record_tool:record_tool(tool,status,out)
    m=o.measurement_audit(c,days)
    for k,fn in [('campaign_config',lambda:o.read(c,'campaign_config',days)),
                 ('ads_link',lambda:measurement_api.ads_link(c)),
                 ('auto_tagging',lambda:measurement_api.auto_tagging(c))]:
        try:m['data'][k]=fn()
        except e.Problem as ex:m['errors'][k]=sanitize(str(ex))
    s=integrated.measurement_summary(m)
    for k in ('campaign_config','ads_link','auto_tagging'):s['sources'][k]=integrated._source(m['data'],m['errors'],k)
    s['effective_goals']=sanitize(effective(c,m))
    s['ads_link']=m['data'].get('ads_link');s['auto_tagging']=m['data'].get('auto_tagging')
    s=sanitize(s)
    for k,status in s['sources'].items():
        event('measurement:'+k,'error' if status=='error' else 'ok' if status=='read_ok' else 'not_available',
              {'error':s['errors'].get(k,'No disponible')} if status=='error' else {'source':k,'status':status})
    for a in s['effective_goals']['campaigns']:
        event('effective_campaign_goals','ok',a)
    out=['## Auditoría de medición en vivo — solo lectura',f'Captura iniciada {stamp}. Ads: '+ ' → '.join(s['ads_period'])+'; GA4: '+' → '.join(s['ga4_period'])+'.',
         'Fuentes: '+ ' · '.join(f'{k}: {v}' for k,v in s['sources'].items())+'.','',
         '### Acciones Ads',f"Primarias habilitadas en la muestra: {s['enabled_primary_count']} · acciones recibidas: {s['action_count']}." if s['sources']['conversions']=='read_ok' else 'No se pudo leer el inventario de acciones; no equivale a cero conversiones.']
    for a in s['actions']:
        out.append(f"- {a.get('name','—')} · {'primaria' if a.get('primaryForGoal') is True else 'secundaria' if a.get('primaryForGoal') is False else 'optimización no informada'} · {a.get('status','—')} · {a.get('resourceName','recurso no informado')} · Ads: "+(str(a['observed']) if a.get('observed') is not None else 'sin fila en el desglose'))
    if s['action_count']>len(s['actions']):out.append('Lista textual limitada; consulta los datos guardados.')
    out+=['','### Objetivos efectivos y predeterminados']
    eg=s['effective_goals']
    if any(g['biddable_source']=='proto3_default_v26' for g in eg['account_goals']+[g for a in eg['campaigns'] for g in a['goals']]):
        out.append('En las lecturas v26, biddable omitido en un objetivo identificado se interpreta como false según ProtoJSON; la procedencia se guarda en cada fila. Valores nulos explícitos o datos históricos sin campo siguen sin verificar.')
    for g in eg['account_goals']:
        out.append(f"- Cuenta: {g['category']}/{g['origin']} · pujable: {g['biddable']} · primarias activas: {len(g['enabled_primaries'])}")
    for a in eg['campaigns'][:20]:
        out.append(f"\n**{a['campaign'].get('name')}** · {a['campaign'].get('status')} · nivel: {a['goal_level'] or 'no verificado'} · {a['review']}")
        for g in a['goals']:
            out.append(f"- {g['category']}/{g['origin']} · pujable: {g['biddable']} · primarias activas: "+(', '.join(str(x['name']) for x in g['enabled_primaries']) or 'ninguna'))
        for issue in a['issues']:out.append('- Revisar: '+issue)
    if len(eg['campaigns'])>20:out.append('Más campañas en el dataset paginado de objetivos efectivos.')
    if eg['incomplete_sources']:out.append('Cobertura incompleta/limitada: '+', '.join(eg['incomplete_sources'])+'.')
    out+=['','### GA4, Tag Manager y vinculación']
    if s['ga4'] and s['ga4']['schema_available']:
        ga=s['ga4'];out.append(f"Eventos GA4 agregados en {ga['rows']} filas (no son solicitudes únicas)."+(' Muestra parcial.' if ga['possibly_truncated'] or ga['unparsed_rows'] else ''))
        for a in ga['events']:out.append(f"- {a['event']}: {a['eventCount']} eventos, {a['keyEvents']} clave")
        if any(a['event']=='false' for a in ga['events']):out.append('El nombre de evento literal false requiere revisar la configuración de etiquetas; su causa no queda demostrada.')
    if s['ga4_key_events'] is not None:out.append('Eventos clave registrados (muestra): '+', '.join(str(v) for v in s['ga4_key_events']['names'])+'.')
    if s['gtm'] is not None:out.append('GTM publicado: '+str(s['gtm']['counts'])+'. No acredita disparo, consentimiento ni recepción.')
    if s['ads_link'] is not None:
        link=s['ads_link'];state={'direct_link_found':'direct_link_found (confirmada)', 'no_direct_link_found':'no_direct_link_found (no encontrada)', 'incomplete_or_ambiguous':'incomplete_or_ambiguous (no verificable)'}.get(link['status'],'no verificada');out.append('Vinculación directa propiedad GA4 ↔ cuenta Ads: '+state+'. La ausencia de vínculo directo no descarta uno a través de MCC.')
        if link.get('adsPersonalizationEnabled') is True:out.append('Personalización publicitaria habilitada en el vínculo directo; revisar restricciones del sector y privacidad.')
    if s['auto_tagging'] is not None:out.append('Etiquetado automático: '+{True:'habilitado',False:'deshabilitado',None:'no informado'}.get(s['auto_tagging'].get('enabled'),'no informado')+'.')
    if s['errors']:out.append('Incidencias de fuentes: '+'; '.join(k+': '+str(v) for k,v in s['errors'].items())+'.')
    out+=['','### Verificación y siguientes pasos',
          'Declaración de medición vinculada al perfil: '+('sí' if s['verified_measurement'] else 'no')+'.',
          'Comprueba una solicitud de prueba recibida una sola vez, los eventos de éxito y el consentimiento. Un evento GA4 sin fila Ads no implica un fallo de atribución (puede no proceder de publicidad).',
          'Revisa objetivos efectivos tanto CUSTOMER como CAMPAIGN y conserva las secundarias fuera de puja. No marques un objetivo como principal solo para eliminar un aviso. form_name es una dimensión opcional de análisis, no prueba de medición.',
          'La declaración de lead y la aprobación siguen siendo del operador; esta lectura no certifica ni desbloquea la ejecución. No se han preparado ni ejecutado mutaciones.']
    # Persist only scoped data, not arbitrary event parameters or raw links.
    datasets={k:m['data'][k] for k in ('campaign_config','conversions','goals','goal_config','account_goals','conversion_breakdown') if k in m['data']}
    datasets['measurement_actions']=s['actions'];datasets['effective_goals']=eg['campaigns']
    if s['ga4'] and s['ga4']['schema_available']:datasets['ga4_events']=s['ga4']['events']
    if s['ga4_key_events'] is not None:datasets['ga4_key_events']=[{'eventName':v} for v in s['ga4_key_events']['names']]
    if s['gtm'] is not None:datasets['gtm_tags']=s['gtm']['tags'];datasets['gtm_triggers']=s['gtm']['triggers']
    flags=[{'level':'review','section':'Medición','message':issue,'detail':a['campaign'].get('name')} for a in eg['campaigns'] for issue in a['issues']]
    if not s['verified_measurement']:flags.insert(0,{'level':'critical','section':'Medición','message':'Declaración de lead real pendiente del operador.'})
    if s['errors'] or eg['incomplete_sources']:flags.append({'level':'review','section':'Cobertura','message':'Captura parcial o limitada; no interpretar ausencias como cero.'})
    rec=save_diagnosis(c,{'scope':'measurement','period':s['ads_period'],'previous_period':None,'lag_days':0,
        'current':None,'previous':None,'term_summary':None,'flags':flags,'errors':s['errors'],'candidates':[],
        'data':sanitize(datasets),'generated_at':datetime.now(timezone.utc).isoformat(),'integrated':{'measurement':s,'errors':s['errors']}})
    r['audits'].append(rec['id']);event('save_measurement_diagnosis','ok',{'id':rec['id'],'kind':'diagnosis','period':s['ads_period']})
    r['answer']='\n'.join(out)+f"\n\nDiagnóstico nuevo de medición guardado: {rec['id']}. No se reutilizó el diagnóstico anterior ni se llamó al modelo."
    return r
