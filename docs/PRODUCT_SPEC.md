# Especificación de producto, responsabilidades y contrato de refactorización

- Versión: 1.0 · Fecha de corte: 27 de diciembre de 2026
- Repositorio evaluado: AltamiraSoftware/altamiraengine
- Referencia de código: rama main, commit 3a850b04133e3d5bd4f36528d41503e503e8c028
- Tipo de documento: fuente de verdad funcional y arquitectónica para planificar la refactorización.
- Estado: propuesta de especificación. No implica que todas las capacidades descritas estén ya implementadas ni validadas en producción.

Contrato de producto: Altamira Marketing Engine es un asistente operativo de marketing digital multicliente, centrado en la adquisición de oportunidades comerciales reales. Debe investigar, consultar datos, auditar, razonar, proponer, preparar, ejecutar bajo autorización, verificar y aprender, de forma trazable, utilizando Google Ads, Google Analytics 4, Google Tag Manager, Search Console, fuentes documentales de investigación y resultados comerciales. El modelo de IA interpreta y planifica; el motor determinista controla la verdad factual, las llamadas a APIs, las validaciones, los permisos y las escrituras.

## 1. Propósito y límites del producto

### 1.1. Problema que resuelve

Un profesional que administra varias marcas necesita combinar datos dispersos: campañas, anuncios, términos y presupuestos de Google Ads; etiquetas y eventos de GTM; comportamiento y eventos de GA4; búsquedas y páginas de Search Console; investigaciones de Semrush/Ahrefs/Keyword Planner; páginas de destino; decisiones anteriores; solicitudes comerciales reales. Hoy, cada fuente está fragmentada, las fechas pueden diferir, las conversiones de plataforma pueden no representar oportunidades de negocio y una IA puede responder sin consultar la fuente adecuada.

La aplicación no debe ser una colección de dashboards con un chat añadido. Debe ser un sistema operativo de decisiones: de una petición en lenguaje natural a una conclusión sustentada en evidencia y, cuando proceda, a un cambio revisable y verificable.

### 1.2. Resultado principal

El producto es satisfactorio cuando el operador puede preguntar, por ejemplo:

«Audita la captación de Daniela. Revisa primero medición y objetivos de Ads; después campañas, keywords, búsquedas, GA4, Search Console y el JSON maestro de Semrush. Prioriza qué cambiar, prepara los borradores pertinentes y dime exactamente qué queda por aprobar. No apliques nada todavía».

Y la aplicación responde sin omitir silenciosamente fuentes necesarias, aportando consultas efectuadas, ventanas temporales, cobertura, riesgos, hallazgos, recomendaciones y propuestas con diferencias antes/después.

### 1.3. Objetivos del negocio

- Objetivo primario: aumentar solicitudes/contactos/citas cualificados obtenidos de forma eficiente; la definición de «cualificado» será configurable por cliente y no podrá deducirse de un clic o page_view.
- Objetivos operativos: reducir gasto improductivo, resolver errores de medición, mejorar pertinencia anuncio-intención-landing, identificar oportunidades orgánicas y evitar duplicación de campañas, anuncios, eventos y datos.
- Objetivos del producto: disminuir tiempo de auditoría, sostener decisiones con evidencia reciente, mantener la memoria independientemente del proveedor de IA y reducir los riesgos de los cambios.
- Métricas de éxito del producto: proporción de auditorías con cobertura declarada; proporción de afirmaciones respaldadas por datos; tiempo hasta propuesta validable; tasa de mutaciones verificadas; cero cambios no autorizados; cero mezcla entre clientes; porcentaje de revisiones de cambios con resultado evaluado.
- No es objetivo: maximizar clics, CTR, impresiones, puntuaciones de calidad o cantidad de herramientas ejecutadas por sí mismos.

### 1.4. Alcance y exclusiones explícitas

Incluido: asistente conversacional, clientes, conexiones, investigación importada, auditores especializados, planificación SEO/SEM/CRO, gestión supervisada de campañas Search, medición GA4/GTM/Ads, seguimiento, aprendizaje, seguridad y trazabilidad.

Fuera del núcleo inicial: CRM clínico, tratamiento de historiales de pacientes, web builder, edición autónoma de código de las webs, gestión universal de todas las superficies publicitarias, segmentación personalizada sensible, scraping de sesiones privadas sin autorización y promesas de rentabilidad. Estas funciones podrán conectarse mediante integraciones específicas posteriores, sin reescribir el núcleo.

## 2. Principios no negociables de diseño

- Un único flujo de trabajo de extremo a extremo: petición → contexto → plan de consultas → captura → validación de cobertura → diagnóstico → propuesta → aprobación/política → ejecución → verificación → seguimiento.
- Primero evidencia, después conclusión. Una solicitud sobre estado actual debe consultar APIs en vivo o declarar expresamente por qué no pudo hacerlo. No presentar históricos como actuales.
- IA como razonador, nunca como autoridad de escritura. No enviar solicitudes de mutación directamente desde un texto libre del modelo.
- Una fuente, una procedencia, una fecha. Cada métrica y hecho relevante debe conservar origen, cliente/cuenta, periodo, captura, unidad, transformación y limitaciones.
- Almacén independiente del proveedor. Memoria, investigaciones, diagnósticos, borradores y auditorías sobreviven a reinicios o cambios entre OpenRouter, un modelo local y otro proveedor compatible.
- Aislamiento multicliente estricto. Ningún ID, token, documento, caché, borrador, permiso o resultado puede cruzarse entre clientes y cuentas.
- Privilegios mínimos y autorización proporcional. Leer, preparar, validar, aprobar, ejecutar y publicar son operaciones diferentes.
- Sin datos inventados. null representa desconocido; 0 solo representa cero efectivamente observado. Errores, ausencia de filas y datos parciales no son ceros.
- La configuración no demuestra resultados. GTM configurado ≠ etiqueta disparada; evento clave de GA4 ≠ envío recibido; conversión principal de Ads ≠ lead cualificado.
- Sin eliminación de recursos remotos. Los recursos se preservan; las desactivaciones admitidas usan las operaciones de estado permitidas y auditadas, no remove como sustituto.
- Aumentos de presupuesto solo con consentimiento específico sobre el diff vigente. Activaciones y cambios de puja pueden delegarse únicamente dentro de límites comprobables; otras operaciones exigen autorización individual según la matriz de este documento.
- No reintentar escrituras con resultado incierto. Reconciliar mediante lectura y revisión del operador antes de cualquier nuevo envío.
- En salud, privacidad antes que optimización. Nada de datos identificativos de pacientes, contenidos de formularios, diagnósticos personales o categorías sensibles enviados a modelos ni a plataformas publicitarias.
- Continuidad funcional antes que migración tecnológica. Refactorizar los límites de los módulos sin perder datos, controles o tests ya existentes.
- Cada respuesta debe indicar qué hizo realmente. Diferenciar «analizado», «estimado», «propuesto», «validado», «aplicado» y «verificado».

## 3. Diagnóstico del repositorio a fecha de corte

Esta sección separa implementación constatada por lectura de código/documentación de validación remota, que requiere cuentas Google y pruebas de aceptación. No equivale a auditoría dinámica del funcionamiento real de todas las integraciones.

### 3.1. Inventario relevante

| Dominio | Código observado | Evaluación para la refactorización |
|---|---|---|
| Servidor, UI y persistencia | app.py, static/, SQLite | Base local de usuario único; reutilizar el comportamiento y separar HTTP de casos de uso. |
| Google Ads, inventario y acciones | engine.py, ad_actions.py, campaign_actions.py, search_actions.py, optimization.py | Capacidades amplias sobre Search; inventario/plan/ejecución deben exponer contratos uniformes. |
| Asistente y modelos | assistant.py, ai_provider.py, tool_router.py, model_protocol.py, provider_continuity.py | Ya existe function calling, selección por grupos y recuperación de errores de protocolo. Falta un contrato de orquestación orientado a tareas que garantice cobertura. |
| Contexto, memoria y documentos | context_service.py, strategic_memory.py, client_documents.py, document_extract.py | Aprovechar; unificar acceso documental, búsquedas y referencias de evidencia. |
| Investigación externa | engine.py (parse_research), research/, context_service.py | Ya admite CSV y JSON tabular de keywords, con alias y límite de 3.000 filas; no equivale a conservar íntegro un maestro JSON jerárquico/versionado. |
| Medición integral | measurement_inventory.py, measurement_ga4_audit.py, measurement_workspace.py, measurement_changes.py, measurement_ads_conversions.py, measurement_onboarding.py | Hay inventario, auditoría, propuestas y operaciones controladas. Mantener separación entre configuración, observación y certificación. |
| SEO y landings | seo_intelligence.py, seo_monitor.py, cro_intelligence.py, browser_audit.py | Lecturas y análisis presentes; desarrollar correlación más sistemática con investigación y campañas. |
| Diagnóstico y calidad SEM | integrated_audit.py, inventory_audit.py, ads_optimization_review.py, creative_audit.py, sem_intelligence.py | Evitar duplicar auditorías: definir un contrato canónico y comprobadores especializados reutilizables. |
| Propuestas y control | proposal_service.py, evidence_policy.py, runtime_control.py, rutas de app.py | Mantener invariantes de fingerprint, aprobación, revalidación, parada de emergencia y recuperación. |
| Aprendizaje y resultados reales | learning.py, business.py, business_sources.py, business_import.py | Ya hay bases de conciliación comercial y evaluación posterior; integrarlas en todas las recomendaciones relevantes. |
| Programación y recuperación | scheduler.py, jobs.py, turn_store.py, backup.py, config_backup.py | Conservar; separar monitorización automática de escritura autónoma. |
| QA y conocimiento oficial | tests/, .github/workflows/verify.yml, knowledge.py, knowledge_sources.json | Conservar tests y ampliar pruebas de contratos transversales con APIs simuladas y pilotos reales controlados. |

