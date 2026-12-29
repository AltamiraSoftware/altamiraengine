"""What a message asks of the work that is already open.

A natural instruction mixes an order, conditions and limits: «Guárdala como borrador. Si ya
existe una equivalente, muéstrame cuál es. No ejecutes cambios». Verbs are read clause by
clause, so a denied or conditional verb never counts as an order. Clear messages are settled
here without a provider. Only a message about the open work that stays ambiguous goes to one
structured classification, whose answer is checked against the operator's own words: a model
can interpret, but it cannot grant itself an action that was not asked for or was denied.
"""
import re
from dataclasses import dataclass, field

from altamira.core import engine as e
from altamira.evidence.evidence_flow import normalize, preview_only

_CLITIC = r'(?:me|nos|te|se)?(?:lo|la|los|las)?'
_OBJECT = r'(?:campanas?|disenos?|vistas? previas?|propuestas?|borrador(?:es)?|estructuras?|version(?:es)?|plan)'


def _verb(*stems, deny=()):
    """Imperative and infinitive forms. The «-es» subjunctive is how Spanish denies an order."""
    forms = '|'.join(stem + r'(?:a|ar|e|en|ad|emos|ando)' if not stem.endswith('.') else stem[:-1] for stem in stems)
    return re.compile(r'\b(?P<verb>(?:' + forms + r')' + _CLITIC + r')\b'), re.compile(r'\b(?:' + '|'.join([*(s + 'es' for s in stems if not s.endswith('.')), *deny]) + r')' + _CLITIC + r'\b')


