"""Campaign diagnosis and deterministic, bounded optimization workflows."""
import json,re,hashlib, math, ipaddress,socket,urllib.request,urllib.parse,csv
from datetime import date,timedelta,datetime,timezone
from decimal import Decimal
from html.parser import HTMLParser
from altamira.core import engine as e
from altamira.measurement import measurement as measurement_api
from altamira.measurement import measurement_gate as mg
from altamira.ads import search_actions as sa
from altamira.ads import keyword_guard as kg
from altamira.ads import ad_actions as aa
from altamira.ads import campaign_actions as ca
from altamira.ads import campaign_verification as cv

M='metrics.impressions, metrics.clicks, metrics.cost_micros, metrics.conversions, metrics.all_conversions'
RECOMMENDATION_LIMIT=250
RECOMMENDATIONS=("SELECT recommendation.resource_name, recommendation.type, recommendation.campaign,"
                 " recommendation.campaigns, recommendation.campaign_budget, recommendation.impact"
                 f" FROM recommendation WHERE recommendation.dismissed = FALSE LIMIT {RECOMMENDATION_LIMIT}")
QUERY={
 'recommendations':RECOMMENDATIONS,
 'ad_policy':"SELECT campaign.id, ad_group.id, ad_group_ad.resource_name, ad_group_ad.ad.type, ad_group_ad.primary_status, ad_group_ad.policy_summary.approval_status, ad_group_ad.policy_summary.review_status, ad_group_ad.policy_summary.policy_topic_entries FROM ad_group_ad WHERE ad_group_ad.status != REMOVED LIMIT 500",
 'asset_policy':"SELECT asset.resource_name, asset.type, asset.policy_summary.approval_status, asset.policy_summary.review_status, asset.policy_summary.policy_topic_entries FROM asset LIMIT 500",
 'campaign_config':"SELECT campaign.id, campaign.resource_name, campaign.name, campaign.status, campaign.primary_status, campaign.primary_status_reasons, campaign.advertising_channel_type, campaign.bidding_strategy_type, campaign.bidding_strategy, campaign.target_cpa.target_cpa_micros, campaign.network_settings.target_google_search, campaign.network_settings.target_search_network, campaign.network_settings.target_partner_search_network, campaign.network_settings.target_content_network, campaign.geo_target_type_setting.positive_geo_target_type, campaign_budget.resource_name, campaign_budget.amount_micros, campaign_budget.explicitly_shared FROM campaign WHERE campaign.status != REMOVED LIMIT 500",
 'groups':"SELECT campaign.id, campaign.name, ad_group.id, ad_group.resource_name, ad_group.name, ad_group.status, ad_group.primary_status, ad_group.primary_status_reasons, ad_group.type, ad_group.cpc_bid_micros, ad_group.effective_cpc_bid_micros FROM ad_group WHERE campaign.status != REMOVED AND ad_group.status != REMOVED LIMIT 500",
 'keyword_config':"SELECT campaign.id, ad_group.id, ad_group_criterion.resource_name, ad_group_criterion.status, ad_group_criterion.negative, ad_group_criterion.approval_status, ad_group_criterion.disapproval_reasons, ad_group_criterion.primary_status, ad_group_criterion.keyword.text, ad_group_criterion.keyword.match_type, ad_group_criterion.cpc_bid_micros, ad_group_criterion.effective_cpc_bid_micros FROM ad_group_criterion WHERE ad_group_criterion.type = KEYWORD AND ad_group_criterion.status != REMOVED AND ad_group.status != REMOVED AND campaign.status != REMOVED LIMIT 1000",
 'negatives':"SELECT campaign.id, campaign_criterion.resource_name, campaign_criterion.keyword.text, campaign_criterion.keyword.match_type FROM campaign_criterion WHERE campaign_criterion.type = KEYWORD AND campaign_criterion.negative = TRUE AND campaign_criterion.status != REMOVED LIMIT 1000",
 'ads':"SELECT campaign.id, ad_group.id, ad_group.name, ad_group_ad.resource_name, ad_group_ad.status, ad_group_ad.ad.id, ad_group_ad.ad.type, ad_group_ad.ad.final_urls, ad_group_ad.ad.responsive_search_ad.headlines, ad_group_ad.ad.responsive_search_ad.descriptions, ad_group_ad.ad_strength, ad_group_ad.policy_summary.approval_status, ad_group_ad.policy_summary.review_status, ad_group_ad.policy_summary.policy_topic_entries FROM ad_group_ad WHERE ad_group_ad.status != REMOVED AND ad_group_ad.ad.type = RESPONSIVE_SEARCH_AD LIMIT 500",
 'locations':"SELECT campaign.id, campaign_criterion.type, campaign_criterion.location.geo_target_constant, campaign_criterion.negative FROM campaign_criterion WHERE campaign_criterion.type IN (LOCATION, PROXIMITY, LOCATION_GROUP) AND campaign_criterion.status = ENABLED LIMIT 500",
 'goals':"SELECT campaign_conversion_goal.campaign, campaign_conversion_goal.category, campaign_conversion_goal.origin, campaign_conversion_goal.biddable FROM campaign_conversion_goal LIMIT 500",
 'assets':"SELECT campaign.id, campaign_asset.field_type, campaign_asset.status, asset.id, asset.name FROM campaign_asset WHERE campaign_asset.status != REMOVED LIMIT 500",
 'goal_config':"SELECT conversion_goal_campaign_config.campaign, conversion_goal_campaign_config.goal_config_level, conversion_goal_campaign_config.custom_conversion_goal FROM conversion_goal_campaign_config LIMIT 500",
 'account_goals':"SELECT customer_conversion_goal.category, customer_conversion_goal.origin, customer_conversion_goal.biddable FROM customer_conversion_goal LIMIT 100",
}

QUERY.update(aa.QUERY)
QUERY.update(ca.QUERY)
QUERY["rsa_config"]=QUERY["ads"].replace("ad_group_ad.ad.final_urls,", "ad_group_ad.ad.final_urls, ad_group_ad.ad.final_mobile_urls, ad_group_ad.ad.responsive_search_ad.path1, ad_group_ad.ad.responsive_search_ad.path2,").replace("ad_group_ad.ad_strength,", "ad_group_ad.ad_strength, ad_group_ad.action_items,")

def date_window(days,offset=0):
    if type(days)!=int or not 1<=days<=90 or type(offset)!=int or not 0<=offset<=180:raise e.Problem('Periodo inválido.')
    end=date.today()-timedelta(days=1+offset)
    return (end-timedelta(days=days-1)).isoformat(),end.isoformat()

CAMPAIGN_DETAIL_KINDS={'campaign_config','groups','keyword_config','keyword_performance',
                       'negatives','shared_negatives','ads','ad_policy','ad_performance','locations','goals','assets',
                       'goal_config','device','daily','conversion_breakdown'}|aa.SCOPED|ca.SCOPED

def _scope_campaign(c,kind,query,campaign_id):
    """Filter at the API before LIMIT/order, never filter a truncated account sample."""
    if campaign_id is None:return query
    if not isinstance(campaign_id,str) or not re.fullmatch(r'[0-9]{1,20}',campaign_id):
        raise e.Problem('campaign_id debe ser un ID numérico de campaña, sin prefijo ni otros caracteres.')
    if kind not in CAMPAIGN_DETAIL_KINDS:raise e.Problem('Este informe no admite filtro por campaña.')
    if kind in ('goals','goal_config'):
        field='campaign_conversion_goal.campaign' if kind=='goals' else 'conversion_goal_campaign_config.campaign'
        condition=field+" = 'customers/"+e.customer(c)+"/campaigns/"+campaign_id+"'"
    else:condition='campaign.id = '+campaign_id
    # All queries are fixed internal templates, never model-provided GAQL.
    head,tail=re.split(r'(?= ORDER BY | LIMIT )',query,maxsplit=1)
    return head+(' AND ' if ' WHERE ' in head else ' WHERE ')+condition+tail

