"""Research -> evidence -> plan -> draft -> validation, with synthetic sources."""
import json
import os
import unittest
from contextlib import closing
from unittest.mock import patch

from altamira.web import app
from altamira.ai import assistant as ai
from altamira.ai import turn_store
from altamira.evidence import client_documents as docs
from altamira.core import engine as e
from altamira.evidence import evidence_flow as flow
from tests.support import launch_fixture as F
from altamira.ads import optimization as o
from altamira.ops import scheduler
from altamira.evidence.context_service import ContextService

SAVE = 'Prepara y guarda un borrador para la campaña ' + F.SEARCH_NAME + ' con keywords del grupo Infantil'


class Case(unittest.TestCase):
    def setUp(self):
        self.f = self.launch()

    def launch(self, **options):
        f = F.Launch(**options)
        self.addCleanup(f.close)
        return f

    def tools(self, result, status='ok'):
        return [t['tool'] for t in result['stored']['tools'] if t['status'] == status]

    def stages(self, result):
        return next(t['evidence'] for t in result['stored']['tools'] if t['tool'] == 'evidence_stages')

    def collect(self, f, goal='launch', text=F.PROMPT, **options):
        return flow.collect(f.c, ContextService(app.db, f.c), goal, text, **options)


class NaturalRequest(Case):
    def test_launch_reads_every_source_and_cites_it(self):
        r = self.f.chat(F.PROMPT, F.reply('Plan de lanzamiento.'))
        used = self.tools(r)
        for tool in ('read_detail:groups', 'read_detail:keyword_config', 'read_detail:negatives', 'read_detail:shared_negatives', 'read_detail:goals', 'search_research', 'get_client_document'):
            self.assertIn(tool, used)
        context = self.f.context()
        self.assertIn('psicologo infantil prueba', context)
        self.assertIn(F.DOCUMENT_FACT, context)
        self.assertIn(self.f.diagnosis['id'], context)
        for finding in (F.SEARCH_NAME, '39 filas leídas', '500 filas analizadas', '«Conclusiones del estudio» (' + self.f.document['id'] + ')'):
            self.assertIn(finding, r['answer'])
        self.assertEqual(len(self.f.sent), 1)          # no optional tool call was needed

    def test_plan_request_leaves_no_draft_and_offers_no_draft_tool(self):
        r = self.f.chat(F.PROMPT, F.reply('He guardado el borrador con las keywords.'))
        offered = {t['function']['name'] for t in self.f.sent[0]['tools']}
        self.assertFalse(offered & ai.DRAFT_TOOLS)
        self.assertEqual(self.f.drafts(), [])
        self.assertIn('No hay ningún borrador guardado', r['answer'])

    def test_search_never_mixed_with_video_or_account_totals(self):
        r = self.f.chat(F.PROMPT, F.reply('Plan.'))
        evidence = self.f.context().split('Datos reales recopilados')[1]
        self.assertIn('"clicks": 9', evidence)
        # Only metric fields: the same digits can be an ID, a date or a volume.
        metric = r'"(?:impressions|clicks|cost\w*)": "?%s(?:\.0+)?"?[,}]'
        for search in ('120', '9', '11'):
            self.assertRegex(evidence, metric % search)
        for total in ('90000', '90120', '700', '709', '480', '480000000', '491', '491000000'):
            self.assertNotRegex(evidence, metric % total)
        self.assertIn('other_channels_excluded', evidence)
        performance = [q for q in self.f.ads.queries if 'segments.date BETWEEN' in q]
        self.assertTrue(performance and all('campaign.id = ' + F.SEARCH in q for q in performance))
        self.assertNotIn('700 clics', r['answer'])

    def test_extra_columns_stay_local(self):
        self.f.chat(F.PROMPT, F.reply('Plan.'))
        self.assertNotIn('NO-EXPONER', self.f.context())
        self.assertNotIn('nota interna', self.f.context())

    def test_trace_separates_discovered_consulted_and_delivered(self):
        r = self.f.chat(SAVE, F.reply(calls=[F.call('propose_changes', F.keyword_plan())]), F.reply('Listo.'))
        s = self.stages(r)
        self.assertEqual(s['discovered']['research_rows'], 500)
        self.assertEqual(s['discovered']['document_ids'], [self.f.document['id']])
        self.assertIn('search_research', s['consulted'])
        self.assertIn('plan:research', s['proposals'][r['changes'][0]])
        self.assertEqual(s['sources']['ads_negatives:campaigns/' + F.SEARCH]['coverage']['rows_analyzed'], 39)

    def test_shared_only_and_same_account_documents(self):
        docs.add(app.db, self.f.c, {'title': 'Privado', 'category': 'notes', 'shared': False, 'reviewed': True, 'content': 'SOLO-LOCAL'})
        docs.add(app.db, self.f.clients[1], {'title': 'Ajeno', 'category': 'strategy', 'shared': True, 'reviewed': True, 'content': 'OTRA-CUENTA'})
        self.f.chat(F.PROMPT, F.reply('Plan.'))
        self.assertNotIn('SOLO-LOCAL', self.f.context())
        self.assertNotIn('OTRA-CUENTA', self.f.context())