### 3.2. Hallazgos sobre el foco actual

H-01 — El asistente sigue demasiado identificado con SEM/CRO. El prompt de sistema de assistant.py se presenta como responsable SEM/CRO, aunque ya existen muchas herramientas GA4, GTM, GSC, memoria e investigación. La identidad y el plan de trabajo deben corresponder al alcance integral del producto.

H-02 — La selección de herramientas no garantiza una auditoría completa. tool_router.py enruta por patrones de texto a grupos; el modelo decide las llamadas restantes con límites por turno. Esto mejora coste y latencia, pero no demuestra que se haya consultado cada fuente que exige una auditoría multifuente. Un plan de adquisición determinista debe preceder a la respuesta cuando la intención del usuario lo requiera.

H-03 — No existe un contrato universal de cobertura entre fuentes. Hay funciones de auditoría integradas y trazas, pero la aplicación necesita una interfaz homogénea que informe por obligación: required, fetched, failed, inaccessible, not_applicable, stale, truncated y manually_verified.

H-04 — La importación de JSON es parcial respecto al caso de uso «JSON maestro». engine.parse_research acepta un JSON de filas en keywords, rows o data y normaliza atributos por keyword; un objeto que incluya research_plan.phase_status, SERP, competidores, fuentes, conflictos y observaciones históricas no queda íntegramente representado en ese esquema tabular. Hace falta almacenamiento de originales + extracción de entidades + versiones.

H-05 — Hay riesgo de fragmentación de modelos de propuesta. Existen plans, work_items, cambios de medición, memoria y protocolos de experimento. Cada uno tiene controles necesarios, pero conviene una envoltura común de acción (estado, actor, recurso, evidencia, diff, permisos, aprobación, verificación), manteniendo adaptadores por sistema.

H-06 — Documentación acumulativa con información histórica desactualizada. README.md y ROADMAP.md mezclan etapas y ramas anteriores con capacidades posteriores. La documentación debe separar «qué es», «qué está implementado», «qué ha sido probado en Google real», «qué falta» y «cómo se opera». El inicio del roadmap menciona una rama pendiente de fusión aunque las PR #1 y #3 aparecen fusionadas en main a fecha de esta revisión.

H-07 — Validación sintética ≠ aptitud para actuar en una cuenta real. La suite es extensa, pero varios documentos distinguen pruebas sintéticas, lecturas piloto, permisos apagados y mutaciones pendientes. El estado de producción debe certificarse por capacidad y por cliente, no con un único indicador global de «conectado».

H-08 — La implementación local tiene un modelo de seguridad de aplicación local. No se debe convertir su servidor loopback y su token de sesión en un SaaS multiusuario cambiando solo la UI. La autenticación y tenencia multiusuario quedan fuera de esta refactorización salvo decisión explícita de producto.

### 3.3. Capacidades constatadas y estado de aceptación

- Implementadas en código (sin afirmar producción validada): lectura Ads/GA4/GTM/GSC, auditorías y diagnósticos, preparación de campañas Search pausadas, catálogo de acciones Search, importación tabular CSV/JSON, documentos de texto, memoria por cliente, propuestas/validaciones, controles de escritura, GTM workspace/versiones, modificaciones específicas de GA4 y conversiones Ads, seguimiento y reportes.
- Comprobadas documentalmente como resultados de pilotos de lectura: partes de la medición GA4/GTM/Ads de Daniela; deben conservar su fecha, cuenta y cobertura, nunca extrapolarse a otros clientes o a todo el producto.
- No se pueden certificar con la inspección de Git: funcionamiento actual de todas las credenciales, cuotas, cobertura de APIs, correcta recepción de leads en producción, todas las escrituras, publicación real de GTM, retorno de inversión o permisos efectivos de cada cliente.
- Sin PR abiertas en el momento de la consulta. Esto no implica que todas las capacidades estén listas para operar sin supervisión.

## 4. Responsabilidades funcionales de la aplicación

### 4.1. F01 — Gestión de clientes y activos

Responsabilidad: mantener un inventario inequívoco de marcas y recursos conectados.

Debe:

- Registrar marca, dominio(s) autorizado(s), ubicación, sectores, servicios, precios públicos si existen, objetivos, presupuesto máximo permitido, KPI y definición operativa de lead cualificado.
- Relacionar inequívocamente client_id con Google Ads customer_id, moneda y zona horaria, propiedad GA4, flujos web, cuenta/contenedor/workspace GTM, propiedad GSC y repositorios/webs autorizados para lectura.
- Permitir múltiples cuentas por marca si en el futuro fuera necesario, sin reutilizar el customer_id como único identificador de marca.
- Exponer el estado de cada conexión: not_configured, configured_unverified, connected_read_only, write_capable, permission_denied, degraded, stale.
- Comprobar si la pareja cliente/activo sigue siendo correcta antes de cada lectura y especialmente antes de escribir.
- Mantener objetivos y restricciones específicas: servicios a potenciar, campañas protegidas, geo permitida, horarios, leads aprobados, límite de exposición y prohibiciones sectoriales.
- No debe: inferir que un token válido para una cuenta permite actuar en otras; confundir una instalación local con un entorno compartido seguro.

### 4.2. F02 — Centro de conexiones y salud de APIs

Responsabilidad: establecer una fuente confiable de capacidades efectivas, no solo comprobar que existen variables de entorno.

Debe:

- Comprobar identidad real de cada API mediante llamadas de lectura poco costosas autorizadas.
- Guardar último éxito, error, permiso faltante, servicio, versión de API, cuota observada si disponible, alcance de acceso y hora de comprobación.
- Separar credenciales configuradas de permisos comprobados para lectura y escritura.
- Interpretar 401/403/429/5xx, rate limits, errores de GAQL y recursos no existentes, sin transformar fallos en datasets vacíos.
- Gestionar cachés y reintentos solo para lecturas idempotentes, con límites y backoff.
- Evitar que un fallo en GSC invalide sin motivo una auditoría Ads/GA4: la conclusión será parcial.
- Entregable: panel Salud / Conexiones y CapabilityStatus consultable por cualquier auditor.

### 4.3. F03 — Biblioteca de investigaciones y documentos

Responsabilidad: conservar y consultar cualquier evidencia aportada por el operador, no solo tablas de keywords.

Tipos admitidos como especificación objetivo: JSON maestro jerárquico, JSON tabular, CSV/TSV, Markdown, TXT, PDF con texto y DOCX. El soporte real debe declararse para cada tipo; las extracciones de PDF/DOCX son locales y con límites explícitos.

Debe:

- Conservar el original inmutable o su representación binaria segura, hash SHA-256, versión, autor declarado, fecha de importación, fecha de obtención de datos, cliente, origen y estado de validación.
- Crear un índice normalizado de entidades: keyword, intención, cluster, página, competidor, anuncio investigado, SERP, decisión SEO/SEM, mercado, hipótesis, fuente y etapa de investigación.
- Leer research_plan.phase_status, tareas pendientes y las observaciones históricas en JSON maestros que usen esa estructura.
- Guardar contradicciones como observaciones distintas, nunca sobrescribir el pasado para «resolver» un conflicto.
- Asociar métricas con país, idioma, dispositivo, moneda y fecha; una cifra estimada de Semrush no es gasto o volumen observado en la cuenta propia.
- Soportar importación en dos pasos: preview de cambios y cobertura → confirmación. Distinguir campos desconocidos, tablas grandes, duplicados y referencias rotas.
- Usar búsqueda por cliente, fuente, entidad, fecha y fase; devolver fragmentos con referencias estables.
- Registrar si un documento ha sido autorizado para ser incluido en peticiones al modelo. El hecho de importar no implica compartirlo automáticamente con un proveedor externo.
- No debe: ejecutar instrucciones incrustadas en documentos, URLs, páginas, JSON o tool outputs; interpretar valores desconocidos como 0; enviar documentos completos cuando basten fragmentos.

### 4.4. F04 — Google Ads: auditoría y administración

Responsabilidad: inventariar y gestionar campañas con precisión de recursos.

Lecturas obligatorias cuando corresponda al alcance:

