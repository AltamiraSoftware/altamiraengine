"""Which study keywords may enter a Search campaign, and why each one is in or out.

The study's own SEO/SEM classification and the live account decide, over every row. The
model chooses among the candidates; it cannot turn an SEO term into a paid keyword, and what
it adds on its own is marked as a hypothesis.
"""
import re

from altamira.ads import draft_match, policy
from altamira.ads import keyword_guard as kg
from altamira.ads import research_ads
from altamira.core import engine as e
from altamira.evidence.evidence_flow import _words

OUT = {'SOLO_SEO': 'el estudio la reserva para SEO', 'NO_PRIORIZAR': 'el estudio pide no priorizarla', 'INFORMATIVA': 'intención informativa sin canal de pago declarado', 'NAVEGACIONAL': 'búsqueda de una marca o web',
       'YA_ACTIVA': 'ya está activa en Google Ads', 'NEGATIVA_DE_CUENTA': 'la bloquea una negativa de cuenta'}
INTENT = {3: 'transaccional', 2: 'comercial', 1: 'informativa', 0: 'navegacional', None: 'sin clasificar'}
IN_ADS = {'ACTIVE': 'activa', 'PAUSED': 'existe en pausa', 'COVERED': 'cubierta por otra keyword', 'NOT_BOUGHT': 'nueva'}
NEGATED = re.compile(r'\b(?:no|sin|ni|nunca|evita|evitar|excluye|excluir|descarta|descartar|quita|quitar|salvo|excepto|menos)\b')
CHANNEL = {'ADS': 'Ads', 'SEO+ADS': 'SEO y Ads', 'SEO': 'SEO', 'EXCLUDED': 'no priorizar', 'UNKNOWN': 'sin canal declarado'}


def reason_out(row):
    """Exclusion code, or None for a candidate. An explicit paid channel outranks the intent."""
    if row['excluded'] or row['recommended_channel'] == 'EXCLUDED':
        return 'NO_PRIORIZAR'
    if row['recommended_channel'] == 'SEO':
        return 'SOLO_SEO'
    if row['recommended_channel'] == 'UNKNOWN' and row['intent_level'] in (0, 1):
        return 'NAVEGACIONAL' if row['intent_level'] == 0 else 'INFORMATIVA'
    if row['in_ads'] == 'ACTIVE':
        return 'YA_ACTIVA'
    return 'NEGATIVA_DE_CUENTA' if row['account_negatives'] else None


def service(row, services):
    """Closest authorized service by shared words, or None: an unmatched service is never assumed."""
    words = _words(row['keyword'], row['cluster'], row['landing'])
    scored = sorted(((len(words & _words(s)), -i, s) for i, s in enumerate(services)), reverse=True)
    best = [x for x in scored if x[0]]
    # A tie on a generic word («psicología») does not say which service it is.
    return best[0][2] if best and (len(best) == 1 or best[0][0] > best[1][0]) else None


