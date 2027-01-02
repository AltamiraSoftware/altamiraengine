"""One meaning for «conversion goal», from the design to the operations and the check afterwards.

Seven things that are often confused stay apart: the business goal in the operator's words,
the GA4 event, the Google Ads conversion action, the account default goals, the goals of one
campaign, attribution, and the real request received by the business. Only existing resources
are used: nothing here creates an action, an event or a goal.

Google Ads API v26: a new campaign inherits the account goals (level CUSTOMER). Its own goals
are category~origin pairs, changed with `CampaignConversionGoalOperation.update`, which accepts
the temporary campaign ID inside the same mutate and then sets the level to CAMPAIGN.
"""
import re

from altamira.ads import optimization as o
from altamira.core import engine as e
from altamira.measurement import measurement_gate as mg

VERSION = 1
LEVELS = ('CUSTOMER', 'CAMPAIGN')
STATUS = {'CERTIFIED': 'acciones de lead certificadas por el operador', 'NOT_CERTIFIED': 'sin certificar por el operador',
          'NO_GOAL': 'la cuenta no puja por ninguna conversión principal', 'UNRESOLVED': 'correspondencia sin establecer'}
CATEGORIES = {'SUBMIT_LEAD_FORM': 'envío de formulario', 'BOOK_APPOINTMENT': 'reserva de cita', 'QUALIFIED_LEAD': 'lead cualificado', 'CONVERTED_LEAD': 'lead convertido', 'PHONE_CALL_LEAD': 'llamada', 'CONTACT': 'contacto',
              'PAGE_VIEW': 'vista de página', 'PURCHASE': 'compra', 'SIGNUP': 'registro', 'REQUEST_QUOTE': 'solicitud de presupuesto', 'DEFAULT': 'otra'}
_CODE = re.compile(r'[A-Z][A-Z_0-9]{1,60}')
_DEPENDS = 'La activación y las pujas automáticas quedan bloqueadas hasta establecerla.'


def _live(c, read):
    goals = [r.get('customerConversionGoal', {}) for r in read(c, 'account_goals')]
    rows = e.report(c, 'conversions')
    if len(goals) >= 100 or len(rows) >= 100:
        raise e.Problem('inventario de conversiones posiblemente truncado')
    if goals and not mg.complete_goals(goals):
        raise e.Problem('los objetivos de la cuenta llegaron incompletos')
    actions = [x for x in (r.get('conversionAction', {}) for r in rows) if x.get('status') == 'ENABLED' and x.get('primaryForGoal') is True and mg.valid_goal_pair(x)]
    secondary = [x for x in (r.get('conversionAction', {}) for r in rows) if x.get('status')=='ENABLED' and x.get('primaryForGoal') is False]
    return sorted((g['category'], g['origin'], g['biddable']) for g in goals), actions, secondary


def _events(c, actions):
    """GA4 event behind imported conversions. Its absence is unknown, never «no event»."""
    if not any(str(x.get('type', '')).startswith('GOOGLE_ANALYTICS_4') for x in actions):
        return {}
    from altamira.measurement import measurement_ads_conversions as imported
    try:
        return {x['resource_name']: x['event_name'] for x in imported.conversion_actions(c) if x['event_name']}
    except (e.Problem, KeyError, TypeError):
        return {}


def unresolved(reason):
    return {'version': VERSION, 'level': 'CUSTOMER', 'pairs': [], 'account': [], 'actions': [], 'status': 'UNRESOLVED', 'reason': str(reason)[:300]}


def resolve(c, read=None, *, inherit=False):
    """What a new campaign would optimize for, from live account data. Never raises for a bad read."""
    read = read or o.read
    try:
        account, actions, secondary = _live(c, read)
    except (e.Problem, KeyError, TypeError) as ex:
        return unresolved('No se han podido leer los objetivos de la cuenta (' + str(ex)[:200] + '). ' + _DEPENDS)
    events = _events(c, actions + secondary)
    inherited = {(a, b) for a, b, on in account if on}
    ready = mg.ready(c)
    approved = set(c.get('approved_lead_actions', [])) if ready else set()
    level, pairs, reason = 'CUSTOMER', inherited, None
    if approved:
        chosen = [x for x in actions if x.get('resourceName') in approved]
        wanted = {(x['category'], x['origin']) for x in chosen}
        if {x.get('resourceName') for x in chosen} != approved or not wanted <= {(a, b) for a, b, _ in account}:
            reason = 'Las acciones certificadas en el perfil no son acciones principales habilitadas de la cuenta.'
        elif any(x.get('resourceName') not in approved and (x['category'], x['origin']) in wanted for x in actions):
            reason = 'Otra acción principal sin certificar comparte categoría y origen con las certificadas.'
        elif not inherit and wanted != inherited:
            level, pairs = 'CAMPAIGN', wanted
    used = [x for x in actions if (x['category'], x['origin']) in pairs]
    certified = bool(approved) and not reason and bool(used) and {x.get('resourceName') for x in used} <= approved and {(x['category'], x['origin']) for x in used} == pairs
    status = 'CERTIFIED' if certified else 'NOT_CERTIFIED' if used else 'NO_GOAL'
    observed = [str(events.get(x.get('resourceName')) or x.get('name'))[:120] for x in secondary if events.get(x.get('resourceName')) or x.get('name')]
    return {'version': VERSION, 'secondary': observed, 'level': level, 'pairs': sorted(map(list, pairs)), 'account': [list(x) for x in account],
            'actions': [{'resource': x.get('resourceName'), 'name': str(x.get('name') or '')[:120], 'category': x['category'], 'origin': x['origin'], 'type': str(x.get('type') or '')[:60],
                         'ga4_event': events.get(x.get('resourceName')), 'certified': x.get('resourceName') in approved} for x in used],
            'status': status, 'reason': reason or (None if certified else 'No hay acciones de lead certificadas en el perfil.' if used else 'No hay ninguna acción principal habilitada en los objetivos por los que puja la cuenta.')}


