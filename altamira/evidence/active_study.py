"""Which archived version feeds the keyword table compared with Google Ads.

The table (research/<client>.csv) stays as the working format. A record next to it
names the artifact, version and hash behind every run of rows, and the hash of the
table itself: a table edited or copied by hand is reported as unlinked, never
attributed to a version it does not come from.
"""
import csv
import hashlib
import io
import json
import os
from datetime import datetime, timezone

from altamira.core import engine as e

MAX_ROWS = 3000
FIELDS = ('artifact_id', 'version', 'sha256', 'title', 'obtained_at')
UNLINKED = {k: None for k in FIELDS}


def _paths(c, root=None):
    base = (root or e.ROOT) / 'research'
    return base / (c['id'] + '.csv'), base / (c['id'] + '.source.json')


def _domain(c):
    return c['domain'].lower().removeprefix('www.')


def read(c, root=None):
    """Provenance of the current table; `rows` of each source keep the table order."""
    table, record = _paths(c, root)
    if not table.is_file():
        return {'state': 'ABSENT', 'sources': [], 'rows': 0, 'study_sha256': None, 'updated_at': None}
    sha = hashlib.sha256(table.read_bytes()).hexdigest()
    try:
        saved = json.loads(record.read_text(encoding='utf-8'))
        valid = saved['study_sha256'] == sha and saved['domain'] == _domain(c)
    except (OSError, ValueError, KeyError, TypeError):
        valid = False
    if not valid:
        return {'state': 'UNLINKED', 'sources': [], 'rows': None, 'study_sha256': sha, 'updated_at': None,
                'note': 'La tabla del contraste no procede de una versión archivada o se ha modificado fuera del motor. Activa una versión desde la biblioteca.'}
    linked = [bool(s['artifact_id']) for s in saved['sources']]
    return {'state': 'LINKED' if all(linked) else 'PARTIAL', 'sources': saved['sources'], 'rows': saved['rows'], 'study_sha256': sha, 'updated_at': saved['updated_at']}


def merge(c, rows, source, *, append, root=None):
    """(rows, sources) that would be saved. Raises before anything is written."""
    table, _ = _paths(c, root)
    owned = []
    if append and table.is_file():
        old = e.parse_research(c, table.read_text(encoding='utf-8-sig'))
        known, owners = read(c, root), []
        if known['rows'] == len(old):
            owners = [s for s in known['sources'] for _ in range(s['rows'])]
        owned = [(r, {k: s.get(k) for k in FIELDS}) for r, s in zip(old, owners or [UNLINKED] * len(old))]
    if len(owned) + len(rows) > MAX_ROWS:
        raise e.Problem('Máximo de 3.000 filas en el estudio combinado.')
    unique = {}
    for row, origin in owned + [(r, {k: source.get(k) for k in FIELDS}) for r in rows]:
        # The first observation keeps the credit for an identical row.
        unique.setdefault(json.dumps(row, sort_keys=True, ensure_ascii=False), (row, origin))
    sources = []
    for _, origin in unique.values():
        if sources and {k: sources[-1][k] for k in FIELDS} == origin:
            sources[-1]['rows'] += 1
        else:
            sources.append({**origin, 'rows': 1})
    return [row for row, _ in unique.values()], sources


def save(c, rows, sources, root=None):
    """Write table and record. An interrupted save leaves a mismatch, not a false link."""
    table, record = _paths(c, root)
    table.parent.mkdir(exist_ok=True)
    text = io.StringIO(newline='')
    writer = csv.DictWriter(text, fieldnames=e.RESEARCH_COLUMNS)
    writer.writeheader()
    writer.writerows(rows)
    raw = text.getvalue().encode('utf-8')
    link = {'study_sha256': hashlib.sha256(raw).hexdigest(), 'domain': _domain(c), 'rows': len(rows), 'sources': sources, 'updated_at': datetime.now(timezone.utc).isoformat()}
    for path, content in ((record, json.dumps(link, ensure_ascii=False, indent=1).encode('utf-8')), (table, raw)):
        tmp = path.with_suffix('.tmp')
        tmp.write_bytes(content)
        os.chmod(tmp, 0o600)
        tmp.replace(path)
    return read(c, root)


def label(dataset):
    if dataset['state'] == 'ABSENT':
        return 'Sin estudio activo.'
    if dataset['state'] == 'UNLINKED':
        return 'Origen sin vincular a una versión archivada.'
    seen = {}
    for s in dataset['sources']:
        key = ('«' + s['title'] + '» v' + str(s['version']) + (', datos del ' + s['obtained_at'] if s['obtained_at'] else ', sin fecha de datos')) if s['artifact_id'] else 'filas sin versión vinculada'
        seen[key] = seen.get(key, 0) + s['rows']
    return '; '.join(k + ': ' + str(n) + ' filas' for k, n in seen.items()) + '.'
