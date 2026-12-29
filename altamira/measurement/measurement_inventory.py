"""Read-only measurement inventory: what is installed, observed and proposed.

Provider-independent (never needs the AI model). Strictly read-only: no Google
write, no custom tag code, no parameter values, no form/clinical/personal data.
Only metadata, relations and allowlisted measurement identifiers are returned.

States are kept explicit: ``published`` (live container version), ``workspace``
(unpublished GTM workspaces) and ``local_draft`` (changes staged locally only).
The inventory by itself never certifies a signal reaches a received lead.
"""
import re
import urllib.parse
from datetime import datetime, timezone

from altamira.core import engine as e
from altamira.measurement import measurement as m
from altamira.measurement import measurement_changes as mc

# Parameter keys whose *value* is a bounded measurement identifier, safe to read
# for relations. Everything else is never surfaced, only counted.
_EVENT_NAME = re.compile(r'^[a-z][a-z0-9_]{1,40}$')
_VARIABLE_TOKEN = re.compile(r'\{\{\s*([^{}]{1,80}?)\s*\}\}')
_MAX = 250

TAG_TYPE_LABELS = {'gaawe': 'Etiqueta de evento GA4', 'googtag': 'Etiqueta de Google',
                   'gaawc': 'Configuración GA4', 'html': 'HTML personalizado (no editable aquí)'}
TRIGGER_TYPE_LABELS = {'customEvent': 'Evento personalizado', 'pageview': 'Vista de página',
                       'domReady': 'DOM listo', 'windowLoaded': 'Ventana cargada'}
VARIABLE_TYPE_LABELS = {'v': 'Variable de capa de datos', 'c': 'Constante', 'k': 'Cookie',
                        'u': 'Variable de URL'}


def _now():
    return datetime.now(timezone.utc).isoformat()


def _label(table, kind):
    return table.get(kind, str(kind or 'tipo no informado'))


def _param_value(entity, key):
    """Return one allowlisted scalar parameter value, never the whole parameter set."""
    for item in entity.get('parameter', []) or []:
        if not isinstance(item, dict) or item.get('key') != key:
            continue
        for field in ('value', 'defaultValue'):
            value = item.get(field)
            if isinstance(value, str) and value:
                return value
    return None


def _referenced_variables(entity, known):
    """Names of existing variables referenced by template tokens, names only.

    The raw parameter text is never returned; only tokens that exactly match a
    variable already defined in the same container are surfaced.
    """
    found = set()

    def walk(node):
        if isinstance(node, str):
            for name in _VARIABLE_TOKEN.findall(node):
                if name in known:
                    found.add(name)
        elif isinstance(node, dict):
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(entity.get('parameter', []))
    return sorted(found)[:25]


def _tag_meta(entity, variables):
    dest_keys = ('measurementIdOverride', 'tagId') if entity.get('type') in ('googtag', 'gaawc') else ('measurementIdOverride',)
    measurement_id = next((v for key in dest_keys
                           if isinstance(v := _param_value(entity, key), str) and v.startswith('G-')), None)
    return {'tagId': str(entity.get('tagId', '')),
            'name': str(entity.get('name', ''))[:120],
            'type': str(entity.get('type', '')),
            'type_label': _label(TAG_TYPE_LABELS, entity.get('type')),
            'paused': entity.get('paused') is True,
            'firingTriggerId': [str(x) for x in entity.get('firingTriggerId', []) or []][:25],
            'blockingTriggerId': [str(x) for x in entity.get('blockingTriggerId', []) or []][:25],
            'event_name': (lambda v: v if isinstance(v, str) and _EVENT_NAME.fullmatch(v) else None)(_param_value(entity, 'eventName')),
            'measurement_id': measurement_id,
            'referenced_variables': _referenced_variables(entity, variables)}


