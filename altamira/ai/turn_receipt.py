"""Shareable projection, never serialize a message, payload or provider response."""
import hashlib
import re
from altamira.ai import answer_check, turn_store
from altamira.ads.proposal_service import ProposalService
from altamira.core import engine as e


COUNTS = ('rows', 'rows_received', 'rows_to_model', 'shown', 'total', 'limit', 'offset',
          'partial', 'complete', 'truncated', 'source_limit_may_be_reached', 'clicks',
          'impressions', 'conversions', 'groups', 'cost', 'count', 'available', 'attempt',
          'pages_received','query_rows_received','study_terms_matched','page_limit_reached','exhaustive')


def observation(data):
    if not isinstance(data, dict):return {}
    result = {k:data[k] for k in COUNTS if type(data.get(k)) in (int,float,bool)}
    period = data.get('period')
    if isinstance(period,list) and all(re.fullmatch(r'\d{4}-\d{2}-\d{2}',str(day)) for day in period):
        result['period'] = period
    if isinstance(data.get('coverage'),dict):
        result['coverage'] = observation(data['coverage'])
    if re.fullmatch('[A-Z_]{2,32}', str(data.get('status',''))):result['status'] = data['status']
    return result


def record_sem(db,c,turn_id,proof):
    from altamira.evidence import sem_snapshot
    words=(proof or {}).get('keywords',[])
    ident=next((x.get('snapshot') for x in words if x.get('snapshot')),None)
    if not ident:return
    try:stored=sem_snapshot.load(db,c,ident)
    except e.Problem:return
    packet=sem_snapshot.portable(stored,[x['text'] for x in words])
    for n in range(0,len(packet['observations']),20):
        turn_store.event(db,c,turn_id,'sem_rules','ok',{**packet,'observations':packet['observations'][n:n+20]})


def shareable_keyword(issue):
    """Only policy._label's local keyword format. Never Google's violatingText."""
    from altamira.evidence.client_documents import _safe
    if issue.get('resource')!='keyword' or issue.get('operation_type') not in ('adGroupCriterionOperation','campaignCriterionOperation'):
        return {}
    label=issue.get('label')
    if not isinstance(label,str):return {}
    parsed=re.fullmatch(r"([a-zA-ZáéíóúüñÁÉÍÓÚÜÑ0-9 '-]{1,80}) \((EXACT|PHRASE|BROAD)\)( negativa)?",label)
    if not parsed:return {}
    text,match,negative=parsed.groups()
    if (_safe(text)!=text or not any(c.isalpha() for c in text) or sum(c.isdigit() for c in text)>4
            or re.search(r'\b(?:paciente|dni|nif|historial|privad[oa]|confidencial|token|password|contraseña|clave|secret\w*|bearer|redacted|api key|me llamo)\b',text,re.I)):
        return {}
    return {'keyword':text,'match':match,'negative':bool(negative)}


def export(turn):
    alias = hashlib.sha256((turn['client']+':'+turn['customer']).encode()).hexdigest()[:10]
    tools, facts, issues = [], [], []
    for event in turn['tools']:
        name, data = event['tool'], event['evidence']
        if name in ('provider_usage','turn_result'):continue
        if not isinstance(data,dict):data={'rows':len(data)} if isinstance(data,list) else {}
        if not re.fullmatch('[a-z][a-z_0-9]{0,55}',name):name='unknown_tool'
        item = {key:event[key] for key in ('tool','status','created')}
        item['tool']=name
        item['result'] = observation(data)
        if event['status']=='error':
            item['error']='POLICY' if any(x.get('policy') for x in data.get('issues',[])) else 'VALIDATION_FAILED' if name=='validate_draft' else 'UNAVAILABLE'
        if name == 'sem_rules':
            item['result']={k:data[k] for k in ('version','captured','period','study','minimum','complete','currency','coverage','observations') if k in data}
        if name == 'evidence_stages':
            item['sources'] = [{'source':key.split(':')[0], **observation(value)}
                               for key,value in data.get('sources',{}).items()]
        if name == 'campaign_task' and not data.get('action'):
            state = data.get('state')
            if state == 'PREVIEW':facts.append('Vista previa · sin guardar · diseño '+str(data.get('id','')))
            elif state in ('INTERRUPTED','NEEDS_DATA','NEEDS_DECISION'):facts.append(state)
        if name == 'validate_draft':
            facts.append('validateOnly · sin cambios' if event['status']=='ok' else 'Falló la validación · sin cambios')
            for x in data.get('issues',[]):
                issue = {k:x.get(k) for k in ('operation','operation_type','resource','code','policy','exemptible')}
                issue['id'] = data.get('id')
                issue.update(shareable_keyword(x))
                issues.append(issue)
                resource=x.get('resource') or x.get('operation_type')
                if 'keyword' in issue:
                    resource+=' '+issue['keyword']+' ('+issue['match']+')'+(' negativa' if issue['negative'] else '')
                facts.append('Op. %s · %s · %s' % (x.get('operation'), resource, x.get('policy') or x.get('code')))
        if name == 'execution_result':
            for row in data.get('autonomous',[]):
                facts.append(str(row.get('id',''))+' · '+answer_check.state(row.get('status','REVIEW_REQUIRED')))
        tools.append(item)
    proposals = []
    for ref in turn['references']:
        if ref.get('kind') not in ('plans','work','campaign','optimization'):continue
        proposals.append({k:ref.get(k) for k in ('kind','id','revision','status','relation','created')})
        status = ref.get('status') or 'UNKNOWN'
        if status in ('APPLIED','CREATED_PAUSED'):facts.append('Solicitud enviada · pendiente de verificación')
        if status in ('VERIFIED','VERIFIED_PAUSED'):facts.append('Resultado verificado')
        facts.append('%s · r%s · %s (%s)' % (ref['id'],ref.get('revision','?'),status,answer_check.state(status)))
    if not facts:facts.append('Consulta · '+turn['status'])
    return {'version':1,'turn_id':turn['id'],'client':alias,'created':turn['created'],'completed':turn['completed'],
            'summary':'Cliente '+alias+' · '+'\n'.join(facts),'tools':tools,'proposals':proposals,'issues':issues}


def history(db,c):
    rows = turn_store.history(db,c)
    cache = {}
    for row in rows:
        if row['role'] != 'assistant':continue
        row['receipt'] = export(turn_store.get(db,c,row['turn_id']))
        for ref in list(row['references']):
            if ref.get('kind') not in ('plans','work','campaign','optimization'):continue
            ident, seen = ref['id'], set()
            while ident and ident not in seen:
                seen.add(ident)
                if ident not in cache:
                    try:cache[ident] = ProposalService(db,c).get(ident)
                    except e.Problem:break
                record = cache[ident]
                if record['status'] != 'SUPERSEDED':
                    if ident != ref['id']:
                        row['references'].append({'id':ident,'kind':record['kind'],'status':record['status'],
                            'created':record['created'],'revision':record['payload'].get('revision',1),'relation':'latest'})
                    break
                ident = (record.get('result') or {}).get('superseded_by')
    return rows
