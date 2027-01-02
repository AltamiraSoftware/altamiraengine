"""Advanced Search creatives and asset associations. No direct mutation calls."""
import re
from copy import deepcopy
from altamira.core import engine as e
from altamira.ads import asset_extensions as ext

TYPES=frozenset({'edit_rsa','create_asset_link','link_asset','pause_asset_link','enable_asset_link'})
ASSET_TYPES={'SITELINK':'sitelinkAsset','CALLOUT':'calloutAsset','STRUCTURED_SNIPPET':'structuredSnippetAsset',**ext.TYPES}
FIELD_TYPES={t:('AD_IMAGE' if t=='IMAGE' else t) for t in ASSET_TYPES}
ASSET_FOR_FIELD={v:k for k,v in FIELD_TYPES.items()}
FIELDS={'type','target','reason','headlines','descriptions','headline_pins','description_pins','path1','path2','landing','asset_type','asset_resource','text','description1','description2','header','values'}|ext.FIELDS
HEADERS={'Marcas','Servicios adicionales','Estilos','Tipos','Destinos','Servicios','Cursos','Barrios','Programas','Cobertura de seguro','Carreras universitarias','Hoteles destacados','Modelos','Brands','Amenities','Styles','Types','Destinations','Service catalog','Courses','Neighborhoods','Degree programs','Insurance coverage','Featured hotels','Models','Shows'}
LINKS={'campaignAssets':('campaign_assets','campaignAsset','campaign','campaigns'),'adGroupAssets':('group_assets','adGroupAsset','adGroup','adGroups')}
DEPS={
    'edit_rsa':('groups','rsa_config'),
    'create_asset_link':('groups','asset_catalog','campaign_assets','group_assets','customer_assets'),
    'link_asset':('groups','asset_catalog','campaign_assets','group_assets','customer_assets'),
    'pause_asset_link':('groups','asset_catalog','campaign_assets','group_assets'),
    'enable_asset_link':('groups','asset_catalog','campaign_assets','group_assets'),
}
ASSET_FIELDS='asset.resource_name, asset.id, asset.name, asset.type, asset.source, asset.final_urls, asset.final_mobile_urls, asset.sitelink_asset.link_text, asset.sitelink_asset.description1, asset.sitelink_asset.description2, asset.sitelink_asset.start_date, asset.sitelink_asset.end_date, asset.sitelink_asset.ad_schedule_targets, asset.callout_asset.callout_text, asset.callout_asset.start_date, asset.callout_asset.end_date, asset.callout_asset.ad_schedule_targets, asset.structured_snippet_asset.header, asset.structured_snippet_asset.values, asset.policy_summary.approval_status, asset.policy_summary.review_status, asset.policy_summary.policy_topic_entries'
ASSET_FIELDS+=", "+ext.ASSET_FIELDS
def link_query(name,ident,*,all_types=False):
    prefix=(ident+', ') if ident else ''
    types='' if all_types else f" AND {name}.field_type IN ({', '.join(FIELD_TYPES.values())})"
    return f"SELECT {prefix}{name}.resource_name, {name}.asset, {name}.field_type, {name}.status, {name}.source, {name}.primary_status, {name}.primary_status_reasons FROM {name} WHERE {name}.status != REMOVED{types} LIMIT 500"
QUERY={
    'asset_catalog':f"SELECT {ASSET_FIELDS} FROM asset WHERE asset.type IN ({', '.join(ASSET_TYPES)}) LIMIT 500",
    'campaign_assets':link_query('campaign_asset','campaign.id'),
    'group_assets':link_query('ad_group_asset','campaign.id, ad_group.id'),
    'customer_assets':link_query('customer_asset',''),
    'customer_asset_policy':link_query('customer_asset','',all_types=True),
    'campaign_asset_policy':link_query('campaign_asset','campaign.id',all_types=True),
    'group_asset_policy':link_query('ad_group_asset','campaign.id, ad_group.id',all_types=True),
}
SCOPED={'campaign_asset_policy','group_asset_policy','rsa_config','campaign_assets','group_assets','rsa_asset_performance','campaign_asset_performance','group_asset_performance'}|ext.LOCATION_SCOPED
GLOBAL={'asset_catalog','customer_assets','customer_asset_policy'}|(set(ext.LOCATION_QUERY)-ext.LOCATION_SCOPED)
QUERY.update(ext.LOCATION_QUERY)
def performance_queries(where,m):
    return {
        'rsa_asset_performance':f"SELECT campaign.id, ad_group.id, ad_group_ad_asset_view.ad_group_ad, ad_group_ad_asset_view.asset, ad_group_ad_asset_view.field_type, ad_group_ad_asset_view.performance_label, ad_group_ad_asset_view.pinned_field, ad_group_ad_asset_view.enabled, asset.text_asset.text, {m} FROM ad_group_ad_asset_view WHERE {where} AND ad_group_ad.ad.type = RESPONSIVE_SEARCH_AD LIMIT 500",
        'campaign_asset_performance':f"SELECT campaign.id, campaign_asset.resource_name, campaign_asset.asset, campaign_asset.field_type, {m} FROM campaign_asset WHERE {where} LIMIT 500",
        'location_asset_performance':f"SELECT campaign.id, asset_set_asset.resource_name, asset_set_asset.asset_set, asset_set_asset.asset, asset_set.type, {m} FROM asset_set_asset WHERE {where} AND {ext.LOCATION_FILTER} AND asset.type = LOCATION LIMIT 500",
        'group_asset_performance':f"SELECT campaign.id, ad_group.id, ad_group_asset.resource_name, ad_group_asset.asset, ad_group_asset.field_type, {m} FROM ad_group_asset WHERE {where} LIMIT 500",
    }

