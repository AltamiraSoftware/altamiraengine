"""Keyword coverage must separate totals from the sample the model saw."""
import unittest

from altamira.evidence import criterion_sample as cs
from altamira.evidence import evidence_flow as ef


def row(status, negative=False, text='k'):
    return {'adGroupCriterion': {'status': status, 'negative': negative, 'keyword': {'text': text, 'matchType': 'EXACT'}}}


class CriterionSample(unittest.TestCase):
    def test_states_and_level_are_separate_from_the_sample(self):
        rows = [row('ENABLED'), row('ENABLED'), row('ENABLED'), row('PAUSED'), row('ENABLED', negative=True)]
        meta = cs.keywords(rows, shown=2, limit=2, complete=True)
        self.assertEqual(meta['received'], 5)
        self.assertEqual(meta['positive_received'], 4)
        self.assertEqual(meta['group_negative_rows'], 1)
        self.assertEqual(meta['positive_states'], {'ENABLED': 3, 'PAUSED': 1, 'REMOVED': 0, 'UNKNOWN': 0})
        self.assertEqual(meta['shown'], 2)
        self.assertTrue(meta['preview_truncated'])
        line = cs.keyword_line(meta)
        self.assertIn('5 brutos', line)
        self.assertIn('positivas: 4', line)
        self.assertIn('muestra de positivas: 2 (truncada)', line)
        self.assertIn('ENABLED: 3', line)
        self.assertNotIn('Cobertura incompleta', line)

    def test_unknown_received_is_not_reported_as_zero(self):
        meta = cs.keywords(None, shown=0, limit=25, complete=False)
        self.assertIsNone(meta['received'])
        self.assertIn('no disponible', cs.keyword_line(meta))
        self.assertIn('Cobertura incompleta', cs.keyword_line(meta))

    def test_campaign_summary_uses_the_breakdown_not_the_raw_total(self):
        rows = [row('ENABLED'), row('ENABLED'), row('PAUSED')]
        meta = cs.keywords(rows, shown=1, limit=1, complete=True)
        flow = type('Flow', (), {'sources': {'ads_config:campaigns/1': {
            'data': {'campaign': {'id': '1', 'name': 'Campaña', 'status': 'ENABLED', 'biddingStrategyType': 'MANUAL_CPC',
                                  'primaryStatus': 'ELIGIBLE', 'primaryStatusReasons': ['NONE']},
                     'campaignBudget': {'amountMicros': '3140000'}},
            'scope': {'campaign': 'Campaña', 'campaign_id': '1'}, 'rows': 4,
            'coverage': {'groups': {'received': 2}, 'ads': {'received': 1}, 'keyword_config': {'received': 3},
                         'keyword_breakdown': meta}}}})()
        text = '\n'.join(ef.summary(flow))
        self.assertIn('muestra de positivas: 1 (truncada)', text)
        self.assertIn('positivas: 3', text)
        self.assertIn('Política: ELIGIBLE, NONE', text)


if __name__ == '__main__':
    unittest.main()
