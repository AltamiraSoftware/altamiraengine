"""Search campaign requests from evidence to preview, draft or a clear pending step.

Design and save run the same generator and the same checks; they only differ in the
last step. Follow-ups («guárdala», «continúa», a change) work on the stored piece,
never on what the model remembers. Nothing here validates or writes in Google Ads.
"""
import json
import re
from datetime import datetime, timedelta, timezone

from altamira.ads import ads_evidence as ae
from altamira.ads import campaign_builder as builder
from altamira.ads import draft_match
from altamira.ai import tasks
from altamira.core import engine as e
from altamira.evidence.context_service import sanitize
from altamira.evidence.evidence_flow import normalize

EVIDENCE_CHARS = 32000
FACT_CHARS = 12000
FRESH = timedelta(hours=24)
KIND = 'campaign'

_MAKE = r'(?:disena|crea|prepara|genera|monta|elabora|redacta|construye|haz|propon)\w*'
_NEW = re.compile(r'\b' + _MAKE + r'\s+(?:y\s+guarda\w*\s+)?(?:(?:un|el)\s+(?:borrador|diseno)\s+(?:de|para)\s+)?(?:una|otra)\s+(?:(?:nueva|primera|buena)\s+)?campana\b'
                  r'|\bdisena\w*\s+(?:la|mi|nuestra)\s+(?:(?:nueva|primera)\s+)?campana\b')
_OTHER_CHANNEL = re.compile(r'\bcampana\s+(?:de\s+|en\s+)?(?:video|youtube|display|shopping|performance max|pmax|demand gen|discovery|meta|facebook|instagram|tiktok|linkedin|email|correo)\b')
_POLITE = r'^\s*(?:(?:si|vale|ok|perfecto|adelante|por favor)[\s,.]+)*'
_IT = r'(?:\s+(?:la|el|esta|este|esa|ese))?(?:\s+(?:campana|diseno|vista previa|propuesta|borrador))?'
_COMMANDS = (
    ('save_new', re.compile(_POLITE + r'(?:guarda\w*|crea\w*)(?:\s+como)?(?:\s+(?:un|una|la|el))?(?:\s+(?:borrador|propuesta|campana))?\s+(?:nuev[oa]|aparte|distint[oa]|independiente)\W*$')),
    ('update', re.compile(_POLITE + r'(?:actualiza|revisa|sustituye|modifica)\w*\s+(?:el\s+|la\s+)?(?:borrador\s+|propuesta\s+)?(?:existente|anterior|que ya (?:existe|tengo))\W*$')),
    ('save', re.compile(_POLITE + r'guarda\w*' + _IT + r'(?:\s+como\s+(?:un\s+)?(?:borrador|propuesta))?(?:\s+por favor)?\W*$')),
    ('continue', re.compile(_POLITE + r'(?:continua|sigue|termina|completa|retoma|reintenta)\w*(?:\s+(?:con\s+)?(?:la|el|los|esta|este)\s+(?:campana|diseno|tarea|anuncios|propuesta|borrador|plan|analisis))?(?:\s+pendientes?)?\W*$')),
    ('discard', re.compile(_POLITE + r'(?:descarta|olvida|cancela)\w*(?:\s+(?:el|la|esta|este)\s+(?:diseno|vista previa|tarea))?(?:\s+pendiente)?\W*$')),
)
_CHANGE = re.compile(_POLITE + r'(?:cambia|sube|baja|anade|agrega|quita|elimina|ajusta|reduce|usa|pon|mejora|modifica|corrige|incluye|sustituye|reescribe|acorta)\w*\b')
_PART = re.compile(r'\b(?:presupuesto|cpc|pujas?|grupos?|keywords?|palabras?|terminos?|negativas?|landings?|urls?|nombre|servicios?|euros|objetivo|diseno|supuestos?)\b')
_ABOUT_DESIGN = re.compile(r'\b(?:el|del|al) diseno\b|\bla vista previa\b|\bcampana disenada\b')
_ADS_CHANGE = re.compile(r'\b(?:anuncios?|titular\w*|descripcion\w*|rsa|textos?|tono|copys?)\b')
FRESH_DRAFT = re.compile(r'\b(?:otro|nuevo)\s+borrador\b|\bborrador\s+(?:nuevo|aparte|distinto)\b|\botra\s+(?:propuesta|campana)\b|\bpropuesta\s+(?:nueva|aparte)\b')


