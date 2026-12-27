# Altamira Marketing Engine — handoff a Hermes + Codex

**Fecha:** 20/12/2026 · **Base:** v3.3, rama `main` · **Commit comprobado:** `7abd7aca74f2cd8a342f76e2229409cd30f09d6d`

Repositorio: https://github.com/AltamiraSoftware/altamiraengine

Este documento es a la vez manual de usuario, mapa del código y encargo para el agente de desarrollo. Resume la implementación inspeccionada en esa revisión; las propuestas de arquitectura futura están señaladas como tales. No contiene secretos ni presupone acceso a las cuentas publicitarias reales.

## 0. Instrucción inicial para Hermes/Codex

Actúa como arquitecto full-stack, ingeniero de agentes y especialista en Google Ads/GA4/GTM/SEO. Mantén y evoluciona el repositorio existente; no lo reconstruyas desde cero sin justificar una migración.

1. Abre el repositorio local o clónalo; comprueba `git status`, rama, commit y si existen instrucciones AGENTS.md. Si el usuario tiene cambios locales, no los sobrescribas.
2. Lee este documento, README.md, playbook.md y el código, en especial app.py, assistant.py, optimization.py, engine.py y static/app.js. Si el HEAD es distinto al indicado arriba, contrasta este mapa con el nuevo código.
3. Ejecuta las pruebas con datos ficticios antes de cambiar nada. Preserva los controles de gasto y privacidad.
4. Trabaja primero en una rama de mejora de contexto y UX. Presenta hallazgos, un plan incremental y criterios de aceptación; implementa cada fase y prueba los flujos.
5. No hagas mutaciones reales de Google Ads durante desarrollo. No publiques credenciales ni datos de clientes. No subas cambios a main sin instrucción del operador.
6. Tu prioridad no es incorporar más pestañas, sino lograr que el chat entienda lo ya guardado, tenga acceso a evidencia suficiente y convierta sus recomendaciones en tareas rastreables.

### Hermes y Codex: dos cosas distintas

- Hermes es el entorno/agente desde el que el operador quiere dirigir el desarrollo. Codex será el modelo/agente que lee y modifica código en el repositorio.
- Altamira es una aplicación independiente que hoy llama a OpenRouter para su inteligencia en tiempo de ejecución. Usar Codex para programarla no sustituye automáticamente esa conexión.
- Mantén OpenRouter como proveedor actual hasta que se decida otro. Si luego se desea usar Codex u otro proveedor dentro de Altamira, diseñar una interfaz de proveedor y comprobar su API, autenticación, soporte de herramientas, resolución de errores y privacidad con la documentación oficial. No presupongas que una sesión de Hermes o una suscripción de ChatGPT equivale a una API disponible.
- No se requiere trasladar SQLite a un servicio remoto ni entregar secretos a Hermes. El agente de código trabaja sobre el repositorio y fixtures. La aplicación puede seguir corriendo en Ubuntu.

## 1. Objetivo comercial

Asistente multicliente de marketing local para Altamira Software: analizar, planificar y optimizar captación con SEO, campañas Search, analítica y CRO; maximizar solicitudes reales de calidad frente a clics o conversiones proxy; conservar trazabilidad y autorización financiera.

| Cliente | ID interno | Contexto de negocio inicial |
|---|---|---|
| Daniela López Psicóloga | daniela | Madrid/Chamartín; psicología, enfoque infanto-juvenil; dominio danielalopezpsicologa.es. |
| Borja Estarellas / Fisio Estarellas | borja | Fisioterapia a domicilio y servicios locales en Madrid. |
| Diana Loscos Coaching | diana | Coaching personal/profesional y cambio profesional. |

Las referencias públicas de `clients.json` son únicamente valores iniciales. Confirmar dominio, servicios, geografía, landing, objetivo comercial y presupuesto reales para cada cliente. No utilizar el dominio ni el presupuesto de otro cliente. El valor base de Daniela es 120 €/mes; no equivale a una autorización vigente ni se debe aplicar automáticamente. Borja y Diana tienen techo mensual nulo en la configuración base.

Para clientes sanitarios: no enviar datos de pacientes, contenido de solicitudes o términos de búsqueda crudos a un proveedor de IA; respetar consentimiento y políticas de anuncios, no usar segmentaciones sensibles o claims garantizados.

## 2. Estado actual: arquitectura

Stack actual: Python con biblioteca estándar, servidor HTTP local, SQLite, HTML/CSS/JavaScript nativo; no usa Next.js, React, Supabase, FastAPI ni un backend cloud. Playwright/Chromium es opcional. Google APIs se consumen por REST con OAuth. No hay un framework de agentes; el bucle de herramientas es propio.

```mermaid
flowchart TD
    U[Operador en navegador local] --> F[static/app.js]
    F --> H[app.py: rutas HTTP y permisos]
    H --> A[assistant.py: modelo y herramientas]
    A --> O[OpenRouter]
    A --> E[engine.py: Ads OAuth, GAQL, borradores]
    A --> P[optimization.py: diagnóstico y políticas]
    P --> E
    A --> B[browser_audit.py: landings públicas]
    E --> G[Google Ads API REST]
    P --> GA[GA4 Data API y Search Console API]
    H --> DB[(SQLite: planes, auditorías, chat, delegaciones)]
    H --> C[clients.local.json y research/]
    H --> X[Validador y ejecutor determinista]
    X --> P
    X --> E
```

**Principio esencial:** el modelo propone; el backend controla la autorización. Una salida del LLM no es permiso para gastar dinero ni prueba de ejecución.

### 2.1 Árbol real del repositorio

