"""Cross the imported keyword study (Semrush, Ahrefs...) with the live Ads account.

Read-only and deterministic: the comparison is computed here, not by the model.
Study volumes and CPC are third-party estimates; only Ads metrics are observed.
Raw search terms stay on the local panel (see model_view).
"""
import json
import re
from altamira.core import engine as e
from altamira.ads import keyword_guard as kg
from altamira.ads import optimization as o

LIMIT=25
EXCLUDED=re.compile(r'\b(?:neg\w*|exclu\w*|descart\w*|evita\w*|avoid|reject\w*|no usar|no pujar)\b')

def number(text,*,integer=False):
    """Localized number or None. Ranges and unknowns are never guessed."""
    text=re.sub(r'[\s€$%]|EUR|USD','',str(text or ''),flags=re.I).lstrip("'")
    if integer and re.fullmatch(r'\d{1,3}(?:[.,]\d{3})+',text):return float(re.sub(r'[.,]','',text))
    if ',' in text and '.' in text:
        text=text.replace('.','').replace(',','.') if text.rfind(',')>text.rfind('.') else text.replace(',','')
    text=text.replace(',','.')
    return float(text) if re.fullmatch(r'\d+(?:\.\d+)?',text) else None

def intent(text):
    """3 transactional, 2 commercial, 1 informational, 0 navigational, None unknown."""
    norm=kg.accentless(text or '')
    codes=set(re.findall(r'\b[tcin]\b',norm))
    for level,pattern,code in ((3,'transac','t'),(2,'comercial|commercial','c'),(1,'informa|informat','i'),(0,'navega|navigat','n')):
        if re.search(pattern,norm) or code in codes:return level
    return None

def recommended_channel(value):
    """Explicit study recommendation; unknown is not an Ads approval."""
    norm=kg.accentless(value or '')
    if re.search(r'\b(?:no priorizar|no usar|descartar|excluir)\b',norm):return 'EXCLUDED'
    seo=bool(re.search(r'\b(?:seo|organico|organic)\b',norm))
    ads=bool(re.search(r'\b(?:ads|sem|ppc|paid|pago)\b',norm))
    return 'SEO+ADS' if seo and ads else 'SEO' if seo else 'ADS' if ads else 'UNKNOWN'


def study(c):
    path=e.ROOT/'research'/(c['id']+'.csv')
    if not path.is_file():raise e.Problem('No hay estudio importado. Sube el CSV de Semrush en Investigación o en el chat.')
    out={}
    for row in e.parse_research(c,path.read_text(encoding='utf-8-sig')):
        text=kg.canonical(row['keyword'])
        if not text:continue
        key=kg.accentless(text)
        if key in out:continue
        currency=re.search(r'"cpc_currency": ?"(\w{3})"',row['extra'])
        out[key]={'keyword':text[:80],'volume':number(row['volume'],integer=True),'study_cpc':number(row['cpc']),
                  'study_cpc_currency':currency[1] if currency else None,'kd':number(row['kd']),
                  'intent':row['intent'][:40],'intent_level':intent(row['intent']),'landing':row['landing'][:300],
                  'cluster':row['cluster'][:80],'decision':row['decision'][:80],'priority':row['priority'][:20],
                  'recommended_channel':recommended_channel(row['channel']),
                  'excluded':bool(EXCLUDED.search(kg.accentless(row['decision'])))}
    if not out:raise e.Problem('El estudio no tiene una columna de palabras clave reconocible.')
    return out

def dataset(c,db=None):
    """Archived version behind the compared rows."""
    from altamira.evidence import active_study,research_archive
    return research_archive.dataset(db,c) if db else active_study.read(c)

def _add(total,row):
    m=row.get('metrics',{})
    for key,field,scale in (('impressions','impressions',1),('clicks','clicks',1),('cost','costMicros',1e6),('conversions','conversions',1)):
        total[key]=total.get(key,0)+float(m.get(field,0) or 0)/scale