def _trigger_events(entity):
    """Event names a custom-event trigger covers, read from its filter.

    GTM stores the condition in ``customEventFilter`` (not in a top-level
    ``eventName``): ``equals`` carries one plain event, and ``matchRegex`` is
    usually an anchored alternation such as ``^(lead_form_success|x)$``. A regex
    that cannot be reduced to plain event names is kept as an opaque pattern and
    matched with ``re`` — never guessed, never dropped.
    """
    exact = []
    patterns = []
    value = _param_value(entity, 'eventName')
    if isinstance(value, str) and _EVENT_NAME.fullmatch(value):
        exact.append(value)
    for condition in entity.get('customEventFilter', []) or []:
        if not isinstance(condition, dict):
            continue
        params = {p.get('key'): p.get('value') for p in condition.get('parameter', []) or []
                  if isinstance(p, dict)}
        raw = params.get('arg1')
        if not isinstance(raw, str) or not raw.strip():
            continue
        kind = str(condition.get('type', ''))
        if kind == 'matchRegex':
            inner = raw.strip()
            if len(inner) > 1 and inner.startswith('^') and inner.endswith('$'):
                inner = inner[1:-1]
            if len(inner) > 1 and inner.startswith('(') and inner.endswith(')'):
                inner = inner[1:-1]
            parts = [p for p in inner.split('|') if p]
            if parts and all(_EVENT_NAME.fullmatch(p) for p in parts):
                exact.extend(parts)
            else:
                patterns.append(raw.strip()[:200])
        elif _EVENT_NAME.fullmatch(raw.strip()):
            exact.append(raw.strip())
    return sorted(dict.fromkeys(exact)), sorted(dict.fromkeys(patterns))


_CERTAIN_REGEX = re.compile(r'^[a-z0-9_.|()^$*]+$')


def trigger_certainty(trigger):
    """'exact' | 'regex' | 'uncertain'.

    A pattern the engine cannot interpret with certainty (backreferences, classes,
    quantifiers beyond a trailing ``.*``, lookarounds…) is reported as uncertain so
    the caller marks the step pending instead of assuming a match.
    """
    names, patterns = _trigger_events(trigger)
    # The allowlisted inventory view exposes precomputed event_names/regex_patterns.
    if trigger.get('regex_patterns'):
        patterns = list(dict.fromkeys(list(patterns) + [str(p) for p in trigger['regex_patterns']]))
    if trigger.get('event_names') and not patterns:
        return 'exact'
    if not patterns:
        return 'uncertain' if trigger.get('customEventFilter') else 'exact'
    for pattern in patterns:
        if not _CERTAIN_REGEX.fullmatch(pattern):
            return 'uncertain'
        body = pattern
        if body.startswith('^'):
            body = body[1:]
        if body.endswith('$'):
            body = body[:-1]
        body = body.strip('()')
        for part in body.split('|'):
            frag = part.strip()
            if frag.endswith('.*'):
                frag = frag[:-2]
            if any(ch in frag for ch in '*+?[]{}()\\'):
                return 'uncertain'
        try:
            re.compile(pattern)
        except re.error:
            return 'uncertain'
    return 'regex'


def covers_event_certain(trigger, event):
    """True / False / None (None = the pattern is not interpretable with certainty)."""
    if trigger_certainty(trigger) == 'uncertain':
        return None
    return covers_event(trigger, event)


def _tag_destination(tag, snapshot):
    """Effective GA4 destination of a tag inside its own snapshot (override, else base tag)."""
    value = tag.get('measurement_id')
    if isinstance(value, str) and value.startswith('G-'):
        return value, 'etiqueta ' + str(tag.get('name', ''))
    for param_key in ('tagId', 'measurementIdOverride'):
        value = _param_value(tag, param_key)
        if isinstance(value, str) and value.startswith('G-'):
            return value, 'parámetro ' + param_key + ' de ' + str(tag.get('name', ''))
    bases = []
    for other in snapshot.get('tags', []):
        if other.get('type') in ('googtag', 'gaawc') and other.get('paused') is not True:
            base = other.get('measurement_id')
            if not isinstance(base, str) or not base.startswith('G-'):
                base = next((v for key in ('tagId', 'measurementIdOverride')
                             if isinstance(v := _param_value(other, key), str) and v.startswith('G-')), None)
            bases.append((base, str(other.get('name', ''))))
    if len(bases) == 1 and bases[0][0]:
        return bases[0][0], 'etiqueta base ' + bases[0][1]
    if len(bases) > 1:
        return None, 'destino ambiguo: varias etiquetas base activas'
    return None, None


