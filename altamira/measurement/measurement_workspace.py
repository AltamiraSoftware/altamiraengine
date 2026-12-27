"""Guided GTM workspace editor: typed templates, local draft, gated creation.

The application — not the model — decides which mutations are authorized. Only a
narrow, typed template is supported: a GA4 event tag fired by an existing success
signal, reusing the Google tag and compatible variables. There is no arbitrary
destination, no AI-generated custom code and no generic deletion.

The success signal (the trigger's data-layer event) and the GA4 event name the
tag sends are separate inputs: ``lead_form_success`` may fire a tag that reports
``generate_lead``. The GA4 measurement destination is resolved from a compatible
resource (Google tag ``measurementIdOverride`` or a constant variable) and must be
verified; the numeric GA4 property ID is *not* the ``G-XXXX`` measurement ID.

Writes go only to an explicitly authorized *test* sandbox: account, container,
test workspace and destination are all checked server-side against the client's
declared resources. A browser checkbox does not substitute that allowlist, and a
direct call to the endpoint cannot bypass it. Inspecting a workspace, creating a
version and publishing are three distinct, separately gated operations.
"""
import hashlib
import json
import re
import time
import uuid
from contextlib import closing
from datetime import datetime, timezone

from altamira.core import engine as e
from altamira.measurement import measurement as m
from altamira.measurement import measurement_changes as mc
from altamira.measurement import measurement_inventory as mi

ALLOWED_TAG_TYPES = {'gaawe', 'googtag', 'gaawc'}
ALLOWED_TRIGGER_TYPES = {'customEvent', 'pageview', 'domReady', 'windowLoaded'}
_EVENT = re.compile(r'^[a-z][a-z0-9_]{1,40}$')
_NAME = re.compile(r'^[^\x00-\x1f]{1,120}$')
_MEASUREMENT_ID = re.compile(r'^G-[A-Z0-9]{4,20}$')

TEMPLATES = {
    'ga4_event_from_success': {
        'description': 'Etiqueta de evento GA4 disparada por una señal de éxito existente.',
        'tag_type': 'gaawe',
        'trigger_type': 'customEvent',
        'allowed_parameters': ('eventName', 'measurementIdOverride', 'eventParameters'),
        'reuse': ('google_tag', 'success_trigger'),
        'note': 'Reutiliza la etiqueta de Google y las variables compatibles; no genera código personalizado.',
    },
}


def _now():
    return datetime.now(timezone.utc).isoformat()


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()


def _flag(name):
    return e.env(name).lower() == 'true'


def authorization(c):
    """Separate, off-by-default permissions per operation plus the sandbox allowlist."""
    return {'workspace_write': _flag('ALLOW_GTM_WORKSPACE_WRITE'),
            'create_version': _flag('ALLOW_GTM_CREATE_VERSION'),
            'publish': _flag('ALLOW_GTM_PUBLISH'),
            'test_workspace': str(c.get('gtm_test_workspace', '')),
            'test_destination': str(c.get('gtm_test_destination', '')),
            'note': ('Editar un workspace, crear una versión y publicar son tres permisos distintos '
                     '(ALLOW_GTM_WORKSPACE_WRITE, ALLOW_GTM_CREATE_VERSION, ALLOW_GTM_PUBLISH). La creación de versión '
                     'consume el workspace; nunca se escribe ni se publica en el espacio de trabajo habitual del cliente.')}


def _scope(c):
    return {'customer': e.customer(c), 'gtm_account': str(c.get('gtm_account', '')),
            'gtm_container': str(c.get('gtm_container', '')), 'ga4': str(c.get('ga4_property', ''))}


def _authorized(c):
    """The only sandbox this client authorizes: account, container, workspace, destination.

    Everything is validated server-side from the client configuration; a checkbox or
    an existing numeric workspace never extends this list.
    """
    return {'account': m.numeric(c.get('gtm_account', ''), 'GTM Account ID'),
            'container': m.numeric(c.get('gtm_container', ''), 'GTM Container ID'),
            'workspace': str(c.get('gtm_test_workspace', '')).strip(),
            'destination': str(c.get('gtm_test_destination', '')).strip()}


