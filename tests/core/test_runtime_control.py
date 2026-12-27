"""Global stop, generation and provenance regressions; no Google requests."""
import json,os,sqlite3,tempfile,threading,unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from altamira.web import app
from altamira.core import engine as e, runtime_control as control
from altamira.evidence import evidence_policy as ep
from altamira.ops import scheduler
from altamira.ads import optimization as o
from altamira.ai import assistant as ai
from tests.evidence import test_context_integration as integration

ADS='https://googleads.googleapis.com/v26/customers/1111111111/googleAds:mutate'
GA4='https://analyticsadmin.googleapis.com/v1beta/properties/123/keyEvents'
GTM='https://tagmanager.googleapis.com/tagmanager/v2/accounts/1/containers/2/versions/3:publish'

class ControlTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/'state.sqlite3'
        self.db=lambda:sqlite3.connect(self.path,timeout=2)
        with closing(self.db()) as d,d:d.executescript(integration.SCHEMA)
    def test_persistence_revocation_and_exact_rearm(self):
        scheduler.ensure(self.db)
        with closing(self.db()) as d,d:
            d.execute("INSERT INTO auto_grants VALUES('g','a','c','target','enable_campaign','1','2099','ACTIVE',NULL)")
            d.execute("INSERT INTO review_schedules VALUES('a','c',1,1,7,'ai',1,'2099','before','binding')")
        stopped=control.transition(self.db,freeze=True)
        self.assertTrue(control.status(self.db)['frozen'])
        with closing(self.db()) as d:
            self.assertEqual(d.execute('SELECT status FROM auto_grants').fetchone()[0],'REVOKED')
            self.assertEqual(d.execute('SELECT enabled,apply_authorized FROM review_schedules').fetchone(),(1,0))
        with self.assertRaises(e.Problem):control.transition(self.db,freeze=False,epoch=stopped['epoch'],confirm='yes')
        with self.assertRaises(e.Problem):control.transition(self.db,freeze=False,epoch=stopped['epoch']-1,confirm='REARMAR ESCRITURAS')
        state=control.transition(self.db,freeze=False,epoch=stopped['epoch'],confirm='REARMAR ESCRITURAS')
        self.assertFalse(state['frozen'])
        with closing(self.db()) as d:
            self.assertEqual(d.execute('SELECT status FROM auto_grants').fetchone()[0],'REVOKED')
            self.assertEqual(d.execute('SELECT apply_authorized FROM review_schedules').fetchone()[0],0)
            self.assertEqual(d.execute('SELECT action FROM audit ORDER BY id').fetchall(),[('runtime.stop',),('runtime.rearm',)])
    def test_transport_stop_works_for_every_write_but_not_validate_or_read(self):
        with patch.object(e.api_runtime,'reserve'),patch.object(e,'_request_once',return_value={}) as send:
            with self.assertRaises(e.Problem):e.request(ADS,{'validateOnly':False})
            control.transition(self.db,freeze=True)
            with control.operation(self.db):
                for url,data,method in ((ADS,{'validateOnly':False},None),(GA4,{'eventName':'form_submit'},None),(GTM,None,'POST')):
                    with self.assertRaises(e.Problem):e.request(url,data,method=method)
                send.assert_not_called()
                e.request(ADS,{'validateOnly':True})
                e.request(GA4)
                self.assertEqual(send.call_count,2)
    def test_stop_rearm_during_quota_wait_invalidates_old_dispatch(self):
        def stop_and_rearm(*_):
            state=control.transition(self.db,freeze=True)
            control.transition(self.db,freeze=False,epoch=state['epoch'],confirm='REARMAR ESCRITURAS')
        with control.operation(self.db),patch.object(e.api_runtime,'reserve',side_effect=stop_and_rearm),patch.object(e,'_request_once') as send:
            with self.assertRaises(e.Problem):e.request(GTM,method='POST')
            send.assert_not_called()
        with control.operation(self.db),patch.object(e.api_runtime,'reserve'),patch.object(e,'_request_once',return_value={}) as send:
            e.request(GTM,method='POST')
            send.assert_called_once()

