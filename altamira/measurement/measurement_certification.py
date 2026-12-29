"""Evidence-based readiness, never a certification from static or aggregate reads.

The input comes from the live discovery service, not an operator checkbox or an
LLM response. A pilot must still demonstrate the runtime chain and the business
outcome with independent, scoped evidence. No side effects or remote writes.
"""
import re


LEAD_CATEGORIES = {
    'SUBMIT_LEAD_FORM', 'BOOK_APPOINTMENT', 'QUALIFIED_LEAD',
    'CONVERTED_LEAD', 'PHONE_CALL_LEAD', 'CONTACT',
}


def _read(evidence, key):
    value = evidence.get(key) or {}
    return value.get('data') if value.get('state') == 'READ' else None


def ads_matches(scope, evidence, event):
    """Match only complete, direct own-account GA4 actions; never by display name."""
    actions = _read(evidence, 'ads_conversions')
    customer = scope.get('customer')
    prop = scope.get('ga4_property')
    if not isinstance(actions, list) or len(actions) >= 200 or not customer or not prop:
        return None
    if not all(isinstance(a, dict) for a in actions):
        return None
    pattern = r'customers/' + re.escape(customer) + r'/conversionActions/[0-9]+'
    return [a for a in actions if a.get('event_name') == event
            and a.get('property_id') == prop
            and a.get('owner_customer') in (customer, 'customers/' + customer)
            and re.fullmatch(pattern, str(a.get('resource_name', '')))]


def _check(key, label, status, next_step):
    return {'id': key, 'label': label, 'status': status, 'next_step': next_step}


