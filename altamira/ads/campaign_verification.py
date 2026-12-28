"""What Google Ads really holds after a campaign is created, and whether its ads may serve.

Two separate questions. Configuration: is each approved piece there, as approved? Eligibility:
what does Google's policy review say? A validated exemption or a created campaign answers
neither. Read only: nothing here writes, retries a creation or activates.

Fields are the ones documented for Google Ads API v26: `policy_summary.approval_status` and
`.review_status` for ads, `approval_status` and `disapproval_reasons` for keywords.
"""
from datetime import datetime, timezone
from decimal import Decimal

from altamira.core import engine as e
from altamira.measurement import conversion_contract

CAPS = {'campaign': 2, 'groups': 500, 'keywords': 1000, 'ads': 500, 'criteria': 1000}
_FROM = {
    'campaign': 'campaign.resource_name, campaign.name, campaign.status, campaign.primary_status, campaign.primary_status_reasons, campaign.advertising_channel_type, campaign.bidding_strategy_type, '
                'campaign.network_settings.target_google_search, campaign.network_settings.target_search_network, campaign.network_settings.target_partner_search_network, campaign.network_settings.target_content_network, '
                'campaign.geo_target_type_setting.positive_geo_target_type, campaign_budget.amount_micros, campaign_budget.explicitly_shared FROM campaign WHERE ',
    'groups': 'ad_group.id, ad_group.name, ad_group.status, ad_group.cpc_bid_micros FROM ad_group WHERE ad_group.status != REMOVED AND ',
    'keywords': 'ad_group.name, ad_group.status, ad_group_criterion.status, ad_group_criterion.negative, ad_group_criterion.keyword.text, ad_group_criterion.keyword.match_type, ad_group_criterion.approval_status, '
                'ad_group_criterion.disapproval_reasons, ad_group_criterion.primary_status FROM ad_group_criterion WHERE ad_group_criterion.type = KEYWORD AND ad_group_criterion.status != REMOVED AND ad_group.status != REMOVED AND ',
    'ads': 'ad_group.name, ad_group.status, ad_group_ad.status, ad_group_ad.ad.id, ad_group_ad.ad.final_urls, ad_group_ad.ad.responsive_search_ad.headlines, ad_group_ad.ad.responsive_search_ad.descriptions, '
           'ad_group_ad.primary_status, ad_group_ad.policy_summary.approval_status, ad_group_ad.policy_summary.review_status, ad_group_ad.policy_summary.policy_topic_entries FROM ad_group_ad '
           'WHERE ad_group_ad.status != REMOVED AND ad_group.status != REMOVED AND ',
    'criteria': 'campaign_criterion.type, campaign_criterion.negative, campaign_criterion.status, campaign_criterion.keyword.text, campaign_criterion.keyword.match_type, campaign_criterion.location.geo_target_constant '
                'FROM campaign_criterion WHERE campaign_criterion.type IN (KEYWORD, LOCATION, PROXIMITY, LOCATION_GROUP) AND campaign_criterion.status != REMOVED AND ',
}
# Worst first: one state for the whole campaign is its worst piece.
STATES = ('DISAPPROVED', 'ELIGIBILITY_UNKNOWN', 'PENDING_REVIEW', 'LIMITED', 'ELIGIBLE')
LABELS = {'DISAPPROVED': 'rechazado', 'ELIGIBILITY_UNKNOWN': 'sin comprobar', 'PENDING_REVIEW': 'en revisión', 'LIMITED': 'aprobado con restricciones', 'ELIGIBLE': 'aprobado'}
VERIFIABLE = ('CREATED_PAUSED', 'VERIFIED_PAUSED', 'REVIEW_REQUIRED')


def read(c, cid):
    """({source: rows}, {source: reason}). A truncated answer counts as unread."""
    rows, failed = {}, {}
    for name, body in _FROM.items():
        try:
            found = e.query(c, 'SELECT campaign.id, ' + body + 'campaign.id = ' + str(int(cid)) + ' LIMIT ' + str(CAPS[name]), CAPS[name])
        except e.Problem as ex:
            failed[name] = str(ex)[:200]
            continue
        if len(found) >= CAPS[name]:
            failed[name] = 'respuesta posiblemente truncada'
        else:
            rows[name] = found
    return rows, failed


