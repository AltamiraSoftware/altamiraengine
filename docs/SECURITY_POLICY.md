# Política de seguridad

Resume lo que ya aplica el código y dónde se comprueba. Las reglas vienen de las
secciones 2, 8 y 11 de [PRODUCT_SPEC](PRODUCT_SPEC.md). Un cambio que haga fallar
una de estas pruebas está mal; no se adapta la prueba.

| Invariante | Dónde se impone | Prueba |
|---|---|---|
| No se elimina nada remoto: ni `remove`, ni `REMOVED`, ni `DELETE`, ni archivar | `core/runtime_control.py`, antes de la red | `tests/contract/test_invariants.py` |
| Subir presupuesto exige consentimiento sobre el diff vigente | `ads/optimization.py`, `web/app.py` | `tests/contract/test_invariants.py`, `tests/ads/test_optimization.py` |
| Un diff que cambia invalida la aprobación | `ads/optimization.py` | `tests/contract/test_invariants.py`, `tests/integration/test_sprint.py` |
| Una escritura incierta no se reenvía | `core/engine.py` | `tests/contract/test_invariants.py` |
| Ninguna escritura sale sin una operación autorizada | `core/runtime_control.py` | `tests/core/test_transport_guard.py` |
| El modelo no puede ejecutar, aprobar, publicar ni compartir | `ai/assistant.py` | `tests/contract/test_invariants.py` |
| Toda herramienta declara grupo y nivel de confianza | `ai/tool_router.py`, `evidence/evidence_policy.py` | `tests/contract/test_invariants.py` |
| Leer texto externo impide la ejecución automática del turno | `evidence/evidence_policy.py` | `tests/evidence/test_research_archive.py` |
| Cada cliente y cuenta ve solo lo suyo | Consultas por cliente, cuenta y dominio | `tests/evidence/test_context_service.py`, `tests/evidence/test_research_archive.py` |
| La parada de emergencia revoca delegaciones y bloquea envíos | `core/runtime_control.py` | `tests/core/test_runtime_control.py` |
| Restaurar deja escrituras y delegaciones apagadas | `ops/backup.py`, `ops/config_backup.py` | `tests/ops/test_config_backup.py`, `tests/contract/test_invariants.py` |
| Nada se comparte con la IA por importarlo | `evidence/research_archive.py`, `evidence/client_documents.py` | `tests/evidence/test_research_archive.py` |

## Interruptores de escritura

`ALLOW_ADS_WRITE`, `ALLOW_ADS_CONVERSION_WRITE`, `ALLOW_MEASUREMENT_WRITE`,
`ALLOW_GTM_WORKSPACE_WRITE`, `ALLOW_GTM_CREATE_VERSION` y `ALLOW_GTM_PUBLISH`.
Todos nacen en `false`. Encender uno no autoriza ningún cambio: además hace falta
la aprobación o la delegación correspondiente.

Uno nuevo debe añadirse a `WRITE_FLAGS` en `core/runtime_control.py`; si no, falla
la prueba de contrato.

## Alcance

Un operador, en su equipo, con el servidor en loopback. No es una aplicación
multiusuario ni debe exponerse a Internet.

## Exenciones de política

Google rechaza una operación y devuelve una clave por infracción. Reenviar la misma
operación con esas claves **es** la solicitud de exención
([keywords](https://developers.google.com/google-ads/api/docs/policy-exemption/keywords),
[anuncios](https://developers.google.com/google-ads/api/docs/policy-exemption/ads)).

- Las claves viven solo en la base local, en tablas que no admiten cambios ni borrado.
  No llegan al modelo, al navegador, a los mensajes ni a la auditoría.
- Una infracción sin exención posible, sin operación identificada o en una negativa de
  campaña impide toda la solicitud: hay que cambiar el texto.
- **Preparar** exige tres declaraciones y un motivo. **Autorizar** exige la frase
  exacta y la huella; vale para una revisión y 24 horas. Ninguno de los dos envía nada.
- El transporte rechaza cualquier petición con claves sin esa autorización, también con
  `validateOnly`: la documentación no aclara si una validación con claves ya cuenta.
- Aplicar después la campaña pide su propia confirmación. Un envío sin respuesta queda
  `UNCERTAIN` y no reutiliza la autorización.
- Una exención aceptada guarda el recurso, pero no garantiza que se publique.
- Restaurar una copia cancela las autorizaciones vivas.
