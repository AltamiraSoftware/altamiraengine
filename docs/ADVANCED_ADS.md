# Fase de optimización creativa Search (Google Ads API v26)

## Desde el chat

1. «Audita anuncios y extensiones de Search_Psicologia_Terapia. Lee datos en vivo de los últimos 30 días y compara el periodo anterior. Distingue cobertura de datos, aprobación de políticas y rendimiento. Dame oportunidades priorizadas por intención, landing y leads; no cambies nada.»
2. «Prepara un borrador de edición del RSA [resourceName exacto], conserva sus fijaciones y destinos, mejora los mensajes para la intención de este grupo». Para una prueba nueva se recomienda un RSA pausado, no editar simultáneamente todos los anuncios.
3. «Prepara enlaces de sitio [servicios/URLs reales], destacados o fragmentos estructurados; reutiliza un recurso existente si procede. Déjalos pausados».
4. En la tarjeta: **Validar en Google · sin cambios**, revisar antes/después, escribir confirmación exacta y aplicar. Solo con ALLOW_ADS_WRITE=true. El motor vuelve a validar, compara fingerprint, ejecuta una mutación atómica y relee.
5. Tras revisión y aprobación de Google, preparar un cambio de estado separado. La activación real depende además del estado de campaña, grupo, segmentación, medición, políticas y presupuesto.

## Capacidades

| Acción | Target | Campos | Efecto |
|---|---|---|---|
| edit_rsa | adGroupAds/group~ad | headlines, descriptions, headline_pins, description_pins, path1, path2, landing (opcionales) | Edita solo los campos cambiados. Listas completas; no elimina una fijación sin indicarla. El resto de campos y URL móvil se conservan. |
| create_asset_link | campaigns/id o adGroups/id | asset_type, text, landing, description1/2, header, values según tipo | Crea asset y vínculo pausado en una petición atómica, usando un ID temporal. No duplica contenido idéntico. |
| link_asset | campaigns/id o adGroups/id | asset_type, asset_resource (assets/id) | Reutiliza un asset propio; vínculo pausado. |
| pause_asset_link / enable_asset_link | campaignAssets/id~asset~TYPE o adGroupAssets/id~asset~TYPE | sin otros campos | Cambia únicamente el vínculo, nunca borra ni modifica el recurso compartido. |

Todos los nombres de recurso incluyen customers/ID/. Cada acción avanzada es un plan separado, con revisión exacta del diff; no hereda delegación. Los aumentos de presupuesto conservan su propio consentimiento. Un RSA activo solo se edita con otro RSA habilitado y plenamente aprobado en el grupo, medición certificada y exposición dentro del límite. El motor comprueba geo/red/objetivos antes de ejecutar acciones avanzadas en servicio. No se modifican assets automáticos.

Lecturas: creative_audit (resumen limitado y cobertura), rsa_config, ad_performance, rsa_asset_performance, asset_catalog, campaign_assets, group_assets, customer_assets, campaign_asset_performance, group_asset_performance. Los informes detallados se paginan por captura y los que corresponden a campaña admiten filtro GAQL. Métricas por asset pueden solaparse: no sumarlas como resultados de campaña ni interpretar una etiqueta como prueba causal. Ad Strength es una señal de configuración, no un objetivo de negocio.

## Límites deliberados y aceptación real

- Escritura Search exclusivamente. Sitelinks, callouts y snippets; no imágenes, llamadas, precios, promociones, ubicación, formularios, PMax/Demand Gen/video ni mutaciones globales de cuenta. Extensiones a nivel de cuenta en lectura.
- No se permite texto de salud engañoso ni segmentación personalizada sensible; revisar políticas. No enviar datos de pacientes al modelo.
- No declarar una variante ganadora sin medición, muestra y periodo comparable. Un cambio de creatividad puede disparar revisión de políticas; verificación de contenido no equivale a aprobación ni entrega.
- En esta fase las peticiones están simuladas en pruebas. La aceptación con Google debe comprobar los campos GAQL y el comportamiento de create con asociación PAUSED y update masks, usando validateOnly en cuenta autorizada antes de una mutación real aprobada. No asumir que una cuenta Explorer admite todos los servicios. Si una nueva API rechaza una consulta o mutación, mostrar el error; nunca desactivar controles ni reintentar un envío de resultado incierto.
- Se rechazan URLs externas, parámetros y fragmentos en destinos de la acción conforme a la política de landings del motor; no se reescriben los templates de seguimiento.

## Referencias oficiales consultadas (v26)

- https://developers.google.com/google-ads/api/docs/ads/mutate-ads
- https://developers.google.com/google-ads/api/reference/rpc/v26/AdOperation
- https://developers.google.com/google-ads/api/reference/rpc/v26/ResponsiveSearchAdInfo
- https://developers.google.com/google-ads/api/reference/rpc/v26/MutateOperation
- https://developers.google.com/google-ads/api/reference/rpc/v26/CampaignAsset
- https://developers.google.com/google-ads/api/reference/rpc/v26/AdGroupAsset
- https://developers.google.com/google-ads/api/reference/rpc/v26/CustomerAsset
- https://developers.google.com/google-ads/api/fields/v26/asset
- https://developers.google.com/google-ads/api/fields/v26/ad_group_ad_asset_view
- https://developers.google.com/google-ads/api/docs/assets/fetching-assets