def effective_check(snapshot, *, signal_event, event_name, expected_destination=None):
    """Single checker shared by the inventory and the onboarding walkthrough.

    Requires an ACTIVE tag whose effective trigger lives in the SAME snapshot and
    certainly covers the signal, and — when a destination is expected — the tag's
    effective destination equal to it. Ambiguity, an uninterpretable regex or a
    missing link yields 'pendiente' with the reason; never 'comprobado'.
    """
    def pending(reason, **extra):
        return {'state': 'pendiente', 'reason': reason, 'tag': None, 'trigger': None,
                'destination': None, 'certainty': None, **extra}

    if not snapshot or not snapshot.get('triggers'):
        return pending('No hay versiones ni workspaces legibles para comprobar la cadena.')
    triggers = [t for t in snapshot.get('triggers', []) if t.get('type') == 'customEvent']
    certain = [t for t in triggers if covers_event_certain(t, signal_event) is True]
    uncertain = [t for t in triggers if covers_event_certain(t, signal_event) is None]
    if not certain:
        if uncertain:
            return pending('Hay un activador con expresión regular que el motor no puede interpretar con '
                           'certeza (' + str(uncertain[0].get('name', ''))[:60] + '); queda pendiente de revisión.')
        return pending('No se encontró un activador de evento personalizado que cubra ' + signal_event + ' con certeza.')
    if len(certain) > 1:
        return pending('Hay más de un activador que cubre ' + signal_event + '; la correspondencia es ambigua.')
    trigger = certain[0]
    tags = [t for t in snapshot.get('tags', []) if t.get('type') == 'gaawe'
            and str(trigger.get('triggerId')) in [str(x) for x in t.get('firingTriggerId', []) or []]]
    if not tags:
        return {'state': 'pendiente', 'reason': 'El activador no dispara ninguna etiqueta de evento GA4 en la misma versión.',
                'tag': None, 'trigger': trigger, 'destination': None, 'certainty': 'exact'}
    active = [t for t in tags if t.get('paused') is not True]
    if not active:
        return {'state': 'pendiente', 'reason': 'La etiqueta de evento GA4 que dispara ese activador está pausada.',
                'tag': tags[0], 'trigger': trigger, 'destination': None, 'certainty': 'exact'}
    if len(active) > 1:
        return {'state': 'pendiente', 'reason': 'Varias etiquetas activas disparan por el mismo activador; la correspondencia es ambigua.',
                'tag': active[0], 'trigger': trigger, 'destination': None, 'certainty': 'exact'}
    tag = active[0]
    named = [t for t in [tag] if str(t.get('event_name', '')) == event_name]
    if not named:
        return {'state': 'pendiente', 'reason': 'La etiqueta activa no envía el evento ' + event_name + '.',
                'tag': tag, 'trigger': trigger, 'destination': None, 'certainty': 'exact'}
    destination, source = _tag_destination(tag, snapshot)
    if source and source.startswith('destino ambiguo'):
        return pending(source)
    if destination is None:
        return pending('No se pudo resolver el destino de la etiqueta GA4.', tag=tag, trigger=trigger)
    if expected_destination and destination is not None and destination != expected_destination:
        return {'state': 'conflicto', 'reason': 'La etiqueta envía a ' + destination + ' y el flujo web del cliente es '
                + expected_destination + '.', 'tag': tag, 'trigger': trigger, 'destination': destination,
                'certainty': 'exact'}
    return {'state': 'comprobado',
            'reason': 'Etiqueta activa ' + str(tag.get('name', '')) + ' disparada por ' + str(trigger.get('name', ''))
                      + ' con destino ' + str(destination or 'no resuelto') + (' (' + source + ')' if source else ''),
            'tag': tag, 'trigger': trigger, 'destination': destination,
            'destination_source': source, 'certainty': 'exact'}


def covers_event(trigger, event):
    """True only when this trigger provably fires for ``event``."""
    if not isinstance(trigger, dict) or not isinstance(event, str) or not event:
        return False
    names = trigger.get('event_names')
    if names is None:
        names, patterns = _trigger_events(trigger)
        # The allowlisted inventory view exposes the same fact as ``event_name``.
        legacy = trigger.get('event_name')
        if isinstance(legacy, str) and legacy and legacy not in names:
            names = [legacy] + list(names)
        trigger = {**trigger, 'event_names': names, 'regex_patterns': patterns}
    if event in names:
        return True
    for pattern in trigger.get('regex_patterns') or []:
        try:
            if re.fullmatch(pattern, event):
                return True
        except re.error:
            continue
    return False


def _trigger_meta(entity):
    names, patterns = _trigger_events(entity)
    return {'triggerId': str(entity.get('triggerId', '')),
            'name': str(entity.get('name', ''))[:120],
            'type': str(entity.get('type', '')),
            'type_label': _label(TRIGGER_TYPE_LABELS, entity.get('type')),
            'event_name': names[0] if names else None,
            'event_names': names,
            'regex_patterns': patterns}


def _variable_meta(entity):
    return {'variableId': str(entity.get('variableId', '')),
            'name': str(entity.get('name', ''))[:120],
            'type': str(entity.get('type', '')),
            'type_label': _label(VARIABLE_TYPE_LABELS, entity.get('type'))}