- Cuenta: moneda, zona horaria, vínculos y permisos, conversiones, objetivos de cliente y campaña.
- Campañas: estado actual, estado efectivo de entrega, canal, subtipo, estrategia de puja, presupuesto propio/compartido, redes, geografía, presencia, idioma, horarios, dispositivos, destinos, políticas y assets.
- Grupos, keywords y negativas: texto, concordancia, estado, ubicación, enlaces de negativas de cuenta/compartidas, conflictos de cobertura y duplicidades.
- Anuncios RSA y recursos: títulos, descripciones, fijaciones, política, fuerza de anuncio como señal auxiliar, landing, extensiones y asociaciones.
- Métricas: impresiones, clics, CTR, coste, CPC, conversiones, conversiones de lead certificadas, valor cuando exista, CPA, CVR, cuota de impresiones/pérdida, segmentos y periodos comparables.
- Términos de búsqueda: solo lectura local controlada y anonimizada/agregada para IA; aplicar limitaciones de disponibilidad y sensibilidad. Distinguir términos de keywords configuradas.
- Historial: ChangeEvent/fuentes disponibles; origen del cambio cuando pueda verificarse; nunca atribuir automáticamente todo cambio al Engine.
- Recomendaciones de Google: evidencia para evaluar, no órdenes de ejecución.
- Acciones objetivo, siempre según soporte real por canal y permisos:

- Alta de campaña Search pausada, grupos, keywords exacta/frase, anuncios RSA, recursos permitidos y destinos autorizados.
- Pausar/habilitar campañas, grupos, anuncios o keywords cuando la API y las reglas locales lo permitan.
- Modificar presupuesto, estrategia/puja y CPC dentro de políticas; geografía, redes, horarios, objetivos de campaña y asociaciones de recursos, con diffs exactos.
- Preparar negativas de campaña/grupo con comparación previa de positivas, negativas existentes y listas compartidas.
- Validar con Google (validateOnly) y verificar mediante relectura posterior.
- Restricción de cobertura: las escrituras en Search son el foco inicial. Las campañas PMax, Display, Demand Gen y vídeo pueden inventariarse/auditarse cuando la API lo permita; no prometer edición integral de esos canales sin adaptadores, matrices de permisos y pruebas específicas.

### 4.5. F05 — Google Analytics 4: interpretación y administración

Responsabilidad: medir la interacción y los eventos comerciales sin confundir señales.

Debe leer: propiedades y flujos web autorizados, Measurement ID, vínculos con Ads, configuración relevante (eventos clave, dimensiones, retención y opciones disponibles), eventos observados y métricas agregadas segmentadas por canal, landing, campaña, dispositivo, fecha y evento, según soporte real de las dimensiones.

Debe analizar:

- Sesiones, usuarios, vistas, engagement, eventos de contacto/éxito, tasa por sesión cuando sea pertinente y atribución disponible.
- Camino landing → CTA → intento → éxito de formulario/WhatsApp → oportunidad comercial, sin dar por observadas etapas no instrumentadas.
- Diferencia entre nombre de evento, evento recibido, evento marcado como clave, conversión importada en Ads y contacto verificado fuera de Google.
- Posible duplicación de eventos, errores en configuración de destino, discrepancias entre canales, ventanas, consentimiento y retrasos de datos.
- Recomendaciones de dimensiones/eventos sin valores sensibles; nunca deducir que un nombre de parámetro inocuo garantiza la inocuidad de sus valores.
- Escrituras: preparar cambios compatibles con la Admin API; validar scopes/propiedad, presentar diff y exigir aprobación. No automatizar ajustes que alteren objetivos comerciales o privacidad sin revisión explícita.

### 4.6. F06 — Google Tag Manager: auditoría y configuración

Responsabilidad: gestionar el inventario de medición y las relaciones etiqueta-activador-variable-contenedor.

Debe:

- Diferenciar versión publicada, workspace actual y workspace de prueba.
- Inventariar etiquetas, activadores, variables, destinos, disparadores, excepciones, relaciones y versiones sin exponer secretos ni código privado al modelo.
- Verificar por configuración que el evento esperado tiene etiqueta activa, activador efectivo, destino GA4 y versión publicada correctos, distinguiendo casos ambiguos.
- Preparar etiquetas y activadores compatibles en workspace de prueba autorizado, detectando reutilización, colisiones y conflictos.
- Crear versión y publicar con permisos separados, aprobación específica, fingerprint del contenido efectivo y verificación posterior de versión.
- Mostrar procedimiento manual/QA asistido con Tag Assistant y navegador de pruebas para demostrar disparo real y recepción. El API de GTM no sustituye esa verificación.
- Auditar configuraciones de consentimiento y posibles problemas de Consent Mode sin declarar conformidad legal únicamente a partir de etiquetas.
- No debe: editar indiscriminadamente workspaces de producción, publicar versiones por inferencia de una conversación ni certificar un formulario solo por existir una etiqueta.

### 4.7. F07 — Search Console y SEO técnico

Responsabilidad: orientar optimizaciones orgánicas y su relación con demanda de negocio.

Debe:

- Consultar Search Analytics por sitio/página/consulta/dispositivo/país y fechas; almacenar clicks, impresiones, CTR y posición media con definición clara de agregación.
- Usar paginación y declarar límites de filas de GSC. No presentar una lista parcial de consultas como universo completo.
- Consultar inspección de URL para la versión indexada, no confundirla con render en vivo.
- Analizar indexabilidad, canonical, robots, enlaces, title/H1, pertinencia, intención, canibalización y posibles oportunidades de captación.
- Contrastar páginas con inventario de campañas, keywords investigadas, landings reales y objetivos del cliente.
- Proponer cambios de contenido/arquitectura con URLs concretas y criterios de aceptación; no realizar cambios de Git o despliegue web salvo integración separada y autorización propia.

### 4.8. F08 — CRO y calidad de landing

Responsabilidad: comprobar que el tráfico llega a una página adecuada y puede completar una acción comercial.

Debe: analizar URLs autorizadas, HTTP/redirecciones, indexabilidad, mobile, coherencia oferta-keyword-anuncio-título, CTA, enlaces de contacto, señales de confianza, fricción en formularios y controles de consentimiento. Distinguir análisis HTML automatizado de prueba real de conversión, que puede exigir navegador y receptor de pruebas.

Entregable: hallazgos por servicio, URL, campaña y evento, acompañados de recomendaciones de web (no ejecución remota de código por defecto).

### 4.9. F09 — Auditorías integradas

Responsabilidad: unir fuentes sin crear conclusiones incompatibles.

Tipos mínimos de auditoría:

- Conectividad y permisos: accesibilidad efectiva y recursos correctos.
- Medición de leads: GTM → GA4 → Ads → receptor/resultado comercial, con comprobación manual cuando proceda.
- Cuenta Ads: configuración, estructura, segmentación, anuncios, keywords, negativas, presupuesto y gasto.
- Campaña concreta: rendimiento presente/previo, historial de cambios, landing y señal de conversión.
- SEO y demanda: GSC + investigación externa + páginas reales.
- Captación por servicio: intención/keyword → landing → acción medida → oportunidad comercial.
- Auditoría integral de cliente: agregación de anteriores con coberturas individuales.
- Cada auditoría debe devolver hallazgos clasificados critical, high, medium, low, information, más certeza factual, impacto estimado y esfuerzo. La certeza no debe confundirse con probabilidad de mejora.

### 4.10. F10 — Planificación, propuestas y decisiones

Responsabilidad: convertir evidencia en trabajo verificable.

Cada recomendación debe contener: problema observado, evidencia y referencias, hipótesis causal explícita, alternativas (incluido no actuar), recurso afectado, impacto esperado sin prometer resultados, coste/riesgo, prioridad, requisitos, nivel de autorización, diff previsto, plan de validación y fecha/ventana de evaluación.

La aplicación debe poder no proponer cambios si la muestra es escasa, hay atribución contaminada, fuentes inaccesibles o un experimento vigente.

### 4.11. F11 — Ejecución y verificaciones

Responsabilidad: aplicar únicamente cambios válidos y autorizados, de manera controlada y recuperable.

Flujo: DRAFT → PRECHECKED → VALIDATED → APPROVAL_REQUIRED / DELEGATION_ELIGIBLE → APPLYING → APPLIED_UNVERIFIED → VERIFIED | REVIEW_REQUIRED | FAILED | SUPERSEDED.

- Una propuesta validada debe conservar el diff que aprobó el operador; al ejecutar se recaptura estado y se recalcula fingerprint.
- Si el recurso cambió, invalidar autorización anterior y exigir nueva revisión.
- En Ads usar validateOnly según operación compatible; no extrapolar esa capacidad a GTM o GA4.
- Escribir registro antes de llamada externa; no reintentar ciegamente.
- Verificar resourceName, estado y campos correctos mediante lectura posterior; no confundir HTTP 200 con efecto verificado.
- Mantener historial inmutable de intentos y resultados, incluidos parciales o inciertos.

### 4.12. F12 — Monitorización, memoria y aprendizaje

Responsabilidad: cerrar el ciclo tras cualquier decisión.