def requested(text):
    n = normalize(text)
    return bool(_NEW.search(n)) and not _OTHER_CHANNEL.search(n)


def command(text, task, previous):
    """What a follow-up asks of the open task, or None when it is about something else."""
    n = normalize(text)
    for name, pattern in _COMMANDS if task['state'] != 'SAVED' else ():
        if pattern.match(n):
            if name in ('save_new', 'update'):
                return name if task['state'] == 'NEEDS_DECISION' else None
            if name == 'save':
                return name if task['kind'] == KIND and task['state'] in ('PREVIEW', 'NEEDS_DATA', 'INTERRUPTED') else None
            return name if name == 'discard' or task['kind'] == KIND or task['state'] == 'INTERRUPTED' else None
    if task['kind'] != KIND or not task['payload'].get('work', {}).get('outline'):
        return None
    if any(normalize(name) in n for name in (task['payload'].get('brief') or {}).get('live', ())):
        return None      # A campaign that already runs in the account, not this design.
    shown = task['id'] in previous or bool(task.get('record') and task['record'] in previous)
    part = _PART.search(n) or _ADS_CHANGE.search(n)
    return 'change' if _CHANGE.match(n) and part and (shown or _ABOUT_DESIGN.search(n)) else None


def _brief(request, planned):
    """The part of the evidence a campaign needs, complete sources only, most useful first."""
    order = ('research', 'research_sections', 'documents', 'ads_config', 'ads_negatives', 'measurement', 'seo')
    chosen, omitted = {}, []
    packet = planned.packet()
    for kind in order:
        for key, value in packet.items():
            if key.split(':')[1] != kind or value['data'] is None:
                continue
            slim = {k: value[k] for k in ('status', 'period', 'pending_conclusions', 'data') if value[k]}
            chosen[key] = ae.model_view(sanitize(slim))
            if len(json.dumps(chosen, ensure_ascii=False)) > EVIDENCE_CHARS:
                del chosen[key]
                omitted.append(key)
    if omitted:
        chosen['fuentes_omitidas_por_tamano'] = omitted
    documents = [{'title': d['title'], 'text': d['text']} for d in (chosen.get('plan:documents') or {}).get('data') or []]
    while documents and len(json.dumps(documents, ensure_ascii=False)) > FACT_CHARS:
        documents.pop()
    known = {r['landing'] for r in ((packet.get('plan:research') or {}).get('data') or {}).get('rows', []) if r.get('landing')}
    known |= {u for a in ((packet.get('plan:ads_config') or {}).get('data') or {}).get('ads', []) if isinstance(a, dict) for u in re.findall(r'https://[^\s"\\\']+', json.dumps(a))}
    return {'request': sanitize(request), 'evidence': chosen, 'facts': documents, 'known_urls': sorted(known)[:60], 'live': [x['name'] for x in planned.discovered.get('campaigns', []) if len(str(x.get('name') or '')) >= 4], 'read_at': datetime.now(timezone.utc).isoformat()}


def pending_drafts(ctx, kind=KIND):
    return [r for r in ctx._proposals({})[0] if r['status'] in ('DRAFT', 'VALIDATED') and (r['kind'] == 'plans') == (kind == KIND)]


def decision(ctx, task):
    ident = task['payload']['similar']
    payload = next((r['payload'] for r in pending_drafts(ctx, task['kind']) if r['id'] == ident), {})
    return ('**Ya tienes un borrador muy parecido:** «' + str(payload.get('name') or payload.get('title') or 'Propuesta') + '» (' + ident + '). No he creado otro.\n\n'
            '- Escribe «actualiza el existente» para convertir esta propuesta en una revisión suya.\n- Escribe «guárdalo como nuevo» para conservar los dos.')