VERBS = {
    'save': _verb('guard', 'almacen', 'archiv', 'conserv', r'deja' + _CLITIC + r' (?:guardad[oa]|(?:como|en) borrador).', r'pasa' + _CLITIC + r' a borrador.', r'conviert[ea]' + _CLITIC + r' en (?:un )?borrador.',
                  r'(?:cre|gener|prepar|hag?|haz)(?:a|ar|e|z)?' + _CLITIC + r' (?:ya )?(?:el|un) borrador.'),
    'validate': _verb('valid'),
    'execute': _verb('ejecut', 'lanz', 'activ', 'aplica.', 'aplicar.', 'aplique.', 'publica.', 'publicar.', 'publique.', r'pon' + _CLITIC + r' en marcha.', r'(?:sube|crea|envia)' + _CLITIC + r'(?: (?:la|esta|el|este) \w+)? (?:a|en) (?:google ads|la cuenta).',
                     deny=('apliques', 'publiques', 'lances')),
    'discard': _verb('descart', 'olvid', 'cancel'),
    'continue': _verb('continu', 'termin', 'complet', 'retom', 'reintent', 'sigue.', 'seguir.', 'siga.'),
    'show': _verb(r'muestra.', r'muestrame' + r'.', r'mostrar.', r'ensen', r'ver.', r'recuerda.', r'recuerdame.', r'abre.', deny=('muestres', 'ensenes')),
    'compare': _verb('compar', 'contrast'),
    'update': _verb('actualiza.', 'actualizar.', 'actualice.', 'sustituye.', 'sustituir.', 'reemplaza.', 'reemplazar.', 'revis', 'modifica.', 'modificar.', deny=('actualices', 'sustituyas', 'reemplaces', 'modifiques')),
    'change': _verb('cambi', 'baj', 'anad', 'quit', 'elimin', 'ajust', 'us', 'mejor', 'acort', 'sube.', 'subir.', 'suba.', 'anade.', 'anadir.', 'agrega.', 'agregar.', 'reduce.', 'reducir.', 'reduzca.', 'pon.', 'poner.', 'ponga.',
                    'modifica.', 'modificar.', 'corrige.', 'corregir.', 'corrija.', 'incluye.', 'incluir.', 'incluya.', 'sustituye.', 'sustituir.', 'reescribe.', 'reescribir.', 'reescriba.', 'actualiza.', 'actualizar.',
                    deny=('subas', 'anadas', 'agregues', 'reduzcas', 'pongas', 'modifiques', 'corrijas', 'incluyas', 'sustituyas', 'toques', 'reescribas', 'actualices')),
    'create': _verb('cre', 'gener', 'dupli', 'duplica.', 'duplicar.', 'repita.', deny=('hagas', 'dupliques', 'repitas')),
}
PART = re.compile(r'\b(?:presupuesto|cpc|pujas?|grupos?|keywords?|palabras?|terminos?|negativas?|landings?|urls?|nombre|servicios?|euros|objetivo|supuestos?|estructura|ubicacion(?:es)?|zonas?)\b')
ADS_PART = re.compile(r'\b(?:anuncios?|titular\w*|descripcion\w*|rsa|textos?|tono|copys?)\b')
ABOUT = re.compile(r'\b(?:el|del|al|este|ese|mi) (?:diseno|borrador)\b|\b(?:la|esta|esa) (?:vista previa|propuesta)\b|\bcampana disenada\b|\b(?:lo|la|el) (?:anterior|que (?:has|acabas de) \w+)\b|\bque (?:has|acabas de) (?:disen|prepar|propues|hech|mostr)\w*')
APART = re.compile(r'\b(?:otro|nuevo)\s+(?:borrador|diseno)\b|\bborrador\s+(?:nuevo|aparte|distinto|independiente)\b|\botra\s+(?:propuesta|campana)\b|\bpropuesta\s+(?:nueva|aparte)\b|\b(?:como|por)\s+(?:un[ao]?\s+)?(?:nuev[oa]|separado|independiente|distint[oa])\b|\baparte\b')
EXISTING = re.compile(r'\b(?:existente|anterior|que ya (?:existe|tengo|tenia|estaba|hay)|(?:el|la) que (?:tengo|existe|habia))\b')
_DUPLICATE = re.compile(r'\b(?:si|que)\s+(?:ya\s+|es que\s+|no\s+)?(?:existe|existia|hay|haya|tengo|tenemos|tienes|hubiera|esta)\b[^.;!?\n]*')
_IF = re.compile(r'\b(?:si|en caso de que|cuando|salvo que|a menos que|siempre que)\b')
_DENY = re.compile(r'\b(?:no|sin|nunca|jamas|tampoco|ni|evita|en vez de|en lugar de)\b')
# Another piece of work in the same message: «haz una auditoría y guárdala» is not about the open one.
_WORK = re.compile(r'\b(?:haz|hazme|analiza|audita|estudia|investiga|prepara|propon|proponme|disena|dame|busca|redacta|escribe|resume|explica|calcula|planifica)(?:me|nos)?\b')
_ASK = re.compile(r'\b(?:quiero|necesito|prefiero|me gustaria|puedes|podrias|hay|conviene)\s+(?:que\s+)?')
_SMALL = frozenset('''a al algo ahora ademas adelante ads ahi alli antes asi aun aunque bien buena bueno campana campanas como con conforme correcto cual cuando cuenta cambios cambio cosa
    de del despues quiero necesito prefiero puedes podrias siguiente diseno donde e el ella ello en entonces era es esa ese eso esta estaba estado este esto favor fin finalmente genial google gracias ha hasta hay hoy igual la las le lo local los luego
    manana mas me mejor mi mia mio mismo mucho muy ningun ninguna nada ni no nos o ok otra otro para parece pausa pausada perfecto pero por porque primero propuesta que se search si sin solo su sus
    tal tambien tarde te tengo toda todavia todo tu un una uno vale vamos versiones y ya borrador borradores previa vista gusta encanta tarea pendiente pendientes'''.split())
CHOICES = ('save', 'save_new', 'update', 'change', 'continue', 'discard', 'show', 'compare', 'validate', 'execute', 'other')
CLASSIFY = e.tool('classify_request', 'Clasifica qué pide el operador sobre su trabajo abierto. No ejecuta ni autoriza nada.', {
    'action': {'type': 'string', 'enum': list(CHOICES), 'description': 'save: guardar el trabajo abierto tal cual. save_new: guardarlo aparte del existente. update: convertirlo en revisión del borrador existente. change: modificar el diseño. continue: terminar lo pendiente. discard: descartarlo. show: enseñar el trabajo o un borrador. compare: comparar propuestas. validate: comprobar en Google Ads sin escribir. execute: crear o activar en Google Ads. other: no trata del trabajo abierto.'},
    'then_save': {'type': 'boolean', 'description': 'true solo si además de cambiarlo pide guardarlo'}}, ['action', 'then_save'])


@dataclass
class Intent:
    action: str
    then_save: bool = False
    then_validate: bool = False
    ask_similar: bool = False
    denied: frozenset = field(default_factory=frozenset)
    source: str = 'engine'


