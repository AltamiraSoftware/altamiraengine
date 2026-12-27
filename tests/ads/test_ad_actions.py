"""Advanced creative lifecycle regression; only mocked Google requests."""
import copy,os,unittest
from unittest.mock import patch
from altamira.core import engine as e
from altamira.ads import optimization as o, ad_actions as aa, search_actions as sa
from altamira.ai import proposal_arguments
from tests.ads.test_search_actions import fixture,act,C2,AD,CAM,GROUP,BASE,CID,certified

ASSET=BASE+'/assets/90'
LIMITED={'approvalStatus':'APPROVED_LIMITED','reviewStatus':'REVIEWED'}
APPROVED={'approvalStatus':'APPROVED','reviewStatus':'REVIEWED'}
LINK=BASE+'/campaignAssets/10~90~SITELINK'
GROUP_LINK=BASE+'/adGroupAssets/11~90~SITELINK'
URL='https://example.com/'
def inventory():
    inv=fixture()
    inv['rsa_config']=copy.deepcopy(inv['ads'])
    inv['rsa_config'][0]['adGroupAd']['ad'].update(id='21',responsiveSearchAd={'headlines':[{'text':'Terapia profesional','pinnedField':'HEADLINE_1'},{'text':'Consulta en Madrid'},{'text':'Pide información'}],'descriptions':[{'text':'Atención profesional'},{'text':'Consulta disponibilidad'}],'path1':'terapia','path2':'consulta'},finalMobileUrls=[URL])
    inv['asset_catalog']=[{'asset':{'resourceName':ASSET,'id':'90','source':'ADVERTISER','type':'SITELINK','finalUrls':[URL],'sitelinkAsset':{'linkText':'Contacto'},'policySummary':APPROVED}}]
    inv['campaign_assets']=[{'campaign':{'id':'10'},'campaignAsset':{'resourceName':LINK,'asset':ASSET,'status':'PAUSED','fieldType':'SITELINK','source':'ADVERTISER'}}]
    inv['group_assets']=[];inv['customer_assets']=[]
    return inv

def build(t,target,inv=None,c=C2,**kw):
    return o.build(c,act(t,target,**kw),inventory() if inv is None else inv)

