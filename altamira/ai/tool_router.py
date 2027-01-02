"""Small deterministic tool packs, expandable through native tool calls.

Routing selects schemas, never grants write authority or runs a remote call.
Unclear/compound requests retain the full catalogue. Group expansion can only
expose tools already available under the caller's existing capability checks.
"""
import re,unicodedata

CORE=frozenset({'get_client_context','check_connections'})
GROUPS={
    'ads':frozenset({'read_ads','read_detail','diagnose_account','sem_quality','sem_monitor','review_ads_optimization','creative_audit','lookup_geo','campaign_settings_audit','list_saved_diagnoses','get_diagnosis'}),
    'campaigns':frozenset({'prepare_campaign','propose_changes','validate_draft','list_proposals','get_proposal','get_execution_result','list_delegations'}),
    'measurement':frozenset({'list_measurement_plans','get_measurement_plan','read_organic_measurement','measurement_audit','read_ga4','read_ga4_admin','read_gtm','gtm_versions','gtm_workspaces','prepare_measurement','list_measurement_changes','measurement_ga4_audit','read_ads_conversions','prepare_gtm_workspace'}),
    'seo':frozenset({'read_gsc','inspect_index','seo_advanced','capture_seo_scan','list_seo_scans','get_seo_scan'}),
    'landing':frozenset({'browse_landing','check_landing','audit_landing','capture_cro_scan','list_cro_scans','get_cro_scan'}),
    'research':frozenset({'read_research','search_research','list_research_archive','search_research_archive','get_research_section','compare_research_ads','keyword_planner'}),
    'memory':frozenset({'list_client_documents','get_client_document','list_strategic_memory','get_strategic_memory',
    'check_landing','browse_landing','compare_research_ads','campaign_settings_audit','review_ads_optimization','measurement_audit',
    'prepare_strategic_memory','prepare_measurement','prepare_gtm_workspace','prepare_experiment'}),
    'learning':frozenset({'list_learning_evidence','get_learning_evidence','list_experiments','get_experiment','prepare_experiment','list_official_knowledge','get_official_knowledge','list_review_runs'}),
    'business':frozenset({'list_business_days','list_business_comparisons','get_business_comparison'}),
}
PATTERNS={
    'ads':r'\b(?:ads|sem|search ads|recomendacion\w*|historial de cambios|campan\w*|anunci\w*|rsa|creatividad\w*|ubicacion\w*|geografia|segmentacion|horario\w*|dispositivo\w*|socios de busqueda|extension\w*|sitelink\w*|callout\w*|fragmento\w* estructurado\w*|puja\w*|cpc|cpa|ctr|cvr|presupuesto\w*|negativa\w*|concordancia\w*|diagnostico\w*|grupo\w* de anuncios|quality score|palabras? clave|keywords?|terminos? de busqueda|busquedas reales)\b',
    'campaigns':r'\b(?:borrador\w*|propuesta\w*|delegacion\w*|delegar|aprobacion\w*|aprobar|validar|validacion\w*|ejecucion\w*|ejecuta\w*|diff|configura(?:r|me)?|optimiza(?:r|me)?|propon(?:er|me)?|propone(?:r|me)?|prepara(?:r|me)?|crea(?:r|me)?|pausa(?:r|me)?|activa(?:r|me)?|modifica(?:r|me)?|cambia(?:r|me)?|ajusta(?:r|me)?|plan)\b',
    'measurement':r'\b(?:medicion|analytics|ga4|gtm|tag manager|conversion\w*|eventos? clave|eventos? de exito|etiqueta\w*|consent mode|atribucion|tracking|form_submit|debugview|medicion mejorada|retencion|google signals|dimension\w* personalizada\w*|workspace de prueba)\b',
    'seo':r'\b(?:seo|gsc|search console|organico\w*|canibaliza\w*|indexa\w*|indexad\w*|posicion\w*|sitemap|canonical)\b',
    'landing':r'\b(?:cro|landing\w*|paginas? de destino|cta|html|navega\w*|web|captacion por servicio|captacion integrada)\b',
    'research':r'\b(?:investiga\w*|oportunidades (?:seo|sem|de busqueda)|json maestro|maestro de|competidor\w*|competencia organica|serps?|fases? de(?:l| la) (?:estudio|investigacion)|estudio\w*|csv|semrush|ahrefs|keyword planner|planificador|ideas de palabras clave|volumen de busqueda)\b',
    'memory':r'\b(?:memoria|recuerda\w*|recordar|briefing|documento\w*|adjunto\w*|decision\w*|hipotesis)\b',
    'learning':r'\b(?:experimento\w*|aprendizaje\w*|prueba a/b|test a/b|seguimiento|revision\w* programada\w*|documentacion oficial|fuentes oficiales)\b',
    'business':r'\b(?:cohorte\w*|resultados comerciales|solicitudes confirmadas|leads? cualificados?|citas reales|clientes nuevos|embudo\w*)\b',
}
# The large action schema is only useful for explicit Ads requests or ambiguity.
ADS_ACTION=r'\b(?:propon(?:er|me)?|propone(?:r|me)?|prepara(?:r|me)?|crea(?:r|me)?|pausa(?:r|me)?|activa(?:r|me)?|modifica(?:r|me)?|cambia(?:r|me)?|ajusta(?:r|me)?|optimiza(?:r|me)?|configura(?:r|me)?|mejora(?:r|me)?|plan|sub(?:e|ir|eme)|baja(?:r|me)?|aumenta(?:r|me)?|incrementa(?:r)?|reduc(?:e|ir)|recorta(?:r)?|anad(?:e|ir|eme)|agrega(?:r|me)?|exclu(?:ye|ir)|bloquea(?:r)?|quita(?:r)?|habilita(?:r)?|reactiva(?:r)?|desactiva(?:r)?|deten(?:er)?|lanza(?:r)?|pon(?:er|me)?|sustitu(?:ye|ir)|reemplaza(?:r)?|corrige|corregir|aplica(?:r)?|gestiona(?:r)?)\b'
LAUNCH=r'\b(?:lanza(?:r|me|mos)?|lanzamientos?|planifica(?:r|me|cion)?|disena(?:r|me)?\s+(?:una?\s+|la\s+|mi\s+)?(?:nueva\s+)?campana)\b'
BROAD=r'\b(?:auditoria integral|revision integral|analisis integral|todo el sistema|todas las fuentes|todas las herramientas|auditoria completa|diagnostico completo)\b'