def _normalize_live_goals(kind,rows):
    # v26 CampaignConversionGoal and CustomerConversionGoal declare biddable
    # as a non-optional proto3 bool. ProtoJSON may omit its default false.
    # Both fixed GAQL queries SELECT biddable explicitly. Interpret only
    # fresh rows with a complete goal identity, never historical/foreign
    # payloads or explicit null/malformed values.
    key={'goals':'campaignConversionGoal','account_goals':'customerConversionGoal'}.get(kind)
    if not key or (e.env('GOOGLE_ADS_API_VERSION') or 'v26')!='v26':return rows
    result=[]
    for row in rows:
        g=row.get(key,{})
        if (isinstance(g,dict) and mg.valid_goal_pair(g) and 'biddable' not in g
                and (kind!='goals' or isinstance(g.get('campaign'),str) and re.fullmatch(r'customers/[0-9]{10}/campaigns/[0-9]{1,20}',g['campaign']))):
            row={**row,key:{**g,'biddable':False,'biddableSource':'proto3_default_v26'}}
        result.append(row)
    return result

def read(c,kind,days=30,offset=0,*,campaign_id=None):
    if kind=='shared_negatives':
        if campaign_id is not None and (not isinstance(campaign_id,str) or not re.fullmatch(r'[0-9]{1,20}',campaign_id)):
            raise e.Problem('ID de campaña inválido.')
        rows=kg.read_shared(c)['entries']
        return [r for r in rows if campaign_id is None or r['campaign_id'] in ('*',campaign_id)]
    if kind in QUERY:
        query=QUERY[kind]
        if kind=='recommendations' and e.OMIT_MEASUREMENT.get():
            # Impact contains conversion estimates even when no metric is selected.
            query=query.replace(', recommendation.impact','')
        rows=e.query(c,_scope_campaign(c,kind,query,campaign_id),1000)
        if kind in ('ads','rsa_config','ad_policy','asset_policy','asset_catalog'):
            for row in rows:
                policy=row.get('asset' if kind in ('asset_catalog','asset_policy') else 'adGroupAd',{}).get('policySummary',{})
                if isinstance(policy.get('policyTopicEntries'),list):
                    policy['policyTopicEntries']=[{key:x[key] for key in ('topic','type','constraints') if key in x} for x in policy['policyTopicEntries'] if isinstance(x,dict)]
        return _normalize_live_goals(kind,rows)
    if kind in ('account','conversions','geo'):
        if campaign_id is not None:raise e.Problem('Este informe no admite filtro por campaña.')
        return e.report(c,kind,days)
    a,b=date_window(days,offset); where=f"segments.date BETWEEN '{a}' AND '{b}'"
    specs={
      'campaign_performance':f"SELECT campaign.id, campaign.name, campaign.status, campaign.advertising_channel_type, {M} FROM campaign WHERE {where} AND campaign.status != REMOVED ORDER BY metrics.cost_micros DESC LIMIT 500",
      'keyword_performance':f"SELECT campaign.id, campaign.name, ad_group.id, ad_group.name, ad_group_criterion.resource_name, ad_group_criterion.status, ad_group_criterion.keyword.text, ad_group_criterion.keyword.match_type, {M} FROM keyword_view WHERE {where} ORDER BY metrics.cost_micros DESC LIMIT 500",
      'term_performance':f"SELECT campaign.id, campaign.name, ad_group.id, search_term_view.search_term, search_term_view.status, {M} FROM search_term_view WHERE {where} ORDER BY metrics.cost_micros DESC LIMIT 500",
      'ad_performance':f"SELECT campaign.id, ad_group.id, ad_group_ad.resource_name, ad_group_ad.ad.id, ad_group_ad.status, {M} FROM ad_group_ad WHERE {where} ORDER BY metrics.cost_micros DESC LIMIT 500",
      'device':f"SELECT campaign.id, segments.device, {M} FROM campaign WHERE {where} ORDER BY metrics.cost_micros DESC LIMIT 500",
      'daily':f"SELECT campaign.id, segments.date, {M} FROM campaign WHERE {where} ORDER BY segments.date DESC LIMIT 500",
      'landing':f"SELECT campaign.id, landing_page_view.unexpanded_final_url, {M} FROM landing_page_view WHERE {where} ORDER BY metrics.cost_micros DESC LIMIT 500",
      'conversion_breakdown':f"SELECT campaign.id, segments.conversion_action, metrics.conversions, metrics.all_conversions FROM campaign WHERE {where} LIMIT 500",
    }
    specs.update(aa.performance_queries(where,M))
    specs.update(ca.performance_queries(where,M))
    if kind not in specs:raise e.Problem('Informe no autorizado.')
    return e.query(c,_scope_campaign(c,kind,specs[kind],campaign_id),500)

def metrics(rows):
    vals=[sum(float(x.get('metrics',{}).get(k,0) or 0) for x in rows) for k in ('impressions','clicks','costMicros','conversions','allConversions')]
    im,click,cost,conv,allconv=vals; cost/=1e6
    return {'impressions':int(im),'clicks':int(click),'cost':round(cost,2),'conversions':round(conv,3),'all_conversions':round(allconv,3),'ctr_pct':round(100*click/im,2) if im else None,'cpc':round(cost/click,2) if click else None,'cvr_pct':round(100*conv/click,2) if click else None,'cpa':round(cost/conv,2) if conv else None}

def _services(value, fallback=()):
    """Only an explicit list/tuple is a catalogue; a bare string is one item, never split."""
    if value is None:
        return list(fallback)
    if isinstance(value, str):
        return [value] if value.strip() else []
    if isinstance(value, (list, tuple)):
        return [str(x) for x in value if isinstance(x, str) and x.strip()]
    raise e.Problem('approved_services/excluded_services debe ser una lista de textos.')


def profile(c):
    defaults={
      'psicología':'Priorizar solicitudes verificadas y servicios autorizados. No usar remarketing sanitario ni datos clínicos.',
      'fisioterapia':'Priorizar intención transaccional local; comprobar modalidad, precio, disponibilidad y zona de servicio.',
      'coaching':'Alinear intención, servicio y landing; distinguir solicitudes de clics de contacto. Evitar promesas garantizadas.'
    }
    ready=mg.ready(c)
    goal=str(c.get('lead_goal') or 'Solicitud confirmada')
    # The warning is only removed when the measurement is actually ready.
    if ready:goal=goal.removesuffix('; verificar la medición')
    elif 'verificar la medición' not in goal:goal+='; verificar la medición'
    return {'target_cpa':c.get('target_cpa'),'conversion_lag_days':c.get('conversion_lag_days',3),'min_clicks':c.get('min_clicks',30),'lead_goal':goal,'notes':c.get('strategy_notes',defaults.get(c.get('sector','').casefold(),'')),'verified_measurement':ready,'measurement_declared_by_operator':c.get('verified_measurement') is True,'automation_measurement_ready':ready,'approved_lead_actions':c.get('approved_lead_actions',[]),
            # Explicit catalogue only: never inferred from a saved draft.
            'approved_services':_services(c.get('approved_services'),c.get('services') or ()),
            'excluded_services':_services(c.get('excluded_services')),
            'landing_urls':c.get('landing_urls',[]),'ga4_property':c.get('ga4_property',''),'gsc_site':c.get('gsc_site',''),'gtm_account':c.get('gtm_account',''),'gtm_container':c.get('gtm_container',''),'gtm_test_workspace':str(c.get('gtm_test_workspace','')),'gtm_test_destination':str(c.get('gtm_test_destination',''))}

