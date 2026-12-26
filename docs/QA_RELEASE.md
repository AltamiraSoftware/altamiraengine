# QA previo al piloto — Altamira Marketing Engine

## Cambios de seguridad y coherencia

- La antigua casilla de medición no basta para activar o cambiar pujas. El operador
  debe declarar los nombres de recursos Ads concretos de leads comprobados; se
  vinculan a cuenta Ads, dominio y configuración GA4/GTM. Una edición de dichos
  campos invalida la declaración. Las declaraciones antiguas requieren reconfirmación.
- El motor contrasta el objetivo de campaña/heredado y todas las acciones
  primarias activas pujables por categoría y origen. Objetivos personalizados,
  datos incompletos, page views, acciones desconocidas y resultados truncados
  bloquean la ejecución. Para puja autónoma, el recuento histórico procede del
  desglose por las acciones aprobadas (no del agregado de conversiones); CPA usa
  el coste completo de campaña. No se afirma que el dato Ads sea un lead recibido
  sin reconciliarlo con los eventos y el registro comercial reales.
- Aislamiento por cuenta de delegaciones e historial: quitar una cuenta no
  borra las conversaciones de otras ni puede revocar permisos de otra cuenta.
- Cualquier turno que consulte referencias externas no confiables (incluidos
  CSV y landings) puede preparar propuestas, no ejecutarlas automáticamente.
  El operador debe revisar el diff y aprobar en el chat. Los aumentos de
  presupuesto siguen exigiendo consentimiento específico; nunca hay eliminación.
- Tras reinicio, APPLYING pasa a REVIEW_REQUIRED, y los turnos RUNNING a
  INTERRUPTED. No se reenvía ninguna mutación; se conserva el resultado anterior.
  Un bloqueo de instancia evita ejecutar dos servidores con la misma carpeta.
- Verificación posmutación más estricta: las campañas se vinculan al ID devuelto,
  las keywords al grupo/campaña solicitado, los presupuestos al recurso vinculado
  y los RSA a su texto completo, recurso y landing. Resultado incierto no es éxito.

## Comprobaciones antes de fusionar

1. Ejecutar `bash scripts/verify.sh`, que copia únicamente archivos de Git
   a un directorio temporal con entorno limpio. No necesita secretos.
2. Instalar Playwright y Chromium en el entorno de pruebas si faltan:
   `python3 -m pip install playwright`, `python3 -m playwright install chromium`.
   Ejecutar `bash scripts/verify_browser.sh`. Puede usarse CHROMIUM_PATH
   con un binario disponible. Esta prueba navega únicamente un servidor local
   sintético, sin consultar cuentas ni aplicar cambios reales.
3. Revisar visualmente escritorio/móvil, foco, contraste y desbordamiento.
   **Pendiente**: el entorno de esta revisión tiene un lanzador Chromium pero
   su binario no está instalado; el smoke se intentó y no pudo iniciar.
4. Antes de probar credenciales reales, cumplir `docs/PREFLIGHT.md`.
   No activar escritura, no publicar GTM, no iniciar revisiones que muten.
5. Con el cliente piloto (Daniela), comprobar la medición real: evento de
   envío/recepción, deduplicación, cobertura de objetivos, permisos y agregados
   comerciales. En Medición copiar los nombres de recurso de las acciones
   comprobadas; en Configuración → Perfil estratégico conservar los IDs
   GA4/GTM, pegar los recursos (uno por línea) y marcar la comprobación
   únicamente cuando se hayan validado. No usar page_view ni clics como leads.
   Si se editan los IDs, guardar primero y confirmar después en un segundo guardado.
6. Repetir con Borja y Diana. Revisar propuestas validateOnly, después decidir
   merge y, separadamente, autorización de piloto de escritura.

No se han consultado ni modificado cuentas Google reales en esta revisión.

## Incidencia del piloto — salida de herramientas como texto (22/12/2026)

- No se interpretan marcadores internos (DSML, llamadas XML, etc.) como comandos.
  Se descarta el mensaje ambiguo completo, se intenta una recuperación nativa
  acotada y, si es necesario, una síntesis nueva sin herramientas. Si no hay
  conclusión válida, se muestra un resumen local parcial de la evidencia.
