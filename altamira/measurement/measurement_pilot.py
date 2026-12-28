"""Append-only pilot evidence and live configuration revalidation.

Operator attestations are NOT independent runtime evidence or authorization to bid.
Only allowlisted verdicts and artifact digests are retained, never payloads.
"""
import json
import re
import uuid
from contextlib import closing
from datetime import datetime, timedelta, timezone

from altamira.core import engine as e
from altamira.measurement import measurement_plan as mp
from altamira.measurement import measurement_admin as admin
from altamira.measurement import measurement_workspace as mw

TTL = timedelta(days=7)
REVISION = re.compile(r'(?:[0-9a-f]{40}|[0-9a-f]{64})')
SHA = re.compile(r'[0-9a-f]{64}')
COMMON = (
    ('consent_reject', 'Rechazo de analítica; operación funcional sin emisión indebida'),
    ('consent_accept', 'Consentimiento aceptado y destino correcto'),
    ('consent_withdraw', 'Retirada del consentimiento durante la sesión'),
    ('privacy', 'Tráfico saneado sin PII ni datos sensibles'),
    ('gsc_link', 'Vínculo nativo de Search Console con este flujo'),
)
ALL_EVENTS = (
    ('single', 'Interacción válida emite y llega exactamente una vez'),
    ('duplicate', 'Repetición, doble clic y navegación no duplican'),
)
MACRO = (
    ('failure', 'Fallo o cancelación no emite una macroconversión'),
    ('business', 'Confirmación única del servidor de pruebas'),
    ('ads_attribution', 'Recepción y atribución Ads válida sin clics fabricados'),
    ('bidding', 'Objetivos efectivos de campañas exclusivamente comerciales'),
)


def now():
    return datetime.now(timezone.utc)


def revision(value):
    if not isinstance(value, str) or not REVISION.fullmatch(value):
        raise e.Problem('Introduce el SHA completo del despliegue web revisado (40 o 64 hexadecimales).')
    return value


def cases(record):
    rows = [{'id': k, 'label': label} for k, label in COMMON]
    for event in record['plan']['events']:
        ident = event['id']
        for key, label in ALL_EVENTS + (MACRO if mp.CATALOG[ident][2] == 'MACRO' else ()):
            rows.append({'id': ident + ':' + key, 'label': ident + ' — ' + label})
    return rows


def _read(evidence, key):
    r = evidence.get(key) or {}
    if r.get('state') != 'READ':
        raise e.Problem('Inventario incompleto: ' + key)
    return r.get('data')


