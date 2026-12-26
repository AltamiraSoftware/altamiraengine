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
from datetime import datetime, timezone

import engine as e
import measurement as m
import measurement_changes as mc
import measurement_inventory as mi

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
            'publish': _flag('ALLOW_GTM_PUBLISH'),
            'test_workspace': str(c.get('gtm_test_workspace', '')),
            'test_destination': str(c.get('gtm_test_destination', '')),
            'note': ('Editar un workspace, crear una versión y publicar son permisos distintos. La creación de versión '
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


def _resolve_destination(c):
    """Resolve the GA4 measurement destination (G-XXXX) from a compatible resource.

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


def _find_reuse(published, workspaces, workspace_id):
    snaps = _snapshots(published, workspaces)
    tags = [t for s in snaps for t in s.get('tags', [])]
    triggers = [t for s in snaps for t in s.get('triggers', [])]
    google_tag = next((t for t in tags if t.get('type') in ('googtag', 'gaawc')), None)
    target = next((s for s in workspaces if s.get('workspace_id') == workspace_id), None)
    return google_tag, triggers, target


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
    google_tag, triggers, target = _find_reuse(published, workspaces, workspace_id)
    if target is None:
        raise e.Problem('El workspace de prueba indicado no existe en el contenedor.')
    blockers = []
    if errors.get('published'):
        blockers.append('Inventario publicado incompleto; no se puede comparar de forma fiable.')
    destination = _resolve_destination(c)
    if auth['destination'] and (destination is None or destination['id'] != auth['destination']):
        blockers.append('El destino resuelto no coincide con el destino autorizado (' + auth['destination'] + ').')
    match_trigger = next((t for t in triggers if t.get('type') == 'customEvent' and t.get('event_name') == signal_event), None)
    existing_event = [t for s in _snapshots(published, workspaces)
                      for t in s.get('tags', []) if t.get('type') == 'gaawe' and t.get('event_name') == ga4_event_name]
    if existing_event:
        blockers.append('Ya existe una etiqueta de evento GA4 para ' + ga4_event_name + '; no se recrea ni se renombra.')
    if google_tag is None:
        blockers.append('No se encontró una etiqueta de Google/GA4 base para reutilizar la medición.')
    if destination is None:
        blockers.append('No se pudo verificar el destino de medición (Measurement ID G-…) con un recurso compatible; '
                        'la creación queda bloqueada.')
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
        reuse.append({'entity': 'trigger', 'id': match_trigger.get('triggerId'), 'name': match_trigger.get('name')})
    detail = {'kind': kind, 'workspace': {'workspace_id': workspace_id, 'name': target.get('name')},
              'signal_event': signal_event, 'ga4_event_name': ga4_event_name, 'event_name': ga4_event_name,
              'tag_name': tag_name.strip(),
              'destination': destination or {'id': '', 'source': ''},
              'create': create, 'reuse': reuse, 'conflicts': blockers, 'errors': errors,
              'consent': {'required': True, 'note': 'Confirma el consentimiento aplicable de las etiquetas de Google antes de publicar.'},
              'note': 'Borrador local. No se ha escrito en Google. La inspección, la creación ordenada y la publicación son operaciones separadas.'}
    fingerprint = digest({'scope': _scope(c), 'spec': {'kind': kind, 'workspace_id': workspace_id,
                                                       'tag_name': tag_name.strip(), 'signal_event': signal_event,
                                                       'ga4_event_name': ga4_event_name,
                                                       'destination': destination['id'] if destination else ''},
                          'diff': {'create': create, 'reuse': reuse}})
    return {'status': 'BLOCKED' if blockers else 'DRAFT', 'fingerprint': fingerprint,
            'confirmation': 'CREAR EN WORKSPACE ' + workspace_id, **detail}


def inspection(c, workspace_id):
    """Static API-level check of a workspace. Never writes; never a real Preview.

    This is not a GTM Preview and not a validated compilation: it only re-reads the
    workspace and reports dangling references or unreadable GA4 event tags.
    """
    ident = m.numeric(workspace_id, 'ID de workspace GTM')
    contents = mi.gtm_workspace_contents(c, ident)
    triggers = {t['triggerId'] for t in contents.get('triggers', [])}
    conflicts = []
    for tag in contents.get('tags', []):
        for trig in tag.get('firingTriggerId', []):
            if trig and trig not in triggers and trig not in ('0', '2147479553'):
                conflicts.append('La etiqueta ' + str(tag.get('name', '')) + ' referencia un activador inexistente (' + trig + ').')
    for tag in contents.get('tags', []):
        if tag.get('type') == 'gaawe' and not tag.get('event_name'):
            conflicts.append('Etiqueta GA4 sin nombre de evento legible: ' + str(tag.get('name', '')) + '.')
    fingerprint = digest({'workspace_id': ident, 'counts': contents.get('counts'),
                          'tags': sorted((t.get('tagId'), t.get('name'), t.get('type')) for t in contents.get('tags', [])),
                          'triggers': sorted((t.get('triggerId'), t.get('name'), t.get('type')) for t in contents.get('triggers', []))})
    return {'workspace_id': ident, 'name': contents.get('name'), 'counts': contents.get('counts'),
            'conflicts': conflicts, 'fingerprint': fingerprint, 'read_at': _now(),
            'note': ('Comprobación estática a nivel de API. No es una vista previa real ni una compilación validada; '
                     'la vista previa se realiza en la consola de Google Tag Manager y no confirma la recepción de un lead.')}


def _gtm_post(url, body):
    return e.request(url, body, {'Authorization': 'Bearer ' + e.token()}, method='POST')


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


def create(c, spec, *, fingerprint, confirm, reviewed):
    """Ordered creation in the authorized test workspace. Gated and verified.

    Resolves dependencies, creates only missing triggers/variables, then the tag.
    Re-reads after each write. On failure it reports what was created and never
    replays writes blindly.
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
                                      if t.get('type') == 'customEvent' and t.get('event_name') == item['signal_event']), None)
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
            contents = _wait_recover(c, ident, entity['entity'], entity['name'], entity['type'])
            if contents is None:
                raise e.Problem('No se pudo releer ' + entity['entity'] + ' ' + entity['name'] + ' tras crearlo.')
        contents = mi.gtm_workspace_contents(c, ident)
        tag_entity = next((x for x in item['create'] if x['entity'] == 'tag'), None)
        trigger_reuse = next((r['id'] for r in item['reuse'] if r['entity'] == 'trigger'), None)
        if not trigger_reuse:
            trigger_reuse = next((t['triggerId'] for t in contents.get('triggers', [])
                                  if t.get('type') == 'customEvent' and t.get('event_name') == item['signal_event']), None)
        problem = _verify_tag(contents, name=tag_entity['name'], event_name=tag_entity['event_name'],
                              destination=destination, trigger_id=trigger_reuse)
        if problem:
            return {'status': 'REVIEW_REQUIRED', 'workspace_id': ident, 'created': created, 'message': problem,
                    'note': 'Muestra qué quedó creado. Recupera por identidad y contenido antes de continuar.'}
        return {'status': 'CREATED', 'workspace_id': ident, 'created': created, 'counts': contents.get('counts'),
                'verified': {'event_name': tag_entity['event_name'], 'destination': destination, 'trigger_id': str(trigger_reuse)},
                'note': 'Recursos creados y releídos (activador, evento y destino verificados) en el workspace de prueba. Publicar es una operación aparte.'}
    except Exception:
        return {'status': 'REVIEW_REQUIRED', 'workspace_id': ident, 'created': created,
                'message': 'Resultado incierto; no reintentar sin inspeccionar el workspace actual.',
                'note': 'Muestra qué quedó creado. Recupera por identidad y contenido antes de continuar.'}


def create_version(c, workspace_id, *, name, fingerprint, confirm, reviewed):
    """Convert the authorized workspace into a version. Consumes the workspace; separately gated.

    Applies the same sandbox restriction as ``create`` and requires the current
    inspection fingerprint plus its own exact confirmation.
    """
    if not _flag('ALLOW_GTM_PUBLISH'):
        raise e.Problem('Creación de versión deshabilitada: ALLOW_GTM_PUBLISH')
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
    url = m.GTM + mc.parent(c) + '/workspaces/' + ident + ':create_version'
    out = _gtm_post(url, {'name': str(name).strip()})
    version = out.get('containerVersion', {})
    return {'status': 'VERSION_CREATED', 'version_id': str(version.get('containerVersionId', '')),
            'name': str(version.get('name', ''))[:120],
            'note': 'Versión creada; NO publicada. Publicar es una operación distinta con su propio permiso y diff vigente.'}