def exact(c,value,kind,pattern=r'[0-9]{1,20}'):
    if not isinstance(value,str) or not re.fullmatch(r'customers/'+e.customer(c)+'/'+kind+'/'+pattern,value):
        raise e.Problem('Recurso creativo de tipo incorrecto o fuera de cuenta.')
    return value
def asset_type(value):
    if not isinstance(value,str) or value not in ASSET_TYPES:raise e.Problem('Tipo de recurso no soportado.')
    return value
def normalize(c,a,r,landing):
    t=a['type'];target=a.get('target')
    base={'type','target','reason'}
    if t=='edit_rsa':
        r['target']=exact(c,target,'adGroupAds',r'[0-9]{1,20}~[0-9]{1,20}')
        allowed={'headlines','descriptions','headline_pins','description_pins','path1','path2','landing'}
        if set(a)-base-allowed or not set(a)&allowed:raise e.Problem('Edición RSA sin campos válidos.')
        for key,pin,lo,hi,limit,positions in [('headlines','headline_pins',3,15,30,{'HEADLINE_1','HEADLINE_2','HEADLINE_3','NONE'}),('descriptions','description_pins',2,4,90,{'DESCRIPTION_1','DESCRIPTION_2','NONE'})]:
            if key in a:r[key]=e.strings(a[key],lo,hi,limit,key)
            if pin in a:
                if key not in r or not isinstance(a[pin],list) or len(a[pin])!=len(r[key]) or any(not isinstance(x,str) or x not in positions for x in a[pin]):raise e.Problem('Pins requieren una posición válida por cada texto de la lista completa.')
                r[pin]=a[pin]
        for key in ('path1','path2'):
            if key in a:
                if not isinstance(a[key],str) or not re.fullmatch(r'[\w-]{0,15}',a[key]):raise e.Problem('Ruta RSA: hasta 15 caracteres, letras, números, guion o guion bajo.')
                r[key]=a[key]
        if 'landing' in a:r['landing']=landing(c,a['landing'])
        return r
    if t in ('create_asset_link','link_asset'):
        kind='campaigns' if isinstance(target,str) and '/campaigns/' in target else 'adGroups'
        r['target']=exact(c,target,kind)
        r['asset_type']=asset_type(a.get('asset_type'));kind=r['asset_type']
        expected=base|{'asset_type'}
        if t=='link_asset':
            r['asset_resource']=exact(c,a.get('asset_resource'),'assets');expected.add('asset_resource')
        elif kind=='SITELINK':
            r['text']=e.txt(a.get('text'),25,'Texto de enlace');r['landing']=landing(c,a.get('landing'));expected|={'text','landing'}
            if 'description1' in a or 'description2' in a:
                for k in ('description1','description2'):r[k]=e.txt(a.get(k),35,k);expected.add(k)
        elif kind=='CALLOUT':
            r['text']=e.txt(a.get('text'),25,'Texto destacado');expected.add('text')
        elif kind in ext.TYPES:
            expected|=ext.normalize(c,a,r,landing)
        else:
            r['header']=e.txt(a.get('header'),40,'Cabecera')
            if r['header'] not in HEADERS:raise e.Problem('Cabecera estructurada no reconocida; usa una cabecera oficial localizada.')
            r['values']=e.strings(a.get('values'),3,10,25,'Valores');expected|={'header','values'}
        if set(a)!=expected:raise e.Problem('Campos incompatibles con recurso publicitario.')
    else:
        if set(a)!=base:raise e.Problem('Cambio de estado solo admite el recurso exacto y justificación.')
        kind='campaignAssets' if isinstance(target,str) and '/campaignAssets/' in target else 'adGroupAssets'
        r['target']=exact(c,target,kind,r'[0-9]{1,20}~[0-9]{1,20}~(?:'+'|'.join(FIELD_TYPES.values())+')')
    return r