- La traza registra `provider_protocol` sin almacenar el texto interno defectuoso.
  Una respuesta recuperada se etiqueta `RECOVERED` y no habilita ejecución
  delegada ni ejecución automática desde ese turno; los borradores válidos
  anteriores siguen disponibles para aprobación individual. El histórico no se borra.
- `read_detail` admite `campaign_id` numérico opcional, con filtro GAQL antes de
  los límites de muestra, `days` por defecto 30 y `keywords` como alias explícito
  de `keyword_config`. El informe global `account_goals` no admite dicho filtro.
  La síntesis conserva por separado las evidencias de diferentes campañas, en
  JSON estructurado para no confundir sus IDs con números de teléfono.
- El presupuesto por turno es acotado (hasta 9 lecturas, 6 rondas de herramientas
  y 18 llamadas estructuradas, más síntesis); el motor sigue reutilizando
  consultas duplicadas. Las pruebas utilizan respuestas sintéticas; aún debe
  comprobarse el modelo real del operador.

Repetir en modo solo lectura: «Consulta la configuración, grupos, anuncios RSA
y palabras clave de la campaña Search seleccionada. Distingue configuración de
rendimiento y emite una conclusión en texto. No prepares ni apliques cambios».

## Incidencia del piloto — importes y cobertura de informes (22/12/2026)

- Los valores Ads en micros se convierten en Python a unidades de moneda de
  cuenta antes de enviarlos al modelo. Ejemplo sintético con la misma escala:
  800.000 micros = 0,8 unidades; estimación local a 30,4 días = 24,32.
  Los micros originales siguen en la traza. Los importes calculados por el
  motor se muestran al final de las respuestas cuando existe evidencia de
  presupuesto; no son gasto efectivo ni un límite de facturación de Google.
  No se presupone EUR si la moneda de la cuenta no se ha comprobado.
- `read_detail` admite `offset` y `limit` (1–25) sobre una captura de solo
  lectura del mismo turno. `next_offset` permite avanzar sin otra petición a
  Google, incluso al alcanzar el límite de nuevas lecturas. El total
  capturado, las filas efectivamente mostradas, los huecos por tamaño y un
  posible límite de origen se comunican por separado. Se conservan las
  páginas/periodos separados para la síntesis. No se garantiza inventario
  completo si la fuente alcanzó un límite, se omitió evidencia o no se
  recorrieron todas las páginas.
- La precaptura de anuncios identifica una campaña mencionada inequívocamente
  en el inventario y restringe las consultas posteriores a su ID. La ubicación
  declarada en perfil no demuestra segmentación efectiva; padre pausado e hijo
  habilitado pueden coexistir. Cero conversiones de una ventana no demuestra
  falta de aprendizaje histórico. GSC no certifica el seguimiento de Ads.
- Las restricciones del backend y los permisos existentes no cambian.
  Verificar nuevamente con el proveedor real, en modo solo lectura.

## Piloto — auditoría local independiente del proveedor (22/12/2026)

- En una solicitud de auditoría exclusiva de una campaña, que pida keywords y
  anuncios y diga explícitamente «No ejecutes cambios», el motor identifica
  una sola campaña y consulta configuración, grupos, RSA, rendimiento de RSA,
  criterios de keyword, negativas y moneda. Si el nombre/ID es ambiguo, se
  detiene antes de consultar otros inventarios.
- El motor calcula la cobertura, estados, concordancias, duplicidades de texto +
  concordancia, coincidencias literales de negativas y presupuesto diario +
  estimación a 30,4 días sobre las filas capturadas completas. El límite de Ads
  sigue explícito; una coincidencia literal no demuestra bloqueo. Los informes de
  rendimiento y configuración no se mezclan. No se simula la calidad de anuncios.
- La interpretación de IA es opcional: una única síntesis sin herramientas con
  resumen y muestras acotadas (modelo de respaldo configurado si existe). Si el
  proveedor devuelve `length`, texto vacío o llamadas en texto, el informe local
  sigue disponible en el chat y la traza. No prepara ni valida cambios, incluso
  con escritura habilitada. El resto de flujos conserva los controles anteriores.
