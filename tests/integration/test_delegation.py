"""Delegated execution must really run when authorized. Synthetic only."""
import contextlib
import io
import os
import sys
import unittest
from unittest.mock import patch
from altamira.web import app
from altamira.ai import assistant as ai
from altamira.core import engine as e
from altamira.evidence import evidence_policy as ep
from altamira.evidence.context_service import ContextService
from altamira.evidence import integrated_audit as integrated
from altamira.ads import optimization as o
from altamira.ops import scheduler
from altamira.ai import tool_router as router
from altamira.ai import turn_store as turns
from tests.evidence import test_context_integration as integration

CAM='customers/1111111111/campaigns/12'


def bidding_plan(**kw):
    return {'title':'Puja','objective':'Test','evaluation':'Test',
            'actions':[{'type':'change_bidding','target':CAM,'reason':'Prueba',**kw}]}


class DelegationTests(unittest.TestCase):
    def setUp(self):
        self.fixture=integration.ContextHTTP()
        self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)
        self.client=self.fixture.clients[0]

    def turn(self,tool,answer):
        """Persist one finished assistant turn that used the given tool."""
        user=app.add_chat(self.client,'user','Consulta previa')
        ident=turns.start(app.db,self.client,user)
        turns.event(app.db,self.client,ident,tool,'ok',{})
        turns.finish(app.db,self.client,ident,'MODEL',[],app.add_chat(self.client,'assistant',answer))

    def review(self,*args):
        from altamira.ops import review
        done={'id':'x','status':'COMPLETE','result':{'opportunities':[],'followups':[]}}
        # A local .env must not turn this CLI test into a real OAuth call.
        with patch.object(sys,'argv',['review.py','--client','daniela','--ai',*args]),\
             patch.object(app.learning,'scan',return_value=done),\
             patch.object(app.cro,'scan',return_value={'status':'COMPLETE'}),\
             patch.object(app.cro,'compact',return_value={'status':'COMPLETE'}),\
             patch.object(o,'diagnosis',return_value=self.fixture.diag),\
             patch.object(e,'_token',None),\
             patch.dict(os.environ,{'GOOGLE_CLIENT_ID':'','GOOGLE_CLIENT_SECRET':'','GOOGLE_REFRESH_TOKEN':''}),\
             patch.object(ai.sections,'collect',return_value=([],[])),\
             patch.object(ContextService,'_research',return_value=([],None)),\
             patch.object(e,'request',return_value=integration.response()) as model,\
             patch.object(app,'auto_apply',return_value=[]) as apply,\
             contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(review.main(),0)
        return apply,str(model.call_args.args[1]['messages'])

    def test_cli_apply_authorized_reaches_execution(self):
        apply,_=self.review('--apply-authorized')
        apply.assert_called_once()
        self.assertTrue(apply.call_args.kwargs['scheduled'])

    def test_cli_without_flag_never_executes_and_accepts_cro(self):
        apply,sent=self.review('--cro')
        apply.assert_not_called()
        self.assertIn('Contrasta el análisis integrado',sent)

    def test_external_answers_are_withheld_not_blocking(self):
        self.turn('check_landing','TEXTO-EXTERNO de una web')
        self.turn('read_ads','Resumen estructurado')
        apply,sent=self.review('--apply-authorized')
        apply.assert_called_once()
        self.assertNotIn('TEXTO-EXTERNO',sent)
        self.assertIn('Resumen estructurado',sent)

    def test_isolation_keeps_operator_messages(self):
        self.turn('check_landing','TEXTO-EXTERNO')
        history=app.get_chat(self.client)
        self.assertEqual(ep.history_sources(app.db,self.client,history),['check_landing'])
        safe=ep.isolate_history(app.db,self.client,history)
        self.assertEqual(ep.history_sources(app.db,self.client,safe),[])
        self.assertEqual([m['role'] for m in safe],['user','assistant'])
        self.assertEqual(safe[0]['content'],'Consulta previa')
        self.assertEqual(safe[1]['content'],ep.OMITTED)

    def test_hint_is_not_a_read_only_request(self):
        self.assertFalse(integrated.read_only(scheduler.DELEGATED_HINT))


class RequestTests(unittest.TestCase):
    def test_everyday_requests_offer_the_change_tools(self):
        for text in ('Sube el presupuesto de la campaña a 6 euros','Baja la puja','Añade la negativa empleo',
                     'Excluye la palabra clave gratis','Reduce el presupuesto','Desactiva el anuncio 3',
                     'Reactiva la campaña de coaching'):
            with self.subTest(text=text):self.assertIn('campaigns',router.route(text)[0])
        self.assertEqual(router.route('Consulta las campañas')[0],{'ads'})

    def test_inexact_campaign_name_goes_to_the_model(self):
        rows=[{'campaign':{'id':'12','name':'Coaching Madrid','resourceName':CAM,'status':'PAUSED','advertisingChannelType':'SEARCH'}}]
        c={'id':'daniela','name':'F','sector':'Coaching','domain':'example.com','location':'Madrid','services':[]}
        env={'OPENROUTER_API_KEY':'fixture','OPENROUTER_MODEL':'fixture','AI_PROVIDER':'openrouter','DANIELA_ADS_CUSTOMER_ID':'1111111111'}
        for configured in (True,False):
            with self.subTest(configured=configured),patch.dict(os.environ,{**env,'OPENROUTER_API_KEY':'fixture' if configured else ''}),\
                 patch.object(o,'read',return_value=rows),patch.object(e,'request',return_value=integration.response('Del modelo')) as model:
                r=ai.chat(c,[{'role':'user','content':'Activa la campaña de coaching'}],None,None,None)
            self.assertEqual(model.called,configured)
            self.assertEqual('No encontré' in r['answer'],not configured)


class BiddingMaskTests(unittest.TestCase):
    """Google Ads rejects masks naming a message that has subfields."""
    def test_bidding_masks_name_subfields(self):
        c={'id':'daniela','domain':'example.com','monthly_cap':300,'target_cpa':20}
        row={'campaign':{'id':'12','resourceName':CAM,'name':'F','status':'ENABLED','advertisingChannelType':'SEARCH','biddingStrategyType':'MANUAL_CPC'},
             'campaignBudget':{'resourceName':'customers/1111111111/campaignBudgets/1','amountMicros':'1000000','explicitlyShared':False}}
        inv={'campaign_config':[row],'groups':[],'keyword_config':[],'negatives':[],'ads':[]}
        cases=[({'strategy':'MAXIMIZE_CONVERSIONS'},'maximize_conversions.target_cpa_micros'),
               ({'strategy':'TARGET_CPA','target_cpa':'15'},'target_cpa.target_cpa_micros')]
        for action,mask in cases:
            with self.subTest(mask=mask),patch.dict(os.environ,{'DANIELA_ADS_CUSTOMER_ID':'1111111111'}),patch.object(o.mg,'ready',return_value=True):
                built=o.build(c,bidding_plan(**action),inv)
                self.assertEqual(built['operations'][0]['campaignOperation']['updateMask'],mask)


if __name__=='__main__':unittest.main()
