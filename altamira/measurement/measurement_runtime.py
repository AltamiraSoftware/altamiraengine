"""Offline Playwright evidence from a trusted local static web export.

All HTTP traffic is fulfilled from a frozen bundle or a mock response, or
intercepted/aborted. No real form submission, Google collection or Ads click.
The browser's GA4 wire format is a bounded heuristic, not a Google API contract.
"""
import argparse
import hashlib
import json
import mimetypes
import os
import re
from pathlib import Path
from urllib.parse import parse_qsl, unquote, urlsplit

from altamira.core import engine as e
from altamira.measurement import measurement_plan as mp

ORIGIN = 'https://altamira-pilot.invalid'
HOST = 'altamira-pilot.invalid'
GA4_HOSTS = {'www.google-analytics.com', 'google-analytics.com', 'region1.google-analytics.com'}
SCENARIOS = ('accept', 'reject', 'withdraw', 'server_error', 'double_submit', 'invalid')
CANARIES = {
    'name': 'Altamira-QA-Canary-Name', 'email': 'altamira-qa-canary@example.invalid',
    'phone': '600000991', 'message': 'Altamira-QA-Canary-Message',
}
FIELDS = ('analytics_storage', 'ad_storage', 'ad_user_data', 'ad_personalization')
PROFILE_KEYS = {'entry', 'accept', 'reject', 'withdraw', 'submit', 'success', 'error',
                'fields', 'mock_path', 'success_json', 'error_json', 'settle_ms'}
EXTENSIONS = {'.html', '.htm', '.js', '.mjs', '.css', '.json', '.txt', '.svg', '.png',
              '.jpg', '.jpeg', '.gif', '.webp', '.avif', '.ico', '.woff', '.woff2', '.ttf'}
SAFE_KEY = re.compile(r'^(?:ep\.|epn\.)?(?:email|e_mail|phone|telephone|mobile|first_name|last_name|full_name|name|address|patient|symptoms?|diagnosis|health|message|user_data|user_id)(?:$|[_.])', re.I)


def _problem(message):
    raise e.Problem(message)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     separators=(',', ':')).encode()).hexdigest()


def clean_path(value):
    if not isinstance(value, str) or not value.startswith('/') or len(value) > 1024:
        _problem('Ruta local inválida.')
    p = urlsplit(value)
    decoded = unquote(p.path)
    if p.scheme or p.netloc or p.query or p.fragment or decoded.startswith('//') or '\\' in decoded or ':' in decoded or any(
            x.startswith('.') or '\x00' in x for x in decoded.split('/') if x):
        _problem('Ruta local inválida.')
    return decoded


class Bundle:
    """Immutable bounded snapshot; no symlinks, hidden directories or arbitrary reads."""
    def __init__(self, root):
        root = Path(root)
        if not root.is_dir() or root.is_symlink():
            _problem('Selecciona el directorio de una exportación web local de confianza.')
        self.assets = {}
        total = 0
        for directory, dirs, names in os.walk(root, followlinks=False):
            dirs[:] = sorted(x for x in dirs if not x.startswith('.'))
            if any((Path(directory) / x).is_symlink() for x in dirs):
                _problem('La exportación contiene enlaces simbólicos.')
            for name in sorted(names):
                path = Path(directory) / name
                if name.startswith('.') or path.suffix.lower() not in EXTENSIONS:
                    continue
                if path.is_symlink() or not path.is_file():
                    _problem('La exportación contiene un activo no regular.')
                if len(self.assets) >= 1500 or path.stat().st_size > 8_000_000:
                    _problem('Exportación demasiado grande para el piloto.')
                raw = path.read_bytes()
                total += len(raw)
                if total > 50_000_000 or len(raw) > 8_000_000:
                    _problem('Exportación demasiado grande para el piloto.')
                relative = '/' + path.relative_to(root).as_posix()
                clean_path(relative)
                self.assets[relative] = raw
        if not any(x.endswith(('.html', '.htm')) for x in self.assets):
            _problem('La exportación no contiene HTML.')
        self.fingerprint = digest({p: hashlib.sha256(v).hexdigest() for p, v in self.assets.items()})

    def get(self, path):
        path = clean_path(path)
        # Exact asset, static folder index, or extensionless export.
        candidates = [path, path.rstrip('/') + '/index.html', path.rstrip('/') + '.html']
        match = next((p for p in candidates if p in self.assets), None)
        return (self.assets[match], mimetypes.guess_type(match)[0] or 'application/octet-stream') if match else None