def diagnosis(c,days=30):
    p=profile(c); lag=p['conversion_lag_days']; data={};errors={}
    for k in ('account','campaign_config','campaign_performance','keyword_config','keyword_performance','term_performance','conversions','goals','goal_config','account_goals','ads','groups','negatives','locations','assets','device','landing','conversion_breakdown'):
        try:data[k]=read(c,k,days,lag if 'performance' in k or k in ('device','landing','conversion_breakdown') else 0)
        except e.Problem as ex:errors[k]=str(ex)
    try:previous=metrics(read(c,'campaign_performance',days,days+lag))
    except e.Problem as ex:previous=None;errors['previous']=str(ex)
    cur=metrics(data['campaign_performance']) if 'campaign_performance' in data else None
    flags=[]
    def f(level,section,message,detail=None):flags.append({'level':level,'section':section,'message':message,'detail':detail})
    if not p['verified_measurement']:f('critical','Medición','Los objetivos de negocio no se han confirmado. No optimizar pujas por conversiones hasta verificar la calidad.')
    if 'conversions' in data and not any(r.get('conversionAction',{}).get('primaryForGoal') and r.get('conversionAction',{}).get('status')=='ENABLED' for r in data['conversions']):f('critical','Medición','No se encuentra acción primaria habilitada; revisar objetivos de campaña.')
    if 'campaign_config' in data and not any(r.get('campaign',{}).get('status')=='ENABLED' for r in data['campaign_config']):f('high','Entrega','No hay campañas habilitadas en el inventario devuelto.')
    for r in data.get('campaign_config',[]):
        cam=r.get('campaign',{});n=cam.get('networkSettings',{})
        if cam.get('advertisingChannelType')=='SEARCH' and (n.get('targetPartnerSearchNetwork') or n.get('targetContentNetwork') or n.get('targetSearchNetwork')):
            f('review','Redes','Revisar redes adicionales frente a rendimiento segmentado.',cam.get('name'))
    candidates=[]
    for r in data.get('keyword_performance',[]):
        m=metrics([r]);k=r.get('adGroupCriterion',{});target=p['target_cpa']
        if k.get('status')=='ENABLED' and m['conversions']==0 and m['clicks']>=p['min_clicks'] and target and m['cost']>=2*float(target):
            candidates.append({'criterion':k.get('resourceName'),'keyword':k.get('keyword',{}),'campaign':r.get('campaign',{}),'metrics':m,'reason':'Gasto ≥ 2× CPA objetivo, muestra mínima de clics, cero conversiones observadas; no es prueba de irrelevancia.'})
    if candidates:f('review','Keywords',f'{len(candidates)} keywords candidatas a revisión, no pausa automática.')
    # Search terms remain local: no text in model payload.
    terms=data.get('term_performance',[]); term_summary=metrics(terms) if 'term_performance' in data else None
    if errors:f('review','Cobertura',f'{len(errors)} consultas no disponibles; no confundir con cero datos.')
    if any(len(v)>= (1000 if k in ('keyword_config','negatives') else 500) for k,v in data.items()):f('review','Cobertura','Algunos informes pueden estar truncados; no extrapolar totales a toda la cuenta.')
    return {'period':date_window(days,lag),'previous_period':date_window(days,lag+days),'lag_days':lag,'current':cur,'previous':previous,'flags':flags,'errors':errors,'candidates':candidates[:100],'term_summary':term_summary,'data':data,'generated_at':datetime.now(timezone.utc).isoformat()}

def model_audit(a):
    # No raw user queries, URL query parameters, or private landing contents.
    d={k:v[:35] for k,v in a['data'].items() if k not in ('term_performance','landing')}
    return {**{k:v for k,v in a.items() if k!='data'},'data':d,'coverage':'Muestra de hasta 35 filas por informe; términos de búsqueda solo en UI local.'}

def kwideas(c,seeds):
    seeds=e.strings(seeds,1,20,80,'Semillas')
    if not c.get('geo_ids'):raise e.Problem('Configura primero las ubicaciones autorizadas.')
    v=e.env('GOOGLE_ADS_API_VERSION') or 'v26'
    if not re.fullmatch(r'v\d+',v):raise e.Problem('Versión inválida.')
    h={'Authorization':'Bearer '+e.token()}
    if e.env('GOOGLE_ADS_LOGIN_CUSTOMER_ID'):h['login-customer-id']=e.env('GOOGLE_ADS_LOGIN_CUSTOMER_ID').replace('-','')
    result=e.request(f'https://googleads.googleapis.com/{v}/customers/{e.customer(c)}:generateKeywordIdeas',{'keywordSeed':{'keywords':seeds},'geoTargetConstants':['geoTargetConstants/'+str(x) for x in c['geo_ids']],'language':'languageConstants/1003','keywordPlanNetwork':'GOOGLE_SEARCH','pageSize':100},h)
    return {'rows':[{'text':r.get('text'),'metrics':r.get('keywordIdeaMetrics',{})} for r in result.get('results',[])[:100]],'truncated':bool(result.get('nextPageToken')),'note':'Estimaciones, no conversiones. Explorer puede restringir este método.'}

def resource(c,x,typ):
    if not isinstance(x,str) or not re.fullmatch(r'customers/'+e.customer(c)+'/'+typ+r'/\d+(?:~\d+)?',x):raise e.Problem('Recurso fuera de la cuenta o tipo incorrecto.')
    return x
def landing(c,url):
    u=urllib.parse.urlsplit(e.txt(url,500,'Landing'));d=c['domain'].removeprefix('www.')
    if u.scheme!='https' or u.hostname not in (d,'www.'+d) or u.username or u.password or u.port or u.query or u.fragment:raise e.Problem('Landing fuera del dominio autorizado.')
    return url
def budget_check(c,inv,actions):
    """Conservative aggregate exposure: not a Google billing cap."""
    cap=e.money(c.get('monthly_cap'),'Techo mensual total del cliente')
    cams=inv['campaign_config']
    active={r['campaign']['resourceName'] for r in cams if r['campaign'].get('status')=='ENABLED'}
    active.update(a['target'] for a in actions if a['type']=='enable_campaign')
    active.difference_update(a['target'] for a in actions if a['type']=='pause_campaign')
    overrides={a['target']:Decimal(a['daily_eur']) for a in actions if a['type'] in ('increase_budget','reduce_budget')}
    budgets={}
    for r in cams:
        key=r['campaign']['resourceName']
        if key not in active and key not in overrides:continue
        b=r.get('campaignBudget',{})
        if not b.get('resourceName') or not b.get('amountMicros'):raise e.Problem('Presupuesto diario no verificable.')
        amt=overrides.get(key,Decimal(b['amountMicros'])/1000000)
        if amt<=0:raise e.Problem('Presupuesto no verificable.')
        budgets[b['resourceName']]=max(amt,budgets.get(b['resourceName'],Decimal(0)))
    daily=sum(budgets.values(),Decimal(0));monthly=daily*Decimal('30.4')
    if monthly>cap:raise e.Problem('La exposición mensual estimada de la cuenta supera el techo del cliente.')
    return {'daily':str(daily),'monthly_estimate':str(monthly),'cap':str(cap)}