class Recovery(Case):
    read = staticmethod(lambda **m: F.reply(calls=[F.call('read_detail', {'kind': 'groups', 'campaign_id': F.SEARCH})], **m))
    save = staticmethod(lambda ident='c2', **m: F.reply(calls=[F.call('propose_changes', F.keyword_plan(), ident)], **m))

    def check_one_card(self, r):
        cards = self.f.drafts()
        self.assertEqual([(d['id'], d['status']) for d in cards], [(r['changes'][0], 'DRAFT')])
        self.assertIn(r['changes'][0], r['answer'])
        self.assertIn(r['changes'][0], [x['id'] for x in r['stored']['references']])
        self.assertEqual(r['autonomous'], [])

    def test_block_after_a_read_keeps_evidence_and_saves_one_draft(self):
        r = self.f.chat(SAVE, self.read(), self.save(**F.blocked()), self.save('c3'), F.reply('Propuesta lista.'))
        self.check_one_card(r)
        self.assertEqual(r['completion'], 'recovered')
        clean = self.f.sent[2]
        self.assertTrue(clean['tools'])
        self.assertFalse(any(m.get('tool_calls') or m['role'] == 'tool' for m in clean['messages']))
        self.assertNotIn('reasoning_details', json.dumps(clean))
        self.assertIn('psicologo infantil prueba', self.f.context(2))
        self.assertEqual(sum(' FROM ad_group WHERE' in q for q in self.f.ads.queries), 1)

    def test_block_after_saving_does_not_duplicate(self):
        r = self.f.chat(SAVE, self.save(), self.read(**F.blocked()), self.save('c3'), F.reply('Borrador preparado.'))
        self.check_one_card(r)
        self.assertIn(r['changes'][0], self.f.context(2))
        self.assertFalse({t['function']['name'] for t in self.f.sent[2]['tools']} & ai.DRAFT_TOOLS)

    def test_redacted_arguments_blocked_on_replay_also_recover(self):
        plan = F.keyword_plan()
        plan['plan']['actions'][0]['reason'] = 'Prioridad de la campaña ' + F.SEARCH
        signed = {'reasoning_details': [{'type': 'reasoning.encrypted', 'data': 'opaque', 'format': 'fixture'}]}
        r = self.f.chat(SAVE, F.reply(calls=[F.call('propose_changes', plan)], **signed), F.reply('Borrador preparado.'))
        self.check_one_card(r)
        self.assertIn('turn_resume', self.tools(r))
        self.assertNotIn('opaque', json.dumps(self.f.sent[1]))

    def test_permanent_block_is_bounded_and_never_announces_a_draft(self):
        r = self.f.chat(SAVE, *[self.save('c' + str(i), **F.blocked()) for i in range(6)], F.reply('He guardado el borrador.'))
        self.assertEqual(len(self.f.sent), 2)  # initial response + one clean attempt
        events = [t['evidence'] for t in r['stored']['tools'] if t['tool'] == 'provider_protocol']
        # Same keys from capture and from attach: reason, cause, rule, stage,
        # pending_stage, next_step.
        self.assertEqual([{k: e[k] for k in ('reason', 'cause', 'rule', 'stage', 'pending_stage', 'next_step')} for e in events],
                         [{'reason': 'capture_blocked', 'cause': 'unsafe_text', 'rule': 'reasoning_text',
                           'stage': 'capture', 'pending_stage': 'proposal', 'next_step': step}
                          for step in ('clean_retry', 'local_fallback')])
        self.assertEqual(self.f.sent[1].get('reasoning'), {'effort': 'minimal', 'exclude': True})
        self.assertEqual((self.f.drafts(), r['changes']), ([], []))
        self.assertIn('No hay ningún borrador guardado', r['answer'])
        self.assertIn('500 filas analizadas', r['answer'])

    def test_repeating_the_request_reuses_the_pending_draft(self):
        first = self.f.chat(SAVE, self.save(), F.reply('Listo.'))
        second = self.f.chat(SAVE, self.save(), F.reply('Listo.'))
        self.assertEqual(len(self.f.drafts()), 1)
        self.assertEqual(second['changes'], [])
        self.assertIn(first['changes'][0], second['answer'])

    def test_provider_failure_after_saving_keeps_the_card(self):
        def down(_):
            raise e.Problem('Proveedor no disponible en la prueba.')
        r = self.f.chat(SAVE, self.save(), down, down, down)
        self.check_one_card(r)