def business_goal(value):
    text = ' '.join(str(value or '').split())[:200].removesuffix('; verificar la medición')
    if re.search(r'no (?:está |esta |se ha |hay |existe)|sin (?:config|medici)|configurad|secundari|primari|aprobado|rechazado|google ads|ga4',text,re.I):
        return 'Objetivo comercial por confirmar; ver inventario de conversión'
    return text


def clean(raw):
    """Structure check for a stored contract. The live comparison happens before any request."""
    def fail():
        raise e.Problem('Contrato de objetivos de conversión no válido.')
    if not isinstance(raw, dict) or raw.get('version') != VERSION or raw.get('level') not in LEVELS or raw.get('status') not in STATUS:
        fail()
    def code(value):
        return value if isinstance(value, str) and _CODE.fullmatch(value) else fail()
    pairs, account = raw.get('pairs'), raw.get('account')
    if not isinstance(pairs, list) or not isinstance(account, list) or len(pairs) > 100 or len(account) > 100 or not isinstance(raw.get('actions'), list) or len(raw['actions']) >= 100:
        fail()
    try:
        pairs = sorted([code(a), code(b)] for a, b in pairs)
        account = sorted([code(a), code(b), on if type(on) is bool else fail()] for a, b, on in account)
    except (TypeError, ValueError):
        fail()
    known = {(a, b) for a, b, _ in account}
    if any(tuple(p) not in known for p in pairs) or (raw['level'] == 'CAMPAIGN' and not pairs) or (raw['level'] == 'CUSTOMER' and pairs != [[a, b] for a, b, on in account if on]):
        fail()
    actions = []
    for x in raw['actions']:
        if not isinstance(x, dict) or not isinstance(x.get('resource'), str) or not mg._RESOURCE.fullmatch(x['resource']):
            fail()
        actions.append({'resource': x['resource'], 'name': str(x.get('name') or '')[:120], 'category': code(x.get('category')), 'origin': code(x.get('origin')), 'type': str(x.get('type') or '')[:60],
                        'ga4_event': str(x['ga4_event'])[:80] if x.get('ga4_event') else None, 'certified': x.get('certified') is True})
    secondary = raw.get('secondary', [])
    if not isinstance(secondary,list) or len(secondary)>100:fail()
    return {'version': VERSION, 'secondary': [x[:120] for x in secondary if isinstance(x,str)], 'business': business_goal(raw.get('business')), 'level': raw['level'], 'pairs': pairs, 'account': account, 'actions': actions, 'status': raw['status'],
            'reason': str(raw['reason'])[:300] if raw.get('reason') else None}


def operations(customer, campaign, contract):
    """Explicit value for every account pair, so nothing is inherited by accident."""
    if not contract or contract['level'] != 'CAMPAIGN':
        return []
    wanted = {tuple(p) for p in contract['pairs']}
    return [{'campaignConversionGoalOperation': {'update': {'resourceName': 'customers/' + customer + '/campaignConversionGoals/' + campaign + '~' + a + '~' + b, 'biddable': (a, b) in wanted}, 'updateMask': 'biddable'}}
            for a, b, _ in contract['account']]


def action_identity(contract):
    return sorted([x['resource'], x['category'], x['origin'], x['type'], x.get('ga4_event') or '', x['certified']] for x in contract['actions'])


