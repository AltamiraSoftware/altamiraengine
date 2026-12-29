"""What the campaign generator always receives, with one budget per source.

A long source is shortened, with its counts, and never pushes another one out. A source that
could not be read is still named, so its absence is a fact and not a silence.
"""
import json
import re
from datetime import datetime, timezone

from altamira.ads import ads_evidence as ae
from altamira.ads import sem_candidates as sem_rules
from altamira.evidence.context_service import sanitize
from altamira.measurement import conversion_contract

BUDGET = {'cuenta': 3000, 'campana_relacionada': 4500, 'negativas': 3000, 'objetivos_conversion': 2500, 'medicion': 2500, 'candidatas_sem': 11000, 'exclusiones_estudio': 2000,
          'apartados_estudio': 5000, 'documentos': 6000, 'seo': 2500, 'landings': 2000, 'cobertura': 3500}
FACT_CHARS = 9000


def size(value):
    return len(json.dumps(value, ensure_ascii=False))


def fit(value, limit):
    """(shorter value, {path: [shown, total]}). Lists lose their tail, then long texts do."""
    value, cut = json.loads(json.dumps(value, ensure_ascii=False)), {}
    def walk(node, path):
        if isinstance(node, dict):
            for k, v in node.items():
                yield from walk(v, path + (k,))
        elif isinstance(node, list):
            yield path, node
            for i, v in enumerate(node):
                yield from walk(v, path + (i,))
    while size(value) > limit:
        found = [(size(node), path, node) for path, node in walk(value, ()) if len(node) > 1]
        if found:
            _, path, node = max(found, key=lambda x: (x[0], -len(x[1])))
            name = '.'.join(map(str, path)) or 'filas'
            total = cut.get(name, [0, len(node)])[1]
            del node[max(1, int(len(node) * .8)):]
            cut[name] = [len(node), total]
            continue
        texts = []
        def strings(node):
            for k, v in list(node.items() if isinstance(node, dict) else enumerate(node)):
                if isinstance(v, str) and len(v) > 80:
                    texts.append((len(v), node, k))
                elif isinstance(v, (dict, list)):
                    strings(v)
        strings(value if isinstance(value, (dict, list)) else [value])
        if not texts:
            break
        _, node, key = max(texts, key=lambda x: x[0])
        node[key] = node[key][:max(60, len(node[key]) // 2)] + '…'
        cut['textos'] = ['recortados', 'originales']
    return value, cut


def _source(packet, kind):
    return [(k, v) for k, v in packet.items() if k.split(':')[1] == kind]


def _slim(found):
    return [{k: v[k] for k in ('status', 'period', 'pending_conclusions', 'data') if v[k]} for _, v in found]


def _missing(found, text):
    return {'estado': 'NO_DISPONIBLE', 'motivo': '; '.join(p for _, v in found for p in v['pending_conclusions'])[:300] or text}


def build(c, request, planned, sem, contract):
    """Evidence by section. Every mandatory section is present, with data or with its reason."""
    packet = planned.packet()
    campaigns = planned.captures.get(('campaign_config', None, 30, 0))
    study, chosen = _source(packet, 'research'), {}
    chosen['cuenta'] = {'campanas': [{'nombre': r['campaign'].get('name'), 'estado': r['campaign'].get('status'), 'canal': r['campaign'].get('advertisingChannelType'), 'campaignBudget': {'amountMicros': r.get('campaignBudget', {}).get('amountMicros')}}
                                     for r in sorted(campaigns, key=lambda r: (r['campaign'].get('advertisingChannelType') != 'SEARCH', r['campaign'].get('status') != 'ENABLED'))]} if campaigns is not None else _missing(_source(packet, 'ads_scope'), 'Campañas sin leer.')
    for name, kind, text in (('campana_relacionada', 'ads_config', 'No hay una campaña Search relacionada identificada.'), ('negativas', 'ads_negatives', 'Negativas sin leer.'), ('medicion', 'measurement', 'Medición sin leer.'),
                             ('apartados_estudio', 'research_sections', 'No hay apartados archivados del estudio.'), ('documentos', 'documents', 'No hay documentos compartidos.'), ('seo', 'seo', 'Search Console sin leer.')):
        found = [x for x in _source(packet, kind) if x[1]['data'] is not None]
        chosen[name] = _slim(found) if found else _missing(_source(packet, kind), text)
    chosen['objetivos_conversion'] = {k: contract.get(k) for k in ('status', 'reason', 'level', 'pairs', 'actions', 'secondary')} | {'significado': conversion_contract.STATUS[contract['status']]}
    if sem:
        allowed = {x['evidence'] for x in sem_rules.admissible(sem)}
        ready = [x for x in sem_rules.candidates(sem) if x['ref'] in allowed]
        chosen['candidatas_sem'] = {'total_estudio': sem['total'], 'total_candidatas': len(ready), 'estado_en_ads_comprobado': sem['account']['complete'], 'columnas': list(sem_rules.COLUMNS), 'filas': [sem_rules.brief(x) for x in ready[:150]]}
        chosen['exclusiones_estudio'] = {'recuento': {sem_rules.OUT[k]: n for k, n in sem_rules.counts(sem).items()}, 'ejemplos': [{'keyword': x['keyword'], 'motivo': sem_rules.OUT[x['out']]} for x in sem['items'] if x['out']][:20]}
    else:
        chosen['candidatas_sem'] = _missing(study, 'No hay estudio importado: toda keyword será una hipótesis.')
        chosen['exclusiones_estudio'] = {'estado': 'NO_DISPONIBLE', 'motivo': 'Sin estudio no hay clasificación SEO/SEM.'}
    known = {x['landing'] for x in (sem or {}).get('items', []) if x['landing']}
    for _, v in _source(packet, 'ads_config'):
        known |= {u for a in (v['data'] or {}).get('ads', []) if isinstance(a, dict) for u in re.findall(r'https://[^\s"\\\']+', json.dumps(a))}
    chosen['landings'] = {'conocidas': sorted(known)[:60]} if known else {'estado': 'NO_DISPONIBLE', 'motivo': 'Ninguna fuente declara landings.'}
    chosen['cobertura'] = [{'fuente': k.removeprefix('plan:'), 'estado': v['status'], 'filas': v['rows'], 'periodo': v['period'], 'leida': v['captured_at'][:16], **({'version': v['scope']['modified_at']} if (v['scope'] or {}).get('modified_at') else {}),
                            **({'pendiente': v['pending_conclusions'][:3]} if v['pending_conclusions'] else {})} for k, v in packet.items()]
    evidence, cuts = {}, {}
    for name, limit in BUDGET.items():
        evidence[name], cut = fit(ae.model_view(sanitize(chosen[name])), limit)
        if cut:
            cuts[name] = cut
    if cuts:
        # What was shortened is said next to the data, so a sample is never read as the whole.
        evidence['muestras_recortadas'] = {k: 'se muestra una parte; [mostradas, total]: ' + json.dumps(dict(list(v.items())[:4]), ensure_ascii=False) for k, v in cuts.items()}
    documents = next((v['data'] for _, v in _source(packet, 'documents')), None) or []
    facts, _ = fit(sanitize([{'title': d['title'], 'text': d['text']} for d in documents]), FACT_CHARS)
    return {'request': sanitize(request), 'evidence': evidence, 'facts': facts, 'known_urls': sorted(known)[:60], 'conversion': contract, 'sem': sem,
            'live': [x['name'] for x in planned.discovered.get('campaigns', []) if len(str(x.get('name') or '')) >= 4], 'read_at': datetime.now(timezone.utc).isoformat()}