def _view(raw):
    """Allowlisted inventory for one container snapshot (published or workspace)."""
    tags = [x for x in raw.get('tag', []) if isinstance(x, dict)]
    triggers = [x for x in raw.get('trigger', []) if isinstance(x, dict)]
    variables = [x for x in raw.get('variable', []) if isinstance(x, dict)]
    names = {str(x.get('name', '')) for x in variables}
    return {'counts': {'tags': len(tags), 'triggers': len(triggers), 'variables': len(variables)},
            'tags': [_tag_meta(x, names) for x in tags[:_MAX]],
            'triggers': [_trigger_meta(x) for x in triggers[:_MAX]],
            'variables': [_variable_meta(x) for x in variables[:_MAX]],
            'truncated': any(len(x) > _MAX for x in (tags, triggers, variables))}


def gtm_published(c):
    # Version and inventory must come from the same atomic response. Two reads
    # could straddle a publication and mis-bind the pilot to the old version.
    live = m.get(m.GTM + mc.parent(c) + '/versions:live')
    if not isinstance(live, dict) or not re.fullmatch(r'[0-9]+', str(live.get('containerVersionId',''))):
        raise e.Problem('Versión GTM publicada no verificable.')
    view = _view(live)
    return {'state': 'published', 'version': str(live['containerVersionId']),
            'name': str(live.get('name', ''))[:120], **view,
            'note': 'Versión publicada. Inventario sin código ni parámetros; no prueba disparo, consentimiento ni recepción.'}


def _list(c, path):
    """Paginated GTM list (tags/triggers/variables). Bounded to avoid runaway loops."""
    key = {'tags': 'tag', 'triggers': 'trigger', 'variables': 'variable'}[path.rsplit('/', 1)[-1]]
    items, token = [], None
    for _ in range(20):
        url = m.GTM + path + ('?pageToken=' + urllib.parse.quote(token) if token else '')
        out = m.get(url)
        items.extend(x for x in (out.get(key, []) or []) if isinstance(x, dict))
        token = out.get('nextPageToken')
        if not token:
            return items
    raise e.Problem('Inventario GTM incompleto: quedan páginas sin leer.')


def gtm_workspace_contents(c, workspace_id):
    """Metadata of one workspace (unpublished). Never custom code or values.

    GET /workspaces/{id} returns only the workspace resource: tags, triggers and
    variables live in separate subcollections and must be listed explicitly.
    """
    ident = m.numeric(workspace_id, 'ID de workspace GTM')
    base = mc.parent(c) + '/workspaces/' + ident
    raw = m.get(m.GTM + base)
    if not isinstance(raw, dict) or str(raw.get('workspaceId', '')) != ident:
        raise e.Problem('Workspace GTM no verificable.')
    raw = dict(raw)
    raw['tag'] = _list(c, base + '/tags')
    raw['trigger'] = _list(c, base + '/triggers')
    raw['variable'] = _list(c, base + '/variables')
    view = _view(raw)
    return {'state': 'workspace', 'workspace_id': ident, 'name': str(raw.get('name', ''))[:120], **view,
            'note': 'Workspace sin publicar. Inventario sin código ni parámetros; no acredita disparo ni recepción.'}


def _web_stream(c):
    """Web stream of the property, classified; never raises for the inventory."""
    try:
        return m.web_measurement_id(c)
    except e.APIProblem as ex:
        return {'status': 'error', 'measurement_id': '', 'detail': ex.reason or 'error de API'}
    except e.Problem as ex:
        return {'status': 'error', 'measurement_id': '', 'detail': str(ex)[:160]}


def gtm_workspaces(c):
    listing = mc.gtm_workspaces(c)
    rows = []
    for row in listing['rows']:
        try:
            rows.append(gtm_workspace_contents(c, row['workspaceId']))
        except e.Problem as ex:
            rows.append({'state': 'workspace', 'workspace_id': str(row.get('workspaceId', '')),
                         'name': str(row.get('name', ''))[:120], 'error': str(ex)[:200]})
    return {'state': 'workspace', 'rows': rows, 'truncated': listing.get('truncated', False),
            'note': listing.get('note', 'Solo inventario de workspaces sin publicar.')}


