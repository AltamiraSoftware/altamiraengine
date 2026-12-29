"""B1 read-only inventory: provider-independent, isolated and non-leaking."""
import copy
import json
import os
import unittest
from unittest.mock import patch

from altamira.core import engine as e
from altamira.measurement import measurement as api
from altamira.measurement import measurement_inventory as mi
from tests.support import measurement_fixtures as fx


class InventoryUnit(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {'DANIELA_ADS_CUSTOMER_ID': fx.CID})
        self.env.start(); self.addCleanup(self.env.stop)
        self.get = patch.object(api, 'get', side_effect=fx.gtm_get)
        self.get.start(); self.addCleanup(self.get.stop)
        self.request = patch.object(e, 'request', side_effect=fx.ga4_request)
        self.request.start(); self.addCleanup(self.request.stop)
        self.report = patch.object(e, 'report', return_value=copy.deepcopy(fx.ADS_ACTIONS))
        self.report.start(); self.addCleanup(self.report.stop)
        self.token = patch.object(e, 'token', return_value='fixture')
        self.token.start(); self.addCleanup(self.token.stop)

    def test_published_inventory_has_relations_and_allowlisted_metadata(self):
        pub = mi.gtm_published(fx.CLIENT)
        self.assertEqual(pub['state'], 'published')
        self.assertEqual(pub['version'], '5')
        names = {t['name'] for t in pub['tags']}
        self.assertIn('GA4 - page_view', names)
        triggers = {t['triggerId']: t for t in pub['triggers']}
        self.assertEqual(triggers['2']['event_name'], 'lead_form_success')
        tag = next(t for t in pub['tags'] if t['tagId'] == '11')
        self.assertEqual(tag['firingTriggerId'], ['1'])
        self.assertEqual(tag['event_name'], 'page_view')
        # The measurement destination (G-…) is exposed; custom code and secret
        # parameter values are not.
        config = next(t for t in pub['tags'] if t['tagId'] == '10')
        self.assertEqual(config['measurement_id'], 'G-ABC123')
        blob = json.dumps(pub, ensure_ascii=False)
        self.assertNotIn('PRIVATE-DL-KEY', blob)

    def test_published_version_and_contents_use_one_response(self):
        with patch.object(api,'get', return_value=copy.deepcopy(fx.PUBLISHED)) as get:
            result=mi.gtm_published(fx.CLIENT)
        get.assert_called_once()
        self.assertEqual(result['version'],fx.PUBLISHED['containerVersionId'])
        with patch.object(api,'get',return_value={'tag':[]}):
            with self.assertRaises(e.Problem):
                mi.gtm_published(fx.CLIENT)

    def test_referenced_variables_are_names_only(self):
        version = copy.deepcopy(fx.PUBLISHED)
        version['tag'].append({'tagId': '13', 'name': 'GA4 - lead', 'type': 'gaawe', 'firingTriggerId': ['2'],
                               'parameter': [{'key': 'eventName', 'value': 'generate_lead'},
                                             {'key': 'measurementIdOverride', 'value': '{{GA4 - Measurement ID}}'},
                                             {'key': 'x', 'value': '{{No Existe}}'}]})
        with patch.object(api, 'get', side_effect=lambda url: fx.gtm_get(url, published_version=version)):
            pub = mi.gtm_published(fx.CLIENT)
        tag = next(t for t in pub['tags'] if t['tagId'] == '13')
        self.assertEqual(tag['referenced_variables'], ['GA4 - Measurement ID'])
        self.assertNotIn('No Existe', json.dumps(pub))

    def test_workspaces_are_unpublished_state_with_contents(self):
        ws = mi.gtm_workspaces(fx.CLIENT)
        self.assertEqual(ws['state'], 'workspace')
        self.assertEqual(ws['rows'][0]['workspace_id'], fx.TEST_WORKSPACE)
        self.assertEqual(ws['rows'][0]['state'], 'workspace')
        self.assertEqual(ws['rows'][0]['counts'], {'tags': 0, 'triggers': 0, 'variables': 0})

    def test_ga4_observed_distinguishes_zero_no_rows_and_error(self):
        rows = mi.ga4_observed(fx.CLIENT, 30)
        self.assertEqual(rows['status'], 'rows')
        self.assertEqual({r['event'] for r in rows['rows']}, {'page_view', 'lead_form_success', 'false'})
        zero = copy.deepcopy(fx.GA4_OBSERVED)
        for r in zero['rows']:
            r['metricValues'] = [{'value': '0'}, {'value': '0'}]
        with patch.object(e, 'request', side_effect=lambda *a, **k: zero):
            self.assertEqual(mi.ga4_observed(fx.CLIENT, 30)['status'], 'zero')
        empty = copy.deepcopy(fx.GA4_OBSERVED); empty['rows'] = []; empty['rowCount'] = 0
        with patch.object(e, 'request', side_effect=lambda *a, **k: empty):
            self.assertEqual(mi.ga4_observed(fx.CLIENT, 30)['status'], 'no_rows')
        with patch.object(e, 'request', side_effect=e.Problem('scope insuficiente')):
            out = mi.ga4_observed(fx.CLIENT, 30)
        self.assertEqual(out['status'], 'error')
        self.assertIn('scope', out['detail'])

    def test_key_events_and_ads_actions_are_separate(self):
        keys = mi.ga4_key_events(fx.CLIENT)
        self.assertEqual(keys['status'], 'rows')
        self.assertEqual(keys['rows'][0]['eventName'], 'form_submit')
        ads = mi.ads_conversion_actions(fx.CLIENT)
        self.assertEqual([a['name'] for a in ads['rows']], ['form_submit', 'page_view'])

    def test_diagnostic_chain_reports_each_step(self):
        version = copy.deepcopy(fx.PUBLISHED)
        version['tag'].append({'tagId': '14', 'name': 'GA4 - generate_lead', 'type': 'gaawe', 'firingTriggerId': ['2'],
                               'parameter': [{'key': 'eventName', 'value': 'generate_lead'},
                                             {'key': 'measurementIdOverride', 'value': '{{GA4 - Measurement ID}}'}]})
        observed = copy.deepcopy(fx.GA4_OBSERVED)
        observed['rows'].append({'dimensionValues': [{'value': 'generate_lead'}], 'metricValues': [{'value': '9'}, {'value': '0'}]})
        with patch.object(api, 'get', side_effect=lambda url: fx.gtm_get(url, published_version=version)), \
             patch.object(e, 'request', side_effect=lambda *a, **k: observed):
            inv = mi.inventory(fx.CLIENT, 30)
        steps = {s['key']: s for s in inv['diagnostic_chain']['steps']}
        self.assertEqual(steps['web_signal']['state'], 'pendiente')
        self.assertEqual(steps['trigger']['state'], 'comprobado')
        self.assertEqual(steps['tag']['state'], 'comprobado')
        self.assertEqual(steps['destination']['state'], 'comprobado')
        self.assertEqual(steps['observed']['state'], 'comprobado')
        self.assertEqual(steps['key_event']['state'], 'pendiente')
        # Primary Ads action is form_submit; the observed events do not include it,
        # so correspondence (and therefore attribution) is not demonstrated.
        self.assertEqual(steps['ads_action']['state'], 'conflicto')
        self.assertTrue(all(s['state'] in ('comprobado', 'pendiente', 'conflicto') for s in inv['diagnostic_chain']['steps']))

    def test_inventory_marks_conflict_when_event_not_observed(self):
        inv = mi.inventory(fx.CLIENT, 30)
        steps = {s['key']: s for s in inv['diagnostic_chain']['steps']}
        # fixture observes lead_form_success but not generate_lead.
        self.assertEqual(steps['observed']['state'], 'conflicto')

    def test_inventory_composes_states_and_local_drafts(self):
        drafts = [{'id': 'a', 'kind': 'ga4_key_event', 'value': 'generate_lead', 'status': 'VALIDATED', 'created': 'x'}]
        inv = mi.inventory(fx.CLIENT, 30, drafts=drafts)
        self.assertEqual(inv['states']['published'], 'Versión publicada')
        self.assertEqual(inv['local_drafts'][0]['status'], 'VALIDATED')
        self.assertIn('diagnostic_chain', inv)

    def test_client_isolation_and_missing_config(self):
        other = {'id': 'borja', 'name': 'Fixture Borja', 'domain': 'other.example.com'}
        inv = mi.inventory(other, 30)
        self.assertEqual(inv['gtm']['published'], None)
        self.assertIn('config', inv['gtm']['errors'])
        self.assertEqual(inv['ga4']['observed']['status'], 'error')

    def test_inventory_output_never_leaks_secret_values(self):
        inv = mi.inventory(fx.CLIENT, 30)
        blob = json.dumps(inv, ensure_ascii=False)
        # The public measurement destination is shown by design; secrets are not.
        self.assertIn('G-ABC123', blob)
        self.assertNotIn('PRIVATE-DL-KEY', blob)

    def test_chain_does_not_cross_workspaces_or_accredit_unpublished(self):
        # Trigger lives only in an unpublished workspace; published has nothing.
        version = copy.deepcopy(fx.PUBLISHED)
        version['trigger'] = [t for t in version['trigger'] if t['triggerId'] != '2']
        ws = {'workspaceId': fx.TEST_WORKSPACE, 'name': 'Prueba medición', 'state': 'workspace',
              'tags': [{'tagId': '60', 'name': 'GA4 - lead', 'type': 'gaawe', 'firingTriggerId': ['2'],
                        'event_name': 'lead_form_success', 'measurement_id': None, 'paused': False}],
              'triggers': [{'triggerId': '2', 'name': 'lead_form_success', 'type': 'customEvent',
                            'event_name': 'lead_form_success'}],
              'variables': []}
        with patch.object(api, 'get', side_effect=lambda url: fx.gtm_get(url, published_version=version)):
            inv = mi.inventory(fx.CLIENT, 30)
            # Inject a workspace snapshot by calling the chain directly with mixed sources.
            gtm = dict(inv['gtm']); gtm['workspaces'] = {'rows': [ws]}
            mixed = mi.diagnostic_chain(gtm, inv['ga4'], inv['ads'])
        steps = {s['key']: s for s in mixed['steps']}
        self.assertEqual(steps['trigger']['state'], 'pendiente')
        self.assertIn('sin publicar', steps['trigger']['detail'])
        self.assertEqual(steps['tag']['state'], 'pendiente')

    def test_variable_reference_does_not_prove_destination(self):
        version = copy.deepcopy(fx.PUBLISHED)
        version['tag'] = [t for t in version['tag'] if t.get('type') != 'googtag']
        version['tag'].append({'tagId': '70', 'name': 'GA4 - lead', 'type': 'gaawe', 'firingTriggerId': ['2'],
                               'parameter': [{'key': 'eventName', 'value': 'lead_form_success'},
                                             {'key': 'measurementIdOverride', 'value': '{{GA4 - Measurement ID}}'}]})
        with patch.object(api, 'get', side_effect=lambda url: fx.gtm_get(url, published_version=version)):
            inv = mi.inventory(fx.CLIENT, 30)
        steps = {s['key']: s for s in inv['diagnostic_chain']['steps']}
        self.assertEqual(steps['destination']['state'], 'pendiente')
        self.assertIn('variable referenciada', steps['destination']['detail'])

    def test_chain_matches_primary_action_to_observed_event(self):
        version = copy.deepcopy(fx.PUBLISHED)
        version['tag'].append({'tagId': '71', 'name': 'GA4 - form_submit', 'type': 'gaawe', 'firingTriggerId': ['2'],
                               'parameter': [{'key': 'eventName', 'value': 'lead_form_success'},
                                             {'key': 'measurementIdOverride', 'value': 'G-ABC123'}]})
        observed = copy.deepcopy(fx.GA4_OBSERVED)
        observed['rows'].append({'dimensionValues': [{'value': 'form_submit'}], 'metricValues': [{'value': '4'}, {'value': '4'}]})
        with patch.object(api, 'get', side_effect=lambda url: fx.gtm_get(url, published_version=version)), \
             patch.object(e, 'request', side_effect=lambda *a, **k: observed):
            inv = mi.inventory(fx.CLIENT, 30)
        steps = {s['key']: s for s in inv['diagnostic_chain']['steps']}
        self.assertEqual(steps['destination']['state'], 'pendiente')
        # A base tag does not resolve the destination of an ambiguous event chain.
        # The imported action is form_submit, not the target generate_lead.
        # A same-name observation must not certify a different conversion.
        self.assertEqual(steps['ads_action']['state'], 'conflicto')

    def test_missing_ads_does_not_block_gtm_and_ga4(self):
        os.environ.pop('DANIELA_ADS_CUSTOMER_ID', None)
        with patch.object(e, 'report', side_effect=e.Problem('Google Ads no configurado para este cliente')):
            inv = mi.inventory(fx.CLIENT, 30)
        self.assertEqual(inv['ads']['status'], 'error')
        self.assertEqual(inv['gtm']['published']['state'], 'published')
        self.assertEqual(inv['ga4']['observed']['status'], 'rows')
        steps = {s['key']: s for s in inv['diagnostic_chain']['steps']}
        self.assertEqual(steps['ads_action']['state'], 'pendiente')


if __name__ == '__main__':
    unittest.main()
