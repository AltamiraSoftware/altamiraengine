"""Synthetic advanced Search campaign configuration and safety checks."""
import copy,os,unittest
from unittest.mock import patch
from altamira.core import engine as e
from altamira.ads import optimization as o, campaign_actions as ca, search_actions as sa
from altamira.ai import proposal_arguments
from tests.ads.test_search_actions import fixture,act,C2,AD,CAM,GROUP,BASE,CID,certified
LOC=BASE+'/campaignCriteria/10~50'
LOC2=BASE+'/campaignCriteria/10~51'
SCH=BASE+'/campaignCriteria/10~60'
SCH2=BASE+'/campaignCriteria/10~61'
DEV=BASE+'/campaignCriteria/10~70'
LEAD=BASE+'/conversionActions/99'
PROXY=BASE+'/conversionActions/98'
DAY={'day':'MONDAY','start':'09:00','end':'17:00'}
DAY2={'day':'TUESDAY','start':'09:00','end':'17:00'}
C3={**C2,'geo_ids':['1','2']}
def criterion(rn,**kw):return {'campaign':{'id':'10'},'campaignCriterion':{'resourceName':rn,'status':'ENABLED',**kw}}
def inventory():
    inv=fixture();cam=inv['campaign_config'][0]['campaign']
    cam.update(geoTargetTypeSetting={'positiveGeoTargetType':'PRESENCE'},networkSettings={'targetGoogleSearch':True})
    inv['location_config']=[criterion(LOC,location={'geoTargetConstant':'geoTargetConstants/1'},bidModifier=1.0)]
    inv['schedule_config']=[];inv['device_config']=[criterion(DEV,device={'type':'MOBILE'},bidModifier=1.0)]
    inv['group_device_config']=[]
    inv['account']=[{'customer':{'id':CID,'currencyCode':'EUR','timeZone':'Europe/Madrid'}}]
    inv['geo_catalog']=[{'geoTargetConstant':{'resourceName':'geoTargetConstants/2','id':'2','status':'ENABLED','canonicalName':'Zona de prueba','countryCode':'ES'}}]
    pairs=[{'category':'SUBMIT_LEAD_FORM','origin':'WEBSITE','biddable':True},{'category':'PAGE_VIEW','origin':'WEBSITE','biddable':True}]
    inv['goals']=[{'campaignConversionGoal':{'campaign':CAM,**g}} for g in pairs]
    inv['account_goals']=[{'customerConversionGoal':g.copy()} for g in pairs]
    inv['goal_config']=[{'conversionGoalCampaignConfig':{'campaign':CAM,'goalConfigLevel':'CUSTOMER'}}]
    inv['conversions']=[{'conversionAction':{'resourceName':LEAD,'category':'SUBMIT_LEAD_FORM','origin':'WEBSITE','status':'ENABLED','primaryForGoal':True}},{'conversionAction':{'resourceName':PROXY,'category':'PAGE_VIEW','origin':'WEBSITE','status':'ENABLED','primaryForGoal':True}}]
    return inv