def _ga4_observed(c, days):
    prop = m.numeric(c.get('ga4_property', ''), 'GA4 Property ID')
    raw = e.request('https://analyticsdata.googleapis.com/v1beta/properties/' + prop + ':runReport',
                    {'dateRanges': [{'startDate': str(days) + 'daysAgo', 'endDate': 'yesterday'}],
                     'dimensions': [{'name': 'eventName'}],
                     'metrics': [{'name': 'eventCount'}, {'name': 'keyEvents'}],
                     'limit': '200', 'returnPropertyQuota': True},
                    {'Authorization': 'Bearer ' + e.token()})
    rows = raw.get('rows', []) or []
    dh = [x.get('name') for x in raw.get('dimensionHeaders', [])]
    mh = [x.get('name') for x in raw.get('metricHeaders', [])]
    if 'eventName' not in dh or not {'eventCount', 'keyEvents'} <= set(mh):
        return {'status': 'error', 'rows': [], 'detail': 'Esquema GA4 no verificable.', 'read_at': _now()}
    events = []
    for row in rows:
        try:
            name = row['dimensionValues'][dh.index('eventName')]['value']
            count = int(row['metricValues'][mh.index('eventCount')]['value'])
            key = int(row['metricValues'][mh.index('keyEvents')]['value'])
        except (ValueError, TypeError, KeyError, IndexError):
            continue
        events.append({'event': str(name)[:80], 'eventCount': count, 'keyEvents': key})
    events.sort(key=lambda x: (-x['eventCount'], x['event']))
    status = 'rows' if events else 'no_rows'
    if events and all(x['eventCount'] == 0 for x in events):
        status = 'zero'
    return {'status': status, 'rows': events[:60], 'read_at': _now(),
            'row_count': raw.get('rowCount'),
            'possibly_truncated': len(events) > 60 or bool(raw.get('rowCount') and raw['rowCount'] > len(rows)) or len(rows) >= 200,
            'note': 'Eventos agregados por nombre; no son solicitudes únicas ni certifican leads.'}


def ga4_observed(c, days):
    try:
        return _ga4_observed(c, days)
    except e.APIProblem as ex:
        return {'status': 'error', 'rows': [], 'detail': ex.reason, 'read_at': _now()}
    except e.Problem as ex:
        return {'status': 'error', 'rows': [], 'detail': str(ex)[:200], 'read_at': _now()}


def ga4_key_events(c):
    try:
        out = m.key_events(c)
        rows = [{'eventName': str(r.get('eventName', ''))[:80],
                 'countingMethod': str(r.get('countingMethod', '')),
                 'custom': r.get('custom') is True} for r in out['rows']]
        return {'status': 'rows' if rows else 'no_rows', 'rows': rows, 'truncated': out.get('truncated', False),
                'read_at': _now(), 'note': 'Eventos clave registrados. No demuestra recepción ni calidad de leads.'}
    except e.APIProblem as ex:
        return {'status': 'error', 'rows': [], 'detail': ex.reason, 'read_at': _now()}
    except e.Problem as ex:
        return {'status': 'error', 'rows': [], 'detail': str(ex)[:200], 'read_at': _now()}


def ads_conversion_actions(c):
    try:
        customer = e.customer(c)
        rows = e.report(c, 'conversions')
    except e.APIProblem as ex:
        return {'status': 'error', 'rows': [], 'detail': ex.reason, 'read_at': _now()}
    except e.Problem as ex:
        return {'status': 'error', 'rows': [], 'detail': str(ex)[:200], 'read_at': _now()}
    actions = []
    for row in rows[:100]:
        a = row.get('conversionAction', {})
        settings = a.get('googleAnalytics4Settings') or {}
        actions.append({'resourceName': str(a.get('resourceName', ''))[:200],
                        'name': str(a.get('name', ''))[:120],
                        'category': str(a.get('category', '')),
                        'origin': str(a.get('origin', '')),
                        'type': str(a.get('type', '')),
                        'ownerCustomer': str(a.get('ownerCustomer', '')),
                        'ga4_property_id': str(settings.get('propertyId', '')),
                        'ga4_event_name': str(settings.get('eventName', ''))[:80],
                        'status': str(a.get('status', '')),
                        'primaryForGoal': a.get('primaryForGoal') is True})
    return {'status': 'rows' if actions else 'no_rows', 'rows': actions,
            'customer': customer, 'truncated': len(rows) >= 100, 'read_at': _now(),
            'note': 'Acciones de conversión Ads leídas. No acreditan recepción de leads.'}


def _step(key, name, state, detail):
    assert state in ('comprobado', 'pendiente', 'conflicto')
    return {'key': key, 'name': name, 'state': state, 'detail': detail}


def _match_in_snapshot(snapshot, event_name, *, event_tag='generate_lead', expected_destination=None):
    """Trigger and its firing GA4 tag, both inside the SAME version or workspace.

    Delegates to ``effective_check`` so the inventory and the onboarding walkthrough
    apply exactly the same rule: active tag, effective trigger, certain regex and
    (when known) the expected destination.
    """
    check = effective_check(snapshot, signal_event=event_name, event_name=event_tag,
                            expected_destination=expected_destination)
    if check['state'] != 'comprobado':
        return None
    return {'trigger': check['trigger'], 'tags': [check['tag']], 'check': check}


