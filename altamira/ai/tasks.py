"""Explicit state of what the operator asked for, kept apart from the conversation.

A turn can end because of a truncated answer, a provider failure or a restart; the
task keeps the request, its evidence and every accepted piece until it is delivered,
saved, replaced or discarded. A task never authorizes an action in Google Ads.
"""
import json
import uuid
from contextlib import closing
from datetime import datetime, timedelta, timezone

from altamira.ai import turn_store
from altamira.core import engine as e

NEXT = {
    'READING': ('COMPOSING', 'NEEDS_DECISION', 'DELIVERED', 'SAVED', 'INTERRUPTED', 'SUPERSEDED'),
    'COMPOSING': ('PREVIEW', 'SAVING', 'NEEDS_DATA', 'INTERRUPTED', 'SUPERSEDED'),
    'INTERRUPTED': ('READING', 'COMPOSING', 'SAVING', 'DISCARDED', 'SUPERSEDED'),
    'PREVIEW': ('COMPOSING', 'SAVING', 'DISCARDED', 'SUPERSEDED'),
    'NEEDS_DATA': ('COMPOSING', 'SAVING', 'DISCARDED', 'SUPERSEDED'),
    'SAVING': ('SAVED', 'PREVIEW', 'NEEDS_DECISION', 'NEEDS_DATA'),
    'NEEDS_DECISION': ('SAVING', 'COMPOSING', 'DISCARDED', 'SUPERSEDED'),
    'SAVED': (), 'DELIVERED': (), 'DISCARDED': (), 'SUPERSEDED': ()}
RUNNING = ('READING', 'COMPOSING')
OPEN = tuple(k for k, v in NEXT.items() if v)
DAYS = 14
LABELS = {'READING': 'Reuniendo datos', 'COMPOSING': 'Generando', 'SAVING': 'Guardando', 'PREVIEW': 'Vista previa sin guardar', 'NEEDS_DATA': 'Faltan datos para guardar',
          'INTERRUPTED': 'Sin terminar', 'NEEDS_DECISION': 'Hay un borrador parecido'}
# Each button sends the same words the operator could type; there is no second path.
DROP = ('Descartar', 'Descarta la tarea pendiente')
REPLIES = {'PREVIEW': (('Guardar borrador', 'Guárdala'), DROP), 'NEEDS_DATA': (('Volver a comprobar', 'Guárdala'), DROP), 'INTERRUPTED': (('Continuar', 'Continúa'), DROP),
           'NEEDS_DECISION': (('Actualizar el existente', 'Actualiza el existente'), ('Guardar aparte', 'Guárdalo como nuevo'), DROP)}


def _now():
    return datetime.now(timezone.utc)


def _open(db):
    d = db()
    d.executescript('''CREATE TABLE IF NOT EXISTS work_tasks(id TEXT PRIMARY KEY, client TEXT NOT NULL, customer TEXT NOT NULL, kind TEXT NOT NULL, mode TEXT NOT NULL, request TEXT NOT NULL,
        state TEXT NOT NULL, payload TEXT NOT NULL, record TEXT, created TEXT NOT NULL, updated TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS work_task_events(id INTEGER PRIMARY KEY, task TEXT NOT NULL REFERENCES work_tasks(id), state TEXT NOT NULL, detail TEXT, created TEXT NOT NULL);''')
    return d


def _row(r):
    return {**dict(r), 'payload': json.loads(r['payload'])} if r else None


def create(db, c, kind, mode, request, payload=None):
    ident, stamp = uuid.uuid4().hex, _now().isoformat()
    with closing(_open(db)) as d, d:
        # One pending deliverable per kind: a new request replaces the unfinished one.
        for r in d.execute('SELECT id FROM work_tasks WHERE client=? AND customer=? AND kind=? AND state IN (' + ','.join('?' * len(OPEN)) + ')', (c['id'], turn_store.customer(c), kind, *OPEN)).fetchall():
            d.execute("UPDATE work_tasks SET state='SUPERSEDED',updated=? WHERE id=?", (stamp, r['id']))
            d.execute("INSERT INTO work_task_events(task,state,detail,created) VALUES(?,'SUPERSEDED',?,?)", (r['id'], ident, stamp))
        d.execute('INSERT INTO work_tasks VALUES(?,?,?,?,?,?,?,?,NULL,?,?)', (ident, c['id'], turn_store.customer(c), kind, mode, request[:22000], 'READING', json.dumps(payload or {}, ensure_ascii=False), stamp, stamp))
        d.execute("INSERT INTO work_task_events(task,state,created) VALUES(?,'READING',?)", (ident, stamp))
    return get(db, c, ident)