def content(a,c=None):
    t=a['asset_type']
    if t in ext.TYPES:return ext.content(c,a)
    if t=='SITELINK':
        return {'type':t,'finalUrls':[a['landing']],'sitelinkAsset':{'linkText':a['text'],**{k:a[k] for k in ('description1','description2') if k in a}}}
    if t=='CALLOUT':return {'type':t,'calloutAsset':{'calloutText':a['text']}}
    return {'type':t,'structuredSnippetAsset':{'header':a['header'],'values':a['values']}}
def asset_content(asset):
    t=asset.get('type');key=ASSET_TYPES.get(t)
    if not key:return {}
    if t in ext.TYPES:return ext.canonical(asset)
    obj=asset.get(key,{})
    # Explicit content and destinations, ignoring output-only metadata.
    keys={'SITELINK':('linkText','description1','description2'),'CALLOUT':('calloutText',),'STRUCTURED_SNIPPET':('header','values')}[t]
    return {'type':t,key:{k:obj[k] for k in keys if obj.get(k)},**({'finalUrls':asset.get('finalUrls',[])} if t=='SITELINK' else {})}
def urls(asset,c=None):
    out=asset.get('finalUrls',[])+asset.get('finalMobileUrls',[])
    if asset.get('type')=='SITELINK' and not out:raise e.Problem('Sitelink sin destino verificable.')
    if asset.get('type') in ext.TYPES:out+=ext.urls(c,asset)
    return out
def pins(items):
    return [{'text':x['text'],**({'pinnedField':x['pinnedField']} if x.get('pinnedField') not in (None,'','UNSPECIFIED','UNKNOWN','NONE') else {})} for x in items]
def edited_assets(a,key,pin,old):
    orig=pins(old)
    if key not in a:return orig
    oldmap={x['text']:x.get('pinnedField') for x in orig}
    if pin not in a and any(x.get('pinnedField') and x['text'] not in a[key] for x in orig):raise e.Problem('Hay texto fijado que desaparecería; especifica la lista completa de pins.')
    positions=a.get(pin,[oldmap.get(x) or 'NONE' for x in a[key]])
    return [{'text':x,**({'pinnedField':p} if p!='NONE' else {})} for x,p in zip(a[key],positions)]
def creative(ad):
    rsa=ad.get('responsiveSearchAd',{})
    return {'headlines':pins(rsa.get('headlines',[])),'descriptions':pins(rsa.get('descriptions',[])),'path1':rsa.get('path1',''),'path2':rsa.get('path2',''),'finalUrls':ad.get('finalUrls',[]),'finalMobileUrls':ad.get('finalMobileUrls',[])}
def find(inv,kind,obj,target):
    rows=[r for r in inv[kind] if r.get(obj,{}).get('resourceName')==target]
    if len(rows)!=1:raise e.Problem('Recurso creativo no identificado inequívocamente en inventario vivo.')
    return rows[0]

def stable_rsa(row):
    result=deepcopy(row)
    for key in ('adStrength','actionItems'):result['adGroupAd'].pop(key,None)
    return result

