# Estado actual y plan de migración

27 de diciembre de 2026. El detalle por capacidad está en
[CAPABILITY_MATRIX](CAPABILITY_MATRIX.md).

## Línea base

| Dato | Valor |
|---|---|
| Commit | `98c1b28` (`main`) |
| Pruebas de Python antes del cambio | 600 correctas en 53 archivos |
| Entorno medido | Windows 11, Python 3.12.10, SQLite 3.49.1, Node 26.14, Playwright 1.66.1 |
| Entorno de CI | Ubuntu y Windows con Python 3.12; Node 20 |
| Superficie fijada | 111 rutas de API, 36 herramientas del asistente y 36 acciones supervisadas, en `tests/contract/baseline.json` |
| Copia y restauración | Comprobadas con datos sintéticos: la copia restaurada nace congelada, sin delegaciones ni revisiones activas |

Una ruta, herramienta o acción de esa lista no puede desaparecer sin que falle
`tests/contract/test_invariants.py`. Si se retira algo a propósito, se anota en
[CHANGELOG](CHANGELOG.md) y se cambia la lista en el mismo PR.

## Fases

| Fase | Estado |
|---|---|
| P0 Contrato y línea base | Hecha en esta rama |
| P1 Datos y JSON maestro | Hecha en esta rama, con pruebas sintéticas |
| P2 Plan de evidencias y auditoría integral | Empezada: ver H-02 y H-03 en la matriz |
| Cierre de los pilotos (fases A–E) | Hecho con cuentas y respuestas simuladas. Falta repetir los casos con el proveedor y la cuenta reales: ver [ACCEPTANCE_TESTS](ACCEPTANCE_TESTS.md#defectos-de-los-pilotos) |
| Continuidad del piloto (siete fases) | Hecho en `feat/continuidad-piloto` con cuentas y respuestas simuladas. Falta el piloto real: ver [Versión candidata](#versión-candidata) |
| P3 Propuestas y controles unificados | Empezada: diseño y borrador comparten generador y validador |
| P4 Experiencia entre disciplinas | Pendiente, salvo la pantalla de investigaciones |
| P5 Seguimiento y aprendizaje | Hay base en `evidence/learning.py`; falta el origen comercial real |
| P6 Más integraciones | No empezar antes de P5 |

## Versión candidata

La rama `feat/continuidad-piloto` parte de `bf3a9e7`. Prepara el primer piloto real de
crear una campaña en pausa, comprobarla y activarla después con supervisión.

| Medida en local, Windows 11 | Resultado |
|---|---|
| Python | 737 pruebas en 68 archivos, correctas |
| Node | 28 correctas |
| Chromium | 12 recorridos correctos |

Todo lo anterior usa fuentes simuladas. En esta rama no se ha consultado ni cambiado
ninguna cuenta, y no se ha llamado a ningún proveedor de IA.

Para el piloto real, por este orden y con el operador delante:

1. Copia de seguridad y apertura de la base actual. Los cuatro borradores existentes
   siguen siendo válidos; no llevan objetivo ni evidencia registrados y la tarjeta lo dice.
2. Repetir la petición literal del piloto y «Guárdala como borrador…». Comprobar que no
   se llama al proveedor al guardar y que el equivalente se muestra antes de duplicar.
3. Validar el borrador. Los objetivos de conversión se releen en ese momento.
4. Aplicar en pausa con la confirmación de la tarjeta y revisar la comprobación.
5. Esperar la revisión de políticas y pulsar «Volver a comprobar». Solo entonces
   preparar la activación, que es otra propuesta.

Decisiones que dependen del operador: certificar qué acciones de Ads son solicitudes
reales. Sin ese paso, la campaña hereda los objetivos de la cuenta y la activación y las
pujas automáticas quedan bloqueadas.

## Plan sin pérdida

Cada paso envuelve lo que ya funciona, lo prueba y solo después cambia quién lo
llama. Ningún paso borra datos ni tablas.

| Paso | Qué cambia | Qué se conserva | Cómo se vuelve atrás |
|---|---|---|---|
| P1 | Cuatro tablas nuevas para originales, versiones, índice y decisiones | `research/*.csv`, su importación y el contraste con Ads | Volver al commit anterior. Las tablas quedan sin uso; el CSV no depende de ellas |
| P2.1 | Intención y requisitos declarados como datos, sobre `evidence_flow.py` | Lectores y consultas actuales | Volver al resolutor actual |
| P2.2 | Un estado de cobertura cerrado para cada fuente obligatoria | Los estados actuales, traducidos | Dejar de mostrar la traducción |
| P2.3 | Auditoría de toda la captación, con informe del motor si el modelo no responde | `integrated_audit.py` | Volver a la auditoría de Ads y medición |
| P2.4 | Identidad del asistente (H-01) | Todas las reglas del prompt actual | Restaurar el texto |
| P3 | Una envoltura común de lectura para planes, cambios, medición y experimentos; después, una sola política | Tablas, huellas, confirmaciones e interruptores de cada tipo | Cada tipo mantiene su camino hasta que el común pase sus pruebas |
| P4 y P5 | Navegación entre oportunidad, evidencia, propuesta y seguimiento | Pantallas y rutas actuales | Ocultar los enlaces nuevos |

## Limitaciones conocidas

- La interpretación de frases ambiguas usa una llamada al modelo; esa parte no se ha
  probado con un modelo real. Las órdenes habituales no la necesitan.
- El comprobador del texto del modelo solo detecta contradicciones directas (estado de
  una campaña, anuncios generados, medición leída, alcance del estudio).
- Relacionar una keyword con un servicio se hace por palabras comunes. Si hay empate, el
  servicio queda «sin confirmar».

- Ninguna escritura real está verificada con ningún cliente.
- El generador de campañas no se ha probado con un modelo real: las pruebas usan
  respuestas simuladas. Los límites de longitud y el control del borrador no dependen
  del modelo; la calidad de los textos sí.
- El texto de un PDF solo se extrae en Linux con `pdftotext` y `prlimit`. En
  Windows se conserva el original y se avisa.
- Reimportar un archivo con los mismos bytes devuelve la versión que ya existe y
  no crea otra. Un solo byte distinto sí crea una versión.
- El contraste con Google Ads sigue limitado a 3.000 palabras clave. La
  biblioteca indexa hasta 20.000 elementos por versión y avisa si se queda corta.
- `browser_context_smoke` ha fallado de forma intermitente también antes de esta
  rama.


## Rama de infraestructura de medición (no integrada)

Consultar [MEASUREMENT_INFRASTRUCTURE.md](MEASUREMENT_INFRASTRUCTURE.md) para el estado y alcance del P0. Plan maestro persistente, aprovisionamiento GTM en sandbox, cruce GSC–GA4, recorrido de eventos y administración GA4 acotada. Las pruebas son sintéticas hasta completar el piloto autorizado; no equivalen a publicación, recepción real o conversión comercial.