def build(c, db=None, days=30):
    """Every study row with its decision. Raises when there is no study to classify."""
    rows = []
    try:
        result = research_ads.compare(c, days, db, universe=rows)
        account = {'complete': result['complete'], 'errors': sorted(result['errors']), 'partial': result['partial_sources'], 'days': days}
        dataset = result['dataset']
    except e.Problem as ex:
        # The study stays valid without the account; what is bought there is then unknown.
        rows = [{**s, 'in_ads': None, 'blocked': [], 'account_negatives': []} for s in research_ads.study(c).values()]
        account, dataset = {'complete': False, 'errors': ['google_ads'], 'partial': [], 'days': days, 'detail': str(ex)[:200]}, research_ads.dataset(c, db)
    known = policy.known(db, c) if db else {}
    items, services = [], c.get('services', [])
    for row in rows:
        key = kg.accentless(row['keyword'])
        notes = (['conflicto con negativas de otras campañas: ' + ', '.join(row['blocked'][:3])] if row['blocked'] else []) + (['política conocida: ' + ', '.join(known[key][:2])] if key in known else [])
        if row['intent_level'] == 1:
            notes.append('intención informativa')
        items.append({'key': key, 'keyword': row['keyword'], 'out': reason_out(row), 'channel': row['recommended_channel'], 'intent': row['intent_level'], 'service': service(row, services), 'landing': row['landing'] or None,
                      'volume': row['volume'], 'cpc': row['study_cpc'], 'currency': row['study_cpc_currency'], 'kd': row['kd'], 'priority': row['priority'], 'cluster': row['cluster'], 'in_ads': row['in_ads'], 'notes': notes})
    # Advisory ranking only. Never reuse a snapshot from a different study version.
    if db and dataset.get('study_sha256'):
        from altamira.evidence import sem_snapshot
        try:snapshot = sem_snapshot.load(db,c)
        except e.Problem:snapshot = None
        if snapshot and snapshot['input']['study'] == dataset:
            findings = {x['key']:x for x in snapshot['findings']}
            for x in items:
                match = findings.get(x['key'])
                if match:
                    x.update(snapshot=snapshot['id'],rule=match['rule'])
                    x['notes'].append(snapshot['input']['captured'][:10]+' · '+match['rule']+' · '+(match['reason'] or 'ver captura'))
    items.sort(key=lambda x: (x['out'] is not None, x.get('rule')!='DEMANDA', x['channel'] == 'UNKNOWN', x['service'] is None, x['priority'].upper() != 'P1', -(x['intent'] or 0), x['in_ads'] == 'COVERED', -(x['volume'] or 0), x['keyword']))
    for n, x in enumerate(items, 1):
        x['ref'] = 'E' + str(n)
    return {'dataset': dataset, 'account': account, 'total': len(items), 'items': items}


def admissible(sem):
    """Candidates for a local Search draft, not permission to send mutations."""
    return [{'resource':x['keyword'],'action':'proponer_keyword','evidence':x['ref'],
             'expected':'Cubrir demanda en Search','missing':['validateOnly','aprobación']}
            for x in candidates(sem) if not any(n.startswith('política conocida:') for n in x['notes'])]


def check_alternatives(db,c,previous,plan):
    def texts(p):return {kg.canonical(k['text']) for g in p['groups'] for k in g['keywords']}
    additions = texts(plan)-texts(previous)
    if not additions:return
    known = policy.known(db,c)
    if not any(kg.accentless(t) in known for t in texts(previous)):return
    try:sem = build(c,db)
    except e.Problem:sem = None
    eligible = {kg.canonical(x['resource']) for x in admissible(sem)} if sem and sem['account']['complete'] else set()
    if not additions <= eligible:
        raise e.Problem('Alternativa tras rechazo sin evidencia suficiente. No pruebes sinónimos: quita la keyword o elige una candidata del estudio y vuelve a validar.')
    plan['evidence'] = evidence(plan,sem)


def counts(sem):
    out = {}
    for x in sem['items']:
        if x['out']:
            out[x['out']] = out.get(x['out'], 0) + 1
    return dict(sorted(out.items(), key=lambda p: -p[1]))


def candidates(sem):
    """In rank order, taking turns between services so that none disappears from a short list."""
    lanes = {}
    for x in sem['items']:
        if not x['out']:
            lanes.setdefault(x['service'], []).append(x)
    out = []
    while any(lanes.values()):
        for lane in lanes.values():
            if lane:
                out.append(lane.pop(0))
    return out


COLUMNS = ('ref', 'keyword', 'canal', 'intencion', 'servicio', 'landing', 'volumen_estimado', 'cpc_estimado', 'prioridad', 'en_ads', 'avisos')


def brief(x):
    """Row for the generator, in COLUMNS order. Missing data is null, never zero."""
    return [x['ref'], x['keyword'], CHANNEL[x['channel']], INTENT[x['intent']], x['service'], x['landing'], x['volume'], x['cpc'], x['priority'] or None, IN_ADS.get(x['in_ads'], 'sin comprobar'), '; '.join(x['notes']) or None]