def action_plan(c,p):
    if not isinstance(p,dict):raise e.Problem('Plan inválido: se requiere un objeto con title, objective, evaluation y actions (lista de operaciones).')
    actions=p.get('actions')
    if not isinstance(actions,list) or not 1<=len(actions)<=20:raise e.Problem('De 1 a 20 acciones por lote.')
    out=[]
    for a in actions:
        if not isinstance(a,dict):raise e.Problem('Acción inválida.')
        t=a.get('type');reason=e.txt(a.get('reason'),800,'Justificación')
        r={'type':t,'reason':reason}
        if t in ca.TYPES:
            out.append(ca.normalize(c,a,r));continue
        if t in aa.TYPES:
            out.append(aa.normalize(c,a,r,landing));continue
        if t in sa.TARGETS:
            out.append(sa.normalize(c,a,r,resource));continue
        if t in ('pause_campaign','enable_campaign','disable_partners','reduce_budget','increase_budget','change_bidding','add_negative'):
            r['target']=resource(c,a.get('target'),'campaigns')
        elif t in ('pause_keyword','add_keyword','add_rsa','pause_ad'):
            r['target']=resource(c,a.get('target'),{'pause_keyword':'adGroupCriteria','add_keyword':'adGroups','add_rsa':'adGroups','pause_ad':'adGroupAds'}[t])
        else:raise e.Problem('Tipo de acción no permitido.')
        if t in ('add_negative','add_keyword'):
            r['text']=e.txt(a.get('text'),80,'Keyword')
            r['match']=a.get('match')
            if r['match'] not in ('EXACT','PHRASE'):raise e.Problem('Solo exacta o frase.')
        if t in ('reduce_budget','increase_budget'):
            amount=e.money(a.get('daily_eur'),'Presupuesto diario')
            if amount!=amount.quantize(Decimal('.01')):raise e.Problem('Presupuesto: máximo dos decimales.')
            r['daily_eur']=str(amount)
        if t=='change_bidding':
            r['strategy']=a.get('strategy')
            if r['strategy'] not in ('MAXIMIZE_CONVERSIONS','TARGET_CPA'):raise e.Problem('Estrategia no soportada.')
            if r['strategy']=='TARGET_CPA':r['target_cpa']=str(e.money(a.get('target_cpa'),'CPA objetivo'))
        if t=='add_rsa':
            r['landing']=landing(c,a.get('landing'))
            r['headlines']=e.strings(a.get('headlines'),3,15,30,'Titulares')
            r['descriptions']=e.strings(a.get('descriptions'),2,4,90,'Descripciones')
        out.append(r)
    keys=[(a['type'],a['target'],a.get('text',a.get('name','')).casefold(),a.get('match','')) for a in out]
    if len(set(keys))!=len(keys):raise e.Problem('Operaciones duplicadas.')
    for target in {a['target'] for a in out}:
        types={a['type'] for a in out if a['target']==target}
        if {'pause_ad_group','enable_ad_group'}<=types or {'pause_keyword','enable_keyword'}<=types or {'pause_ad','enable_ad'}<=types or {'pause_campaign','enable_campaign'}<=types or {'increase_budget','reduce_budget'}<=types:raise e.Problem('Acciones incompatibles.')
    if any(a['type'] in ({'increase_budget','enable_campaign','change_bidding'}|sa.SINGLE_ACTION) for a in out) and len(out)!=1:raise e.Problem('Activación, aumento y puja requieren planes independientes.')
    if any(a['type']=='add_group_negative' for a in out) and len(out)!=1:raise e.Problem('Negativa de grupo requiere una propuesta independiente.')
    return {'title':e.txt(p.get('title'),120,'Título'),'objective':e.txt(p.get('objective'),800,'Objetivo'),'evaluation':e.txt(p.get('evaluation'),800,'Evaluación'),'actions':out}

# Every action declares the full account datasets needed to derive its diff.
# Keep campaign_config unfiltered: shared-budget and total-exposure guards
# must continue to see the entire account. Never substitute saved evidence.
INVENTORY_KINDS=('campaign_config','groups','keyword_config','negatives','ads')
INVENTORY_DEPENDENCIES={
    'pause_campaign':(), 'disable_partners':(), 'reduce_budget':(),
    'increase_budget':(), 'change_bidding':(),
    'enable_campaign':('groups','keyword_config','negatives','ads'),
    'pause_keyword':('keyword_config',), 'pause_ad':('ads',),
    'add_rsa':('groups','ads'), 'add_keyword':('groups','keyword_config','negatives'),
    'add_negative':('keyword_config','negatives'),
    'create_ad_group':('groups',), 'pause_ad_group':('groups',),
    'enable_ad_group':('groups','keyword_config','negatives','ads'),
    'enable_keyword':('groups','keyword_config','negatives'),
    'enable_ad':('groups','ads'),
    'set_group_cpc':('groups','keyword_config'),
    'set_keyword_cpc':('groups','keyword_config'),
    'set_manual_cpc':('groups','keyword_config'),
    'add_group_negative':('groups','keyword_config','negatives'),
}

INVENTORY_DEPENDENCIES.update(aa.DEPS)
INVENTORY_DEPENDENCIES.update(ca.DEPS)
ADVANCED_INVENTORY=tuple(dict.fromkeys(k for deps in (*aa.DEPS.values(),*ca.DEPS.values()) for k in deps if k not in INVENTORY_KINDS))

def inventory(c,p=None,*,preflight=False):
    required=set(INVENTORY_KINDS)
    if p is not None:
        actions=action_plan(c,p)['actions']
        required={'campaign_config'}
        if not preflight:
            for a in actions:
                required.update(INVENTORY_DEPENDENCIES[a['type']])
        elif len(actions)!=1 or actions[0]['type'] not in ('enable_campaign','change_bidding'):
            raise e.Problem('Preflight de inventario no aplicable.')
    elif preflight:
        raise e.Problem('Preflight requiere una acción concreta.')
    # The empty slots are deliberately unqueried, not evidence that no
    # resources exist. Only internal build/verify for the same plan may use
    # this dictionary; never expose it as a complete account snapshot.
    data={k:[] for k in INVENTORY_KINDS}
    for k in (*INVENTORY_KINDS,*ADVANCED_INVENTORY):
        if k not in required:continue
        rows=read(c,k)
        if len(rows)>=(1000 if k in ('keyword_config','negatives') else 500):raise e.Problem('Inventario posiblemente truncado; no se puede validar con seguridad.')
        data[k]=rows
    if p is not None and not preflight:
        geos=[a['geo_id'] for a in actions if a['type'] in ('add_location','exclude_location')]
        if geos:data['geo_catalog']=ca.geo_lookup(c,geos)
    return data