class StopHTTPTests(unittest.TestCase):
    def setUp(self):
        self.fx=integration.ContextHTTP();self.fx.setUp();self.addCleanup(self.fx.tearDown)
        self.c=self.fx.clients[0]
    def test_stop_nonblocking_against_mutation_lock_and_manual_apply(self):
        with app.mutation_lock():
            self.assertEqual(self.fx.req('/api/runtime/stop',{},authorized=False)[0],400)
            status,out=self.fx.req('/api/runtime/stop',{})
            self.assertEqual(status,200,out)
            self.assertTrue(out['frozen'])
        self.assertTrue(self.fx.req('/api/runtime')[1]['frozen'])
        plan={'title':'Pause','objective':'Test','evaluation':'Test','actions':[{'type':'pause_campaign','target':'customers/1111111111/campaigns/12','reason':'Reviewed'}]}
        p=app.save_work(self.c,'optimization',o.action_plan(self.c,plan))
        with patch.object(o,'validate',return_value={'fingerprint':'abc','diff':[],'operations':[]}):
            self.assertEqual(self.fx.req('/api/work/validate',{'id':p['id']})[0],200)
        with patch.dict(os.environ,{'ALLOW_ADS_WRITE':'true'}):
            self.assertEqual(self.fx.req('/api/work/apply',{'id':p['id'],'confirm':'Pause','fingerprint':'abc'})[0],400)
        self.fx.execute.assert_not_called()
    def test_stopped_chat_still_reads_no_executor(self):
        self.fx.req('/api/runtime/stop',{})
        result={'answer':'Plan','completion':'model','trace':[],'plans':[],'changes':[],'audits':[]}
        with patch.object(ai,'chat',return_value=result),patch.object(app,'auto_apply') as auto,patch.object(app,'execute_chat_drafts') as exe:
            status,out=self.fx.req('/api/chat',{'message':'Revisa','execute_validated':True})
        self.assertEqual(status,200,out);self.assertIn('Parada de emergencia',out['answer'])
        auto.assert_not_called();exe.assert_not_called()

class EvidenceTests(unittest.TestCase):
    def test_all_exposed_tools_classified(self):
        names={t['function']['name'] for t in (ai.TOOLS+ai.CONTEXT_TOOLS)}
        self.assertEqual(names-(ep.STRUCTURED|ep.REVIEW),set())
        self.assertFalse(ep.STRUCTURED & ep.REVIEW)
        self.assertEqual(ep.review_sources([{'tool':'read_detail:campaign_config'},{'tool':'read_ads'}]),[])
        for name in ('get_cro_scan','get_seo_scan','get_diagnosis','read_gsc','capture_seo_scan','keyword_planner','future_tool'):
            self.assertEqual(ep.review_sources([{'tool':name,'status':'error'}]),[name])
    def test_read_only_review_keeps_evidence_gate_without_proposal_footer(self):
        fx=integration.ContextHTTP();fx.setUp();self.addCleanup(fx.tearDown)
        result={'answer':'Revisión de solo lectura.', 'completion':'local', 'read_only':True,
                'trace':[{'tool':'review_ads_optimization','status':'ok'}], 'plans':[], 'changes':[], 'audits':[]}
        with patch.object(ai,'chat',return_value=result),patch.object(app,'auto_apply') as auto,patch.object(app,'execute_chat_drafts') as exe:
            status,out=fx.req('/api/chat',{'message':'/revisar-ads 12','execute_validated':True})
        self.assertEqual(status,200,out)
        self.assertEqual(out['answer'],'Revisión de solo lectura.')
        self.assertEqual(out['autonomous'],[])
        auto.assert_not_called();exe.assert_not_called()

    def test_preloaded_context_preserves_counts_but_not_remote_error_prose(self):
        raw={'latest_diagnosis':{'id':'fixture','current':{'clicks':37},'errors':{'ads':'UNTRUSTED_REMINDER'}},'sources':[{'error':'UNTRUSTED_REMINDER'}]}
        out=ep.model_summary(raw)
        self.assertEqual(out['latest_diagnosis']['current']['clicks'],37)
        self.assertEqual(out['latest_diagnosis']['errors']['count'],1)
        self.assertNotIn('UNTRUSTED_REMINDER',json.dumps(out))
        self.assertIn('UNTRUSTED_REMINDER',json.dumps(raw))
        self.assertEqual(ep.review_sources([{'tool':'list_saved_diagnoses'}]),['list_saved_diagnoses'])
    def test_history_keeps_review_gate_and_clear_detaches(self):
        fx=integration.ContextHTTP();fx.setUp();self.addCleanup(fx.tearDown)
        def chat(c,*args,**kwargs):
            trace=[{'tool':'get_cro_scan','status':'ok'}]
            kwargs['record_tool']('get_cro_scan','ok',{'source':'saved'})
            return {'answer':'Revisión','completion':'model','trace':trace,'plans':[],'changes':[],'audits':[]}
        with patch.object(ai,'chat',side_effect=chat),patch.object(app,'auto_apply') as auto,patch.object(app,'execute_chat_drafts') as exe:
            status,out=fx.req('/api/chat',{'message':'Lee CRO','execute_validated':True})
            self.assertEqual(status,200,out);auto.assert_not_called();exe.assert_not_called()
        result={'answer':'Plan','completion':'model','trace':[{'tool':'read_ads','status':'ok'}],'plans':[],'changes':[],'audits':[]}
        with patch.object(ai,'chat',return_value=result),patch.object(app,'auto_apply',return_value=[]) as auto,patch.object(app,'execute_chat_drafts',return_value=[]) as exe:
            status,out=fx.req('/api/chat',{'message':'Aplica','execute_validated':True})
            self.assertEqual(status,200,out);auto.assert_not_called();exe.assert_not_called()
            self.assertEqual(fx.req('/api/chat/clear',{})[0],200)
            status,out=fx.req('/api/chat',{'message':'Consulta Ads','execute_validated':True})
            self.assertEqual(status,200,out);auto.assert_called_once();exe.assert_called_once()

if __name__=='__main__':unittest.main()
