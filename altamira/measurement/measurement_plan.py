"""Client-scoped measurement plans. Inventory, desired signals and evidence are
separate: a configured tag or key event does not certify a commercial lead.
No provider call, remote mutation or implicit publication is performed here.
"""
import json
import re
import uuid
from contextlib import closing
from datetime import datetime, timezone
from html.parser import HTMLParser
from urllib.parse import quote, urljoin, urlsplit

from altamira.core import engine as e
from altamira.ads import optimization as o
from altamira.measurement import measurement as m
from altamira.measurement import measurement_inventory as mi
from altamira.measurement import measurement_ads_conversions as ma
from altamira.measurement import measurement_workspace as mw
from altamira.seo.browser_audit import public_fetch

# No arbitrary event names, payload fields, JS, patient data or custom HTML.
CATALOG = {
    'generate_lead': ('lead_form_success', 'Formulario aceptado por el servidor', 'MACRO', 'Una emisión por envío confirmado; nunca por clic, error o validación local.'),
    'appointment_booked': ('booking_confirmed', 'Reserva confirmada', 'MACRO', 'Una emisión por reserva confirmada; nunca por abrir el calendario.'),
    'click_whatsapp': ('click_whatsapp', 'Intención de contacto por WhatsApp', 'MICRO', 'Una emisión por interacción; no acredita conversación ni lead.'),
    'click_phone': ('click_phone', 'Intención de llamada', 'MICRO', 'Una emisión por interacción; no acredita llamada atendida.'),
    'view_contact': ('view_contact', 'Vista de contacto', 'ANALYTIC', 'Una emisión por navegación válida, también en SPA.'),
    'click_cta': ('click_cta', 'Interacción con CTA', 'MICRO', 'Una emisión por interacción; no equivale a envío.'),
}
ALTERNATIVES = {
    'generate_lead': ('form_submit', 'form_submit_success', 'contact_form_success', 'lead_confirmed', 'form_success', 'contact_success'),
    'appointment_booked': ('booking_confirmed',),
    'click_phone': ('click_to_call', 'click_call'),
}
GSC = 'https://searchconsole.googleapis.com/webmasters/v3/'


def now():
    return datetime.now(timezone.utc).isoformat()


def scope(c):
    return {'client': c['id'], 'domain': m.host(c.get('domain')),
            'customer': e.env(c['id'].upper() + '_ADS_CUSTOMER_ID').replace('-', ''),
            **{k: str(c.get(k) or '') for k in ('ga4_property', 'gtm_account', 'gtm_container',
               'gtm_test_workspace', 'gtm_test_destination', 'gsc_site')}}


def catalog():
    return [{'event': k, 'signal': v[0], 'objective': v[1], 'classification': v[2], 'success': v[3]} for k,v in CATALOG.items()]


def selected_events(values):
    if not isinstance(values, list) or not values or len(values) > len(CATALOG):
        raise e.Problem('Selecciona uno o varios eventos del catálogo de medición.')
    if any(not isinstance(x, str) or x not in CATALOG for x in values) or len(set(values)) != len(values):
        raise e.Problem('Evento no permitido o duplicado.')
    return [k for k in CATALOG if k in values]


def _read(fn, *args):
    try:
        return {'state': 'READ', 'data': fn(*args)}
    except (e.Problem, OSError, ValueError, TypeError, KeyError):
        # Do not expose a server's raw error/response, possibly containing private data.
        return {'state': 'UNAVAILABLE', 'data': None}


def web_stream(c):
    """Require one unambiguous own web stream and complete inventory."""
    result = m.data_streams(c)
    if result.get('truncated'):
        raise e.Problem('Inventario de flujos GA4 incompleto.')
    matches = [r for r in result['rows'] if r.get('type') == 'WEB_DATA_STREAM'
               and m.host(r.get('default_uri')) == m.host(c['domain'])]
    if len(matches) != 1:
        return {'state': 'MISSING' if not matches else 'AMBIGUOUS', 'stream': None, 'measurement_id': None}
    row = matches[0]
    if not re.fullmatch(r'G-[A-Z0-9]{4,20}', row.get('measurement_id', '')) or not re.fullmatch(
            r'properties/' + re.escape(str(c.get('ga4_property'))) + r'/dataStreams/[0-9]+', row.get('stream', '')):
        return {'state': 'UNVERIFIED', 'stream': None, 'measurement_id': None}
    return {'state': 'MATCHED', 'stream': row['stream'], 'measurement_id': row['measurement_id']}


