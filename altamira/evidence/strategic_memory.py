"""Portable, typed strategic memory. SQLite is the sole source of truth.

Content revisions are immutable. Explicit operator decisions control which
version is current; model drafts never authorize operations or become facts.
"""
from contextlib import closing
from datetime import datetime,timezone,date
import json,uuid,math
from altamira.core import engine as e

CATEGORIES=('goal','decision','hypothesis','experiment','learning')
METRICS=('confirmed_leads','ads_conversions','ads_cpa_eur','ads_cvr_pct','cost_eur','ctr_pct','organic_clicks','other')
STATES=('DRAFT','CONFIRMED','SUPERSEDED','ARCHIVED','REJECTED')
REFERENCE_KINDS=('diagnosis','work','plans','document','memory','review','learning_scan','learning_change','business_comparison','seo_scan','cro_scan')
MAX_RECORDS=200
SCHEMA="""CREATE TABLE IF NOT EXISTS strategic_memory(
 id TEXT PRIMARY KEY, client TEXT NOT NULL, customer TEXT NOT NULL,
 family TEXT NOT NULL, version INTEGER NOT NULL, parent TEXT,
 category TEXT NOT NULL, title TEXT NOT NULL, statement TEXT NOT NULL,
 metric TEXT, baseline REAL, target REAL, observed REAL,
 period_start TEXT, period_end TEXT, review_on TEXT, evidence TEXT NOT NULL,
 status TEXT NOT NULL, source TEXT NOT NULL, origin TEXT NOT NULL,
 created TEXT NOT NULL, updated TEXT NOT NULL,
 UNIQUE(client,customer,family,version))"""

def now():return datetime.now(timezone.utc).isoformat()
def scope(c):return c['id'],e.env(c['id'].upper()+'_ADS_CUSTOMER_ID').replace('-','')

def _exists(d,table='strategic_memory'):
    return bool(d.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(table,)).fetchone())

def _present(row):
    out={k:row[k] for k in row.keys() if k not in ('client','customer')}
    out['evidence']=json.loads(out['evidence']);out['origin']=json.loads(out['origin']);out['kind']='memory'
    out['note']='Memoria registrada, no resultado verificado ni autorización de cambios.'
    return out

def _find(d,c,ident):
    if not isinstance(ident,str) or not ident or len(ident)>100 or not _exists(d):raise e.Problem('Registro de memoria no encontrado en esta cuenta.')
    row=d.execute('SELECT * FROM strategic_memory WHERE id=? AND client=? AND customer=?',(ident,*scope(c))).fetchone()
    if not row:raise e.Problem('Registro de memoria no encontrado en esta cuenta.')
    return row

def list_items(db,c,*,category=None,status=None,ai=False):
    if category is not None and category not in CATEGORIES:raise e.Problem('Categoría inválida.')
    if status is not None and status not in STATES:raise e.Problem('Estado de memoria inválido.')
    if ai and status in ('DRAFT','REJECTED'):raise e.Problem('La IA no puede usar borradores de memoria no confirmados.')
    with closing(db()) as d:
        if not _exists(d):return []
        sql='SELECT * FROM strategic_memory WHERE client=? AND customer=?';args=list(scope(c))
        if ai:sql+=" AND status IN ('CONFIRMED','SUPERSEDED','ARCHIVED')"
        if category:sql+=' AND category=?';args.append(category)
        if status:sql+=' AND status=?';args.append(status)
        sql+=" ORDER BY CASE status WHEN 'CONFIRMED' THEN 0 WHEN 'DRAFT' THEN 1 ELSE 2 END,updated DESC,version DESC,id DESC"
        return [_present(row) for row in d.execute(sql,args)]

def get(db,c,ident,*,ai=False):
    with closing(db()) as d:
        row=_find(d,c,ident)
        if ai and row['status'] in ('DRAFT','REJECTED'):raise e.Problem('Memoria no confirmada.')
        return _present(row)

def _date(value):
    if value in ('',None):return None
    if not isinstance(value,str):raise e.Problem('Usa fecha AAAA-MM-DD.')
    try:
        if date.fromisoformat(value).isoformat()!=value:raise ValueError()
    except ValueError:raise e.Problem('Usa fecha AAAA-MM-DD.') from None
    return value

def _text(value,limit,label):
    from altamira.evidence.client_documents import _safe
    if not isinstance(value,str) or not 1<=len(value.strip())<=limit or any(ord(x)<32 and x not in '\n\r\t' for x in value):raise e.Problem(label+' inválido.')
    result=_safe(value.strip())
    if len(result)>limit:raise e.Problem(label+' demasiado largo tras redacción.')
    return result