class AdvancedCreativeTests(unittest.TestCase):
    def setUp(self):
        env=patch.dict(os.environ,{'BORJA_ADS_CUSTOMER_ID':CID});env.start();self.addCleanup(env.stop)
    def test_edit_preserves_pins_paths_and_urls_and_only_updates_mask(self):
        inv=inventory()
        p=act('edit_rsa',AD,headlines=['Terapia profesional','Atención en Madrid','Pide información'])
        out=o.build(C2,p,inv)
        op=out['operations'][0]['adOperation']
        self.assertEqual(op['updateMask'],'responsive_search_ad.headlines')
        self.assertEqual(op['update']['resourceName'],BASE+'/ads/21')
        self.assertEqual(op['update']['responsiveSearchAd']['headlines'][0],{'text':'Terapia profesional','pinnedField':'HEADLINE_1'})
        self.assertEqual(out['diff'][0]['before']['path2'],'consulta')
        self.assertEqual(out['diff'][0]['after']['finalMobileUrls'],[URL])
        self.assertTrue('review' in out['warnings'][0] or 'revisión' in out['warnings'][0])
        with self.assertRaises(e.Problem):build('edit_rsa',AD,headlines=['Otra opción','Otra consulta','Pide información'])
    def test_explicit_pins_and_clear_paths(self):
        out=build('edit_rsa',AD,headlines=['Nuevo titular','Atención Madrid','Información'],headline_pins=['NONE','HEADLINE_2','NONE'],path1='',path2='')
        op=out['operations'][0]['adOperation']
        self.assertEqual(op['updateMask'],'responsive_search_ad.headlines,responsive_search_ad.path1,responsive_search_ad.path2')
        self.assertEqual(op['update']['responsiveSearchAd']['headlines'][1]['pinnedField'],'HEADLINE_2')
        self.assertEqual(op['update']['responsiveSearchAd']['path1'],'')
        for args in ({'path1':''},{'headline_pins':['NONE']},{'headlines':['a','b','c'],'headline_pins':['NONE','DESCRIPTION_1','NONE']},{'landing':'https://evil.example/'},{'path1':'te/rapia'}):
            with self.assertRaises(e.Problem):build('edit_rsa',AD,**args)
    def test_shared_ad_and_live_safety(self):
        inv=inventory();duplicate=copy.deepcopy(inv['rsa_config'][0]);duplicate['adGroupAd']['resourceName']=BASE+'/adGroupAds/12~21';inv['rsa_config'].append(duplicate)
        with self.assertRaises(e.Problem):build('edit_rsa',AD,inv,path2='nueva')
        inv=inventory();inv['campaign_config'][0]['campaign']['status']='ENABLED';inv['groups'][0]['adGroup']['status']='ENABLED';inv['rsa_config'][0]['adGroupAd']['status']='ENABLED'
        with self.assertRaises(e.Problem):build('edit_rsa',AD,inv,c=certified(C2),path2='nueva')
        sibling=copy.deepcopy(inv['rsa_config'][0]);sibling['adGroupAd']['resourceName']=BASE+'/adGroupAds/11~22';sibling['adGroupAd']['ad']['id']='22';inv['rsa_config'].append(sibling)
        with self.assertRaises(e.Problem):build('edit_rsa',AD,inv,path2='nueva')
        out=build('edit_rsa',AD,inv,c=certified(C2),path2='nueva')
        self.assertTrue(out['diff'][0]['requires_live_gate'])
        self.assertIsNotNone(out['exposure'])
    def test_create_three_assets_atomic_paused(self):
        for kind,kwargs,key in [('SITELINK',{'text':'Servicios','landing':URL,'description1':'Consulta los servicios','description2':'Reserva tu cita'},'sitelinkAsset'),('CALLOUT',{'text':'Atención personalizada'},'calloutAsset'),('STRUCTURED_SNIPPET',{'header':'Servicios','values':['Psicología','Consulta online','Terapia']},'structuredSnippetAsset')]:
            for parent,obj in [(CAM,'campaignAsset'),(GROUP,'adGroupAsset')]:
                with self.subTest(kind=kind,parent=parent):
                    out=build('create_asset_link',parent,asset_type=kind,**kwargs)
                    self.assertEqual(len(out['operations']),2)
                    create=out['operations'][0]['assetOperation']['create']
                    self.assertIn(key,create);self.assertNotIn('type',create)
                    self.assertEqual(create['resourceName'],BASE+'/assets/-1')
                    link=out['operations'][1][obj+'Operation']['create']
                    self.assertEqual(link,{'campaign' if parent==CAM else 'adGroup':parent,'asset':BASE+'/assets/-1','fieldType':kind,'status':'PAUSED'})
    def test_unsupported_duplicate_and_cross_account(self):
        for args in ({'asset_type':'SITELINK','text':'Contacto','landing':URL},{'asset_type':'SITELINK','text':'Nuevo','landing':URL,'description1':'Solo una'},{'asset_type':'IMAGE','text':'Imagen'},{'asset_type':'STRUCTURED_SNIPPET','header':'Inventado','values':['a','b','c']}):
            with self.assertRaises(e.Problem):build('create_asset_link',CAM,**args)
        with self.assertRaises(e.Problem):build('link_asset',CAM,asset_type='SITELINK',asset_resource=ASSET)
        with self.assertRaises(e.Problem):build('link_asset',GROUP,asset_type='SITELINK',asset_resource='customers/9999999999/assets/90')
        with self.assertRaises(e.Problem):build('pause_asset_link',BASE+'/customerAssets/90~SITELINK')
        out=build('link_asset',GROUP,asset_type='SITELINK',asset_resource=ASSET)
        self.assertEqual(out['operations'][0]['adGroupAssetOperation']['create']['status'],'PAUSED')
    def test_link_status_policy_scope_and_no_change_to_asset(self):
        inv=inventory();out=build('enable_asset_link',LINK,inv)
        self.assertEqual(out['operations'],[{'campaignAssetOperation':{'update':{'resourceName':LINK,'status':'ENABLED'},'updateMask':'status'}}])
        inv['asset_catalog'][0]['asset']['policySummary']=LIMITED
        with self.assertRaises(e.Problem):build('enable_asset_link',LINK,inv)
        inv['campaign_assets'][0]['campaignAsset']['status']='ENABLED'
        out=build('pause_asset_link',LINK,inv)
        self.assertEqual(out['operations'][0]['campaignAssetOperation']['update']['status'],'PAUSED')
        inv['campaign_assets'][0]['campaignAsset']['source']='AUTOMATICALLY_CREATED'
        with self.assertRaises(e.Problem):build('pause_asset_link',LINK,inv)
    def test_validate_only_and_exact_review_required(self):
        inv=inventory();p=act('create_asset_link',CAM,asset_type='CALLOUT',text='Atención personalizada')
        with patch.object(o,'read',side_effect=lambda c,k:inv[k]) as read,patch.object(e,'ads',return_value={}) as ads:
            out=o.validate(C2,p)
            self.assertEqual({x.args[1] for x in read.call_args_list},{'campaign_config',*aa.DEPS['create_asset_link']})
            self.assertTrue(ads.call_args.args[2]['validateOnly'])
            self.assertFalse(ads.call_args.args[2]['partialFailure'])
        with patch.dict(os.environ,{'ALLOW_ADS_WRITE':'true'}),patch.object(e,'ads') as ads,patch.object(o,'validate') as val:
            with self.assertRaises(e.Problem):o.execute(C2,p,out['fingerprint'])
            ads.assert_not_called();val.assert_not_called()
        for t in aa.TYPES:self.assertIn(t,sa.DIFF_REQUIRED);self.assertIn(t,sa.SINGLE_ACTION)
    def test_verify_exact_two_results_and_content(self):
        inv=inventory();p=act('create_asset_link',GROUP,asset_type='CALLOUT',text='Atención personalizada')
        draft=o.build(C2,p,inv);rn=BASE+'/assets/99';link=BASE+'/adGroupAssets/11~99~CALLOUT'
        inv['asset_catalog'].append({'asset':{'resourceName':rn,'type':'CALLOUT','calloutAsset':{'calloutText':'Atención personalizada'}}})
        inv['group_assets'].append({'campaign':{'id':'10'},'adGroup':{'id':'11'},'adGroupAsset':{'resourceName':link,'status':'PAUSED','asset':rn,'fieldType':'CALLOUT'}})
        res={'mutateOperationResponses':[{'assetResult':{'resourceName':rn}},{'adGroupAssetResult':{'resourceName':link}}]}
        with patch.object(o,'inventory',return_value=inv):
            self.assertFalse(o.verify(C2,p,res)['all_verified'])
            self.assertTrue(o.verify(C2,p,res,validated_diff=draft['diff'])['all_verified'])
            inv['asset_catalog'][-1]['asset']['calloutAsset']['calloutText']='Otro'
            self.assertFalse(o.verify(C2,p,res,validated_diff=draft['diff'])['all_verified'])
    def test_verify_rsa_checks_preserved_fields(self):
        inv=inventory();p=act('edit_rsa',AD,path2='nueva');draft=o.build(C2,p,inv)
        res={'mutateOperationResponses':[{'adResult':{'resourceName':BASE+'/ads/21'}}]}
        inv['rsa_config'][0]['adGroupAd']['ad']['responsiveSearchAd']['path2']='nueva'
        with patch.object(o,'inventory',return_value=inv):
            self.assertTrue(o.verify(C2,p,res,validated_diff=draft['diff'])['all_verified'])
            inv['rsa_config'][0]['adGroupAd']['ad']['responsiveSearchAd']['headlines'][0].pop('pinnedField')
            self.assertFalse(o.verify(C2,p,res,validated_diff=draft['diff'])['all_verified'])
    def test_schema_scoped_reports_and_single_action(self):
        p=act('edit_rsa',AD,path2='nueva');self.assertEqual(proposal_arguments.parse(C2,{'plan':p})['actions'][0]['path2'],'nueva')
        p['actions']+=act('pause_campaign',CAM)['actions']
        with self.assertRaises(e.Problem):o.action_plan(C2,p)
        with patch.object(e,'query',return_value=[]) as q:
            for kind in sorted(aa.SCOPED):
                o.read(C2,kind,30,campaign_id='10')
                sql=q.call_args.args[1];self.assertIn('campaign.id = 10 LIMIT',sql)
            for kind in aa.GLOBAL:
                with self.assertRaises(e.Problem):o.read(C2,kind,campaign_id='10')

    def test_creative_audit_preserves_missing_source_and_metrics(self):
        from altamira.ads import creative_audit as ca
        inv=inventory()
        def read(c,k,days=30,offset=0,**kw):
            if k=='ad_performance':raise e.Problem('Fuente sin permiso')
            if k in ('campaign_asset_performance','group_asset_performance'):return []
            return inv[k]
        with patch.object(o,'read',side_effect=read) as mockread:
            result=ca.audit(C2,'10')
        self.assertEqual(len(mockread.call_args_list),9)
        self.assertIsNone(result['ads'][0]['metrics'])
        self.assertIsNone(result['ads'][0]['previous_metrics'])
        self.assertNotEqual(result['period'],result['previous_period'])
        self.assertEqual(result['sources']['ad_performance']['status'],'unavailable')
        self.assertEqual(result['extension_association_counts']['campaign_assets'],{'SITELINK / PAUSED':1})
        self.assertEqual(result['groups'][0]['rsa_count'],1)
        self.assertIsNone(result['extension_performance']['campaign_asset_performance']['items'][0]['metrics'])

    def test_active_enable_link_and_landing_revalidation(self):
        inv=inventory();inv['campaign_config'][0]['campaign']['status']='ENABLED'
        p=act('enable_asset_link',LINK)
        with self.assertRaises(e.Problem):o.build(C2,p,inv)
        c=certified(C2)
        with patch.object(o,'read',side_effect=lambda c,k:inv[k]),patch.object(o,'check_landing',return_value={'status':404}),patch.object(e,'ads') as ads:
            with self.assertRaises(e.Problem):o.validate(c,p)
            ads.assert_not_called()
        out=o.build(c,p,inv);self.assertTrue(out['diff'][0]['requires_live_gate'])
        with patch.dict(os.environ,{'ALLOW_ADS_WRITE':'true'}),patch.object(o,'validate',return_value=out),patch.object(o,'read',return_value=inv['campaign_config']),patch.object(o.mg,'check',side_effect=e.Problem('Objetivos cambiaron')),patch.object(e,'ads') as ads:
            with self.assertRaises(e.Problem):o.execute(c,p,out['fingerprint'],reviewed_diff=True)
            ads.assert_not_called()