def get(db, c, ident):
    with closing(_open(db)) as d:
        found = _row(d.execute('SELECT * FROM work_tasks WHERE id=? AND client=? AND customer=?', (ident, c['id'], turn_store.customer(c))).fetchone())
        if not found:
            raise e.Problem('Tarea no encontrada para esta cuenta.')
        found['events'] = [dict(r) for r in d.execute('SELECT state,detail,created FROM work_task_events WHERE task=? ORDER BY id', (ident,))]
    return found


def latest(db, c, kind=None, states=OPEN):
    with closing(_open(db)) as d:
        return _row(d.execute('SELECT * FROM work_tasks WHERE client=? AND customer=? AND updated>? AND state IN (' + ','.join('?' * len(states)) + ')' + (' AND kind=?' if kind else '') + ' ORDER BY updated DESC,rowid DESC LIMIT 1',
                              (c['id'], turn_store.customer(c), (_now() - timedelta(days=DAYS)).isoformat(), *states, *([kind] if kind else []))).fetchone())


def move(db, task, state, *, payload=None, record=None, detail=None, mode=None):
    """Atomic transition from the state the caller saw. A lost race raises instead of repeating work."""
    if state not in NEXT[task['state']]:
        raise e.Problem('La tarea está en ' + task['state'] + ' y no puede pasar a ' + state + '.')
    stamp = _now().isoformat()
    with closing(_open(db)) as d, d:
        done = d.execute('UPDATE work_tasks SET state=?,payload=?,record=COALESCE(?,record),mode=COALESCE(?,mode),updated=? WHERE id=? AND state=?',
                         (state, json.dumps(payload if payload is not None else task['payload'], ensure_ascii=False), record, mode, stamp, task['id'], task['state'])).rowcount
        if done != 1:
            raise e.Problem('La tarea ha cambiado mientras tanto. Actualiza antes de continuar.')
        d.execute('INSERT INTO work_task_events(task,state,detail,created) VALUES(?,?,?,?)', (task['id'], state, (detail or '')[:300] or None, stamp))
    task.update(state=state, record=record or task.get('record'), mode=mode or task['mode'], **({'payload': payload} if payload is not None else {}))
    return task


def keep(db, task, payload):
    """Progress inside a running state."""
    task['payload'] = payload
    with closing(_open(db)) as d, d:
        d.execute('UPDATE work_tasks SET payload=?,updated=? WHERE id=? AND state=?', (json.dumps(payload, ensure_ascii=False), _now().isoformat(), task['id'], task['state']))


def recover(db):
    """After a restart nothing is repeated: running tasks wait for the operator."""
    stamp = _now().isoformat()
    with closing(_open(db)) as d, d:
        for states, target in ((RUNNING, 'INTERRUPTED'), (('SAVING',), 'PREVIEW')):
            for r in d.execute('SELECT id FROM work_tasks WHERE state IN (' + ','.join('?' * len(states)) + ')', states).fetchall():
                d.execute('UPDATE work_tasks SET state=?,updated=? WHERE id=?', (target, stamp, r['id']))
                d.execute("INSERT INTO work_task_events(task,state,detail,created) VALUES(?,?,'Servidor reiniciado',?)", (r['id'], target, stamp))


def public(task):
    if not task:
        return None
    name = (task['payload'].get('work') or {}).get('outline') or task['payload'].get('plan') or {}
    return {'id': task['id'], 'kind': task['kind'], 'state': task['state'], 'label': LABELS[task['state']], 'title': name.get('name') or name.get('title') or task['request'][:140],
            'updated': task['updated'], 'replies': [{'label': a, 'message': b} for a, b in REPLIES.get(task['state'], ())]}