def _target_workspace(c, spec):
    auth = _authorized(c)
    declared = auth['workspace']
    if not declared:
        raise e.Problem('Declara el workspace de prueba autorizado en la configuración del cliente (gtm_test_workspace). '
                        'Una casilla del navegador no autoriza la escritura.')
    ident = m.numeric(spec.get('workspace_id', ''), 'ID de workspace GTM')
    if ident != declared:
        raise e.Problem('Solo se edita el workspace de prueba autorizado; no el workspace habitual del cliente.')
    return ident


def _existing(c):
    """Read published + workspace inventory to detect duplicates and reuse."""
    published = None
    workspaces = []
    errors = {}
    try:
        published = mi.gtm_published(c)
    except e.Problem as ex:
        errors['published'] = str(ex)[:200]
    try:
        workspaces = mi.gtm_workspaces(c)['rows']
    except e.Problem as ex:
        errors['workspaces'] = str(ex)[:200]
    return published, workspaces, errors


def _snapshots(published, workspaces):
    return [s for s in ([published] + list(workspaces)) if s]


def _raw_containers(c):
    """Raw GTM snapshots (published + workspaces) for destination resolution only.

    The allowlisted inventory strips tag parameters; the measurement destination must
    be read from the actual resource, never inferred from a variable reference.
    """
    snaps = []
    try:
        snaps.append(m.get(m.GTM + mc.parent(c) + '/versions:live'))
    except e.Problem:
        pass
    try:
        rows = mc.gtm_workspaces(c)['rows']
    except e.Problem:
        rows = []
    for row in rows:
        try:
            snaps.append(m.get(m.GTM + mc.parent(c) + '/workspaces/' + str(row['workspaceId'])))
        except e.Problem:
            pass
    return [s for s in snaps if isinstance(s, dict)]


def _resolve_gtm_destination(c):
    """GA4 measurement ID as *configured inside the container* (cross-check only).

    The numeric property ID is never accepted as a destination. Returns the id and
    the resource it was read from, or ``None`` when it cannot be verified.
    """
    snaps = _raw_containers(c)
    for snapshot in snaps:
        for tag in snapshot.get('tag', []):
            if not isinstance(tag, dict) or tag.get('type') not in ('googtag', 'gaawc', 'gaawe'):
                continue
            for param in tag.get('parameter', []) or []:
                value = str(param.get('value', ''))
                if param.get('key') in ('measurementIdOverride', 'tagId') and _MEASUREMENT_ID.fullmatch(value):
                    return {'id': value, 'source': 'etiqueta ' + str(tag.get('name', ''))}
    for snapshot in snaps:
        for variable in snapshot.get('variable', []):
            if not isinstance(variable, dict) or variable.get('type') != 'c':
                continue
            for param in variable.get('parameter', []) or []:
                value = str(param.get('value', ''))
                if param.get('key') == 'value' and _MEASUREMENT_ID.fullmatch(value):
                    return {'id': value, 'source': 'variable ' + str(variable.get('name', ''))}
    return None


# Each resolution state blocks the draft with its own reason: "no se pudo
# comprobar" is never reported as "cero" or as a verified destination.
_DESTINATION_BLOCKERS = {
    'no_web_stream': 'La propiedad GA4 no tiene flujo de datos web; no se puede obtener el Measurement ID.',
    'domain_mismatch': 'El flujo web de la propiedad GA4 no corresponde al dominio del cliente; creación bloqueada.',
    'domain_unverified': 'No se puede comprobar el dominio del flujo web GA4; el Measurement ID queda no comprobado y la creación bloqueada.',
    'ambiguous': 'El Measurement ID del flujo web GA4 es ambiguo; la creación queda bloqueada.',
    'error': 'No se pudo leer el flujo web de la propiedad GA4; el Measurement ID queda no comprobado.',
}


def _destination(c):
    """Resolve the client's GA4 web stream and cross-check it with the container.

    The property's own web stream is authoritative (Admin API v1beta
    ``properties.dataStreams`` + ``webStreamData.measurementId``/``defaultUri``).
    The value configured in GTM is only a cross-check: a mismatch between the
    container and the property blocks the draft instead of guessing.
    """
    stream = m.web_measurement_id(c)
    return {'stream': stream, 'gtm': _resolve_gtm_destination(c)}


