"""Read-only, evidence-based Ads quality and budget pacing."""
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
from decimal import Decimal
from altamira.core import engine as e
from altamira.ads import optimization as o

QUALITY="""SELECT campaign.id, campaign.name, ad_group.id, ad_group_criterion.resource_name,
ad_group_criterion.keyword.text, ad_group_criterion.keyword.match_type,
ad_group_criterion.quality_info.quality_score,
ad_group_criterion.quality_info.creative_quality_score,
ad_group_criterion.quality_info.post_click_quality_score,
ad_group_criterion.quality_info.search_predicted_ctr
FROM ad_group_criterion WHERE campaign.advertising_channel_type = SEARCH
AND campaign.status != REMOVED AND ad_group.status != REMOVED
AND ad_group_criterion.status = ENABLED AND ad_group_criterion.type = KEYWORD
AND ad_group_criterion.negative = FALSE LIMIT 500"""

def quality(c):
    rows=e.query(c,QUALITY,500);items=[]
    for row in rows:
        crit=row.get('adGroupCriterion',{});q=crit.get('qualityInfo') or {}
        signals=[]
        for field,label in (('creativeQualityScore','Relevancia del anuncio'),('postClickQualityScore','Experiencia de landing'),('searchPredictedCtr','CTR esperado')):
            if q.get(field)=='BELOW_AVERAGE':signals.append(label)
        items.append({'campaign':row.get('campaign',{}),'group':row.get('adGroup',{}),
                      'criterion':crit.get('resourceName'),'keyword':crit.get('keyword',{}),
                      'quality':q,'review':signals})
    items.sort(key=lambda x:len(x['review']),reverse=True)
    return {'rows':items[:75],'total_rows':len(rows),'truncated':len(rows)>=500,
            'note':'Quality Score es diagnóstico, no KPI ni entrada de subasta; ausencia de score significa evidencia insuficiente.'}

def pacing(c):
    cap=c.get('monthly_cap')
    if not cap:raise e.Problem('Configura el techo mensual.')
    acc=e.report(c,'account')
    if len(acc)!=1 or acc[0].get('customer',{}).get('currencyCode')!='EUR':
        raise e.Problem('Cuenta EUR no confirmada.')
    try:tz=ZoneInfo(acc[0]['customer']['timeZone'])
    except (KeyError,ValueError):raise e.Problem('Zona horaria de cuenta no verificable.') from None
    today=datetime.now(tz).date();first=today.replace(day=1);next_month=(first+timedelta(days=32)).replace(day=1)
    rows=e.query(c,f"SELECT metrics.cost_micros FROM customer WHERE segments.date BETWEEN '{first}' AND '{today}'",2)
    if len(rows)>1:raise e.Problem('Gasto mensual no verificable.')
    spent=float(Decimal(str(rows[0].get('metrics',{}).get('costMicros',0) if rows else 0))/1000000)
    days=(next_month-first).days;elapsed=(today-first).days+1
    cap=float(e.money(cap,'Techo mensual'))
    return {'month':first.isoformat(),'through':today.isoformat(),'currency':'EUR','spent':round(spent,2),
            'cap':cap,'remaining':round(cap-spent,2),'linear_projection':round(spent/elapsed*days,2),
            'elapsed_days':elapsed,'month_days':days,'cap_pct':round(spent/cap*100,1),
            'note':'Gasto observado hasta hoy, sujeto a desfase. Proyección lineal orientativa; no es límite de facturación ni autorización de aumentar presupuesto.'}

def monitor(c,days=7):
    results={'period':o.date_window(days,o.profile(c)['conversion_lag_days']),'flags':[],'errors':{}}
    def flag(level,code,message):results['flags'].append({'level':level,'code':code,'message':message})
    try:
        pace=pacing(c);results['pacing']=pace
        if pace['remaining']<=0:flag('critical','cap_reached','Gasto mensual observado alcanza o supera el techo configurado; revisar inmediatamente.')
        elif pace['cap_pct']>=80:flag('high','cap_80','Gasto mensual observado supera el 80% del techo.')
        elif pace['elapsed_days']>=7 and pace['linear_projection']>pace['cap']*1.1:flag('review','pace','Proyección lineal supera el techo en más de 10%; verificar el ritmo.')
    except e.Problem as ex:results['errors']['pacing']=str(ex)
    try:
        lag=o.profile(c)['conversion_lag_days']
        cur=o.read(c,'campaign_performance',days,lag);old=o.read(c,'campaign_performance',days,lag+days)
        a=o.metrics(cur);b=o.metrics(old);results.update(current=a,previous=b,coverage={'truncated':len(cur)>=500 or len(old)>=500})
        if results['coverage']['truncated']:flag('review','coverage','Posible truncado; no extrapolar ni automatizar decisiones.')
        else:
            if a['clicks']>=o.profile(c)['min_clicks'] and not a['conversions']:
                flag('high','zero_conversions','Clics con cero conversiones observadas en periodo maduro; auditar señal y tráfico.')
            if b['cost']>=10 and a['cost']>=1.5*b['cost']:flag('review','cost_growth','Coste subió ≥50% respecto al periodo anterior comparable.')
            if c.get('verified_measurement') and a['conversions']>=10 and b['conversions']>=10 and a['cpa'] and b['cpa'] and a['cpa']>=1.3*b['cpa']:
                flag('review','cpa_growth','CPA de Ads aumentó ≥30%; revisar cambios y mezcla de tráfico.')
    except e.Problem as ex:results['errors']['performance']=str(ex)
    if not c.get('verified_measurement'):flag('critical','measurement','Medición de leads no certificada; bloquear optimización automática por conversiones.')
    results['note']='Alertas de diagnóstico; no modifican campañas ni autorizan decisiones. No confundir eventos Ads con leads.'
    return results
