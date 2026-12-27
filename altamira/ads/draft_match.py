"""Do two local drafts mean the same thing? Wording, order and accents do not count."""
import re
import unicodedata

STOP = frozenset('a al con de del el en la las lo los para por un una y'.split())
SIMILAR = 0.5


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


def _exact(plan):
    if 'actions' in plan:
        return sorted(repr(sorted((k, repr(v)) for k, v in a.items() if k not in ('reason', 'text') and v is not None)) for a in plan['actions'])
    return ([_number(plan.get(k)) for k in ('monthly_budget', 'max_cpc')], sorted(map(str, plan.get('geo_ids', []))), sorted(map(sorted, map(_tokens, plan.get('negatives', [])))),
            sorted((g.get('landing') or plan.get('landing') or '', sorted((sorted(_tokens(k['text'])), k['match']) for k in g['keywords']),
                    sorted(map(str.casefold, g['headlines'])), sorted(map(str.casefold, g['descriptions']))) for g in plan.get('groups', [])))


def compare(a, b):
    """SAME, SIMILAR or None."""
    if ('actions' in a) != ('actions' in b):
        return None
    one, two = _parts(a), _parts(b)
    if not one or not two:
        return None
    if one == two and _exact(a) == _exact(b):
        return 'SAME'
    return 'SIMILAR' if len(one & two) / len(one | two) >= SIMILAR else None


def find(plan, rows):
    """(verdict, row) for the closest pending draft. `rows` are saved records with a payload."""
    found = [(compare(plan, r['payload']), r) for r in rows if r['status'] in ('DRAFT', 'VALIDATED')]
    return next((x for x in found if x[0] == 'SAME'), None) or next((x for x in found if x[0]), (None, None))
