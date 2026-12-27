"""Portable memory and provider changes, synthetic data and loopback transport only."""
import http.server
import json
import os
import subprocess
import sys
import threading
import unittest
from unittest.mock import patch
from tests.evidence import test_context_integration as integration
from altamira.web import app
from altamira.ai import assistant
from altamira.ai import ai_provider as providers
from altamira.core import engine as e
from altamira.ops import scheduler
from altamira.evidence import strategic_memory as sm

REAL_REQUEST=e.request
BASE={'AI_PROVIDER':'openrouter','AI_MODEL':'','AI_BASE_URL':'','AI_FALLBACK_MODEL':'','AI_API_KEY':'','AI_LOCAL_API_KEY':'','AI_TOOLS':'true','AI_TOKEN_PARAMETER':'','AI_ALLOW_REMOTE_COMPATIBLE':'false',
      'OPENROUTER_API_KEY':'synthetic-openrouter-key','OPENROUTER_MODEL':'fixture-cloud'}
LOCAL={'AI_PROVIDER':'local','AI_MODEL':'fixture-local','AI_BASE_URL':'http://127.0.0.1:11434/v1','AI_API_KEY':'synthetic-alternate-key'}
ENTRY={'category':'goal','title':'Objetivo de captación','statement':'Conseguir solicitudes cualificadas, no clics.','metric':'confirmed_leads','target':12,'reviewed':True}

