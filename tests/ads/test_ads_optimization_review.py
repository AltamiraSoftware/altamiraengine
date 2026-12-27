"""Review joins scoped Google evidence without creating Ads proposals."""
import json
import os
import unittest
from datetime import datetime, timezone
from unittest.mock import Mock, patch

from altamira.ads import ads_optimization_review as review
from altamira.ai import assistant
from altamira.evidence.context_service import sanitize
from altamira.core import engine as e
from altamira.evidence import evidence_policy

CLIENT = {'id': 'daniela', 'name': 'Daniela', 'domain': 'example.com', 'sector': 'Psicología',
          'monthly_cap': 120, 'conversion_lag_days': 3, 'min_clicks': 30}
BASE = 'customers/3691052546'
CAMPAIGN = BASE + '/campaigns/23876520463'
CID = CAMPAIGN.rsplit('/',1)[1]
BUDGET = BASE + '/campaignBudgets/33718408083'
LEAD = BASE + '/conversionActions/7611330866'
AT = datetime(2026,12,26,10,0,tzinfo=timezone.utc)
PREVIOUS = '2026-12-01'
CURRENT = '2026-12-15'


def metric(day, **kwargs):
    return {'campaign': {'id': CID}, 'segments': {'date': day},
            'metrics': {'impressions': '700', 'clicks': '45', 'costMicros':'20000000', 'conversions': 12, **kwargs}}


def event(idx, when, **overrides):
    return {'changeEvent': {'resourceName': BASE + f'/changeEvents/1798275600000000~0~{idx}',
                            'campaign': CAMPAIGN, 'changeDateTime': when, 'changeResourceType': 'CAMPAIGN',
                            'resourceChangeOperation': 'UPDATE', 'clientType': 'GOOGLE_ADS_WEB_CLIENT',
                            'changedFields': 'name,biddingStrategy', **overrides}}


def rec(kind, ident, **overrides):
    return {'recommendation': {'resourceName': BASE + '/recommendations/' + ident, 'type': kind,
                               'campaign': CAMPAIGN, **overrides}}


