"""Phase 1 HTTP + real agent loop, with synthetic clients and no external I/O."""
from contextlib import closing
import http.client
import json
import os
import sqlite3
import tempfile
import subprocess
import sys
import threading
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch
from altamira.web import app
from altamira.core import engine as e
from altamira.ads import optimization as o
from altamira.ai import turn_store as turns
from altamira.ai import assistant as ai
from altamira.evidence.context_service import ContextService as _ContextService


SCHEMA='''CREATE TABLE plans(id TEXT PRIMARY KEY,client TEXT,payload TEXT,status TEXT,created TEXT,result TEXT);
CREATE TABLE work_items(id TEXT PRIMARY KEY,client TEXT,kind TEXT,payload TEXT,status TEXT,created TEXT,result TEXT);
CREATE TABLE audit(id INTEGER PRIMARY KEY,client TEXT,action TEXT,detail TEXT,created TEXT);
CREATE TABLE auto_grants(id TEXT PRIMARY KEY,client TEXT,customer TEXT,target TEXT,action TEXT,max_daily TEXT,expires TEXT,status TEXT,used TEXT);
CREATE TABLE chat_messages(id INTEGER PRIMARY KEY,client TEXT,role TEXT,content TEXT,created TEXT);'''


def response(text='Recomendación basada en el diagnóstico guardado.', calls=None):
    return {'choices':[{'message':{'content':text,'tool_calls':calls or []},'finish_reason':'stop'}]}


def tool(name,args,ident='call-1'):
    return {'id':ident,'type':'function','function':{'name':name,'arguments':json.dumps(args)}}