class MemoryHTTP(unittest.TestCase):
    def setUp(self):
        self.fixture=integration.ContextHTTP();self.fixture.setUp();self.addCleanup(self.fixture.tearDown)
        self.req=self.fixture.req
        self.env=patch.dict(os.environ,BASE);self.env.start();self.addCleanup(self.env.stop)
    def create(self,**kwargs):
        status,out=self.req('/api/memory/prepare',{**ENTRY,**kwargs})
        self.assertEqual(status,200,out);return out
    def transition(self,r,action='confirm',client='daniela'):
        phrase={'confirm':'CONFIRMAR ','archive':'ARCHIVAR ','reject':'RECHAZAR '}[action]+r['id']
        return self.req('/api/memory/transition',{'id':r['id'],'action':action,'confirm':phrase,'reviewed':True},client)
    def query(self,name,args=None,client='daniela'):
        return self.req('/api/context/query',{'tool':name,'arguments':args or {}},client)
    def test_revision_and_scope_confirmed_only(self):
        r=self.create()
        self.assertEqual(r['status'],'DRAFT')
        self.assertEqual(self.query('get_strategic_memory',{'memory_id':r['id']})[0],400)
        self.assertEqual(self.query('list_strategic_memory')[1]['total'],0)
        self.assertEqual(self.transition(r,client='borja')[0],400)
        self.assertEqual(self.transition(r)[1]['status'],'CONFIRMED')
        a=self.create(parent=r['id'],target=15);b=self.create(parent=r['id'],target=18)
        self.assertEqual(a['version'],2);self.assertEqual(b['version'],3)
        self.assertEqual(self.transition(a)[1]['status'],'CONFIRMED')
        self.assertEqual(self.transition(b)[0],400)
        self.assertEqual(self.query('get_strategic_memory',{'memory_id':r['id']})[1]['status'],'SUPERSEDED')
        self.assertEqual(self.query('list_strategic_memory')[1]['items'][0]['target'],15)
        self.assertEqual(self.req('/api/memory?client=borja')[1]['items'],[])
        with patch.dict(os.environ,{'DANIELA_ADS_CUSTOMER_ID':'9999999999'}):
            self.assertEqual(self.req('/api/memory?client=daniela')[1]['items'],[])
        self.assertEqual(self.req('/api/chat/clear',{})[0],200)
        self.assertEqual(self.query('list_strategic_memory')[1]['total'],1)
        export=self.req('/api/memory/export?client=daniela')[1]
        self.assertEqual(len(export['items']),3)
        self.assertEqual(self.transition(a,'archive')[1]['status'],'ARCHIVED')
        self.assertEqual(self.query('list_strategic_memory')[1]['total'],0)
        self.fixture.network.assert_not_called()

    def test_evidence_and_observations(self):
        self.assertEqual(self.req('/api/memory/prepare',{**ENTRY,'reviewed':False})[0],400)
        self.assertEqual(self.req('/api/memory/prepare',{**ENTRY,'observed':3})[0],400)
        self.assertEqual(self.req('/api/memory/prepare',{**ENTRY,'metric':'ctr_pct','target':101})[0],400)
        self.assertEqual(self.req('/api/memory/prepare',{**ENTRY,'evidence':[{'kind':'diagnosis','id':'fabricated'}]})[0],400)
        d=self.fixture.save_diagnosis()
        a=self.create(category='learning',metric='ads_conversions',observed=0,period_start='2026-12-01',period_end='2026-12-10',evidence=[{'kind':'diagnosis','id':d['id']}])
        self.assertEqual(a['observed'],0)
        self.assertEqual(a['evidence'][0]['id'],d['id'])
        self.assertEqual(self.req('/api/memory/prepare',{**ENTRY,'evidence':a['evidence']},'borja')[0],400)
        self.assertEqual(self.req('/api/memory/prepare',{**ENTRY,'statement':'texto synthetic-openrouter-key contacto persona@example.com'})[1]['statement'],'texto [REDACTED_CREDENTIAL] contacto [REDACTED_EMAIL]')
    def test_provider_swap_same_memory_and_no_cloud_fallback(self):
        row=self.create();self.transition(row)
        sent=[]
        def mock(url,data,headers,**kwargs):
            sent.append((url,data,headers,kwargs))
            return integration.response('Plan basado en el objetivo guardado.')
        with patch.object(e,'request',side_effect=mock):
            self.assertEqual(self.req('/api/chat',{'message':'¿Cuál es mi objetivo?'})[0],200)
        with patch.dict(os.environ,LOCAL),patch.object(e,'request',side_effect=mock):
            status,out=self.req('/api/chat',{'message':'Revisa mi objetivo previo'})
            self.assertEqual(status,200,out)
            self.assertEqual(out['model_info'][0]['provider'],'local')
            self.assertEqual(self.query('list_strategic_memory')[1]['items'][0]['id'],row['id'])
            code='import sys; from altamira.web import app; from altamira.core import engine; from altamira.evidence import strategic_memory as sm; from pathlib import Path; app.DB=Path(sys.argv[1]); print(sm.brief(app.db,engine.client("daniela"))["items"][0]["id"])'
            self.assertEqual(subprocess.check_output([sys.executable,'-c',code,str(app.DB)],env=os.environ.copy(),text=True).strip(),row['id'])
        self.assertEqual(len(sent),2)
        for url,data,headers,kw in sent:
            self.assertIn('Conseguir solicitudes cualificadas',json.dumps(data,ensure_ascii=False))
            self.assertIn(row['id'],json.dumps(data));self.assertTrue(kw['strict_destination'])
        self.assertIn('openrouter.ai',sent[0][0]);self.assertEqual(sent[0][2]['Authorization'],'Bearer synthetic-openrouter-key')
        self.assertEqual(sent[1][0],'http://127.0.0.1:11434/v1/chat/completions')
        self.assertNotIn('Authorization',sent[1][2]);self.assertNotIn('provider',sent[1][1]);self.assertNotIn('reasoning',sent[1][1])
        with patch.dict(os.environ,{**LOCAL,'OPENROUTER_FALLBACK_MODEL':'cloud-model'}),patch.object(e,'request',return_value={'choices':[{'message':{'content':None},'finish_reason':'stop'}]}) as request:
            self.req('/api/chat',{'message':'Consulta sin resultado'})
            self.assertTrue(all(call.args[0].startswith('http://127.0.0.1:') for call in request.call_args_list))
            self.assertTrue(all(call.args[1]['model']=='fixture-local' for call in request.call_args_list))
    def test_agent_memory_draft_not_promoted(self):
        call=integration.tool('prepare_strategic_memory',{'entry':{'category':'decision','title':'Mantener Search','statement':'Revisar intención antes de cambiar pujas.'}})
        with patch.object(e,'request',side_effect=[integration.response('',[call]),integration.response('He preparado una decisión para revisar.')]),patch.object(app,'auto_apply') as apply,patch.object(app,'execute_chat_drafts') as execute:
            status,out=self.req('/api/chat',{'message':'Recuerda esta decisión','execute_validated':True})
            apply.assert_not_called();execute.assert_not_called()
        self.assertEqual(status,200,out);self.assertEqual(len(out['memory_changes']),1)
        ident=out['memory_changes'][0]
        self.assertEqual(self.req('/api/memory/get?client=daniela&id='+ident)[1]['source'],'assistant')
        self.assertEqual(self.query('get_strategic_memory',{'memory_id':ident})[0],400)
        self.assertEqual(self.query('list_strategic_memory')[1]['total'],0)
        self.assertTrue(any(x['kind']=='memory' and x['id']==ident for x in out['references']))
    def test_schedule_provider_change_requires_consent(self):
        c=self.fixture.clients[0]
        body={'enabled':True,'mode':'ai','confirm':'AUTORIZO REVISION IA'}
        sch=scheduler.configure(app.db,c,body)['schedule']
        self.assertFalse(sch['provider_reauthorization_required'])
        with patch.dict(os.environ,LOCAL):
            self.assertTrue(scheduler.config(app.db,c)['schedule']['provider_reauthorization_required'])
            self.assertIsNone(scheduler.claim(app.db,c,manual=True))
            self.assertFalse(scheduler.configure(app.db,c,body)['schedule']['provider_reauthorization_required'])
            self.assertIsNotNone(scheduler.claim(app.db,c,manual=True))
    def test_text_only_no_provider_tools_or_automatic_execution(self):
        with patch.dict(os.environ,{**LOCAL,'AI_TOOLS':'false'}),patch.object(e,'request',return_value=integration.response('Respuesta textual')) as request,patch.object(app,'auto_apply') as apply:
            status,out=self.req('/api/chat',{'message':'Revisa contexto','execute_validated':True})
        self.assertEqual(status,200,out);self.assertEqual(out['completion'],'text_only')
        self.assertNotIn('tools',request.call_args.args[1]);apply.assert_not_called()

