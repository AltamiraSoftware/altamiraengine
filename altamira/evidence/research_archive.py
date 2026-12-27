"""Immutable research originals, their versions and a searchable index.

Two levels. The original file is stored byte for byte with its SHA-256 and is
never rewritten. The index holds the entities recognized inside it, each with a
JSON Pointer back to the original, so an unknown field is still reachable even
when nothing here understands it. A new file for the same study is a new
version; contradictions between versions stay visible side by side.

Everything is scoped to one client. An import never shares anything with the AI
provider: that is a separate, reviewed switch per version, and fragments that
look personal or like raw user searches stay local even then.
"""
import base64
import csv
import hashlib
import io
import json
import re
import uuid
import zlib
from collections import Counter
from contextlib import closing
from datetime import date, datetime, timezone
from functools import lru_cache
from pathlib import PurePosixPath, PureWindowsPath
from urllib.parse import urlsplit

from altamira.core import engine as e
from altamira.evidence import active_study
from altamira.evidence import client_documents as docs
from altamira.evidence import context_service as cs
from altamira.evidence import document_extract

MAX_BYTES = e.RESEARCH_MAX_CHARS
MAX_ENTITIES = 20000
MAX_VERSIONS = 500
# Compressed bytes per client; the encrypted database backup is capped at 256 MB.
MAX_CLIENT_BYTES = 48 * 1024 * 1024
VIEW_CHARS = 6000
STUDY_ROWS = 3000

KINDS = ('keyword', 'phase', 'task', 'competitor', 'serp', 'page', 'ad', 'cluster', 'source',
         'decision', 'hypothesis', 'observation', 'conflict', 'section')
# Container names, compared without accents, case or separators.
CONTAINERS = (
    ('phase', r'phasestatus|phases?|fases?|estadofases|estadodefases|etapas?'),
    ('task', r'(?:pending|tareas?|tasks?|pendientes?)\w*|(?:next|proximos)(?:steps|pasos)'),
    ('conflict', r'(?:conflict|conflicto|contradiction|contradiccion)\w*'),
    ('serp', r'\w*serps?|serp(?!feature|caracter)\w*'),
    ('ad', r'(?:competitor|paid|observed|search)?ads|anuncios\w*|adcopies|adcopy'),
    ('competitor', r'(?:competitor|competidor|rival)\w*|competencia'),
    ('keyword', r'keywords?|palabrasclave|keyworduniverse|keywordlist|oportunidades'),
    ('page', r'(?:landing)?pages?|paginas\w*|landings?|urls|arquitectura(?:web)?'),
    ('cluster', r'(?:keyword|topic)?clusters?|clusteres|temas|topics'),
    ('source', r'(?:data)?sources?|fuentes?(?:datos)?'),
    ('decision', r'decisions?|decisiones|decision(?:es)?seosem|recommendations?|recomendaciones'),
    ('hypothesis', r'hypothes[ie]s|hipotesis'),
    ('observation', r'(?:historical)?observations?|observaciones\w*|history|historico\w*|historial\w*'),
)
_CONTAINERS = tuple((kind, re.compile('(?:' + pattern + r')\Z')) for kind, pattern in CONTAINERS)
# Inside these, a row that names a keyword is still about its container.
OWNS_KEYWORDS = frozenset(('serp', 'ad', 'phase', 'task', 'source', 'decision', 'hypothesis', 'observation', 'conflict'))
LABELS = ('keyword', 'term', 'termino', 'name', 'nombre', 'title', 'titulo', 'domain', 'dominio', 'competitor', 'competidor',
          'task', 'tarea', 'decision', 'recommendation', 'recomendacion', 'hypothesis', 'hipotesis', 'cluster', 'query',
          'consulta', 'url', 'landing', 'headline', 'field', 'campo', 'topic', 'tema', 'source', 'fuente', 'description',
          'descripcion', 'text', 'texto', 'note', 'nota', 'phase', 'fase', 'id')
KEYWORD_KEYS = frozenset(e.header_key(x) for x in e.RESEARCH_ALIASES['keyword'])
CONTEXT_KEYS = frozenset(('country', 'pais', 'language', 'idioma', 'device', 'dispositivo', 'database', 'market', 'mercado',
                          'date', 'fecha', 'obtainedat', 'updatedat', 'capturedat', 'location', 'ubicacion', 'currency', 'moneda'))
DATE_KEYS = ('obtained_at', 'data_date', 'date', 'fecha', 'extracted_at', 'fecha_extraccion', 'generated_at', 'updated_at', 'last_updated')
CREDENTIAL_KEYS = frozenset(('password', 'passwd', 'contrasena', 'secret', 'clientsecret', 'apikey', 'accesstoken', 'refreshtoken',
                             'authorization', 'privatekey', 'developertoken', 'sessioncookie'))
PERSONAL_KEYS = frozenset(('email', 'correo', 'phone', 'telefono', 'movil', 'whatsapp', 'patient', 'paciente', 'patientname', 'nombrepaciente',
                           'dni', 'nif', 'nie', 'passport', 'fullname', 'firstname', 'lastname', 'apellidos', 'contactname', 'clinicalnote',
                           'medicalrecord', 'historiaclinica', 'diagnosticopaciente'))
# Large plain figures in these columns are counts, not phone numbers.
FIGURE_KEYS = re.compile(r'results?|resultados|volum|traffic|trafico|cost|count|total|searches|busquedas|impres|clicks|clics|backlinks|visitas|visits|ident?\Z')
RAW_QUERY_KEYS = re.compile(r'(?:search(?:term|quer)|terminos?(?:de)?busqueda|busquedasreales|consultasreales)\w*\Z')
PROVIDERS = ('semrush', 'ahrefs', 'keyword planner', 'search console', 'similarweb', 'moz')
DOMAIN_PATHS = tuple((*parent, key) for parent in ((), ('business',), ('client',), ('cliente',), ('project',), ('proyecto',), ('meta',),
                                                   ('metadata',), ('target',), ('research_plan',))
                     for key in ('domain', 'dominio', 'website', 'web', 'site'))

SCHEMA = """
CREATE TABLE IF NOT EXISTS research_artifacts(
  id TEXT PRIMARY KEY, client TEXT NOT NULL, title TEXT NOT NULL, provider TEXT, created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS research_versions(
  id TEXT PRIMARY KEY, artifact TEXT NOT NULL REFERENCES research_artifacts(id), client TEXT NOT NULL, domain TEXT NOT NULL,
  version INTEGER NOT NULL, supersedes INTEGER, sha256 TEXT NOT NULL, filename TEXT NOT NULL, kind TEXT NOT NULL,
  size INTEGER NOT NULL, original BLOB NOT NULL, imported TEXT NOT NULL, obtained TEXT, summary TEXT NOT NULL,
  shared INTEGER NOT NULL, UNIQUE(artifact,version), UNIQUE(client,domain,sha256));
CREATE TABLE IF NOT EXISTS research_entities(
  version TEXT NOT NULL REFERENCES research_versions(id), client TEXT NOT NULL, seq INTEGER NOT NULL, kind TEXT NOT NULL,
  ekey TEXT NOT NULL, label TEXT NOT NULL, path TEXT NOT NULL, pointer TEXT NOT NULL, phase TEXT, restricted INTEGER NOT NULL,
  data TEXT NOT NULL, text TEXT NOT NULL, PRIMARY KEY(version,seq)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS research_entities_key ON research_entities(client,kind,ekey);
CREATE TABLE IF NOT EXISTS research_resolutions(
  id TEXT PRIMARY KEY, client TEXT NOT NULL, artifact TEXT NOT NULL REFERENCES research_artifacts(id), kind TEXT NOT NULL,
  ekey TEXT NOT NULL, field TEXT NOT NULL, chosen_version INTEGER, decision TEXT NOT NULL, created TEXT NOT NULL);
CREATE TRIGGER IF NOT EXISTS research_versions_keep BEFORE DELETE ON research_versions
  BEGIN SELECT RAISE(ABORT,'research originals are immutable'); END;
CREATE TRIGGER IF NOT EXISTS research_versions_fixed BEFORE UPDATE OF
  id,artifact,client,domain,version,supersedes,sha256,filename,kind,size,original,imported,obtained,summary ON research_versions
  BEGIN SELECT RAISE(ABORT,'research originals are immutable'); END;
"""


