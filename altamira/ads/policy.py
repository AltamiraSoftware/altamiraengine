"""Google Ads policy rejections: record, audit and supervised exemption requests.

Official flow (policy-exemption/keywords, policy-exemption/ads, v26 reference):
Google rejects a create, returns a PolicyViolationKey per violation, and the
advertiser resends the same create with those keys. The resend is the request, so
nothing here attaches a key without a specific, unexpired operator authorization
over the exact operations of one saved draft. If any violation is not exemptible
the text must change instead. An exempted resource may be saved and still not serve.
"""
import hashlib
import json
import re
import unicodedata
import uuid
from contextlib import closing
from datetime import datetime, timedelta, timezone

from altamira.core import engine as e

HOURS = 24
DECLARATIONS = {
    'policy_read': 'He leído la política de Google citada y el motivo del rechazo.',
    'no_personalized_targeting': 'Esta campaña no usa remarketing, audiencias ni datos de personas.',
    'copy_reviewed': 'He revisado keywords, anuncios y landing: no atribuyen una condición personal a quien los lee.'}
# Operation -> (field that carries the exemption, what Google returns for it).
SUPPORTED = {'adGroupCriterionOperation': 'exemptPolicyViolationKeys', 'adGroupAdOperation': 'policyValidationParameter'}
TARGETING = {'userList', 'audience', 'userInterest', 'customAudience', 'combinedAudience', 'customAffinity', 'lifeEvent'}
# Copy that speaks to the reader as someone with a condition; a person decides.
PERSONAL = re.compile(r'\b(?:sufres|padeces|tienes|tu|tus|your|you)\b[^.!?]{0,24}\b(?:ansiedad|depresi[oó]n|adicci[oó]n|enfermedad|trastorno|dolor|lesi[oó]n|obesidad|insomnio|anxiety|depression|disease|disorder)', re.I)
SCHEMA = '''CREATE TABLE IF NOT EXISTS policy_runs(id TEXT PRIMARY KEY, client TEXT NOT NULL, customer TEXT NOT NULL, kind TEXT NOT NULL, record TEXT NOT NULL, revision INTEGER NOT NULL, operations_sha TEXT NOT NULL, operations INTEGER NOT NULL, other_errors INTEGER NOT NULL, created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS policy_findings(run TEXT NOT NULL REFERENCES policy_runs(id), seq INTEGER NOT NULL, op_index INTEGER, op_sha TEXT, op_type TEXT, public TEXT NOT NULL, protected TEXT NOT NULL, PRIMARY KEY(run,seq));
CREATE TABLE IF NOT EXISTS policy_exemptions(id TEXT PRIMARY KEY, client TEXT NOT NULL, customer TEXT NOT NULL, record TEXT NOT NULL, revision INTEGER NOT NULL, run TEXT NOT NULL REFERENCES policy_runs(id), operations_sha TEXT NOT NULL, fingerprint TEXT NOT NULL, declared TEXT NOT NULL, status TEXT NOT NULL, created TEXT NOT NULL, expires TEXT);
CREATE TRIGGER IF NOT EXISTS policy_runs_fixed BEFORE UPDATE ON policy_runs BEGIN SELECT RAISE(ABORT,'immutable'); END;
CREATE TRIGGER IF NOT EXISTS policy_findings_fixed BEFORE UPDATE ON policy_findings BEGIN SELECT RAISE(ABORT,'immutable'); END;
CREATE TRIGGER IF NOT EXISTS policy_runs_kept BEFORE DELETE ON policy_runs BEGIN SELECT RAISE(ABORT,'immutable'); END;
CREATE TRIGGER IF NOT EXISTS policy_findings_kept BEFORE DELETE ON policy_findings BEGIN SELECT RAISE(ABORT,'immutable'); END;
CREATE TRIGGER IF NOT EXISTS policy_exemptions_scope BEFORE UPDATE OF client,customer,record,revision,run,operations_sha,fingerprint,declared,created ON policy_exemptions BEGIN SELECT RAISE(ABORT,'immutable'); END;'''


def _open(db):
    d = db()
    d.executescript(SCHEMA)
    return d


