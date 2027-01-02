"""A draft explains every keyword it actually contains; empty sections disappear."""
import unittest

from altamira.ads import sem_candidates as sc


def plan(**extra):
    return {'name': 'Prueba', 'negatives': ['yoga'],
            'groups': [{'name': 'Ansiedad', 'landing': 'https://example.invalid/a',
                        'keywords': [{'text': 'psicologo ansiedad madrid', 'match': 'PHRASE'},
                                     {'text': 'terapia ansiedad chamartin', 'match': 'EXACT'}],
                        'headlines': ['Psicóloga en Chamartín'], 'descriptions': ['Terapia para la ansiedad.']}], **extra}


class DraftLines(unittest.TestCase):
    def test_every_keyword_gets_a_line_even_without_provenance(self):
        used, left = sc.draft_lines(plan())
        self.assertEqual(len(used), 2)
        self.assertTrue(all('sin justificación registrada' in line for line in used), used)
        self.assertEqual(left, [])

    def test_keywords_without_a_group_are_not_invented(self):
        used, left = sc.draft_lines({'negatives': [], 'groups': []})
        self.assertEqual((used, left), ([], []))

    def test_negatives_carry_a_source_note(self):
        self.assertIn('no búsquedas observadas', sc.NEGATIVE_NOTE)
        self.assertIn('servicios ofrecidos', sc.NEGATIVE_NOTE)


if __name__ == '__main__':
    unittest.main()