def assessment(scope, evidence, rows):
    """Separate configuration, aggregate observations and missing pilot evidence."""
    inventory = evidence.get('inventory') or {}
    ga4 = inventory.get('ga4') or {}
    published = (inventory.get('gtm') or {}).get('published') or {}
    registered = ga4.get('key_events') or {}
    observed = ga4.get('observed') or {}
    stream = _read(evidence, 'ga4_stream') or {}
    link = _read(evidence, 'ads_link') or {}
    tagging = _read(evidence, 'auto_tagging') or {}
    gsc = _read(evidence, 'gsc') or {}
    # Do not interpret absence/truncation as a negative observation in Google.
    complete_gtm = bool(published.get('version')) and published.get('truncated') is False
    complete_keys = registered.get('status') in ('rows', 'no_rows') and registered.get('truncated') is False
    complete_observed = observed.get('status') in ('rows', 'no_rows', 'zero') and observed.get('possibly_truncated') is False
    checks = [
        _check('ga4_stream', 'Flujo web del dominio', 'STATIC_MATCH' if stream.get('state') == 'MATCHED' else 'REVIEW_REQUIRED',
               'Confirmar propiedad, dominio y Measurement ID del flujo.'),
        _check('gtm_version', 'Versión GTM publicada', 'INVENTORY_READ' if complete_gtm else 'REVIEW_REQUIRED',
               'Leer la versión publicada completa; un workspace no demuestra producción.'),
        _check('ads_link', 'Vinculación directa GA4–Ads sin personalización', 'STATIC_MATCH' if link.get('status') == 'direct_link_found' and link.get('adsPersonalizationEnabled') is False else 'REVIEW_REQUIRED',
               'Verificar vínculo de la cuenta y personalización publicitaria desactivada.'),
        _check('auto_tagging', 'Etiquetado automático de Ads', 'STATIC_MATCH' if tagging.get('enabled') is True else 'REVIEW_REQUIRED',
               'Comprobar configuración de atribución sin simular clics de anuncios.'),
        _check('gsc', 'Propiedad Search Console', 'STATIC_MATCH' if gsc.get('state') == 'MATCHED' else 'REVIEW_REQUIRED',
               'Comprobar el acceso a la propiedad correcta.'),
        _check('gsc_link', 'Vínculo nativo GSC–GA4', 'MANUAL_REQUIRED',
               'Verificar en GA4 el vínculo exacto al flujo y propiedad.'),
        _check('consent', 'CMP y Consent Mode en navegador', 'NOT_TESTED',
               'Probar rechazo, aceptación y retirada; el formulario debe seguir funcionando sin analítica.'),
        _check('privacy', 'Ausencia de PII y datos sensibles en el tráfico', 'NOT_TESTED',
               'Inspeccionar tráfico de prueba saneado con valores sintéticos; no conservar payloads.'),
    ]
    events = []
    for row in rows:
        event = row['event']
        macro = row['classification'] == 'MACRO'
        actions = ads_matches(scope, evidence, event)
        alt = bool(row.get('alternatives'))
        counts = row.get('observed_count')
        matches = [r for r in observed.get('rows', []) if r.get('event') == event]
        history = 'UNAVAILABLE'
        if complete_observed and len(matches) == 1 and type(counts) is int and counts > 0:
            history = 'OBSERVED_AGGREGATE'
        elif complete_observed and len(matches) == 1 and type(counts) is int and counts == 0:
            history = 'REPORTED_ZERO'
        elif complete_observed and not matches and type(observed.get('row_count')) is int and observed['row_count'] <= len(observed.get('rows', [])):
            history = 'NOT_OBSERVED'
        key = 'NOT_APPLICABLE' if not macro else 'UNAVAILABLE' if not complete_keys else 'STATIC_MATCH' if row.get('ga4_key_event') is True else 'NOT_OBSERVED'
        ads = 'NOT_APPLICABLE'
        if actions is None:
            ads = 'UNAVAILABLE'
        elif len(actions) > 1:
            ads = 'CONFLICT'
        elif macro:
            ads = 'STATIC_MATCH' if len(actions) == 1 and actions[0].get('status') == 'ENABLED' and actions[0].get('primary_for_goal') is True and actions[0].get('category') in LEAD_CATEGORIES else 'REVIEW_REQUIRED'
        elif any(a.get('status') == 'ENABLED' and a.get('primary_for_goal') is True for a in actions):
            ads = 'CONFLICT'
        c = [
            _check('gtm', 'Enrutamiento publicado hacia el flujo propio', 'STATIC_MATCH' if complete_gtm and row.get('gtm') == 'CONFIGURED_STATIC' and not alt else 'REVIEW_REQUIRED',
                   'Revisar alternativa GA4/GTM, destino, activadores y duplicados.'),
            _check('ga4_history', 'Recepción histórica en GA4 (agregada por propiedad)', history,
                   'Confirmar una recepción individual en el flujo correcto durante el piloto.'),
            _check('ga4_key', 'Evento clave GA4', key, 'Para macroconversiones, verificar evento clave de éxito.'),
            _check('ads_action', 'Acción Ads directa, primaria y comercial', ads,
                   'Revisar origen, estado, categoría y propiedad; una micro no debe ser primaria pujable.'),
            _check('runtime', 'Auditoría runtime del evento', 'NOT_TESTED',
                   'Comprobar señal y recepción una sola vez; repetir interacción, navegación y fallo sin conversión falsa.'),
        ]
        if macro:
            c.extend([
                _check('business', 'Confirmación real del servidor o reserva', 'NOT_TESTED',
                       'Usar entorno de pruebas, confirmar un único resultado de negocio y evitar efectos reales.'),
                _check('attribution', 'Recepción y atribución Ads', 'NOT_TESTED',
                       'Conciliar una conversión válida con la cuenta y objetivo; no fabricar clics ni conversiones.'),
                _check('bidding', 'Objetivos efectivos de cada campaña', 'NOT_TESTED',
                       'Releer objetivos pujables y acciones primarias; no activar campañas en esta auditoría.'),
            ])
        events.append({'event': event, 'classification': row['classification'], 'checks': c,
                       'status': 'NOT_CERTIFIED'})
    return {'status': 'NOT_CERTIFIED', 'source': 'LIVE_READINESS_ONLY',
            'read_at': evidence.get('read_at'), 'checks': checks, 'events': events,
            'note': 'Preparación para un piloto. La configuración, los agregados históricos, una declaración manual y las pruebas sintéticas no certifican el recorrido real. No se modifica la puerta de delegación de Ads.'}