class ProviderTransport(unittest.TestCase):
    def test_endpoint_and_secrets_validation(self):
        with patch.dict(os.environ,{**BASE,**LOCAL}):
            self.assertEqual(providers.configured().key,'')
            for invalid in ('http://example.test/v1','http://localhost:1234/v1?x=y','http://127.0.0.1:1234/v1/chat/completions','http://user:pass@127.0.0.1/v1'):
                with patch.dict(os.environ,{'AI_BASE_URL':invalid}):
                    with self.assertRaises(e.Problem):providers.configured()
        with patch.dict(os.environ,{**BASE,'AI_PROVIDER':'compatible','AI_MODEL':'fixture','AI_BASE_URL':'https://example.test/v1'}):
            with self.assertRaises(e.Problem):providers.configured()
            with patch.dict(os.environ,{'AI_ALLOW_REMOTE_COMPATIBLE':'true','AI_API_KEY':'synthetic-key'}):
                p=providers.configured();self.assertEqual(p.key,'synthetic-key')
                self.assertNotIn('synthetic-key',repr(p))

    def test_real_loopback_transport_never_redirects_or_uses_http_proxy(self):
        paths=[]
        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self,*a):pass
            def do_POST(self):
                paths.append((self.path,self.headers.get('Authorization'),json.loads(self.rfile.read(int(self.headers['Content-Length'])))))
                if self.path.startswith('/redirect'):
                    self.send_response(307);self.send_header('Location','/v1/chat/completions');self.end_headers();return
                response=json.dumps(integration.response('Modelo local simulado')).encode()
                self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(response)));self.end_headers();self.wfile.write(response)
        server=http.server.ThreadingHTTPServer(('127.0.0.1',0),Handler)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        self.addCleanup(server.server_close);self.addCleanup(server.shutdown)
        url='http://127.0.0.1:'+str(server.server_address[1])
        with patch.dict(os.environ,{**BASE,**LOCAL,'AI_BASE_URL':url+'/v1','HTTP_PROXY':'http://127.0.0.1:1','NO_PROXY':''}):
            result=providers.configured().ask([{'role':'user','content':'Hola'}],{'tools':[]})
            self.assertEqual(result['choices'][0]['message']['content'],'Modelo local simulado')
            self.assertIsNone(paths[0][1]);self.assertEqual(paths[0][0],'/v1/chat/completions')
            with patch.dict(os.environ,{'AI_BASE_URL':url+'/redirect'}):
                with self.assertRaises(e.Problem):providers.configured().ask([{'role':'user','content':'Hola'}])
        self.assertEqual(len(paths),2)

if __name__=='__main__':unittest.main()