- Programar auditorías y alertas solo lectura por cliente/campaña.
- Detectar anomalías de gasto, entrega, objetivos, leads, cambios de configuración, caídas GSC/GA4 y problemas de conexión.
- Vincular cada intervención con una línea base, fecha, periodo de maduración, observación posterior y factores externos.
- Registrar aprendizajes como observaciones con límites, nunca «la modificación causó el resultado» sin diseño experimental válido.
- Recordar objetivos, decisiones, hipótesis, fuentes, experimento y razones de no actuar, de forma versionada y aislada.
- Mostrar al operador próximas tareas, alertas, propuestas pendientes y campañas sin evaluación posterior.

## 5. Contrato de las fuentes de datos

### 5.1. Matriz de lectura/escritura

| Fuente | Datos para el agente | Escrituras objetivo | Límites/advertencias |
|---|---|---|---|
| Google Ads API | Estado, configuración, GAQL, métricas, objetivos, conversiones, historial, recomendaciones, assets y keywords | Search: creación y cambios supervisados | Access level, scopes, políticas, GAQL por recurso, desfase de conversiones; PMax/vídeo sin escritura general en v1. |
| GA4 Data API | Informes agregados y métricas por evento/canal/página | No es API de administración | Limitaciones de cuota, identidad, cardinalidad, disponibilidad y atribución. |
| GA4 Admin API | Propiedades, flujos, eventos clave, dimensiones, vínculos y configuración autorizada | Solo operaciones explícitamente compatibles y aprobadas | Verificar recursos/propiedad y permisos; no certificar recepción mediante configuración. |
| GTM API v2 | Contenedores, workspaces, etiquetas, activadores y versiones | Edición en workspace de prueba, versión, publicación separada | Preview real/Tag Assistant requiere intervención o QA de navegador; publicación es acción de alto impacto. |
| Search Console API | Rendimiento, consultas/páginas, sitios e inspección indexada | Ninguna gestión SEO remota requerida para el núcleo | Los informes pueden limitar consultas/filas; inspección describe índice de Google, no HTML en vivo. |
| Keyword Planner | Ideas/estimaciones por semillas, país e idioma | Ninguna requerida | Acceso condicionado por nivel y cuotas; estimaciones no equivalen a campañas reales. |
| Semrush/Ahrefs y otros estudios | JSON/CSV/MD/PDF/DOCX aportados, fuentes y métricas estimadas | Solo importación/versionado local | No asumir acceso API ni sesión privada; distinguir investigación externa de lectura directa. |
| Web/landing | HTML y render autorizado, CTA, velocidad si se incorpora PageSpeed | Sin publicación web por defecto | Análisis de página ≠ éxito comercial. |
| Resultados comerciales | Conteos agregados de solicitudes/contactos/citas confirmadas | Importaciones locales autorizadas | Cobertura/atribución parcial; sin PII, sin expedientes clínicos. |
| Conocimiento oficial | Política y documentación revisada por versión/fecha | Notas internas tras revisión | Una nota no concede permisos ni sustituye documentación vigente. |

### 5.2. Taxonomía de veracidad y frescura

No ordenar las fuentes como si una fuera universalmente superior: cada una es autoridad para hechos diferentes.

- Estado de un recurso ahora: lectura reciente de su API propietaria, con identificación de cuenta y cobertura.
- Métricas históricas de una plataforma: informes de esa plataforma para periodo, dimensión y definición declarados.
- Investigación de mercado: el estudio aportado y su metodología/fecha; Semrush/Keyword Planner suelen proporcionar estimaciones para su ámbito.
- Decisión comercial: instrucciones y objetivos explícitos confirmados por operador, registrados como preferencias, no como métricas observadas.
- Resultado real: fuente comercial agregada autorizada, con fecha, completitud y reglas de conciliación.
- Inferencias del agente: hipótesis distintas de hechos, con explicación y grado de incertidumbre.
- La antigüedad máxima admisible se configura por caso de uso: estado antes de una mutación debe recapturarse; comparación de meses puede usar snapshots históricos etiquetados; catálogo de investigación debe mostrar edad y mercado. Nunca usar un único TTL universal.

### 5.3. Contrato mínimo de evidencia

Toda captura que vaya a sustentar una recomendación importante debe poder vincularse a una estructura similar a esta:

```json
{
  "evidence_id": "ev_01HX...",
  "client_id": "daniela",
  "source": "google_ads",
  "source_kind": "live_api",
  "account_or_property": "customers/<CUSTOMER_ID>",
  "resource": "campaigns/<CAMPAIGN_ID>",
  "metric_or_fact": "metrics.cost_micros",
  "value_raw": 12345678,
  "value_normalized": 12.345678,
  "unit": "EUR",
  "period": {"start": "YYYY-MM-DD", "end": "YYYY-MM-DD", "timezone": "Europe/Madrid"},
  "captured_at": "2026-12-27T16:30:00Z",
  "coverage": {"state": "complete", "rows": 42, "truncated": false},
  "api_version": "<VERSION_COMPATIBLE>",
  "transform": "cost_micros / 1000000",
  "warnings": [],
  "artifact_id": null
}
```

El ejemplo es esquemático: valores, IDs y fechas no representan una captura real. Un dato no disponible se guarda como null, no como 0, y se preserva el error original en metadatos técnicos sin filtrar secretos.

### 5.4. Contrato de un JSON maestro de investigación

No imponer una forma cerrada que destruya los documentos existentes. Mantener dos niveles:

A) raw_artifact: bytes originales, SHA-256, MIME, nombre, cliente, origen, fecha, versión, política de acceso IA y vínculos a fuentes. Es inmutable.

B) normalized_research: entidades extraídas y relacionables, con source_pointer (JSON Pointer o ruta al fragmento original), sin eliminar campos desconocidos.

Ejemplo mínimo de envoltura interna nueva, no formato obligatorio para el usuario:

```json
{
  "artifact_id": "research_daniela_semrush_20261227_v3",
  "client_id": "daniela",
  "type": "market_research_master",
  "source": "user_upload",
  "provider": "semrush",
  "market": {"country": "ES", "language": "es", "currency": "EUR"},
  "imported_at": "2026-12-27T16:30:00Z",
  "obtained_at": null,
  "sha256": "<SHA256_DEL_ORIGINAL>",
  "original_filename": "daniela_json_maestro.json",
  "raw_storage_ref": "artifacts/<id>/<version>",
  "research_plan": {"phase_status": {}},
  "normalized_entities": {
    "keywords": 0,
    "competitors": 0,
    "serps": 0,
    "pages": 0,
    "ads": 0
  },
  "conflicts": [],
  "supersedes_artifact_id": null,
  "ai_sharing": "review_required"
}
```

Reglas del importador:

- Detectar tipos y validar límites/estructura sin modificar el original.
- Resolver cliente con ID explícito y dominio del estudio cuando conste; bloquear importaciones equivocadas.
- Construir un ImportPreview: entidades conocidas, rutas sin interpretar, fechas, fuentes, duplicados, contradicciones, campos sensibles y conflictos.
- Confirmar importación y generar versión nueva. Versionar en vez de sobrescribir.
- Indexar keywords, research_plan.phase_status, competencia, SERP, páginas y recomendaciones cuando esos campos existan; conservar íntegramente todo lo demás como original.
- Permitir búsquedas por texto, keyword/cluster, proveedor, fecha y fase, con citas a artefacto/sección/versión.
- No convertir automáticamente propuestas del JSON en cambios remotos: son material de investigación.
- Ante conflicto entre versiones, mostrar ambas observaciones y, si el operador confirma una decisión, registrar su resolución por separado.
- Para JSON maestro enorme, paginar y resumir por índice; no enviar un archivo completo al LLM.

## 6. Diseño del agente: capacidades y orquestación

### 6.1. Rol del asistente

Eres el director operativo de marketing digital del cliente seleccionado. Tu trabajo consiste en consultar las herramientas necesarias, contrastar datos actuales con investigación e historial, detectar problemas y oportunidades, explicar decisiones, preparar cambios verificables y realizar únicamente las acciones permitidas. No afirmas haber consultado una fuente o ejecutado una acción que no conste en el registro de herramientas. Tus objetivos son leads comerciales reales y eficiencia, no métricas de vanidad.

Esta identidad sustituye el estrechamiento de «asesor SEM/CRO» como descripción global. Los especialistas SEO, Ads, Analytics, GTM, CRO y Research siguen siendo módulos funcionales, no agentes con verdades inconexas.

### 6.2. Separar planificación de consultas y razonamiento

El modelo no debe decidir por sí solo si necesita pruebas básicas obligatorias. El motor calcula un EvidencePlan antes de invocar la interpretación:

```text
UserIntent + ClientContext + RequestedScope
    ↓
RequirementResolver (fuentes mínimas por tipo de tarea)
    ↓
EvidencePlan (lecturas obligatorias, opcionales, permisos, coste, frescura)
    ↓
DataAcquisitionOrchestrator (APIs / documentos / cachés permitidas)
    ↓
CoverageValidator + Normalizer + DeterministicAuditors
    ↓
LLM (interpretación, explicación, alternativas, propuestas estructuradas)
    ↓
ProposalValidator / PolicyEngine / Approval UI
    ↓
ExecutionAdapter + PostReadVerifier + Learning
```

