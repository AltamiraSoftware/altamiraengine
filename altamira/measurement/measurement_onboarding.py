"""Recorrido de alta de medición de un cliente, paso a paso y sin inventar certezas.

Seis pasos: GTM configurado -> prueba en Preview -> publicación -> evento recibido ->
evento clave -> conversión en Ads. Cada paso se marca como verificado, pendiente,
manual o no comprobado, con su evidencia y la acción concreta. El primero que no
esté verificado es el ``next_step``.

Ningún paso se certifica por proximidad: una etiqueta en un workspace no prueba
publicación, una vista previa nunca la puede hacer la API, y un evento clave no
prueba que la conversión de Ads registre datos.
"""
from datetime import datetime, timezone

from altamira.core import engine as e
from altamira.measurement import measurement as m
from altamira.measurement import measurement_ads_conversions as mads
from altamira.measurement import measurement_inventory as mi
from altamira.measurement import measurement_workspace as mw

VERIFIED = 'verificado'
PENDING = 'pendiente'
MANUAL = 'manual'
UNKNOWN = 'no_comprobado'
BLOCKED = 'conflicto'

STEPS = (
    ('gtm', 'GTM configurado y etiqueta preparada'),
    ('preview', 'Prueba en Preview'),
    ('published', 'Publicación de la versión'),
    ('received', 'Evento recibido en GA4'),
    ('key_event', 'Evento clave en GA4'),
    ('ads_conversion', 'Conversión en Google Ads'),
)

ACTIONS = {
    'gtm': 'Configura cuenta/contenedor GTM y prepara la etiqueta de evento GA4 en el workspace de prueba '
           'desde Medición; el borrador muestra el diff exacto antes de crear nada.',
    'preview': 'La API de Tag Manager v2 tiene quick_preview, que solo valida una versión temporal del '
               'contenedor: no abre una sesión ni demuestra qué se dispara en la web real. El disparo real se '
               'comprueba con Tag Assistant (o el navegador de QA) enviando el formulario en producción; nada de '
               'eso acredita la recepción de un lead en GA4, que es el paso siguiente.',
    'published': 'Crea la versión desde el workspace de prueba (ALLOW_GTM_CREATE_VERSION) y publícala '
                 '(ALLOW_GTM_PUBLISH) con la confirmación exacta; después revisa la versión publicada.',
    'received': 'Comprueba en GA4 > Informes > Eventos o DebugView que el evento llega tras un envío real.',
    'key_event': 'Marca el evento como clave en GA4 (Admin > Eventos clave) o prepáralo desde Medición una vez '
                 'confirmada la recepción y el consentimiento.',
    'ads_conversion': 'En Google Ads usa Importar > Google Analytics 4 para crear la conversión y después '
                      'habilítala/márcala como principal desde Medición (validateOnly previo).',
}


def _now():
    return datetime.now(timezone.utc).isoformat()


def _step(key, state, detail, evidence=None):
    name = dict(STEPS)[key]
    return {'key': key, 'name': name, 'state': state, 'detail': detail,
            'evidence': evidence or {}, 'action': ACTIONS.get(key, '')}


def _capture(fn, *args, **kwargs):
    try:
        return {'ok': True, 'value': fn(*args, **kwargs)}
    except e.APIProblem as ex:
        return {'ok': False, 'reason': str(ex.reason or 'error de API')[:160]}
    except e.Problem as ex:
        return {'ok': False, 'reason': str(ex)[:200]}


