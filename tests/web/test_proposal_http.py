"""Phase 2 local HTTP contracts. No live data or remote mutations."""
from contextlib import closing
import http.client
import json
import unittest
from unittest.mock import patch
from altamira.web import app
from tests.evidence import test_context_integration as fixtures


class ProposalHTTP(unittest.TestCase):
    setUp = fixtures.ContextHTTP.setUp
    tearDown = fixtures.ContextHTTP.tearDown
    req = fixtures.ContextHTTP.req

    def seed(self, ident='p1', kind='work', client='daniela', account='1111111111', status='DRAFT'):
        payload = {'title': 'Fixture: pausa exacta', 'objective': 'Control de calidad',
                   'evaluation': 'Revisar evidencia', 'actions': [{'type': 'pause_campaign',
                   'target': 'customers/1111111111/campaigns/12', 'reason': 'Evidencia sintética'}]}
        if kind == 'plans':
            payload = {'name': 'Fixture Search', 'monthly_budget': '90', 'max_cpc': '1',
                       'landing': 'https://example.com/', 'geo_ids': ['1'], 'groups': []}
        if account:
            payload['_context_customer'] = account
        with closing(app.db()) as d,d:
            table = 'plans' if kind == 'plans' else 'work_items'
            if kind == 'plans':
                d.execute('INSERT INTO plans VALUES(?,?,?,?,?,?)',
                          (ident, client, json.dumps(payload), status, '2026-12-01', '{}'))
            else:
                d.execute('INSERT INTO work_items VALUES(?,?,?,?,?,?,?)',
                          (ident, client, 'optimization', json.dumps(payload), status, '2026-12-01', '{}'))

    def test_unified_list_detail_and_client_account_isolation(self):
        self.seed()
        self.seed('p2', 'plans')
        self.seed('foreign', client='borja', account='2222222222')
        self.seed('old-account', account='9999999999')
        self.seed('legacy', account=None)
        status, result = self.req('/api/proposals?client=daniela&limit=1')
        self.assertEqual(status, 200)
        self.assertEqual(result['total'], 2)
        self.assertEqual(len(result['items']), 1)
        self.assertIsNotNone(result['next_cursor'])
        status, detail = self.req('/api/proposals/get?client=daniela&kind=work&id=p1')
        self.assertEqual(status, 200)
        self.assertEqual(detail['confirmation'], 'Fixture: pausa exacta')
        self.assertNotIn('_context_customer', detail['payload'])
        self.assertFalse(detail['legacy'])
        for ident in ('foreign', 'old-account', 'legacy'):
            self.assertEqual(self.req('/api/proposals/get?client=daniela&kind=work&id='+ident)[0], 400)
        _, history = self.req('/api/proposals?client=daniela&include_legacy=true')
        self.assertEqual(history['total'], 3)
        self.assertTrue(next(x for x in history['items'] if x['id']=='legacy')['legacy'])

    def test_filters_and_invalid_queries(self):
        self.seed()
        self.seed('validated', 'plans', status='VALIDATED')
        _, result = self.req('/api/proposals?client=daniela&kind=plans&status=VALIDATED')
        self.assertEqual([x['id'] for x in result['items']], ['validated'])
        for query in ('limit=26', 'offset=-1', 'cursor=no', 'include_legacy=1',
                      'kind=diagnosis', 'unknown=1', 'cursor=1&offset=2'):
            with self.subTest(query=query):
                self.assertEqual(self.req('/api/proposals?client=daniela&'+query)[0], 400)

    def test_unscoped_chat_history_is_preserved_but_never_automatically_retrieved(self):
        import os
        with closing(app.db()) as d,d:
            d.execute("INSERT INTO chat_messages(client,role,content,created) VALUES('daniela','assistant','LEGACY-HISTORY-FIXTURE','2026-01-01')")
        for account in ('1111111111', ''):
            with patch.dict(os.environ, {'DANIELA_ADS_CUSTOMER_ID':account}):
                status, result = self.req('/api/chat/history?client=daniela')
                self.assertEqual(status, 200)
                self.assertEqual(result, [])
        with closing(app.db()) as d,d:
            self.assertEqual(d.execute("SELECT COUNT(*) FROM chat_messages WHERE content='LEGACY-HISTORY-FIXTURE'").fetchone()[0], 1)

    def test_existing_mutation_routes_still_require_local_token_and_exact_confirmation(self):
        self.seed(status='VALIDATED')
        for route in ('validate', 'apply', 'validate-apply'):
            status, detail = self.req('/api/work/'+route, {'id':'p1'}, authorized=False)
            self.assertEqual(status, 400)
            self.assertIn('panel local', detail['error'])
        for route in ('apply', 'validate-apply'):
            status, _ = self.req('/api/work/'+route, {'id':'p1', 'confirm':'wrong'})
            self.assertEqual(status, 400)
        self.seed('legacy', account=None)
        status, detail = self.req('/api/work/validate', {'id':'legacy'})
        self.assertEqual(status, 400)
        self.assertIn('heredado', detail['error'])

    def test_validation_state_read_back_and_errors_preserve_draft(self):
        self.seed()
        with patch.object(app.o, 'validate', return_value={'fingerprint':'fixture', 'diff':[{
                'action':'pause_campaign', 'target':'customers/1111111111/campaigns/12',
                'before':'ENABLED', 'after':'PAUSED'}]}):
            status, _ = self.req('/api/work/validate', {'id':'p1'})
        self.assertEqual(status, 200)
        _, saved = self.req('/api/proposals/get?client=daniela&kind=work&id=p1')
        self.assertEqual(saved['status'], 'VALIDATED')
        self.assertEqual(saved['result']['diff'][0]['after'], 'PAUSED')
        self.seed('invalid')
        with patch.object(app.o, 'validate', side_effect=app.e.Problem('Fixture campo target: campaña no accesible')):
            status, _ = self.req('/api/work/validate', {'id':'invalid'})
        self.assertEqual(status, 400)
        _, saved = self.req('/api/proposals/get?client=daniela&kind=work&id=invalid')
        self.assertEqual(saved['status'], 'DRAFT')

    def test_presentation_assets_are_served_with_csp(self):
        for path in ('/presentation.js', '/tasks.js', '/research.js', '/policy.js'):
            con = http.client.HTTPConnection('127.0.0.1', self.port)
            con.request('GET', path)
            response = con.getresponse()
            self.assertEqual(response.status, 200)
            self.assertIn('text/javascript', response.getheader('Content-Type'))
            self.assertIn("script-src 'self'", response.getheader('Content-Security-Policy'))
            self.assertTrue(response.read())
            con.close()


if __name__ == '__main__':
    unittest.main()