class Coverage(Case):
    def test_conflict_beyond_the_first_page_is_found(self):
        x = self.collect(self.f)
        s = x.sources['ads_negatives:campaigns/' + F.SEARCH]
        self.assertEqual((s['rows'], s['coverage']['complete'], s['data']['conflict_count']), (39, True, 1))
        self.assertEqual(s['data']['conflicts'][0]['negative'], 'terapia infantil')

    def test_read_detail_completes_25_of_39_or_says_so(self):
        call = F.reply(calls=[F.call('read_detail', {'kind': 'negatives', 'campaign_id': F.SEARCH})])
        self.f.chat(SAVE, call, F.reply('Hecho.'), F.reply('Hecho.'))
        page = json.loads(self.f.sent[1]['messages'][-1]['content'])
        self.assertEqual((page['total_rows_returned'], page['rows_received'], len(page['remaining_rows_compact'])), (25, 39, 14))
        self.assertTrue(page['coverage']['complete'])
        with patch.object(ai, 'remaining_rows', return_value=[]):
            r = self.f.chat(SAVE, call, F.reply('Hecho.'), F.reply('Hecho.'))
        page = json.loads(self.f.sent[1]['messages'][-1]['content'])
        self.assertFalse(page['coverage']['complete'])
        self.assertIn('25 de 39 filas de negatives', r['answer'])

    def test_query_limit_leaves_the_conclusion_pending(self):
        self.f.ads.negatives = [F.Ads._negative(str(i), 'empleo ' + str(i)) for i in range(1000)]
        x = self.collect(self.f)
        s = x.sources['ads_negatives:campaigns/' + F.SEARCH]
        self.assertEqual((s['status'], s['data']['conflicts'], s['coverage']['rows_analyzed']), ('PARTIAL', None, 0))
        self.assertTrue(any('sin concluir' in p for p in x.pending()))
        self.assertTrue(all(r['in_ads'] is None for r in x.sources['research']['data']['rows']))

    def test_failed_shared_list_leaves_the_conclusion_pending(self):
        self.f.ads.fail['campaign_shared_set'] = 'Lista no accesible.'
        r = self.f.chat(F.PROMPT, F.reply('Sin conflictos.'))
        self.assertIn('conflictos sin concluir', r['answer'])
        self.assertIn('shared_negatives', r['answer'])

    def test_other_account_evidence_is_rejected(self):
        self.f.ads.groups[0]['adGroup']['resourceName'] = 'customers/2222222222/adGroups/301'
        r = self.f.chat(F.PROMPT, F.reply('Plan.'))
        self.assertIn('read_detail:groups', self.tools(r, 'error'))
        self.assertNotIn('customers/2222222222', self.f.context())
        self.assertIn('Evidencia de otra cuenta rechazada', r['answer'])

    def test_study_channel_from_old_and_new_imports(self):
        x = self.collect(self.f)
        self.assertEqual(x.sources['research']['data']['by_channel'], {'SEO+ADS': 167, 'SEO': 167, 'ADS': 166})
        self.assertTrue(all('ADS' in r['recommended_channel'] for r in x.sources['research']['data']['rows']))
        self.assertIn('semrush_cpc_estimate', x.sources['research']['data']['rows'][0])
        row = e.parse_research(self.f.c, 'Keyword,Canal recomendado,otra\nterapia,SEO,x\n')[0]
        self.assertEqual((row['channel'], 'SEO' in row['extra']), ('SEO', False))
        cut = '{"canal": "Ads", "larga": "' + 'x' * 990
        self.assertEqual(e.research_channel(cut), 'Ads')
        self.assertEqual(e.research_channel('{"telefono": "600", "nota": "SEO"}'), '')

    def test_no_rows_is_not_zero_conversions(self):
        self.f.ads.daily[F.SEARCH] = (0, 0, 0, 0)
        with patch.object(e, 'query', side_effect=lambda c, q, cap=500: [] if 'segments.date' in q else self.f.ads.query(c, q, cap)):
            x = self.collect(self.f)
        s = x.sources['ads_performance:campaigns/' + F.SEARCH]
        self.assertEqual((s['status'], s['data']['current']['metrics']), ('NO_ROWS', None))
        self.assertIn('no cero conversiones', ' '.join(s['pending_conclusions']))

    def test_history_joins_windows_without_double_counting(self):
        old = {'period': ['2026-01-01', '2026-01-31'], 'generated_at': 'x', 'data': {'campaign_performance': [
            {'campaign': {'id': F.SEARCH}, 'metrics': self.f.ads.metrics(F.SEARCH)}, {'campaign': {'id': F.VIDEO}, 'metrics': self.f.ads.metrics(F.VIDEO)}]}}
        app.save_work(self.f.c, 'diagnosis', old, 'COMPLETE')
        app.save_work(self.f.c, 'diagnosis', {**old, 'period': list(o.date_window(30, 3))}, 'COMPLETE')
        h = self.collect(self.f).sources['ads_performance:campaigns/' + F.SEARCH]['data']['history']
        self.assertEqual(h['combined']['metrics']['clicks'], 27)      # two live windows plus one old capture
        self.assertEqual(len(h['excluded_overlaps']), 1)
        self.assertEqual(h['windows'][0]['period'], list(o.date_window(90, 3)))

    def test_two_campaigns_keep_separate_evidence_after_sanitizing(self):
        rows = self.f.ads.campaigns()
        rows[1]['campaign'].update(name='Search_Segunda', advertisingChannelType='SEARCH')
        with patch.object(self.f.ads, 'campaigns', return_value=rows):
            self.f.chat('Haz seguimiento de Infantojuvenil Prueba y Search Segunda', F.reply('Seguimiento.'))
        for ident in (F.SEARCH, F.VIDEO):
            self.assertIn('plan:ads_performance:campaigns/' + ident, self.f.context())

    def test_unnamed_analysis_defaults_to_the_serving_campaign(self):
        def row(ident, status, name):
            return {'campaign': {'id': ident, 'name': name, 'status': status, 'advertisingChannelType': 'SEARCH'}}
        paused = row('90000000505', 'PAUSED', 'Search_Pausada')
        active = row('90000000606', 'ENABLED', 'Search_Activa')
        found, basis = flow.resolve([paused, active], 'analiza las keywords y los rsa', 1)
        self.assertEqual(([x['campaign']['id'] for x in found], basis), (['90000000606'], 'ONLY_ENABLED_SEARCH'))
        # Two serving campaigns cannot be guessed: ask instead of picking one.
        twin = row('90000000404', 'ENABLED', 'Search_Activa_Norte')
        self.assertEqual(flow.resolve([paused, active, twin], 'analiza los rsa', 1), ([], 'AMBIGUOUS'))

    def test_explicit_paused_intent_never_falls_back_to_the_active_campaign(self):
        def row(ident, status, name):
            return {'campaign': {'id': ident, 'name': name, 'status': status, 'advertisingChannelType': 'SEARCH'}}
        paused = row('90000000707', 'PAUSED', 'Search_Vieja')
        active = row('90000000808', 'ENABLED', 'Search_Nueva')
        found, basis = flow.resolve([paused, active], 'reactiva la campana que esta en pausa', 1)
        self.assertEqual(([x['campaign']['id'] for x in found], basis), (['90000000707'], 'ONLY_PAUSED_SEARCH'))
        two_paused = row('90000000909', 'PAUSED', 'Search_Otra')
        self.assertEqual(flow.resolve([paused, two_paused, active], 'revisa la campana pausada', 1), ([], 'AMBIGUOUS'))

    def test_campaign_resolution_never_guesses(self):
        rows = self.f.ads.campaigns()
        self.assertEqual(flow.resolve(rows, 'lanza ' + F.VIDEO_NAME)[1], 'NOT_SEARCH')
        self.assertEqual(flow.resolve(rows, 'lanza la campaña infantojuvenil prueba')[1], 'NAMED')
        twin = json.loads(json.dumps(rows[0]))
        twin['campaign'].update(id='90000000303', name=F.SEARCH_NAME + '_Norte')
        self.assertEqual(flow.resolve(rows + [twin], F.PROMPT), ([], 'AMBIGUOUS'))
        self.assertEqual(flow.resolve(rows + [twin], 'lanza ' + F.SEARCH_NAME + '_Norte')[0], [twin])