def _number(value,metric):
    if value is None or value=='':return None
    if type(value) not in (int,float) or not 0<=value<=1e12 or not math.isfinite(value) or (metric in ('ads_cvr_pct','ctr_pct') and value>100):
        raise e.Problem('Métrica no válida. Usa número no negativo y porcentaje entre 0 y 100.')
    return float(value)

def _reference(db,c,ref,assistant):
    if not isinstance(ref,dict) or set(ref)!={'kind','id'} or ref['kind'] not in REFERENCE_KINDS or not isinstance(ref['id'],str) or not 1<=len(ref['id'])<=100:raise e.Problem('Referencia inválida.')
    from altamira.evidence.context_service import ContextService
    service=ContextService(db,c);kind=ref['kind'];ident=ref['id']
    if kind=='diagnosis':service.query('get_diagnosis',{'diagnosis_id':ident})
    elif kind in ('work','plans'):service.query('get_proposal',{'proposal_id':ident,'kind':kind})
    elif kind=='document':
        from altamira.evidence.client_documents import get as doc_get
        doc_get(db,c,ident,ai=assistant)
    elif kind=='memory':get(db,c,ident,ai=True)
    elif kind=='cro_scan':
        from altamira.seo import cro_intelligence as cro
        evidence=cro.get(db,c,ident)
        if evidence['status']!='COMPLETE':raise e.Problem('Análisis integrado parcial; no usar como evidencia numérica.')
    elif kind=='seo_scan':
        from altamira.seo import seo_monitor
        evidence=seo_monitor.get(db,c,ident)
        if evidence['status']!='COMPLETE':raise e.Problem('Análisis SEO parcial; no usar como evidencia numérica.')
    elif kind=='business_comparison':
        from altamira.business import business
        evidence=business.get(db,c,ident)
        if evidence['status']!='COMPLETE' or evidence.get('stale'):raise e.Problem('Conciliación incompleta o revisada; actualízala antes de usarla como evidencia numérica.')
    elif kind in ('learning_scan','learning_change'):
        from altamira.evidence import learning
        evidence=learning.get(db,c,'scans' if kind=='learning_scan' else 'changes',ident)
        if kind=='learning_scan' and evidence['status']!='COMPLETE':raise e.Problem('El análisis de oportunidades no está completo.')
        if kind=='learning_change' and (not evidence['evaluation'] or evidence['evaluation']['status']!='OBSERVED'):raise e.Problem('El seguimiento no tiene una comparación observada suficiente.')
    else:
        with closing(db()) as d:
            if not _exists(d,'review_runs') or not d.execute('SELECT 1 FROM review_runs WHERE id=? AND client=? AND customer=?',(ident,*scope(c))).fetchone():raise e.Problem('Revisión no encontrada en esta cuenta.')
    return {'kind':kind,'id':ident}