def normalize(text):
    return unicodedata.normalize('NFKD',text.lower()).encode('ascii','ignore').decode()

# Composite readers (including saved diagnoses) may read conversions internally.
# Allowlist fixed projections instead of trying to redact their results afterwards.
SAFE_KINDS={'read_ads':{'inventory','account','geo','campaigns','keywords'},
            'read_detail':{'campaign_config','groups','keyword_config','keywords','negatives','shared_negatives','ads','rsa_config','locations','assets','recommendations','ad_policy','asset_policy'}}
_MEAS=r'(?:medicion|conversion(?:es)?|ga4|gtm|analytics|tracking|atribucion|objetivos de conversion)'
_NEG=r'(?:sin|no(?: quiero que)?|exclu\w*|excepto|omite|omitiendo|evita|prescinde de|deja fuera)'
_EXCLUDE=re.compile(r'\b'+_NEG+r'\s+(?:(?:consult\w*|le[ae]\w*|mir\w*|revis\w*|analiz\w*|audita\w*|inclu\w*|us\w*|toc\w*|comprob\w*|verifi\w*|datos|la|las|los|de|ni|en)\s+){0,7}'+_MEAS+r'\b')
_STATUS=r'\b(?:estado (?:real |actual )?(?:de |del )?(?:(?:las?|mis?|estas?|todas las?) )?(?:campanas?|cuenta|ads)|como (?:estan|van) (?:mis |las )?campanas|inventario (?:actual |real )?de (?:mis |las )?campanas)\b'

def excludes_measurement(text):return bool(_EXCLUDE.search(normalize(text)))

def status_context(text):
    n=normalize(text)
    return bool(re.search(_STATUS,n) and not re.search(PATTERNS['campaigns']+'|'+PATTERNS['measurement'],n)) or excludes_measurement(text)

def route(text,mode='focused'):
    norm=normalize(text)
    if excludes_measurement(text):return {'ads'},'focused'
    if mode=='full' or re.search(BROAD,norm):return set(GROUPS),'full'
    hits={g for g,pattern in PATTERNS.items() if re.search(pattern,norm)}
    # Generic verbs like "prepara" or "configuración" don't alone indicate Ads
    # if the operator actually requests a measurement, memory or SEO task.
    named_campaigns=bool(re.search(r'\b(?:borrador\w*|propuesta\w*|delegacion\w*|ejecucion\w*|diff|aprobacion\w*)\b',norm))
    specialized=hits-{'campaigns'}
    if 'campaigns' in hits and specialized and 'ads' not in hits and not named_campaigns:
        hits.discard('campaigns')
    if 'ads' in hits and re.search(ADS_ACTION,norm):hits.add('campaigns')
    # A launch crosses the study and the operator documents with live Ads, even
    # when the request names none of them.
    if re.search(LAUNCH,norm):hits|={'ads','campaigns','research','memory'}
    # A proposal workflow needs live inventory, even if the request says only
    # "revisa el borrador". Ambiguous follow-ups get the full catalogue.
    if 'campaigns' in hits:hits.add('ads')
    if not hits:return set(GROUPS),'ambiguous'
    return hits,'focused'

