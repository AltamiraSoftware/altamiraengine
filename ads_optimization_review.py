"""Read-only Google Ads evidence and campaign optimization decisions."""
from collections import Counter
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import re
import sqlite3
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import ads_evidence as ae
from context_service import sanitize
import engine as e
import optimization as o

LIMIT = 250
RECOMMENDATIONS = (
    "SELECT recommendation.resource_name, recommendation.type, recommendation.campaign,"
    " recommendation.campaigns, recommendation.campaign_budget, recommendation.impact"
    f" FROM recommendation WHERE recommendation.dismissed = FALSE LIMIT {LIMIT}"
)
CHANGE_FIELDS = (
    "change_event.resource_name, change_event.campaign, change_event.change_resource_name,"
    " change_event.change_date_time, change_event.change_resource_type,"
    " change_event.resource_change_operation, change_event.client_type, change_event.changed_fields"
)
CREATIVE = {'RESPONSIVE_SEARCH_AD', 'RESPONSIVE_SEARCH_AD_ASSET', 'RESPONSIVE_SEARCH_AD_IMPROVE_AD_STRENGTH',
            'SITELINK_ASSET', 'CALLOUT_ASSET', 'STRUCTURED_SNIPPET_ASSET', 'CALL_ASSET'}
BIDDING = {'MAXIMIZE_CONVERSIONS_OPT_IN', 'TARGET_CPA_OPT_IN', 'SET_TARGET_CPA', 'TARGET_ROAS_OPT_IN',
           'MAXIMIZE_CONVERSION_VALUE_OPT_IN', 'SET_TARGET_ROAS', 'FORECASTING_SET_TARGET_CPA',
           'FORECASTING_SET_TARGET_ROAS', 'MAXIMIZE_CLICKS_OPT_IN'}
BUDGET = {'CAMPAIGN_BUDGET', 'FORECASTING_CAMPAIGN_BUDGET', 'MARGINAL_ROI_CAMPAIGN_BUDGET', 'MOVE_UNUSED_BUDGET'}
OUT_OF_SCOPE = {'REMOVE_REDUNDANT_KEYWORD', 'REMOVE_CONFLICTING_NEGATIVE_KEYWORD', 'DISPLAY_EXPANSION_OPT_IN',
                'CUSTOM_AUDIENCE_OPT_IN', 'USE_BROAD_MATCH_KEYWORD', 'PERFORMANCE_MAX_OPT_IN',
                'DYNAMIC_IMAGE_EXTENSION_OPT_IN'}


def enum(value):
    return value if isinstance(value, str) and re.fullmatch(r'[A-Z][A-Z_0-9]{0,80}', value) else 'UNKNOWN'


def span(end, days):
    return [(end - timedelta(days=days - 1)).isoformat(), end.isoformat()]


def account(c):
    customer_id = e.customer(c)
    rows = e.report(c, 'account')
    if len(rows) != 1 or str(rows[0].get('customer', {}).get('id')) != customer_id:
        raise e.Problem('No se pudo confirmar la cuenta Ads seleccionada.')
    customer = rows[0]['customer']
    try:
        tz = ZoneInfo(customer['timeZone'])
    except (KeyError, TypeError, ValueError, ZoneInfoNotFoundError):
        raise e.Problem('La zona horaria de Google Ads no está disponible.') from None
    currency = customer.get('currencyCode')
    if not isinstance(currency, str) or not re.fullmatch('[A-Z]{3}', currency):
        raise e.Problem('La moneda de la cuenta Google Ads no está confirmada.')
    return 'customers/' + customer_id, currency, tz


def numeric(value):
    if isinstance(value, bool):
        raise ValueError('Métrica no numérica.')
    n = Decimal(str(value))
    if not n.is_finite() or not 0 <= n <= Decimal('1e23'):
        raise ValueError('Métrica fuera del rango verificable.')
    return n


def split_metrics(rows, campaign_id, periods, approved=None):
    """Preserve empty periods and reject duplicate or mis-scoped dates/actions."""
    result = {key: [] for key in periods}
    identities = set()
    for row in rows:
        segment = row['segments']
        day = datetime.strptime(segment['date'], '%Y-%m-%d').date().isoformat()
        source = segment.get('conversionAction') if approved is not None else None
        identity = (day, source)
        key = next((name for name, (start, end) in periods.items() if start <= day <= end), None)
        if str(row.get('campaign', {}).get('id')) != campaign_id or key is None or identity in identities:
            raise ValueError('Identidad del informe de rendimiento no verificable.')
        if approved is not None and source not in approved:
            raise ValueError('Acción de lead ajena al conjunto verificado.')
        identities.add(identity)
        metrics = row.get('metrics', {})
        fields = ('conversions',) if approved is not None else ('impressions', 'clicks', 'costMicros', 'conversions', 'allConversions')
        result[key].append({name: numeric(metrics.get(name, 0)) for name in fields})
    if approved is not None:
        return {key: float(sum(x['conversions'] for x in data)) if data else None for key, data in result.items()}
    return {key: o.metrics([{'metrics': x} for x in data]) if data else None for key, data in result.items()}