def make(c,a,inv,snap,op,landing):
    """Return campaign, before, after, notes, live gate, verified destinations."""
    t=a['type'];target=a['target'];notes=[];dest=[];live=False
    def campaign(cid):
        return find(inv,'campaign_config','campaign','customers/'+e.customer(c)+'/campaigns/'+str(cid))
    def scope(rn):
        if '/campaigns/' in rn:return find(inv,'campaign_config','campaign',rn)
        return find(inv,'groups','adGroup',rn)
    if t=='edit_rsa':
        row=find(inv,'rsa_config','adGroupAd',target);adlink=row['adGroupAd'];ad=adlink['ad']
        cam=campaign(row['campaign']['id']);group=scope('customers/'+e.customer(c)+'/adGroups/'+str(row['adGroup']['id']))
        adid=target.rsplit('~',1)[-1]
        if ad.get('type')!='RESPONSIVE_SEARCH_AD' or str(ad.get('id'))!=adid:raise e.Problem('Identidad del RSA no verificable.')
        if sum(str(x['adGroupAd']['ad'].get('id'))==adid for x in inv['rsa_config'])!=1:raise e.Problem('Anuncio compartido entre grupos; edición global bloqueada.')
        before=creative(ad);after={**before}
        for key,pin in [('headlines','headline_pins'),('descriptions','description_pins')]:after[key]=edited_assets(a,key,pin,before[key])
        for key in ('path1','path2'):
            if key in a:after[key]=a[key]
        if 'landing' in a:after['finalUrls']=[a['landing']]
        if after['path2'] and not after['path1']:raise e.Problem('path2 requiere path1.')
        if len(after['headlines'])<3 or len(after['descriptions'])<2 or not after['finalUrls']:raise e.Problem('RSA incompleto.')
        if before==after:raise e.Problem('La edición no modifica el RSA.')
        dest=after['finalUrls']+after['finalMobileUrls']
        if adlink.get('status') not in ('ENABLED','PAUSED') or group['adGroup'].get('status') not in ('ENABLED','PAUSED'):raise e.Problem('Estado de anuncio/grupo no verificable.')
        live=adlink['status']=='ENABLED' and group['adGroup']['status']=='ENABLED' and cam['campaign'].get('status')=='ENABLED'
        if live:
            approved=lambda x:x['adGroupAd'].get('status')=='ENABLED' and x['adGroupAd'].get('policySummary',{}).get('approvalStatus')=='APPROVED'
            siblings=[x for x in inv['rsa_config'] if str(x['adGroup']['id'])==str(row['adGroup']['id']) and x['adGroupAd']['resourceName']!=target]
            if not approved(row) or not any(approved(x) for x in siblings):raise e.Problem('Para editar un RSA en servicio debe quedar otro RSA habilitado y plenamente aprobado. Prepara una variante pausada como alternativa.')
            snap.extend(stable_rsa(x) for x in siblings)
        snap.extend([stable_rsa(row),group,cam])
        update={'resourceName':'customers/'+e.customer(c)+'/ads/'+adid};masks=[]
        for key in ('headlines','descriptions','path1','path2'):
            if before[key]!=after[key]:
                update.setdefault('responsiveSearchAd',{})[key]=after[key];masks.append('responsive_search_ad.'+key)
        if before['finalUrls']!=after['finalUrls']:update['finalUrls']=after['finalUrls'];masks.append('final_urls')
        op('ad','update',update,','.join(masks))
        notes.append('La edición puede iniciar una nueva revisión de políticas; verificación de configuración no acredita entrega ni aprobación.')
    else:
        if t in ('create_asset_link','link_asset'):
            parent=target;row=scope(parent);kind=a['asset_type'];field_type=FIELD_TYPES[kind]
            table='campaignAssets' if '/campaigns/' in parent else 'adGroupAssets'
            _,obj,parent_field,_=LINKS[table]
            cam=campaign(row['campaign']['id'])
            if t=='create_asset_link':
                wanted=content(a,c)
                if any(asset_content(x['asset'])==wanted for x in inv['asset_catalog']):raise e.Problem('Contenido idéntico ya existente; reutiliza el asset mediante link_asset.')
                rn='customers/'+e.customer(c)+'/assets/-1'
                op('asset','create',{'resourceName':rn,**{k:v for k,v in wanted.items() if k!='type'}})
                snap.extend(inv['asset_catalog'])
            else:
                rn=a['asset_resource'];assetrow=find(inv,'asset_catalog','asset',rn);asset=assetrow['asset']
                if asset.get('type')!=kind or asset.get('source')!='ADVERTISER':raise e.Problem('Solo se vinculan assets del anunciante del tipo indicado.')
                wanted=asset_content(asset);snap.append(assetrow);dest=urls(asset,c)
            if t=='create_asset_link':dest=urls(wanted,c)
            related=[r for key in ('campaign_assets','group_assets','customer_assets') for r in inv[key] if any(isinstance(v,dict) and v.get('asset')==rn for v in r.values())]
            if any(r.get(obj,{}).get('resourceName')==parent.replace('/'+LINKS[table][3]+'/','/'+table+'/')+'~'+rn.rsplit('/',1)[-1]+'~'+field_type for r in related):raise e.Problem('Asociación ya existente; usa cambio de estado.')
            snap.extend(related);snap.extend([row,cam])
            op(obj,'create',{parent_field:parent,'asset':rn,'fieldType':field_type,'status':'PAUSED'})
            before='No existe';after={'parent':parent,'asset':wanted,'asset_resource':rn if t=='link_asset' else None,'field_type':field_type,'status':'PAUSED'}
            if t=='link_asset':after['existing_asset_details']={k:asset[k] for k in ('policySummary','sitelinkAsset','calloutAsset','structuredSnippetAsset','finalMobileUrls',*ext.TYPES.values()) if k in asset}
            notes.append('Nueva asociación pausada; los recursos compartidos no se editan ni eliminan.')
        else:
            table=target.split('/')[2];dataset,obj,parent_field,parent_type=LINKS[table]
            row=find(inv,dataset,obj,target);link=row[obj]
            parentid,assetid,kind=target.rsplit('/',1)[-1].split('~')
            parent='customers/'+e.customer(c)+'/'+parent_type+'/'+parentid
            rn='customers/'+e.customer(c)+'/assets/'+assetid
            parentrow=scope(parent);cam=campaign(parentrow['campaign']['id'])
            assetrow=find(inv,'asset_catalog','asset',rn);asset=assetrow['asset']
            if str(row['campaign']['id'])!=str(cam['campaign']['id']) or link.get('asset')!=rn or link.get('fieldType')!=kind or link.get('source')!='ADVERTISER' or asset.get('type')!=ASSET_FOR_FIELD[kind]:raise e.Problem('Identidad, origen o tipo de asociación no verificable.')
            status='PAUSED' if t=='pause_asset_link' else 'ENABLED'
            if link.get('status')!=('ENABLED' if status=='PAUSED' else 'PAUSED'):raise e.Problem('Estado de asociación incompatible.')
            if status=='ENABLED':
                if asset.get('source')!='ADVERTISER' or asset.get('policySummary',{}).get('approvalStatus')!='APPROVED':raise e.Problem('Asset no plenamente aprobado o de origen automático.')
                dest=urls(asset,c);live=cam['campaign'].get('status')=='ENABLED'
            snap.extend([row,parentrow,cam,assetrow])
            before={'status':link['status'],'asset':asset_content(asset),'parent':parent,'policy':asset.get('policySummary',{}),'primary_status':link.get('primaryStatus')};after={**before,'status':status}
            op(obj,'update',{'resourceName':target,'status':status},'status')
            notes.append('Solo se cambia esta asociación; no se modifica el asset compartido ni sus demás vínculos.')
    if cam['campaign'].get('advertisingChannelType')!='SEARCH' or cam['campaign'].get('status') not in ('PAUSED','ENABLED'):raise e.Problem('Solo campañas Search con estado verificable.')
    for url in dest:landing(c,url)
    return cam,before,after,notes,live,dest

