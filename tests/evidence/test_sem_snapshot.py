import json
from unittest.mock import patch
from tests.ads import test_research_ads as fixture
from altamira.evidence import sem_snapshot as sem
from altamira.web import app
from altamira.core import engine as e
import unittest


class Snapshot(unittest.TestCase):
    def setUp(self):
        self.fx = fixture.StudyTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)
        db = patch.object(app,'DB',self.fx.root/'test.sqlite')
        db.start();self.addCleanup(db.stop)

    def capture(self):
        with patch.object(sem.cro,'config',return_value={'pages':[]}), patch.object(sem.o,'profile',return_value={'min_clicks':30,'gsc_site':'example.com'}), patch.object(sem.flow,'search_console',return_value={
            'data':{'study_terms':[{'study_term':'coaching de vida','url':'https://example.com/vida','clicks':2,'impressions':20}], 'pages':[]},'coverage':{'exhaustive':False}}):
            return sem.capture(app.db,fixture.C,30)['snapshot']

    def test_replay_and_scope(self):
        result = self.capture()
        replay = sem.load(app.db,fixture.C,result['id'])
        self.assertEqual(json.loads(json.dumps(result)),replay)
        self.assertEqual(sem.evaluate(replay['input']),replay['findings'])
        share=sem.portable(result,['coaching de vida'])
        x=share['observations'][0]
        self.assertEqual(sem.decide(x['operands'],share['minimum'],share['complete']),(x['rule'],x['reason']))
        self.assertNotIn('coaching',json.dumps(share))
        self.assertIn('DEMANDA', [x['rule'] for x in result['findings']])
        self.assertNotIn('BUSQUEDA-PRIVADA',json.dumps(result))
        with self.assertRaises(e.Problem):sem.load(app.db,{**fixture.C,'id':'other'},result['id'])

    def test_ga4_never_multiplies_or_becomes_conversions(self):
        url='https://example.com/vida'
        settings={'pages':[{'url':url,'service':'Coaching'}],'ga4_domain_confirmed':True,'lead_event':None}
        with patch.object(sem.cro,'config',return_value=settings), patch.object(sem.cro,'_ga4',return_value=({url:{'Paid Search':{'all_key_events':8}}},{'thresholded':True})):
            data=sem.capture(app.db,fixture.C,30)['snapshot']
        self.assertEqual(data['input']['ga4']['status'],'PARTIAL')
        self.assertNotIn('all_key_events',json.dumps(data['findings']))
        self.assertEqual(json.dumps(data).count('all_key_events'),1)
        self.assertIn('probable',[x['match'] for x in data['findings']])

    def test_identical_history_active_and_paused(self):
        self.fx.rows['keyword_performance']=[fixture.measured(i,80,40,0) for i in (1,4)]
        snapshot=self.capture()
        for term,state,rule in [('coaching madrid','ACTIVE','SIN_CONVERSIONES'),('coach ejecutivo','PAUSED','HISTORICO')]:
            x=next(f for f in snapshot['findings'] if f['key']==term)
            self.assertEqual((x['state'],x['rule'],x['clicks'],x['conversions']),(state,rule,80,0))
            packet=sem.portable(snapshot,[term])
            operands=packet['observations'][0]['operands']
            self.assertEqual(operands['placement_states'],[state])
            self.assertEqual(sem.decide(operands,packet['minimum'],packet['complete']),(rule,x['reason']))
        from altamira.ai import turn_receipt, turn_store
        ident=turn_store.start(app.db,fixture.C,1)
        proof={'keywords':[{'text':term,'snapshot':snapshot['id']} for term in ('coaching madrid','coach ejecutivo')]}
        turn_receipt.record_sem(app.db,fixture.C,ident,proof)
        shared=turn_receipt.export(turn_store.get(app.db,fixture.C,ident))
        observations=shared['tools'][0]['result']['observations']
        self.assertEqual({x['rule']:x['operands']['placement_states'] for x in observations},
                         {'SIN_CONVERSIONES':['ACTIVE'],'HISTORICO':['PAUSED']})
        result=fixture.ra.compare(fixture.C,30)
        self.assertEqual(self.fx.names(result,'spend_without_conversions'),['coaching madrid'])
        self.assertEqual(result['paused'][0]['clicks'],80)
        legacy=sem.evaluate({**snapshot['input'],'version':'sem-1'})
        self.assertEqual(next(x for x in legacy if x['key']=='coach ejecutivo')['rule'],'SIN_CONVERSIONES')

    def test_mixed_placements_do_not_inflate_live_sample(self):
        self.fx.rows['keyword_config'].append(fixture.keyword(6,'coaching madrid','EXACT','PAUSED'))
        self.fx.rows['keyword_performance']=[fixture.measured(1,2,1,0),fixture.measured(6,80,40,0)]
        x=next(x for x in self.capture()['findings'] if x['key']=='coaching madrid')
        self.assertEqual((x['state'],x['rule']),('MIXED','ABSTENER'))
        self.assertEqual(x['operands']['placement_states'],['ACTIVE','PAUSED'])
        self.assertNotIn('coaching madrid',self.fx.names(fixture.ra.compare(fixture.C,30),'spend_without_conversions'))

    def test_missing_partial_zero(self):
        def rule():return next(x for x in self.capture()['findings'] if x['keyword']=='coaching madrid')['rule']
        self.fx.rows['keyword_performance']=[fixture.measured(1,80,40,0)]
        self.assertEqual(rule(),'SIN_CONVERSIONES')
        self.fx.rows['keyword_performance'][0]['metrics'].pop('conversions')
        self.assertEqual(rule(),'ABSTENER')
        self.fx.rows['keyword_performance']=[]
        self.assertEqual(rule(),'ABSTENER')
        self.fx.rows['keyword_performance']=[fixture.measured(1,80,40,0)]*500
        self.assertEqual(rule(),'ABSTENER')
