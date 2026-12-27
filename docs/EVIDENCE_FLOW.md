# Evidencia, reanudación y borradores

Recorrido: investigación → evidencia → plan → borrador → validación. Todo lo
descrito aquí es lectura o registro local; la escritura en Google Ads sigue
detrás de la tarjeta, el diff vigente y los controles existentes.

## Lecturas que decide el motor

`altamira/evidence/evidence_flow.py` reconoce la intención y ejecuta las lecturas mínimas antes
de llamar al modelo. El modelo puede pedir más con las herramientas de siempre.

| Petición | Fuentes |
|---|---|
| Lanzar o editar Search | Campaña exacta, configuración, grupos, anuncios, keywords, negativas (campaña, grupo y listas), objetivos, rendimiento, medición, estudio, documentos habilitados y diagnósticos. Search Console si está configurado. |
| Auditoría | Ads y medición. Estudio, documentos y Search Console cuando se nombran. |
| Seguimiento | Ads y medición. No lee documentos ni estudio: ese texto obliga a revisar a mano cualquier delegación del turno. |

Cada fuente conserva estado, alcance, fecha de captura, periodo, filas,
cobertura y `pending_conclusions`. Reglas:

- La campaña se resuelve por nombre o ID exacto, o si es la única posible. Si
  hay varias, se listan y no se elige.
- Las métricas son de la campaña Search. Los totales de cuenta y los de Vídeo
  no llegan al plan.
- Los conflictos se calculan sobre todas las filas recibidas. Si una consulta
  toca su límite o falla, el conflicto queda sin concluir.
- «Sin filas» es entrega desconocida, no cero conversiones.
- El histórico une dos ventanas de 90 días y las capturas guardadas que no se
  solapan. Los periodos terminan antes del desfase de conversión del perfil.
- Evento en GA4, conversión principal efectiva, conversión atribuida y
  solicitud comercial se informan por separado.
- El canal recomendado del estudio es la columna `channel`. En importaciones
  anteriores se recupera de `extra`; ningún otro valor de `extra` se expone.
- Search Console se pagina con `startRow` y nunca se declara exhaustivo. Al
  modelo solo llegan términos literales del estudio; el resto se cuenta.

## Reanudar tras un bloqueo del proveedor

Si `TurnContinuity` bloquea una respuesta, se descarta entera: no se reenvía su
razonamiento ni se ejecutan sus llamadas. El turno empieza un intercambio nuevo
con la petición, las lecturas confirmadas y los borradores ya guardados. Hay un
máximo de cuatro reanudaciones. Tras guardar un borrador, el intercambio nuevo
no ofrece herramientas de guardado. Un borrador idéntico pendiente se reutiliza.

Un disparador reproducido: un ID de campaña de 11 cifras dentro del texto de
razonamiento coincide con el patrón de teléfono. El filtro no se ha relajado.
Si el proveedor lo repite en cada respuesta, el turno termina sin borrador y lo
dice.

## Intención del operador

- «Analiza», «planifica», «dame un plan»: plan, sin borrador.
- «Guarda», «prepara», «crea»: el modelo propone y el motor guarda. La respuesta
  muestra el ID real o dice que no hay borrador.
- «Valida el borrador»: `validate_saved` con `validateOnly=true` y
  `partialFailure=false`, sin modelo. No acredita que un anuncio sea apto.

`add_keyword` y `add_rsa` exigen un grupo real de la campaña. Si falta, se guarda
primero `create_ad_group`, en pausa, y el siguiente borrador usa el recurso ya
confirmado.

## Seguimiento

Cada revisión guarda `mantener`, `investigar` o `ajustar`, con razones y los dos
periodos comparados. No autoriza ni aplica cambios.

## Traza

`evidence_stages` separa lo descubierto, lo consultado, lo entregado al modelo y
las fuentes presentes al guardar cada borrador. `turn_resume` registra cada
reanudación sin copiar el razonamiento.