def profile(value):
    if not isinstance(value, dict) or set(value) != PROFILE_KEYS:
        _problem('Perfil incorrecto: usa las claves cerradas del ejemplo.')
    out = dict(value)
    for k in ('entry', 'mock_path'):
        out[k] = clean_path(value[k])
    if out['entry'] == out['mock_path']:
        _problem('La ruta de negocio simulado debe ser independiente.')
    for k in ('accept', 'reject', 'withdraw', 'submit', 'success', 'error'):
        if not isinstance(value[k], str) or not value[k].strip() or len(value[k]) > 200:
            _problem('Selector de prueba inválido.')
    fields = value['fields']
    if not isinstance(fields, dict) or not fields or set(fields) - CANARIES.keys() or any(
            not isinstance(v, str) or not v.strip() or len(v) > 200 for v in fields.values()) or len(set(fields.values())) != len(fields):
        _problem('Campos sintéticos inválidos.')
    for k in ('success_json', 'error_json'):
        if not isinstance(value[k], dict) or len(json.dumps(value[k])) > 4096:
            _problem('Respuesta simulada inválida.')
    if type(value['settle_ms']) is not int or not 200 <= value['settle_ms'] <= 3000:
        _problem('Ventana de observación: 200–3000 ms.')
    return out


def privacy_hit(value):
    if not isinstance(value, str):
        return False
    for _ in range(3):
        if any(x.lower() in value.lower() for x in CANARIES.values()):
            return True
        value = unquote(value)
    return False


def inspect_ga4(url, body, event, destination):
    """Recognize only bounded URL-encoded g/collect requests; never save raw fields."""
    parts = urlsplit(url)
    if parts.scheme != 'https' or parts.hostname not in GA4_HOSTS or parts.path != '/g/collect' or parts.port not in (None, 443):
        return None
    outcome = {'correct': 0, 'wrong': 0, 'other': 0, 'unknown': 0, 'privacy': 0}
    body = body or ''
    if len(parts.query) + len(body) > 65536 or '\x00' in body:
        outcome['unknown'] = 1
        return outcome
    outcome['privacy'] = int(privacy_hit(parts.query) or privacy_hit(body))
    try:
        common = parse_qsl(parts.query, keep_blank_values=True, max_num_fields=300)
        lines = body.splitlines() if body else ['']
        if len(lines) > 30:
            raise ValueError()
        for line in lines:
            pairs = common + parse_qsl(line, keep_blank_values=True, max_num_fields=300)
            if any(SAFE_KEY.search(k) or privacy_hit(v) for k, v in pairs):
                outcome['privacy'] = 1
            names = [v for k, v in pairs if k == 'en']
            targets = [v for k, v in pairs if k == 'tid']
            if len(names) != 1 or len(targets) != 1 or not re.fullmatch(r'G-[A-Z0-9]{4,20}', targets[0]):
                outcome['unknown'] += 1
            elif names[0] == event:
                outcome['correct' if targets[0] == destination else 'wrong'] += 1
            else:
                outcome['other'] += 1
                if targets[0] != destination:
                    outcome['wrong'] += 1
    except (ValueError, TypeError):
        outcome['unknown'] += 1
    return outcome