def gsc_discovery(c):
    """Only properties belonging to the configured site. No native link assumed."""
    host = m.host(c['domain'])
    allowed = {'sc-domain:' + host, 'https://' + host + '/', 'https://www.' + host + '/'}
    raw = m.get(GSC + 'sites')
    if not isinstance(raw, dict):
        raise e.Problem('Inventario Search Console no verificable.')
    properties = [{'site': r['siteUrl'], 'permission': str(r.get('permissionLevel', ''))}
                  for r in raw.get('siteEntry', []) if isinstance(r, dict) and r.get('siteUrl') in allowed]
    configured = str(c.get('gsc_site') or '')
    exact = [r for r in properties if r['site'] == configured]
    result = {'properties': properties, 'configured': configured if configured in allowed else None,
              'state': 'MATCHED' if len(exact) == 1 and exact[0]['permission'] in ('siteOwner','siteFullUser','siteRestrictedUser')
                       else 'REVIEW_REQUIRED',
              'can_link_as_owner': len(exact) == 1 and exact[0]['permission'] == 'siteOwner',
              'native_link': 'UNKNOWN_MANUAL_CHECK',
              'manual': 'GA4 > Administrar > Vinculaciones con otros productos > Search Console. Selecciona la propiedad y el flujo web correctos. Requiere editor GA4 y propietario verificado GSC.',
              'sitemaps': None}
    if result['state'] == 'MATCHED':
        def sitemaps():
            out = m.get(GSC + 'sites/' + quote(configured, safe='') + '/sitemaps')
            rows = []
            for item in out.get('sitemap', []):
                try:
                    url = o.landing(c, item.get('path'))
                    if configured.startswith('https://') and not url.startswith(configured):
                        continue
                except (e.Problem, ValueError, TypeError):
                    continue
                rows.append({'url': url, 'pending': item.get('isPending'), 'errors': item.get('errors'),
                             'warnings': item.get('warnings'), 'last_downloaded': item.get('lastDownloaded')})
            return rows[:50]
        result['sitemaps'] = _read(sitemaps)
    return result


class _Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.forms = self.phone = self.whatsapp = self.buttons = 0

    def handle_starttag(self, tag, attrs):
        if tag == 'form':
            self.forms += 1
        if tag == 'button':
            self.buttons += 1
        if tag == 'a':
            href = dict(attrs).get('href') or ''
            if href.startswith('tel:'):
                self.phone += 1
            if href.startswith('https://'):
                try:
                    if urlsplit(href).hostname in ('wa.me', 'api.whatsapp.com', 'web.whatsapp.com'):
                        self.whatsapp += 1
                except ValueError:
                    pass


def web_page(c, url):
    """Bounded same-client public HTML; never return source, form fields or URLs of contacts."""
    host = m.host(c['domain'])
    url = o.landing(c, url)
    seen = set()
    for _ in range(6):
        o.landing(c, url)
        if url in seen:
            raise e.Problem('Redirección circular.')
        seen.add(url)
        status, headers, raw = public_fetch(url, {host, 'www.' + host})
        if status in (301, 302, 303, 307, 308) and headers.get('location'):
            url = urljoin(url, headers['location'])
            continue
        if status != 200:
            return {'state': 'HTTP_ERROR', 'url': url, 'status': status}
        html = raw.decode('utf-8', 'replace')
        parser = _Page()
        parser.feed(html)
        return {'state': 'STATIC_ONLY', 'url': url, 'status': status,
                'gtm_ids': sorted(set(re.findall(r'\bGTM-[A-Z0-9]{4,20}\b', html)))[:10],
                'ga4_ids': sorted(set(re.findall(r'\bG-[A-Z0-9]{4,20}\b', html)))[:10],
                'direct_gtag_hint': 'googletagmanager.com/gtag/js' in html,
                'data_layer_hint': 'dataLayer' in html,
                'nextjs_hint': '/_next/' in html,
                'consent_hints': {k: k in html for k in ('analytics_storage','ad_storage','ad_user_data','ad_personalization')},
                'signals': [v[0] for v in CATALOG.values() if v[0] in html],
                'forms': parser.forms, 'phone_links': parser.phone, 'whatsapp_links': parser.whatsapp,
                'buttons': parser.buttons, 'runtime': 'NOT_TESTED'}
    raise e.Problem('Demasiadas redirecciones.')