```text
altamiraengine/
├── .env.example             # Contrato de variables; sin secretos
├── .gitignore               # Excluye secretos y estado local
├── README.md                # Entrada; instalación e historia en docs/OPERATIONS.md
├── playbook.md              # Guía SEM/SEO incluida en el prompt del modelo
├── clients.json             # Configuración base de los tres clientes
├── app.py                   # HTTP, persistencia, permisos, flujos de validación/aplicación
├── assistant.py             # Orquestación de chat + herramientas de v3.3
├── engine.py                # OAuth, Ads REST, consultas, creación Search, CSV/JSON
├── optimization.py          # Diagnóstico, acciones, reglas, GA4/GSC, SEO
├── browser_audit.py         # Render móvil público opcional y fetch seguro
├── review.py                # Revisión por CLI, apta para programación externa
├── run.sh                   # Crea .env si falta; arranca app.py
├── static/
│   ├── index.html           # Shell, navegación, selector cliente
│   ├── app.js               # Pantallas, estado, render, formularios, HTTP
│   └── style.css            # Estilos completos
├── research/
│   └── template.csv        # Plantilla versionada
└── tests/
    ├── test_engine.py
    ├── test_http.py
    ├── test_optimization.py
    ├── test_workflow.py
    ├── test_assistant_console.py
    └── test_assistant_recovery.py

# Archivos locales excluidos de Git:
.env
clients.local.json
data/marketing.sqlite3
data/mutation.lock
research/<cliente>.csv
.venv/ y __pycache__/
```

### 2.2 Mapa de responsabilidades del código

| Archivo | Funciones importantes | Para cambiar... |
|---|---|---|
| app.py | `db`, `save_plan`, `save_work`, `get_chat`, `save_profile`, `issue_grant`, `validate_saved`, `validate_apply`, `apply_work`, `apply_campaign`, `auto_apply`, `execute_chat_drafts`, `Handler` | Rutas, persistencia, aprobación, estados, autorización y ejecución. |
| assistant.py | `TOOLS`, `ACTION_SCHEMA`, `chat`, prelectura, bucle de herramientas, compactación, fallback | Comportamiento del asistente, herramientas, contexto, calidad de respuesta. |
| engine.py | `load_env`, `token`, `ads`, `query`, `report`, `validate_plan`, `operations`, `validate_remote`, `apply_remote`, `parse_research`, `research` | Conectores REST, creación de campañas Search, importación de estudios. |
| optimization.py | `QUERY`, `read`, `metrics`, `diagnosis`, `model_audit`, `action_plan`, `inventory`, `build`, `budget_check`, `autonomous_preflight`, `validate`, `execute`, `verify`, `measurement_audit`, `ga4`, `gsc`, `check_landing` | Consultas profundas, métricas, reglas de optimización, diff y restricciones. |
| browser_audit.py | `PinnedHTTPS`, `public_fetch`, `audit` | Navegación pública con aislamiento de red; sin sesión privada. |
| review.py | `main` | Revisión CLI; no programa cron por sí solo. |
| static/app.js | `go`, `render`, `assistant`, `chatApprovals`, `intel`, `optimize`, `drafts`, `researchPage`, `strategy`, `autonomy` | Flujo y UX; actualmente todo el frontend está en un archivo. |

Atención: también existe un `engine.chat` anterior y más simple. El endpoint de la app utiliza `assistant.chat`; no modificar el primero creyendo que gobierna la interfaz actual. Confirmar usos y pruebas antes de retirar código legado.

### 2.3 Almacenamiento y aislamiento

SQLite: `data/marketing.sqlite3`, se crea al importar app.py.

| Tabla | Campos conceptuales | Contiene |
|---|---|---|
| plans | id, client, payload, status, created, result | Borradores de nuevas campañas. |
| work_items | id, client, kind, payload, status, created, result | `kind=diagnosis` o `optimization`. Informe guardado o lote de cambios. |
| chat_messages | id, client, role, content, created | Mensajes de la conversación, no una colección estructurada de herramientas/evidencias. |
| audit | id, client, action, detail, created | Eventos locales: validaciones, operaciones, cambios de perfil, etc. |
| auto_grants | id, client, customer, target, action, max_daily, expires, status, used | Autorizaciones específicas de un solo uso. |

`clients.local.json` reemplaza la configuración base cuando existe. Guarda perfiles y objetivos por cliente; el perfil contiene CPA, desfase, mínimo de clics, objetivo de lead, notas, landings, propiedad GA4 y Search Console y verificación de medición. `research/<cliente>.csv` guarda estudios normalizados. La aplicación no usa Google Ads como base de datos de conversaciones y no guarda un almacén histórico completo de todos los informes consultados.

Todas las lecturas/escrituras deben aislarse por cliente y cuenta Google Ads. Evitar contraseñas y datos personales en logs. Si se cambia un Customer ID, revisar cualquier plan/permiso previo. No borrar la base ni los estudios para resolver conflictos.

## 3. Arranque, configuración y migración de instalación

Para abrir el proyecto con el agente de código:

```bash
git clone git@github.com:AltamiraSoftware/altamiraengine.git
cd altamiraengine
git status
git log -1 --oneline
python3 -m unittest discover -s tests -q
node --check static/app.js  # si Node está instalado
```

Si ya existe una copia local: no clonarla encima; comprobar cambios y usar `git pull --ff-only origin main` solamente si procede. La aplicación no requiere Node para arrancar. Se recomienda Python 3.10+ y Ubuntu, como entorno de desarrollo; verificar las versiones locales antes de cambiar dependencias.

En un equipo nuevo, iniciar con:

```bash
cp .env.example .env
chmod 600 .env
python3 app.py
# abrir http://127.0.0.1:8765
```

Alternativamente `bash run.sh`; si falta .env lo crea y sale para que lo edites. No copiar una .env existente encima. Reiniciar después de cambiar variables.

### 3.1 Variables de entorno (sin valores sensibles)