class Desk:
    """One turn working on one stored task."""

    def __init__(self, c, ctx, *, ask, collect, save, revise, probe, record=None):
        self.c, self.ctx, self.db = c, ctx, ctx.db
        self.ask, self.collect, self.save, self.revise, self.probe, self.record = ask, collect, save, revise, probe, record
        self.trace, self.saved, self.existing = [], None, None

    def log(self, status, **detail):
        self.trace.append({'tool': 'campaign_task', 'status': status, **({'detail': detail['error']} if 'error' in detail else {})})
        if self.record:
            self.record('campaign_task', status, detail)

    # -- entry points ------------------------------------------------------
    def new(self, request, mode, *, separate=False):
        return self.build(tasks.create(self.db, self.c, KIND, mode, request, {'work': builder.start(), 'separate': separate}))

    def follow(self, task, action, text):
        if action == 'discard':
            tasks.move(self.db, task, 'DISCARDED')
            self.log('ok', id=task['id'], state='DISCARDED')
            return 'He descartado la tarea pendiente. Los borradores ya guardados no cambian.'
        if action == 'change':
            return self.change(task, text)
        if action in ('update', 'save_new'):
            return self.store(task, action)
        if action == 'save':
            view = builder.preview(self.c, task['payload']['work'], self.known(task))
            if view['saveable']:
                return self.store(task)
            tasks.move(self.db, task, 'COMPOSING', mode='save')
            return self.compose(task) if task['payload'].get('brief') else self.build(task)
        # Continue: only the missing part is generated again.
        if task['state'] == 'NEEDS_DECISION':
            return decision(self.ctx, task)
        return self.build(task)

    def change(self, task, text):
        payload = task['payload']
        work = {**payload['work'], 'change': text[:2000], 'changing': True, 'change_ads': bool(_ADS_CHANGE.search(normalize(text)))}
        if task['state'] in tasks.OPEN:
            tasks.move(self.db, task, 'COMPOSING', payload={**payload, 'work': work}, mode='plan')
        else:  # Already saved: the change becomes a revision of that same draft.
            task = tasks.create(self.db, self.c, KIND, 'plan', task['request'], {**payload, 'work': work, 'revises': task['record']})
            tasks.move(self.db, task, 'COMPOSING')
        return self.compose(task)

    # -- steps -------------------------------------------------------------
    def build(self, task):
        try:
            brief = task['payload'].get('brief')
            if not brief or datetime.now(timezone.utc) - datetime.fromisoformat(brief['read_at']) > FRESH:
                if task['state'] not in ('READING', 'COMPOSING'):
                    tasks.move(self.db, task, 'READING' if task['state'] == 'INTERRUPTED' else 'COMPOSING')
                task['payload'] = {**task['payload'], 'brief': _brief(task['request'], self.collect(task['request']))}
            if task['state'] == 'COMPOSING':
                tasks.keep(self.db, task, task['payload'])
            else:
                tasks.move(self.db, task, 'COMPOSING', payload=task['payload'])
            return self.compose(task)
        except Exception as ex:
            if task['state'] in tasks.RUNNING:
                tasks.move(self.db, task, 'INTERRUPTED', detail=type(ex).__name__)
            if not isinstance(ex, e.Problem):
                raise
            self.log('error', id=task['id'], state=task['state'], error=sanitize(str(ex))[:300])
            return 'La campaña que has pedido queda pendiente: ' + sanitize(str(ex))[:300] + '\n\nLa petición está guardada. Escribe «continúa» para retomarla.'

    def known(self, task):
        base = 'https://' + self.c['domain'].removeprefix('www.')
        urls = (task['payload'].get('brief') or {}).get('known_urls', [])
        return [u if u.startswith('https://') else base + '/' + u.lstrip('/') for u in urls]

    def compose(self, task):
        payload = task['payload']
        try:
            builder.compose(self.c, payload['work'], payload['brief'], self.ask, keep=lambda work: tasks.keep(self.db, task, {**payload, 'work': work}), probe=self.probe)
        except Exception as ex:
            tasks.move(self.db, task, 'INTERRUPTED', detail=type(ex).__name__)
            raise
        view = builder.preview(self.c, payload['work'], self.known(task))
        if view['stopped'] or view['missing']:
            state = 'INTERRUPTED'
        elif view['problems']:
            state = 'NEEDS_DATA'
        elif task['mode'] == 'save':
            return self.store(task)
        else:
            state = 'PREVIEW'
        reason = (view['stopped'] or {}).get('reason')
        tasks.move(self.db, task, state, payload=payload, detail=reason)
        self.log('ok' if state == 'PREVIEW' else 'error', id=task['id'], state=state, groups=len((view['plan'] or {}).get('groups', [])), **({'error': 'Diseño incompleto: ' + ', '.join(view['missing'] or ['respuesta del proveedor'])} if state == 'INTERRUPTED' else {'error': 'Faltan datos para poder guardar.'} if state == 'NEEDS_DATA' else {}))
        return self.show(task, view)

    def show(self, task, view):
        state = task['state']
        head = {'PREVIEW': '**Vista previa sin guardar**', 'NEEDS_DATA': '**Diseño completo, con datos por resolver**', 'INTERRUPTED': '**Diseño sin terminar**'}[state] + ' · diseño ' + task['id']
        foot = {'PREVIEW': 'Escribe «guárdala» para ' + ('actualizar el borrador' if task['payload'].get('revises') else 'crear el borrador') + ', o dime qué cambiar.',
                'NEEDS_DATA': 'No se puede guardar hasta resolver lo pendiente' + (': complétalo en la ficha del cliente' if view['needs_operator'] else '') + '. Después escribe «guárdala».',
                'INTERRUPTED': 'Lo hecho está guardado en la tarea. Escribe «continúa» y solo se generará lo que falta.'}[state]
        why = '\n\nEl proveedor de IA no respondió: ' + sanitize(str(view['stopped'].get('detail')))[:300] if (view['stopped'] or {}).get('reason') == 'PROVIDER' else ''
        return head + '\n\n' + builder.render(view) + why + '\n\n' + foot + ' Google Ads no ha cambiado.'

    # -- persist -----------------------------------------------------------
    def store(self, task, choice=None):
        """Persist exactly the stored piece. An equivalent pending draft is offered first."""
        payload, campaign = task['payload'], task['kind'] == KIND
        view = builder.preview(self.c, payload['work'], self.known(task)) if campaign else None
        plan = view['plan'] if campaign else payload['plan']
        pending = {r['id']: r for r in pending_drafts(self.ctx, task['kind'])}
        target = payload.get('similar') if choice == 'update' else payload.get('revises')
        if choice == 'update' and target not in pending:
            return 'El borrador ' + str(target) + ' ya no está pendiente. Escribe «guárdalo como nuevo» para conservar esta propuesta.'
        if target not in pending:
            target = None
        if not target and choice != 'save_new':
            verdict, row = draft_match.find(plan, list(pending.values()))
            if verdict == 'SAME':
                if task['state'] != 'SAVING':
                    tasks.move(self.db, task, 'SAVING')
                tasks.move(self.db, task, 'SAVED', record=row['id'], detail='EXISTING')
                self.existing = row
                self.log('ok', id=task['id'], state='SAVED', existing=row['id'])
                return 'Ya tenías este mismo borrador pendiente (' + row['id'] + '), así que no lo duplico.'
            if verdict == 'SIMILAR' and not payload.get('separate'):
                payload = {**payload, 'similar': row['id']}
                if task['state'] != 'SAVING':
                    tasks.move(self.db, task, 'SAVING')
                tasks.move(self.db, task, 'NEEDS_DECISION', payload=payload)
                self.log('ok', id=task['id'], state='NEEDS_DECISION', similar=row['id'])
                return (builder.render(view) + '\n\n' if campaign else '') + decision(self.ctx, task)
        tasks.move(self.db, task, 'SAVING')
        try:
            record = self.revise(self.c, 'plans' if campaign else 'work', target, plan) if target else self.save[task['kind']](self.c, plan)
        except Exception as ex:
            tasks.move(self.db, task, 'NEEDS_DECISION' if choice else 'PREVIEW', detail=type(ex).__name__)
            if not isinstance(ex, e.Problem):
                raise
            self.log('error', id=task['id'], state=task['state'], error=sanitize(str(ex))[:300])
            return 'No se ha podido guardar: ' + sanitize(str(ex))[:300] + '\n\nEl diseño se conserva sin cambios.'
        tasks.move(self.db, task, 'SAVED', record=record['id'])
        self.saved = record['id']
        self.log('ok', id=task['id'], state='SAVED', record=record['id'], **({'revision_of': target} if target else {}))
        head = '**Borrador actualizado.** Sustituye a ' + target + '; la validación anterior ya no vale.' if target else '**Borrador creado.**'
        return head + ('\n\n' + builder.render(view) if campaign else '') + '\n\nEl siguiente paso es validarlo con Google Ads: escribe «valida el borrador ' + record['id'] + '» o usa su tarjeta.'
