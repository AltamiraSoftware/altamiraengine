"""Synthetic providers: exact ephemeral metadata, no persistence or cross-provider."""
import copy,json,os,unittest
from unittest.mock import patch
from altamira.web import app
from altamira.core import engine as e
from altamira.ads import optimization as o
from altamira.ai import ai_provider as providers
from contextlib import closing
from altamira.ai.provider_continuity import TurnContinuity,ContinuityError
from altamira.evidence.context_service import outbound_messages
from tests.evidence import test_context_integration as integration
from tests.ai.test_model_protocol import C,ENV,CAM,user,chat,tool,response

MARK='SYNTHETIC_PROTOCOL_MARKER'
SIG='SIGNATURE_'+MARK
DETAIL=[{'type':'reasoning.encrypted','data':'OPAQUE_'+MARK,'id':'fixture-a','index':0},
        {'type':'reasoning.summary','summary':'Resumen de protocolo ficticio','id':'fixture-b','index':1}]

def first(kind):
    call=tool('read_detail',{'kind':'ads','campaign_id':CAM})
    call['function']['arguments']='{"kind":"ads", "campaign_id":"'+CAM+'"}'
    r=response(calls=[call],finish='tool_calls');msg=r['choices'][0]['message']
    if kind=='openrouter':msg['reasoning_details']=copy.deepcopy(DETAIL)
    elif kind=='gemini':
        msg['extra_content']={'google':{'thought_signature':SIG},'unknown':'DROP_ME'}
        call['extra_content']={'google':{'thought_signature':SIG},'unknown':'DROP_ME'}
    else:msg['reasoning_content']='SYNTHETIC_RESPONSE_'+MARK
    return r

