# Altamira Marketing Engine

Asistente operativo de marketing digital para varios clientes: Google Ads, GA4,
Tag Manager, Search Console, investigaciones importadas y resultados
comerciales. El modelo interpreta y propone; el motor decide qué es verdad, qué
se puede hacer y qué se escribe. Funciona en tu equipo, para un solo operador.

## Arrancar

Necesitas Python 3.10 o posterior.

- **Windows:** doble clic en `run.bat`.
- **Linux:** `cp .env.example .env`, rellénalo y `python3 app.py`.

Abre `http://127.0.0.1:8765`. Con la configuración de ejemplo no se escribe nada
en Google. La puesta en marcha completa está en [Operación](docs/OPERATIONS.md).

## Documentación

| Documento | Responde a |
|---|---|
| [PRODUCT_SPEC](docs/PRODUCT_SPEC.md) | Qué debe ser el producto. Fuente de verdad funcional. |
| [CURRENT_STATUS](docs/CURRENT_STATUS.md) | Qué hay hoy, qué falta y el plan de migración. |
| [CAPABILITY_MATRIX](docs/CAPABILITY_MATRIX.md) | Qué está probado, dónde y con qué cliente. |
| [ACCEPTANCE_TESTS](docs/ACCEPTANCE_TESTS.md) | Qué prueba respalda cada escenario AT. |
| [DATA_CONTRACTS](docs/DATA_CONTRACTS.md) | Cómo se guarda y se cita una investigación. |
| [SECURITY_POLICY](docs/SECURITY_POLICY.md) | Reglas que ningún cambio puede romper. |
| [OPERATIONS](docs/OPERATIONS.md) | Instalar, configurar y usar cada función. |
| [CHANGELOG](docs/CHANGELOG.md) | Qué se hizo y cuándo. Histórico completo. |

Si dos documentos se contradicen, mandan PRODUCT_SPEC para lo que debe ser y
CURRENT_STATUS para lo que hay.

## Pruebas

```bash
python3 -m unittest discover -s tests -t . -q
node --test tests/web/presentation.test.js
```

Usan datos sintéticos. No acreditan que una cuenta real funcione.
