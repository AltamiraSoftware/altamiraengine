"""Conversiones de Google Ads originadas en GA4: lectura, plan y escritura mínima.

Lo que la API **sí** permite (documentado en Conversion action categories):
- cambiar el ``status`` de ``HIDDEN`` a ``ENABLED`` (eso *es* importar la conversión
  desde la propiedad GA4 a la cuenta de Ads),
- cambiar ``primary_for_goal`` y ``category``, el nombre y ``value_settings``.
Lo que **no** permite: crear la conversión (``CREATION_NOT_SUPPORTED``) ni tocar
otros atributos (``MUTATE_NOT_ALLOWED``). El alta real se hace en GA4 (evento clave
con la cuenta de Ads vinculada) y en la interfaz de Ads; aquí se generan los pasos
manuales en vez de inventar una llamada que Google rechaza.

Reglas de seguridad de este módulo:
- Solo operaciones aditivas: habilitar y marcar como principal. Nunca se pone
  ``primary_for_goal=false`` ni se deshabilita o elimina nada, así que
  ``form_submit`` no se degrada.
- Toda mutación va primero con ``validateOnly=true``.
"""
import re
from datetime import date, timedelta

import engine as e

GA4_TYPES = ('GOOGLE_ANALYTICS_4_CUSTOM', 'GOOGLE_ANALYTICS_4_PURCHASE')
_IDENTIFIER = re.compile(r'^(?:(enable|primary):)?([A-Za-z0-9_]{1,40})$')
FIELDS = ('conversion_action.id, conversion_action.resource_name, conversion_action.name, '
          'conversion_action.status, conversion_action.primary_for_goal, conversion_action.category, '
          'conversion_action.origin, conversion_action.type, '
          'conversion_action.google_analytics_4_settings.property_id, '
          'conversion_action.google_analytics_4_settings.property_name, '
          'conversion_action.google_analytics_4_settings.event_name')

# What the API can and cannot do with a GA4-origin conversion (official docs).
API_LIMITS = {'can_create': False, 'can_enable': True, 'can_set_primary': True, 'can_delete_here': False,
              'note': ('La API no crea conversiones de GA4 (CREATION_NOT_SUPPORTED); solo permite cambiar '
                       'status, primary_for_goal, category, nombre y value_settings.')}

MANUAL_STEPS = [
    'En GA4: Admin > Eventos clave, marca el evento como clave (esto ya está hecho si recibes form_submit).',
    'En GA4: Admin > Vínculos con Google Ads, vincula la cuenta del cliente con la personalización publicitaria desactivada.',
    'En Google Ads: Objetivos > Conversiones > Importar > Google Analytics 4 > Selecciona la propiedad y el evento. '
    'La API no puede crear esta conversión (CREATION_NOT_SUPPORTED); la creación es manual.',
    'Cuando la conversión aparezca en Ads con estado "Oculto", el asistente puede habilitarla y marcarla como '
    'principal con validateOnly previo.',
]


def conversion_actions(c):
    """Acciones de conversión de origen GA4 en la cuenta del cliente (solo lectura)."""
    query = ('SELECT ' + FIELDS + ' FROM conversion_action WHERE conversion_action.type IN ('
             + ', '.join("'" + t + "'" for t in GA4_TYPES) + ')')
    rows = e.query(c, query, 200)
    actions = []
    for row in rows:
        item = row.get('conversionAction') or {}
        settings = item.get('googleAnalytics4Settings') or {}
        actions.append({'resource_name': str(item.get('resourceName', '')),
                        'id': str(item.get('id', '')),
                        'name': str(item.get('name', ''))[:120],
                        'status': str(item.get('status', '')),
                        'primary_for_goal': item.get('primaryForGoal') is True,
                        'category': str(item.get('category', '')),
                        'type': str(item.get('type', '')),
                        'property_id': str(settings.get('propertyId', '')),
                        'property_name': str(settings.get('propertyName', ''))[:120],
                        'event_name': str(settings.get('eventName', ''))[:80]})
    return actions


