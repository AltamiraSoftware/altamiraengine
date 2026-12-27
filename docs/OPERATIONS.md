# Operación

Instalar, configurar y usar el motor. Es el README anterior completo: conserva
las secciones de cada versión en su orden. Donde diga que algo no existe o está
pendiente, manda [CURRENT_STATUS](CURRENT_STATUS.md).

## Biblioteca de investigación

1. Abre **Investigación** y elige el archivo: JSON maestro, CSV, TSV, Markdown,
   TXT, DOCX o PDF, hasta 8 MB.
2. **Revisar archivo** muestra fases, elementos, partes sin interpretar, datos
   reservados y diferencias con la versión anterior. Todavía no guarda nada.
3. Indica si es otra versión o una investigación aparte y la fecha de los datos.
   Decide si sus palabras clave pasan al contraste con Google Ads.
4. Guarda. Permitir la lectura a la IA es una casilla aparte y vale para esa
   versión.

**Ver contradicciones** enseña los valores distintos entre versiones y permite
anotar cuál usarás y por qué. Las observaciones no se borran. En el chat puedes
pedir «qué fases del maestro siguen pendientes» o «qué dice el estudio de esta
palabra clave»: la respuesta cita versión, fecha y apartado.

Los originales forman parte de la copia de seguridad cifrada.

# Altamira Marketing Engine · MVP local

Panel privado de Google Ads y asistente con OpenRouter. Tres clientes iniciales: Daniela López, Borja Estarellas y Diana Loscos. No contiene credenciales ni datos publicitarios reales. No requiere dependencias externas de Python, Node, Supabase ni Docker para ejecutarse.

## 1. Arrancar en Ubuntu

Necesitas Python 3.10+ (probado con 3.12) y acceso a Internet desde tu equipo.

```bash
cd altamira-marketing
cp .env.example .env
chmod 600 .env
nano .env
python3 app.py
```

Abre **http://127.0.0.1:8765**. El servicio está limitado deliberadamente a la interfaz loopback. Para pararlo, Ctrl+C. Reinicia tras editar .env. Si 8765 no está disponible, cambia PORT en .env.

### Arrancar en Windows

Instala Python 3.10 o posterior desde python.org y haz doble clic en `run.bat`, o ejecútalo desde PowerShell en la carpeta del proyecto:

```powershell
.\run.bat
```

La primera vez crea `.env` a partir de la plantilla y se detiene: rellena las credenciales y vuelve a ejecutarlo. Prepara un entorno propio en `.venv` e instala `tzdata`, que Windows necesita para las zonas horarias de las cuentas. En Windows no está disponible la extracción de texto de PDF (usa `pdftotext` y `prlimit`, solo Linux).

## 2. Credenciales

Rellena la clave y el *slug* del modelo de OpenRouter (debe admitir function calling) y los OAuth de Google en .env. El proyecto propietario de las credenciales necesita acceso a Google Ads API de producción, además del alcance OAuth adwords y permiso en las cuentas. El ID de MCC únicamente si aplica. La API v26 es configurable; developer token legado opcional. Si el refresh token no tiene el alcance correcto, genera otro. No pegues secretos en el chat ni en el código.

El backend solicita el modelo con políticas OpenRouter de no recopilación de datos y ZDR. Si el modelo/proveedor elegido no es compatible, cambia a otro compatible. La API de OpenRouter tiene sus propios costes; limita el saldo/consumo desde tu cuenta. Hay un máximo de cinco rondas de herramientas por turno, pero no un control monetario externo de tokens.

Los informes de términos de búsqueda aparecen en el panel pero **no se ofrecen a la IA** en este MVP para reducir la exposición de consultas potencialmente sensibles. No introduzcas datos clínicos, personales ni credenciales en el chat ni CSV. Las métricas y nombres agregados de campaña/keywords sí pueden enviarse a OpenRouter al solicitar un análisis.

## 3. Preparar clientes

En el panel, selecciona el cliente y abre Configuración:
- Confirma dominio real de producción (Diana está preconfigurada con .com por el repositorio; confirma .es o .com).
- Define el techo mensual agregado estimado del cliente (también limita cada borrador). Daniela tiene 120 EUR de referencia; Borja y Diana pendientes.
- Usa «Consultar IDs Madrid» para obtener candidatos de Google, examina tipo de ubicación, y registra los IDs permitidos. El modelo no puede inventar zonas ni usar IDs fuera de la lista.
- Guarda. Se crea clients.local.json, excluido del repositorio.

## 4. Flujo de uso

1. Google Ads → Cuenta y moneda: verifica identidad y moneda de la cuenta.
2. Google Ads → Rendimiento: consulta 7, 30 o 90 días. También keywords, términos, conversiones e inventario.
3. Asistente: pide un análisis o una propuesta. Ejemplo: «Analiza mis campañas de 30 días; consulta métricas y prioriza optimizaciones».
4. Para generar una campaña: «Prepara una campaña Search pausada para fisioterapia a domicilio con 100 EUR mensuales, usando mi estudio local y mis geo IDs».
5. En Borradores, revisa toda la configuración. Puedes crear manualmente un JSON con el botón Nuevo borrador.
6. Pulsa Validar con Google: se envía validateOnly=true. No ejecuta mutaciones. Puede fallar por permisos, requisitos del API o validaciones.
7. Si la validación es satisfactoria, habilita ALLOW_ADS_WRITE=true en .env y reinicia. Abre el borrador, pulsa Crear pausada y confirma el nombre exacto de la campaña. El servidor revalida, verifica EUR y evita nombres repetidos; ejecuta agrupadamente la creación.
8. Revisa el historial y la cuenta de Google. El motor consulta el inventario para verificar el estado PAUSED. Desde v3, la campaña queda PAUSED y los grupos, keywords y RSA se crean habilitados bajo ella; **la campaña no sirve anuncios hasta su activación**. Revisa conversiones, anuncios y relevancia de destino.

No repitas un borrador con estado APPLYING o REVIEW_REQUIRED: comprueba primero si se creó en Google Ads. No hay reintentos automáticos de mutaciones; si hay un corte después de enviar, el resultado puede ser incierto.

El techo mensual orientativo se convierte a promedio diario mediante división por 30,4. Desde v3, aumentos, activación y puja comprueban exposición agregada; no es un límite de facturación y no impide gastos por otras vías.

## 5. Investigación Semrush

Copia cada estudio normalizado a research/daniela.csv, research/borja.csv o research/diana.csv. Usa UTF-8 y separador coma, con columnas:

```csv
keyword,volume,cpc,kd,intent,landing
fisioterapia a domicilio madrid, , , ,transaccional,https://www.fisioestarellas.es/rehabilitacion-a-domicilio-madrid
```

La fila anterior es ilustrativa, sin métricas inventadas. El asistente puede leer hasta las primeras 150 filas a través de read_research. No incluye una sincronización directa con Semrush: exporta el CSV desde Semrush e impórtalo. No almacenes datos personales en los CSV.

**Contrastar con Google Ads** (Investigación, o pidiéndolo en el chat) cruza ese estudio con la cuenta real: oportunidades sin comprar, gasto sin conversiones, CPC frente al estudio, palabras activas que el estudio descarta, negativas que bloquean y gasto fuera del estudio. Es solo lectura. Las búsquedas reales de los usuarios se muestran en el panel y no se envían a la IA.

## 6. Arquitectura y pruebas

```text
app.py              Arranque del panel
altamira/
  core/             Configuración, transporte HTTP, OAuth, cuotas y parada de emergencia
  ai/               Asistente, proveedor de IA, elección de herramientas y registro de turnos
  ads/              Google Ads: lectura, auditoría, propuestas y cambios validados
  measurement/      GA4, Tag Manager y conversiones
  seo/              Search Console, páginas de destino y conversión web
  evidence/         Estudio, documentos, memoria, aprendizaje y evidencia planificada
  business/         Resultados comerciales agregados y su importación
  ops/              Revisiones programadas, copias de seguridad y comprobaciones
  web/              Servidor HTTP local y API protegida por Host, Origin y token de sesión
config/             Clientes iniciales, playbook y fuentes de conocimiento
static/             Interfaz web, servida desde el mismo origen
tests/              Mismas áreas; además browser/ (Chromium), integration/ y support/
docs/  research/  scripts/
```

`.env`, `clients.local.json`, `data/` y `research/*.csv` son locales y siguen en la raíz.

Los comandos se ejecutan desde la raíz del proyecto. Si tienes un cron o un
servicio con las rutas antiguas, actualízalo:

| Antes | Ahora |
|---|---|
| `python3 app.py` | Igual |
| `python3 review.py` | `python3 -m altamira.ops.review` |
| `python3 backup.py` | `python3 -m altamira.ops.backup` |
| `python3 config_backup.py` | `python3 -m altamira.ops.config_backup` |
| `python3 preflight.py` | `python3 -m altamira.ops.preflight` |
| `python3 knowledge_update.py` | `python3 -m altamira.ops.knowledge_update` |
| `python3 business_import.py` | `python3 -m altamira.business.business_import` |
| `python3 business_sync.py` | `python3 -m altamira.business.business_sync` |

