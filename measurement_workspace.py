"""Guided GTM workspace editor: typed templates, local draft, gated creation.

The application — not the model — decides which mutations are authorized. Only a
narrow, typed template is supported: a GA4 event tag fired by an existing success
signal, reusing the Google tag and compatible variables. There is no arbitrary
destination, no AI-generated custom code and no generic deletion.

Writes go only to an explicitly authorized *test* workspace, gated by a separate
application permission (``ALLOW_GTM_WORKSPACE_WRITE``, off by default) and the
persistent runtime control. Creating a version and publishing are distinct,
separately gated operations; publishing reuses ``measurement_changes``.
"""
import hashlib
import json
import re
from datetime import datetime, timezone

import engine as e
import measurement as m
import measurement_changes as mc
import measurement_inventory as mi

ALLOWED_TAG_TYPES = {'gaawe', 'googtag', 'gaawc'}
ALLOWED_TRIGGER_TYPES = {'customEvent', 'pageview', 'domReady', 'windowLoaded'}
SUCCESS_SIGNALS = {'lead_form_success', 'form_submit_success', 'contact_form_success',
                   'booking_confirmed', 'appointment_booked', 'generate_lead'}
_EVENT = re.compile(r'^[a-z][a-z0-9_]{1,40}$')
_NAME = re.compile(r'^[^\x00-\x1f]{1,120}$')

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
    """Separate, off-by-default permissions per operation."""
    return {'workspace_write': _flag('ALLOW_GTM_WORKSPACE_WRITE'),
            'publish': _flag('ALLOW_GTM_PUBLISH'),
            'test_workspace': str(c.get('gtm_test_workspace', '')),
            'note': ('Editar un workspace y publicar son permisos distintos. La creación de versión consume el workspace; '
                     'no se escribe en el workspace habitual del cliente.')}


def _scope(c):
    return {'customer': e.customer(c), 'gtm_account': str(c.get('gtm_account', '')),
            'gtm_container': str(c.get('gtm_container', '')), 'ga4': str(c.get('ga4_property', ''))}


def _target_workspace(c, spec):
    ident = m.numeric(spec.get('workspace_id', ''), 'ID de workspace GTM')
    declared = str(c.get('gtm_test_workspace', ''))
    if declared:
        if ident != declared:
            raise e.Problem('Solo se edita el workspace de prueba declarado para esta tarea; no el workspace habitual del cliente.')
    elif spec.get('authorized') is not True:
        raise e.Problem('Declara el workspace de prueba autorizado (configura gtm_test_workspace o marca la autorización explícita).')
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


def _find_reuse(published, workspaces, workspace_id):
    tags = [t for s in ([published] + workspaces if published else workspaces) if s for t in s.get('tags', [])]
    triggers = [t for s in ([published] + workspaces if published else workspaces) if s for t in s.get('triggers', [])]
    google_tag = next((t for t in tags if t.get('type') in ('googtag', 'gaawc')), None)
    target = next((s for s in workspaces if s.get('workspace_id') == workspace_id), None)
    return google_tag, triggers, target


def draft(c, spec):
    """Local draft only. Validate container, detect duplicates, show the diff.

    No write of any kind happens here, not even in a test workspace.
    """
    spec = spec or {}
    kind = spec.get('kind', 'ga4_event_from_success')
    if kind not in TEMPLATES:
        raise e.Problem('Plantilla no soportada.')
    template = TEMPLATES[kind]
    workspace_id = _target_workspace(c, spec)
    tag_name = spec.get('tag_name', '')
    event_name = spec.get('event_name', '')
    trigger_name = spec.get('trigger_name') or ('Evento: ' + event_name)
    if not isinstance(tag_name, str) or not _NAME.fullmatch(tag_name.strip()):
        raise e.Problem('Nombre de etiqueta inválido (1-120 caracteres sin saltos).')
    if not isinstance(event_name, str) or not _EVENT.fullmatch(event_name.strip()):
        raise e.Problem('Nombre de evento inválido: usa minúsculas, dígitos y guion bajo; nunca datos personales.')
    if spec.get('trigger_event') not in (None, event_name):
        raise e.Problem('El activador debe coincidir exactamente con el evento de éxito.')
    published, workspaces, errors = _existing(c)
    google_tag, triggers, target = _find_reuse(published, workspaces, workspace_id)
    if target is None:
        raise e.Problem('El workspace de prueba indicado no existe en el contenedor.')
    blockers = []
    if errors.get('published'):
        blockers.append('Inventario publicado incompleto; no se puede comparar de forma fiable.')
    match_trigger = next((t for t in triggers if t.get('type') == 'customEvent' and t.get('event_name') == event_name), None)
    existing_event = [t for s in ([published] + workspaces if published else workspaces) if s
                      for t in s.get('tags', []) if t.get('type') == 'gaawe' and t.get('event_name') == event_name]
    if existing_event:
        blockers.append('Ya existe una etiqueta de evento GA4 para ' + event_name + '; revisa antes de duplicar.')
    if google_tag is None:
        blockers.append('No se encontró una etiqueta de Google/GA4 base para reutilizar la medición.')
    create = []
    if match_trigger is None:
        create.append({'entity': 'trigger', 'name': trigger_name, 'type': template['trigger_type'],
                       'event_name': event_name, 'operation': 'add'})
    create.append({'entity': 'tag', 'name': tag_name.strip(), 'type': template['tag_type'],
                   'event_name': event_name, 'operation': 'add'})
    reuse = []
    if google_tag:
        reuse.append({'entity': 'tag', 'id': google_tag.get('tagId'), 'name': google_tag.get('name'), 'type': google_tag.get('type')})
    if match_trigger:
        reuse.append({'entity': 'trigger', 'id': match_trigger.get('triggerId'), 'name': match_trigger.get('name')})
    detail = {'kind': kind, 'workspace': {'workspace_id': workspace_id, 'name': target.get('name')},
              'event_name': event_name, 'tag_name': tag_name.strip(),
              'create': create, 'reuse': reuse, 'conflicts': blockers, 'errors': errors,
              'consent': {'required': True, 'note': 'Confirma el consentimiento aplicable de las etiquetas de Google antes de publicar.'},
              'note': 'Borrador local. No se ha escrito en Google. La creación ordenada y la publicación son operaciones separadas.'}
    fingerprint = digest({'scope': _scope(c), 'spec': {'kind': kind, 'workspace_id': workspace_id,
                                                       'tag_name': tag_name.strip(), 'event_name': event_name},
                          'diff': {'create': create, 'reuse': reuse}})
    return {'status': 'BLOCKED' if blockers else 'DRAFT', 'fingerprint': fingerprint,
            'confirmation': 'CREAR EN WORKSPACE ' + workspace_id, **detail}


