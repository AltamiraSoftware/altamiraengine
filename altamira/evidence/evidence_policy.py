"""Conservative source classification for automated execution, not read access.

External or historical narrative may inform proposals, never authorize writes.
The backend validates the live diff independently of this classification.
Unknown tools default to review, including failures carrying remote error text.
"""
from contextlib import closing

STRUCTURED=frozenset({
    'campaign_config','get_client_context','read_ads','read_detail',
    'diagnose_account','measurement_audit','measurement','read_ga4',
    'read_ga4_admin','check_connections','sem_quality','sem_monitor',
    'list_delegations','list_official_knowledge','list_business_days','list_business_comparisons',
    'prepare_campaign','propose_changes','validate_draft','prepare_measurement',
    'measurement_ga4_audit','read_ads_conversions','prepare_gtm_workspace',
    'prepare_strategic_memory','prepare_experiment','save_integrated_diagnosis',
    'execution_result','turn_result','provider_synthesis','provider_protocol',
    'turn_error','expand_tools','provider_usage',
    # Written by the engine: IDs, counts and states, no external text.
    'evidence_discovery','evidence_stages','turn_resume',
})
REVIEW=frozenset({
    'campaign_task', # generated from documents and studies, also when resumed later
    'read_research','search_research','list_research_archive','search_research_archive','get_research_section','compare_research_ads','list_client_documents','get_client_document',
    'keyword_planner','creative_audit','review_ads_optimization','lookup_geo','campaign_settings_audit','browse_landing','audit_landing','check_landing','inspect_index',
    'seo_advanced','read_gsc','capture_seo_scan','get_seo_scan',
    'capture_cro_scan','get_cro_scan','read_gtm','gtm_versions','gtm_workspaces',
    'get_diagnosis','list_proposals','get_proposal','get_execution_result',
    'list_strategic_memory','get_strategic_memory','list_learning_evidence',
    'get_learning_evidence','get_business_comparison','list_experiments',
    'get_experiment','get_official_knowledge','evidence_gate',
    'list_measurement_plans','get_measurement_plan','read_organic_measurement','list_review_runs','list_measurement_changes','list_saved_diagnoses','list_seo_scans','list_cro_scans',
})

def review_sources(trace):
    names=set()
    for entry in trace:
        name=entry.get('tool','')
        base=name.split(':',1)[0] if isinstance(name,str) else ''
        if base not in STRUCTURED:names.add(base or 'unknown')
    return sorted(names)

def history_sources(db,c,history):
    # Only assistant messages that actually appear in the model's current
    # context. Old turns remain in the audit log but chat clear detaches them.
    ids=[m['id'] for m in history if m.get('role')=='assistant' and 'id' in m]
    if not ids:return []
    from altamira.ai import turn_store
    with closing(db()) as d:
        rows=d.execute('''SELECT r.tool,r.status FROM chat_tool_runs r
          JOIN chat_turns t ON t.id=r.turn_id AND t.client=r.client
          WHERE t.client=? AND t.customer=? AND t.assistant_message IN ('''+','.join('?'*len(ids))+')',
          (c['id'],turn_store.customer(c),*ids)).fetchall()
    return review_sources([dict(r) for r in rows])


OMITTED='[Respuesta anterior omitida: usó evidencia externa o histórica que exige revisión humana. Consulta los registros si la necesitas.]'

def isolate_history(db,c,history):
    """Conversation for a scheduled run that may execute a delegated change.

    Replace assistant answers derived from review-required sources, so their
    text never reaches the model that prepares the change. Operator messages
    stay. Sources consulted during the run itself are still classified.
    """
    return [{'role':'assistant','content':OMITTED} if m.get('role')=='assistant' and 'id' in m and history_sources(db,c,[m]) else m
            for m in history]


def model_summary(value):
    """Retain preloaded structured context without remote error prose.

    Detailed error evidence remains in local records; retrieving it explicitly
    uses the review-required tools above. Do not copy upstream message text
    into every model turn by default.
    """
    if isinstance(value,list):return [model_summary(x) for x in value]
    if not isinstance(value,dict):return value
    out={}
    for key,item in value.items():
        if key=='errors' and isinstance(item,(dict,list)):
            out[key]={'count':len(item),'detail':'Consulta el registro para los errores completos.'} if item else {}
        elif key=='error' and item:out[key]='Consulta el registro para el error completo.'
        else:out[key]=model_summary(item)
    return out
