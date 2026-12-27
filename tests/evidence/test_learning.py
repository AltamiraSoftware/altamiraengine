"""Synthetic account reports and durable execution outcomes; no external mutations."""
from contextlib import closing
import json
from datetime import datetime, timezone, timedelta
from unittest.mock import patch
import unittest
from altamira.web import app
from altamira.core import engine as e
from altamira.ads import optimization as o
from altamira.evidence import learning as l
from altamira.ops import scheduler
from tests.evidence import test_context_integration as integration
from altamira.measurement import measurement_gate as mg

AT=datetime(2026,12,21,12,tzinfo=timezone.utc)
CID='1234567890'
def row(clicks=50,cost=30,conv=10,cid=CID,status='ENABLED',name='Campaña fixture'):
    return {'campaign':{'id':cid,'name':name,'status':status},
            'metrics':{'clicks':str(clicks),'impressions':'1000','costMicros':str(cost*10**6),'conversions':conv}}

class LearningHTTP(unittest.TestCase):
    def setUp(self):
        self.fixture=integration.ContextHTTP();self.fixture.setUp();self.addCleanup(self.fixture.tearDown)
        self.req=self.fixture.req
        self.c=self.fixture.clients[0]
        self.c.update(target_cpa=10,min_clicks=30,conversion_lag_days=3)
        self.c.update(mg.declare(self.c,['customers/1111111111/conversionActions/99'],True))
        self.report_patch=patch.object(e,'report',return_value=[{'customer':{'id':'1111111111','currencyCode':'EUR','timeZone':'Europe/Madrid'}}])
        self.report=self.report_patch.start();self.addCleanup(self.report_patch.stop)
        self.now_patch=patch.object(l,'now',return_value=AT)
        self.now=self.now_patch.start();self.addCleanup(self.now_patch.stop)

    def test_scan_historical_windows_and_idempotence_and_scope(self):
        with patch.object(e,'query',side_effect=[[row(100,45,0)],[row(100,20,3)]]) as query:
            status,out=self.req('/api/learning/scan',{'days':14})
            self.assertEqual(status,200,out)
            self.assertEqual(out['status'],'COMPLETE')
            self.assertEqual(out['result']['period'],['2026-12-04','2026-12-17'])
            self.assertEqual(out['result']['previous_period'],['2026-11-20','2026-12-03'])
            self.assertIn('zero_conversions',[f['code'] for f in out['result']['opportunities']])
            self.assertEqual(out['result']['opportunities'][0]['campaign_id'],CID)
            self.assertEqual(self.req('/api/learning/scan',{'days':14})[1]['id'],out['id'])
            self.assertEqual(query.call_count,2);self.assertIn("BETWEEN '2026-12-04' AND '2026-12-17'",query.call_args_list[0].args[1])
        self.assertEqual(self.req('/api/learning?client=borja')[1]['latest'],None)
        self.assertEqual(self.req('/api/learning/get?client=borja&kind=scans&id='+out['id'])[0],400)
        item=self.req('/api/context/query',{'tool':'get_learning_evidence','arguments':{'kind':'scans','evidence_id':out['id'],'dataset':'current_campaigns','limit':1}})[1]
        self.assertEqual(item['rows']['items'][0]['id'],CID)
        self.assertEqual(item['kind'],'learning_scan')
        self.assertEqual(self.req('/api/learning/scan',{'days':10})[0],400)
        self.assertEqual(self.req('/api/learning/scan',{'days':14},authorized=False)[0],400)
        with patch.object(e,'request',return_value=integration.response('Consulta de oportunidades guardadas.')) as model:
            status,chat=self.req('/api/chat',{'message':'Revisa las oportunidades guardadas.'})
        self.assertEqual(status,200,chat)
        self.assertIn(out['id'],json.dumps(model.call_args.args[1]))
        self.assertIn(out['id'],json.dumps(chat['references']))
        status,mem=self.req('/api/memory/prepare',{'category':'learning','title':'Clics sin conversiones','statement':'Revisar medición e intención','reviewed':True,'evidence':[{'kind':'learning_scan','id':out['id']}]})
        self.assertEqual(status,200,mem)
        self.assertEqual(mem['status'],'DRAFT')

    def test_query_errors_and_truncation_not_zero_or_action(self):
        with patch.object(e,'query',side_effect=[e.Problem('Cuota temporal'),[row()]]):
            status,out=self.req('/api/learning/scan',{'days':7})
        self.assertEqual(status,200,out);self.assertEqual(out['status'],'PARTIAL')
        self.assertEqual(out['result']['opportunities'],[])
        self.assertIn('current',out['result']['errors'])
        with patch.object(e,'query',side_effect=[[row()]*500,[row()]]):
            _,again=self.req('/api/learning/scan',{'days':7})
        self.assertEqual(again['id'],out['id']);self.assertEqual(again['status'],'PARTIAL')
        with patch.object(e,'query',side_effect=[[row()],[row()]]):
            _,retry=self.req('/api/learning/scan',{'days':7})
        self.assertEqual(retry['id'],out['id']);self.assertEqual(retry['status'],'COMPLETE')

    def journal(self,ident='verified-change',action='disable_partners',state='VERIFIED',when=datetime(2026,11,1,tzinfo=timezone.utc),cid=CID):
        self.now.return_value=when
        with closing(app.db()) as d,d:
            l.record_attempt(d,self.c,ident,{'diff':[{'action':action,'campaign_id':cid}]})
            if state!='APPLYING':l.record_outcome(d,self.c,ident,state)
        self.now.return_value=AT

    def test_impact_evaluation_observational_only(self):
        self.journal()
        self.journal('recent',when=datetime(2026,12,15,tzinfo=timezone.utc),cid='42')
        self.journal('uncertain',state='APPLIED',cid='43')
        # Opportunities, then before/after for one mature verified change.
        with patch.object(e,'query',side_effect=[[row()],[row()],[row(100,100,10)],[row(100,80,10)]]) as query:
            status,scan=self.req('/api/learning/scan',{'days':14})
        self.assertEqual(status,200,scan);self.assertEqual(query.call_count,4)
        ev=l.get(app.db,self.c,'changes','verified-change')['evaluation']
        self.assertEqual(ev['status'],'OBSERVED')
        self.assertEqual(ev['campaigns'][0]['cpa_delta_pct'],-20.0)
        self.assertEqual(ev['before_period'],['2026-10-18','2026-10-31'])
        self.assertEqual(ev['after_period'],['2026-11-09','2026-11-22'])
        self.assertIsNone(l.get(app.db,self.c,'changes','recent')['evaluation'])
        self.assertIsNone(l.get(app.db,self.c,'changes','uncertain')['evaluation'])
        self.assertIn('no prueba causal',ev['note'])
        # Exact observation accepted as evidence, not automatically confirmed.
        status,mem=self.req('/api/memory/prepare',{'category':'learning','title':'CPA observado','statement':'Comparación descriptiva, no causal','reviewed':True,'evidence':[{'kind':'learning_change','id':'verified-change'}]})
        self.assertEqual(status,200,mem)

    def test_overlapping_uncertain_attempt_blocks_conclusion(self):
        self.journal()
        self.journal('interference',when=datetime(2026,11,10,tzinfo=timezone.utc),state='APPLYING')
        with patch.object(e,'query',side_effect=[[row()],[row()],[row()],[row()]]):
            status,out=self.req('/api/learning/scan',{'days':14})
        self.assertEqual(status,200,out)
        ev=l.get(app.db,self.c,'changes','verified-change')['evaluation']
        self.assertEqual(ev['status'],'INCONCLUSIVE');self.assertIn('interference',ev['overlap_ids'])
        status,_=self.req('/api/memory/prepare',{'category':'learning','title':'No demostrado','statement':'No afirmar observación suficiente','reviewed':True,'evidence':[{'kind':'learning_change','id':'verified-change'}]})
        self.assertEqual(status,400)

    def test_measurement_profile_change_no_efficacy_query(self):
        self.journal()
        self.c['verified_measurement']=False
        with patch.object(e,'query',side_effect=[[row(100,50,0)],[row()]]) as q:
            status,out=self.req('/api/learning/scan',{'days':14})
        self.assertEqual(status,200,out);self.assertEqual(q.call_count,2)
        self.assertEqual(out['result']['opportunities'][0]['code'],'verify_measurement')
        ev=l.get(app.db,self.c,'changes','verified-change')['evaluation']
        self.assertEqual(ev['status'],'INCONCLUSIVE')
        self.assertIn('Medición',ev['reason'])

    def test_execution_transaction_links_only_verified_outcome(self):
        plan={'title':'Fixture','actions':[{'type':'disable_partners','target':'customers/1111111111/campaigns/'+CID}]}
        rec=app.save_work(self.c,'optimization',plan)
        app.work_state(self.c,rec['id'],'APPLYING',{'diff':[{'action':'disable_partners','campaign_id':CID}]})
        self.assertEqual(l.get(app.db,self.c,'changes',rec['id'])['state'],'APPLYING')
        app.work_state(self.c,rec['id'],'APPLIED',{})
        self.assertEqual(l.get(app.db,self.c,'changes',rec['id'])['state'],'APPLIED')
        app.work_state(self.c,rec['id'],'VERIFIED',{'verification':{'all_verified':True}})
        self.assertEqual(l.get(app.db,self.c,'changes',rec['id'])['state'],'VERIFIED')

    def test_bidding_stabilization_and_missing_rows(self):
        self.journal(action='change_bidding')
        self.c['conversion_lag_days']=3
        with patch.object(e,'query',side_effect=[[row()],[row()],[row()],[]]):
            status,scan=self.req('/api/learning/scan',{'days':14})
        self.assertEqual(status,200,scan)
        ev=l.get(app.db,self.c,'changes','verified-change')['evaluation']
        self.assertEqual(ev['status'],'INCONCLUSIVE')
        self.assertIsNone(ev['campaigns'][0]['after'])

    def test_deterministic_learning_draft_and_scope(self):
        self.journal()
        with patch.object(e,'query',side_effect=[[row()],[row()],[row(100,100,10)],[row(100,80,10)]]):
            status,scan=self.req('/api/learning/scan',{'days':14})
        self.assertEqual(status,200,scan)
        ident=scan['result']['followups'][0]['memory_draft_id']
        status,draft=self.req('/api/learning/draft',{'id':'verified-change'})
        self.assertEqual(status,200,draft)
        self.assertEqual(draft['id'],ident)
        self.assertEqual(draft['status'],'DRAFT')
        self.assertEqual(draft['source'],'engine')
        self.assertEqual(draft['baseline'],10.0)
        self.assertEqual(draft['observed'],8.0)
        self.assertEqual(draft['evidence'],[{'kind':'learning_change','id':'verified-change'}])
        self.assertEqual(self.req('/api/learning/draft',{'id':'verified-change'},client='borja')[0],400)
        self.assertEqual(self.req('/api/learning/draft',{'id':'verified-change'},authorized=False)[0],400)
        # Repeated scan and draft creation cannot create another engine memory.
        self.assertEqual(self.req('/api/learning/draft',{'id':'verified-change'})[1]['id'],ident)
        self.assertEqual(len([x for x in self.req('/api/memory?client=daniela')[1]['items'] if x['source']=='engine']),1)

    def test_uncertain_review_does_not_change_execution_state_or_verify(self):
        self.journal('uncertain',state='APPLIED')
        self.assertEqual(l.scheduled_block(app.db,self.c,CID)['id'],'uncertain')
        self.assertIsNone(l.scheduled_block(app.db,self.c,'42'))
        body={'id':'uncertain','confirm':'REVISADO uncertain','reviewed':True,'note':'He inspeccionado configuración y queda pendiente determinar si se ejecutó.'}
        self.assertEqual(self.req('/api/learning/review',body,client='borja')[0],400)
        self.assertEqual(self.req('/api/learning/review',{**body,'confirm':'REVISADO otro'})[0],400)
        self.assertEqual(self.req('/api/learning/review',body,authorized=False)[0],400)
        status,out=self.req('/api/learning/review',body)
        self.assertEqual(status,200,out)
        self.assertEqual(out['state'],'APPLIED')
        self.assertIsNone(out['evaluation'])
        self.assertEqual(out['operator_review']['state'],'APPLIED')
        self.assertIsNone(l.scheduled_block(app.db,self.c,CID))
        self.assertEqual(self.req('/api/learning/review',body)[0],400)
        self.assertEqual(self.req('/api/learning/draft',{'id':'uncertain'})[0],400)

    def test_pending_verified_campaign_blocks_scheduled_but_not_other_campaign(self):
        import os
        self.journal('pending-change',when=datetime(2026,12,15,tzinfo=timezone.utc))
        proposal=app.save_work(self.c,'optimization',{'title':'Delegated change','actions':[{'type':'change_bidding','target':'customers/1111111111/campaigns/'+CID}]})
        with patch.dict(os.environ,{'ALLOW_ADS_WRITE':'true'}),patch.object(app,'apply_delegated') as apply:
            out=app.auto_apply(self.c,[proposal['id']],scheduled=True)
        self.assertEqual(out[0]['status'],'DRAFT')
        self.assertIn('pending-change',out[0]['message'])
        apply.assert_not_called()
        self.assertIsNone(l.scheduled_block(app.db,self.c,'42'))
        self.assertEqual(self.req('/api/learning/review',{'id':'pending-change','confirm':'REVISADO pending-change','reviewed':True,'note':'No debe saltar evaluación.'})[0],400)

    def test_cli_read_only_and_paged_effect(self):
        import io,sys
        from altamira.ops import review
        self.journal()
        with patch.object(e,'query',side_effect=[[row()],[row()],[row()],[row()]]),patch.object(sys,'argv',['review.py','--client','daniela','--learning','--days','14']),patch.object(sys,'stdout',io.StringIO()) as stdout:
            self.assertEqual(review.main(),0)
        self.assertEqual(json.loads(stdout.getvalue())['learning']['status'],'COMPLETE')
        result=self.req('/api/context/query',{'tool':'get_learning_evidence','arguments':{'kind':'changes','evidence_id':'verified-change','dataset':'comparisons','limit':1}})[1]
        self.assertEqual(result['evaluation']['status'],'OBSERVED')
        self.assertEqual(result['rows']['items'][0]['campaign_id'],CID)
        self.assertEqual(result['rows']['total'],1)
        self.fixture.network.assert_not_called()

    def test_bidding_long_lag_uses_longer_equal_windows(self):
        from zoneinfo import ZoneInfo
        self.journal(action='change_bidding')
        with closing(app.db()) as d,d:r=d.execute("SELECT * FROM learning_changes WHERE id='verified-change'").fetchone()
        before,after,settle=l._periods(r,ZoneInfo('Europe/Madrid'),10)
        self.assertEqual(settle,20)
        self.assertEqual((l.date.fromisoformat(before[1])-l.date.fromisoformat(before[0])).days,19)
        self.assertEqual((l.date.fromisoformat(after[1])-l.date.fromisoformat(after[0])).days,19)

    def test_scheduler_partial_prevents_delegation(self):
        from unittest.mock import Mock
        import os
        with patch.dict(os.environ,{'AI_PROVIDER':'openrouter','AI_MODEL':'','AI_BASE_URL':'','OPENROUTER_MODEL':'fixture','OPENROUTER_API_KEY':'fixture'}):
            scheduler.configure(app.db,self.c,{'enabled':True,'mode':'ai','confirm':'AUTORIZO REVISION IA','apply_authorized':True,'delegated_confirm':'AUTORIZO DELEGACIONES PROGRAMADAS'})
            claim=scheduler.claim(app.db,self.c,manual=True)
            chat=Mock(return_value={'answer':'Solo diagnóstico'})
            scheduler.run_claim(app.db,claim,chat,lambda c,d:{'learning':{'status':'PARTIAL'}})
            self.assertFalse(chat.call_args.kwargs['apply_authorized'])
            self.assertFalse(chat.call_args.kwargs['authorization_check'](self.c))

    def test_scheduler_partial_cro_prevents_delegation(self):
        from unittest.mock import Mock
        import os
        with patch.dict(os.environ,{'AI_PROVIDER':'openrouter','AI_MODEL':'','AI_BASE_URL':'','OPENROUTER_MODEL':'fixture','OPENROUTER_API_KEY':'fixture'}):
            scheduler.configure(app.db,self.c,{'enabled':True,'mode':'ai','confirm':'AUTORIZO REVISION IA','apply_authorized':True,'delegated_confirm':'AUTORIZO DELEGACIONES PROGRAMADAS'})
            claim=scheduler.claim(app.db,self.c,manual=True)
            chat=Mock(return_value={'answer':'Solo diagnóstico'})
            scheduler.run_claim(app.db,claim,chat,lambda c,d:{'learning':{'status':'COMPLETE'},'cro_monitor':{'status':'PARTIAL'}})
            self.assertFalse(chat.call_args.kwargs['apply_authorized'])
            self.assertFalse(chat.call_args.kwargs['authorization_check'](self.c))

if __name__=='__main__':unittest.main()