def _clauses(text):
    """(clause, conditional) pairs. A condition reaches to the end of its sentence."""
    out = []
    for sentence in re.split(r'[.;:!?\n]+(?!\d)', normalize(text)):
        found = _IF.search(sentence)
        # «dime si…» and «antes de…» stay inside the sentence they qualify.
        head, tail = (sentence[:found.start()], sentence[found.start():]) if found and not re.match(r'\s*si\s*,|\s*si\s+(?:guard|adelante|por favor|continua)', sentence[found.start():]) else (sentence, '')
        out += [(part, False) for part in re.split(r',|\b(?:y|pero|luego|despues|entonces)\b', head) if part.strip()]
        out += [(tail, True)] if tail.strip() else []
    return out


def read(text):
    """Orders, denials and conditions found in the operator's words."""
    orders, denied, conditional, objects = [], set(), [], {}
    after_denial = False
    for clause, condition in _clauses(text):
        if condition:
            conditional.append(clause)
            continue
        carried, after_denial = after_denial, False
        for name, (order, deny) in VERBS.items():
            wanted = _ASK.sub(' ', clause)
            if deny.search(clause):
                # «quiero que la guardes» is an order; «no la guardes» is not.
                if wanted != clause and not _DENY.search(clause):
                    orders.append(name)
                    objects.setdefault(name, (deny.search(clause)[0], clause[deny.search(clause).end():]))
                else:
                    denied.add(name)
                    after_denial = True
                continue
            for hit in order.finditer(clause):
                before = clause[:hit.start()]
                if _DENY.search(before) or (carried and hit['verb'].endswith(('es', 'as'))):
                    denied.add(name)
                    after_denial = True
                else:
                    orders.append(name)
                    objects.setdefault(name, (hit['verb'], clause[hit.end():]))
    return list(dict.fromkeys(orders)), denied, conditional, objects


def _points(verb, rest):
    """The order is about the open work: «guárdala», «guarda el diseño», «guarda todo»."""
    base = re.sub(r'^(?:' + '|'.join(('guard', 'almacen', 'archiv', 'conserv', 'valid', 'ejecut', 'lanz', 'activ', 'descart', 'olvid', 'cancel', 'continu', 'termin', 'complet', 'retom', 'reintent', 'actualiza', 'revis', 'compar', 'contrast', 'aplica', 'publica', 'ensen', 'muestra')) + r')(?:ar|en|es|ad|emos|a|e)?', '', verb)
    if re.fullmatch(r'(?:me|nos|te|se)?(?:lo|la|los|las)', base):
        return True
    return bool(re.match(r'\s*(?:(?:ya|ahora)\s+)?(?:$|(?:(?:como|en)\s+)?(?:un\s+|el\s+|la\s+|esta?e?\s+|esa?e?\s+|mi\s+|los\s+|las\s+)?' + _OBJECT + r'\b|(?:esto|eso|todo|lo que|lo anterior)\b|como\b|por favor\b)', rest))


def _residue(text):
    """Words that neither the order, its limits nor courtesy explain."""
    plain = normalize(text)
    for order, deny in VERBS.values():
        plain = deny.sub(' ', order.sub(' ', plain))
    return [w for w in re.findall(r'[a-z0-9]{3,}', plain) if w not in _SMALL]


def _named_live(text, task):
    plain = normalize(text)
    return any(normalize(name) in plain for name in (task['payload'].get('brief') or {}).get('live', ()))