def preview(c, workspace_id):
    """Re-read the workspace and report compilation/sync conflicts. Never writes."""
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
    return {'workspace_id': ident, 'name': contents.get('name'), 'counts': contents.get('counts'),
            'conflicts': conflicts, 'read_at': _now(),
            'note': ('Comprobación a nivel de API. Una vista previa o una etiqueta disparada no confirman la recepción '
                     'de un lead; la vista previa real se realiza en la consola de Google Tag Manager.')}


def _gtm_post(url, body):
    return e.request(url, body, {'Authorization': 'Bearer ' + e.token()}, method='POST')


def _recover(contents, entity, name, type_):
    """Recover by identity + content after a partial or uncertain write."""
    key = {'tag': 'tags', 'trigger': 'triggers', 'variable': 'variables'}[entity]
    for item in contents.get(key, []):
        if item.get('name') == name and item.get('type') == type_:
            return item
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
    created = []
    try:
        for entity in item['create']:
            if entity['entity'] == 'trigger':
                body = {'name': entity['name'], 'type': entity['type'],
                        'parameter': [{'type': 'TEMPLATE', 'key': 'eventName', 'value': entity['event_name']}]}
                _gtm_post(base + '/triggers', body)
            elif entity['entity'] == 'tag':
                trigger_ids = [r['id'] for r in item['reuse'] if r['entity'] == 'trigger']
                if not trigger_ids:
                    contents = mi.gtm_workspace_contents(c, ident)
                    recovered = _recover(contents, 'trigger', entity.get('trigger_name', ''), 'customEvent') or \
                        next((t for t in contents.get('triggers', []) if t.get('event_name') == entity['event_name']), None)
                    if not recovered:
                        raise e.Problem('No se pudo resolver el activador tras crearlo; revisa el workspace.')
                    trigger_ids = [recovered['triggerId']]
                body = {'name': entity['name'], 'type': entity['type'], 'firingTriggerId': trigger_ids,
                        'parameter': [{'type': 'TEMPLATE', 'key': 'eventName', 'value': entity['event_name']}]}
                _gtm_post(base + '/tags', body)
            else:
                raise e.Problem('Entidad no soportada en la plantilla: ' + entity['entity'])
            created.append(entity)
            contents = mi.gtm_workspace_contents(c, ident)
            if _recover(contents, entity['entity'], entity['name'], entity['type']) is None:
                raise e.Problem('No se pudo releer ' + entity['entity'] + ' ' + entity['name'] + ' tras crearlo.')
        contents = mi.gtm_workspace_contents(c, ident)
        return {'status': 'CREATED', 'workspace_id': ident, 'created': created, 'counts': contents.get('counts'),
                'note': 'Recursos creados y releídos en el workspace de prueba. Publicar es una operación aparte.'}
    except Exception:
        return {'status': 'REVIEW_REQUIRED', 'workspace_id': ident, 'created': created,
                'message': 'Resultado incierto; no reintentar sin inspeccionar el workspace actual.',
                'note': 'Muestra qué quedó creado. Recupera por identidad y contenido antes de continuar.'}


def create_version(c, workspace_id, *, name, confirm, reviewed):
    """Convert the workspace into a version. Consumes the workspace; separately gated."""
    if not _flag('ALLOW_GTM_PUBLISH'):
        raise e.Problem('Creación de versión deshabilitada: ALLOW_GTM_PUBLISH')
    ident = m.numeric(workspace_id, 'ID de workspace GTM')
    if not _NAME.fullmatch(str(name or '').strip()) or reviewed is not True:
        raise e.Problem('Revisa el workspace y pon un nombre de versión válido antes de crear la versión.')
    if confirm != 'CREAR VERSION ' + ident:
        raise e.Problem('Confirma exactamente la creación de versión; consume el workspace.')
    url = m.GTM + mc.parent(c) + '/workspaces/' + ident + ':create_version'
    out = _gtm_post(url, {'name': str(name).strip()})
    version = out.get('containerVersion', {})
    return {'status': 'VERSION_CREATED', 'version_id': str(version.get('containerVersionId', '')),
            'name': str(version.get('name', ''))[:120],
            'note': 'Versión creada; NO publicada. Publicar es una operación distinta con su propio permiso y diff vigente.'}
