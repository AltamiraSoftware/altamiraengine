"""A requested deliverable survives truncation, provider failures and restarts."""
import json
import unittest
from unittest.mock import patch

from altamira.ai import tasks
from altamira.core import engine as e
from altamira.web import app
from tests.support import launch_fixture as F
from tests.support.campaign_case import SAVE, Case


class Interruption(Case):
    def test_truncation_keeps_the_structure_and_asks_for_less(self):
        r = self.f.chat(F.REQUEST, F.cut(), F.compose(F.outline()), F.cut(), F.compose(F.ads(1, 2)))
        self.assertEqual(self.task()['state'], 'PREVIEW')
        self.assertIn('Search Infantil Madrid', r['answer'])
        self.assertIn('Sé breve', json.loads(self.f.sent[1]['messages'][-1]['content'])['instruccion'])

    def test_provider_failure_leaves_the_campaign_pending_not_a_diagnosis(self):
        r = self.f.chat(F.REQUEST, F.compose(F.outline()), F.down)
        self.assertEqual(self.task()['state'], 'INTERRUPTED')
        for part in ('Diseño sin terminar', 'Search Infantil Madrid', 'anuncios de «Infantil»', '«continúa»'):
            self.assertIn(part, r['answer'])
        self.assertNotIn('Análisis parcial', r['answer'])
        reads = len(self.f.ads.queries)
        self.assertTrue(reads)
        done = self.f.chat('continúa', F.compose(F.ads()))
        self.assertEqual((len(self.f.sent), self.f.ads.queries), (1, []))
        self.assertIn('Pide tu primera sesión', done['answer'])
        self.assertEqual(self.task()['state'], 'PREVIEW')

    def test_save_intent_survives_the_interruption(self):
        self.f.chat(SAVE, F.down)
        r = self.f.chat('Continúa', F.compose(F.outline()), F.compose(F.ads()))
        self.assertEqual(len(r['plans']), 1)

    def test_unfinished_change_keeps_the_previous_design(self):
        self.design()
        self.f.chat('Sube el presupuesto a 180', F.down)
        self.assertEqual(self.task()['payload']['work']['outline']['monthly_budget'], 150)
        r = self.f.chat('continúa', F.compose(F.outline(monthly_budget=180)))
        self.assertIn('180', r['answer'])

    def test_evidence_failure_keeps_the_request(self):
        with patch('altamira.evidence.evidence_flow.collect', side_effect=e.Problem('Ads no responde.')):
            r = self.f.chat(F.REQUEST)
        self.assertIn('queda pendiente', r['answer'])
        self.assertEqual((self.task()['state'], self.task()['request']), ('INTERRUPTED', F.REQUEST))
        self.assertIn('Vista previa', self.f.chat('continúa', F.compose(F.outline()), F.compose(F.ads()))['answer'])

    def test_restart_recovers_without_repeating(self):
        self.design()
        task = tasks.move(app.db, self.task(), 'COMPOSING')
        tasks.recover(app.db)
        self.assertEqual(self.task()['state'], 'INTERRUPTED')
        self.assertEqual(tasks.get(app.db, self.f.c, task['id'])['events'][-1]['detail'], 'Servidor reiniciado')

    def test_states_reject_impossible_and_lost_transitions(self):
        self.design()
        one, other = self.task(), self.task()
        tasks.move(app.db, one, 'SAVING')
        with self.assertRaises(e.Problem):
            tasks.move(app.db, other, 'SAVING')
        with self.assertRaises(e.Problem):
            tasks.move(app.db, one, 'COMPOSING')

    def test_tasks_belong_to_one_client(self):
        self.design()
        self.assertIsNone(tasks.latest(app.db, self.f.clients[1]))

    def test_analysis_request_is_kept_and_resumed(self):
        r = self.f.chat('Analiza las keywords de la campaña ' + F.SEARCH_NAME, F.down, F.down)
        self.assertEqual((r['completion'], self.task()['state'], self.task()['kind']), ('fallback', 'INTERRUPTED', 'report'))
        self.assertTrue(r['answer'].startswith('**Tu petición queda pendiente:** «Analiza las keywords'))
        done = self.f.chat('continúa', F.reply('Análisis terminado.'))
        self.assertIn('Análisis terminado.', done['answer'])
        self.assertIn('Analiza las keywords', self.f.context())
        self.assertEqual(self.task()['state'], 'DELIVERED')


if __name__ == '__main__':
    unittest.main()
