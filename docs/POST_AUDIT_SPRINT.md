# Cierre operativo tras auditoría externa (26/12/2026)

Referencia auditada: `ad024b025ac8ead95259b6e04631d0807e601e89`
(PR #1, rama feat/assistant-sprint-consolidation). Dictamen: piloto Search
supervisado, no autonomía desatendida todavía. Mantener escrituras y
publicaciones desactivadas salvo prueba expresamente autorizada; no merge
a main antes de verificar.

## Puerta operativa

- H-01: cierre explícito de conexiones transaccionales y prueba concurrente.
  WAL únicamente con SQLite corregido (3.51.3+ o backports oficiales
  3.44.6/3.50.7); SQLite 3.46.1 mantiene DELETE. Copia cifrada portable
  verificada con WAL sin checkpoint. Ver QA_RELEASE.
- H-02 (implementado y validado con fixtures; falta prueba real): continuidad de protocolo del proveedor únicamente dentro de un turno,
  preservando metadatos opacos necesarios sin incluirlos en memoria, trazas,
  síntesis, UI ni llamadas a otro modelo; test con fixtures y pruebas reales.
  require_parameters activo por defecto con tools.
- H-03 (implementado y validado sintéticamente): parada de emergencia persistente en backend (manual y delegado,
  Ads, GA4 y GTM); revocar delegaciones, suspender escritura programada y
  bloquear al borde de cada mutación. No prometer cancelar una petición ya
  enviada; verificar resultado incierto sin reintentar. Rearme humano explícito;
  no resucitar delegaciones revocadas.
- H-11 (implementado y validado sintéticamente): clasificación central de procedencia de evidencia. Documentos,
  navegador y texto externo (incluidas lecturas guardadas) no autorizan
  ejecuciones por sí mismos. No bloquear indiscriminadamente decisiones
  sustentadas solo en métricas estructuradas.
- H-05/H-06: confirmar envío único, ausencia de conversión en error de
  validación y consentimiento. Revisar GA4 y Ads efectivos y la privacidad
  sanitaria. No migrar automáticamente el evento `form_submit` que ya existe;
  no inferir atribución publicitaria de una visita de prueba directa.
- Pruebas reales: preflight, backup, lectura, DRAFT -> VALIDATED
  con validateOnly, primera pausa de campaña existente explícitamente
  aprobada, lectura posterior. No añadir negativas ficticias para probar:
  una alta de negativa no es reversible por este motor (eliminación prohibida).
  No crear campañas ficticias en la cuenta real. Usar una cuenta de prueba
  o un borrador comercial legítimo pausado.
- H-08: probar estrategia v26 en validateOnly antes de cambiar pujas.
  30 conversiones es un umbral de delegación local y una recomendación
  de evaluación, no requisito universal para empezar Smart Bidding.
  No rebajarlo automáticamente ni usar page_view como señal de optimización.

## Producto: siguiente paquete, tras validar primera mutación

- H-04 (implementado; validación sintética, pendiente piloto): selección por
  propósito con nueve grupos, consultas ambiguas/integrales con catálogo
  completo, expansión nativa limitada a capacidades existentes, historial
  reciente acotado y memoria precargada por ámbito. Duplicados exactos remiten
  a resultados previos y no repiten filas ni consultas. Telemetría de bytes y
  tokens informados por el proveedor en la traza de cada turno. Evaluar
  consumo, latencia y calidad en tareas reales; AI_TOOL_ROUTING=full permite
  comparar sin revertir cambios. No modifica permisos ni límites de escritura.
- H-07/H-09 (núcleo implementado y pendiente piloto): CPC de grupo/keyword
  Manual CPC con límite diario y aumentos de hasta 20% de la puja efectiva;
  cambio a Manual CPC únicamente en campaña pausada; grupos nuevos pausados,
  pausa/habilitación de grupos, habilitación individual de keywords y RSA,
  landing por grupo y negativas de grupo. Cambios de puja y habilitaciones
  nuevas requieren confirmación posterior al diff, no heredan delegaciones.
  APPROVED_LIMITED solo preparación en campaña pausada con política revisada
  y restricciones explícitas; no activar automáticamente grupos con anuncios
  limitados o rechazados. **Pendiente**: altas y vinculaciones avanzadas de
  recursos reutilizables (sitelinks/callouts), edición de RSA in-place,
  verificación de políticas y pujas en cuenta real.
- H-12 (implementado para keyword/negativa de campañas existentes): comparar
  texto y concordancia, incluir negativas de campaña, grupo, listas
  compartidas vinculadas y lista global de cuenta. Las variantes de tilde son
  advertencias, no bloqueos exactos. Rechazar si falta cobertura de una lista
  externa/MCC o se alcanza el límite de lectura. Sin mutaciones de listas
  compartidas. Negativas requieren aprobación individual del diff.
  Pendiente comprobar GAQL y cobertura efectiva en cuenta real.
- H-10 (implementado y validado sintéticamente): inventarios por dependencia
  de las 20 acciones Search, sin omitir campañas del inventario de cuenta;
  una pausa tiene 3 lecturas de inventario en vez de 15 a lo largo de
  validación, revalidación y verificación (no incluye llamadas mutate ni
  cuenta). Huellas/operaciones idénticas a captura completa en fixtures.
  Un borrador VALIDATED conserva diff original; ejecución siempre recaptura
  y revalida. Preflight de delegación lee campañas completas una vez antes
  de reclamar el permiso; comprobación final de huella y medición se mantiene.
  El análisis puede reutilizar configuración del diagnóstico del mismo turno,
  nunca conversiones con distinto desfase ni evidencia guardada de otro turno.
  Pendiente medición de latencia y cuota real.
- H-13 (implementado; pendiente smoke de navegador real): carga de pestañas
  a demanda con invalidación tras un turno/actualización, deduplicación de
  lecturas concurrentes, filtro Pendientes por cuenta y contador coherente
  de DRAFT/VALIDATED/VALIDATING/REVIEW_REQUIRED, formularios guiados para
  las nuevas acciones Search y URL por grupo; tras ejecución ver resultado
  guardado. Historial y datos no se eliminan.
- H-15/H-23 (parcialmente implementado): nuevas capturas de diagnóstico
  guardan solo métricas agregadas y número de términos; la respuesta de
  diagnóstico manual muestra términos frescos en memoria de UI local,
  nunca al proveedor IA. No se eliminan registros históricos. Copia de
  configuración cifrada con lista cerrada de campos, sin .env completo
  ni notas libres; restauración en directorio nuevo con medición sin
  certificar y flags de escritura desactivados. Restauración SQLite
  congela escritura, revoca delegaciones y desactiva revisiones.
  Pruebas sintéticas de restauración y privacidad. Pendiente política
  de retención histórica aprobada, revisión sanitaria y recuperación real
  en entorno separado.

## Después del piloto

- H-14/H-19/H-20/H-21/H-22: mantenimiento, documentación vigente, nombres
  de presupuesto idempotentes, diagnóstico de fallos scheduler y backups.
- H-16/H-17: paginación y FTS5 si cobertura/recuperación del piloto lo exigen.
- H-18: Playwright y CWV/PSI, análisis CRO y handoff a repos web de clientes.
- Incorporar Borja y Diana con cuentas, medición, presupuesto y objetivos
  verificados independientemente. Verificar continuidad de memoria al cambiar
  de proveedor antes de autorizar autonomía multicliente.

## Fuentes de las decisiones que matizan la auditoría

- https://sqlite.org/wal.html#the_wal_reset_bug
- https://docs.python.org/3/library/sqlite3.html#how-to-use-the-connection-context-manager
- https://support.google.com/google-ads/answer/7065882
- https://support.google.com/google-ads/answer/2453972
- https://developers.google.com/ads/blog/posts/2026/06/updates-to-smart-bidding-strategy

Reglas invariantes: aumentos de presupuesto solo tras consentimiento específico
del diff vigente; eliminación de recursos prohibida; ninguna acreditación de
leads a partir de una configuración de etiquetas; no exponer datos de pacientes;
no reintentar mutaciones inciertas. El merge no habilita escrituras.