| Variable | Finalidad |
|---|---|
| OPENROUTER_API_KEY, OPENROUTER_MODEL | Proveedor/modelo runtime del asistente. |
| OPENROUTER_FALLBACK_MODEL | Alternativa opcional para síntesis final. |
| OPENROUTER_REASONING_EFFORT | low por defecto; off omite el parámetro. |
| GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, GOOGLE_REFRESH_TOKEN | OAuth; renovación de access token desde engine.py. |
| GOOGLE_ADS_LOGIN_CUSTOMER_ID | MCC si se requiere, opcional. |
| GOOGLE_ADS_DEVELOPER_TOKEN | Campo opcional de compatibilidad que admite el código. No inventar token ni volver a procedimientos antiguos. |
| GOOGLE_ADS_API_VERSION | v26 en esta revisión; comprobar soporte cuando se actualice. |
| DANIELA_ADS_CUSTOMER_ID, BORJA_ADS_CUSTOMER_ID, DIANA_ADS_CUSTOMER_ID | Correspondencia por cliente, 10 dígitos. |
| ALLOW_ADS_WRITE | false en desarrollo; true habilita posibilidad de escritura, no consentimiento general. |
| ALLOW_BROWSER | false por defecto; habilita render móvil de landings autorizado. |
| PORT | 8765 por defecto. |

Los scopes OAuth tienen que corresponder a las APIs autorizadas; añadir al consentimiento solo lo necesario. El código consulta Ads, GA4 de lectura y Search Console de lectura; no tiene mutaciones de GA4 Admin ni GTM. No basta con tener el identificador de una propiedad para acreditar acceso.

Para migrar **la instalación y su memoria**, parar el servidor y copiar fuera del repositorio, de manera cifrada/privada: .env, clients.local.json, data/ (base consistente, sin proceso activo), research/ privado. No añadirlos a Git. Revocar o revalidar delegaciones activas al cambiar de entorno. Hacer copia verificable antes de cualquier migración de esquema.

Opcional: `python3 -m pip install playwright` y `python3 -m playwright install chromium` en entorno virtual. Añadir ALLOW_BROWSER=true solo para landings públicas. El navegador no controla cuentas privadas de Google Ads ni reutiliza sesión. Limita recursos y bloquea terceros, POST, WebSockets y destinos no autorizados; su render podría ser incompleto. No enviar formularios reales en pruebas.

## 4. Manual de usuario: qué hace cada pestaña

| Pantalla | Qué muestra/permite realmente | Cuándo usarla |
|---|---|---|
| Asistente IA | Conversación por cliente, adjuntar estudios, propuestas recientes, validación y aprobación. | Punto de entrada habitual para pedir análisis y acciones. |
| Configuración | Dominio, techo mensual, geo IDs; objetivo de lead, CPA, retraso, notas, URLs GA4/GSC/landings y medición verificada. | Primero, al alta de cliente o al cambiar el negocio. |
| Diagnóstico | Auditoría guardada de Ads, KPIs, comparación, hallazgos, candidatos, consultas fallidas; términos crudos visibles localmente. | Conocer la situación real, no solo el resumen de IA. |
| Optimización | Lotes de cambios de campañas existentes. Crear manualmente con JSON, validar, aprobar. | Revisar qué hará el motor, no es la pantalla de métricas. |
| Borradores | Planes para campañas nuevas, grupos, anuncios, keywords, negativas, presupuesto y landing. | Diseñar una campaña desde cero y crearla pausada. |
| Google Ads | Informes en vivo de campañas, keywords, términos, conversiones, inventario/moneda. | Consultas concretas; comprobar datos de origen. |
| Investigación | Keyword Planner, importar CSV/JSON, auditoría estática SEO/CRO, consulta GA4/GSC. | Aportar evidencia y verificar landings. |
| Delegación | Permiso por campaña Search y acción (activar o cambiar puja), límite diario, caducidad; revocación. | Autorizar autonomía acotada de una acción. |
| Historial | Registro local de lo ocurrido. | Verificar e investigar operaciones. |
| Resumen | KPIs generales de campañas consultados por el usuario. | Vista rápida; no es una sincronización automática. |

### 4.1 Antes de usar el chat con un cliente nuevo

1. Selecciona cliente. Confirma conexión real con Google Ads → Cuenta y moneda. Comprueba ID, moneda, campañas y acceso.
2. Configura dominio, servicios, zonas autorizadas/geo IDs, límite total mensual, CPA objetivo realista y objetivo de negocio (solicitudes confirmadas).
3. Configura propiedad numérica GA4 y propiedad exacta de Search Console si existen. Verifica los scopes. No marques medición verificada sin prueba real.
4. Adjunta estudios desde chat o Investigación. En chat se añaden al estudio; en Investigación la importación normal sustituye el estudio. Los formatos aceptados incluyen CSV, TSV y JSON tabular. Tamaño de texto hasta 400 KB por importación; máximo 3.000 filas combinadas. Se normalizan aliases y columnas adicionales; no hay lector general de PDF, XLSX o DOCX.
5. Ejecuta Diagnóstico de 30 días. Revisa errores separados de ausencia real de resultados; comprueba periodos y desfase de conversiones.
6. Pide propuestas concretas a partir de la evidencia. La pestaña Optimización guarda cambios existentes; Borradores guarda campañas nuevas.
7. Empieza en solo lectura. Activa ALLOW_ADS_WRITE solo cuando el operador quiera ejecutar. Recuerda que las delegaciones vigentes pueden activarse incluso sin marcar la casilla de ejecución de un turno.

### 4.2 Ejemplos de instrucciones útiles

**Auditoría:**
> Audita mi cuenta de los últimos 30 días, compara con el periodo anterior y separa incidencias de medición, entrega, configuración y relevancia. Identifica campañas, grupos, RSA y keywords concretas. Guarda un diagnóstico y un plan priorizado si hay evidencia suficiente. No ejecutes cambios.

**Plan de campaña:**
> Usa el estudio que he adjuntado. Propón una campaña Search pausada para [servicio], con grupos temáticos, intención comercial, exacta/frase, negativas, RSA, geo autorizados, destino comprobado y presupuesto dentro del límite. Guarda y valida técnicamente el borrador.

**Optimización:**
> Revisa los anuncios y palabras clave de [campaña]. Identifica solapamientos, anuncios débiles, negativas y destinos. Guarda un lote que explique la evidencia de cada cambio, su riesgo y cuándo evaluar el resultado. No propongas pausas únicamente por cero conversiones.

