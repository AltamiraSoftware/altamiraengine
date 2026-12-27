"""Read back every layer of an existing plan without certifying a runtime test."""
from altamira.core import engine as e
from altamira.measurement import measurement_plan as mp


def from_evidence(c, record, evidence):
    current = mp.build(c, [x['id'] for x in record['plan']['events']], evidence)
    actions = (evidence.get('ads_conversions') or {}).get('data')
    actions = actions if isinstance(actions, list) else None
    own = mp.scope(c)
    rows = []
    for item in current['events']:
        event = item['ga4_event']
        matches = [a for a in (actions or []) if a.get('property_id') == own['ga4_property']
                   and a.get('owner_customer') == own['customer'] and a.get('event_name') == event]
        rows.append({'event': event, 'classification': item['classification'], 'signal': item['signal'],
                     'gtm': item['status'], 'observed_count': item['observed_count'],
                     'ga4_key_event': item['key_event'],
                     'ads': [{'resource': a.get('resource_name'), 'status': a.get('status'),
                              'primary': a.get('primary_for_goal')} for a in matches],
                     'ads_state': 'UNAVAILABLE' if actions is None else 'AMBIGUOUS' if len(matches) > 1
                                  else 'MATCHED' if len(matches) == 1 else 'NOT_OBSERVED',
                     'runtime': 'NOT_TESTED', 'business_conversion': 'NOT_CERTIFIED',
                     'alternatives': item['existing_alternatives'],
                     'web_contract': 'window.dataLayer = window.dataLayer || []; window.dataLayer.push({event: "' + item['signal'] + '"});',
                     'web_condition': item['condition']})
    return {'plan_id': record['id'], 'scope': own, 'read_at': evidence.get('read_at'),
            'events': rows, 'ads_link': evidence.get('ads_link'), 'gsc': evidence.get('gsc'),
            'status': 'REVIEW_REQUIRED', 'note': 'Lectura actual, no modifica el plan histórico. '
            'El fragmento dataLayer es un contrato: integrar solo en la condición indicada y después de revisar CMP, '
            'deduplicación y ausencia de PII. No ejecutarlo manualmente en producción. La prueba de navegador, '
            'recepción individual y evidencia comercial siguen siendo necesarias.'}


def read(db, c, ident, days=30):
    record = mp.get(db, c, ident)
    return from_evidence(c, record, mp.discover(c, days))
