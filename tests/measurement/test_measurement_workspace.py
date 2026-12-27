"""B2 guided GTM workspace editor: draft, duplicates, destination, gated ordered creation."""
import copy
import os
import unittest
from unittest.mock import patch

from altamira.core import engine as e
from altamira.measurement import measurement as api
from altamira.measurement import measurement_workspace as mw
from tests.support import measurement_fixtures as fx


def workspace_state():
    return {'tags': [], 'triggers': [], 'variables': []}


class WorkspaceUnit(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {'DANIELA_ADS_CUSTOMER_ID': fx.CID}, clear=False)
        self.env.start(); self.addCleanup(self.env.stop)
        os.environ.pop('ALLOW_GTM_WORKSPACE_WRITE', None)
        os.environ.pop('ALLOW_GTM_PUBLISH', None)
        self.token = patch.object(e, 'token', return_value='fixture')
        self.token.start(); self.addCleanup(self.token.stop)

    def _spec(self, **over):
        spec = {'kind': 'ga4_event_from_success', 'workspace_id': fx.TEST_WORKSPACE,
                'tag_name': 'GA4 - lead_form_success', 'event_name': 'lead_form_success'}
        spec.update(over)
        return spec

    def _patch_get(self, **kw):
        p = patch.object(api, 'get', side_effect=lambda url: fx.gtm_get(url, **kw))
        p.start(); self.addCleanup(p.stop)

    def test_draft_reuses_google_tag_and_trigger_present_in_the_workspace(self):
        # Only a trigger that exists in the destination workspace can be reused;
        # the published copy of the same event is not eligible (see Phase 0 test).
        workspace = {'workspaceId': fx.TEST_WORKSPACE, 'name': 'Prueba medición', 'tag': [], 'variable': [],
                     'trigger': [{'triggerId': '55', 'name': 'lead_form_success', 'type': 'customEvent',
                                  'parameter': [{'type': 'TEMPLATE', 'key': 'eventName', 'value': 'lead_form_success'}]}]}
        self._patch_get(workspace=workspace)
        d = mw.draft(fx.CLIENT, self._spec())
        self.assertEqual(d['status'], 'DRAFT')
        self.assertEqual(d['confirmation'], 'CREAR EN WORKSPACE 9')
        self.assertEqual([x['entity'] for x in d['create']], ['tag'])
        self.assertEqual({x['entity'] for x in d['reuse']}, {'tag', 'trigger'})
        self.assertEqual(d['destination']['id'], 'G-ABC123')
        self.assertEqual(d['destination_resolution']['status'], 'ok')

    def test_draft_blocks_duplicate_event(self):
        self._patch_get(published_version=fx.published('lead_form_success'))
        d = mw.draft(fx.CLIENT, self._spec())
        self.assertEqual(d['status'], 'BLOCKED')
        self.assertTrue(any('Ya existe' in c for c in d['conflicts']))

    def test_draft_separates_signal_and_ga4_event(self):
        self._patch_get()
        d = mw.draft(fx.CLIENT, self._spec(tag_name='GA4 - generate_lead', signal_event='lead_form_success',
                                           ga4_event_name='generate_lead'))
        self.assertEqual(d['status'], 'DRAFT')
        self.assertEqual(d['signal_event'], 'lead_form_success')
        self.assertEqual(d['ga4_event_name'], 'generate_lead')
        tag = next(x for x in d['create'] if x['entity'] == 'tag')
        self.assertEqual(tag['event_name'], 'generate_lead')
        self.assertEqual(tag['destination'], 'G-ABC123')

    def test_draft_requires_declared_test_workspace(self):
        client = {k: v for k, v in fx.CLIENT.items() if k != 'gtm_test_workspace'}
        self._patch_get()
        with self.assertRaises(e.Problem):
            mw.draft(client, self._spec())
        with self.assertRaises(e.Problem):
            mw.draft(fx.CLIENT, self._spec(workspace_id='8'))

    def test_direct_create_cannot_bypass_workspace_allowlist(self):
        self._patch_get()
        with patch.dict(os.environ, {'ALLOW_GTM_WORKSPACE_WRITE': 'true'}):
            with self.assertRaises(e.Problem):
                mw.create(fx.CLIENT, self._spec(workspace_id='8'), fingerprint='x', confirm='CREAR EN WORKSPACE 8', reviewed=True)

    def test_draft_blocks_when_no_compatible_gtm_resource_remains(self):
        version = copy.deepcopy(fx.PUBLISHED)
        version['tag'] = [t for t in version['tag'] if t.get('type') != 'googtag']
        version['variable'] = [v for v in version['variable'] if v.get('type') != 'c']
        self._patch_get(published_version=version)
        d = mw.draft(fx.CLIENT, self._spec())
        self.assertEqual(d['status'], 'BLOCKED')
        self.assertTrue(any('etiqueta de Google' in c for c in d['conflicts']))
        # The Measurement ID still comes from the property's own web stream.
        self.assertEqual(d['destination']['id'], 'G-ABC123')

    def test_draft_blocks_when_ga4_web_stream_is_missing(self):
        self._patch_get(streams={'dataStreams': []})
        d = mw.draft(fx.CLIENT, self._spec())
        self.assertEqual(d['status'], 'BLOCKED')
        self.assertTrue(any('Measurement ID' in c for c in d['conflicts']))

    def test_draft_blocks_when_destination_differs_from_authorized(self):
        client = dict(fx.CLIENT, gtm_test_destination='G-OTHER99')
        self._patch_get()
        d = mw.draft(client, self._spec())
        self.assertEqual(d['status'], 'BLOCKED')
        self.assertTrue(any('no coincide' in c for c in d['conflicts']))

    def test_draft_rejects_personal_like_event_names(self):
        self._patch_get()
        for bad in ('Lead Form', 'lead-form', 'nombre apellido', 'A' * 60):
            with self.assertRaises(e.Problem):
                mw.draft(fx.CLIENT, self._spec(ga4_event_name=bad))

    def test_draft_is_pure_and_never_writes(self):
        self._patch_get()
        with patch.object(e, 'request', side_effect=AssertionError('draft must not write')):
            mw.draft(fx.CLIENT, self._spec())

    def test_create_disabled_by_default(self):
        self._patch_get()
        d = mw.draft(fx.CLIENT, self._spec())
        with self.assertRaisesRegex(e.Problem, 'ALLOW_GTM_WORKSPACE_WRITE'):
            mw.create(fx.CLIENT, self._spec(), fingerprint=d['fingerprint'], confirm=d['confirmation'], reviewed=True)

    def test_create_gated_and_ordered_when_trigger_missing(self):
        version = copy.deepcopy(fx.PUBLISHED)
        version['trigger'] = [t for t in version['trigger'] if t['triggerId'] != '2']
        state = workspace_state()
        def ws(): return {'workspaceId': fx.TEST_WORKSPACE, 'name': 'Prueba medición',
                          'tag': state['tags'], 'trigger': state['triggers'], 'variable': state['variables']}
        posts = []
        def request(url, data=None, headers=None, method=None, **kwargs):
            posts.append((url, method, data))
            if url.endswith('/triggers'):
                state['triggers'].append({'triggerId': '30', 'name': data['name'], 'type': data['type'],
                                          'parameter': data.get('parameter', [])})
            elif url.endswith('/tags'):
                state['tags'].append({'tagId': '40', 'name': data['name'], 'type': data['type'],
                                      'firingTriggerId': data.get('firingTriggerId', []),
                                      'parameter': data.get('parameter', [])})
            return {}
        with patch.dict(os.environ, {'ALLOW_GTM_WORKSPACE_WRITE': 'true'}), \
             patch.object(api, 'get', side_effect=lambda url: fx.gtm_get(url, published_version=version, workspace=ws())), \
             patch.object(e, 'request', side_effect=request):
            d = mw.draft(fx.CLIENT, self._spec())
            self.assertEqual([x['entity'] for x in d['create']], ['trigger', 'tag'])
            out = mw.create(fx.CLIENT, self._spec(), fingerprint=d['fingerprint'], confirm=d['confirmation'], reviewed=True)
        self.assertEqual(out['status'], 'CREATED')
        self.assertEqual([p[0].rsplit('/', 1)[-1] for p in posts], ['triggers', 'tags'])
        self.assertTrue(all(p[1] == 'POST' for p in posts))
        self.assertEqual(posts[1][2]['firingTriggerId'], ['30'])
        params = {p['key']: p['value'] for p in posts[1][2]['parameter']}
        self.assertEqual(params['eventName'], 'lead_form_success')
        self.assertEqual(params['measurementIdOverride'], 'G-ABC123')
        self.assertEqual(out['verified']['destination'], 'G-ABC123')

    def test_create_requires_exact_confirmation_and_review(self):
        self._patch_get()
        d = mw.draft(fx.CLIENT, self._spec())
        with patch.dict(os.environ, {'ALLOW_GTM_WORKSPACE_WRITE': 'true'}):
            with self.assertRaises(e.Problem):
                mw.create(fx.CLIENT, self._spec(), fingerprint=d['fingerprint'], confirm='nope', reviewed=True)
            with self.assertRaises(e.Problem):
                mw.create(fx.CLIENT, self._spec(), fingerprint=d['fingerprint'], confirm=d['confirmation'], reviewed=False)
            with self.assertRaises(e.Problem):
                mw.create(fx.CLIENT, self._spec(), fingerprint='stale', confirm=d['confirmation'], reviewed=True)

    def test_create_partial_failure_reports_created(self):
        self._patch_get()
        d = mw.draft(fx.CLIENT, self._spec())
        with patch.dict(os.environ, {'ALLOW_GTM_WORKSPACE_WRITE': 'true'}), \
             patch.object(e, 'request', side_effect=lambda *a, **k: {}):
            out = mw.create(fx.CLIENT, self._spec(), fingerprint=d['fingerprint'], confirm=d['confirmation'], reviewed=True)
        self.assertEqual(out['status'], 'REVIEW_REQUIRED')
        # The trigger is created in this workspace first (the published copy is not
        # reused), so a failed re-read leaves exactly that entity created.
        self.assertEqual([x['entity'] for x in out['created']], ['trigger'])

    def test_inspection_reports_missing_trigger(self):
        workspace = {'workspaceId': fx.TEST_WORKSPACE, 'name': 'Prueba',
                     'tag': [{'tagId': '50', 'name': 'GA4 - lead', 'type': 'gaawe', 'firingTriggerId': ['999'],
                              'parameter': [{'key': 'eventName', 'value': 'lead_form_success'}]}],
                     'trigger': [], 'variable': []}
        self._patch_get(workspace=workspace)
        out = mw.inspection(fx.CLIENT, fx.TEST_WORKSPACE)
        self.assertTrue(any('inexistente' in c for c in out['conflicts']))
        self.assertIn('fingerprint', out)

    def test_create_version_is_separate_and_consumes_workspace(self):
        self._patch_get()
        with self.assertRaisesRegex(e.Problem, 'ALLOW_GTM_CREATE_VERSION'):
            mw.create_version(fx.CLIENT, fx.TEST_WORKSPACE, name='v6', fingerprint='x',
                              confirm='CREAR VERSION 9', reviewed=True)
        captured = {}
        def request(url, data=None, headers=None, method=None, **kwargs):
            captured['url'] = url; captured['data'] = data
            return {'containerVersion': {'containerVersionId': '6', 'name': data['name']}}
        with patch.dict(os.environ, {'ALLOW_GTM_CREATE_VERSION': 'true'}), patch.object(e, 'request', side_effect=request):
            with self.assertRaises(e.Problem):
                mw.create_version(fx.CLIENT, fx.TEST_WORKSPACE, name='v6', fingerprint='x',
                                  confirm='wrong', reviewed=True)
            with self.assertRaises(e.Problem):
                mw.create_version(fx.CLIENT, fx.TEST_WORKSPACE, name='v6', fingerprint='stale',
                                  confirm='CREAR VERSION 9', reviewed=True)
            with self.assertRaises(e.Problem):
                mw.create_version(fx.CLIENT, '8', name='v6', fingerprint='x',
                                  confirm='CREAR VERSION 8', reviewed=True)
            fp = mw.inspection(fx.CLIENT, fx.TEST_WORKSPACE)['fingerprint']
            out = mw.create_version(fx.CLIENT, fx.TEST_WORKSPACE, name='v6', fingerprint=fp,
                                    confirm='CREAR VERSION 9', reviewed=True)
        self.assertEqual(out['status'], 'VERSION_CREATED')
        self.assertEqual(out['version_id'], '6')
        self.assertTrue(captured['url'].endswith('/workspaces/9:create_version'))

    def test_authorization_defaults_off(self):
        auth = mw.authorization(fx.CLIENT)
        self.assertFalse(auth['workspace_write'])
        self.assertFalse(auth['publish'])
        self.assertEqual(auth['test_workspace'], fx.TEST_WORKSPACE)
        self.assertEqual(auth['test_destination'], 'G-ABC123')


if __name__ == '__main__':
    unittest.main()
