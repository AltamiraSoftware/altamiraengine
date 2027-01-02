"""One explicit service catalogue drives both drafts and suggestions."""
import unittest

from altamira.ads import optimization as o, policy


def plan(terms=(), negatives=()):
    return {'negatives': list(negatives),
            'groups': [{'name': 'G', 'headlines': ['Psicóloga en Chamartín'], 'descriptions': ['Terapia psicológica.'],
                        'keywords': [{'text': t, 'match': 'PHRASE'} for t in terms]}]}


CLIENT = {'id': 'demo', 'sector': 'Psicología', 'services': ['Terapia de pareja', 'Ansiedad'],
          'approved_services': ['Terapia de pareja', 'Ansiedad'], 'excluded_services': ['Psicología infantil']}


class ServiceCatalogue(unittest.TestCase):
    def test_profile_exposes_both_lists_explicitly(self):
        got = o.profile(CLIENT)
        self.assertEqual(got['approved_services'], ['Terapia de pareja', 'Ansiedad'])
        self.assertEqual(got['excluded_services'], ['Psicología infantil'])
        # An explicit empty catalogue is empty: services are never re-inferred.
        self.assertEqual(o.profile({**CLIENT, 'approved_services': []})['approved_services'], [])
        # A bare string is one service, never split into characters.
        self.assertEqual(o.profile({**CLIENT, 'approved_services': 'Terapia de pareja'})['approved_services'], ['Terapia de pareja'])
        with self.assertRaises(Exception):
            o.profile({**CLIENT, 'excluded_services': 42})

    def test_measurement_warning_follows_the_real_state(self):
        from unittest.mock import patch
        with patch.object(o.mg, 'ready', return_value=False):
            self.assertIn('verificar la medición', o.profile(CLIENT)['lead_goal'])
            self.assertTrue(o.profile({'id': 'x', 'sector': 'Psicología'})['lead_goal'].endswith('; verificar la medición'))
        with patch.object(o.mg, 'ready', return_value=True):
            self.assertNotIn('verificar la medición', o.profile(CLIENT)['lead_goal'])

    def test_excluded_service_keyword_is_flagged_not_silently_proposed(self):
        notes = policy.draft_notes(plan(terms=['psicologia infantil madrid']), 'Psicología', approved=CLIENT['approved_services'], excluded=CLIENT['excluded_services'])
        self.assertTrue(any('servicio excluido' in n and 'infantil' in n.lower() for n in notes), notes)

    def test_negative_against_an_approved_service_is_flagged(self):
        notes = policy.draft_notes(plan(terms=['psicologo ansiedad madrid'], negatives=['terapia de pareja']), 'Psicología',
                                   approved=CLIENT['approved_services'], excluded=CLIENT['excluded_services'])
        self.assertTrue(any('negativa' in n and 'aprobado' in n for n in notes), notes)

    def test_partial_substring_is_not_a_service_match(self):
        notes = policy.draft_notes(plan(terms=['desparejar trafico']), 'Psicología', approved=['Terapia de pareja'], excluded=['Psicología infantil'])
        self.assertFalse(any('servicio excluido' in n or 'servicio aprobado' in n for n in notes), notes)
        notes = policy.draft_notes(plan(negatives=['desparejar']), 'Psicología', approved=['Terapia de pareja'], excluded=[])
        self.assertFalse(any('servicio aprobado' in n for n in notes), notes)

    def test_no_false_positive_for_unrelated_terms(self):
        notes = policy.draft_notes({'negatives': ['yoga'], 'groups': [{'headlines': ['Hola'], 'descriptions': ['Texto'], 'keywords': [{'text': 'panaderia', 'match': 'EXACT'}]}]},
                                   'Panadería', approved=CLIENT['approved_services'], excluded=CLIENT['excluded_services'])
        self.assertEqual(notes, [])


if __name__ == '__main__':
    unittest.main()
