"""Bounded Search management. Plan validation, inventory-backed diffs, no I/O writes."""
from decimal import Decimal
import re
from altamira.core import engine as e
from altamira.ads import ad_actions as aa
from altamira.ads import campaign_actions as ca

# Each new action emits exactly one atomic mutate operation. Enabling or
# changing bids requires review of the live diff, never a generic chat grant.
TARGETS={
    'create_ad_group':'campaigns','set_manual_cpc':'campaigns',
    'pause_ad_group':'adGroups','enable_ad_group':'adGroups','set_group_cpc':'adGroups',
    'enable_keyword':'adGroupCriteria','set_keyword_cpc':'adGroupCriteria',
    'enable_ad':'adGroupAds','add_group_negative':'adGroups',
}
DIFF_REQUIRED=frozenset({'set_manual_cpc','enable_ad_group','enable_keyword','enable_ad','set_group_cpc','set_keyword_cpc','add_group_negative','add_negative'})|aa.TYPES|ca.TYPES
SINGLE_ACTION=frozenset(DIFF_REQUIRED-{'add_group_negative','add_negative'})
CPC_TYPES=frozenset({'create_ad_group','set_group_cpc','set_keyword_cpc'})
ENABLE_TYPES=frozenset({'enable_ad_group','enable_keyword','enable_ad'})
KEYWORD_TYPES=frozenset({'add_keyword','add_negative','add_group_negative','enable_keyword','enable_ad_group','enable_campaign'})
FIELDS={'type','target','reason','name','cpc_eur','text','match'}
def target_group(row):
    return str(row.get('adGroup',{}).get('id',''))
def micros(x):
    return str(int(Decimal(x)*1000000))
def amount(value):
    if type(value) not in (str,int) or not re.fullmatch(r'[0-9]{1,18}',str(value)):
        raise e.Problem('CPC efectivo o presupuesto no verificable.')
    return Decimal(value)/1000000
def cpc(value):
    v=e.money(value,'CPC en euros')
    if v!=v.quantize(Decimal('.01')):raise e.Problem('CPC en euros: máximo dos decimales.')
    return str(v)
def normalize(c,a,r,resource):
    t=a['type']
    if set(a)-FIELDS:raise e.Problem('Campos de acción Search no soportados.')
    r['target']=resource(c,a.get('target'),TARGETS[t])
    pattern=r'\d+~\d+' if TARGETS[t] in ('adGroupCriteria','adGroupAds') else r'\d+'
    if not re.fullmatch(pattern,r['target'].rsplit('/',1)[-1]):raise e.Problem('Identificador de recurso Search inválido.')
    expected={'type','target','reason'}
    if t=='create_ad_group':
        r['name']=e.txt(a.get('name'),100,'Nombre de grupo');expected.add('name')
    if t in CPC_TYPES:
        # A Smart Bidding group has no manual bid to set. The optional
        # create bid is validated against the strategy at live build time.
        if t!='create_ad_group' or 'cpc_eur' in a:
            r['cpc_eur']=cpc(a.get('cpc_eur'));expected.add('cpc_eur')
    if t=='add_group_negative':
        r['text']=e.txt(a.get('text'),80,'Keyword negativa')
        r['match']=a.get('match')
        if r['match'] not in ('EXACT','PHRASE'):raise e.Problem('Solo exacta o frase.')
        expected.update(('text','match'))
    if set(a)!=expected:raise e.Problem('Campos no válidos para '+t+'.')
    return r
def group_ready(rows,ads,keywords,gid):
    return any(target_group(r)==gid and r['adGroupAd'].get('status')=='ENABLED'
               and r['adGroupAd'].get('policySummary',{}).get('approvalStatus')=='APPROVED' for r in ads) and any(
               target_group(r)==gid and r['adGroupCriterion'].get('status')=='ENABLED'
               and not r['adGroupCriterion'].get('negative') for r in keywords)
def policy_check(ad,staged):
    policy=ad.get('policySummary',{})
    status=policy.get('approvalStatus')
    if status=='APPROVED':return policy
    # Limited is not disapproved. Preserve the actual topics/constraints
    # for explicit human review, never infer that restricted delivery is safe.
    if status=='APPROVED_LIMITED' and staged and policy.get('reviewStatus')=='REVIEWED':
        entries=policy.get('policyTopicEntries')
        if isinstance(entries,list) and entries and all(isinstance(x,dict) and x.get('topic') and x.get('type') in ('LIMITED','DESCRIPTIVE') for x in entries) and any(x['type']=='LIMITED' and x.get('constraints') for x in entries):
            return policy
    raise e.Problem('Política no apta para habilitación: '+str(status or 'desconocida')+'. APPROVED_LIMITED solo puede prepararse en campaña pausada, con revisión y restricciones explícitas.')
