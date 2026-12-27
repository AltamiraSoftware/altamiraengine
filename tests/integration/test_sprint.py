"""Regression suite for the autonomous sprint; no external calls or live writes."""
from contextlib import closing
import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from altamira.core import api_runtime
from altamira.web import app
from altamira.ai import assistant as ai
from altamira.core import engine as e
from altamira.ads import optimization as o
from altamira.ai import jobs
from altamira.measurement import measurement
from altamira.evidence.context_service import outbound_messages
from tests.evidence import test_context_integration as fixtures

class PrivacyAndRuntime(unittest.TestCase):
    def test_outbound_all_paths_and_protocol(self):
        client=dict(id='demo',name='Demo',sector='Coaching',domain='example.com',location='Madrid',services=['Coach'],monthly_cap=100)
        raw='Consulta de demo@example.com; DNI 12345678Z; token=secreto'
        messages=[{'role':'user','content':raw}]
        result={'choices':[{'finish_reason':'stop','message':{'content':None}}]}
        requests=[]
        def provider(url,data,headers,**kwargs):
            requests.append(data)
            return result
        with patch.dict(os.environ,{'OPENROUTER_API_KEY':'fake','OPENROUTER_MODEL':'fake','OPENROUTER_FALLBACK_MODEL':'fallback'}),patch.object(e,'request',side_effect=provider):
            r=ai.chat(client,messages,lambda *a:{'id':'p'},lambda *a:{'id':'c'},lambda *a:{'id':'d'})
        self.assertEqual(r['completion'],'fallback')
        self.assertEqual(len(requests),3)
        for req in requests:
            serialized=json.dumps(req)
            self.assertNotIn('demo@example.com',serialized)
            self.assertNotIn('12345678Z',serialized)
        tool_id='call_123456789012345'
        m=outbound_messages([{'role':'assistant','content':'','reasoning_details':[{'text':raw}],
                              'tool_calls':[{'id':tool_id,'function':{'name':'read_ads','arguments':json.dumps({'reason':raw,'target':'customers/1111111111/campaigns/12'})}}]},
                             {'role':'tool','tool_call_id':tool_id,'content':json.dumps({'email':'demo@example.com','id':'1234567890','termPerformance':['private']})}])
        self.assertEqual(m[0]['tool_calls'][0]['id'],tool_id)
        self.assertEqual(m[1]['tool_call_id'],tool_id)
        self.assertNotIn('reasoning_details',m[0])
        self.assertNotIn('demo@example.com',str(m))
        self.assertIn('customers/1111111111/campaigns/12',str(m))
        self.assertNotIn('private',str(m))

    def test_runtime_classifier_and_no_mutation_retry(self):
        self.assertEqual(api_runtime.classify(403,'ACCESS_TOKEN_SCOPE_INSUFFICIENT'),'scope_missing')
        self.assertEqual(api_runtime.classify(400,'invalid_grant'),'oauth_reauthorize')
        self.assertEqual(api_runtime.classify(403,'DEVELOPER_TOKEN_NOT_APPROVED'),'ads_access_restricted')
        with app.control.operation(app.db),patch.object(e,'_request_once',side_effect=e.APIProblem(429,'quota','quota')),patch.object(api_runtime,'reserve'),patch.object(e.time,'sleep') as sleep:
            with self.assertRaises(e.APIProblem):e.request('https://googleads.googleapis.com/v26/customers/1111111111/googleAds:mutate',{'validateOnly':False})
            e._request_once.assert_called_once();sleep.assert_not_called()
        with patch.object(e,'_request_once',side_effect=[e.APIProblem(429,'quota','quota',4),{}]),patch.object(api_runtime,'reserve'),patch.object(e.time,'sleep') as sleep:
            e.request('https://googleads.googleapis.com/v26/customers/1111111111/googleAds:searchStream',{'query':'SELECT customer.id FROM customer'})
            self.assertEqual(e._request_once.call_count,2);sleep.assert_called_once_with(4)

    def test_limiter_shared_file_and_wait(self):
        with tempfile.TemporaryDirectory() as tmp:
            now=[1000.]
            waits=[]
            def sleep(seconds):waits.append(seconds);now[0]+=seconds+.001
            for _ in range(25):api_runtime.reserve(Path(tmp),'gtm',clock=lambda:now[0],sleep=sleep)
            self.assertEqual(len(waits),1)
            self.assertGreaterEqual(waits[0],100)
            self.assertEqual(len(json.loads((Path(tmp)/'data/api-quota.json').read_text(encoding='utf-8'))['gtm']),25)

    def test_ga4_key_event_pagination_and_gtm_redaction(self):
        client={'ga4_property':'123','gtm_account':'456','gtm_container':'789'}
        with patch.object(measurement,'get',side_effect=[{'keyEvents':[{'eventName':'contact','name':'properties/123/keyEvents/1','private':'x'}],'nextPageToken':'a+b'}, {'keyEvents':[{'eventName':'form_submit'}]}]) as get:
            r=measurement.key_events(client)
            self.assertEqual(len(r['rows']),2)
            self.assertNotIn('private',str(r))
            self.assertIn('pageToken=a%2Bb',get.call_args_list[1].args[0])
        with patch.object(measurement,'get',return_value={'containerVersionId':'1','tag':[{'tagId':'1','name':'Contact','type':'gaawe','parameter':[{'value':'secret'}]}],'trigger':[],'variable':[]}) as get:
            r=measurement.gtm_live(client)
            self.assertNotIn('secret',str(r))
            self.assertEqual(r['counts']['tags'],1)
            self.assertIn('accounts/456/containers/789/versions:live',get.call_args.args[0])
        with patch.object(measurement,'get') as get:
            with self.assertRaises(e.Problem):measurement.gtm_live({'gtm_account':'1','gtm_container':'GTM-A'})
            get.assert_not_called()

    def test_explicit_research_mapping(self):
        rows=e.parse_research({'domain':'example.com'},'Tema propio;Cantidad\nservicio;45\n',{'keyword':'Tema propio','volume':'Cantidad'})
        self.assertEqual(rows[0]['keyword'],'servicio');self.assertEqual(rows[0]['volume'],'45')