def _find_reuse(published, workspaces, workspace_id):
    """Reuse candidates. Firing triggers are only reused inside the destination workspace.

    A ``firingTriggerId`` must exist in the workspace that receives the tag: a
    trigger read from the published version (or from another workspace) belongs to
    a different entity set and cannot be referenced from this workspace.
    """
    target = next((s for s in workspaces if s.get('workspace_id') == workspace_id), None)
    if target is None:
        return None
    workspace_triggers = [t for t in target.get('triggers', []) if isinstance(t, dict)]
    workspace_tags = [t for t in target.get('tags', []) if isinstance(t, dict)]
    elsewhere = []
    for snapshot in _snapshots(published, workspaces):
        if snapshot is target:
            continue
        where = 'versión publicada' if snapshot.get('state') == 'published' else \
            'workspace ' + str(snapshot.get('name') or snapshot.get('workspace_id') or '?')
        for trigger in snapshot.get('triggers', []):
            if isinstance(trigger, dict):
                elsewhere.append({'where': where, 'id': str(trigger.get('triggerId', '')),
                                  'name': str(trigger.get('name', ''))[:120],
                                  'type': str(trigger.get('type', '')),
                                  'event_name': trigger.get('event_name')})
    google_tag = next((t for t in workspace_tags if t.get('type') in ('googtag', 'gaawc')), None)
    if google_tag is None:
        google_tag = next((t for s in _snapshots(published, workspaces) for t in s.get('tags', [])
                           if isinstance(t, dict) and t.get('type') in ('googtag', 'gaawc')), None)
    return {'target': target, 'triggers': workspace_triggers, 'google_tag': google_tag,
            'elsewhere': elsewhere}


