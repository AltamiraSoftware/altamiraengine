"""Bounded read-only campaign configuration audit, no writes, no inferred absence."""
import re
from altamira.core import engine as e
from altamira.ads import optimization as o
from altamira.ads import campaign_actions as ca
from altamira.measurement import measurement_gate as mg

def audit(c,cid):
    if not isinstance(cid,str) or not re.fullmatch(r'[0-9]{1,20}',cid):raise e.Problem('ID de campaña no válido.')
    sources={};data={}
    for k in ('campaign_config','location_config','schedule_config','device_config','group_device_config','goals','goal_config','account_goals','conversions','account'):
        try:
            rows=o.read(c,k,**({} if k in ('account_goals','conversions','account') else {'campaign_id':cid}))
            cap=100 if k in ('account_goals','conversions') else 500
            sources[k]={'status':'possibly_truncated' if len(rows)>=cap else 'read_ok','rows':len(rows)}
            data[k]=rows
        except e.Problem as ex:sources[k]={'status':'unavailable','error':str(ex)[:220]}
    def complete(k):return sources[k]['status']=='read_ok'
    if not complete('campaign_config') or len(data.get('campaign_config',[]))!=1:raise e.Problem('Campaña no identificada en lectura viva.')
    row=data['campaign_config'][0];cam=row['campaign']
    flags=[];result={'campaign':cam,'budget':row.get('campaignBudget',{}),'sources':sources,'measurement_declared':mg.ready(c)}
    if complete('location_config'):
        try:
            ids=ca.positive_ids(data['location_config'])
            result['enabled_positive_geo_ids']=sorted(ids)
            result['unapproved_geo_ids']=sorted(ids-set(map(str,c.get('geo_ids',[]))))
            if not ids:flags.append('No hay ubicación positiva habilitada; puede existir cobertura amplia o criterios fuera de alcance.')
            if result['unapproved_geo_ids']:flags.append('Hay ubicaciones positivas fuera del perfil.')
        except (e.Problem,KeyError):flags.append('No se pudo interpretar la configuración geográfica.')
    if cam.get('geoTargetTypeSetting',{}).get('positiveGeoTargetType')!='PRESENCE':flags.append('Revisa la opción de presencia frente a interés en la ubicación.')
    net=cam.get('networkSettings',{})
    if net.get('targetSearchNetwork'):flags.append('Socios de búsqueda habilitados; evalúa rendimiento separado y calidad de leads.')
    if net.get('targetPartnerSearchNetwork') or net.get('targetContentNetwork'):flags.append('Redes adicionales no admitidas para activación autónoma.')
    if complete('schedule_config') and complete('account'):
        try:
            items=ca.settings(data['schedule_config'])
            result['time_zone']=ca.timezone(c,data)
            result['enabled_windows']=[ca.window_from(x) for x in items if x['status']=='ENABLED']
            if not items:flags.append('Sin programación explícita: cobertura horaria habitual de todos los días; no es prueba de entrega.')
            if items and not result['enabled_windows']:flags.append('Hay criterios horarios pero ninguno habilitado; no inferir cobertura.')
        except e.Problem:flags.append('No se pudo interpretar horarios o zona de cuenta.')
    if complete('goal_config') and complete('goals') and complete('account_goals'):
        cfg=data['goal_config']
        if len(cfg)==1:
            config=cfg[0]['conversionGoalCampaignConfig'];level=config.get('goalConfigLevel')
            if level in ('CAMPAIGN','CUSTOMER') and not config.get('customConversionGoal'):
                goals=[x['campaignConversionGoal'] for x in data['goals']] if level=='CAMPAIGN' else [x['customerConversionGoal'] for x in data['account_goals']]
                if mg.complete_goals(goals):
                    pairs={(g['category'],g['origin']) for g in goals if g['biddable']}
                    result['effective_biddable_goals']=[{'category':k,'origin':v} for k,v in sorted(pairs)]
                    if not pairs or any(k not in mg.LEAD_CATEGORIES for k,v in pairs):flags.append('Objetivos efectivos no comerciales o vacíos.')
                    if complete('conversions'):
                        actions=[x['conversionAction'] for x in data['conversions'] if x.get('conversionAction',{}).get('status')=='ENABLED' and x['conversionAction'].get('primaryForGoal') is True and (x['conversionAction'].get('category'),x['conversionAction'].get('origin')) in pairs]
                        result['effective_primary_actions']=[{'resourceName':x.get('resourceName'),'category':x.get('category'),'origin':x.get('origin'),'approved':x.get('resourceName') in c.get('approved_lead_actions',[])} for x in actions]
                        if not actions or any(not x['approved'] for x in result['effective_primary_actions']):flags.append('Acciones primarias efectivas pendientes de confirmación.')
                else:flags.append('Objetivos efectivos no verificables.')
            else:flags.append('Objetivos personalizados o nivel desconocido; revisión manual.')
    result['flags']=flags
    result['note']='Las fuentes incompletas no demuestran ausencia. Consulta read_detail para criterios y rendimiento por segmento, compara periodos maduros y ajusta solo con evidencia comercial. No certifica medición ni autoriza cambios.'
    return result
