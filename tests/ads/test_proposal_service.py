"""Synthetic, offline SQLite tests; engine's import-time .env load is isolated."""
from contextlib import closing
import importlib
import json
from pathlib import Path
import socket
import sqlite3
import tempfile
import unittest
from unittest.mock import patch


# engine calls load_env at import. Hide only .env and forbid any attempted read;
# unlike patch('altamira.core.engine.load_env'), this guard runs BEFORE engine is imported.
_exists, _read_text = Path.exists, Path.read_text


def _exists_without_env(path):
    return False if path.name == '.env' else _exists(path)


def _read_without_env(path, *args, **kwargs):
    if path.name == '.env':
        raise AssertionError('Reading .env is forbidden')
    return _read_text(path, *args, **kwargs)


with patch.object(Path, 'exists', _exists_without_env), \
        patch.object(Path, 'read_text', _read_without_env), \
        patch.object(socket.socket, 'connect', side_effect=AssertionError('Network forbidden')), \
        patch.object(socket, 'getaddrinfo', side_effect=AssertionError('DNS forbidden')):
    e = importlib.import_module('altamira.core.engine')
    ProposalService = importlib.import_module('altamira.ads.proposal_service').ProposalService


SCHEMA = '''
CREATE TABLE plans(id TEXT PRIMARY KEY, client TEXT NOT NULL, payload TEXT NOT NULL,
 status TEXT NOT NULL, created TEXT NOT NULL, result TEXT);
CREATE TABLE work_items(id TEXT PRIMARY KEY, client TEXT NOT NULL, kind TEXT NOT NULL,
 payload TEXT NOT NULL, status TEXT NOT NULL, created TEXT NOT NULL, result TEXT);
CREATE TABLE audit(detail TEXT);
'''


class ProposalTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'fixture.sqlite3'
        self.accounts = {'ALPHA_ADS_CUSTOMER_ID': '111-111-1111',
                         'BETA_ADS_CUSTOMER_ID': '2222222222',
                         'GAMMA_ADS_CUSTOMER_ID': '3333333333'}
        for target, attribute in ((socket.socket, 'connect'), (socket, 'getaddrinfo'),
                                  (socket, 'create_connection')):
            guard = patch.object(target, attribute, side_effect=AssertionError('Network forbidden'))
            guard.start()
            self.addCleanup(guard.stop)
        guard = patch.object(e, 'env', side_effect=self.env)
        guard.start()
        self.addCleanup(guard.stop)
        for attribute in ('customer', 'token', 'request', 'ads', 'load_env'):
            guard = patch.object(e, attribute, side_effect=AssertionError('Forbidden engine operation'))
            guard.start()
            self.addCleanup(guard.stop)
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.executescript(SCHEMA)
            conn.execute('INSERT INTO audit VALUES(?)', ('PRIVATE AUDIT TEXT',))
        for cid, account in [('alpha', '1111111111'), ('beta', '2222222222'),
                             ('gamma', '3333333333')]:
            self.insert(cid + '-plan', cid=cid, account=account)
            self.insert(cid + '-work', cid=cid, account=account, kind='work')
        self.service = ProposalService(self.db, {'id': 'alpha'})

    def env(self, key):
        if not key.endswith('_ADS_CUSTOMER_ID'):
            raise AssertionError('Credential/config read forbidden: ' + key)
        return self.accounts.get(key, '')

    def db(self):
        conn = sqlite3.connect('file:' + str(self.path) + '?mode=ro', uri=True)
        conn.row_factory = sqlite3.Row
        # Any write, migration, audit access, or unexpected table access fails.
        def authorize(action, table, column, database, trigger):
            if action == sqlite3.SQLITE_SELECT:
                return sqlite3.SQLITE_OK
            if action == sqlite3.SQLITE_READ and table in ('plans', 'work_items'):
                return sqlite3.SQLITE_OK
            return sqlite3.SQLITE_DENY
        conn.set_authorizer(authorize)
        return conn

    def insert(self, ident, cid='alpha', account='1111111111', kind='plans',
               status='VALIDATED', payload=None, result=None, created='2026-12-20T12:00:00Z',
               work_kind='optimization'):
        payload = dict(payload) if payload is not None else {
            'name' if kind == 'plans' else 'title': '  Exacto Á € / 123  ',
            'actions': [{'type': 'pause_campaign', 'target': 'campaigns/5'}]}
        if account is not None:
            payload['_context_customer'] = account
        fields = [ident, cid]
        if kind == 'work':
            fields.append(work_kind)
        fields += [json.dumps(payload), status, created,
                   json.dumps(result) if result is not None else None]
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.execute('INSERT INTO ' + ('plans' if kind == 'plans' else 'work_items')
                         + ' VALUES(' + ','.join('?' for _ in fields) + ')', fields)

    def test_contract_and_three_clients(self):
        for cid in ('alpha', 'beta', 'gamma'):
            page = ProposalService(self.db, {'id': cid}).list()
            self.assertEqual(set(page), {'items', 'total', 'offset', 'limit', 'next_cursor',
                                         'legacy_excluded', 'source'})
            self.assertEqual(page['total'], 2)
            self.assertEqual({i['id'] for i in page['items']}, {cid + '-plan', cid + '-work'})
            for item in page['items']:
                self.assertEqual(set(item), {'id', 'kind', 'title', 'status', 'created', 'payload', 'verifiable', 'facts',
                                             'result', 'requires_budget_consent', 'requires_diff_review', 'confirmation',
                                             'legacy', 'execution_note'})
                self.assertFalse(item['legacy'])
                self.assertEqual(item['title'], '  Exacto Á € / 123  ')
                self.assertEqual(item['confirmation'], item['title'])

    def test_pending_filter_only_current_account_and_unresolved_states(self):
        for status in ('DRAFT','VALIDATING','REVIEW_REQUIRED','VERIFIED','SUPERSEDED','FAILED'):
            self.insert('fixture-'+status,status=status)
        self.insert('legacy-pending',account=None,status='DRAFT')
        self.insert('foreign-pending',account='9999999999',status='DRAFT')
        for include in (False, True):
            with self.subTest(include_legacy=include):
                result=self.service.list({'status':'PENDING','limit':20,'include_legacy':include})
                self.assertEqual({x['id'] for x in result['items']},{'alpha-plan','alpha-work','fixture-DRAFT','fixture-VALIDATING','fixture-REVIEW_REQUIRED'})
                self.assertEqual(result['total'],5)
                self.assertEqual(result['legacy_excluded'],1)
        history=self.service.list({'include_legacy':True,'limit':20})
        self.assertTrue(next(x for x in history['items'] if x['id']=='legacy-pending')['legacy'])
        self.accounts['ALPHA_ADS_CUSTOMER_ID']=''
        self.assertEqual(self.service.list({'status':'PENDING'})['total'],0)

    def test_account_switch_existing_service(self):
        self.insert('other', account='9999999999')
        self.assertEqual(self.service.list()['total'], 2)
        self.accounts['ALPHA_ADS_CUSTOMER_ID'] = '999-999-9999'
        self.assertEqual([x['id'] for x in self.service.list()['items']], ['other'])
        with self.assertRaises(e.Problem):
            self.service.get('alpha-plan', 'plans')

    def test_legacy_is_explicit_not_other_account(self):
        self.insert('legacy', account=None)
        self.insert('foreign', account='9999999999')
        self.insert('diagnosis', account=None, kind='work', work_kind='diagnosis')
        page = self.service.list()
        self.assertEqual((page['total'], page['legacy_excluded']), (2, 1))
        page = self.service.list({'include_legacy': True})
        self.assertEqual((page['total'], page['legacy_excluded']), (3, 0))
        item = next(i for i in page['items'] if i['id'] == 'legacy')
        self.assertTrue(item['legacy'])
        self.assertIn('no habilita acciones', item['execution_note'])
        for ident in ('legacy', 'foreign', 'diagnosis', 'beta-plan'):
            with self.subTest(id=ident), self.assertRaises(e.Problem):
                self.service.get(ident)

    def test_missing_account_only_legacy_list_no_detail_actions(self):
        self.insert('legacy', account=None)
        self.accounts.clear()
        page = self.service.list()
        self.assertEqual([i['id'] for i in page['items']], ['legacy'])
        self.assertTrue(page['items'][0]['legacy'])
        with self.assertRaises(e.Problem):
            self.service.get('legacy')

    def test_full_payload_results_and_unchanged_database(self):
        payload = {'title': '  Aumentar Á + 5  ', 'actions': [{'type': 'increase_budget'}],
                   'groups': [{'keywords': ['kw' + str(i) for i in range(60)],
                               '_context_customer': 'internal'}]}
        result = {'diff': [{'before': '10', 'after': '12'}], 'validated_diff': ['all'] * 40,
                  'fingerprint': 'exact-fingerprint', 'nested': {'_context_customer': 'internal'}}
        self.insert('up', kind='work', payload=payload, result=result)
        before = self.path.read_bytes()
        item = self.service.get('up', 'work')
        self.assertEqual(item['payload']['groups'][0]['keywords'], payload['groups'][0]['keywords'])
        self.assertEqual(item['result']['validated_diff'], result['validated_diff'])
        self.assertEqual(item['result']['diff'], result['diff'])
        self.assertEqual(item['result']['fingerprint'], 'exact-fingerprint')
        self.assertNotIn('_context_customer', json.dumps(item))
        self.assertTrue(item['requires_budget_consent'])
        self.assertEqual(item['confirmation'], 'AUTORIZO AUMENTO ' + payload['title'])
        item['payload']['actions'].clear()
        self.assertTrue(self.service.get('up', 'work')['requires_budget_consent'])
        self.assertEqual(before, self.path.read_bytes())
        with closing(sqlite3.connect(self.path)) as conn, conn:
            self.assertIn('_context_customer', conn.execute(
                "SELECT payload FROM work_items WHERE id='up'").fetchone()[0])

    def test_filters_and_stable_pagination(self):
        self.insert('z', created='2026-12-21', status='DRAFT')
        self.insert('a', created='2026-12-21', status='DRAFT')
        page = self.service.list({'limit': 1})
        self.assertEqual(page['items'][0]['id'], 'z')
        self.assertEqual(page['next_cursor'], 1)
        seen = []
        while True:
            seen.extend(i['id'] for i in page['items'])
            if page['next_cursor'] is None:
                break
            page = self.service.list({'limit': 1, 'cursor': page['next_cursor']})
        self.assertEqual(seen, ['z', 'a', 'alpha-work', 'alpha-plan'])
        self.assertEqual(self.service.list({'kind': 'plans', 'status': 'DRAFT'})['total'], 2)
        self.assertEqual(self.service.list({'kind': 'work'})['total'], 1)
        self.assertEqual(self.service.list({'status': 'UNKNOWN'})['total'], 0)
        self.assertEqual(self.service.list({'offset': 99})['items'], [])
        self.assertEqual(self.service.list({'offset': 1, 'cursor': 1})['offset'], 1)
        self.assertEqual(self.service.list({'limit': 25})['limit'], 25)

    def test_legacy_count_respects_filters(self):
        self.insert('old-plan', account=None, status='DRAFT')
        self.insert('old-work', account=None, kind='work')
        self.assertEqual(self.service.list({'kind': 'plans', 'status': 'DRAFT'})['legacy_excluded'], 1)
        self.assertEqual(self.service.list({'kind': 'work', 'status': 'DRAFT'})['legacy_excluded'], 0)

    def test_disambiguation(self):
        self.insert('same')
        self.insert('same', kind='work')
        with self.assertRaises(e.Problem):
            self.service.get('same')
        for kind in ('plans', 'work'):
            self.assertEqual(self.service.get('same', kind)['kind'], kind)
        self.assertEqual(self.service.list({'limit': 25})['total'], 4)

    def test_invalid_args(self):
        cases = [[], '', False, 1, {'extra': 1}, {'kind': 'optimization'}, {'kind': []},
                 {'kind': None}, {'status': None}, {'status': []}, {'status': ''},
                 {'status': True}, {'status': 's' * 501}, {'include_legacy': 1},
                 {'include_legacy': 'true'}, {'include_legacy': None},
                 {'offset': 1, 'cursor': 2}]
        for key in ('limit', 'offset', 'cursor'):
            cases += [{key: value} for value in (True, False, -1, 1.5, '1', None)]
        cases += [{'limit': 0}, {'limit': 26}]
        for args in cases:
            with self.subTest(args=args), self.assertRaises(e.Problem):
                self.service.list(args)
        for ident, kind in [(None, None), (1, 'plans'), ('', 'work'), ('x', 'optimization'),
                            ('x', []), ('x', True), ('missing', 'plans')]:
            with self.subTest(id=ident, kind=kind), self.assertRaises(e.Problem):
                self.service.get(ident, kind)

    def test_states_are_saved_not_execution_inference(self):
        statuses = ['DRAFT', 'VALIDATING', 'VALIDATED', 'REVIEW_REQUIRED', 'APPLIED',
                    'VERIFIED', 'VERIFIED_PAUSED', 'ERROR', 'COMPLETE']
        for n, status in enumerate(statuses):
            self.insert('state-' + str(n), status=status,
                        result={'diff': ['saved'], 'message': 'applied successfully'})
            item = self.service.get('state-' + str(n), 'plans')
            self.assertEqual(item['status'], status)
            self.assertIn('no prueban aplicación', item['execution_note'])
            self.assertIn('no equivale a verificación actual', item['execution_note'])
            self.assertNotIn('can_apply', item)

    def test_no_audit_no_writes_no_network(self):
        before = self.path.read_bytes()
        self.service.list({'include_legacy': True})
        self.service.get('alpha-work', 'work')
        self.assertEqual(before, self.path.read_bytes())
        # db() also enforces SQLite READ-only authorizer throughout every test.

    def test_corrupt_json_is_not_an_authorized_proposal(self):
        self.insert('corrupt', account=None)
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.execute("UPDATE plans SET payload='[1,2]', result='not json' WHERE id='corrupt'")
        self.assertEqual(self.service.list()['legacy_excluded'], 1)
        item = next(i for i in self.service.list({'include_legacy': True})['items']
                    if i['id'] == 'corrupt')
        self.assertEqual(item['payload'], {})
        self.assertIsNone(item['result'])
        self.assertTrue(item['legacy'])
        with self.assertRaises(e.Problem):
            self.service.get('corrupt', 'plans')


if __name__ == '__main__':
    unittest.main()