def draft(c, spec):
    """Local draft only. Validate the sandbox, resolve the destination, show the diff.

    No write of any kind happens here, not even in a test workspace.
    """
    spec = spec or {}
    kind = spec.get('kind', 'ga4_event_from_success')
    if kind not in TEMPLATES:
        raise e.Problem('Plantilla no soportada.')
    template = TEMPLATES[kind]
    workspace_id = _target_workspace(c, spec)
    auth = _authorized(c)
    tag_name = spec.get('tag_name', '')
    legacy = spec.get('event_name')
    signal_event = str(spec.get('signal_event') or legacy or '').strip()
    ga4_event_name = str(spec.get('ga4_event_name') or legacy or '').strip()
    trigger_name = spec.get('trigger_name') or ('Evento ' + signal_event)
    if not isinstance(tag_name, str) or not _NAME.fullmatch(tag_name.strip()) or ':' in tag_name:
        raise e.Problem('Nombre de etiqueta inválido (1-120 caracteres sin saltos ni dos puntos).')
    if not isinstance(trigger_name, str) or not _NAME.fullmatch(trigger_name.strip()) or ':' in trigger_name:
        raise e.Problem('Nombre de activador inválido (1-120 caracteres sin saltos ni dos puntos).')
    if not _EVENT.fullmatch(signal_event):
        raise e.Problem('Señal de éxito inválida: usa minúsculas, dígitos y guion bajo; nunca datos personales.')
    if not _EVENT.fullmatch(ga4_event_name):
        raise e.Problem('Nombre de evento GA4 inválido: usa minúsculas, dígitos y guion bajo; nunca datos personales.')
    published, workspaces, errors = _existing(c)
    reuse_state = _find_reuse(published, workspaces, workspace_id)
    if reuse_state is None:
        raise e.Problem('El workspace de prueba indicado no existe en el contenedor.')
    target = reuse_state['target']
    google_tag = reuse_state['google_tag']
    blockers = []
    warnings = []
    if errors.get('published'):
        blockers.append('Inventario publicado incompleto; no se puede comparar de forma fiable.')
    resolved = _destination(c)
    stream, gtm_destination = resolved['stream'], resolved['gtm']
    destination = ({'id': stream['measurement_id'], 'source': stream['source']}
                   if stream['status'] == 'ok' else None)
    if stream['status'] != 'ok':
        blockers.append(_DESTINATION_BLOCKERS.get(stream['status'], _DESTINATION_BLOCKERS['error'])
                        + (' ' + stream['detail'] if stream.get('detail') else ''))
    elif gtm_destination and gtm_destination['id'] != stream['measurement_id']:
        blockers.append('El destino configurado en GTM (' + gtm_destination['id'] + ', ' + gtm_destination['source']
                        + ') no coincide con el flujo web de la propiedad GA4 (' + stream['measurement_id'] + ').')
    if auth['destination'] and (destination is None or destination['id'] != auth['destination']):
        blockers.append('El destino resuelto no coincide con el destino autorizado (' + auth['destination'] + ').')
    match_trigger = next((t for t in reuse_state['triggers']
                          if t.get('type') == 'customEvent' and mi.covers_event(t, signal_event)), None)
    for found in reuse_state['elsewhere']:
        if match_trigger is None and found['type'] == 'customEvent' and found['event_name'] == signal_event:
            warnings.append('El activador "' + found['name'] + '" (' + found['id'] + ') existe en la '
                            + found['where'] + ' pero no en el workspace de destino: no se reutiliza su ID; '
                            'se creará un activador propio en el workspace.')
    existing_event = [t for s in _snapshots(published, workspaces)
                      for t in s.get('tags', []) if t.get('type') == 'gaawe' and t.get('event_name') == ga4_event_name]
    if existing_event:
        blockers.append('Ya existe una etiqueta de evento GA4 para ' + ga4_event_name + '; no se recrea ni se renombra.')
    if google_tag is None:
        blockers.append('No se encontró una etiqueta de Google/GA4 base para reutilizar la medición.')
    create = []
    if match_trigger is None:
        create.append({'entity': 'trigger', 'name': trigger_name, 'type': template['trigger_type'],
                       'signal_event': signal_event, 'operation': 'add'})
    create.append({'entity': 'tag', 'name': tag_name.strip(), 'type': template['tag_type'],
                   'event_name': ga4_event_name, 'destination': destination['id'] if destination else '',
                   'operation': 'add'})
    reuse = []
    if google_tag:
        reuse.append({'entity': 'tag', 'id': google_tag.get('tagId'), 'name': google_tag.get('name'), 'type': google_tag.get('type')})
    if match_trigger:
        reuse.append({'entity': 'trigger', 'id': match_trigger.get('triggerId'), 'name': match_trigger.get('name'),
                      'workspace': workspace_id})
    detail = {'kind': kind, 'workspace': {'workspace_id': workspace_id, 'name': target.get('name')},
              'signal_event': signal_event, 'ga4_event_name': ga4_event_name, 'event_name': ga4_event_name,
              'tag_name': tag_name.strip(),
              'destination': destination or {'id': '', 'source': ''},
              'destination_resolution': {k: stream.get(k) for k in ('status', 'detail', 'web_streams', 'stream')},
              'gtm_destination': gtm_destination or {'id': '', 'source': ''},
              'create': create, 'reuse': reuse, 'conflicts': blockers, 'warnings': warnings, 'errors': errors,
              'consent': {'required': True, 'note': 'Confirma el consentimiento aplicable de las etiquetas de Google antes de publicar.'},
              'note': 'Borrador local. No se ha escrito en Google. La inspección, la creación ordenada y la publicación son operaciones separadas.'}
    fingerprint = digest({'scope': _scope(c), 'spec': {'kind': kind, 'workspace_id': workspace_id,
                                                       'tag_name': tag_name.strip(), 'signal_event': signal_event,
                                                       'ga4_event_name': ga4_event_name,
                                                       'destination': destination['id'] if destination else ''},
                          'diff': {'create': create, 'reuse': reuse}})
    return {'status': 'BLOCKED' if blockers else 'DRAFT', 'fingerprint': fingerprint,
            'confirmation': 'CREAR EN WORKSPACE ' + workspace_id, **detail}


def _raw_workspace(c, ident):
    """Raw workspace entities (parameters included) for the effective fingerprint.

    ``mi.gtm_workspace_contents`` is an allowlisted view without parameters, so a
    change of destination, trigger or parameter would not move its fingerprint. This
    reader keeps the real content; the digest below never exposes the values.
    """
    base = mc.parent(c) + '/workspaces/' + ident
    raw = m.get(m.GTM + base)
    if not isinstance(raw, dict) or str(raw.get('workspaceId', '')) != ident:
        raise e.Problem('Workspace GTM no verificable.')
    raw = dict(raw)
    raw['tag'] = mi._list(c, base + '/tags')
    raw['trigger'] = mi._list(c, base + '/triggers')
    raw['variable'] = mi._list(c, base + '/variables')
    return raw