def _now():
    return datetime.now(timezone.utc)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _text(value, size):
    return ' '.join(value.split())[:size] if isinstance(value, str) else ''


# -- structured errors ------------------------------------------------------

def _label(operation):
    """(type, readable name) of a submitted operation. Our own text, never Google's."""
    kind = next((k for k in operation if k.endswith('Operation')), '') if isinstance(operation, dict) else ''
    body = operation.get(kind) if kind else None
    made = body.get('create') or body.get('update') or {} if isinstance(body, dict) else {}
    keyword = made.get('keyword')
    if isinstance(keyword, dict):
        return kind, _text(keyword.get('text'), 80) + ' (' + str(keyword.get('matchType', '?')) + ')' + (' negativa' if made.get('negative') else '')
    if kind == 'adGroupAdOperation':
        heads = made.get('ad', {}).get('responsiveSearchAd', {}).get('headlines', [])
        return kind, 'Anuncio: ' + ' | '.join(_text(h.get('text'), 30) for h in heads[:3])
    return kind, _text(made.get('name'), 80) or kind or 'Operación sin identificar'


def resource(operation, field):
    path = field.lower().replace('_','')
    if any(x in path for x in ('finalurl','destination','trackingurl')):return 'destino'
    for key,body in operation.items():
        if not isinstance(body,dict):continue
        value = body.get('create') or body.get('update') or {}
        if 'keyword' in value:return 'keyword'
        if any(k in value for k in ('audience','userList','customAudience','combinedAudience')):return 'audiencia'
        if key == 'adGroupAdOperation':return 'anuncio'
    return 'sin identificar'


def parse(error, payload):
    """Every GoogleAdsError as data, matched to the operation that caused it.

    `protected` holds the PolicyViolationKey or topics needed for a request. It goes
    to the local database only: never to messages, logs, the model or the browser.
    """
    ops = payload.get('mutateOperations') if isinstance(payload, dict) else None
    ops, out = ops if isinstance(ops, list) else [], []
    for detail in error.get('details') or [] if isinstance(error, dict) else []:
        for item in detail.get('errors') or [] if isinstance(detail, dict) else []:
            if not isinstance(item, dict):
                continue
            code = item.get('errorCode') if isinstance(item.get('errorCode'), dict) else {}
            path = [f for f in (item.get('location') or {}).get('fieldPathElements') or [] if isinstance(f, dict)]
            first = next((f for f in path if f.get('fieldName') in ('mutate_operations', 'mutateOperations')), None)
            # REST protobuf JSON omits an index of zero.
            index = first.get('index', 0) if first else None
            index = int(index) if isinstance(index, str) and index.isdigit() else index
            if type(index) is not int or not 0 <= index < len(ops):
                index = None
            kind, label = _label(ops[index]) if index is not None else ('', 'Operación sin identificar')
            row = {'code': next(iter(code), 'unknown'), 'reason': _text(next(iter(code.values()), ''), 80), 'operation': index, 'operation_type': kind, 'label': label,
                   'field': '.'.join(str(f.get('fieldName', '')) for f in path)[:160], 'policy': None, 'description': None, 'exemptible': None, 'protected': None}
            row['resource'] = resource(ops[index],row['field']) if index is not None else 'sin identificar'
            details = item.get('details') if isinstance(item.get('details'), dict) else {}
            violation, finding = details.get('policyViolationDetails'), details.get('policyFindingDetails')
            if row['code'] == 'policyViolationError':
                violation = violation if isinstance(violation, dict) else {}
                key = violation.get('key') if isinstance(violation.get('key'), dict) else {}
                key = {k: key[k] for k in ('policyName', 'violatingText') if isinstance(key.get(k), str) and key[k]}
                row.update(policy=_text(violation.get('externalPolicyName'), 120) or 'Política sin nombre', description=_text(violation.get('externalPolicyDescription'), 400),
                           # Protobuf JSON omits false: only an explicit true allows a request.
                           exemptible=violation.get('isExemptible') is True and 'policyName' in key, protected={'key': key} if key else None)
            elif row['code'] == 'policyFindingError':
                topics = [t['topic'] for t in (finding or {}).get('policyTopicEntries') or [] if isinstance(t, dict) and isinstance(t.get('topic'), str)]
                # Topics carry no exemptible flag; the operator decides after reading them.
                row.update(policy=', '.join(topics)[:120] or 'Tema sin nombre', exemptible=bool(topics) or False, protected={'topics': topics} if topics else None)
            out.append(row)
    return out


