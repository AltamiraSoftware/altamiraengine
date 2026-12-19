# Altamira Marketing Engine · MVP local

Panel privado de Google Ads y asistente con OpenRouter. Tres clientes iniciales: Daniela López, Borja Estarellas y Diana Loscos. No contiene credenciales ni datos publicitarios reales. No requiere dependencias externas de Python, Node, Supabase ni Docker para ejecutarse.

## 1. Arrancar en Ubuntu

Necesitas Python 3.10+ (probado con 3.12) y acceso a Internet desde tu equipo.

```bash
cd altamira-marketing
cp .env.example .env
chmod 600 .env
nano .env
python3 app.py
```

Abre **http://127.0.0.1:8765**. El servicio está limitado deliberadamente a la interfaz loopback. Para pararlo, Ctrl+C. Reinicia tras editar .env. Si 8765 no está disponible, cambia PORT en .env.

## 2. Credenciales

Rellena la clave y el *slug* del modelo de OpenRouter (debe admitir function calling) y los OAuth de Google en .env. El proyecto propietario de las credenciales necesita acceso a Google Ads API de producción, además del alcance OAuth adwords y permiso en las cuentas. El ID de MCC únicamente si aplica. La API v26 es configurable; developer token legado opcional. Si el refresh token no tiene el alcance correcto, genera otro. No pegues secretos en el chat ni en el código.

El backend solicita el modelo con políticas OpenRouter de no recopilación de datos y ZDR. Si el modelo/proveedor elegido no es compatible, cambia a otro compatible. La API de OpenRouter tiene sus propios costes; limita el saldo/consumo desde tu cuenta. Hay un máximo de cinco rondas de herramientas por turno, pero no un control monetario externo de tokens.

Los informes de términos de búsqueda aparecen en el panel pero **no se ofrecen a la IA** en este MVP para reducir la exposición de consultas potencialmente sensibles. No introduzcas datos clínicos, personales ni credenciales en el chat ni CSV. Las métricas y nombres agregados de campaña/keywords sí pueden enviarse a OpenRouter al solicitar un análisis.

## 3. Preparar clientes

En el panel, selecciona el cliente y abre Configuración:
- Confirma dominio real de producción (Diana está preconfigurada con .com por el repositorio; confirma .es o .com).
- Define el techo monetario de cada campaña (no un límite total de cuenta). Daniela tiene 120 EUR de referencia; Borja y Diana pendientes.
- Usa «Consultar IDs Madrid» para obtener candidatos de Google, examina tipo de ubicación, y registra los IDs permitidos. El modelo no puede inventar zonas ni usar IDs fuera de la lista.
- Guarda. Se crea clients.local.json, excluido del repositorio.

## 4. Flujo de uso

1. Google Ads → Cuenta y moneda: verifica identidad y moneda de la cuenta.
2. Google Ads → Rendimiento: consulta 7, 30 o 90 días. También keywords, términos, conversiones e inventario.
3. Asistente IA: pide un análisis o una propuesta. Ejemplo: «Analiza mis campañas de 30 días; consulta métricas y prioriza optimizaciones».
4. Para generar una campaña: «Prepara una campaña Search pausada para fisioterapia a domicilio con 100 EUR mensuales, usando mi estudio local y mis geo IDs».
5. En Borradores, revisa toda la configuración. Puedes crear manualmente un JSON con el botón Nuevo borrador.
6. Pulsa Validar con Google: se envía validateOnly=true. No ejecuta mutaciones. Puede fallar por permisos, requisitos del API o validaciones.
7. Si la validación es satisfactoria, habilita ALLOW_ADS_WRITE=true en .env y reinicia. Abre el borrador, pulsa Crear pausada y confirma el nombre exacto de la campaña. El servidor revalida, verifica EUR y evita nombres repetidos; ejecuta agrupadamente la creación.
8. Revisa el historial y la cuenta de Google. El motor consulta el inventario para verificar el estado PAUSED. Las campañas, grupos y anuncios quedan pausados, así que **no pueden comenzar por sí solos a gastar**. Revisa las conversiones, anuncios y relevancia de destino; activa manualmente solo si corresponde.

No repitas un borrador con estado APPLYING o REVIEW_REQUIRED: comprueba primero si se creó en Google Ads. No hay reintentos automáticos de mutaciones; si hay un corte después de enviar, el resultado puede ser incierto.

El techo mensual es orientativo a nivel de campaña, convertido a promedio diario mediante división por 30,4 y redondeo hacia abajo. No impide gastos de campañas activadas por otras vías ni garantiza un límite agregado. El MVP no activa ni pausa campañas existentes, no aumenta presupuestos ni modifica negativas en campañas activas.

## 5. Investigación Semrush

Copia cada estudio normalizado a research/daniela.csv, research/borja.csv o research/diana.csv. Usa UTF-8 y separador coma, con columnas:

```csv
keyword,volume,cpc,kd,intent,landing
fisioterapia a domicilio madrid, , , ,transaccional,https://www.fisioestarellas.es/rehabilitacion-a-domicilio-madrid
```

La fila anterior es ilustrativa, sin métricas inventadas. El asistente puede leer hasta las primeras 150 filas a través de read_research. No incluye una sincronización directa con Semrush ni Keyword Planner. No almacenes datos personales en los CSV.

## 6. Arquitectura y pruebas

- app.py: servidor HTTP, API local protegida por Host, Origin y token de sesión, SQLite, borradores y auditoría.
- engine.py: Google Ads REST, OAuth, GAQL, validación de planes, creación atómica pausada, OpenRouter y herramientas limitadas.
- static/: interfaz web en HTML, CSS y JavaScript servido desde el mismo origen.
- data/marketing.sqlite3: borradores e historial local al iniciar.
- tests/: tests unitarios y HTTP, con APIs externas simuladas.

```bash
python3 -m unittest discover -s tests -v
```

Los informes de rendimiento usan fechas completas y limitan resultados; las conversiones configuradas en Ads no son necesariamente leads reales. El plan usa concordancias exacta/frase, Search, presencia geográfica, CPC manual y sin partners ni Display. La validación no certifica calidad, aprobación publicitaria ni rendimiento futuro.

## 7. Alcance y próximas iteraciones

MVP sin Next.js ni FastAPI: la librería estándar y el frontend estático minimizan requisitos de instalación y permiten evolucionar el motor a FastAPI/Next más adelante. SQLite sustituye Supabase para el prototipo local. No incluye aún integración GA4/GTM/GSC, auditoría SEO, configuración de conversiones mediante mutaciones, optimización de campañas activas o programación diaria. El chat se mantiene en memoria de la página mientras esté abierta. Las tareas de configuración y verificación real se harán cuando proporciones credenciales **en tu equipo**.

No se ha hecho ninguna llamada con credenciales reales, ni se ha publicado una campaña. El software es un prototipo local de un único usuario, no está preparado para exposición a Internet.
