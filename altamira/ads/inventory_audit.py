"""Read-only inventory audit, calculated from captured rows rather than model pages."""
from collections import Counter, defaultdict
from decimal import Decimal
import re, unicodedata
from altamira.ads import ads_evidence as ae
from altamira.core import engine as e
from altamira.ads import optimization as o
from altamira.evidence.context_service import sanitize

KINDS=('groups','ads','ad_performance','keyword_config','negatives')
CAPS={'campaign_config':500,'groups':500,'ads':500,'ad_performance':500,
      'keyword_config':1000,'negatives':1000,'account':1}

def requested(norm):
    # A narrowly scoped inspection, never an action command. Other requests
    # continue through the assistant and its independent proposal guards.
    return (bool(re.search(r'\b(audita|auditoria|revisa|analiza)\b',norm))
            and bool(re.search(r'\b(exclusivamente|solo|unicamente)\b',norm))
            and bool(re.search(r'palabras clave|keywords',norm))
            and bool(re.search(r'anuncios|rsa',norm))
            and bool(re.search(r'no (?:ejecutes|apliques|realices|hagas) (?:ningun |ningunos )?cambios|sin (?:ejecutar |aplicar )?cambios|solo lectura',norm)))

def resolve(rows,latest):
    found={}
    for row in rows:
        cam=row.get('campaign',{})
        cid=str(cam.get('id','')); name=str(cam.get('name',''))
        if not re.fullmatch(r'[0-9]{1,20}',cid):continue
        if re.search(r'(?<![0-9])'+cid+r'(?![0-9])',latest) or (len(name)>=4 and name.casefold() in latest.casefold()):
            found[cid]=row
    return next(iter(found.values())) if len(found)==1 else None

def _word(text):
    return ' '.join(unicodedata.normalize('NFC',text).casefold().split()) if isinstance(text,str) else ''

def _counts(items):
    return dict(Counter(x or 'NO_INFORMADO' for x in items))