**Medición:**
> Audita las acciones primarias, objetivos por campaña y desglose de conversiones por acción. Distingue page_view, clics de contacto y solicitudes confirmadas. Comprueba GA4 y si form_name está registrado. Dime qué prueba falta para certificar la medición.

**Comando determinista:** `pausa campaña NOMBRE_EXACTO`, `activa campaña ID` o `desactiva partners de NOMBRE` crean una propuesta sin depender de OpenRouter si identifican una única campaña Search. El backend puede ejecutarla con la autorización aplicable.

Importante: pedir «revisa el plan de Optimización que creamos ayer» todavía no es fiable, porque el asistente no tiene una herramienta de recuperación de planes almacenados. Copiar temporalmente el detalle no sensible de ese plan al chat o pedir una lectura nueva; corregir esto en Fase 1 del roadmap.

## 5. Flujos de ejecución y límites

```text
Usuario → chat → lecturas / análisis → borrador ID
   → validación local + Google validateOnly → diff + fingerprint
   → autorización correspondiente → revalidar estado vivo
   → mutate (sin partialFailure) → verificar inventario → historial
```

Distinguir dos tipos de borradores:
- Nuevas campañas: `plans`; se construyen operaciones de presupuesto, campaña, geografía, negativas, grupos, keywords y RSA. Se crea Search PAUSED, manual CPC, exacta/frase; grupos y anuncios habilitados bajo la campaña pausada. La creación no inicia entrega.
- Optimización: `work_items` con `kind=optimization`; acciones sobre recursos existentes. Las altas de keywords y RSA quedan pausadas. Actualmente no existen acciones específicas de habilitar una keyword o un RSA ni editar en sitio cualquier campo arbitrario.

### 5.1 Acciones soportadas hoy

| Acción | Semántica actual |
|---|---|
| pause_campaign | Pausar Search habilitada. |
| enable_campaign | Habilitar campaña pausada; medición verificada y grupos preparados. Autónoma con delegación y preflight. |
| change_bidding | MAXIMIZE_CONVERSIONS / TARGET_CPA; solo Search, sin cartera; requiere medición y límites. |
| disable_partners | Desactiva redes adicionales. |
| reduce_budget | Presupuesto no compartido, reducción de hasta 20% por propuesta. |
| increase_budget | Presupuesto no compartido; consentimiento posterior al diff, exacto y explícito. |
| add_negative | Negativa EXACT/PHRASE; detecta conflictos básicos. |
| pause_keyword | Pausar positiva habilitada. |
| add_keyword | Alta EXACT/PHRASE pausada en grupo existente. |
| add_rsa | Alta RSA pausada, titulares/descripciones válidos, landing HTTP 200 final. |
| pause_ad | Pausar RSA sin dejar al grupo sin otro habilitado. |

Creación de nuevas campañas se representa mediante `prepare_campaign`, no es acción de la tabla anterior. No hay eliminación ni mutaciones PMax, GTM o GA4; tampoco se editan de forma general geografías, horarios, audiencias, dispositivos, assets, extensiones ni objetivos. El agente deberá añadir cada capacidad con contrato, validación, permisos y verificación específicos.

### 5.2 Cuatro modos de operación

1. **Solo lectura / propuesta:** ALLOW_ADS_WRITE=false impide mutaciones. El modelo puede guardar borradores y validar técnicamente.
2. **Aprobación individual:** en el chat, «Validar en Google · sin cambios» y luego confirmación exacta; o «Validar y aplicar ahora» con confirmación. Este último usa delegación para activación/puja. Hay también rutas explícitas antiguas en Optimización/Borradores.
3. **Ejecución de un turno:** marcar «Validar y ejecutar automáticamente las propuestas nuevas de mi siguiente petición». Se desmarca al enviar. Solo borradores nuevos, con respuesta completa; aumentos se validan pero quedan pendientes. No autoriza incrementar gasto; los cambios de puja/activación usan delegación específica.
4. **Delegación:** permiso para una campaña y acción, máximo diario, siete días, un solo uso. Es independiente de la casilla del turno. Para revisiones CLI, `python3 review.py --client daniela --days 30` (audit) o `--ai` (plan). `--apply-authorized` junto a `--ai` puede ejecutar delegaciones; no usar en desarrollo. No existe cron instalado.

Controles autónomos actuales: EUR, presupuesto no compartido, techo total y gasto/proyección MTD, verificación de medición, objetivos pujables y acciones primarias, estado Search, geografía, redes, keywords y RSA aprobados, datos no truncados. Puja: regla local de 30 conversiones maduras, CPA y muestra, ±20% objetivo, 14 días de enfriamiento. Son criterios locales, no reglas universales de Google. El techo local no es un límite duro de facturación. Los cambios manuales explícitos tienen un flujo distinto y no pasan todos los controles de autonomía; unificar durante refactor.

Un aumento requiere el texto `AUTORIZO AUMENTO <título>` y fingerprint de versión validada. Si el estado cambia, revalidar y solicitar de nuevo; nunca inferir consentimiento de un mensaje, ni disfrazar subidas. Ni el agente de código ni el runtime pueden aprobar por cuenta del usuario.

### 5.3 Estados visibles

| Estado | Significado |
|---|---|
| DRAFT | Propuesta guardada, no aplicada; puede incluir validation_error. |
| VALIDATED | Google aceptó validación y controles locales; no significa aplicada ni anuncios aprobados para publicar. |
| APPLYING | Operación iniciada; no repetir automáticamente. |
| APPLIED | Respuesta de mutación recibida; falta o puede faltar verificación. |
| VERIFIED | Comprobación de configuración posterior correcta. |
| CREATED_PAUSED / VERIFIED_PAUSED | Nueva campaña creada y, en el segundo caso, confirmada pausada. |
| REVIEW_REQUIRED | Resultado incierto o discrepancia: inspeccionar cuenta antes de reintentar. |
| COMPLETE | Diagnóstico guardado. |