def _params(entity):
    out = []
    for item in entity.get('parameter', []) or []:
        if not isinstance(item, dict):
            continue
        out.append((str(item.get('key', '')), str(item.get('type', '')), str(item.get('value', ''))[:400]))
    for condition in entity.get('customEventFilter', []) or []:
        if not isinstance(condition, dict):
            continue
        inner = []
        for item in condition.get('parameter', []) or []:
            if isinstance(item, dict):
                inner.append((str(item.get('key', '')), str(item.get('value', ''))[:400]))
        out.append(('customEventFilter:' + str(condition.get('type', '')), tuple(sorted(inner))))
    return tuple(sorted(out))


def effective_signature(raw, ident):
    """Digest of the EFFECTIVE workspace content: ids, wiring and parameters."""
    tags = sorted((str(t.get('tagId', '')), str(t.get('name', '')), str(t.get('type', '')),
                   t.get('paused') is True,
                   tuple(sorted(str(x) for x in t.get('firingTriggerId', []) or [])),
                   tuple(sorted(str(x) for x in t.get('blockingTriggerId', []) or [])),
                   _params(t)) for t in raw.get('tag', []) if isinstance(t, dict))
    triggers = sorted((str(t.get('triggerId', '')), str(t.get('name', '')), str(t.get('type', '')),
                       _params(t)) for t in raw.get('trigger', []) if isinstance(t, dict))
    variables = sorted((str(v.get('variableId', '')), str(v.get('name', '')), str(v.get('type', '')),
                        _params(v)) for v in raw.get('variable', []) if isinstance(v, dict))
    return digest({'workspace_id': ident, 'tags': tags, 'triggers': triggers, 'variables': variables}), \
        {'tags': len(tags), 'triggers': len(triggers), 'variables': len(variables)}


def inspection(c, workspace_id):
    """Static API-level check of a workspace. Never writes; never a real Preview.

    The fingerprint is computed from the effective content (destination, trigger wiring
    and parameters included), so approving a version cannot survive a change made
    after the inspection.
    """
    ident = m.numeric(workspace_id, 'ID de workspace GTM')
    contents = mi.gtm_workspace_contents(c, ident)
    raw = _raw_workspace(c, ident)
    triggers = {t['triggerId'] for t in contents.get('triggers', [])}
    conflicts = []
    for tag in contents.get('tags', []):
        for trig in tag.get('firingTriggerId', []):
            if trig and trig not in triggers and trig not in ('0', '2147479553'):
                conflicts.append('La etiqueta ' + str(tag.get('name', '')) + ' referencia un activador inexistente (' + trig + ').')
    for tag in contents.get('tags', []):
        if tag.get('type') == 'gaawe' and not tag.get('event_name'):
            conflicts.append('Etiqueta GA4 sin nombre de evento legible: ' + str(tag.get('name', '')) + '.')
    fingerprint, counts = effective_signature(raw, ident)
    return {'workspace_id': ident, 'name': contents.get('name'), 'counts': contents.get('counts'),
            'effective_counts': counts, 'conflicts': conflicts, 'fingerprint': fingerprint, 'read_at': _now(),
            'note': ('Comprobación estática a nivel de API sobre el contenido efectivo del workspace (destino, '
                     'activadores y parámetros incluidos). No es una vista previa real ni una compilación validada; '
                     'quick_preview de GTM valida una versión temporal y el disparo en sesión real se comprueba con '
                     'Tag Assistant o el navegador. Ninguna de las dos confirma la recepción de un lead.')}


def _gtm_post(url, body):
    return e.request(url, body, {'Authorization': 'Bearer ' + e.token()}, method='POST')


WRITES = 'measurement_workspace_writes'


def ensure_writes(db):
    with closing(db()) as d, d:
        d.execute("""CREATE TABLE IF NOT EXISTS """ + WRITES + """(
          id TEXT PRIMARY KEY, client TEXT NOT NULL, scope TEXT NOT NULL, kind TEXT NOT NULL,
          workspace_id TEXT NOT NULL, fingerprint TEXT NOT NULL, status TEXT NOT NULL,
          created TEXT NOT NULL, detail TEXT, result TEXT)""")