class ContextHTTP(unittest.TestCase):
    def setUp(self):
        self.stack=ExitStack()
        self.tmp=self.stack.enter_context(tempfile.TemporaryDirectory())
        self.stack.enter_context(patch.object(app,'DB',Path(self.tmp)/'fixture.sqlite3'))
        with closing(app.db()) as d,d:d.executescript(SCHEMA)
        self.clients=[{'id':cid,'name':'Fixture '+cid,'sector':'Coaching','domain':'example.com',
                       'location':'Madrid','services':['Servicio de prueba'],'monthly_cap':100,'geo_ids':[]}
                      for cid in ('daniela','borja','diana')]
        self.stack.enter_context(patch.object(e,'clients',return_value=self.clients))
        self.stack.enter_context(patch.dict(os.environ,dict(ALLOW_ADS_WRITE='false',OPENROUTER_API_KEY='fixture',
            OPENROUTER_MODEL='fixture',DANIELA_ADS_CUSTOMER_ID='1111111111',BORJA_ADS_CUSTOMER_ID='2222222222',DIANA_ADS_CUSTOMER_ID='3333333333')))
        self.network=self.stack.enter_context(patch.object(e,'request',side_effect=AssertionError('Unexpected external request')))
        self.execute=self.stack.enter_context(patch.object(o,'execute',side_effect=AssertionError('No real mutation')))
        self.create=self.stack.enter_context(patch.object(e,'apply_remote',side_effect=AssertionError('No real creation')))
        self.server=app.ThreadingHTTPServer(('127.0.0.1',0),app.Handler)
        self.port=self.server.server_address[1]
        self.stack.enter_context(patch.object(app,'HOSTS',{f'127.0.0.1:{self.port}'}))
        self.stack.enter_context(patch.object(app,'ORIGINS',{f'http://127.0.0.1:{self.port}'}))
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        self.diag={'period':['2026-12-01','2026-12-10'],'previous_period':['2026-11-21','2026-11-30'],
                   'current':{'clicks':37,'cost':19},'previous':None,'flags':[], 'errors':{'ads':'Fixture incomplete'},
                   'candidates':[],'lag_days':3,'generated_at':'2026-12-11T00:00:00+00:00',
                   'data':{'campaign_config':[{'campaign':{'id':'12','name':'Fixture campaña','status':'PAUSED'}}],
                           'term_performance':[{'searchTermView':{'searchTerm':'PRIVATE-TERM'}}]}}

    def tearDown(self):
        self.server.shutdown();self.server.server_close();self.thread.join()
        self.execute.assert_not_called();self.create.assert_not_called()
        self.stack.close()

    def req(self,path,body=None,client='daniela',authorized=True):
        connection=http.client.HTTPConnection('127.0.0.1',self.port,timeout=10)
        headers={'Origin':next(iter(app.ORIGINS)),'X-Local-Token':app.SESSION} if authorized else {}
        if body is not None:body={'client':client,**body}
        connection.request('GET' if body is None else 'POST',path,None if body is None else json.dumps(body),headers)
        result=connection.getresponse();data=json.loads(result.read());connection.close()
        return result.status,data

    def save_diagnosis(self,client='daniela'):
        with patch.object(o,'diagnosis',return_value=self.diag):
            status,data=self.req('/api/diagnose',{'days':30},client)
        self.assertEqual(status,200)
        return data

    def test_new_diagnosis_shows_terms_only_in_explicit_live_response(self):
        record=self.save_diagnosis()
        self.assertIn('PRIVATE-TERM',json.dumps(record['live_terms']))
        self.assertFalse(record['payload']['term_retention']['stored_raw'])
        self.assertEqual(record['payload']['term_retention']['rows_received'],1)
        self.assertNotIn('PRIVATE-TERM',json.dumps(record['payload']))
        _,saved=self.req('/api/work?client=daniela')
        self.assertNotIn('PRIVATE-TERM',json.dumps(saved))
        self.assertIn('term_retention',record['payload'])
        self.assertIn('term_performance',self.diag['data']) # input snapshot untouched

    def test_cro_http_and_chat_capture_and_fallback(self):
        c=self.clients[0];c['gsc_site']='sc-domain:example.com';c['ga4_property']='123'
        url='https://example.com/service'
        body={'pages':[{'service':c['services'][0],'url':url}],'reviewed':True,'ga4_domain_confirmed':True}
        self.assertEqual(self.req('/api/cro/config',body,authorized=False)[0],400)
        self.assertEqual(self.req('/api/cro/config',{**body,'reviewed':False})[0],400)
        self.assertEqual(self.req('/api/cro/config',body)[0],200)
        remote_count=[]
        def fixture(url,payload,*args,**kwargs):
            if 'analyticsdata.googleapis.com' in url:
                remote_count.append(url)
                return {'dimensionHeaders':[{'name':x['name']} for x in payload['dimensions']],
                        'metricHeaders':[{'name':x['name']} for x in payload['metrics']],
                        'rowCount':0,'metadata':{'timeZone':'Europe/Madrid'}}
            if 'searchAnalytics/query' in url:
                remote_count.append(url)
                return {'responseAggregationType':'byPage','rows':[]}
            if not remote_count:return response('',[tool('capture_cro_scan',{'days':28})])
            return response('')
        with patch.object(e,'token',return_value='fixture'),patch.object(e,'request',side_effect=fixture),patch.object(e,'report',return_value=[{'customer':{'id':'1111111111','currencyCode':'EUR','timeZone':'Europe/Madrid'}}]),patch.object(e,'query',return_value=[]):
            status,result=self.req('/api/chat',{'message':'Actualiza el análisis integrado de captación.'})
        self.assertEqual(status,200,result)
        refs=[r for r in result['references'] if r['kind']=='cro_scan']
        self.assertEqual(len(refs),1)
        self.assertIn('Análisis de captación',result['answer'])
        ident=refs[0]['id']
        self.assertEqual(self.req('/api/cro/get?client=daniela&id='+ident)[0],200)
        self.assertEqual(self.req('/api/cro/get?client=borja&id='+ident)[0],400)
        self.assertEqual(self.req('/api/context/query',{'tool':'get_cro_scan','arguments':{'scan_id':ident,'dataset':'services'}})[0],200)

    def test_seo_http_and_chat_capture(self):
        c=self.clients[0];c['gsc_site']='sc-domain:example.com'
        self.assertEqual(self.req('/api/seo/monitor/keywords',{'terms':['estudio'],'reviewed':True},authorized=False)[0],400)
        self.assertEqual(self.req('/api/seo/monitor/keywords',{'terms':['estudio'],'reviewed':False})[0],400)
        self.assertEqual(self.req('/api/seo/monitor/keywords',{'terms':['estudio'],'reviewed':True})[0],200)
        calls=[]
        def remote(url,payload,*args,**kwargs):
            if 'searchAnalytics/query' in url:
                calls.append(payload)
                return {'rows':[],'responseAggregationType':payload['aggregationType']}
            if len(calls)==0:
                return response('',[tool('capture_seo_scan',{'days':28})])
            return response('He registrado el análisis SEO; no hay filas disponibles.')
        with patch.object(e,'token',return_value='fixture'),patch.object(e,'request',side_effect=remote):
            status,result=self.req('/api/chat',{'message':'Actualiza el análisis SEO.'})
        self.assertEqual(status,200,result)
        self.assertEqual(len(calls),6)
        refs=[r for r in result['references'] if r['kind']=='seo_scan']
        self.assertEqual(len(refs),1)
        ident=refs[0]['id']
        status,data=self.req('/api/seo/monitor?client=daniela')
        self.assertEqual(status,200);self.assertEqual(data['latest']['id'],ident)
        self.assertEqual(self.req('/api/seo/monitor/get?client=daniela&id='+ident)[0],200)
        self.assertEqual(self.req('/api/seo/monitor/get?client=borja&id='+ident)[0],400)
        self.assertEqual(self.req('/api/context/query',{'tool':'get_seo_scan','arguments':{'scan_id':ident}})[0],200)

    def test_tab_diagnosis_is_available_without_live_account_read(self):
        saved=self.save_diagnosis()
        with patch.object(e,'request',return_value=response()) as model,patch.object(o,'read') as read,patch.object(o,'diagnosis') as diagnosis:
            status,result=self.req('/api/chat',{'message':'Revisa los anuncios del diagnóstico guardado: ¿qué recomiendas?'})
        self.assertEqual(status,200,result)
        read.assert_not_called();diagnosis.assert_not_called()
        sent=json.dumps(model.call_args.args[1],ensure_ascii=False)
        self.assertIn(saved['id'],sent);self.assertIn('2026-12-01',sent);self.assertIn('37',sent)
        self.assertNotIn('PRIVATE-TERM',sent)
        self.assertIn(saved['id'],json.dumps(result['references']))
        status,turn=self.req('/api/chat/turn?client=daniela&id='+result['turn_id'])
        self.assertEqual(status,200);self.assertEqual(turn['status'],'MODEL')
        self.assertTrue(turn['tools'])
        self.assertNotIn('PRIVATE-TERM',json.dumps(turn))
        with patch.object(app,'DB',Path(self.tmp)/'fixture.sqlite3'):
            history=self.req('/api/chat/history?client=daniela')[1]
        self.assertEqual(history[-1]['turn_id'],result['turn_id'])
        self.assertEqual(history[-1]['references'],result['references'])

    def test_old_proposal_tool_returns_real_status_and_execution_result(self):
        c=self.clients[0]
        proposal=app.save_work(c,'optimization',{'title':'Borrador de ayer','objective':'Test','evaluation':'Test',
            'actions':[{'type':'pause_campaign','target':'customers/1111111111/campaigns/12','reason':'Fixture'}]})
        calls=[tool('get_proposal',{'proposal_id':proposal['id'],'kind':'work'}),
               tool('get_execution_result',{'proposal_id':proposal['id'],'kind':'work'},'call-2')]
        with patch.object(e,'request',side_effect=[response('',calls),response('El borrador sigue DRAFT; no está ejecutado.')]) as model:
            status,result=self.req('/api/chat',{'message':'Revisa el borrador '+proposal['id']+' de ayer'})
        self.assertEqual(status,200,result)
        sent=json.dumps(model.call_args.args[1]);self.assertIn('Borrador de ayer',sent);self.assertIn('DRAFT',sent)
        run=turns.get(app.db,c,result['turn_id'])
        self.assertEqual([x['tool'] for x in run['tools'] if x['tool'].startswith('get_')],
                         ['get_client_context','get_proposal','get_execution_result'])
        app.work_state(c,proposal['id'],'VERIFIED',{'verification':{'all_verified':True}})
        status,detail=self.req('/api/context/query',{'tool':'get_execution_result','arguments':{'proposal_id':proposal['id'],'kind':'work'}})
        self.assertEqual(status,200);self.assertIn('VERIFIED',json.dumps(detail))

    def test_three_clients_and_customer_change_are_isolated(self):
        saved=self.save_diagnosis()
        for client in ('borja','diana'):
            status,result=self.req('/api/context/query',{'tool':'get_diagnosis','arguments':{'diagnosis_id':saved['id']}},client)
            self.assertEqual(status,400,result)
            self.assertNotIn(saved['id'],json.dumps(self.req('/api/context?client='+client)[1]))
        with patch.dict(os.environ,{'DANIELA_ADS_CUSTOMER_ID':'4444444444'}):
            self.assertNotIn(saved['id'],json.dumps(self.req('/api/context?client=daniela')[1]))

    def test_context_endpoints_enforce_guard_and_tool_allowlist(self):
        self.assertEqual(self.req('/api/context/query',{'tool':'get_client_context'},authorized=False)[0],400)
        self.assertEqual(self.req('/api/context/query',{'tool':'execute','arguments':{}})[0],400)

    def test_clear_conversation_keeps_saved_evidence(self):
        saved=self.save_diagnosis()
        with patch.object(e,'request',return_value=response()):
            old=self.req('/api/chat',{'message':'Primera conversación'})[1]
        self.assertEqual(self.req('/api/chat/clear',{})[0],200)
        self.assertIn(saved['id'],json.dumps(self.req('/api/context?client=daniela')[1]))
        with patch.object(e,'request',return_value=response()):
            new=self.req('/api/chat',{'message':'Nueva conversación'})[1]
        history=self.req('/api/chat/history?client=daniela')[1]
        self.assertEqual(len(history),2)
        self.assertEqual({r['turn_id'] for r in history},{new['turn_id']})
        self.assertNotEqual(old['turn_id'],new['turn_id'])

    def test_persistence_in_fresh_python_process(self):
        saved=self.save_diagnosis()
        with patch.object(e,'request',return_value=response()):
            result=self.req('/api/chat',{'message':'Usa el diagnóstico guardado'})[1]
        script='''import json,sqlite3,sys
from altamira.evidence.context_service import ContextService
from altamira.ai import turn_store
def db():
    d=sqlite3.connect(sys.argv[1]);d.row_factory=sqlite3.Row;return d
c={'id':'daniela','name':'Fixture','domain':'example.com'}
print(json.dumps({'context':ContextService(db,c).summary(),'history':turn_store.history(db,c)}))
'''
        fresh=subprocess.run([sys.executable,'-c',script,str(app.DB)],check=True,
                             capture_output=True,text=True,env={**os.environ,'ALLOW_ADS_WRITE':'false'})
        recovered=json.loads(fresh.stdout)
        self.assertEqual(recovered['context']['latest_diagnosis']['id'],saved['id'])
        self.assertEqual(recovered['history'][-1]['turn_id'],result['turn_id'])
        self.assertEqual(recovered['history'][-1]['references'],result['references'])

    def test_large_saved_page_preserves_cursor_in_model_and_trace(self):
        self.diag['data']['ads']=[{'adGroupAd':{'ad':{'id':str(n),'name':'x'*900}}} for n in range(30)]
        saved=self.save_diagnosis()
        calls=[tool('get_diagnosis',{'diagnosis_id':saved['id'],'dataset':'ads','limit':25})]
        with patch.object(e,'request',side_effect=[response('',calls),response()]) as model:
            status,result=self.req('/api/chat',{'message':'Consulta los anuncios del diagnóstico'})
        self.assertEqual(status,200,result)
        messages=model.call_args.args[1]['messages']
        page=json.loads(next(m['content'] for m in messages if m.get('role')=='tool'))
        self.assertEqual(page['rows']['total'],30)
        self.assertEqual(page['rows']['next_cursor'],len(page['rows']['items']))
        self.assertLess(page['rows']['limit'],25)

    def test_account_change_blocks_revalidation_and_local_proposal_lists(self):
        c=self.clients[0]
        with patch.object(e,'validate_plan',return_value={'name':'Fixture plan','landing':'https://example.com/'}):
            proposal=app.save_plan(c,{})
        saved=self.save_diagnosis()
        with patch.dict(os.environ,{'DANIELA_ADS_CUSTOMER_ID':'4444444444'}),patch.object(e,'validate_remote') as validate:
            self.assertEqual(self.req('/api/plans/validate',{'id':proposal['id']})[0],400)
            self.assertEqual(self.req('/api/plans?client=daniela')[1],[])
            self.assertEqual(self.req('/api/work?client=daniela')[1],[])
            with self.assertRaises(e.Problem):app.get_work(c,saved['id'])
            validate.assert_not_called()

    def legacy_record(self,ident='legacy',account=None,status='COMPLETE',kind='diagnosis'):
        payload=dict(self.diag) if kind=='diagnosis' else {'title':'Old proposal','actions':[]}
        if account:payload['data']={'campaign_config':[{'campaign':{'resourceName':'customers/'+account+'/campaigns/12'}}]}
        with closing(app.db()) as d,d:d.execute('INSERT INTO work_items VALUES(?,?,?,?,?,?,?)',
            (ident,'daniela',kind,json.dumps(payload),status,'2026-12-01',json.dumps({'old_result':'preserved'})))
        return payload

    def test_legacy_attribution_is_explicit_scoped_audited_and_read_back(self):
        self.legacy_record()
        self.assertIsNone(self.req('/api/context?client=daniela')[1]['latest_diagnosis'])
        status,listing=self.req('/api/context/legacy?client=daniela')
        self.assertEqual(status,200);self.assertEqual(listing['items'][0]['id'],'legacy')
        self.assertEqual(self.req('/api/context/legacy?client=daniela&cursor=invalid')[0],400)
        self.assertNotIn('legacy',json.dumps(self.req('/api/context/legacy?client=borja')[1]))
        body={'id':'legacy','kind':'work','confirm':'VINCULAR legacy A 1111111111'}
        self.assertEqual(self.req('/api/context/attribute',body,authorized=False)[0],400)
        self.assertEqual(self.req('/api/context/attribute',{**body,'confirm':'yes'})[0],400)
        self.assertEqual(self.req('/api/context/attribute',body,'borja')[0],400)
        self.assertEqual(self.req('/api/context/attribute',body)[0],200)
        self.assertEqual(self.req('/api/context?client=daniela')[1]['latest_diagnosis']['id'],'legacy')
        self.assertEqual(self.req('/api/context/legacy?client=daniela')[1]['total'],0)
        with closing(app.db()) as d,d:
            self.assertEqual(d.execute("SELECT count(*) FROM audit WHERE action='context.attribute'").fetchone()[0],1)
            self.assertIn('preserved',d.execute("SELECT result FROM work_items WHERE id='legacy'").fetchone()[0])
        with patch.dict(os.environ,{'DANIELA_ADS_CUSTOMER_ID':'4444444444'}):
            self.assertEqual(self.req('/api/context/attribute',{**body,'confirm':'VINCULAR legacy A 4444444444'})[0],400)
            self.assertIsNone(self.req('/api/context?client=daniela')[1]['latest_diagnosis'])

    def test_legacy_contradictory_evidence_is_never_attributed(self):
        self.legacy_record(account='9999999999')
        self.assertEqual(self.req('/api/context/attribute',{'id':'legacy','kind':'work','confirm':'VINCULAR legacy A 1111111111'})[0],400)
        self.assertIsNone(self.req('/api/context?client=daniela')[1]['latest_diagnosis'])

    def test_legacy_proposal_requires_attribution_then_new_validation(self):
        self.legacy_record(kind='optimization',status='VALIDATED')
        self.assertEqual(self.req('/api/work/validate',{'id':'legacy'})[0],400)
        self.assertEqual(self.req('/api/context/attribute',{'id':'legacy','kind':'work','confirm':'VINCULAR legacy A 1111111111'})[1]['status'],'DRAFT')
        self.assertEqual(app.get_work(self.clients[0],'legacy')['status'],'DRAFT')
        self.assertEqual(app.get_work(self.clients[0],'legacy')['result']['old_result'],'preserved')
        self.assertEqual(self.req('/api/work/apply',{'id':'legacy','confirm':'Old proposal'})[0],400)

    def test_presentation_failure_keeps_execution_evidence_and_closes_turn(self):
        original=app.add_chat
        def persist(c,role,content):
            if role=='assistant':raise RuntimeError('Fixture presentation failure')
            return original(c,role,content)
        outcome=[{'id':'fixture-execution','status':'VERIFIED'}]
        with patch.object(e,'request',return_value=response()),patch.object(app,'auto_apply',return_value=outcome) as execute,patch.object(app,'add_chat',side_effect=persist):
            status,_=self.req('/api/chat',{'message':'Fixture execution then presentation error'})
        self.assertEqual(status,500);execute.assert_called_once()
        with closing(app.db()) as d,d:
            turn=d.execute('SELECT id,status FROM chat_turns').fetchone()
        self.assertEqual(turn['status'],'ERROR')
        record=turns.get(app.db,self.clients[0],turn['id'])
        evidence=next(t for t in record['tools'] if t['tool']=='execution_result')['evidence']
        self.assertEqual(evidence['autonomous'],outcome)
        self.assertEqual(record['tools'][-1]['evidence']['stage'],'presentation')

    def test_cli_review_uses_shared_context_and_persistent_turn_without_authorization(self):
        import io
        from altamira.ops import review
        saved=self.save_diagnosis()
        with patch.object(sys,'argv',['review.py','--client','daniela','--ai']),patch.object(sys,'stdout',io.StringIO()),patch.object(e,'_token',None),patch.dict(os.environ,{'GOOGLE_CLIENT_ID':'','GOOGLE_CLIENT_SECRET':'','GOOGLE_REFRESH_TOKEN':''}),patch.object(ai.sections,'collect',return_value=([],[])),patch.object(_ContextService,'_research',return_value=([],None)),patch.object(e,'request',return_value=response()) as model,patch.object(o,'diagnosis',return_value=self.diag) as diagnose,patch.object(app,'auto_apply') as apply:
            self.assertEqual(review.main(),0)
        apply.assert_not_called()
        diagnose.assert_called_once_with(self.clients[0],30)
        self.assertIn(saved['id'],json.dumps(model.call_args.args[1]))
        history=app.get_chat(self.clients[0])
        self.assertIn('[Revisión programada]',history[-1]['content'])
        self.assertTrue(history[-1]['turn_id'])
        self.assertEqual(turns.get(app.db,self.clients[0],history[-1]['turn_id'])['status'],'MODEL')

    def test_preflight_error_is_saved_in_turn_trace(self):
        with patch.object(o,'diagnosis',side_effect=e.Problem('Fixture missing scope')),patch.object(e,'request',return_value=response('No se pudo actualizar la fuente.')):
            status,result=self.req('/api/chat',{'message':'Realiza una auditoría profunda de 30 días'})
        self.assertEqual(status,200)
        trace=turns.get(app.db,self.clients[0],result['turn_id'])['tools']
        failed=next(t for t in trace if t['tool']=='diagnose_account')
        self.assertEqual(failed['status'],'error')
        self.assertEqual(failed['evidence']['error'],'Fixture missing scope')

    def test_failed_provider_turn_is_marked_error(self):
        status,result=self.req('/api/chat',{'message':'Pregunta conceptual'})
        self.assertEqual(status,500)
        with closing(app.db()) as d,d:
            turn=d.execute('SELECT status FROM chat_turns').fetchone()
        self.assertEqual(turn['status'],'ERROR')


if __name__=='__main__':unittest.main()