- Para otras consultas, la síntesis de recuperación usa contexto más corto y
  conserva los totales locales antes de las páginas de evidencia. No se cambia
  la configuración del proveedor ni las credenciales.

Prueba: «Audita exclusivamente Search_Psicologia_Terapia. Revisa todas las
palabras clave y anuncios. Distingue keywords positivas y negativas, identifica
duplicidades y calcula presupuesto diario y mensual. No ejecutes cambios».

## Piloto — auditoría multicanal y propuestas (23/12/2026)

- Una auditoría explícita en modo solo lectura que incluya Ads, GA4, GTM y GSC
  reúne primero el diagnóstico Ads, medición, captura SEO fechada y CRO si el mapa
  está configurado. No depende de que el modelo elija una fuente. La medición
  reutiliza las lecturas Ads del diagnóstico; GA4 mantiene su propio periodo
  indicado. Cada subconsulta registra cobertura y error independiente.
- Distingue configuración actual de rendimiento histórico; una campaña pausada
  conserva grupos habilitados y gasto de periodos anteriores. Un evento GA4 o
  acción primaria no acredita recepción de un lead. El motor guarda evidencia
  integrada y datasets agregados para recuperar después sin depender del proveedor.
- La IA recibe evidencia acotada y, si se solicita una propuesta, únicamente la
  herramienta de borrador. Se admite un objeto JSON serializado como string una
  sola vez, nunca comandos escritos en prosa. Si el primer borrador es inválido
  se permite una corrección. Se verifica el diff local contra inventario completo
  antes de guardar. No equivale a validateOnly ni a aprobación.
- Si no hay acción sustentada o falla el proveedor, queda la auditoría con su plan
  de revisión local; no se fabrican mutaciones. La orden explícita de solo lectura
  bloquea ejecución delegada o automática aun con opciones UI de ejecución
  activadas. Se eliminan referencias repetidas, no registros.

## Piloto real — objetivos de conversión v26