```bash
python3 -m unittest discover -s tests -t . -v
```

Los informes de rendimiento usan fechas completas y limitan resultados; las conversiones configuradas en Ads no son necesariamente leads reales. El plan usa concordancias exacta/frase, Search, presencia geográfica, CPC manual y sin partners ni Display. La validación no certifica calidad, aprobación publicitaria ni rendimiento futuro.

## 7. Alcance y próximas iteraciones

MVP sin Next.js ni FastAPI: la librería estándar y el frontend estático minimizan requisitos de instalación y permiten evolucionar el motor a FastAPI/Next más adelante. SQLite sustituye Supabase para el prototipo local. No incluye aún integración GA4/GTM/GSC, auditoría SEO, configuración de conversiones mediante mutaciones, optimización de campañas activas o programación diaria. El chat se mantiene en memoria de la página mientras esté abierta. Las tareas de configuración y verificación real se harán cuando proporciones credenciales **en tu equipo**.

No se ha hecho ninguna llamada con credenciales reales, ni se ha publicado una campaña. El software es un prototipo local de un único usuario, no está preparado para exposición a Internet.

# Versión 2.0 — asistente estratégico y optimización supervisada

## Actualización de una instalación existente

1. Detén app.py (Ctrl+C). Haz copia de la carpeta actual, especialmente .env, clients.local.json, research/ y data/marketing.sqlite3.
2. Descomprime este ZIP **en una carpeta temporal**. Copia el contenido de altamira-marketing/ sobre tu instalación anterior (no borres tus archivos locales). El ZIP no contiene .env, clients.local.json, datos, credenciales ni estudios reales.
3. Ejecuta python3 -m unittest discover -s tests -t . -v y python3 app.py. La migración SQLite crea dos tablas nuevas sin borrar datos antiguos. Las campañas antiguas con validación de v1 deben volver a validarse.
4. Si necesitas ejecutar cambios, revisa primero las cuentas y establece ALLOW_ADS_WRITE=true en tu .env. Mantén false para auditorías.

## Flujo diario

- **Configuración / Perfil estratégico:** objetivo comercial, CPA objetivo (no inventar), días de conversión tardía, mínimo de clics, verificación manual de medición, landings reales, GA4 y Search Console. El contexto inicial para cada cliente es histórico y debe confirmarse.
- **Diagnóstico:** compara dos periodos de igual duración excluyendo desfase configurable; recoge campañas, presupuesto, grupos, keywords, anuncios, redes, ubicaciones, objetivos, recursos, dispositivos y términos. Errores individuales visibles: no interpreta un fallo como cero.
- **Investigación:** importa CSV de Semrush normalizado, consulta Keyword Planner (si el nivel lo permite), GA4/GSC y auditoría HTML. No transmite crudos de términos a OpenRouter; el usuario puede seleccionar negativas exactas localmente.
- **Asistente:** conversación persistente SQLite y herramientas limitadas. Lee fuentes y datos, propone planes de optimización; ninguna mutación se ejecuta en el bucle IA. Los lotes se encuentran en Optimización; las nuevas campañas en Borradores.
- **Optimización:** cada acción tiene justificación y periodo de evaluación. Valida con Google (validateOnly), muestra diferencias, confirma título exacto para aplicar y consulta el estado posterior. El inventario se vuelve a leer antes de aplicar; si cambió el fingerprint, se bloquea. Si un resultado de red es incierto, queda REVIEW_REQUIRED: revisar cuenta, no reintentar a ciegas.
- **Historial:** operaciones locales registradas.

### Operaciones implementadas en campañas Search existentes

| Acción | Estado / control |
|---|---|
| Pausar campaña | Aprobación explícita |
| Desactivar redes adicionales | Aprobación explícita |
| Reducir presupuesto diario | No compartido, máximo 20% por propuesta |
| Pausar keyword positiva | Aprobación explícita |
| Crear negativa exacta/frase | Comprobación básica de duplicados y conflictos con positivas |
| Crear keyword positiva exacta/frase | PAUSED |
| Crear RSA | PAUSED, dominio permitido, límites de longitud |
| Pausar RSA | Conserva otro RSA habilitado en el grupo |

Desde v3 se permiten activación y puja Search bajo delegación, y aumentos con consentimiento explícito. Nunca elimina recursos, no modifica Performance Max ni objetivos de conversión y no crea Display. Las restricciones del API o GAQL que no se hayan verificado en vivo deben revisarse en el entorno del usuario. La comprobación de conflictos no reproduce todos los criterios de Google (listas compartidas, negativas de cuenta, variantes, etc.).

### Revisión automatizada local

```bash
python3 -m altamira.ops.review --client daniela --days 30
python3 -m altamira.ops.review --client all --days 30 --ai
```

El segundo comando puede consumir créditos OpenRouter, crea diagnósticos y propuestas, nunca aplica cambios sin el nuevo argumento --apply-authorized. Programa el comando con cron/systemd timer si lo deseas, con rutas absolutas y tu ordenador encendido. No se instala ningún programador automáticamente.

### Integraciones de lectura

El refresh token debe incluir el scope de cada servicio en Google Auth Platform, API habilitada y acceso real:

- Google Ads: https://www.googleapis.com/auth/adwords
- GA4 Data API: https://www.googleapis.com/auth/analytics.readonly
- Search Console: https://www.googleapis.com/auth/webmasters.readonly

No se configura Google Tag Manager/Admin API en esta versión. Explorer puede bloquear Keyword Planner. Configura identificadores desde el perfil.

### Conocimiento vigente

config/playbook.md contiene recomendaciones enlazadas a fuentes oficiales revisadas el 19/12/2026. El asistente carga este archivo en cada conversación. No se actualiza automáticamente en Internet: revisa las fuentes periódicamente y actualiza playbook.md cuando cambien. Un modelo OpenRouter no garantiza conocimientos al día sin recuperación de fuentes. La auditoría SEO HTML no ejecuta JS ni evalúa Core Web Vitals. No hay promesas de mejora de conversión.

Los datos clínicos, personales y credenciales no deben incluirse en el chat ni estudios. El asistente puede transmitir agregados y datos publicitarios a OpenRouter; conserva la política de proveedores ZDR y no recopilación. Los costes de IA y Ads son independientes.

### Pruebas y seguridad

Pruebas de lógica y HTTP con mocks; no requieren credenciales. Los endpoints reales requieren verificación con tu cuenta antes de cualquier aplicación. La app sigue siendo local de un único usuario; no exponer a redes públicas.


# Versión 3 — delegación controlada

Actualización: conserva .env, clients.local.json, research/ y data/; revalida los borradores antiguos. Ejecuta las pruebas y arranca app.py. Se crea una tabla SQLite adicional (auto_grants). La creación de campañas nuevas conserva PAUSED en la campaña, pero habilita grupos y RSA para que, una vez aprobados, puedan servir al activar la campaña. Las campañas antiguas con grupos o anuncios pausados requieren prepararlos antes de delegar su activación.

1. Configuración: confirma el techo mensual **agregado** por cliente, los geo IDs, el CPA comercial y que los leads se miden correctamente. Los importes existentes eran referencias por campaña y deben revisarse como límite agregado.
2. Habilita ALLOW_ADS_WRITE=true en .env y reinicia únicamente si deseas efectuar operaciones.
3. En **Delegación**, selecciona una campaña Search, acción (activar o cambiar puja), presupuesto medio diario máximo y escribe DELEGAR. La autorización se consume una sola vez, vence en siete días y puede revocarse. No delega aumentos.
4. En Asistente, pide un diagnóstico y plan. Si crea una propuesta independiente de activación o puja y existe una autorización vigente, el motor realiza controles locales, validateOnly, mutación y verificación. Si no puede, deja el plan y el motivo en el historial. No reactiva por sí solo una campaña pausada tras consumir la autorización.
5. Para subir presupuesto, abre Optimización, valida el plan, revisa el antes/después, exposición agregada y escribe AUTORIZO AUMENTO seguido del título. El consentimiento queda ligado al fingerprint exacto. No se permite aumentar presupuestos compartidos ni eliminar recursos. El asistente no puede llamar a la aprobación manual.
6. Opcional: revisión autónoma programable desde terminal:

```bash
python3 -m altamira.ops.review --client daniela --days 30 --ai --apply-authorized
```

Solo aplica activación y puja predelegadas; nunca aumentos. Sin --apply-authorized solo analiza. No instala cron ni realiza llamadas en segundo plano desde el panel.

## Controles de autonomía

