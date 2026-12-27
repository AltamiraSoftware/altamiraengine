"""Read-only GA4 audit: what is actually configured on the client's property.

Composes data streams, enhanced measurement (where ``form_submit`` comes from),
key events, custom dimensions, data retention, Google Signals and the Ads link.
Nothing is written, no model is involved, and no personal or health data is
surfaced: only metadata, aggregate counts and allowlisted identifiers.

Rigor rules:
- A state is *comprobado*, *conflicto*, *pendiente* or *no_comprobado*. A missing
  permission, an API error or an empty response is never rendered as verified
  nor as a zero.
- "El evento se recibe" and "el evento es clave" are separate findings; neither
  implies the other.
- Every finding that is not verified produces an actionable ``manual_review``
  item, because the operator — not the assistant — acts in the Google UI.
"""
import re
from datetime import datetime, timezone

import engine as e
import measurement as m
import measurement_inventory as mi

OK = 'comprobado'
BLOCKED = 'conflicto'
PENDING = 'pendiente'
UNKNOWN = 'no_comprobado'

# A custom dimension carrying any of these tokens would store personal or health
# data in GA4, which is prohibited here (and against the Analytics terms).
PII_TOKENS = ('email', 'correo', 'mail', 'phone', 'telefono', 'tlfn', 'movil', 'whatsapp',
              'nombre', 'name', 'apellido', 'surname', 'dni', 'nif', 'nie', 'pasaporte',
              'iban', 'tarjeta', 'card', 'direccion', 'address', 'paciente', 'patient',
              'historia', 'diagnos', 'sintoma', 'symptom', 'salud', 'health', 'medicacion',
              'treatment', 'consulta_texto', 'mensaje', 'message', 'comentario')
_TAG = re.compile(r'[^a-z0-9]+')


def _now():
    return datetime.now(timezone.utc).isoformat()


def _finding(key, name, state, detail, evidence=None):
    assert state in (OK, BLOCKED, PENDING, UNKNOWN)
    return {'key': key, 'name': name, 'state': state, 'detail': detail,
            'evidence': evidence if evidence is not None else {}}


def _capture(fn, *args, **kwargs):
    """Run a read and classify its failure instead of hiding it."""
    try:
        return {'ok': True, 'value': fn(*args, **kwargs)}
    except e.APIProblem as ex:
        return {'ok': False, 'reason': str(ex.reason or 'error de API')[:160]}
    except e.Problem as ex:
        return {'ok': False, 'reason': str(ex)[:200]}
    except (KeyError, TypeError, ValueError, OSError, AttributeError) as ex:
        return {'ok': False, 'reason': ('respuesta ilegible: ' + type(ex).__name__)}


def _looks_personal(parameter):
    tokens = [t for t in _TAG.split(str(parameter or '').lower()) if t]
    return [t for t in tokens if any(t.startswith(k) for k in PII_TOKENS)]


def _streams_finding(c):
    resolved = _capture(m.web_measurement_id, c)
    if not resolved['ok']:
        return _finding('data_stream', 'Flujos de datos GA4', UNKNOWN,
                        'No se pudo leer los flujos de datos: ' + resolved['reason'] + '. Queda no comprobado.')
    info = resolved['value']
    evidence = {'status': info['status'], 'measurement_id': info['measurement_id'],
                'web_streams': info['web_streams'], 'stream': info['stream']}
    if info['status'] == 'ok':
        return _finding('data_stream', 'Flujos de datos GA4', OK,
                        'Flujo web del cliente con Measurement ID ' + info['measurement_id']
                        + ' (' + info['source'] + '); dominio comprobado.', evidence)
    if info['status'] == 'error':
        return _finding('data_stream', 'Flujos de datos GA4', UNKNOWN,
                        'No se pudo leer los flujos de datos: ' + info['detail'] + '. Queda no comprobado.', evidence)
    return _finding('data_stream', 'Flujos de datos GA4', BLOCKED,
                    'Measurement ID no verificado (' + info['status'] + '): ' + info['detail'], evidence)


