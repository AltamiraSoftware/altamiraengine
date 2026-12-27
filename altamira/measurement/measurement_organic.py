"""Independent aggregate comparison of GSC and GA4. No attribution of a lead
to a search query, no link creation, no remote mutation."""
import math
from urllib.parse import quote, urlsplit

from altamira.core import engine as e
from altamira.ads import optimization as o
from altamira.measurement import measurement_plan as mp

DATA = 'https://analyticsdata.googleapis.com/v1beta/properties/'


def _number(value):
    if isinstance(value, bool):
        return None
    try:
        n = float(value)
        return n if math.isfinite(n) and n >= 0 else None
    except (ValueError, TypeError, OverflowError):
        return None


def _request(url, body):
    return e.request(url, data=body, headers={'Authorization': 'Bearer ' + e.token()})


def _ga4(c, body):
    prop = str(c.get('ga4_property') or '')
    if not prop.isdigit():
        raise e.Problem('Configura una propiedad GA4.')
    return _request(DATA + prop + ':runReport', body)


def _exact(field, value):
    return {'filter': {'fieldName': field, 'stringFilter': {
        'matchType': 'EXACT', 'value': value, 'caseSensitive': True}}}


def approved_pages(c):
    result = {}
    for value in ['https://' + c['domain'] + '/', *c.get('landing_urls', [])]:
        try:
            url = o.landing(c, value)
            parts = urlsplit(url)
        except (e.Problem, ValueError, TypeError):
            continue
        path = parts.path or '/'
        # Keep distinct hosts/paths. Never strip or reinterpret a query.
        result[url] = path
    return dict(list(result.items())[:50])


def gsc_pages(c, dates, urls):
    discovery = mp.gsc_discovery(c)
    if discovery['state'] != 'MATCHED':
        raise e.Problem('Propiedad GSC no verificada.')
    site = discovery['configured']
    data = _request(mp.GSC + 'sites/' + quote(site, safe='') + '/searchAnalytics/query',
                    {'startDate': dates[0], 'endDate': dates[1], 'dimensions': ['page'],
                     'type': 'web', 'dataState': 'final', 'rowLimit': 250})
    result = {}
    seen = set()
    for row in data.get('rows', []):
        keys = row.get('keys', [])
        if len(keys) != 1 or keys[0] not in urls:
            continue
        url = keys[0]
        if url in seen:
            result.pop(url, None)
            continue
        seen.add(url)
        result[url] = {k: _number(row.get(k)) for k in ('clicks', 'impressions', 'ctr', 'position')}
    return {'site': site, 'rows': result, 'returned_rows': len(data.get('rows', [])),
            'coverage': 'TOP_ROWS_ONLY'}


def ga4_pages(c, dates, paths, stream):
    stream_id = stream['stream'].rsplit('/', 1)[-1]
    metrics = ('sessions', 'keyEvents')
    data = _ga4(c, {'dateRanges': [{'startDate': dates[0], 'endDate': dates[1]}],
                    'dimensions': [{'name': 'landingPage'}],
                    'metrics': [{'name': n} for n in metrics],
                    'dimensionFilter': {'andGroup': {'expressions': [
                        _exact('streamId', stream_id), _exact('sessionSource', 'google'),
                        _exact('sessionMedium', 'organic'),
                        {'filter': {'fieldName': 'landingPage', 'inListFilter': {
                            'values': sorted(set(paths)), 'caseSensitive': True}}}]}},
                    'limit': '250'})
    if [x.get('name') for x in data.get('dimensionHeaders', [])] != ['landingPage'] or [
            x.get('name') for x in data.get('metricHeaders', [])] != list(metrics):
        raise e.Problem('Esquema de respuesta GA4 inesperado.')
    result = {}
    seen = set()
    for row in data.get('rows', []):
        dim, vals = row.get('dimensionValues', []), row.get('metricValues', [])
        if len(dim) != 1 or len(vals) != len(metrics):
            continue
        path = dim[0].get('value')
        if path not in paths:
            continue
        if path in seen:
            result.pop(path, None)
            continue
        seen.add(path)
        result[path] = {k: _number(v.get('value')) for k,v in zip(metrics, vals)}
    metadata = data.get('metadata') or {}
    return {'rows': result, 'returned_rows': len(data.get('rows', [])),
            'thresholding': bool(metadata.get('subjectToThresholding')),
            'data_loss_from_other_row': bool(metadata.get('dataLossFromOtherRow')),
            'row_count': data.get('rowCount')}


def native_link_signal(c, dates):
    """Positive linked metrics indicate some active integration, not the linked
    property/stream identity. Zero, empty or errors do not prove absence."""
    names = ('organicGoogleSearchClicks', 'organicGoogleSearchImpressions')
    data = _ga4(c, {'dateRanges': [{'startDate': dates[0], 'endDate': dates[1]}],
                    'metrics': [{'name': n} for n in names], 'limit': '1'})
    rows = data.get('rows', [])
    headers = [x.get('name') for x in data.get('metricHeaders', [])]
    vals = rows[0].get('metricValues', []) if len(rows) == 1 and headers == list(names) else []
    values = {k: _number(v.get('value')) for k,v in zip(names, vals)} if len(vals) == 2 else {}
    return {'state': 'ACTIVE_LINK_SIGNAL' if any(v is not None and v > 0 for v in values.values()) else 'UNKNOWN',
            'metrics': values, 'identity_verified': False,
            'note': 'Comprobar el vínculo exacto GA4–GSC y el flujo web en Administrar. No se crea desde esta lectura.'}


def report(c, days=28):
    dates = o.date_window(days, 3)
    urls = approved_pages(c)
    if not urls:
        raise e.Problem('No hay páginas autorizadas.')
    gsc = mp._read(gsc_pages, c, dates, urls)
    stream = mp._read(mp.web_stream, c)
    target = stream.get('data') or {}
    ga4 = mp._read(ga4_pages, c, dates, list(urls.values()), target) if target.get('state') == 'MATCHED' else {
        'state': 'UNAVAILABLE', 'data': None}
    linked = mp._read(native_link_signal, c, dates) if target.get('state') == 'MATCHED' else {
        'state': 'UNAVAILABLE', 'data': None}
    grow = (gsc.get('data') or {}).get('rows', {})
    arow = (ga4.get('data') or {}).get('rows', {})
    # Do not allocate a path total to multiple host variants. In addition to
    # configured variants, consider exact GSC variants returned by the API.
    counts = {p: list(urls.values()).count(p) for p in set(urls.values())}
    rows = []
    for url,path in urls.items():
        ambiguous = counts[path] != 1
        rows.append({'url': url, 'gsc': grow.get(url), 'ga4': None if ambiguous else arow.get(path),
                     'comparison': 'AMBIGUOUS_PATH' if ambiguous else 'AGGREGATE_PATH_ONLY'})
    return {'scope': mp.scope(c), 'dates': list(dates), 'read_at': mp.now(), 'pages': rows,
            'gsc': {**gsc, 'data': {k:v for k,v in (gsc.get('data') or {}).items() if k != 'rows'}},
            'ga4': {**ga4, 'data': {k:v for k,v in (ga4.get('data') or {}).items() if k != 'rows'}},
            'native_link': linked.get('data') or {'state': 'UNKNOWN', 'identity_verified': False},
            'note': 'Mismo intervalo de fechas, informes independientes. GA4 agregado por ruta y flujo (puede incluir varios hosts); GSC por URL canónica. No son métricas equivalentes ni atribución de consultas. Zona horaria, consentimiento y cobertura difieren. Ausencia de fila no significa cero.'}
