"""Campaign settings for Search only. Exact-review, no resource removals."""
import math,re
from decimal import Decimal
from collections import Counter
from altamira.core import engine as e
from altamira.measurement import measurement_gate as mg

TYPES=frozenset({'set_geo_presence','add_location','exclude_location','pause_location','enable_location','set_search_partners','add_schedule_windows','pause_schedule_window','enable_schedule_window','set_criterion_bid','set_campaign_lead_goals'})
FIELDS={'type','target','reason','geo_id','search_partners','windows','bid_modifier','lead_actions'}
DAYS=('MONDAY','TUESDAY','WEDNESDAY','THURSDAY','FRIDAY','SATURDAY','SUNDAY')
MINUTES={'ZERO':0,'FIFTEEN':15,'THIRTY':30,'FORTY_FIVE':45}
DEVICE_TYPES={'MOBILE','TABLET','DESKTOP','CONNECTED_TV'}
QUERY={
    'location_config':"SELECT campaign.id, campaign_criterion.resource_name, campaign_criterion.status, campaign_criterion.type, campaign_criterion.negative, campaign_criterion.location.geo_target_constant, campaign_criterion.bid_modifier FROM campaign_criterion WHERE campaign_criterion.type IN (LOCATION, PROXIMITY, LOCATION_GROUP) AND campaign_criterion.status != REMOVED LIMIT 500",
    'schedule_config':"SELECT campaign.id, campaign_criterion.resource_name, campaign_criterion.status, campaign_criterion.ad_schedule.day_of_week, campaign_criterion.ad_schedule.start_hour, campaign_criterion.ad_schedule.start_minute, campaign_criterion.ad_schedule.end_hour, campaign_criterion.ad_schedule.end_minute, campaign_criterion.bid_modifier FROM campaign_criterion WHERE campaign_criterion.type = AD_SCHEDULE AND campaign_criterion.status != REMOVED LIMIT 500",
    'device_config':"SELECT campaign.id, campaign_criterion.resource_name, campaign_criterion.status, campaign_criterion.device.type, campaign_criterion.bid_modifier, campaign_criterion.negative FROM campaign_criterion WHERE campaign_criterion.type = DEVICE AND campaign_criterion.status != REMOVED LIMIT 500",
    'group_device_config':"SELECT campaign.id, ad_group.id, ad_group_bid_modifier.resource_name, ad_group_bid_modifier.device.type, ad_group_bid_modifier.bid_modifier FROM ad_group_bid_modifier LIMIT 500",
}
SCOPED=set(QUERY)|{'schedule_performance','network_performance','location_performance'}
GLOBAL=set()
DEPS={
    'set_geo_presence':('location_config',),
    'add_location':('location_config',),
    'exclude_location':('location_config',),
    'pause_location':('location_config',),
    'enable_location':('location_config',),
    'set_search_partners':('location_config',),
    'add_schedule_windows':('schedule_config','account','location_config'),
    'pause_schedule_window':('schedule_config','account'),
    'enable_schedule_window':('schedule_config','account','location_config'),
    'set_criterion_bid':('location_config','schedule_config','device_config','group_device_config','keyword_config'),
    'set_campaign_lead_goals':('goals','goal_config','account_goals','conversions'),
}
def performance_queries(where,m):
    return {
        'schedule_performance':f"SELECT campaign.id, segments.day_of_week, segments.hour, {m} FROM campaign WHERE {where} LIMIT 500",
        'network_performance':f"SELECT campaign.id, segments.ad_network_type, {m} FROM campaign WHERE {where} LIMIT 500",
        'location_performance':f"SELECT campaign.id, geographic_view.country_criterion_id, geographic_view.location_type, segments.geo_target_region, segments.geo_target_city, {m} FROM geographic_view WHERE {where} LIMIT 500",
    }
def exact(c,value,kind,pattern=r'[0-9]{1,20}'):
    if not isinstance(value,str) or not re.fullmatch(r'customers/'+e.customer(c)+'/'+kind+'/'+pattern,value):
        raise e.Problem('Recurso de campaña no válido o fuera de cuenta.')
    return value