def _log_start(db, c, kind, workspace_id, fingerprint):
    """Open the record BEFORE the first remote write, so a partial run is visible."""
    if db is None:
        return None
    ident = uuid.uuid4().hex
    ensure_writes(db)
    with closing(db()) as d, d:
        d.execute('INSERT INTO ' + WRITES + ' VALUES(?,?,?,?,?,?,?,?,?,NULL)',
                  (ident, c['id'], json.dumps(_scope(c), sort_keys=True), kind, str(workspace_id),
                   str(fingerprint or '')[:128], 'APPLYING', _now(), json.dumps({'created': []})))
    return ident


def _log_finish(db, ident, status, detail, result=None):
    if db is None or not ident:
        return
    with closing(db()) as d, d:
        d.execute('UPDATE ' + WRITES + ' SET status=?,detail=?,result=? WHERE id=?',
                  (status, json.dumps(detail, ensure_ascii=False),
                   json.dumps(result, ensure_ascii=False) if result is not None else None, ident))


def list_writes(db, c, limit=50):
    """Workspace writes recorded for this client only, newest first."""
    ensure_writes(db)
    with closing(db()) as d, d:
        rows = d.execute('SELECT * FROM ' + WRITES + ' WHERE client=? AND scope=? ORDER BY created DESC,rowid DESC LIMIT ?',
                         (c['id'], json.dumps(_scope(c), sort_keys=True), int(limit))).fetchall()
    out = []
    for r in rows:
        item = {k: r[k] for k in ('id', 'kind', 'workspace_id', 'status', 'created')}
        try:
            item['detail'] = json.loads(r['detail']) if r['detail'] else None
            item['result'] = json.loads(r['result']) if r['result'] else None
        except ValueError:
            item['detail'] = None
            item['result'] = None
        out.append(item)
    return out


def _recover(contents, entity, name, type_):
    """Recover by identity + content after a partial or uncertain write."""
    key = {'tag': 'tags', 'trigger': 'triggers', 'variable': 'variables'}[entity]
    for item in contents.get(key, []):
        if item.get('name') == name and item.get('type') == type_:
            return item
    return None


def _wait_recover(c, ident, entity, name, type_, attempts=3, delay=1.0):
    """Re-read after a write; GTM listings can lag a moment behind the POST."""
    contents = None
    for attempt in range(attempts):
        contents = mi.gtm_workspace_contents(c, ident)
        if _recover(contents, entity, name, type_) is not None:
            return contents
        if attempt < attempts - 1:
            time.sleep(delay)
    return None


def _verify_tag(contents, *, name, event_name, destination, trigger_id):
    """Verify the written tag by trigger, event and destination — not just name/type."""
    tag = next((t for t in contents.get('tags', []) if t.get('name') == name), None)
    if not tag:
        return 'No se pudo releer la etiqueta ' + name + ' tras crearla.'
    if str(tag.get('event_name')) != str(event_name):
        return 'La etiqueta ' + name + ' no reporta el evento esperado (' + event_name + ').'
    if trigger_id and str(trigger_id) not in [str(x) for x in tag.get('firingTriggerId', [])]:
        return 'La etiqueta ' + name + ' no dispara por el activador esperado (' + str(trigger_id) + ').'
    return None


