import os,unittest,json
from unittest.mock import patch
from altamira.ai import assistant as ai
from altamira.core import engine as e
CLIENT={'id':'demo','name':'Demo','sector':'Coaching','domain':'example.com','location':'Madrid','services':['Coaching'],'monthly_cap':100}
def choice(content=None,calls=None,reason='stop'):
    return {'choices':[{'finish_reason':reason,'message':{'content':content,'tool_calls':calls or []}}]}
def run(responses):
    with patch.dict(os.environ,{'OPENROUTER_API_KEY':'fake','OPENROUTER_MODEL':'fake'}),patch.object(e,'request',side_effect=responses) as req,patch.object(e,'research',side_effect=e.Problem('No hay estudio importado.')):
        result=ai.chat(CLIENT,[{'role':'user','content':'Analiza'}],lambda *a: {'id':'p'},lambda *a: {'id':'c'},lambda *a: {'id':'d'})
        return result,req.call_args_list
class Recovery(unittest.TestCase):
    def test_empty_after_tool_error_recovers(self):
        call={'id':'r','type':'function','function':{'name':'read_research','arguments':'{}'}}
        r,calls=run([choice(calls=[call]),choice(),choice('Análisis de Ads parcial.')])
        self.assertEqual(r['completion'],'model');self.assertIn('Análisis de Ads parcial',r['answer'])
        self.assertIn('No hay estudio importado',r['answer']);self.assertEqual(len(calls),3)
        self.assertNotIn('tools',calls[-1].args[1])
    def test_two_empty_responses_fallback(self):
        r,calls=run([choice(),choice()])
        self.assertEqual(r['completion'],'fallback');self.assertIn('No se ejecutarán cambios autónomos',r['answer'])
    def test_truncated_recovery(self):
        r,calls=run([choice('Corte',reason='length'),choice('Síntesis completa')])
        self.assertEqual(r['answer'],'Síntesis completa')
    def test_json_research(self):
        raw=json.dumps({'business':{'domain':'https://www.example.com','ads_customer_id':'sensitive'},'keywords':[{'keyword':'consulta coach','monthly_volume':12,'cpc_eur':None,'keyword_difficulty':20,'intent_validated':'Comercial','original_landing_proposal':'/consulta','decision':'candidate_review','original_priority':'P1','source':'Semrush','date':'2026-01-01'}],'strategy':{'mode':'proposal_only'}})
        row=e.parse_research(CLIENT,raw)[0]
        self.assertEqual(row['volume'],'12');self.assertEqual(row['cpc'],'');self.assertEqual(row['decision'],'candidate_review');self.assertNotIn('sensitive',str(row))
    def test_cross_client_json(self):
        with self.assertRaises(e.Problem):e.parse_research(CLIENT,'{"business":{"domain":"other.example"},"keywords":[{"keyword":"x"}]}')
    def test_csv_compatibility(self):
        row=e.parse_research(CLIENT,'keyword,volume,cpc,kd,intent,landing\nconsulta,10,0.00,2,commercial,/contacto\n')[0]
        self.assertEqual(row['keyword'],'consulta');self.assertEqual(row['cpc'],'')
if __name__=='__main__':unittest.main()
