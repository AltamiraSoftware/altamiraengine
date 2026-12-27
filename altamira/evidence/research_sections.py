"""Which parts of the archived studies a request needs, decided by the engine.

The model may still ask for more, but it no longer has to remember to. Everything
goes through the shared query service, so the per-version AI permission and the
restricted fields apply unchanged.
"""
import json
import re

from altamira.core import engine as e

ASKED = {
    'phase': r'\bfases?\b|\betapas?\b|\bestado (?:del?|de la) (?:estudio|investigacion)\b',
    'task': r'\btareas?\b|\bpendientes?\b|\bproximos pasos\b|\bque falta\b',
    'competitor': r'\bcompetidor\w*|\bcompetencia\b|\brival\w*',
    'serp': r'\bserps?\b|\bresultados de (?:google|busqueda)\b',
    'page': r'\blandings?\b|\bpaginas?\b|\barquitectura\b|\burls?\b',
    'ad': r'\banuncios?\b|\brsa\b|\bcopys?\b',
    'cluster': r'\bclusters?\b|\btematicas?\b|\bagrupa\w*',
    'keyword': r'\bkeywords?\b|\bpalabras? clave\b|\bterminos?\b',
    'decision': r'\bdecision\w*|\brecomendacion\w*',
    'hypothesis': r'\bhipotesis\b',
    'observation': r'\bobservacion\w*|\bhistoric\w*|\bevolucion\b',
    'source': r'\bfuentes?\b|\bprocedencia\b',
    'conflict': r'\bconflictos?\b|\bcontradicc\w*',
}
GOALS = {
    'launch': ('decision', 'cluster', 'page', 'competitor', 'ad', 'phase'),
    'edit': ('keyword', 'cluster', 'ad', 'decision'),
    'followup': ('task', 'phase', 'decision', 'observation'),
    'audit': ('conflict', 'decision', 'hypothesis', 'competitor'),
}
ABOUT_STUDY = re.compile(r'\bestudios?\b|\binvestigacion\w*|\bsemrush\b|\bahrefs\b|\bjson maestro\b|\bfases?\b|\bcompetidor\w*|\bcompetencia\b|\brivales?\b|\bserps?\b')
NAMES = {'phase': 'fases', 'task': 'tareas', 'competitor': 'competidores', 'serp': 'SERP', 'page': 'páginas', 'ad': 'anuncios observados', 'cluster': 'grupos temáticos', 'keyword': 'palabras clave',
         'decision': 'decisiones', 'hypothesis': 'hipótesis', 'observation': 'observaciones', 'source': 'fuentes', 'conflict': 'contradicciones'}
MAX_KINDS, ASKED_ROWS, GOAL_ROWS, CHARS = 6, 8, 3, 10000


def wanted(text, goal=None):
    """({kind: asked by the operator?}) in order. Empty when the study is not involved."""
    from altamira.evidence.evidence_flow import normalize
    n = normalize(text)
    asked = [k for k, pattern in ASKED.items() if re.search(pattern, n)] if goal or ABOUT_STUDY.search(n) else []
    chosen = {k: True for k in asked}
    for k in GOALS.get(goal, ()):
        chosen.setdefault(k, False)
    return dict(list(chosen.items())[:MAX_KINDS])


def _phase(text, studies):
    """A phase named in the request, using the names the study itself declares."""
    from altamira.evidence.evidence_flow import normalize
    n = normalize(text)
    if not re.search(r'\b(?:fase|etapa)\b', n):
        return None
    names = {str(p['phase']) for s in studies for p in s['phases']}
    return max((p for p in names if re.search(r'\b(?:fase|etapa)\s+(?:de\s+|del\s+)?' + re.escape(normalize(p).replace('_', ' ')) + r'\b', n)), key=len, default=None)


def collect(ctx, text, goal=None, *, focus=(), record=None):
    """(source, trace) for the chosen sections, or (None, []) when none apply."""
    from altamira.evidence.evidence_flow import _words
    kinds = wanted(text, goal)
    studies = ctx.query('list_research_archive', {'limit': 10}) if kinds else {'total': 0}
    if not studies['total']:
        return None, []
    phase, words = _phase(text, studies['items']), set(focus) | _words(text)
    data, coverage, pending, trace, used = {}, {}, [], [], 0
    for kind, asked in kinds.items():
        args = {'kind': kind, 'limit': 25, **({'phase': phase} if phase and asked and kind != 'phase' else {})}
        try:
            found = ctx.query('search_research_archive', args)
        except e.Problem as ex:
            trace.append({'tool': 'search_research_archive', 'status': 'error', 'detail': str(ex)[:300]})
            pending.append('No se pudieron leer ' + NAMES[kind] + ' del estudio.')
            continue
        rows = sorted(found['items'], key=lambda r: -len(words & _words(r['label'], json.dumps(r['data'], ensure_ascii=False))))
        shown = []
        for row in rows[:ASKED_ROWS if asked else GOAL_ROWS]:
            size = len(json.dumps(row, ensure_ascii=False))
            if used + size > CHARS:
                break
            used += size
            shown.append(row)
        if asked and not found['total']:
            pending.append('El estudio archivado no contiene ' + NAMES[kind] + (' de la fase «' + phase + '»' if 'phase' in args else '') + '.')
        if found['total']:
            coverage[kind] = {'shown': len(shown), 'total': found['total'], 'requested': asked}
        if shown:
            data[kind] = shown
        event = {'kind': kind, 'total': found['total'], 'shown': len(shown), 'evidence_ids': [r['reference']['evidence_id'] for r in shown], 'planned_by': 'engine'}
        trace.append({'tool': 'search_research_archive', 'status': 'ok'})
        if record:
            record('search_research_archive', 'ok', event)
    if not data and not pending:
        return None, trace
    return {'status': 'OK' if data else 'NOT_FOUND', 'rows': sum(len(v) for v in data.values()), 'coverage': coverage, 'pending': pending, 'data': data,
            'note': 'Apartados elegidos por el motor según la petición. Cita título, versión y fecha. Son observaciones de su fecha, no datos en vivo ni cambios aprobados; el resto se consulta con search_research_archive.'}, trace


def line(source):
    """What the operator sees: sections, how much of each, and where they come from."""
    if not source or not source['data']:
        return None
    parts = [str(c['shown']) + (' de ' + str(c['total']) if c['total'] > c['shown'] else '') + ' ' + NAMES[k] for k, c in source['coverage'].items() if c['shown']]
    cited = dict.fromkeys('«' + r['reference']['title'] + '» v' + str(r['reference']['version']) + (' (' + r['reference']['obtained_at'] + ')' if r['reference']['obtained_at'] else '') for rows in source['data'].values() for r in rows)
    return 'Apartados del estudio consultados: ' + ', '.join(parts) + '. Fuente: ' + ', '.join(cited) + '.'