def _snapshot_destination(snapshot):
    """Only one active base tag can establish an unambiguous container destination."""
    bases = [t for t in snapshot.get('tags', [])
             if t.get('type') in ('googtag', 'gaawc') and t.get('paused') is not True]
    if len(bases) != 1:
        return None, 'destino ambiguo: varias etiquetas base activas' if bases else None
    return _tag_destination(bases[0], snapshot)


def _ads_ga4_identity(action, property_id, customer):
    resource = str(action.get('resourceName') or '')
    owner = str(action.get('ownerCustomer') or '').removeprefix('customers/')
    return (bool(property_id and customer)
            and resource.startswith('customers/' + customer + '/conversionActions/')
            and (not owner or owner == customer)
            and action.get('type') in ('GOOGLE_ANALYTICS_4_CUSTOM', 'GOOGLE_ANALYTICS_4_PURCHASE')
            and str(action.get('ga4_property_id') or '') == property_id)


def _diagnostic_event(ga4, ads, configured_event):
    if configured_event and _EVENT_NAME.fullmatch(configured_event):
        return configured_event, 'perfil CRO'
    candidates = [a['ga4_event_name'] for a in ads.get('rows', [])
                  if a.get('status') == 'ENABLED' and a.get('primaryForGoal') is True
                  and a.get('category') == 'SUBMIT_LEAD_FORM'
                  and _ads_ga4_identity(a, ga4['property'], ads.get('customer'))
                  and _EVENT_NAME.fullmatch(a.get('ga4_event_name') or '')]
    if len(candidates) == 1 and not ads.get('truncated'):
        return candidates[0], 'acción primaria de formulario en Ads'
    return 'generate_lead', 'evento de referencia'