def init_script(signal):
    # Capture sanitized counters only. A trusted bundle may still override
    # instrumentation; this is QA, not tamper-proof independent attestation.
    return """(() => {
      const expected = %s, canaries = %s, keys = %s;
      let state = {signal:0, privacy:0, defaults:0, updates:0, consent:{}, defaultDenied:false, hooked:true};
      const hits = v => {try {let x=JSON.stringify(v).toLowerCase();return canaries.some(c=>x.includes(c.toLowerCase()))}catch{return false}};
      function observe(v) {
        if (hits(v)) state.privacy++;
        if (v && v.event===expected) state.signal++;
        if (v && v[0]==='consent' && ['default','update'].includes(v[1])) {
          const values=v[2]||{};
          if(v[1]==='default'){
            state.defaults++;
            if(keys.every(k=>values[k]==='denied'))state.defaultDenied=true;
          }else state.updates++;
          for (const k of keys) if (['denied','granted'].includes(values[k])) state.consent[k]=values[k];
        }
      }
      const wrap = a => {
        if (!Array.isArray(a)) {state.hooked=false; return a}
        a.forEach(observe);
        const original=a.push;
        a.push=function(...values){values.forEach(observe);return original.apply(this,values)};
        return a;
      };
      let layer = wrap(window.dataLayer||[]);
      try{Object.defineProperty(window,'dataLayer',{configurable:true,get:()=>layer,set:v=>{if(v!==layer)layer=wrap(v)}})}catch{state.hooked=false}
      Object.defineProperty(window,'__altamiraQA',{configurable:false,value:()=>({...state,consent:{...state.consent}})});
    })();""" % (json.dumps(signal), json.dumps(list(CANARIES.values())), json.dumps(FIELDS))


def verdict(scenario, counts, before, after, *, observed_ui, pre_consent, initial_denied=True, interrupted=False):
    """Conservative Basic Consent Mode contract. Advanced/cookieless unsupported."""
    expected = 1 if scenario in ('accept', 'double_submit') else 0
    mock_expected = 0 if scenario == 'invalid' else 1
    den = scenario in ('reject', 'withdraw')
    findings = []
    if counts['privacy'] or after.get('privacy', 0):
        findings.append('SYNTHETIC_DATA_OR_SENSITIVE_KEY')
    if counts['wrong']:
        findings.append('WRONG_DESTINATION')
    if counts['correct'] > expected or after.get('signal', 0) > expected:
        findings.append('EXCESS_EVENT')
    if counts['mock'] > mock_expected:
        findings.append('DUPLICATE_BUSINESS_REQUEST')
    total_ga4 = counts['correct'] + counts['other'] + counts['wrong'] + counts['unknown']
    if pre_consent or (den and total_ga4 > before):
        findings.append('BASIC_CONSENT_TRAFFIC')
    unresolved = bool(interrupted or counts['unknown'] or counts['blocked'] or not after.get('hooked') or
                      not after.get('defaultDenied') or not initial_denied or not observed_ui)
    if scenario != 'invalid':
        wanted = 'denied' if den else 'granted'
        unresolved |= after.get('consent', {}).get('analytics_storage') != wanted
        if den:
            unresolved |= any(after.get('consent', {}).get(k) != 'denied' for k in FIELDS)
    if counts['correct'] != expected or after.get('signal', 0) != expected or counts['mock'] != mock_expected:
        if not unresolved and expected:
            findings.append('MISSING_EXPECTED_EVENT')
        else:
            unresolved = True
    if findings:
        return 'FAIL', findings
    return ('INCONCLUSIVE', ['MISSING_OR_BLOCKED_OBSERVATION']) if unresolved else ('PASS', [])