def prepare(db,c,body,*,origin=None,assistant=False,engine_observation=False):
    allowed={'category','title','statement','metric','baseline','target','observed','period_start','period_end','review_on','evidence','parent','reviewed'}
    if not isinstance(body,dict) or set(body)-allowed:raise e.Problem('Campos de memoria no autorizados.')
    if not assistant and not engine_observation and body.get('reviewed') is not True:raise e.Problem('Confirma que no incluye datos personales, clínicos ni secretos.')
    category=body.get('category');metric=body.get('metric') or None
    if engine_observation and (assistant or category!='learning' or not isinstance(origin,dict) or set(origin)!={'learning_change_id'}):raise e.Problem('Origen de aprendizaje no autorizado.')
    if category not in CATEGORIES or (metric and metric not in METRICS):raise e.Problem('Categoría o métrica no válida.')
    title=_text(body.get('title'),120,'Título');statement=_text(body.get('statement'),1600,'Descripción')
    baseline,target,observed=(_number(body.get(k),metric) for k in ('baseline','target','observed'))
    if not metric and any(v is not None for v in (baseline,target,observed)):raise e.Problem('Selecciona una métrica para los valores numéricos.')
    start,end,review=(_date(body.get(k)) for k in ('period_start','period_end','review_on'))
    if bool(start)!=bool(end) or (start and end and start>end):raise e.Problem('Periodo de medición inválido.')
    refs=body.get('evidence',[])
    if not isinstance(refs,list) or len(refs)>5:raise e.Problem('Máximo de cinco referencias verificables.')
    if observed is not None and (not start or not refs):raise e.Problem('Un valor observado requiere periodo y al menos una referencia guardada; no certifica el dato.')
    # Validate ownership before recording, no Internet call or user-supplied path.
    refs=list({(r['kind'],r['id']):r for r in (_reference(db,c,x,assistant) for x in refs)}.values())
    prior=body.get('parent') or None
    source='engine' if engine_observation else 'assistant' if assistant else 'operator'
    # Provenance set by the server, not by model arguments.
    from altamira.evidence.context_service import sanitize
    origin=sanitize(origin or {}) if assistant or engine_observation else {}
    stamp=now();ident=uuid.uuid4().hex;account=scope(c)
    with closing(db()) as d,d:
        d.execute(SCHEMA)
        d.execute('BEGIN IMMEDIATE')
        if engine_observation:
            existing=d.execute("SELECT * FROM strategic_memory WHERE client=? AND customer=? AND source='engine' AND origin=?",(*account,json.dumps(origin,ensure_ascii=False))).fetchone()
            if existing:return _present(existing)
        if d.execute('SELECT COUNT(*) FROM strategic_memory WHERE client=? AND customer=?',account).fetchone()[0]>=MAX_RECORDS:raise e.Problem('Máximo de 200 versiones por cuenta; exporta y revisa la memoria.')
        if prior:
            parent=_find(d,c,prior)
            if parent['status']!='CONFIRMED' or parent['category']!=category:raise e.Problem('Solo se revisa una versión confirmada de la misma categoría.')
            family=parent['family']
        else:family=ident
        version=d.execute('SELECT COALESCE(MAX(version),0)+1 FROM strategic_memory WHERE client=? AND customer=? AND family=?',(*account,family)).fetchone()[0]
        d.execute('INSERT INTO strategic_memory VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                  (ident,*account,family,version,prior,category,title,statement,metric,baseline,target,observed,start,end,review,json.dumps(refs),'DRAFT',source,json.dumps(origin,ensure_ascii=False),stamp,stamp))
        return _present(_find(d,c,ident))

def transition(db,c,ident,action,confirm,reviewed=False):
    if action not in ('confirm','archive','reject'):raise e.Problem('Transición inválida.')
    expected={'confirm':'CONFIRMAR ','archive':'ARCHIVAR ','reject':'RECHAZAR '}[action]+str(ident)
    if confirm!=expected or reviewed is not True:raise e.Problem('Confirma la versión exacta y la revisión manual.')
    with closing(db()) as d,d:
        d.execute('BEGIN IMMEDIATE')
        row=_find(d,c,ident);stamp=now()
        if action=='confirm':
            if row['status']!='DRAFT':raise e.Problem('Solo se confirma un borrador.')
            if row['parent']:
                parent=_find(d,c,row['parent'])
                if parent['status']!='CONFIRMED':raise e.Problem('La versión anterior cambió; prepara una revisión nueva.')
                d.execute("UPDATE strategic_memory SET status='SUPERSEDED',updated=? WHERE id=?",(stamp,parent['id']))
            elif d.execute("SELECT 1 FROM strategic_memory WHERE client=? AND customer=? AND family=? AND status='CONFIRMED'",(*scope(c),row['family'])).fetchone():raise e.Problem('Ya existe una versión confirmada.')
            state='CONFIRMED'
        elif action=='archive' and row['status']=='CONFIRMED':state='ARCHIVED'
        elif action=='reject' and row['status']=='DRAFT':state='REJECTED'
        else:raise e.Problem('El estado actual no admite esa transición.')
        d.execute('UPDATE strategic_memory SET status=?,updated=? WHERE id=?',(state,stamp,ident))
        return _present(_find(d,c,ident))

def brief(db,c):
    current=list_items(db,c,status='CONFIRMED',ai=True)
    # Stable priority for current goals/decisions, then experiments and learnings.
    order={k:i for i,k in enumerate(('goal','decision','experiment','hypothesis','learning'))}
    ranked=sorted(current,key=lambda x:order[x['category']])
    items=[]
    for r in ranked[:6]:
        item={k:r[k] for k in ('id','category','title','version','status','metric','baseline','target','observed','period_start','period_end','review_on','created')}
        item['statement']=r['statement'][:480];items.append(item)
    return {'confirmed_count':len(current),'items':items,'truncated':len(current)>len(items),
            'note':'Memoria estratégica confirmada por el operador, no autorización ni verificación automática de resultados.'}

def export(db,c):
    return {'format':'altamira-strategic-memory','version':1,'client':c['id'],'customer':scope(c)[1],
            'exported':now(),'items':list_items(db,c),'note':'Copia portable de consulta; conserva SQLite para restaurar relaciones e historial.'}