def verify(c,a,inv,response,reviewed):
    """Check exact post-state; API result alone is not proof."""
    t=a['type'];target=a['target'];results=response.get('mutateOperationResponses',[])
    if not reviewed:return False
    expected=reviewed['after']
    def result(i,name):
        return results[i].get(name,{}).get('resourceName') if len(results)>i else None
    if t=='edit_rsa':
        row=find(inv,'rsa_config','adGroupAd',target)
        return result(0,'adResult')=='customers/'+e.customer(c)+'/ads/'+target.rsplit('~',1)[-1] and creative(row['adGroupAd']['ad'])==expected
    table=('campaignAssets' if '/campaigns/' in target else 'adGroupAssets') if t in ('create_asset_link','link_asset') else target.split('/')[2]
    dataset,obj,_,parent_type=LINKS[table]
    if t in ('create_asset_link','link_asset'):
        rn=result(0,'assetResult') if t=='create_asset_link' else a['asset_resource']
        exact(c,rn,'assets')
        linkrn=target.replace('/'+parent_type+'/','/'+table+'/')+'~'+rn.rsplit('/',1)[-1]+'~'+FIELD_TYPES[a['asset_type']]
        if result(1 if t=='create_asset_link' else 0,obj+'Result')!=linkrn:return False
        link=find(inv,dataset,obj,linkrn)[obj]
        asset=find(inv,'asset_catalog','asset',rn)['asset']
        return link.get('status')=='PAUSED' and link.get('asset')==rn and link.get('fieldType')==FIELD_TYPES[a['asset_type']] and asset_content(asset)==expected['asset']
    link=find(inv,dataset,obj,target)[obj]
    return result(0,obj+'Result')==target and link.get('status')==expected['status'] and link.get('asset')=='customers/'+e.customer(c)+'/assets/'+target.rsplit('/',1)[-1].split('~')[1] and link.get('fieldType')==target.rsplit('~',1)[-1] and asset_content(find(inv,'asset_catalog','asset',link.get('asset'))['asset'])==expected['asset']