def violations(errors):
    return [x for x in errors or [] if x['policy']]


def public(row):
    return {k: v for k, v in row.items() if k != 'protected'}


def explain(errors):
    """What was rejected and what can be done, for the chat. No keys, no request made."""
    found = violations(errors)
    if not found:
        return ''
    names = sorted({x['policy'] for x in found})
    free = [x for x in found if not x['exemptible']]
    out = ['Google Ads rechaza ' + str(len(found)) + (' elementos' if len(found) > 1 else ' elemento') + ' por política: ' + '; '.join(names) + '.',
           *('- Op. ' + str(x['operation']) + ' · ' + x.get('resource',x['operation_type']) + ' · ' + x['label'] + ' · ' + ('Google admite solicitar exención' if x['exemptible'] else 'sin exención posible') for x in found[:12])]
    if len(found) > 12:
        out.append('- y ' + str(len(found) - 12) + ' más en la tarjeta del borrador.')
    out.append('Hay que cambiar o quitar ' + str(len(free)) + ' antes de continuar.' if free else
               'Puedes cambiar esos textos o preparar una solicitud de exención desde la tarjeta del borrador. Requiere tu revisión y una autorización específica; una exención aceptada no garantiza que el anuncio se publique.')
    return '\n'.join(out) + '\nNo se ha solicitado ninguna exención.'


# -- record -----------------------------------------------------------------

def revision(rec):
    return int((rec.get('plan') or rec.get('payload') or {}).get('revision', 1))


def record(db, c, kind, rec, errors, ops):
    """Keep one rejected validation, tied to the draft revision and exact operations."""
    if not violations(errors):
        return None
    run, account = uuid.uuid4().hex, e.customer(c)
    with closing(_open(db)) as d, d:
        d.execute('INSERT INTO policy_runs VALUES(?,?,?,?,?,?,?,?,?,?)', (run, c['id'], account, kind, rec['id'], revision(rec), digest(ops), len(ops), sum(not x['policy'] for x in errors), _now().isoformat()))
        d.executemany('INSERT INTO policy_findings VALUES(?,?,?,?,?,?,?)', [
            (run, i, x['operation'], digest(ops[x['operation']]) if x['operation'] is not None else None, x['operation_type'], json.dumps(public(x), ensure_ascii=False), json.dumps(x['protected'], ensure_ascii=False))
            for i, x in enumerate(violations(errors))])
        # A new rejection replaces whatever was prepared on the previous one.
        d.execute("UPDATE policy_exemptions SET status='SUPERSEDED' WHERE client=? AND record=? AND status IN ('PREPARED','AUTHORIZED')", (c['id'], rec['id']))
    return run


def known(db, c):
    """Texts Google already rejected in this account: {accentless text: [policy names]}."""
    from altamira.ads.keyword_guard import accentless
    out = {}
    with closing(_open(db)) as d:
        for r in d.execute("SELECT f.public FROM policy_findings f JOIN policy_runs r ON r.id=f.run WHERE r.client=? AND r.customer=? AND f.op_type LIKE '%CriterionOperation' ORDER BY r.created DESC,r.rowid DESC LIMIT 500", (c['id'], (e.env(c['id'].upper() + '_ADS_CUSTOMER_ID') or '').replace('-', ''))):
            row = json.loads(r['public'])
            names = out.setdefault(accentless(str(row.get('label', '')).rsplit(' (', 1)[0]), [])
            if row.get('policy') and row['policy'] not in names:
                names.append(row['policy'])
    return out


def summary(errors, run):
    found = violations(errors)
    return {'run': run, 'violations': len(found), 'exemptible': sum(bool(x['exemptible']) for x in found), 'policies': sorted({x['policy'] for x in found})}


# -- compliance audit -------------------------------------------------------

