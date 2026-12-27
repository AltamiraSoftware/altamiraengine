"""Natural follow-ups work on the stored piece; the words of the operator set the limits."""
import json
import unittest

from altamira.ads import campaign_builder as builder
from altamira.ai import campaign_task, operator_intent
from altamira.web import app
from tests.support import launch_fixture as F
from tests.support.campaign_case import SAVE, Case

# The two literal requests of the pilot.
DESIGN = ('Estudia mis servicios, la investigación completa y los archivos adjuntos. Contrasta los datos con Google Ads, GA4, GTM y Search Console. Diseña una campaña Search pausada con keywords, anuncios, '
          'negativas, presupuesto y landings. Utiliza evidencias reales y respeta la clasificación SEO/SEM de mi investigación. No guardes ningún borrador ni ejecutes cambios en Google Ads.')
KEEP = 'Guárdala como borrador. Si ya existe una propuesta equivalente, muéstrame cuál es antes de crear otra. No ejecutes cambios en Google Ads.'


def classified(action, then_save=False):
    return F.reply(calls=[F.call('classify_request', {'action': action, 'then_save': then_save})])


class Pilot(Case):
    def test_a_revision_made_in_the_form_keeps_the_conversation_going(self):
        self.design(DESIGN)
        first = self.f.chat(KEEP)['plans'][0]
        plan = {k: v for k, v in app.get_plan(self.f.c, first)['plan'].items() if not k.startswith('_')}
        second = app.revise_proposal(self.f.c, 'plans', first, {**plan, 'max_cpc': '1.1', 'negatives': ['gratis']})['id']
        shown = self.f.chat('Cambia el CPC máximo a 1 euro', F.compose({**F.outline(), 'max_cpc': 1.0}))
        self.assertEqual((shown['completion'], self.task()['payload']['revises']), ('campaign', second))
        sent = json.loads(self.f.sent[0]['messages'][-1]['content'])
        self.assertEqual(sent['estructura_anterior']['negatives'], ['gratis'])      # what the form saved, not the old design
        third = self.f.chat('Guárdala')['plans'][0]
        self.assertEqual([(app.get_plan(self.f.c, i)['status']) for i in (first, second, third)], ['SUPERSEDED', 'SUPERSEDED', 'DRAFT'])

    def test_design_then_natural_save_uses_the_stored_design(self):
        first = self.design(DESIGN)
        self.assertEqual((first['completion'], first['plans'], self.f.drafts()), ('campaign', [], []))
        shown = builder.preview(self.f.c, self.task()['payload']['work'])['plan']
        r = self.f.chat(KEEP)
        self.assertEqual(self.f.sent, [])                  # no provider call
        self.assertEqual(self.f.ads.queries, [])           # no new reading either
        self.assertEqual(len(r['plans']), 1)
        saved = self.plan(r['plans'][0])
        self.assertEqual({k: saved[k] for k in shown}, shown)
        self.assertEqual([d['status'] for d in self.pending()], ['DRAFT'])      # nobody asked to validate
        self.assertEqual(self.f.chat(KEEP)['plans'], [])   # repeated request
        self.assertEqual((self.f.sent, len(self.pending())), ([], 1))

    def test_equivalent_proposal_is_shown_before_creating_another(self):
        old = self.design(SAVE)['plans'][0]
        self.design(DESIGN, F.outline(monthly_budget=180))
        r = self.f.chat(KEEP)
        self.assertEqual((self.f.sent, r['plans'], len(self.pending())), ([], [], 1))
        self.assertIn(old, r['answer'])
        self.assertEqual(self.task()['state'], 'NEEDS_DECISION')
        kept = self.f.chat('Guárdala aparte')
        self.assertEqual((len(kept['plans']), len(self.pending())), (1, 2))

    def test_variant_is_shown_only_when_asked_and_never_merged(self):
        old = self.design(SAVE)['plans'][0]
        self.design(DESIGN, F.outline(monthly_budget=60, max_cpc=1))
        r = self.f.chat(KEEP)
        self.assertIn('presupuesto mensual 60 € frente a 150 €', r['answer'])
        self.assertEqual(len(self.pending()), 1)
        self.f.chat('Descarta el diseño')
        self.design(DESIGN, F.outline(monthly_budget=60, max_cpc=1))
        r = self.f.chat('Guárdala')
        self.assertEqual((len(r['plans']), len(self.pending())), (1, 2))
        self.assertEqual(self.plan(r['plans'][0])['variant_of'], old)

    def test_change_and_save_in_one_message(self):
        self.design()
        r = self.f.chat('Sube el presupuesto a 180 y guárdala', F.compose(F.outline(monthly_budget=180)))
        self.assertEqual((len(self.f.sent), self.plan(r['plans'][0])['monthly_budget']), (1, '180'))

    def test_denied_save_only_changes_the_design(self):
        self.design()
        r = self.f.chat('No la guardes todavía, sube el presupuesto a 180', F.compose(F.outline(monthly_budget=180)))
        self.assertEqual((r['plans'], self.task()['state'], self.f.drafts()), ([], 'PREVIEW', []))
        r = self.f.chat('No la guardes')
        self.assertEqual((r['plans'], self.f.sent, self.f.drafts()), ([], [], []))

    def test_save_and_validate_is_one_dry_run_on_the_saved_draft(self):
        from unittest.mock import patch
        from altamira.core import engine as e
        self.design()
        with patch.object(e, 'ads', return_value={}) as remote:
            r = self.f.chat('Guárdala y valídala en Google Ads sin aplicar nada')
        self.assertEqual((remote.call_count, remote.call_args.args[2]['validateOnly'], self.f.sent), (1, True, []))
        self.assertIn('Validación correcta', r['answer'])
        self.assertEqual([d['status'] for d in self.pending()], ['VALIDATED'])

    def test_execution_words_never_execute(self):
        self.design()
        for text in ('Actívala', 'Crea la campaña en Google Ads', 'Publícala ya'):
            r = self.f.chat(text, execute_validated=True)
            self.assertEqual((self.f.sent, r['autonomous'], self.f.drafts()), ([], [], []), text)
            self.assertIn('Google Ads no ha cambiado', r['answer'])

    def test_ambiguous_message_is_classified_not_regenerated(self):
        self.design()
        r = self.f.chat('Guárdala sin el grupo de adolescentes', classified('change', True), F.compose(F.outline(groups=F.outline()['groups'][:1])))
        self.assertEqual([[t['function']['name'] for t in s['tools']] for s in self.f.sent], [['classify_request'], ['compose_campaign']])
        self.assertNotIn('evidencia', json.dumps(self.f.sent[0]['messages']))
        self.assertEqual(len(self.plan(r['plans'][0])['groups']), 1)

    def test_model_cannot_grant_what_was_not_asked(self):
        self.design()
        for text, action in (('Guárdala sin el grupo de adolescentes', 'execute'), ('Si el CPC es alto, bájalo pero no la guardes', 'save'), ('Guárdala sin el grupo de adolescentes', 'discard')):
            r = self.f.chat(text, classified(action))
            self.assertEqual((r['plans'], self.task()['state'], len(self.f.sent)), ([], 'PREVIEW', 1), text)
            self.assertIn('No tengo claro', r['answer'])
        r = self.f.chat('Guárdala sin el grupo de adolescentes', F.down)
        self.assertEqual((r['plans'], self.task()['state']), ([], 'PREVIEW'))

    def test_open_design_is_never_written_again_by_the_general_assistant(self):
        self.design()
        self.f.chat('Prepara y guarda un borrador con lo que veas', classified('other'), F.reply('Hay un diseño abierto.'))
        self.assertNotIn('prepare_campaign', [t['function']['name'] for t in self.f.sent[-1].get('tools', [])])

    def test_comparison_and_status_come_from_the_engine(self):
        old = self.design(SAVE)['plans'][0]
        self.design(DESIGN, F.outline(monthly_budget=60, max_cpc=1))
        r = self.f.chat('Compara esta propuesta con los borradores que ya tengo')
        self.assertEqual(self.f.sent, [])
        self.assertIn(old, r['answer'])
        self.assertIn('variante estratégica', r['answer'])
        self.assertIn('Vista previa sin guardar', self.f.chat('¿Está guardada?')['answer'])

    def test_other_work_is_not_captured(self):
        self.design()
        task = self.task()
        for text in ('Analiza los términos de búsqueda y propón negativas', 'Haz una auditoría SEO y guárdala', 'Publica el contenedor de GTM', 'Termina el informe de GA4', 'Mejora la medición', 'Guarda una nota',
                     'Reduce el presupuesto de ' + F.SEARCH_NAME + ' y guárdalo', 'Revisa mis landings', 'Audita GA4 y crea la dimensión que falte', 'Cancela la campaña', 'Gracias'):
            self.assertIsNone(campaign_task.command(text, task, task['id']), text)

    def test_reading_of_orders_denials_and_conditions(self):
        for text, orders, denied in ((KEEP, {'save'}, {'execute'}), ('No guardes ni ejecutes nada', set(), {'save', 'execute'}), ('Quiero que la guardes', {'save'}, set()),
                                     ('Déjala guardada como borrador pero no la valides ni la actives', {'save'}, {'validate', 'execute'})):
            found = operator_intent.read(text)
            self.assertEqual((set(found[0]), found[1]), (orders, denied), text)