def ad_state(ad):
    policy = ad.get('policySummary') or {}
    approval, review = policy.get('approvalStatus'), policy.get('reviewStatus')
    if approval == 'DISAPPROVED':
        return 'DISAPPROVED'
    if review in ('REVIEW_IN_PROGRESS', 'UNDER_APPEAL'):
        return 'PENDING_REVIEW'
    if approval in ('APPROVED_LIMITED', 'AREA_OF_INTEREST_ONLY'):
        return 'LIMITED'
    return 'ELIGIBLE' if approval == 'APPROVED' else 'ELIGIBILITY_UNKNOWN'


def keyword_state(row):
    return {'DISAPPROVED': 'DISAPPROVED', 'PENDING_REVIEW': 'PENDING_REVIEW', 'UNDER_REVIEW': 'PENDING_REVIEW', 'APPROVED': 'ELIGIBLE'}.get(row.get('approvalStatus'), 'ELIGIBILITY_UNKNOWN')


def eligibility(rows, failed):
    """Policy state of what could serve: enabled ads and keywords of enabled groups."""
    out = {'state': 'ELIGIBILITY_UNKNOWN', 'ads': {}, 'keywords': {}, 'pending': [], 'reason': None}
    for kind, key, state in (('ads', 'adGroupAd', ad_state), ('keywords', 'adGroupCriterion', keyword_state)):
        for r in rows.get(kind, []):
            item = r.get(key) or {}
            if item.get('negative') or item.get('status') != 'ENABLED' or (r.get('adGroup') or {}).get('status') != 'ENABLED':
                continue
            found = state(item)
            out[kind][found] = out[kind].get(found, 0) + 1
            if found != 'ELIGIBLE':
                topics = [t.get('topic') for t in (item.get('policySummary') or {}).get('policyTopicEntries') or [] if isinstance(t, dict) and t.get('topic')] or list(item.get('disapprovalReasons') or [])
                label = 'Keyword «' + str((item.get('keyword') or {}).get('text')) + '»' if kind == 'keywords' else 'Anuncio ' + str((item.get('ad') or {}).get('id') or '') + ' de «' + str(r['adGroup'].get('name')) + '»'
                out['pending'].append({'item': label, 'state': found, 'topics': [str(t)[:120] for t in topics[:5]]})
    out['pending'].sort(key=lambda x: STATES.index(x['state']))
    out['pending'] = out['pending'][:60]
    missing = [name for name in ('ads', 'keywords') if name in failed]
    if missing or not out['ads'] or not out['keywords']:
        out['reason'] = 'No se ha podido leer el estado de ' + ' y '.join({'ads': 'los anuncios', 'keywords': 'las keywords'}[m] for m in missing) + '.' if missing else 'No hay anuncios y keywords activos que comprobar.'
        # A known rejection stays a rejection even when the rest could not be read.
        out['state'] = 'DISAPPROVED' if 'DISAPPROVED' in out['ads'] or 'DISAPPROVED' in out['keywords'] else 'ELIGIBILITY_UNKNOWN'
    else:
        out['state'] = min([*out['ads'], *out['keywords']], key=STATES.index)
    return out


def _micros(value):
    return str(int(Decimal(str(value)) * 1000000))


def _money(micros):
    """Account currency, exact: 2960000 -> 2,96."""
    try:
        return format((Decimal(str(micros)) / 1000000).normalize(), 'f').replace('.', ',')
    except ArithmeticError:
        return 'no informado'


def _same(text):
    return ' '.join(str(text).split()).casefold()


