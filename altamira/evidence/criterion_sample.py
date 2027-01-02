"""Describe observed criterion rows, separately from the bounded plan preview.

The engine counts; the model only reads these numbers. Nothing here queries
Google Ads or changes a campaign.
"""
from collections import Counter

# The GAQL capture filters `ad_group_criterion.status != REMOVED`, so a zero in
# REMOVED means "not observed because excluded", never "none exist".
STATES = ('ENABLED', 'PAUSED')


def states(criteria):
    if criteria is None:
        return None
    counts = Counter(c.get('status') for c in criteria)
    known = {s: counts[s] for s in STATES}
    return {**known, 'REMOVED': None, 'UNKNOWN': len(criteria) - sum(known.values())}


def preview(received, shown, limit):
    return {'received': received, 'shown': shown, 'preview_limit': limit,
            'preview_truncated': None if received is None else shown < received,
            'pagination': 'read_detail: offset sobre la captura bruta, no sobre esta muestra filtrada'}


def keywords(rows, shown, limit, *, complete=None):
    """Breakdown of one campaign's keyword criteria by state and level.

    `rows` is the raw ad_group_criterion capture of this turn. The query already
    excludes REMOVED, so that state is reported as not observed, never as zero.
    """
    criteria = None if rows is None else [r['adGroupCriterion'] for r in rows]
    pos = None if criteria is None else [c for c in criteria if not c.get('negative')]
    meta = preview(None if criteria is None else len(criteria), shown, limit)
    return {**meta,
            'positive_received': None if pos is None else len(pos),
            'group_negative_rows': None if criteria is None else len(criteria) - len(pos),
            'positive_states': states(pos),
            'removed_excluded_by_query': True,
            'complete': complete,
            'levels': 'criterios de grupo (ad_group_criterion); las negativas de campaña y las listas compartidas se leen aparte',
            'filters': 'Tipo KEYWORD; estado != REMOVED; muestra de positivas limitada a ' + str(limit) + ' filas'}


def count_text(n):
    return 'no disponible' if n is None else str(n)


def keyword_line(meta):
    st = meta['positive_states']
    observed = '' if st is None else ' (' + ', '.join(f'{k}: {v}' for k, v in st.items() if v is not None) + ' observados' + ('; retiradas no observadas: el filtro las excluye' if meta.get('removed_excluded_by_query') else '') + ')'
    return ('criterios de keyword: ' + count_text(meta['received']) + ' brutos; positivas: '
            + count_text(meta['positive_received']) + observed
            + '; negativas de grupo: ' + count_text(meta['group_negative_rows'])
            + '; muestra de positivas: ' + count_text(meta['shown'])
            + (' (truncada)' if meta['preview_truncated'] else ' (completa)')
            + '. ' + meta['levels'] + '. ' + meta['filters'] + '.'
            + (' Cobertura incompleta.' if meta['complete'] is False else ''))