def manifest(c, record, evidence, rules, web_revision):
    """Fingerprint configuration, not mutable event counts or read timestamps.

    Raw GA4 rules are only hashed in memory. The web revision is declared by the
    operator, not independently authenticated against a deployment provider.
    """
    own = mp.scope(c)
    if evidence.get('scope') != own or record['plan'].get('scope') != own:
        raise e.Problem('Los activos del piloto no corresponden al cliente.')
    if not re.fullmatch(r'[0-9]{10}', own.get('customer','')) or not all(re.fullmatch(r'[0-9]+', own.get(k,'')) for k in ('ga4_property','gtm_account','gtm_container')) or not own.get('gsc_site'):
        raise e.Problem('Configura Ads, GA4, GTM y GSC antes de abrir un piloto integral.')
    stream = _read(evidence, 'ga4_stream') or {}
    path = stream.get('stream')
    if stream.get('state') != 'MATCHED' or not re.fullmatch(
            r'properties/' + re.escape(own['ga4_property']) + r'/dataStreams/[0-9]+', str(path)) or not re.fullmatch(
            r'G-[A-Z0-9]{4,20}', str(stream.get('measurement_id'))):
        raise e.Problem('Flujo web del cliente no verificable.')
    if not isinstance(rules, list) or not all(isinstance(r, dict) and isinstance(r.get('name'), str) and
            r['name'].startswith(path + '/eventCreateRules/') for r in rules) or len({r['name'] for r in rules}) != len(rules):
        raise e.Problem('Inventario de reglas GA4 no verificable.')
    inventory = evidence.get('inventory') or {}
    published = (inventory.get('gtm') or {}).get('published') or {}
    if published.get('state') != 'published' or published.get('truncated') is not False or not re.fullmatch(r'[0-9]+', str(published.get('version'))):
        raise e.Problem('No hay versión GTM publicada completa.')
    keys = (inventory.get('ga4') or {}).get('key_events') or {}
    if keys.get('status') not in ('rows', 'no_rows') or keys.get('truncated') is not False or not isinstance(keys.get('rows'), list):
        raise e.Problem('Inventario de eventos clave incompleto.')
    key_rows = keys['rows']
    if not all(isinstance(r, dict) and isinstance(r.get('eventName'), str) and r['eventName'] for r in key_rows) or len({r['eventName'] for r in key_rows}) != len(key_rows):
        raise e.Problem('Inventario de eventos clave ambiguo.')
    actions = _read(evidence, 'ads_conversions')
    if not isinstance(actions, list) or len(actions) >= 200 or not all(isinstance(r, dict) for r in actions):
        raise e.Problem('Inventario Ads incompleto.')
    # The entire returned GA4-origin inventory affects duplicate/primary review;
    # reject malformed identities rather than treating missing fields as zero.
    action_fields = ('resource_name', 'owner_customer', 'property_id', 'event_name',
                     'status', 'primary_for_goal', 'category', 'origin', 'type')
    if any(not isinstance(a.get('resource_name'), str) or not a['resource_name'] or
           type(a.get('primary_for_goal')) is not bool for a in actions) or len({a['resource_name'] for a in actions}) != len(actions):
        raise e.Problem('Inventario de acciones Ads ambiguo.')
    link = _read(evidence, 'ads_link') or {}
    if link.get('status') not in ('direct_link_found', 'no_direct_link_found') or (
            link['status'] == 'direct_link_found' and type(link.get('adsPersonalizationEnabled')) is not bool):
        raise e.Problem('Vínculo GA4–Ads no verificable.')
    tagging = _read(evidence, 'auto_tagging') or {}
    if type(tagging.get('enabled')) is not bool:
        raise e.Problem('Etiquetado automático no verificable.')
    gsc = _read(evidence, 'gsc') or {}
    if gsc.get('state') != 'MATCHED' or gsc.get('configured') != own['gsc_site']:
        raise e.Problem('Propiedad GSC no verificable.')
    # Do not store raw page URLs, payloads, rule bodies or conversion names.
    pages = evidence.get('web')
    if not isinstance(pages, list) or not pages or any(not isinstance(p, dict) or p.get('state') != 'READ' or
            not isinstance(p.get('data'), dict) or p['data'].get('state') != 'STATIC_ONLY' for p in pages):
        raise e.Problem('No se pudo leer la web autorizada.')
    # Safe hashes detect version, rules, routing, key-event, Ads and GSC drift.
    # A content-only or CMP change is NOT necessarily detectable by these reads.
    basis = {
        'scope': own, 'plan': record['id'], 'plan_fingerprint': record['fingerprint'],
        'web_revision_declared': revision(web_revision),
        'stream': path, 'measurement_id': stream['measurement_id'],
        'gtm_version': str(published['version']),
        'gtm_digest': mw.digest({k: published.get(k) for k in ('tags', 'triggers', 'variables', 'counts')}),
        'rules_digest': mw.digest(sorted(rules, key=lambda x: x['name'])),
        'keys_digest': mw.digest(sorted(key_rows, key=lambda x: x['eventName'])),
        'actions_digest': mw.digest(sorted([{k: a.get(k) for k in action_fields} for a in actions],
                                         key=lambda x: x['resource_name'])),
        'link': {k: link.get(k) for k in ('status', 'adsPersonalizationEnabled', 'canManageClients')},
        'auto_tagging': tagging['enabled'], 'gsc': own['gsc_site'],
        'web_digest': mw.digest([p['data'] for p in pages]),
    }
    # Store only the visible bindings and a digest, not raw configuration.
    return {'fingerprint': mw.digest(basis), 'gtm_version': basis['gtm_version'],
            'stream': path, 'measurement_id': stream['measurement_id'],
            'web_revision_declared': basis['web_revision_declared']}


