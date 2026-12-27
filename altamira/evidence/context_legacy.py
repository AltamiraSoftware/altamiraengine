"""Explicit local attribution of old evidence; never exposed as a model tool."""
import json
import re
from contextlib import closing
from datetime import datetime, timezone

from altamira.core import engine as e
from altamira.ai import turn_store as turns
from altamira.evidence.context_service import sanitize


TABLES = {'plans': 'plans', 'work': 'work_items'}


def _rows(db, c):
    with closing(db()) as d:
        for kind, table in TABLES.items():
            for row in d.execute('SELECT * FROM ' + table + ' WHERE client=? ORDER BY created DESC,rowid DESC', (c['id'],)):
                item = dict(row)
                payload = json.loads(item['payload'])
                if not payload.get('_context_customer'):
                    yield kind, item, payload


def list_unassigned(db, c, offset=0):
    if type(offset) is not int or offset < 0:
        raise e.Problem('Cursor inválido.')
    items = []
    for kind, row, payload in _rows(db, c):
        items.append({'id': row['id'], 'kind': kind,
                      'record_kind': row.get('kind', 'plans'), 'status': row['status'],
                      'created': row['created'], 'period': payload.get('period'),
                      'title': sanitize(payload.get('title', payload.get('name', ''))),
                      'source': TABLES[kind]})
    items.sort(key=lambda r: (r['created'], r['id']), reverse=True)
    end = offset + 25
    return {'items': items[offset:end], 'total': len(items), 'offset': offset,
            'next_cursor': end if end < len(items) else None,
            'customer': turns.customer(c),
            'note': 'Cuenta no atribuida. Confirmar procedencia antes de vincular; no autoriza acciones.'}


def _accounts(value):
    """Use explicit account evidence only; never infer from the current setting."""
    found = set()
    if isinstance(value, dict):
        customer = value.get('customer')
        if isinstance(customer, dict) and customer.get('id'):
            found.add(str(customer['id']).replace('-', ''))
        if value.get('customer_id'):
            found.add(str(value['customer_id']).replace('-', ''))
        for item in value.values():
            found.update(_accounts(item))
    elif isinstance(value, list):
        for item in value:
            found.update(_accounts(item))
    elif isinstance(value, str):
        found.update(re.findall(r'(?<!\w)customers/(\d+)/', value))
    return found


def attribute(db, c, body):
    kind = body.get('kind')
    ident = body.get('id')
    if kind not in TABLES or not isinstance(ident, str) or not 1 <= len(ident) <= 100:
        raise e.Problem('Referencia heredada inválida.')
    customer = turns.customer(c)
    if not re.fullmatch(r'\d{10}', customer):
        raise e.Problem('Configura primero una cuenta válida de diez dígitos.')
    if body.get('confirm') != 'VINCULAR ' + ident + ' A ' + customer:
        raise e.Problem('Confirma explícitamente el registro y la cuenta de destino. No autoriza ejecución.')
    table = TABLES[kind]
    with closing(db()) as d, d:
        row = d.execute('SELECT * FROM ' + table + ' WHERE client=? AND id=?', (c['id'], ident)).fetchone()
        if not row:
            raise e.Problem('Registro no encontrado en este cliente.')
        payload = json.loads(row['payload'])
        if payload.get('_context_customer'):
            raise e.Problem('El registro ya está vinculado; no se reasignan cuentas.')
        accounts = _accounts(payload)
        if accounts and accounts != {customer}:
            raise e.Problem('La evidencia indica otra cuenta o varias cuentas; no se puede atribuir a la actual.')
        payload['_context_customer'] = customer
        # Preserve execution evidence and prior validation results, but make an old
        # VALIDATED draft require validation again. Attribution is not approval.
        status = 'DRAFT' if row['status'] == 'VALIDATED' else row['status']
        d.execute('UPDATE ' + table + ' SET payload=?,status=? WHERE client=? AND id=?',
                  (json.dumps(payload, ensure_ascii=False), status, c['id'], ident))
        d.execute('INSERT INTO audit(client,action,detail,created) VALUES(?,?,?,?)',
                  (c['id'], 'context.attribute', kind + ':' + ident + ' -> ' + customer,
                   datetime.now(timezone.utc).isoformat()))
    return {'id': ident, 'kind': kind, 'status': status, 'customer': customer,
            'note': 'Vinculación local registrada. No se validó ni ejecutó ninguna acción de Google Ads.'}
