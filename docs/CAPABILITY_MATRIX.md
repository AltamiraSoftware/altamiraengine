# Matriz de capacidades

Revisada el 27 de diciembre de 2026 sobre `98c1b28` más la rama
`feat/contrato-y-archivo-maestro`.

## Estados

| Estado | Significa |
|---|---|
| `implemented` | El código existe. No dice nada sobre su prueba. |
| `synthetic_tested` | Hay pruebas automáticas con respuestas simuladas. |
| `live_read_verified` | Consta una lectura real, con cliente y fecha. |
| `live_write_verified` | Consta una escritura real comprobada después. |
| `blocked` | No puede avanzar sin una decisión, un acceso o una herramienta. |
| `planned` | La especificación lo pide y no existe, o existe a medias. |

`live_read_verified` vale solo para el cliente, la fecha y la cobertura
anotados. Un estado `synthetic_tested` nunca autoriza a operar.

## Por cliente y fuente

Los estados reales salen de lo escrito en el repositorio. Esta revisión no tuvo
acceso a ninguna cuenta y no ha repetido esas lecturas.

| Fuente | Daniela | Borja | Diana |
|---|---|---|---|
| Google Ads, lectura | `live_read_verified` parcial, documentada el 26-12-2026: la revisión Search respondió, con cero filas diarias en ambas ventanas | `synthetic_tested` | `synthetic_tested` |
| Google Ads, escritura Search | `synthetic_tested` | `synthetic_tested` | `synthetic_tested` |
| Conversiones de Ads, escritura | `synthetic_tested` | `synthetic_tested` | `synthetic_tested` |
| Tag Manager, lectura | `live_read_verified`, documentada el 27-12-2026: contenedor publicado y activadores | `synthetic_tested` | `synthetic_tested` |
| Tag Manager, espacio de prueba, versión y publicación | `synthetic_tested` | `synthetic_tested` | `synthetic_tested` |
| Alta de medición GTM, GA4 y Ads, lectura | `live_read_verified`, documentada el 27-12-2026: 5 pasos verificados y 1 manual (Preview) | `synthetic_tested` | `synthetic_tested` |
| GA4 Admin, escritura | `synthetic_tested` | `synthetic_tested` | `synthetic_tested` |
| Search Console, lectura | `synthetic_tested` | `synthetic_tested` | `synthetic_tested` |
| Keyword Planner | `synthetic_tested` | `synthetic_tested` | `synthetic_tested` |
| Resultados comerciales | `blocked`: falta conectar el origen real | `blocked`: ídem | `blocked`: ídem |
| Techo mensual en la configuración inicial | 120 EUR | `blocked`: sin definir | `blocked`: sin definir |

No hay ninguna capacidad en `live_write_verified`.

## Por requisito

| Requisito | Estado | Dónde | Qué falta |
|---|---|---|---|
| F01 Clientes y activos | `synthetic_tested` | `core/engine.py`, `config/clients.json` | Estados de conexión de la especificación; varias cuentas por marca (`planned`) |
| F02 Salud de conexiones | `synthetic_tested` parcial | `ops/preflight.py`, `core/api_runtime.py` | `CapabilityStatus` con último éxito y permiso comprobado (`planned`) |
| F03 Biblioteca de investigación | `synthetic_tested` | `evidence/research_archive.py`, `static/research.js` | PDF en Windows: se guarda el original sin leer su texto |
| F04 Auditoría de Ads | `synthetic_tested` | `ads/`, `evidence/evidence_flow.py` | Contrato común de hallazgos (`planned`) |
| F04 Cambios en Search | `synthetic_tested` | `ads/optimization.py`, `ads/*_actions.py` | Piloto real |
| F04 Diseño de campañas Search | `synthetic_tested`. El operador documentó en su piloto el diseño y un `validateOnly` correcto con exenciones, con la versión anterior | `ads/campaign_builder.py`, `ads/sem_candidates.py`, `evidence/campaign_brief.py` | Repetirlo con esta versión |
| F04 Objetivo de conversión de la campaña | `synthetic_tested` | `measurement/conversion_contract.py` | Lectura real; certificar las acciones de solicitud |
| F04 Comprobación tras crear y elegibilidad | `synthetic_tested` | `ads/campaign_verification.py` | Primera creación real en pausa |
| F04 PMax, Display y vídeo | Lectura de inventario `implemented` | `ads/inventory_audit.py` | Edición fuera de alcance |
| F05 GA4 | `synthetic_tested` | `measurement/` | Piloto fuera de Daniela |
| F06 GTM | `synthetic_tested` | `measurement/measurement_workspace.py` | Preview y Tag Assistant son manuales |
| F07 Search Console y SEO | `synthetic_tested` | `seo/` | Lectura real |
| F08 Landings y CRO | `synthetic_tested` | `seo/cro_intelligence.py` | Lectura real |
| F09 Auditoría integrada | `synthetic_tested` parcial | `evidence/integrated_audit.py`, `evidence/evidence_flow.py` | Cobertura obligatoria de todas las fuentes (`planned`, P2) |
| F10 Propuestas | `synthetic_tested` | `ads/proposal_service.py`, `ads/draft_store.py`, `ads/draft_match.py` | Envoltura común (`planned`, P3) |
| F11 Ejecución y verificación | `synthetic_tested` | `web/app.py`, `core/runtime_control.py` | `PolicyEngine` único (`planned`, P3); piloto real |
| F12 Seguimiento y aprendizaje | `synthetic_tested` | `evidence/learning.py`, `ops/scheduler.py` | Resultados comerciales reales |

## Hallazgos H-01 a H-08

| Hallazgo | Situación |
|---|---|
| H-01 Identidad SEM/CRO | Abierto. `ai/assistant.py` sigue presentándose como responsable SEM y CRO. P2. |
| H-02 Auditoría no garantizada | Resuelto en parte. El motor decide las lecturas de lanzamiento, edición, auditoría de Ads y seguimiento. «Audita toda la captación» aún no activa ese plan. P2. |
| H-03 Sin contrato de cobertura | Resuelto en parte. Cada lectura planificada lleva estado, periodo y filas; no usa todavía la lista cerrada de la especificación. P2. |
| H-04 JSON maestro parcial | Resuelto en esta rama. |
| H-05 Varios modelos de propuesta | Abierto. P3. |
| H-06 Documentación mezclada | Resuelto en esta rama. |
| H-07 Sintético no es real | Recogido en esta matriz. Cada piloto debe añadir su fila con fecha. |
| H-08 Local, no SaaS | Se mantiene. Fuera de alcance. |

## Cómo se actualiza

Quien complete un piloto anota cliente, fuente, fecha, cobertura y qué se
comprobó. Un fallo en CI no baja un estado real, y un CI verde no lo sube.


## Rama de infraestructura de medición (no integrada)

Consultar [MEASUREMENT_INFRASTRUCTURE.md](MEASUREMENT_INFRASTRUCTURE.md) para el estado y alcance del P0. Plan maestro persistente, aprovisionamiento GTM en sandbox, cruce GSC–GA4, recorrido de eventos y administración GA4 acotada. Las pruebas son sintéticas hasta completar el piloto autorizado; no equivalen a publicación, recepción real o conversión comercial.
