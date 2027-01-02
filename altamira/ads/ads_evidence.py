"""Model-safe monetary units and deterministic pages of one live Ads snapshot.

No operation is sent to Ads here. Raw API micros remain in the audit evidence;
the model receives only calculated account-currency units.
"""
from decimal import Decimal, InvalidOperation
import json,re
from altamira.core import engine as e
from altamira.ads import optimization as o
from altamira.evidence.context_service import sanitize

MONEY_FIELDS={'amountMicros':'amountAccountCurrency','costMicros':'costAccountCurrency',
              'targetCpaMicros':'targetCpaAccountCurrency','cpcBidMicros':'cpcBidAccountCurrency','effectiveCpcBidMicros':'effectiveCpcBidAccountCurrency',
              'lowTopOfPageBidMicros':'lowTopOfPageBidAccountCurrency',
              'highTopOfPageBidMicros':'highTopOfPageBidAccountCurrency'}

def units(value):
    # Ads REST micros are integer strings; reject booleans, non-finite,
    # non-integer and unreasonable input rather than inventing zero.
    if type(value) not in (str,int) or not re.fullmatch(r'-?[0-9]{1,24}',str(value)):return None
    try:return Decimal(str(value))/Decimal(1000000)
    except InvalidOperation:return None

def number(value):
    return format(value,'f') if value is not None else None

def model_view(value):
    if isinstance(value,list):return [model_view(v) for v in value]
    if not isinstance(value,dict):return value
    out={}
    for k,v in value.items():
        name=MONEY_FIELDS.get(k)
        if name:
            out[name]=number(units(v))
        else:
            out[k]=model_view(v)
    # Derive the same 30.4-day planning estimate used by the local budget gate.
    if 'campaignBudget' in value and isinstance(value['campaignBudget'],dict):
        amount=units(value['campaignBudget'].get('amountMicros'))
        if amount is not None:
            out['campaignBudget']['averageDailyBudgetAccountCurrency']=number(amount)
            out['campaignBudget']['estimated30_4DayBudgetAccountCurrency']=number(amount*Decimal('30.4'))
    return out

def is_configuration(kind):
    return kind in o.QUERY or kind in ('shared_negatives','account','conversions','geo','inventory')

def detail_key(kind,days,scope):
    # Configuration has no date predicate: one capture across all day windows.
    return (kind,30 if is_configuration(kind) else days,scope)

def inventory_scopes(cache):
    scopes={cid for k,d,cid in cache if cid and k in o.CAMPAIGN_DETAIL_KINDS}
    return {(d,cid) for cid in scopes for d in ({n for k,n,c in cache if c==cid and not is_configuration(k)} or {30})}

def detail_spec(args,kinds):
    if not isinstance(args,dict) or set(args)-{'kind','days','campaign_id','offset','limit'} or args.get('kind') not in kinds:
        raise e.Problem('Informe o argumentos de read_detail inválidos.')
    kind='keyword_config' if args['kind']=='keywords' else args['kind']
    days=args.get('days',30);offset=args.get('offset',0);limit=args.get('limit',25)
    scope=args.get('campaign_id')
    if type(days)!=int or not 1<=days<=90:raise e.Problem('days debe ser un entero entre 1 y 90.')
    if type(offset)!=int or not 0<=offset<=(5000 if kind=='shared_negatives' else 1000) or type(limit)!=int or not 1<=limit<=25:
        raise e.Problem('offset fuera del rango del informe; limit 1–25.')
    if 'campaign_id' in args and (not isinstance(scope,str) or not re.fullmatch(r'[0-9]{1,20}',scope)):
        raise e.Problem('campaign_id debe ser una cadena numérica válida.')
    if scope and kind not in o.CAMPAIGN_DETAIL_KINDS:raise e.Problem('Este informe no admite filtro por campaña.')
    return detail_key(kind,days,scope),offset,limit

def source_cap(kind):
    return int(re.search(r' LIMIT (\d+)$',o.QUERY[kind]).group(1)) if kind in o.QUERY else {'shared_negatives':5000,'conversions':100,'geo':30}.get(kind,500)

def detail_page(rows,key,offset,limit,byte_budget=8500):
    kind,days,scope=key
    cap=source_cap(kind)
    source_rows=len(rows)
    if offset>source_rows:raise e.Problem('offset fuera de las filas capturadas.')
    page={'kind':kind,'campaign_id':scope,'days':None if is_configuration(kind) else days,'offset':offset,'rows':[],
          'rows_received':source_rows,'source_limit':cap,'source_limit_may_be_reached':source_rows>=cap,
          'total_rows_returned':0,'next_offset':None,'skipped_oversized_rows':0,
          'note':'Página de una captura de solo lectura del turno. rows_received es el total de la captura, total_rows_returned es el número exacto mostrado. Si next_offset no es null, consulta esa página; no confundir muestra con inventario completo.'}
    index=offset
    for row in rows[offset:offset+limit]:
        row=sanitize(row)
        page['rows'].append(row)
        if len(json.dumps(page,ensure_ascii=False))>byte_budget or len(json.dumps(model_view(page),ensure_ascii=False))>byte_budget:
            page['rows'].pop()
            if not page['rows']:
                # One huge record cannot fit: explicit gap, never stall cursor.
                page['skipped_oversized_rows']+=1;index+=1
            break
        index+=1
    page['total_rows_returned']=len(page['rows'])
    page['next_offset']=index if index<source_rows else None
    page['page_covers_capture']=offset==0 and index==source_rows and not page['skipped_oversized_rows'] and not page['source_limit_may_be_reached']
    if not is_configuration(kind):
        page['period']=list(o.date_window(days))
    return page

def budget_facts(evidence):
    facts={}
    def collect(value):
        if isinstance(value,list):
            for v in value:collect(v)
        elif isinstance(value,dict):
            c,b=value.get('campaign'),value.get('campaignBudget')
            if isinstance(c,dict) and isinstance(b,dict) and c.get('id'):
                amount=units(b.get('amountMicros'))
                if amount is not None:
                    ident=str(c['id'])
                    facts.setdefault(ident,{'name':str(c.get('name') or ident),'values':set()})['values'].add(amount)
            for v in value.values():
                if isinstance(v,(list,dict)):collect(v)
    collect(evidence)
    return facts