def _asked(text, request):
    """The operator named this exact term, and not to leave it out."""
    term = r'(?<!\w)' + re.escape(kg.accentless(text)) + r'(?!\w)'
    return any(re.search(term, part) and not NEGATED.search(part) for part in re.split(r'[.;:\n]|,? pero ', kg.accentless(request)))


def _index(sem):
    exact, loose = {}, {}
    for x in sem['items']:
        exact.setdefault(x['key'], x)
        loose.setdefault(draft_match._tokens(x['keyword']), x)
    return exact, loose


def find(text, index):
    """(row, how): the same term, the same words in another order or number, or nothing."""
    exact, loose = index
    row = exact.get(kg.accentless(text))
    return (row, 'ESTUDIO') if row else (loose[draft_match._tokens(text)], 'VARIANTE') if draft_match._tokens(text) in loose else (None, 'HIPOTESIS')


def enforce(outline, sem, request=''):
    """Drop what the study or the account rules out, unless the operator named it in the request."""
    if not sem or not outline:
        return []
    index, notes = _index(sem), []
    for group in outline['groups']:
        kept = []
        for k in group['keywords']:
            row, _ = find(k['text'], index)
            if row and any(n.startswith('política conocida:') for n in row['notes']):
                notes.append('Keyword «'+k['text']+'» con rechazo registrado: revisa la operación original, sin generar sinónimos.')
            elif row and row['out'] and not _asked(k['text'], request):
                notes.append('Keyword «' + k['text'] + '» descartada: ' + OUT[row['out']])
            else:
                kept.append(k)
        group['keywords'] = kept
    return notes


def evidence(plan, sem):
    """Why each keyword is in the plan, and how the rest of the study was settled."""
    if not sem:
        return {'dataset': None, 'keywords': [{'text': k['text'], 'match': k['match'], 'origin': 'HIPOTESIS'} for g in plan['groups'] for k in g['keywords']], 'excluded': {}, 'examples': {}, 'study_rows': 0, 'account_complete': False}
    index, words, used = _index(sem), [], set()
    for g in plan['groups']:
        for k in g['keywords']:
            row, origin = find(k['text'], index)
            item = {'text': k['text'], 'match': k['match'], 'origin': origin}
            if row:
                used.add(row['ref'])
                item |= {'ref': row['ref'], 'term': row['keyword'], 'channel': row['channel'], 'intent': row['intent'], 'service': row['service'], 'landing': row['landing'], 'volume': row['volume'], 'cpc': row['cpc'], 'in_ads': row['in_ads'],
                         'notes': row['notes'], 'against': row['out'], **{k:row[k] for k in ('snapshot','rule') if k in row}}
            words.append(item)
    examples = {}
    for x in sem['items']:
        if x['out'] and len(examples.setdefault(x['out'], [])) < 3:
            examples[x['out']].append(x['keyword'])
    label = sem['dataset'] or {}
    return {'dataset': {k: label.get(k) for k in ('title', 'version', 'sha256', 'imported_at', 'study_sha256', 'state') if label.get(k)} or None, 'keywords': words, 'excluded': counts(sem), 'examples': examples, 'study_rows': sem['total'],
            'not_chosen': sum(not x['out'] and x['ref'] not in used for x in sem['items']), 'account_complete': sem['account']['complete']}


