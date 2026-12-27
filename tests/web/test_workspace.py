"""Client workspace and document references: mock providers, no external traffic."""
import json
import os
import threading
import time
import unittest
from unittest.mock import patch
from tests.evidence import test_context_integration as integration
from altamira.web import app
from altamira.core import engine as e

class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.fixture=integration.ContextHTTP()
        self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)
        self.req=self.fixture.req
        self.payload={'title':'Briefing sintético','category':'briefing','content':'Objetivo: solicitudes de primera cita.','reviewed':True,'shared':False}

    def add(self,**kwargs):
        status,doc=self.req('/api/documents/add',{**self.payload,**kwargs})
        self.assertEqual(status,200,doc)
        return doc

    def query(self,name,args=None,client='daniela'):
        return self.req('/api/context/query',{'tool':name,'arguments':args or {}},client)

    def test_explicit_share_and_revoke_no_cross_client_or_account(self):
        doc=self.add()
        ident=doc['id']
        self.assertEqual(self.req('/api/documents?client=daniela')[1]['items'][0]['id'],ident)
        self.assertEqual(self.query('list_client_documents')[1]['total'],0)
        self.assertEqual(self.query('get_client_document',{'document_id':ident})[0],400)
        self.assertEqual(self.req('/api/documents/share',{'id':ident,'shared':True})[0],400)
        self.assertEqual(self.req('/api/documents/share',{'id':ident,'shared':True,'reviewed':True})[0],200)
        self.assertEqual(self.query('list_client_documents')[1]['items'][0]['id'],ident)
        self.assertIn('Objetivo:',self.query('get_client_document',{'document_id':ident})[1]['text'])
        self.assertEqual(self.query('get_client_document',{'document_id':ident},client='borja')[0],400)
        self.assertEqual(self.req('/api/documents/get?client=borja&id='+ident)[0],400)
        self.assertEqual(self.req('/api/documents/share',{'id':ident,'shared':False},'borja')[0],400)
        with patch.dict(os.environ,{'DANIELA_ADS_CUSTOMER_ID':'9999999999'}):
            self.assertEqual(self.req('/api/documents?client=daniela')[1]['items'],[])
            self.assertEqual(self.query('get_client_document',{'document_id':ident})[0],400)
        self.assertEqual(self.req('/api/documents/share',{'id':ident,'shared':False})[0],200)
        self.assertEqual(self.query('get_client_document',{'document_id':ident})[0],400)
        self.assertEqual(self.req('/api/documents/get?client=daniela&id='+ident)[0],200)
        self.fixture.network.assert_not_called()

    def test_bounds_dedup_validation_and_redaction(self):
        self.assertEqual(self.req('/api/documents/add',{**self.payload,'reviewed':False})[0],400)
        self.assertEqual(self.req('/api/documents/add',{**self.payload,'content':'x'*40001})[0],400)
        self.assertEqual(self.req('/api/documents/add',self.payload,authorized=False)[0],400)
        doc=self.add(content='Texto de referencia '+('a'*6000)+' correo prueba@example.com api_key=FAKESECRET000',shared=True)
        same=self.add(content='Texto de referencia '+('a'*6000)+' correo prueba@example.com api_key=FAKESECRET000',shared=False)
        self.assertEqual(doc['id'],same['id'])
        self.assertTrue(same['shared'])
        first=self.query('get_client_document',{'document_id':doc['id']})[1]
        self.assertEqual(len(first['text']),4500)
        second=self.query('get_client_document',{'document_id':doc['id'],'offset':first['next_cursor']})[1]
        self.assertNotIn('prueba@example.com',second['text'])
        self.assertNotIn('FAKESECRET000',second['text'])
        self.assertIn('[REDACTED_EMAIL]',second['text'])
        self.assertIsNone(second['next_cursor'])
        self.assertEqual(self.req('/api/documents/get?client=daniela&id='+doc['id']+'&offset=wrong')[0],400)
        # Summary contains only count, not document body/title.
        ctx=self.req('/api/context?client=daniela')[1]
        self.assertEqual(ctx['documents']['shared_count'],1)
        self.assertNotIn('Briefing sintético',json.dumps(ctx,ensure_ascii=False))

    def test_chat_reads_document_and_disallows_automatic_writes(self):
        doc=self.add(shared=True)
        calls=[integration.tool('get_client_document',{'document_id':doc['id']})]
        with patch.object(e,'request',side_effect=[integration.response('',calls),integration.response('Plan basado en el documento.')]) as model,patch.object(app,'auto_apply') as delegated,patch.object(app,'execute_chat_drafts') as explicit:
            status,out=self.req('/api/chat',{'message':'Revisa mi briefing','execute_validated':True})
        self.assertEqual(status,200,out)
        self.assertIn('requieren revisión y aprobación individual',out['answer'])
        self.assertTrue(any(x.get('id')==doc['id'] and x.get('kind')=='document' for x in out['references']))
        delegated.assert_not_called();explicit.assert_not_called()
        sent=json.dumps(model.call_args.args[1],ensure_ascii=False)
        self.assertIn('solicitudes de primera cita',sent)
        self.assertIn(doc['id'],sent)

    def test_independent_persisted_jobs_per_client(self):
        started=threading.Event();release=threading.Event()
        def fake(c,message,**kwargs):
            if c['id']=='daniela':
                started.set()
                if not release.wait(5):raise AssertionError('timeout in fixture')
            return {'answer':message,'changes':[],'plans':[]}
        def wait(client,ident):
            for _ in range(100):
                status,result=self.req('/api/chat/jobs?client='+client+'&id='+ident)
                self.assertEqual(status,200)
                if result['status']=='COMPLETE':return result
                time.sleep(.025)
            self.fail('Trabajo no completado')
        with patch.object(app,'run_chat',side_effect=fake):
            try:
                status,a=self.req('/api/chat/jobs',{'message':'A'});self.assertEqual(status,202)
                self.assertTrue(started.wait(2))
                self.assertEqual(self.req('/api/chat/jobs',{'message':'duplicado'})[0],400)
                status,b=self.req('/api/chat/jobs',{'message':'B'},'borja');self.assertEqual(status,202)
                self.assertEqual(wait('borja',b['id'])['result']['answer'],'B')
                self.assertEqual(self.req('/api/chat/jobs?client=borja&id='+a['id'])[0],400)
            finally:release.set()
            self.assertEqual(wait('daniela',a['id'])['result']['answer'],'A')

if __name__=='__main__':unittest.main()
