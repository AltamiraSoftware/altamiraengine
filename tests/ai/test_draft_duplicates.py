"""Equivalent drafts are revised or kept on purpose, never piled up."""
import unittest

from altamira.ads import draft_match
from tests.support import launch_fixture as F
from tests.support.campaign_case import SAVE, Case


class Duplicates(Case):
    def saved(self):
        return self.design(SAVE)['plans'][0]

    def test_same_campaign_is_not_saved_twice(self):
        first = self.saved()
        r = self.design(SAVE, F.outline(name='Otro nombre'))
        self.assertEqual((r['plans'], [d['id'] for d in self.pending()]), ([], [first]))
        self.assertIn(first, r['answer'])

    def test_equivalent_campaign_offers_a_revision(self):
        first = self.saved()
        r = self.design(SAVE, F.outline(monthly_budget=180))
        self.assertEqual((self.task()['state'], len(self.pending())), ('NEEDS_DECISION', 1))
        self.assertIn('«actualiza el existente»', r['answer'])
        new = self.f.chat('Actualiza el existente')['plans'][0]
        self.assertEqual([d['id'] for d in self.pending()], [new])
        self.assertEqual((self.plan(new)['revision_of'], self.plan(new)['monthly_budget']), (first, '180'))

    def test_operator_may_keep_both(self):
        self.saved()
        self.design(SAVE, F.outline(monthly_budget=180))
        self.assertEqual(len(self.f.chat('Guárdalo como nuevo')['plans']), 1)
        self.assertEqual(len(self.pending()), 2)

    def test_equivalent_change_proposal_offers_a_revision(self):
        ask = 'Prepara y guarda un borrador para la campaña ' + F.SEARCH_NAME + ' con keywords del grupo Infantil'
        def propose(match):
            args = F.keyword_plan()
            args['plan']['actions'][0].update(match=match)
            return F.reply(calls=[F.call('propose_changes', args)])
        first = self.f.chat(ask, propose('PHRASE'), F.reply('Listo.'))['changes'][0]
        r = self.f.chat(ask, propose('EXACT'), F.reply('Listo.'))
        self.assertEqual((r['changes'], len(self.pending())), ([], 1))
        self.assertIn('Ya tienes un borrador muy parecido', r['answer'])
        self.assertIn(first, r['answer'])
        new = self.f.chat('Actualiza el existente')['changes'][0]
        self.assertEqual([d['id'] for d in self.pending()], [new])

    def test_meaning_not_wording(self):
        def plan(*words, **extra):
            return {'monthly_budget': '10', 'max_cpc': '1', 'landing': 'https://example.com/', 'groups': [{'keywords': [{'text': w, 'match': 'PHRASE'} for w in words], 'headlines': ['a'], 'descriptions': ['b']}], **extra}
        self.assertEqual(draft_match.compare(plan('psicólogo infantil Madrid'), plan('psicologos infantiles en madrid')), None)
        self.assertEqual(draft_match.compare(plan('psicólogo infantil Madrid'), plan('madrid psicologos infantil')), 'SAME')
        self.assertEqual(draft_match.compare(plan('a1 uno', 'b2 dos'), plan('a1 uno', 'c3 tres', 'b2 dos')), 'EQUIVALENT')
        self.assertIsNone(draft_match.compare(plan('a1 uno'), plan('b2 dos')))


if __name__ == '__main__':
    unittest.main()
