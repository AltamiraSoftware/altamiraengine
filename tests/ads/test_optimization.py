import os,copy,unittest
from unittest.mock import patch
from altamira.core import engine as e
from altamira.ads import optimization as o
from altamira.ai import assistant as ai
from altamira.measurement import measurement_gate as mg
CID='1234567890';BASE='customers/'+CID
C={'id':'borja','name':'Borja','sector':'Fisioterapia','domain':'example.com','location':'Madrid','services':['Fisio'],'geo_ids':['1'],'monthly_cap':100,'target_cpa':10,'min_clicks':30}
CAM=BASE+'/campaigns/10';GROUP=BASE+'/adGroups/11';KW=BASE+'/adGroupCriteria/11~20';BUD=BASE+'/campaignBudgets/50'
INV={'campaign_config':[{'campaign':{'id':'10','resourceName':CAM,'status':'ENABLED','advertisingChannelType':'SEARCH','name':'Search','networkSettings':{'targetSearchNetwork':True}},'campaignBudget':{'resourceName':BUD,'amountMicros':'10000000','explicitlyShared':False}}],'groups':[{'campaign':{'id':'10'},'adGroup':{'id':'11','resourceName':GROUP,'status':'ENABLED'}}],'keyword_config':[{'campaign':{'id':'10'},'adGroup':{'id':'11'},'adGroupCriterion':{'resourceName':KW,'status':'ENABLED','negative':False,'keyword':{'text':'fisioterapia madrid','matchType':'PHRASE'}}}],'negatives':[],'ads':[]}
def certified(c):return {**c,**mg.declare(c,[BASE+'/conversionActions/99'],True)}
def plan(*acts):return {'title':'Test','objective':'Test','evaluation':'Compare','actions':[dict(a,reason='Evidence') for a in acts]}
class Tests(unittest.TestCase):
 def setUp(self):
    self.env=patch.dict(os.environ,{'BORJA_ADS_CUSTOMER_ID':CID});self.env.start();self.addCleanup(self.env.stop)
 def test_math(self):
    self.assertEqual(o.metrics([{'metrics':{'clicks':'10','impressions':'100','costMicros':'2000000','conversions':2}}])['cpa'],1)
    self.assertIsNone(o.metrics([])['cpa'])
 def test_foreign_account(self):
    with self.assertRaises(e.Problem):o.action_plan(C,plan({'type':'pause_campaign','target':'customers/9999999999/campaigns/1'}))
 def test_no_remove(self):
    for typ in ('remove','delete_campaign','remove_keyword'):
        with self.assertRaises(e.Problem):o.action_plan(C,plan({'type':typ,'target':CAM}))
 def test_budget_increase_requires_consent_and_cap(self):
    p=plan({'type':'increase_budget','target':CAM,'daily_eur':11})
    c=dict(C,monthly_cap=400)
    result=o.build(c,p,INV)
    self.assertEqual(result['operations'][0]['campaignBudgetOperation']['update']['amountMicros'],'11000000')
    self.assertEqual(result['exposure']['monthly_estimate'],'334.4')
    with self.assertRaises(e.Problem):o.build(C,p,INV)
    with patch.dict(os.environ,{'ALLOW_ADS_WRITE':'true'}),patch.object(e,'ads') as ads:
        with self.assertRaises(e.Problem):o.execute(c,p,result['fingerprint'])
        ads.assert_not_called()
 def test_auto_activation_requires_ready_inventory(self):
    inv=copy.deepcopy(INV);inv['campaign_config'][0]['campaign']['status']='PAUSED'
    c=certified(dict(C,monthly_cap=400))
    p=plan({'type':'enable_campaign','target':CAM})
    with self.assertRaises(e.Problem):o.build(c,p,inv)
    inv['ads']=[{'campaign':{'id':'10'},'adGroup':{'id':'11'},'adGroupAd':{'resourceName':BASE+'/adGroupAds/11~1','status':'ENABLED','policySummary':{'approvalStatus':'APPROVED'}}}]
    self.assertEqual(o.build(c,p,inv)['operations'][0]['campaignOperation']['update']['status'],'ENABLED')
 def test_bidding_requires_verified_measurement_and_cap(self):
    p=plan({'type':'change_bidding','target':CAM,'strategy':'TARGET_CPA','target_cpa':9})
    c=certified(dict(C,monthly_cap=400))
    self.assertEqual(o.build(c,p,INV)['operations'][0]['campaignOperation']['update']['targetCpa']['targetCpaMicros'],'9000000')
    with self.assertRaises(e.Problem):o.build(dict(c,verified_measurement=False),p,INV)
 def test_autonomous_preflight_valid_activation_and_budget_block(self):
    inv=copy.deepcopy(INV)
    cam=inv['campaign_config'][0]['campaign']
    cam.update(status='PAUSED',networkSettings={'targetGoogleSearch':True},geoTargetTypeSetting={'positiveGeoTargetType':'PRESENCE'})
    c=certified(dict(C,monthly_cap=1000))
    p=plan({'type':'enable_campaign','target':CAM})
    grant={'action':'enable_campaign','target':CAM,'customer':CID,'max_daily':'10'}
    def report(_c,kind):
        if kind=='account':return [{'customer':{'id':CID,'currencyCode':'EUR','timeZone':'Europe/Madrid'}}]
        return [{'conversionAction':{'status':'ENABLED','primaryForGoal':True,'category':'SUBMIT_LEAD_FORM','origin':'WEBSITE','resourceName':BASE+'/conversionActions/99'}}]
    def read(_c,kind,*args):
        if kind=='goal_config':return [{'conversionGoalCampaignConfig':{'campaign':CAM,'goalConfigLevel':'CAMPAIGN'}}]
        if kind=='goals':return [{'campaignConversionGoal':{'campaign':CAM,'category':'SUBMIT_LEAD_FORM','origin':'WEBSITE','biddable':True}}]
        return [{'campaign':{'id':'10'},'campaignCriterion':{'location':{'geoTargetConstant':'geoTargetConstants/1'}}}]
    with patch.object(e,'report',side_effect=report),patch.object(o,'read',side_effect=read),patch.object(e,'query',return_value=[]),patch.object(o.cv,'read',return_value=({},{'ads':'sin lectura'})):
        with self.assertRaisesRegex(e.Problem,'Activación bloqueada'):o.autonomous_preflight(c,p,grant,inv)   # unknown policy state never activates
    gate=self.enterContext(patch.object(o.cv,'gate'))
    with patch.object(e,'report',side_effect=report),patch.object(e,'query',return_value=[{'metrics':{'costMicros':'1000000'}}]),patch.object(o,'read',side_effect=read):
        self.assertIn('projected',o.autonomous_preflight(c,p,grant,inv))
        gate.assert_called_once_with(c,CAM,automatic=True)
        with self.assertRaises(e.Problem):o.autonomous_preflight(c,p,dict(grant,max_daily='9'),inv)
        with self.assertRaises(e.Problem):o.autonomous_preflight(c,p,dict(grant,action='increase_budget'),inv)
    with patch.object(e,'report',side_effect=report),patch.object(e,'query',return_value=[{'metrics':{'costMicros':'999000000'}}]),patch.object(o,'read',side_effect=read):
        with self.assertRaises(e.Problem):o.autonomous_preflight(c,p,grant,inv)
 def test_increase_must_be_single_action(self):
    with self.assertRaises(e.Problem):o.action_plan(C,plan({'type':'increase_budget','target':CAM,'daily_eur':11},{'type':'pause_campaign','target':CAM}))
 def test_budget_decrease(self):
    for amt in (11,7):
        with self.assertRaises(e.Problem):o.build(C,plan({'type':'reduce_budget','target':CAM,'daily_eur':amt}),INV)
    self.assertEqual(o.build(C,plan({'type':'reduce_budget','target':CAM,'daily_eur':9}),INV)['operations'][0]['campaignBudgetOperation']['update']['amountMicros'],'9000000')
 def test_shared_budget(self):
    inv=copy.deepcopy(INV);inv['campaign_config'][0]['campaignBudget']['explicitlyShared']=True
    with self.assertRaises(e.Problem):o.build(C,plan({'type':'reduce_budget','target':CAM,'daily_eur':9}),inv)
 def test_negative_conflict(self):
    with self.assertRaises(e.Problem):o.build(C,plan({'type':'add_negative','target':CAM,'text':'fisioterapia','match':'PHRASE'}),INV)
 def test_new_positive_paused(self):
    r=o.build(C,plan({'type':'add_keyword','target':GROUP,'text':'rehabilitacion madrid','match':'EXACT'}),INV)
    self.assertEqual(r['operations'][0]['adGroupCriterionOperation']['create']['status'],'PAUSED')
 def test_fingerprint_changes_with_state(self):
    p=plan({'type':'disable_partners','target':CAM})
    a=o.build(C,p,INV);inv=copy.deepcopy(INV);inv['campaign_config'][0]['campaign']['name']='Modified'
    self.assertNotEqual(a['fingerprint'],o.build(C,p,inv)['fingerprint'])
 def test_validate_only(self):
    with patch.object(o,'inventory',return_value=INV),patch.object(e,'ads',return_value={}) as ads:
        o.validate(C,plan({'type':'disable_partners','target':CAM}));self.assertTrue(ads.call_args.args[2]['validateOnly'])
 def test_stale_blocks_mutation(self):
    with patch.dict(os.environ,{'ALLOW_ADS_WRITE':'true'}),patch.object(o,'validate',return_value={'fingerprint':'new','operations':[]}),patch.object(e,'ads') as ads:
        with self.assertRaises(e.Problem):o.execute(C,plan({'type':'disable_partners','target':CAM}),'old')
        ads.assert_not_called()
 def test_write_guard(self):
    with patch.dict(os.environ,{'ALLOW_ADS_WRITE':'false'}),patch.object(o,'validate') as v:
        with self.assertRaises(e.Problem):o.execute(C,{},'x')
        v.assert_not_called()
 def test_model_terms_not_forwarded(self):
    a={'data':{'term_performance':[{'searchTermView':{'searchTerm':'PRIVATE TEST'}}],'campaign_config':[]},'current':None}
    self.assertNotIn('PRIVATE TEST',str(o.model_audit(a)))
 def test_no_mutating_tool(self):
    names={x['function']['name'] for x in ai.TOOLS}
    self.assertIn('propose_changes',names);self.assertFalse(any('apply' in x or 'execute' in x for x in names))
 def test_diagnosis_partial(self):
    with patch.object(o,'read',side_effect=e.Problem('not accessible')):
        r=o.diagnosis(C,30)
        self.assertIsNone(r['current']);self.assertIn('campaign_performance',r['errors'])
 def test_verify_pause(self):
    inv=copy.deepcopy(INV);inv['campaign_config'][0]['campaign']['status']='PAUSED'
    with patch.object(o,'inventory',return_value=inv):
        self.assertTrue(o.verify(C,plan({'type':'pause_campaign','target':CAM}),{})['all_verified'])
if __name__=='__main__':unittest.main()
