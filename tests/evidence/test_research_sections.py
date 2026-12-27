"""The engine reads the archive sections a request needs, without waiting for the model."""
import base64
import json
import unittest

from altamira.evidence import evidence_flow as flow
from altamira.evidence import research_archive as archive
from altamira.evidence import research_sections as sections
from altamira.evidence.context_service import ContextService
from altamira.web import app
from tests.support import launch_fixture as F

MASTER = {
    'business': {'domain': 'https://example.com/'}, 'provider': 'Semrush', 'obtained_at': '2026-11-30',
    'research_plan': {'phase_status': {'keywords': 'completed', 'serp': 'in_progress'}, 'pending_tasks': [{'task': 'Repetir SERP móvil', 'phase': 'serp'}, {'task': 'Revisar volumen', 'phase': 'keywords'}]},
    'keywords': [{'keyword': 'psicologo infantil madrid', 'volume': 170}],
    'competitors': [{'domain': 'rival' + str(i) + '.example', 'traffic': i} for i in range(12)] + [{'domain': 'centroinfantil.example', 'note': 'psicología infantil'}],
    'decisions': [{'decision': 'Separar infantil y adolescentes', 'channel': 'Ads'}],
    'landing_pages': [{'url': 'https://example.com/infantil', 'status': 'propuesta'}],
}


class Sections(unittest.TestCase):
    def setUp(self):
        self.f = F.Launch()
        self.addCleanup(self.f.close)

    def study(self, shared=True, **extra):
        raw = json.dumps({**MASTER, **extra}, ensure_ascii=False).encode()
        body = {'title': 'Estudio maestro', 'filename': 'maestro.json', 'data': base64.b64encode(raw).decode()}
        seen = archive.preview(app.db, self.f.c, body)
        return archive.commit(app.db, self.f.c, {**body, 'fingerprint': seen['fingerprint'], 'reviewed': True, 'shared': shared})

    def collect(self, text, goal=None):
        return sections.collect(ContextService(app.db, self.f.c), text, goal)[0]

    def test_kinds_follow_the_request(self):
        self.assertEqual(list(sections.wanted('¿Qué tareas quedan pendientes de la fase SERP del estudio?'))[:2], ['phase', 'task'])
        self.assertIn('competitor', sections.wanted(F.REQUEST, 'launch'))
        self.assertNotIn('source', sections.wanted(F.REQUEST, 'launch'))
        self.assertEqual(sections.wanted('Analiza mis anuncios'), {})
        self.assertEqual(sections.wanted('Hola'), {})

    def test_campaign_generator_receives_the_sections_with_citation(self):
        self.study()
        r = self.f.chat(F.REQUEST, F.compose(F.outline()), F.compose(F.ads()))
        evidence = json.loads(self.f.sent[0]['messages'][-1]['content'])['evidencia']['plan:research_sections']['data']
        self.assertEqual(evidence['decision'][0]['label'], 'Separar infantil y adolescentes')
        self.assertEqual(evidence['competitor'][0]['label'], 'centroinfantil.example')      # closest to the services first
        self.assertTrue(evidence['decision'][0]['reference']['evidence_id'].startswith('research:'))
        self.assertIn('Apartados del estudio consultados', r['answer'])
        self.assertIn('«Estudio maestro» v1 (2026-11-30)', r['answer'])

    def test_question_about_a_phase_is_answered_from_that_phase(self):
        self.study()
        r = self.f.chat('¿Qué tareas quedan pendientes de la fase SERP del estudio?', F.reply('Queda repetir la SERP móvil.'))
        sent = self.f.context()
        self.assertIn('Repetir SERP móvil', sent)
        self.assertNotIn('Revisar volumen', sent)
        self.assertEqual(len(self.f.sent), 1)
        self.assertIn('Estudio maestro', r['answer'])
        self.assertEqual(r['autonomous'], [])

    def test_missing_section_is_said_not_guessed(self):
        self.study()
        found = self.collect('¿Qué hipótesis tiene el estudio?')
        self.assertEqual((found['status'], found['pending']), ('NOT_FOUND', ['El estudio archivado no contiene hipótesis.']))

    def test_unshared_and_foreign_studies_stay_out(self):
        self.study(shared=False)
        self.assertIsNone(self.collect('¿Qué competidores tiene el estudio?'))
        self.assertIsNone(sections.collect(ContextService(app.db, self.f.clients[1]), '¿Qué competidores tiene el estudio?')[0])

    def test_size_is_bounded(self):
        self.study(competitors=[{'domain': 'rival' + str(i) + '.example', 'note': 'texto ' * 300} for i in range(40)])
        found = self.collect('¿Qué competidores tiene el estudio?')
        self.assertLess(len(json.dumps(found, ensure_ascii=False)), sections.CHARS + 3000)
        self.assertEqual(found['coverage']['competitor']['total'], 40)


if __name__ == '__main__':
    unittest.main()
