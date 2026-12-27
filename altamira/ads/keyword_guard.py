"""Conservative lexical matching of negative keywords, not a Google simulator."""
import re,unicodedata,json
from altamira.core import engine as e

# No accent folding for hard matches: Google treats accent variants distinctly.
def canonical(text):
    return ' '.join(unicodedata.normalize('NFC',text).lower().split())
def accentless(text):
    return ''.join(ch for ch in unicodedata.normalize('NFD',canonical(text)) if not unicodedata.combining(ch))
def match_key(k):
    if not isinstance(k,dict) or not isinstance(k.get('text'),str) or not k['text'].strip() or k.get('matchType') not in ('EXACT','PHRASE','BROAD'):
        raise e.Problem('Negativa/keyword sin texto o concordancia verificable.')
    return canonical(k['text']),k['matchType']
def same(a,b):
    return match_key(a)==match_key(b)
def blocks(n,p,normalize=canonical):
    match_key(n);match_key(p)
    terms=normalize(n['text']).split();positive=normalize(p['text']).split()
    if not terms:return False
    if n['matchType']=='EXACT':return terms==positive
    if n['matchType']=='BROAD':return set(terms)<=set(positive)
    return any(positive[i:i+len(terms)]==terms for i in range(len(positive)))
def warnings(n,p):
    return not blocks(n,p) and blocks(n,p,accentless)

def read_shared(c):
    """Fixed GAQL; fail closed at source cap and on foreign/MCC lists.
    Only attached lists affect this account; unused lists never block a keyword.
    """
    base='customers/'+e.customer(c)
    def query(q,cap):
        rows=e.query(c,q+' LIMIT '+str(cap),cap)
        if len(rows)>=cap:raise e.Problem('Inventario de negativas compartidas posiblemente truncado.')
        return rows
    links=query("SELECT campaign_shared_set.campaign, campaign_shared_set.shared_set, campaign_shared_set.status, shared_set.type, shared_set.status FROM campaign_shared_set WHERE campaign_shared_set.status = ENABLED",500)
    account=query("SELECT customer_negative_criterion.resource_name, customer_negative_criterion.negative_keyword_list.shared_set FROM customer_negative_criterion WHERE customer_negative_criterion.type = NEGATIVE_KEYWORD_LIST",10)
    scopes={}
    def add(rn,cid):
        if not isinstance(rn,str) or not re.fullmatch(base+r'/sharedSets/[0-9]+',rn):raise e.Problem('Lista negativa compartida externa o no verificable; revisión manual antes de cambiar keywords.')
        scopes.setdefault(rn,set()).add(cid)
    for row in links:
        link=row.get('campaignSharedSet',{});camp=link.get('campaign','')
        set_type=row.get('sharedSet',{}).get('type')
        # Don't filter attributed shared_set.type in GAQL: an inaccessible
        # manager-owned list could otherwise silently disappear.
        if set_type in ('NEGATIVE_PLACEMENTS','NEGATIVE_PLACEMENT_LIST','BRANDS'):continue
        if not re.fullmatch(base+r'/campaigns/[0-9]+',camp) or link.get('status')!='ENABLED' or row.get('sharedSet',{}).get('status')!='ENABLED' or set_type!='NEGATIVE_KEYWORDS':
            raise e.Problem('Vinculación de lista negativa no verificable.')
        add(link.get('sharedSet'),camp.rsplit('/',1)[-1])
    for row in account:
        add(row.get('customerNegativeCriterion',{}).get('negativeKeywordList',{}).get('sharedSet'),'*')
    result=[]
    # One combined bounded query; no string from the model enters GAQL.
    if scopes:
        q="SELECT shared_criterion.resource_name, shared_criterion.shared_set, shared_criterion.keyword.text, shared_criterion.keyword.match_type FROM shared_criterion WHERE shared_criterion.type = KEYWORD AND shared_criterion.shared_set IN ("+','.join("'"+n+"'" for n in sorted(scopes))+")"
        rows=query(q,5000)
        for row in rows:
            k=row.get('sharedCriterion',{});rn=k.get('sharedSet')
            if rn not in scopes:raise e.Problem('Lista negativa no incluida en ámbito verificado.')
            match_key(k.get('keyword'))
            for cid in sorted(scopes[rn]):
                result.append({'campaign_id':cid,'shared_set':rn,'resource':k.get('resourceName'),'keyword':k['keyword']})
                if len(result)>5000:raise e.Problem('Demasiadas asociaciones de negativas compartidas: cobertura no verificable.')
    return {k:sorted(v,key=lambda row:json.dumps(row,sort_keys=True,ensure_ascii=False)) for k,v in {'links':links,'account':account,'entries':result}.items()}