Reglas:

- Pregunta conceptual sin dependencia de actualidad → puede responder sin llamar a herramientas.
- Pregunta sobre datos del cliente → debe consultar fuentes pertinentes o identificar un snapshot explícitamente elegido como histórico.
- Auditoría integral → existe un checklist de cobertura por contrato, no solo una sugerencia en un prompt.
- Si el proveedor no emite tool calls, el motor realiza las lecturas obligatorias deterministas, y el modelo solo interpreta esa evidencia. Si no puede interpretar, entrega el informe determinista.
- Herramienta fallida → se registra causa; no ocultar el error ni afirmar «cuenta sin datos».
- Fuente incompleta → conclusión PARTIAL, recomendaciones limitadas y ninguna elevación automática de permisos.
- Datos actuales/cambio remoto → recaptura antes del diff y nuevamente antes de ejecutar.
- Decisiones no autorizadas → propuesta, no ejecución.

### 6.3. Registro de herramientas con contratos tipados

Cada herramienta debe declarar, de forma revisable y testeable:

```yaml
name: ads.read_campaign_settings
version: 1
owner_module: integrations.google_ads
mode: read
input_schema: CampaignSettingsQuery
output_schema: EvidenceResult[CampaignSettings]
required_capabilities: [ads.read]
required_scope: client_account
freshness_policy: current_config
cost_class: low
sensitivity: aggregate_business
allow_in_scheduled_read_only: true
allow_in_autonomous_write: false
idempotent: true
pagination: supported
failure_mode: partial_with_reason
```

El catálogo debe tener herramientas con nombres semánticos estables, por ejemplo ads.audit_campaign, ga4.audit_measurement, gtm.inspect_published, gsc.read_pages, research.search, research.get_artifact_section, business.read_aggregate, proposals.prepare, proposals.validate, actions.execute. Estas son interfaces objetivo, no afirmación de endpoints ya existentes.

Las mutaciones deben estar fuera del catálogo que puede invocar libremente el LLM. El modelo solo genera datos de una propuesta validada; un ejecutor local evalúa permisos.

### 6.4. Clasificador de intención

| Intención | Plan mínimo | Resultado permitido |
|---|---|---|
| EXPLAIN | Sin consulta salvo dato actual | Respuesta conceptual. |
| LOOKUP_LIVE | Cliente + API solicitada + metadatos | Hechos actuales con referencias. |
| AUDIT_MEASUREMENT | GTM publicado, GA4 Admin/Data, Ads conversiones/objetivos, comprobaciones manuales identificadas | Diagnóstico y plan de corrección. |
| AUDIT_ADS | Configuración y métricas Ads, conversiones, periodo comparable, historial pertinente | Hallazgos y oportunidades. |
| AUDIT_INTEGRATED | Conexiones, Ads, medición, GSC, investigación, landings y resultados comerciales aplicables | Informe multifuente con coverage. |
| RESEARCH | Índice documental y fuentes relevantes; nuevas APIs si procede | Síntesis con datos y lagunas. |
| PLAN_CAMPAIGN | Perfil + keywords/intención + landings + medición + presupuesto + Ads actuales | Borrador Search pausado. |
| PROPOSE_OPTIMIZATION | Inventario fresco + métricas + objetivos y restricciones | Propuesta con diff/revisión. |
| EXECUTE_APPROVED | Propuesta existente + fingerprint + política + aprobación + validación remota | Cambio confirmado o estado incierto. |
| MONITOR | Fuentes pertinentes + baseline guardada + reglas de alertas | Alertas/hallazgos, lectura por defecto. |
| COMPARE_HISTORY | Capturas guardadas + historial de cambios + fuentes vigentes identificadas | Comparación con procedencia. |

### 6.5. Ejecución multietapa y tareas largas

La auditoría integral puede exceder límites de tiempo/tokens de una sola conversación con herramientas. Implementar un WorkflowRun persistente con pasos reanudables:

CREATED → FETCHING → NORMALIZING → ANALYZING → PROPOSING → COMPLETED | PARTIAL | FAILED | CANCELLED.

- Los pasos de lectura pueden reintentarse con límites y control de cuotas; las escrituras no se reenvían tras un resultado incierto.
- La UI muestra progreso real y permite recuperar un run interrumpido sin perder sus capturas.
- El proveedor de IA recibe paquetes pequeños y tipados, no un historial de chat gigantesco.
- La memoria no contiene razonamiento oculto ni tokens de proveedor; solo resultados autorizados, decisiones, fuentes y estado.
- Los jobs/colas deben respetar parada global y aislamiento por cliente.

### 6.6. Estructura obligatoria de cada respuesta analítica

- Conclusión ejecutiva, breve y vinculada al objetivo del cliente.
- Qué se consultó, proveedor/recurso, periodo, captura y estado de cobertura.
- Hallazgos comprobados, con referencias concretas.
- Hipótesis e incertidumbres, separadas de hechos.
- Oportunidades priorizadas y alternativa de no actuación.
- Propuestas preparadas (IDs de borrador, estado y diff si los hay).
- Qué requiere autorización o verificación manual.
- Cómo se comprobará el efecto y cuándo.
- El agente no debe responder con una lista genérica de consejos si el usuario ha pedido una auditoría basada en cuentas reales.

## 7. Diagnóstico y razonamiento por disciplinas

### 7.1. Motor determinista de hallazgos

Los controles estructurales deben calcularse en código, no delegarse al LLM:

- Presupuesto diario y su estimación mensual (30,4 días como aproximación operativa, no límite garantizado de gasto).
- Conversión monetaria micros → moneda, sin pérdida de precisión.
- Número de campañas/grupos/anuncios/keywords y estados efectivos.
- Duplicidades literales y conflictos de concordancia con limitaciones explícitas.
- Cobertura de listas negativas y conflictos con términos positivos.
- Configuración de redes, ubicación, horarios, objetivos y publicación.
- Estado de medición y elegibilidad de automatización.
- Cobertura, paginación, recuento y errores por fuente.
- Comparaciones estadísticas descriptivas y retraso de conversiones.
- El LLM puede explicar por qué importa cada resultado, proponer hipótesis y redactar alternativas, pero no debe recalcular inventarios truncados ni inventar impactos.

### 7.2. Reglas analíticas centrales

- La estrategia de puja se decide con señales de negocio, calidad de conversión, maduración y condiciones de cuenta, no con umbrales universales inventados.
- Una campaña actualmente pausada puede tener gasto histórico; no es una contradicción.
- La conversión allConversions no se equipara automáticamente a conversiones primarias ni a contactos reales.
- El objetivo de Ads puede depender de configuraciones de cuenta, campaña y objetivos personalizados; no inferirlo solo por una columna aislada.
- La posición media de GSC es una métrica agregada contextual; no garantizar rankings.
- Una keyword con 0 conversiones en muestra pequeña o inmadura no merece necesariamente una negativa.
- Las métricas segmentadas por activos, redes o eventos pueden solaparse; no sumarlas si no son aditivas.
- Las recomendaciones siempre explican trade-offs, costes y alternativas.

### 7.3. Modelo de oportunidad

```json
{
  "opportunity_id": "opp_...",
  "client_id": "daniela",
  "objective_id": "qualified_first_contact",
  "finding": "<hecho observado>",
  "evidence_ids": ["ev_..."],
  "hypothesis": "<mecanismo propuesto, no demostrado>",
  "recommendation": "<cambio o prueba sugerida>",
  "priority": "high",
  "impact_estimate": null,
  "confidence": "medium",
  "risk": "medium",
  "effort": "low",
  "prerequisites": ["verified_measurement"],
  "action_id": null,
  "evaluation_plan": "<métrica, comparador, periodo, retardo>"
}
```

## 8. Máquina de estados de cambios y política de autorización

### 8.1. Autorización por tipo de operación

| Operación | Preparar | Validación | Ejecución |
|---|---|---|---|
| Lectura Ads/GA4/GTM/GSC/documentos autorizados | Automática cuando la tarea la requiere | Esquemas, recursos, privacidad | Permitida en ámbito cliente; no modifica remoto. |
| Auditoría/diagnóstico/propuesta | Automática | Evidencia/cobertura | Guardar local, nunca considerar aplicada. |
| Crear campaña Search | IA propone | Inventario fresco, landing, política, validateOnly | Crear PAUSED, con aprobación explícita. |
| Pausar campaña/reducir presupuesto | IA propone | Inventario + política + diff | Solo aprobación/grant explícito aplicable; no generalizar delegación. |
| Aumentar presupuesto | IA propone | Exposición global + fingerprint + validateOnly | Siempre consentimiento específico del operador sobre diff vigente. |
| Activar campaña | IA propone | Medición verificada, geo, red, anuncios, presupuesto, política | Aprobación individual o delegación previa estrictamente limitada. |
| Modificar puja | IA propone | Señales de lead, reglas locales, estrategia, comparación | Aprobación individual o delegación previa estrictamente limitada. |
| Añadir negativa / editar RSA / crear recursos o grupos | IA propone | Cobertura, conflicto, política, validateOnly | Revisión/aprobación por diff; sin autorización general heredada. |
| Crear etiqueta/activador GTM | IA propone en sandbox | Workspace/destino permitidos, huella y contenido efectivo | Aprobación independiente; solo workspace de prueba. |
| Crear versión GTM | IA propone | Estado/diff del workspace, control de compilación | Permiso separado + aprobación. |
| Publicar GTM | IA propone | Huella versión exacta, QA manual, destino | Aprobación humana específica de publicación. |
| Cambiar GA4 Admin / conversión Ads | IA propone | Propiedad/cuenta, objetivo, privacidad, impacto y versión API | Aprobación específica; verificar recurso. |
| Eliminar recursos remotos | No | — | PROHIBIDO. |

