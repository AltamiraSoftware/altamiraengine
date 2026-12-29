import copy
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from altamira.core import engine as e
from altamira.measurement import measurement_plan as mp
from altamira.measurement import measurement_pilot as pilot

CLIENT = {'id':'fixture', 'domain':'example.com', 'ga4_property':'99', 'gtm_account':'1',
          'gtm_container':'2', 'gsc_site':'sc-domain:example.com'}
REV = 'a' * 40
HASH = 'b' * 64
STREAM = 'properties/99/dataStreams/7'


class PilotTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'pilots.sqlite3'
        env = patch.dict(os.environ, {'FIXTURE_ADS_CUSTOMER_ID':'1234567890'})
        env.start()
        self.addCleanup(env.stop)
        self.ev = {
            'scope':mp.scope(CLIENT),
            'inventory': {
                'gtm':{'published':{'state':'published','version':'8','truncated':False,'tags':[],'triggers':[],'variables':[]}},
                'ga4':{'key_events':{'status':'rows','truncated':False,'rows':[{'eventName':'generate_lead','countingMethod':'ONCE_PER_EVENT'}]},
                       'observed':{'rows':[]}},
            },
            'ga4_stream':{'state':'READ','data':{'state':'MATCHED','stream':STREAM,'measurement_id':'G-ABCD1234'}},
            'ads_conversions':{'state':'READ','data':[]},
            'ads_link':{'state':'READ','data':{'status':'direct_link_found','adsPersonalizationEnabled':False}},
            'auto_tagging':{'state':'READ','data':{'enabled':True}},
            'gsc':{'state':'READ','data':{'state':'MATCHED','configured':CLIENT['gsc_site']}},
            'web':[{'state':'READ','data':{'state':'STATIC_ONLY','gtm_ids':['GTM-ABC1']}}],
        }
        self.rules = []
        self.record = mp.save(self.db, CLIENT, ['generate_lead', 'click_whatsapp'], self.ev)
        d = patch.object(mp, 'discover', side_effect=lambda *a: copy.deepcopy(self.ev))
        a = patch.object(pilot.admin, 'list_rules', side_effect=lambda *a: copy.deepcopy(self.rules))
        d.start(); a.start()
        self.addCleanup(d.stop); self.addCleanup(a.stop)

    def db(self):
        d = sqlite3.connect(self.path)
        d.row_factory = sqlite3.Row
        return d

    def start(self):
        return pilot.start(self.db, CLIENT, self.record['id'], REV, reviewed=True,
                           confirm='INICIAR PILOTO ' + self.record['id'])

    def record_result(self, run, case_id, verdict='PASS', **kw):
        return pilot.record_result(self.db, CLIENT, run['id'], REV, case_id=case_id, verdict=verdict,
                                   artifact_sha256=HASH, reviewed=kw.get('reviewed',True),
                                   confirm=kw.get('confirm',run['confirmation']))

    def test_persistent_and_manual_all_pass_never_certifies(self):
        run = self.start()
        self.assertEqual(run['status'], 'IN_PROGRESS')
        self.assertEqual(run['certification'], 'NOT_CERTIFIED')
        for case in run['cases']:
            result = self.record_result(run, case['id'])
        self.assertEqual(result['status'], 'REVIEWED_NOT_CERTIFIED')
        self.assertEqual(result['certification'], 'NOT_CERTIFIED')
        self.assertTrue(all(x['source']=='OPERATOR_ATTESTATION' for x in result['results']))
        history = pilot.list_pilots(self.db, CLIENT, self.record['id'])
        self.assertEqual(history[0]['status'], 'NOT_REVALIDATED')
        self.assertEqual(len(history[0]['results']), len(run['cases']))
        self.assertIn('generate_lead:business', [x['id'] for x in run['cases']])
        self.assertNotIn('click_whatsapp:business', [x['id'] for x in run['cases']])

    def test_failed_result_immutable_and_does_not_certify(self):
        run = self.start()
        result = self.record_result(run,'privacy','FAIL')
        self.assertEqual(result['status'],'FAILED')
        with self.assertRaises(e.Problem):
            self.record_result(run,'privacy')
        with self.assertRaises(e.Problem):
            self.record_result(run,'arbitrary:email')
        self.assertEqual(pilot.revalidate(self.db,CLIENT,run['id'],REV)['status'],'FAILED')

    def test_drift_persists_even_if_configuration_reverts(self):
        run = self.start()
        self.ev['inventory']['gtm']['published']['version'] = '9'
        result = self.record_result(run,'privacy')
        self.assertEqual(result['status'],'STALE')
        self.assertEqual(result['results'],[])
        self.ev['inventory']['gtm']['published']['version'] = '8'
        self.assertEqual(pilot.revalidate(self.db,CLIENT,run['id'],REV)['status'],'STALE')

    def test_rule_changes_invalidate_while_observations_do_not(self):
        run = self.start()
        self.ev['inventory']['ga4']['observed']['rows'] = [{'event':'generate_lead','eventCount':999}]
        self.assertEqual(pilot.revalidate(self.db,CLIENT,run['id'],REV)['status'],'IN_PROGRESS')
        self.rules = [{'name':STREAM+'/eventCreateRules/1', 'destinationEvent':'generate_lead',
                       'private':'should-not-be-persisted'}]
        self.assertEqual(pilot.revalidate(self.db,CLIENT,run['id'],REV)['status'],'STALE')
        with closing(self.db()) as d:
            raw = str([tuple(r) for r in d.execute('SELECT * FROM measurement_pilots')])
        self.assertNotIn('should-not-be-persisted', raw)

    def test_unavailable_read_blocks_without_invalidating(self):
        run = self.start()
        self.ev['ads_conversions']['state']='UNAVAILABLE'
        result = self.record_result(run,'privacy')
        self.assertEqual(result['status'],'UNVERIFIABLE')
        self.assertEqual(result['results'],[])
        self.ev['ads_conversions']['state']='READ'
        self.assertEqual(self.record_result(run,'privacy')['status'],'IN_PROGRESS')

    def test_scope_and_expiry_and_web_revision(self):
        run = self.start()
        with self.assertRaises(e.Problem):
            pilot.revalidate(self.db,{**CLIENT,'id':'other'},run['id'],REV)
        status = pilot.revalidate(self.db,{**CLIENT,'gtm_container':'3'},run['id'],REV)
        self.assertEqual(status['status'],'STALE_SCOPE')
        self.assertNotIn('snapshot',status)
        self.assertEqual(pilot.revalidate(self.db,CLIENT,run['id'],REV)['status'],'STALE')
        run = self.start()
        self.assertEqual(pilot.revalidate(self.db,CLIENT,run['id'],'c'*40)['status'],'STALE')
        run = self.start()
        with patch.object(pilot,'now',return_value=pilot.now()+timedelta(days=8)):
            self.assertEqual(self.record_result(run,'privacy')['status'],'EXPIRED')

    def test_requires_exact_confirm_and_typed_digest(self):
        with self.assertRaises(e.Problem):
            pilot.start(self.db,CLIENT,self.record['id'],REV,reviewed=False,confirm='INICIAR PILOTO '+self.record['id'])
        run = self.start()
        with self.assertRaises(e.Problem):
            self.record_result(run,'privacy',reviewed=False)
        with self.assertRaises(e.Problem):
            pilot.record_result(self.db,CLIENT,run['id'],REV,case_id='privacy',verdict='PASS',
                                artifact_sha256='patient@example.com',reviewed=True,confirm=run['confirmation'])
        with self.assertRaises(e.Problem):
            pilot.start(self.db,CLIENT,self.record['id'],'unverified',reviewed=True,confirm='INICIAR PILOTO '+self.record['id'])

    def test_runtime_capture_bound_to_pilot_and_immutable(self):
        from altamira.measurement import measurement_runtime as runner
        from tests.measurement.test_measurement_runtime import PROFILE
        run=self.start()
        report={'status':'PASS','source':'OFFLINE_BROWSER_CAPTURE','certification':'NOT_CERTIFIED',
                'google_receipt':'NOT_TESTED','business_backend':'MOCKED','event':'generate_lead'}
        with patch.object(runner,'run_bundle',return_value=report) as capture:
            with self.assertRaises(e.Problem):
                pilot.run_runtime(self.db,CLIENT,run['id'],REV,'generate_lead','fixture',PROFILE,confirm='wrong')
            with self.assertRaises(e.Problem):
                pilot.run_runtime(self.db,CLIENT,run['id'],REV,'appointment_booked','fixture',PROFILE,confirm='CAPTURAR PILOTO '+run['id'])
            capture.assert_not_called()
            result=pilot.run_runtime(self.db,CLIENT,run['id'],REV,'generate_lead','fixture',PROFILE,confirm='CAPTURAR PILOTO '+run['id'])
            self.assertEqual(result['runtime'][0]['report'],report)
            self.assertEqual(result['certification'],'NOT_CERTIFIED')
            self.assertEqual(result['results'],[])
            self.assertEqual(result['status'],'IN_PROGRESS')
            capture.assert_called_once_with('fixture',PROFILE,'generate_lead','G-ABCD1234',chromium_path=None)
            with self.assertRaises(e.Problem):
                pilot.run_runtime(self.db,CLIENT,run['id'],REV,'generate_lead','fixture',PROFILE,confirm='CAPTURAR PILOTO '+run['id'])
        history=pilot.list_pilots(self.db,CLIENT,self.record['id'])
        self.assertEqual(history[0]['runtime'][0]['report_sha256'],pilot.mw.digest(report))

    def test_runtime_drift_after_capture_prevents_persistence(self):
        from altamira.measurement import measurement_runtime as runner
        from tests.measurement.test_measurement_runtime import PROFILE
        run=self.start()
        def change(*a,**kw):
            self.ev['inventory']['gtm']['published']['version']='9'
            return {'status':'PASS','source':'OFFLINE_BROWSER_CAPTURE'}
        with patch.object(runner,'run_bundle',side_effect=change):
            result=pilot.run_runtime(self.db,CLIENT,run['id'],REV,'generate_lead','fixture',PROFILE,confirm='CAPTURAR PILOTO '+run['id'])
        self.assertEqual(result['status'],'STALE')
        self.assertEqual(result['runtime'],[])

    def test_runtime_failure_is_visible_without_attestation(self):
        from altamira.measurement import measurement_runtime as runner
        from tests.measurement.test_measurement_runtime import PROFILE
        run=self.start()
        with patch.object(runner,'run_bundle',return_value={'status':'FAIL','source':'OFFLINE_BROWSER_CAPTURE'}):
            result=pilot.run_runtime(self.db,CLIENT,run['id'],REV,'generate_lead','fixture',PROFILE,confirm='CAPTURAR PILOTO '+run['id'])
        self.assertEqual(result['status'],'FAILED')
        self.assertEqual(result['certification'],'NOT_CERTIFIED')

    def test_ambiguous_or_incomplete_capture_blocks_start(self):
        self.ev['inventory']['gtm']['published']['truncated']=True
        with self.assertRaises(e.Problem): self.start()
        self.ev['inventory']['gtm']['published']['truncated']=False
        self.ev['ga4_stream']['data']['stream']='properties/98/dataStreams/7'
        with self.assertRaises(e.Problem): self.start()
        self.ev['ga4_stream']['data']['stream']=STREAM
        self.ev['ads_conversions']['data']=[{'resource_name':'x','primary_for_goal':True}]*200
        with self.assertRaises(e.Problem): self.start()