def _enhanced_finding(c, streams):
    """Enhanced measurement for the client's web stream, with ``form_submit`` first."""
    rows = [r for r in streams.get('rows', []) if r.get('type') == 'WEB_DATA_STREAM']
    domain = m.host(c.get('domain', ''))
    matching = [r for r in rows if r.get('default_uri') and m.host(r['default_uri']) == domain]
    candidates = matching or rows
    if not candidates:
        return _finding('enhanced_measurement', 'Medición mejorada', UNKNOWN,
                        'Sin flujo web legible: no se puede comprobar la medición mejorada ni form_submit.', {})
    checked = []
    for row in candidates[:3]:
        got = _capture(m.enhanced_measurement, c, row['stream'])
        if got['ok']:
            checked.append({'stream': row['stream'], **got['value']})
        else:
            checked.append({'stream': row['stream'], 'error': got['reason']})
    readable = [x for x in checked if 'error' not in x]
    if not readable:
        return _finding('enhanced_measurement', 'Medición mejorada', UNKNOWN,
                        'No se pudo leer la medición mejorada (' + checked[0]['error']
                        + '). Formularios y form_submit quedan no comprobados.', {'streams': checked})
    forms = [x for x in readable if x.get('formInteractionsEnabled')]
    evidence = {'streams': checked}
    if not forms:
        return _finding('enhanced_measurement', 'Medición mejorada', BLOCKED,
                        'La interacción con formularios está desactivada en el flujo web: GA4 no puede '
                        'recibir form_submit sin una etiqueta explícita. Requiere revisión manual.', evidence)
    if not all(x.get('streamEnabled') for x in forms):
        return _finding('enhanced_measurement', 'Medición mejorada', BLOCKED,
                        'La medición mejorada está desactivada en el flujo aunque la interacción de '
                        'formularios figure habilitada.', evidence)
    return _finding('enhanced_measurement', 'Medición mejorada', OK,
                    'Medición mejorada activa con interacción de formularios habilitada en el flujo web '
                    'del cliente (form_submit observable).', evidence)


def _observed_finding(c, days, lead_event):
    observed = mi.ga4_observed(c, days)
    if observed.get('status') == 'error':
        return _finding('observed', 'Evento recibido en GA4', UNKNOWN,
                        'No se pudo consultar GA4: ' + str(observed.get('detail', ''))[:160], {})
    rows = {r['event']: r for r in observed.get('rows', [])}
    evidence = {'status': observed.get('status'), 'events_read': len(rows), 'period_days': days}
    if observed.get('status') == 'no_rows':
        return _finding('observed', 'Evento recibido en GA4', UNKNOWN,
                        'GA4 no devolvió filas en el periodo; no equivale a cero recepciones.', evidence)
    row = rows.get(lead_event)
    if not row:
        return _finding('observed', 'Evento recibido en GA4', PENDING,
                        'No se observó ' + lead_event + ' en los últimos ' + str(days) + ' días.', evidence)
    evidence.update({'event': lead_event, 'event_count': row['eventCount']})
    if row['eventCount'] <= 0:
        return _finding('observed', 'Evento recibido en GA4', PENDING,
                        lead_event + ' aparece sin recuento positivo en el periodo.', evidence)
    return _finding('observed', 'Evento recibido en GA4', OK,
                    lead_event + ': ' + str(row['eventCount']) + ' eventos agregados en ' + str(days)
                    + ' días (no equivale a solicitudes únicas).', evidence)


def _key_events_finding(c, lead_event):
    got = _capture(m.key_events, c)
    if not got['ok']:
        return _finding('key_events', 'Eventos clave', UNKNOWN,
                        'No se pudo leer eventos clave: ' + got['reason'], {})
    rows = got['value']['rows']
    names = [r.get('eventName') for r in rows]
    evidence = {'events': names[:40], 'count': len(names), 'truncated': got['value'].get('truncated')}
    if lead_event in names:
        method = next((r.get('countingMethod') for r in rows if r.get('eventName') == lead_event), '')
        evidence['counting_method'] = method
        return _finding('key_events', 'Eventos clave', OK,
                        lead_event + ' figura como evento clave (recuento ' + str(method) + ').', evidence)
    if not names:
        return _finding('key_events', 'Eventos clave', PENDING,
                        'La propiedad no tiene eventos clave registrados.', evidence)
    return _finding('key_events', 'Eventos clave', PENDING,
                    lead_event + ' no figura entre los eventos clave (' + ', '.join(names[:8]) + ').', evidence)