def onboarding(c, days=30, *, event='form_submit', signal_event='lead_form_success', workspace_id=None, db=None):
    """Compose the six-step onboarding walkthrough. Strictly read-only."""
    days = max(1, min(180, int(days)))
    steps = []
    destination = _capture(m.web_measurement_id, c)
    workspace = str(workspace_id or c.get('gtm_test_workspace') or '').strip()

    # 1. GTM: container configured, event tag present, workspace draft recorded.
    gtm_evidence = {'account': str(c.get('gtm_account', '')), 'container': str(c.get('gtm_container', '')),
                    'test_workspace': workspace,
                    'destination': destination['value']['measurement_id'] if destination['ok'] else ''}
    if not (c.get('gtm_account') and c.get('gtm_container')):
        steps.append(_step('gtm', PENDING, 'Falta configurar GTM Account ID y Container ID del cliente.', gtm_evidence))
    elif not destination['ok']:
        steps.append(_step('gtm', UNKNOWN,
                           'No se pudo comprobar el Measurement ID del flujo web GA4: '
                           + str(destination.get('reason', '')), gtm_evidence))
    else:
        published = _capture(mi.gtm_published, c)
        expected = destination['value']['measurement_id'] if destination['ok'] else None
        check = (mi.effective_check(published['value'], signal_event=signal_event, event_name=event,
                                    expected_destination=expected)
                 if published['ok'] else None)
        found = bool(check and check['state'] == 'comprobado')
        writes = _capture(mw.list_writes, db, c) if db is not None else None
        gtm_evidence.update({'published_readable': published['ok'],
                             'published_tag_for_event': bool(found),
                             'check': (check or {}).get('reason'),
                             'local_workspace_writes': (writes['value'] if writes and writes['ok'] else 'no consultado')})
        if not published['ok']:
            steps.append(_step('gtm', UNKNOWN, 'No se pudo leer el contenedor: ' + published['reason'], gtm_evidence))
        elif found:
            steps.append(_step('gtm', VERIFIED,
                               'La versión publicada ya contiene una etiqueta GA4 de ' + event +
                               ' disparada por ' + signal_event + '.', gtm_evidence))
        else:
            steps.append(_step('gtm', PENDING,
                               'No hay etiqueta publicada de ' + event + ' disparada por ' + signal_event +
                               '; prepara el borrador en Medición.', gtm_evidence))

    # 2. Preview: never verifiable by the API.
    steps.append(_step('preview', MANUAL,
                       'quick_preview de la API solo compila una versión temporal: no abre una sesión ni observa '
                       'el disparo real. Ese disparo se verifica con Tag Assistant o un navegador; la recepción '
                       'del lead se comprueba en el paso de evento recibido.',
                       {'api': 'tagmanager v2 quick_preview (compilación temporal)',
                        'manual': 'Tag Assistant o Playwright sobre la web real'}))

    # 3. Publication: the tag+trigger exist in the live version.
    if not c.get('gtm_account') or not c.get('gtm_container'):
        steps.append(_step('published', PENDING, 'Sin GTM configurado no hay publicación que comprobar.', {}))
    else:
        published = _capture(mi.gtm_published, c)
        if not published['ok']:
            steps.append(_step('published', UNKNOWN, 'No se pudo leer la versión publicada: ' + published['reason'], {}))
        else:
            version = published['value'].get('version', '')
            expected = destination['value']['measurement_id'] if destination['ok'] else None
            check = mi.effective_check(published['value'], signal_event=signal_event, event_name=event,
                                       expected_destination=expected)
            evidence = {'live_version': version, 'state': check['state'], 'reason': check['reason'],
                        'tag': (check.get('tag') or {}).get('name'),
                        'trigger': (check.get('trigger') or {}).get('name'),
                        'destination': check.get('destination'), 'certainty': check.get('certainty')}
            if check['state'] == 'comprobado':
                steps.append(_step('published', VERIFIED,
                                   'Versión publicada ' + str(version) + ': ' + check['reason'], evidence))
            else:
                steps.append(_step('published',
                                   PENDING if check['state'] == 'pendiente' else BLOCKED,
                                   'Versión publicada ' + str(version) + ': ' + check['reason'], evidence))

    # 4. Received in GA4.
    observed = _capture(mi.ga4_observed, c, days)
    if not observed['ok']:
        steps.append(_step('received', UNKNOWN, 'No se pudo consultar GA4: ' + observed['reason'], {}))
    else:
        rows = {r['event']: r for r in observed['value'].get('rows', [])}
        evidence = {'status': observed['value'].get('status'), 'period_days': days,
                    'event_count': (rows.get(event) or {}).get('eventCount')}
        if observed['value'].get('status') == 'no_rows':
            steps.append(_step('received', UNKNOWN, 'GA4 no devolvió filas; no equivale a cero recepciones.', evidence))
        elif (rows.get(event) or {}).get('eventCount', 0) > 0:
            steps.append(_step('received', VERIFIED, event + ': ' + str(rows[event]['eventCount'])
                               + ' eventos agregados en ' + str(days) + ' días.', evidence))
        else:
            steps.append(_step('received', PENDING, 'No se observó ' + event + ' en el periodo.', evidence))

    # 5. Key event.
    keys = _capture(m.key_events, c)
    if not keys['ok']:
        steps.append(_step('key_event', UNKNOWN, 'No se pudieron leer los eventos clave: ' + keys['reason'], {}))
    else:
        names = [r.get('eventName') for r in keys['value']['rows']]
        if event in names:
            steps.append(_step('key_event', VERIFIED, event + ' está marcado como evento clave.',
                               {'event': event, 'count': len(names)}))
        else:
            steps.append(_step('key_event', PENDING, event + ' no figura entre los eventos clave.',
                               {'events': names[:20]}))

    # 6. Conversion in Ads (GA4-origin).
    conversions = _capture(mads.conversion_actions, c)
    if not conversions['ok']:
        steps.append(_step('ads_conversion', UNKNOWN,
                           'No se pudieron leer las conversiones de Ads: ' + conversions['reason'], {}))
    else:
        customer = _capture(e.customer, c)
        own = customer['value'] if customer['ok'] else ''
        property_id = str(c.get('ga4_property', ''))
        matches = [a for a in conversions['value'] if a['event_name'] == event
                   and str(a.get('property_id', '')) == property_id
                   and str(a.get('resource_name', '')).startswith('customers/' + str(own) + '/conversionActions/')
                   and str(a.get('owner_customer', '')).replace('customers/', '') in ('', str(own))]
        foreign = [a for a in conversions['value'] if a['event_name'] == event and a not in matches]
        evidence = {'candidates': [{'status': a['status'], 'primary': a['primary_for_goal'],
                                    'id': a['id'], 'property_id': a.get('property_id')} for a in matches],
                    'foreign_matches': len(foreign)}
        if foreign and not matches:
            steps.append(_step('ads_conversion', BLOCKED,
                               'Existe una conversión homónima de otra propiedad u otra cuenta; no se usa.',
                               evidence))
        elif len(matches) > 1:
            steps.append(_step('ads_conversion', BLOCKED,
                               'Hay varias conversiones de esta propiedad para ' + event + '; elige una por ID.',
                               evidence))
        elif not matches:
            steps.append(_step('ads_conversion', PENDING,
                               'No existe en Ads una conversión importada de GA4 para ' + event +
                               '; hay que crearla con Importar en Google Ads.', evidence))
        else:
            action = matches[0]
            if action['status'] == 'ENABLED' and action['primary_for_goal']:
                steps.append(_step('ads_conversion', VERIFIED,
                                   'Conversión ' + action['name'] + ' habilitada y principal.', evidence))
            elif action['status'] == 'HIDDEN':
                steps.append(_step('ads_conversion', PENDING,
                                   'La conversión existe pero está oculta (sin importar); se puede habilitar '
                                   'desde Medición.', evidence))
            else:
                steps.append(_step('ads_conversion', PENDING,
                                   'La conversión está habilitada pero no es principal; se puede marcar '
                                   'como principal desde Medición.', evidence))

    verified = [s['key'] for s in steps if s['state'] == VERIFIED]
    next_step = next((s for s in steps if s['state'] != VERIFIED), None)
    return {'generated_at': _now(), 'period_days': days, 'event': event, 'signal_event': signal_event,
            'workspace_id': workspace, 'steps': steps,
            'verified': verified, 'next_step': next_step,
            'summary': {state: sum(1 for s in steps if s['state'] == state)
                        for state in (VERIFIED, PENDING, MANUAL, UNKNOWN, BLOCKED)},
            'note': ('Recorrido de solo lectura. La publicación, la vista previa y el alta de la conversión en '
                     'Ads son operaciones humanas; el asistente solo prepara borradores y verifica lo que la '
                     'API demuestra. Un paso verificado no certifica por sí solo la recepción de leads.')}