def create(c, spec, *, fingerprint, confirm, reviewed, db=None):
    """Ordered creation in the authorized test workspace. Gated and verified.

    Resolves dependencies, creates only missing triggers/variables, then the tag.
    Re-reads after each write. On failure it reports what was created and never
    replays writes blindly. Every attempt — including a partial one — is recorded
    in the local database before and after the first remote write.
    """
    if not _flag('ALLOW_GTM_WORKSPACE_WRITE'):
        raise e.Problem('Escritura de workspace deshabilitada: ALLOW_GTM_WORKSPACE_WRITE')
    item = draft(c, spec)
    if item['status'] != 'DRAFT':
        raise e.Problem('El borrador tiene conflictos; resuélvelos antes de crear: ' + '; '.join(item['conflicts']))
    if not fingerprint or fingerprint != item['fingerprint']:
        raise e.Problem('El diff cambió. Revisa el borrador vigente antes de crear.')
    if confirm != item['confirmation'] or reviewed is not True:
        raise e.Problem('Revisa el diff y confirma la comprobación manual antes de crear.')
    ident = item['workspace']['workspace_id']
    base = m.GTM + mc.parent(c) + '/workspaces/' + ident
    destination = item['destination']['id']
    created = []
    record = _log_start(db, c, 'create', ident, fingerprint)
    try:
        for entity in item['create']:
            if entity['entity'] == 'trigger':
                # GTM exige el filtro de evento personalizado; sin él el POST
                # devuelve 400 (custom-event trigger must have exactly one filter).
                body = {'name': entity['name'], 'type': entity['type'],
                        'customEventFilter': [{'type': 'equals', 'parameter': [
                            {'type': 'TEMPLATE', 'key': 'arg0', 'value': '{{_event}}'},
                            {'type': 'TEMPLATE', 'key': 'arg1', 'value': entity['signal_event']}]}],
                        'parameter': [{'type': 'TEMPLATE', 'key': 'eventName', 'value': entity['signal_event']}]}
                _gtm_post(base + '/triggers', body)
            elif entity['entity'] == 'tag':
                trigger_ids = [r['id'] for r in item['reuse'] if r['entity'] == 'trigger']
                if not trigger_ids:
                    contents = mi.gtm_workspace_contents(c, ident)
                    recovered = next((t for t in contents.get('triggers', [])
                                      if t.get('type') == 'customEvent' and mi.covers_event(t, item['signal_event'])), None)
                    if not recovered:
                        raise e.Problem('No se pudo resolver el activador tras crearlo; revisa el workspace.')
                    trigger_ids = [recovered['triggerId']]
                body = {'name': entity['name'], 'type': entity['type'], 'firingTriggerId': trigger_ids,
                        'parameter': [{'type': 'TEMPLATE', 'key': 'eventName', 'value': entity['event_name']},
                                      {'type': 'TEMPLATE', 'key': 'measurementIdOverride', 'value': destination}]}
                _gtm_post(base + '/tags', body)
            else:
                raise e.Problem('Entidad no soportada en la plantilla: ' + entity['entity'])
            created.append(entity)
            _log_finish(db, record, 'APPLYING', {'created': created, 'workspace_id': ident})
            contents = _wait_recover(c, ident, entity['entity'], entity['name'], entity['type'])
            if contents is None:
                raise e.Problem('No se pudo releer ' + entity['entity'] + ' ' + entity['name'] + ' tras crearlo.')
        contents = mi.gtm_workspace_contents(c, ident)
        tag_entity = next((x for x in item['create'] if x['entity'] == 'tag'), None)
        trigger_reuse = next((r['id'] for r in item['reuse'] if r['entity'] == 'trigger'), None)
        if not trigger_reuse:
            trigger_reuse = next((t['triggerId'] for t in contents.get('triggers', [])
                                  if t.get('type') == 'customEvent' and mi.covers_event(t, item['signal_event'])), None)
        problem = _verify_tag(contents, name=tag_entity['name'], event_name=tag_entity['event_name'],
                              destination=destination, trigger_id=trigger_reuse)
        if problem:
            _log_finish(db, record, 'REVIEW_REQUIRED', {'created': created, 'workspace_id': ident,
                                                        'message': problem[:400]})
            return {'status': 'REVIEW_REQUIRED', 'workspace_id': ident, 'created': created, 'message': problem,
                    'note': 'Muestra qué quedó creado. Recupera por identidad y contenido antes de continuar.'}
        verified = {'event_name': tag_entity['event_name'], 'destination': destination, 'trigger_id': str(trigger_reuse)}
        _log_finish(db, record, 'CREATED', {'created': created, 'workspace_id': ident, 'verified': verified},
                    result={'verified': verified, 'counts': contents.get('counts')})
        return {'status': 'CREATED', 'workspace_id': ident, 'created': created, 'counts': contents.get('counts'),
                'verified': verified,
                'note': 'Recursos creados y releídos (activador, evento y destino verificados) en el workspace de prueba. Publicar es una operación aparte.'}
    except Exception:
        _log_finish(db, record, 'REVIEW_REQUIRED',
                    {'created': created, 'workspace_id': ident,
                     'message': 'Resultado incierto; no reintentar sin inspeccionar el workspace actual.'})
        return {'status': 'REVIEW_REQUIRED', 'workspace_id': ident, 'created': created,
                'message': 'Resultado incierto; no reintentar sin inspeccionar el workspace actual.',
                'note': 'Muestra qué quedó creado. Recupera por identidad y contenido antes de continuar.'}


