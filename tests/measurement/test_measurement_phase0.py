"""Phase 0 corrections for the GA4/GTM measurement flow.

Each test here failed before its correction: trigger reuse limited to the
destination workspace, Measurement ID resolved from the client's GA4 web stream
with a domain check, create_version separated from publish, every workspace
write recorded in the database, the GTM sandbox configurable from the profile,
an absent ``bidModifier`` read as 1, and CI running ``scripts/verify.sh``.
"""
from contextlib import closing
import copy
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from altamira.core import engine as e
from altamira.measurement import measurement as api
from altamira.measurement import measurement_workspace as mw
from tests.support import measurement_fixtures as fx


def ws_contents(**kw):
    base = {'workspaceId': fx.TEST_WORKSPACE, 'name': 'Prueba medición',
            'tag': [], 'trigger': [], 'variable': []}
    base.update(kw)
    return base


class Base(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {'DANIELA_ADS_CUSTOMER_ID': fx.CID}, clear=False)
        self.env.start(); self.addCleanup(self.env.stop)
        for flag in ('ALLOW_GTM_WORKSPACE_WRITE', 'ALLOW_GTM_PUBLISH', 'ALLOW_GTM_CREATE_VERSION'):
            os.environ.pop(flag, None)
        self.token = patch.object(e, 'token', return_value='fixture')
        self.token.start(); self.addCleanup(self.token.stop)

    def _spec(self, **over):
        spec = {'kind': 'ga4_event_from_success', 'workspace_id': fx.TEST_WORKSPACE,
                'tag_name': 'GA4 - lead_form_success', 'event_name': 'lead_form_success'}
        spec.update(over)
        return spec

    def _patch_get(self, handler=None, **kw):
        side = handler or (lambda url: fx.gtm_get(url, **kw))
        p = patch.object(api, 'get', side_effect=side)
        p.start(); self.addCleanup(p.stop)


class TriggerReuse(Base):
    """1. A trigger is reused only when it exists in the destination workspace."""

    def test_trigger_from_published_version_is_not_reused(self):
        self._patch_get()
        d = mw.draft(fx.CLIENT, self._spec())
        self.assertEqual(d['status'], 'DRAFT')
        self.assertEqual([x['entity'] for x in d['create']], ['trigger', 'tag'])
        self.assertNotIn('trigger', {x['entity'] for x in d['reuse']})
        self.assertTrue(any('publicada' in w for w in d['warnings']))

    def test_trigger_from_another_workspace_is_not_reused(self):
        other = ws_contents(workspaceId='8', name='Otro workspace',
                            trigger=[{'triggerId': '77', 'name': 'lead_form_success', 'type': 'customEvent',
                                      'parameter': [{'type': 'TEMPLATE', 'key': 'eventName', 'value': 'lead_form_success'}]}])

        def handler(url):
            if '/workspaces/8' in url:
                return fx.gtm_get(url, workspace=other)
            return fx.gtm_get(url)
        self._patch_get(handler)
        d = mw.draft(fx.CLIENT, self._spec())
        self.assertNotIn('77', [str(x.get('id')) for x in d['reuse']])
        self.assertEqual([x['entity'] for x in d['create']], ['trigger', 'tag'])

    def test_trigger_in_destination_workspace_is_reused(self):
        workspace = ws_contents(trigger=[{'triggerId': '55', 'name': 'lead_form_success', 'type': 'customEvent',
                                         'parameter': [{'type': 'TEMPLATE', 'key': 'eventName',
                                                        'value': 'lead_form_success'}]}])
        self._patch_get(workspace=workspace)
        d = mw.draft(fx.CLIENT, self._spec())
        self.assertEqual([x['entity'] for x in d['create']], ['tag'])
        reused = {x['entity']: x for x in d['reuse']}
        self.assertEqual(reused['trigger']['id'], '55')
        self.assertEqual(d['warnings'], [])