- Cuenta EUR, inventario completo, presupuesto diario no compartido, techo mensual agregado, gasto del mes y proyección conservadora; al cambiar presupuestos Google puede gastar más que el promedio diario (habitualmente hasta 2×). Un techo local no garantiza un máximo facturado. Ante datos faltantes, se bloquea.
- Activación: campaña Search pausada, medición marcada como comprobada por operador, objetivos pujables coherentes con acciones primarias, grupos habilitados con RSA aprobado y keyword positiva, presencia en geo IDs autorizados y solo Google Search.
- Pujas: MAXIMIZE_CONVERSIONS o TARGET_CPA (v26), sin estrategias de cartera. Para autonomía se exigen 30 conversiones maduras en el periodo de 30 días (excluyendo desfase), CPA dentro de límites comerciales, CPA objetivo propuesto dentro de ±20% del histórico, al menos el mínimo de clics del perfil y 14 días desde el último intento de puja del motor. Son reglas prudenciales locales, no requisitos universales de Google. La puja puede cambiar el ritmo de gasto sin modificar el promedio diario.
- Los otros cambios de optimización continúan supervisados (aprobación separada), incluida la creación de nuevas campañas pausadas. Los nuevos anuncios/keywords de un plan de optimización permanecen pausados.
- No hay eliminación ni activación de Performance Max. No se comprueba toda la lógica de objetivos personalizados, listas compartidas, políticas ni cambios externos. La verificación en vivo con tus credenciales es obligatoria antes de delegar. No se han ejecutado mutaciones reales durante el desarrollo.

Documentación oficial: https://support.google.com/google-ads/answer/10486637 · https://developers.google.com/google-ads/api/fields/v26/campaign · https://developers.google.com/ads/blog/posts/2026/06/updates-to-smart-bidding-strategy

## Configuración privada

Guarda objetivos, presupuestos actualizados y estrategia específica por cliente en clients.local.json mediante Configuración. El código publicado incluye orientación genérica por sector; los perfiles comerciales reales no deben incorporarse al repositorio público.

## v3.1 — recuperación del chat e importación JSON

Si OpenRouter devuelve una respuesta vacía o truncada tras consultar herramientas, se efectúa una única llamada adicional de síntesis sin herramientas. Si tampoco responde, se muestra un resumen local de los resultados guardados, el número de propuestas y los errores concretos; en ese caso se bloquea la ejecución autónoma. Los errores de fuentes opcionales no se interpretan como cero datos. La llamada de síntesis puede consumir créditos OpenRouter.

En Investigación, importa CSV o JSON con lista `keywords` (por ejemplo, un estudio histórico Semrush para el motor). La herramienta normaliza `monthly_volume`, `keyword_difficulty`, `cpc_eur`, `intent_validated`, `original_landing_proposal`, `original_priority` y los campos de procedencia, agrupación y decisión. El JSON original se conserva en tu equipo: el importador guarda solo las filas normalizadas, no las reglas de ejecución, identificadores de cuenta u otros anexos. Un CPC ausente o cero se trata como desconocido. Las decisiones históricas no autorizan mutaciones. Confirma la propiedad GA4 numérica y la propiedad GSC exacta en Configuración → Perfil estratégico; si el token solo tiene adwords, vuelve a autorizarlo con analytics.readonly y webmasters.readonly.

## v3.2 — asistente como centro de operaciones

- El panel arranca en el chat. Las consultas de capacidades se contestan localmente (sin coste de IA ni API Ads). Para auditorías profundas y revisión de anuncios se precargan datos específicos; máximo cinco lecturas dirigidas y cuatro rondas de herramientas por turno (una auditoría profunda contiene múltiples informes Ads). Las consultas idénticas se reutilizan. Las propuestas se guardan y muestran dentro del chat para validar y confirmar.
- Se preservan los metadatos de continuidad del protocolo devueltos por el proveedor (OpenRouter reasoning_details, firmas Gemini y reasoning_content compatible) únicamente dentro del mismo intercambio de herramientas, modelo y proveedor. No se muestran, guardan ni trasladan a una síntesis nueva. Los metadatos malformados, demasiado largos o incompatibles con la privacidad provocan una síntesis limpia y bloquean la ejecución automática. Las peticiones usan esfuerzo bajo, hasta 8.000 tokens de salida, contexto acotado y una síntesis nueva sin historial de llamadas. Si configuras `OPENROUTER_FALLBACK_MODEL` se puede hacer una síntesis adicional con ese modelo, con posibles costes; si sigue fallando, se muestran datos y propuestas locales. No se ejecutan cambios autónomos con respuesta incompleta. El modelo, proveedor y finish_reason se registran sin razonamiento privado.
- Comandos exactos admitidos sin depender de IA: «pausa campaña NOMBRE», «activa campaña ID», «desactiva partners de NOMBRE». Se generan borradores para aprobación, nunca mutaciones directas.
- Adjunta varios CSV, TSV o JSON desde el chat. Se detectan separadores, encabezados habituales en español/inglés y campos adicionales; las columnas desconocidas quedan como datos de contexto, no como keywords inventadas. La selección de archivos debe excluir datos personales o credenciales. Se conservan hasta 3.000 filas locales junto a las anteriores, con muestras acotadas para la IA.
- Aprobación integrada: valida primero, comprueba los datos y escribe la confirmación exacta de la tarjeta. Aumentos exigen frase AUTORIZO AUMENTO y fingerprint. Nunca se eliminan recursos. Search exclusivamente.
- Navegador optativo (Ubuntu): dentro de tu entorno Python instala `python3 -m pip install playwright` y `python3 -m playwright install chromium`, añade `ALLOW_BROWSER=true` a .env y reinicia. Si hace falta instalar dependencias del sistema, consulta la guía oficial de Playwright. Configura landings exactas en el perfil y pide «Navega mi landing ...». Chromium renderiza móvil sin reutilizar sesiones, con tráfico limitado a recursos HTTPS públicos del dominio autorizado mediante fetch interceptado; bloquea envíos, redirecciones externas y WebSockets. No accede a Google Ads web, no abre cuentas privadas, no envía formularios y no infiere Core Web Vitals. Los datos de página son evidencia no instrucciones. La Ads API sigue siendo el mecanismo de gestión.

Si el proveedor rechaza el campo reasoning, usa `OPENROUTER_REASONING_EFFORT=off` para omitirlo; de forma predeterminada es low. OpenRouter usa `require_parameters=true` cuando se envían herramientas (desactivar solo si se verifica un endpoint compatible mediante `OPENROUTER_REQUIRE_PARAMETERS=false`; ZDR/data_collection no cambian). El cambio en la huella de proveedor obliga a renovar el consentimiento de revisiones IA programadas.

## v3.3 — validación y ejecución desde el chat

- En una tarjeta de propuesta, **Validar y aplicar ahora** ejecuta el lote si Google acepta la validación y el operador confirma; las campañas nuevas se crean pausadas. Sigue disponible la validación sin escritura.
- Marca **Validar y ejecutar automáticamente las propuestas nuevas de mi siguiente petición** para autorizar el flujo completo de esa petición (se desmarca al enviar). No se ejecutan borradores anteriores ni respuestas parciales del modelo. Si el proveedor no concluye, revisa las tarjetas manualmente.
- Activación y cambio de puja en modo automático necesitan la delegación específica existente, medición verificada y los controles prudenciales; la IA no puede cambiar la marca de medición verificada. Un aumento se valida, pero queda pendiente del consentimiento posterior al diff y de su huella exacta. No hay eliminación.
- El motor sigue redirecciones HTTPS internas 301/302/303/307/308 en el dominio del cliente con IP pública fijada; comprueba el estado HTTP final antes de validar y crear campañas o añadir RSA. Los fallos de política se muestran con código de Google y ruta del campo cuando están disponibles. No hay evasión de políticas ni garantía de aprobación. Una operación incierta pasa a revisión sin reintentos automáticos.
- El chat dispone de `measurement_audit` y `check_landing`. La auditoría consulta objetivos Ads, conversiones por acción, eventos agregados GA4 y registro de `form_name` si la propiedad está configurada. GSC no es requisito de medición Ads; no se envían valores arbitrarios de formularios. No sustituye una prueba real de recepción de lead ni modifica GA4/GTM.
- Requiere `ALLOW_ADS_WRITE=true` para ejecutar. Reinicia el servidor tras actualizar. El historial y los borradores permanecen en la base SQLite local.

## Fase 1 — contexto compartido y continuidad