def capture(c, record, web_revision):
    evidence = mp.discover(c, 30)
    stream = _read(evidence, 'ga4_stream') or {}
    if stream.get('state') != 'MATCHED':
        raise e.Problem('Flujo web del cliente no verificable.')
    rules = admin.list_rules(stream.get('stream'))
    return manifest(c, record, evidence, rules, web_revision)


def _ensure(d):
    d.execute("""CREATE TABLE IF NOT EXISTS measurement_pilots(
      id TEXT PRIMARY KEY, client TEXT NOT NULL, scope_sha TEXT NOT NULL,
      plan_id TEXT NOT NULL, started TEXT NOT NULL, expires TEXT NOT NULL,
      snapshot TEXT NOT NULL, cases TEXT NOT NULL, invalidated TEXT NOT NULL DEFAULT '')""")
    d.execute("""CREATE TABLE IF NOT EXISTS measurement_pilot_results(
      pilot TEXT NOT NULL, case_id TEXT NOT NULL, recorded TEXT NOT NULL,
      verdict TEXT NOT NULL, artifact_sha256 TEXT NOT NULL,
      PRIMARY KEY(pilot,case_id), FOREIGN KEY(pilot) REFERENCES measurement_pilots(id))""")

    d.execute("""CREATE TABLE IF NOT EXISTS measurement_pilot_runtime(
      pilot TEXT NOT NULL, event TEXT NOT NULL, recorded TEXT NOT NULL,
      report_sha256 TEXT NOT NULL, report TEXT NOT NULL,
      PRIMARY KEY(pilot,event), FOREIGN KEY(pilot) REFERENCES measurement_pilots(id))""")


def _load(d, c, ident):
    if not isinstance(ident, str) or not re.fullmatch(r'[0-9a-f]{32}', ident):
        raise e.Problem('ID de piloto inválido.')
    row = d.execute('SELECT * FROM measurement_pilots WHERE id=? AND client=?',
                    (ident, c['id'])).fetchone()
    if not row:
        raise e.Problem('Piloto no encontrado para este cliente.')
    return row


def _scope(c):
    return mw.digest(mp.scope(c))


def _summary(d, c, row, *, live=False, unavailable=False):
    expired = now() >= datetime.fromisoformat(row['expires'])
    # Do not reveal old-account details after a client switches assets.
    if row['scope_sha'] != _scope(c):
        return {'id': row['id'], 'plan_id': row['plan_id'], 'status': 'STALE_SCOPE',
                'started': row['started'], 'expires': row['expires'], 'certification': 'NOT_CERTIFIED'}
    definitions = json.loads(row['cases'])
    results = [dict(r) for r in d.execute('SELECT case_id,recorded,verdict,artifact_sha256 FROM measurement_pilot_results WHERE pilot=? ORDER BY recorded,case_id', (row['id'],))]
    runtime = [{'event': r['event'], 'recorded': r['recorded'], 'report_sha256': r['report_sha256'],
                'report': json.loads(r['report'])} for r in d.execute(
                    'SELECT event,recorded,report_sha256,report FROM measurement_pilot_runtime WHERE pilot=? ORDER BY event', (row['id'],))]
    status = ('STALE' if row['invalidated'] else 'EXPIRED' if expired else 'UNVERIFIABLE' if unavailable
              else 'NOT_REVALIDATED' if not live else 'FAILED' if any(r['verdict'] == 'FAIL' for r in results) or any(r['report']['status']=='FAIL' for r in runtime)
              else 'REVIEWED_NOT_CERTIFIED' if len(results) == len(definitions) else 'IN_PROGRESS')
    return {'id': row['id'], 'plan_id': row['plan_id'], 'started': row['started'], 'expires': row['expires'],
            'snapshot': json.loads(row['snapshot']), 'cases': definitions,
            'results': [{**r, 'source': 'OPERATOR_ATTESTATION'} for r in results], 'runtime': runtime,
            'status': status, 'certification': 'NOT_CERTIFIED',
            'confirmation': 'REGISTRAR PILOTO ' + row['id'],
            'note': 'Huella de configuración leída; SHA web declarado por el operador. Los hashes de artefactos '
                    'no se han contrastado con archivos ni con Google. No certifica runtime ni habilita Ads.'}