def clean(raw, groups):
    """Bounded copy for the saved draft, one line per keyword it really has. Never reaches Google Ads."""
    if not isinstance(raw, dict) or not isinstance(raw.get('keywords'), list):
        raise e.Problem('Evidencia del borrador no válida.')
    def flat(v):
        return v[:300] if isinstance(v, str) else v if v is None or type(v) in (bool, int, float) else [str(x)[:200] for x in v[:5]] if isinstance(v, list) else None
    fields = ('text', 'match', 'origin', 'ref', 'term', 'channel', 'intent', 'service', 'landing', 'volume', 'cpc', 'in_ads', 'notes', 'against', 'snapshot', 'rule')
    known = {(x.get('text'), x.get('match')): {k: flat(x[k]) for k in fields if k in x} for x in raw['keywords'][:320] if isinstance(x, dict)}
    return {'dataset': {str(k)[:40]: flat(v) for k, v in raw['dataset'].items()} if isinstance(raw.get('dataset'), dict) else None,
            'keywords': [known.get((k['text'], k['match'])) or {'text': k['text'], 'match': k['match'], 'origin': 'HIPOTESIS'} for g in groups for k in g['keywords']],
            'excluded': {k: v for k, v in (raw.get('excluded') or {}).items() if k in OUT and type(v) is int}, 'examples': {k: flat(v) for k, v in (raw.get('examples') or {}).items() if k in OUT},
            **{k: raw[k] for k in ('study_rows', 'not_chosen', 'account_complete') if type(raw.get(k)) in (int, bool)}}


NEGATIVE_NOTE = ('Son exclusiones propuestas para esta campaña, no búsquedas observadas. '
                 'El borrador no registra una fuente por negativa; confirma que no excluyan servicios ofrecidos.')


def draft_lines(plan):
    """Explain only keywords actually present, including legacy drafts lacking provenance."""
    proof = plan.get('evidence') or {}
    rows = {(x.get('text'), x.get('match')): x for x in proof.get('keywords', []) if isinstance(x, dict)}
    lines = []
    for g in plan.get('groups', []):
        for k in g.get('keywords', []):
            row = rows.get((k['text'], k.get('match')))
            if row and (row.get('origin') == 'HIPOTESIS' or row.get('origin') in ('ESTUDIO', 'VARIANTE') and row.get('ref')):
                lines.extend(describe({'keywords':[row], 'excluded':{}, 'examples':{}})[0])
            else:
                lines.append('«' + k['text'] + '»: sin justificación registrada en este borrador')
    return lines, describe({**proof, 'keywords':[], 'excluded':proof.get('excluded', {}), 'examples':proof.get('examples', {})})[1]


def describe(proof):
    """Lines for the operator: one per keyword and one per exclusion reason."""
    lines = []
    for x in proof['keywords']:
        if x['origin'] == 'HIPOTESIS':
            lines.append('«' + x['text'] + '»: **hipótesis**, no consta en el estudio')
            continue
        facts = [x['ref'] + (' (variante de «' + str(x.get('term')) + '»)' if x['origin'] == 'VARIANTE' else ''), CHANNEL.get(x.get('channel'), 'sin canal declarado'), 'intención ' + INTENT.get(x.get('intent'), 'sin clasificar')]
        facts += ['servicio ' + x['service']] if x.get('service') else ['servicio sin confirmar']
        facts += [str(x['volume']) + ' búsquedas/mes estimadas'] if x.get('volume') is not None else []
        facts += ['CPC estimado ' + format(x['cpc'], '.2f').replace('.', ',')] if isinstance(x.get('cpc'), (int, float)) else []
        facts += ['en Ads: ' + IN_ADS.get(x.get('in_ads'), 'sin comprobar')] + list(x.get('notes') or [])
        facts += ['pedida por ti, aunque ' + OUT[x['against']]] if x.get('against') in OUT else []
        lines.append('«' + x['text'] + '»: ' + ' · '.join(facts))
    out = [str(n) + ' fuera porque ' + OUT[k] + (': ' + ', '.join(proof['examples'].get(k) or []) + ('…' if n > len(proof['examples'].get(k) or []) else '') if proof['examples'].get(k) else '') for k, n in proof['excluded'].items()]
    if proof.get('not_chosen'):
        out.append(str(proof['not_chosen']) + ' candidatas válidas sin usar en esta propuesta')
    return lines, out
