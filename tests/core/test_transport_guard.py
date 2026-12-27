"""Guardia de transporte: validateOnly pasa, una mutación sin autorización no sale.

Prueba directa sobre `engine.request` → `runtime_control.require_transport`, con
`_request_once` instrumentado: lo que se comprueba es que la petición **no llega a
la red** cuando debe rechazarse, y que sí llega cuando está permitida.
"""
from contextlib import closing
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from altamira.core import engine as e
from altamira.core import runtime_control as control

CID = '1111111111'
ADS_MUTATE = 'https://googleads.googleapis.com/v26/customers/%s/conversionActions:mutate' % CID
ADS_QUERY = 'https://googleads.googleapis.com/v26/customers/%s/googleAds:searchStream' % CID
GTM_TRIGGER = 'https://tagmanager.googleapis.com/tagmanager/v2/accounts/1/containers/2/workspaces/3/triggers'
ADMIN_DIMENSION = 'https://analyticsadmin.googleapis.com/v1beta/properties/9/customDimensions'


class TransportGuard(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'runtime.sqlite3'
        env = patch.dict(os.environ, {'DANIELA_ADS_CUSTOMER_ID': CID, 'GOOGLE_ADS_API_VERSION': 'v26'})
        env.start(); self.addCleanup(env.stop)
        token = patch.object(e, 'token', return_value='fixture')
        token.start(); self.addCleanup(token.stop)
        self.sent = []

        def once(url, data=None, headers=None, form=False, timeout=40, *, method=None, strict_destination=False):
            self.sent.append({'url': url, 'data': data, 'method': method})
            return {'ok': True}

        for patcher in (patch.object(e, '_request_once', side_effect=once),
                        patch.object(e, 'ROOT', self.path.parent)):
            patcher.start(); self.addCleanup(patcher.stop)
        # Quota bookkeeping must not touch the real data directory either.
        from altamira.core import api_runtime
        reserve = patch.object(api_runtime, 'reserve', lambda *a, **k: None)
        reserve.start(); self.addCleanup(reserve.stop)

    def db(self):
        d = sqlite3.connect(self.path, timeout=10)
        d.row_factory = sqlite3.Row
        return d

    def create_audit(self):
        with closing(self.db()) as d,d:
            d.execute("CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY, client TEXT, action TEXT,"
                      " detail TEXT, created TEXT)")

    def test_validate_only_passes_without_a_permit(self):
        e.request(ADS_MUTATE, {'operations': [], 'validateOnly': True})
        self.assertEqual(len(self.sent), 1)
        self.assertTrue(self.sent[0]['data']['validateOnly'])

    def test_ads_mutation_without_validate_only_is_rejected_before_leaving(self):
        with self.assertRaisesRegex(e.Problem, 'Mutación remota fuera de una operación autorizada'):
            e.request(ADS_MUTATE, {'operations': []})
        self.assertEqual(self.sent, [])

    def test_validate_only_false_is_not_a_dry_run(self):
        with self.assertRaises(e.Problem):
            e.request(ADS_MUTATE, {'operations': [], 'validateOnly': False})
        self.assertEqual(self.sent, [])

    def test_tagmanager_and_admin_writes_are_rejected_before_leaving(self):
        for url in (GTM_TRIGGER, ADMIN_DIMENSION):
            with self.assertRaisesRegex(e.Problem, 'Mutación remota fuera de una operación autorizada'):
                e.request(url, {'name': 'x'}, method='POST')
        self.assertEqual(self.sent, [])

    def test_reads_always_pass(self):
        for url in (ADS_QUERY, ADMIN_DIMENSION, 'https://tagmanager.googleapis.com/tagmanager/v2/accounts/1/containers/2/versions:live'):
            e.request(url)
        self.assertEqual(len(self.sent), 3)

    def test_permit_arms_the_ads_mutation(self):
        with control.operation(self.db):
            e.request(ADS_MUTATE, {'operations': []})
        self.assertEqual(len(self.sent), 1)
        self.assertNotIn('validateOnly', self.sent[0]['data'])

    def test_emergency_stop_blocks_even_with_a_permit(self):
        self.create_audit()
        with control.operation(self.db):
            control.transition(self.db, freeze=True)
            with self.assertRaises(e.Problem):
                e.request(ADS_MUTATE, {'operations': []})
        self.assertEqual(self.sent, [])

    def test_validate_only_passes_even_during_an_emergency_stop(self):
        # A dry run changes nothing, so it is the safe way to see Google's verdict.
        self.create_audit()
        control.transition(self.db, freeze=True)
        e.request(ADS_MUTATE, {'operations': [], 'validateOnly': True})
        self.assertEqual(len(self.sent), 1)


if __name__ == '__main__':
    unittest.main()