def check(c, contract, read=None):
    """Does the stored meaning still hold in the account? MATCH, CHANGED or UNKNOWN."""
    now = resolve(c, read, inherit=not contract or contract['level'] == 'CUSTOMER')
    if now['status'] == 'UNRESOLVED':
        return {'state': 'UNKNOWN', 'live': None, 'reason': now['reason']}
    if not contract or contract['status'] == 'UNRESOLVED':
        return {'state': 'NOT_RECORDED', 'live': now, 'reason': 'El borrador no registró objetivos: la campaña heredará los de la cuenta, que se muestran aquí.'}
    keys = ('level', 'status', 'pairs', 'account') if contract['level'] == 'CAMPAIGN' else ('level', 'status', 'pairs')
    same = all(now[k] == contract[k] for k in keys) and action_identity(now) == action_identity(contract)
    if same:
        return {'state': 'MATCH', 'live': now, 'reason': None}
    return {'state': 'CHANGED', 'live': now, 'reason': 'Los objetivos o las acciones principales de conversión ya no son los del borrador. Actualiza el borrador antes de continuar.'}


def gate(c, contract, seen=None, read=None):
    """Before validating or applying. Raises when the operations would no longer mean the same."""
    found = check(c, contract, read)
    if found['state'] == 'CHANGED':
        raise e.Problem(found['reason'])
    if found['state'] == 'UNKNOWN' and contract:
        if contract['level'] == 'CAMPAIGN':
            raise e.Problem('No se puede confirmar el objetivo propio de la campaña. ' + found['reason'])
        if seen is not None and contract['status'] != 'UNRESOLVED':
            raise e.Problem('No se pueden confirmar los objetivos heredados antes de aplicar. ' + found['reason'])
    live = found['live'] or {}
    now = {'state': found['state'], 'reason': found['reason'], 'level': live.get('level'),
           'pairs': live.get('pairs', []), 'actions': action_identity(live) if live else None}
    if seen and any(seen.get(key) != now[key] for key in ('state', 'level', 'pairs', 'actions')):
        raise e.Problem('Los objetivos de conversión de la cuenta cambiaron después de validar. Valida de nuevo.')
    return now


def verify(c, contract, target, read=None):
    """Effective goals of a campaign that already exists."""
    read, cid = read or o.read, target.rsplit('/', 1)[-1]
    config = [r.get('conversionGoalCampaignConfig', {}) for r in read(c, 'goal_config', campaign_id=cid)]
    if len(config) != 1 or config[0].get('campaign') != target or config[0].get('goalConfigLevel') not in LEVELS:
        return {'ok': None, 'level': None, 'pairs': [], 'reason': 'Configuración de objetivos no disponible.'}
    level = config[0]['goalConfigLevel']
    if contract and contract['status'] != 'UNRESOLVED' and level != contract['level']:
        return {'ok': False, 'level': level, 'pairs': [], 'reason': 'El nivel de los objetivos es ' + level + ' y el borrador exige ' + contract['level'] + '.'}
    key, rows = ('customerConversionGoal', read(c, 'account_goals')) if level == 'CUSTOMER' else ('campaignConversionGoal', read(c, 'goals', campaign_id=cid))
    goals = [g for g in (r.get(key, {}) for r in rows) if level == 'CUSTOMER' or g.get('campaign') == target]
    if not mg.complete_goals(goals):
        return {'ok': None, 'level': level, 'pairs': [], 'reason': 'Objetivos efectivos incompletos.'}
    pairs = sorted([g['category'], g['origin']] for g in goals if g['biddable'])
    known = bool(contract) and contract['status'] != 'UNRESOLVED'
    ok = (not config[0].get('customConversionGoal') and pairs == contract['pairs']) if known else None
    return {'ok': ok, 'level': level, 'pairs': pairs, 'reason': None if ok else 'Los objetivos efectivos no coinciden con los del borrador.' if known else 'El borrador no registró objetivos.'}


def label(pair):
    return CATEGORIES.get(pair[0], pair[0].lower().replace('_', ' ')) + ' (' + pair[1].lower().replace('_', ' ') + ')'


def describe(contract):
    """Lines for the operator: what it means and what is still unknown."""
    if not contract:
        return ['Objetivo en Google Ads: sin registrar en este borrador; la campaña heredaría los de la cuenta.']
    out = ['Objetivo comercial: ' + (business_goal(contract.get('business')) or 'pendiente')]
    if contract['status'] == 'UNRESOLVED':
        return out + ['Objetivo en Google Ads: sin establecer. ' + str(contract['reason'])]
    out.append('Objetivo en Google Ads: ' + ('propio de la campaña' if contract['level'] == 'CAMPAIGN' else 'heredado de la cuenta') + ' · ' + ('; '.join(label(p) for p in contract['pairs']) or 'ninguno pujable'))
    for name in contract.get('secondary',[]):out.append('Acción secundaria habilitada: '+name+' · no es objetivo principal.')
    for x in contract['actions'][:6]:
        out.append('Acción de conversión: «' + x['name'] + '»' + (' · evento GA4 ' + x['ga4_event'] if x['ga4_event'] else '') + (' · certificada' if x['certified'] else ' · sin certificar'))
    if contract['status'] != 'CERTIFIED':
        out.append('Correspondencia con solicitudes reales: ' + STATUS[contract['status']] + '. ' + _DEPENDS)
    return out