def resolve(text, task, *, shown, new_campaign, classify=None):
    """Intent about `task`, or None when the message is about something else.

    `shown`: the open work is what the operator has on screen. `new_campaign`: the message
    describes a campaign from scratch. `classify(text, task)` is called only for a message
    about this work that the words alone do not settle; without it, nothing is guessed.
    """
    plain = normalize(text)
    # A campaign that already runs in the account is never this design.
    if _named_live(text, task):
        return None
    orders, denied, conditional, objects = read(text)
    similar = any(_DUPLICATE.search(c) and re.search(r'\b(?:propuestas?|borrador(?:es)?|campanas?|otr[oa]s?|igual(?:es)?|parecid[oa]s?|equivalentes?|similar(?:es)?|duplicad[oa]s?)\b', c) for c in conditional)
    loose = [c for c in conditional if not _DUPLICATE.search(c)]
    about = bool(ABOUT.search(plain))
    if new_campaign and not about:
        return None
    campaign = task['kind'] == 'campaign'
    has_design = campaign and bool((task['payload'].get('work') or {}).get('outline'))
    part = bool(PART.search(plain) or ADS_PART.search(plain))
    if preview_only(text) and (shown or about) and not new_campaign and not conditional:
        return Intent('change' if has_design and part and 'change' in orders else 'keep', denied=frozenset({'save'}))
    # «actualiza el existente» and «modifica el presupuesto» share a verb; the object decides.
    if 'update' in orders and not (EXISTING.search(plain) and task['state'] == 'NEEDS_DECISION'):
        orders.remove('update')
    if 'change' in orders and ('update' in orders or not (part and has_design and (shown or about))):
        orders.remove('change')
    if 'create' in orders and not (APART.search(plain) and task['state'] == 'NEEDS_DECISION'):
        orders.remove('create')
    if 'discard' in objects and re.match(r'\s*(?:la|una|esa|esta) campana\b', objects['discard'][1]):
        orders.remove('discard')      # Cancelling a campaign is not dropping a preview.
    aimed = [o for o in orders if o in ('change', 'create', 'update') or (o in objects and _points(*objects[o])) or (o not in objects and (shown or about))]
    if not aimed:
        if (shown or about) and re.search(r'\b(?:esta|quedo|se ha|has) (?:ya )?guardad[oa]\b|\brevis(?:a|ar|e) (?:el|la|mi|este|esta) (?:borrador|propuesta|diseno)\b', plain) and not orders:
            return Intent('show', denied=frozenset(denied))
        if loose and shown and set(read(','.join(re.sub(_IF, ' ', c) for c in loose))[0]) & {'save', 'change', 'discard'}:
            return _settle(text, task, denied, classify, similar)
        if denied & {'save'} and shown and not orders and not _residue(text):
            return Intent('keep', denied=frozenset(denied))
        # A message that neither orders nor names the open work belongs to the conversation.
        return _settle(text, task, denied, classify, similar) if orders and about and classify else None
    if any(_WORK.search(c) and not _DENY.search(c) for c, condition in _clauses(text) if not condition) and not about:
        return _settle(text, task, denied, classify, similar) if shown and classify else None
    found = Intent(aimed[0], ask_similar=similar, denied=frozenset(denied))
    rest = set(aimed)
    if 'create' in rest or ('save' in rest and APART.search(plain) and task['state'] == 'NEEDS_DECISION'):
        found.action, rest = 'save_new', rest - {'create', 'save'}
    elif 'update' in rest:
        found.action, rest = 'update', rest - {'update', 'save'}
    elif 'change' in rest:
        found.action, found.then_save, rest = 'change', 'save' in rest, rest - {'change', 'save'}
    elif 'save' in rest:
        found.action, rest = 'save', rest - {'save'}
    else:
        rest.discard(found.action)
    if 'validate' in rest and found.action in ('save', 'save_new', 'update', 'change'):
        found.then_validate, rest = True, rest - {'validate'}
    # Showing or executing after saving is answered with the saved card, never done here.
    rest -= {'show', 'execute'} if found.action != 'compare' else {'show', 'save'}
    verb, tail = objects.get(found.action, ('', ''))
    unclear = bool(rest or loose or (found.action in ('save', 'discard', 'continue') and part)
                   or (found.action == 'save' and not re.search(r'(?:lo|la|los|las)$', verb) and not about and _residue(text)))
    if found.action in ('discard', 'continue', 'validate', 'execute', 'show', 'compare') and _residue(text) and not (re.search(r'(?:lo|la|los|las)$', verb) or about):
        # «Termina el informe de GA4», «Cancela la campaña de marca»: another object.
        return _settle(text, task, denied, classify, similar) if shown and about and classify else None
    if found.action in denied:
        return Intent('keep', denied=frozenset(denied)) if found.action == 'save' else None
    return _settle(text, task, denied, classify, similar) if unclear else found


def _settle(text, task, denied, classify, similar):
    """One bounded question to the model, then the operator's words decide what is allowed."""
    raw = classify(text, task) if classify else None
    action = raw.get('action') if isinstance(raw, dict) else None
    if action == 'other':
        return None
    if action not in CHOICES:
        return Intent('clarify', source='engine', denied=frozenset(denied))
    orders = set(read(text)[0])
    evidence = {'save': {'save', 'create'}, 'save_new': {'save', 'create'}, 'update': {'update', 'save', 'change'}, 'change': {'change', 'update', 'create', 'save'},
                'validate': {'validate'}, 'execute': {'execute'}, 'discard': {'discard'}}
    base = {'save_new': 'save', 'update': 'save'}.get(action, action)
    if base in denied or (action in evidence and not evidence[action] & orders):
        return Intent('clarify', source='model', denied=frozenset(denied))
    return Intent(action, then_save=action == 'change' and raw.get('then_save') is True and 'save' in orders and 'save' not in denied, ask_similar=similar, denied=frozenset(denied), source='model')
