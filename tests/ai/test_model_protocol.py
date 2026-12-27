"""Regression for leaked provider tool markup; all APIs are synthetic."""
import json,os,unittest
from unittest.mock import patch,Mock
from altamira.ai import assistant as ai, model_protocol as protocol
from altamira.core import engine as e
from altamira.ads import optimization as o
from altamira.web import app
from tests.evidence import test_context_integration as integration

C={'id':'demo','name':'Demo','sector':'Coaching','domain':'example.com','location':'Madrid','services':['Coaching'],'monthly_cap':100}
# Synthetic identifiers, same shape as the reported DSML incident.
CAM='12345678901'
RAW='<｜DSML｜ invoke name="read_detail"><｜DSML｜ parameter name="kind" string="true">keywords\\</｜DSML｜ parameter><｜DSML｜ parameter name="campaign_id" string="true">'+CAM+'\\</｜DSML｜ parameter>\\</｜DSML｜ invoke>'
ENV={'AI_PROVIDER':'openrouter','AI_TOOLS':'true','AI_MODEL':'','AI_FALLBACK_MODEL':'','OPENROUTER_API_KEY':'fake','OPENROUTER_MODEL':'fixture','OPENROUTER_FALLBACK_MODEL':'','DEMO_ADS_CUSTOMER_ID':'1234567890'}
def response(content='',calls=None,finish='stop'):
    return {'model':'fixture','choices':[{'finish_reason':finish,'message':{'content':content,'tool_calls':calls or []}}]}
def tool(name,args,ident='t'):
    return {'id':ident,'type':'function','function':{'name':name,'arguments':json.dumps(args)}}
def chat(messages,responses,**overrides):
    save=Mock(return_value={'id':'fixture'})
    record=Mock()
    with patch.dict(os.environ,{**ENV,**overrides}),patch.object(e,'request',side_effect=responses) as requests:
        result=ai.chat(C,messages,save,save,save,record_tool=record)
    return result,requests,save,record
def user(text='Consulta la configuración de la campaña.'):
    return [{'role':'user','content':text}]

class ProtocolRegression(unittest.TestCase):
    def test_exact_dsml_never_executes_as_text_native_retry(self):
        with patch.object(o,'read',return_value=[{'campaign':{'id':CAM}}]) as read:
            r,req,save,record=chat(user(),[response(RAW),response(calls=[tool('read_detail',{'kind':'keywords','campaign_id':CAM})]),response('La configuración está disponible.')])
        read.assert_called_once_with(C,'keyword_config',30,campaign_id=CAM)
        self.assertEqual(r['completion'],'recovered');self.assertIn('La configuración',r['answer'])
        self.assertNotIn('DSML',r['answer']);save.assert_not_called()
        self.assertTrue(any(x.args[:2]==('provider_protocol','error') for x in record.call_args_list))
        self.assertFalse(any(RAW in str(x.args[1]['messages']) for x in req.call_args_list))

    def test_repeated_markup_and_fallback_clean_synthesis(self):
        result,req,save,_=chat(user(),[response(RAW),response(RAW),response(RAW),response('Conclusión con la información disponible.')],AI_FALLBACK_MODEL='second')
        self.assertEqual(result['completion'],'recovered')
        self.assertIn('Conclusión',result['answer']);self.assertNotIn('DSML',result['answer'])
        self.assertEqual(req.call_count,4);self.assertNotIn('tools',req.call_args.args[1])
        self.assertEqual(req.call_args.args[1]['model'],'second');save.assert_not_called()

    def test_no_conclusion_if_all_models_bad(self):
        result,req,save,_=chat(user(),[response(RAW),response(RAW),response(RAW)])
        self.assertEqual(result['completion'],'fallback')
        self.assertNotIn('DSML',result['answer']);self.assertIn('No se ejecutarán cambios autónomos',result['answer'])
        save.assert_not_called()

    def test_mixed_native_and_markup_batch_not_executed(self):
        # Even a valid-looking structured call must not be executed if the
        # whole message mixes native and leaked protocols.
        r,_,save,_=chat(user(),[response(RAW,[tool('prepare_campaign',{'plan':{}})]),response('Sin nueva evidencia.')])
        self.assertEqual(r['completion'],'recovered');save.assert_not_called()
        self.assertEqual(r['plans'],[])

    def test_false_finish_and_text_only(self):
        for result in (response('',finish='tool_calls'),response([{'type':'text','text':RAW}])):
            with self.subTest(result=result):
                r,_,save,_=chat(user(),[result,response('Recuperado')])
                self.assertEqual(r['completion'],'recovered');self.assertNotIn(RAW,r['answer']);save.assert_not_called()
        r,_,save,_=chat(user(),[response(RAW)],AI_TOOLS='false')
        self.assertEqual(r['completion'],'fallback');self.assertNotIn('DSML',r['answer']);save.assert_not_called()

    def test_old_leaked_assistant_message_not_sent_to_provider(self):
        r,req,_,_=chat([{'role':'user','content':'Consulta Ads'},{'role':'assistant','content':RAW},{'role':'user','content':'Reintenta'}],[response('Respuesta limpia')])
        self.assertNotIn(RAW,str(req.call_args.args[1]['messages']))
        self.assertEqual(r['completion'],'model')

    def test_normal_mention_does_not_trigger_markup_detection(self):
        self.assertFalse(protocol.has_tool_markup('La herramienta read_detail consulta anuncios.'))
        self.assertTrue(protocol.has_tool_markup('<|DSML| invoke name="read_detail">'))
        self.assertTrue(protocol.has_tool_markup('<tool_call>'))

    def test_invalid_campaign_rejected_before_read(self):
        with patch.object(o,'read') as read:
            r,_,_,_=chat(user(),[response(calls=[tool('read_detail',{'kind':'ads','campaign_id':'1 OR 1 = 1'})]),response('No pude consultar.')])
        read.assert_not_called();self.assertEqual(r['trace'][0]['status'],'error')

    def test_distinct_campaign_evidence_survives_synthesis(self):
        with patch.object(o,'read',side_effect=lambda c,k,d,*,campaign_id:[{'campaign':{'id':campaign_id}}]):
            r,req,_,_=chat(user(),[response(calls=[tool('read_detail',{'kind':'ads','campaign_id':CAM},'a'),tool('read_detail',{'kind':'ads','campaign_id':'12345678902'},'b')]),response(),response('Conclusión')])
        self.assertEqual(r['completion'],'model')
        synth=str(req.call_args.args[1]['messages'])
        self.assertIn(CAM,synth);self.assertIn('12345678902',synth)