def draft_notes(plan, sector='', *, approved=(), excluded=()):
    """Local advice only. A text match is not a policy finding or an exemption."""
    groups = plan.get('groups') or []
    copy = [s for g in groups for s in (*g.get('headlines', []), *g.get('descriptions', []))]
    terms = [k['text'] for g in groups for k in g.get('keywords', [])]
    negs = list(plan.get('negatives', []))
    words = ' '.join([sector or '', *terms, *copy, *negs])
    notes = []
    def matches(term, names):
        t = flat(term)
        return [n for n in names if flat(str(n)) and re.search(r'\b' + re.escape(flat(str(n))) + r'\b', t)]
    for term in terms:
        for name in matches(term, excluded):
            notes.append('«' + term + '» corresponde a un servicio excluido por el operador (' + name + '): no proponerlo sin confirmación explícita.')
    for neg in negs:
        for name in matches(neg, approved):
            notes.append('La negativa «' + neg + '» excluye un servicio aprobado (' + name + '): confirma que no bloquea demanda real.')
    personal = [s for s in copy if PERSONAL.search(s)]
    if not personal and not re.search(r'\b(?:psico\w*|salud|ansiedad|depresi[oó]n|fisioterap\w*)\b', words, re.I):
        return notes
    return notes + ['Salud: revisa keywords, negativas, anuncios y landing antes de validar. Evita atribuir una condición al lector o usar audiencias basadas en salud.',
                    *('Revisa esta referencia personal: «' + s + '».' for s in personal[:3]),
                    'Aviso local, no es un rechazo de Google. No se solicita ninguna exención automáticamente.']


def flat(value):
    """Accent- and case-insensitive comparison of service names."""
    return ' '.join(re.sub(r'[^a-z0-9 ]', ' ', unicodedata.normalize('NFKD', str(value).lower()).encode('ascii', 'ignore').decode()).split())


def _run(d, c, rec):
    row = d.execute('SELECT * FROM policy_runs WHERE client=? AND customer=? AND record=? ORDER BY created DESC,rowid DESC LIMIT 1', (c['id'], e.customer(c), rec['id'])).fetchone()
    return row, d.execute('SELECT * FROM policy_findings WHERE run=? ORDER BY seq', (row['id'],)).fetchall() if row else []


def _keys(value):
    if isinstance(value, dict):
        for k, v in value.items():
            yield k
            yield from _keys(v)
    elif isinstance(value, list):
        for v in value:
            yield from _keys(v)


def _exemption(d, c, rec):
    row = d.execute('SELECT * FROM policy_exemptions WHERE client=? AND customer=? AND record=? ORDER BY created DESC,rowid DESC LIMIT 1', (c['id'], e.customer(c), rec['id'])).fetchone()
    if not row:
        return None
    out = {k: row[k] for k in ('id', 'revision', 'run', 'operations_sha', 'fingerprint', 'status', 'created', 'expires')}
    if out['status'] in ('AUTHORIZED', 'VALIDATED') and out['expires'] <= _now().isoformat():
        out['status'] = 'EXPIRED'
    return out