def summarize(captures,profile):
    """Missing reports differ from empty reports. Never join config and performance as duplicates."""
    summary={'coverage':{k:{'rows':len(v),'limit_may_be_reached':k!='account' and len(v)>=CAPS.get(k,500)} for k,v in captures.items()},
             'missing':[k for k in ('campaign_config',*KINDS) if k not in captures],
             'measurement_ready':bool(profile.get('automation_measurement_ready'))}
    campaign=(captures.get('campaign_config') or [{}])[0]
    cam=campaign.get('campaign',{});budget=campaign.get('campaignBudget',{})
    currency=(captures.get('account') or [{}])[0].get('customer',{}).get('currencyCode')
    if not isinstance(currency,str) or not re.fullmatch('[A-Z]{3}',currency):currency=None
    amount=ae.units(budget.get('amountMicros'))
    summary['campaign']={'id':cam.get('id'),'name':cam.get('name'),'status':cam.get('status'),
                         'bidding':cam.get('biddingStrategyType'),'currency':currency,
                         'daily':ae.number(amount),'monthly_estimate':ae.number(amount*Decimal('30.4')) if amount is not None else None,
                         'shared_budget':budget.get('explicitlyShared')}
    groups={str(r['adGroup']['id']):r['adGroup'] for r in captures.get('groups',[]) if r.get('adGroup',{}).get('id')}
    summary['groups']={'statuses':_counts(g.get('status') for g in groups.values()),'items':[
        {'id':g.get('id'),'name':g.get('name'),'status':g.get('status')} for g in groups.values()][:15]}
    ads={}
    for row in captures.get('ads',[]):
        a=row.get('adGroupAd',{});ad=a.get('ad',{});rsa=ad.get('responsiveSearchAd',{})
        ident=a.get('resourceName')
        if not ident:continue
        gid=str(row.get('adGroup',{}).get('id',''))
        ads[ident]={'resourceName':ident,'groupId':gid,'group':groups.get(gid,{}).get('name') or row.get('adGroup',{}).get('name'),
                    'status':a.get('status'),'strength':a.get('adStrength'),
                    'policy':a.get('policySummary',{}).get('approvalStatus'),
                    'headlines':len(rsa['headlines']) if isinstance(rsa.get('headlines'),list) else None,
                    'descriptions':len(rsa['descriptions']) if isinstance(rsa.get('descriptions'),list) else None,
                    'headline_examples':[x['text'] for x in (rsa.get('headlines') or [])[:3] if isinstance(x,dict) and isinstance(x.get('text'),str)],
                    'description_examples':[x['text'] for x in (rsa.get('descriptions') or [])[:1] if isinstance(x,dict) and isinstance(x.get('text'),str)]}
    summary['ads']={'count':len(ads),'statuses':_counts(a['status'] for a in ads.values()),
                    'strengths':_counts(a['strength'] for a in ads.values()),'items':list(ads.values())[:15]}
    # Analyze every actual inventory row; do not treat negative or unknown
    # criteria as positive. Removed resources are excluded at the query layer.
    pos=[];neg=[];unknown=0
    for row in captures.get('keyword_config',[]):
        k=row.get('adGroupCriterion',{});kw=k.get('keyword',{});word=_word(kw.get('text'))
        if not word or type(k.get('negative',False)) is not bool:unknown+=1;continue
        obj={'text':kw['text'],'match':kw.get('matchType'),'status':k.get('status'),
             'groupId':str(row.get('adGroup',{}).get('id','')),'resourceName':k.get('resourceName')}
        (neg if k.get('negative',False) else pos).append(obj)
    # Campaign negatives come from their own filtered query; status is not
    # returned by that query, so this is a literal overlap candidate only.
    campaign_neg=[]
    for row in captures.get('negatives',[]):
        k=row.get('campaignCriterion',{});kw=k.get('keyword',{})
        if _word(kw.get('text')):campaign_neg.append({'text':kw['text'],'match':kw.get('matchType'),'resourceName':k.get('resourceName')})
    duplicate_buckets=defaultdict(list);by_group=defaultdict(Counter)
    neg_words={_word(k['text']) for k in campaign_neg}
    group_neg_words={(k['groupId'],_word(k['text'])) for k in neg}
    overlaps=[]
    for k in pos:
        word=_word(k['text']);duplicate_buckets[(word,k['match'])].append(k)
        by_group[k['groupId']][k['match'] or 'NO_INFORMADO']+=1
        if word in neg_words or (k['groupId'],word) in group_neg_words:
            overlaps.append(k)
    duplicates=[{'text':v[0]['text'],'match':v[0]['match'],'count':len(v),
                 'groups':len({x['groupId'] for x in v})} for v in duplicate_buckets.values() if len(v)>1]
    negative_buckets=defaultdict(list)
    for k in neg+campaign_neg:
        negative_buckets[(_word(k['text']),k['match'],k.get('groupId','CAMPAIGN'))].append(k)
    negative_duplicates=[{'text':v[0]['text'],'match':v[0]['match'],'count':len(v)} for v in negative_buckets.values() if len(v)>1]
    samples=defaultdict(list)
    for k in pos:
        key=(k['groupId'],k['match'])
        if len(samples[key])<3:samples[key].append(k)
    positive_examples=[k for v in samples.values() for k in v][:18]
    summary['keywords']={'positive':len(pos),'group_negative':len(neg),'campaign_negative':len(campaign_neg),'unknown':unknown,
                         'match_types':_counts(k['match'] for k in pos),'statuses':_counts(k['status'] for k in pos),
                         'by_group':[{'groupId':gid,'group':groups.get(gid,{}).get('name'),'matches':dict(counts)}
                                     for gid,counts in by_group.items()][:15],
                         'duplicate_sets':len(duplicates),'duplicate_examples':duplicates[:10],
                         'negative_duplicate_sets':len(negative_duplicates),'negative_duplicate_examples':negative_duplicates[:10],
                         'positive_examples':positive_examples,'negative_examples':(campaign_neg[:8]+neg[:8]),
                         'literal_overlap_rows':len(overlaps),'literal_overlap_examples':overlaps[:10]}
    if 'ad_performance' in captures:
        # Only returned performance rows, not a claim about all campaign
        # traffic. Missing fields are not zero.
        metrics={}
        for field in ('impressions','clicks','costMicros','conversions'):
            values=[r.get('metrics',{}).get(field) for r in captures['ad_performance']]
            try:
                nums=[Decimal(str(v)) for v in values]
                if nums and all(n.is_finite() for n in nums):
                    total=sum(nums)
                    metrics['costAccountCurrency' if field=='costMicros' else field]=ae.number(total/1000000 if field=='costMicros' else total)
            except (ArithmeticError,ValueError,TypeError):pass
        summary['ad_performance']=metrics
    return sanitize(summary)