def _custom_dimensions_finding(c):
    got = _capture(m.custom_dimensions, c)
    if not got['ok']:
        return _finding('custom_dimensions', 'Dimensiones personalizadas', UNKNOWN,
                        'No se pudieron leer las dimensiones personalizadas: ' + got['reason'], {})
    rows = got['value']['rows']
    suspects = [{'parameter_name': r['parameter_name'], 'display_name': r['display_name'],
                 'scope': r['scope'], 'tokens': _looks_personal(r['parameter_name'])}
                for r in rows if _looks_personal(r['parameter_name'])]
    evidence = {'count': len(rows), 'scopes': sorted({r['scope'] for r in rows}),
                'truncated': got['value'].get('truncated'), 'personal_like': suspects}
    # Parameter names only: values are never read from GA4 or shown here.
    if suspects:
        return _finding('custom_dimensions', 'Dimensiones personalizadas', BLOCKED,
                        'Hay dimensiones cuyo nombre sugiere datos personales o de salud ('
                        + ', '.join(s['parameter_name'] for s in suspects[:5])
                        + '). No se usan ni se amplían; requieren revisión manual.', evidence)
    if not rows:
        return _finding('custom_dimensions', 'Dimensiones personalizadas', PENDING,
                        'La propiedad no define dimensiones personalizadas; no hay nada que auditar.', evidence)
    return _finding('custom_dimensions', 'Dimensiones personalizadas', OK,
                    str(len(rows)) + ' dimensiones personalizadas sin indicios de datos personales.', evidence)


def _retention_finding(c):
    got = _capture(m.data_retention, c)
    if not got['ok']:
        return _finding('retention', 'Retención de datos', UNKNOWN,
                        'No se pudo leer la retención (requiere v1alpha y analytics.readonly): '
                        + got['reason'], {})
    value = got['value']
    evidence = dict(value)
    if value['event_data_retention'] == 'TWO_MONTHS':
        return _finding('retention', 'Retención de datos', PENDING,
                        'Retención de eventos de 2 meses: el análisis comparativo anual queda limitado.', evidence)
    if not value['event_data_retention']:
        return _finding('retention', 'Retención de datos', UNKNOWN,
                        'La retención de eventos no se pudo determinar.', evidence)
    return _finding('retention', 'Retención de datos', OK,
                    'Retención de eventos: ' + value['event_data_retention'] + '.', evidence)


def _signals_finding(c):
    got = _capture(m.google_signals, c)
    if not got['ok']:
        return _finding('google_signals', 'Google Signals', UNKNOWN,
                        'No se pudo leer Google Signals: ' + got['reason'], {})
    value = got['value']
    evidence = dict(value)
    if value['state'] == 'GOOGLE_SIGNALS_ENABLED':
        return _finding('google_signals', 'Google Signals', OK,
                        'Google Signals activado: requiere consentimiento específico y revisión de '
                        'personalización publicitaria antes de usarlo.', evidence)
    return _finding('google_signals', 'Google Signals', OK,
                    'Google Signals en estado ' + (value['state'] or 'no informado')
                    + ': no se activa desde el asistente.', evidence)


def _ads_link_finding(c):
    got = _capture(m.ads_links, c)
    if not got['ok']:
        return _finding('ads_link', 'Vínculo con Google Ads', UNKNOWN,
                        'No se pudo leer el vínculo con Ads: ' + got['reason'], {})
    info = got['value']
    evidence = {'links_to_this_account': len(info['rows']),
                'other_links_not_shown': info['other_links'], 'truncated': info['truncated']}
    if info['truncated']:
        return _finding('ads_link', 'Vínculo con Google Ads', UNKNOWN,
                        'La lista de vínculos quedó truncada; no se puede confirmar el vínculo.', evidence)
    if not info['rows']:
        return _finding('ads_link', 'Vínculo con Google Ads', PENDING,
                        'La propiedad GA4 no está vinculada a la cuenta de Ads del cliente.', evidence)
    if len(info['rows']) > 1:
        return _finding('ads_link', 'Vínculo con Google Ads', BLOCKED,
                        'Hay más de un vínculo a la misma cuenta de Ads; revisa duplicados en GA4.', evidence)
    link = info['rows'][0]
    evidence.update({'ads_personalization_enabled': link['ads_personalization_enabled']})
    if link['ads_personalization_enabled']:
        return _finding('ads_link', 'Vínculo con Google Ads', BLOCKED,
                        'El vínculo tiene personalización publicitaria activada; debe desactivarse '
                        '(ningún remarketing ni audiencias de salud).', evidence)
    return _finding('ads_link', 'Vínculo con Google Ads', OK,
                    'La cuenta de Ads del cliente está vinculada con personalización publicitaria desactivada.', evidence)