def review(db, c, kind, rec):
    """Deterministic audit of the last rejection of this exact draft."""
    base = {'record': rec['id'], 'revision': revision(rec), 'findings': [], 'checks': [], 'exemption': None, 'declarations': DECLARATIONS,
            'note': 'La exención se solicita reenviando la misma operación con las claves que devolvió Google. Si se acepta, el recurso se guarda, pero puede no publicarse.'}
    with closing(_open(db)) as d:
        run, rows = _run(d, c, rec)
        exemption = _exemption(d, c, rec) if run else None
    if not run:
        return {**base, 'decision': 'NOT_RECORDED', 'reason': 'No hay infracciones registradas para esta revisión. Valida el borrador para que Google las indique.'}
    ops = e.operations(c, rec['plan']) if kind == 'plans' else None
    found = [json.loads(r['public']) for r in rows]
    checks = []

    def check(code, state, text, items=()):
        checks.append({'code': code, 'state': state, 'text': text, 'items': list(items)[:20]})
    if ops is None:
        check('SCOPE', 'BLOCK', 'La solicitud supervisada solo está disponible para borradores de campaña nueva. Cambia los textos rechazados en esta propuesta.')
    elif digest(ops) != run['operations_sha']:
        check('REVISION', 'BLOCK', 'El borrador ha cambiado desde el rechazo. Vuelve a validarlo.')
    else:
        check('REVISION', 'OK', 'Las infracciones corresponden a esta revisión y a sus ' + str(run['operations']) + ' operaciones exactas.')
    lost = [x['label'] for x in found if x['operation'] is None]
    if lost:
        check('OPERATION', 'BLOCK', 'Google no indicó a qué operación pertenece alguna infracción.')
    if run['other_errors']:
        check('OTHER_ERRORS', 'BLOCK', 'La validación devolvió además ' + str(run['other_errors']) + ' errores que no son de política. Corrígelos primero.')
    fixed = [x['label'] for x in found if not x['exemptible']]
    check('EXEMPTIBLE', 'BLOCK' if fixed else 'OK', 'Hay textos sin exención posible: Google exige cambiarlos.' if fixed else 'Google indica exención posible en las ' + str(len(found)) + ' infracciones.', fixed)
    closed = [x['label'] for x in found if x['operation'] is not None and x['operation_type'] not in SUPPORTED]
    if closed:
        check('RESOURCE', 'BLOCK', 'La API no admite exención para este tipo de recurso, por ejemplo negativas de campaña. Quítalas o cámbialas.', closed)
    if ops is not None:
        used = sorted(TARGETING & set(_keys(ops)))
        check('TARGETING', 'BLOCK' if used else 'OK', 'La campaña usa segmentación por audiencias.' if used else 'La campaña no contiene audiencias, remarketing ni listas de clientes.', used)
        copy = [t for g in rec['plan']['groups'] for t in (*g['headlines'], *g['descriptions']) if PERSONAL.search(t)]
        check('COPY', 'REVIEW' if copy else 'OK', 'Estos textos podrían atribuir una condición a quien los lee. Revísalos antes de declarar.' if copy else 'Ningún anuncio parece dirigirse a una condición personal. Es una comprobación por palabras: revísalo tú.', copy)
    blocked = any(x['state'] == 'BLOCK' for x in checks)
    return {**base, 'decision': 'CHANGE_TEXT' if blocked else 'REVIEWABLE', 'recorded_at': run['created'], 'findings': found, 'checks': checks, 'exemption': exemption,
            'confirmation': phrase(rec) if kind == 'plans' else None}


def phrase(rec):
    return 'SOLICITO EXENCION ' + rec['plan']['name']


# -- supervised request -----------------------------------------------------

def _attachments(rows):
    """{operation index: fields beside `create`}, as the API reference defines them."""
    out = {}
    for r in rows:
        secret = json.loads(r['protected'])
        slot = out.setdefault(r['op_index'], {})
        if 'key' in secret:
            holder = slot if r['op_type'] == 'adGroupCriterionOperation' else slot.setdefault('policyValidationParameter', {})
            keys = holder.setdefault('exemptPolicyViolationKeys', [])
            if secret['key'] not in keys:
                keys.append(secret['key'])
        else:
            topics = slot.setdefault('policyValidationParameter', {}).setdefault('ignorablePolicyTopics', [])
            topics.extend(t for t in secret['topics'] if t not in topics)
    if any(len(x.get('policyValidationParameter', {})) > 1 for x in out.values()):
        raise e.Problem('Un mismo anuncio mezcla claves y temas de política, y la API no admite ambos a la vez. Cambia el texto.')
    return out


def _stamp(c, rec, sha, attached):
    return digest([c['id'], e.customer(c), rec['id'], revision(rec), sha, sorted(attached.items())])