def report(s,days):
    c=s['campaign'];g=s['groups'];a=s['ads'];k=s['keywords'];coverage=s['coverage']
    money=c['currency'] or 'en moneda de cuenta no confirmada'
    def counts(values):return ', '.join(f'{label}: {n}' for label,n in values.items()) or 'sin filas identificables'
    lines=['## Auditoría calculada por el motor (solo lectura)',
           'Campaña: '+str(c['name'] or c['id'] or 'no identificada')+' · '+str(c['status'] or 'estado no informado')+' · puja '+str(c['bidding'] or 'no informada')+'.']
    if c['daily'] is not None:
        lines.append(f"Presupuesto medio diario: {c['daily']} {money}; estimación de 30,4 días: {c['monthly_estimate']} {money}. No es gasto real"+('; presupuesto compartido' if c['shared_budget'] else '')+'.')
    lines+=['', '### Grupos y anuncios']
    if 'groups' in coverage:
        lines.append('Grupos: '+counts(g['statuses'])+'.')
        for item in g['items']:lines.append('• '+str(item['name'] or item['id'])+' — '+str(item['status'] or 'no informado'))
        if c['status']=='ENABLED' and g['statuses'] and set(g['statuses'])=={'PAUSED'} and not coverage['groups']['limit_may_be_reached']:
            lines.append('La campaña está habilitada, pero todos los grupos capturados están pausados; esos grupos no pueden servir. Verifica antes de activar.')
    if 'ads' in coverage:
        lines.append(f"{a['count']} RSA identificados. Estados: {counts(a['statuses'])}. Fuerza: {counts(a['strengths'])}.")
        for item in a['items']:
            lines.append('• '+str(item['group'] or item['groupId'])+' · '+str(item['resourceName'])+' — '+str(item['status'] or 'no informado')+' · '+str(item['strength'] or 'sin fuerza informada')+' · titulares: '+str(item['headlines'] if item['headlines'] is not None else 'no informado')+' · descripciones: '+str(item['descriptions'] if item['descriptions'] is not None else 'no informado')+' · política: '+str(item['policy'] or 'no informada'))
        if a['count']>len(a['items']):lines.append('Se muestran los primeros 15 anuncios; recuento sobre toda la captura.')
    if 'ad_performance' in coverage:
        m=s.get('ad_performance',{})
        lines.append(f"Rendimiento de filas de anuncios devueltas ({' a '.join(o.date_window(days))}): "+(', '.join(f'{name}: {v}' for name,v in m.items()) or 'sin métricas calculables')+'. No equivale necesariamente al total de campaña.')
    lines+=['','### Palabras clave y negativas']
    if 'keyword_config' in coverage:
        lines.append(f"{k['positive']} positivas y {k['group_negative']} negativas de grupo identificadas; {k['unknown']} filas sin clasificación suficiente. Positivas por concordancia: {counts(k['match_types'])}. Estados: {counts(k['statuses'])}.")
        for item in k['by_group']:lines.append('• '+str(item['group'] or item['groupId'])+' — '+counts(item['matches']))
        lines.append(f"{k['duplicate_sets']} conjuntos repetidos de texto normalizado + concordancia entre las positivas capturadas (incluye pausadas).")
        for item in k['duplicate_examples']:lines.append(f"• {item['text']} [{item['match']}] — {item['count']} filas en {item['groups']} grupos.")
    if 'negatives' in coverage:
        lines.append(f"{k['campaign_negative']} negativas de campaña identificadas.")
    if 'keyword_config' in coverage or 'negatives' in coverage:
        lines.append(f"{k['negative_duplicate_sets']} conjuntos de negativas repetidas en el mismo ámbito y concordancia.")
        for item in k['negative_duplicate_examples']:lines.append(f"• {item['text']} [{item['match']}] — {item['count']} filas.")
        if k['positive_examples']:
            lines.append('Ejemplos de positivas (muestra por grupo y concordancia): '+', '.join(k['text']+' ['+str(k['match'])+']' for k in k['positive_examples'])+'.')
        if k['negative_examples']:
            lines.append('Ejemplos de negativas (muestra): '+', '.join(k['text']+' ['+str(k['match'])+']' for k in k['negative_examples'])+'.')
    if 'keyword_config' in coverage:
        lines.append(f"{k['literal_overlap_rows']} filas positivas con coincidencia literal en negativas capturadas de campaña o del mismo grupo. No es una simulación de concordancia ni acredita bloqueo.")
        for item in k['literal_overlap_examples']:lines.append('• '+str(item['text'])+' ['+str(item['match'])+'] · '+str(item['resourceName']))
    lines+=['','### Prioridades de revisión']
    if not s['measurement_ready']:lines.append('1. Verificar objetivos y recepción real de solicitudes antes de activar o cambiar pujas por conversiones.')
    lines.append('• Contrastar negativas repetidas, solapamientos y concordancias con intención comercial; no eliminar ni pausar por duplicidad sin revisar contexto.')
    lines.append('• Revisar los RSA y sus landings con las métricas y políticas; la fuerza del anuncio no demuestra rendimiento.')
    lines+=['','### Cobertura de la captura']
    for kind,info in coverage.items():lines.append(f"• {kind}: {info['rows']} filas"+(' (límite alcanzado; puede haber más)' if info['limit_may_be_reached'] else '')+'.')
    if s['missing']:lines.append('No consultado o no disponible: '+', '.join(s['missing'])+'.')
    lines.append('Los recuentos se refieren a las filas recibidas, no a una garantía de inventario completo de Google Ads.')
    return '\n'.join(lines)

