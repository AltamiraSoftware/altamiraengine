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
