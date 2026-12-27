"""Final release guardrails: isolated data and deterministic Google fixtures."""
from contextlib import closing
import copy,json,os,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from altamira.web import app
from altamira.core import engine as e
from altamira.ads import optimization as o
from altamira.measurement import measurement_gate as mg, measurement_changes as mc
from altamira.evidence import learning
from altamira.ai import turn_store as turns
from tests.ads.test_optimization import CID,BASE,C,CAM,GROUP,INV,plan
from tests.evidence import test_context_integration as integration

ACTION=BASE+'/conversionActions/99'
def action(resource=ACTION,category='SUBMIT_LEAD_FORM',origin='WEBSITE'):
    return {'conversionAction':{'resourceName':resource,'status':'ENABLED','primaryForGoal':True,'category':category,'origin':origin}}
def goal(category='SUBMIT_LEAD_FORM',origin='WEBSITE',campaign=True):
    return {'campaignConversionGoal' if campaign else 'customerConversionGoal':{'campaign':CAM,'category':category,'origin':origin,'biddable':True}}

class MeasurementTests(unittest.TestCase):
    def setUp(self):
        env=patch.dict(os.environ,{'BORJA_ADS_CUSTOMER_ID':CID});env.start();self.addCleanup(env.stop)
        self.c={**C,**mg.declare(C,[ACTION],True)}
    def check(self,actions=None,goals=None,level='CAMPAIGN',custom=None):
        def read(c,k):
            if k=='goal_config':return [{'conversionGoalCampaignConfig':{'campaign':CAM,'goalConfigLevel':level,'customConversionGoal':custom}}]
            self.assertEqual(k,'account_goals' if level=='CUSTOMER' else 'goals')
            return [goal(campaign=level!='CUSTOMER')] if goals is None else goals
        with patch.object(e,'report',return_value=[action()] if actions is None else actions):
            return mg.check(self.c,CAM,read)
    def test_binding_and_legacy(self):
        self.assertTrue(mg.ready(self.c))
        self.assertFalse(o.profile({**C,'verified_measurement':True})['verified_measurement'])
        self.assertFalse(mg.ready({**self.c,'domain':'other.example.com'}))
        self.assertFalse(mg.ready({**self.c,'ga4_property':'99'}))
        with patch.dict(os.environ,{'BORJA_ADS_CUSTOMER_ID':'9999999999'}):self.assertFalse(mg.ready(self.c))
        with self.assertRaises(e.Problem):mg.declare(C,[],True)
    def test_exact_goal_membership(self):
        self.assertEqual(self.check()['approved_actions'],[ACTION])
        self.assertEqual(self.check(level='CUSTOMER')['goal_level'],'CUSTOMER')
        for kwargs in ({'actions':[action(),action(BASE+'/conversionActions/1')]},
                       {'goals':[goal('PAGE_VIEW')]},{'actions':[action(origin='APP')]},
                       {'actions':[]},{'custom':BASE+'/customConversionGoals/1'},
                       {'actions':[action()]*100}):
            with self.subTest(kwargs=str(kwargs)[:120]),self.assertRaises(e.Problem):self.check(**kwargs)
    def test_goal_gate_rejects_missing_null_and_duplicate_biddability(self):
        for level,key in [('CAMPAIGN','campaignConversionGoal'),('CUSTOMER','customerConversionGoal')]:
            lead=goal(campaign=level=='CAMPAIGN')
            secondary=goal('PAGE_VIEW',campaign=level=='CAMPAIGN')
            secondary[key]['biddable']=False
            self.assertEqual(self.check(goals=[lead,secondary],level=level)['approved_actions'],[ACTION])
            for bad in (None,'false',0):
                malformed=copy.deepcopy(secondary);malformed[key]['biddable']=bad
                with self.assertRaises(e.Problem):self.check(goals=[lead,malformed],level=level)
            missing=copy.deepcopy(secondary);del missing[key]['biddable']
            with self.assertRaises(e.Problem):self.check(goals=[lead,missing],level=level)
            with self.assertRaises(e.Problem):self.check(goals=[lead,secondary,secondary],level=level)
    def test_goal_rechecked_at_write(self):
        with patch.dict(os.environ,{'ALLOW_ADS_WRITE':'true'}),patch.object(o,'validate',return_value={'fingerprint':'ok','operations':[]}),patch.object(mg,'check',side_effect=e.Problem('changed')),patch.object(e,'ads') as ads:
            with self.assertRaises(e.Problem):o.execute(self.c,plan({'type':'enable_campaign','target':CAM}),'ok')
            ads.assert_not_called()
    def test_historical_page_views_do_not_authorize_bidding(self):
        c={**self.c,'monthly_cap':1000}
        p=plan({'type':'change_bidding','target':CAM,'strategy':'MAXIMIZE_CONVERSIONS'})
        grant={'action':'change_bidding','target':CAM,'customer':CID,'max_daily':'10'}
        def read(c,k,*args):
            if k=='campaign_performance':return [{'campaign':{'id':'10'},'metrics':{'clicks':'200','costMicros':'100000000','conversions':400}}]
            if k=='conversion_breakdown':return [{'campaign':{'id':'10'},'segments':{'conversionAction':BASE+'/conversionActions/100'},'metrics':{'conversions':400}},{'campaign':{'id':'10'},'segments':{'conversionAction':ACTION},'metrics':{'conversions':2}}]
            raise AssertionError(k)
        with patch.object(e,'report',return_value=[{'customer':{'id':CID,'currencyCode':'EUR','timeZone':'Europe/Madrid'}}]),patch.object(e,'query',return_value=[]),patch.object(mg,'check',return_value={'approved_actions':[ACTION]}),patch.object(o,'read',side_effect=read):
            with self.assertRaisesRegex(e.Problem,'30 conversiones'):o.autonomous_preflight(c,p,grant,INV)
    def test_rsa_copy_and_resource_verified(self):
        rn=BASE+'/adGroupAds/11~100';p=plan({'type':'add_rsa','target':GROUP,'landing':'https://example.com/','headlines':['One','Two','Three'],'descriptions':['A','B']})
        inv=copy.deepcopy(INV)
        ad={'resourceName':rn,'status':'PAUSED','ad':{'finalUrls':['https://example.com/'],'responsiveSearchAd':{'headlines':[{'text':v} for v in ['One','Two','Three']],'descriptions':[{'text':v} for v in ['A','B']]}}}
        inv['ads']=[{'adGroupAd':ad}]
        result={'mutateOperationResponses':[{'adGroupAdResult':{'resourceName':rn}}]}
        with patch.object(o,'inventory',return_value=inv):
            self.assertTrue(o.verify(self.c,p,result)['all_verified'])
            ad['ad']['responsiveSearchAd']['headlines'][0]['text']='Other'
            self.assertFalse(o.verify(self.c,p,result)['all_verified'])