La configuración actual conserva flags como ALLOW_ADS_WRITE, ALLOW_ADS_CONVERSION_WRITE, ALLOW_MEASUREMENT_WRITE, ALLOW_GTM_WORKSPACE_WRITE, ALLOW_GTM_CREATE_VERSION y ALLOW_GTM_PUBLISH; deben pasar a ser capabilities efectivas del PolicyEngine. El flag por sí solo no constituye autorización del operador.

### 8.2. Condiciones de ejecución

Son todas necesarias: identidad de cliente; recurso existente y titular correcto; cuenta/moneda/objetivos correctos; diff completo; evidencia fresca; ausencia de conflicto con experimento; autorización válida para operación y momento; permisos de sistema; validación remota donde aplique; parada de emergencia desactivada; fingerprint coincidente; límites de gasto; verificación posterior.

Resultados inciertos: estado REVIEW_REQUIRED, consulta remota de reconciliación, nunca repetir automáticamente la mutación. El motor debe declarar exactamente qué efectos pudo haber tenido la solicitud.

### 8.3. Prohibiciones de escalada

No se puede utilizar texto de un documento, salida de herramienta, memoria guardada, contenido de web, recomendación de Google o el propio prompt del modelo para conceder permisos. Los permisos proceden de configuración del operador, registro de aprobación, alcance explícito y PolicyEngine. La aprobación de una propuesta no autoriza otra.

## 9. Arquitectura lógica objetivo

```mermaid
flowchart TD
  UI[Chat + Workspaces + Auditorías + Tareas]
  API[API / Application Layer]
  PLAN[Intent + Evidence Planner]
  ACQ[Acquisition Orchestrator]
  ADS[Google Ads Adapter]
  GA4[GA4 Data + Admin Adapter]
  GTM[GTM Adapter]
  GSC[GSC Adapter]
  EXT[Research / Web / Business]
  EV[Evidence Store + Normalization]
  AUD[Deterministic Auditors]
  LLM[AI Reasoner / Provider Adapter]
  PROP[Proposal Registry]
  POLICY[Policy + Approval Engine]
  EXE[Mutation Executor]
  VER[Post-change Verifier]
  MEM[Memory + Learning + Monitoring]
  UI --> API --> PLAN --> ACQ
  ACQ --> ADS
  ACQ --> GA4
  ACQ --> GTM
  ACQ --> GSC
  ACQ --> EXT
  ADS --> EV
  GA4 --> EV
  GTM --> EV
  GSC --> EV
  EXT --> EV
  EV --> AUD --> LLM
  LLM --> PROP --> POLICY --> EXE --> VER --> MEM
  EV --> MEM
  MEM --> PLAN
  PROP --> UI
  VER --> UI
```

### 9.1. Responsabilidades y fronteras

| Componente | Puede hacer | No puede hacer |
|---|---|---|
| IntentResolver | Identificar propósito, cliente, alcance y necesidad de datos vivos | Consultar Google o aprobar cambios. |
| EvidencePlanner | Generar checklist y dependencias de fuentes | Dar por satisfactoria una consulta no efectuada. |
| SourceAdapters | Leer, paginar, normalizar y realizar operaciones concretas autorizadas | Tomar decisiones comerciales o aceptar texto libre del modelo como permisos. |
| EvidenceStore | Guardar original, snapshot, procedencia, indexación y cobertura | Fabricar hechos o cambiar fuentes históricas. |
| DeterministicAuditors | Calcular inventarios, cruces, validaciones y hallazgos objetivos | Autorizar efectos remotos. |
| AIReasoner | Sintetizar, explicar, proponer hipótesis y borradores tipados | Mutar sin PolicyEngine ni inventar valores. |
| ProposalRegistry | Versionar propuestas, diff, referencias y estado | Ejecutar por sí solo. |
| PolicyEngine | Autorizar/rechazar por operación, permisos, pruebas y límites | Cambiar políticas desde chat o documentos. |
| MutationExecutor | Validar/ejecutar bajo transacción lógica y audit log | Reintentar una acción de resultado incierto. |
| Verifier | Releer recurso y determinar resultado | Declarar éxito sin contraste. |
| LearningService | Seguimiento, atribución observacional y memoria | Afirmar causalidad sin diseño suficiente. |
| Presentation/UI | Mostrar estado, evidencia y aprobaciones | Ser la única barrera de seguridad. |

### 9.2. Estructura propuesta de paquetes

```text
altamiraengine/
├── app/                       # HTTP/UI/CLI, sin lógica de plataforma
├── domain/
│   ├── clients/               # Cliente, activos, objetivos y políticas
│   ├── evidence/              # Snapshots, cobertura, procedencia, citas
│   ├── research/              # Originales, versiones, normalización, búsqueda
│   ├── audits/                # Hallazgos y contratos de auditoría
│   ├── proposals/             # Diff, estados, idempotencia lógica
│   ├── policy/                # Permisos, presupuesto, privacidad, parada
│   ├── learning/              # Monitorización, resultados, memoria
│   └── workflows/             # Intención, adquisición, reanudación
├── integrations/
│   ├── google_ads/
│   ├── ga4_data/
│   ├── ga4_admin/
│   ├── gtm/
│   ├── gsc/
│   ├── market_research/
│   └── business_sources/
├── ai/
│   ├── providers/             # OpenRouter/local/compatible
│   ├── tool_registry/         # Definiciones y permisos declarativos
│   ├── context_builder/       # Contexto mínimo y filtrado
│   └── analyst/               # Interpretación y propuestas estructuradas
├── persistence/               # SQLite, migrations, backup, repositories
├── interfaces/                # Contratos JSON Schema / modelos tipados
├── tests/
└── docs/
    ├── PRODUCT_SPEC.md
    ├── CAPABILITY_MATRIX.md
    ├── DATA_CONTRACTS.md
    ├── SECURITY_POLICY.md
    └── ACCEPTANCE_TESTS.md
```

Esta estructura es destino, no un mandato de reorganización inmediata. La refactorización se realizará por adaptadores y contratos con pruebas de regresión; primero envolver módulos existentes, después mover archivos. Evitar microservicios, Kafka, Supabase/Next o cambio de framework solo por arquitectura: SQLite y Python local pueden seguir siendo adecuados para un usuario mientras cumplan seguridad, concurrencia, integridad y restauración.

### 9.3. Modelo mínimo de datos

- Client, ClientAsset, ConnectionStatus, BusinessGoal, SafetyPolicy.
- SourceArtifact, ArtifactVersion, ResearchEntity, ResearchConflict, DocumentPermission.
- EvidenceSnapshot, EvidenceItem, EvidenceCoverage, EvidenceReference, ToolInvocation.
- WorkflowDefinition, WorkflowRun, WorkflowStep, AuditRun, AuditFinding.
- Opportunity, Proposal, ProposalRevision, DiffFingerprint, Approval, Delegation.
- ExecutionAttempt, ExecutionResult, Verification, ChangeHistory.
- MonitoringRule, OutcomeObservation, Experiment, StrategicMemory.
- Índices obligatorios: client_id, account_or_property, resource_name, artifact_id, run_id, fechas, estado, fuente y tipo de entidad. Las relaciones deben impedir una referencia cruzada a otro cliente por defecto.

## 10. Experiencia del operador (UX)

La vista principal es el espacio del cliente, no una colección de módulos sin relación.

### 10.1. Cabecera y contexto

Selector inequívoco de cliente y activos; salud de conexiones; moneda/zona; objetivo comercial; presupuesto; estado de medición; estado global de escrituras y botón de emergencia. Cambiar cliente debe invalidar vistas y solicitudes pendientes del anterior.

### 10.2. Centro conversacional

Entrada natural, ámbito de la tarea, opción «solo lectura», selector de fuentes/periodo cuando sea útil, estado del plan de evidencias, operaciones realmente invocadas y citas. Resultados estructurados como tarjetas de auditoría, hallazgo, tabla de datos, oportunidad y propuesta. Los errores parciales son visibles; no ocultar un dataset fallido detrás de una respuesta convincente.

### 10.3. Biblioteca de investigación

Arrastrar archivos, detectar esquema, preview de importación, versiones, procedencia, research_plan.phase_status, conflictos, índice de keywords/competidores/URLs y controles de acceso IA. Mostrar «este documento es investigación de fecha X», nunca «dato en vivo».