class MeasurementDestination(Base):
    """2. The Measurement ID comes from the property's own GA4 web stream."""

    def test_destination_resolved_from_ga4_web_stream(self):
        self._patch_get()
        d = mw.draft(fx.CLIENT, self._spec())
        self.assertEqual(d['destination']['id'], 'G-ABC123')
        self.assertIn('flujo web', d['destination']['source'])

    def test_blocks_when_stream_domain_does_not_match(self):
        streams = copy.deepcopy(fx.GA4_DATA_STREAMS)
        streams['dataStreams'][0]['webStreamData']['defaultUri'] = 'https://otro-cliente.example'
        self._patch_get(streams=streams)
        d = mw.draft(fx.CLIENT, self._spec())
        self.assertEqual(d['status'], 'BLOCKED')
        self.assertTrue(any('dominio' in c for c in d['conflicts']))

    def test_blocks_when_two_web_streams_are_ambiguous(self):
        streams = copy.deepcopy(fx.GA4_DATA_STREAMS)
        second = copy.deepcopy(streams['dataStreams'][0])
        second['name'] = 'properties/%s/dataStreams/1002' % fx.PROPERTY
        second['webStreamData'] = {'measurementId': 'G-ZZZ999', 'defaultUri': 'https://example.com'}
        streams['dataStreams'].append(second)
        self._patch_get(streams=streams)
        d = mw.draft(fx.CLIENT, self._spec())
        self.assertEqual(d['status'], 'BLOCKED')
        self.assertTrue(any('ambiguo' in c.lower() for c in d['conflicts']))

    def test_blocks_when_stream_has_no_default_uri(self):
        streams = copy.deepcopy(fx.GA4_DATA_STREAMS)
        streams['dataStreams'][0]['webStreamData'].pop('defaultUri')
        self._patch_get(streams=streams)
        d = mw.draft(fx.CLIENT, self._spec())
        self.assertEqual(d['status'], 'BLOCKED')
        self.assertTrue(any('dominio' in c or 'no comprob' in c.lower() for c in d['conflicts']))

    def test_blocks_when_declared_destination_differs_from_stream(self):
        self._patch_get()
        d = mw.draft(dict(fx.CLIENT, gtm_test_destination='G-OTHER99'), self._spec())
        self.assertEqual(d['status'], 'BLOCKED')
        self.assertTrue(any('no coincide' in c for c in d['conflicts']))

    def test_blocks_when_gtm_destination_differs_from_stream(self):
        published = copy.deepcopy(fx.PUBLISHED)
        for tag in published['tag']:
            for param in tag.get('parameter', []):
                if param.get('key') == 'measurementIdOverride':
                    param['value'] = 'G-DIFFERENT1'
        published['variable'] = [v for v in published['variable'] if v.get('type') != 'c']
        self._patch_get(published_version=published)
        d = mw.draft(fx.CLIENT, self._spec())
        self.assertEqual(d['status'], 'BLOCKED')
        self.assertTrue(any('GTM' in c for c in d['conflicts']))

    def test_stream_without_measurement_id_blocks(self):
        streams = copy.deepcopy(fx.GA4_DATA_STREAMS)
        streams['dataStreams'][0]['webStreamData']['measurementId'] = ''
        self._patch_get(streams=streams)
        d = mw.draft(fx.CLIENT, self._spec())
        self.assertEqual(d['status'], 'BLOCKED')
        self.assertEqual(d['destination']['id'], '')


