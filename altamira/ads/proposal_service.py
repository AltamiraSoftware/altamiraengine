"""Read-only proposals for the local UI, not LLM context or authorization.

The caller supplies a connection factory with sqlite3.Row rows. No schema,
credentials, audit text, network requests or execution decisions are involved.
"""
import json
from contextlib import closing

from altamira.core import engine as e
from altamira.ads import campaign_verification as cv
from altamira.ads import sem_candidates
from altamira.ads import search_actions as sa
from altamira.measurement import conversion_contract


EXECUTION_NOTE = (
    'Estado y resultado guardados; DRAFT/VALIDATED no prueban aplicación. '
    'APPLIED no equivale a verificación actual. Este registro no autoriza acciones.'
)


def _json(value, default):
    try:
        return json.loads(value) if value else default
    except (ValueError, TypeError):
        return default


def _facts(kind, payload, result):
    """Readable facts of a campaign draft. Broken or older records simply have fewer."""
    if kind != 'plans':
        return {}
    out = {}
    try:
        out['goal_lines'] = conversion_contract.describe(payload.get('conversion'))
        if payload.get('evidence'):
            out['keyword_lines'], out['excluded_lines'] = sem_candidates.describe(payload['evidence'])
        found = (result or {}).get('verification')
        if isinstance(found, dict):
            out['verification_lines'] = cv.describe(found)
    except (KeyError, TypeError, AttributeError, ValueError):
        pass
    return out


def _present(value):
    """Keep exact local proposal data, removing internal account provenance."""
    if isinstance(value, dict):
        return {key: _present(item) for key, item in value.items()
                if key != '_context_customer'}
    if isinstance(value, list):
        return [_present(item) for item in value]
    return value


class ProposalService:
    def __init__(self, db, c):
        self.db = db
        self.c = dict(c)

    @property
    def customer(self):
        # Resolve at read time: a configuration/account switch must take effect.
        # Do not call e.customer(), which requires credentials/configuration.
        return (e.env(self.c['id'].upper() + '_ADS_CUSTOMER_ID') or '').replace('-', '')

    @staticmethod
    def _args(args):
        args = {} if args is None else args
        if not isinstance(args, dict) or set(args) - {
                'kind', 'status', 'offset', 'cursor', 'limit', 'include_legacy'}:
            raise e.Problem('Argumentos de propuestas inválidos.')
        for key in ('offset', 'cursor', 'limit'):
            if key in args and (type(args[key]) is not int or args[key] < (
                    1 if key == 'limit' else 0) or (key == 'limit' and args[key] > 25)):
                raise e.Problem('Paginación inválida; máximo 25 filas.')
        if 'cursor' in args and 'offset' in args and args['cursor'] != args['offset']:
            raise e.Problem('Cursor y offset incompatibles.')
        if 'kind' in args and (not isinstance(args['kind'], str)
                               or args['kind'] not in ('plans', 'work')):
            raise e.Problem('Tipo de propuesta inválido.')
        if 'status' in args and (not isinstance(args['status'], str)
                                 or not args['status'] or len(args['status']) > 500):
            raise e.Problem('Estado inválido.')
        if 'include_legacy' in args and type(args['include_legacy']) is not bool:
            raise e.Problem('include_legacy debe ser booleano.')
        return args

    @staticmethod
    def _item(row, kind, payload, legacy):
        title = payload.get('name' if kind == 'plans' else 'title', '')
        actions = payload.get('actions', [])
        increase = kind == 'work' and isinstance(actions, list) and any(
            isinstance(action, dict) and action.get('type') == 'increase_budget'
            for action in actions)
        # Malformed historical data cannot supply a valid exact confirmation.
        if not isinstance(title, str):
            title = ''
        saved = _json(row['result'], None)
        return {
            'facts': _facts(kind, payload, saved if isinstance(saved, dict) else None),
            'verifiable': kind == 'plans' and row['status'] in cv.VERIFIABLE and not legacy,
            'id': row['id'], 'kind': kind, 'title': title,
            'status': row['status'], 'created': row['created'],
            'payload': _present(payload),
            'result': _present(saved),
            'requires_budget_consent': bool(increase),
            'requires_diff_review': isinstance(actions,list) and any(isinstance(a,dict) and a.get('type') in sa.DIFF_REQUIRED for a in actions),
            'confirmation': ('AUTORIZO AUMENTO ' if increase else '') + title,
            'legacy': legacy,
            'execution_note': EXECUTION_NOTE + (
                ' Histórico sin cuenta atribuida; no habilita acciones.' if legacy else ''),
        }

    def _records(self, args):
        customer = self.customer
        items, legacy_excluded = [], 0
        with closing(self.db()) as connection:
            for kind, table in (('plans', 'plans'), ('work', 'work_items')):
                if args.get('kind', kind) != kind:
                    continue
                sql = ('SELECT id, payload, status, created, result FROM ' + table
                       + ' WHERE client=?')
                if kind == 'work':
                    sql += " AND kind='optimization'"
                params=(self.c['id'],)
                if args.get('status')=='PENDING':
                    from altamira.evidence.context_service import PENDING
                    sql+=' AND status IN ('+','.join('?' for _ in PENDING)+')'
                    params+=tuple(PENDING)
                elif 'status' in args:
                    sql+=' AND status=?'
                    params+=(args['status'],)
                for row in connection.execute(sql, params):
                    payload = _json(row['payload'], {})
                    if not isinstance(payload, dict):
                        payload = {}
                    account = str(payload.get('_context_customer') or '').replace('-', '')
                    legacy = not account
                    if account and account != customer:
                        continue
                    # PENDING is the active account's action queue. An
                    # explicit history request never adds unattributed rows.
                    if legacy and args.get('status')=='PENDING':
                        legacy_excluded+=1;continue
                    if legacy and customer and not args.get('include_legacy', False):
                        legacy_excluded += 1
                        continue
                    items.append(self._item(row, kind, payload, legacy))
        # Kind is a deterministic tie breaker when both tables share a date/ID.
        items.sort(key=lambda item: (item['created'], item['id'], item['kind']), reverse=True)
        return items, legacy_excluded

    def list(self, args=None):
        args = self._args(args)
        items, legacy = self._records(args)
        offset, limit = args.get('cursor', args.get('offset', 0)), args.get('limit', 10)
        end = offset + limit
        return {'items': items[offset:end], 'total': len(items), 'offset': offset,
                'limit': limit, 'next_cursor': end if end < len(items) else None,
                'legacy_excluded': legacy, 'source': 'plans+work_items'}

    def get(self, id, kind=None):
        if not isinstance(id, str) or not id:
            raise e.Problem('ID de propuesta obligatorio.')
        args = self._args({} if kind is None else {'kind': kind})
        rows, _ = self._records(args)
        matches = [item for item in rows if item['id'] == id and not item['legacy']]
        if len(matches) != 1:
            raise e.Problem('Propuesta no encontrada o ID ambiguo para este contexto.')
        return matches[0]