def built(t,target=CAM,inv=None,c=C3,**kw):return o.build(c,act(t,target,**kw),inventory() if inv is None else inv)
class CampaignSettings(unittest.TestCase):
    def setUp(self):
        env=patch.dict(os.environ,{'BORJA_ADS_CUSTOMER_ID':CID});env.start();self.addCleanup(env.stop)
    def test_geo_presence_and_exact_profile(self):
        inv=inventory();inv['campaign_config'][0]['campaign']['geoTargetTypeSetting']['positiveGeoTargetType']='PRESENCE_OR_INTEREST'
        r=built('set_geo_presence',inv=inv)
        self.assertEqual(r['operations'],[{'campaignOperation':{'update':{'resourceName':CAM,'geoTargetTypeSetting':{'positiveGeoTargetType':'PRESENCE'}},'updateMask':'geo_target_type_setting.positive_geo_target_type'}}])
        r=built('add_location',geo_id='2')
        self.assertEqual(r['operations'][0]['campaignCriterionOperation']['create'],{'campaign':CAM,'status':'ENABLED','negative':False,'location':{'geoTargetConstant':'geoTargetConstants/2'}})
        with self.assertRaises(e.Problem):built('add_location',geo_id='9')
        with self.assertRaises(e.Problem):built('add_location',geo_id='1')
        r=built('exclude_location',geo_id='2')
        self.assertTrue(r['operations'][0]['campaignCriterionOperation']['create']['negative'])
        inv['geo_catalog'][0]['geoTargetConstant']['status']='REMOVAL_PLANNED'
        with self.assertRaises(e.Problem):built('exclude_location',inv=inv,geo_id='2')
    def test_never_pause_last_positive_or_enable_unapproved(self):
        inv=inventory()
        with self.assertRaises(e.Problem):built('pause_location',LOC,inv)
        inv['location_config'].append(criterion(LOC2,location={'geoTargetConstant':'geoTargetConstants/2'}))
        r=built('pause_location',LOC,inv)
        self.assertEqual(r['diff'][0]['after']['enabled_positive_ids'],['2'])
        self.assertEqual(r['operations'][0]['campaignCriterionOperation']['update']['status'],'PAUSED')
        inv['location_config'][0]['campaignCriterion']['status']='PAUSED'
        self.assertEqual(built('enable_location',LOC,inv)['operations'][0]['campaignCriterionOperation']['update']['status'],'ENABLED')
        inv['location_config'][0]['campaignCriterion']['location']['geoTargetConstant']='geoTargetConstants/99'
        with self.assertRaises(e.Problem):built('enable_location',LOC,inv)
        inv['location_config'][0]['campaignCriterion']['negative']=True
        with self.assertRaises(e.Problem):built('enable_location',LOC,inv)
    def test_active_expansion_needs_measurement_and_geo(self):
        inv=inventory();inv['campaign_config'][0]['campaign']['status']='ENABLED'
        with self.assertRaises(e.Problem):built('add_location',inv=inv,geo_id='2')
        out=built('add_location',inv=inv,c=certified(C3),geo_id='2')
        self.assertTrue(out['diff'][0]['requires_live_gate'])
        self.assertIsNotNone(out['exposure'])
        inv['location_config'][0]['campaignCriterion']['location']['geoTargetConstant']='geoTargetConstants/99'
        with self.assertRaises(e.Problem):built('add_location',inv=inv,c=certified(C3),geo_id='2')
    def test_partners_standard_only_and_bool(self):
        inv=inventory();r=built('set_search_partners',inv=inv,search_partners=True)
        self.assertEqual(r['operations'][0]['campaignOperation'],{'update':{'resourceName':CAM,'networkSettings':{'targetSearchNetwork':True}},'updateMask':'network_settings.target_search_network'})
        for value in ('true',1,None):
            with self.assertRaises(e.Problem):built('set_search_partners',search_partners=value)
        inv['campaign_config'][0]['campaign']['networkSettings']['targetContentNetwork']=True
        with self.assertRaises(e.Problem):built('set_search_partners',inv=inv,search_partners=True)
    def test_atomic_schedule_windows_and_timezone(self):
        r=built('add_schedule_windows',windows=[DAY2,DAY])
        self.assertEqual(len(r['operations']),2)
        self.assertEqual(r['operations'][0]['campaignCriterionOperation']['create']['adSchedule'],{'dayOfWeek':'MONDAY','startHour':9,'startMinute':'ZERO','endHour':17,'endMinute':'ZERO'})
        self.assertEqual(r['diff'][0]['after']['time_zone'],'Europe/Madrid')
        self.assertEqual(r['diff'][0]['after']['enabled_windows'],[DAY,DAY2])
        for bad in ([DAY,dict(DAY,start='16:00',end='18:00')],[dict(DAY,start='09:10')],[dict(DAY,start='22:00',end='02:00')],[dict(DAY,end='24:15')],[{'day':'MONDAY','start':'24:00','end':'24:00'}]):
            with self.assertRaises(e.Problem):built('add_schedule_windows',windows=bad)
        with self.assertRaises(e.Problem):built('add_schedule_windows',windows=[{'day':'MONDAY','start':f'{i:02}:00','end':f'{i+1:02}:00'} for i in range(7)])
        inv=inventory();inv['schedule_config']=[criterion(SCH,adSchedule=ca.schedule_info(DAY))]
        with self.assertRaises(e.Problem):built('add_schedule_windows',inv=inv,windows=[DAY])
        with self.assertRaises(e.Problem):built('pause_schedule_window',SCH,inv)
        inv['schedule_config'].append(criterion(SCH2,adSchedule=ca.schedule_info(DAY2)))
        self.assertEqual(built('pause_schedule_window',SCH,inv)['diff'][0]['after']['enabled_windows'],[DAY2])
    def test_schedule_verify_no_partial_results(self):
        inv=inventory();p=act('add_schedule_windows',CAM,windows=[DAY,DAY2]);v=o.build(C3,p,inv)
        inv['schedule_config']=[criterion(SCH,adSchedule=ca.schedule_info(DAY)),criterion(SCH2,adSchedule=ca.schedule_info(DAY2))]
        res={'mutateOperationResponses':[{'campaignCriterionResult':{'resourceName':SCH}},{'campaignCriterionResult':{'resourceName':SCH2}}]}
        with patch.object(o,'inventory',return_value=inv):
            self.assertTrue(o.verify(C3,p,res,validated_diff=v['diff'])['all_verified'])
            self.assertFalse(o.verify(C3,p,res)['all_verified'])
            self.assertFalse(o.verify(C3,p,{'mutateOperationResponses':res['mutateOperationResponses'][:1]},validated_diff=v['diff'])['all_verified'])
            inv['schedule_config'][0]['campaignCriterion']['status']='PAUSED'
            self.assertFalse(o.verify(C3,p,res,validated_diff=v['diff'])['all_verified'])
    def test_modifier_bounded_and_manual_only(self):
        inv=inventory();r=built('set_criterion_bid',DEV,inv,bid_modifier=1.2)
        self.assertEqual(r['operations'][0]['campaignCriterionOperation'],{'update':{'resourceName':DEV,'bidModifier':1.2},'updateMask':'bid_modifier'})
        self.assertEqual(float(r['diff'][0]['after']['estimated_max_known_cpc']),1.2)
        for value in (0,1.21,.79,1.111,True):
            with self.assertRaises(e.Problem):built('set_criterion_bid',DEV,inv,bid_modifier=value)
        inv['device_config'][0]['campaignCriterion']['bidModifier']=.8
        with self.assertRaises(e.Problem):built('set_criterion_bid',DEV,inv,bid_modifier=1.0)
        inv['campaign_config'][0]['campaign']['biddingStrategyType']='MAXIMIZE_CONVERSIONS'
        with self.assertRaises(e.Problem):built('set_criterion_bid',DEV,inv,bid_modifier=.9)
    def test_lead_goal_updates_campaign_only_and_verifies(self):
        c=certified(C3);inv=inventory();p=act('set_campaign_lead_goals',CAM,lead_actions=[LEAD])
        v=o.build(c,p,inv)
        rn=BASE+'/campaignConversionGoals/10~PAGE_VIEW~WEBSITE'
        self.assertEqual(v['operations'],[{'campaignConversionGoalOperation':{'update':{'resourceName':rn,'biddable':False},'updateMask':'biddable'}}])
        self.assertEqual(v['diff'][0]['after']['goal_level'],'CAMPAIGN')
        inv['goals'][1]['campaignConversionGoal']['biddable']=False
        inv['goal_config'][0]['conversionGoalCampaignConfig']['goalConfigLevel']='CAMPAIGN'
        res={'mutateOperationResponses':[{'campaignConversionGoalResult':{'resourceName':rn}}]}
        with patch.object(o,'inventory',return_value=inv):
            self.assertTrue(o.verify(c,p,res,validated_diff=v['diff'])['all_verified'])
            inv['goals'][1]['campaignConversionGoal']['biddable']=True
            self.assertFalse(o.verify(c,p,res,validated_diff=v['diff'])['all_verified'])
    def test_goals_no_certification_mixed_pair_or_custom_or_active(self):
        c=certified(C3);inv=inventory()
        with self.assertRaises(e.Problem):built('set_campaign_lead_goals',lead_actions=[LEAD])
        with self.assertRaises(e.Problem):built('set_campaign_lead_goals',c=c,lead_actions=[PROXY])
        inv['conversions'][1]['conversionAction']['category']='SUBMIT_LEAD_FORM'
        with self.assertRaises(e.Problem):built('set_campaign_lead_goals',inv=inv,c=c,lead_actions=[LEAD])
        inv=inventory();inv['goal_config'][0]['conversionGoalCampaignConfig']['customConversionGoal']=BASE+'/customConversionGoals/2'
        with self.assertRaises(e.Problem):built('set_campaign_lead_goals',inv=inv,c=c,lead_actions=[LEAD])
        inv=inventory();inv['campaign_config'][0]['campaign']['status']='ENABLED'
        with self.assertRaises(e.Problem):built('set_campaign_lead_goals',inv=inv,c=c,lead_actions=[LEAD])
    def test_inventory_and_validate_only_exact_review(self):
        inv=inventory();p=act('add_location',CAM,geo_id='2')
        with patch.object(o,'read',side_effect=lambda c,k:inv[k]) as read,patch.object(ca,'geo_lookup',return_value=inv['geo_catalog']) as geo,patch.object(e,'ads',return_value={}) as ads:
            v=o.validate(C3,p)
            self.assertEqual({x.args[1] for x in read.call_args_list},{'campaign_config','location_config'})
            geo.assert_called_once_with(C3,['2'])
            self.assertTrue(ads.call_args.args[2]['validateOnly'])
            self.assertFalse(ads.call_args.args[2]['partialFailure'])
        with patch.dict(os.environ,{'ALLOW_ADS_WRITE':'true'}),patch.object(e,'ads') as ads,patch.object(o,'validate') as val:
            with self.assertRaises(e.Problem):o.execute(C3,p,v['fingerprint'])
            ads.assert_not_called();val.assert_not_called()
        for t in ca.TYPES:self.assertIn(t,sa.DIFF_REQUIRED);self.assertIn(t,sa.SINGLE_ACTION)
    def test_scope_and_geo_search_no_injection(self):
        with patch.object(e,'query',return_value=[]) as q:
            for k in ca.SCOPED:
                o.read(C3,k,campaign_id='10')
                self.assertIn('campaign.id = 10 LIMIT',q.call_args.args[1])
            ca.search_geo(C3,"L'Hospitalet",'ES')
            self.assertIn("L\\'Hospitalet",q.call_args.args[1])
            for bad in ('Madrid%','Madrid\\','Madrid\nOR 1=1'):
                with self.assertRaises(e.Problem):ca.search_geo(C3,bad,'ES')
    def test_settings_audit_partial_coverage(self):
        from altamira.ads import campaign_settings_audit as audit
        inv=inventory();inv['campaign_config'][0]['campaign']['networkSettings']['targetSearchNetwork']=True
        def read(c,k,**kwargs):
            if k=='schedule_config':raise e.Problem('Sin permiso')
            return inv[k]
        with patch.object(o,'read',side_effect=read):
            out=audit.audit(C3,'10')
        self.assertEqual(out['sources']['schedule_config']['status'],'unavailable')
        self.assertNotIn('enabled_windows',out)
        self.assertEqual(out['enabled_positive_geo_ids'],['1'])
        self.assertIn('Objetivos efectivos no comerciales o vacíos.',out['flags'])
        self.assertEqual(len(out['effective_primary_actions']),2)

    def test_radius_or_group_location_cannot_be_treated_as_approved_geo(self):
        inv=inventory()
        for kind in ('PROXIMITY','LOCATION_GROUP'):
            with self.subTest(kind=kind):
                extra=criterion(LOC2,type=kind)
                with self.assertRaises(e.Problem):ca.active_geo_ids([*inv['location_config'],extra])
                extended=copy.deepcopy(inv);extended['location_config'].append(extra)
                extended['campaign_config'][0]['campaign']['status']='ENABLED'
                with self.assertRaises(e.Problem):built('add_location',inv=extended,c=certified(C3),geo_id='2')
                # A negative exclusion is not positive coverage.
                extra['campaignCriterion']['negative']=True
                self.assertEqual(ca.active_geo_ids([*inv['location_config'],extra]),{'1'})