class Sources(Case):
    def test_measurement_keeps_four_facts_apart(self):
        data = self.collect(self.f).sources['measurement:campaigns/' + F.SEARCH]['data']
        self.assertEqual(data['event_received']['state'], 'NOT_CONFIGURED')
        self.assertEqual(data['effective_primary']['review'], 'CONFIG_READ_OK')
        self.assertEqual([r['conversions'] for r in data['attributed_conversions']['rows']], [1])
        self.assertEqual(data['commercial_requests']['state'], 'SIN_REGISTROS')

    def test_search_console_paginates_and_hides_raw_queries(self):
        f = self.launch(clients=[F.client(gsc_site='sc-domain:example.com')])
        sent = []

        def request(url, data=None, headers=None, *a, **k):
            sent.append(data)
            page = 'https://example.com/infantil'
            if data['dimensions'] == ['page']:
                return {'rows': [{'keys': [page], 'clicks': 3, 'impressions': 90, 'position': 8}]}
            term = 'psicologo infantil prueba 480' if data['startRow'] else 'consulta privada de una persona'
            return {'rows': [{'keys': [term, page], 'clicks': 1, 'impressions': 9, 'position': 5}] * (1 if data['startRow'] else flow.GSC_ROWS)}
        with patch.object(e, 'request', side_effect=request), patch.object(e, 'token', return_value='fixture'):
            s = self.collect(f).sources['seo']
        self.assertEqual([d['startRow'] for d in sent if d['dimensions'] == ['query', 'page']], [0, flow.GSC_ROWS])
        self.assertEqual(s['data']['study_terms'][0]['study_term'], 'psicologo infantil prueba 480')
        self.assertFalse(s['coverage']['exhaustive'])
        self.assertNotIn('consulta privada', json.dumps(s, ensure_ascii=False))