class QueryScope(unittest.TestCase):
    def test_fixed_query_scope_before_order_and_limit(self):
        for kind in ('keyword_config','keyword_performance','ads','campaign_config','ad_performance','groups','locations'):
            with self.subTest(kind=kind),patch.object(e,'query',return_value=[]) as q:
                o.read(C,kind,30,campaign_id=CAM)
                gaql=q.call_args.args[1]
                self.assertIn(' AND campaign.id = '+CAM,gaql)
                self.assertLess(gaql.index('campaign.id = '),gaql.index(' LIMIT '))
                if ' ORDER BY ' in gaql:self.assertLess(gaql.index('campaign.id = '),gaql.index(' ORDER BY '))
    def test_invalid_filter_never_reaches_api(self):
        for kind,campaign in (('ads','1 OR 1=1'),('ads',123),('account_goals',CAM),('account',CAM)):
            with self.subTest(kind=kind,campaign=campaign),patch.object(e,'query') as q,patch.object(e,'report') as r:
                with self.assertRaises(e.Problem):o.read(C,kind,campaign_id=campaign)
                q.assert_not_called();r.assert_not_called()

class RecoveryHTTP(unittest.TestCase):
    def test_recovered_turn_cannot_execute_validated_or_delegated_actions(self):
        fx=integration.ContextHTTP();fx.setUp();self.addCleanup(fx.tearDown)
        c=fx.clients[0]
        plan={'title':'Pausa de prueba','objective':'Test','evaluation':'Test','actions':[{'type':'pause_campaign','target':'customers/1111111111/campaigns/12','reason':'Prueba sintética'}]}
        with patch.object(e,'request',side_effect=[response(calls=[tool('propose_changes',{'plan':plan})]),response(RAW),response('Propuesta lista para revisión.')]),patch.object(app,'auto_apply') as auto,patch.object(app,'execute_chat_drafts') as execute:
            out=app.run_chat(c,'Prepara una propuesta de pausa.',execute_validated=True)
        self.assertEqual(out['completion'],'recovered');self.assertEqual(len(out['changes']),1)
        self.assertEqual(app.get_work(c,out['changes'][0])['status'],'DRAFT')
        auto.assert_not_called();execute.assert_not_called()

if __name__=='__main__':unittest.main()