def changes(rows, base, valid_scope, start, end):
    selected, seen = [], set()
    for row in rows:
        change = row['changeEvent']
        resource = change.get('resourceName', '')
        if not isinstance(resource, str) or not re.fullmatch(re.escape(base) + r'/changeEvents/[0-9]{1,20}~[0-9]{1,20}~[0-9]{1,20}', resource):
            raise ValueError('Identidad del evento no verificable.')
        if not valid_scope(change) or resource in seen:
            continue
        stamp = datetime.fromisoformat(change['changeDateTime'])
        if stamp.tzinfo is not None or not start <= stamp <= end:
            raise ValueError('Fecha del evento fuera de la captura.')
        seen.add(resource)
        mask = change.get('changedFields', '')
        fields = mask.split(',') if isinstance(mask, str) else mask.get('paths', []) if isinstance(mask, dict) else []
        selected.append({'resource': resource, 'at': stamp.isoformat(timespec='seconds'),
                         'resource_type': enum(change.get('changeResourceType')),
                         'operation': enum(change.get('resourceChangeOperation')), 'channel': enum(change.get('clientType')),
                         'fields': [field for field in fields[:15] if isinstance(field, str) and len(field) <= 100
                                    and re.fullmatch(r'[a-zA-Z][a-zA-Z0-9_]*(?:\.[a-zA-Z][a-zA-Z0-9_]*){0,5}', field)]})
    return selected


def forecast(rec):
    """Google estimates, kept separate from observed outcomes."""
    result = {}
    for kind in ('baseMetrics', 'potentialMetrics'):
        metrics = (rec.get('impact') or {}).get(kind)
        if not isinstance(metrics, dict):
            continue
        values = {key: float(numeric(metrics[key])) for key in ('impressions', 'clicks', 'conversions') if key in metrics}
        cost = ae.units(metrics.get('costMicros'))
        if cost is not None and cost >= 0:
            values['cost_account_currency'] = float(cost)
        if values:
            result[kind] = values
    return result or None


def recommendation_rows(rows, target, budget, base):
    result, seen = [], set()
    for row in rows:
        rec = row['recommendation']
        direct = rec.get('campaign') == target or target in (rec.get('campaigns') or [])
        budget_link = bool(budget and rec.get('campaignBudget') == budget)
        if not direct and not budget_link:
            continue
        resource = rec.get('resourceName', '')
        if (not isinstance(resource, str) or
                not re.fullmatch(re.escape(base) + r'/recommendations/[A-Za-z0-9_~=-]{1,180}', resource) or resource in seen):
            raise ValueError('Recomendación sin identidad única de la cuenta.')
        seen.add(resource)
        try:
            estimate = forecast(rec)
        except (ValueError, ArithmeticError, AttributeError, TypeError):
            estimate = None
        scope = 'multiple_campaigns' if len(rec.get('campaigns') or []) > 1 else 'campaign' if direct else 'budget'
        result.append({'resource': resource, 'type': enum(rec.get('type')),
                       'scope': scope, 'google_forecast': estimate})
    return result


def decide(kind, blockers):
    if kind in OUT_OF_SCOPE:
        return 'DESCARTAR', 'Fuera del flujo de cambios compatible.'
    if kind in BUDGET:
        return 'REVISAR_PRESUPUESTO', 'Contrastar leads, límites, gasto y presupuesto compartido. Todo aumento requiere consentimiento posterior al diff.'
    if kind in BIDDING:
        return ('ESPERAR' if blockers else 'REVISAR_PUJA',
                'Revisar medición y volumen de leads antes de considerar una hipótesis de puja.')
    if kind in CREATIVE:
        if blockers:
            return 'REVISAR_CREATIVIDAD', 'Auditar anuncios, política y landing antes de diseñar un ensayo de conversión.'
        return 'CANDIDATO_A_ENSAYO', 'Verificar inventario y probar una variante con una sola variable y presupuesto estable.'
    if kind == 'KEYWORD':
        return 'REVISAR_INTENCION', 'Contrastar consulta, servicio y destino en la revisión local de términos.'
    return 'REVISAR_MANUAL', 'El motor no tiene una regla específica para esta sugerencia.'