class Persistence(Case):
    def test_restart_between_saving_and_answering_does_not_duplicate(self):
        from altamira.ai import tasks
        self.design()
        task = self.task()
        plan = builder.preview(self.f.c, task['payload']['work'])['plan']
        tasks.move(app.db, task, 'SAVING')
        ident = app.save_plan(self.f.c, plan)['id']        # written, then the process died
        tasks.recover(app.db)
        r = self.f.chat('Guárdala')
        self.assertEqual((r['plans'], [d['id'] for d in self.pending()], self.task()['record']), ([], [ident], ident))

    def test_failed_write_keeps_the_design(self):
        from unittest.mock import patch
        from altamira.ads import draft_store
        from altamira.core import engine as e
        self.design()
        with patch.object(draft_store, 'add', side_effect=e.Problem('Disco lleno.')):
            r = self.f.chat(KEEP)
        self.assertEqual((r['plans'], self.task()['state'], self.f.drafts()), ([], 'PREVIEW', []))
        self.assertEqual(len(self.f.chat(KEEP)['plans']), 1)

    def test_every_path_goes_through_the_check(self):
        old = self.design(SAVE)['plans'][0]
        near = {**builder.preview(self.f.c, self.task(('SAVED',))['payload']['work'])['plan'], 'monthly_budget': 170}
        with self.assertRaisesRegex(Exception, old):
            app.save_plan(self.f.c, near)
        self.assertEqual(app.save_plan(self.f.c, near, separate=True)['outcome'], 'NEW')
        self.assertEqual(app.save_plan(self.f.c, near, separate=True)['outcome'], 'SAME')
        self.assertEqual(len(self.pending()), 2)

    def test_scheduled_review_reports_the_equivalent_and_adds_nothing(self):
        def propose(match):
            args = F.keyword_plan()
            args['plan']['actions'][0].update(match=match)
            return F.reply(calls=[F.call('propose_changes', args)])
        ask = 'Prepara y guarda un borrador para la campaña ' + F.SEARCH_NAME + ' con keywords del grupo Infantil'
        first = self.f.chat(ask, propose('PHRASE'), F.reply('Listo.'))['changes'][0]
        r = self.f.chat(ask, propose('EXACT'), F.reply('Listo.'), scheduled=True, apply_authorized=False)
        self.assertEqual((r['changes'], len(self.pending())), ([], 1))
        self.assertIn(first, r['answer'])

    def test_other_account_drafts_are_not_compared(self):
        self.design(SAVE)
        from unittest.mock import patch
        import os
        with patch.dict(os.environ, {'DANIELA_ADS_CUSTOMER_ID': '3333333333'}):
            plan = builder.preview(self.f.c, builder.from_plan({**F.outline(), 'groups': [{**g, **{k: v for k, v in F.ads()['groups'][0].items() if k != 'group'}} for g in F.outline()['groups']]}))['plan']
            self.assertEqual(app.save_plan(self.f.c, plan)['outcome'], 'NEW')


if __name__ == '__main__':
    unittest.main()
