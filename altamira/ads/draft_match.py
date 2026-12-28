"""Do two local drafts mean the same thing? Wording, order and accents do not count.

SAME        nothing to decide: the draft already exists.
EQUIVALENT  same demand and same strategy with small changes: the operator decides.
VARIANT     same demand with another strategy (budget, area, landing, goal…): never merged.
None        a different proposal.
"""
import re
import unicodedata

from altamira.measurement import conversion_contract

STOP = frozenset('a al con de del el en la las lo los para por un una y'.split())
OVERLAP = 0.5
MONEY = 0.25          # Budget or bid changes above this ratio are another strategy.
MATCHES = 0.3
VERDICTS = ('SAME', 'EQUIVALENT', 'VARIANT')
LABELS = {'SAME': 'idéntico', 'EQUIVALENT': 'equivalente', 'VARIANT': 'variante estratégica'}


def _tokens(text):
    plain = unicodedata.normalize('NFKD', str(text or '').lower()).encode('ascii', 'ignore').decode()
    return frozenset(w[:-1] if len(w) > 4 and w.endswith('s') else w for w in re.findall(r'[a-z0-9]+', plain) if w not in STOP)


def _number(value):
    try:
        return round(float(value), 2)
    except (TypeError, ValueError):
        return None


def _parts(plan):
    """What the draft is about: demand for a campaign, touched items for changes."""
    if 'actions' in plan:
        # Two ads for one group are different proposals unless their texts match.
        return frozenset((a.get('type'), str(a.get('target')), _tokens(a.get('text') or a.get('name') or ' '.join(map(str, a.get('headlines') or [])))) for a in plan['actions'])
    return frozenset(_tokens(k['text']) for g in plan.get('groups', []) for k in g['keywords'])


def _matches(plan):
    return {(_tokens(k['text']), k['match']) for g in plan.get('groups', []) for k in g['keywords']}


def _landings(plan):
    return {str(g.get('landing') or plan.get('landing') or '').rstrip('/') for g in plan.get('groups', [])} or {str(plan.get('landing') or '').rstrip('/')}


def _goal(plan):
    """Meaning of the goal in Google Ads. Older drafts did not record it."""
    goal = plan.get('conversion')
    if not isinstance(goal, dict) or goal.get('status') == 'UNRESOLVED':
        return None
    actions = conversion_contract.action_identity(goal)
    return goal.get('level'), sorted(goal.get('pairs') or []), goal.get('status'), actions


def _exact(plan):
    if 'actions' in plan:
        return sorted(repr(sorted((k, repr(v)) for k, v in a.items() if k not in ('reason', 'text') and v is not None)) for a in plan['actions'])
    return ([_number(plan.get(k)) for k in ('monthly_budget', 'max_cpc')], sorted(map(str, plan.get('geo_ids', []))), sorted(map(sorted, map(_tokens, plan.get('negatives', [])))),
            sorted((g.get('landing') or plan.get('landing') or '', sorted((sorted(_tokens(k['text'])), k['match']) for k in g['keywords']),
                    sorted(map(str.casefold, g['headlines'])), sorted(map(str.casefold, g['descriptions']))) for g in plan.get('groups', [])))


def _far(a, b):
    one, two = _number(a), _number(b)
    return one is not None and two is not None and max(one, two) > 0 and abs(one - two) / max(one, two) > MONEY


def differences(a, b):
    """Strategic differences between two campaign plans, in the operator's language."""
    if 'actions' in a or 'actions' in b:
        return []
    out = []
    for key, label in (('monthly_budget', 'presupuesto mensual'), ('max_cpc', 'CPC máximo')):
        if _far(a.get(key), b.get(key)):
            out.append(label + ' ' + str(a.get(key)) + ' € frente a ' + str(b.get(key)) + ' €')
    if set(map(str, a.get('geo_ids', []))) != set(map(str, b.get('geo_ids', []))):
        out.append('ubicaciones distintas')
    if (a.get('channel') or 'SEARCH') != (b.get('channel') or 'SEARCH'):
        out.append('canal distinto')
    if (a.get('bidding') or 'MANUAL_CPC') != (b.get('bidding') or 'MANUAL_CPC'):
        out.append('estrategia de puja distinta')
    if not _landings(a) & _landings(b):
        out.append('landings distintas')
    if _goal(a) != _goal(b):
        out.append('objetivo de conversión distinto')
    one, two = _matches(a), _matches(b)
    shared = _parts(a) & _parts(b)
    moved = {t for t in shared if {m for x, m in one if x == t} != {m for x, m in two if x == t}}
    if shared and len(moved) / len(shared) > MATCHES:
        out.append('concordancias distintas en ' + str(len(moved)) + ' keywords comunes')
    return out


def overlap(a, b):
    one, two = _parts(a), _parts(b)
    return len(one & two) / len(one | two) if one and two else 0


def compare(a, b):
    if ('actions' in a) != ('actions' in b):
        return None
    shared = overlap(a, b)
    if shared == 1 and _exact(a) == _exact(b) and _goal(a) == _goal(b):
        return 'SAME'
    if shared < OVERLAP:
        return None
    return 'VARIANT' if differences(a, b) else 'EQUIVALENT'


def find(plan, rows):
    """(verdict, row) for the closest pending draft. `rows` are saved records with a payload."""
    found = [(compare(plan, r['payload']), r) for r in rows if r['status'] in ('DRAFT', 'VALIDATED')]
    return next((x for v in VERDICTS for x in found if x[0] == v), (None, None))
