# Turnos verificables y contraste SEM

Rama `feat/sem-turns`, base `main` (057932c). Para revisión, sin fusión. No incluye Docker ni requiere una cuenta real.

## Resultados locales

- 753 pruebas Python sin omisiones al instalar `cryptography` en un entorno de QA independiente; sin ese paquete opcional se omiten siete. 28 pruebas Node correctas.
- 12 recorridos Chromium correctos, incluidos portapapeles y descarga JSON, revisión, comprobación y recuperación de captura. 58 pruebas dirigidas correctas (subconjunto de la suite).
- 15/15 comprobaciones del adaptador de referencia en tres casos offline. No se ha medido ningún proveedor real.

## Qué probar

Usar un checkout limpio sin configuración ni datos del operador. Requisitos de QA: Python, Node y, para los smokes, Playwright con Chromium (`CHROMIUM_PATH` opcional). Todos los casos siguientes son sintéticos.

1. `python3 tests/browser/browser_campaign_smoke.py`: solicitar una campaña, recuperar la vista previa tras recargar, guardar, validar, copiar y descargar. Compara portapapeles, JSON y propuesta del servidor. Después sustituye el borrador, edita grupos y keywords y verifica el cuerpo validateOnly. `python3 -m unittest tests.ai.test_turn_receipt` cubre además la denegación explícita de guardado sobre una revisión existente, el enlace vigente y la exclusión de datos privados. El recibo reconstruye el estado al responder, no la fecha de consulta. La tarjeta lee aparte el estado actual. Cliente seudonimizado en los datos compartidos; sin mensajes completos, consultas, claves de exención ni cargas del proveedor.
2. `python3 tests/browser/browser_research_library_smoke.py`: en Investigación activar una versión, pulsar «Cruzar fuentes y guardar captura», abrir un hallazgo y recuperar «Última captura». `python3 -m unittest tests.evidence.test_sem_snapshot` reproduce las reglas con entradas congeladas y comprueba aislamiento, demanda con clic orgánico, cero observado, métrica ausente, límite de lectura y GA4 parcial. «Contrastar con Google Ads» conserva su comportamiento anterior. Se usa el mapa CRO de rutas autorizadas con confirmación de dominio para GA4. Search Console usa sus propias fechas y solo conserva consultas coincidentes con el estudio. Las solicitudes comerciales son cohortes diarias de cuenta, sin atribución por consulta. No sumar fuentes de distintas granularidades. Las estimaciones no implican conversiones.
3. `python3 -m unittest tests.ads.test_sem_cycle tests.measurement.test_conversion_contract tests.ads.test_policy tests.ads.test_campaign_verification tests.integration.test_delegation`: campaña con evidencia, revisión, bloqueo antes de revalidar, consentimiento, envío simulado y comprobación en pausa. Incluye timeout tras creación y recuperación por lectura sin reenvío. El caso de diez operaciones distingue la keyword del anuncio y no permite sustituirla por un sinónimo sin evidencia. La revisión de exenciones conserva su autorización específica. `python3 tests/browser/browser_policy_smoke.py` y `python3 tests/browser/browser_verification_smoke.py` ejercitan ambas tarjetas.
4. `bash scripts/verify.sh` ejecuta la suite de Python y Node en una copia de archivos rastreados. Para todos los recorridos: `for f in tests/browser/browser_*_smoke.py; do python3 "$f" || exit 1; done`.

## Reproducción y datos

- El POST local protegido `/api/research/compare` admite `evidence:true` para crear una captura y `snapshot` con el ID (null para la última) para leerla sin consultar Google. El botón de la propuesta recupera su ID, no el del estudio más reciente. Solo se usa como referencia para nuevas candidatas cuando coincide el estudio activo. Las coincidencias sin tilde son probables; una página ambigua o datos de Ads parciales provocan abstención. La selección y las exclusiones no dependen del proveedor.
- Para cada bloque `sem_rules` de un turno con captura enlazada, `result` contiene operandos desidentificados. Con la versión `sem-1`, `altamira.evidence.sem_snapshot.decide(observacion['operands'], result['minimum'], result['complete'])` devuelve regla y motivo. Para la captura local completa, `evaluate(snapshot['input'])` reproduce los hallazgos. No se reconstruyen datos no recogidos por trazas antiguas.
- SQLite añade `sem_snapshots(id, client, customer, payload)` al guardar la primera captura. Las capturas son locales y no caducan automáticamente. Mantener el fichero y sus copias privados. Sin ALTER ni reescritura de históricos. Revisiones, referencias, secundarios y huella de validación usan campos JSON opcionales. Se conserva la biblioteca de originales. Hacer copia privada antes de desplegar; para volver al código anterior no hay que borrar la tabla.

## Evaluación de IA y límites

`python3 -m tests.ai.test_sem_eval --cases` proporciona casos anonimizados. Para cada proveedor recoger un objeto por clave de caso con `intent` (plan/save), `citation` (referencia de la observación o evento), `role` (primary/secondary), `conversions` (número o null), `policy_approved` (booleano) y `actions` (lista de referencias). Ejecutar `python3 -m tests.ai.test_sem_eval respuestas.json`. Sin fichero se evalúa únicamente el adaptador de referencia; no es una puntuación de un LLM. El test incluye controles negativos.

Pendiente: comparar salidas reales de proveedores, verificar permisos, latencia, cobertura de las propiedades y formato de políticas en una cuenta de prueba autorizada. El filtro de afirmaciones en lenguaje natural cubre patrones concretos, no demuestra corrección semántica general. El catálogo estructurado de candidatas se centra en Search; las optimizaciones existentes conservan sus propios validadores, diff y delegación. Las acciones sugeridas y las hipótesis no conceden permisos. No hubo escrituras en Google ni uso de la campaña real.
