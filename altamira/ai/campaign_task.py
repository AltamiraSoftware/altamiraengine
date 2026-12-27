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
from altamira.ads import draft_match, draft_store
from altamira.ai import operator_intent, tasks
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
_ADS_CHANGE = operator_intent.ADS_PART
FRESH_DRAFT = operator_intent.APART


def requested(text):
    n = normalize(text)
    return bool(_NEW.search(n)) and not _OTHER_CHANNEL.search(n)


ALLOWED = {
    'SAVED': ('save', 'change', 'show', 'compare', 'validate', 'execute', 'clarify'),
    'NEEDS_DECISION': ('save', 'save_new', 'update', 'change', 'continue', 'discard', 'show', 'compare', 'validate', 'execute', 'keep', 'clarify')}


def command(text, task, previous, classify=None):
    """What a follow-up asks of the open task, or None when it is about something else."""
    shown = task['id'] in previous or bool(task.get('record') and task['record'] in previous) or bool(task['payload'].get('similar') and task['payload']['similar'] in previous)
    found = operator_intent.resolve(text, task, shown=shown, new_campaign=requested(text), classify=classify)
    if not found:
        return None
    if task['kind'] != KIND:
        # Analyses and change proposals keep only their own pending step.
        allowed = ('update', 'save_new', 'continue', 'discard') if task['state'] == 'NEEDS_DECISION' else ('continue', 'discard') if task['state'] == 'INTERRUPTED' else ()
        return found if found.action in allowed and not operator_intent.PART.search(normalize(text)) else None
    if found.action == 'update' and task['state'] != 'NEEDS_DECISION':
        return None
    return found if found.action in ALLOWED.get(task['state'], ALLOWED['NEEDS_DECISION']) else None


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


def _name(row):
    return '«' + str(row['payload'].get('name') or row['payload'].get('title') or 'Propuesta') + '» (' + row['id'] + ')'


