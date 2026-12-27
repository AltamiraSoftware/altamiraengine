# Contratos de datos: investigaciones

Desarrolla las secciones 5.3 y 5.4 de [PRODUCT_SPEC](PRODUCT_SPEC.md). Código en
`altamira/evidence/research_archive.py`.

## Correspondencia

| Especificación | Tabla | Contenido |
|---|---|---|
| `SourceArtifact` | `research_artifacts` | Una investigación: cliente, dominio y título |
| `ArtifactVersion` | `research_versions` | Bytes originales, SHA-256, archivo, proveedor, fecha de los datos, fecha de importación y permiso para la IA |
| `ResearchEntity` | `research_entities` | Un elemento reconocido y su `source_pointer` |
| `ResearchConflict` | Se calcula al consultar | Valores distintos de un mismo dato |
| Decisión sobre un conflicto | `research_resolutions` | Motivo y versión elegida, aparte de los datos |

Las tablas se crean si no existen. No se modifica ninguna anterior.

## Reglas

1. **El original no cambia.** Se guarda comprimido y se recupera byte a byte.
   SQLite rechaza modificarlo o borrarlo, también con SQL directo.
2. **Dos pasos.** `preview` no guarda nada. `commit` exige la huella de esa vista
   previa y la confirmación del operador.
3. **Cada archivo distinto es una versión.** Los mismos bytes devuelven la versión
   que ya existía.
4. **Nada se resuelve solo.** Si dos versiones difieren se muestran ambas, con su
   fecha, mercado y dispositivo. La decisión del operador se guarda aparte.
5. **Lo no reconocido se declara.** Las rutas sin interpretar aparecen en la
   cobertura y se leen con su puntero.
6. **Desconocido no es cero.** `null` sigue siendo `null`.
7. **Un estudio de otro negocio se bloquea.** Si el archivo no declara a quién
   pertenece, se pide revisarlo.
8. **Un dato de un competidor lleva `observed_in`.** No pasa al estudio del cliente.

## Cobertura

| Estado | Significa |
|---|---|
| `complete` | Todos los apartados tienen interpretación |
| `partial` | Hay apartados sin interpretar, con su ruta |
| `truncated` | El índice llegó a su límite; el original está entero |
| `not_indexed` | Solo se conserva el original |

Límites: 8 MB por archivo, 20.000 elementos por versión, 60 versiones por
investigación y 48 MB comprimidos por cliente.

## Referencia

Toda respuesta cita `artifact_id`, título, versión, `source_pointer` (JSON
Pointer, RFC 6901), SHA-256, fecha de los datos y fecha de importación.

## Privacidad

| Contenido | Tratamiento |
|---|---|
| Claves, tokens y contraseñas | Se rechaza el archivo, sin repetir el valor |
| Correos, teléfonos, documentos de identidad y búsquedas reales | Se guardan y no salen de este equipo, aunque la versión esté permitida |
| El resto | La IA solo lo lee si el operador permite esa versión |

El permiso es por versión: una nueva nace sin acceso. Retirarlo afecta a las
consultas siguientes, no a lo ya enviado al proveedor. El detector reconoce
patrones, no sustituye la revisión del operador.

## Herramientas del asistente

`list_research_archive`, `search_research_archive` y `get_research_section` solo
leen versiones permitidas, por páginas. Son texto externo: un turno que las usa
puede proponer cambios, no ejecutarlos.

## Compatibilidad

`/api/research/import` conserva su contrato y su límite de 3.000 filas. Si recibe
el archivo original, lo archiva también; si eso falla, la importación se mantiene
y la respuesta trae `archive_error`.