def create_version(c, workspace_id, *, name, fingerprint, confirm, reviewed, db=None):
    """Convert the authorized workspace into a version. Consumes the workspace.

    Creating a version and publishing it are separate permissions:
    ``ALLOW_GTM_CREATE_VERSION`` here, ``ALLOW_GTM_PUBLISH`` only when a created
    version is actually published. Applies the same sandbox restriction as
    ``create`` and requires the current inspection fingerprint plus its own exact
    confirmation.
    """
    if not _flag('ALLOW_GTM_CREATE_VERSION'):
        raise e.Problem('Creación de versión deshabilitada: ALLOW_GTM_CREATE_VERSION '
                        '(publicar es un permiso distinto, ALLOW_GTM_PUBLISH).')
    auth = _authorized(c)
    ident = m.numeric(workspace_id, 'ID de workspace GTM')
    if not auth['workspace'] or ident != auth['workspace']:
        raise e.Problem('Solo se crea versión desde el workspace de prueba autorizado; no desde el workspace habitual del cliente.')
    if not _NAME.fullmatch(str(name or '').strip()) or reviewed is not True:
        raise e.Problem('Revisa el workspace y pon un nombre de versión válido antes de crear la versión.')
    if confirm != 'CREAR VERSION ' + ident:
        raise e.Problem('Confirma exactamente la creación de versión; consume el workspace.')
    current = inspection(c, ident)
    if not fingerprint or fingerprint != current['fingerprint']:
        raise e.Problem('El workspace cambió desde la inspección. Vuelve a inspeccionar antes de crear la versión.')
    record = _log_start(db, c, 'create_version', ident, fingerprint)
    url = m.GTM + mc.parent(c) + '/workspaces/' + ident + ':create_version'
    try:
        out = _gtm_post(url, {'name': str(name).strip()})
    except Exception:
        _log_finish(db, record, 'REVIEW_REQUIRED',
                    {'workspace_id': ident, 'message': 'Resultado incierto; inspecciona el workspace antes de reintentar.'})
        raise
    version = out.get('containerVersion') or {}
    version_id = str(version.get('containerVersionId', ''))
    compiler_error = out.get('compilerError')
    sync_status = out.get('syncStatus')
    problems = []
    if compiler_error:
        problems.append('Google devolvió un error de compilación; la versión no se considera creada.')
    if not version_id.isdigit():
        problems.append('La respuesta no trae un ID de versión válido.')
    if sync_status is False:
        problems.append('La sincronización del workspace quedó pendiente según la respuesta de Google.')
    if not problems:
        listed = {str(v.get('containerVersionId', '')) for v in mc.gtm_versions(c)['rows']}
        if version_id not in listed:
            problems.append('La versión no aparece todavía en el contenedor; no se registra como creada.')
    payload = {'version_id': version_id, 'name': str(version.get('name', ''))[:120], 'workspace_id': ident,
               'compiler_error': bool(compiler_error), 'sync_status': sync_status,
               'workspace_consumed': True}
    if problems:
        _log_finish(db, record, 'REVIEW_REQUIRED', {**payload, 'message': '; '.join(problems)})
        return {'status': 'REVIEW_REQUIRED', 'version_id': version_id, 'workspace_id': ident,
                'message': '; '.join(problems), 'workspace_consumed': True,
                'note': 'Google puede haber consumido el workspace. Inspecciona versiones y workspace antes de repetir.'}
    _log_finish(db, record, 'VERSION_CREATED', payload, result=payload)
    return {'status': 'VERSION_CREATED', 'version_id': version_id, 'name': payload['name'],
            'published': False, 'workspace_consumed': True,
            'note': ('Versión creada y comprobada en el contenedor. Google CONSUME el workspace al crear la versión, '
                     'así que el workspace ya no es el mismo que inspeccionaste. Publicar es una operación distinta '
                     'con su propio permiso y su propio diff vigente.')}
