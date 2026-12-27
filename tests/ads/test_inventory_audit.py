"""Regression for the pilot's length failure after repetitive inventory reads."""
import os,unittest,json
from unittest.mock import patch,Mock
from altamira.ai import assistant as ai
from altamira.ads import inventory_audit as ia, optimization as o
from altamira.core import engine as e
from tests.ads.test_ads_evidence import C,ENV,CID,ROW
PROMPT='Audita exclusivamente Search Test Campaign. Revisa todas las palabras clave y anuncios. Distingue keywords positivas y negativas, identifica duplicidades y calcula presupuesto diario y mensual. No ejecutes cambios.'
OTHER='12345678902'
def criterion(i,word='test consulta',negative=False,gid='123'):
    return {'campaign':{'id':CID},'adGroup':{'id':gid},'adGroupCriterion':{'resourceName':'customers/1234567890/adGroupCriteria/'+gid+'~'+str(i),'status':'ENABLED','negative':negative,'keyword':{'text':word,'matchType':'EXACT'}}}
def advertisement(i):
    return {'campaign':{'id':CID},'adGroup':{'id':'123'},'adGroupAd':{'resourceName':'customers/1234567890/adGroupAds/123~'+str(i),'status':'ENABLED','adStrength':'AVERAGE','ad':{'id':str(i),'responsiveSearchAd':{'headlines':[{'text':'T'}]*15,'descriptions':[{'text':'D'}]*4}}}}
ROWS={'campaign_config':[dict(ROW,campaign=dict(ROW['campaign'],biddingStrategyType='MAXIMIZE_CONVERSIONS')),{'campaign':{'id':OTHER,'name':'Other Search Campaign'}}],
      'groups':[{'campaign':{'id':CID},'adGroup':{'id':'123','name':'Consulta','status':'PAUSED'}}],
      'ads':[advertisement(i) for i in range(4)],
      'ad_performance':[{'campaign':{'id':CID},'adGroupAd':{'resourceName':'customers/1234567890/adGroupAds/123~'+str(i)},'metrics':{'clicks':'0','impressions':'0','costMicros':'0','conversions':'0'}} for i in range(4)],
      'keyword_config':[criterion(i,'palabra '+str(i),negative=True) for i in range(60)]+[criterion(i,'test consulta' if i in (60,96) else 'consulta '+str(i)) for i in range(60,97)],
      'negatives':[{'campaign':{'id':CID},'campaignCriterion':{'keyword':{'text':'test consulta','matchType':'EXACT'}}}],
      'account':[{'customer':{'currencyCode':'EUR'}}]}
def invoke(prompt=PROMPT,finish='length',content=None,rows=ROWS):
    record=Mock();save_plan=Mock();save_changes=Mock();save_diagnosis=Mock()
    def read(c,k,days,**kwargs):
        v=rows[k]
        if isinstance(v,Exception):raise v
        return v
    with patch.dict(os.environ,ENV),patch.object(e,'request',return_value={'choices':[{'finish_reason':finish,'message':{'content':content}}]}) as request,patch.object(o,'read',side_effect=read) as report:
        result=ai.chat(C,[{'role':'user','content':prompt}],save_plan,save_changes,save_diagnosis,record_tool=record)
    save_plan.assert_not_called();save_changes.assert_not_called();save_diagnosis.assert_not_called()
    return result,report,request,record
class InventoryTests(unittest.TestCase):
    def test_exact_pilot_length_still_has_complete_local_audit(self):
        r,read,req,record=invoke()
        self.assertEqual(r['completion'],'local')
        self.assertEqual(read.call_count,7)
        self.assertEqual(req.call_count,1)
        self.assertNotIn('tools',req.call_args.args[1])
        self.assertIn('0.8 EUR',r['answer']);self.assertIn('24.32 EUR',r['answer'])
        self.assertIn('37 positivas y 60 negativas de grupo',r['answer'])
        self.assertIn('1 conjuntos repetidos',r['answer']);self.assertIn('2 filas positivas con coincidencia literal',r['answer'])
        self.assertIn('4 RSA identificados',r['answer']);self.assertEqual(r['answer'].count('titulares: 15'),4)
        self.assertIn('todos los grupos capturados están pausados',r['answer']);self.assertNotIn('titulares: 0',r['answer'])
        self.assertIn('No se obtuvo una interpretación adicional',r['answer'])
        self.assertNotIn('Other Search Campaign',r['answer'])
        self.assertTrue(all(call.kwargs.get('campaign_id')==CID for call in read.call_args_list[1:-1]))
        self.assertEqual(r['changes'],[])
        pages=[x.args[2] for x in record.call_args_list if x.args[0]=='read_detail:keyword_config']
        self.assertEqual(sum(p['total_rows_returned'] for p in pages),97)
        self.assertEqual(pages[-1]['next_offset'],None)
        wire=json.loads(req.call_args.args[1]['messages'][-1]['content'])
        self.assertEqual(wire['audit']['keywords']['positive'],37)

    def test_successful_ai_is_optional_and_no_tool_calls(self):
        r,_,_,_=invoke(finish='stop',content='Contrasta la intención comercial.')
        self.assertIn('Lectura complementaria',r['answer'])
        self.assertIn('Contrasta la intención comercial.',r['answer'])
        self.assertEqual(r['plans'],[])

    def test_missing_source_and_currency_not_zero_or_eur(self):
        rows=dict(ROWS,negatives=e.Problem('sin permisos'),account=e.Problem('sin acceso'))
        r,_,_,_=invoke(rows=rows)
        self.assertIn('moneda de cuenta no confirmada',r['answer'])
        self.assertIn('No consultado o no disponible: negatives',r['answer'])
        self.assertNotIn('0 negativas de campaña',r['answer'])
        self.assertTrue(any(x['status']=='error' for x in r['trace']))

    def test_ambiguous_campaign_reads_only_inventory(self):
        r,read,req,_=invoke(prompt=PROMPT.replace('Search Test Campaign','Search Test Campaign y Other Search Campaign'))
        self.assertIn('única campaña',r['answer']);self.assertEqual(read.call_count,1);req.assert_not_called()

    def test_cap_coverage_and_no_default_missing_fields(self):
        rows=dict(ROWS,keyword_config=[criterion(i,word='consulta '+str(i)) for i in range(1000)])
        data=ia.summarize(rows,{})
        self.assertTrue(data['coverage']['keyword_config']['limit_may_be_reached'])
        self.assertIn('límite alcanzado',ia.report(data,30))
        k=criterion(1);del k['adGroupCriterion']['negative']
        self.assertEqual(ia.summarize({'keyword_config':[k]}, {})['keywords']['positive'],1)
        self.assertNotIn('ad_performance',ia.summarize({'ads':[]},{}))

    def test_scope_read_only_intent(self):
        self.assertFalse(ia.requested('audita keywords y anuncios y aplica cambios'))
        self.assertFalse(ia.requested('audita exclusivamente keywords y anuncios y aplica cambios'))
if __name__=='__main__':unittest.main()