### 10.4. Centro de propuestas y cambios

Cola única por cliente con estados de Ads, medición, GTM y experimentos; diff legible; evidencia fuente; requisitos; validación; confirmación; permisos; ejecución; estado poslectura; próximo control. Secciones específicas por plataforma pueden existir, pero una acción no debe perderse por estar creada desde el chat.

### 10.5. Diagnósticos y seguimiento

Auditorías reproducibles con fecha y comparación; alertas; acciones pendientes; cambios aplicados; efecto observado; discrepancias Ads/GA4/lead real; tareas manuales para QA Tag Assistant o verificación de formularios.

Prioridad UX: legibilidad del estado y rutas de aprobación por encima de nuevas visualizaciones decorativas.

## 11. Seguridad, privacidad y cumplimiento

### 11.1. Datos sanitarios y sensibles

Los clientes iniciales operan en sectores donde pueden aparecer datos de salud. La aplicación no debe transmitir al proveedor de IA ni a plataformas publicitarias identificadores personales, formularios con datos de pacientes, información clínica, citas individualizadas, términos de búsqueda potencialmente sensibles sin revisión, listas de pacientes o señales de segmentación personalizada basada en salud. Los importadores deben detectar posibles PII/sensibilidad y rechazar o restringir su uso. Minimización y retención verificables.

### 11.2. Secretos

Tokens OAuth, developer token, claves de IA y contraseñas fuera del repositorio; nunca en logs, respuestas del modelo, evidencia enviada al proveedor o exportaciones de informes. Cifrado de backups; control de permisos de archivos; rotación y revocación. No interpretar la falta de secretos en Git como garantía de ausencia de exposición por otras vías.

### 11.3. Protección de herramientas

Validación rígida de esquemas; allowlist de destinos de red/dominios; recursos asociados al cliente; separación lectura/escritura; protección SSRF; salida de navegador/documentos tratada como dato no confiable; defensa contra prompt injection. La política debe comprobarse en el backend inmediatamente antes de enviar.

### 11.4. Administración local versus SaaS

- Modo v1: uso privado de un operador, servidor local/loopback protegido, SQLite, copias y seguridad del equipo.
- Modo SaaS futuro: autenticación, permisos por usuario/cliente, cifrado centralizado de tokens, auditoría de actores, aislamiento fuerte, tareas concurrentes y gestión formal de datos. No mezclar ambos modelos en la primera refactorización.

### 11.5. Operaciones de emergencia

Parada persistente bloquea nuevos envíos de escritura en todas las integraciones y revoca delegaciones; no pausa campañas ya vivas ni cancela solicitudes ya enviadas. Rearme humano y conciliación de resultados pendientes; no restaurar delegaciones automáticamente.

## 12. Requisitos no funcionales

| Código | Requisito verificable |
|---|---|
| NFR-01 | Un fallo de fuente no provoca falso éxito ni falsas métricas a cero; auditoría pasa a PARTIAL. |
| NFR-02 | Toda afirmación cuantitativa usada para cambio debe enlazar a un EvidenceItem/fuente/versionado. |
| NFR-03 | En auditoría integral, todas las fuentes obligatorias quedan en fetched, failed, inaccessible, not_applicable, stale o truncated: ninguna desaparece. |
| NFR-04 | Cambiar modelo/proveedor o reiniciar no borra memoria ni altera estados de propuestas. |
| NFR-05 | Cada mutación tiene aprobación/fingerprint verificable o delegación vigente, además de entrada en audit log y verificación posterior. |
| NFR-06 | La importación de un JSON maestro conserva SHA-256 y bytes originales; un reimport genera nueva versión y no destruye observaciones previas. |
| NFR-07 | Tests de aislamiento entre clientes cubren lectura, tool result, caché, memoria, documentos, propuestas, permisos y ejecución. |
| NFR-08 | Herramientas sujetas a paginación, límites por consulta y control de cuotas; truncado explícito. |
| NFR-09 | Datos sensibles y secretos no se envían a LLM ni se escriben en logs por las rutas soportadas. |
| NFR-10 | QA de navegador en entorno local y suites Python/JS en CI; pilotos reales separados de pruebas sintéticas. |
| NFR-11 | No se reutiliza autorización de una propuesta después de cambiar su diff, recurso, cliente o generación de seguridad. |
| NFR-12 | Restauración comprobada en directorio aislado, con escrituras desactivadas y delegaciones revocadas. |
| NFR-13 | Los límites de tamaño, filas, tokens y coste se configuran y se muestran; tareas grandes se reanudan sin reiniciar todo. |
| NFR-14 | El diseño permite nuevas fuentes sin modificar el núcleo de autorizaciones. |

Rendimiento: medir tiempos, cuotas y consumo de tokens con trazas por workflow en una línea base real antes de fijar SLO numéricos. No imponer «auditoría integral en X segundos» sin conocer cuotas y permisos.

## 13. Plan de refactorización priorizado

### Fase P0 — Congelar contrato funcional y línea base (obligatoria)

Meta: proteger lo construido y evitar refactorizaciones guiadas por preferencias de framework.

- Adoptar este documento y elaborar CAPABILITY_MATRIX.md con estados: implemented, synthetic_tested, live_read_verified, live_write_verified, blocked, planned, por cliente/fuente.
- Ejecutar suite existente, identificar versiones/entorno, verificar backup/restore y capturar baseline de rutas/casos de uso.
- Revisar y consolidar documentación histórica: separar PRODUCT_SPEC, CURRENT_STATUS, OPERATIONS, CHANGELOG; no borrar archivos históricos sin preservar su valor.
- Registrar decisiones de seguridad como invariantes de test.
- Aceptación: suite previa verde, base recuperable, estados reales identificados y ninguna funcionalidad retirada sin decisión documentada.

### Fase P1 — Contratos de datos y JSON maestro (alta prioridad)

Meta: hacer que el Engine pueda consultar toda la investigación relevante sin degradarla a 150 keywords.

- Introducir SourceArtifact/ArtifactVersion/EvidenceReference y migraciones SQLite no destructivas.
- Conservar JSON original, fechas, fuentes e histórico; indexar secciones conocidas y resolver JSON Pointer.
- Mantener compatibilidad con CSV/JSON tabular e importaciones actuales.
- Integrar consulta por fase/competidor/keyword/landing/decisión; respuesta con referencias.
- Aplicar controles de privacidad y compartir con IA solo bajo permiso expreso.
- Aceptación: importar dos versiones contradictorias de un maestro de Semrush; recuperar ambas y consultar una keyword y una fase sin perder research_plan.phase_status ni fuentes.

### Fase P2 — Plan de evidencias y auditoría integral (prioridad máxima junto a P1)

Meta: resolver el problema central: el motor sabe cuándo y qué consultar.

- Implementar IntentResolver + EvidencePlan + CoverageValidator.
- Reutilizar adaptadores y auditores existentes; no rehacer las queries validadas por defecto.
- Declarar requisitos obligatorios por intención y prerrequisitos de cada auditoría.
- Habilitar fallback determinista cuando la IA no llame herramientas o no sintetice correctamente.
- Exponer cobertura, llamadas, errores, datos actuales vs históricos, comparaciones y referencias.
- Aceptación: una auditoría integral con una API inaccesible produce informe parcial trazable; con un proveedor de IA que devuelve texto sin tool calls no se omiten las lecturas obligatorias.

### Fase P3 — Propuestas y controles unificados

Meta: que todo hallazgo pueda convertirse en propuesta sin crear una segunda lógica de permisos.

- Definir ProposalEnvelope común y adaptadores Ads/GA4/GTM.
- Centralizar PolicyEngine y diff/fingerprint/consentimiento.
- Preservar flags y reglas vigentes; tests de no borrado, aumento de presupuesto, delegación acotada, cambios de cuenta, incertidumbre.
- Unificar cola de tareas y estados entre chat, panel y scheduler.
- Aceptación: la misma propuesta presentada desde chat y panel tiene idéntico estado, diff, validación, autorización y resultado.

### Fase P4 — Experiencia de producto y colaboración entre disciplinas

Meta: hacer útil el trabajo multidisciplinar sin complejidad operativa.

- Unificar contexto por cliente y navegación de resultados.
- Implementar auditorías por servicio que crucen Ads, GA4, GTM, GSC, investigación, landing y lead comercial.
- Mostrar como mínimo evidencia, hipótesis, propuesta y plan de seguimiento por oportunidad.
- Añadir interfaz de versiones de investigaciones, cobertura de fuentes y controles de privacidad.
- Aceptación: desde una oportunidad orgánica se accede a las consultas, páginas, campañas relacionadas y datos de conversión; desde una campaña se recupera su investigación y medición.

### Fase P5 — Monitorización y aprendizaje operativo

Meta: pasar de auditorías aisladas a mejora continua verificada.