def configuration(c, plan, target, rows, failed, goals):
    """[{item, expected, found, ok}]. `ok` is None when it could not be read."""
    out = []

    def add(item, source, expected, found):
        if source in failed or source not in rows:
            out.append({'item': item, 'expected': expected, 'found': None, 'ok': None, 'reason': failed.get(source, 'sin lectura')})
        else:
            value = found()
            out.append({'item': item, 'expected': expected, 'found': value, 'ok': value == expected})
    row = (rows.get('campaign') or [{}])[0]
    camp, budget = row.get('campaign') or {}, row.get('campaignBudget') or {}
    if 'campaign' in rows and (not camp or camp.get('resourceName', target) != target):
        return [{'item': 'Campaña', 'expected': plan['name'], 'found': 'no encontrada', 'ok': False}]
    add('Nombre', 'campaign', plan['name'], lambda: camp.get('name'))
    add('Estado', 'campaign', 'PAUSED', lambda: camp.get('status'))
    add('Tipo y puja', 'campaign', 'SEARCH · MANUAL_CPC', lambda: str(camp.get('advertisingChannelType')) + ' · ' + str(camp.get('biddingStrategyType')))
    add('Presupuesto diario', 'campaign', _money(_micros(plan['daily_budget'])) + ', propio', lambda: _money(budget.get('amountMicros')) + ', ' + ('compartido' if budget.get('explicitlyShared') else 'propio'))
    net = camp.get('networkSettings') or {}
    add('Redes', 'campaign', ['Google'], lambda: [label for key, label in (('targetGoogleSearch', 'Google'), ('targetSearchNetwork', 'Partners de búsqueda'), ('targetPartnerSearchNetwork', 'Partners'), ('targetContentNetwork', 'Display')) if net.get(key)])
    add('Alcance geográfico', 'campaign', 'PRESENCE', lambda: (camp.get('geoTargetTypeSetting') or {}).get('positiveGeoTargetType'))
    criteria = [r.get('campaignCriterion') or {} for r in rows.get('criteria', [])]
    add('Ubicaciones', 'criteria', sorted('geoTargetConstants/' + str(g) for g in plan['geo_ids']),
        lambda: sorted(('Exclusión: ' if x.get('negative') else '') + ((x.get('location') or {}).get('geoTargetConstant') or str(x.get('type')))
                       for x in criteria if x.get('type') != 'KEYWORD'))
    add('Negativas', 'criteria', sorted([_same(n), 'PHRASE'] for n in plan['negatives']),
        lambda: sorted([_same(x['keyword'].get('text')), x['keyword'].get('matchType') or 'DESCONOCIDA']
                       for x in criteria if x.get('type') == 'KEYWORD' and x.get('negative')))
    add('Grupos', 'groups', sorted([g['name'], 'ENABLED', 'CPC ' + _money(_micros(plan['max_cpc']))] for g in plan['groups']),
        lambda: sorted([str(r['adGroup'].get('name')), str(r['adGroup'].get('status')), 'CPC ' + _money(r['adGroup'].get('cpcBidMicros'))] for r in rows['groups']))
    add('Keywords', 'keywords', sorted([g['name'], _same(k['text']), k['match']] for g in plan['groups'] for k in g['keywords']),
        lambda: sorted([r['adGroup'].get('name'), _same(r['adGroupCriterion']['keyword'].get('text')), r['adGroupCriterion']['keyword'].get('matchType')] for r in rows['keywords'] if not r['adGroupCriterion'].get('negative') and r['adGroupCriterion'].get('status') == 'ENABLED'))
    texts = lambda ad, key: sorted(str(x.get('text')) for x in (ad.get('responsiveSearchAd') or {}).get(key) or [])
    add('Anuncios', 'ads', sorted([g['name'], [g.get('landing') or plan['landing']], sorted(g['headlines']), sorted(g['descriptions'])] for g in plan['groups']),
        lambda: sorted([r['adGroup'].get('name'), list(r['adGroupAd']['ad'].get('finalUrls') or []), texts(r['adGroupAd']['ad'], 'headlines'), texts(r['adGroupAd']['ad'], 'descriptions')] for r in rows['ads'] if r['adGroupAd'].get('status') == 'ENABLED'))
    contract = plan.get('conversion') or {}
    levels = {'CUSTOMER': 'Heredados de la cuenta', 'CAMPAIGN': 'Propios de la campaña'}
    different_level = goals['ok'] is False and goals['level'] != contract.get('level')
    expected = levels[contract['level']] if different_level else contract.get('pairs')
    found = levels[goals['level']] if different_level else goals['pairs']
    out.append({'item': 'Objetivos de conversión', 'expected': expected, 'found': found, 'ok': goals['ok'], 'reason': goals['reason'],
                # A draft from before the contract has nothing to compare against.
                'informative': not contract or contract['status'] == 'UNRESOLVED'})
    return out