def _tidy(m):
    if not m:return dict.fromkeys(('impressions','clicks','cost','conversions','cpc','cpa'))
    return {'impressions':int(m['impressions']),'clicks':int(m['clicks']),'cost':round(m['cost'],2),'conversions':round(m['conversions'],2),
            'cpc':round(m['cost']/m['clicks'],2) if m['clicks'] else None,'cpa':round(m['cost']/m['conversions'],2) if m['conversions'] else None}

def compare(c,days=30,db=None,*,universe=None,capture=None):
    """`universe`, when given, receives every study row with its live state."""
    if type(days)!=int or not 7<=days<=90:raise e.Problem('Días entre 7 y 90.')
    rows=study(c);errors={};partial=[]
    def read(kind,cap,required=False):
        try:found=o.read(c,kind,days)
        except e.Problem as ex:
            if required:raise
            errors[kind]=str(ex)[:300];return []
        if len(found)>=cap:partial.append(kind)
        return found
    campaigns={str(r['campaign']['id']):r['campaign'] for r in read('campaign_config',500,True)}
    groups={str(r['adGroup']['id']):r['adGroup'] for r in read('groups',500,True)}
    config=read('keyword_config',1000,True)
    performance=read('keyword_performance',500)
    terms=read('term_performance',500)
    negatives=[(str(r['campaign']['id']),None,r['campaignCriterion']['keyword']) for r in read('negatives',1000) if r.get('campaignCriterion',{}).get('keyword')]
    try:negatives+=[(r['campaign_id'],None,r['keyword']) for r in kg.read_shared(c)['entries']]
    except e.Problem as ex:errors['shared_negatives']=str(ex)[:300]
    try:account=e.report(c,'account');currency=account[0]['customer'].get('currencyCode') if account else None
    except e.Problem:currency=None

    metrics={}
    missing=set()
    for r in performance:
        if any(r.get('metrics',{}).get(k) is None for k in ('clicks','conversions')):
            missing.add(r['adGroupCriterion']['resourceName'])
        _add(metrics.setdefault(r['adGroupCriterion']['resourceName'],{}),r)
    for resource in missing:metrics.pop(resource,None)
    if capture is not None:
        capture.update(study=rows,terms=terms,performance=performance,negatives=negatives)
    bought={};positives=[]
    for r in config:
        k=r['adGroupCriterion'];cid=str(r['campaign']['id']);gid=str(r['adGroup']['id'])
        if k.get('negative'):
            negatives.append((cid,gid,k['keyword']));continue
        campaign=campaigns.get(cid,{});group=groups.get(gid,{})
        states=(k.get('status'),campaign.get('status'),group.get('status'))
        state='ACTIVE' if all(x=='ENABLED' for x in states) else 'PAUSED' if 'PAUSED' in states else 'UNKNOWN'
        item={'text':k['keyword']['text'],'match':k['keyword']['matchType'],'keyword':k['keyword'],'campaign_id':cid,'campaign':campaign.get('name'),
              'ad_group_id':gid,'ad_group':group.get('name'),
              'active':state=='ACTIVE','state':state,'resource':k['resourceName']}
        positives.append(item);bought.setdefault(kg.accentless(item['text']),[]).append(item)
    if capture is not None:capture['bought']=bought
    live=[p for p in positives if p['active']]

    opportunities=[];matched=[];blocked=[]
    for key,s in rows.items():
        exact=bought.get(key,[]);probe={'text':s['keyword'],'matchType':'EXACT'}
        wide=[p for p in live if p['match']!='EXACT' and kg.blocks(p['keyword'],probe,kg.accentless)] if not exact else []
        stops=[(cid,gid,n) for cid,gid,n in negatives if kg.blocks(n,probe)]
        if exact:
            total={}
            for p in exact:
                m=metrics.get(p['resource'])
                if m:
                    for k,v in m.items():total[k]=total.get(k,0)+v
            observed=sum(p['resource'] in metrics for p in exact)
            matched.append({**s,**_tidy(total if observed==len(exact) else {}),'metric_rows_observed':observed,'metric_placements':len(exact),'all_active':all(p['active'] for p in exact),'state':'ACTIVE' if any(p['active'] for p in exact) else 'PAUSED' if all(p['state']=='PAUSED' for p in exact) else 'UNKNOWN',
                            'placements':[{k:p[k] for k in ('campaign','campaign_id','ad_group','ad_group_id','match','active','state')} for p in exact[:5]]})
        # A negative matters only where the keyword is bought or covered.
        where=[p for p in exact+wide if any(cid in ('*',p['campaign_id']) and gid in (None,p['ad_group_id']) for cid,gid,n in stops)]
        if universe is not None:
            universe.append({**s,'in_ads':'ACTIVE' if any(p['active'] for p in exact) else 'PAUSED' if exact else 'COVERED' if wide else 'NOT_BOUGHT',
                             'blocked':sorted({n['text'] for cid,gid,n in stops}),'account_negatives':sorted({n['text'] for cid,gid,n in stops if cid=='*'})})
        if where and not s['excluded']:
            blocked.append({**s,'negatives':sorted({n['text'] for cid,gid,n in stops})[:5],'campaigns':sorted({p['campaign'] or p['campaign_id'] for p in where})[:5]})
        if not exact and not s['excluded'] and s['recommended_channel'] not in ('SEO','EXCLUDED') and s['intent_level'] not in (0,1):
            opportunities.append({**s,'covered_by':sorted({p['text'] for p in wide})[:3]})

    minimum=o.profile(c)['min_clicks']
    rank=lambda s:(bool(s.get('covered_by')),s['priority'].upper()!='P1',-(s['intent_level'] or 0),-(s['volume'] or 0),s['keyword'])
    opportunities.sort(key=rank)
    active=[m for m in matched if m['state']=='ACTIVE']
    lists={
        'opportunities':opportunities,
        'spend_without_conversions':sorted((m for m in matched if m['all_active'] and 'keyword_performance' not in partial and 'keyword_config' not in partial and m['clicks'] is not None and m['clicks']>=minimum and m['conversions']==0),key=lambda m:-m['cost']),
        # Different or unknown currencies are never compared.
        'cpc_above_study':sorted(({**m,'ratio':round(m['cpc']/m['study_cpc'],2)} for m in matched if m['clicks'] is not None and m['clicks']>=10 and m['cpc'] is not None and m['study_cpc'] and currency
                                  and m['study_cpc_currency']==currency and m['cpc']>m['study_cpc']*1.5),key=lambda m:-m['cost']),
        'against_study':sorted((m for m in active if m['excluded'] or m['recommended_channel'] in ('SEO','EXCLUDED') or m['intent_level'] in (0,1)),key=lambda m:-(m['cost'] or 0)),
        'blocked_by_negatives':sorted(blocked,key=lambda s:-(s['volume'] or 0)),
        'paused':sorted((m for m in matched if m['state']=='PAUSED' and not m['excluded']),key=rank),
        'performing':sorted((m for m in matched if m['conversions']),key=lambda m:-m['conversions']),
    }
    outside={}
    for p in live:
        key=kg.accentless(p['text'])
        if key not in rows and metrics.get(p['resource'],{}).get('cost'):
            entry=outside.setdefault(key,{'keyword':p['text'],'campaign':p['campaign'],'total':{}})
            for k,v in metrics[p['resource']].items():entry['total'][k]=entry['total'].get(k,0)+v
    lists['not_in_study']=sorted(({'keyword':v['keyword'],'campaign':v['campaign'],**_tidy(v['total'])} for v in outside.values()),key=lambda m:-m['cost'])
    seen={}
    for r in terms:
        text=r.get('searchTermView',{}).get('searchTerm')
        if text:_add(seen.setdefault(kg.accentless(text),{}),r)
    lists['converting_terms_not_bought']=sorted(({'term':k,'in_study':k in rows,**_tidy(v)} for k,v in seen.items() if v['conversions'] and k not in bought),key=lambda m:-m['conversions'])
    study_currency=sorted({s['study_cpc_currency'] for s in rows.values() if s['study_cpc_currency']})
    return {'days':days,'dataset':dataset(c,db),'currency':currency,'study_currency':study_currency,
            'counts':{'study':len(rows),'bought':len(matched),'active':len(active),'ads_keywords':len(positives),**{k:len(v) for k,v in lists.items()}},
            'errors':errors,'partial_sources':partial,'complete':not errors and not partial,
            'opportunity_channels':{k:sum(s['recommended_channel']==k for s in opportunities) for k in ('ADS','SEO+ADS','UNKNOWN')},
            'coverage':{'keyword_config_rows':len(config),'keyword_performance_rows':len(performance),'term_performance_rows':len(terms),'negative_entries':len(negatives),'matched_with_complete_metrics':sum(m['metric_rows_observed']==m['metric_placements'] for m in matched)},
            **{k:v[:LIMIT] for k,v in lists.items()},
            'note':('Volumen, dificultad y CPC del estudio son estimaciones de terceros; coste, clics y conversiones son de Google Ads. '
                    'La coincidencia es por texto (sin tildes), no simula la concordancia de Google. Que una palabra no aparezca en el estudio no significa que no sirva. '
                    'ads_keywords cuenta criterios positivos; bought cuenta términos del estudio con coincidencia. Oportunidades excluye SEO explícito y no priorizar; UNKNOWN requiere revisión. '
                    'Las negativas se consultan en este contraste; blocked_by_negatives solo comprueba colocaciones compradas o cubiertas. Ausencia de métricas para una colocación es desconocida, no cero.'
                    +('' if study_currency==[currency] else ' CPC no comparado: la moneda del estudio no consta o no coincide con la cuenta.'))}