class CreateVersionPermission(Base):
    """3. Creating a version no longer implies permission to publish."""

    def test_publish_flag_does_not_authorize_create_version(self):
        self._patch_get()
        with patch.dict(os.environ, {'ALLOW_GTM_PUBLISH': 'true'}):
            with self.assertRaisesRegex(e.Problem, 'ALLOW_GTM_CREATE_VERSION'):
                mw.create_version(fx.CLIENT, fx.TEST_WORKSPACE, name='v6', fingerprint='x',
                                  confirm='CREAR VERSION 9', reviewed=True)

    def test_create_version_has_its_own_flag(self):
        self._patch_get()
        def request(url, data=None, headers=None, method=None, **kwargs):
            return {'containerVersion': {'containerVersionId': '6', 'name': data['name']}}
        fp = mw.inspection(fx.CLIENT, fx.TEST_WORKSPACE)['fingerprint']
        with patch.dict(os.environ, {'ALLOW_GTM_CREATE_VERSION': 'true'}), \
             patch.object(e, 'request', side_effect=request):
            out = mw.create_version(fx.CLIENT, fx.TEST_WORKSPACE, name='v6', fingerprint=fp,
                                    confirm='CREAR VERSION 9', reviewed=True)
        self.assertEqual(out['status'], 'VERSION_CREATED')
        self.assertFalse(out['published'])

    def test_authorization_reports_the_two_permissions(self):
        auth = mw.authorization(fx.CLIENT)
        self.assertFalse(auth['create_version'])
        self.assertFalse(auth['publish'])
        with patch.dict(os.environ, {'ALLOW_GTM_CREATE_VERSION': 'true'}):
            auth = mw.authorization(fx.CLIENT)
        self.assertTrue(auth['create_version'])
        self.assertFalse(auth['publish'])


class WorkspaceWriteLog(Base):
    """4. Every workspace write, including a partial one, is persisted."""

    def setUp(self):
        super().setUp()
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'log.sqlite3'
        self.addCleanup(lambda: os.path.exists(self.path) and os.unlink(self.path))

    def db(self):
        d = sqlite3.connect(self.path, timeout=10)
        d.row_factory = sqlite3.Row
        return d

    def rows(self):
        with closing(self.db()) as d,d:
            return [dict(r) for r in d.execute('SELECT * FROM measurement_workspace_writes ORDER BY created')]

    def test_partial_create_is_recorded(self):
        self._patch_get()
        d = mw.draft(fx.CLIENT, self._spec())
        with patch.dict(os.environ, {'ALLOW_GTM_WORKSPACE_WRITE': 'true'}), \
             patch.object(e, 'request', side_effect=lambda *a, **k: {}):
            out = mw.create(fx.CLIENT, self._spec(), fingerprint=d['fingerprint'],
                            confirm=d['confirmation'], reviewed=True, db=self.db)
        self.assertEqual(out['status'], 'REVIEW_REQUIRED')
        rows = self.rows()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['status'], 'REVIEW_REQUIRED')
        self.assertEqual(rows[0]['kind'], 'create')
        self.assertEqual(rows[0]['workspace_id'], fx.TEST_WORKSPACE)
        detail = json.loads(rows[0]['detail'])
        self.assertEqual([x['entity'] for x in detail['created']], ['trigger'])

    def test_create_version_is_recorded_as_applying_then_created(self):
        self._patch_get()
        fp = mw.inspection(fx.CLIENT, fx.TEST_WORKSPACE)['fingerprint']
        def request(url, data=None, headers=None, method=None, **kwargs):
            return {'containerVersion': {'containerVersionId': '6', 'name': data['name']}}
        with patch.dict(os.environ, {'ALLOW_GTM_CREATE_VERSION': 'true'}), \
             patch.object(e, 'request', side_effect=request):
            mw.create_version(fx.CLIENT, fx.TEST_WORKSPACE, name='v6', fingerprint=fp,
                              confirm='CREAR VERSION 9', reviewed=True, db=self.db)
        rows = self.rows()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['kind'], 'create_version')
        self.assertEqual(rows[0]['status'], 'VERSION_CREATED')
        self.assertEqual(json.loads(rows[0]['detail'])['version_id'], '6')

    def test_blocked_gate_records_nothing(self):
        self._patch_get()
        d = mw.draft(fx.CLIENT, self._spec())
        with self.assertRaises(e.Problem):
            mw.create(fx.CLIENT, self._spec(), fingerprint=d['fingerprint'],
                      confirm=d['confirmation'], reviewed=True, db=self.db)
        with closing(self.db()) as conn,conn:
            tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        if 'measurement_workspace_writes' in tables:
            self.assertEqual(self.rows(), [])

    def test_list_writes_is_scoped_to_the_client(self):
        self._patch_get()
        d = mw.draft(fx.CLIENT, self._spec())
        with patch.dict(os.environ, {'ALLOW_GTM_WORKSPACE_WRITE': 'true'}), \
             patch.object(e, 'request', side_effect=lambda *a, **k: {}):
            mw.create(fx.CLIENT, self._spec(), fingerprint=d['fingerprint'],
                      confirm=d['confirmation'], reviewed=True, db=self.db)
        self.assertEqual(len(mw.list_writes(self.db, fx.CLIENT)), 1)
        with patch.dict(os.environ, {'OTRO_ADS_CUSTOMER_ID': '9999999999'}):
            self.assertEqual(mw.list_writes(self.db, dict(fx.CLIENT, id='otro')), [])


