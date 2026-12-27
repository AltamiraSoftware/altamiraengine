"""Synthetic-only tests for SEO, SEM, measurement and scheduled review phases."""
from datetime import timedelta
import sqlite3
import tempfile
import unittest
from unittest.mock import patch, Mock
from altamira.core import api_runtime
from altamira.core import engine as e
from altamira.measurement import measurement_changes as mc
from altamira.ops import scheduler as sch
from altamira.seo import seo_intelligence as seo
from altamira.ads import sem_intelligence as sem
from altamira.evidence.context_service import ContextService

class Phases(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.c={'id':'fixture','domain':'example.com','sector':'Coaching','monthly_cap':100,
                'gsc_site':'sc-domain:example.com','ga4_property':'123','gtm_account':'456','gtm_container':'789'}
        self.env=patch.dict('os.environ',{'FIXTURE_ADS_CUSTOMER_ID':'1111111111','ALLOW_MEASUREMENT_WRITE':'false','ALLOW_GTM_PUBLISH':'false'})
        self.env.start()
    def tearDown(self):
        self.env.stop();self.tmp.cleanup()
    def db(self):
        d=sqlite3.connect(self.tmp.name+'/test.sqlite');d.row_factory=sqlite3.Row;return d
    def key_preview(self):
        return {'event':'generate_lead','observed_count':3,'inventory_digest':'abc'}
    def test_ga4_requires_exact_confirmation_scope_and_flags(self):
        with patch.object(mc,'key_preview',return_value=self.key_preview()),patch.object(e,'request') as remote:
            p=mc.stage(self.db,self.c,'ga4_key_event','generate_lead')
            inv=Mock()
            with self.assertRaises(e.Problem):mc.approve(self.db,self.c,p['id'],p['fingerprint'],'yes',True,inv)
            with self.assertRaises(e.Problem):mc.approve(self.db,self.c,p['id'],p['fingerprint'],p['confirmation'],True,inv)
            with self.assertRaises(e.Problem):mc.approve(self.db,{**self.c,'ga4_property':'999'},p['id'],p['fingerprint'],p['confirmation'],True,inv)
            remote.assert_not_called();inv.assert_not_called()
            self.assertEqual(mc.list_changes(self.db,{**self.c,'ga4_property':'999'}),[])
    def test_ga4_stale_and_no_duplicate_execution(self):
        with patch.object(mc,'key_preview',return_value=self.key_preview()) as pre,patch.object(e,'request') as remote,patch.dict('os.environ',{'ALLOW_MEASUREMENT_WRITE':'true'}):
            p=mc.stage(self.db,self.c,'ga4_key_event','generate_lead')
            pre.return_value={**self.key_preview(),'inventory_digest':'new'}
            with self.assertRaises(e.Problem):mc.approve(self.db,self.c,p['id'],p['fingerprint'],p['confirmation'],True,Mock())
            self.assertEqual(mc.list_changes(self.db,self.c)[0]['status'],'STALE')
            remote.assert_not_called()
            p=mc.stage(self.db,self.c,'ga4_key_event','generate_lead')
            inv=Mock()
            with patch.object(e,'token',return_value='mock'),patch.object(mc.m,'key_events',return_value={'rows':[{'eventName':'generate_lead'}]}):
                r=mc.approve(self.db,self.c,p['id'],p['fingerprint'],p['confirmation'],True,inv)
            self.assertEqual(r['status'],'VERIFIED');inv.assert_called_once_with(self.c)
            with self.assertRaises(e.Problem):mc.approve(self.db,self.c,p['id'],p['fingerprint'],p['confirmation'],True,inv)
            remote.assert_called_once()
    def version(self,i,tags):
        return {'path':f'accounts/456/containers/789/versions/{i}','containerVersionId':str(i),'fingerprint':str(i),'tag':tags}
    def test_gtm_no_removal_or_custom_tag(self):
        base={'tagId':'1','name':'lead','type':'gaawe'}
        for tags in ([],[base,{'tagId':'2','type':'html'}]):
            with patch.object(mc,'_version',side_effect=[self.version(1,[base]),self.version(2,tags)]):
                p=mc.stage(self.db,self.c,'gtm_publish','2')
            self.assertEqual(p['status'],'BLOCKED')
    def test_gtm_publish_no_retry_classification(self):
        url='https://tagmanager.googleapis.com/tagmanager/v2/accounts/456/containers/789/versions/2:publish'
        self.assertFalse(api_runtime.is_read(url,None,'POST'))
        self.assertTrue(api_runtime.is_read(url,None,'GET'))
        self.assertFalse(api_runtime.is_read(url,{},'POST'))
    def test_scheduler_consent_slot_restart_and_isolation(self):
        with self.assertRaises(e.Problem):sch.configure(self.db,self.c,{'enabled':True,'mode':'ai'})
        with self.assertRaises(e.Problem):sch.configure(self.db,self.c,{'enabled':True,'mode':'ai','confirm':'AUTORIZO REVISION IA','apply_authorized':True})
        cfg=sch.configure(self.db,self.c,{'enabled':True})['schedule']
        self.assertFalse(cfg['apply_authorized'])
        claim=sch.claim(self.db,self.c,at=sch.now()+timedelta(days=10));self.assertIsNotNone(claim)
        self.assertIsNone(sch.claim(self.db,self.c,manual=True))
        sch.recover(self.db)
        self.assertIsNone(sch.claim(self.db,self.c,at=sch.now()+timedelta(days=10)))
        self.assertEqual(sch.config(self.db,self.c)['runs'][0]['status'],'INTERRUPTED')
        with patch.dict('os.environ',{'FIXTURE_ADS_CUSTOMER_ID':'2222222222'}):
            self.assertFalse(sch.config(self.db,self.c)['schedule']['enabled'])
            self.assertEqual(sch.config(self.db,self.c)['runs'],[])
    def test_scheduler_monitor_never_calls_model(self):
        sch.configure(self.db,self.c,{'enabled':True})
        claim=sch.claim(self.db,self.c,manual=True)
        chat=Mock()
        with patch.object(e,'client',return_value=self.c):
            sch.run_claim(self.db,claim,chat,lambda c,d:{'flags':[]})
        chat.assert_not_called()
        result=ContextService(self.db,self.c).query('list_review_runs',{})
        self.assertEqual(result['items'][0]['status'],'COMPLETE')
    def test_inspection_is_scoped_and_canonical_filtered(self):
        with patch.object(e,'request',return_value={'inspectionResult':{'indexStatusResult':{'verdict':'PASS','googleCanonical':'https://other.example/secret'}}}) as req,patch.object(e,'token',return_value='mock'):
            out=seo.inspect(self.c,'https://example.com/lead')
            self.assertEqual(out['indexed']['verdict'],'PASS')
            self.assertNotIn('secret',str(out))
            with self.assertRaises(e.Problem):seo.inspect(self.c,'https://other.example/')
            req.assert_called_once()
    def test_trends_flags_not_zero_for_missing_previous_row(self):
        cur={'period':['a','b'],'rows':{'https://example.com/':{'impressions':500,'position':8,'ctr':.01,'clicks':5}},'truncated':False,'omitted':0}
        prev={**cur,'rows':{}}
        with patch.object(seo,'_report',side_effect=[cur,prev]):
            out=seo.trends(self.c)
        self.assertIsNone(out['pages'][0]['previous'])
        self.assertTrue(out['pages'][0]['observations'])
    def test_monitor_alerts_without_mutations(self):
        with patch.object(sem,'pacing',return_value={'remaining':-5,'cap_pct':105,'elapsed_days':10,'linear_projection':200,'cap':100}),patch.object(sem.o,'read',return_value=[]):
            out=sem.monitor(self.c)
        self.assertIn('cap_reached',[f['code'] for f in out['flags']])
        self.assertIn('measurement',[f['code'] for f in out['flags']])

if __name__=='__main__':unittest.main()