def decision(ctx, task):
    ident, why = task['payload']['similar'], task['payload'].get('differences') or []
    row = next((r for r in pending_drafts(ctx, task['kind']) if r['id'] == ident), None) or {'id': ident, 'payload': {}}
    return ('**Ya tienes un borrador muy parecido:** ' + _name(row) + '. No he creado otro.' + ('\n\nSe diferencia en: ' + '; '.join(why) + '.' if why else '') + '\n\n'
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

    def follow(self, task, intent, text):
        action = intent.action
        self.log('ok', id=task['id'], state=task['state'], action=action, source=intent.source)
        if intent.ask_similar or action == 'save_new':
            task['payload'] = {**task['payload'], 'ask_variant': intent.ask_similar, **({'separate': True} if action == 'save_new' else {})}
        if action == 'discard':
            tasks.move(self.db, task, 'DISCARDED')
            return 'He descartado la tarea pendiente. Los borradores ya guardados no cambian.'
        if action in ('keep', 'clarify', 'show', 'compare', 'execute', 'validate'):
            return getattr(self, '_' + action)(task)
        if action == 'change':
            return self.change(task, text, save=intent.then_save)
        if action in ('update', 'save_new') and task['state'] == 'NEEDS_DECISION':
            return self.store(task, action)
        if action in ('save', 'save_new'):
            return self.keep_draft(task)
        # Continue: only the missing part is generated again.
        if task['state'] == 'NEEDS_DECISION':
            return decision(self.ctx, task)
        return self.build(task)

    def keep_draft(self, task):
        """Persist the stored design. It is generated again only where a part is missing."""
        if task['state'] == 'SAVED':
            self.existing = next((r for r in pending_drafts(self.ctx) if r['id'] == task['record']), None)
            return 'Ya estaba guardado: es el borrador ' + task['record'] + '. No he creado otro.'
        view = builder.preview(self.c, task['payload']['work'], self.known(task))
        if view['saveable']:
            return self.store(task)
        tasks.move(self.db, task, 'COMPOSING', mode='save')
        return self.compose(task) if task['payload'].get('brief') else self.build(task)

    # -- answers that write nothing ---------------------------------------
    def _where(self, task):
        return 'el borrador ' + task['record'] if task['state'] == 'SAVED' else 'el diseño ' + task['id'] + ' (' + tasks.LABELS[task['state']].lower() + ')'

    def _keep(self, task):
        return 'De acuerdo: no guardo nada. ' + self._where(task).capitalize() + ' sigue disponible para cambiarlo o guardarlo después.'

    def _clarify(self, task):
        return ('No tengo claro qué quieres hacer con ' + self._where(task) + ', así que no he cambiado nada. Puedes escribir «guárdala», «descarta el diseño», «valida el borrador» '
                'o el cambio exacto, por ejemplo «sube el presupuesto a 140 y guárdala».')

    def _show(self, task):
        return self.show(task, builder.preview(self.c, task['payload']['work'], self.known(task)))

    def _execute(self, task):
        if task['state'] != 'SAVED':
            return 'Todavía no hay nada que ejecutar: ' + self._where(task) + ' no está guardado. Escribe «guárdala»; después se valida y se aprueba en su tarjeta. Google Ads no ha cambiado.'
        return 'No ejecuto campañas desde una frase del chat. ' + self._where(task).capitalize() + ' se valida y se aprueba en su tarjeta, con el diff a la vista. Google Ads no ha cambiado.'

    def _validate(self, task):
        return 'Para validar con Google Ads primero hay que guardar ' + self._where(task) + '. Escribe «guárdala y valídala». Google Ads no ha cambiado.'

    def _compare(self, task):
        rows = [r for r in pending_drafts(self.ctx) if r['id'] != task.get('record')]
        plan = builder.preview(self.c, task['payload']['work'], self.known(task))['plan']
        if not rows or not plan:
            return 'No hay otros borradores de campaña pendientes con los que comparar ' + self._where(task) + '.'
        lines = []
        for row in rows[:10]:
            verdict = draft_match.compare(plan, row['payload'])
            why = draft_match.differences(plan, row['payload'])
            lines.append('- ' + _name(row) + ': ' + (draft_match.LABELS[verdict] if verdict else 'propuesta distinta') + ', ' + str(round(100 * draft_match.overlap(plan, row['payload']))) + ' % de keywords en común'
                         + ('. Diferencias: ' + '; '.join(why) if why else '') + '.')
        return '**Comparación de ' + self._where(task) + '** con tus borradores pendientes, calculada por el motor:\n\n' + '\n'.join(lines)

    def change(self, task, text, *, save=False):
        payload, mode = task['payload'], 'save' if save else 'plan'
        work = {**payload['work'], 'change': text[:2000], 'changing': True, 'change_ads': bool(_ADS_CHANGE.search(normalize(text)))}
        if task['state'] in tasks.OPEN:
            tasks.move(self.db, task, 'COMPOSING', payload={**payload, 'work': work}, mode=mode)
        else:  # Already saved: the change becomes a revision of that same draft.
            task = tasks.create(self.db, self.c, KIND, mode, task['request'], {**payload, 'work': work, 'revises': task['record']})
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
        head = {'SAVED': '**Borrador guardado** ' + str(task.get('record')), 'NEEDS_DECISION': '**Sin guardar: hay un borrador parecido**', 'PREVIEW': '**Vista previa sin guardar**', 'NEEDS_DATA': '**Diseño completo, con datos por resolver**', 'INTERRUPTED': '**Diseño sin terminar**'}[state] + ' · diseño ' + task['id']
        foot = {'SAVED': 'Valídalo y apruébalo en su tarjeta.', 'NEEDS_DECISION': 'Escribe «actualiza el existente» o «guárdalo como nuevo».', 'PREVIEW': 'Escribe «guárdala» para ' + ('actualizar el borrador' if task['payload'].get('revises') else 'crear el borrador') + ', o dime qué cambiar.',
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
        unseen = campaign and task['state'] == 'COMPOSING'
        back = task['state'] if task['state'] in ('PREVIEW', 'NEEDS_DATA', 'NEEDS_DECISION') else 'PREVIEW'
        tasks.move(self.db, task, 'SAVING')
        kind = 'plans' if campaign else 'work'
        try:
            if target:
                record = self.revise(self.c, kind, target, plan)
            else:
                record = self.save[task['kind']](self.c, plan, separate=choice == 'save_new' or bool(payload.get('separate')), ask_variant=bool(payload.get('ask_variant')))
        except draft_store.Equivalent as ex:
            tasks.move(self.db, task, 'NEEDS_DECISION', payload={**payload, 'similar': ex.row['id'], 'differences': ex.differences})
            self.log('ok', id=task['id'], state='NEEDS_DECISION', similar=ex.row['id'])
            return (builder.render(view) + '\n\n' if unseen else '') + decision(self.ctx, task)
        except Exception as ex:
            tasks.move(self.db, task, back, detail=type(ex).__name__)
            if not isinstance(ex, e.Problem):
                raise
            self.log('error', id=task['id'], state=task['state'], error=sanitize(str(ex))[:300])
            return 'No se ha podido guardar: ' + sanitize(str(ex))[:300] + '\n\nEl diseño se conserva sin cambios.'
        if record.get('outcome') == 'SAME':
            tasks.move(self.db, task, 'SAVED', record=record['id'], detail='EXISTING')
            self.existing = {'id': record['id'], 'kind': kind, 'payload': record.get('plan') or record.get('payload'), 'status': record['status'], 'created': record['created']}
            self.log('ok', id=task['id'], state='SAVED', existing=record['id'])
            return 'Ya tenías este mismo borrador pendiente (' + record['id'] + '), así que no lo duplico.'
        tasks.move(self.db, task, 'SAVED', record=record['id'])
        self.saved = record['id']
        self.log('ok', id=task['id'], state='SAVED', record=record['id'], **({'revision_of': target} if target else {}))
        head = '**Borrador actualizado.** Sustituye a ' + target + '; la validación anterior ya no vale.' if target else '**Borrador creado.**' + (' Es una variante de ' + record['plan']['variant_of'] + ', que se conserva sin cambios.' if record.get('outcome') == 'VARIANT' and campaign else '')
        return head + ('\n\n' + builder.render(view) if campaign else '') + '\n\nEl siguiente paso es validarlo con Google Ads: escribe «valida el borrador ' + record['id'] + '» o usa su tarjeta.'
