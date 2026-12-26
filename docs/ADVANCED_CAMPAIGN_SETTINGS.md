# Configuración avanzada de campaña Search (v26)

## Uso
Desde el chat: «Audita la configuración de Search_Psicologia_Terapia. Comprueba geografía y presencia, socios de búsqueda, programación horaria y zona de cuenta, dispositivos, objetivos efectivos y calidad de conversiones. Lee el rendimiento por segmento, distingue datos insuficientes y propón cambios individuales sin aplicarlos».

Los cambios se preparan en Optimización o en el chat. **Validar en Google · sin cambios**, revisar el diff completo y escribir la confirmación exacta posterior. El motor reconsulta el inventario, ejecuta validateOnly, comprueba la huella y muta con partialFailure=false; después verifica recursos y campos mediante lectura. Ninguna de estas acciones se delega automáticamente.

| Acción | Target | Parámetros | Restricción |
|---|---|---|---|
| set_geo_presence | campaigns/id | — | PRESENCE_OR_INTEREST → PRESENCE, no cambia IDs. |
| add_location / exclude_location | campaigns/id | geo_id | Catálogo Google ENABLED; altas positivas solo del perfil. Las exclusiones deben revisarse por posible solapamiento. |
| pause_location / enable_location | campaignCriteria/camp~criterion | — | Solo positivas; jamás pausar la última. Habilitar exige ID aprobado. |
| set_search_partners | campaigns/id | search_partners boolean | Solo socios estándar; no activa Display ni redes selectivas. Socios activos bloquean autonomía de activación. |
| add_schedule_windows | campaigns/id | windows [{day,start,end}] | Horario local de la cuenta; 15 min, máximo seis por día, sin cruces de medianoche ni solapes (incluso con criterios pausados). Puede preparar el primer horario o ampliar uno existente. |
| pause_schedule_window / enable_schedule_window | campaignCriteria/camp~criterion | — | No pausar la última; sin eliminar criterios. Solo si Google acepta el cambio de estado. |
| set_criterion_bid | campaignCriteria/camp~criterion | bid_modifier | Ubicación, programación o dispositivo existente, Manual CPC sin cartera/presupuesto compartido, 0,80–1,20 absoluto y ±20% relativo. Estimación de CPC con ajustes conocidos; no es tope de subasta. |
| set_campaign_lead_goals | campaigns/id | lead_actions [resourceNames] | Campaña pausada, acciones primarias comerciales certificadas, pares categoría/origen sin otras primarias no seleccionadas; no modifica configuración de cuenta. |

Los recursos llevan prefijo customers/ID/. Configuraciones que amplían cobertura o cambian puja en campaña activa exigen medición confirmada, geografía, red y exposición mensual. Los cambios restrictivos pueden sanear una cuenta sin certificar medición. La activación manual comprueba ubicaciones positivas habilitadas y modo PRESENCE, Google Search y ausencia de Display/red selectiva; el preflight autónomo mantiene su requisito de Search principal exclusiva.

## Objetivos por campaña y piloto Daniela
Antes de preparar el ajuste, el operador debe comprobar envío real, deduplicación, consentimiento y atribución, identificar form_submit como acción primaria de lead y certificar su ID en el perfil. El motor verifica que todas las acciones elegidas están habilitadas y que ningún otro objetivo primario comparte el par categoría/origen seleccionado. Si hay page_view pujable, propondrá desactivar ese par solo para esa campaña, no cambiar la definición de conversión de cuenta. Es necesario pausar la campaña antes. La configuración de Google pasa a CAMPAIGN como efecto de las modificaciones de objetivos. No se crean objetivos personalizados.

## Lecturas
campaign_settings_audit, lookup_geo, read_detail: location_config, schedule_config, device_config, group_device_config, goals, goal_config, account_goals, location_performance, schedule_performance, network_performance, device. El informe geográfico es agregado y distingue interés/presencia; no es una lista de usuarios, ni sustituye la configuración de targeting. Los horarios de rendimiento usan zona de cuenta; una captura sin datos no es evidencia de cero. No sumar informes segmentados ni ajustar pujas con pocos leads o medición contaminada. No usar categorías sensibles de salud para segmentación personalizada.

## Límites / aceptación
No se eliminan recursos. Horas y geo de criterios son inmutables: crear criterios nuevos y pausar existentes solo si la API lo permite; si validateOnly no admite PAUSED en ese tipo, detener y reportar, no sustituir por remove. No se habilita el último criterio pausado en ausencia de cobertura verificable en una campaña activa. No se modifican objetivos de cuenta ni acciones primarias/secundarias, GA4 o GTM. No se crean ajustes de dispositivo ausentes ni mutan overrides por grupo; esos se leen a efectos de evaluación. No se configura radio, expansión, audiencias, idioma o Display en este paso. Los radios y grupos de ubicaciones positivos preexistentes bloquean la ampliación y activación hasta revisión manual; no se interpretan como IDs directos. Las consultas y las mutaciones fueron probadas con fixtures; el piloto real debe validar permisos, combinaciones GAQL y soporte por tipo de criterio.

## Referencias oficiales
- https://developers.google.com/google-ads/api/docs/targeting/location-targeting
- https://developers.google.com/google-ads/api/reference/rpc/v26/CampaignCriterion
- https://developers.google.com/google-ads/api/reference/rpc/v26/AdScheduleInfo
- https://developers.google.com/google-ads/api/reference/rpc/v26/Campaign.NetworkSettings
- https://developers.google.com/google-ads/api/docs/targeting/bid-modifiers
- https://developers.google.com/google-ads/api/docs/conversions/goals/overview
- https://developers.google.com/google-ads/api/reference/rpc/v26/CampaignConversionGoal
- https://developers.google.com/google-ads/api/fields/v26/geographic_view