class Drafts(Case):
    def test_intents(self):
        for text, mode, goal in ((F.PROMPT, 'plan', 'launch'), ('Dame un plan para la campaña', 'plan', None), ('Estudia mis servicios y archivos adjuntos. Diseña una campaña Search pausada con anuncios y landing.', 'plan', 'launch'), ('Diseña una nueva campaña Search y guarda un borrador.', 'save', 'launch'), ('Analiza mis anuncios', 'plan', None),
                                 ('Analiza las keywords, no guardes borrador', 'plan', None), (SAVE, 'save', 'edit'), ('Valida el borrador', 'validate', None),
                                 ('Audita la cuenta de Ads', 'plan', 'audit'), ('Prepara una propuesta de pausa.', 'save', None), ('Haz seguimiento de la campaña', 'plan', 'followup')):
            with self.subTest(text):
                self.assertEqual(flow.intent(text), {'mode': mode, 'goal': goal})

    def test_missing_group_needs_its_own_paused_draft_first(self):
        missing = F.BASE + '/adGroups/999'
        group = {'plan': {'title': 'Grupo Chamartín', 'objective': 'Separar intención local', 'evaluation': 'Revisar en 14 días',
                          'actions': [{'type': 'create_ad_group', 'target': F.BASE + '/campaigns/' + F.SEARCH, 'name': 'Chamartín', 'cpc_eur': 0.9, 'reason': 'No existe en el inventario'}]}}
        r = self.f.chat(SAVE, F.reply(calls=[F.call('propose_changes', F.keyword_plan(missing))]), F.reply(calls=[F.call('propose_changes', group, 'c2')]), F.reply('Primero el grupo.'))
        self.assertIn('create_ad_group', json.loads(self.f.sent[1]['messages'][-1]['content'])['error'])
        self.assertEqual([d['payload']['actions'][0]['type'] for d in self.f.drafts()], ['create_ad_group'])
        built = o.build(self.f.c, self.f.drafts()[0]['payload'], o.inventory(self.f.c))
        self.assertEqual(built['operations'][0]['adGroupOperation']['create']['status'], 'PAUSED')
        # Once Google confirms the resource, the next draft can link it.
        app.work_state(self.f.c, r['changes'][0], 'VERIFIED', {'response': {'mutateOperationResponses': [{'adGroupResult': {'resourceName': missing}}]}})
        self.f.ads.groups.append(F.Ads._group('999', 'Chamartín'))
        again = self.f.chat(SAVE, F.reply(calls=[F.call('propose_changes', F.keyword_plan(missing))]), F.reply('Listo.'))
        self.assertEqual(len(again['changes']), 1)
        self.assertIn(missing, self.f.context())

    def test_validate_reuses_validate_only_without_applying(self):
        saved = self.f.chat(SAVE, F.reply(calls=[F.call('propose_changes', F.keyword_plan())]), F.reply('Listo.'))['changes'][0]
        with patch.object(e, 'ads', return_value={}) as ads:
            r = self.f.chat('Valida el borrador')
        payload = ads.call_args.args[2]
        self.assertEqual((payload['validateOnly'], payload['partialFailure']), (True, False))
        self.assertEqual([list(x) for x in payload['mutateOperations']], [['adGroupCriterionOperation']])   # budget and bidding untouched
        self.assertEqual(payload['mutateOperations'][0]['adGroupCriterionOperation']['create']['status'], 'PAUSED')
        self.assertEqual((self.f.drafts()[0]['status'], self.f.sent, r['completion']), ('VALIDATED', [], 'local'))
        self.assertIn('no acredita', r['answer'])
        self.assertIn(saved, r['answer'])

    def test_failed_or_ambiguous_validation_is_reported(self):
        self.assertIn('No hay borradores', self.f.chat('Valida el borrador')['answer'])
        self.f.chat(SAVE, F.reply(calls=[F.call('propose_changes', F.keyword_plan())]), F.reply('Listo.'))
        with patch.object(e, 'ads', side_effect=e.Problem('Rechazado por Google en la prueba.')):
            self.assertIn('Rechazado por Google', self.f.chat('Valida el borrador')['answer'])
        self.f.chat(SAVE, F.reply(calls=[F.call('propose_changes', F.keyword_plan(text='terapia adolescentes chamartin'))]), F.reply('Listo.'))
        self.assertIn('Indica el ID exacto', self.f.chat('Valida el borrador')['answer'])
        self.assertEqual({d['status'] for d in self.f.drafts()}, {'DRAFT'})