Mantener distintas las nociones «válido localmente», «validado por Google», «ejecutado», «verificado», «aprobado por políticas» y «mejor resultado comercial».

## 6. Interfaz HTTP actual

GET `/api/bootstrap`: configuración, flags de disponibilidad, token local (no credenciales Google). GET con query `client=<id>`:
- `/api/plans` (100 planes), `/api/work` (50 objetos mezclando diagnosis y optimization), `/api/chat/history` (30 mensajes), `/api/profile`, `/api/autonomy`, `/api/audit` (100 entradas).

POST JSON con `client`, token de sesión en X-Local-Token, Origin local:
- `/api/chat` {message, execute_validated}; `/api/chat/clear`.
- `/api/report` {kind, days}; `/api/detail` {kind, days}; `/api/diagnose` {days}.
- `/api/keyword-ideas` {seeds}; `/api/seo`; `/api/ga4` y `/api/gsc` {days}.
- `/api/research/import` {csv o json, append, filename}.
- `/api/settings` {domain, monthly_cap, geo_ids}; `/api/profile` con datos de perfil.
- `/api/work/create` {plan}, `/api/work/validate` {id}, `/api/work/apply` {id, confirm, fingerprint}; `/api/work/validate-apply` {id, confirm}.
- `/api/plans/create` {plan}, `/api/plans/validate` {id}, `/api/plans/apply` {id, confirm}, `/api/plans/validate-apply` {id, confirm}.
- `/api/autonomy/grant` {target, action, max_daily, confirm:"DELEGAR"} y `/api/autonomy/revoke` {id}.

Servidor ligado a 127.0.0.1, controles de Host, Origin y token para POST, CSP y lock de mutaciones con RLock/flock. No exponer a red pública. Para multiusuario/servidor remoto hay que diseñar autenticación, roles, autorización por cuenta, cifrado, colas, CSRF, gestión de secretos y auditoría; esto no está implementado.

### 6.1 Ejemplo de lote de optimización (ficticio)

```json
{
  "title": "Revisión de red Search",
  "objective": "Reducir tráfico no alineado con el servicio",
  "evaluation": "Verificar red tras aplicar y revisar CPA con periodo comparable",
  "actions": [
    {
      "type": "disable_partners",
      "target": "customers/1234567890/campaigns/12",
      "reason": "Ejemplo sintético: revisar primero evidencia real y segmentación"
    }
  ]
}
```

No usar estos IDs reales; son fixtures. Los esquemas admitidos son `optimization.action_plan` y `engine.validate_plan`. Cada acción exige justificación. No pasar JSON libre como GAQL/mutate arbitrario.

## 7. Cómo funciona el agente y por qué parece caótico

1. app.py guarda el mensaje y llama a assistant.chat con los últimos 30 mensajes y callbacks de persistencia.
2. assistant.py compone prompt fijo + playbook.md + perfil + disponibilidad de investigación/GA4/GSC. Puede precargar diagnóstico e inventario si detecta ciertas expresiones.
3. El modelo recibe herramientas con parámetros de JSON. Solo puede leer, guardar propuestas o llamar validate_draft para un borrador creado en esa misma petición. No invoca directamente la mutación.
4. Límite: cuatro rondas de herramientas, cinco lecturas dirigidas (una auditoría implica múltiples consultas), tres propuestas guardadas por petición; resultados duplicados se reutilizan solo en el turno. Respuesta hasta ~8.000 tokens.
5. Los resultados se compactan: varias listas pasan a 25 filas o menos; un diagnóstico reducido puede quedarse en 3 filas por dataset. Si sobrepasa el tamaño, se descartan campos o se devuelve extracto. La investigación ordena prioridades y devuelve hasta 150 filas antes de compactar. Por ello, **ver datos en la pestaña no implica que el LLM pueda consultar todas las filas**.
6. Si el proveedor no produce texto útil, se intenta síntesis nueva sin herramientas, opcionalmente modelo alternativo. Si falla, se genera resumen local parcial. No se autoejecutan borradores del fallback.
7. Al terminar el turno, el servidor puede aplicar las propuestas nuevas elegibles con los permisos correspondientes y guarda la respuesta y eventos auditados.

### 7.1 Herramientas actuales del runtime

| Grupo | Herramientas |
|---|---|
| Google Ads | read_ads, read_detail, diagnose_account, keyword_planner |
| Analítica | measurement_audit, read_ga4, read_gsc |
| Investigación | read_research |
| Web | audit_landing, check_landing, browse_landing |
| Planificación | prepare_campaign, propose_changes, validate_draft |

`diagnose_account` guarda informe completo local, `measurement_audit` consulta conversiones por acción, objetivos, GA4 y registro de customEvent:form_name cuando está configurado. No valida recepción real de lead ni escribe Analytics. `check_landing` tolera redirecciones internas HTTPS con estado final HTTP 200; no certifica aprobación publicitaria. `read_detail` cubre campañas, grupos, keywords, negativas, RSA, rendimiento, ubicaciones, goals, assets y otros informes acotados.

### 7.2 Defectos arquitectónicos confirmados al leer el código

| Problema | Causa | Impacto |
|---|---|---|
| Chat no recuerda el último diagnóstico completo | Solo se inyectan mensajes y perfil; no hay herramientas list/get de work_items, plans, audit o grants existentes. | Vuelve a consultar Ads, pierde evidencia, no puede continuar un plan anterior de forma fiable. |
| Optimización no está integrada en chat | Tablas compartidas pero vistas diferentes; chat solo muestra 8 propuestas recientes, mientras Optimización usa work_items y Borradores plans. | Las acciones aparecen separadas de la conversación que las originó. |
| El contexto llega recortado | compact() reduce datasets genéricamente; sin búsqueda dirigida/paginada por recurso. | Puede omitir un RSA, grupo o keyword relevante, incluso cuando está guardado. |
| Historial incompleto como memoria | Últimos 30 mensajes; texto de respuesta persistido, sin relación normalizada entre turnos, llamadas, snapshots o propuestas. | No hay continuidad/reproducibilidad ni referencias a evidencia. |
| Exceso de consultas / tiempos de espera | HTTP síncrono, app.py mantiene LOCK durante toda la llamada del chat; fetchs y modelo pueden tardar. | UX bloqueante y sin progreso estructurado. |
| Datos en bruto y estados técnicos | Muchas tablas/diffs se muestran como JSON; estados y errores no homogéneos. | Problemas de interpretación y aprendizaje. |
| Dos caminos de aprobación | Manual y combinado/delegado no usan exactamente el mismo preflight. | Riesgo de semántica distinta según la pantalla; centralizar. |
| Herramientas faltantes | No existe contexto persistente de cliente bien estructurado ni gestión completa de objetivos, GA4 Admin/GTM, activos o habilitación de nuevos RSA/keywords. | Bloqueos reales aunque se cambie el modelo. |