def start(db, c, plan_id, web_revision, *, reviewed, confirm):
    revision(web_revision)
    if not isinstance(plan_id, str) or not re.fullmatch(r'[0-9a-f]{32}',plan_id):
        raise e.Problem('ID de plan inválido.')
    if reviewed is not True or confirm != 'INICIAR PILOTO ' + str(plan_id):
        raise e.Problem('Revisa el entorno de pruebas y confirma el plan exacto.')
    record = mp.get(db, c, plan_id)
    snapshot = capture(c, record, web_revision)
    ident = uuid.uuid4().hex
    started = now()
    with closing(db()) as d, d:
        _ensure(d)
        d.execute('INSERT INTO measurement_pilots VALUES(?,?,?,?,?,?,?,?,?)',
                  (ident, c['id'], _scope(c), plan_id, started.isoformat(), (started + TTL).isoformat(),
                   json.dumps(snapshot), json.dumps(cases(record)), ''))
        return _summary(d, c, _load(d, c, ident), live=True)


def list_pilots(db, c, plan_id):
    # History is not a current reading. Reject a plan from another scope.
    mp.get(db, c, plan_id)
    with closing(db()) as d, d:
        _ensure(d)
        return [_summary(d, c, row) for row in d.execute(
            'SELECT * FROM measurement_pilots WHERE client=? AND plan_id=? ORDER BY started DESC LIMIT 20',
            (c['id'], plan_id))]


