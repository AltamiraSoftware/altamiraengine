"""Regression for monetary hallucinations and truthful, reusable Ads pages."""
import json,os,unittest
from unittest.mock import patch,Mock
from altamira.ai import assistant as ai
from altamira.core import engine as e
from altamira.ads import optimization as o, ads_evidence as ae
from altamira.evidence.context_service import sanitize

C={'id':'demo','name':'Demo','sector':'Coaching','domain':'example.com','location':'Madrid','services':['Coaching'],'monthly_cap':120}
ENV={'AI_PROVIDER':'openrouter','AI_TOOLS':'true','AI_MODEL':'','AI_FALLBACK_MODEL':'','OPENROUTER_API_KEY':'fake','OPENROUTER_MODEL':'fixture','OPENROUTER_FALLBACK_MODEL':'','DEMO_ADS_CUSTOMER_ID':'1234567890'}
CID='12345678901'
ROW={'campaign':{'id':CID,'name':'Search Test Campaign','resourceName':'customers/1234567890/campaigns/'+CID,'status':'ENABLED'},'campaignBudget':{'amountMicros':'800000'},'metrics':{'costMicros':'44852403'}}
def response(text='',calls=None):
    return {'choices':[{'finish_reason':'stop','message':{'content':text,'tool_calls':calls or []}}]}
def tool(args,ident='t'):
    return {'id':ident,'type':'function','function':{'name':'read_detail','arguments':json.dumps(args)}}
def chat(prompt,responses,read):
    record=Mock()
    with patch.dict(os.environ,ENV),patch.object(e,'request',side_effect=responses) as requests,patch.object(o,'read',side_effect=read) as report:
        result=ai.chat(C,[{'role':'user','content':prompt}],lambda *a:{'id':'p'},lambda *a:{'id':'w'},lambda *a:{'id':'d'},record_tool=record)
    return result,requests,report,record

class MonetaryEvidence(unittest.TestCase):
    def test_exact_micros_conversion_and_raw_preserved(self):
        projected=ae.model_view(ROW)
        self.assertEqual(projected['campaignBudget']['averageDailyBudgetAccountCurrency'],'0.8')
        self.assertEqual(projected['campaignBudget']['estimated30_4DayBudgetAccountCurrency'],'24.32')
        self.assertEqual(projected['metrics']['costAccountCurrency'],'44.852403')
        self.assertNotIn('amountMicros',projected['campaignBudget'])
        self.assertEqual(ROW['campaignBudget']['amountMicros'],'800000')
        self.assertIsNone(ae.units('oops'));self.assertEqual(ae.number(ae.units('0')),'0')

    def test_typed_large_micros_preserved_not_free_contact_text(self):
        raw={'metrics':{'costMicros':'123456789012'},'note':'Teléfono 123456789012'}
        cleaned=sanitize(raw)
        self.assertEqual(cleaned['metrics']['costMicros'],'123456789012')
        self.assertNotIn('123456789012',cleaned['note'])
        self.assertEqual(ae.model_view(cleaned)['metrics']['costAccountCurrency'],'123456.789012')

    def test_model_only_sees_normalized_money_and_answer_gets_authoritative_fact(self):
        r,req,_,record=chat('Consulta el presupuesto de la campaña.',[response(calls=[tool({'kind':'campaign_config','campaign_id':CID})]),response('Configuración recibida.')],lambda *a,**kw:[ROW])
        wire=req.call_args.args[1]['messages'][-1]['content'];decoded=json.loads(wire)
        self.assertNotIn('amountMicros',wire);self.assertEqual(decoded['rows'][0]['campaignBudget']['amountAccountCurrency'],'0.8')
        self.assertIn('0.8 al día',r['answer']);self.assertIn('prevalecen',r['answer'])
        # Auditable evidence retains raw Ads micros, not model prose.
        self.assertEqual(record.call_args.args[2]['rows'][0]['campaignBudget']['amountMicros'],'800000')

class PagingEvidence(unittest.TestCase):
    def test_exact_counts_even_when_large_record_reduces_page(self):
        rows=[{'campaign':{'id':CID},'adGroupCriterion':{'keyword':{'text':'x'*1500+str(i)}}} for i in range(97)]
        p=ae.detail_page(rows,('keyword_config',30,CID),0,25)
        self.assertEqual(p['rows_received'],97)
        self.assertEqual(p['total_rows_returned'],len(p['rows']))
        self.assertLess(len(p['rows']),25);self.assertEqual(p['next_offset'],len(p['rows']))
        p2=ae.detail_page(rows,('keyword_config',30,CID),p['next_offset'],25)
        self.assertNotEqual(p['rows'][0],p2['rows'][0])
        self.assertFalse(p['page_covers_capture'])
    def test_page_reuses_same_snapshot_and_synthesis_keeps_both_pages(self):
        rows=[{'campaign':{'id':CID},'criterion':{'id':str(i)}} for i in range(30)]
        r,req,read,_=chat('Consulta keywords.',[
            response(calls=[tool({'kind':'keyword_config','campaign_id':CID,'limit':10},'a')]),
            response(calls=[tool({'kind':'keyword_config','campaign_id':CID,'offset':10,'limit':10},'b')]),
            response(),response('Se han revisado dos páginas.')],lambda *a,**kw:rows)
        read.assert_called_once_with(C,'keyword_config',30,campaign_id=CID)
        bundled=json.loads(req.call_args.args[1]['messages'][-1]['content'])
        pages=list(bundled['evidence'].values())
        self.assertEqual({p['offset'] for p in pages},{0,10})
        self.assertTrue(all(p['total_rows_returned']==10 and p['rows_received']==30 for p in pages))
    def test_scope_named_campaign_preflight(self):
        other={'campaign':{'id':'12345678902','name':'Other Search Campaign'}}
        def read(c,k,d,**kw):
            if k=='campaign_config':return [ROW,other]
            return []
        r,req,report,_=chat('Analiza los anuncios de Search Test Campaign exclusivamente.',[response('Datos consultados.')],read)
        self.assertEqual(report.call_count,4)
        self.assertTrue(all(x.kwargs.get('campaign_id')==CID for x in report.call_args_list[1:]))
        self.assertNotIn('Other Search Campaign',req.call_args.args[1]['messages'][-1]['content'])
    def test_source_limit_is_not_complete_inventory(self):
        p=ae.detail_page([{}]*500,('ads',30,CID),499,25)
        self.assertTrue(p['source_limit_may_be_reached'])
        self.assertFalse(p['page_covers_capture']);self.assertIsNone(p['next_offset'])
    def test_oversized_row_gap_is_explicit_and_progresses(self):
        p=ae.detail_page([{'blob':'x'*20000},{}],('ads',30,CID),0,25)
        self.assertEqual(p['total_rows_returned'],0)
        self.assertEqual(p['skipped_oversized_rows'],1);self.assertEqual(p['next_offset'],1)

if __name__=='__main__':unittest.main()
