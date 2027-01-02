"""Focused schema selection, bounded context and telemetry. Synthetic only."""
import json,unittest
from unittest.mock import patch
from altamira.ai import assistant as ai, tool_router as router, ai_usage as usage
from altamira.core import engine as e
from altamira.ads import optimization as o
from altamira.web import app
from altamira.ai import turn_store
from tests.ai.test_model_protocol import chat,user,response,tool,C,CAM
from tests.evidence import test_context_integration as integration

def offered(req,index=0):
    return {t['function']['name'] for t in req.call_args_list[index].args[1].get('tools',[])}

class ToolRouterTests(unittest.TestCase):
    def test_all_tools_classified(self):
        names=[t['function']['name'] for t in ai.TOOLS+ai.CONTEXT_TOOLS]
        self.assertEqual(len(names),len(set(names)))
        self.assertEqual(set(names),router.names(router.GROUPS))

    def test_purpose_and_composite(self):
        cases=[
            ('Consulta la configuración de los anuncios',{'ads'}),
            ('Prepara una propuesta para pausar campaña',{'ads','campaigns'}),
            ('Estudia mis servicios y archivos adjuntos. Diseña una campaña Search pausada con anuncios y landing.',{'ads','campaigns','landing','memory','research'}),
            ('Configura la medición GA4',{'measurement'}),
            ('Consulta Search Console y SEO',{'seo'}),
            ('Optimiza la landing y revisa el CTA',{'landing'}),
            ('Analiza el CSV de investigación',{'research'}),
            ('Recuerda esta decisión',{'memory'}),
            ('Prepara un experimento',{'learning'}),
            ('Consulta solicitudes confirmadas',{'business'}),
            ('Revisa SEO, conversiones y campañas',{'seo','measurement','ads'}),
        ]
        for message,wanted in cases:
            with self.subTest(message=message):self.assertEqual(router.route(message),(wanted,'focused'))
        for message in ('Haz una auditoría integral','Continúa','¿Qué opinas?'):
            self.assertEqual(router.route(message)[0],set(router.GROUPS))

    def test_campaign_rsa_schema_matches_validator(self):
        schema=next(t['function']['parameters'] for t in e.TOOLS if t['function']['name']=='prepare_campaign')
        group=schema['properties']['plan']['properties']['groups']['items']['properties']
        for field,low,high,length in (('headlines',3,15,30),('descriptions',2,4,90)):
            with self.subTest(field=field):
                self.assertEqual((group[field]['minItems'],group[field]['maxItems'],group[field]['items']['maxLength']),(low,high,length))

    def test_expansion_only_next_round_and_no_cache_poisoning(self):
        args={'kind':'keywords','campaign_id':CAM}
        with patch.object(o,'read',return_value=[{'campaign':{'id':CAM}}]) as read:
            r,req,save,record=chat(user('Consulta SEO'),[
                response(calls=[tool('expand_tools',{'groups':['ads']},'expand'),tool('read_detail',args,'early')]),
                response(calls=[tool('read_detail',args,'correct')]),response('Configuración consultada.')])
        read.assert_called_once_with(C,'keyword_config',30,campaign_id=CAM)
        self.assertIn('expand_tools',offered(req))
        self.assertNotIn('read_detail',offered(req))
        self.assertIn('read_detail',offered(req,1))
        self.assertEqual(r['routing']['initial_groups'],['seo'])
        self.assertEqual(r['routing']['final_groups'],['ads','seo'])
        save.assert_not_called()
        self.assertTrue(any(x.args[:2]==('read_detail','error') for x in record.call_args_list))

    def test_expansion_never_grants_hidden_or_unavailable_capability(self):
        catalogue=[t for t in ai.TOOLS if t['function']['name'] not in ('prepare_measurement','prepare_strategic_memory','prepare_experiment')]
        r=router.Router('SEO',catalogue)
        eligible=set(r.catalog)-{'prepare_campaign','propose_changes','validate_draft'}
        _,hidden=r.offer(eligible)
        for args in ({'groups':['campaigns']},{'groups':['seo']},{'groups':['ads','ads']},{'groups':['ads'],'extra':True}):
            with self.assertRaises(e.Problem):r.expand(args,hidden,eligible)
        r.expand({'groups':['measurement']},hidden,eligible)
        with self.assertRaises(e.Problem):r.expand({'groups':['measurement']},hidden,eligible)
        schemas,_=r.offer(eligible)
        self.assertNotIn('prepare_measurement',{x['function']['name'] for x in schemas})
        self.assertNotIn('prepare_campaign',{x['function']['name'] for x in schemas})

    def test_alias_and_defaults_do_not_repeat_read_or_rows(self):
        with patch.object(o,'read',return_value=[{'campaign':{'id':CAM},'fixture':'UNIQUE_ROW'}]) as read:
            result,req,save,record=chat(user(),[
                response(calls=[tool('read_detail',{'kind':'keywords','campaign_id':CAM},'a')]),
                response(calls=[tool('read_detail',{'kind':'keyword_config','campaign_id':CAM,'days':30,'offset':0,'limit':25},'b')]),
                response('Consultado.')])
        read.assert_called_once()
        last=req.call_args.args[1]['messages']
        rows=[m['content'] for m in last if m['role']=='tool']
        self.assertEqual(sum('UNIQUE_ROW' in x for x in rows),1)
        self.assertIn('Consulta idéntica',rows[-1])
        self.assertTrue(any(x.args[:2]==('read_detail','cached') for x in record.call_args_list))
        save.assert_not_called()

    def test_distinct_periods_not_deduped_or_lost(self):
        with patch.object(e,'report',side_effect=[[{'fixture':'period-seven'}],[{'fixture':'period-thirty'}]]) as read:
            r,req,_,_=chat(user('Consulta Google Ads'),[
                response(calls=[tool('read_ads',{'kind':'campaigns','days':7},'a'),tool('read_ads',{'kind':'campaigns','days':30},'b')]),
                response(),response('Resultado final.')])
        self.assertEqual(read.call_count,2)
        synthesis=json.dumps(req.call_args.args[1]['messages'])
        self.assertIn('period-seven',synthesis);self.assertIn('period-thirty',synthesis)

    def test_read_ads_ranges_are_keyed_explicitly(self):
        with patch.object(e,'report',side_effect=[[{'fixture':'range-a'}],[{'fixture':'range-b'}],[{'fixture':'days-seven'}]]) as read:
            r,req,_,_=chat(user('Consulta Google Ads'),[
                response(calls=[tool('read_ads',{'kind':'campaigns','start_date':'2026-11-01','end_date':'2026-11-07'},'a'),
                                tool('read_ads',{'kind':'campaigns','start_date':'2026-10-01','end_date':'2026-10-07'},'b'),
                                tool('read_ads',{'kind':'campaigns','days':7},'c')]),
                response(),response('Resultado final.')])
        self.assertEqual(read.call_count,3)
        synthesis=json.dumps(req.call_args.args[1]['messages'])
        for fixture in ('range-a','range-b','days-seven'):
            self.assertIn(fixture,synthesis)

    def test_actual_payload_smaller_and_full_mode_available(self):
        msg=user('Consulta palabras clave de mis anuncios')
        fixture=response('Consulta conceptual.')
        fixture['usage']={'prompt_tokens':2000,'completion_tokens':20,'total_tokens':2020,'prompt_tokens_details':{'cached_tokens':100},'cost':0.02}
        a,ar,_,_=chat(msg,[fixture],AI_TOOL_ROUTING='focused')
        b,br,_,_=chat(msg,[fixture],AI_TOOL_ROUTING='full')
        am=a['model_info'][0];bm=b['model_info'][0]
        self.assertLess(am['tools_offered'],bm['tools_offered'])
        self.assertLess(am['tool_schema_bytes'],bm['tool_schema_bytes'])
        self.assertLess(am['request_bytes'],bm['request_bytes'])
        self.assertEqual(am['request_bytes'],usage.size(ar.call_args.args[1]))
        self.assertEqual(bm['request_bytes'],usage.size(br.call_args.args[1]))
        self.assertEqual(am['prompt_tokens'],2000)
        self.assertEqual(usage.summary([am])['cached_prompt_tokens'],100)
        self.assertEqual(b['routing']['mode'],'full')

    def test_history_cut_preserves_latest_and_memory(self):
        messages=[{'role':'user','content':'a'*17000},{'role':'assistant','content':'b'*17000},{'role':'user','content':'c'*17000},{'role':'assistant','content':'d'*17000},{'role':'user','content':'latest'}]
        window,omitted=router.history_window(messages)
        self.assertEqual(omitted,2)
        self.assertEqual(window,messages[2:]);self.assertEqual(len(messages),5)
        memory={'seo_monitor':{'id':'seo'},'strategic_memory':{'id':'decision'},'commercial_results':{'id':'business'},'references':[{'id':'seo'}]}
        out=router.pack_memory(memory,{'seo'})
        self.assertIn('commercial_results',out['context_sections_not_preloaded'])
        self.assertEqual(out['strategic_memory'],memory['strategic_memory'])
        self.assertEqual(out['references'],memory['references'])
        self.assertIn('commercial_results',memory)
        self.assertEqual(router.pack_memory(memory,router.GROUPS),memory)
    def test_usage_missing_or_invalid_not_zero(self):
        self.assertIsNone(usage.usage_metrics({})['prompt_tokens'])
        self.assertIsNone(usage.usage_metrics({'usage':{'prompt_tokens':True,'cost':float('nan')}})['cost'])
        self.assertEqual(usage.usage_metrics({'usage':{'prompt_tokens':0}})['prompt_tokens'],0)
        self.assertIsNone(usage.summary([{'prompt_tokens':3},{}])['prompt_tokens'])
        self.assertEqual(usage.summary([{'request_bytes':10},{'request_bytes':5}])['request_bytes'],15)

    def test_telemetry_persisted_without_prompt_or_reasoning(self):
        fx=integration.ContextHTTP();fx.setUp();self.addCleanup(fx.tearDown)
        fixture=response('Respuesta conceptual.')
        fixture['usage']={'prompt_tokens':800,'completion_tokens':20,'total_tokens':820}
        with patch.object(e,'request',return_value=fixture):
            result=app.run_chat(fx.clients[0],'Consulta SEO')
        runs=turn_store.get(app.db,fx.clients[0],result['turn_id'])['tools']
        telemetry=[r['evidence'] for r in runs if r['tool']=='provider_usage']
        self.assertEqual(len(telemetry),1)
        entry=telemetry[0]
        self.assertEqual(entry['usage']['input_count'],800)
        self.assertIn('seo',entry['routing']['initial_groups'])
        self.assertNotIn('Consulta SEO',json.dumps(entry))
        self.assertNotIn('fixture',json.dumps(entry))