class ReleaseHTTP(unittest.TestCase):
    def setUp(self):
        self.fx=integration.ContextHTTP();self.fx.setUp();self.addCleanup(self.fx.tearDown)
        self.c=self.fx.clients[0]
    def test_recovery_keeps_prior_result_and_no_replay(self):
        turns.ensure(app.db);mc.ensure(app.db)
        with closing(app.db()) as d,d:
            learning.ensure(d)
            d.execute("INSERT INTO work_items VALUES('w','daniela','optimization','{}','APPLYING','now',?)",(json.dumps({'fingerprint':'abc'}),))
            d.execute("INSERT INTO plans VALUES('p','daniela','{}','VALIDATED','now',NULL)")
            d.execute("INSERT INTO measurement_changes VALUES('m','daniela','{}','ga4_key_event','event','{}','f','APPLYING','now',NULL)")
            d.execute("INSERT INTO learning_changes VALUES('w','daniela','1111111111','now',NULL,'APPLYING','[]','[]','f',NULL)")
            d.execute("INSERT INTO chat_turns(id,client,customer,status,created) VALUES('t','daniela','1111111111','RUNNING','now')")
        app.recover_interrupted_mutations();app.recover_interrupted_mutations()
        with closing(app.db()) as d,d:
            r=d.execute("SELECT status,result FROM work_items").fetchone()
            self.assertEqual(r['status'],'REVIEW_REQUIRED');self.assertEqual(json.loads(r['result'])['previous_result']['fingerprint'],'abc')
            self.assertEqual(d.execute('SELECT status FROM plans').fetchone()[0],'VALIDATED')
            self.assertEqual(d.execute('SELECT status FROM measurement_changes').fetchone()[0],'REVIEW_REQUIRED')
            self.assertEqual(d.execute('SELECT state FROM learning_changes').fetchone()[0],'REVIEW_REQUIRED')
            self.assertEqual(d.execute('SELECT status FROM chat_turns').fetchone()[0],'INTERRUPTED')
            self.assertEqual(d.execute("SELECT count(*) FROM audit WHERE action='recovery.review_required'").fetchone()[0],2)
    def test_server_instance_lock(self):
        with tempfile.TemporaryDirectory() as temp,patch.object(app,'DATA',Path(temp)):
            with app.server_instance_lock():
                with self.assertRaises(e.Problem):
                    with app.server_instance_lock():pass
            with app.server_instance_lock():pass
    def test_external_research_turn_requires_approval(self):
        with patch.object(app.ai,'chat',return_value={'answer':'Plan','completion':'model','trace':[{'tool':'read_research','status':'ok'}],'changes':[]}),patch.object(app,'auto_apply') as auto,patch.object(app,'execute_chat_drafts') as execute:
            out=app.run_chat(self.c,'Analiza este CSV',execute_validated=True)
            self.assertIn('revisión y aprobación individual',out['answer'])
            auto.assert_not_called();execute.assert_not_called()

if __name__=='__main__':unittest.main()
