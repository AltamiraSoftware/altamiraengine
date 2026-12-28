"""HTTP surface for the Medición inventory, workspace draft and GA4 candidate."""
import copy
import os
import unittest
from unittest.mock import patch

from altamira.core import engine as e
from altamira.measurement import measurement as api
from altamira.web import app
from tests.support import measurement_fixtures as fx
from tests.evidence import test_context_integration as integration


class MeasurementHTTP(unittest.TestCase):
    def setUp(self):
        self.fx = integration.ContextHTTP(); self.fx.setUp(); self.addCleanup(self.fx.tearDown)
        self.c = self.fx.clients[0]
        self.c.update(ga4_property=fx.PROPERTY, gtm_account=fx.ACCOUNT, gtm_container=fx.CONTAINER,
                      gtm_test_workspace=fx.TEST_WORKSPACE, gtm_test_destination='G-ABC123')

    def _patches(self, **kw):
        return (patch.object(api, 'get', side_effect=lambda url: fx.gtm_get(url, **kw)),
                patch.object(e, 'request', side_effect=fx.ga4_request),
                patch.object(e, 'report', return_value=copy.deepcopy(fx.ADS_ACTIONS)),
                patch.object(e, 'token', return_value='fixture'))

    def test_inventory_endpoint_is_read_only_and_composed(self):
        get, request, report, token = self._patches()
        with get, request, report, token:
            status, data = self.fx.req('/api/measurement/inventory?client=daniela&days=30')
        self.assertEqual(status, 200, data)
        self.assertEqual(data['gtm']['published']['version'], '5')
        self.assertEqual(len(data['diagnostic_chain']['steps']), 7)
        self.assertEqual(data['ga4']['observed']['status'], 'rows')
        self.assertIn('local_drafts', data)

    def test_inventory_isolated_per_client(self):
        get, request, report, token = self._patches()
        with get, request, report, token:
            status, data = self.fx.req('/api/measurement/inventory?client=borja&days=30')
        self.assertEqual(status, 200, data)
        self.assertIsNone(data['gtm']['published'])
        self.assertIn('config', data['gtm']['errors'])

    def test_workspace_draft_over_http_never_writes(self):
        get, request, report, token = self._patches()
        with get, request, report, token:
            status, data = self.fx.req('/api/measurement/workspace/draft',
                                       {'workspace_id': fx.TEST_WORKSPACE, 'tag_name': 'GA4 - lead_form_success',
                                        'signal_event': 'lead_form_success', 'ga4_event_name': 'lead_form_success'})
        self.assertEqual(status, 200, data)
        self.assertEqual(data['status'], 'DRAFT')
        self.assertEqual(data['confirmation'], 'CREAR EN WORKSPACE 9')

    def test_workspace_create_is_blocked_without_permission(self):
        get, request, report, token = self._patches()
        with patch.dict(os.environ, {'ALLOW_GTM_WORKSPACE_WRITE': 'false'}), \
             get, request, report, token:
            status, data = self.fx.req('/api/measurement/workspace/create',
                                       {'workspace_id': fx.TEST_WORKSPACE, 'tag_name': 'GA4 - lead_form_success',
                                        'signal_event': 'lead_form_success', 'ga4_event_name': 'lead_form_success',
                                        'fingerprint': 'x', 'confirm': 'CREAR EN WORKSPACE 9', 'reviewed': True})
        self.assertEqual(status, 400, data)
        self.assertIn('ALLOW_GTM_WORKSPACE_WRITE', data['error'])

    def test_workspace_authorization_defaults_off(self):
        with patch.dict(os.environ, {'ALLOW_GTM_WORKSPACE_WRITE': 'false', 'ALLOW_GTM_PUBLISH': 'false'}):
            status, data = self.fx.req('/api/measurement/workspace/authorization?client=daniela')
        self.assertEqual(status, 200, data)
        self.assertFalse(data['workspace_write'])
        self.assertFalse(data['publish'])

    def test_candidate_endpoint(self):
        get, request, report, token = self._patches()
        observed = copy.deepcopy(fx.GA4_OBSERVED)
        observed['rows'] = [{'dimensionValues': [{'value': 'generate_lead'}], 'metricValues': [{'value': '4'}, {'value': '0'}]}]
        with get, patch.object(e, 'request', side_effect=lambda *a, **k: observed), report, token:
            status, data = self.fx.req('/api/measurement/candidate?client=daniela&event=generate_lead')
        self.assertEqual(status, 200, data)
        self.assertEqual(data['state'], 'candidate')
        self.assertEqual(data['observed_count'], 4)

    def test_pilot_http_requires_operator_review_and_is_client_scoped(self):
        from altamira.measurement import measurement_plan as mp
        from altamira.measurement import measurement_pilot as pilot
        ev={'scope':mp.scope(self.c),'inventory':{}}
        plan=mp.save(app.db,self.c,['generate_lead'],ev)
        body={'plan_id':plan['id'],'web_revision':'a'*40,'reviewed':True,'confirm':'INICIAR PILOTO '+plan['id']}
        snap={'fingerprint':'b'*64,'gtm_version':'5','stream':'properties/1/dataStreams/2',
              'measurement_id':'G-ABCD1234','web_revision_declared':'a'*40}
        with patch.object(pilot,'capture',return_value=snap) as capture:
            self.assertEqual(self.fx.req('/api/measurement/pilot/start',body,authorized=False)[0],400)
            self.assertEqual(self.fx.req('/api/measurement/pilot/start',{**body,'reviewed':False})[0],400)
            capture.assert_not_called()
            status,data=self.fx.req('/api/measurement/pilot/start',body)
            self.assertEqual(status,200,data)
            self.assertEqual(data['certification'],'NOT_CERTIFIED')
            ident=data['id']
            result_body={'id':ident,'web_revision':'a'*40,'case_id':'privacy','verdict':'PASS',
                         'artifact_sha256':'c'*64,'reviewed':True,'confirm':data['confirmation']}
            self.assertEqual(self.fx.req('/api/measurement/pilot/result',result_body,client='borja')[0],400)
            status,out=self.fx.req('/api/measurement/pilot/result',result_body)
            self.assertEqual(status,200,out)
            self.assertEqual(out['results'][0]['source'],'OPERATOR_ATTESTATION')
            self.assertEqual(self.fx.req('/api/measurement/pilot/result',result_body)[0],400)
            status,out=self.fx.req('/api/measurement/pilots?client=daniela&plan_id='+plan['id'])
            self.assertEqual(status,200,out)
            self.assertEqual(out['items'][0]['status'],'NOT_REVALIDATED')
            self.assertEqual(self.fx.req('/api/measurement/pilots?client=borja&plan_id='+plan['id'])[0],400)

    def test_workspace_inspection_requires_workspace(self):
        get, request, report, token = self._patches()
        with get, request, report, token:
            status, data = self.fx.req('/api/measurement/workspace/inspection', {'workspace_id': 'abc'})
        self.assertEqual(status, 400, data)


if __name__ == '__main__':
    unittest.main()
