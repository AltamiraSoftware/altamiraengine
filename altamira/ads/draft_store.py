"""The only way to add a local proposal. No caller can skip the duplicate check.

The comparison and the insertion share one write transaction, so a repeated request, two
tabs or a restart after saving find the first record instead of adding another.
"""
import json
import uuid
from contextlib import closing
from datetime import datetime, timezone

from altamira.ads import draft_match
from altamira.ai import turn_store
from altamira.core import engine as e

TABLES = {'plans': 'plans', 'work': 'work_items'}


class Equivalent(e.Problem):
    """An equivalent proposal is pending; the operator has to choose."""

    def __init__(self, row, plan):
        name = row['payload'].get('name') or row['payload'].get('title') or 'Propuesta'
        self.row, self.differences = row, draft_match.differences(plan, row['payload'])
        super().__init__('Ya hay una propuesta equivalente pendiente: «' + str(name) + '» (' + row['id'] + '). No se ha creado otra. Revisa la existente o confirma que quieres guardarla aparte.')


def _pending(d, c, kind):
    customer = turn_store.customer(c)
    sql = 'SELECT id,payload,status,created FROM ' + TABLES[kind] + " WHERE client=? AND status IN ('DRAFT','VALIDATED')" + (" AND kind='optimization'" if kind == 'work' else '') + ' ORDER BY created DESC,rowid DESC'
    out = []
    for r in d.execute(sql, (c['id'],)):
        payload = json.loads(r['payload'])
        # Records without an account are kept, but nobody can tell which account they belong to.
        if payload.get('_context_customer') == customer:
            out.append({'id': r['id'], 'payload': payload, 'status': r['status'], 'created': r['created']})
    return out


def pending(db, c, kind):
    with closing(db()) as d:
        return _pending(d, c, kind)


def add(db, c, kind, payload, *, separate=False, ask_variant=False):
    """(id, outcome). Outcome: NEW, SAME (already existed) or VARIANT (kept apart on purpose).

    `separate` is the operator's explicit choice to keep both; it never duplicates an
    identical draft. `ask_variant` also stops at a variant, when they asked to see it first.
    """
    payload = {**payload, '_context_customer': turn_store.customer(c)}
    with closing(db()) as d, d:
        d.execute('BEGIN IMMEDIATE')
        verdict, row = draft_match.find(payload, _pending(d, c, kind))
        if verdict == 'SAME':
            return row['id'], 'SAME'
        if not separate and (verdict == 'EQUIVALENT' or (verdict == 'VARIANT' and ask_variant)):
            raise Equivalent(row, payload)
        ident = uuid.uuid4().hex
        if verdict == 'VARIANT':
            payload['variant_of'] = row['id']
        values = (ident, c['id'], json.dumps(payload, ensure_ascii=False), 'DRAFT', datetime.now(timezone.utc).isoformat())
        if kind == 'plans':
            d.execute('INSERT INTO plans(id,client,payload,status,created,result) VALUES(?,?,?,?,?,NULL)', values)
        else:
            d.execute("INSERT INTO work_items(id,client,kind,payload,status,created,result) VALUES(?,?,'optimization',?,?,?,NULL)", values)
    return ident, 'VARIANT' if verdict == 'VARIANT' else 'NEW'