def capture(c,latest,days,record=None):
    """Bounded, scoped real reads. Persist each page for traceability, not for LLM pagination."""
    trace=[];captures={}
    def emit(tool,status,evidence):
        trace.append({'tool':tool,'status':status,**({'detail':evidence['error']} if status=='error' else {})})
        if record:record(tool,status,evidence)
    def read(kind,scope=None):
        try:
            rows=o.read(c,kind,days,campaign_id=scope) if scope else o.read(c,kind,days)
        except e.Problem as ex:
            emit('read_detail:'+kind,'error',{'error':str(ex)[:600]});return None
        return rows
    rows=read('campaign_config')
    row=resolve(rows or [],latest)
    if row is None:
        return None,trace,'No pude identificar una única campaña. Indica su nombre exacto o ID. No se consultaron otros inventarios ni se aplicaron cambios.'
    cid=str(row['campaign']['id'])
    captures['campaign_config']=[row]
    emit('read_detail:campaign_config','ok',ae.detail_page([row],('campaign_config',days,cid),0,25))
    for kind in KINDS:
        rows=read(kind,cid)
        if rows is None:continue
        captures[kind]=rows
        offset=0
        while offset is not None:
            page=ae.detail_page(rows,(kind,days,cid),offset,25)
            emit('read_detail:'+kind,'ok',page)
            offset=page['next_offset']
    account=read('account')
    if account is not None:
        captures['account']=[{'customer':{'currencyCode':r.get('customer',{}).get('currencyCode')}} for r in account[:1]]
        emit('read_detail:account','ok',{'rows':captures['account']})
    summary=summarize(captures,o.profile(c))
    emit('inventory_audit','ok',summary)
    return summary,trace,None