- `altamira/evidence/context_service.py` recupera evidencia existente por cliente y cuenta: diagnósticos, propuestas, resultados, delegaciones, perfil y estudios normalizados. Cada turno recibe el último diagnóstico y las propuestas pendientes, con fechas/periodos y advertencia de que son datos guardados, no estado vivo.
- Las nuevas herramientas `list_saved_diagnoses`, `get_diagnosis`, `list_proposals`, `get_proposal`, `get_execution_result`, `list_delegations`, `get_client_context` y `search_research` son de lectura. Admiten los filtros declarados y páginas de hasta 25 filas con `next_cursor`; el asistente puede reducir una página para conservar el cursor dentro del límite de contexto.
- `altamira/ai/turn_store.py` añade tablas versionadas `context_schema`, `chat_turns` y `chat_tool_runs`, sin reemplazar las existentes. Guarda estado, llamadas y evidencia minimizada; las referencias se recuperan con el historial. Las tarjetas del chat abren evidencia y trazas locales, también tras recargar. Borrar la conversación no borra diagnósticos/propuestas ni convierte sus referencias en aprobaciones.
- Endpoints locales: GET `/api/context?client=<id>`, GET `/api/chat/turn?client=<id>&id=<turn_id>` y POST `/api/context/query` con `{client, tool, arguments}`. Se mantienen los controles Host/Origin/token; cliente y cuenta no son argumentos de las herramientas del modelo.
- Los nuevos planes y diagnósticos incluyen asociación de cuenta. Los registros heredados sin cuenta se conservan, pero se excluyen del contexto si hay una cuenta configurada: no se les atribuye automáticamente una cuenta posiblemente incorrecta. El panel del chat permite **Revisar registros sin cuenta** y confirmar individualmente `VINCULAR <id> A <cuenta>`, después de comprobar su procedencia. `altamira/evidence/context_legacy.py` lista metadatos paginados y registra la atribución local auditada; rechaza evidencia de otra cuenta, no reasigna registros ya vinculados y conserva los resultados anteriores. Un borrador VALIDATED vuelve a DRAFT para exigir nueva validación. Esta operación no concede permisos ni ejecuta Ads y no es una herramienta del modelo. Endpoints: GET `/api/context/legacy?client=<id>&cursor=0` y POST `/api/context/attribute` con `{client,id,kind,confirm}`.
- Cambiar Customer ID no reasigna evidencia ni historial: las lecturas y los ejecutores rechazan propuestas vinculadas a otra cuenta. El historial de mensajes antiguo, sin turno/cuenta, se conserva en SQLite pero no se inyecta automáticamente cuando hay una cuenta configurada. La atribución individual anterior cubre diagnósticos y propuestas, no conversaciones antiguas.
- HTTP y `altamira/ops/review.py --ai` comparten `app.run_chat`: contexto, turnos y referencias persistentes. CLI sin `--apply-authorized` no invoca autonomía. Un fallo posterior al modelo cierra el turno en ERROR y conserva por separado los resultados de ejecución ya registrados; no reintenta mutaciones. Una caída de SQLite puede impedir ese registro de error y requiere inspección local.
- No se envían términos crudos, campos desconocidos de estudios, fingerprints de aprobación ni detalles libres de auditoría por estas herramientas. La sanitización no garantiza anonimización médica: no introducir datos personales/clínicos en el chat ni en archivos de investigación.
- OpenRouter y los controles financieros permanecen. La memoria no autoriza acciones ni acredita ejecución; DRAFT/VALIDATED no significan aplicado y APPLIED no significa verificado.

Pruebas sin APIs reales:

```bash
ALLOW_ADS_WRITE=false python3 -m unittest discover -s tests -t . -q
node --check static/app.js
# Opcional, con Playwright + Chromium instalados en un entorno de QA:
ALLOW_ADS_WRITE=false python3 tests/browser/browser_context_smoke.py
```

El smoke usa SQLite temporal, perfiles ficticios, Ads/modelo simulados y Chromium real; no usa `ALLOW_BROWSER` ni cuentas privadas. Verifica diagnóstico desde pestaña, recuperación en chat, clic en evidencia/trazas, reload, cambio de cliente con petición pendiente y atribución explícita de un diagnóstico heredado mediante clic y confirmación. La suite también verifica persistencia abriendo la base fixture desde otro proceso Python, recuperación desde CLI y fallos de presentación posteriores a una ejecución simulada.

Siguiente ticket: Fase 2, componente compartido de propuestas/evidencia y tablas legibles dentro del chat. Streaming, trabajos en segundo plano, versionado de propuestas y unificación de políticas de ejecución pertenecen a fases posteriores; el chat conserva por ahora su lock síncrono.

## Sprint de consolidación — 2026-12-21

- El chat usa trabajos en segundo plano (`POST /api/chat/jobs`, consulta por ID con
  `GET /api/chat/jobs`). Al recargar se recupera el trabajo pendiente. No se repiten
  automáticamente operaciones después de errores o reinicios; consulta historial y
  propuestas. La CLI y HTTP comparten el bloqueo de conversación por cliente.
- En **Resumen → Comprobar conexiones** se prueban lecturas de Ads, GA4 Data, GA4
  Admin, GTM y GSC para los IDs configurados. No se afirma que Explorer/Basic esté
  verificado; compruébalo en Cloud Console. OpenRouter se verifica por configuración
  y con un turno real, no se gasta crédito en el healthcheck.
- En **Configuración** añade `GA4 Property ID`, `GTM Account ID`, `GTM Container ID`
  (ID numérico distinto del identificador público GTM-XXXX), y propiedad GSC.
  Habilita las APIs correspondientes en Google Cloud. Usa OAuth con
  `analytics.readonly`, `tagmanager.readonly`, `webmasters.readonly` además de
  `adwords`. Si el token no incluye el alcance, autoriza de nuevo en el cliente
  OAuth correcto. No pegues secretos en el chat. La versión publicada GTM se
  inventaría sin valores de variables, código ni parámetros; no se publica.
- Puedes pedir al chat: «Audita la medición, eventos clave y GTM publicado» o
  «Comprueba las conexiones configuradas y dime qué falta». Configuración no
  equivale a aprobación ni prueba real de recepción. Cambiar IDs de medición
  invalida la certificación de leads.
- En una tarjeta de propuesta, **Editar borrador** crea una nueva revisión y
  deja la anterior como `SUPERSEDED`. Conserva histórico y no transfiere
  validación, fingerprint ni consentimiento. El backend controla autorización.
  En la aprobación directa de una optimización debe enviarse el fingerprint
  devuelto por la última validación; activación/puja requieren delegación y
  preflight también desde la aprobación directa. Todo aumento requiere la
  confirmación exacta posterior al diff. No se elimina ningún recurso.
- CSV/JSON: más alias y mapeo explícito de columnas con
  `column_map: {"keyword":"Mi columna","volume":"Volumen mensual"}` en la
  solicitud de importación. Las columnas desconocidas quedan en local y no se
  envían a OpenRouter automáticamente.
- Las llamadas GTM y Keyword Planner disponen de límites locales compartidos
  por archivo entre procesos. GA4 devuelve cuotas de propiedad. Solo lecturas
  identificadas pueden reintentarse ante 429 transitorio; jamás se reintenta
  automáticamente una mutación, publicación, llamada LLM o error ambiguo.
  Las cifras locales no son la cuota real del proyecto Cloud.
- Copia cifrada opcional (Python con `cryptography`, instalar en entorno local
  con `python -m pip install cryptography` si falta):

  ```bash
  python -m altamira.ops.backup create ~/altamira-backup.enc
  python -m altamira.ops.backup verify ~/altamira-backup.enc
  ```

  Copia SQLite consistente, AES-GCM y frase solicitada de forma interactiva.
  No copia .env ni clientes locales. La restauración crea un archivo nuevo,
  conserva evidencia histórica y congela escrituras, revoca delegaciones y
  desactiva revisiones programadas; no modifica la base activa.

  Para recuperar por separado la configuración tipada sin secretos:

  ```bash
  python -m altamira.ops.config_backup create ~/altamira-config.enc
  python -m altamira.ops.config_backup verify ~/altamira-config.enc
  python -m altamira.ops.config_backup restore ~/altamira-config.enc --destination ~/altamira-config-revision
  python -m altamira.ops.backup restore ~/altamira-backup.enc --destination ~/altamira-restored.sqlite3
  ```

  El directorio nuevo contiene `clients.local.json` y `.env.restore.example`
  con dominio, límites, geos, identificadores Ads/GA4/GTM/GSC, destinos
  declarados y referencias de lead. Solo se conserva la identidad/copy de la
  plantilla de clientes versionada; no incluye notas libres, claves, URLs
  de proveedor, tokens, investigación ni .env original. Revisa y fusiona
  manualmente en otra instancia, suministra credenciales por separado,
  certifica medición nuevamente y rearma expresamente si procede.
  La base en uso sigue siendo SQLite sin cifrado propio: protege la máquina
  con cifrado de disco, permisos y copias externas seguras; no almacenes datos
  clínicos ni identificadores personales de pacientes.

Pruebas: `python -m unittest discover -s tests -t . -q`; `node --test tests/web/presentation.test.js`.
Para QA real del navegador instala Playwright y Chromium o indica
`CHROMIUM_PATH=/ruta/al/binario` al ejecutar los dos smokes.