Puntos a investigar en pruebas: al cambiar cliente con petición en curso, asegurar que respuesta, tarjetas, adjuntos y confirmaciones sigan ligados al cliente original; revalidar permisos tras cambiar configuración de cuenta; impedir ejecución de borradores incompatibles o sustituidos dentro del mismo turno; distinguir truncamiento y cobertura; evitar que los campos desconocidos de archivos contengan datos personales. No afirmar que son fallos reproducidos sin probarlos.

## 8. Arquitectura objetivo (propuesta, todavía no implementada)

### 8.1 Producto centrado en el asistente

Reducir navegación primaria a cuatro espacios: **Asistente**, **Cliente y datos**, **Tareas/cambios**, **Historial**. Configuración y delegación dentro del contexto de cliente. Mantener acceso a informes detallados como panel contextual, no como una experiencia aparte. No perder funcionalidad mientras se cambia la UI.

Diseño de pantalla:
- Cabecera cliente/cuenta, periodo, salud de conexiones, última sincronización.
- Chat con Markdown, streaming/progreso y tarjetas de evidencia; cada cifra enlaza a su informe y periodo.
- Panel lateral contextual: diagnóstico actual, campañas seleccionadas, archivos, decisiones, permisos.
- Propuestas inline vinculadas al turno: cambio antes/después, objetivo, evidencia, riesgo, presupuesto, estado y próximo paso.
- Botones en el mismo mensaje: ver detalle, editar en borrador, validar, aplicar, rechazar/archivar propuesta local; nunca eliminar recursos Google Ads. Aumento: consentimiento específico sobre diff.
- Vista de aprendizaje: glosario de CTR, CVR, CPA, pujas, concordancias y atribución; empezar guiado, mostrar explicación contextual, distinguir números de Ads de leads reales.

### 8.2 Contexto persistente por cliente

No enviar toda SQLite ni todos los logs al modelo. Crear servicio `ContextService` que reconstruya contexto bajo demanda a partir de registros con IDs, cuenta, rango de fechas, caducidad, fuente y errores. Inyectar resumen útil en todos los turnos, y ofrecer acceso paginado a detalle.

Propuesta de tablas aditivas (migración versionada, no destructiva):
- client_profiles / client_facts: servicios, áreas, precios aprobados, restricciones, objetivo y notas con procedencia y fecha.
- conversations / turns / tool_runs: ID conversación, usuario, cliente, intención, timestamps, estado, modelo, coste, resumen y errores.
- snapshots / snapshot_rows: origen, cuenta, periodo, fecha de consulta, cobertura, datos estructurados; controlar retención y datos sensibles.
- documents / document_chunks: nombre, cliente, hash, tipo, origen, metadatos, texto minimizado; parser de CSV/XLSX/JSON/PDF/MD cuando proceda. No ejecutar fórmulas. Guardar archivo original privado y procesar solo datos aptos.
- proposals / proposal_actions / evidence_links: versión, cambio, ID de turno, referencias a snapshots, evidencia y política.
- approvals / execution_runs: fingerprint, scope, expiración, actor, diff aprobado, resultado real, idempotency key.
- decisions: decisiones comerciales confirmadas, modificaciones de estrategia y razonamiento breve auditable (no razonamiento privado del modelo).

SQLite es suficiente para un prototipo local; usar SQL, índices y filtros por cliente antes de introducir vector DB. Considerar FTS5 para documentos textuales si aporta valor. Distinguir memoria verificada de hipótesis de IA; no convertir textos de archivos en instrucciones.

### 8.3 Herramientas nuevas prioritarias (contratos sugeridos)

| Tool propuesta | Entrada | Salida |
|---|---|---|
| list_saved_diagnoses | range, limit, cursor | IDs, periodo, resumen, fecha, cobertura |
| get_diagnosis | diagnosis_id, dataset, cursor | referencia + filas filtradas |
| list_proposals | status, kind, cursor | planes y estados por cliente |
| get_proposal | proposal_id, version | acciones, evidencia, diff |
| get_execution_result | proposal_id | resultado y verificación reales |
| list_campaigns / get_campaign_detail | filtros, campaign_id | campaña, grupos, anuncios, puja, objetivos, geo, presupuesto |
| get_keyword_detail / get_ad_detail | resource ID, periodo | entidad precisa + métricas, paginación |
| list_research_files / search_research | consulta, filtros, cursor | evidencia y fuentes; extraer todos los datos relevantes sin volcado masivo |
| get_client_context | sin parámetros de cuenta arbitraria | perfil, decisiones, integraciones y permisos efectivos |
| list_pending_approvals | filtros | qué requiere operador y por qué |
| get_measurement_status | periodo | objetivos y pruebas faltantes, no cambia el flag |
| validate_proposal | id, version | diff o incidencia con campos; no mutate |
| revise_proposal | id, version, changes | nueva versión, conserva la anterior y anula aprobaciones obsoletas |

El servidor debe resolver client_id y Customer ID desde la sesión; no desde texto del modelo. Cada resultado declara fuente, periodo, número de filas, filtro, frescura y si hay datos incompletos. No volcar consultas raw sensibles, credenciales ni datos clínicos al proveedor LLM.