class FollowUp(Case):
    def decision(self, f):
        return flow.followup(app.db, f.c, 30)['campaigns'][0]

    def test_decision_has_reasons_and_never_treats_missing_as_zero(self):
        d = self.decision(self.f)
        self.assertEqual(d['decision'], 'AJUSTAR')
        self.assertIn('1 conflicto(s)', d['reasons'][0])
        self.f.ads.negatives[33] = F.Ads._negative('533', 'empleo')
        d = self.decision(self.f)
        self.assertEqual(d['decision'], 'INVESTIGAR')
        self.assertIn('Medición de solicitudes no certificada.', d['reasons'])
        with patch('altamira.measurement.measurement_gate.ready', return_value=True), patch.dict(self.f.c, approved_lead_actions=[F.BASE + '/conversionActions/900']):
            self.f.ads.daily[F.SEARCH] = (900, 60, 50_000_000, 12)
            self.assertEqual(self.decision(self.f)['decision'], 'MANTENER')

    def test_records_with_the_same_time_keep_their_order(self):
        # Windows clocks advance in steps: two records can share their timestamp.
        scheduler.ensure(app.db)
        with closing(app.db()) as d, d:
            for n in range(12):
                ident = '%032x' % ((n * 7) % 12)
                d.execute("INSERT INTO plans VALUES(?,?,?,'DRAFT','2026-12-27T10:00:00+00:00',NULL)", (ident, self.f.c['id'], json.dumps({'name': str(n), '_context_customer': turn_store.customer(self.f.c)})))
                d.execute("INSERT INTO review_runs VALUES(?,?,?,?,'2026-12-27T10:00:00+00:00',NULL,'COMPLETE',NULL)", (ident, self.f.c['id'], turn_store.customer(self.f.c), str(n)))
        newest = [str(n) for n in reversed(range(12))]
        self.assertEqual([r['slot'] for r in scheduler.config(app.db, self.f.c)['runs']], newest)
        rows, _ = ContextService(app.db, self.f.c)._records('plans')
        self.assertEqual([r['payload']['name'] for r in rows], newest)

    def test_scheduled_review_stores_the_decision_and_only_structured_sources(self):
        body = {'enabled': True, 'interval_days': 1, 'lookback': 30, 'mode': 'monitor', 'apply_authorized': False}
        scheduler.configure(app.db, self.f.c, body)
        scheduler.run_claim(app.db, scheduler.claim(app.db, self.f.c, manual=True), app.run_chat, lambda c, d: {'flags': []}, app.review_followup)
        run = scheduler.config(app.db, self.f.c)['runs'][0]
        self.assertEqual(run['status'], 'COMPLETE', run['result'])
        self.assertEqual((run['status'], run['result']['review']['campaigns'][0]['decision']), ('COMPLETE', 'AJUSTAR'))
        self.assertEqual(self.f.sent, [])
        scheduler.configure(app.db, self.f.c, {**body, 'mode': 'ai', 'confirm': 'AUTORIZO REVISION IA'})
        self.f.script[:] = [F.reply('Revisión.')] * 3
        scheduler.run_claim(app.db, scheduler.claim(app.db, self.f.c, manual=True), app.run_chat, lambda c, d: {'flags': []}, app.review_followup)
        run = scheduler.config(app.db, self.f.c)['runs'][0]
        self.assertEqual((run['status'], run['result']['review']['campaigns'][0]['campaign_id'], run['result']['ai']['autonomous']), ('COMPLETE', F.SEARCH, []))
        # Documents and study text would force manual review of every delegation.
        self.assertNotIn(F.DOCUMENT_FACT, self.f.context())


if __name__ == '__main__':
    unittest.main()