class ContinuityTests(unittest.TestCase):
    def test_exact_native_round_trip_and_clean_synthesis(self):
        for kind,env in (
                ('openrouter',{}),
                ('gemini',{'AI_PROVIDER':'compatible','AI_ALLOW_REMOTE_COMPATIBLE':'true','AI_API_KEY':'fixture','AI_BASE_URL':'https://example.com/v1','AI_MODEL':'fixture-gemini'}),
                ('deepseek',{'AI_PROVIDER':'local','AI_BASE_URL':'http://127.0.0.1:11434/v1','AI_MODEL':'fixture-local'})):
            with self.subTest(kind=kind),patch.object(o,'read',return_value=[]):
                r,req,save,record=chat(user(),[first(kind),response(),response('Conclusión limpia.')],**env)
            self.assertIn('Conclusión limpia',r['answer'])
            self.assertNotIn(MARK,json.dumps(r))
            requests=[x.args[1] for x in req.call_args_list]
            self.assertEqual(len(requests),3)
            self.assertNotIn(MARK,json.dumps(requests[0]))
            second=requests[1]['messages']
            assistant=[m for m in second if m.get('tool_calls')][0]
            self.assertEqual(assistant['tool_calls'][0]['function']['arguments'],
                             first(kind)['choices'][0]['message']['tool_calls'][0]['function']['arguments'])
            self.assertEqual([m['tool_call_id'] for m in second if m['role']=='tool'],['t'])
            self.assertIn(MARK,json.dumps(assistant))
            if kind=='openrouter':
                self.assertEqual(assistant['reasoning_details'],DETAIL)
                self.assertTrue(requests[0]['provider']['require_parameters'])
                self.assertTrue(requests[0]['provider']['zdr'])
            if kind=='gemini':
                self.assertEqual(assistant['extra_content'],{'google':{'thought_signature':SIG}})
                self.assertEqual(assistant['tool_calls'][0]['extra_content'],assistant['extra_content'])
                self.assertNotIn('DROP_ME',json.dumps(assistant))
            self.assertNotIn(MARK,json.dumps(requests[-1]))
            self.assertNotIn(MARK,str(record.call_args_list))

    def test_history_cannot_supply_trusted_metadata_and_cross_provider_blocked(self):
        with patch.dict(os.environ,ENV):
            p=providers.configured();other=providers.configured()
            message=first('openrouter')['choices'][0]['message']
            visible={'role':'assistant','content':'','tool_calls':message['tool_calls']}
            proof=TurnContinuity(p);proof.capture(message,visible)
            self.assertNotIn(MARK,json.dumps(outbound_messages([{'role':'assistant',**message}])))
            with self.assertRaises(ContinuityError):proof.attach(other,p.model,[visible],outbound_messages([visible]),{'tools':[{}]})
            with self.assertRaises(ContinuityError):proof.attach(p,'other-model',[visible],outbound_messages([visible]),{'tools':[{}]})
            independent=copy.deepcopy(visible);wire=outbound_messages([independent])
            proof.attach(p,p.model,[independent],wire,{'tools':[{}]})
            self.assertNotIn(MARK,json.dumps(wire))

    def test_sensitive_plaintext_or_credentials_never_replayed(self):
        for block in ({'type':'reasoning.text','text':'fixture@example.com'},
                      {'type':'reasoning.encrypted','data':'synthetic-secret-abcd'}):
            r=first('openrouter');r['choices'][0]['message']['reasoning_details']=[block]
            with patch.object(o,'read') as read:
                out,req,_,record=chat(user(),[r,response('Respuesta sin nueva evidencia.')],OPENROUTER_API_KEY='synthetic-secret-abcd')
            read.assert_not_called()
            self.assertEqual(out['completion'],'recovered')
            self.assertNotIn('fixture@example.com',str(req.call_args_list))
            self.assertNotIn('synthetic-secret-abcd',str([x.args[1] for x in req.call_args_list]))

    def test_privacy_redaction_of_signed_arguments_fails_closed(self):
        r=first('gemini')
        r['choices'][0]['message']['tool_calls'][0]['function']['arguments']=json.dumps({'kind':'ads','campaign_id':CAM,'extra':'fixture@example.com'})
        with patch.object(o,'read',return_value=[]):
            out,req,_,_=chat(user(),[r,response('Síntesis nueva.')],AI_PROVIDER='compatible',AI_ALLOW_REMOTE_COMPATIBLE='true',AI_API_KEY='fixture',AI_BASE_URL='https://example.com/v1',AI_MODEL='fixture-gemini')
        self.assertEqual(out['completion'],'recovered')
        self.assertEqual(req.call_count,2)
        self.assertNotIn(SIG,json.dumps(req.call_args.args[1]))
        self.assertNotIn('fixture@example.com',json.dumps(req.call_args.args[1]))

    def test_opt_out_routing_and_synthesis(self):
        with patch.dict(os.environ,{**ENV,'OPENROUTER_REQUIRE_PARAMETERS':'false'}),patch.object(e,'request',return_value=response('OK')) as req:
            p=providers.configured();p.ask(user(),{'tools':[{}]})
            self.assertIs(req.call_args.args[1]['provider']['require_parameters'],False)
            p.ask(user(),{},synthesis=True)
            self.assertNotIn('require_parameters',req.call_args.args[1]['provider'])

class PersistedContinuityTests(unittest.TestCase):
    def setUp(self):
        self.fx=integration.ContextHTTP();self.fx.setUp();self.addCleanup(self.fx.tearDown)
    def test_protocol_data_not_in_sqlite_or_chat(self):
        call=integration.tool('read_detail',{'kind':'ads'},'fixture-call')
        r=integration.response('',[call]);r['choices'][0]['message']['reasoning_details']=copy.deepcopy(DETAIL)
        with patch.object(o,'read',return_value=[]),patch.object(e,'request',side_effect=[r,integration.response('Lectura terminada.')]) as req:
            status,out=self.fx.req('/api/chat',{'message':'Consulta anuncios de este cliente'})
        self.assertEqual(status,200,out)
        self.assertIn(MARK,json.dumps(req.call_args.args[1]))
        self.assertNotIn(MARK,json.dumps(out))
        with closing(app.db()) as d:
            dump='\n'.join(d.iterdump())
            self.assertNotIn(MARK,dump)
            self.assertNotIn('reasoning_details',dump)

if __name__=='__main__':unittest.main()
