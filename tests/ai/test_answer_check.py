"""The four contradictions of the pilot, settled by data of the turn."""
import unittest

from altamira.ai import answer_check as ac
from tests.support import launch_fixture as F
from tests.support.campaign_case import Case

KNOWN = {'101': ('Infantojuvenil_Prueba', 'PAUSED'), '202': ('Video_Marca', 'ENABLED')}


class Check(unittest.TestCase):
    def fixes(self, text, **facts):
        return ac.contradictions(text, **{'known': KNOWN, **facts})

    def test_paused_campaign_described_as_active(self):
        self.assertEqual(self.fixes('La campaña Infantojuvenil_Prueba está activa y gasta poco.'), ['«Infantojuvenil_Prueba» está en pausa en Google Ads, no activa.'])
        self.assertEqual(self.fixes('Video_Marca está en pausa.'), ['«Video_Marca» está activa en Google Ads, no en pausa.'])
        self.assertEqual(self.fixes('La campaña está activa.', known={'101': KNOWN['101']}), ['«Infantojuvenil_Prueba» está en pausa en Google Ads, no activa.'])

    def test_true_or_undecidable_sentences_are_left_alone(self):
        for text in ('Infantojuvenil_Prueba está en pausa.', 'Infantojuvenil_Prueba no está activa.', 'Cuando Infantojuvenil_Prueba esté activa, revisa los términos.', 'La campaña está activa.', '¿Quieres que Infantojuvenil_Prueba quede activa?',
                     'Conviene dejar activa Infantojuvenil_Prueba.', 'Infantojuvenil_Prueba y Video_Marca están activas.', 'Infantojuvenil_Prueba tiene 2 grupos activos y está en pausa.'):
            self.assertEqual(self.fixes(text), [], text)

    def test_ads_measurement_and_sample(self):
        self.assertEqual(self.fixes('No hay anuncios en la propuesta.', ads=4), ['El diseño sí incluye anuncios: 4 RSA.'])
        self.assertEqual(self.fixes('No hay anuncios en la cuenta.'), [])
        self.assertEqual(len(self.fixes('No he podido consultar la medición.', measured=True)), 1)
        self.assertEqual(self.fixes('No he podido consultar la medición.'), [])
        self.assertEqual(self.fixes('No he podido consultar GA4.', measured=True), [])      # Ads goals read, GA4 not: the text is right
        self.assertEqual(self.fixes('He analizado todo el estudio.', sample=(25, 500)), ['El modelo ha visto 25 de 500 términos del estudio; los recuentos totales los calcula el motor.'])
        self.assertEqual(self.fixes('He analizado todo el estudio.', sample=(20, 20)), [])


class Chat(Case):
    def test_correction_comes_first_and_sources_are_listed(self):
        r = self.f.chat('Audita mi campaña Search Infantojuvenil_Prueba', F.reply('La campaña Infantojuvenil_Prueba está activa. No he podido consultar la medición.'))
        self.assertTrue(r['answer'].startswith('**Datos comprobados que corrigen el texto siguiente:**'), r['answer'][:300])
        self.assertIn('«Infantojuvenil_Prueba» está en pausa en Google Ads, no activa.', r['answer'])
        self.assertIn('sí se han consultado', r['answer'])
        self.assertIn('Medición «Infantojuvenil_Prueba»', r['answer'])

    def test_no_approval_section_without_draft_id(self):
        prose = 'Inventario leído.\n\n### Qué aprobar\n- Aprueba el cambio.\n\n### Límites\nFalta revisar una fuente.'
        result = self.f.chat('Audita mi campaña Search Infantojuvenil_Prueba', F.reply(prose))
        self.assertFalse(result['plans'] or result['changes'])
        self.assertNotIn('Qué aprobar', result['answer'])
        self.assertNotIn('Aprueba el cambio', result['answer'])
        self.assertIn('Falta revisar una fuente', result['answer'])
        self.assertIn('Qué aprobar', ac.grounded(prose, {}, saved=True))

    def test_repeated_approval_lines_say_it_once_and_cover_audit(self):
        prose = ('### Qué aprobar\n- Aprueba el diff A\n- Aprueba el diff B\n'
                 '## Aprobar la auditoría\n- Confirma el plan\n\n### Límites\nFalta una fuente.')
        out = ac.grounded(prose, {}, saved=False)
        self.assertEqual(out.count('No hay un borrador de este turno para revisar.'), 1, out)
        self.assertNotIn('Aprueba el diff', out)
        self.assertNotIn('Aprobar la auditoría', out)
        self.assertIn('Falta una fuente', out)

    def test_approval_variants_and_bold_numbered_items_are_removed_once(self):
        prose = ('## Qué aprobar\n**1. Aprueba el plan A**\n**2. Aprueba estos cambios**\n'
                 '- **Aprueba los ajustes** de puja\n\n### Límites\nFalta una fuente.')
        out = ac.grounded(prose, {}, saved=False)
        self.assertEqual(out.count('No hay un borrador de este turno para revisar.'), 1, out)
        for leaked in ('Aprueba el plan A', 'Aprueba estos cambios', 'Aprueba los ajustes', 'Qué aprobar'):
            self.assertNotIn(leaked, out)
        self.assertIn('Falta una fuente', out)

    def test_approval_bullets_without_heading_are_kept(self):
        prose = 'Recomendaciones:\n- Aprueba el plan A si quieres.'
        self.assertEqual(ac.grounded(prose, {}, saved=False), prose)

    def test_correct_text_gets_no_correction(self):
        r = self.f.chat('Audita mi campaña Search Infantojuvenil_Prueba', F.reply('La campaña Infantojuvenil_Prueba está en pausa.'))
        self.assertNotIn('Datos comprobados que corrigen', r['answer'])


if __name__ == '__main__':
    unittest.main()