def verify(c, plan, target):
    """Live check of one campaign against its approved draft."""
    cid = target.rsplit('/', 1)[-1]
    rows, failed = read(c, cid)
    try:
        goals = conversion_contract.verify(c, plan.get('conversion'), target)
    except (e.Problem, KeyError, TypeError) as ex:
        goals = {'ok': None, 'level': None, 'pairs': [], 'reason': str(ex)[:200]}
    checks = configuration(c, plan, target, rows, failed, goals)
    wrong = [x['item'] for x in checks if x['ok'] is False]
    unread = [x['item'] for x in checks if x['ok'] is None and not x.get('informative')]
    camp = ((rows.get('campaign') or [{}])[0].get('campaign') or {})
    return {'campaign': target, 'campaign_status': camp.get('status'), 'serving': camp.get('primaryStatus'), 'serving_reasons': list(camp.get('primaryStatusReasons') or [])[:10], 'checked_at': datetime.now(timezone.utc).isoformat(),
            'state': 'REVIEW_REQUIRED' if wrong else 'CREATED_PAUSED' if unread else 'VERIFIED_PAUSED', 'different': wrong, 'unread': unread, 'checks': checks, 'eligibility': eligibility(rows, failed)}


def created(c, plan, result):
    """Resource of the campaign this draft created, or None. After an uncertain send it is looked up by its exact name."""
    answers = (result or {}).get('mutation', result) or {}
    made = {r['campaignResult'].get('resourceName') for r in answers.get('mutateOperationResponses') or [] if isinstance(r, dict) and r.get('campaignResult')}
    base = 'customers/' + e.customer(c) + '/campaigns/'
    if len(made) == 1 and str(next(iter(made))).startswith(base):
        return next(iter(made))
    if made:
        return None
    found = [x for x in e.report(c, 'inventory') if x.get('campaign', {}).get('name') == plan['name']]
    return base + str(found[0]['campaign']['id']) if len(found) == 1 else None


def gate(c, target, *, automatic):
    """Before activation. Rejected, unreviewed or unread pieces block it; limited ones only without a person."""
    found = eligibility(*read(c, target.rsplit('/', 1)[-1]))
    state = found['state']
    if state in ('DISAPPROVED', 'ELIGIBILITY_UNKNOWN', 'PENDING_REVIEW') or (automatic and state != 'ELIGIBLE'):
        items = [x['item'] + ' ' + LABELS[x['state']] for x in found['pending'][:5]]
        raise e.Problem('Activación bloqueada por la revisión de políticas de Google: ' + (found['reason'] or '; '.join(items) + ('…' if len(found['pending']) > 5 else '')) + ' Pausa o corrige esos elementos, o espera a que termine la revisión.')
    return found


def describe(found):
    """Operator summary built only from what was read."""
    if not found:
        return []
    out = ['Configuración: ' + ('distinta de la aprobada en ' + ', '.join(found['different']) if found['different'] else 'sin comprobar del todo (' + ', '.join(found['unread']) + ')' if found['unread'] else 'coincide con el borrador aprobado')]
    seen, state = found['eligibility'], found['eligibility']['state']
    count = lambda kind: ', '.join(LABELS[s] + ' ' + str(n) for s, n in sorted(seen[kind].items(), key=lambda p: STATES.index(p[0]))) or 'sin datos'
    out.append('Revisión de políticas: ' + {'ELIGIBLE': 'todo aprobado', 'LIMITED': 'aprobado con restricciones', 'PENDING_REVIEW': 'pendiente en Google', 'DISAPPROVED': 'hay elementos rechazados', 'ELIGIBILITY_UNKNOWN': 'sin comprobar'}[state] + ' · anuncios: ' + count('ads') + ' · keywords: ' + count('keywords'))
    if found['campaign_status']:
        out.append('Estado de la campaña: ' + {'PAUSED': 'en pausa', 'ENABLED': 'activa', 'REMOVED': 'eliminada'}.get(found['campaign_status'], str(found['campaign_status'])))
    return out
