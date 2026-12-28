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

## Incremento 2: aprovisionamiento GTM

- Diff tipado y aditivo de varias entidades (constante de destino, activadores de evento personalizado, etiquetas GA4 y etiqueta base opcional con pageview).
- Se bloquea inventario incompleto, destino incorrecto, cambios en otros workspaces, conflictos de nombres y eventos existentes no equivalentes.
- Relectura de cada entidad y del workspace completo; registro previo de ejecución y bloqueo de reintento incierto.
- Autorización explícita de diff, señales, privacidad y consentimiento. Solo sandbox configurado; no se envían datos de formularios.
- quick_preview separado (permiso de creación de versiones), sin cuerpo según API, verifica respuesta de compilación y sincronización. No certifica runtime.
- El editor anterior permanece disponible. La publicación automatizada de versiones con nuevas variables sigue bloqueada por el control existente; no se amplían sus permisos en este incremento.

Referencias: https://developers.google.com/tag-platform/tag-manager/api/v2/devguide ; https://developers.google.com/tag-platform/tag-manager/api/reference/rest/v2/accounts.containers.workspaces/quick_preview ; https://developers.google.com/tag-platform/tag-manager/api/reference/rest/v2/accounts.containers.workspaces.tags .

Las pruebas son sintéticas. La compatibilidad real de los tipos y parámetros de GTM, la inicialización de la etiqueta base y el consentimiento requieren piloto en sandbox.

## Incremento 3: medición orgánica y recorrido de eventos

- Comparación GSC y GA4 de páginas autorizadas, mismo intervalo con margen de 3 días; Google organic y flujo web propio. No se atribuyen consultas ni se transforman ausencias en cero.
- Señal positiva de métricas nativas enlazadas; no certifica la identidad del vínculo exacto, que se revisa en GA4.
- Relectura actual de eventos, etiquetas, clave GA4 y acción Ads por propiedad/cuenta/evento. Contrato dataLayer sin parámetros para implementar en la web. No ejecuta pruebas ni certifica una conversión comercial.
- UI y herramientas de consulta del asistente para planes y cruce orgánico. Sin nuevos permisos de escritura.
- Referencia: https://developers.google.com/analytics/devguides/reporting/data/v1/api-schema .

## Incremento 4: administración GA4 acotada

- Alta supervisada del primer flujo web de una propiedad vacía, exclusivamente para el dominio configurado.
- Regla de creación alternativa a GTM para dos señales de éxito observadas. No copia parámetros no internos; bloquea destinos ya registrados, reglas previas e inventario GTM ambiguo.
- Reutiliza propuestas, huella, caducidad, permisos, parada y aprobación existente; relectura posterior y bloqueo de reintentos inciertos.
- La generación de GTM detecta las reglas GA4 para evitar dos vías de emisión. La instrumentación externa a GTM aún exige revisión humana.
- Referencias: https://developers.google.com/analytics/devguides/config/admin/v1/rest/v1beta/properties.dataStreams/create ; https://developers.google.com/analytics/devguides/config/admin/v1/rest/v1alpha/properties.dataStreams.eventCreateRules .

No se crea propiedad GA4 ni contenedor GTM desde cero, no se escribe un sitemap, no se cambia código de webs cliente. La publicación de la variable nueva sigue fuera del permiso existente. Pendiente piloto real, reconciliación guiada de incidencias, comprobación runtime CMP/Preview y ampliación de plantillas.

## Incremento 5: preparación de certificación y prueba sintética

La comprobación del recorrido incorpora una matriz de evidencia por cliente y
evento: flujo propio, versión GTM publicada, vínculo directo GA4–Ads,
autoetiquetado, GSC, recepción agregada, evento clave y acción Ads comercial.
Una coincidencia estática o un agregado nunca certifican. No se convierte la
ausencia en cero, ni se acepta inventario incompleto, acciones de otra propiedad
o cuenta, o varias acciones coincidentes. El titular Ads se normaliza tanto
desde un ID como desde el nombre de recurso customers/{id}.

El contrato sintético Chromium se ejecuta en CI: rechazo de formularios
inválidos y fallos, éxito único, separación de dataLayer y entrega GA4 simulada,
doble clic, recarga, ausencia de datos de formulario y retiro de consentimiento
durante el envío. El envío funcional sigue siendo posible sin analítica.

### Criterio del piloto real

1. Registrar el ámbito exacto (cliente, dominio, despliegue, versión GTM,
   propiedad y flujo GA4, cuenta Ads, acción y propiedad GSC).
2. Usar Preview y un receptor/flujo de pruebas aislado. No enviar formularios
   reales ni simular clics de anuncios. Confirmar éxito, fallo y cancelación,
   aceptación/rechazo/retirada de consentimiento, deduplicación y ausencia de
   datos personales o de salud en tráfico.
3. Conciliar la recepción individual en el flujo correcto con un resultado
   de negocio único. Separar configuración de evento clave de recepción.
4. Verificar una conversión atribuida válida cuando exista, objetivos pujables y
   acciones primarias de cada campaña; microconversiones no equivalen a leads.
5. Comprobar propiedad GSC y vínculo nativo en GA4. Documentar lo que la API
   no expone; no declarar verificado por la presencia de datos agregados.
6. Conservar evidencia saneada, fecha y versión; ante cambios o discrepancias
   volver a verificar. Nunca convertir una prueba sintética en certificación real.

La matriz permanece NOT_CERTIFIED. Aún falta captura y persistencia de evidencia
runtime real con invalidación por cambios, y unirla a la puerta de delegación de
Ads (actualmente declarada por el operador). El incremento no cambia esa puerta
ni publica en Google. No constituye certificación de Google o de un auditor externo.

## Incremento 6: registro persistente y caducidad de pilotos

- Desde el plan maestro, abrir un piloto con confirmación exacta y SHA completo
  del despliegue revisado. El SHA es una **declaración** del operador: todavía
  no se obtiene del proveedor de despliegue.
- Captura de lectura actual de GTM publicado, flujo GA4, inventario de eventos
  clave, reglas de transformación, acciones Ads de origen GA4, vínculo, 
  autoetiquetado, propiedad GSC y auditoría HTML autorizada. Se conserva solo
  una huella y los identificadores necesarios, nunca las reglas crudas.
- Protocolo fijo por evento y clasificación. Incluye consentimiento, privacidad,
  interacción, deduplicación, para macro eventos éxito/fallo de negocio y
  recepción/atribución Ads, y comprobación de objetivos de campaña.
- Resultado PASS/FAIL por prueba, con hash SHA-256 de un artefacto externo
  saneado. El artefacto no se adjunta ni se verifica en este incremento;
  el resultado sigue siendo OPERATOR_ATTESTATION y es inmutable.
- Relectura antes de registrar cada resultado. Si se observa un cambio de
  ámbito, huella o revisión web declarada, se invalida el piloto; no revive al
  volver a una configuración anterior. Lecturas inaccesibles bloquean
  registros sin fingir cambios; una sesión caduca a los siete días.
- Estados IN_PROGRESS, FAILED, REVIEWED_NOT_CERTIFIED, NOT_REVALIDATED,
  UNVERIFIABLE, STALE, STALE_SCOPE y EXPIRED. Ni siquiera todos los PASS
  convierten el piloto en una certificación independiente.

Límite: la lectura no detecta necesariamente cambios de CMP o JavaScript,
reglas no expuestas, objetivos efectivos de campaña o despliegue web real.
Falta el adaptador de captura runtime, verificación independiente de los
artefactos y correlación con entrega GA4/Ads. No hay escritura Google ni cambio
de la puerta de delegación de Ads.
