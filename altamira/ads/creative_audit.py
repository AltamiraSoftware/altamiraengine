"""Read-only, campaign-scoped creative review, with explicit partial coverage."""
from altamira.core import engine as e
from altamira.ads import optimization as o
import re
from collections import Counter

def audit(c,scope,days=30):
    if not isinstance(scope,str) or not re.fullmatch(r'[0-9]{1,20}',scope):raise e.Problem('ID de campaña inválido.')
    lag=o.profile(c)['conversion_lag_days'];period=o.date_window(days,lag);previous_period=o.date_window(days,days+lag)
    sources={};rows={}
    for kind in ('rsa_config','groups','ad_performance','previous_ad_performance','campaign_assets','group_assets','customer_assets','campaign_asset_performance','group_asset_performance'):
        try:
            rows[kind]=o.read(c,'ad_performance' if kind=='previous_ad_performance' else kind,days,days+lag if kind=='previous_ad_performance' else lag if kind in ('ad_performance','campaign_asset_performance','group_asset_performance') else 0,**({} if kind=='customer_assets' else {'campaign_id':scope}))
            sources[kind]={'status':'possibly_truncated' if len(rows[kind])>=500 else 'read_ok','rows':len(rows[kind])}
        except e.Problem as exc:
            sources[kind]={'status':'unavailable','error':str(exc)[:220]}
    perf={r.get('adGroupAd',{}).get('resourceName'):r for r in rows.get('ad_performance',[]) if r.get('adGroupAd',{}).get('resourceName')}
    prev={r.get('adGroupAd',{}).get('resourceName'):r for r in rows.get('previous_ad_performance',[]) if r.get('adGroupAd',{}).get('resourceName')}
    ads=[];flags=[]
    for r in rows.get('rsa_config',[]):
        link=r['adGroupAd'];ad=link['ad'];rsa=ad.get('responsiveSearchAd',{})
        h=rsa.get('headlines',[]);d=rsa.get('descriptions',[])
        item={'resourceName':link['resourceName'],'group_id':r['adGroup']['id'],'status':link.get('status'),'ad_strength':link.get('adStrength'),'policy':link.get('policySummary',{}).get('approvalStatus'),'headline_count':len(h),'description_count':len(d),'pinned_headlines':sum(bool(x.get('pinnedField') not in (None,'','UNSPECIFIED','UNKNOWN')) for x in h),'pinned_descriptions':sum(bool(x.get('pinnedField') not in (None,'','UNSPECIFIED','UNKNOWN')) for x in d),'final_urls':ad.get('finalUrls',[])}
        metrics=perf.get(link['resourceName'])
        if metrics is not None:item['metrics']=o.metrics([metrics])
        else:item['metrics']=None
        item['previous_metrics']=o.metrics([prev[link['resourceName']]]) if link['resourceName'] in prev else None
        item['measurement_confirmed']=o.mg.ready(c)
        item['minimum_clicks_for_review']=o.profile(c)['min_clicks']
        if item['policy']!='APPROVED':flags.append({'resource':link['resourceName'],'signal':'policy_review','value':item['policy']})
        if item['ad_strength'] in ('POOR','AVERAGE'):flags.append({'resource':link['resourceName'],'signal':'creative_diversity_review','value':item['ad_strength']})
        if len(h)<8:flags.append({'resource':link['resourceName'],'signal':'consider_more_distinct_headlines','value':len(h)})
        if item['pinned_headlines'] or item['pinned_descriptions']:flags.append({'resource':link['resourceName'],'signal':'review_pinning_constraints','value':'Conservar fijaciones necesarias; evaluar diversidad, no eliminarlas automáticamente.'})
        ads.append(item)
    coverage={}
    for kind,key in [('campaign_assets','campaignAsset'),('group_assets','adGroupAsset'),('customer_assets','customerAsset')]:
        if sources[kind]['status']!='read_ok':coverage[kind]=None;continue
        coverage[kind]=dict(Counter(r[key].get('fieldType','UNKNOWN')+' / '+r[key].get('status','UNKNOWN') for r in rows[kind]))
    extension_performance={}
    for kind,key,links_kind in [('campaign_asset_performance','campaignAsset','campaign_assets'),('group_asset_performance','adGroupAsset','group_assets')]:
        if sources[kind]['status']!='read_ok' or sources[links_kind]['status']!='read_ok':
            extension_performance[kind]=None;continue
        # Same association identity, not an asset-level aggregate across ads.
        perf_rows={r.get(key,{}).get('resourceName'):r for r in rows[kind] if r.get(key,{}).get('resourceName')}
        items=[]
        for row in rows[links_kind]:
            link=row[key];rn=link.get('resourceName')
            items.append({'resourceName':rn,'asset_resource':link.get('asset'),'type':link.get('fieldType'),'status':link.get('status'),'metrics':o.metrics([perf_rows[rn]]) if rn in perf_rows else None})
        extension_performance[kind]={'count':len(items),'items':items[:15]}
    group_summary=[]
    if sources['rsa_config']['status']=='read_ok' and sources['groups']['status']=='read_ok':
        for row in rows['groups']:
            group=row['adGroup'];groupads=[a for a in ads if str(a['group_id'])==str(group['id'])]
            item={'resourceName':group['resourceName'],'name':group.get('name'),'status':group.get('status'),'rsa_count':len(groupads),'enabled_approved_rsa_count':sum(a['status']=='ENABLED' and a['policy']=='APPROVED' for a in groupads)}
            if group.get('status')=='ENABLED' and not item['enabled_approved_rsa_count']:flags.append({'resource':group['resourceName'],'signal':'no_enabled_approved_rsa'})
            group_summary.append(item)
    return {'campaign_id':scope,'period':list(period),'previous_period':list(previous_period),'conversion_lag_days':lag,'sources':sources,'rsa_count_in_capture':len(ads),'group_count_in_capture':len(group_summary),'ads':ads[:10],'groups':group_summary[:15],'flag_count':len(flags),'flags':flags[:20],'extension_association_counts':coverage,'extension_performance':extension_performance,'note':'No equivale a elegibilidad ni a diagnóstico causal. Si se alcanza un límite o falta una fuente, no inferir ausencia. Métricas ausentes no son cero; antes/después no es un experimento controlado. Si la medición no está certificada o la muestra es pequeña, no atribuir resultados a la creatividad. read_detail permite paginar configuración y rendimiento completos de la captura. Ad Strength y fijaciones no justifican pausas; revisar intención, landing, política y leads. Las extensiones de cuenta se muestran separadas, no se presume entrega efectiva. Métricas por asociación, no sumar entre niveles ni interpretar causalidad. Para ubicaciones sincronizadas, usa informes location_* (no criterios geográficos).'}
