# Registro de cambios

Lo más reciente va primero. A partir de «Estado de desarrollo y traspaso» se
conserva el ROADMAP anterior sin cambios: sus pendientes y nombres de rama son de
su fecha. Lo vigente está en [CURRENT_STATUS](CURRENT_STATUS.md).

## 27 de diciembre de 2026 — continuidad del piloto

- **Intención (fase 1):** «Guárdala como borrador…» guarda el diseño ya mostrado sin
  llamar al proveedor. Las órdenes claras se resuelven en el motor; las ambiguas se
  clasifican una vez y el motor las contrasta con las palabras del operador. Una negación
  o una condición nunca autoriza. Si revisas el borrador desde el formulario, el chat
  continúa sobre esa revisión.
- **Un solo guardado (fase 2):** cada propuesta se compara en la misma transacción que la
  guarda y se clasifica como idéntica, equivalente, variante, revisión o nueva. Una
  equivalente se enseña antes de crear otra, también desde los formularios.
- **Evidencia y keywords (fase 3):** cada fuente tiene su propio límite, se resume antes
  de omitirse y, si falta, se dice. El estudio completo contrastado con Ads decide las
  candidatas SEM. La propuesta justifica cada keyword incluida y agrupa las excluidas por
  motivo; lo que no está en el estudio se marca como hipótesis.
- **Objetivo de conversión (fase 4):** se guarda con el borrador, separado del objetivo
  comercial, el evento de GA4 y la acción de Ads. Con acciones certificadas, la creación
  incluye los objetivos propios de la campaña. Se relee al validar y al aplicar; si ya no
  significa lo mismo, se detiene.
- **Comprobación (fase 5):** tras crear en pausa se relee cada pieza. La revisión de
  políticas se muestra aparte y bloquea la activación si hay elementos rechazados, en
  revisión o sin leer. Nueva ruta de lectura `/api/plans/verify`.
- **Coherencia (fase 6):** el motor corrige el texto del modelo cuando contradice lo
  leído. `VERIFIED_PAUSED` exige ahora comprobar todas las piezas, no solo nombre y estado.
- **Orden de los registros:** dos registros con la misma hora conservan su orden de llegada.
  Antes, «la última revisión» podía ser la anterior.
- **Capacidades (fase 7):** «términos de búsqueda» e «investiga oportunidades» llegan a
  sus herramientas. Una prueba llama a todas las de lectura desde el chat.

## 27 de diciembre de 2026 — cierre de los pilotos