def discover(c, days=30):
    if type(days) is not int or not 1 <= days <= 90:
        raise e.Problem('Periodo de medición inválido.')
    own = scope(c)
    inv = _read(mi.inventory, c, days)['data'] or {}
    stream = _read(web_stream, c) if own['ga4_property'] else {'state': 'NOT_CONFIGURED', 'data': None}
    # Independent requests: a missing Ads account must not prevent GA4/GSC onboarding.
    links = _read(m.ads_link, c) if own['ga4_property'] and own['customer'] else {'state': 'NOT_CONFIGURED', 'data': None}
    ads = _read(ma.conversion_actions, c) if own['customer'] else {'state': 'NOT_CONFIGURED', 'data': None}
    tagging = _read(m.auto_tagging, c) if own['customer'] else {'state': 'NOT_CONFIGURED', 'data': None}
    gsc = _read(gsc_discovery, c)
    urls = list(dict.fromkeys(['https://' + c['domain'] + '/', *c.get('landing_urls', [])]))[:4]
    pages = [_read(web_page, c, url) for url in urls]
    return {'scope': own, 'read_at': now(), 'days': days, 'inventory': inv,
            'ga4_stream': stream, 'ads_link': links, 'ads_conversions': ads, 'auto_tagging': tagging,
            'gsc': gsc, 'web': pages, 'consent_runtime': 'NOT_TESTED',
            'note': 'Lectura y HTML estático. No demuestra consentimiento, disparo, deduplicación, recepción individual ni atribución.'}


def build(c, values, evidence):
    keys = selected_events(values)
    if evidence.get('scope') != scope(c):
        raise e.Problem('La evidencia pertenece a otra configuración del cliente.')
    inventory = evidence.get('inventory') or {}
    ga4 = inventory.get('ga4') or {}
    observed = ga4.get('observed') or {}
    registered = ga4.get('key_events') or {}
    stream = (evidence.get('ga4_stream') or {}).get('data') or {}
    published = (inventory.get('gtm') or {}).get('published') or {}
    tags = published.get('tags') or []
    counts = {r.get('event'): r.get('eventCount') for r in observed.get('rows', [])}
    marked = {r.get('eventName') for r in registered.get('rows', [])}
    event_names = {t.get('event_name') for t in tags}
    names = set(counts) | marked | event_names
    rows = []
    for key in keys:
        signal, objective, kind, success = CATALOG[key]
        destination = stream.get('measurement_id') if stream.get('state') == 'MATCHED' else None
        check = mi.effective_check(published, signal_event=signal, event_name=key, expected_destination=destination)
        # effective_check may mark a tag with an unresolved destination as comprobado.
        wired = bool(destination and check.get('state') == 'comprobado' and check.get('destination') == destination)
        alternatives = sorted(names.intersection(ALTERNATIVES.get(key, ())))
        status = 'CONFIGURED_STATIC' if wired else 'REVIEW_EXISTING' if key in names or alternatives else 'PROPOSED'
        rows.append({'id': key, 'objective': objective, 'signal': signal, 'ga4_event': key,
                     'classification': kind, 'condition': success, 'parameters': [],
                     'variables': [], 'tag': 'AME - GA4 - ' + key, 'trigger': 'AME - Event - ' + signal,
                     'destination': destination, 'consent': 'analytics_storage; revisar CMP y etiquetas efectivas',
                     'deduplication': success, 'ads_candidate': kind == 'MACRO',
                     'ads_binding': 'NOT_CERTIFIED', 'status': status,
                     'observed_count': counts.get(key), 'key_event': True if key in marked else None,
                     'existing_alternatives': alternatives, 'runtime': 'NOT_TESTED',
                     'tests': ['Aceptación y rechazo de consentimiento', 'Una interacción válida, una emisión',
                               'Repetición/navegación SPA', 'Fallo o cancelación sin macroconversión',
                               'Comprobar payload sin datos personales y recepción en destino']})
    return {'scope': scope(c), 'events': rows, 'evidence_at': evidence.get('read_at'),
            'status': 'MEASUREMENT_PLAN', 'gsc': evidence.get('gsc'),
            'note': 'Diseño local. La señal dataLayer debe implementarse y probarse en la web. No crea etiquetas, eventos clave ni conversiones.'}