def _scenario(browser, bundle, p, event, destination, scenario):
    counts = dict(correct=0, wrong=0, other=0, unknown=0, privacy=0, mock=0, blocked=0)
    context = browser.new_context(service_workers='block', accept_downloads=False)
    if not hasattr(context, 'route_web_socket'):
        context.close()
        _problem('Playwright debe soportar route_web_socket; actualízalo.')
    def blocked_socket(ws):
        counts['blocked'] += 1
        ws.close()
    context.route_web_socket('**/*', blocked_socket)
    context.add_init_script(init_script(mp.CATALOG[event][0]))

    def intercept(route):
        req = route.request
        try:
            url = urlsplit(req.url)
            if url.scheme == 'https' and url.netloc == HOST:
                path = clean_path(url.path)
                if path == p['mock_path'] and req.method == 'POST':
                    counts['mock'] += 1
                    failure = scenario == 'server_error'
                    route.fulfill(status=500 if failure else 200, json=p['error_json'] if failure else p['success_json'])
                    return
                if req.method in ('GET', 'HEAD') and path != p['mock_path']:
                    asset = bundle.get(path)
                    if asset:
                        route.fulfill(status=200, content_type=asset[1], body=asset[0] if req.method == 'GET' else b'')
                        return
                # A missing image is not evidence of broken JS; other missing
                # resources or unexpected network methods prevent a pass.
                if req.resource_type not in ('image', 'font', 'media'):
                    counts['blocked'] += 1
            else:
                raw = req.post_data or ''
                counts['privacy'] += int(any(privacy_hit(v) for v in req.headers.values()))
                result = inspect_ga4(req.url, raw, event, destination)
                if result is not None:
                    for k, v in result.items():
                        counts[k] += v
                    # A local 204 mimics a transport response, not receipt by GA4.
                    route.fulfill(status=204, headers={'access-control-allow-origin':ORIGIN})
                    return
                counts['blocked'] += 1
                counts['privacy'] += int(privacy_hit(req.url) or privacy_hit(raw))
            route.abort()
        except Exception:
            # Never include raw request or exception text in output.
            counts['blocked'] += 1
            try: route.abort()
            except Exception: pass

    context.route('**/*', intercept)
    page = context.new_page()
    page.on('pageerror', lambda *_: counts.__setitem__('blocked',counts['blocked'] + 1))
    page.set_default_timeout(4000)
    page.set_default_navigation_timeout(8000)
    # Any popup or page navigation is still routed by the context.
    before, pre, ui, interrupted, after, initial_denied = 0, 0, False, False, {}, False
    try:
        page.goto(ORIGIN + p['entry'], wait_until='domcontentloaded')
        page.wait_for_timeout(p['settle_ms'])
        total = lambda: counts['correct'] + counts['wrong'] + counts['other'] + counts['unknown']
        pre = total()
        initial = page.evaluate('() => window.__altamiraQA ? window.__altamiraQA() : {}')
        initial_denied = bool(isinstance(initial,dict) and initial.get('hooked') is True and
                              initial.get('defaultDenied') is True and isinstance(initial.get('consent'),dict) and
                              all(initial['consent'].get(k)=='denied' for k in FIELDS))
        page.locator(p['reject'] if scenario == 'reject' else p['accept']).click()
        if scenario == 'withdraw':
            page.wait_for_timeout(p['settle_ms'])
            before = total()
            page.locator(p['withdraw']).click()
        if scenario != 'invalid':
            for field, locator in p['fields'].items():
                page.locator(locator).fill(CANARIES[field])
        if scenario == 'double_submit':
            page.locator(p['submit']).dblclick()
        else:
            page.locator(p['submit']).click()
        if scenario == 'invalid':
            ui = not page.locator(p['success']).is_visible()
        else:
            page.locator(p['error'] if scenario == 'server_error' else p['success']).wait_for(state='visible')
            ui = True
        page.wait_for_timeout(p['settle_ms'])
    except Exception:
        interrupted = True
    finally:
        try:
            after = page.evaluate('() => window.__altamiraQA ? window.__altamiraQA() : {}') or {}
        except Exception:
            interrupted = True
        context.close()
    # Enforce a strict allowlist on browser results; never persist arbitrary page data.
    after = {k: after.get(k) for k in ('signal','privacy','defaults','updates','defaultDenied','hooked','consent')} if isinstance(after, dict) else {}
    for k in ('signal','privacy','defaults','updates'):
        v = after.get(k)
        after[k] = v if type(v) is int and 0 <= v <= 100000 else 0
    for k in ('defaultDenied','hooked'):
        after[k] = after.get(k) is True
    consent = after.get('consent')
    after['consent'] = {k: consent[k] for k in FIELDS if isinstance(consent,dict) and consent.get(k) in ('granted','denied')}
    state, findings = verdict(scenario, counts, before, after, observed_ui=ui, pre_consent=pre, initial_denied=initial_denied, interrupted=interrupted)
    return {'scenario': scenario, 'status': state, 'findings': findings, 'counts': counts,
            'browser': after, 'initial_denied': initial_denied, 'ui_observed': ui, 'interrupted': interrupted}