def manual_limit(c,cam,inv,cpc_eur,previous=None):
    if cam['campaign'].get('biddingStrategy') or cam['campaign'].get('biddingStrategyType')!='MANUAL_CPC':
        raise e.Problem('CPC individual solo con estrategia Manual CPC no compartida.')
    daily=amount(cam.get('campaignBudget',{}).get('amountMicros'))
    if not daily or cam['campaignBudget'].get('explicitlyShared') is not False:
        raise e.Problem('Presupuesto diario no compartido no verificable.')
    if c.get('monthly_cap') is None or daily*Decimal('30.4')>e.money(c['monthly_cap'],'Techo mensual'):
        raise e.Problem('Campaña supera techo mensual autorizado.')
    proposed=Decimal(cpc_eur)
    if proposed>daily:raise e.Problem('CPC supera el presupuesto diario promedio.')
    if previous is not None:
        if proposed==previous:raise e.Problem('CPC ya configurado.')
        if previous<=0 or proposed>previous*Decimal('1.20'):raise e.Problem('Aumento de CPC superior al 20% de la puja efectiva actual.')
    return proposed
def make(c,a,row,cam,inv,snap,op,*,budget_check,measurement_ready,keyword_check):
    t=a['type'];target=a['target'];campaign=cam['campaign'];cid=str(campaign['id'])
    gid=target_group(row)
    groups=[x for x in inv['groups'] if str(x['campaign']['id'])==cid]
    kws=[x for x in inv['keyword_config'] if str(x['campaign']['id'])==cid]
    ads=[x for x in inv['ads'] if str(x['campaign']['id'])==cid]
    group=next((x['adGroup'] for x in groups if target_group(x)==gid),{})
    if campaign.get('status') not in ('PAUSED','ENABLED'):raise e.Problem('Estado de campaña no verificable.')
    staged=campaign['status']=='PAUSED'
    if not staged and t in (ENABLE_TYPES|{'set_group_cpc','set_keyword_cpc'}):
        if not measurement_ready(c):raise e.Problem('Confirma primero medición de leads para cambios en campaña activa.')
        budget_check(c,inv,[])
        snap.extend(inv['campaign_config'])
    if t=='create_ad_group':
        if any(x['adGroup'].get('name','').casefold()==a['name'].casefold() for x in groups):
            raise e.Problem('Ya existe un grupo con ese nombre en la campaña.')
        snap.extend(groups)
        val={'campaign':target,'name':a['name'],'type':'SEARCH_STANDARD','status':'PAUSED'}
        if campaign.get('biddingStrategyType')=='MANUAL_CPC':
            if 'cpc_eur' not in a:raise e.Problem('Indica CPC para el nuevo grupo Manual CPC.')
            manual_limit(c,cam,inv,a['cpc_eur'])
            val['cpcBidMicros']=micros(a['cpc_eur'])
        elif 'cpc_eur' in a:raise e.Problem('No indiques CPC de grupo bajo puja automática.')
        elif campaign.get('biddingStrategyType') in (None,'UNKNOWN','UNSPECIFIED'):
            raise e.Problem('Estrategia de campaña no verificable.')
        op('adGroup','create',val)
        return 'No existe',{'name':a['name'],'status':'PAUSED','cpc_eur':a.get('cpc_eur')}
    if t=='set_manual_cpc':
        if not staged or campaign.get('biddingStrategy'):raise e.Problem('Solo campaña pausada con estrategia propia. No se desconectan carteras.')
        if campaign.get('biddingStrategyType') in ('MANUAL_CPC',None,'UNKNOWN','UNSPECIFIED'):
            raise e.Problem('Estrategia actual no verificable o ya Manual CPC.')
        snap.extend(groups+kws)
        op('campaign','update',{'resourceName':target,'manualCpc':{'enhancedCpcEnabled':False}},'manual_cpc.enhanced_cpc_enabled')
        return campaign['biddingStrategyType'],{'strategy':'MANUAL_CPC','note':'Campaña sigue pausada; revisa CPC de cada grupo y keyword antes de habilitar.'}
    if not group or group.get('type')!='SEARCH_STANDARD' or group.get('status') not in ('ENABLED','PAUSED'):
        raise e.Problem('Grupo Search estándar no verificable.')
    group_rows=[x for x in groups if target_group(x)==gid]
    snap.extend(group_rows)
    if t in ('pause_ad_group','enable_ad_group'):
        after='PAUSED' if t=='pause_ad_group' else 'ENABLED'
        before=group['status']
        if before==after:raise e.Problem('Grupo ya tiene el estado solicitado.')
        if t=='enable_ad_group':
            snap.extend([x for x in kws+ads if target_group(x)==gid])
            if any(target_group(r)==gid and r['adGroupAd'].get('status')=='ENABLED' and r['adGroupAd'].get('policySummary',{}).get('approvalStatus')!='APPROVED' for r in ads):raise e.Problem('Grupo con RSA habilitado sin aprobación plena; revisión manual antes de habilitar.')
            if not group_ready(groups,ads,kws,gid):raise e.Problem('El grupo necesita RSA aprobado y keyword positiva habilitada.')
            for rowkw in kws:
                k=rowkw['adGroupCriterion']
                if target_group(rowkw)==gid and k.get('status')=='ENABLED' and not k.get('negative'):
                    keyword_check('enable_keyword',k['keyword'],gid,cid)
                    if campaign.get('biddingStrategyType')=='MANUAL_CPC':
                        bid=amount(k.get('effectiveCpcBidMicros'))
                        if bid<=0 or bid>amount(cam['campaignBudget'].get('amountMicros')):raise e.Problem('CPC efectivo de keyword fuera de límites.')
        op('adGroup','update',{'resourceName':target,'status':after},'status')
        return before,after
    if t in ('set_group_cpc','set_keyword_cpc'):
        obj=group if t=='set_group_cpc' else row['adGroupCriterion']
        if t=='set_keyword_cpc' and obj.get('negative'):raise e.Problem('No se ajustan pujas de negativas.')
        if t=='set_group_cpc':prior=obj.get('cpcBidMicros')
        else:prior=obj.get('effectiveCpcBidMicros')
        # A newly switched paused group may have no prior explicit bid. In
        # that case the first configured bid is bounded by the daily budget.
        initial=prior in ('0',0,None) and staged and t=='set_group_cpc'
        if not initial and prior in ('0',0,None):raise e.Problem('Puja efectiva no verificable.')
        previous=None if initial else amount(prior)
        manual_limit(c,cam,inv,a['cpc_eur'],previous)
        if t=='set_group_cpc':snap.extend([x for x in kws if target_group(x)==gid])
        kind='adGroup' if t=='set_group_cpc' else 'adGroupCriterion'
        op(kind,'update',{'resourceName':target,'cpcBidMicros':micros(a['cpc_eur'])},'cpc_bid_micros')
        return {'cpc_eur':str(previous) if previous is not None else None},{'cpc_eur':a['cpc_eur'],'daily_budget_eur':str(amount(cam['campaignBudget']['amountMicros']))}
    if t=='enable_keyword':
        k=row['adGroupCriterion']
        if k.get('negative') or k.get('status')!='PAUSED':raise e.Problem('Solo keyword positiva pausada.')
        keyword_check(t,k['keyword'],gid,cid)
        if campaign.get('biddingStrategyType')=='MANUAL_CPC':
            bid=amount(k.get('effectiveCpcBidMicros'))
            if bid<=0 or bid>amount(cam['campaignBudget'].get('amountMicros')):raise e.Problem('CPC efectivo de keyword fuera de límites.')
        op('adGroupCriterion','update',{'resourceName':target,'status':'ENABLED'},'status')
        return {'status':'PAUSED','keyword':k['keyword']},'ENABLED'
    if t=='enable_ad':
        ad=row['adGroupAd']
        if ad.get('status')!='PAUSED' or ad.get('ad',{}).get('type')!='RESPONSIVE_SEARCH_AD':raise e.Problem('Solo RSA pausado.')
        policy=policy_check(ad,staged)
        op('adGroupAd','update',{'resourceName':target,'status':'ENABLED'},'status')
        return {'status':'PAUSED','policy':policy,'final_urls':ad['ad'].get('finalUrls',[])},{'status':'ENABLED','note':'El estado habilitado no certifica publicación; sigue sujeto a revisión y políticas de Google.'}
    if t=='add_group_negative':
        key={'text':a['text'],'matchType':a['match']}
        keyword_check(t,key,gid,cid)
        op('adGroupCriterion','create',{'adGroup':target,'negative':True,'keyword':key})
        return 'No existe',{'keyword':key,'negative':True}
    raise e.Problem('Operación no autorizada.')