def _ensure(d):
    d.execute("""CREATE TABLE IF NOT EXISTS measurement_plans(
       id TEXT PRIMARY KEY, client TEXT NOT NULL, scope_sha TEXT NOT NULL, fingerprint TEXT NOT NULL,
       created TEXT NOT NULL, plan TEXT NOT NULL, evidence TEXT NOT NULL,
       UNIQUE(client,scope_sha,fingerprint))""")


def save(db, c, values, evidence):
    plan = build(c, values, evidence)
    scope_sha = mw.digest(scope(c))
    # Stable identity of the desired contract; snapshots with changed observations remain separate.
    basis = {k:v for k,v in plan.items() if k != 'evidence_at'}
    fingerprint = mw.digest(basis)
    with closing(db()) as d, d:
        _ensure(d)
        ident = uuid.uuid4().hex
        d.execute('INSERT OR IGNORE INTO measurement_plans VALUES(?,?,?,?,?,?,?)',
                  (ident, c['id'], scope_sha, fingerprint, now(),
                   json.dumps(plan, ensure_ascii=False), json.dumps(evidence, ensure_ascii=False)))
        row = d.execute('SELECT id FROM measurement_plans WHERE client=? AND scope_sha=? AND fingerprint=?',
                        (c['id'], scope_sha, fingerprint)).fetchone()
        ident = row[0]
    return get(db, c, ident)


def get(db, c, ident):
    with closing(db()) as d, d:
        _ensure(d)
        row = d.execute('SELECT * FROM measurement_plans WHERE id=? AND client=? AND scope_sha=?',
                        (ident, c['id'], mw.digest(scope(c)))).fetchone()
    if not row:
        raise e.Problem('Plan de medición no encontrado para esta configuración.')
    return {'id': row['id'], 'fingerprint': row['fingerprint'], 'created': row['created'],
            'plan': json.loads(row['plan']), 'evidence': json.loads(row['evidence'])}


def list_plans(db, c):
    with closing(db()) as d, d:
        _ensure(d)
        rows = d.execute('SELECT id, fingerprint, created, plan FROM measurement_plans WHERE client=? AND scope_sha=? ORDER BY created DESC LIMIT 50',
                         (c['id'], mw.digest(scope(c)))).fetchall()
    return [{'id': r['id'], 'fingerprint': r['fingerprint'], 'created': r['created'],
             'events': [x['id'] for x in json.loads(r['plan'])['events']]} for r in rows]


def event_spec(db, c, ident, event):
    """Bridge to the existing supervised GTM editor. No write and no authorization."""
    record = get(db, c, ident)
    row = next((r for r in record['plan']['events'] if r['id'] == event), None)
    if not row or row['status'] != 'PROPOSED':
        raise e.Problem('Revisa primero el evento existente o selecciona uno pendiente del plan.')
    return {'kind': 'ga4_event_from_success', 'workspace_id': str(c.get('gtm_test_workspace') or ''),
            'tag_name': row['tag'], 'trigger_name': row['trigger'], 'signal_event': row['signal'],
            'ga4_event_name': row['ga4_event']}