# Broad reads the engine already did before a launch or an edit reaches the model.
READ=frozenset({'get_client_context','read_ads','diagnose_account','sem_quality','sem_monitor','list_saved_diagnoses','list_client_documents','list_research_archive','read_research','list_delegations'})
# Once a proposal is due, only what completes or checks it.
PROPOSE=GROUPS['campaigns']|{'read_detail','lookup_geo','creative_audit','keyword_planner','search_research','search_research_archive','get_research_section','get_client_document','get_strategic_memory','prepare_strategic_memory'}

def collected(groups,mode):
    """Tools of the initial groups that this phase does not need."""
    return names(groups)-PROPOSE if mode=='save' else READ

def names(groups):
    return CORE.union(*(GROUPS[g] for g in groups))

class Router:
    def __init__(self,text,available,mode='focused'):
        self.catalog={t['function']['name']:t for t in available}
        self.restricted=excludes_measurement(text)
        if self.restricted:
            import copy
            self.catalog={k:copy.deepcopy(t) for k,t in self.catalog.items() if k in SAFE_KINDS}
            for k,t in self.catalog.items():
                kind=t['function']['parameters']['properties']['kind']
                kind['enum']=[v for v in kind['enum'] if v in SAFE_KINDS[k]]
        self.active,self.mode=route(text,mode)
        # New tools must be explicitly classified before rollout; never make
        # an unknown schema available to the model through discovery.
        unclassified=set(self.catalog)-names(GROUPS)
        if unclassified:raise ValueError('Herramienta sin grupo: '+', '.join(sorted(unclassified)))

    def hidden(self,eligible):
        eligible=eligible & set(self.catalog)
        current=names(self.active)
        return [g for g,tools in GROUPS.items() if g not in self.active and (tools & eligible)-current]

    def offer(self,eligible=None,*,can_expand=True):
        if eligible is None:eligible=set(self.catalog)
        current=names(self.active)
        offered=[t for k,t in self.catalog.items() if k in eligible and k in current]
        hidden=self.hidden(eligible) if can_expand else []
        if hidden:
            from altamira.core.engine import tool
            descriptions={'ads':'Google Ads e inventario','campaigns':'borradores Ads y validación','measurement':'GA4/GTM/conversiones','seo':'Search Console e indexación','landing':'CRO y análisis web','research':'estudios archivados, CSV y Keyword Planner','memory':'documentos y memoria','learning':'experimentos y aprendizaje','business':'cohortes y resultados comerciales'}
            offered.append(tool('expand_tools','Solicita grupos adicionales si falta evidencia para responder. No consulta Google ni concede permisos. Disponibles: '+', '.join(g+' ('+descriptions[g]+')' for g in hidden)+'. Los nuevos esquemas llegan en la próxima ronda.',
                                {'groups':{'type':'array','items':{'type':'string','enum':hidden},'minItems':1,'maxItems':3,'uniqueItems':True}},['groups']))
        return offered,hidden

    def expand(self,args,hidden,eligible):
        groups=args.get('groups') if isinstance(args,dict) and set(args)=={'groups'} else None
        if not isinstance(groups,list) or not 1<=len(groups)<=3 or any(not isinstance(g,str) or (g not in hidden or g in self.active) for g in groups) or len(set(groups))!=len(groups):
            from altamira.core.engine import Problem
            raise Problem('Selecciona de uno a tres grupos adicionales ofrecidos, sin repetir.')
        self.active.update(groups)
        return {'groups':groups,'tools_next_round':sorted(names(groups)&eligible&set(self.catalog)),
                'note':'Nuevas herramientas en la siguiente ronda; aún no se ha consultado ninguna fuente ni creado propuesta.'}

def history_window(messages,max_chars=48000):
    """Send complete recent messages, never partial JSON or truncated latest prompt.

    Stored history is unchanged. The caller still applies evidence provenance
    to the full retained history, conservatively including omitted older turns.
    """
    used=0;selected=[]
    for msg in reversed(messages):
        size=len(msg['content'])
        if selected and used+size>max_chars:break
        selected.append(msg);used+=size
    selected.reverse()
    if len(selected)<len(messages) and selected and selected[0]['role']=='assistant':selected.pop(0)
    return selected,len(messages)-len(selected)

def pack_memory(memory,groups):
    # Core client/measurement/limits, confirmed strategic facts and record
    # references remain available for independent retrieval across providers.
    optional={'cro_monitor':'landing','seo_monitor':'seo','commercial_results':'business',
              'learning':'learning','experiments':'learning','official_knowledge':'learning',
              'documents':'memory','research':'research'}
    if set(groups)==set(GROUPS):return memory
    out={k:v for k,v in memory.items() if k not in optional or optional[k] in groups}
    omitted=sorted(set(memory)-set(out))
    if omitted:out['context_sections_not_preloaded']=omitted
    return out