def geo_id(value):
    if not isinstance(value,str) or not re.fullmatch(r'[0-9]{1,20}',value):raise e.Problem('ID geográfico numérico exacto requerido.')
    return value
def geo_lookup(c,ids):
    ids=sorted({geo_id(x) for x in ids})
    if not ids or len(ids)>40:raise e.Problem('Especifica entre 1 y 40 IDs geográficos.')
    return e.query(c,"SELECT geo_target_constant.resource_name, geo_target_constant.id, geo_target_constant.name, geo_target_constant.canonical_name, geo_target_constant.country_code, geo_target_constant.status, geo_target_constant.target_type FROM geo_target_constant WHERE geo_target_constant.id IN ("+', '.join(ids)+") LIMIT 40",40)
def search_geo(c,name,country):
    # Literal, not model-controlled GAQL. Permit unicode words, spaces, hyphens
    # and apostrophes with escaped string literals; no wildcards or operators.
    if not isinstance(name,str) or not 1<=len(name.strip())<=100 or not re.fullmatch(r"[\w\s.'’,-]+",name) or any(ord(x)<32 for x in name):
        raise e.Problem('Nombre geográfico inválido.')
    if not isinstance(country,str) or not re.fullmatch(r'[A-Z]{2}',country):raise e.Problem('Código de país ISO de dos letras requerido.')
    name=name.strip().replace("'","\\'")
    return e.query(c,"SELECT geo_target_constant.resource_name, geo_target_constant.id, geo_target_constant.name, geo_target_constant.canonical_name, geo_target_constant.country_code, geo_target_constant.status, geo_target_constant.target_type FROM geo_target_constant WHERE geo_target_constant.name = '"+name+"' AND geo_target_constant.country_code = '"+country+"' AND geo_target_constant.status = ENABLED LIMIT 40",40)
def time_value(v,*,end=False):
    if not isinstance(v,str) or not re.fullmatch(r'(?:[01][0-9]|2[0-4]):(?:00|15|30|45)',v):raise e.Problem('Hora HH:MM en intervalos de 15 minutos.')
    h,m=map(int,v.split(':'))
    if h==24 and (not end or m):raise e.Problem('24:00 solo como final del día.')
    return h*60+m
def window(value):
    if not isinstance(value,dict) or set(value)!={'day','start','end'} or value.get('day') not in DAYS:raise e.Problem('Ventana requiere day, start y end.')
    a,b=time_value(value['start']),time_value(value['end'],end=True)
    if a>=b:raise e.Problem('Fin después de inicio; divide ventanas que crucen medianoche.')
    return {'day':value['day'],'start':value['start'],'end':value['end']}
def normalize(c,a,r):
    t=a['type'];expected={'type','target','reason'}
    criterion=t in ('pause_location','enable_location','pause_schedule_window','enable_schedule_window','set_criterion_bid')
    r['target']=exact(c,a.get('target'),'campaignCriteria' if criterion else 'campaigns',r'[0-9]{1,20}~[0-9]{1,20}' if criterion else r'[0-9]{1,20}')
    if t in ('add_location','exclude_location'):
        r['geo_id']=geo_id(a.get('geo_id'));expected.add('geo_id')
        if t=='add_location' and r['geo_id'] not in set(map(str,c.get('geo_ids',[]))):raise e.Problem('Ubicación positiva no autorizada en el perfil.')
    elif t=='set_search_partners':
        if type(a.get('search_partners')) is not bool:raise e.Problem('search_partners debe ser booleano.')
        r['search_partners']=a['search_partners'];expected.add('search_partners')
    elif t=='add_schedule_windows':
        v=a.get('windows')
        if not isinstance(v,list) or not 1<=len(v)<=42:raise e.Problem('De 1 a 42 ventanas por propuesta.')
        r['windows']=sorted((window(x) for x in v),key=lambda x:(DAYS.index(x['day']),x['start'],x['end']))
        check_windows(r['windows']);expected.add('windows')
    elif t=='set_criterion_bid':
        amount=e.money(a.get('bid_modifier'),'Multiplicador')
        if not Decimal('.8')<=amount<=Decimal('1.2') or amount!=amount.quantize(Decimal('.01')):raise e.Problem('Multiplicador absoluto entre 0,80 y 1,20, con hasta dos decimales.')
        r['bid_modifier']=str(amount);expected.add('bid_modifier')
    elif t=='set_campaign_lead_goals':
        r['lead_actions']=mg.resources(a.get('lead_actions'))
        if not r['lead_actions'] or not mg.ready(c) or not set(r['lead_actions'])<=set(c.get('approved_lead_actions',[])):raise e.Problem('Elige acciones de lead certificadas en el perfil antes de modificar objetivos.')
        expected.add('lead_actions')
    if set(a)!=expected:raise e.Problem('Campos no admitidos para '+t+'.')
    return r