def conflicts(positives,campaign,shared,cid):
    """Every effective negative against every positive of one campaign.

    Works on whole captures, never on the rows shown to the model. Accent
    variants are reported apart: they are warnings, not proven blocks.
    """
    own=[r for r in positives if str(r.get('campaign',{}).get('id'))==cid]
    scope=[('campaña',r['campaignCriterion']['keyword'],None) for r in campaign if str(r.get('campaign',{}).get('id'))==cid]
    scope+=[('lista compartida',r['keyword'],None) for r in shared if r['campaign_id'] in ('*',cid)]
    scope+=[('grupo',r['adGroupCriterion']['keyword'],str(r['adGroup']['id'])) for r in own if r['adGroupCriterion'].get('negative')]
    blocked=[];accents=[]
    for row in own:
        if row['adGroupCriterion'].get('negative'):continue
        key=row['adGroupCriterion']['keyword'];gid=str(row['adGroup']['id'])
        for level,negative,group in scope:
            if group not in (None,gid):continue
            item={'keyword':key['text'],'match':key['matchType'],'group_id':gid,'negative':negative['text'],'negative_match':negative['matchType'],'level':level}
            if blocks(negative,key):blocked.append(item)
            elif warnings(negative,key):accents.append(item)
    return {'conflicts':blocked,'accent_warnings':accents,'positives':sum(not r['adGroupCriterion'].get('negative') for r in own),'negatives':len(scope)}

def check(inv,kind,key,gid,cid):
    """Returns warnings, never equates accented variants with hard conflicts."""
    local=[r for r in inv['keyword_config'] if str(r['campaign']['id'])==cid]
    campaign=[r['campaignCriterion']['keyword'] for r in inv['negatives'] if str(r['campaign']['id'])==cid]
    group=[r['adGroupCriterion']['keyword'] for r in local if r['adGroupCriterion'].get('negative') and str(r['adGroup']['id'])==gid]
    shared=[r['keyword'] for r in inv.get('shared_negatives',{}).get('entries',[]) if r['campaign_id'] in ('*',cid)]
    positives=[r['adGroupCriterion']['keyword'] for r in local if not r['adGroupCriterion'].get('negative') and (kind=='add_negative' or str(r['adGroup']['id'])==gid)]
    result=[]
    if kind in ('add_negative','add_group_negative'):
        existing=campaign+shared+(group if kind=='add_group_negative' else [])
        if any(same(key,n) for n in existing):raise e.Problem('Negativa idéntica (texto y concordancia) ya existe en ámbito efectivo.')
        pairs=[(key,p) for p in positives]
    else:
        if kind=='add_keyword' and any(same(key,p) for p in positives):raise e.Problem('Keyword ya existe en grupo.')
        pairs=[(n,key) for n in campaign+group+shared]
    if any(blocks(n,p) for n,p in pairs):raise e.Problem('Conflicto léxico entre keyword positiva y negativa efectiva.')
    if any(warnings(n,p) for n,p in pairs):result.append('Posible conflicto por variante de tilde. No se considera bloqueo exacto; revisa búsquedas y concordancias.')
    return result