La captura de medición del 26/12/2026 leyó las 12 fuentes. Google devolvió
`biddable: true` para el objetivo de formulario y omitió el booleano de los
objetivos no pujables. En v26, ambos recursos
[CampaignConversionGoal](https://github.com/googleapis/googleapis/blob/master/google/ads/googleads/v26/resources/campaign_conversion_goal.proto)
y [CustomerConversionGoal](https://github.com/googleapis/googleapis/blob/master/google/ads/googleads/v26/resources/customer_conversion_goal.proto)
declaran `biddable` como bool proto3 sin presence; el
[formato ProtoJSON](https://protobuf.dev/programming-guides/json/) permite
omitir el valor predeterminado false. Las consultas fijas seleccionan ese campo.
El lector v26 normaliza la omisión en objetivos con identidad válida y deja
`biddableSource: proto3_default_v26` como evidencia. No se reinterpretan datos
guardados anteriores, otras versiones, valores nulos explícitos ni respuestas
malformadas. El gate de ejecución y el informe rechazan objetivos vacíos,
duplicados o con categoría/origen/biddability no verificables. La lectura no
certifica leads ni habilita escritura; siguen siendo necesarias la comprobación
del envío, la declaración vinculada del operador y las validaciones de ejecución.

## Auditoría independiente — H-01: persistencia SQLite

Se mantiene `db()` como fábrica de conexiones, porque servicios existentes usan
`closing(db())`. Se cierran explícitamente los contextos transaccionales del
servidor, trabajos de chat y cambios de medición; commit/rollback ocurre antes
del cierre. El arranque bajo `server.lock` activa WAL solo en versiones
corregidas del [fallo WAL-reset](https://sqlite.org/wal.html#the_wal_reset_bug):
3.51.3+ o backports 3.44.6+/3.50.7+ en sus respectivas series.
El piloto comunicó SQLite 3.46.1; conserva su journal actual (DELETE).
Una base ya en WAL con runtime antiguo no se inicia con workers concurrentes.
Cada conexión conserva un timeout de 10 s y
`synchronous=FULL` (durabilidad sobre velocidad), y activa claves foráneas.
El preflight informa del journal mode real sin cambiarlo.

La copia cifrada por SQLite Backup API incluye transacciones confirmadas que
aún estén en WAL. Si la imagen en memoria conserva el encabezado WAL, se
normaliza en memoria con VACUUM antes de cifrar; sin esto, deserialize de
una copia WAL puede fallar. Se añade una regresión con WAL sin checkpoint,
restauración y lectura concurrente (20 lectores y 2 escritores). Guardar
copias cifradas y parar la instancia antigua antes de actualizar. No copiar
solo el .sqlite3 activo ni borrar manualmente sus archivos WAL/SHM.


## Auditoría independiente — H-02 / H-03 / H-11

- Continuidad efímera por objeto de proveedor, modelo y turno, sin persistir
  firmas ni razonamiento. Fixtures nativos para OpenRouter, Gemini compatible
  y reasoning_content (p. ej. DeepSeek). El transporte normal ignora metadatos
  de historial; si los argumentos firmados cambian por redacción, no se reenvían.
  El fallback de síntesis usa contexto limpio sin firmas. Probar cada modelo real
  en el piloto; no se presume compatibilidad universal. Ver documentación:
  https://openrouter.ai/docs/use-cases/reasoning-tokens ,
  https://openrouter.ai/docs/guides/routing/provider-selection ,
  https://ai.google.dev/gemini-api/docs/thought-signatures ,
  https://api-docs.deepseek.com/guides/thinking_mode .
- La parada global persiste en SQLite; el endpoint protegido por el token local
  no espera el bloqueo de mutaciones del motor. El transporte verifica el
  permiso generacional tras reservar cuota y justo antes del envío para
  Ads/GA4 Admin/GTM. No se reserva una segunda mutación al rearmar. Una solicitud
  ya autorizada/reservada para envio no se puede retirar; el resultado incierto
  exige revisión. No se relajan flags ni aprobaciones. Las propuestas se pueden
  seguir preparando y validando sin mutar; las delegaciones y la autorización
  de escritura programada no se restauran.
- La clasificación central de procedencia incluye fuentes conocidas y falla
  cerrada ante nuevas herramientas. Conserva revisión humana para texto
  externo, informes históricos detallados y contexto derivado de esos turnos;
  el botón Limpiar conversación conserva el historial de auditoría pero separa
  el nuevo contexto. El resumen precargado conserva métricas y conteos de errores,
  no mensajes libres de error; el detalle permanece en el registro. Lecturas
  estructuradas de Ads no se bloquean por defecto.
  No constituye garantía contra toda inyección: el motor sigue recalculando
  huellas, cuenta, presupuesto y medición y exige los permisos existentes.
- Regresiones: parada durante espera de cuota, bloqueo de Ads/GA4/GTM y
  transporte sin permiso, validación/lectura permitida, persistencia/rearme,
  HTTP sin esperar mutation_lock, chat detenido y fuente heredada.


## Auditoría independiente — H-04

- Verificar selección focalizada y catálogo completo con `AI_TOOL_ROUTING`
  (focused/full), intención ambigua, solicitud mixta y grupos adicionales.
  Comparar en el piloto el mismo encargo, proveedor/modelo y contexto de cliente
  con ambos modos. Registrar llamadas, bytes, tokens informados, cobertura de
  datos y calidad de respuesta. Menos bytes no demuestra menos tokens facturados.
- No ejecutar herramientas de un grupo recién solicitado en el mismo lote.
  Una llamada no ofrecida se rechaza sin cachear su error como resultado de
  una futura lectura válida. La expansión no concede callbacks ni permisos.
- Alias y argumentos predeterminados en read_detail comparten resultado;
  periodos diferentes siguen siendo evidencia independiente.
  Mantener recaptura anterior y lectura posterior a toda escritura, intactas.
- Historial y memoria persisten completos; la ventana de conversación y los
  módulos opcionales precargados reducen lo enviado al proveedor. Los registros
  omitidos se recuperan mediante herramientas; el análisis de procedencia
  sigue siendo conservador respecto de todo el historial retenido.
- La traza guarda contadores numéricos y grupos, nunca prompts, argumentos
  firmados ni secretos en el evento provider_usage. Cuando falta un contador,
  no se inventa el total. La medición es exacta para el cuerpo JSON del
  transporte; excluye cabeceras, respuestas y otros costes. La compatibilidad
  real y el ahorro en tokens se verifican durante el piloto, no con fixtures.


## Search avanzado — H-07 / H-09 / H-12

- Fixtures: construir operaciones v26 de grupo, criterio y estado RSA, máscaras
  de CPC, creación pausada, comprobación posterior por recurso e identidad;
  rechazo de CPC sin estrategia válida, presupuesto compartido, subidas
  superiores al 20%, valores fraccionarios de céntimo y cuenta diferente.
  No se trata de un límite de gasto real de Google.
- En campaña activa se exige medición declarada y comprobación de objetivos
  en vivo, exposición prevista y, al habilitar, ubicaciones autorizadas y
  Search principal exclusiva. Preparar recursos en campaña pausada no certifica
  leads ni permite activarla. El backend exige confirmación individual del
  fingerprint vigente para CPC, negativas y nuevas habilitaciones; las
  delegaciones de campaña no abarcan estos recursos.
- Las landings de RSA nuevos y habilitaciones de RSA/grupo y las landings
  por grupo de campaña nueva deben devolver HTTP 200 tras redirección dentro
  del dominio. No acredita elegibilidad publicitaria.
- Las negativas de listas compartidas se leen mediante GAQL fijo y se
  incorporan al fingerprint de operaciones relevantes. No se consulta el
  contenido de una lista de otra cuenta ni se modifica ninguna lista.
  Match textual y concordancia conservan diferencias de acentos; una
  coincidencia lexical es un criterio conservador, no una simulación de
  todas las subastas. Comparar en el piloto el inventario real de Google Ads.
- Referencias oficiales contrastadas, API v26:
  https://developers.google.com/google-ads/api/reference/rpc/v26/AdGroup
  https://developers.google.com/google-ads/api/reference/rpc/v26/AdGroupCriterion
  https://developers.google.com/google-ads/api/docs/campaigns/bidding/set-bids
  https://developers.google.com/google-ads/api/reference/rpc/v26/PolicyApprovalStatusEnum.PolicyApprovalStatus
  https://developers.google.com/google-ads/api/reference/rpc/v26/AdGroupAdPolicySummary
  https://developers.google.com/google-ads/api/docs/targeting/shared-sets
  https://developers.google.com/google-ads/api/fields/v26/customer_negative_criterion
- Validar en cuenta de prueba o borrador comercial real, inicialmente
  validateOnly. No crear negativas ficticias para probar (no hay eliminación
  en el motor). La elegibilidad limitada requiere revisión humana en Google.


## H-13 — espacio del cliente

- El panel Contexto y la pestaña seleccionada se cargan al entrar/actualizar.
  Seguimiento (cohortes, aprendizaje, SEO/CRO, revisiones) no consulta sus
  endpoints de panel hasta abrirlo; la memoria y archivos cargan al seleccionarlos.
  Las peticiones concurrentes del mismo panel comparten promesa; invalidar
  mientras carga no refresca una pestaña oculta hasta solicitarla. La protección
  por cliente y generación sigue activa.
- Pendientes equivale a DRAFT, VALIDATED, VALIDATING y REVIEW_REQUIRED de la
  cuenta vigente. No cuenta registros históricos sin cuenta ni estados finales.
  Se puede cambiar a Todas para recuperar resultados y evidencias guardados.
- El formulario guiado ofrece CPC individual, grupo nuevo, estados y negativa
  de grupo, y URL específica por grupo para campaña nueva. La validación y la
  autorización permanecen exclusivamente en backend.
- Pruebas de VM/Node sobre carga perezosa, invalidación concurrente y campos;
  smoke Playwright ampliado para navegador real. En este entorno el wrapper
  Chromium está instalado pero falta su ejecutable, por lo que dicho smoke
  queda pendiente del piloto.


## Reducción de lecturas, privacidad y recuperación (H-10 / H-15 / H-23)

- Fixture de las 20 operaciones Search: mismo fingerprint, operaciones,
  diff y exposición con inventario completo y selectivo. Rechazo de
  inventario de campañas truncado; interrupción del flujo si la campaña
  cambió tras la validación. Una pausa (validar, ejecutar y verificar):
  3 lecturas de configuración en vez de 15; 2 validateOnly y una mutación
  simulada, más lectura de cuenta para moneda. No estima cuotas reales.
- Borrador VALIDATED y atajo explícito: conserva huella aprobada, no
  refresca el diff antes de comparar; relectura y verificación independientes.
- Reutilización de configuración del mismo diagnóstico en auditoría de
  medición; desglose de conversiones se consulta con su periodo original.
- Captura manual: términos crudos presentes solo en respuesta local
  inmediata; no aparecen en nuevo registro SQLite. Históricos intactos.
- Copia de configuración cifrada: contraseña errónea y destino existente
  bloquean; referencias tipadas, no claves ni texto libre; flags de escritura
  y certificación de medición desactivados al restaurar.
- Cifrado SQLite: restaurar a archivo nuevo congela ejecución, revoca grants
  ACTIVE y desactiva schedules sin tocar la fuente ni alterar evidencia pasada.
  Probar en una instancia distinta con credenciales de solo lectura.
- Google Ads validateOnly (v26):
  https://developers.google.com/google-ads/api/reference/rpc/v26/MutateGoogleAdsRequest
  No acredita mutación exitosa ni sustituye lectura posterior.

## Piloto del proveedor — revisión Search con respaldo local

En la instalación del operador, con Daniela seleccionada, prueba en el chat:

> Revisa la optimización en vivo de la campaña 23876520463 durante 12 días. Incluye rendimiento, historial y recomendaciones de Google. Solo lectura.

El motor consulta primero los informes Ads, agrega las ventanas cuando es
necesario y conserva el resultado local en la traza. La interpretación
opcional no recibe herramientas, mensajes históricos ni metadatos de
continuidad. Si la respuesta viene vacía, truncada, con llamadas a
herramientas o si falla el transporte, se prueba una vez el modelo de
respaldo configurado. Si el respaldo tampoco responde, se conserva el informe
de Ads y se explica el fallo. El comando `/revisar-ads 23876520463 12` permite
comparar las mismas fuentes sin contactar al proveedor.

Comprueba que hay una sola captura Ads en cada turno, que la traza distingue
la síntesis del diagnóstico y que no hay propuestas ni ejecución. Para otros
turnos con herramientas, un fallo de continuidad indica en qué fase ocurrió
(captura o reenvío). Las comprobaciones de privacidad siguen activas y no se
registran los metadatos originales. La suite simula proveedor principal y
respaldo; la verificación con OpenRouter real requiere la instalación del
operador y su configuración existente.

Para registrar una certificación técnica de formulario, comprueba los IDs de
la propiedad GA4 y de la acción principal en Medición, abre Perfil estratégico,
guarda la propiedad y selecciona solo la acción de lead comprobada. Si cambias
el ID GA4 o GTM, guarda primero los identificadores y luego confirma la
medición en un segundo guardado. Documenta por separado la atribución Ads
pendiente en las notas o en Memoria. La certificación técnica no demuestra
conversiones pagadas y no habilita delegaciones por sí sola.

## Cierre de la interfaz de propuestas

Una revalidación rechazada devuelve el registro a `DRAFT` y retira el
diff anterior y el botón Aplicar. La interfaz recarga el registro,
muestra una única alerta persistida con el detalle del error y vincula
avisos adicionales por ID y tipo, aunque la lista cambie de orden.

`bash scripts/verify_browser.sh` ejecuta tanto el smoke del espacio de
trabajo como el smoke de propuestas en una copia sintética y sin
credenciales heredadas. Al terminar ambos correctamente, imprime
`QA Chromium: OK`. La prueba de propuestas comprueba también que el
borrador y la alerta se conservan al ir a Tareas.

En Tareas, Pendientes solo contiene propuestas atribuibles a la cuenta
activa. Para consultar históricos sin cuenta, cambia a Todos y activa
la casilla. El smoke verifica el regreso a Pendientes y la ausencia
de botones de ejecución en el registro histórico.
