import copy,os,unittest
from unittest.mock import patch,Mock
from altamira.ai import assistant as ai
from altamira.core import engine as e
from altamira.ads import optimization as o
from altamira.measurement import measurement_reporting as mr, measurement as api
from altamira.web import app
from altamira.evidence.context_service import ContextService
from tests.evidence import test_context_integration as integration
from tests.evidence.test_integrated_audit import M,C,ENV
from tests.ads.test_optimization import CID,CAM,INV

PROMPT='Realiza una auditoría en vivo de la medición de Daniela. Comprueba todas las acciones de conversión, los objetivos predeterminados de la cuenta y los objetivos efectivos de cada campaña. Verifica que form_submit es la única acción principal utilizada para optimizar pujas. Comprueba el vínculo con GA4, la evidencia reciente de eventos y los requisitos pendientes para certificar la medición. Guarda el diagnóstico y no ejecutes cambios.'
RES='customers/'+CID+'/conversionActions/'
CAM2='customers/'+CID+'/campaigns/20'

def goal(category,biddable,cam=None):
    g={'category':category,'origin':'WEBSITE','biddable':biddable}
    if cam:g['campaign']=cam
    return {'campaignConversionGoal' if cam else 'customerConversionGoal':g}

def fixture():
    m=copy.deepcopy(M)
    m['actions']=[{'id':'99','resourceName':RES+'99','name':'form_submit','category':'SUBMIT_LEAD_FORM','origin':'WEBSITE','primaryForGoal':True,'status':'ENABLED','observed':None},
                  {'id':'98','resourceName':RES+'98','name':'page_view','category':'PAGE_VIEW','origin':'WEBSITE','primaryForGoal':False,'status':'ENABLED','observed':{'allConversions':5,'conversions':0}}]
    d=m['data'];d['conversions']=[{'conversionAction':a} for a in m['actions']]
    d['campaign_config']=[*INV['campaign_config'],{'campaign':{'id':'20','resourceName':CAM2,'name':'Other','status':'PAUSED'}}]
    d['goal_config']=[{'conversionGoalCampaignConfig':{'campaign':CAM,'goalConfigLevel':'CAMPAIGN'}}, {'conversionGoalCampaignConfig':{'campaign':CAM2,'goalConfigLevel':'CUSTOMER'}}]
    d['goals']=[goal('SUBMIT_LEAD_FORM',True,CAM),goal('PAGE_VIEW',True,CAM)]
    d['account_goals']=[goal('SUBMIT_LEAD_FORM',True),goal('PAGE_VIEW',False)]
    return m