def conversion_evidence(c, conversion_id, days=30):
    """Conversiones registradas por esa acción en el periodo, si las hay.

    ``metrics.*`` no se puede seleccionar sobre el recurso ``conversion_action``
    (la API responde ``PROHIBITED_METRIC_IN_SELECT_OR_WHERE_CLAUSE``): las métricas
    se leen segmentando por ``segments.conversion_action`` desde ``campaign``.
    """
    days = max(1, min(90, int(days)))
    start = (date.today() - timedelta(days=days)).isoformat()
    end = (date.today() - timedelta(days=1)).isoformat()
    ident = str(conversion_id)
    if not ident.isdigit():
        raise e.Problem('ID de conversión no verificable.')
    resource = 'customers/' + e.customer(c) + '/conversionActions/' + ident
    query = ("SELECT segments.conversion_action, metrics.conversions FROM campaign "
             "WHERE segments.date BETWEEN '" + start + "' AND '" + end +
             "' AND segments.conversion_action = '" + resource + "'")
    rows = e.query(c, query, 500)
    total = 0.0
    for row in rows:
        segments = row.get('segments') or {}
        if str(segments.get('conversionAction', '')) not in ('', resource):
            continue
        metrics = row.get('metrics') or {}
        try:
            total += float(metrics.get('conversions', 0) or 0)
        except (TypeError, ValueError):
            raise e.Problem('Recuento de conversiones ilegible.') from None
    return {'days': days, 'conversions': round(total, 2), 'period': [start, end],
            'status': 'rows' if rows else 'no_rows',
            'source': 'campaign segmentado por segments.conversion_action'}


def _resolve(c, wanted):
    """Find the single GA4-origin conversion action that matches the request."""
    actions = conversion_actions(c)
    if wanted.isdigit():
        matches = [a for a in actions if a['id'] == wanted or a['resource_name'].endswith('/' + wanted)]
    else:
        matches = [a for a in actions if a['event_name'] == wanted]
    if not matches:
        raise e.Problem('No hay ninguna conversión de origen GA4 que coincida con ' + wanted +
                        '. La API no puede crearla: revisa los pasos manuales.')
    if len(matches) > 1:
        raise e.Problem('Hay varias conversiones que coinciden con ' + wanted +
                        '; indica el ID exacto de la conversión de Ads.')
    return matches[0], actions


def plan(c, value, days=30):
    """Diff de solo lectura para habilitar o marcar como principal. Nunca escribe."""
    if not isinstance(value, str) or not value.strip():
        raise e.Problem('Indica el ID de la conversión de Ads o el nombre del evento GA4.')
    match = _IDENTIFIER.fullmatch(value.strip())
    if not match:
        raise e.Problem('Identificador inválido: usa <id>, <evento>, enable:<id|evento> o primary:<id|evento>.')
    wanted_operation, wanted = match.group(1), match.group(2)
    action, all_actions = _resolve(c, wanted)
    if action['status'] == 'REMOVED':
        raise e.Problem('La conversión está eliminada; no se opera sobre ella.')
    try:
        evidence = conversion_evidence(c, action['id'], days)
    except e.Problem:
        evidence = None  # Unverifiable evidence never blocks a read-only plan.
    if action['status'] == 'ENABLED' and action['primary_for_goal']:
        raise e.Problem('La conversión ya está habilitada y marcada como principal; no hay cambio que aplicar.')
    if wanted_operation == 'primary' and action['status'] != 'ENABLED':
        raise e.Problem('Habilita primero la conversión; marcar como principal exige estado ENABLED.')
    if action['status'] not in ('ENABLED', 'HIDDEN'):
        raise e.Problem('Estado de conversión no soportado: ' + action['status'])
    operation = 'enable' if action['status'] == 'HIDDEN' else 'primary'
    if wanted_operation and wanted_operation != operation:
        raise e.Problem('La operación solicitada (' + wanted_operation + ') no corresponde al estado actual ('
                        + action['status'] + ').')
    # The update carries ONLY the masked field: nothing else can change by accident.
    fields = {'status': 'ENABLED'} if operation == 'enable' else {'primaryForGoal': True}
    diff = {'update': {'resourceName': action['resource_name'], **fields},
            'updateMask': 'status' if operation == 'enable' else 'primary_for_goal'}
    others = [a for a in all_actions if a['resource_name'] != action['resource_name']]
    warnings = ['No se modifica ninguna otra conversión: no se desactiva ni se degrada '
                + (', '.join(a['name'] for a in others if a['primary_for_goal'] and a['status'] == 'ENABLED')
                   or 'ninguna acción actual') + '.']
    if operation == 'primary' and not others:
        warnings.append('Esta cuenta no tiene otra conversión principal; marcar esta la convierte en la única.')
    if evidence is not None and evidence['status'] == 'no_rows':
        warnings.append('No hay filas de conversión atribuidas a esta acción en los últimos '
                        + str(evidence['days']) + ' días (no equivale a cero); no se degrada ninguna '
                        'acción existente hasta que registre datos.')
    elif evidence is not None and evidence['conversions'] <= 0:
        warnings.append('La conversión registra 0 conversiones en los últimos '
                        + str(evidence['days']) + ' días; no se degrada ninguna acción existente.')
    return {'operation': operation, 'value': value.strip(), 'action': action,
            'diff': diff, 'evidence': evidence, 'warnings': warnings,
            'manual_steps': list(MANUAL_STEPS),
            'api_limits': API_LIMITS,
            'note': ('Propuesta local de solo lectura. La mutación va con validateOnly previo y solo tras '
                     'aprobación humana; solo habilita o marca como principal.')}