LABELS={'opportunities':'Oportunidades sin comprar','spend_without_conversions':'Gasto sin conversiones','cpc_above_study':'CPC muy por encima del estudio',
        'against_study':'Activas en contra del estudio','blocked_by_negatives':'Bloqueadas por negativas','not_in_study':'Con gasto y fuera del estudio'}

def available(c):
    return (e.ROOT/'research'/(c['id']+'.csv')).is_file()

def brief(result):
    """Counts and a few examples for a wider audit. No raw user searches."""
    return {'days':result['days'],'dataset':result['dataset'],'currency':result['currency'],'complete':result['complete'],
            'counts':{k:v for k,v in result['counts'].items() if k!='converting_terms_not_bought'},
            'examples':{k:[{f:row[f] for f in ('keyword','volume','cost','conversions','cpc','study_cpc') if row.get(f) is not None} for row in result[k][:5]]
                        for k in LABELS if result[k]}}

def report(b):
    from altamira.evidence import active_study
    n=b['counts'];out=['Estudio usado: '+active_study.label(b['dataset']),f"{n['study']} palabras en el estudio; {n['bought']} también en Google Ads ({n['active']} activas)."+('' if b['complete'] else ' Comparación parcial: faltan fuentes.')]
    for key,label in LABELS.items():
        if n.get(key):out.append(f"• {label}: {n[key]} ("+', '.join(x['keyword'] for x in b['examples'][key])+(', …' if n[key]>len(b['examples'][key]) else '')+').')
    return out

def model_view(result):
    """Same comparison without raw user searches; only how many there are."""
    out={k:v for k,v in result.items() if k!='converting_terms_not_bought'}
    # Leave room for every list inside the tool result limit.
    for key,value in out.items():
        if isinstance(value,list) and value and isinstance(value[0],dict):
            out[key]=[{k:v for k,v in row.items() if v is not None and v != '' and v != [] and k not in ('intent_level','landing','placements')}
                      |({'placements':row['placements'][:2]} if row.get('placements') else {}) for row in value[:8]]
    while len(json.dumps(out,ensure_ascii=False))>10000:
        longest=max((k for k,v in out.items() if isinstance(v,list)),key=lambda k:len(json.dumps(out[k])))
        if len(out[longest])<=1:break
        out[longest]=out[longest][:-1]
    out['search_terms_note']='Las búsquedas reales de usuarios que convierten solo se ven en Investigación > Contrastar con Google Ads.'
    return out
