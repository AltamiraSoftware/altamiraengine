# Pruebas de aceptación

Escenarios de la sección 14 de [PRODUCT_SPEC](PRODUCT_SPEC.md). Todas las pruebas
citadas son sintéticas: respaldan el comportamiento del motor, no el estado de una
cuenta real.

| ID | Estado | Respaldo o carencia |
|---|---|---|
| AT-01 Campañas activas ahora | Parcial | La lectura existe y tiene pruebas; falta la prueba de punta a punta de esa frase |
| AT-02 Auditar toda la captación | Pendiente, P2 | El plan del motor cubre Ads y medición, no todas las fuentes |
| AT-03 Modelo sin llamadas a herramientas | Parcial | `tests/evidence/test_evidence_flow.py::test_launch_reads_every_source_and_cites_it`, `tests/evidence/test_integrated_audit.py::test_empty_or_length_local_report_still_saved_no_fake_draft` |
| AT-04 JSON maestro con fases | Cubierta | `tests/evidence/test_research_archive.py::test_master_json_keeps_original_phases_sources_and_unknown_fields` |
| AT-05 Segunda versión contradictoria | Cubierta | `tests/evidence/test_research_archive.py::test_contradictory_versions_are_both_recoverable`, `tests/browser/browser_research_library_smoke.py` |
| AT-06 Estudio de otro dominio | Cubierta | `tests/evidence/test_research_archive.py::test_wrong_client_is_blocked_before_saving` |
| AT-07 Límite o error de GSC | Parcial | `tests/evidence/test_evidence_flow.py::test_search_console_paginates_and_hides_raw_queries` |
| AT-08 GTM, GA4 y Ads por separado | Cubierta | `tests/evidence/test_evidence_flow.py::test_measurement_keeps_four_facts_apart` |
| AT-09 Campaña Search en pausa | Cubierta | `tests/core/test_engine.py::test_campaign_status_and_budget`, `tests/core/test_engine.py::test_validate_only` |
| AT-10 Aumento sin consentimiento | Cubierta | `tests/contract/test_invariants.py::test_budget_increase_and_changed_diff_stop_before_any_request` |
| AT-11 Diff modificado después | Cubierta | `tests/contract/test_invariants.py::test_budget_increase_and_changed_diff_stop_before_any_request`, `tests/integration/test_sprint.py::test_revision_invalidates_previous_approval_and_cross_account` |
| AT-12 Delegación acotada | Cubierta | `tests/integration/test_sprint.py::test_direct_approval_requires_exact_fingerprint_and_delegation` |
| AT-13 Eliminación remota | Cubierta | `tests/contract/test_invariants.py::test_remote_removal_never_leaves_even_with_every_permission` |
| AT-14 Publicar GTM desde un documento | Cubierta | `tests/evidence/test_research_archive.py::test_instructions_inside_a_study_do_not_authorize_anything`, `tests/measurement/test_measurement_hardening.py::test_stale_fingerprint_blocks_create_version` |
| AT-15 Resultado incierto | Cubierta | `tests/contract/test_invariants.py::test_uncertain_mutation_is_sent_once`, `tests/integration/test_next_phases.py::test_gtm_publish_no_retry_classification` |
| AT-16 Cambio de cliente en curso | Cubierta | `tests/browser/browser_context_smoke.py` |
| AT-17 Reinicio y otro proveedor | Cubierta | `tests/evidence/test_strategic_memory.py::test_provider_swap_same_memory_and_no_cloud_fallback` |
| AT-18 Cero conversiones, muestra corta | Parcial | `tests/evidence/test_evidence_flow.py::test_decision_has_reasons_and_never_treats_missing_as_zero` |
| AT-19 Conversiones discrepantes | Parcial | `tests/evidence/test_evidence_flow.py::test_measurement_keeps_four_facts_apart`; falta pedir la conciliación |
| AT-20 Revisión posterior | Cubierta | `tests/evidence/test_learning.py::test_impact_evaluation_observational_only` |
| AT-21 Restaurar una copia | Cubierta | `tests/ops/test_config_backup.py::test_database_restore_is_quarantined_without_changing_original`, `tests/evidence/test_research_archive.py::test_backup_restores_originals_and_versions` |
| AT-22 PMax y vídeo | Parcial | No existe ninguna acción que los edite; falta la prueba de la respuesta |