def review(c, campaign_id, days=12, *, db=None, at=None):
    if not isinstance(campaign_id, str) or not re.fullmatch(r'[0-9]{1,20}', campaign_id):
        raise e.Problem('Introduce el ID numérico exacto de una campaña Search.')
    if type(days) is not int or not 7 <= days <= 28:
        raise e.Problem('Elige un periodo de 7 a 28 días.')
    base, currency, tz = account(c)
    target = f'{base}/campaigns/{campaign_id}'
    captured = (at or datetime.now(timezone.utc)).astimezone(tz)
    now = captured.replace(tzinfo=None)
    profile = o.profile(c)
    lag, min_clicks = profile['conversion_lag_days'], profile['min_clicks']
    if type(lag) is not int or not 0 <= lag <= 30 or type(min_clicks) is not int or min_clicks < 1:
        raise e.Problem('Revisa el desfase y el mínimo de clics del perfil.')
    end_date = now.date() - timedelta(days=1 + lag)
    periods = {'current': span(end_date, days), 'previous': span(end_date - timedelta(days=days), days)}
    config = o.read(c, 'campaign_config', campaign_id=campaign_id)
    if len(config) != 1 or config[0].get('campaign', {}).get('resourceName') != target:
        raise e.Problem('No se encontró la campaña exacta en la cuenta.')
    campaign = config[0]['campaign']
    if campaign.get('advertisingChannelType') != 'SEARCH' or campaign.get('status') not in ('ENABLED', 'PAUSED'):
        raise e.Problem('La revisión está disponible para campañas Search activas o pausadas.')

    budget = config[0].get('campaignBudget') or {}
    budget_ref = budget.get('resourceName')
    if not isinstance(budget_ref, str) or not re.fullmatch(re.escape(base) + r'/campaignBudgets/[0-9]{1,20}', budget_ref):
        budget_ref = None
    daily = ae.units(budget.get('amountMicros'))
    sources = {}

    def fetch(key, query, process, cap=LIMIT):
        try:
            rows = e.query(c, query, cap)
            result = process(rows)
        except e.Problem as exc:
            sources[key] = {'status': 'unavailable', 'reason': getattr(exc, 'reason', 'connection_or_query_failed')}
            return None
        except (AttributeError, KeyError, TypeError, ValueError, ArithmeticError):
            sources[key] = {'status': 'unavailable', 'reason': 'invalid_source_data'}
            return None
        sources[key] = {'status': 'possibly_truncated' if len(rows) >= cap else 'read_ok', 'rows': len(rows)}
        return result

    start, end = periods['previous'][0], periods['current'][1]
    where = f" WHERE campaign.id = {campaign_id} AND segments.date BETWEEN '{start}' AND '{end}'"
    perf = fetch('performance', f"SELECT campaign.id, segments.date, {o.M} FROM campaign{where} LIMIT {LIMIT}",
                 lambda rows: split_metrics(rows, campaign_id, periods))
    recommendations = fetch('recommendations', RECOMMENDATIONS, lambda rows: recommendation_rows(rows, target, budget_ref, base))
    history_start = datetime.combine(now.date() - timedelta(days=29), datetime.min.time())
    until = now.replace(microsecond=0)
    frame = (f" FROM change_event WHERE change_event.change_date_time >= '{history_start.isoformat(sep=' ')}'"
             f" AND change_event.change_date_time < '{until.isoformat(sep=' ')}'")
    sort = f" ORDER BY change_event.change_date_time DESC LIMIT {LIMIT}"
    history = fetch('campaign_history', 'SELECT ' + CHANGE_FIELDS + frame + f" AND change_event.campaign = '{target}'" + sort,
                    lambda rows: changes(rows, base, lambda x: x.get('campaign') == target, history_start, now))
    budget_history = None
    if budget_ref:
        budget_history = fetch('budget_history', 'SELECT ' + CHANGE_FIELDS + frame + " AND change_event.change_resource_type = CAMPAIGN_BUDGET" + sort,
                               lambda rows: changes(rows, base, lambda x: x.get('changeResourceName') == budget_ref, history_start, now))
    else:
        sources['budget_history'] = {'status': 'budget_unconfirmed'}

    approved = []
    if o.mg.ready(c):
        try:
            def read_goals(client, kind):
                return o.read(client, kind, campaign_id=campaign_id if kind != 'account_goals' else None)
            approved = o.mg.check(c, target, read_goals)['approved_actions']
        except e.Problem:
            pass
    sources['measurement'] = {'status': 'goals_verified' if approved else 'requires_review'}
    leads = None
    if approved:
        values = ', '.join(f"'{x}'" for x in o.mg.resources(approved))
        cap = len(approved) * days * 2 + 1
        leads = fetch('approved_lead_metrics',
                      "SELECT campaign.id, segments.date, segments.conversion_action, metrics.conversions FROM campaign"
                      + where + f" AND segments.conversion_action IN ({values}) LIMIT {cap}",
                      lambda rows: split_metrics(rows, campaign_id, periods, approved), cap=cap)
        if sources['approved_lead_metrics']['status'] != 'read_ok':
            leads = None

    in_experiment = False
    if db is not None:
        import experiments
        try:
            in_experiment = experiments.blocked(db, c, target)
            sources['local_experiments'] = {'status': 'read_ok'}
        except (e.Problem, sqlite3.Error):
            sources['local_experiments'] = {'status': 'unavailable'}

    events = {x['resource']: x for x in (history or []) + (budget_history or [])}
    timeline = sorted(events.values(), key=lambda x: x['at'], reverse=True)
    in_windows = [x for x in timeline if x['at'][:10] >= periods['previous'][0]]
    since_cutoff = [x for x in timeline if x['at'][:10] > periods['current'][1]]
    blockers = []
    if sources['recommendations']['status'] != 'read_ok':
        blockers.append('La captura de sugerencias de Google está incompleta. Revisa también la cuenta en Ads.')
    if not approved:
        blockers.append('Verifica el envío real y las acciones primarias de lead antes de evaluar pujas.')
    if any(sources[name]['status'] != 'read_ok' for name in ('performance', 'campaign_history', 'budget_history')):
        blockers.append('Completa rendimiento e historial antes de interpretar el antes/después.')
    if periods['previous'][0] < history_start.date().isoformat():
        blockers.append('El inicio del periodo anterior queda fuera del historial que ofrece Google Ads.')
    if since_cutoff:
        blockers.append('Espera al cierre de un periodo medido tras los cambios recientes.')
    elif in_windows:
        blockers.append('Hay cambios durante la comparación. Contrasta sus hipótesis con un ensayo controlado.')
    if db is not None and sources['local_experiments']['status'] != 'read_ok':
        blockers.append('No se pudo verificar si existe un experimento protegido.')
    if in_experiment:
        blockers.append('Existe un experimento protegido. Evita cambios paralelos en esta campaña.')
    if campaign['status'] != 'ENABLED':
        blockers.append('La campaña está pausada. Los resultados históricos no justifican reactivarla.')
    current = (perf or {}).get('current')
    enough_clicks = bool(current and current['clicks'] >= min_clicks)
    enough_leads = bool(leads and all(x is not None and x >= 10 for x in leads.values()))
    if not (enough_clicks and enough_leads):
        blockers.append(f'Muestra insuficiente para comparar conversiones: referencia de {min_clicks} clics actuales y 10 leads Ads verificados por periodo.')
    classified = []
    for item in recommendations or []:
        decision, reason = decide(item['type'], blockers)
        classified.append({**item, 'decision': decision, 'reason': reason})
    order = {'CANDIDATO_A_ENSAYO': 0, 'REVISAR_PUJA': 1, 'REVISAR_CREATIVIDAD': 2, 'REVISAR_INTENCION': 3,
             'REVISAR_PRESUPUESTO': 4, 'ESPERAR': 5, 'REVISAR_MANUAL': 6, 'DESCARTAR': 7}
    classified.sort(key=lambda x: (order[x['decision']], x['type'], x['resource']))
    candidate = next((x for x in classified if x['decision'] in ('CANDIDATO_A_ENSAYO', 'REVISAR_PUJA')), None)
    if blockers:
        priority, next_step = 'REVISAR_EVIDENCIA', blockers[0]
    elif candidate:
        priority = 'EVALUAR_UN_ENSAYO'
        next_step = 'Confirma una hipótesis, una variable, la métrica de lead y la ventana antes de pedir un borrador.'
    else:
        priority = 'MANTENER_Y_MEDIR'
        next_step = 'Mantén la configuración y sigue midiendo. Revisa las sugerencias manuales cuando haya evidencia adicional.'
    efficiency = {}
    for period, metrics in (perf or {}).items():
        lead_count = (leads or {}).get(period)
        if metrics is not None and lead_count is not None:
            efficiency[period] = {
                'cost_per_approved_lead': round(metrics['cost'] / lead_count, 2) if lead_count else None,
                'approved_lead_cvr_pct': round(100 * lead_count / metrics['clicks'], 2) if metrics['clicks'] else None,
            }


    return {
        'campaign_id': campaign_id,
        'campaign': {'resource': target, 'name': sanitize(str(campaign.get('name', ''))[:120]),
                     'status': campaign['status'], 'bid_strategy': enum(campaign.get('biddingStrategyType'))},
        'captured_at': captured.isoformat(timespec='seconds'), 'currency': currency,
        'periods': periods, 'conversion_lag_days': lag,
        'budget': {'resource': budget_ref, 'avg_daily': float(daily) if daily is not None else None,
                   'monthly_cap': c.get('monthly_cap'), 'shared': budget.get('explicitlyShared')},
        'sources': sources, 'performance': perf, 'approved_lead_conversions_ads': leads,
        'approved_lead_efficiency': efficiency, 'approved_lead_actions': approved,
        'history': {'from': history_start.date().isoformat(), 'events_in_capture': len(timeline),
                    'events_since_comparison_end': len(since_cutoff), 'recent': timeline[:8]},
        'recommendations': {'matches_in_capture': len(classified), 'by_decision': dict(Counter(x['decision'] for x in classified)), 'items': classified[:8]},
        'plan': {'priority': priority, 'blockers': blockers, 'next_step': next_step,
                 'candidate': candidate['type'] if candidate else None},
        'limitations': 'Change Event tiene una ventana de 30 días y puede omitir eventos o mostrarlos con retraso. El historial local del motor se consulta por separado. Las estimaciones de Google no son resultados observados. Leads Ads son conversiones atribuidas, no solicitudes verificadas en el CRM.',
    }


