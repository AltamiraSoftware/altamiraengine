"""Synthetic Google Ads v26 fixtures: no external request or real mutation."""
import copy,os,unittest
from unittest.mock import patch
from altamira.core import engine as e
from altamira.ads import optimization as o, search_actions as sa, keyword_guard as kg
from altamira.web import app
from altamira.ai import proposal_arguments
from tests.ads.test_optimization import CID,BASE,C,CAM,GROUP,KW,BUD,INV,plan,certified
from tests.ai.test_model_protocol import tool,response
from tests.evidence import test_context_integration as integration
AD=BASE+'/adGroupAds/11~21'
C2={**C,'monthly_cap':400}
def fixture():
    inv=copy.deepcopy(INV)
    inv['campaign_config'][0]['campaign'].update(status='PAUSED',biddingStrategyType='MANUAL_CPC')
    inv['groups'][0]['adGroup'].update(name='Fisio',type='SEARCH_STANDARD',status='PAUSED',cpcBidMicros='1000000')
    inv['keyword_config'][0]['adGroupCriterion'].update(status='PAUSED',cpcBidMicros='1000000',effectiveCpcBidMicros='1000000')
    inv['ads']=[{'campaign':{'id':'10'},'adGroup':{'id':'11'},'adGroupAd':{'resourceName':AD,'status':'PAUSED','ad':{'type':'RESPONSIVE_SEARCH_AD','finalUrls':['https://example.com/']},'policySummary':{'approvalStatus':'APPROVED','reviewStatus':'REVIEWED'}}}]
    return inv