def _revalidate(db, c, ident, web_revision, result=None, runtime=None):
    revision(web_revision)
    with closing(db()) as d, d:
        _ensure(d)
        row = _load(d, c, ident)
        initial = _summary(d, c, row)
        if initial['status'] == 'STALE_SCOPE':
            d.execute("UPDATE measurement_pilots SET invalidated='SCOPE_CHANGED' WHERE id=? AND invalidated=''", (ident,))
            return initial
        if initial['status'] in ('STALE', 'EXPIRED'):
            return initial
        if web_revision != initial['snapshot']['web_revision_declared']:
            d.execute("UPDATE measurement_pilots SET invalidated='WEB_REVISION_CHANGED' WHERE id=?", (ident,))
            return _summary(d, c, _load(d, c, ident))
    try:
        record = mp.get(db, c, row['plan_id'])
        current = capture(c, record, web_revision)
    except (e.Problem, OSError, ValueError, TypeError, KeyError):
        # A temporary outage is not proof of drift. Block result recording.
        with closing(db()) as d, d:
            _ensure(d)
            return _summary(d, c, _load(d, c, ident), unavailable=True)
    with closing(db()) as d, d:
        _ensure(d)
        d.execute('BEGIN IMMEDIATE')
        row = _load(d, c, ident)
        status = _summary(d, c, row)
        if status['status'] in ('STALE_SCOPE', 'STALE', 'EXPIRED'):
            return status
        if current['fingerprint'] != json.loads(row['snapshot'])['fingerprint']:
            d.execute("UPDATE measurement_pilots SET invalidated='CONFIGURATION_CHANGED' WHERE id=?", (ident,))
            return _summary(d, c, _load(d, c, ident))
        if result is not None:
            case_id, verdict, digest = result
            if case_id not in {x['id'] for x in json.loads(row['cases'])}:
                raise e.Problem('Prueba no incluida en el protocolo del piloto.')
            if d.execute('SELECT 1 FROM measurement_pilot_results WHERE pilot=? AND case_id=?', (ident, case_id)).fetchone():
                raise e.Problem('Resultado inmutable. Abre otro piloto para repetir la prueba.')
            d.execute('INSERT INTO measurement_pilot_results VALUES(?,?,?,?,?)',
                      (ident, case_id, now().isoformat(), verdict, digest))
        if runtime is not None:
            event, expected, report = runtime
            if expected != current['fingerprint']:
                raise e.Problem('La huella del piloto cambió durante la captura.')
            if event + ':business' not in {x['id'] for x in json.loads(row['cases'])}:
                raise e.Problem('El evento macro no está en este piloto.')
            if d.execute('SELECT 1 FROM measurement_pilot_runtime WHERE pilot=? AND event=?', (ident,event)).fetchone():
                raise e.Problem('Captura inmutable. Abre otro piloto para repetirla.')
            # The report originates only from the local runner, not from an HTTP
            # upload or operator input. Keep the bounded sanitized data + digest.
            d.execute('INSERT INTO measurement_pilot_runtime VALUES(?,?,?,?,?)',
                      (ident,event,now().isoformat(),mw.digest(report),json.dumps(report,ensure_ascii=False)))
        return _summary(d, c, row, live=True)


def revalidate(db, c, ident, web_revision):
    return _revalidate(db, c, ident, web_revision)


def record_result(db, c, ident, web_revision, *, case_id, verdict, artifact_sha256, reviewed, confirm):
    if reviewed is not True or confirm != 'REGISTRAR PILOTO ' + str(ident):
        raise e.Problem('Revisa la evidencia saneada y confirma el piloto exacto.')
    if not isinstance(case_id, str) or len(case_id) > 80 or verdict not in ('PASS', 'FAIL') or not isinstance(artifact_sha256, str) or not SHA.fullmatch(artifact_sha256):
        raise e.Problem('Resultado inválido: selecciona prueba, PASS/FAIL y SHA-256 de evidencia saneada.')
    return _revalidate(db, c, ident, web_revision, (case_id, verdict, artifact_sha256))

def run_runtime(db, c, ident, web_revision, event, root, profile, *, confirm, chromium_path=None):
    """Only invoked by the local CLI; no HTTP endpoint accepts browser reports."""
    from altamira.measurement import measurement_runtime as runner
    if confirm != 'CAPTURAR PILOTO ' + str(ident):
        raise e.Problem('Confirma el piloto exacto y usa una exportación web aislada.')
    # Reject an unknown event before the browser or a remote read.
    if not isinstance(event, str) or event not in mp.CATALOG or mp.CATALOG[event][2] != 'MACRO':
        raise e.Problem('Selecciona un macroevento del piloto.')
    runner.profile(profile)
    current = revalidate(db,c,ident,web_revision)
    if current['status'] in ('STALE_SCOPE','STALE','EXPIRED','UNVERIFIABLE'):
        return current
    if event + ':business' not in {x['id'] for x in current['cases']}:
        raise e.Problem('El evento macro no está en este piloto.')
    if any(x['event']==event for x in current['runtime']):
        raise e.Problem('Captura inmutable. Abre otro piloto para repetirla.')
    snap = current['snapshot']
    report = runner.run_bundle(root,profile,event,snap['measurement_id'],chromium_path=chromium_path)
    return _revalidate(db,c,ident,web_revision,runtime=(event,snap['fingerprint'],report))
