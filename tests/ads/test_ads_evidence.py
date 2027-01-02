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

class ReportContracts(unittest.TestCase):
    def test_exact_dates_match_gaql_and_invalid_dates_do_not_query(self):
        with patch.object(e,'query',return_value=[]) as q:
            out=e.read_ads(C,{'kind':'campaigns','start_date':'2024-02-28','end_date':'2024-03-01'})
            self.assertEqual(out['period'],['2024-02-28','2024-03-01'])
            self.assertIn("BETWEEN '2024-02-28' AND '2024-03-01'",q.call_args.args[1]);q.reset_mock()
            for args in ({'start_date':'2023-02-29','end_date':'2023-03-01'}, {'start_date':'2024-01-01'},
                         {'days':7,'start_date':'2024-01-01','end_date':'2024-01-02'},
                         {'start_date':'2024-01-01','end_date':'2024-05-01'},
                         {'start_date':'2024-01-05','end_date':'2024-01-01'},
                         {'kind':'inventory','start_date':'2024-01-01','end_date':'2024-01-02'}):
                with self.subTest(args=args),self.assertRaises(e.Problem):e.read_ads(C,{'kind':'campaigns',**args})
            q.assert_not_called()
            self.assertIsNone(e.read_ads(C,{'kind':'inventory'})['period'])
            self.assertNotIn('segments.date',q.call_args.args[1])
            start,end=e.read_ads(C,{'kind':'keywords','days':7})['period']
            self.assertIn(f"BETWEEN '{start}' AND '{end}'",q.call_args.args[1]);self.assertEqual((e.date.fromisoformat(end)-e.date.fromisoformat(start)).days,6)

    def test_config_ignores_days_but_scope_and_performance_do_not(self):
        args={'kind':'groups','campaign_id':CID,'days':7}
        key=lambda **kw:ae.detail_spec({**args,**kw},ai.DETAIL_KINDS)[0]
        self.assertEqual(key(),key(days=60));self.assertNotEqual(key(),key(campaign_id='42'))
        self.assertNotEqual(key(kind='daily'),key(kind='daily',days=60))
        r,_,read,_=chat('Consulta grupos en Google Ads.',[response(calls=[tool(args,'a'),tool({**args,'days':60},'b')]),response('Consultado.')],lambda *a,**kw:[])
        read.assert_called_once();self.assertIsNone(ae.detail_page([],key(),0,1)['days'])

    def test_policy_and_recommendations_catalog(self):
        from altamira.ads import ads_optimization_review as review
        self.assertEqual(o.QUERY['recommendations'],review.RECOMMENDATIONS)
        self.assertIn('recommendation.dismissed = FALSE',review.RECOMMENDATIONS)
        for kind,field in [('campaign_config','campaign.primary_status_reasons'),('groups','ad_group.primary_status_reasons'),
                           ('keyword_config','ad_group_criterion.disapproval_reasons'),('ad_policy','ad_group_ad.policy_summary.approval_status'),
                           ('asset_policy','asset.policy_summary.approval_status'),('customer_asset_policy','customer_asset.primary_status_reasons'),
                           ('campaign_asset_policy','campaign_asset.primary_status_reasons'),('group_asset_policy','ad_group_asset.primary_status_reasons')]:
            self.assertIn(kind,ai.DETAIL_KINDS);self.assertIn(field,o.QUERY[kind]);self.assertNotIn('field_type IN',o.QUERY[kind]);self.assertNotIn('RESPONSIVE_SEARCH_AD',o.QUERY[kind])
        with patch.object(e,'query',return_value=[]) as q:
            o.read(C,'group_asset_policy',campaign_id='42');self.assertIn('campaign.id = 42',q.call_args.args[1]);q.reset_mock()
            for kind in ('recommendations','asset_policy','customer_asset_policy'):
                with self.assertRaises(e.Problem):o.read(C,kind,campaign_id='42')
            q.assert_not_called()

if __name__=='__main__':unittest.main()