def act(t,target,**kwargs):return plan({'type':t,'target':target,**kwargs})
def built(t,target,inv=None,**kwargs):return o.build(C2,act(t,target,**kwargs),fixture() if inv is None else inv)
class SearchActions(unittest.TestCase):
    def setUp(self):
        env=patch.dict(os.environ,{'BORJA_ADS_CUSTOMER_ID':CID});env.start();self.addCleanup(env.stop)
    def test_create_groups_paused_and_verify_identity(self):
        p=act('create_ad_group',CAM,name='Nueva',cpc_eur=.8)
        out=o.build(C2,p,fixture())
        obj=out['operations'][0]['adGroupOperation']['create']
        self.assertEqual(obj,{'campaign':CAM,'name':'Nueva','type':'SEARCH_STANDARD','status':'PAUSED','cpcBidMicros':'800000'})
        new=BASE+'/adGroups/99'
        inv=fixture();inv['groups'].append({'campaign':{'id':'10'},'adGroup':{**obj,'resourceName':new,'id':'99'}})
        with patch.object(o,'inventory',return_value=inv):
            self.assertTrue(o.verify(C2,p,{'mutateOperationResponses':[{'adGroupResult':{'resourceName':new}}]})['all_verified'])
            inv['groups'][-1]['campaign']['id']='77'
            self.assertFalse(o.verify(C2,p,{'mutateOperationResponses':[{'adGroupResult':{'resourceName':new}}]})['all_verified'])
        for args in ({'name':'Fisio','cpc_eur':.8},{'name':'Nueva','cpc_eur':11},{'name':'Nueva'}):
            with self.assertRaises(e.Problem):built('create_ad_group',CAM,**args)
    def test_smart_group_no_manual_bid(self):
        inv=fixture();inv['campaign_config'][0]['campaign']['biddingStrategyType']='MAXIMIZE_CONVERSIONS'
        self.assertNotIn('cpcBidMicros',built('create_ad_group',CAM,inv,name='Smart')['operations'][0]['adGroupOperation']['create'])
        with self.assertRaises(e.Problem):built('create_ad_group',CAM,inv,name='Smart',cpc_eur=.8)
    def test_manual_switch_only_paused_no_portfolio(self):
        inv=fixture();cam=inv['campaign_config'][0]['campaign'];cam['biddingStrategyType']='MAXIMIZE_CONVERSIONS'
        op=built('set_manual_cpc',CAM,inv)['operations'][0]['campaignOperation']
        self.assertEqual(op,{'update':{'resourceName':CAM,'manualCpc':{'enhancedCpcEnabled':False}},'updateMask':'manual_cpc.enhanced_cpc_enabled'})
        cam['status']='ENABLED'
        with self.assertRaises(e.Problem):built('set_manual_cpc',CAM,inv)
        cam['status']='PAUSED';cam['biddingStrategy']='portfolio'
        with self.assertRaises(e.Problem):built('set_manual_cpc',CAM,inv)
    def test_cpc_bounds_and_micros(self):
        for t,target,kind in [('set_group_cpc',GROUP,'adGroup'),('set_keyword_cpc',KW,'adGroupCriterion')]:
            with self.subTest(t=t):
                r=built(t,target,cpc_eur=1.2)
                self.assertEqual(r['operations'][0][kind+'Operation'],{'update':{'resourceName':target,'cpcBidMicros':'1200000'},'updateMask':'cpc_bid_micros'})
                for value in (1.21,0,True,0.123,11):
                    with self.assertRaises(e.Problem):built(t,target,cpc_eur=value)
                inv=fixture();inv['campaign_config'][0]['campaign']['biddingStrategyType']='MAXIMIZE_CONVERSIONS'
                with self.assertRaises(e.Problem):built(t,target,inv,cpc_eur=.9)
    def test_active_requires_measurement_and_budget(self):
        inv=fixture();inv['campaign_config'][0]['campaign']['status']='ENABLED'
        with self.assertRaises(e.Problem):built('set_group_cpc',GROUP,inv,cpc_eur=.9)
        self.assertTrue(o.build(certified(C2),act('set_group_cpc',GROUP,cpc_eur=.9),inv)['operations'])
    def test_group_keyword_ad_status_and_group_readiness(self):
        inv=fixture()
        self.assertEqual(built('enable_keyword',KW,inv)['operations'][0]['adGroupCriterionOperation']['update']['status'],'ENABLED')
        self.assertEqual(built('enable_ad',AD,inv)['operations'][0]['adGroupAdOperation']['update']['status'],'ENABLED')
        with self.assertRaises(e.Problem):built('enable_ad_group',GROUP,inv)
        inv['keyword_config'][0]['adGroupCriterion']['status']='ENABLED';inv['ads'][0]['adGroupAd']['status']='ENABLED'
        self.assertEqual(built('enable_ad_group',GROUP,inv)['operations'][0]['adGroupOperation']['update']['status'],'ENABLED')
        inv['groups'][0]['adGroup']['status']='ENABLED'
        self.assertEqual(built('pause_ad_group',GROUP,inv)['operations'][0]['adGroupOperation']['update']['status'],'PAUSED')
    def test_limited_requires_staged_reviewed_and_constraints(self):
        inv=fixture();policy=inv['ads'][0]['adGroupAd']['policySummary']
        policy.update(approvalStatus='APPROVED_LIMITED',policyTopicEntries=[{'topic':'EXAMPLE','type':'LIMITED','constraints':[{'countryConstraintList':{'countries':['geoTargetConstants/1']}}]}])
        out=built('enable_ad',AD,inv)
        self.assertEqual(out['diff'][0]['before']['policy']['approvalStatus'],'APPROVED_LIMITED')
        for change in ({'approvalStatus':'DISAPPROVED'},{'reviewStatus':'REVIEW_IN_PROGRESS'},{'policyTopicEntries':[]},{'policyTopicEntries':[{'topic':'X','type':'FULLY_LIMITED'}]}):
            bad=copy.deepcopy(inv);bad['ads'][0]['adGroupAd']['policySummary'].update(change)
            with self.assertRaises(e.Problem):built('enable_ad',AD,bad)
        inv['campaign_config'][0]['campaign']['status']='ENABLED'
        with self.assertRaises(e.Problem):o.build(certified(C2),act('enable_ad',AD),inv)
    def test_group_negative_and_accent_warning(self):
        inv=fixture()
        with self.assertRaises(e.Problem):built('add_group_negative',GROUP,inv,text='fisioterapia',match='PHRASE')
        out=built('add_group_negative',GROUP,inv,text='fisioterapía',match='PHRASE')
        self.assertTrue(out['warnings']);self.assertTrue(out['operations'][0]['adGroupCriterionOperation']['create']['negative'])
        inv['negatives']=[{'campaign':{'id':'10'},'campaignCriterion':{'keyword':{'text':'gratis','matchType':'EXACT'}}}]
        self.assertTrue(built('add_group_negative',GROUP,inv,text='gratis',match='PHRASE')['operations'])
        with self.assertRaises(e.Problem):built('add_group_negative',GROUP,inv,text='gratis',match='EXACT')
    def test_shared_negatives_are_scoped_and_fingerprinted(self):
        inv=fixture();p=act('add_keyword',GROUP,text='gratis madrid',match='EXACT')
        before=o.build(C2,p,inv)['fingerprint']
        inv['shared_negatives']={'entries':[{'campaign_id':'99','keyword':{'text':'gratis','matchType':'PHRASE'}}]}
        self.assertNotEqual(before,o.build(C2,p,inv)['fingerprint'])
        inv['shared_negatives']['entries'][0]['campaign_id']='*'
        with self.assertRaises(e.Problem):o.build(C2,p,inv)
    def test_read_shared_linked_only_foreign_fail_closed(self):
        shared=BASE+'/sharedSets/1'
        link={'campaignSharedSet':{'campaign':CAM,'sharedSet':shared,'status':'ENABLED'},'sharedSet':{'type':'NEGATIVE_KEYWORDS','status':'ENABLED'}}
        account={'customerNegativeCriterion':{'negativeKeywordList':{'sharedSet':shared}}}
        kw={'sharedCriterion':{'sharedSet':shared,'resourceName':BASE+'/sharedCriteria/1~2','keyword':{'text':'gratis','matchType':'PHRASE'}}}
        with patch.object(e,'query',side_effect=[[link],[account],[kw]]) as q:
            out=kg.read_shared(C2)
            self.assertEqual({x['campaign_id'] for x in out['entries']},{'*','10'})
            self.assertIn(shared,q.call_args.args[1])
        link['campaignSharedSet']['sharedSet']='customers/9999999999/sharedSets/1'
        with patch.object(e,'query',side_effect=[[link],[]]):
            with self.assertRaises(e.Problem):kg.read_shared(C2)
    def test_validate_only_and_explicit_review_guard(self):
        p=act('set_group_cpc',GROUP,cpc_eur=.8)
        with patch.object(o,'inventory',return_value=fixture()),patch.object(e,'ads',return_value={}) as ads:
            v=o.validate(C2,p)
        self.assertTrue(ads.call_args.args[2]['validateOnly'])
        with patch.dict(os.environ,{'ALLOW_ADS_WRITE':'true'}),patch.object(e,'ads') as ads,patch.object(o,'validate',return_value=v):
            with self.assertRaises(e.Problem):o.execute(C2,p,v['fingerprint'])
            ads.assert_not_called()
        with patch.dict(os.environ,{'ALLOW_ADS_WRITE':'true'}),patch.object(e,'ads') as ads,patch.object(o,'validate',return_value=v),patch.object(o,'read',return_value=fixture()['campaign_config']),patch.object(e,'report',return_value=[{'customer':{'id':CID,'currencyCode':'EUR'}}]):
            o.execute(C2,p,v['fingerprint'],reviewed_diff=True)
            self.assertFalse(ads.call_args.args[2]['validateOnly'])
    def test_enable_group_landing_and_shared_lists_are_revalidated(self):
        inv=fixture();inv['ads'][0]['adGroupAd']['status']='ENABLED'
        inv['keyword_config'][0]['adGroupCriterion']['status']='ENABLED'
        p=act('enable_ad_group',GROUP)
        with patch.object(o,'inventory',return_value=inv),patch.object(kg,'read_shared',return_value={'entries':[]}) as shared,patch.object(o,'check_landing',return_value={'status':404}) as landing,patch.object(e,'ads') as ads:
            with self.assertRaises(e.Problem):o.validate(C2,p)
            shared.assert_called_once();landing.assert_called_once_with(C2,'https://example.com/');ads.assert_not_called()
        with patch.object(o,'inventory',return_value=inv),patch.object(kg,'read_shared',return_value={'entries':[]}),patch.object(o,'check_landing',return_value={'status':200}),patch.object(e,'ads',return_value={}) as ads:
            o.validate(C2,p)
            self.assertTrue(ads.call_args.args[2]['validateOnly'])

    def test_new_action_rejects_campaign_state_change_before_write(self):
        inv=fixture();p=act('set_group_cpc',GROUP,cpc_eur=.8)
        v=o.build(C2,p,inv)
        inv['campaign_config'][0]['campaign']['status']='ENABLED'
        with patch.dict(os.environ,{'ALLOW_ADS_WRITE':'true'}),patch.object(e,'ads') as ads,patch.object(o,'validate',return_value=v),patch.object(o,'read',return_value=inv['campaign_config']):
            with self.assertRaises(e.Problem):o.execute(C2,p,v['fingerprint'],reviewed_diff=True)
            ads.assert_not_called()

    def test_scope_read_and_negative_warning(self):
        with patch.object(kg,'read_shared',return_value={'entries':[{'campaign_id':'*'},{'campaign_id':'10'},{'campaign_id':'99'}]}):
            self.assertEqual(len(o.read(C2,'shared_negatives',campaign_id='10')),2)
            self.assertEqual(len(o.read(C2,'shared_negatives')),3)

    def test_schema_and_separation(self):
        p=act('create_ad_group',CAM,name='Nuevo',cpc_eur=.8)
        self.assertEqual(proposal_arguments.parse(C2,{'plan':p})['actions'][0]['cpc_eur'],'0.8')
        with self.assertRaises(e.Problem):o.action_plan(C2,plan({'type':'set_group_cpc','target':GROUP,'cpc_eur':.9},{'type':'pause_campaign','target':CAM}))
        with self.assertRaises(e.Problem):built('enable_ad','customers/9999999999/adGroupAds/1~2')
    def test_landing_by_group_in_new_campaign(self):
        p={'name':'Search','monthly_budget':100,'max_cpc':.5,'landing':'https://example.com/','geo_ids':['1'],'negatives':[],'groups':[{'name':'Fisio','landing':'https://example.com/fisio','keywords':[{'text':'fisio','match':'EXACT'}],'headlines':['Uno','Dos','Tres'],'descriptions':['Primera','Segunda']}]}
        ops=e.operations(C2,p)
        self.assertEqual([x['adGroupAdOperation']['create']['ad']['finalUrls'] for x in ops if 'adGroupAdOperation' in x],[['https://example.com/fisio']])
        p['groups'][0]['landing']='https://evil.example/fisio'
        with self.assertRaises(e.Problem):e.validate_plan(C2,p)