def run_bundle(root, config, event, destination, *, chromium_path=None):
    if event not in mp.CATALOG or mp.CATALOG[event][2] != 'MACRO':
        _problem('El verificador actual admite formularios y reservas (macroeventos).')
    if not isinstance(destination, str) or not re.fullmatch(r'G-[A-Z0-9]{4,20}', destination):
        _problem('Measurement ID inválido.')
    p, bundle = profile(config), Bundle(root)
    if not bundle.get(p['entry']):
        _problem('La página de entrada no está en la exportación.')
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        _problem('Instala Playwright y Chromium para el piloto local.')
    # Fresh browser; no persistent user session or credentials in browser env.
    browser_env = {k: os.environ[k] for k in ('PATH','HOME','USERPROFILE','SYSTEMROOT','SystemRoot','TEMP','TMP','TMPDIR','LD_LIBRARY_PATH','LANG') if k in os.environ}
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=chromium_path, headless=True, env=browser_env,
                proxy={'server':'http://127.0.0.1:9'}, args=['--host-resolver-rules=MAP * ~NOTFOUND',
                '--disable-background-networking','--force-webrtc-ip-handling-policy=disable_non_proxied_udp'])
            try:
                rows = [_scenario(browser,bundle,p,event,destination,s) for s in SCENARIOS]
            finally:
                browser.close()
    except e.Problem:
        raise
    except Exception:
        _problem('No se pudo ejecutar Chromium aislado. Revisa instalación y perfil.')
    overall = 'FAIL' if any(r['status']=='FAIL' for r in rows) else 'PASS' if all(r['status']=='PASS' for r in rows) else 'INCONCLUSIVE'
    return {'schema':1,'source':'OFFLINE_BROWSER_CAPTURE','status':overall,'event':event,
            'measurement_id':destination,'bundle_sha256':bundle.fingerprint,'profile_sha256':digest(p),
            'observation_ms':p['settle_ms'],'scenarios':rows,'google_receipt':'NOT_TESTED',
            'business_backend':'MOCKED','certification':'NOT_CERTIFIED',
            'note':'Captura local de intentos interceptados y UI simulada; no acredita recepción GA4, atribución Ads, backend real ni ausencia absoluta de PII. Solo Consent Mode básico.'}


def main():
    parser = argparse.ArgumentParser(description='Piloto local offline; no envía datos a Google.')
    parser.add_argument('--client',required=True)
    parser.add_argument('--pilot',required=True)
    parser.add_argument('--revision',required=True)
    parser.add_argument('--event',required=True)
    parser.add_argument('--site-root',required=True)
    parser.add_argument('--profile',required=True)
    parser.add_argument('--confirm',required=True)
    args = parser.parse_args()
    from altamira.measurement import measurement_pilot as pilot
    from altamira.web.app import db, mutation_lock
    try:
        path = Path(args.profile)
        if path.stat().st_size > 30000:
            _problem('Perfil demasiado grande.')
        p = json.loads(path.read_text(encoding='utf-8-sig'))
        with mutation_lock():
            c = e.client(args.client)
            result = pilot.run_runtime(db,c,args.pilot,args.revision,args.event,args.site_root,p,
                                       confirm=args.confirm,chromium_path=os.environ.get('CHROMIUM_PATH'))
        print(json.dumps(result,ensure_ascii=False,indent=2))
    except (e.Problem, OSError, ValueError):
        # Do not log paths, raw payloads or untrusted profile values.
        parser.exit(1,'Piloto no realizado: revisa los activos, SHA, confirmación, perfil y Chromium.\n')


if __name__ == '__main__':
    main()