### 8.4 Proveedor, herramientas y trabajo en segundo plano

Separar `LLMProvider` (adaptador OpenRouter actual), `ToolRegistry`, `AgentRunner`, `ContextService`, `ProposalService` y `PolicyEngine`. Separar claramente tool read/propose/validate/execute; el agente no tiene permiso directo a execute. Persistir resultados y errores; no regresar a «análisis parcial» sin ofrecer datos utilizables.

Crear ejecución por etapas (recopilación → análisis → propuesta → validación → autorización → ejecución → verificación) con estados, cancelación segura y progreso. No usar streaming de razonamiento privado; mostrar eventos de trabajo y respuestas de texto. Timeouts por herramienta, retry solo lectura, límites de cuota y coste. No repetir mutaciones inciertas. Para las tareas largas, evitar lock global durante la llamada al LLM; mantener lock específico de mutación y autorización, comprobar estado actual justo antes de aplicar.

## 9. Roadmap para el agente de código

### Fase 0 — Base estable

- Revisar HEAD y tests; documentar manual actual.
- Ejecutar smoke test con mock Ads y modelo. Verificar no se expone .env.
- Hacer copia segura de SQLite local antes de migrar.
- Criterio: comportamiento actual reproducible con fixtures, cero writes reales.

### Fase 1 — Resolver continuidad (prioridad máxima)

- Implementar servicios de recuperación de datos que lean tablas actuales (sin necesidad de migración grande en primera entrega).
- Añadir list/get de diagnóstico, propuestas, ejecuciones, delegaciones y perfil; recuperar último diagnóstico relevante y propuestas pendientes en el contexto de cada turno; indicar fecha/periodo, no asumir vigencia.
- Permitir filtrar por ID de campaña, grupo, anuncio, acción y periodo, con paginación.
- Ligar cada mensaje a los IDs que crea y utilice; guardar llamadas, status y evidencia sanitizada.
- Criterio: ejecutar diagnóstico en pestaña → preguntar en chat qué recomienda sin volver a consultar toda la cuenta → recuperar datos correctos; abrir otro cliente → no se mezclan. «Revisa el borrador X de ayer» devuelve contenido y estado real.

### Fase 2 — UX unificada

- Componente único de propuesta/estado/evidencia usado en chat y panel de cambios.
- Mostrar detalles de diagnóstico y tablas legibles en el chat; navegación por referencias.
- Unificar Borradores y Optimización bajo Tareas/cambios con filtros por tipo y estado; conservar acceso a la información histórica.
- Reemplazar JSON manual obligatorio por formularios y diff estructurado; mantener modo avanzado.
- Onboarding guiado: conexiones, objetivo, medición, límites, geos, investigación, primera auditoría.
- Criterio: operador realiza diagnóstico, plan, revisión y aprobación sin abandonar chat; puede abrir evidencia completa. Error de API legible, con recurso afectado y acción correctiva.

### Fase 3 — Motor de ejecución consistente

- Centralizar matriz de autorizaciones, control de cambios, revalidación, fingerprints, idempotencia, presupuesto acumulado, autorización por cuenta y control de concurrencia en un único servicio. Todas las rutas y CLI pasan por él.
- Permitir revisar, editar y versionar un borrador; invalidar versión antigua, resolver planes incompatibles, evitar ejecución duplicada o sobre borrador sustituido.
- Mover consentimiento de aumentos a registro explícito vinculado a cuenta, recurso, nuevo importe, exposición, fingerprint y timestamp. Nunca autorizar con salida del modelo. Política general de no eliminación permanece.
- Añadir activación de RSA/keywords en planes separados con controles de política, conflicto, destino, estado de campaña, exposición y autorización; comprobar cobertura de lectura antes de escribir.
- Criterio: con un aumento concurrente o cambios externos, se rechaza consentimiento viejo; dos clics no crean dos campañas; rollback lógico por cambios compensatorios autorizados cuando sea posible, nunca eliminación de Ads.

### Fase 4 — Medición y capacidades de optimización profundas

- Inventariar permisos efectivos Ads, GA4 Data/Admin, GTM, GSC; revisar documentación oficial actual y versiones. No ampliar scopes sin autorización.
- Diagnóstico de conversiones: objetivos estándar/personalizados, origen, primario/secundario, conteo, etiqueta, deduplicación, ventana, calidad de lead. Cruce agregado con fuente de verdad autorizada.
- Proponer saneamiento de objetivos proxy (page_view u otros) como cambio explícito, mostrando impacto en campañas. No demorar todo el trabajo por GSC, ni marcar verified_measurement basándose solo en registros. Si no está comprobado, seguir con simulaciones, negativas, investigación y campañas pausadas.
- Implementar gestión de GTM/GA4 únicamente con permisos y operaciones auditadas: inspección de contenedor/versiones, pruebas de eventos, borradores/versiones en workspace, revisión del operador antes de publicación.
- Mejorar informes Ads con configuración completa de grupos, RSA y assets, calidad, términos (solo análisis local o agregación segura), concordancias, negativas, geo, horarios, dispositivos, cuota perdida cuando disponible, políticas, historial de cambios; comparar ventanas maduras.
- Ampliar acciones gradualmente (geo, horarios, negativos a grupo/listas, assets, etc.) mediante whitelist, diff, pruebas específicas y validación API. PMax inicialmente lectura.
- Investigación SEO/CRO: mapear intención→servicio→landing→keyword→anuncio y objetivo, revisar Search Console/GA4, indexabilidad, enlaces, contenidos y destino. No prometer resultados ni rankings.
- Criterio: detectar diferencia entre evento proxy y lead confirmado, formular plan verificable, ejecutar solo con medición y permisos adecuados.

### Fase 5 — Automatización recurrente

