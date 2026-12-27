"""Integration pilot regressions with synthetic Google/LLM responses."""
import json,os,unittest,copy
from unittest.mock import patch,Mock
from altamira.ai import assistant as ai, proposal_arguments as pa
from altamira.evidence import integrated_audit as multi
from altamira.ads import optimization as o
from altamira.core import engine as e
from altamira.web import app
from tests.ads.test_optimization import INV,CAM,CID,C as BASE
from tests.ai.test_model_protocol import response,tool
from tests.evidence import test_context_integration as integration

C={**BASE,'ga4_property':'123','gtm_account':'456','gtm_container':'789','gsc_site':'sc-domain:example.com'}
PROMPT='Realiza una auditoría integral usando Google Ads, GA4, Tag Manager y Search Console. Guarda un diagnóstico y prepara un plan de optimización. No ejecutes cambios.'
PLAN={'title':'Revisión de red','objective':'Segmentar Search','evaluation':'Revisar datos a 14 días','actions':[{'type':'disable_partners','target':CAM,'reason':'Revisión de la red adicional configurada.'}]}
ENV={'AI_PROVIDER':'openrouter','AI_TOOLS':'true','AI_MODEL':'','AI_FALLBACK_MODEL':'','OPENROUTER_API_KEY':'fake','OPENROUTER_MODEL':'fixture','OPENROUTER_FALLBACK_MODEL':'','BORJA_ADS_CUSTOMER_ID':CID}
D={'period':['2026-11-20','2026-12-19'],'previous_period':['2026-10-21','2026-11-19'],'lag_days':3,
   'current':{'clicks':20,'cost':5,'conversions':0},'previous':None,'flags':[],'errors':{},
   'data':{**INV,'account':[{'customer':{'currencyCode':'EUR'}}],
           'campaign_performance':[{'campaign':{'id':'10'},'metrics':{'clicks':20,'costMicros':'5000000','conversions':0}}],
           'term_performance':[{'searchTermView':{'searchTerm':'PRIVATE-TERM'}}],
           'conversions':[],'account_goals':[],'goals':[],'goal_config':[],'conversion_breakdown':[]}}
GA={'dimensionHeaders':[{'name':'sessionDefaultChannelGroup'},{'name':'eventName'}],
    'metricHeaders':[{'name':'keyEvents'},{'name':'eventCount'}],
    'rows':[{'dimensionValues':[{'value':'Paid Search'},{'value':'form_submit'}],'metricValues':[{'value':'1'},{'value':'3'}]},
            {'dimensionValues':[{'value':'Organic Search'},{'value':'form_submit'}],'metricValues':[{'value':'2'},{'value':'4'}]}],'rowCount':2}
M={'ads_period':D['period'],'ga4_period':['2026-11-22','2026-12-21'],'actions':[],'errors':{},'verified_measurement':False,
   'data':{'ga4':GA,'ga4_key_events':{'rows':[{'eventName':'form_submit'}]},'gtm_live':{'counts':{'tags':8},'tags':[]},'conversions':[],'goal_config':[],'goals':[],'account_goals':[],'conversion_breakdown':[]}}
SEO={'id':'s1','kind':'seo_scan','status':'COMPLETE','created':'2026-12-23','day':'2026-12-23','days':28,'property':'sc-domain:example.com',
     'result':{'period':['2026-11-22','2026-12-19'],'previous_period':['2026-10-25','2026-11-21'],'site':{'current':{'clicks':10}},'coverage':{},'errors':{},'opportunities':[],'overlap':[],'keywords':[]}}
