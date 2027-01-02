"""Pilot request end to end: one generator for the preview, the draft and its changes.

Synthetic account and scripted model answers; no provider or Google request leaves.
"""
import json
import unittest
from unittest.mock import patch

from altamira.ads import campaign_builder as builder
from altamira.ai import campaign_task
from altamira.core import engine as e
from tests.support import launch_fixture as F
from tests.support.campaign_case import SAVE, Case


class Design(Case):
    def test_pilot_request_returns_a_checked_preview_and_saves_nothing(self):
        r = self.design()
        self.assertEqual(r['completion'], 'campaign')
        for part in ('Vista previa sin guardar', 'Search Infantil Madrid', 'en **pausa**', '150,00 € al mes (4,93 € al día)', '"psicologo infantil madrid"', '[psicologo infantil]', 'Pide tu primera sesión', 'https://example.com/adolescentes', 'Mejora de la landing', 'Solicitud de primera sesión', 'Escribe «guárdala»'):
            self.assertIn(part, r['answer'])
        self.assertNotIn('Análisis parcial', r['answer'])
        self.assertEqual((self.f.drafts(), r['plans'], r['autonomous']), ([], [], []))
        self.assertEqual(self.task()['state'], 'PREVIEW')
        self.assertEqual([[t['function']['name'] for t in s['tools']] for s in self.f.sent], [['compose_campaign'], ['compose_ads']])

    def test_health_draft_warnings_are_local_and_negative_source_is_not_inferred(self):
        preview = self.design(outline=F.outline(negatives=['psicoterapia']))
        for text in ('#### Revisión de política antes de validar', 'no es un rechazo de Google',
                     'No se solicita ninguna exención automáticamente', 'psicoterapia',
                     'no registra una fuente por negativa'):
            self.assertIn(text, preview['answer'])
        saved = self.plan(self.f.chat('Guárdala')['plans'][0])
        self.assertEqual(saved['negatives'], ['psicoterapia'])
        ops = json.dumps(e.operations(self.f.c, saved))
        for key in ('exemptPolicyViolationKeys', 'policyValidationParameter'):
            self.assertNotIn(key, ops)

    def test_missing_keyword_evidence_has_visible_honest_explanation(self):
        from altamira.ads import proposal_service
        work = builder.from_plan(F.outline())
        view = builder.preview(self.f.c, work)
        plan = view['plan']
        plan['evidence'] = {'keywords': [], 'excluded': {}, 'examples': {}}
        text = builder.render(view)
        facts = proposal_service._facts('plans', plan, None, 'DRAFT')
        for group in plan['groups']:
            for k in group['keywords']:
                line = '«' + k['text'] + '»: sin justificación registrada'
                self.assertIn(line, text)
                self.assertIn(line, '\n'.join(facts['keyword_lines']))
        plan['groups'] = []
        self.assertNotIn('Por qué estas keywords', builder.render(view))

    def test_generator_receives_study_and_documents(self):
        self.design()
        sent = json.loads(self.f.sent[0]['messages'][-1]['content'])
        self.assertIn('psicologo infantil prueba', json.dumps(sent['evidencia']))
        self.assertIn(F.DOCUMENT_FACT, json.dumps(sent['evidencia'], ensure_ascii=False))
        self.assertEqual(sent['cliente']['techo_mensual_eur'], 200)

    def test_saving_the_preview_persists_that_exact_plan_without_the_model(self):
        self.design()
        shown = builder.preview(self.f.c, self.task()['payload']['work'])['plan']
        r = self.f.chat('Guárdala')
        self.assertEqual(self.f.sent, [])
        saved = self.plan(r['plans'][0])
        self.assertEqual({k: saved[k] for k in shown}, shown)
        self.assertEqual((self.task()['state'], self.task()['record']), ('SAVED', r['plans'][0]))
        self.assertIn('Borrador guardado', r['answer'])
        with patch.object(e, 'ads', return_value={}) as remote:
            done = self.f.chat('Valida el borrador')
        self.assertTrue(remote.call_args.args[2]['validateOnly'])
        self.assertIn(r['plans'][0], done['answer'])
        self.assertEqual([d['status'] for d in self.pending()], ['VALIDATED'])

    def test_design_and_save_build_the_same_campaign(self):
        self.design()
        shown = builder.preview(self.f.c, self.task()['payload']['work'])['plan']
        r = self.design(SAVE)
        self.assertEqual({k: v for k, v in self.plan(r['plans'][0]).items() if not k.startswith('_')}, shown)

    def test_rejected_fields_are_corrected_by_the_same_validator(self):
        bad = F.outline(monthly_budget=900)
        long = F.ads(headlines=('Un titular que supera con claridad el máximo', 'Corto', 'Otro'))
        r = self.f.chat(F.REQUEST, F.compose(bad), F.compose(F.outline()), F.compose(long), F.compose(F.ads()))
        self.assertIn('monthly_budget: Presupuesto supera', json.dumps(json.loads(self.f.sent[1]['messages'][-1]['content'])['corrige'], ensure_ascii=False))
        self.assertIn('headlines', json.dumps(json.loads(self.f.sent[3]['messages'][-1]['content'])['corrige']))
        self.assertEqual(self.task()['state'], 'PREVIEW')
        self.assertNotIn('supera con claridad', r['answer'])

    def test_missing_client_settings_keep_the_design(self):
        self.f.c['monthly_cap'] = None
        self.f.c['geo_ids'] = []
        r = self.design(SAVE)
        self.assertEqual((self.task()['state'], self.f.drafts()), ('NEEDS_DATA', []))
        self.assertIn('Pide tu primera sesión', r['answer'])
        self.assertIn('monthly_cap', r['answer'])
        self.f.c.update(monthly_cap=200, geo_ids=['1005493'])
        again = self.f.chat('guárdala')
        self.assertEqual((self.f.sent, len(again['plans'])), ([], 1))

    def test_broken_landing_is_never_saved(self):
        self.f.landings['https://example.com/infantil'] = 404
        r = self.f.chat(SAVE, *[F.compose(F.outline())] * 3, F.compose(F.ads()))
        self.assertEqual(self.f.drafts(), [])
        self.assertIn('HTTP 404', r['answer'])

    def test_change_applies_to_the_preview_and_then_to_the_saved_draft(self):
        self.design()
        r = self.f.chat('Sube el presupuesto a 180', F.compose(F.outline(monthly_budget=180)))
        self.assertIn('180', r['answer'])
        self.assertEqual(len(self.f.sent), 1)      # accepted ads are not written again
        first = self.f.chat('guárdala')['plans'][0]
        self.f.chat('Cambia el presupuesto a 120', F.compose(F.outline(monthly_budget=120)))
        second = self.f.chat('guárdala')['plans'][0]
        self.assertEqual([d['id'] for d in self.pending()], [second])
        self.assertEqual((self.plan(second)['revision_of'], self.plan(second)['revision']), (first, 2))

    def test_a_change_without_a_design_on_screen_is_about_the_account(self):
        self.design()
        self.f.chat('Gracias', F.reply('De nada.'))
        r = self.f.chat('Cambia el presupuesto de la campaña ' + F.SEARCH_NAME, F.reply('Necesito el importe.'))
        self.assertNotEqual(r['completion'], 'campaign')
        self.assertEqual(self.task(('PREVIEW',))['kind'], 'campaign')

    def test_only_a_change_to_the_design_reaches_it(self):
        self.design()
        task, shown = self.task(), 'Vista previa · diseño ' + self.task()['id']
        for text, expected in (('Sube el presupuesto a 180', 'change'), ('Reescribe los titulares más cercanos', 'change'), ('Mejora la medición', None), ('Haz una auditoría de la cuenta', None),
                               ('Cambia el presupuesto de ' + F.SEARCH_NAME, None), ('Guárdala', 'save'), ('Guarda una nota', None), ('Continúa', 'continue'), ('Descarta el diseño', 'discard'), ('Cancela la campaña', None)):
            self.assertEqual(getattr(campaign_task.command(text, task, shown), 'action', None), expected, text)

    def test_other_requests_are_not_captured(self):
        for text in ('Diseña una campaña de vídeo', 'Prepara y guarda un borrador para la campaña X con keywords', 'Dame un plan para la campaña', F.PROMPT, 'Pausa la campaña X'):
            self.assertFalse(campaign_task.requested(text), text)
        for text in (F.REQUEST, 'Crea una campaña Search para adolescentes', 'Diseña una nueva campaña Search y guarda un borrador.', 'Prepara y guarda un borrador de una campaña nueva'):
            self.assertTrue(campaign_task.requested(text), text)


if __name__ == '__main__':
    unittest.main()