def check_windows(windows):
    count=Counter(x['day'] for x in windows)
    if any(v>6 for v in count.values()):raise e.Problem('Máximo seis intervalos por día (incluidos los criterios existentes).')
    for day in count:
        intervals=sorted((time_value(x['start']),time_value(x['end'],end=True)) for x in windows if x['day']==day)
        if any(b>c for (_,b),(c,_) in zip(intervals,intervals[1:])):raise e.Problem('Los horarios se solapan con otra ventana.')
def schedule_info(w):
    a,b=time_value(w['start']),time_value(w['end'],end=True)
    enum={v:k for k,v in MINUTES.items()}
    return {'dayOfWeek':w['day'],'startHour':a//60,'startMinute':enum[a%60],'endHour':b//60,'endMinute':enum[b%60]}
def window_from(obj):
    s=obj.get('adSchedule',{})
    # Selected, non-optional proto3 hour zero may be omitted. Minute enum
    # ZERO is nonzero and must be present.
    def fmt(h,m):
        if type(h) is not int or m not in MINUTES:raise e.Problem('Horario existente no verificable.')
        return f'{h:02}:{MINUTES[m]:02}'
    return window({'day':s.get('dayOfWeek'),'start':fmt(s.get('startHour',0),s.get('startMinute')),'end':fmt(s.get('endHour',0),s.get('endMinute'))})
def campaign_rows(inv,key,cid):
    return [r for r in inv[key] if str(r.get('campaign',{}).get('id'))==cid]
def settings(rows):
    result=[]
    for r in rows:
        obj=r.get('campaignCriterion',{})
        if obj.get('status') not in ('ENABLED','PAUSED') or not obj.get('resourceName'):raise e.Problem('Estado de criterio no verificable.')
        result.append(obj)
    return result
def active_geo_ids(rows):
    ids=set()
    for row in rows:
        obj=row.get('campaignCriterion',{})
        if obj.get('negative') is True:continue
        resource=obj.get('location',{}).get('geoTargetConstant')
        if obj.get('type','LOCATION')!='LOCATION' or not isinstance(resource,str) or not re.fullmatch(r'geoTargetConstants/[0-9]{1,20}',resource):
            raise e.Problem('Hay criterios positivos de radio, grupo de ubicaciones o tipo no verificable; revisión manual antes de ampliar o activar.')
        ids.add(resource.rsplit('/',1)[-1])
    return ids

def positive_ids(rows):
    return active_geo_ids([{'campaignCriterion':x} for x in settings(rows) if x.get('status')=='ENABLED'])
def geo_scope(c,rows,cam):
    actual=positive_ids(rows)
    if not actual or not actual<=set(map(str,c.get('geo_ids',[]))) or cam.get('geoTargetTypeSetting',{}).get('positiveGeoTargetType')!='PRESENCE':raise e.Problem('Ubicaciones positivas o modo PRESENCE no autorizados/verificables.')
def timezone(c,inv):
    rows=inv['account']
    if len(rows)!=1 or str(rows[0].get('customer',{}).get('id'))!=e.customer(c):raise e.Problem('Cuenta de horario no verificable.')
    tz=rows[0]['customer'].get('timeZone')
    from zoneinfo import ZoneInfo
    try:ZoneInfo(tz)
    except (ValueError,TypeError,KeyError):raise e.Problem('Zona horaria de cuenta desconocida.') from None
    return tz
def find_criterion(inv,cid,target,kinds):
    matches=[(k,r) for k in kinds for r in campaign_rows(inv,k,cid) if r.get('campaignCriterion',{}).get('resourceName')==target]
    if len(matches)!=1:raise e.Problem('Criterio no identificado inequívocamente.')
    return matches[0]
def conversion_plan(c,a,inv,cam):
    """Desired campaign category/origin pairs derived exclusively from certified lead actions."""
    target=a['target'];cid=str(cam['id'])
    if len(inv['conversions'])>=100 or len(inv['account_goals'])>=100:raise e.Problem('Inventario de conversiones posiblemente truncado.')
    configs=[r['conversionGoalCampaignConfig'] for r in inv['goal_config'] if r.get('conversionGoalCampaignConfig',{}).get('campaign')==target]
    if len(configs)!=1 or configs[0].get('customConversionGoal') or configs[0].get('goalConfigLevel') not in ('CUSTOMER','CAMPAIGN'):raise e.Problem('Configuración de objetivos incompleta o personalizada.')
    goals=[r['campaignConversionGoal'] for r in inv['goals'] if r.get('campaignConversionGoal',{}).get('campaign')==target]
    if not mg.complete_goals(goals):raise e.Problem('Objetivos de campaña incompletos o desconocidos.')
    accounts=[r['customerConversionGoal'] for r in inv['account_goals']]
    if not mg.complete_goals(accounts):raise e.Problem('Objetivos de cuenta no verificables.')
    if configs[0]['goalConfigLevel']=='CUSTOMER':
        if {(g['category'],g['origin'],g['biddable']) for g in goals}!={(g['category'],g['origin'],g['biddable']) for g in accounts}:raise e.Problem('Objetivos heredados no coinciden con la cuenta; vuelve a consultar.')
    primaries=[]
    for row in inv['conversions']:
        x=row.get('conversionAction',{})
        if x.get('status')=='ENABLED' and x.get('primaryForGoal') is True:
            if not mg.valid_goal_pair(x) or not isinstance(x.get('resourceName'),str) or not mg._RESOURCE.fullmatch(x['resourceName']):raise e.Problem('Acción primaria de conversión sin identidad verificable.')
            primaries.append(x)
    names=[x['resourceName'] for x in primaries]
    if len(names)!=len(set(names)):raise e.Problem('Acciones primarias duplicadas.')
    chosen=[x for x in primaries if x['resourceName'] in a['lead_actions']]
    pairs={(x['category'],x['origin']) for x in chosen}
    if set(x['resourceName'] for x in chosen)!=set(a['lead_actions']) or not pairs or any(k not in mg.LEAD_CATEGORIES for k,_ in pairs):raise e.Problem('Los leads seleccionados no son acciones primarias comerciales habilitadas.')
    if any(x['resourceName'] not in a['lead_actions'] and (x['category'],x['origin']) in pairs for x in primaries):
        raise e.Problem('Una categoría/origen elegida incluye otra acción primaria no seleccionada. Revisa las acciones antes de pujar.')
    available={(g['category'],g['origin']) for g in goals}
    if not pairs<=available or any(not re.fullmatch(r'[A-Z_0-9]+',v) for pair in available for v in pair):raise e.Problem('Pares de conversión no verificables.')
    before={'goal_level':configs[0]['goalConfigLevel'],'goals':[{k:g[k] for k in ('category','origin','biddable')} for g in sorted(goals,key=lambda x:(x['category'],x['origin']))]}
    after={'goal_level':'CAMPAIGN','goals':[{**g,'biddable':(g['category'],g['origin']) in pairs} for g in before['goals']],'lead_actions':a['lead_actions']}
    return before,after
def make(c,a,inv,snap,op):
    t=a['type'];target=a['target'];cid=target.rsplit('/',1)[-1].split('~')[0]
    name='customers/'+e.customer(c)+'/campaigns/'+cid
    matches=[r for r in inv['campaign_config'] if r['campaign'].get('resourceName')==name]
    if len(matches)!=1:raise e.Problem('Campaña no identificada.')
    row=matches[0];cam=row['campaign']
    if cam.get('advertisingChannelType')!='SEARCH' or cam.get('status') not in ('ENABLED','PAUSED'):raise e.Problem('Solo campañas Search con estado verificable.')
    snap.append(row);live=cam['status']=='ENABLED';gate=False;notes=[]
    for k in DEPS[t]:
        snap.extend(campaign_rows(inv,k,cid) if k not in ('account','goals','goal_config','account_goals','conversions') else inv[k])
    if t=='set_geo_presence':
        before=cam.get('geoTargetTypeSetting',{}).get('positiveGeoTargetType')
        if before!='PRESENCE_OR_INTEREST':raise e.Problem('Modo de ubicación ya PRESENCE o no verificable.')
        after='PRESENCE';op('campaign','update',{'resourceName':name,'geoTargetTypeSetting':{'positiveGeoTargetType':after}},'geo_target_type_setting.positive_geo_target_type')
        notes.append('Restringe a presencia física o habitual; no cambia los IDs geográficos ni la segmentación negativa.')
    elif t in ('add_location','exclude_location','pause_location','enable_location'):
        loc=campaign_rows(inv,'location_config',cid);items=settings(loc)
        active=positive_ids(loc);approved=set(map(str,c.get('geo_ids',[])))
        if t in ('add_location','exclude_location'):
            gid=a['geo_id'];rn='geoTargetConstants/'+gid
            records=[r['geoTargetConstant'] for r in inv.get('geo_catalog',[]) if r.get('geoTargetConstant',{}).get('resourceName')==rn]
            if len(records)!=1 or records[0].get('status')!='ENABLED':raise e.Problem('Ubicación no encontrada o no habilitada en catálogo Google.')
            snap.extend(inv['geo_catalog'])
            if any(x.get('location',{}).get('geoTargetConstant')==rn for x in items):raise e.Problem('Ubicación ya configurada; revisa su criterio exacto y polaridad.')
            neg=t=='exclude_location'
            if not neg and gid not in approved:raise e.Problem('Ubicación fuera del perfil.')
            if not neg and live:geo_scope(c,loc,cam);gate=True
            before={'enabled_positive_ids':sorted(active),'location':'No existe'}
            after={'geo':records[0],'negative':neg,'status':'ENABLED','enabled_positive_ids':sorted(active if neg else active|{gid})}
            op('campaignCriterion','create',{'campaign':name,'negative':neg,'status':'ENABLED','location':{'geoTargetConstant':rn}})
            if neg:notes.append('Una exclusión puede bloquear zonas solapadas o incluso toda la cobertura. Revisa la jerarquía geográfica.')
        else:
            _,found=find_criterion(inv,cid,target,('location_config',));obj=found['campaignCriterion']
            if obj.get('type','LOCATION')!='LOCATION' or not obj.get('location',{}).get('geoTargetConstant'):raise e.Problem('Criterio no es una ubicación directa; revisión manual.')
            gid=obj['location']['geoTargetConstant'].rsplit('/',1)[-1]
            if obj.get('negative') is True:raise e.Problem('No se cambian estados de exclusiones (podría reabrir tráfico).')
            status='PAUSED' if t=='pause_location' else 'ENABLED'
            if obj['status']==status:raise e.Problem('Estado de ubicación ya configurado.')
            if status=='PAUSED' and not active-{gid}:raise e.Problem('Pausar la última ubicación positiva podría abrir toda la geografía; bloqueado.')
            if status=='ENABLED':
                if gid not in approved:raise e.Problem('Ubicación fuera del perfil.')
                if live:geo_scope(c,loc,cam);gate=True
            before={'criterion':obj,'enabled_positive_ids':sorted(active)}
            after={'criterion':{**obj,'status':status},'enabled_positive_ids':sorted(active-{gid} if status=='PAUSED' else active|{gid})}
            op('campaignCriterion','update',{'resourceName':target,'status':status},'status')
    elif t=='set_search_partners':
        net=cam.get('networkSettings',{})
        if net.get('targetGoogleSearch') is not True:raise e.Problem('Google Search principal no verificada.')
        before=bool(net.get('targetSearchNetwork'));after=a['search_partners']
        if before==after:raise e.Problem('Red de socios ya configurada.')
        if after and any(net.get(k) for k in ('targetPartnerSearchNetwork','targetContentNetwork')):raise e.Problem('Primero desactiva redes adicionales no soportadas.')
        if after and live:geo_scope(c,campaign_rows(inv,'location_config',cid),cam);gate=True
        op('campaign','update',{'resourceName':name,'networkSettings':{'targetSearchNetwork':after}},'network_settings.target_search_network')
        notes.append('Los socios de búsqueda pueden cambiar el tráfico y CPA; no habilita Display ni redes selectivas. Su presencia bloquea activación autónoma.')
    elif t in ('add_schedule_windows','pause_schedule_window','enable_schedule_window'):
        tz=timezone(c,inv);items=settings(campaign_rows(inv,'schedule_config',cid))
        windows=[window_from(x) for x in items];enabled=[window_from(x) for x in items if x['status']=='ENABLED']
        before={'time_zone':tz,'enabled_windows':enabled,'criteria':items}
        if t=='add_schedule_windows':
            if items and not enabled:raise e.Problem('Todos los criterios horarios pausados; no se presume cobertura.')
            check_windows(windows+a['windows'])
            if live and enabled:geo_scope(c,campaign_rows(inv,'location_config',cid),cam);gate=True
            for w in a['windows']:op('campaignCriterion','create',{'campaign':name,'status':'ENABLED','adSchedule':schedule_info(w)})
            after={'time_zone':tz,'enabled_windows':enabled+a['windows'],'new_windows':a['windows']}
            notes.append('Sin horarios explícitos, Google permite todos los días y horas; el primer conjunto sustituye esa cobertura. Horario en zona de la cuenta.')
        else:
            _,found=find_criterion(inv,cid,target,('schedule_config',));obj=found['campaignCriterion'];w=window_from(obj)
            status='PAUSED' if t=='pause_schedule_window' else 'ENABLED'
            if obj['status']==status:raise e.Problem('Estado de ventana ya configurado.')
            if status=='PAUSED' and len(enabled)<=1:raise e.Problem('No se pausa la última ventana: la cobertura podría pasar a todo el día.')
            if status=='ENABLED':
                check_windows(enabled+[w])
                if live:geo_scope(c,campaign_rows(inv,'location_config',cid),cam);gate=True
            op('campaignCriterion','update',{'resourceName':target,'status':status},'status')
            after={'time_zone':tz,'enabled_windows':[x for x in enabled if x!=w] if status=='PAUSED' else enabled+[w],'criterion':{**obj,'status':status}}
        notes.append('Las horas de criterios existentes son inmutables: no se eliminan ni sustituyen por operaciones remove. Google puede rechazar cambios de estado de ciertos criterios.')
    elif t=='set_criterion_bid':
        if cam.get('biddingStrategy') or cam.get('biddingStrategyType')!='MANUAL_CPC':raise e.Problem('Ajustes de criterio solo con Manual CPC no compartida.')
        if row.get('campaignBudget',{}).get('explicitlyShared') is not False:raise e.Problem('Presupuesto compartido o no confirmado.')
        k,found=find_criterion(inv,cid,target,('location_config','schedule_config','device_config'));obj=found['campaignCriterion']
        if obj.get('status')!='ENABLED' or obj.get('negative') is True:raise e.Problem('Criterio positivo habilitado requerido.')
        # Google omits bidModifier when the criterion has no modifier; per the Ads
        # API an absent device/location/schedule bid modifier means 1 (no change),
        # never an unknown value.
        raw=obj.get('bidModifier')
        try:old=Decimal('1') if raw is None else Decimal(str(raw));new=Decimal(a['bid_modifier'])
        except Exception:raise e.Problem('Multiplicador anterior no verificable.') from None
        if not old.is_finite() or old<=0 or new==old or not old*Decimal('.8')<=new<=old*Decimal('1.2'):raise e.Problem('Ajuste debe variar como máximo ±20%; no se deshabilitan dispositivos ni se cambia un multiplicador desconocido.')
        if k=='location_config':
            if obj.get('type','LOCATION')!='LOCATION' or not obj.get('location',{}).get('geoTargetConstant'):raise e.Problem('No se ajustan pujas de ubicación indirecta.')
            gid=obj['location']['geoTargetConstant'].rsplit('/',1)[-1]
            if gid not in set(map(str,c.get('geo_ids',[]))):raise e.Problem('Ubicación no autorizada para ajustar puja.')
        if k=='device_config' and obj.get('device',{}).get('type') not in DEVICE_TYPES:raise e.Problem('Dispositivo desconocido.')
        if live:geo_scope(c,campaign_rows(inv,'location_config',cid),cam);gate=True
        # Modifier bounds apply per criterion; combine upper estimates for the three
        # supported types, conservatively including group device overrides.
        factors=[]
        for typ in ('location_config','schedule_config','device_config'):
            values=[Decimal(1)]
            for crit in settings(campaign_rows(inv,typ,cid)):
                if crit.get('negative') is True or crit['status']!='ENABLED':continue
                try:v=new if crit['resourceName']==target else Decimal(str(crit.get('bidModifier',1)))
                except Exception:raise e.Problem('Multiplicador coexistente inválido.') from None
                if not v.is_finite() or v<0:raise e.Problem('Multiplicador coexistente inválido.')
                values.append(v)
            if typ=='device_config':
                for override in campaign_rows(inv,'group_device_config',cid):
                    raw_override=override.get('adGroupBidModifier',{}).get('bidModifier')
                    try:v=Decimal('1') if raw_override is None else Decimal(str(raw_override))
                    except Exception:raise e.Problem('Ajuste de dispositivo de grupo no verificable.') from None
                    if not v.is_finite() or v<0:raise e.Problem('Ajuste de dispositivo de grupo inválido.')
                    values.append(v)
            factors.append(max(values))
        bids=[]
        for kw in campaign_rows(inv,'keyword_config',cid):
            objkw=kw['adGroupCriterion']
            if objkw.get('negative') is True:continue
            try:v=Decimal(str(objkw.get('effectiveCpcBidMicros')))/1000000
            except Exception:raise e.Problem('CPC efectivo no verificable.') from None
            if not v.is_finite() or v<=0:raise e.Problem('CPC efectivo no verificable.')
            bids.append(v)
        try:daily=Decimal(str(row['campaignBudget']['amountMicros']))/1000000
        except Exception:raise e.Problem('Presupuesto no verificable.') from None
        if not bids or not daily.is_finite() or daily<=0 or daily*Decimal('30.4')>e.money(c.get('monthly_cap'),'Techo mensual') or max(bids)*math.prod(factors)>daily:raise e.Problem('Estimación conservadora de CPC con ajustes conocidos supera presupuesto diario o no se puede calcular.')
        before={'criterion':obj,'modifier':str(old)}
        after={'criterion':{**obj,'bidModifier':float(new)},'modifier':str(new),'estimated_max_known_cpc':str(max(bids)*math.prod(factors))}
        op('campaignCriterion','update',{'resourceName':target,'bidModifier':float(new)},'bid_modifier')
        notes.append('Estimación de ajustes conocidos, no tope de subasta; ajustes de dispositivo de grupo pueden prevalecer. No cambia presupuesto.')
    else:
        if live:raise e.Problem('Pausa la campaña antes de cambiar objetivos de conversión.')
        before,after=conversion_plan(c,a,inv,cam)
        old={(x['category'],x['origin']):x['biddable'] for x in before['goals']}
        for g in after['goals']:
            pair=(g['category'],g['origin'])
            if g['biddable']!=old[pair]:
                rn='customers/'+e.customer(c)+'/campaignConversionGoals/'+cid+'~'+'~'.join(pair)
                op('campaignConversionGoal','update',{'resourceName':rn,'biddable':g['biddable']},'biddable')
        if all(g['biddable']==old[(g['category'],g['origin'])] for g in after['goals']):raise e.Problem('Los objetivos efectivos ya coinciden; no hay cambio que aplicar.')
        notes.append('Google persiste configuración CAMPAIGN al actualizar metas; no se cambia ninguna conversión, evento GA4 ni configuración global. Activa solo tras validación de medición.')
    return row,before,after,notes,gate

def verify(c,a,inv,response,reviewed):
    if not reviewed:return False
    t=a['type'];target=a['target'];cid=reviewed['campaign_id'];after=reviewed['after']
    res=response.get('mutateOperationResponses',[])
    cam=next(r['campaign'] for r in inv['campaign_config'] if str(r['campaign']['id'])==cid)
    if cam.get('status')!=reviewed['campaign_status']:return False
    if t in ('set_geo_presence','set_search_partners'):
        return len(res)==1 and res[0].get('campaignResult',{}).get('resourceName')==target and (cam.get('geoTargetTypeSetting',{}).get('positiveGeoTargetType')==after if t=='set_geo_presence' else bool(cam.get('networkSettings',{}).get('targetSearchNetwork'))==after)
    if t in ('add_location','exclude_location'):
        rn=res[0].get('campaignCriterionResult',{}).get('resourceName') if len(res)==1 else None
        _,found=find_criterion(inv,cid,rn,('location_config',));obj=found['campaignCriterion']
        return bool(rn) and rn.startswith(target.replace('/campaigns/','/campaignCriteria/')+'~') and obj.get('location',{}).get('geoTargetConstant')=='geoTargetConstants/'+a['geo_id'] and (obj.get('negative') is True)==after['negative'] and obj.get('status')=='ENABLED' and sorted(positive_ids(campaign_rows(inv,'location_config',cid)))==after['enabled_positive_ids']
    if t in ('pause_location','enable_location','pause_schedule_window','enable_schedule_window','set_criterion_bid'):
        keys=('location_config','schedule_config','device_config') if t=='set_criterion_bid' else ('location_config',) if 'location' in t else ('schedule_config',)
        _,found=find_criterion(inv,cid,target,keys);obj=found['campaignCriterion']
        if len(res)!=1 or res[0].get('campaignCriterionResult',{}).get('resourceName')!=target:return False
        if t=='set_criterion_bid':return Decimal(str(obj.get('bidModifier')))==Decimal(after['modifier']) and obj.get('status')=='ENABLED'
        if obj.get('status')!=after['criterion']['status']:return False
        if 'location' in t:return sorted(positive_ids(campaign_rows(inv,'location_config',cid)))==after['enabled_positive_ids']
        return timezone(c,inv)==after['time_zone'] and sorted_windows([window_from(x) for x in settings(campaign_rows(inv,'schedule_config',cid)) if x['status']=='ENABLED'])==sorted_windows(after['enabled_windows'])
    if t=='add_schedule_windows':
        if len(res)!=len(a['windows']) or timezone(c,inv)!=after['time_zone']:return False
        for w,r in zip(a['windows'],res):
            rn=r.get('campaignCriterionResult',{}).get('resourceName');_,found=find_criterion(inv,cid,rn,('schedule_config',));obj=found['campaignCriterion']
            if not rn.startswith(target.replace('/campaigns/','/campaignCriteria/')+'~') or obj.get('status')!='ENABLED' or window_from(obj)!=w:return False
        return sorted_windows([window_from(x) for x in settings(campaign_rows(inv,'schedule_config',cid)) if x['status']=='ENABLED'])==sorted_windows(after['enabled_windows'])
    if t=='set_campaign_lead_goals':
        _,current=conversion_plan(c,a,inv,cam)
        goals={(x['category'],x['origin'],x['biddable']) for x in after['goals']}
        live_goals={(x['campaignConversionGoal']['category'],x['campaignConversionGoal']['origin'],x['campaignConversionGoal']['biddable']) for x in inv['goals'] if x['campaignConversionGoal'].get('campaign')==target}
        prior={(x['category'],x['origin']):x['biddable'] for x in reviewed['before']['goals']}
        expected={'customers/'+e.customer(c)+'/campaignConversionGoals/'+cid+'~'+x['category']+'~'+x['origin'] for x in after['goals'] if x['biddable']!=prior[(x['category'],x['origin'])]}
        return bool(expected) and current==after and goals==live_goals and any(x['conversionGoalCampaignConfig'].get('campaign')==target and x['conversionGoalCampaignConfig'].get('goalConfigLevel')=='CAMPAIGN' for x in inv['goal_config']) and len(res)==len(expected) and {r.get('campaignConversionGoalResult',{}).get('resourceName') for r in res}==expected
    return False
def sorted_windows(items):
    return sorted(items,key=lambda w:(w['day'],w['start'],w['end']))