class Integrated(unittest.TestCase):
    def invoke(self,responses,m=M,d=D):
        record=Mock();save_diag=Mock(return_value={'id':'d1'});save_change=Mock(return_value={'id':'p1'})
        cx=Mock()
        with patch.dict(os.environ,ENV),patch.object(e,'request',side_effect=responses) as provider,patch.object(o,'diagnosis',return_value=d) as diag,patch.object(o,'measurement_audit',return_value=m) as measurement,patch.object(multi.seo,'scan',return_value=SEO),patch.object(multi.cro,'config',return_value={'pages':[]}),patch.object(o,'execute') as execute,patch.object(o,'validate') as validate:
            r=ai.chat(C,[{'role':'user','content':PROMPT}],Mock(),save_change,save_diag,context_service=cx,record_tool=record)
            execute.assert_not_called();validate.assert_not_called();diag.assert_called_once_with(C,30)
            measurement.assert_called_once_with(C,30,ads_diagnosis=d)
        return r,provider,save_diag,save_change,record
    def test_scoped_read_only_workflow_repairs_native_plan_and_saves(self):
        r,model,diag,save,record=self.invoke([response(calls=[tool('propose_changes',{'plan':'not a plan'})]),response(calls=[tool('propose_changes',{'plan':json.dumps(PLAN)})])])
        self.assertEqual(r['changes'],['p1']);self.assertEqual(r['audits'],['d1']);self.assertTrue(r['read_only'])
        self.assertEqual(model.call_count,2);save.assert_called_once()
        self.assertIn('plan debe ser un objeto JSON',model.call_args.args[1]['messages'][-1]['content'])
        self.assertIn('form_submit: eventos 7, eventos clave 3',r['answer'])
        self.assertIn('GTM publicado',r['answer']);self.assertIn('Propuesta guardada',r['answer'])
        self.assertIn('measurement:ga4',[x['tool'] for x in r['trace']])
        self.assertEqual(diag.call_args.args[1]['integrated']['measurement']['sources']['gtm_live'],'read_ok')
        for call in model.call_args_list:
            self.assertNotIn('PRIVATE-TERM',str(call.args[1]))
            self.assertEqual([x['function']['name'] for x in call.args[1]['tools']],['propose_changes'])
    def test_empty_or_length_local_report_still_saved_no_fake_draft(self):
        r,model,diag,save,_=self.invoke([response(finish='length'),response(finish='length')])
        self.assertEqual(r['audits'],['d1']);self.assertEqual(r['changes'],[]);save.assert_not_called()
        self.assertIn('Plan de trabajo local',r['answer']);self.assertIn('No se obtuvo una propuesta válida',r['answer'])
    def test_blocked_plan_never_saved(self):
        bad={**PLAN,'actions':[{'type':'enable_campaign','target':CAM,'reason':'Activar'}]}
        r,_,_,save,_=self.invoke([response(calls=[tool('propose_changes',{'plan':bad})]),response('Primero verificar medición.')])
        save.assert_not_called();self.assertEqual(r['changes'],[]);self.assertIn('No se guardó una propuesta',r['answer'])
    def test_source_error_not_zero_and_no_unsafe_plan(self):
        m=copy.deepcopy(M);del m['data']['ga4'];m['errors']['ga4']='scope_missing'
        d=copy.deepcopy(D);del d['data']['keyword_config']
        r,_,_,save,_=self.invoke([response(calls=[tool('propose_changes',{'plan':PLAN})]),response('Inventario incompleto.')],m,d)
        save.assert_not_called();self.assertIn('ga4: error',r['answer']);self.assertNotIn('form_submit: eventos 0',r['answer'])
    def test_snapshot_reuse_no_duplicate_ads_reads(self):
        with patch.object(o,'read') as read,patch.object(o,'ga4',return_value=GA),patch.object(o.measurement_api,'key_events',return_value={'rows':[]}),patch.object(o.measurement_api,'gtm_live',return_value={'counts':{}}),patch.object(e,'token',return_value='synthetic'),patch.object(e,'request',return_value={'dimensions':[]}):
            m=o.measurement_audit(C,30,ads_diagnosis=D)
        read.assert_not_called();self.assertEqual(m['ads_period'],D['period'])
    def test_plan_prose_and_extra_fields_rejected_and_serialized_native_accepted(self):
        with patch.dict(os.environ,ENV):
            self.assertEqual(pa.parse(C,{'plan':json.dumps(PLAN)})['title'],PLAN['title'])
            for payload in ({'plan':'markdown'},{'plan':{**PLAN,'actions':[]}}, {'plan':{**PLAN,'extra':'unknown'}}):
                with self.assertRaises(e.Problem):pa.parse(C,payload)
    def test_intent(self):
        self.assertTrue(multi.requested(PROMPT));self.assertFalse(multi.requested('Audita Google Ads y GA4. No ejecutes cambios.'))
        self.assertTrue(multi.read_only('Prepara propuesta. Sin aplicar cambios.'))

class ReadOnlyGuard(unittest.TestCase):
    def test_explicit_read_only_blocks_execution_even_with_ui_consent(self):
        fx=integration.ContextHTTP();fx.setUp();self.addCleanup(fx.tearDown)
        c=fx.clients[0]
        result={'answer':'Audit','completion':'model','trace':[],'changes':[],'plans':[],'audits':[]}
        with patch.object(app.ai,'chat',return_value=result),patch.object(app,'auto_apply') as auto,patch.object(app,'execute_chat_drafts') as exe:
            out=app.run_chat(c,'Prepara borrador. No ejecutes cambios.',execute_validated=True)
        auto.assert_not_called();exe.assert_not_called();self.assertIn('bloquea la ejecución',out['answer'])
if __name__=='__main__':unittest.main()