def diagnostic_chain(gtm, ga4, ads, *, event_name='lead_form_success', destination_event='generate_lead'):
    """Chain signal -> trigger -> tag -> destination -> observed -> key -> Ads.

    Each step is comprobado / pendiente / conflicto with a reason. Crossing is done
    inside a single version or workspace: a paused tag or an unpublished workspace
    draft does not accredit publication, a referenced variable does not prove the GA4
    destination, and an arbitrary primary action does not prove attribution of the
    observed event. The inventory alone never certifies the full path.
    """
    published = gtm.get('published') or {}
    workspaces = (gtm.get('workspaces') or {}).get('rows', []) or []
    have_published = bool(published) and published.get('state') == 'published'
    expected_destination = (ga4.get('stream') or {}).get('measurement_id') or None
    pub_match = (_match_in_snapshot(published, event_name, event_tag=destination_event,
                                    expected_destination=expected_destination)
                 if have_published else None)
    ws_matches = [(ws.get('name') or ws.get('workspace_id') or '?',
                   _match_in_snapshot(ws, event_name, event_tag=destination_event,
                                      expected_destination=expected_destination))
                  for ws in workspaces if ws.get('state') == 'workspace']
    pub_check = (effective_check(published, signal_event=event_name, event_name=destination_event,
                                 expected_destination=expected_destination) if have_published else None)
    ws_match = next(((name, m) for name, m in ws_matches if m), None)
    ws_trigger_hit = next((ws.get('name') or ws.get('workspace_id') or '?'
                           for ws in workspaces if ws.get('state') == 'workspace'
                           and any(t.get('type') == 'customEvent' and covers_event_certain(t, event_name) is True
                                   for t in ws.get('triggers', []))), None)
    observed = ga4.get('observed') or {}
    observed_rows = {r['event']: r for r in observed.get('rows', [])}
    key_names = {r['eventName'] for r in (ga4.get('key_events') or {}).get('rows', [])}
    ads_rows = (ads or {}).get('rows', []) or []

    chain = []
    chain.append(_step('web_signal', 'Señal web (capa de datos)', 'pendiente',
                       'La capa de datos de la web no es observable desde la API; requiere comprobación manual en la página.'))
    published_triggers = [t for t in published.get('triggers', []) if have_published
                          and t.get('type') == 'customEvent' and covers_event_certain(t, event_name) is True]
    if len(published_triggers) == 1:
        chain.append(_step('trigger', 'Activador GTM', 'comprobado',
                           'Activador de evento personalizado "' + event_name + '" en la versión publicada.'))
    elif published_triggers:
        chain.append(_step('trigger', 'Activador GTM', 'pendiente',
                           'Varios activadores publicados cubren ' + event_name + '.'))
    elif ws_match:
        chain.append(_step('trigger', 'Activador GTM', 'pendiente',
                           'El activador "' + event_name + '" solo aparece en el workspace "' + ws_match[0] +
                           '" sin publicar; no acredita publicación.'))
    elif ws_trigger_hit:
        chain.append(_step('trigger', 'Activador GTM', 'pendiente',
                           'El activador "' + event_name + '" solo aparece en el workspace "' + ws_trigger_hit +
                           '" sin publicar; no acredita publicación.'))
    elif pub_check and pub_check['state'] == 'pendiente' and 'expresión regular' in pub_check['reason']:
        chain.append(_step('trigger', 'Activador GTM', 'pendiente', pub_check['reason']))
    else:
        chain.append(_step('trigger', 'Activador GTM', 'pendiente',
                           (pub_check or {}).get('reason') or
                           'No se encontró un activador de evento personalizado con coincidencia exacta ' + event_name + '.'))
    if pub_match and pub_match['tags']:
        chain.append(_step('tag', 'Etiqueta GTM', 'comprobado',
                           'Etiqueta GA4 de evento disparada por el activador en la versión publicada: ' + pub_match['tags'][0].get('name', '')))
    elif ws_match and ws_match[1] and ws_match[1]['tags'] and not (pub_check or {}).get('tag'):
        chain.append(_step('tag', 'Etiqueta GTM', 'pendiente',
                           'La etiqueta GA4 solo está en el workspace "' + ws_match[0] +
                           '" sin publicar (no cuenta una etiqueta pausada ni un borrador de otro workspace).'))
    else:
        chain.append(_step('tag', 'Etiqueta GTM', 'pendiente',
                           (pub_check or {}).get('reason') if pub_check and pub_check['state'] != 'comprobado'
                           else 'Ninguna etiqueta de evento GA4 activa dispara por ese activador dentro de la misma versión o workspace.'))
    dest_id = dest_src = None
    if have_published:
        # Prefer the proven event tag's explicit destination over a container-wide
        # base; otherwise require exactly one active base tag.
        checked = pub_check or {}
        if checked.get('destination'):
            dest_id, dest_src = checked['destination'], checked.get('destination_source')
        elif not checked.get('tag'):
            dest_id, dest_src = _snapshot_destination(published)
    elif ws_match and ws_match[1] and ws_match[1]['tags']:
        snap = next((ws for ws in workspaces if (ws.get('name') or ws.get('workspace_id')) == ws_match[0]), {})
        dest_id, dest_src = _snapshot_destination(snap)
    if dest_id and not expected_destination:
        chain.append(_step('destination', 'Destino GA4', 'pendiente',
                           'No se pudo contrastar el Measurement ID con el flujo web del cliente.'))
    elif dest_id and expected_destination and dest_id != expected_destination:
        chain.append(_step('destination', 'Destino GA4', 'conflicto',
                           'La etiqueta envía a ' + dest_id + ' (' + str(dest_src) + ') y el flujo web del cliente es '
                           + expected_destination + '.'))
    elif dest_id:
        chain.append(_step('destination', 'Destino GA4', 'comprobado',
                           'Measurement ID ' + dest_id + ' reutilizado desde ' + str(dest_src) + '.'))
    else:
        chain.append(_step('destination', 'Destino GA4', 'pendiente',
                           'No se pudo confirmar el destino de medición (Measurement ID G-…); '
                           'una variable referenciada no demuestra el destino.'))
    if observed.get('status') == 'error':
        chain.append(_step('observed', 'Evento observado en GA4', 'pendiente', 'Fallo de consulta GA4: ' + str(observed.get('detail', ''))[:120]))
    elif observed.get('status') == 'no_rows':
        chain.append(_step('observed', 'Evento observado en GA4', 'pendiente', 'Sin filas de eventos en el periodo; no equivale a cero.'))
    elif destination_event in observed_rows and observed_rows[destination_event]['eventCount'] > 0:
        chain.append(_step('observed', 'Evento observado en GA4', 'comprobado',
                           destination_event + ': ' + str(observed_rows[destination_event]['eventCount']) + ' eventos en el periodo.'))
    elif observed.get('possibly_truncated'):
        chain.append(_step('observed', 'Evento observado en GA4', 'pendiente',
                           'La lista de eventos es parcial; no se puede afirmar la ausencia de ' + destination_event + '.'))
    else:
        chain.append(_step('observed', 'Evento observado en GA4', 'conflicto',
                           'No se observó el evento ' + destination_event + ' en el periodo leído.'))
    chain.append(_step('key_event', 'Evento clave GA4', 'comprobado' if destination_event in key_names else 'pendiente',
                       (destination_event + ' registrado como evento clave.') if destination_event in key_names
                       else destination_event + ' no figura entre los eventos clave registrados.'))
    property_id = str(ga4.get('property') or '')
    customer = str((ads or {}).get('customer') or '')
    primaries = [a for a in ads_rows if a.get('status') == 'ENABLED' and a.get('primaryForGoal') is True]
    corresponding = [a for a in primaries if _ads_ga4_identity(a, property_id, customer)
                     and a.get('ga4_event_name') == destination_event]
    if len(corresponding) == 1 and not (ads or {}).get('truncated'):
        chain.append(_step('ads_action', 'Acción de conversión Ads', 'comprobado',
                           'Acción GA4 ' + destination_event + ' principal y habilitada de la propiedad y cuenta verificadas; no acredita atribución.'))
    elif len(corresponding) > 1 or (ads or {}).get('truncated'):
        chain.append(_step('ads_action', 'Acción de conversión Ads', 'pendiente',
                           'Inventario Ads incompleto o varias acciones coincidentes; no se puede acreditar una acción única.'))
    elif primaries and property_id and customer:
        chain.append(_step('ads_action', 'Acción de conversión Ads', 'conflicto',
                           'Las acciones principales leídas no acreditan el evento GA4 ' + destination_event
                           + ' de esta propiedad y cuenta; no demuestra atribución.'))
    else:
        chain.append(_step('ads_action', 'Acción de conversión Ads', 'pendiente',
                           'Sin acción GA4 principal habilitada con identidad de cuenta, propiedad y evento verificables.'))
    return {'event_name': event_name, 'destination_event': destination_event, 'steps': chain,
            'note': 'La cadena no certifica por sí sola la recepción de un lead; cada paso se comprueba dentro de una misma versión o workspace.'}