class MeasurementReporting(unittest.TestCase):
    def test_exact_pilot_prompt_routed_without_provider_or_history(self):
        m=fixture();store=Mock(return_value={'id':'fresh'});changes=Mock();record=Mock();ctx=Mock()
        with patch.dict(os.environ,ENV),patch.object(o,'measurement_audit',return_value=m) as audit,patch.object(o,'read',return_value=m['data']['campaign_config']) as read,patch.object(api,'ads_link',return_value={'status':'direct_link_found','adsPersonalizationEnabled':False}),patch.object(api,'auto_tagging',return_value={'enabled':True}),patch.object(ai.providers,'configured',side_effect=AssertionError('No provider')),patch.object(o,'execute') as execute,patch.object(o,'validate') as validate:
            r=ai.chat(C,[{'role':'assistant','content':'Old response: prepare_strategic_memory'},{'role':'user','content':PROMPT}],Mock(),changes,store,context_service=ctx,record_tool=record)
            audit.assert_called_once_with(C,30);read.assert_called_once_with(C,'campaign_config',30);execute.assert_not_called();validate.assert_not_called()
        ctx.summary.assert_not_called();changes.assert_not_called();store.assert_called_once()
        self.assertTrue(r['read_only']);self.assertEqual(r['audits'],['fresh']);self.assertEqual(r['changes'],[])
        self.assertIn('PAGE_VIEW/WEBSITE: pujable sin primaria',r['answer']);self.assertIn('direct_link_found',r['answer']);self.assertIn('form_submit: 7 eventos, 3 clave',r['answer']);self.assertNotIn('prepare_strategic_memory',r['answer'])
        saved=store.call_args.args[1];self.assertEqual(saved['scope'],'measurement');self.assertIsNone(saved['current'])
        self.assertFalse(saved['integrated']['measurement']['verified_measurement']);self.assertEqual(saved['data']['effective_goals'][1]['review'],'CONFIG_READ_OK')
    def test_custom_and_missing_are_not_success(self):
        m=fixture();m['data']['goal_config'][0]['conversionGoalCampaignConfig']['customConversionGoal']='foreign'
        del m['data']['account_goals'];m['errors']['account_goals']='permission_denied'
        result=mr.effective(C,m)
        self.assertEqual([x['review'] for x in result['campaigns']],['CUSTOM_REVIEW','INCOMPLETE'])
    def test_truncation_or_unknown_configuration_never_certifies(self):
        m=fixture();m['data']['goals']*=250
        self.assertEqual(mr.effective(C,m)['campaigns'][0]['review'],'INCOMPLETE')
        m=fixture();del m['data']['account_goals'][0]['customerConversionGoal']['biddable']
        self.assertEqual(mr.effective(C,m)['campaigns'][1]['review'],'INCOMPLETE')
    def test_live_v26_proto3_goals_reconstruct_pilot_without_certifying_measurement(self):
        m=fixture()
        for kind,key in [('goals','campaignConversionGoal'),('account_goals','customerConversionGoal')]:
            raw=m['data'][kind]
            del raw[1][key]['biddable']
            with patch.dict(os.environ,{**ENV,'GOOGLE_ADS_API_VERSION':'v26'}),patch.object(e,'query',return_value=raw) as query:
                m['data'][kind]=o.read(C,kind)
            self.assertIn('.biddable',query.call_args.args[1])
            self.assertIs(m['data'][kind][0][key]['biddable'],True)
            self.assertIs(m['data'][kind][1][key]['biddable'],False)
            self.assertEqual(m['data'][kind][1][key]['biddableSource'],'proto3_default_v26')
            self.assertNotIn('biddable',raw[1][key])
        result=mr.effective(C,m)
        self.assertEqual([x['review'] for x in result['campaigns']],['CONFIG_READ_OK','CONFIG_READ_OK'])
        for a in result['campaigns']:
            self.assertEqual([x['resourceName'] for x in a['effective_primary_actions']],[RES+'99'])
            self.assertEqual(a['goals'][1]['biddable_source'],'proto3_default_v26')
        self.assertFalse(o.profile(C)['verified_measurement'])
    def test_live_normalization_does_not_invent_invalid_or_other_fields(self):
        for kind,key,cam in [('goals','campaignConversionGoal',CAM),('account_goals','customerConversionGoal',None)]:
            explicit=[goal('PAGE_VIEW',v,cam) for v in (False,None,'false',0)]
            incomplete=goal('PAGE_VIEW',False,cam);del incomplete[key]['biddable'];del incomplete[key]['origin']
            default=goal('PAGE_VIEW',False,cam);del default[key]['biddable']
            rows=explicit+[incomplete]
            with patch.dict(os.environ,{**ENV,'GOOGLE_ADS_API_VERSION':'v26'}),patch.object(e,'query',return_value=rows):
                self.assertEqual(o.read(C,kind),rows)
            with patch.dict(os.environ,{**ENV,'GOOGLE_ADS_API_VERSION':'v25'}),patch.object(e,'query',return_value=[default]):
                self.assertEqual(o.read(C,kind),[default])
        with patch.dict(os.environ,{**ENV,'GOOGLE_ADS_API_VERSION':'v26'}),patch.object(e,'query',return_value=[{'campaign':{'id':'10'}}]):
            self.assertEqual(o.read(C,'campaign_config'),[{'campaign':{'id':'10'}}])
    def test_route_is_narrow_and_readonly(self):
        self.assertTrue(mr.requested(PROMPT));self.assertFalse(mr.requested('Audita medición y cambia Ads.'));self.assertFalse(mr.requested('Audita SEO, medición y keywords. No ejecutes cambios.'))
    def test_direct_ga4_link_scoped_and_paginated(self):
        with patch.dict(os.environ,ENV),patch.object(api,'get',side_effect=[{'googleAdsLinks':[{'customerId':'9999999999','creatorEmailAddress':'secret@example.com'}],'nextPageToken':'p2'},{'googleAdsLinks':[{'customerId':CID,'adsPersonalizationEnabled':False,'creatorEmailAddress':'secret@example.com'}]}]) as get:
            result=api.ads_link(C)
            self.assertEqual(result,{'status':'direct_link_found','adsPersonalizationEnabled':False});self.assertEqual(get.call_count,2)
        with patch.dict(os.environ,ENV),patch.object(api,'get',return_value={'googleAdsLinks':[]}):
            self.assertEqual(api.ads_link(C)['status'],'no_direct_link_found')
    def test_auto_tagging_false_distinct_from_missing(self):
        with patch.dict(os.environ,ENV),patch.object(e,'query',return_value=[{'customer':{'id':CID,'autoTaggingEnabled':False}}]):
            self.assertIs(api.auto_tagging(C)['enabled'],False)
        with patch.dict(os.environ,ENV),patch.object(e,'query',return_value=[{'customer':{'id':CID}}]):
            self.assertIsNone(api.auto_tagging(C)['enabled'])
    def test_scoped_diagnosis_keeps_general_memory_and_is_retrievable(self):
        fx=integration.ContextHTTP();fx.setUp();self.addCleanup(fx.tearDown);c=fx.clients[0]
        general=app.save_work(c,'diagnosis',fx.diag,'COMPLETE')
        scoped=app.save_work(c,'diagnosis',{'scope':'measurement','period':['2026-12-01','2026-12-25'],'data':{'effective_goals':[{'campaign':{'id':'10','name':'Search'}}]}},'COMPLETE')
        cx=ContextService(app.db,c);summary=cx.summary()
        self.assertEqual(summary['latest_diagnosis']['id'],general['id']);self.assertEqual(summary['latest_measurement_diagnosis']['id'],scoped['id'])
        self.assertEqual(cx.query('get_diagnosis',{'diagnosis_id':scoped['id'],'dataset':'effective_goals','campaign_id':'10'})['rows']['total'],1)

if __name__=='__main__':unittest.main()
