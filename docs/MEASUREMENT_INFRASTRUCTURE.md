# Infraestructura de medición — rama independiente

Base: bf3a9e7. No fusionar con main hasta autorización del operador.
Objetivo P0: Web / consentimiento / dataLayer / GTM / GA4 / Ads y Search Console.
No se han realizado escrituras en cuentas reales.

## Incremento 1

- Inventario existente reutilizado y descubrimiento independiente de Ads, GA4 y GSC.
- Comprobación estricta de flujo web propio. Descubrimiento GSC limitado al dominio;
  sitemap en lectura; el vínculo nativo permanece sin verificar y requiere interfaz.
- Auditoría estática segura del HTML (sin devolver contenido de formularios).
- Catálogo tipado y plan maestro persistente por cliente y configuración de activos.
- Clasificación macro/micro/analítica; no marca automáticamente eventos clave.
- Puente al editor GTM existente para eventos pendientes; si hay alternativas,
  requiere revisión para evitar medir dos veces el mismo objetivo.
- UI en Medición, con planes históricos.
- Pruebas unitarias sintéticas, CI pendiente.

## Límites deliberados

El HTML no prueba comportamiento ni consentimiento; el plan no acredita la
implementación de la señal ni la recepción del evento. No se envían eventos de
prueba a producción. Un resultado sin filas no se convierte en cero.

## Referencias oficiales consultadas

- https://developers.google.com/tag-platform/tag-manager/api/reference/rest/v2/accounts.containers.workspaces
- https://developers.google.com/analytics/devguides/config/admin/v1/rest
- https://developers.google.com/webmaster-tools/v1/api_reference_index
- https://support.google.com/analytics/answer/10737381

Siguiente incremento: diff GTM multientidad con comprobación de destino,
conflictos y permisos, compilación temporal, integración del análisis orgánico
y verificación de eventos. La creación de propiedades/contendores, despliegue web,
publicación y pruebas de navegador reales quedan por comprobar.
