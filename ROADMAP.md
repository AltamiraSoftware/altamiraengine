# Estado de desarrollo y traspaso

Rama de trabajo: `feat/client-context-phase1`. No fusionar a `main` sin autorización.

## Fase 1 — contexto persistente multicliente

Implementada: recuperación por cliente/cuenta, diagnósticos y propuestas guardados,
referencias y trazas por turno, consulta compartida HTTP/CLI y atribución legacy explícita.
Los registros antiguos sin cuenta se conservan; el historial no se inyecta automáticamente.
La memoria y las aprobaciones históricas no autorizan nuevas escrituras.

## Fase 2 — UX unificada (implementada, QA de navegador pendiente)

- `proposal_service.py`: lectura unificada y paginada de `plans` y `work_items`.
- `static/presentation.js`: presentación compartida de propuestas, diagnósticos,
  tablas, diferencias y trazas; JSON opcional en detalles avanzados.
- `static/tasks.js`: Tareas/cambios, filtros y formularios guiados.
- Chat y Diagnóstico reutilizan evidencia guardada y componentes legibles.
- Chat síncrono; controles de cuenta, confirmación exacta, presupuesto y escritura conservados.

### Verificación y bloqueo de cierre

- Última ejecución: 112/112 pruebas Python y 11/11 pruebas Node aprobadas.
- Sintaxis de `static/app.js` y `static/tasks.js`: correcta.
- Smoke Chromium de contexto aprobado en la sesión de implementación.
- Smoke `tests/browser_proposals_smoke.py`: NO aprobado. La última ejecución falla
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