def _auto_tagging_finding(c):
    got = _capture(m.auto_tagging, c)
    if not got['ok']:
        return _finding('auto_tagging', 'Etiquetado automático Ads', UNKNOWN,
                        'No se pudo leer el etiquetado automático: ' + got['reason'], {})
    enabled = got['value']['enabled']
    if enabled is None:
        return _finding('auto_tagging', 'Etiquetado automático Ads', UNKNOWN,
                        'La cuenta no informa del etiquetado automático.', {})
    if not enabled:
        return _finding('auto_tagging', 'Etiquetado automático Ads', BLOCKED,
                        'El etiquetado automático (gclid) está desactivado: sin él no hay atribución '
                        'de clics de Ads en GA4.', {'enabled': False})
    return _finding('auto_tagging', 'Etiquetado automático Ads', OK,
                    'Etiquetado automático activo (gclid disponible para atribuir clics).', {'enabled': True})


MANUAL = {
    'data_stream': 'Comprueba en GA4 > Admin > Flujos de datos que el flujo web del cliente es el único de ese dominio y que su Measurement ID coincide con el configurado en GTM.',
    'enhanced_measurement': 'Activa la medición mejorada y, dentro de ella, la interacción con formularios (Admin > Flujos de datos > Medición mejorada). Si no puedes, envía form_submit con una etiqueta explícita en GTM.',
    'observed': 'Abre GA4 > Informes > Eventos (o DebugView) y confirma que el evento llega desde la web real; una prueba en Preview no equivale a recepción.',
    'key_events': 'Marca el evento como clave en GA4 > Admin > Eventos clave solo después de comprobar la recepción y el consentimiento.',
    'custom_dimensions': 'Revisa en GA4 > Admin > Definiciones personalizadas que ninguna dimensión registre datos personales o de salud; retira o renombra las señaladas.',
    'retention': 'Ajusta la retención en GA4 > Admin > Configuración de datos si necesitas comparativas de más de dos meses.',
    'google_signals': 'Decide en GA4 > Admin > Configuración de datos > Recogida de datos si Google Signals debe estar activo con el consentimiento aplicable.',
    'ads_link': 'Revisa en GA4 > Admin > Vínculos con Google Ads el vínculo y desactiva la personalización publicitaria.',
    'auto_tagging': 'Activa el etiquetado automático en Google Ads > Administración > Configuración de la cuenta antes de atribuir clics.',
}


def audit(c, days=30, *, lead_event='form_submit'):
    """Compose the read-only GA4 audit. Never writes, never needs the AI provider."""
    days = int(days)
    findings = []
    streams_read = _capture(m.data_streams, c)
    findings.append(_streams_finding(c))
    findings.append(_enhanced_finding(c, streams_read['value'] if streams_read['ok'] else {}))
    findings.append(_observed_finding(c, days, lead_event))
    findings.append(_key_events_finding(c, lead_event))
    findings.append(_custom_dimensions_finding(c))
    findings.append(_retention_finding(c))
    findings.append(_signals_finding(c))
    findings.append(_ads_link_finding(c))
    findings.append(_auto_tagging_finding(c))
    summary = {state: sum(1 for f in findings if f['state'] == state) for state in (OK, BLOCKED, PENDING, UNKNOWN)}
    manual_review = [{'key': f['key'], 'finding': f['name'], 'why': f['detail'],
                      'action': MANUAL.get(f['key'], 'Revisa el estado en la consola de Google.')}
                     for f in findings if f['state'] != OK]
    return {'generated_at': _now(), 'period_days': days, 'lead_event': lead_event,
            'property': str(c.get('ga4_property', '')), 'findings': findings, 'summary': summary,
            'manual_review': manual_review,
            'states': {OK: 'Comprobado por API', BLOCKED: 'Conflicto o riesgo', PENDING: 'Pendiente',
                       UNKNOWN: 'No comprobado (sin permiso, sin datos o error)'},
            'note': ('Auditoría de solo lectura de GA4 Admin y Data API. No escribe, no crea eventos, no '
                     'cambia objetivos y no certifica recepción de leads: cada paso distingue comprobado, '
                     'conflicto, pendiente y no comprobado.')}