def prepare(db, c, rec, body):
    """Local request over the exact draft. Contacts nobody."""
    if rec['status'] != 'DRAFT':
        raise e.Problem('Solo se prepara una exención para un borrador rechazado y pendiente.')
    audit = review(db, c, 'plans', rec)
    if audit['decision'] != 'REVIEWABLE':
        raise e.Problem(audit.get('reason') or 'No se puede solicitar exención: ' + ' '.join(x['text'] for x in audit['checks'] if x['state'] == 'BLOCK'))
    declared, reason = body.get('declarations'), body.get('justification')
    if not isinstance(declared, dict) or set(declared) != set(DECLARATIONS) or any(v is not True for v in declared.values()):
        raise e.Problem('Confirma una por una las declaraciones de cumplimiento.')
    if not isinstance(reason, str) or not 20 <= len(reason.strip()) <= 500:
        raise e.Problem('Explica en 20 a 500 caracteres por qué procede la exención. Queda en el registro local; la API de Google no la recibe.')
    with closing(_open(db)) as d, d:
        run, rows = _run(d, c, rec)
        stamp = _stamp(c, rec, run['operations_sha'], _attachments(rows))
        d.execute("UPDATE policy_exemptions SET status='SUPERSEDED' WHERE client=? AND record=? AND status IN ('PREPARED','AUTHORIZED')", (c['id'], rec['id']))
        d.execute('INSERT INTO policy_exemptions VALUES(?,?,?,?,?,?,?,?,?,?,?,NULL)', (uuid.uuid4().hex, c['id'], e.customer(c), rec['id'], revision(rec), run['id'], run['operations_sha'], stamp,
                  json.dumps({'declarations': sorted(declared), 'justification': reason.strip()}, ensure_ascii=False), 'PREPARED', _now().isoformat()))
    return review(db, c, 'plans', rec)


def authorize(db, c, rec, body):
    """Operator consent for one request, one revision and 24 hours. Contacts nobody."""
    audit = review(db, c, 'plans', rec)
    request = audit['exemption']
    if audit['decision'] != 'REVIEWABLE' or not request or request['status'] != 'PREPARED':
        raise e.Problem('No hay una solicitud preparada y vigente para este borrador.')
    if body.get('fingerprint') != request['fingerprint']:
        raise e.Problem('La solicitud ha cambiado. Revísala de nuevo.')
    if body.get('confirm') != phrase(rec):
        raise e.Problem('Confirmación exacta requerida.')
    with closing(_open(db)) as d, d:
        d.execute("UPDATE policy_exemptions SET status='AUTHORIZED',expires=? WHERE id=? AND status='PREPARED'", ((_now() + timedelta(hours=HOURS)).isoformat(), request['id']))
    return review(db, c, 'plans', rec)


def cancel(db, c, rec):
    with closing(_open(db)) as d, d:
        d.execute("UPDATE policy_exemptions SET status='CANCELLED' WHERE client=? AND customer=? AND record=? AND status IN ('PREPARED','AUTHORIZED','VALIDATED')", (c['id'], e.customer(c), rec['id']))
    return review(db, c, 'plans', rec)


def authorized(db, c, rec, states=('AUTHORIZED',)):
    """(request, fields per operation) the operator allowed for this draft, or (None, None)."""
    with closing(_open(db)) as d:
        request = _exemption(d, c, rec)
        if not request or request['status'] not in states:
            return None, None
        rows = d.execute('SELECT * FROM policy_findings WHERE run=? ORDER BY seq', (request['run'],)).fetchall()
    ops, attached = e.operations(c, rec['plan']), _attachments(rows)
    if digest(ops) != request['operations_sha'] or request['revision'] != revision(rec) or _stamp(c, rec, digest(ops), attached) != request['fingerprint'] or any(digest(ops[r['op_index']]) != r['op_sha'] for r in rows):
        raise e.Problem('La exención autorizada no corresponde a esta revisión. Prepárala de nuevo.')
    return request, attached


def revoke_all(d):
    """After restoring a copy no earlier consent is valid."""
    if d.execute("SELECT 1 FROM sqlite_master WHERE name='policy_exemptions'").fetchone():
        d.execute("UPDATE policy_exemptions SET status='CANCELLED' WHERE status IN ('PREPARED','AUTHORIZED','VALIDATED')")


def advance(db, request, status):
    if request:
        with closing(_open(db)) as d, d:
            d.execute('UPDATE policy_exemptions SET status=? WHERE id=?', (status, request['id']))


def attach(ops, attached):
    """Copy of the operations with the authorized fields beside each `create`."""
    out = []
    for i, op in enumerate(ops):
        extra = (attached or {}).get(i)
        kind = next(iter(op))
        out.append({kind: {**op[kind], **extra}} if extra else op)
    return out