def _domain(value):
    value = str(value or '').strip().lower()
    host = urlsplit(value if '://' in value else '//' + value).hostname or ''
    return host.removeprefix('www.')


def _own(c):
    return c['id'], _domain(c['domain'])


def _exists(d):
    return bool(d.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='research_versions'").fetchone())


def _fold(value):
    from altamira.ads import keyword_guard as kg
    return ' '.join(kg.accentless(str(value)).split())


def _scalar(value):
    return isinstance(value, (str, int, float, bool)) and value != ''


def _escape(key):
    return str(key).replace('~', '~0').replace('/', '~1')


_INDEX = re.compile(r'0|[1-9][0-9]{0,8}')


def _step(part):
    """Unescaped JSON Pointer token, or None when its escapes are malformed."""
    return None if re.search(r'~(?![01])', part) else part.replace('~1', '/').replace('~0', '~')


# -- reading the file ----------------------------------------------------
def _text(raw):
    if raw[:2] in (b'\xff\xfe', b'\xfe\xff'):
        return raw.decode('utf-16')
    try:
        return raw.decode('utf-8-sig')
    except UnicodeDecodeError:
        return raw.decode('cp1252', 'replace')


def _pairs(repeated):
    def build(items):
        out = {}
        for key, value in items:
            if key in out:
                repeated.append(key)
            out[key] = value
        return out
    return build


def _table(text):
    try:
        dialect = csv.Sniffer().sniff(text[:12000], delimiters=',;\t|')
    except csv.Error:
        dialect = csv.excel
    rows = csv.reader(io.StringIO(text), dialect=dialect)
    names, seen = [], Counter()
    for name in next(rows, []):
        name = name.strip() or 'columna'
        seen[name] += 1
        names.append(name if seen[name] == 1 else name + ' (' + str(seen[name]) + ')')
    out = []
    for row in rows:
        if any(x.strip() for x in row):
            item = dict(zip(names, row))
            if len(row) > len(names):
                item['columnas sin encabezado'] = ' | '.join(row[len(names):])
            out.append(item)
    return {'rows': out}


def _sections(text):
    out, title, lines, start = [], '', [], 1

    def close():
        body = '\n'.join(lines).strip()
        if title or body:
            out.append({'title': title or 'Inicio', 'line': start, 'text': body})
    for number, line in enumerate(text.splitlines(), 1):
        heading = re.match(r'#{1,6}\s+(.+?)\s*#*\s*\Z', line)
        if heading or len(lines) >= 120:
            close()
            title, lines, start = (heading[1] if heading else title), ([] if heading else [line]), number
        else:
            lines.append(line)
    close()
    return {'sections': out}


def parse(raw, filename):
    """(kind, document, warnings). A file that cannot be indexed keeps its original."""
    suffix = PurePosixPath(filename).suffix.lower()
    if suffix in ('.pdf', '.docx'):
        kind = suffix[1:]
        try:
            if len(raw) > document_extract.MAX_BYTES:
                raise e.Problem('Supera el máximo de extracción local (3 MiB).')
            text = document_extract._pdf(raw) if kind == 'pdf' else document_extract._docx(raw)
            if not text.strip():
                raise e.Problem('Sin texto extraíble; puede ser un escaneo.')
            return kind, _sections(text.replace('\x0c', '\n')), []
        except e.Problem as ex:
            return kind, None, ['Original conservado sin índice: ' + str(ex)]
    if b'\x00' in raw[:4096] and raw[:2] not in (b'\xff\xfe', b'\xfe\xff'):
        raise e.Problem('Formato no admitido. Usa JSON, CSV, TSV, Markdown, TXT, PDF o DOCX.')
    text = _text(raw)
    clean = text.lstrip('\ufeff \r\n\t')
    if suffix == '.json' or (clean.startswith(('{', '[')) and suffix not in ('.md', '.txt')):
        repeated = []

        def constant(name):
            raise ValueError(name)
        try:
            doc = json.loads(clean, object_pairs_hook=_pairs(repeated), parse_constant=constant)
        except RecursionError:
            raise e.Problem('JSON con demasiados niveles anidados.') from None
        except ValueError as ex:
            where = ' (línea ' + str(ex.lineno) + ', columna ' + str(ex.colno) + ')' if isinstance(ex, json.JSONDecodeError) else ''
            raise e.Problem('JSON no válido' + where + '. No se ha guardado nada.') from None
        if not isinstance(doc, (dict, list)):
            raise e.Problem('El JSON debe contener un objeto o una lista.')
        return 'json', doc, (['Claves repetidas dentro de un mismo objeto (' + ', '.join(sorted(set(repeated))[:5]) + '): el índice usa el último valor; el original las conserva todas.'] if repeated else [])
    if suffix in ('.md', '.txt', '.markdown'):
        return 'text', _sections(text), []
    if suffix in ('.csv', '.tsv', ''):
        doc = _table(clean)
        if not doc['rows']:
            raise e.Problem('Archivo sin filas interpretables.')
        return 'table', doc, []
    raise e.Problem('Formato no admitido. Usa JSON, CSV, TSV, Markdown, TXT, PDF o DOCX.')


# -- privacy -------------------------------------------------------------
_TIMESTAMP = re.compile(r'\d{4}-\d\d-\d\d(?:[T ][\d:.+Z-]*)?\Z')


def sensitive(doc):
    """(credentials, personal) pointers. Values are never returned or logged."""
    credentials, personal = [], []
    configured = cs.configured_sensitive_values()

    def visit(value, pointer, key):
        if isinstance(value, (dict, list)) and value and RAW_QUERY_KEYS.match(key):
            personal.append(pointer)
        elif isinstance(value, dict):
            for k, v in value.items():
                if '@' in k or sum(x.isdigit() for x in k) >= 8 and not _TIMESTAMP.match(k):
                    bare = cs._URL.sub(' ', k)
                    if cs._EMAIL.search(bare) or cs._DNI.search(bare) or cs._PHONE.search(bare):
                        personal.append(pointer + '/' + _escape(k))
                        continue
                visit(v, pointer + '/' + _escape(k), e.header_key(k))
        elif isinstance(value, list):
            for i, v in enumerate(value):
                visit(v, pointer + '/' + str(i), key)
        elif _scalar(value):
            text = str(value)
            if (key in CREDENTIAL_KEYS and isinstance(value, str) and len(text) >= 8) or any(s in text for s in configured):
                credentials.append(pointer)
            elif key in PERSONAL_KEYS or RAW_QUERY_KEYS.match(key):
                personal.append(pointer)
            elif isinstance(value, str) and not _TIMESTAMP.match(text) and not (FIGURE_KEYS.search(key) and re.fullmatch(r'[\d.,\s]+', text)):
                bare = cs._URL.sub(' ', text)
                if cs._BEARER.search(bare):
                    credentials.append(pointer)
                elif cs._EMAIL.search(bare) or cs._DNI.search(bare) or cs._PHONE.search(bare):
                    personal.append(pointer)
    visit(doc, '', '')
    return credentials, personal


# -- index ---------------------------------------------------------------
def _container(key):
    key = e.header_key(key)
    return next((kind for kind, pattern in _CONTAINERS if pattern.match(key)), None)


def _keyword(row):
    for key, value in row.items():
        if e.header_key(key) in KEYWORD_KEYS and _scalar(value) and not isinstance(value, bool):
            return str(value).strip()
    return ''


def _label(row, fallback='', first=()):
    keyed = {e.header_key(k): v for k, v in row.items() if _scalar(v)}
    return next((str(keyed[k]).strip() for k in (*first, *LABELS) if keyed.get(k) not in (None, '')), '') or str(fallback)


def _data(row, pointer):
    """Original field names and values, bounded; nested parts become references."""
    out = {}
    for key, value in list(row.items())[:60]:
        name = str(key)[:80]
        if isinstance(value, (dict, list)):
            out[name] = {'type': 'object' if isinstance(value, dict) else 'array', 'items': len(value), 'pointer': pointer + '/' + _escape(key)}
        else:
            out[name] = value[:600] if isinstance(value, str) else value
    return out


def index(doc):
    """(entities, uninterpreted pointers, truncated). Nothing is guessed or dropped silently."""
    entities, state = [], {'truncated': False}
    phases = set()

    def names(value):
        if isinstance(value, dict):
            for key, item in value.items():
                if e.header_key(key) in ('phasestatus', 'phases', 'fases', 'estadofases') and isinstance(item, dict):
                    phases.update(e.header_key(k) for k in item)
                names(item)
    names(doc)

    def emit(kind, label, pointer, data, phase, extra=None):
        label = str(label).strip()
        if not label:
            return 0
        if len(entities) >= MAX_ENTITIES:
            state['truncated'] = True
            return 1
        fields = {k: v for k, v in e.normalize_research_row({k: v for k, v in data.items() if not isinstance(v, dict)}).items()
                  if v and k != 'extra'} if kind == 'keyword' and extra is None else {}
        text = _fold(' '.join([label] + [str(v) for v in data.values() if _scalar(v)]))[:8000]
        entities.append({'kind': kind, 'label': label[:300], 'ekey': (_domain(label) if kind in ('competitor',) and '.' in label else _fold(label))[:200],
                         'path': re.sub(r'/\d+(?=/|\Z)', '/*', pointer), 'pointer': pointer, 'phase': phase,
                         'data': {**data, **({'_normalized': fields} if fields else {})}, 'text': text})
        return 1

    def item(kind, value, pointer, phase, name=''):
        """One element of a recognized container."""
        if isinstance(value, dict):
            word = _keyword(value)
            real = 'keyword' if word and kind not in OWNS_KEYWORDS else kind
            label = word if real == 'keyword' else (name or _label(value, pointer.rsplit('/', 1)[-1], ('phase', 'fase') if kind == 'phase' else ()))
            keyed = {e.header_key(k): v for k, v in value.items() if _scalar(v)}
            own = str(name or label) if real == 'phase' else keyed.get('phase', keyed.get('fase', phase))
            own = str(own)[:120] if own else None
            return emit(real, label, pointer, _data(value, pointer), own) + children(value, pointer, own)[0]
        if isinstance(value, list):
            if name and kind != 'keyword' and value and all(_scalar(v) for v in value):
                return emit(kind, name, pointer, {'values': ' | '.join(map(str, value))[:600]}, phase, extra=True)
            return sum(item(kind, v, pointer + '/' + str(i), phase) for i, v in enumerate(value))
        if not _scalar(value):
            return emit(kind, name, pointer, {'value': None}, phase, extra=True) if name else 0
        if name:
            return emit(kind, name, pointer, {'status' if kind == 'phase' else 'value': value if not isinstance(value, str) else value[:600]}, name if kind == 'phase' else phase, extra=True)
        return emit(kind, value, pointer, {'value': str(value)[:600]}, phase, extra=True)

    def container(kind, value, pointer, phase):
        if isinstance(value, dict):
            mapping = kind == 'phase' or (value and all(isinstance(v, (dict, list)) for v in value.values()))
            nested = any(_container(k) for k in value) and kind != 'phase'
            if nested and mapping:
                return children(value, pointer, phase)
            if mapping:
                return sum(item(kind, v, pointer + '/' + _escape(k), phase, str(k)) for k, v in value.items()), []
        return item(kind, value, pointer, phase), []

    def children(value, pointer, phase):
        """(entities found, top-most containers where nothing was recognized)."""
        found, unknown = 0, []
        entries = value.items() if isinstance(value, dict) else enumerate(value)
        for key, child in entries:
            here = pointer + '/' + _escape(key)
            if not isinstance(child, (dict, list)):
                if isinstance(value, dict) and _container(key) in ('decision', 'hypothesis', 'observation', 'task') and pointer == '' and _scalar(child):
                    found += item(_container(key), child, here, phase)
                continue
            if not child:
                continue
            inside = str(key) if e.header_key(key) in phases else phase
            kind = _container(key) if isinstance(value, dict) else None
            if kind:
                count, lost = container(kind, child, here, inside)
                if not count:
                    lost = [here]
            elif isinstance(child, dict) and _keyword(child):
                count, lost = item('keyword', child, here, inside), []
            else:
                count, lost = children(child, here, inside)
                if not count:
                    lost = [here]
            found += count
            unknown += lost
        return found, unknown

    if isinstance(doc, dict) and set(doc) == {'sections'}:
        for i, part in enumerate(doc['sections']):
            emit('section', part['title'], '/sections/' + str(i), part, None, extra=True)
        return entities, [], state['truncated']
    if isinstance(doc, dict) and set(doc) == {'rows'} and doc['rows'] and not any(_keyword(r) for r in doc['rows'][:50] if isinstance(r, dict)):
        # A table without a keyword column is still searchable, row by row.
        for i, row in enumerate(doc['rows']):
            if isinstance(row, dict):
                emit('observation', _label(row, 'fila ' + str(i + 1)), '/rows/' + str(i), _data(row, '/rows/' + str(i)), None)
        return entities, [], state['truncated']
    found, unknown = children(doc, '', None)
    return entities, unknown, state['truncated']


# -- identity ------------------------------------------------------------
def _dig(doc, path):
    for key in path:
        doc = doc.get(key) if isinstance(doc, dict) else None
    return doc


def identity(c, doc, entities):
    """Refuse a study of another business; say so when the file does not declare one."""
    own, others = _domain(c['domain']), {}
    for other in e.clients():
        if other['id'] != c['id'] and _domain(other['domain']) != own:
            others[_domain(other['domain'])] = other
    declared = next((x for path in DOMAIN_PATHS if isinstance(x := _dig(doc, path), str) and '.' in x and _domain(x)), None)
    if declared and _domain(declared) != own:
        raise e.Problem('El estudio es de ' + _domain(declared) + ' y el cliente seleccionado es ' + own + '. No se ha guardado nada.')
    for path in (('client_id',), ('client', 'id'), ('business', 'client_id'), ('client',), ('cliente',), ('business', 'name'), ('client', 'name')):
        value = _dig(doc, path)
        if isinstance(value, str):
            match = next((x for x in e.clients() if x['id'] != c['id'] and _fold(value) in (_fold(x['id']), _fold(x['name']))), None)
            if match:
                raise e.Problem('El estudio declara el cliente «' + match['name'] + '», no el seleccionado. No se ha guardado nada.')
            if _fold(value) in (_fold(c['id']), _fold(c['name'])):
                declared = declared or value
    hosts = Counter(h for x in entities if x['kind'] in ('keyword', 'page', 'decision') for v in x['data'].values()
                    if isinstance(v, str) and v.startswith(('http://', 'https://')) and (h := _domain(v)))
    foreign = next((h for h in hosts if h in others and not hosts[own]), None)
    if foreign:
        raise e.Problem('Las páginas del estudio son de ' + others[foreign]['name'] + ' (' + foreign + '), no del cliente seleccionado. No se ha guardado nada.')
    return 'MATCH' if declared or hosts[own] else 'NOT_DECLARED'


# -- import --------------------------------------------------------------
def _iso(value):
    found = re.match(r'(\d{4}-\d\d-\d\d)', str(value or '').strip())
    try:
        return date.fromisoformat(found[1]).isoformat() if found else None
    except ValueError:
        return None


def _study(entities, hidden):
    """Rows the Google Ads comparison can use: the client's own keyword list only."""
    foreign = {'competitor', 'serp', 'ad'}
    rows = []
    for x, restricted in zip(entities, hidden):
        if x['kind'] != 'keyword' or restricted or any(_container(p) in foreign for p in x['pointer'].split('/')[1:-1] if not p.isdigit()):
            continue
        row = {k: v for k, v in x['data'].items() if not isinstance(v, dict)}
        rows.append({'keyword': x['label']} if set(row) == {'value'} else row)
    return rows


def _prepare(db, c, body):
    data, name = body.get('data'), body.get('filename')
    if not isinstance(data, str) or len(data) > 4 * MAX_BYTES // 3 + 8 or not isinstance(name, str) or not name.strip():
        raise e.Problem('Archivo vacío o demasiado grande (máximo ' + str(MAX_BYTES // 1048576) + ' MB).')
    try:
        raw = base64.b64decode(data, validate=True)
    except ValueError:
        raise e.Problem('Archivo no interpretable.') from None
    if not 0 < len(raw) <= MAX_BYTES:
        raise e.Problem('Archivo vacío o demasiado grande (máximo ' + str(MAX_BYTES // 1048576) + ' MB).')
    filename = docs._safe(PureWindowsPath(name).name.strip())[:160]
    try:
        kind, doc, warnings = parse(raw, filename)
        entities, unknown, truncated = index(doc) if doc is not None else ([], [], False)
        credentials, personal = sensitive(doc) if doc is not None else ([], [])
    except RecursionError:
        raise e.Problem('JSON con demasiados niveles anidados.') from None
    if credentials:
        raise e.Problem('El archivo contiene credenciales en ' + ', '.join(credentials[:5]) + '. Quítalas y vuelve a importarlo; no se ha guardado nada.')
    who = identity(c, doc, entities) if doc is not None else 'NOT_DECLARED'
    hidden = _hidden(entities, personal)
    meta = doc if isinstance(doc, dict) else {}
    nested = [x for x in (meta, meta.get('meta'), meta.get('metadata'), meta.get('research_plan')) if isinstance(x, dict)]
    provider = body.get('provider') or next((str(x[k]) for x in nested for k in ('provider', 'proveedor', 'tool', 'herramienta') if isinstance(x.get(k), str)), '')
    provider = provider or next((p for p in PROVIDERS if p in filename.lower().replace('_', ' ').replace('-', ' ')), '')
    obtained = body.get('obtained_at')
    if obtained and not _iso(obtained):
        raise e.Problem('Fecha de los datos inválida: usa AAAA-MM-DD.')
    obtained = _iso(obtained) or next((d for x in nested for k in DATE_KEYS if (d := _iso(x.get(k)))), None)
    if obtained and obtained > datetime.now(timezone.utc).date().isoformat():
        raise e.Problem('La fecha de los datos no puede ser futura.')
    market = next((x[k] for x in nested for k in ('market', 'mercado') if isinstance(x.get(k), (dict, str))), None)
    seen = Counter((x['kind'], x['path'], x['ekey']) for x in entities)
    sources = {x['label'] for x in entities if x['kind'] == 'source'} | {str(v) for x in entities for k, v in x['data'].items() if e.header_key(k) in ('source', 'fuente') and isinstance(v, str)}
    known = {_fold(x['data'].get(k)) for x in entities if x['kind'] == 'source' for k in x['data'] if e.header_key(k) in ('id', 'sourceid') and _scalar(x['data'].get(k))}
    broken = sorted({x['pointer'] for x in entities for k, v in x['data'].items() if e.header_key(k) in ('sourceid', 'idfuente') and _scalar(v) and x['kind'] != 'source' and _fold(v) not in known})
    summary = {'entities': dict(Counter(x['kind'] for x in entities)), 'phases': [{'phase': x['label'][:120], 'status': _phase_status(x['data'])} for x, private in zip(entities, hidden) if x['kind'] == 'phase' and not private][:60],
               'uninterpreted': unknown[:100], 'uninterpreted_count': len(unknown), 'index_truncated': truncated, 'indexed': doc is not None,
               'duplicates': sum(n - 1 for n in seen.values() if n > 1), 'sources': sorted(docs._safe(x)[:120] for x in sources)[:30],
               'restricted_count': len(personal), 'restricted': personal[:50], 'broken_references': broken[:30],
               'market': market if isinstance(market, str) else {str(k)[:40]: str(v)[:80] for k, v in list((market or {}).items())[:12] if _scalar(v)},
               'identity': who, 'warnings': warnings}
    title = body.get('title')
    if title is not None and (not isinstance(title, str) or len(title.strip()) > 120):
        raise e.Problem('Título inválido: máximo 120 caracteres.')
    sha = hashlib.sha256(raw).hexdigest()
    target, duplicate = None, None
    with closing(db()) as d:
        if _exists(d):
            duplicate = d.execute('SELECT v.artifact,v.version,a.title FROM research_versions v JOIN research_artifacts a ON a.id=v.artifact WHERE v.client=? AND v.domain=? AND v.sha256=?', (*_own(c), sha)).fetchone()
            wanted = body.get('artifact_id')
            if wanted is None:
                row = d.execute('SELECT artifact FROM research_versions WHERE client=? AND domain=? AND filename=? ORDER BY imported DESC LIMIT 1', (*_own(c), filename)).fetchone()
                wanted = row[0] if row else 'new'
            if wanted != 'new':
                target = _artifact(d, c, wanted)
    title = docs._safe((title or '').strip())[:120] or (target['title'] if target else re.sub(r'[_-]+', ' ', PurePosixPath(filename).stem).strip()[:120] or 'Investigación')
    key = [c['id'], _domain(c['domain']), sha, target['id'] if target else 'new', target['version'] if target else 0, title, str(provider)[:40].lower(), obtained]
    return {'raw': raw, 'kind': kind, 'doc': doc, 'personal': personal, 'filename': filename, 'sha256': sha, 'entities': entities, 'hidden': hidden, 'summary': summary, 'title': title,
            'provider': str(provider)[:40].lower() or None, 'obtained': obtained, 'target': target, 'duplicate': dict(duplicate) if duplicate else None,
            'fingerprint': hashlib.sha256(json.dumps(key).encode()).hexdigest()}


def _phase_status(data):
    keyed = {e.header_key(k): v for k, v in data.items() if _scalar(v)}
    return next((str(keyed[k])[:120] for k in ('status', 'estado', 'state', 'value') if k in keyed), None)


def _hidden(entities, personal):
    """An entity is local-only when it is, contains or sits inside a sensitive value."""
    exact, above = set(personal), set()
    for pointer in personal:
        while pointer:
            pointer = pointer.rpartition('/')[0]
            above.add(pointer)

    def inside(pointer):
        while pointer:
            if pointer in exact:
                return True
            pointer = pointer.rpartition('/')[0]
        return False
    return [x['pointer'] in above or inside(x['pointer']) for x in entities]


def _artifact(d, c, ident):
    row = d.execute('''SELECT a.*,(SELECT MAX(version) FROM research_versions WHERE artifact=a.id) AS version FROM research_artifacts a
        WHERE a.id=? AND a.client=? AND EXISTS(SELECT 1 FROM research_versions WHERE artifact=a.id AND domain=?)''', (ident, *_own(c))).fetchone() if isinstance(ident, str) and _exists(d) else None
    if not row:
        raise e.Problem('Investigación no encontrada para este cliente.')
    return dict(row)


def _facts(p):
    return {'filename': p['filename'], 'format': p['kind'], 'size': len(p['raw']), 'sha256': p['sha256'], 'title': p['title'], 'provider': p['provider'], 'obtained_at': p['obtained'], **p['summary']}


def preview(db, c, body):
    """Coverage and changes before saving. Writes nothing."""
    p = _prepare(db, c, body)
    changes = None
    if p['target'] and not p['duplicate']:
        with closing(db()) as d:
            old = [dict(r) for r in d.execute('SELECT kind,path,ekey,label,data,pointer FROM research_entities WHERE version=(SELECT id FROM research_versions WHERE artifact=? AND version=?)', (p['target']['id'], p['target']['version']))]
        for row in old:
            row['data'] = json.loads(row['data'])
        before, now = ({(x['kind'], x['path'], x['ekey']) for x in side} for side in (old, p['entities']))
        conflicts = _conflicts([{**x, 'version': p['target']['version'], 'obtained': None} for x in old] + [{**x, 'version': p['target']['version'] + 1, 'obtained': None} for x in p['entities']], across=True)
        changes = {'added': len(now - before), 'missing': len(before - now), 'conflict_count': len(conflicts), 'conflicts': conflicts[:20]}
    return {**_facts(p), 'fingerprint': p['fingerprint'], 'duplicate_of': p['duplicate'], 'study_rows': len(_study(p['entities'], p['hidden'])),
            'target': {k: p['target'][k] for k in ('id', 'title', 'version')} if p['target'] else None, 'changes': changes,
            'note': 'Vista previa: no se ha guardado nada ni se ha enviado a la IA.'}


def commit(db, c, body):
    """Save what was previewed. The fingerprint covers client, file and destination."""
    if body.get('reviewed') is not True:
        raise e.Problem('Confirma que has revisado el cliente y el contenido del archivo.')
    if type(body.get('shared', False)) is not bool:
        raise e.Problem('Permiso de lectura inválido.')
    p = _prepare(db, c, body)
    if not p['duplicate'] and body.get('fingerprint') != p['fingerprint']:
        raise e.Problem('El archivo o su destino han cambiado desde la vista previa; revísalo de nuevo.')
    return store(db, c, p, shared=body.get('shared', False))


def admit(db, c, filename, raw, *, reviewed, column_map=None):
    """Every keyword import passes here before the study changes.

    Same checks as the library: credentials, personal data and client identity.
    Returns the prepared file, its usable rows and how many were withheld.
    """
    name = filename if isinstance(filename, str) and filename.strip() else 'estudio.csv'
    if PurePosixPath(name).suffix.lower() not in ('.json', '.csv', '.tsv'):
        name += '.csv'
    p = _prepare(db, c, {'filename': name, 'data': base64.b64encode(raw).decode()})
    rows, withheld = keyword_rows(c, p, column_map)
    if p['summary']['identity'] == 'NOT_DECLARED' and reviewed is not True:
        raise e.Problem('El archivo no declara a qué negocio pertenece. Confirma que es de ' + c['name'] + ' antes de importarlo.')
    return p, rows, withheld


def keyword_rows(c, p, column_map=None):
    """(normalized rows, withheld count) for the table compared with Google Ads."""
    records = _study(p['entities'], p['hidden'])
    withheld = len(_study(p['entities'], [False] * len(p['hidden']))) - len(records)
    if column_map is not None or not records:
        doc = p['doc']
        at = '' if isinstance(doc, list) else next(('/' + k for k in ('keywords', 'rows', 'data') if isinstance(doc, dict) and k in doc), None)
        found = doc if at == '' else doc[at[1:]] if at else None
        if not isinstance(found, list):
            raise e.Problem('El archivo no contiene una lista propia de palabras clave.')
        keep = [not hidden for hidden in _hidden([{'pointer': at + '/' + str(i)} for i in range(len(found))], p['personal'])]
        records, withheld = [r for r, ok in zip(found, keep) if ok], keep.count(False)
    if not records:
        raise e.Problem('Ninguna fila se puede usar: ' + ('todas contienen datos personales o búsquedas reales.' if withheld else 'estudio sin filas interpretables.'))
    rows = e.parse_research(c, json.dumps(records, ensure_ascii=False), column_map)
    for r in rows:
        r['source'] = r['source'] or p['filename'][:100]
    return rows, withheld


def activate(db, c, artifact, version, *, append=False, root=None):
    """Make one archived version the study compared with Google Ads."""
    if type(version) is not int or type(append) is not bool:
        raise e.Problem('Indica la versión que quieres usar.')
    filename, raw = original(db, c, artifact, version)
    with closing(db()) as d:
        v = _version(d, c, artifact, version, ai=False)
    # Checked again: rules or the client's profile may have changed since the import.
    p = _prepare(db, c, {'filename': filename, 'data': base64.b64encode(raw).decode()})
    rows, withheld = keyword_rows(c, p)
    rows, sources = active_study.merge(c, rows, source(v), append=append, root=root)
    return {**active_study.save(c, rows, sources, root), 'withheld_rows': withheld}


def source(v):
    return {'artifact_id': v['artifact'], 'version': v['version'], 'sha256': v['sha256'], 'title': v['title'], 'obtained_at': v['obtained']}


def dataset(db, c, root=None):
    """Active table with each version checked against the archive."""
    out = active_study.read(c, root)
    with closing(db()) as d:
        versions = {(v['artifact'], v['version']): v for v in _versions(d, c, ai=False)}
    latest = {}
    for artifact, number in versions:
        latest[artifact] = max(number, latest.get(artifact, 0))
    for s in out['sources']:
        if s['artifact_id']:
            v = versions.get((s['artifact_id'], s['version']))
            s['archived'] = bool(v and v['sha256'] == s['sha256'])
            s['newer_version'] = latest[s['artifact_id']] if latest.get(s['artifact_id'], 0) > s['version'] else None
    if any(s['artifact_id'] and not s['archived'] for s in out['sources']):
        out.update(state='UNLINKED', note='La versión que originó el estudio no está en la biblioteca. Vuelve a activarla.')
    return out


def store(db, c, p, *, shared):
    stamp = datetime.now(timezone.utc).isoformat()
    with closing(db()) as d:
        d.executescript(SCHEMA)
        with d:
            d.execute('BEGIN IMMEDIATE')
            existing = d.execute('SELECT v.artifact,v.version,a.title FROM research_versions v JOIN research_artifacts a ON a.id=v.artifact WHERE v.client=? AND v.domain=? AND v.sha256=?', (*_own(c), p['sha256'])).fetchone()
            if existing:  # Same bytes, same observation: sharing never changes silently.
                return {'artifact_id': existing[0], 'version': existing[1], 'title': existing[2], 'created': False, 'sha256': p['sha256']}
            blob = zlib.compress(p['raw'], 6)
            used, count = d.execute('SELECT COALESCE(SUM(length(original)),0),COUNT(*) FROM research_versions WHERE client=?', (c['id'],)).fetchone()
            if used + len(blob) > MAX_CLIENT_BYTES or count >= MAX_VERSIONS:
                raise e.Problem('Archivo de investigación lleno para este cliente (' + str(count) + ' versiones). No se ha guardado nada.')
            artifact, version = (p['target']['id'], p['target']['version'] + 1) if p['target'] else (uuid.uuid4().hex, 1)
            if not p['target']:
                d.execute('INSERT INTO research_artifacts VALUES(?,?,?,?,?)', (artifact, c['id'], p['title'], p['provider'], stamp))
            elif d.execute('SELECT MAX(version) FROM research_versions WHERE artifact=?', (artifact,)).fetchone()[0] != p['target']['version']:
                raise e.Problem('Hay una versión más reciente; revisa la vista previa de nuevo.')
            ident = uuid.uuid4().hex
            d.execute('INSERT INTO research_versions VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)', (
                ident, artifact, *_own(c), version, version - 1 or None, p['sha256'], p['filename'], p['kind'], len(p['raw']), blob, stamp,
                p['obtained'], json.dumps(p['summary'], ensure_ascii=False), int(shared)))
            d.executemany('INSERT INTO research_entities VALUES(?,?,?,?,?,?,?,?,?,?,?,?)', (
                (ident, c['id'], i, x['kind'], x['ekey'], x['label'], x['path'], x['pointer'], x['phase'], int(hidden), json.dumps(x['data'], ensure_ascii=False), x['text'])
                for i, (x, hidden) in enumerate(zip(p['entities'], p['hidden']))))
    return {'artifact_id': artifact, 'version': version, 'title': p['target']['title'] if p['target'] else p['title'], 'created': True, 'sha256': p['sha256']}


# -- reading -------------------------------------------------------------
def _versions(d, c, *, ai, artifact=None):
    if not _exists(d):
        return []
    rows = d.execute('''SELECT v.id,v.artifact,v.version,v.supersedes,v.sha256,v.filename,v.kind,v.size,v.imported,v.obtained,v.summary,v.shared,a.title,a.provider
        FROM research_versions v JOIN research_artifacts a ON a.id=v.artifact WHERE v.client=? AND v.domain=?''' + (' AND v.shared=1' if ai else '')
        + (' AND v.artifact=?' if artifact else '') + ' ORDER BY v.imported DESC,v.version DESC', (*_own(c), *([artifact] if artifact else []))).fetchall()
    return [{**dict(r), 'summary': json.loads(r['summary'])} for r in rows]


def _age(obtained):
    return (datetime.now(timezone.utc).date() - date.fromisoformat(obtained)).days if obtained else None


def _card(v):
    s = v['summary']
    return {'version': v['version'], 'supersedes': v['supersedes'], 'filename': v['filename'], 'format': v['kind'], 'size': v['size'], 'sha256': v['sha256'],
            'imported_at': v['imported'], 'obtained_at': v['obtained'], 'age_days': _age(v['obtained']), 'shared': bool(v['shared']), 'market': s['market'],
            'coverage': {'state': 'not_indexed' if not s['indexed'] else 'truncated' if s['index_truncated'] else 'partial' if s['uninterpreted_count'] else 'complete',
                         'entities': s['entities'], 'uninterpreted_count': s['uninterpreted_count'], 'uninterpreted': s['uninterpreted'][:25], 'restricted_count': s['restricted_count']},
            'phases': s['phases'], 'sources': s['sources'], 'warnings': s['warnings'], 'identity': s['identity']}


def list_artifacts(db, c, *, ai=False):
    with closing(db()) as d:
        rows = _versions(d, c, ai=ai)
    out = {}
    for v in rows:
        entry = out.setdefault(v['artifact'], {'artifact_id': v['artifact'], 'title': v['title'], 'provider': v['provider'], 'versions': []})
        entry['versions'].append(_card(v))
    return list(out.values())


NOTE = 'Investigación importada: estimaciones y observaciones de su fecha, no datos en vivo ni autorización. Una propuesta del estudio no es un cambio aprobado.'


def reference(c, v, pointer):
    """Stable citation: the same file, version and place, whatever model reads it."""
    return {'evidence_id': 'research:' + v['artifact'] + ':v' + str(v['version']) + '#' + pointer, 'client_id': c['id'], 'source': v['provider'] or 'user_upload',
            'source_kind': 'imported_research', 'artifact_id': v['artifact'], 'title': v['title'], 'version': v['version'], 'source_pointer': pointer,
            'sha256': v['sha256'], 'obtained_at': v['obtained'], 'imported_at': v['imported'], 'freshness': 'saved_not_live'}


def _fields(x):
    data = x['data'].get('_normalized') or {k: v for k, v in x['data'].items() if not isinstance(v, dict)}
    return {k: v for k, v in data.items() if v not in (None, '')}


def _same(a, b):
    if a == b:
        return True
    try:
        return float(str(a).replace(',', '.')) == float(str(b).replace(',', '.'))
    except ValueError:
        return _fold(a) == _fold(b)


def _conflicts(rows, *, across=False):
    """Fields with more than one recorded value for the same entity and place."""
    groups = {}
    for x in rows:
        if x['kind'] != 'section':
            groups.setdefault((x['kind'], x['path'], x['ekey']), []).append(x)
    out = []
    for (kind, _, ekey), items in groups.items():
        if len(items) < 2 or (across and len({x['version'] for x in items}) < 2):
            continue
        for field in dict.fromkeys(k for x in items for k in _fields(x)):
            if e.header_key(field) in CONTEXT_KEYS or e.header_key(field) in ('source', 'fuente', 'id'):
                continue
            seen = [(x, _fields(x)[field]) for x in items if field in _fields(x)]
            if len(seen) < 2 or all(_same(seen[0][1], value) for _, value in seen[1:]):
                continue
            contexts = [{'obtained_at': x['obtained'], **{k: v for k, v in x['data'].items() if e.header_key(k) in CONTEXT_KEYS and _scalar(v)}} for x, _ in seen]
            out.append({'kind': kind, 'label': items[0]['label'], 'ekey': ekey, 'field': field,
                        'context_differs': sorted({k for ctx in contexts for k in ctx if any(o.get(k) != ctx[k] for o in contexts)}),
                        'observations': [{'version': x['version'], 'value': value, 'source_pointer': x['pointer'], 'context': {k: v for k, v in ctx.items() if v}} for (x, value), ctx in zip(seen, contexts)][:8]})
    return out


def conflicts(db, c, artifact, *, ai=False, limit=None):
    with closing(db()) as d:
        versions = {v['id']: v for v in _versions(d, c, ai=ai, artifact=artifact)}
        if not versions:
            raise e.Problem('Investigación no encontrada para este cliente.')
        marks = ','.join('?' * len(versions))
        where = ' WHERE version IN (' + marks + ')' + (' AND restricted=0' if ai else '')
        rows = [dict(r) for r in d.execute('SELECT version,kind,ekey,label,path,pointer,data FROM research_entities' + where + ''' AND (kind,path,ekey) IN
            (SELECT kind,path,ekey FROM research_entities''' + where + ' GROUP BY kind,path,ekey HAVING COUNT(*)>1) ORDER BY seq', (*versions, *versions))]
        decided = [dict(r) for r in d.execute('SELECT kind,ekey,field,chosen_version,decision,created FROM research_resolutions WHERE client=? AND artifact=? ORDER BY created', (c['id'], artifact))]
    for row in rows:
        v = versions[row['version']]
        row.update(version=v['version'], obtained=v['obtained'], data=json.loads(row['data']))
    latest = {(r['kind'], r['ekey'], r['field']): r for r in decided}
    found = _conflicts(sorted(rows, key=lambda x: -x['version']))
    for item in found:
        choice = latest.get((item['kind'], item['ekey'], item['field']))
        item['resolution'] = {k: choice[k] for k in ('chosen_version', 'decision', 'created')} if choice else None
    found.sort(key=lambda x: (x['resolution'] is not None, bool(x['context_differs']), x['kind'], x['label'], x['field']))
    return {'total': len(found), 'unresolved': sum(x['resolution'] is None for x in found), 'items': found[:limit] if limit else found}


def resolve(db, c, body):
    """Record the operator's reading of a contradiction. No observation is altered."""
    text, chosen = body.get('decision'), body.get('chosen_version')
    if not isinstance(text, str) or not 3 <= len(text.strip()) <= 1000 or not (chosen is None or type(chosen) is int):
        raise e.Problem('Explica la decisión en hasta 1.000 caracteres.')
    artifact = body.get('artifact_id')
    item = next((x for x in conflicts(db, c, artifact)['items'] if all(x[k] == body.get(k) for k in ('kind', 'ekey', 'field'))), None) if isinstance(artifact, str) else None
    if not item or (chosen is not None and chosen not in {x['version'] for x in item['observations']}):
        raise e.Problem('Contradicción no encontrada en esta investigación.')
    with closing(db()) as d, d:
        d.execute('INSERT INTO research_resolutions VALUES(?,?,?,?,?,?,?,?,?)', (uuid.uuid4().hex, c['id'], artifact, item['kind'], item['ekey'], item['field'], chosen, docs._safe(text.strip()), datetime.now(timezone.utc).isoformat()))
    return conflicts(db, c, artifact, limit=100)


def share(db, c, artifact, version, shared, reviewed):
    """Allow one version for the AI after review, or withdraw every version at once."""
    if type(shared) is not bool or (shared and (reviewed is not True or type(version) is not int)):
        raise e.Problem('Confirma la revisión del contenido antes de permitir lectura IA.')
    with closing(db()) as d, d:
        _artifact(d, c, artifact)
        changed = d.execute('UPDATE research_versions SET shared=? WHERE artifact=? AND client=? AND domain=?' + (' AND version=?' if shared else ''),
                            (int(shared), artifact, *_own(c), *([version] if shared else []))).rowcount
        if not changed:
            raise e.Problem('Versión no encontrada para este cliente.')
    return {'artifact_id': artifact, 'shared': shared}


def _owner(d, row, ai):
    """Whose observation this is: a rival's keyword is not one of the client's."""
    parts = row['pointer'].split('/')
    above = ['/'.join(parts[:n]) for n in range(2, len(parts))]
    if not above:
        return {}
    found = d.execute("SELECT kind,label FROM research_entities WHERE version=? AND kind IN ('competitor','serp','ad') AND pointer IN (" + ','.join('?' * len(above)) + ')'
                      + (' AND restricted=0' if ai else '') + ' ORDER BY length(pointer) DESC LIMIT 1', (row['version'], *above)).fetchone()
    return {'observed_in': {'kind': found['kind'], 'label': found['label']}} if found else {}


def search(db, c, args, *, ai=False):
    """Entities by text, kind, phase, provider, date or study. Latest version unless `versions` is all."""
    words = _fold(args.get('query', '')).split()
    with closing(db()) as d:
        rows = _versions(d, c, ai=ai, artifact=args.get('artifact_id'))
        every = {v['id']: v for v in rows}
        newest = {}
        for v in rows:
            if v['artifact'] not in newest or v['version'] > newest[v['artifact']]['version']:
                newest[v['artifact']] = v
        chosen = rows if args.get('versions') == 'all' else list(newest.values())
        chosen = {v['id']: v for v in chosen if (not args.get('provider') or _fold(args['provider']) == _fold(v['provider'] or ''))
                  and (not args.get('start') or (v['obtained'] or '') >= args['start']) and (not args.get('end') or (v['obtained'] and v['obtained'] <= args['end']))}
        if not chosen:
            return {'items': [], 'total': 0, 'offset': 0, 'next_cursor': None, 'available': bool(rows), 'note': NOTE if rows else 'No hay investigaciones archivadas' + (' habilitadas para la IA.' if ai else '.')}
        sql, values = ' FROM research_entities WHERE version IN (' + ','.join('?' * len(chosen)) + ')', list(chosen)
        if ai:
            sql += ' AND restricted=0'
        if args.get('kind'):
            sql += ' AND kind=?'
            values.append(args['kind'])
        for word in words:
            sql += " AND text LIKE ? ESCAPE '\\'"
            values.append('%' + word.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%')
        phase = _fold(args.get('phase', ''))
        # Phase names come from the file with any casing or accents.
        matches = [r for r in d.execute('SELECT version,seq,phase,ekey' + sql, values) if not phase or _fold(r['phase'] or '').replace('_', ' ') == phase.replace('_', ' ')]
        exact = ' '.join(words)
        order = {v: i for i, v in enumerate(chosen)}
        matches.sort(key=lambda r: (r['ekey'] != exact if exact else False, order[r['version']], r['seq']))
        offset, limit = args.get('cursor', args.get('offset', 0)), args.get('limit', 10)
        items, used = [], 0
        for m in matches[offset:offset + limit]:
            r = d.execute('SELECT * FROM research_entities WHERE version=? AND seq=?', (m['version'], m['seq'])).fetchone()
            v, data = chosen[r['version']], json.loads(r['data'])
            twins = [dict(x) for x in d.execute('SELECT version,kind,ekey,label,path,pointer,data FROM research_entities WHERE client=? AND kind=? AND ekey=? AND path=? AND NOT (version=? AND seq=?)'
                                                + (' AND restricted=0' if ai else '') + ' LIMIT 12', (c['id'], r['kind'], r['ekey'], r['path'], r['version'], r['seq'])) if x['version'] in every and every[x['version']]['artifact'] == v['artifact']]
            for t in twins:
                t.update(obtained=every[t['version']]['obtained'], version=every[t['version']]['version'], data=json.loads(t['data']))
            differs = _conflicts([{**dict(r), 'version': v['version'], 'obtained': v['obtained'], 'data': data}, *twins])
            found = {'kind': r['kind'], 'label': r['label'], 'phase': r['phase'], 'data': {k: (x[:300] if isinstance(x, str) else x) for k, x in data.items() if k != '_normalized'},
                          'reference': reference(c, v, r['pointer']), **_owner(d, r, ai), **({'other_observations': [{k: x[k] for k in ('field', 'context_differs', 'observations')} for x in differs[:6]]} if differs else {})}
            # A page for the model ends early rather than being cut mid-JSON.
            used += len(json.dumps(found, ensure_ascii=False))
            if ai and items and used > VIEW_CHARS + 2000:
                break
            items.append(found)
    end = offset + len(items)
    return {'items': items, 'total': len(matches), 'offset': offset, 'next_cursor': end if end < len(matches) else None, 'available': True,
            'versions_searched': [{'title': v['title'], 'version': v['version'], 'obtained_at': v['obtained'], 'age_days': _age(v['obtained'])} for v in chosen.values()], 'note': NOTE}


@lru_cache(maxsize=2)
def _document(ident, blob, filename):
    kind, doc, _ = parse(zlib.decompress(blob), filename)
    return doc, frozenset(sensitive(doc)[1]) if doc is not None else frozenset()


def _version(d, c, artifact, version, *, ai):
    rows = _versions(d, c, ai=ai, artifact=artifact) if isinstance(artifact, str) else []
    found = next((v for v in rows if version is None or v['version'] == version), None) if rows else None
    if version is None and rows:
        found = max(rows, key=lambda v: v['version'])
    if not found:
        raise e.Problem('Versión no encontrada para este cliente' + (' o sin permiso de lectura IA.' if ai else '.'))
    return found


def original(db, c, artifact, version):
    """The exact bytes that were imported, checked against their hash."""
    with closing(db()) as d:
        v = _version(d, c, artifact, version, ai=False)
        raw = zlib.decompress(d.execute('SELECT original FROM research_versions WHERE id=?', (v['id'],)).fetchone()[0])
    if hashlib.sha256(raw).hexdigest() != v['sha256']:
        raise e.Problem('El original no coincide con su huella; restaura una copia de seguridad.')
    return v['filename'], raw


def section(db, c, artifact, version=None, pointer='', offset=0, *, ai=False):
    """One place of the original by JSON Pointer, paged; large parts come as an outline."""
    if not isinstance(pointer, str) or len(pointer) > 500 or (pointer and not pointer.startswith('/')) or type(offset) is not int or offset < 0:
        raise e.Problem('Referencia inválida: usa el source_pointer recibido.')
    with closing(db()) as d:
        v = _version(d, c, artifact, version, ai=ai)
        blob = d.execute('SELECT original FROM research_versions WHERE id=?', (v['id'],)).fetchone()[0]
    value, hidden = _document(v['id'], blob, v['filename'])
    if value is None:
        raise e.Problem('Este archivo se conserva sin índice de texto; descarga el original.')
    here = ''
    for part in pointer.split('/')[1:]:
        key = _step(part)
        # RFC 6901 gives every place one spelling; permissions compare that spelling.
        if key is None or (isinstance(value, list) and not _INDEX.fullmatch(key)):
            raise e.Problem('Referencia no canónica: usa el source_pointer recibido.')
        here += '/' + _escape(key)
        try:
            value = value[int(key)] if isinstance(value, list) else value[key]
        except (KeyError, IndexError, TypeError):
            raise e.Problem('Ese apartado no existe en la versión ' + str(v['version']) + '.') from None
        if ai and here in hidden:
            raise e.Problem('Apartado reservado para lectura local: puede contener datos personales o búsquedas reales.')

    pointer = here
    omitted = 0

    def visible(x, at):
        nonlocal omitted
        if not ai:
            return x
        if isinstance(x, dict):
            keep = {k: v for k, v in x.items() if at + '/' + _escape(k) not in hidden}
            omitted += len(x) - len(keep)
            return {k: visible(v, at + '/' + _escape(k)) for k, v in keep.items()}
        if isinstance(x, list):
            keep = [(i, v) for i, v in enumerate(x) if at + '/' + str(i) not in hidden]
            omitted += len(x) - len(keep)
            return [visible(v, at + '/' + str(i)) for i, v in keep]
        return x

    def size(x):
        return len(json.dumps(x, ensure_ascii=False))

    def brief(x, at):
        return x if size(x) <= 400 or not isinstance(x, (dict, list)) else {'type': 'object' if isinstance(x, dict) else 'array', 'items': len(x), 'pointer': at}
    out = {'reference': reference(c, v, pointer), 'offset': offset, 'next_cursor': None, 'note': NOTE}
    if isinstance(value, str):
        out.update(value=value[offset:offset + VIEW_CHARS], next_cursor=offset + VIEW_CHARS if offset + VIEW_CHARS < len(value) else None)
    elif not isinstance(value, (dict, list)):
        out['value'] = value
    else:
        total = len(value)
        pairs = list(value.items() if isinstance(value, dict) else enumerate(value))[offset:]
        shown, used, small = [], 0, offset == 0 and size(value) <= VIEW_CHARS
        for key, child in pairs:
            at = pointer + '/' + _escape(key)
            if ai and at in hidden:
                omitted += 1
                shown.append(None)
                continue
            child = visible(child, at)
            child = child if small else brief(child, at) if isinstance(value, dict) or size(child) > VIEW_CHARS // 2 else child
            if isinstance(child, str) and len(child) > VIEW_CHARS // 2:
                child = child[:VIEW_CHARS // 2] + '… [continúa en ' + at + ']'
            cost = size(child) + len(str(key)) + 4
            if shown and used + cost > VIEW_CHARS:
                break
            shown.append((key, child))
            used += cost
        end = offset + len(shown)
        kept = [x for x in shown if x]
        out.update(total=total, value=dict(kept) if isinstance(value, dict) else [x[1] for x in kept], next_cursor=end if end < total else None)
    if omitted:
        out['restricted_omitted'] = omitted
    return out


def brief(db, c):
    """What the engine tells the model exists: shared studies, phases and gaps only."""
    out = []
    for a in list_artifacts(db, c, ai=True)[:10]:
        v = a['versions'][0]
        found = conflicts(db, c, a['artifact_id'], ai=True)
        out.append({'artifact_id': a['artifact_id'], 'title': a['title'], 'provider': a['provider'], 'version': v['version'], 'versions': len(a['versions']),
                    'obtained_at': v['obtained_at'], 'age_days': v['age_days'], 'coverage': v['coverage']['state'], 'entities': v['coverage']['entities'],
                    'phases': v['phases'][:20], 'conflicts_unresolved': found['unresolved']})
    return out