def inventory(c, days=30):
    """Read-only view: GA4-origin conversions in Ads, their evidence and the manual steps."""
    from datetime import datetime, timezone
    out = {'generated_at': datetime.now(timezone.utc).isoformat(), 'period_days': int(days),
           'rows': [], 'primaries': [], 'state': 'rows', 'manual_steps': list(MANUAL_STEPS),
           'api_limits': API_LIMITS,
           'note': ('Solo lectura. Distingue la conversión creada en GA4/Ads (manual) de la habilitación y la '
                    'marca de principal, que sí pueden automatizarse. Un vínculo o un evento clave no '
                    'demuestran recepción de conversiones.')}
    try:
        actions = conversion_actions(c)
    except e.APIProblem as ex:
        return {**out, 'state': 'error', 'detail': ex.reason or 'error de API'}
    except e.Problem as ex:
        return {**out, 'state': 'error', 'detail': str(ex)[:200]}
    for action in actions:
        try:
            evidence = conversion_evidence(c, action['id'], days)
        except e.APIProblem as ex:
            evidence = {'error': ex.reason or 'error de API'}
        except e.Problem as ex:
            evidence = {'error': str(ex)[:160]}
        out['rows'].append({**action, 'evidence': evidence})
    out['primaries'] = [{'name': a['name'], 'event_name': a['event_name'], 'id': a['id']}
                        for a in out['rows'] if a['status'] == 'ENABLED' and a['primary_for_goal']]
    if not out['rows']:
        out['state'] = 'no_rows'
    return out


def mutate(c, diff, *, validate_only):
    """Mutate exactly one conversion action, with an explicit validateOnly flag."""
    operation = {'update': dict(diff['update']), 'updateMask': diff['updateMask']}
    return e.ads_service(c, 'conversionActions:mutate', {'operations': [operation]},
                         validate_only=validate_only)


def verify(c, resource_name, expected):
    """Re-read the action and check the fields that were supposedly changed."""
    for action in conversion_actions(c):
        if action['resource_name'] != resource_name:
            continue
        ok = True
        for key, want in expected.items():
            if action.get(key) != want:
                ok = False
        return ok, {'resource_name': action['resource_name'], 'status': action['status'],
                    'primary_for_goal': action['primary_for_goal'], 'matches_expected': ok}
    return False, {'resource_name': resource_name, 'found': False}