class AdsOptimizationReviewTests(unittest.TestCase):
    def setUp(self):
        for p in (patch.dict(os.environ, {'DANIELA_ADS_CUSTOMER_ID': BASE.split('/')[-1]}),
                  patch.object(e, 'report', return_value=[{'customer': {'id':BASE.split('/')[-1], 'currencyCode':'EUR', 'timeZone':'Europe/Madrid'}}]),
                  patch.object(review.o, 'read', return_value=[{'campaign': {'id': CID, 'resourceName': CAMPAIGN, 'status': 'ENABLED', 'name':'Search', 'advertisingChannelType':'SEARCH'},
                                                                'campaignBudget': {'resourceName':BUDGET, 'amountMicros':'800000', 'explicitlyShared':False}}])):
            p.start()
            self.addCleanup(p.stop)
        self.recs = [rec('RESPONSIVE_SEARCH_AD', 'rs1'), rec('CAMPAIGN_BUDGET', 'bg1'),
                     rec('REMOVE_REDUNDANT_KEYWORD', 'rm1'), rec('TARGET_CPA_OPT_IN','bs1')]
        self.own_events = []
        self.budget_events = []
        self.perf = [metric(CURRENT), metric(PREVIOUS)]
        self.aggregate = {'current': [], 'previous': []}
        self.groups = [{'campaign': {'id': CID, 'primaryStatus': 'ELIGIBLE'},
                        'adGroup': {'id': '11', 'status': 'ENABLED', 'primaryStatusReasons': []}}]
        self.leads = [{**metric(day), 'segments':{'date':day, 'conversionAction':LEAD}, 'metrics':{'conversions':10}} for day in (CURRENT,PREVIOUS)]
        self.error_source = None

    def query(self, c, statement, limit):
        self.assertTrue(statement.startswith('SELECT '))
        self.assertNotIn('old_resource', statement)
        self.assertNotIn('new_resource', statement)
        self.assertNotIn('user_email', statement)
        if 'FROM ad_group WHERE' in statement:
            return self.groups
        if 'FROM campaign WHERE' in statement and 'segments.date,' not in statement:
            self.assertNotIn('segments.date',statement.split(' FROM ')[0])
            return self.aggregate['current' if "'2026-12-22'" in statement else 'previous']
        for marker, rows in (
            ('FROM recommendation', self.recs), ('change_event.campaign =', self.own_events),
            ('change_event.change_resource_type =', self.budget_events), ('segments.conversion_action IN', self.leads),
            ('FROM campaign WHERE', self.perf),
        ):
            if marker in statement:
                if marker == self.error_source:
                    raise e.Problem('Fuente sin permiso')
                return rows
        self.fail(statement)

    def capture(self, certified=False, **kwargs):
        with patch.object(e, 'query', side_effect=self.query), patch.object(review.o.mg, 'ready', return_value=certified),              patch.object(review.o.mg, 'check', return_value={'approved_actions':[LEAD]}) as gate:
            result = review.review(CLIENT, CID, at=AT, **kwargs)
            self.assertEqual(gate.call_count, int(certified))
            return result

    def test_scoped_recommendations_and_no_certification_do_not_propose_puja(self):
        self.recs += [rec('TARGET_CPA_OPT_IN','other',campaign=BASE+'/campaigns/12'),
                      rec('FORECASTING_CAMPAIGN_BUDGET','shared',campaign='',campaignBudget=BUDGET,
                          campaigns=[CAMPAIGN,BASE+'/campaigns/13'],
                          impact={'potentialMetrics':{'costMicros':'30400000','conversions':3}})]
        r = self.capture()
        self.assertEqual(r['sources']['measurement']['status'],'requires_review')
        self.assertEqual(r['recommendations']['matches_in_capture'],5)
        items = {x['type']:x for x in r['recommendations']['items']}
        self.assertEqual(items['TARGET_CPA_OPT_IN']['decision'],'ESPERAR')
        self.assertEqual(items['REMOVE_REDUNDANT_KEYWORD']['decision'],'DESCARTAR')
        self.assertEqual(items['FORECASTING_CAMPAIGN_BUDGET']['scope'],'multiple_campaigns')
        self.assertEqual(items['FORECASTING_CAMPAIGN_BUDGET']['google_forecast']['potentialMetrics']['cost_account_currency'],30.4)
        self.assertIsNone(r['approved_lead_conversions_ads'])
        self.assertEqual(r['budget']['avg_daily'],0.80)
        self.assertEqual(r['plan']['priority'],'REVISAR_EVIDENCIA')

    def test_matching_history_dedup_and_foreign_budget_not_attributed(self):
        same = event(1,'2026-12-25 09:00:00',changeResourceType='CAMPAIGN_BUDGET',changeResourceName=BUDGET,
                     userEmail='private@example.com', oldResource={'phone':'912345678'}, changedFields={'paths':['amount_micros']})
        self.own_events=[same]
        self.budget_events=[same,event(2,'2026-12-25 09:05:00',campaign='',changeResourceName=BASE+'/campaignBudgets/77')]
        r = self.capture(certified=True)
        self.assertEqual(r['history']['events_in_capture'],1)
        self.assertEqual(r['history']['events_since_comparison_end'],1)
        self.assertEqual(r['history']['recent'][0]['fields'],['amount_micros'])
        raw=json.dumps(sanitize(r))
        self.assertNotIn('private@example',raw)
        self.assertNotIn('912345678',raw)
        self.assertIn(same['changeEvent']['resourceName'],raw)
        self.assertIn('Espera al cierre',str(r['plan']['blockers']))

    def test_observed_leads_separate_and_only_readable_candidate(self):
        r=self.capture(certified=True)
        self.assertEqual(r['approved_lead_conversions_ads'],{'current':10.0,'previous':10.0})
        self.assertEqual(r['performance']['current']['conversions'],12)
        self.assertEqual(r['approved_lead_efficiency']['current']['cost_per_approved_lead'],2.0)
        self.assertEqual(r['plan']['candidate'],'RESPONSIVE_SEARCH_AD')
        self.assertEqual(r['plan']['priority'],'EVALUAR_UN_ENSAYO')
        self.assertIn('coste por lead Ads 2.00 EUR',review.render(r))

    def test_unavailable_vs_missing_performance_and_recommendation_caps(self):
        self.error_source='change_event.campaign ='
        self.perf=[metric(CURRENT)]
        self.recs=[rec('KEYWORD',str(i)) for i in range(review.LIMIT)]
        r=self.capture()
        self.assertIsNone(r['performance']['previous'])
        self.assertEqual(r['sources']['campaign_history']['status'],'unavailable')
        self.assertEqual(r['sources']['recommendations']['status'],'possibly_truncated')
        self.assertEqual(r['recommendations']['matches_in_capture'],review.LIMIT)
        self.assertLessEqual(len(r['recommendations']['items']),8)
        self.assertIn('Fuentes incompletas',review.render(r))

    def test_no_daily_rows_uses_aggregate_and_checks_disabled_groups(self):
        self.perf = []
        self.aggregate['current'] = [{'campaign': {'id': CID}}]
        self.groups = [
            {'campaign': {'id': CID, 'primaryStatus':'NOT_ELIGIBLE', 'primaryStatusReasons':['HAS_ADGROUPS_PAUSED']},
             'adGroup': {'id':'11', 'status':'PAUSED'}},
            {'campaign': {'id': CID, 'primaryStatus':'NOT_ELIGIBLE', 'primaryStatusReasons':['HAS_ADGROUPS_PAUSED']},
             'adGroup': {'id':'12', 'status':'PAUSED'}},
        ]
        r = self.capture()
        self.assertEqual(r['sources']['performance']['rows'],0)
        self.assertEqual(r['performance']['current']['impressions'],0)
        self.assertEqual(r['performance_origin'],{'current':'aggregate'})
        self.assertIsNone(r['performance']['previous'])
        self.assertIsNone(r['approved_lead_conversions_ads'])
        self.assertEqual(r['delivery']['groups_paused'],2)
        self.assertIn('no tiene grupos habilitados',r['plan']['next_step'])
        text = review.render(r)
        self.assertIn('0 impresiones',text)
        self.assertIn('no devolvió filas diarias ni agregadas',text)
        self.assertIn('acciones de lead todavía no se han certificado',text)
        self.assertNotIn('Muestra insuficiente',text)

    def test_no_delivery_inventory_does_not_infer_pause_or_zeroes(self):
        self.perf = []
        self.groups = [{'campaign': {'id': 'otra'}, 'adGroup': {'id':'11','status':'PAUSED'}}]
        self.aggregate['current'] = [{'campaign': {'id': 'otra'}, 'metrics': {}}]
        r = self.capture()
        self.assertEqual(r['sources']['delivery']['status'],'unavailable')
        self.assertEqual(r['sources']['aggregate_current']['status'],'unavailable')
        self.assertIsNone(r['delivery'])
        self.assertIsNone(r['performance']['current'])
        text = review.render(r)
        self.assertNotIn('0 impresiones',text)
        self.assertNotIn('no tiene grupos habilitados',text)
        self.assertIn('agregado no disponible',text)

    def test_long_baseline_and_protected_experiment_limit_plan(self):
        with patch('altamira.ads.experiments.blocked',return_value='draft-experiment'):
            r=self.capture(certified=True, days=14, db=Mock())
        self.assertIn('fuera del historial',str(r['plan']['blockers']))
        self.assertIn('experimento protegido',str(r['plan']['blockers']))
        self.assertIsNone(r['plan']['candidate'])

    def test_command_operates_without_provider_and_without_saving_changes(self):
        record = Mock()
        callbacks = [Mock(side_effect=AssertionError('No debe guardar propuestas')) for _ in range(3)]
        with patch.object(e,'query',side_effect=self.query), patch.object(assistant.providers,'configured',side_effect=AssertionError('Sin proveedor')),              patch.object(review,'review',return_value=self.capture()) as run:
            r=assistant.chat(CLIENT,[{'role':'user','content':'/revisar-ads '+CID+' 12'}],*callbacks,record_tool=record)
        run.assert_called_once_with(CLIENT,CID,12,db=None)
        self.assertEqual(r['completion'],'local')
        self.assertIs(r['read_only'],True)
        self.assertEqual(r['changes'],[])
        self.assertIn('Revisión de solo lectura',r['answer'])
        self.assertEqual(record.call_args.args[0],'review_ads_optimization')
        self.assertEqual(evidence_policy.review_sources(r['trace']),['review_ads_optimization'])
        for callback in callbacks:callback.assert_not_called()

    def test_natural_review_survives_provider_failure_with_same_local_evidence(self):
        record=Mock()
        callbacks=[Mock(side_effect=AssertionError('No debe guardar propuestas')) for _ in range(3)]
        prompt=f'Revisa la optimización en vivo de la campaña {CID} durante 12 días. Incluye rendimiento, historial y recomendaciones de Google. Solo lectura.'
        evidence=self.capture()
        env={'AI_PROVIDER':'openrouter','OPENROUTER_API_KEY':'fixture','AI_MODEL':'fixture-primary','AI_FALLBACK_MODEL':'fixture-backup'}
        malformed={'choices':[{'finish_reason':'length','message':{'content':'<｜DSML｜ invoke name="read_detail">'}}]}
        with patch.dict(os.environ,env),patch.object(review,'review',return_value=evidence) as read, \
             patch.object(e,'request',side_effect=[malformed,e.Problem('PRIVATE_PROVIDER_DETAIL')]) as wire:
            r=assistant.chat(CLIENT,[{'role':'user','content':'Un mensaje histórico'},{'role':'user','content':prompt}],*callbacks,record_tool=record)
        read.assert_called_once_with(CLIENT,CID,12,db=None)
        self.assertEqual(wire.call_count,2)
        for request in wire.call_args_list:
            payload=request.args[1]
            self.assertNotIn('tools',payload)
            self.assertNotIn('Un mensaje histórico',json.dumps(payload))
        self.assertEqual([x.args[1]['model'] for x in wire.call_args_list],['fixture-primary','fixture-backup'])
        self.assertIn('45 clics',r['answer'])
        self.assertIn('Conservas el diagnóstico calculado',r['answer'])
        self.assertNotIn('DSML',r['answer'])
        self.assertNotIn('PRIVATE_PROVIDER_DETAIL',str(r))
        self.assertIs(r['read_only'],True)
        self.assertEqual(r['changes'],[])
        self.assertEqual([row['status'] for row in r['trace']],['ok','error','error'])
        for callback in callbacks:callback.assert_not_called()

    def test_natural_review_fallback_model_can_add_text_without_tools(self):
        prompt=f'Audita la optimización de la campaña {CID}. Rendimiento, historial y recomendaciones. Solo lectura.'
        env={'AI_PROVIDER':'openrouter','OPENROUTER_API_KEY':'fixture','AI_MODEL':'fixture-primary','AI_FALLBACK_MODEL':'fixture-backup'}
        empty={'choices':[{'finish_reason':'stop','message':{'content':''}}]}
        success={'choices':[{'finish_reason':'stop','message':{'content':'Revisa primero el objetivo de lead.'}}]}
        with patch.dict(os.environ,env),patch.object(review,'review',return_value=self.capture()), \
             patch.object(e,'request',side_effect=[empty,success]):
            r=assistant.chat(CLIENT,[{'role':'user','content':prompt}],Mock(),Mock(),Mock())
        self.assertIn('45 clics',r['answer'])
        self.assertIn('Revisa primero el objetivo de lead.',r['answer'])
        self.assertEqual(r['trace'][-1],{'tool':'provider_synthesis','status':'ok'})
        self.assertEqual(r['completion'],'local')

    def test_natural_route_does_not_intercept_a_draft_request(self):
        prompt=f'Revisa la optimizacion de la campana {CID}. Rendimiento, historial y recomendaciones. Solo lectura.'
        self.assertEqual(assistant.campaign_review_request(prompt,prompt.lower()),(CID,12))
        draft=prompt+' Prepara un borrador.'
        self.assertIsNone(assistant.campaign_review_request(draft,draft.lower()))

    def test_reject_injected_campaign_id_before_account_query(self):
        with patch.object(e,'query') as query:
            with self.assertRaises(e.Problem):review.review(CLIENT,CID+' OR 1 = 1')
        query.assert_not_called()
