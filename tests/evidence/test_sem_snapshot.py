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