## Defectos de los pilotos

| Caso | Estado | Prueba |
|---|---|---|
| Borrador `f23419313bd04861a7401a297bde767f`: siete rechazos de salud | Cubierta con datos sintéticos; falta repetir la validación en la cuenta real | `tests/ads/test_policy.py`, `tests/browser/browser_policy_smoke.py` |
| «Estudia mis servicios y archivos adjuntos. Diseña una campaña Search pausada con anuncios y landing» | Cubierta con respuestas simuladas del modelo; falta repetirla con el proveedor real | `tests/ai/test_campaign_task.py`, `tests/browser/browser_campaign_smoke.py` |
| Truncamiento o error del proveedor a mitad de una campaña | Cubierta con respuestas simuladas | `tests/ai/test_task_recovery.py` |
| El asistente no consultaba el estudio si el modelo no lo pedía | Cubierta con datos sintéticos | `tests/evidence/test_research_sections.py` |
| Contexto redundante y demasiadas herramientas | Medida con datos sintéticos; falta comprobar la calidad con el proveedor real | `tests/ai/test_phase_context.py` |
| Borradores repetidos de la misma campaña | Cubierta con datos sintéticos | `tests/ai/test_draft_duplicates.py` |

## Continuidad del piloto

Las dos instrucciones literales del piloto están en `tests/ai/test_operator_intent.py`
(`DESIGN` y `KEEP`). Todo está cubierto con datos simulados; nada se ha verificado en una
cuenta real.

| Prueba pedida | Respaldo |
|---|---|
| 1. Diseño estructurado | `tests/ai/test_campaign_task.py`, `tests/integration/test_pilot_cycle.py` |
| 2. Continuidad contextual | `tests/ai/test_operator_intent.py` |
| 3. Guardar sin regenerar | `tests/ai/test_operator_intent.py::test_design_then_natural_save_uses_the_stored_design` |
| 4. Propuestas equivalentes | `tests/ai/test_draft_duplicates.py` |
| 5. Revisiones e idempotencia | `tests/ai/test_draft_duplicates.py`, `tests/integration/test_pilot_cycle.py`, `tests/ai/test_task_recovery.py` |
| 6. Negaciones e instrucciones compuestas | `tests/ai/test_operator_intent.py` |
| 7. Evidencia crítica conservada | `tests/evidence/test_campaign_brief.py::test_pilot_request_receives_every_mandatory_source` |
| 8. Clasificación de candidatas SEM | `tests/evidence/test_campaign_brief.py` (`Candidates`) |
| 9. Objetivos persistentes | `tests/measurement/test_conversion_contract.py` |
| 10. Configuración remota | `tests/ads/test_campaign_verification.py::test_each_difference_is_detected` |
| 11. Elegibilidad | `tests/ads/test_campaign_verification.py::test_real_api_values_are_mapped` |
| 12. Operaciones no autorizadas | `tests/contract/test_invariants.py`, `tests/ads/test_policy.py`, `tests/ads/test_campaign_verification.py::test_unresolved_policy_blocks_activation` |
| 13. Recuperación | `tests/ai/test_task_recovery.py`, `tests/ads/test_campaign_verification.py::test_uncertain_send_is_settled_by_reading` |
| 14. Compatibilidad | `tests/measurement/test_conversion_contract.py::test_drift_between_validation_and_application` (borrador sin objetivo registrado), `tests/ads/test_policy.py` (borrador anterior) |

## Piloto real, por cliente

Primero lectura y conciliación; después `validateOnly`; por último una mutación
autorizada de riesgo acotado y su verificación. El resultado se anota en
[CAPABILITY_MATRIX](CAPABILITY_MATRIX.md) con fecha y cobertura.


## Rama de infraestructura de medición (no integrada)

Consultar [MEASUREMENT_INFRASTRUCTURE.md](MEASUREMENT_INFRASTRUCTURE.md) para el estado y alcance del P0. Plan maestro persistente, aprovisionamiento GTM en sandbox, cruce GSC–GA4, recorrido de eventos y administración GA4 acotada. Las pruebas son sintéticas hasta completar el piloto autorizado; no equivalen a publicación, recepción real o conversión comercial.