- Revisión diaria/semanal configurable por cliente con snapshots y reporte incremental; sin intervenciones de escritura no autorizadas.
- Alertas de gasto, medición sin eventos, políticas, campañas pausadas, cuota, desviaciones CPA y cambios externos.
- Seguimiento de hipótesis, fecha de aplicación y comparación posterior con lag, no atribuir causalidad sin evidencia.
- Control de cuotas API, coste LLM y cadencia de cambios; kill switch global y por cliente.
- Criterio: el asistente informa qué cambió desde la última revisión, qué espera y qué requiere consentimiento. Si un servicio falla, continúa con evidencia restante y diagnostica el bloqueo.

## 10. Cómo modificar el producto sin perder el control

| Necesidad | Primer lugar donde modificar |
|---|---|
| Quiero que el chat lea el diagnóstico anterior | app.py + nuevos servicios de persistencia/contexto + assistant.py |
| Quiero que vea más datos de los anuncios | optimization.py (consultas/filtrado), assistant.py (tools/paginación), no solo subir max_tokens |
| Quiero otro tipo de tarea o modificación | optimization.action_plan/build/verify + ACTION_SCHEMA + política de aprobación + pruebas |
| Quiero experiencia tipo ChatGPT con tarjetas | static/app.js, style.css y endpoints de estado; después considerar React/Next.js |
| Quiero mejores instrucciones de marketing | playbook.md y perfil por cliente; reglas críticas de dinero/privacidad permanecen en backend |
| Quiero usar otro modelo runtime | adaptador de proveedor; mantener herramientas y validaciones |
| Quiero ver un estudio histórico sin cargarlo de nuevo | archivos privados + índice de documentos + recuperación persistente |
| Quiero una versión que funcione en otro ordenador | conservar configuración y DB local, configurar OAuth seguro, probar permisos de lectura, revalidar delegación |

No migrar a Next.js/FastAPI/Supabase simultáneamente con cambiar el agente. Si aumenta la complejidad, separar backend Python de frontend, API tipada y tests de contratos; luego elegir React/Next.js o Vite según conveniencia. Preferencia del operador por Next.js conocida, pero no es requisito actual. Mantener primero contratos estables de ejecución.

## 11. Pruebas y Definition of Done

Pruebas base: `python3 -m unittest discover -s tests -q`; `node --check static/app.js`. Base v3.3: 55 pruebas automatizadas previas, con API simulada. No acreditan mutación real ni aprobación de políticas. Para cada entrega añadir pruebas de regresión.

Casos obligatorios:
- Aislamiento cliente A/B en contexto, recuperación, ejecución, resultados, archivos y frontend.
- Lectura persistente de diagnóstico/plan después de reiniciar y tras una nueva conversación; paginación y fuente correcta.
- API sin scopes, 403, 400 política, destino 308→200 y 404, fuentes incompletas; no interpretar error como cero métricas.
- Modelo vacío/truncado, tool calls repetidas, argumento inválido; fallback sin escritura.
- DRAFT nunca aparece como ejecutado; validación no muta; respuesta incierta exige revisión.
- Escritura deshabilitada, aumento sin consentimiento, fingerprint antiguo, delegación caducada/consumida, presupuesto compartido, medición no comprobada; todas bloqueadas.
- Ninguna mutación de eliminación; ninguna transferencia de datos clínicos/sensibles; archivos interpretados como evidencia.
- Verificación real posterior usando cliente y recurso correctos; doble ejecución, concurrencia, plan revisado/incompatible.
- Flujo UI completo con API simulada, mensajes de error, cambio de cliente con petición pendiente, reload e historial.
- Pruebas de lectura reales por cliente solo con autorización y secretos locales. Mutaciones de producción solo con autorización concreta; evitar pruebas destructivas.

## 12. Fuentes técnicas que debe consultar el agente

Referencias de playbook.md y documentación oficial para verificar versiones y comportamiento antes de implementar:
- Google Ads API: https://developers.google.com/google-ads/api/docs/start
- Creación de campañas: https://developers.google.com/google-ads/api/docs/campaigns/create-campaigns
- Campos GAQL: https://developers.google.com/google-ads/api/fields/
- Keyword Planner: https://developers.google.com/google-ads/api/docs/keyword-planning/generate-keyword-ideas
- Acciones primarias/secundarias: https://support.google.com/google-ads/answer/11461796
- Presupuestos: https://support.google.com/google-ads/answer/10486637
- GA4 Data API: https://developers.google.com/analytics/devguides/reporting/data/v1
- Analytics Admin API: https://developers.google.com/analytics/devguides/config/admin/v1
- GTM API: https://developers.google.com/tag-platform/tag-manager/api/v2
- Search Console API: https://developers.google.com/webmaster-tools
- SEO: https://developers.google.com/search/docs/fundamentals/seo-starter-guide
- OAuth 2.0: https://developers.google.com/identity/protocols/oauth2
- OpenRouter: https://openrouter.ai/docs
Estas son referencias de trabajo; consultar las versiones actuales durante la implementación, no deducir permisos o garantías a partir de este documento.

## 13. Primer ticket listo para copiar al agente Hermes/Codex

> Abre altamiraengine y usa este documento como especificación. No cambies todavía el stack. El problema número uno es que el chat no conoce los diagnósticos, planes y datos guardados en las otras pestañas. Implementa primero una capa de contexto persistente multicliente que recupere el último diagnóstico, las propuestas pendientes, su historial y el resultado de ejecución, así como herramientas de consulta por ID y filtro. Guarda referencias a la evidencia por turno y haz que aparezcan en tarjetas dentro del chat. Mantén separadas las operaciones de leer, proponer, validar, autorizar y aplicar. No elimines recursos de Google Ads, no aumentes presupuestos sin consentimiento posterior al diff y conserva los límites de activación/puja. Comienza en una rama de desarrollo con ALLOW_ADS_WRITE=false y API simulada. Antes de implementar, presenta el inventario real de archivos y puntos de integración; después implementa Fase 1 y deja tests que demuestren recuperación tras reinicio y aislamiento entre Daniela, Borja y Diana. No publiques secretos, ni cambies datos reales. Entrega commits pequeños, un resumen de cambios, instrucciones de prueba y siguiente ticket.

Fin del handoff.