class SprintHTTP(unittest.TestCase):
    setUp=fixtures.ContextHTTP.setUp
    tearDown=fixtures.ContextHTTP.tearDown
    req=fixtures.ContextHTTP.req

    def plan(self):
        return {'title':'Pausa','objective':'Test','evaluation':'Test','actions':[{'type':'pause_campaign','target':'customers/1111111111/campaigns/12','reason':'Prueba'}]}

    def test_revision_invalidates_previous_approval_and_cross_account(self):
        _,r=self.req('/api/work/create',{'plan':self.plan()})
        with patch.object(o,'validate',return_value={'fingerprint':'old','diff':[]}):
            self.assertEqual(self.req('/api/work/validate',{'id':r['id']})[0],200)
        revised=self.plan();revised['title']='Revisión'
        status,new=self.req('/api/proposals/revise',{'kind':'work','id':r['id'],'plan':revised})
        self.assertEqual(status,200);self.assertEqual(new['status'],'DRAFT')
        self.assertEqual(new['payload']['revision_of'],r['id'])
        old=app.get_work(self.clients[0],r['id'])
        self.assertEqual(old['status'],'SUPERSEDED')
        self.assertEqual(old['result']['superseded_by'],new['id'])
        self.assertEqual(self.req('/api/work/apply',{'id':r['id'],'confirm':'Pausa','fingerprint':'old'})[0],400)
        self.assertEqual(self.req('/api/proposals/revise',{'kind':'work','id':new['id'],'plan':revised},client='borja')[0],400)

    def test_health_config_vs_real(self):
        status,body=self.req('/api/health?client=daniela')
        self.assertEqual(status,200);self.assertFalse(body['live'])
        self.assertEqual(body['ads_access_level'],'not_verified')
        self.network.assert_not_called()

    def test_background_chat_poll_and_isolation(self):
        started=threading.Event();release=threading.Event()
        def run(c,message,**kwargs):
            started.set();release.wait(5);return {'answer':'Done','completion':'local'}
        try:
            with patch.object(app,'run_chat',side_effect=run):
                status,job=self.req('/api/chat/jobs',{'message':'Demo'})
                self.assertEqual(status,202)
                self.assertTrue(started.wait(2))
                self.assertEqual(self.req('/api/chat/jobs',{'message':'Duplicado'})[0],400)
                self.assertEqual(self.req('/api/chat/jobs?client=borja&id='+job['id'])[0],400)
                self.assertEqual(self.req('/api/chat/jobs?client=daniela')[1]['id'],job['id'])
                self.assertEqual(self.req('/api/context?client=borja')[0],200)
                release.set()
                for _ in range(50):
                    _,j=self.req('/api/chat/jobs?client=daniela&id='+job['id'])
                    if j['status']=='COMPLETE':break
                    time.sleep(.025)
                self.assertEqual(j['status'],'COMPLETE')
                self.assertEqual(j['result']['answer'],'Done')
                app.run_chat.assert_called_once()
        finally:release.set()

    def test_direct_approval_requires_exact_fingerprint_and_delegation(self):
        plan=self.plan();plan['actions'][0]['type']='enable_campaign'
        _,r=self.req('/api/work/create',{'plan':plan})
        with patch.object(o,'validate',return_value={'fingerprint':'new','diff':[]}):
            self.assertEqual(self.req('/api/work/validate',{'id':r['id']})[0],200)
        with patch.dict(os.environ,{'ALLOW_ADS_WRITE':'true'}):
            self.assertEqual(self.req('/api/work/apply',{'id':r['id'],'confirm':'Pausa','fingerprint':'old'})[0],400)
            status,error=self.req('/api/work/apply',{'id':r['id'],'confirm':'Pausa','fingerprint':'new'})
            self.assertEqual(status,400);self.assertIn('delegación',error['error'])

class BackupTests(unittest.TestCase):
    def test_authenticated_snapshot(self):
        import sqlite3
        from altamira.ops import backup
        try:backup.crypto()
        except RuntimeError:self.skipTest('cryptography opcional no instalado')
        with tempfile.TemporaryDirectory() as tmp:
            src=Path(tmp)/'test.sqlite3';out=Path(tmp)/'test.enc'
            with closing(sqlite3.connect(src)) as db,db:
                db.execute('CREATE TABLE test(secret TEXT)')
                db.execute("INSERT INTO test VALUES('fixture-secret-data')")
            backup.create(src,out,'fixture password 123')
            self.assertNotIn(b'fixture-secret-data',out.read_bytes())
            self.assertTrue(backup.verify(out,'fixture password 123'))
            if os.name!='nt':self.assertEqual(out.stat().st_mode & 0o777,0o600)  # Windows no tiene modos POSIX
            with self.assertRaises(Exception):backup.verify(out,'wrong password 12345')
            with self.assertRaises(FileExistsError):backup.create(src,out,'fixture password 123')