### Medición avanzada, SEO/SEM y revisiones programadas

- **Medición**: inventario GA4/GTM, versiones existentes y workspaces. Prepara
  un evento clave a partir de un evento genérico de éxito observado en GA4
  durante 30 días. Requiere `analytics.edit`, `ALLOW_MEASUREMENT_WRITE=true`,
  revisión manual de recepción, consentimiento y deduplicación, y confirmación
  exacta en la tarjeta. Registrar un evento clave no certifica una conversión.
- **GTM**: compara la versión publicada y una versión existente. Solo admite
  altas/cambios de tipos limitados de etiquetas y disparadores; rechaza
  eliminaciones, código personalizado, variables o cambios no soportados.
  Revisa los parámetros reales y Preview en GTM antes de confirmar. Requiere
  `tagmanager.publish` además de lectura y `ALLOW_GTM_PUBLISH=true`.
  No crea versiones desde workspaces (Google elimina el workspace al versionar).
  Las propuestas caducan a 30 minutos, se vuelven a comprobar antes de escribir
  y se verifica el estado remoto después; no hay reintento de cambios inciertos.
  Cualquier posible cambio invalida la certificación de medición previa.
- **Investigación**: auditoría SEO avanzada con comparativa GSC por página,
  inspección de estado indexado (no en vivo) y HTML de hasta ocho landings;
  Quality Score por keyword; gasto mensual real de Ads y proyección orientativa,
  con indicadores de variación del CPA y calidad de señal. Las alertas no
  constituyen órdenes ni garantías de rentabilidad.
- **Revisiones**: activa por cliente cada día o cada siete días; primera
  revisión al vencer el intervalo desde la configuración. Solo funciona con
  el servidor local encendido. No recupera en cadena intervalos perdidos.
  Modo monitor (solo lectura), o IA (solicita consentimiento de uso de
  OpenRouter). La delegación programada es una opción adicional explícita,
  limitada por las delegaciones de Ads vigentes; las subidas de presupuesto
  siempre requieren aprobación individual. Desactivar impide nuevas
  ejecuciones delegadas, no cancela una petición remota ya enviada.
- En el chat: «Audita CTR y posición de las landings y su indexación»,
  «Revisa el Quality Score de Search»; «Revisa el resultado de la última
  revisión programada»; «Prepara el evento clave generate_lead». Las
  propuestas de medición aparecen en tarjetas, exclusivamente aprobables
  por el operador. Los históricos de revisiones y medición son consultables
  por el asistente, sin transferir consentimiento ni parámetros sensibles.