def render(result):
    campaign = result['campaign']
    lines = [f"### Revisión de optimización · {campaign['name']} ({result['campaign_id']})",
             f"Estado {campaign['status']}. Ventanas comparables con {result['conversion_lag_days']} días de desfase."]
    budget = result['budget']
    if budget['avg_daily'] is not None:
        lines.append(f"Presupuesto medio diario configurado: {budget['avg_daily']:.2f} {result['currency']}.")
    for name, label in (('current', 'Actual'), ('previous', 'Anterior')):
        start, end = result['periods'][name]
        metrics = (result['performance'] or {}).get(name)
        leads = (result['approved_lead_conversions_ads'] or {}).get(name)
        figures = f"{metrics['clicks']} clics · {metrics['cost']:.2f} {result['currency']} · {metrics['conversions']:g} conversiones Ads" if metrics else 'sin filas de rendimiento verificables'
        lead_status = f'{leads:g}' if leads is not None else 'sin dato confirmado'
        efficiency = result['approved_lead_efficiency'].get(name, {})
        cpa = efficiency.get('cost_per_approved_lead')
        extra = f" · coste por lead Ads {cpa:.2f} {result['currency']}" if cpa is not None else ''
        lines.append(f"- **{label} ({start} a {end}):** {figures}. Leads Ads de acciones verificadas: {lead_status}{extra}.")
    lines += ['', '#### Decisiones', *('- ' + x for x in result['plan']['blockers'])]
    recommendations = result['recommendations']
    if recommendations['items']:
        lines.extend(f"- **{x['type']} · {x['decision'].replace('_', ' ').lower()}:** {x['reason']}" for x in recommendations['items'][:5])
        lines.append(f"Sugerencias vinculadas en la captura: {recommendations['matches_in_capture']}. Vista de hasta cinco.")
    elif result['sources']['recommendations']['status'] == 'read_ok':
        lines.append('Google Ads no devolvió sugerencias vinculadas a esta campaña en la captura.')
    history = result['history']
    lines += ['', f"Historial desde {history['from']}: {history['events_in_capture']} cambios identificados en la captura. "
              f"{history['events_since_comparison_end']} posteriores al periodo actual."]
    lines.extend(f"- {x['at']} · {x['resource_type']} · {x['operation']}" + (f" · {', '.join(x['fields'][:4])}" if x['fields'] else '') for x in history['recent'][:4])
    labels = {'recommendations': 'recomendaciones', 'campaign_history': 'historial de campaña',
              'budget_history': 'historial de presupuesto', 'performance': 'rendimiento',
              'approved_lead_metrics': 'leads de Ads', 'local_experiments': 'experimentos locales'}
    partial = [labels.get(name, name) for name, row in result['sources'].items()
               if row['status'] not in ('read_ok', 'goals_verified', 'requires_review')]
    if partial:
        lines.append('Fuentes incompletas: ' + ', '.join(partial) + '.')
    lines += ['', result['plan']['next_step'], result['limitations'], 'Revisión de solo lectura.']
    return '\n'.join(lines)