- **Políticas de Google Ads (fase A):** los rechazos se guardan como datos, ligados a la
  revisión y a la operación exacta del borrador. La tarjeta muestra cada infracción,
  una auditoría de cumplimiento y, si procede, la solicitud de exención. Ver
  [SECURITY_POLICY](SECURITY_POLICY.md#exenciones-de-política).
- **Un solo generador de campañas (fase B):** diseñar y guardar usan la misma
  estructura y el mismo validador. Diseñar muestra una vista previa; «guárdala»
  persiste exactamente esa pieza, sin volver a llamar al modelo; validar actúa sobre
  el borrador guardado. Un cambio posterior crea una revisión.
- **Tareas con estado (fase C):** la petición, la evidencia y cada parte aceptada
  sobreviven a truncamientos, errores del proveedor y reinicios. «Continúa» genera
  solo lo que falta. Un diagnóstico ya no sustituye a la campaña pedida. Ver
  [EVIDENCE_FLOW](EVIDENCE_FLOW.md#tareas-y-entregables).
- **Investigación según la petición (fase D):** el motor elige qué apartados del estudio
  leer (fases, tareas, competidores, decisiones…) y los cita con versión y fecha, sin
  esperar a que el modelo los pida. Si un apartado no existe, lo dice.
- **Contexto más corto (fase E):** las instrucciones del asistente se envían por grupo
  de herramientas y cada fase ofrece solo las que necesita. En la cuenta sintética, las
  instrucciones bajan entre un 31 % y un 51 %; el diseño de una campaña pasa de unos
  66 000 a 18 000 caracteres por llamada.
- **Borradores equivalentes (fase E):** si ya hay uno pendiente muy parecido, el
  asistente ofrece revisarlo antes de crear otro.

## 27 de diciembre de 2026 — contrato de producto y archivo de investigaciones

Requisitos: P0, P1, F03, H-04, H-06, NFR-05, NFR-06, NFR-07, NFR-09 y NFR-12.

- Se adopta PRODUCT_SPEC y se separan estado, operación, datos, seguridad,
  aceptación e historial. README y ROADMAP pasan enteros a OPERATIONS y a este
  documento.
- Biblioteca de investigación: originales inmutables, versiones, fases, cobertura,
  contradicciones y permiso para la IA por versión.
- El asistente consulta el archivo por texto, tipo, fase, proveedor y fecha, y
  cita versión y apartado.
- **Corregido:** una eliminación (`remove`, `REMOVED`, `DELETE` o archivar) se
  rechaza antes de la red aunque llegue dentro de una operación autorizada.
  Ninguna función la generaba; faltaba el tope.
- **Corregido:** restaurar la configuración apaga los seis interruptores de
  escritura, no tres. La comprobación previa también informa de los seis.
- **Corregido antes de integrar:** un puntero con un índice no canónico
  (`/keywords/00/nota`) abría al modelo un apartado reservado.
- **Corregido antes de integrar:** la importación rápida cambiaba el estudio antes de
  comprobar credenciales, datos personales e identidad.
- El contraste con Google Ads indica qué versión archivada está usando.
- Nada se ha retirado. Rutas, herramientas y acciones quedan fijadas en
  `tests/contract/baseline.json`.

# Estado de desarrollo y traspaso

Rama de trabajo: `feat/client-context-phase1`. No fusionar a `main` sin autorización.

## Fase 1 — contexto persistente multicliente

Implementada: recuperación por cliente/cuenta, diagnósticos y propuestas guardados,
referencias y trazas por turno, consulta compartida HTTP/CLI y atribución legacy explícita.
Los registros antiguos sin cuenta se conservan; el historial no se inyecta automáticamente.
La memoria y las aprobaciones históricas no autorizan nuevas escrituras.

## Fase 2 — UX unificada (implementada, QA de navegador pendiente)

- `altamira/ads/proposal_service.py`: lectura unificada y paginada de `plans` y `work_items`.
- `static/presentation.js`: presentación compartida de propuestas, diagnósticos,
  tablas, diferencias y trazas; JSON opcional en detalles avanzados.
- `static/tasks.js`: Tareas/cambios, filtros y formularios guiados.
- Chat y Diagnóstico reutilizan evidencia guardada y componentes legibles.
- Chat síncrono; controles de cuenta, confirmación exacta, presupuesto y escritura conservados.

### Verificación y bloqueo de cierre

- Última ejecución: 112/112 pruebas Python y 11/11 pruebas Node aprobadas.
- Sintaxis de `static/app.js` y `static/tasks.js`: correcta.
- Smoke Chromium de contexto aprobado en la sesión de implementación.
- Smoke `tests/browser/browser_proposals_smoke.py`: NO aprobado. La última ejecución falla
  en la aserción de estado tras una revalidación fallida: esperaba VALIDATED,
  pero el servidor devuelve DRAFT con `validation_error` (línea 93 al publicar).
- También se observó que el catch de validación en `static/app.js` no refresca
  el registro tras el error, por lo que puede mantener un estado/diff viejo en UI.
  La corrección intentada no se aplicó: revisar el archivo antes de continuar.

Siguiente agente: corregir la sincronización de estado tras revalidación fallida,
ajustar las expectativas del smoke a DRAFT y repetir ambos smokes completos.
No dar Fase 2 por cerrada hasta comprobar diagnóstico, propuesta, diff, error,
recarga, cambio de cliente y acceso histórico en navegador.

## Seguridad y alcance de publicación

QA con `ALLOW_ADS_WRITE=false`, datos sintéticos, sin mutaciones Ads reales y
sin lectura de `.env` al importar el motor en los nuevos harnesses.
El cambio local preexistente de `.env.example` no se publica.
Los documentos locales de arquitectura y recomendaciones de cliente en `docs `
no se incluyen en esta publicación; se conserva este traspaso sin datos de clientes.
No se han implementado las fases posteriores (motor de autorización unificado,
versionado, streaming ni trabajos en segundo plano).

## Sprint consolidación — sobre 86ffbe7

En rama separada (no fusionada automáticamente). Implementados:
- Último filtro de salida OpenRouter, incluida síntesis, argumentos y resultados;
  no se reenvían blobs de razonamiento. Fallback sin ejecución si no hay conclusión.
  Sanitización es mitigación, no garantía de anonimización.
- Tareas de chat persistidas con recuperación de trabajos pendientes y sin repetir
  automáticamente un resultado incierto. Bloqueo por cliente fuera del de Ads.
- Edición de propuestas como revisiones independientes, antigua SUPERSEDED.
  Ejecutor común para aprobación, validación+ejecución y delegación. Fingerprint
  obligatorio en aprobación directa de optimizaciones; se conserva consentimiento
  específico de presupuesto y preflight de activación/puja.
- Salud de APIs, GA4 Admin keyEvents, inventario de versión GTM publicada, cuota
  local GTM/Keyword Planner y exposición de cuotas GA4.
- Alias y mapeo de columnas de investigación, copia cifrada opcional de SQLite,
  fuentes oficiales de medición incorporadas al playbook.

Pendiente de cierre:
- QA visual completo en navegador real y pruebas de la versión publicada contra
  credenciales reales del operador; el entorno de revisión no tiene binario
  Chromium funcional. No se realizaron llamadas reales ni mutaciones Ads.
- Publicación GTM, edición de eventos GA4, GSC URL Inspection, scheduler periódico,
  sincronización documental automática y certificación end-to-end de conversiones.
- Límite local no contempla otros consumidores Cloud; no es una cuota garantizada.
- SQLite activo no tiene cifrado a nivel de aplicación. No subir datos clínicos ni
  credenciales; revisar también visibilidad del repositorio y documentos históricos.

## Siguiente sprint — medición, SEO/SEM y revisiones persistentes

Implementado sobre bfddb1a:
- Lectura de versiones/workspaces GTM; propuestas independientes de medición
  con fingerprint, caducidad, aprobación explícita, relectura y verificación.
  GA4 alta de evento clave observado; GTM publicación de versión existente
  con tipos admitidos y sin eliminación; no se crean versiones/workspaces.
- SEO: GSC URL Inspection, tendencia de páginas, auditoría HTML combinada.
  SEM: Quality Score, ritmo de gasto y alertas comparativas con desfase.
- Programador local opt-in, histórico por cliente/cuenta, modo lectura o IA,
  consentimiento de consumo y delegaciones independientes; no replay incierto.
- Integración de herramientas de lectura y propuestas en chat, tarjetas
  de aprobación y páginas de medición/revisiones.

No sustituye certificación end-to-end de leads, Tag Assistant/Preview o
revisión de políticas; no hay rastreo web ilimitado, escritura SEO ni
publicación automática de GTM. Sigue pendiente sincronización documental
automática y QA visual/API con credenciales reales del operador.

## Sprint siguiente — espacio de trabajo conversacional

Implementado sobre 13d5c53:
- Panel del asistente con pestañas de contexto, propuestas, archivos y seguimiento;
  navegación avanzada agrupada; filtros de estado y respuesta con Markdown acotado.
- Chat con trabajos independientes por cliente, recuperación desde historial
  persistido y borradores de mensaje por cliente durante la sesión.
- Referencias de texto locales en SQLite, acotadas por cliente/Customer ID,
  duplicados idempotentes, selección explícita de lectura IA, paginación y
  revocación para consultas futuras. Markdown/TXT; estudios CSV existentes intactos.
- Herramientas de chat para inventariar y leer fragmentos de documentos autorizados,
  referencias clicables; propuestas basadas en estos textos siempre se revisan
  individualmente, sin ejecución automática desde el turno.
- Pruebas sintéticas de permisos, alcance, deduplicación, redacción, ejecución
  bloqueada con documentos y trabajos independientes.

Pendiente: memoria estratégica versionada y estructurada (objetivos e hipótesis),
motor de oportunidades continuo, actualización documental oficial y validación
visual/API con el entorno real. El nuevo almacén de referencias aún no versiona
documentos ni interpreta PDF/DOCX. La revisión de una propuesta sigue siendo
independiente de la conversación y de documentos externos.

## Sprint — memoria estratégica y modelos intercambiables

Implementado sobre b655123:
- Almacén estratégico SQLite por cliente y Customer ID, objetivos, decisiones,
  hipótesis, experimentos y aprendizajes con versiones, evidencia y confirmación
  humana. Resumen en cada turno y herramientas de consulta histórica; exportación
  JSON, independiente del proveedor y del historial conversacional.
- Adaptador Chat Completions para OpenRouter, loopback Ollama/LM Studio y servidor
  HTTPS alternativo habilitado expresamente. Sin cruce de claves, proxies,
  redirecciones ni fallback de proveedor. Modo textual sin ejecución automática.
- Reautorización de revisiones programadas de IA al cambiar configuración de
  proveedor/modelo; la memoria no concede permisos Ads ni certifica resultados.
- Panel Memoria, referencias desde chat, borradores y aprobación de versiones.

Pendiente: motor de oportunidades continuo, actualización documental oficial,
importación de otros formatos, validación visual y con proveedores/modelos reales.
La exportación JSON es de consulta; para recuperación completa conserva SQLite.

## Sprint — oportunidades, seguimiento y aprendizaje continuo

Implementado sobre 4712e89:
- Capturas locales de oportunidades por campaña y periodo comparable con
  exclusión por desfase de conversiones, deduplicación, cobertura y errores.
- Diario transaccional de nuevos cambios de optimización; verificación,
  estabilización y análisis observacional antes/después, detección de
  interferencias locales. No se reconstruyen cambios anteriores al diario.
- Aprendizajes deterministas en borrador, evidencia consultable desde chat,
  confirmación humana, seguimiento e inspección explícita de intentos inciertos.
- Integración con revisiones programadas y CLI de lectura, guardas para
  impedir nuevas ejecuciones programadas sobre campañas pendientes o con
  captura incompleta. No se amplían los permisos de Google Ads.
- UI integrada en Seguimiento y Memoria, independiente del proveedor IA.

Pendiente: validación con credenciales y navegador reales, experimentos
controlados, conciliación con leads confirmados, seguimiento continuo SEO/GSC,
actualización versionada de documentación oficial e importación PDF/DOCX.

## Sprint — inteligencia comercial integrada (sobre 49dc521)

| Paso | Objetivo | Estado |
|---|---|---|
| 1 | Memoria estratégica independiente de IA y proveedores locales | Implementado |
| 2 | Oportunidades Ads, diario de cambios y seguimiento continuo | Implementado |
| 3 | Verdad comercial: cohortes agregadas, conciliación y memoria | Implementado en este incremento |
| 4 | Exportadores autorizados desde fuentes de negocio de cada cliente | Adaptador y contrato implementados; origen real pendiente |
| 5 | Monitor SEO/GSC histórico por página y términos de estudio autorizados; priorización SEO local | Implementado (validación real pendiente) |
| 6 | Relación Ads/SEO/landings y plan CRO por servicio | Implementado (validación real pendiente) |
| 7 | Diseño de experimentos controlados y análisis de resultados | Implementado; validación real pendiente |
| 8 | Conocimiento oficial versionado, pruebas reales y endurecimiento final | Implementado; puerta de validación real pendiente |

Paso 3: importación CSV/registro manual por fecha de primera solicitud,
versiones, confirmación de huella, validación de embudos, cobertura, zona
horaria y atribución. Reconciliación con las ventanas de Ads existentes y
revisiones programadas; lectura desde el asistente y referencias de memoria.
No se almacenan registros individuales ni se suben conversiones offline.
Métricas por periodo descriptivas, no atribución individual; datos reales y
validación de interfaz siguen pendientes.


## Sprint — monitor SEO persistente (sobre bb0a6bb)

Paso 5: captura por propiedad y página, comparación de periodos finales de
Search Console, vocabulario explícitamente autorizado, señales de cambios
y posible solapamiento. Historial SQLite, panel Seguimiento, herramientas
del chat y referencias de memoria, modo CLI SEO independiente y conexión
con revisiones programadas existentes. Sin escritura en webs, ni nuevos
permisos de Ads. Las muestras incompletas no se extrapolan. Las pruebas
son sintéticas; falta validar GSC real y UI. Paso 4 sigue pendiente de
integrar las fuentes reales de leads; próximo incremento de producto:
paso 6, relacionar Ads, SEO, landings y CRO por servicio.


## Sprint — inteligencia integrada por servicio (sobre ddc60ec)

Paso 6: mapa explícito servicio/landing revisado por operador, informes de
Search Ads, GSC y GA4 con campos y denominadores separados, asociaciones
RSA/keyword prudentes, resumen por servicio y señales CRO interpretables.
Captura guardada SQLite, evidencia paginada desde el asistente, referencia
de memoria, comprobación HTML opcional, CLI y revisión programada. Una
captura parcial bloquea cambios delegados en esa revisión. No crea ni
modifica campañas ni sitios por sí misma. Pruebas sintéticas; pendiente
validar contra cuentas reales y con UI.

Siguiente: paso 7, experimentos controlados con hipótesis, métricas,
ventanas y criterios de parada; paso 4 depende de fuentes reales de leads.
Antes de fusionar main: revisar el diff completo, ejecutar pruebas y
verificar un cliente piloto con OAuth/GSC/GA4/Ads reales en solo lectura,
probar interfaz, respaldo/restauración SQLite y flujo de autorización
de propuestas sin efectuar mutaciones reales. La integración con main
es una decisión separada del desarrollo de esta rama.

## Sprint — cierre funcional y puerta de validación (sobre 83d95f8)

- Paso 4: contrato de exportación comercial agregado, adaptador de lectura Supabase
  con usuario autenticado de mínimo privilegio y vista RLS, CLI JSON y flujo de
  vista previa/diff/confirmación en Seguimiento. Orígenes de Daniela, Borja y Diana
  pendientes de conectar y verificar: no se inventan tablas de leads.
- Paso 7: protocolos Search controlados preregistrados y borradores desde chat,
  vinculación explícita de experimento nativo, métricas por brazo, estimación,
  p-valor, margen, muestra, desfase, interferencias y alerta de gasto. Protección
  local por campaña, captura periódica, nunca mutación nativa ni promoción
  autónoma. La evidencia no descarta cambios externos ni equivale a clientes.
- Paso 8: catálogo oficial de seis fuentes, huellas de contenido, detección de
  cambios/errores/antigüedad, versiones y revisión explícita, herramientas de IA
  de lectura, CLI, sin actualización autónoma de reglas. Extracción local de
  PDF textual y DOCX a referencia revisable (sin OCR, no almacena archivo).
  Copia cifrada con restauración autenticada a ruta nueva, inventario offline
  y suite de regresión. Guía de integración `docs/PREFLIGHT.md`.
- Verificación real, audiovisual de UI, conexión de orígenes, credenciales,
  GAQL, OAuth, eventos, documentación viva y decisión de fusión a main: **pendientes**.
  Se mantiene la rama y PR borrador hasta completar puerta de validación.

## Sprint — cierre QA y controles previos al piloto

Refuerzo de medición por acción Ads de lead, objetivos por campaña y desglose
histórico; aislamiento de cuenta, recuperación sin replay, verificación de
recursos mutados y revisión individual de propuestas basadas en referencias
externas. Guía reproducible: `docs/QA_RELEASE.md`. El piloto real y el smoke
visual en Chromium siguen siendo puertas de aceptación antes del merge.

## Sprint — recursos publicitarios Search ampliados

- Catálogo y asociaciones CALL, PRICE, PROMOTION e IMAGE (AD_IMAGE), además
  de los tres formatos de texto anteriores. Crear llamadas (solo teléfono
  comercial español confirmado en entorno local y sin seguimiento de
  conversiones), precios EUR (3–8 ofertas con destinos del cliente), y
  promociones con descuento y fechas explícitas. Vincular imágenes ya
  existentes del anunciante con metadatos de formato Search verificables;
  carga/creación de archivos de imagen pendiente.
- Creación y vínculo pausados; pausa/habilitación de asociación exacta
  tras revisión del diff y validateOnly; las habilitaciones en campañas
  vivas conservan los controles de medición, red, geo y presupuesto.
  No se elimina ni edita globalmente un asset reutilizado.
- Auditoría de configuración y rendimiento por asociación, sin atribuir
  causalidad ni confundir datos ausentes con cero. Inventario separado de
  ubicación sincronizada, conjuntos, vínculos, miembros y rendimiento por campaña (solo lectura).
  El alta/sincronización de Business Profile requiere autorización y
  credenciales específicas; sus asociaciones no se pueden pausar como
  los assets Search ordinarios. No automatizar cambios irreversibles.
- Esquemas, formulario de propuestas y diff en chat. Fuentes oficiales:
  https://developers.google.com/google-ads/api/docs/assets/overview
  https://developers.google.com/google-ads/api/docs/assets/location-assets
  https://developers.google.com/google-ads/api/fields/v26/asset
  https://developers.google.com/google-ads/api/reference/rpc/v26/PriceOffering
  https://developers.google.com/google-ads/api/reference/rpc/v26/PromotionAsset
  https://support.google.com/google-ads/answer/9566341
- Pendiente: piloto real de GAQL y validateOnly; pruebas de entrega y
  elegibilidad por sector. Siguiente fase: recomendaciones de Google Ads,
  historial de cambios y planificación de optimización basada en evidencia.

## Sprint — recomendaciones de Google, historial y plan de optimización

En el chat, «Revisión de optimización» prepara el comando `/revisar-ads ID [días]`.
Requiere el ID de una campaña Search de la cuenta activa. Compara 12 días por
defecto y admite entre 7 y 28 por periodo. Descuenta el retraso de conversión
del perfil. Funciona incluso sin proveedor de IA. La herramienta de lectura
`review_ads_optimization` permite usar la misma evidencia en conversaciones
más amplias.

- Consulta recomendaciones activas y conserva las asociadas a la campaña o su
  presupuesto. Separa las simulaciones de Google de los resultados observados.
- Consulta Change Event en la zona horaria de la cuenta. Combina los cambios de
  campaña con los de su presupuesto actual y deduplica por recurso de evento.
  Guarda fechas, clases y campos en la trazabilidad del turno. Los valores
  anteriores y nuevos y la identidad de quien hizo el cambio quedan fuera de
  la consulta. La captura puede omitir eventos, presupuestos antiguos y cambios
  de cuenta. Un periodo que exceda la ventana se señala como evidencia parcial.
- Comprueba objetivos Ads en vivo antes de medir las acciones de lead
  verificadas. Informa conversiones totales, leads Ads, coste por lead y tasa
  de lead por separado. Detecta muestras incompletas, cambios en las ventanas,
  campañas pausadas y experimentos protegidos. Los umbrales de clics y leads
  sirven para priorizar revisiones y no sustituyen un cálculo de potencia.
- Las decisiones indican cuándo esperar, mantener, revisar manualmente o
  considerar un ensayo. La herramienta es de solo lectura y las propuestas
  siguen el flujo de validación y aprobación. Pendiente el piloto GAQL real.
- Referencias oficiales:
  https://developers.google.com/google-ads/api/docs/recommendations
  https://developers.google.com/google-ads/api/fields/v26/recommendation
  https://developers.google.com/google-ads/api/docs/change-event
  https://developers.google.com/google-ads/api/fields/v26/change_event

### Ajuste tras la primera lectura real de Daniela

La revisión de Search recibió cero filas diarias en las dos ventanas. La
lectura agregada por campaña se usa como respaldo para distinguir ceros
devueltos por Google, ventanas sin filas y fuentes con error. La revisión de
entrega muestra por separado grupos habilitados y pausados, así como los
motivos de publicación disponibles en Ads. El diagnóstico de medición precisa
si falta certificación local o la comprobación en vivo. Las revisiones de solo
lectura conservan la trazabilidad y omiten el aviso de propuestas.

## Rama `feat/measurement-ga4` — preparación y ejecución de GTM, GA4 y Ads

Objetivo: preparar y ejecutar medición desde el asistente con aprobación humana.
Base: `feat/measurement-workspace` (af0164b). Una fase por commit; cada fase se
cierra con `scripts/verify.sh` y este documento. Permisos separados y
desactivados por defecto; sin borrados, sin reintentos de escritura y sin datos
personales en eventos, parámetros, registros ni contexto de IA.

### Fase 0 — correcciones (completada, commit `measurement: phase 0 corrections…`)

- Reutilización de activadores limitada al workspace de destino: un activador
  presente solo en la versión publicada u otro workspace no se referencia
  (`firingTriggerId` no puede apuntar fuera del workspace) y se informa en
  `warnings`.
- Measurement ID desde el flujo web de la propiedad GA4 del cliente
  (`analyticsadmin v1beta properties.dataStreams` → `webStreamData.measurementId`
  y `defaultUri`), comprobando el dominio del cliente. Se bloquea con estado
  explícito si no hay flujo web, el dominio no coincide, el dominio no es
  comprobable o hay varios flujos. El valor del contenedor es solo contraste.
- `ALLOW_GTM_CREATE_VERSION` (crear versión) separado de `ALLOW_GTM_PUBLISH`
  (publicar); ambos por defecto desactivados.
- Toda escritura de workspace se registra en `measurement_workspace_writes`
  (estado APPLYING antes del primer POST y CREATED/REVIEW_REQUIRED después,
  incluidas las parciales); `recover_interrupted_mutations` las marca para
  revisión tras un reinicio y `GET /api/measurement/workspace/writes` las lista.
- `gtm_test_workspace` y `gtm_test_destination` configurables desde el perfil del
  operador (validados; no hay herramienta de modelo para fijarlos).
- `campaign_actions.set_criterion_bid`: un `bidModifier` ausente equivale a 1
  (también en los ajustes por grupo de anuncios).
- `.github/workflows/verify.yml` ejecuta `scripts/verify.sh` en cada push y PR.

Pruebas: 22 casos nuevos en `tests/measurement/test_measurement_phase0.py` (fallaron antes de
cada corrección) y suite completa en 408 pruebas. `scripts/verify.sh` termina con
código 0. Todo es sintético: no se ha llamado a Google ni se ha escrito en
ninguna cuenta real.

### Fase 1 — auditoría GA4 de solo lectura (completada)

`altamira/measurement/measurement_ga4_audit.py` compone una auditoría de solo lectura de la propiedad
GA4 del cliente y expone `GET /api/measurement/ga4/audit?client=…&days=…&lead_event=…`.
Nueve hallazgos, cada uno con estado y evidencia:

1. Flujos de datos: flujo web del cliente y Measurement ID comprobado por dominio.
2. Medición mejorada: `formInteractionsEnabled` del flujo web (v1alpha). Sin
   interacción de formularios GA4 no puede recibir `form_submit`.
3. Evento recibido en GA4 (Data API, agregado del periodo).
4. Eventos clave registrados (Admin v1beta).
5. Dimensiones personalizadas: nombres con indicios de datos personales o de
   salud se marcan como conflicto (solo se lee el nombre del parámetro, nunca su
   valor).
6. Retención de datos (v1alpha).
7. Google Signals (v1alpha), con la nota de consentimiento.
8. Vínculo con Google Ads limitado a la cuenta del cliente; si tiene
   personalización publicitaria activada, conflicto. Los demás vínculos solo se
   cuentan.
9. Etiquetado automático de Ads (gclid), necesario para la atribución.

Reglas aplicadas: estados `comprobado` / `conflicto` / `pendiente` /
`no_comprobado`; un error de API, un permiso ausente o una lista vacía nunca se
presentan como verificado ni como cero; "evento recibido" y "evento clave" son
hallazgos independientes. Cada hallazgo no comprobado genera una entrada en
`manual_review` con la acción concreta a realizar en la consola de Google.

Referencias oficiales usadas:
https://developers.google.com/analytics/devguides/config/admin/v1/rest/v1beta/properties.dataStreams/list
https://developers.google.com/analytics/devguides/config/admin/v1/rest/v1alpha/properties.dataStreams/getEnhancedMeasurementSettings
https://developers.google.com/analytics/devguides/config/admin/v1/rest/v1alpha/properties/getDataRetentionSettings
https://developers.google.com/analytics/devguides/config/admin/v1/rest/v1alpha/properties/getGoogleSignalsSettings
https://developers.google.com/analytics/devguides/config/admin/v1/rest/v1beta/properties.customDimensions/list
https://developers.google.com/analytics/devguides/config/admin/v1/rest/v1beta/properties.googleAdsLinks/list

Pruebas: `tests/measurement/test_measurement_ga4_audit.py` (20 casos, incluidos permiso
denegado, lista vacía, dimensión con PII, personalización publicitaria activa,
cuenta sin vínculo y endpoint HTTP). Suite completa 428 pruebas OK.
Todo simulado: ninguna llamada real a Google.

### Fase 2 — escrituras GA4 (completada; sin ejecutar en cuentas reales)

Se reutiliza el flujo de cambios ya existente (`altamira/measurement/measurement_changes.py`: staging,
huella, caducidad de 30 minutos, aprobación exacta, relectura y verificación).
No hay un segundo flujo paralelo. Dos tipos nuevos, más el evento clave que ya
existía:

- `ga4_custom_dimension`: solo dimensión de **alcance de evento** y solo nombres de
  una lista permitida (`EVENT:servicio_solicitado`, `EVENT:formulario`,
  `EVENT:tipo_pagina`, `EVENT:modalidad`, `EVENT:canal_contacto`). Se rechaza
  cualquier otro nombre, cualquier alcance USER y cualquier parámetro que sugiera
  datos personales o de salud (comprobación compartida con la auditoría,
  `measurement.looks_personal`). Se envía `disallowAdsPersonalization=true` de
  forma explícita y se verifica releyendo el inventario.
- `ga4_ads_link`: solo la cuenta de Ads del cliente (`e.customer(c)`). Si no hay
  vínculo, se crea con `adsPersonalizationEnabled=false` **explícito** (la API lo
  activa por defecto si el campo no se envía). Si existe con personalización
  activada, se desactiva con un `PATCH` del propio recurso: no se crea ni se
  borra nada. Si ya está desactivada no hay cambio que proponer.
- Confirmaciones exactas: `CREAR DIMENSION …`, `VINCULAR ADS …` (el evento clave y
  la publicación GTM conservan las suyas). Permiso de escritura: `ALLOW_MEASUREMENT_WRITE`
  para los tres tipos GA4, `ALLOW_GTM_PUBLISH` para publicar; desactivados por
  defecto. Cualquier error remoto deja el cambio en `REVIEW_REQUIRED` y no se
  reintenta.
- Interfaz (Medición): selector con las cuatro acciones, pista del campo según la
  acción, botón «Auditar GA4» con tabla de hallazgos y sección «Revisión manual en
  Google», y tarjeta propia por tipo de cambio con el botón de aprobar deshabilitado
  cuando el permiso está apagado.

Pruebas: `tests/measurement/test_measurement_ga4_changes.py` (20 casos: lista permitida,
rechazo de PII, duplicados, inventario truncado, permiso apagado, confirmación y
huella exactas, cuerpo enviado, relectura no verificada, error remoto sin reintento,
regresión del evento clave y endpoint `/api/measurement/prepare`).
Suite completa 448 pruebas OK; `scripts/verify.sh` exit 0.
QA de navegador: `tests/browser/browser_measurement_ga4_smoke.py` con el Chromium incluido
(auditoría renderizada, selectores nuevos, dos tarjetas preparadas con aprobación
deshabilitada). Ninguna escritura real: todo con fixtures y flags apagados.

### Fase 3 — conversiones en Google Ads (completada; sin mutación real)

Comprobado en la documentación oficial de la API (Conversion action categories):
una conversión importada de GA4 tiene tipo `GOOGLE_ANALYTICS_4_CUSTOM` /
`GOOGLE_ANALYTICS_4_PURCHASE` y **la API no puede crearla** (`CREATION_NOT_SUPPORTED`);
sí puede cambiar `status` de `HIDDEN` a `ENABLED` —que es justamente importarla—,
`primary_for_goal`, `category`, el nombre y `value_settings`, y cualquier otro
cambio responde `MUTATE_NOT_ALLOWED`.

`altamira/measurement/measurement_ads_conversions.py`:
- Inventario de solo lectura de las conversiones de origen GA4 de la cuenta, con
  evento, estado, principal y las conversiones atribuidas en el periodo.
- Evidencia con GAQL válido: `metrics.*` no se puede seleccionar sobre el recurso
  `conversion_action` (`PROHIBITED_METRIC_IN_SELECT_OR_WHERE_CLAUSE`); se lee con
  `campaign` segmentado por `segments.conversion_action`. Sin filas ≠ cero.
- Plan/diff de solo lectura con dos únicas operaciones, ambas aditivas:
  `status: HIDDEN → ENABLED` o `primaryForGoal: true`. El `update` lleva **solo**
  el campo enmascarado, nunca se pone `primary_for_goal=false`, nunca se
  deshabilita ni se elimina nada: `form_submit` no se degrada.
- Pasos manuales generados para lo que la API no permite (crear la conversión
  desde GA4/Ads con Importar).
- Escritura: `validateOnly=true` primero y solo después la mutación real; relectura
  y verificación del estado; permiso `ALLOW_ADS_WRITE` (apagado por defecto);
  cualquier error deja `REVIEW_REQUIRED` sin reintento.
- Endpoints: `GET /api/measurement/ads/conversions?days=` y el tipo
  `ads_ga4_conversion` en el flujo ya existente de preparación/aprobación
  (confirmación exacta `CONVERSION ADS <id|evento>`). `/api/measurement/changes`
  publica también `ads_write`.
- Interfaz: botón «Conversiones Ads (GA4)» con tabla, principales actuales y pasos
  manuales; el tipo nuevo aparece en el selector y su tarjeta se aprueba solo con
  `ALLOW_ADS_WRITE`.

Correcciones de motor encontradas durante el piloto de solo lectura:
- `engine._request_once`: los errores de `searchStream` llegan como **array** JSON;
  antes se degradaban a «Respuesta no JSON» y ocultaban el `queryError` real.
- `engine.ads_headers()` / `engine.ads_service()`: cabeceras de Ads reutilizables y
  llamada a servicios concretos con `validateOnly` explícito.

Pruebas: `tests/measurement/test_measurement_ads_conversions.py` (24 casos). Suite completa 472
pruebas OK; `scripts/verify.sh` exit 0; smoke de navegador ampliado y aprobado.
Lectura real (solo lectura) de la cuenta de Daniela: 7 conversiones de origen GA4,
`form_submit` habilitada y principal, `purchase` en HIDDEN, `page_view` y clics
habilitados como conversiones no principales. Ninguna mutación enviada.

### Fase 4 — herramientas de chat (completada)

Añadidas al catálogo del asistente, al enrutador y a la política de evidencia
(reutilizando el flujo existente; sin un segundo camino):

- `prepare_measurement` amplía su enumeración a los cinco tipos de cambio
  (`ga4_key_event`, `ga4_custom_dimension`, `ga4_ads_link`, `ads_ga4_conversion`,
  `gtm_publish`). El modelo solo prepara; aprobar y ejecutar sigue ocurriendo en
  Medición con diff exacto, huella y confirmación.
- `measurement_ga4_audit`: auditoría GA4 de solo lectura (9 hallazgos + revisión
  manual) con `days` y `lead_event` validados.
- `read_ads_conversions`: conversiones de origen GA4 en Ads con estado, principal
  y conversiones atribuidas; solo lectura.
- `prepare_gtm_workspace`: borrador local del workspace de prueba. Devuelve el
  diff **sin huella ni confirmación**, de modo que el modelo no puede aprobar ni
  ejecutar nada.
- `tool_router.GROUPS['measurement']` incluye las tres y el patrón de medición
  reconoce medición mejorada, retención, Google Signals, dimensiones
  personalizadas y workspace de prueba. El `Router` sigue rechazando cualquier
  herramienta sin grupo: hay una prueba que valida el catálogo completo.
- `evidence_policy`: las tres se clasifican como `STRUCTURED` (cálculo propio del
  motor, no narrativa externa) y ninguna autoriza escrituras.

### Fase 5 — alta de cliente (completada)

`altamira/measurement/measurement_onboarding.py` con `GET /api/measurement/onboarding` y panel en
Medición («Alta de cliente»): seis pasos —GTM configurado, prueba en Preview,
publicación, evento recibido, evento clave y conversión en Ads— cada uno con
estado, evidencia y la acción concreta. `next_step` es el primero no verificado.

- La vista previa se marca siempre `manual`: la API de Tag Manager v2 no la
  ejecuta ni la observa; no se simula.
- Publicado exige activador **y** etiqueta del mismo evento en la versión viva.
- «No filas» en GA4 no se convierte en cero; se marca `no_comprobado`.
- La conversión en Ads distingue: no existe (crear a mano en Ads), existe oculta
  (habilitable desde Medición) y habilitada sin ser principal (promovible), sin
  degradar nunca la existente.

Pruebas de las dos fases: `tests/test_measurement_chat_and_onboarding.py` (15
casos: catálogo y clasificación, enrutado, ejecución de las tres herramientas vía
`ai.chat` con proveedor simulado, borrador GTM sin huella/confirmación, seis pasos,
Preview manual, cadena verificada, GTM ausente y error de API). Suite completa 487
pruebas OK; `scripts/verify.sh` exit 0; smoke de Chromium ampliado y aprobado.

### Corrección tras la validación en vivo — activadores con expresión regular

El recorrido de alta ejecutado contra el contenedor real de Daniela devolvió un
falso negativo: la versión publicada se declaraba «sin etiqueta de form_submit»
cuando sí la tenía. Causa: los activadores usan `matchRegex` con alternancia
(`^(lead_form_success|free_call_form_success)$`) y el lector solo entendía
`equals`/`eventName`.

`measurement_inventory._trigger_events()` + `covers_event()` leen ahora:
- `equals` con `arg1` = nombre del evento;
- `matchRegex` reducible a alternancia de nombres → lista de eventos exactos;
- `matchRegex` no reducible (p. ej. `^lead_.*$`) → patrón opaco que se evalúa con
  `re` (nunca se adivina ni se descarta);
- condiciones con variable (`{{dlv - ...}}`) → no cubren ningún evento, así que un
  activador dinámico no acredita nada.

Se usa en la cadena de diagnóstico, en la reutilización del borrador de workspace,
en la recuperación tras crear y en los pasos GTM/publicación del alta de cliente.
La vista de inventario expone `event_names` y `regex_patterns` además de
`event_name`.

Pruebas: `tests/measurement/test_measurement_trigger_regex.py` (8 casos). Suite completa 495
pruebas OK. Verificado contra el contenedor real: 5 pasos verificados, 1 manual
(Preview) y 0 pendientes.

### Endurecimiento tras la auditoría independiente (4 puntos)

**1. Objetivos de Ads protegidos.** `measurement_ads_conversions._ownership()` exige
que la acción pertenezca a la cuenta del cliente (`resourceName` y `owner_customer`)
y a **su** propiedad GA4 (`google_analytics_4_settings.property_id`); `plan()` acepta
`expected_event` para no promover una acción homónima. Promover a principal exige
además filas de atribución en el periodo (habilitar una acción oculta —importar— no
las necesita). Antes de promover se leen objetivos de cliente y objetivos de campaña
y se muestra `impact`: objetivo afectado y campañas activas cuya puja cambia, con el
aviso de que mantener otra principal **no** preserva la señal porque Google suma las
principales del mismo objetivo. Si el impacto no se puede leer, la propuesta se
bloquea. Permiso nuevo `ALLOW_ADS_CONVERSION_WRITE`, separado de `ALLOW_ADS_WRITE`.

**2. Escrituras GA4 corregidas.** El `PATCH` del vínculo lleva ahora
`updateMask=adsPersonalizationEnabled` (obligatorio en Admin API). Las dimensiones
`EVENT` ya no envían `disallowAdsPersonalization` —solo está documentado para alcance
`USER`— ni se presenta como aplicado: la relectura informa «no aplicable» y la
verificación exige además que el `displayName` coincida. `EVENT:servicio_solicitado`
sale de la lista permitida y queda fuera de los pilotos; toda dimensión muestra el
aviso de que el nombre está en la lista pero **los valores los envía la web**, de modo
que un nombre permitido puede transportar información de salud. El fixture de pruebas
rechaza cualquier `PATCH` sin máscara.

**3. Aprobación de versiones GTM cerrada.** La huella de inspección se calcula ahora
sobre el contenido **efectivo** del workspace (destino, cableado de activadores y
parámetros incluidos, `effective_signature`), así que cambiar el destino, el
activador o cualquier parámetro invalida la aprobación. Publicar exige que la versión
pertenezca al contenedor de prueba autorizado (`accountId`/`containerId`, `path` y
presencia en `version_headers`). La creación de versión solo se registra como creada
si la respuesta trae ID, no hay `compilerError`, `syncStatus` no es falso y la versión
aparece en el contenedor; en cualquier otro caso queda `REVIEW_REQUIRED` con
`workspace_consumed: true` y la nota de que Google consume el workspace.

**4. «Verificado» significa lo mismo en todas partes.** Un único comprobador
(`measurement_inventory.effective_check`) lo usan la cadena de diagnóstico y el alta de
cliente: exige etiqueta **activa**, su activador efectivo en la misma versión, el
evento correcto, el destino igual al flujo web de la propiedad y ausencia de
ambigüedad. Una expresión regular que el motor no interprete con certeza
(`trigger_certainty`) deja el paso **pendiente**, nunca verificado. La conversión de
Ads debe ser de la misma propiedad y del mismo titular, y ser única. Los tres hechos
siguen separados: configuración publicada, evento recibido en GA4 y conversión
atribuida en Ads. El texto de Preview explica que `quick_preview` solo compila una
versión temporal y que el disparo real se comprueba con Tag Assistant o navegador.

Regresiones: `tests/measurement/test_measurement_hardening.py` (37 casos) y
`tests/core/test_transport_guard.py` (8 casos: `validateOnly` pasa y una mutación sin
autorización se rechaza **antes** de salir a la red, también con parada de
emergencia). Suite completa **540 pruebas OK**; `scripts/verify.sh` exit 0; smoke de
Chromium OK. Nuevo trabajo en CI: job separado `chromium-smoke` además de `verify`.

Revisión de secretos (sin mostrar valores): 0 coincidencias de claves, tokens,
secretos de cliente o claves privadas en `git log -p af0164b..HEAD` ni en el árbol;
el único archivo sensible rastreado es `.env.example` (solo nombres de clave). `.env`,
`clients.local.json` y `data/` siguen ignorados.

### Límite de importación de estudios (Semrush)

Subir un export real fallaba en **dos** muros distintos: el tope de cuerpo HTTP de
`do_POST` (500.000 bytes para cualquier ruta, ≈488 KB) y el límite propio de
`/api/research/import` (400.000 caracteres). Se separan ahora:

- `engine.RESEARCH_MAX_CHARS` = 8 MiB de texto, usado por el servidor y publicado en
  `/api/bootstrap` como `limits.research_chars`; la interfaz deja de repetir la cifra
  (`studyMaxChars()`), así que el mensaje de error y el límite no pueden divergir.
- `app.BODY_LIMITS`: tope de cuerpo por ruta. El valor por defecto sigue en 500.000
  bytes; solo `/api/documents/extract` (base64) y `/api/research/import`
  (`2 × RESEARCH_MAX_CHARS + 1 MB`, porque el JSON puede duplicar el texto escapado)
  lo amplían.
- El tope analítico no cambia: `parse_research` sigue aceptando **3.000 filas** como
  máximo. Un export mayor se rechaza con ese mensaje, no con el de tamaño.

Regresiones: `tests/web/test_research_import_limit.py` (6 casos: estudio de 1,2 MB
aceptado, preview sin escribir, texto por encima del nuevo tope con el tamaño real en
el mensaje, tope de filas intacto, cuerpo grande rechazado en otras rutas, estudio
vacío) y `tests/browser/browser_study_limit_smoke.py` (Chromium: 1,2 MB subidos por el
`<input type=file>` real, archivo escrito en disco y aviso de 8 MB al pasarse).