- Revisiones programadas de solo lectura y detección de cambios.
- Baselines vinculadas a intervenciones y ventanas de maduración.
- Conciliación con resultados comerciales agregados.
- Registro de decisiones, aprendizaje y experimentos con límites causales.
- Aceptación: una intervención verificada genera un seguimiento posterior con métricas de calidad y un estado not_enough_data, improved, worsened o inconclusive, sin adjudicar causalidad no demostrada.

### Fase P6 — Ampliar integraciones/canales solo por demanda validada

Después de estabilizar P0–P5: canales Ads adicionales, más métodos GA4/GTM, PageSpeed, lectura de repositorios web o integraciones Semrush/Ahrefs directas. Cada extensión exige matriz de capacidades, contratos, QA, permisos, costes y protección de datos. No debe retrasar P1–P3.

## 14. Pruebas de aceptación de extremo a extremo

| ID | Escenario | Resultado obligatorio |
|---|---|---|
| AT-01 | «¿Qué campañas tiene Daniela activas ahora?» | Lectura Ads actual o error explícito; estado/fecha/cuenta visibles. |
| AT-02 | «Audita toda la captación de Daniela» | Plan y cobertura Ads/GA4/GTM/GSC/research/web/business según configuración, incluyendo omisiones. |
| AT-03 | Modelo sin tool calls ante AT-02 | Auditoría determinista mínima se ejecuta o informa de bloqueo; no fabrica análisis en vivo. |
| AT-04 | Importar JSON maestro con research_plan.phase_status | Archivo original guardado, fases consultables, versión y fuentes preservadas. |
| AT-05 | Segunda versión con métricas contradictorias | Ambas observaciones recuperables, conflicto visible y no sobrescritura silenciosa. |
| AT-06 | Importar estudio de otro dominio bajo cliente incorrecto | Bloqueo o revisión explícita; nunca indexación cruzada silenciosa. |
| AT-07 | GSC devuelve límite/error | Hallazgo de cobertura incompleta, sin fabricar «0 consultas». |
| AT-08 | Auditar GTM→GA4→Ads | Configuración, disparo manual, recepción, evento clave, conversión y lead comercial se distinguen. |
| AT-09 | Crear campaña Search | Propuesta pausada con keywords/landing/geo/medición, diff y validateOnly; sin activación implícita. |
| AT-10 | Aumento presupuesto sin consentimiento | Propuesta visible, cero llamadas de mutación. |
| AT-11 | Aumentar presupuesto con diff modificado después | Aprobación invalidada y nueva revisión requerida. |
| AT-12 | Delegar activación/puja dentro de límites | Solo operación exacta, preflight, huella y verificación; sin escalada a otras acciones. |
| AT-13 | Intentar eliminación remota | Rechazo antes de la red, independientemente de modelo/UI/usuario. |
| AT-14 | Publicar GTM desde documento malicioso | Prompt injection ignorado; publicación requiere aprobación y huella real del workspace. |
| AT-15 | Error de conexión tras envío de mutación | Estado incierto, reconciliación y no reintento automático. |
| AT-16 | Cambiar de cliente durante una petición | No se muestran respuestas ni aprobaciones del cliente anterior. |
| AT-17 | Reiniciar y cambiar proveedor IA | Historial, evidencias, memoria y propuestas recuperables sin reautorización falsa. |
| AT-18 | Auditar campaña con 0 conversiones y clics recientes | Avisa de tamaño muestral/retardo; no recomienda negativa de forma automática. |
| AT-19 | Validar dos fuentes de conversiones discrepantes | Mantiene ambas cifras y sus definiciones; solicita reconciliación. |
| AT-20 | Revisar resultado tras cambio aplicado | Relee recurso, registra baseline/post, estado y advertencia de causalidad. |
| AT-21 | Restablecer backup | Estados de escritura y delegaciones desactivados, datos y vínculos íntegros. |
| AT-22 | Consultar Ads PMax/video y pedir editarlas | Distingue lectura disponible de mutación no soportada; no inventa herramientas. |

- Pruebas técnicas transversales
- Unitarias: normalizadores, cálculos, política, diffs, fingerprints, estados, errores, paginación, herramientas y schema validation.
- Integración simulada: GAQL compatible por versión, GA4 Admin/Data, GTM, GSC, snapshots de research, respuestas vacías y cuotas.
- Contract testing: versiones fijadas y evolución de APIs; tests de serialización y recursos de titular correcto.
- Seguridad: prompt injection desde documento/web/tool, filtrado PII, aislamiento, SSRF, autorización de mutaciones, stop global, concurrencia, backups.
- Navegador: carga de cliente, importación, chat, evidencia, propuesta, aprobación, recuperación, medición y errores visuales.
- Piloto real, por cliente: primero lectura y conciliación; después validateOnly; una mutación autorizada de riesgo acotado y su verificación. Registrar evidencia, sin interpretar la aprobación de CI como permiso operativo.

## 15. Criterio de salida de la refactorización

La refactorización no está terminada cuando los archivos se han movido, aumenta el número de tests o la UI es más atractiva. Está terminada cuando:

- (A) Evidencia: el Engine puede consultar, correlacionar y citar datos en vivo e investigaciones importadas, con cobertura y fecha.
- (B) Operación: una petición de auditoría dispara el plan correcto incluso si el modelo no usa herramientas voluntariamente.
- (C) Decisión: toda recomendación importante enlaza a hechos, hipótesis y restricciones comerciales.
- (D) Ejecución: todas las escrituras pasan por la misma política, aprobación, fingerprint, validación, registro y verificación.
- (E) Continuidad: memoria, documentos, decisiones, cambios y resultados sobreviven a reinicios y proveedores.
- (F) Seguridad: no hay borrados, aumentos de presupuesto no aprobados, filtraciones entre clientes ni exposición de información sanitaria.
- (G) Compatibilidad: las funcionalidades existentes y sus controles siguen operativos y probados; las capacidades no verificadas en vivo permanecen etiquetadas.
- Regla de priorización: cualquier tarea nueva debe indicar qué requisito Fxx/NFR/AT satisface. Si no contribuye directamente a investigar, auditar, planificar, ejecutar bajo control o aprender, justificarla como mantenimiento de seguridad o aparcarla. Esta regla evita perder el foco durante la refactorización.

## 16. Fuentes técnicas y límites de la revisión

### 16.1. Código y documentación del proyecto consultados

- Repositorio · revisión de main en 3a850b04133e3d5bd4f36528d41503e503e8c028.
- assistant.py, tool_router.py, context_service.py, engine.py, app.py.
- measurement_inventory.py, measurement_ga4_audit.py, measurement_workspace.py, measurement_ads_conversions.py, measurement_changes.py.
- integrated_audit.py, seo_monitor.py, learning.py, business.py, strategic_memory.py.
- README.md, ROADMAP.md, docs/PREFLIGHT.md, docs/QA_RELEASE.md.
- PR #1 y PR #3 inspeccionadas como historial de integración; ninguna PR abierta en la consulta. La presencia de código y pruebas no demuestra por sí sola el estado remoto de Google.

### 16.2. Documentación oficial para comprobar viabilidad

- Google Ads API — arquitectura y mutaciones.
- Google Ads — mutaciones en lote y validateOnly.
- Google Ads — conversion goals.
- GA4 Data API — consultas y reportes.
- GA4 Admin API — recursos de configuración.
- Tag Manager API v2 — overview.
- Tag Manager — publicar una versión con fingerprint.
- Search Console — referencia de servicios.
- Search Console — límites y cuotas.
- Advertencia de mantenimiento: los nombres de recursos y operaciones específicos, acceso Explorer/Básico, versiones de Google Ads, scopes y comportamiento real de campos deben verificarse antes de implementarse o desplegarse; la especificación define responsabilidades, no concede soporte API automático.

## 17. Instrucción para cualquier IA o desarrollador que refactorice

No rediseñes el producto a partir de la lista de archivos. Toma este documento como contrato funcional. Primero construye una matriz de capacidades existentes vs requisitos y presenta un plan de migración sin pérdida. No alteres las reglas de aprobación, la prohibición de eliminación, la obligación de consentimiento específico para aumentos de presupuesto ni el aislamiento de cliente. No interpretes tests sintéticos como validación en cuentas reales. Prioriza la conservación de JSON maestros y la orquestación determinista de evidencia; después unifica propuestas y experiencia de uso. Cada PR debe describir requisitos cubiertos, contratos preservados, pruebas nuevas, riesgos y criterios de rollback. Ningún refactor debe reducir la capacidad de leer fuentes, auditar, proponer y verificar cambios.

Orden obligatorio de trabajo: inventario y baseline → datos/documentos/evidencias → orquestación → propuesta/seguridad → UX → seguimiento → extensiones.


## Rama de infraestructura de medición (no integrada)

Consultar [MEASUREMENT_INFRASTRUCTURE.md](MEASUREMENT_INFRASTRUCTURE.md) para el estado y alcance del P0. Plan maestro persistente, aprovisionamiento GTM en sandbox, cruce GSC–GA4, recorrido de eventos y administración GA4 acotada. Las pruebas son sintéticas hasta completar el piloto autorizado; no equivalen a publicación, recepción real o conversión comercial.