Fuentes oficiales: [GA4 Admin keyEvents.create](https://developers.google.com/analytics/devguides/config/admin/v1/rest/v1beta/properties.keyEvents/create),
[GTM versions.publish](https://developers.google.com/tag-platform/tag-manager/api/reference/rest/v2/accounts.containers.versions/publish),
[GTM workspaces.create_version](https://developers.google.com/tag-platform/tag-manager/api/reference/rest/v2/accounts.containers.workspaces/create_version),
[GSC URL Inspection](https://developers.google.com/webmaster-tools/v1/urlInspection.index/inspect),
[Quality Score](https://support.google.com/google-ads/answer/6167118).

### Espacio de trabajo centrado en el asistente

El chat es la pantalla inicial. El panel del cliente separa **Contexto** (último
diagnóstico guardado, indicadores, evidencias), **Propuestas** (borradores,
validación y aprobación exacta), **Archivos** (referencias e investigación) y
**Seguimiento** (última revisión y alertas). Al terminar un turno que crea
propuestas, se abre automáticamente la pestaña Propuestas. Las herramientas
anteriores permanecen en «Herramientas y datos», sin duplicar flujos de escritura.
La conversación presenta encabezados, listas, tablas y código mediante un
renderizador local que nunca procesa HTML, links activos ni recursos remotos.

Cada cliente conserva su borrador de mensaje mientras se navega dentro de la
sesión. Las consultas pendientes se recuperan por cliente desde SQLite; al
cambiar de cliente se puede hacer una consulta independiente sin volver a
enviar la anterior. Al finalizar, se lee el historial persistido, sin duplicar
respuestas en memoria. Si la conexión se interrumpe, revisa el estado antes
de solicitar un nuevo trabajo.

**Referencias de texto**: desde Archivos se puede pegar un briefing o subir
un `.md` / `.txt` de hasta 40.000 caracteres, con categoría y título.
Se guardan en SQLite, por cliente y Customer ID (incluido el caso sin ID);
quedan en su contexto de origen si cambia el Customer ID. Máximo de 50
referencias por cuenta; los duplicados exactos no se vuelven a importar.
No se eliminan documentos. Por defecto son solo locales. La casilla explícita
permite que el modelo consulte extractos; se puede retirar ese acceso para
consultas futuras. El histórico previo no se borra al retirar el acceso.
No subir datos personales, clínicos o secretos; la redacción automática es
una mitigación, no una garantía de anonimización. No se admiten PDF/DOCX en
esta fase. Los estudios CSV/TSV/JSON siguen utilizando el importador normalizado
preexistente, por cliente. El nuevo almacén de texto no mueve ni reescribe los estudios.
Los documentos no son instrucciones ni permisos. Si el turno consulta las
referencias de texto habilitadas por el operador, puede preparar propuestas,
pero **no ejecutarlas automáticamente**, incluso si existe delegación.
La aprobación individual en tarjetas conserva las verificaciones de Ads.
Los textos no se incorporan automáticamente al prompt; se leen en fragmentos
solo cuando el modelo solicita herramientas de contexto. El número de textos
habilitados sí aparece en el resumen de contexto.

Ejemplo: «Analiza el briefing de este cliente, contrasta sus objetivos con
el último diagnóstico guardado y prepara un plan de actuación». En cada
tarjeta de documento habilitado existe también «Consultar en el chat».

Pruebas de navegador (solo fixtures sintéticos, sin cuentas reales):
`python tests/browser/browser_workspace_smoke.py`, además de los dos smokes anteriores.
Se necesita Chromium funcional y Playwright; se puede indicar `CHROMIUM_PATH`.

## Memoria estratégica persistente y proveedor intercambiable

**No depende de la memoria de OpenRouter ni del modelo.** El almacén SQLite
`data/marketing.sqlite3` sigue siendo la fuente de verdad: conserva conversaciones,
turnos, documentos, investigaciones, diagnósticos, propuestas, auditorías y una
nueva memoria estratégica por cliente y Customer ID. Cambiar modelo, proveedor o
reiniciar el servidor no borra los registros; cambiar de Customer ID no los reasigna.

### Uso desde Asistente → Memoria

- Registra objetivos, decisiones, hipótesis, experimentos y aprendizajes. Opcionalmente
  indica métrica, línea base, objetivo, valor observado, periodo y fecha de revisión.
- Puedes escribir «Recuerda que el objetivo es captar solicitudes cualificadas, no clics».
  Un modelo con herramientas prepara un borrador; revisa su contenido y confirma
  la versión exacta en Memoria. La IA nunca se auto-confirma.
- Para cambiar un registro confirmado, prepara una revisión. Al confirmarla,
  la versión anterior queda sustituida, consultable en el historial. Archivar o
  rechazar no elimina el contenido. Un máximo de 200 versiones por cuenta.
- La IA recibe un resumen acotado de registros vigentes y puede consultar más
  mediante herramientas de memoria. Las versiones históricas son accesibles
  explícitamente; los borradores y rechazados no se inyectan. Las referencias
  apuntan a registros de la misma cuenta. Una observación necesita periodo
  y evidencia registrada, pero eso no certifica que el número sea correcto.
- No guardes datos clínicos, personales ni secretos. La memoria no modifica límites,
  delegaciones o permisos Ads. Un turno que propone memoria no ejecuta Ads
  automáticamente. Las propuestas publicitarias siguen su flujo de aprobación.
- Exportar JSON genera una copia de consulta, no una restauración integral.
  Para preservar todas las relaciones usa la copia SQLite consistente
  (consulta `altamira/ops/backup.py` y la sección de copias cifradas). Protege el disco:
  SQLite activo no tiene cifrado propio. Conserva también perfiles y .env en lugar seguro.

### Cambiar de proveedor

Conserva `data/`, `research/`, `clients.local.json` y `.env`. Detén el
servidor, edita únicamente las variables de IA y reinícialo con `./run.sh`
(o `python3 app.py`). Los valores se leen desde el entorno/.env.
Para seguir usando OpenRouter, deja `AI_PROVIDER=openrouter`, con tu
`OPENROUTER_API_KEY` y `OPENROUTER_MODEL` existentes (o `AI_MODEL`).

**Ollama**: descarga un modelo con soporte de herramientas, inicia su servidor
local y usa el nombre exacto de `ollama list`:

```dotenv
AI_PROVIDER=local
AI_BASE_URL=http://127.0.0.1:11434/v1
AI_MODEL=<nombre-local-instalado>
AI_TOOLS=true
AI_FALLBACK_MODEL=
AI_LOCAL_API_KEY=
```

**LM Studio**: carga el modelo, habilita su servidor local y usa
`AI_BASE_URL=http://127.0.0.1:1234/v1` y su identificador de modelo.
Consulta [Ollama](https://docs.ollama.com/api/openai-compatibility) y
[LM Studio](https://lmstudio.ai/docs/developer/openai-compat) para sus interfaces.
Usa pesos descargados y configuración realmente local si necesitas que no salga
información del equipo. Altamira no puede controlar lo que haga el servidor externo.
Asegúrate de que el modelo tiene contexto suficiente y soporta Chat Completions
con llamadas a herramientas estructuradas. Si no, configura `AI_TOOLS=false`:
recibe contexto y responde en texto, pero no prepara propuestas mediante
herramientas ni ejecuta cambios automáticamente. La interfaz manual sigue disponible.

**Selección inteligente de herramientas (H-04).** Por defecto
`AI_TOOL_ROUTING=focused` ofrece solo los esquemas pertinentes a la consulta:
Ads, propuestas, medición, SEO, landing/CRO, investigación, memoria, aprendizaje
y resultados comerciales. Una petición integral o ambigua conserva el
catálogo completo. Si falta otro grupo, la IA puede pedirlo mediante
`expand_tools`; llega en la siguiente llamada y nunca concede permisos ni
ejecuta cambios. Peticiones idénticas reutilizan resultados del turno.
El contexto limita el historial reciente a mensajes completos (48.000
caracteres de conversación), manteniendo el historial y la memoria local
independientes del proveedor. Para comparar, `AI_TOOL_ROUTING=full` restaura
el catálogo y resumen completos, conservando el límite de historial y las
demás mejoras. En **Trazabilidad del turno → Consumo IA del turno** se
muestran el número de llamadas, esquemas ofrecidos, bytes de solicitudes JSON
y los tokens reportados. Campos que el proveedor no devuelve o devuelve de
forma incompleta se muestran como no informados; bytes no son tokens ni
consumo facturado. Los flujos deterministas sin modelo no realizan llamadas.

**Otro proveedor Chat Completions compatible**: configura `AI_PROVIDER=compatible`,
`AI_BASE_URL=https://tu-proveedor/v1`, `AI_MODEL`, `AI_API_KEY` y
`AI_ALLOW_REMOTE_COMPATIBLE=true`. Esta opción permite enviar contexto al
servidor HTTPS explícitamente seleccionado; comprueba sus políticas de privacidad
y tratamiento de datos antes de habilitarla. No se presume ZDR ni se envían
credenciales OpenRouter a otro proveedor. Para local, solo se permite loopback.
No hay fallback silencioso a la nube, redirecciones ni proxies HTTP en peticiones IA.
El fallback opcional queda limitado al proveedor seleccionado. Ajusta
`AI_MAX_OUTPUT_TOKENS`, `AI_TIMEOUT_SECONDS` y, si el servidor lo exige,
`AI_TOKEN_PARAMETER=max_completion_tokens`.

Al cambiar proveedor, URL o modelo, las revisiones programadas de IA
requieren nueva autorización en Seguimiento/Revisiones. Las revisiones de solo
lectura siguen funcionando. No se insertan nuevas llamadas de IA por sí solas.
La compatibilidad real, latencia y calidad de herramientas depende de cada modelo;
la implementación no garantiza que cualquier modelo local sea capaz de gestionar Ads.

## Aprendizaje continuo: oportunidades e impacto (Ads)

En **Asistente → Seguimiento → Oportunidades e impacto**, pulsa **Analizar ahora**
y elige 7, 14 o 28 días. El motor consulta datos agregados por campaña sin usar
IA ni escribir en Google Ads. Guarda las dos ventanas comparables, zona horaria
de la cuenta, cobertura, métricas y alertas priorizadas por cliente y Customer ID.
Una captura completa se reutiliza el mismo día para el mismo perfil y periodo;
una captura parcial se puede reintentar. No se envían términos de búsqueda.
Los errores, los informes truncados o los datos ausentes no se convierten en
cero conversiones. El análisis actual solo admite cuenta EUR.

Las reglas de diagnóstico consideran muestras mínimas, tráfico sin conversiones,
CPA objetivo configurado, medición confirmada por el operador y cambios de coste
o CPA. Las alertas no son órdenes de pausar o aumentar presupuesto. Las reglas
numéricas (por ejemplo 10 conversiones por ventana) son umbrales conservadores
locales, no garantías estadísticas ni recomendaciones universales de Google.

### Seguimiento del cambio

Cada optimización nueva ejecutada mediante el motor genera un registro local
transaccional antes de la mutación, vinculado al ID de la propuesta y a las
campañas del diff validado. Distingue intentos, aplicación sin verificación,
verificación remota y revisión necesaria. Una operación incierta nunca se
reintenta por este servicio. No se reconstruyen fechas de cambios históricos,
ni se evalúa eficacia por crear campañas/recursos pausados.

El seguimiento de un cambio verificado excluye los días de ejecución y espera
estabilización y retraso de conversiones. Compara 14 días completos antes y
después; para pujas usa como aproximación conservadora el mayor de 14 o dos
veces el desfase configurado y una estabilización de al menos siete días o dos
veces ese desfase. El desfase configurado no garantiza que se conozca el ciclo
real de conversión. Hasta tres seguimientos maduros por captura; el resto queda
pendiente para futuras revisiones. Si cambió el perfil de medición, faltan datos
o hubo otros cambios locales relevantes, el análisis queda no concluyente.
Los cambios externos y la estacionalidad pueden afectar las comparaciones: no
hay inferencia causal ni equivalencia automática entre conversiones Ads y leads.

Una comparación observada suficiente genera **un borrador de aprendizaje** en
SQLite, sin invocar ningún modelo. Puedes abrirlo desde Memoria y confirmarlo
o rechazarlo; el botón de Seguimiento recupera el mismo registro, incluso si ya
se rechazó. El motor no confirma la memoria ni crea permisos de ejecución.
Las referencias `learning_scan` y `learning_change` están disponibles al
asistente por sus herramientas de contexto. Contrastar con IA prepara una
consulta con el ID exacto; las propuestas siguen sus aprobaciones habituales.

Las revisiones programadas de solo lectura ejecutan también este análisis. Las
revisiones IA siguen exigiendo autorización de proveedor, opt-in y controles
existentes. Si falta cobertura o un seguimiento de la campaña está pendiente,
el ciclo programado no aplica cambios delegados. Los intentos inciertos pueden
requerir una inspección humana de la cuenta en Google Ads: en Seguimiento
registra el resultado y confirma la operación exacta. La inspección declarada
solo resuelve el bloqueo de seguimiento de ese intento; no certifica ejecución,
no modifica ni repite la propuesta y no crea ni renueva delegaciones. Un alcance
sin IDs fiables requiere revisar la cuenta completa. Las aprobaciones
individuales permanecen sujetas a sus controles existentes.

Para ejecutar el análisis desde terminal, sin IA:
```bash
python3 -m altamira.ops.review --client daniela --learning --days 14
python3 -m altamira.ops.review --client all --learning --days 28
```
`--learning --ai` añade la revisión conversacional; `--apply-authorized`
requiere además una captura completa y mantiene las delegaciones y el resto
de controles. El servidor local debe estar encendido para la programación
desde el panel. No se instala ningún cron automáticamente.

Referencias oficiales: [informes de conversión Ads API](https://developers.google.com/google-ads/api/docs/conversions/reporting),
[medición de Smart Bidding](https://support.google.com/google-ads/answer/6268633),
[preguntas frecuentes de pujas y aprendizaje](https://support.google.com/google-ads/faq/10286469).

## Resultados comerciales: conciliación con solicitudes reales

En **Asistente → Seguimiento → Resultados comerciales** registra una cohorte
diaria manual o importa un CSV UTF-8 con agregados. Se puede usar una
exportación de CRM o un consolidado previo de formulario, WhatsApp, Doctoralia
y otros canales; la consolidación y desduplicación deben hacerse en origen.
No se importa un registro por paciente/persona: el sistema solo admite números,
fechas y estados enumerados. Rechaza columnas desconocidas, datos individuales,
filas duplicadas, fechas futuras y embudos incoherentes.

Cada día es la fecha de la **primera solicitud**; las etapas posteriores
son acumuladas de esa misma cohorte, aunque la cita o contratación ocurra días
después. Actualiza la fecha original al conocer una nueva etapa. Completa
significa que todos los canales están consolidados; cerrada significa que
el operador ha cerrado el seguimiento de esa cohorte. Para los días completos
sin solicitudes registra explícitamente los ceros. No registres hoy como día
completo. Cada cliente y Customer ID mantienen sus versiones por separado.
Confirma la zona horaria IANA de las fechas (la interfaz propone Europe/Madrid).

Ejemplo ficticio de CSV, delimitado por punto y coma:
```csv
fecha;solicitudes;cualificadas;citas;nuevos clientes;solicitudes ads;cualificadas ads;citas ads;clientes ads;cobertura;atribucion;cohorte
2026-12-01;4;3;2;1;2;2;1;1;completa;completa;cerrada
2026-12-02;0;0;0;0;0;0;0;0;completa;completa;cerrada
2026-12-03;3;1;0;0;;;;;completa;desconocida;abierta
```
Las cuatro columnas Ads representan un subconjunto del total, no conversiones
de Google Ads. Solo marca atribución completa si sabes qué solicitudes de ese
día corresponden a Google Ads; déjalas vacías si no se conocen. Los encabezados
admiten alias en español/inglés, mayúsculas y acentos, y delimitadores coma,
punto y coma o tabulador. La vista previa muestra nuevas filas, revisiones y
duplicados sin guardar. La confirmación exacta incorpora una huella de la vista
previa y las versiones actuales; cambios concurrentes obligan a previsualizar
de nuevo. Las correcciones crean versiones y conservan el historial.

### Automatización de importaciones

Un exportador externo puede producir ese CSV agregado. El importador local
no accede a pacientes, Google ni modelos de IA:
```bash
python3 -m altamira.business.business_import --client daniela --file cohortes.csv --timezone Europe/Madrid --source consolidated
# Tras revisar la salida, usa la huella exacta devuelta:
python3 -m altamira.business.business_import --client daniela --file cohortes.csv --timezone Europe/Madrid --source consolidated --commit HUELLA --reviewed
```
Las mismas operaciones de vista previa y confirmación están disponibles en
`POST /api/business/preview` y `POST /api/business/commit` desde el panel
local autenticado. No se conectan automáticamente CRM o proveedores externos
hasta definir un exportador autorizado de agregados.

### Comparación y contexto IA

Selecciona una captura completa de oportunidades Ads y pulsa **Conciliar de
nuevo**. También se reconcilian automáticamente las capturas completas
programadas (o CLI de aprendizaje) si hay cohortes registradas. Se reutilizan
los informes Ads existentes, sin nuevas operaciones de Google. Se guardan
versiones de las cohortes referenciadas; si llegan correcciones se señala la
conciliación anterior como desactualizada, sin sobrescribirla. Puedes crear
una nueva conciliación contra la misma captura. El asistente tiene herramientas
de lectura de cohortes y comparaciones, y la memoria puede citar una
conciliación completa vigente. No se envían CSV originales a la IA.

Solo con cobertura diaria completa, zona horaria coincidente y atribución
conocida se muestran los costes orientativos por solicitud Ads. Las etapas
posteriores requieren cohortes cerradas. Ausencia de filas Ads, recuento
insuficiente o cobertura incompleta generan valores no disponibles, no cero.
La división del gasto publicitario del periodo por solicitudes atribuidas
del mismo intervalo es descriptiva; no enlaza clics con solicitudes y no
certifica CPA ni medición (las conversiones Ads pueden usar fecha de interacción).
El servicio no carga conversiones offline, no modifica objetivos ni concede
permisos publicitarios.

Referencias: [objetivos de leads cualificados y convertidos](https://support.google.com/google-ads/answer/11459091),
[buenas prácticas de captación de leads](https://support.google.com/google-ads/answer/13489421),
[métricas Ads API](https://developers.google.com/google-ads/api/fields/v26/metrics).

### Monitor SEO continuo (Search Console)

En **Asistente → Seguimiento → SEO continuo**, configura la propiedad GSC en
el perfil del cliente, elige 7, 14 o 28 días y pulsa **Analizar SEO**. También
puedes pedir al chat «Actualiza el análisis SEO de 28 días y prioriza mejoras».
El agente puede capturar una vez por turno, consultar el histórico y paginar
evidencia; sus propuestas SEO no modifican las webs. La captura funciona
sin cuenta Ads y sin modelo; solo necesita OAuth con permiso GSC de lectura.

- Capturas SQLite separadas por cliente y propiedad, reutilizadas por día de
  California, periodo y lista de términos. Las parciales se pueden repetir.
  Incluidas en la copia de seguridad SQLite, independientes del proveedor IA.
- Dos ventanas equivalentes y no solapadas, hasta el cuarto día anterior
  (margen conservador para datos finales). Totales obtenidos por propiedad,
  no sumando las páginas. Hasta 1.000 filas por informe de detalle; Google no
  garantiza que devuelva todas las filas ni siquiera por debajo del límite.
  Las ausencias son desconocidas, no ceros; cobertura y errores visibles.
- Sin vocabulario realiza cuatro peticiones; con vocabulario, seis. En
  «Palabras clave del estudio» pega hasta 40 términos autorizados, sin
  información personal. El filtro RE2 pide solo coincidencias completas;
  se descartan términos no autorizados aun si Google los devuelve.
  Quitar términos los oculta de nuevas lecturas de evidencia, no elimina
  capturas locales, memorias ni conversaciones anteriores.
- Señales heurísticas: CTR inferior al 2% con ≥100 impresiones y posición
  media 4–20; pérdidas de clics ≥30% con volumen mínimo, empeoramiento
  de posición ≥3, crecimiento de clics ≥30%, solapamiento de términos
  entre páginas. No son estándares universales ni prueba de canibalización;
  contrasta estacionalidad, dispositivo, intención, SERP e indexación.
- El asistente puede citar `seo_scan:ID` en la memoria estratégica (solo
  capturas completas). El monitor se integra en revisiones programadas Ads
  ya autorizadas; no activa programación ni modifica campañas.
- Para un cron de SEO independiente y sin IA:

```bash
python3 -m altamira.ops.review --client daniela --seo --days 28
```

Referencias oficiales: [Search Analytics API](https://developers.google.com/webmaster-tools/v1/searchanalytics/query),
[analizar caídas de tráfico de búsqueda](https://developers.google.com/search/docs/monitor-debug/debugging-search-traffic-drops).
Las pruebas automatizadas simulan las respuestas de Google; pendiente
validar con OAuth/GSC reales, revisar las URLs de la propiedad para excluir
rutas privadas y comprobar presentación en navegador.

### Captación integrada por servicio (SEO + SEM + CRO)

En **Asistente → Seguimiento → Captación por servicio**, asigna hasta 20 URLs
públicas existentes a servicios del cliente. No se asignan servicios por
similitud ni se inventan rutas. Cada ruta de entrada pertenece a un único
servicio. Confirma la propiedad GA4 exclusiva del dominio y, opcionalmente,
el nombre de un evento de éxito específico (p. ej. `generate_lead` si
realmente corresponde al envío confirmado). La tasa específica solo se
solicita cuando la medición está confirmada en el perfil; la app no certifica
esa medición ni convierte una interacción en un cliente.

- Captura de 7, 14 o 28 días, con margen para datos finales de GSC y el
  desfase de conversiones de Ads. Fechas etiquetadas iguales, pero zonas
  horarias y modelos de atribución distintos. Todos los datos son observados,
  no sumables entre fuentes. Ausencia de fila = desconocido.
- Search Ads: métricas agregadas por URL final declarada y campaña,
  cuenta EUR verificada; no incluye PMax y no elimina parámetros de URLs
  para forzar un cruce. Las asociaciones campaña/grupo/RSA/keyword se
  construyen conservadoramente: RSA habilitados con destino único, sin
  discrepancias de URL móvil ni overrides de keyword. No prueban clics
  atribuidos ni publicación efectiva.
- GSC: páginas canónicas, búsqueda web, cobertura explícita; no se
  identifican consultas individuales. GA4: rutas de primera página
  (sin query string) y canales Organic Search, Paid Search y Cross-network,
  sesiones, interacción, eventos clave y tasa de sesiones con evento
  específico si disponible. Paid Search no equivale necesariamente a
  Google Ads. Confirmar GA4 de dominio exclusivo es esencial porque
  `landingPage` devuelve una ruta, no el hostname.
- Resumen por servicio con número de páginas observadas, señales de
  calidad de medición, CTR, interacción, posible desajuste entre demanda,
  mensaje y página, RSA limitados, y diferencias entre canales. Son
  hipótesis, no causalidad ni evidencia suficiente para pausar recursos.
  La conciliación de cohortes comerciales se consulta aparte: no hay
  atribución automática de leads/citas reales a una landing.
- Opcionalmente verifica HTML estático de hasta cinco páginas aprobadas,
  priorizando tráfico Ads observado. No envía formularios, no cambia webs,
  no prueba funcionalidades JavaScript ni Core Web Vitals.
- Capturas SQLite por cliente, conexión y mapa; caché por día/periodo/
  opciones, reintento de capturas parciales; cambiar mapa o conexión
  oculta los análisis de la configuración anterior, sin borrarlos.
  El asistente puede recuperar evidencia por páginas, servicios, acciones,
  grupos, keywords, RSA y campañas con filtros y paginación. Puede citar
  `cro_scan:ID` en la memoria si la captura está completa.
- Revisiones programadas existentes incluyen el cruce solo si hay mapa
  configurado; si la captura CRO es parcial/error, no ejecutan cambios
  Ads delegados en esa revisión. El operador puede lanzar una lectura
  manual sin IA ni permisos de escritura:

```bash
python3 -m altamira.ops.review --client daniela --cro --days 28
python3 -m altamira.ops.review --client daniela --cro --days 28 --audit-pages
```

En chat: «Actualiza el análisis de captación por servicio de 28 días y
prioriza hipótesis de SEO, Search Ads y CRO. Contrasta los datos de
medición y los resultados comerciales antes de proponer cambios».

Documentación oficial contrastada:
[Google Ads landing_page_view v26](https://developers.google.com/google-ads/api/fields/v26/landing_page_view),
[GA4 Data API schema](https://developers.google.com/analytics/devguides/reporting/data/v1/api-schema),
[metadatos y calidad del informe GA4](https://developers.google.com/analytics/devguides/reporting/data/v1/rest/v1beta/ResponseMetaData),
[diagnóstico Quality Score](https://support.google.com/google-ads/answer/13738235).
Las consultas, filtros y relaciones requieren validación contra cuentas
reales antes de usar este módulo en producción; pruebas sintéticas no
acreditan compatibilidad remota, recepción de leads ni aprobación de Ads.

### Cierre del sprint: experimentos, orígenes y documentación

En Asistente > Seguimiento se centralizan: cohortes comerciales (CSV,
manual, JSON mediante CLI o Supabase), aprendizaje, CRO/SEO, experimentos
y catálogo oficial. Pregunta “Prepara un experimento para comparar un
titular del RSA de la campaña ID …” para obtener un protocolo propuesto.
Confirma en Experimentos controlados, vincula el ID de un experimento
Search existente antes de iniciarlo y consulta el informe guardado.
Los experimentos no crean ni detienen recursos remotos; archivar libera
la protección local. Un resultado candidato requiere revisión humana.

Documentos de trabajo admite TXT/MD y extracción local de DOCX/PDF con texto
(PDF: `poppler-utils` y `util-linux`, máximo 3 MiB y 40.000 caracteres).
Revisa texto y habilita acceso IA explícitamente. No OCR ni carga de originales.
El catálogo oficial (lectura IA) necesita revisión al cambiar huella;
`python3 -m altamira.ops.knowledge_update --check all` puede ejecutarse manualmente.

Antes de integrar: `bash scripts/verify.sh` y `python3 -m altamira.ops.preflight`.
Consulta [la puerta de validación](PREFLIGHT.md) para fuentes comerciales,
pruebas reales y restauración cifrada sin sobrescritura.

### Auditoría de medición enfocada (sin proveedor IA)

En el chat: «Realiza una auditoría en vivo de la medición. Comprueba las
acciones de conversión de Ads, los objetivos predeterminados y efectivos
por campaña, la vinculación GA4 y el etiquetado automático. Guarda el
diagnóstico y no ejecutes cambios».

La petición explícita de auditoría de solo lectura ejecuta una captura nueva
independiente del modelo: acciones primarias, pares categoría/origen con
objetivos pujables, configuración CUSTOMER/CAMPAIGN, objetivos personalizados
marcados para revisión, eventos clave y agregados GA4, inventario GTM publicado,
vínculo directo GA4/Ads (sin exponer otras cuentas) y etiquetado automático.
La ausencia de un vínculo directo no descarta uno a través de un administrador.
El diagnóstico tiene alcance `measurement`, separado del último diagnóstico
integral de rendimiento; se guarda para consulta paginada y trazabilidad. Los
errores y resultados parciales no se convierten en ceros. No certifica leads,
no cambia el perfil, no valida ni ejecuta mutaciones y no usa permisos de escritura.

Referencias oficiales: [objetivos Ads](https://developers.google.com/google-ads/api/docs/conversions/goals/overview),
[vínculos GA4](https://developers.google.com/analytics/devguides/config/admin/v1/rest/v1beta/properties.googleAdsLinks/list),
[customer v26](https://developers.google.com/google-ads/api/fields/v26/customer).


## Parada de emergencia y revisión de evidencia

- **Parada de emergencia** en la cabecera: detiene nuevas escrituras del motor
  para todos los clientes (Google Ads, creación de eventos clave GA4 y
  publicación GTM). Lecturas, borradores y validateOnly siguen disponibles.
  No pausa campañas que ya están publicándose. No cancela peticiones ya
  autorizadas para envío o enviadas: comprobar inventario e historial antes
  de repetir una operación incierta.
- Se guarda en SQLite, sobrevive al reinicio, revoca delegaciones activas
  y desautoriza escrituras programadas sin borrar las revisiones de lectura.
  Una generación invalida operaciones que comenzaron antes de la parada,
  incluso si se rearma mientras esperan a Google o a una cuota.
- Para rearmar, confirma `REARMAR ESCRITURAS` en la cabecera. No cambia
  los flags del servidor ni restaura autorizaciones revocadas. Las escrituras
  permitidas continúan sujetas a diff, medición, límites y consentimiento.
- Un turno que consulta texto externo, documentos, investigaciones, páginas,
  análisis SEO/CRO guardados, resultados históricos detallados o herramientas
  sin clasificación necesita aprobación individual, aunque la IA genere
  una propuesta válida. El historial que llega al modelo conserva esa marca
  de revisión; un chat nuevo (limpiar conversación, conservando auditoría)
  permite iniciar un turno independiente con fuentes estructuradas.
  Las órdenes locales exactas que no leen el historial son independientes.
  Las lecturas de métricas y configuración Ads estructurada siguen permitidas;
  la clasificación no sustituye los controles de ejecución.


### Search avanzado: operaciones desde el chat

Pide operaciones usando recursos del inventario actual, no IDs inventados.
Ejemplos: «Crea un grupo pausado para terapia infantil, con CPC de 0,40 EUR
si la campaña usa CPC manual», «Prepara bajar el CPC de esta keyword de 0,50
a 0,40», «Revisa las negativas compartidas antes de añadir keywords»,
«Prepara un RSA nuevo en este grupo con su landing específica». Verifica el
borrador y la diferencia calculada por el motor. Los cambios de puja,
activación individual de grupo/keyword/RSA y las altas de negativas requieren
validación y confirmación exacta posterior al diff, nunca un permiso general
del chat. Alta de grupo, RSA y keyword en campaña existente siempre pausada.
La estrategia Manual CPC se configura solo en campaña pausada sin cartera;
primero comprueba los CPC efectivos y las condiciones de activación.
El modelo puede consultar `read_detail(kind=shared_negatives)` con ámbito de
campaña, incluyendo la lista negativa de cuenta. Las referencias externas
o datos truncados no acreditan ausencia de negativas. No se eliminan recursos
ni se mutan listas compartidas. Los anuncios con aprobación limitada no
equivalen a rechazados: se permite preparar habilitación únicamente mientras
su campaña siga pausada, con política revisada y restricciones explícitas.
El motor no habilita automáticamente grupos/campañas que contengan RSA
habilitados sin aprobación plena. Los recursos reutilizables y edición
in-place siguen sujetos a un sprint posterior.

### Evidencia y propuestas

Una petición como «planifica el lanzamiento de…» lee Ads, el estudio y los
documentos habilitados sin nombrar herramientas. Analizar no guarda nada;
guardar devuelve un ID real con su tarjeta; validar no aplica. Detalle en
[docs/EVIDENCE_FLOW.md](EVIDENCE_FLOW.md).

### Eficiencia de consultas y retención

Cada operación Search consulta únicamente sus datasets de configuración
necesarios (sin recortar el inventario completo de campañas). Una validación
previa no sustituye la captura y el validateOnly inmediatamente anteriores a
ejecutar; si el diff cambió no se ejecuta. La verificación posterior consulta
de nuevo. La auditoría de medición puede recuperar configuración capturada en
el mismo turno, identificando su origen, pero vuelve a consultar métricas con
su propio periodo. No es una caché persistente ni autoridad para escritura.

Los diagnósticos **nuevos** conservan solo el agregado y cobertura de términos
de búsqueda. La captura manual local puede mostrar términos individuales
mientras se revisa esa respuesta; no se guardan automáticamente los crudos
ni se envían a IA. Los históricos existentes no se borran, y la selección
manual de una negativa sigue siendo una operación deliberada. Esta reducción
no constituye anonimización ni elimina datos de copias anteriores.
