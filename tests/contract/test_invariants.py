"""Non-negotiable product rules, checked at the last point before the network.

docs/PRODUCT_SPEC.md sections 2, 8 and 11. A refactor may move code freely; if
one of these fails, the change is wrong, not the test.
"""
from contextlib import closing
import json
import os
import re
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from altamira.ads import optimization as o
from altamira.ai import assistant as ai
from altamira.ai import tool_router as router
from altamira.core import api_runtime
from altamira.core import engine as e
from altamira.core import runtime_control as control
from altamira.evidence import evidence_policy as policy
from altamira.ops import config_backup, preflight

ROOT = Path(__file__).resolve().parents[2]
CID = '1111111111'
ADS = 'https://googleads.googleapis.com/v26/customers/%s/' % CID
GTM = 'https://tagmanager.googleapis.com/tagmanager/v2/accounts/1/containers/2/'
ADMIN = 'https://analyticsadmin.googleapis.com/v1beta/properties/9/'
# Switches that never let a remote write out.
NOT_WRITES = {'ALLOW_BROWSER'}


class Transport(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path, self.sent = Path(tmp.name) / 'x.sqlite3', []
        for p in (patch.dict(os.environ, {'DANIELA_ADS_CUSTOMER_ID': CID, 'GOOGLE_ADS_API_VERSION': 'v26', 'ALLOW_ADS_WRITE': 'true'}),
                  patch.object(e, 'token', return_value='fixture'), patch.object(e, 'ROOT', Path(tmp.name)),
                  patch.object(api_runtime, 'reserve', lambda *a, **k: None), patch.object(e, '_request_once', side_effect=self.once)):
            p.start()
            self.addCleanup(p.stop)
        with closing(self.db()) as d, d:
            d.execute('CREATE TABLE audit(id INTEGER PRIMARY KEY, client TEXT, action TEXT, detail TEXT, created TEXT)')

    def db(self):
        d = sqlite3.connect(self.path)
        d.row_factory = sqlite3.Row
        return d

    def once(self, url, data=None, *a, **k):
        self.sent.append(url)
        if self.fail:
            raise self.fail
        return {'ok': True}
    fail = None

    # AT-13
    def test_remote_removal_never_leaves_even_with_every_permission(self):
        attempts = [
            (ADS + 'googleAds:mutate', {'mutateOperations': [{'campaignOperation': {'remove': 'customers/1/campaigns/2'}}]}, 'POST'),
            (ADS + 'googleAds:mutate', {'validateOnly': True, 'mutateOperations': [{'adGroupOperation': {'remove': 'customers/1/adGroups/2'}}]}, 'POST'),
            (ADS + 'conversionActions:mutate', {'operations': [{'update': {'resourceName': 'x', 'status': 'REMOVED'}, 'updateMask': 'status'}]}, 'POST'),
            (GTM + 'workspaces/3/tags/4', None, 'DELETE'), (GTM + 'versions/7', None, 'DELETE'),
            (ADMIN + 'keyEvents/5', None, 'DELETE'), (ADMIN + 'customDimensions/6:archive', {}, 'POST')]
        for url, data, method in attempts:
            with self.subTest(url=url), control.operation(self.db), self.assertRaisesRegex(e.Problem, 'Eliminación remota prohibida'):
                e.request(url, data, method=method)
        self.assertEqual(self.sent, [])

    def test_pausing_is_still_possible_inside_an_operation(self):
        with control.operation(self.db):
            e.request(ADS + 'googleAds:mutate', {'mutateOperations': [{'campaignOperation': {'update': {'status': 'PAUSED'}, 'updateMask': 'status'}}]})
        self.assertEqual(len(self.sent), 1)

    # AT-15
    def test_uncertain_mutation_is_sent_once(self):
        for failure in (e.Problem('Conexión interrumpida'), TimeoutError()):
            self.sent.clear()
            self.fail = failure
            with control.operation(self.db), self.assertRaises((e.Problem, TimeoutError)):
                e.request(ADS + 'googleAds:mutate', {'mutateOperations': [{'campaignOperation': {'update': {'status': 'PAUSED'}}}]})
            self.assertEqual(len(self.sent), 1)

    # AT-10, AT-11
    def test_budget_increase_and_changed_diff_stop_before_any_request(self):
        plan = {'actions': [{'type': 'increase_budget', 'target': 'customers/%s/campaigns/1' % CID}]}
        with self.assertRaisesRegex(e.Problem, 'consentimiento explícito'):
            o.execute({'id': 'daniela'}, plan, 'x')
        with patch.object(o, 'validate', return_value={'fingerprint': 'nuevo'}), self.assertRaisesRegex(e.Problem, 'ha cambiado'):
            o.execute({'id': 'daniela'}, plan, 'aprobado', budget_consent=True)
        self.assertEqual(self.sent, [])


class Authority(unittest.TestCase):
    def test_every_write_switch_is_recovered_off_and_reported(self):
        """NFR-12. A new ALLOW_ flag in the code must join WRITE_FLAGS."""
        used = set()
        for path in (ROOT / 'altamira').rglob('*.py'):
            used |= set(re.findall(r"\b(?<!AI_)ALLOW_[A-Z_]+[A-Z]\b", path.read_text(encoding='utf-8')))
        self.assertEqual(used - NOT_WRITES, set(control.WRITE_FLAGS))
        for flag in control.WRITE_FLAGS:
            self.assertEqual(config_backup.FLAGS[flag], 'false')
        with patch.object(e, 'clients', return_value=[]):
            self.assertEqual(set(preflight.check()['write_flags']), set(control.WRITE_FLAGS))
        example = (ROOT / '.env.example').read_text(encoding='utf-8')
        for flag in control.WRITE_FLAGS:
            self.assertRegex(example, r'(?m)^%s=false$' % flag)

    def test_the_model_has_no_tool_that_executes_approves_or_publishes(self):
        names = {t['function']['name'] for t in ai.TOOLS}
        self.assertEqual({n for n in names if re.search(r'apply|execute|approve|publish|enable|grant|share|resolve|rearm', n)}, set())
        self.assertLessEqual({n for n in names if n.startswith(('prepare', 'propose', 'save', 'create'))},
                             {'prepare_campaign', 'propose_changes', 'prepare_measurement', 'prepare_gtm_workspace', 'prepare_strategic_memory', 'prepare_experiment'})

    def test_every_tool_declares_group_and_trust(self):
        """An unclassified source would be unusable, or worse, silently trusted."""
        for tool in ai.TOOLS:
            name = tool['function']['name']
            with self.subTest(tool=name):
                self.assertIn(name, router.names(router.GROUPS))
                self.assertIn(name, policy.STRUCTURED | policy.REVIEW)
                self.assertFalse(tool['function']['parameters'].get('additionalProperties', True))
        self.assertFalse(policy.STRUCTURED & policy.REVIEW)

    def test_nothing_from_the_baseline_disappears(self):
        """Routes, tools and supervised actions of commit 98c1b28. Removing one is
        a product decision: record it in docs/CHANGELOG.md and edit the baseline."""
        base = json.loads((Path(__file__).parent / 'baseline.json').read_text(encoding='utf-8'))
        web = (ROOT / 'altamira/web/app.py').read_text(encoding='utf-8')
        self.assertEqual([r for r in base['routes'] if "'" + r + "'" not in web], [])
        self.assertEqual(set(base['tools']) - {t['function']['name'] for t in ai.TOOLS}, set())
        tasks = (ROOT / 'static/tasks.js').read_text(encoding='utf-8')
        self.assertEqual([a for a in base['actions'] if a + ":'" not in tasks], [])


if __name__ == '__main__':
    unittest.main()