def build(c,p,inv):
    p=action_plan(c,p)
    cams={r['campaign']['resourceName']:r for r in inv['campaign_config']}
    groups={r['adGroup']['resourceName']:r for r in inv['groups']}
    kws={r['adGroupCriterion']['resourceName']:r for r in inv['keyword_config']}
    ads={r['adGroupAd']['resourceName']:r for r in inv['ads']}
    byid={str(r['campaign']['id']):r for r in inv['campaign_config']}
    ops=[];diff=[];target_snap=[];warnings=[]
    if 'shared_negatives' in inv:target_snap.append(inv['shared_negatives'])
    exposure=None
    if any(a['type'] in ('increase_budget','enable_campaign','change_bidding') for a in p['actions']):
        exposure=budget_check(c,inv,p['actions'])
        target_snap.extend(inv['campaign_config'])
    def op(t,mode,val,mask=None):
        obj={mode:val}
        if mask:obj['updateMask']=mask
        ops.append({t+'Operation':obj})
    for a in p['actions']:
        t=a['type'];target=a['target']
        if t in ca.TYPES:
            cam,before,after,notes,live=ca.make(c,a,inv,target_snap,op)
            if live:
                if not mg.ready(c):raise e.Problem('Medición de leads no verificada para ampliar tráfico o cambiar pujas en servicio.')
                exposure=budget_check(c,inv,[]);target_snap.extend(inv['campaign_config'])
            warnings.extend(notes)
            diff.append({'campaign_status':cam['campaign']['status'],'warnings':notes,'action':t,'campaign_id':str(cam['campaign']['id']),'campaign':cam['campaign'].get('name'),'target':target,'before':before,'after':after,'reason':a['reason'],'requires_live_gate':live})
            continue
        if t in aa.TYPES:
            cam,before,after,notes,live,urls=aa.make(c,a,inv,target_snap,op,landing)
            if live:
                if not mg.ready(c):raise e.Problem('Medición de leads no verificada para cambios en servicio.')
                exposure=budget_check(c,inv,[]);target_snap.extend(inv['campaign_config'])
            warnings.extend(notes)
            diff.append({'campaign_status':cam['campaign']['status'],'warnings':notes,'action':t,'campaign_id':str(cam['campaign']['id']),'campaign':cam['campaign'].get('name'),'target':target,'before':before,'after':after,'reason':a['reason'],'requires_live_gate':live,'destinations':urls})
            continue
        new_index={'campaigns':cams,'adGroups':groups,'adGroupCriteria':kws,'adGroupAds':ads}
        row=(new_index[sa.TARGETS[t]] if t in sa.TARGETS else cams if t in ('pause_campaign','enable_campaign','disable_partners','reduce_budget','increase_budget','change_bidding','add_negative') else groups if t in ('add_keyword','add_rsa') else kws if t=='pause_keyword' else ads).get(target)
        if not row:raise e.Problem('Recurso no existe en inventario actual: '+target)
        cid=str(row['campaign']['id']);cam=byid.get(cid)
        if not cam or cam['campaign'].get('advertisingChannelType')!='SEARCH':raise e.Problem('Solo se modifican campañas Search en esta versión.')
        target_snap.append(row);target_snap.append(cam)
        notes=[]
        def keyword_check(kind,key,gid,cid):
            target_snap.extend(r for k in ('keyword_config','negatives') for r in inv[k] if str(r['campaign']['id'])==cid)
            notes.extend(kg.check(inv,kind,key,gid,cid))
        if t in sa.TARGETS:
            if cam['campaign'].get('status')=='ENABLED' and t in (sa.ENABLE_TYPES|{'set_group_cpc','set_keyword_cpc'}):
                exposure=budget_check(c,inv,[])
            before,after=sa.make(c,a,row,cam,inv,target_snap,op,budget_check=budget_check,measurement_ready=mg.ready,keyword_check=keyword_check)
        elif t=='pause_campaign':
            if row['campaign'].get('status')!='ENABLED':raise e.Problem('Campaña no habilitada.')
            op('campaign','update',{'resourceName':target,'status':'PAUSED'},'status');before='ENABLED';after='PAUSED'
        elif t=='enable_campaign':
            if row['campaign'].get('status')!='PAUSED':raise e.Problem('Campaña no pausada.')
            if not profile(c)['verified_measurement']:raise e.Problem('Confirma primero la medición de leads.')
            ready_groups={str(r['adGroup']['id']) for r in inv['groups'] if str(r['campaign']['id'])==cid and r['adGroup'].get('status')=='ENABLED'}
            ready_ads={str(r['adGroup']['id']) for r in inv['ads'] if str(r['campaign']['id'])==cid and r['adGroupAd'].get('status')=='ENABLED' and r['adGroupAd'].get('policySummary',{}).get('approvalStatus')=='APPROVED'}
            ready_keywords={str(r['adGroup']['id']) for r in inv['keyword_config'] if str(r['campaign']['id'])==cid and r['adGroupCriterion'].get('status')=='ENABLED' and not r['adGroupCriterion'].get('negative')}
            if any(str(r['campaign']['id'])==cid and str(r['adGroup']['id']) in ready_groups and r['adGroupAd'].get('status')=='ENABLED' and r['adGroupAd'].get('policySummary',{}).get('approvalStatus')!='APPROVED' for r in inv['ads']):raise e.Problem('Hay RSA habilitados sin aprobación plena; revisar políticas antes de activar automáticamente.')
            if not ready_groups or not ready_groups<=ready_ads & ready_keywords:raise e.Problem('Todos los grupos habilitados necesitan RSA aprobado y keyword positiva habilitada.')
            target_snap.extend(r for k in ('groups','ads','keyword_config') for r in inv[k] if str(r['campaign']['id'])==cid)
            for kw in inv['keyword_config']:
                if str(kw['campaign']['id'])==cid and str(kw['adGroup']['id']) in ready_groups and kw['adGroupCriterion'].get('status')=='ENABLED' and not kw['adGroupCriterion'].get('negative'):
                    keyword_check('enable_keyword',kw['adGroupCriterion']['keyword'],str(kw['adGroup']['id']),cid)
                    if row['campaign'].get('biddingStrategyType')=='MANUAL_CPC':
                        bid=sa.amount(kw['adGroupCriterion'].get('effectiveCpcBidMicros'))
                        if bid<=0 or bid>sa.amount(row['campaignBudget'].get('amountMicros')):raise e.Problem('CPC efectivo de keyword fuera de límites o desconocido.')

            op('campaign','update',{'resourceName':target,'status':'ENABLED'},'status');before='PAUSED';after='ENABLED'
        elif t=='change_bidding':
            if not profile(c)['verified_measurement']:raise e.Problem('Medición de leads no verificada.')
            campaign=row['campaign']
            if campaign.get('biddingStrategy'):raise e.Problem('Puja de cartera no soportada.')
            before=campaign.get('biddingStrategyType')
            strategy=a['strategy']
            if strategy=='MAXIMIZE_CONVERSIONS':
                if before==strategy:raise e.Problem('Estrategia ya activa.')
                op('campaign','update',{'resourceName':target,'maximizeConversions':{}},'maximize_conversions.target_cpa_micros')
            else:
                target_cpa=Decimal(a['target_cpa'])
                if not c.get('target_cpa') or target_cpa>Decimal(str(c['target_cpa'])):raise e.Problem('CPA propuesto supera el objetivo comercial autorizado.')
                op('campaign','update',{'resourceName':target,'targetCpa':{'targetCpaMicros':str(int(target_cpa*1000000))}},'target_cpa.target_cpa_micros')
            after={'strategy':strategy,'target_cpa':a.get('target_cpa')}
        elif t=='disable_partners':
            n=row['campaign'].get('networkSettings',{});before={k:n.get(k,False) for k in ('targetSearchNetwork','targetPartnerSearchNetwork','targetContentNetwork')}
            if not any(before.values()):raise e.Problem('Redes adicionales ya desactivadas.')
            after={k:False for k in before};op('campaign','update',{'resourceName':target,'networkSettings':after},'network_settings.target_search_network,network_settings.target_partner_search_network,network_settings.target_content_network')
        elif t in ('reduce_budget','increase_budget'):
            b=row['campaignBudget'];before=Decimal(b.get('amountMicros','0'))/1000000;after=Decimal(a['daily_eur'])
            if b.get('explicitlyShared') is not False:raise e.Problem('Presupuesto compartido o no confirmado; no se toca.')
            if t=='reduce_budget' and (after>=before or after<before*Decimal('.8')):raise e.Problem('Solo reducción de hasta 20% por propuesta.')
            if t=='increase_budget' and after<=before:raise e.Problem('El aumento debe superar el importe actual.')
            if sum(r.get('campaignBudget',{}).get('resourceName')==b['resourceName'] for r in inv['campaign_config'])!=1:raise e.Problem('Presupuesto utilizado por varias campañas.')
            op('campaignBudget','update',{'resourceName':b['resourceName'],'amountMicros':str(int(after*1000000))},'amount_micros');before=str(before);after=str(after)
        elif t=='pause_keyword':
            k=row['adGroupCriterion']
            if k.get('negative') or k.get('status')!='ENABLED':raise e.Problem('No es keyword positiva habilitada.')
            op('adGroupCriterion','update',{'resourceName':target,'status':'PAUSED'},'status');before=k;after='PAUSED'
        elif t=='pause_ad':
            ad=row['adGroupAd']
            if ad.get('status')!='ENABLED':raise e.Problem('Anuncio no habilitado.')
            # Do not silently leave ad group without a live RSA.
            siblings=[r for r in inv['ads'] if str(r['adGroup']['id'])==str(row['adGroup']['id']) and r['adGroupAd'].get('status')=='ENABLED' and r['adGroupAd']['resourceName']!=target]
            if not siblings or any(x['type']=='pause_ad' and x['target'] in {s['adGroupAd']['resourceName'] for s in siblings} for x in p['actions']):raise e.Problem('Debe quedar otro RSA habilitado; pausa masiva bloqueada.')
            target_snap.extend(siblings);op('adGroupAd','update',{'resourceName':target,'status':'PAUSED'},'status');before='ENABLED';after='PAUSED'
        elif t in ('add_keyword','add_negative'):
            key={'text':a['text'],'matchType':a['match']}
            gid=str(row.get('adGroup',{}).get('id',''))
            keyword_check(t,key,gid,cid)
            if t=='add_negative':op('campaignCriterion','create',{'campaign':target,'negative':True,'keyword':key})
            else:op('adGroupCriterion','create',{'adGroup':target,'status':'PAUSED','keyword':key})
            before='No existe';after=key
        else:
            gid=str(row['adGroup']['id']);siblings=[r for r in inv['ads'] if str(r['adGroup']['id'])==gid];target_snap.extend(siblings)
            if len(siblings)+sum(1 for other in p['actions'] if other['type']=='add_rsa' and other['target']==target)>3:raise e.Problem('Grupo ya tiene 3 RSA no retirados; revisar antes de añadir.')
            ad={'finalUrls':[a['landing']],'responsiveSearchAd':{'headlines':[{'text':x} for x in a['headlines']],'descriptions':[{'text':x} for x in a['descriptions']]}}
            op('adGroupAd','create',{'adGroup':target,'status':'PAUSED','ad':ad});before='No existe';after=ad
        if notes:warnings.extend(notes)
        diff.append({'campaign_status':cam['campaign'].get('status'),'warnings':list(dict.fromkeys(notes)),'action':t,'campaign_id':cid,'campaign':cam['campaign'].get('name'),'target':target,'before':before,'after':after,'reason':a['reason']})
    # Detect opposing proposed positive and negative keywords in same campaign conservatively.
    if any(a['type'] in ('add_negative','add_group_negative') for a in p['actions']) and any(a['type']=='add_keyword' for a in p['actions']):raise e.Problem('Separa altas de positivas y negativas en lotes distintos.')
    # Stable canonical fingerprint from actual state, account and operations, not metrics.
    stamp=hashlib.sha256(json.dumps({'customer':e.customer(c),'rows':sorted(json.dumps(x,sort_keys=True,ensure_ascii=False) for x in target_snap),'ops':ops,'exposure':exposure},sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    return {'operations':ops,'diff':diff,'fingerprint':stamp,'exposure':exposure,'warnings':list(dict.fromkeys(warnings))}
def autonomous_preflight(c,p,grant,inv):
    """Fail closed: only a specifically delegated campaign/action; no budget mutation."""
    p=action_plan(c,p)
    if len(p['actions'])!=1:raise e.Problem('Autonomía limitada a una acción.')
    a=p['actions'][0];t=a['type']
    if t not in ('enable_campaign','change_bidding') or grant['action']!=t or grant['target']!=a['target']:raise e.Problem('Sin autorización autónoma específica.')
    if grant['customer']!=e.customer(c):raise e.Problem('Cuenta distinta a la autorizada.')
    if not mg.ready(c):raise e.Problem('Medición no confirmada para automatización: revisa las acciones Ads de lead real en el perfil.')
    acc=e.report(c,'account')
    if len(acc)!=1 or str(acc[0].get('customer',{}).get('id'))!=e.customer(c) or acc[0].get('customer',{}).get('currencyCode')!='EUR':raise e.Problem('Cuenta EUR no confirmada.')
    row=next((x for x in inv['campaign_config'] if x['campaign']['resourceName']==a['target']),None)
    if not row:raise e.Problem('Campaña no encontrada.')
    if row['campaignBudget'].get('explicitlyShared') is not False:raise e.Problem('Presupuesto compartido o desconocido; autonomía bloqueada.')
    daily=Decimal(row['campaignBudget']['amountMicros'])/1000000
    if daily>Decimal(grant['max_daily']):raise e.Problem('Presupuesto actual superior al autorizado.')
    exposure=budget_check(c,inv,p['actions'])
    # Actual cost MTD + conservative remaining daily allowance; account totals, including other channels.
    from zoneinfo import ZoneInfo
    tz=acc[0]['customer'].get('timeZone')
    if not tz:raise e.Problem('Zona horaria de la cuenta desconocida.')
    today=datetime.now(ZoneInfo(tz)).date()
    first=today.replace(day=1);next_month=(first+timedelta(days=32)).replace(day=1)
    cost=e.query(c,f"SELECT metrics.cost_micros FROM customer WHERE segments.date BETWEEN '{first}' AND '{today}'",2)
    if len(cost)>1:raise e.Problem('Gasto acumulado no verificable.')
    spent=Decimal(cost[0].get('metrics',{}).get('costMicros',0) if cost else 0)/1000000
    projected=spent+Decimal(exposure['daily'])*Decimal((next_month-today).days+1)
    if projected>Decimal(exposure['cap']):raise e.Problem('Gasto acumulado más proyección conservadora supera techo mensual.')
    cid=str(row['campaign']['id'])
    measurement=mg.check(c,a['target'],read)
    if t=='enable_campaign':
        cv.gate(c,a['target'],automatic=True)
        locations=read(c,'locations')
        actual=ca.active_geo_ids([r for r in locations if str(r['campaign']['id'])==cid])
        if len(locations)>=500 or not actual or not actual<=set(map(str,c.get('geo_ids',[]))):raise e.Problem('Ubicaciones positivas no autorizadas o no verificables.')
        if row['campaign'].get('geoTargetTypeSetting',{}).get('positiveGeoTargetType')!='PRESENCE':raise e.Problem('Segmentación geográfica debe ser PRESENCE.')
        if row['campaign'].get('networkSettings',{}).get('targetGoogleSearch') is not True:raise e.Problem('Red principal de Google Search no verificada.')
        if any(row['campaign'].get('networkSettings',{}).get(k) for k in ('targetSearchNetwork','targetPartnerSearchNetwork','targetContentNetwork')):raise e.Problem('Redes adicionales activas; revisar antes de activar automáticamente.')
    if t=='change_bidding':
        if row['campaign'].get('status')!='ENABLED':raise e.Problem('Solo cambiar puja de campañas activas.')
        if not c.get('target_cpa'):raise e.Problem('Configura CPA objetivo comercial.')
        lag=profile(c)['conversion_lag_days']
        rows=read(c,'campaign_performance',30,lag)
        if len(rows)>=500:raise e.Problem('Muestra de rendimiento truncada.')
        m=metrics([r for r in rows if str(r['campaign']['id'])==cid])
        # Historical aggregates may include old page_view goals. Use only
        # conversions attributed to currently verified biddable lead actions.
        breakdown=read(c,'conversion_breakdown',30,lag)
        if len(breakdown)>=500:raise e.Problem('Desglose de conversiones posiblemente truncado.')
        verified=set(measurement['approved_actions'])
        lead_count=sum(float(r.get('metrics',{}).get('conversions',0) or 0) for r in breakdown
                       if str(r.get('campaign',{}).get('id'))==cid and r.get('segments',{}).get('conversionAction') in verified)
        if not math.isfinite(lead_count) or lead_count<0:raise e.Problem('Recuento de leads inválido.')
        m['conversions']=lead_count;m['cpa']=round(m['cost']/lead_count,2) if lead_count else None
        if m['conversions']<30 or m['clicks']<profile(c)['min_clicks'] or not m['cpa']:raise e.Problem('Muestra insuficiente para cambios autónomos de puja (regla local: 30 conversiones maduras).')
        if a['strategy']=='TARGET_CPA':
            target=Decimal(a['target_cpa']);actual=Decimal(str(m['cpa']))
            if not actual*Decimal('.8')<=target<=actual*Decimal('1.2'):raise e.Problem('CPA propuesto fuera de ±20% del CPA histórico.')
        if m['cpa']>float(c['target_cpa'])*1.2:raise e.Problem('CPA histórico demasiado alejado del objetivo; revisión humana.')
    return {'exposure':exposure,'spent_mtd':str(spent),'projected':str(projected),'measurement':measurement}

def validate(c,p):
    p=action_plan(c,p)
    for url in {x['landing'] for x in p.get('actions',[]) if x.get('type')=='add_rsa'}:
        if check_landing(c,url)['status']!=200:raise e.Problem('Landing RSA final no disponible.')
    inv=inventory(c,p)
    if any(x['type'] in sa.KEYWORD_TYPES for x in p.get('actions',[])):inv['shared_negatives']=kg.read_shared(c)
    a=build(c,p,inv)
    for action in p.get('actions',[]):
        if action['type']=='enable_campaign':cv.gate(c,action['target'],automatic=False)
    live_urls={url for d in a["diff"] for url in d.get("destinations",[])}
    for action in p.get('actions',[]):
        if action['type']=='enable_ad':
            matched=[r['adGroupAd'] for r in inv['ads'] if r['adGroupAd']['resourceName']==action['target']]
        elif action['type']=='enable_ad_group':
            gid=action['target'].rsplit('/',1)[-1]
            matched=[r['adGroupAd'] for r in inv['ads'] if str(r['adGroup']['id'])==gid and r['adGroupAd'].get('status')=='ENABLED']
        else:continue
        if not matched or any(not ad.get('ad',{}).get('finalUrls') for ad in matched):raise e.Problem('Landing RSA no verificada.')
        live_urls.update(url for ad in matched for url in ad['ad']['finalUrls'])
    if len(live_urls)>20:raise e.Problem('Demasiadas landings en una activación de grupo; revisa destinos.')
    for url in live_urls:
        if check_landing(c,url)['status']!=200:raise e.Problem('Landing RSA final no disponible.')
    try:e.ads(c,'mutate',{'mutateOperations':a['operations'],'partialFailure':False,'validateOnly':True})
    except e.APIProblem as ex:
        ex.operations=a['operations'];raise
    return a
def execute(c,p,stamp,*,budget_consent=False,reviewed_diff=False):
    if e.env('ALLOW_ADS_WRITE').lower()!='true':raise e.Problem('Escritura desactivada.')
    if any(x['type']=='increase_budget' for x in p.get('actions',[])) and budget_consent is not True:raise e.Problem('Aumento de presupuesto exige consentimiento explícito.')
    if any(x['type'] in sa.DIFF_REQUIRED for x in p.get('actions',[])) and reviewed_diff is not True:raise e.Problem('Revisión y consentimiento explícito del diff Search requeridos.')
    a=validate(c,p)
    if a['fingerprint']!=stamp:raise e.Problem('Estado de Google Ads ha cambiado; vuelve a validar el plan.')
    for action in p.get('actions',[]):
        if action['type'] in ('enable_campaign','change_bidding'):
            mg.check(c,action['target'],read)
            if action['type']=='enable_campaign':
                cid=action['target'].rsplit('/',1)[-1]
                rows=read(c,'campaign_config',campaign_id=cid)
                locations=read(c,'locations',campaign_id=cid)
                approved=set(map(str,c.get('geo_ids',[])))
                active=ca.active_geo_ids(locations)
                if len(rows)!=1 or rows[0]['campaign'].get('status')!='PAUSED' or len(locations)>=500 or not active or not active<=approved or rows[0]['campaign'].get('geoTargetTypeSetting',{}).get('positiveGeoTargetType')!='PRESENCE':raise e.Problem('Activación: geografía autorizada y estado pausado no verificables.')
                net=rows[0]['campaign'].get('networkSettings',{})
                if net.get('targetGoogleSearch') is not True or net.get('targetPartnerSearchNetwork') or net.get('targetContentNetwork'):raise e.Problem('Activación: Google Search y redes permitidas no verificables.')

        elif action['type'] in (sa.ENABLE_TYPES|{'set_group_cpc','set_keyword_cpc'}|aa.TYPES|ca.TYPES):
            reviewed=next(d for d in a['diff'] if d['target']==action['target'])
            cid=reviewed['campaign_id']
            rows=read(c,'campaign_config',campaign_id=cid)
            if len(rows)!=1 or rows[0]['campaign'].get('status')!=reviewed['campaign_status']:raise e.Problem('Estado de campaña cambió después de la validación; vuelve a validar.')
            if rows[0]['campaign'].get('status')=='ENABLED' and (action['type'] not in (aa.TYPES|ca.TYPES) or reviewed.get('requires_live_gate')):
                mg.check(c,'customers/'+e.customer(c)+'/campaigns/'+cid,read)
                cam=rows[0]['campaign']
                if action['type'] in sa.ENABLE_TYPES or reviewed.get('requires_live_gate'):
                    locations=read(c,'locations',campaign_id=cid)
                    actual=ca.active_geo_ids(locations)
                    if len(locations)>=500 or not actual or not actual<=set(map(str,c.get('geo_ids',[]))) or cam.get('geoTargetTypeSetting',{}).get('positiveGeoTargetType')!='PRESENCE':raise e.Problem('Ubicaciones positivas no autorizadas o no verificables.')
                    net=cam.get('networkSettings',{})
                    if net.get('targetGoogleSearch') is not True or any(net.get(k) for k in (('targetPartnerSearchNetwork','targetContentNetwork') if action['type'] in ca.TYPES else ('targetSearchNetwork','targetPartnerSearchNetwork','targetContentNetwork'))):raise e.Problem('Red Search autorizada no verificada.')
            elif rows[0]['campaign'].get('status') not in ('PAUSED','ENABLED'):raise e.Problem('Estado de campaña no verificable.')
    account=e.report(c,'account')
    if len(account)!=1 or str(account[0].get('customer',{}).get('id'))!=e.customer(c) or account[0].get('customer',{}).get('currencyCode')!='EUR':raise e.Problem('Cuenta EUR no confirmada.')
    return e.ads(c,'mutate',{'mutateOperations':a['operations'],'partialFailure':False,'validateOnly':False,'responseContentType':'MUTABLE_RESOURCE'})

def verify(c,p,response,*,validated_diff=None):
    p=action_plan(c,p)
    inv=inventory(c,p)
    indexed={}
    for k,obj in (('campaign_config','campaign'),('groups','adGroup'),('keyword_config','adGroupCriterion'),('negatives','campaignCriterion'),('ads','adGroupAd')):
        for row in inv[k]:
            if obj in row:indexed[row[obj].get('resourceName')]=row[obj]
            if k=='campaign_config' and 'campaignBudget' in row:indexed[row['campaignBudget'].get('resourceName')]=row['campaignBudget']
    checks=[]
    results=response.get('mutateOperationResponses',[])
    for i,a in enumerate(p['actions']):
        t=a['type'];target=a['target'];item=indexed.get(target,{})
        if t in ca.TYPES:
            try:ok=ca.verify(c,a,inv,response,next((d for d in (validated_diff or []) if d.get('action')==t and d.get('target')==target),None))
            except (e.Problem,ValueError,TypeError,KeyError,IndexError,ArithmeticError,StopIteration,AttributeError):ok=False
        elif t in aa.TYPES:
            try:ok=aa.verify(c,a,inv,response,next((d for d in (validated_diff or []) if d.get('action')==t and d.get('target')==target),None))
            except (e.Problem,ValueError,TypeError,KeyError,IndexError):ok=False
        elif t in ('pause_campaign','pause_keyword','pause_ad','pause_ad_group'):ok=item.get('status')=='PAUSED'
        elif t in ('enable_campaign','enable_ad_group','enable_keyword','enable_ad'):
            ok=item.get('status')=='ENABLED'
            if t=='enable_ad' and ok:
                row=next((x for x in inv['ads'] if x['adGroupAd'].get('resourceName')==target),{})
                cam=next((x['campaign'] for x in inv['campaign_config'] if str(x['campaign']['id'])==str(row.get('campaign',{}).get('id'))),{})
                try:sa.policy_check(item,cam.get('status')=='PAUSED')
                except e.Problem:ok=False
        elif t=='set_manual_cpc':ok=item.get('biddingStrategyType')=='MANUAL_CPC' and item.get('status')=='PAUSED'
        elif t in ('set_group_cpc','set_keyword_cpc'):ok=str(item.get('cpcBidMicros'))==sa.micros(a['cpc_eur'])
        elif t=='change_bidding':
            ok=item.get('biddingStrategyType')==a['strategy']
            if a['strategy']=='TARGET_CPA':ok=ok and str(item.get('targetCpa',{}).get('targetCpaMicros'))==str(int(Decimal(a['target_cpa'])*1000000))
        elif t=='disable_partners':
            n=item.get('networkSettings',{});ok=bool(item) and not any(n.get(k,False) for k in ('targetSearchNetwork','targetPartnerSearchNetwork','targetContentNetwork'))
        else:
            result=results[i] if i<len(results) else {};rn=next((v.get('resourceName') for v in result.values() if isinstance(v,dict) and v.get('resourceName')),None)
            item=indexed.get(rn,{})
            if t in ('reduce_budget','increase_budget'):
                budget=next((r.get('campaignBudget',{}) for r in inv['campaign_config'] if r['campaign'].get('resourceName')==target),{})
                ok=bool(item) and rn==budget.get('resourceName') and Decimal(item.get('amountMicros','-1'))==Decimal(a['daily_eur'])*1000000
            elif t=='create_ad_group':
                row=next((r for r in inv['groups'] if r['adGroup'].get('resourceName')==rn),{})
                ok=bool(row and rn and rn.startswith('customers/'+e.customer(c)+'/adGroups/')) and str(row.get('campaign',{}).get('id'))==target.rsplit('/',1)[-1] and item.get('name')==a['name'] and item.get('status')=='PAUSED' and item.get('type')=='SEARCH_STANDARD' and ('cpc_eur' not in a or str(item.get('cpcBidMicros'))==sa.micros(a['cpc_eur']))
            elif t=='add_group_negative':
                ok=bool(item and rn and rn.startswith(target.replace('/adGroups/','/adGroupCriteria/')+'~')) and item.get('negative') is True and kg.same(item.get('keyword'),{'text':a['text'],'matchType':a['match']})
            elif t=='add_rsa':
                ad=item.get('ad',{});rsa=ad.get('responsiveSearchAd',{})
                group_prefix=target.replace('/adGroups/','/adGroupAds/')+'~'
                ok=bool(rn and rn.startswith(group_prefix)) and item.get('status')=='PAUSED' and ad.get('finalUrls',[])==[a['landing']] and sorted(x.get('text','') for x in rsa.get('headlines',[]))==sorted(a['headlines']) and sorted(x.get('text','') for x in rsa.get('descriptions',[]))==sorted(a['descriptions'])
            else:
                prefix=target.replace('/campaigns/','/campaignCriteria/')+'~' if t=='add_negative' else target.replace('/adGroups/','/adGroupCriteria/')+'~'
                ok=bool(item and rn and rn.startswith(prefix)) and item.get('keyword',{}).get('text','').casefold()==a['text'].casefold() and item.get('keyword',{}).get('matchType')==a['match'] and (t=='add_negative' or item.get('status')=='PAUSED')
        checks.append({'type':t,'target':target,'verified':bool(ok)})
    return {'checks':checks,'all_verified':all(x['verified'] for x in checks)}
def ga4(c,days):
    prop=profile(c)['ga4_property']
    if not re.fullmatch(r'\d+',str(prop)):raise e.Problem('Configura GA4 Property ID.')
    a,b=date_window(days)
    return e.request(f'https://analyticsdata.googleapis.com/v1beta/properties/{prop}:runReport',{'dateRanges':[{'startDate':a,'endDate':b}],'dimensions':[{'name':'sessionDefaultChannelGroup'},{'name':'eventName'}],'metrics':[{'name':'eventCount'},{'name':'keyEvents'}],'limit':'100','returnPropertyQuota':True},{'Authorization':'Bearer '+e.token()})
def measurement_audit(c,days,*,ads_diagnosis=None,ads_config=None):
    data={};errors={};reused=[]
    for kind in ('conversions','goals','goal_config','account_goals','conversion_breakdown'):
        if ads_diagnosis is not None:
            if kind in ads_diagnosis['data']:data[kind]=ads_diagnosis['data'][kind]
            else:errors[kind]=ads_diagnosis.get('errors',{}).get(kind,'No disponible en la captura Ads.')
            continue
        # Configuration is independent of the report period. A current-turn
        # diagnosis can supply these four exact account-wide datasets. Do not
        # reuse conversion_breakdown: diagnosis applies conversion lag.
        if ads_config is not None and kind!='conversion_breakdown' and kind in ads_config.get('data',{}):
            data[kind]=ads_config['data'][kind];reused.append(kind);continue
        try:data[kind]=read(c,kind,days)
        except e.Problem as ex:errors[kind]=str(ex)
    try:data['ga4']=ga4(c,days)
    except e.Problem as ex:errors['ga4']=str(ex)
    try:data['ga4_key_events']=measurement_api.key_events(c)
    except e.Problem as ex:errors['ga4_key_events']=str(ex)
    if c.get('gtm_account') or c.get('gtm_container'):
        try:data['gtm_live']=measurement_api.gtm_live(c)
        except e.Problem as ex:errors['gtm_live']=str(ex)
    # Check registration only; do not expose arbitrary form_name values or clinical data.
    prop=profile(c)['ga4_property']
    if prop:
        try:
            meta=e.request(f'https://analyticsdata.googleapis.com/v1beta/properties/{prop}/metadata',headers={'Authorization':'Bearer '+e.token()})
            data['form_name_registered']=any(x.get('apiName')=='customEvent:form_name' for x in meta.get('dimensions',[]))
        except e.Problem as ex:errors['ga4_metadata']=str(ex)
    totals={}
    for row in data.get('conversion_breakdown',[]):
        key=row.get('segments',{}).get('conversionAction','unknown')
        entry=totals.setdefault(key,{'conversions':0,'allConversions':0})
        for metric in entry:entry[metric]+=float(row.get('metrics',{}).get(metric,0) or 0)
    actions=[]
    for row in data.get('conversions',[]):
        a=row.get('conversionAction',{})
        key=a.get('resourceName') or 'customers/'+e.customer(c)+'/conversionActions/'+str(a.get('id'))
        actions.append({**a,'observed':totals.get(key)})
    return {'ads_period':list(ads_diagnosis['period']) if ads_diagnosis is not None else list(date_window(days)),'ga4_period':list(date_window(days)),'actions':actions[:100],'conversion_totals':totals,'data':data,'errors':errors,'verified_measurement':profile(c)['verified_measurement'],'reused_config':reused,'reused_config_generated_at':ads_config.get('generated_at') if reused else None,'note':'Auditoría de lectura. Verificar envío exitoso, deduplicación, objetivos primarios y atribución con pruebas reales; GSC no es requisito de medición. No modifica la certificación de medición.'}
def gsc(c,days):
    site=profile(c)['gsc_site']
    if not site:raise e.Problem('Configura propiedad GSC.')
    a,b=date_window(days,3)
    return e.request('https://searchconsole.googleapis.com/webmasters/v3/sites/'+urllib.parse.quote(site,safe='')+'/searchAnalytics/query',{'startDate':a,'endDate':b,'dimensions':['page'],'rowLimit':100},{'Authorization':'Bearer '+e.token()})

class PageParser(HTMLParser):
    def __init__(self):
        super().__init__();self.title='';self.h1=[];self.capture=None;self.buf=[];self.canonical=None;self.robots='';self.desc='';self.links=0;self.contact=0;self.forms=0
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if tag in ('title','h1'):self.capture=tag;self.buf=[]
        if tag=='link' and a.get('rel','').lower()=='canonical':self.canonical=a.get('href')
        if tag=='meta':
            if a.get('name','').lower()=='robots':self.robots=a.get('content','')
            if a.get('name','').lower()=='description':self.desc=a.get('content','')
        if tag=='a':
            self.links+=1;h=a.get('href','')
            if h.startswith(('tel:','mailto:','https://wa.me/')) or 'contact' in h.lower():self.contact+=1
        if tag=='form':self.forms+=1
    def handle_data(self,d):
        if self.capture:self.buf.append(d)
    def handle_endtag(self,tag):
        if self.capture==tag:
            t=' '.join(''.join(self.buf).split())[:300]
            if tag=='title':self.title=t
            else:self.h1.append(t)
            self.capture=None
def check_landing(c,url):
    """Follow only same-client HTTPS redirects, pin every connection to public IP."""
    from altamira.seo.browser_audit import public_fetch
    requested=landing(c,url); host=c['domain'].removeprefix('www.')
    hops=[];seen=set()
    for _ in range(6):
        landing(c,url)
        if url in seen:raise e.Problem('Bucle de redirección.')
        seen.add(url)
        try:status,headers,body=public_fetch(url,{host,'www.'+host})
        except (OSError,ValueError) as ex:raise e.Problem('No se pudo verificar la landing: '+str(ex)[:200]) from None
        hops.append({'url':url,'status':status})
        if status in (301,302,303,307,308) and headers.get('location'):
            url=urllib.parse.urljoin(url,headers['location'])
            continue
        p=PageParser();p.feed(body.decode('utf-8','replace'))
        return {'url':requested,'final_url':url,'status':status,'redirects':hops,'title':p.title,'h1':p.h1[:5],'description':p.desc,'canonical':p.canonical,'robots':p.robots,'contact_links':p.contact,'forms':p.forms,'links':p.links,'warning':'HTML estático: no acredita aprobación de políticas ni conversiones.'}
    raise e.Problem('Demasiadas redirecciones.')
def seo(c):
    out=[]
    for url in (profile(c)['landing_urls'] or ['https://'+c['domain']+'/'])[:8]:
        try:out.append(check_landing(c,url))
        except e.Problem as ex:out.append({'url':url,'error':str(ex)[:200]})
    return out