class ProfileSandbox(Base):
    """5. gtm_test_workspace and gtm_test_destination are profile settings."""

    def setUp(self):
        super().setUp()
        from altamira.web import app
        self.app = app
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / 'clients.local.json').write_text(json.dumps([fx.CLIENT]), encoding='utf-8')
        p = patch.object(app, 'ROOT', self.root); p.start(); self.addCleanup(p.stop)
        self.clients = [dict(fx.CLIENT)]
        q = patch.object(e, 'clients', side_effect=lambda: self.clients); q.start(); self.addCleanup(q.stop)

    def _body(self, **over):
        body = {'conversion_lag_days': 3, 'min_clicks': 30,
                'gtm_test_workspace': '9', 'gtm_test_destination': 'G-ABC123'}
        body.update(over)
        return body

    def test_profile_saves_sandbox_settings(self):
        self.app.save_profile(dict(fx.CLIENT), self._body())
        saved = json.loads((self.root / 'clients.local.json').read_text(encoding='utf-8'))
        self.assertEqual(saved[0]['gtm_test_workspace'], '9')
        self.assertEqual(saved[0]['gtm_test_destination'], 'G-ABC123')

    def test_profile_rejects_invalid_sandbox_values(self):
        for bad in ({'gtm_test_workspace': 'nueve'}, {'gtm_test_destination': 'ABC123'},
                    {'gtm_test_workspace': '9', 'gtm_test_destination': 'G-'}):
            with self.assertRaises(e.Problem):
                self.app.save_profile(dict(fx.CLIENT), self._body(**bad))

    def test_profile_exposes_sandbox_settings(self):
        from altamira.ads import optimization as o
        profile = o.profile(dict(fx.CLIENT))
        self.assertEqual(profile['gtm_test_workspace'], fx.TEST_WORKSPACE)
        self.assertEqual(profile['gtm_test_destination'], 'G-ABC123')


class AbsentBidModifier(unittest.TestCase):
    """6. A criterion without bidModifier is read as 1, not as unverifiable."""

    def setUp(self):
        env = patch.dict(os.environ, {'BORJA_ADS_CUSTOMER_ID': '1234567890'})
        env.start(); self.addCleanup(env.stop)

    def test_device_criterion_without_bid_modifier_is_treated_as_one(self):
        from altamira.ads import optimization as o
        from tests.ads.test_campaign_actions import inventory, DEV, act
        from tests.ads.test_search_actions import C2
        client = {**C2, 'geo_ids': ['1', '2']}
        inv = inventory()
        for row in inv['device_config']:
            row['campaignCriterion'].pop('bidModifier', None)
        out = o.build(client, act('set_criterion_bid', DEV, bid_modifier=1.2), inv)
        op = out['operations'][0]['campaignCriterionOperation']['update']
        self.assertEqual(op['bidModifier'], 1.2)
        # The ±20% band is computed from the absent value read as 1.
        with self.assertRaises(e.Problem):
            o.build(client, act('set_criterion_bid', DEV, bid_modifier=1.3), inventory())


class ContinuousIntegration(unittest.TestCase):
    """7. GitHub Actions runs the same verification as the operator."""

    def test_workflow_runs_verify_script(self):
        workflow = e.ROOT / '.github' / 'workflows' / 'verify.yml'
        self.assertTrue(workflow.is_file(), 'Falta .github/workflows/verify.yml')
        text = workflow.read_text(encoding='utf-8')
        self.assertIn('scripts/verify.sh', text)


if __name__ == '__main__':
    unittest.main()
