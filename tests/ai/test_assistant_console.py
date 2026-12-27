import os,json,unittest
from unittest.mock import patch
from altamira.ai import assistant as ai
from altamira.core import engine as e
from altamira.ads import optimization as o
from altamira.seo import browser_audit as ba
C={'id':'demo','name':'Demo','sector':'Coaching','domain':'example.com','location':'Madrid','services':['Coaching'],'monthly_cap':100}
def choice(text=None,calls=None,reason='stop'):
    return {'model':'fake','choices':[{'finish_reason':reason,'message':{'content':text,'tool_calls':calls or []}}]}
def invoke(q):
    saved=[]
    r=ai.chat(C,[{'role':'user','content':q}],lambda *a:{'id':'p'},lambda c,p:(saved.append(p) or {'id':'c'}),lambda *a:{'id':'d'})
    return r,saved
class ConsoleTests(unittest.TestCase):
    def test_capability_is_local(self):
        with patch.object(e,'request') as remote,patch.object(o,'read') as read:
            r,s=invoke('Qué capacidades tienes ahora mismo podrías cambiar campañas o analizar configuraciones de anuncios')
            self.assertEqual(r['completion'],'local');self.assertIn('anuncios RSA',r['answer']);remote.assert_not_called();read.assert_not_called()
    def test_explicit_action_draft(self):
        cam={'id':'12','resourceName':'customers/1234567890/campaigns/12','name':'Search Test','status':'ENABLED','advertisingChannelType':'SEARCH'}
        with patch.dict(os.environ,{'DEMO_ADS_CUSTOMER_ID':'1234567890'}),patch.object(o,'read',return_value=[{'campaign':cam}]),patch.object(e,'request') as remote:
            r,s=invoke('Pausa campaña Search Test')
            self.assertEqual(s[0]['actions'][0]['type'],'pause_campaign');self.assertEqual(r['completion'],'local');remote.assert_not_called()
    def test_csv_spanish_and_unknown_fields(self):
        rows=e.parse_research(C,'Palabra clave;Volumen de búsqueda;CPC (EUR);Competencia PPC;Mi nota\ncoach madrid;100;0,35;media;revisar\n')
        self.assertEqual(rows[0]['keyword'],'coach madrid');self.assertEqual(rows[0]['volume'],'100');self.assertIn('Mi nota',rows[0]['extra'])
        unknown=e.parse_research(C,'Tema raro\nconsulta coaching\n')
        self.assertIn('consulta coaching',unknown[0]['extra']);self.assertEqual(unknown[0]['keyword'],'')
    def test_duplicate_tool_only_one_read(self):
        call=lambda ident:{'id':ident,'type':'function','function':{'name':'read_ads','arguments':json.dumps({'kind':'campaigns','days':30})}}
        with patch.dict(os.environ,{'OPENROUTER_API_KEY':'fake','OPENROUTER_MODEL':'fake','OPENROUTER_FALLBACK_MODEL':''}),patch.object(e,'request',side_effect=[choice(calls=[call('a'),call('b')]),choice('Resultado')]),patch.object(e,'report',return_value=[]) as report:
            r,_=invoke('Consulta rendimiento');report.assert_called_once();self.assertEqual(r['answer'],'Resultado\n\n**Fuentes consultadas en este turno:** Google Ads.')
    def test_ad_preflight_survives_empty_reply(self):
        rows=[{'campaign':{'name':'Search','status':'PAUSED'},'adGroupAd':{'resourceName':'ads/1','status':'PAUSED','adStrength':'POOR','ad':{'responsiveSearchAd':{'headlines':[{'text':'Ejemplo'}]}}}}]
        with patch.dict(os.environ,{'OPENROUTER_API_KEY':'fake','OPENROUTER_MODEL':'fake','OPENROUTER_FALLBACK_MODEL':''}),patch.object(e,'request',side_effect=[choice(),choice()]),patch.object(o,'read',return_value=rows) as read:
            r,_=invoke('Analiza mis anuncios RSA')
            self.assertEqual(read.call_count,4);self.assertEqual(r['completion'],'fallback');self.assertIn('POOR',r['answer'])
    def test_browser_blocks_false_opt_in_and_foreign_host(self):
        with patch.dict(os.environ,{'ALLOW_BROWSER':'false'}):
            with self.assertRaises(e.Problem):ba.audit(C,'https://example.com/')
        with self.assertRaises(e.Problem):ba.public_fetch('https://localhost/',{'example.com'})
        with patch.object(ba.socket,'getaddrinfo',return_value=[(None,None,None,None,('127.0.0.1',443))]):
            with self.assertRaises(e.Problem):ba.public_fetch('https://example.com/',{'example.com'})
if __name__=='__main__':unittest.main()