def _local_drafts(drafts):
    rows = []
    for item in drafts or []:
        if not isinstance(item, dict):
            continue
        rows.append({'id': str(item.get('id', '')), 'kind': str(item.get('kind', '')),
                     'value': str(item.get('value', '')), 'status': str(item.get('status', '')),
                     'created': str(item.get('created', ''))})
    return rows


def inventory(c, days=30, *, drafts=None, configured_event=None):
    """Compose the read-only inventory. Never writes; never needs the AI provider."""
    gtm = {'account': str(c.get('gtm_account', '')), 'container': str(c.get('gtm_container', '')),
           'published': None, 'workspaces': None, 'errors': {}}
    if c.get('gtm_account') and c.get('gtm_container'):
        try:
            gtm['published'] = gtm_published(c)
        except e.Problem as ex:
            gtm['errors']['published'] = str(ex)[:200]
        try:
            gtm['workspaces'] = gtm_workspaces(c)
        except e.Problem as ex:
            gtm['errors']['workspaces'] = str(ex)[:200]
    else:
        gtm['errors']['config'] = 'Configura GTM Account ID y Container ID numérico.'
    ga4 = {'property': str(c.get('ga4_property', '')), 'observed': ga4_observed(c, days) if c.get('ga4_property') else {'status': 'error', 'rows': [], 'detail': 'Configura GA4 Property ID.', 'read_at': _now()},
           'key_events': ga4_key_events(c) if c.get('ga4_property') else {'status': 'error', 'rows': [], 'detail': 'Configura GA4 Property ID.', 'read_at': _now()}}
    # The property's own web stream is what the container destination must match.
    ga4['stream'] = _web_stream(c) if c.get('ga4_property') else {'status': 'error', 'measurement_id': '', 'detail': 'Configura GA4 Property ID.'}
    ads = ads_conversion_actions(c)
    event, source = _diagnostic_event(ga4, ads, configured_event)
    chain = {**diagnostic_chain(gtm, ga4, ads, destination_event=event), 'destination_event_source': source}
    drafts_rows = _local_drafts(drafts)
    return {'generated_at': _now(), 'period_days': days,
            'gtm': gtm, 'ga4': ga4, 'ads': ads, 'diagnostic_chain': chain,
            'local_drafts': drafts_rows,
            'states': {'published': 'Versión publicada', 'workspace': 'Workspace sin publicar', 'local_draft': 'Borrador local'},
            'note': ('Inventario de solo lectura. Distingue publicado, workspace y borrador local; '
                     'no vuelca código personalizado, parámetros ni datos personales, y no certifica el recorrido completo.')}