## Fuera de este cambio: dependencias con IDs temporales

`GoogleAdsService.Mutate` admite IDs negativos para crear un grupo y sus hijos en
una sola solicitud, en orden padre → hijos. Es viable, pero toca cuatro
contratos: `action_plan` (los objetivos deben ser recursos reales), `build` (busca
el grupo en el inventario), la huella del diff y `verify` (cruza cada respuesta
con su acción). Conviene un cambio propio en el que el motor asigne los IDs,
valide el lote entero y compruebe que todo nace en pausa.

## Tareas y entregables

`altamira/ai/tasks.py` guarda qué pidió el operador, separado de la conversación.

| Estado | Significado | Qué puede hacer el operador |
|---|---|---|
| `READING`, `COMPOSING`, `SAVING` | En curso | Esperar |
| `PREVIEW` | Diseño completo sin guardar | «Guárdala», pedir un cambio o descartar |
| `NEEDS_DATA` | Falta un dato, casi siempre de la ficha del cliente | Completarlo y «guárdala» |
| `INTERRUPTED` | Truncamiento, error del proveedor o reinicio | «Continúa» |
| `NEEDS_DECISION` | Ya hay un borrador muy parecido | «Actualiza el existente» o «guárdalo como nuevo» |
| `SAVED`, `DELIVERED`, `DISCARDED`, `SUPERSEDED` | Cerrada | — |

- Las campañas nuevas las construye `altamira/ads/campaign_builder.py`: primero la
  estructura y después los anuncios, por lotes. `engine.check_plan` devuelve todos los
  problemas por campo y es el mismo control que aplica el guardado.
- La geografía sale de la ficha del cliente. El modelo no escribe IDs ni estados.
- La evidencia de una tarea se reutiliza durante 24 horas; después se vuelve a leer.
- Una tarea no autoriza nada en Google Ads. Las revisiones programadas no crean tareas.

## Evidencia obligatoria de una campaña

`altamira/evidence/campaign_brief.py` prepara siempre los mismos apartados: cuenta, campaña
relacionada, negativas, objetivos de conversión, medición, candidatas SEM, exclusiones,
apartados del estudio, documentos, Search Console, landings y cobertura. Cada uno tiene su
límite en `BUDGET`; `muestras_recortadas` indica cuántas filas se muestran y cuántas hay.

`altamira/ads/sem_candidates.py` clasifica todas las filas del estudio con
`research_ads.compare`. Quedan fuera las que el estudio reserva para SEO o pide no
priorizar, las informativas o de marca sin canal de pago, las ya activas y las bloqueadas
por una negativa de cuenta. El operador puede pedir una por su nombre; se incluye y se dice.

## Contrato del objetivo de conversión

`plan['conversion']` guarda el objetivo comercial, el nivel (`CUSTOMER` o `CAMPAIGN`), los
pares categoría–origen, las acciones y su evento de GA4, y si están certificadas. Solo usa
recursos existentes. Con nivel `CAMPAIGN`, la creación añade un
`campaignConversionGoalOperation.update` por cada par de la cuenta. Los borradores
anteriores no lo llevan y siguen siendo válidos.

## Apartados del estudio y herramientas por fase

- `altamira/evidence/research_sections.py` relaciona la petición con los apartados del
  archivo: primero los que nombra el operador, después los propios del objetivo. Si se
  cita una fase, filtra por ella. Límite: 6 tipos y unos 10 000 caracteres. El permiso
  para la IA y los campos reservados se aplican igual que en las consultas del modelo.
- `altamira/ai/guides.py` guarda las instrucciones de cada grupo de herramientas. Las
  reglas de seguridad viajan siempre; el resto, con su grupo o al ampliarlo.
- En lanzamientos y ediciones no se vuelven a ofrecer las lecturas generales que el
  motor ya ha hecho; al guardar, solo quedan las que completan o comprueban la propuesta.