class SearchChatGate(unittest.TestCase):
    def test_new_action_requires_validated_exact_diff_no_shortcut(self):
        fx=integration.ContextHTTP();fx.setUp();self.addCleanup(fx.tearDown)
        c=fx.clients[0];target='customers/1111111111/adGroups/12'
        p=act('set_group_cpc',target,cpc_eur=.8)
        with patch.dict(os.environ,{'ALLOW_ADS_WRITE':'true'}):
            rec=app.save_work(c,'optimization',o.action_plan(c,p))
            with self.assertRaises(e.Problem):app.validate_apply(c,'work',rec)
            v={'fingerprint':'new','diff':[{'campaign_id':'1'}]}
            with patch.object(o,'validate',return_value=v):
                outcomes=app.execute_chat_drafts(c,{'changes':[rec['id']]})
            self.assertEqual(outcomes[0]['status'],'VALIDATED')
            done=app.get_work(c,rec['id'])
            with self.assertRaises(e.Problem):app.execute_validated_record(c,'work',done)
            with patch.object(app,'apply_work',return_value={'status':'VERIFIED'}) as apply:
                with self.assertRaises(e.Problem):app.approve_saved(c,'work',done,p['title'],'wrong')
                app.approve_saved(c,'work',done,p['title'],'new')
                apply.assert_called_once()
                self.assertTrue(apply.call_args.kwargs['reviewed_diff'])
