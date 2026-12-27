import os, unittest
from unittest.mock import patch
from altamira.core import engine as e

CLIENT={'id':'borja','name':'Borja','domain':'example.com','monthly_cap':120,'geo_ids':['123'],'services':['Fisio'],'sector':'Fisioterapia','location':'Madrid'}
PLAN={'name':'Search Test','monthly_budget':100,'max_cpc':1,'landing':'https://example.com/citas','geo_ids':['123'],'negatives':['gratis'],'groups':[{'name':'Fisio','keywords':[{'text':'fisioterapia madrid','match':'PHRASE'}],'headlines':['Fisioterapia en Madrid','Consulta disponibilidad','Solicita información'],'descriptions':['Pide información sobre nuestros servicios.','Consulta disponibilidad y reserva una cita.']}]}

class EngineTests(unittest.TestCase):
    def test_budget_rounddown(self):
        p=e.validate_plan(CLIENT,PLAN)
        self.assertEqual(p['daily_budget'],'3.28')
    def test_budget_cap(self):
        with self.assertRaises(e.Problem):e.validate_plan(CLIENT,dict(PLAN,monthly_budget=121))
    def test_geo(self):
        with self.assertRaises(e.Problem):e.validate_plan(CLIENT,dict(PLAN,geo_ids=['999']))
    def test_domain(self):
        for url in ('https://evil.example/cita','https://example.com@evil.example/','https://example.com/cita?email=x','http://example.com/'):
            with self.assertRaises(e.Problem):e.validate_plan(CLIENT,dict(PLAN,landing=url))
    def test_invalid_budget(self):
        for val in ('NaN','Infinity',-1,0):
            with self.assertRaises(e.Problem):e.validate_plan(CLIENT,dict(PLAN,monthly_budget=val))
    def test_campaign_status_and_budget(self):
        with patch.dict(os.environ,{'BORJA_ADS_CUSTOMER_ID':'1234567890'}):
            ops=e.operations(CLIENT,PLAN)
            campaign=ops[1]['campaignOperation']['create']
            self.assertEqual(campaign['status'],'PAUSED')
            self.assertEqual(ops[0]['campaignBudgetOperation']['create']['amountMicros'],'3280000')
            self.assertFalse(campaign['networkSettings']['targetPartnerSearchNetwork'])
            self.assertEqual(ops[-1]['adGroupAdOperation']['create']['status'],'ENABLED')
    def test_validate_only(self):
        with patch.dict(os.environ,{'BORJA_ADS_CUSTOMER_ID':'1234567890'}),patch.object(e,'ads',return_value={}) as ads:
            e.validate_remote(CLIENT,PLAN)
            self.assertTrue(ads.call_args.args[2]['validateOnly'])
            self.assertFalse(ads.call_args.args[2]['partialFailure'])
    def test_policy_error_maps_submitted_keyword_and_policy(self):
        with patch.dict(os.environ,{'BORJA_ADS_CUSTOMER_ID':'1234567890'}):
            ops=e.operations(CLIENT,PLAN)
        index=next(i for i,op in enumerate(ops) if 'adGroupCriterionOperation' in op)
        err={'details':[{'errors':[{'errorCode':{'policyViolationError':'POLICY_ERROR'},
                                    'location':{'fieldPathElements':[{'fieldName':'mutate_operations','index':index}]},
                                    'details':{'policyViolationDetails':{'externalPolicyName':'Policy test','isExemptible':False,
                                                                         'key':{'violatingText':'DO NOT EXPOSE'}}}}]}]}
        payload={'mutateOperations':ops,'validateOnly':True}
        summary=e.keyword_policy_summary(err,payload)
        self.assertIn(f'[{index}] fisioterapia madrid (PHRASE)',summary)
        self.assertIn('Policy test',summary)
        self.assertIn('exención no indicada como posible',summary)
        self.assertNotIn('DO NOT EXPOSE',summary)
        self.assertEqual(e.keyword_policy_summary(err,dict(payload,validateOnly=False)),'')
        err['details'][0]['errors'][0]['location']['fieldPathElements'][0]['index']=len(ops)
        self.assertEqual(e.keyword_policy_summary(err,payload),'')

    def test_write_guard(self):
        with patch.dict(os.environ,{'ALLOW_ADS_WRITE':'false'}),patch.object(e,'ads') as ads:
            with self.assertRaises(e.Problem):e.apply_remote(CLIENT,PLAN)
            ads.assert_not_called()
    def test_no_ai_mutations(self):
        self.assertEqual({x['function']['name'] for x in e.TOOLS},{'read_ads','prepare_campaign','read_research'})
    def test_chat_tool_loop(self):
        call={'id':'call1','function':{'name':'prepare_campaign','arguments':__import__('json').dumps({'plan':PLAN})},'type':'function'}
        with patch.dict(os.environ,{'OPENROUTER_API_KEY':'fake','OPENROUTER_MODEL':'fake'}),patch.object(e,'request',side_effect=[{'choices':[{'message':{'tool_calls':[call]}}]},{'choices':[{'message':{'content':'Borrador listo'}}]}]):
            out=e.chat(CLIENT,[{'role':'user','content':'Prepara campaña'}],lambda c,p:{'id':'abc','plan':p})
            self.assertEqual(out['answer'],'Borrador listo');self.assertEqual(out['plans'][0]['id'],'abc')
if __name__=='__main__':unittest.main()
