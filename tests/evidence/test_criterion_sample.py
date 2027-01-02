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
        self.assertEqual(meta['positive_states'], {'ENABLED': 3, 'PAUSED': 1, 'REMOVED': None, 'UNKNOWN': 0})
        self.assertEqual(meta['shown'], 2)
        self.assertTrue(meta['preview_truncated'])
        line = cs.keyword_line(meta)
        self.assertIn('5 brutos', line)
        self.assertIn('positivas: 4', line)
        self.assertIn('muestra de positivas: 2 (truncada)', line)
        self.assertIn('ENABLED: 3', line)
        self.assertIn('retiradas no observadas', line)
        self.assertNotIn('Cobertura incompleta', line)

    def test_unknown_received_is_not_reported_as_zero(self):
        meta = cs.keywords(None, shown=0, limit=25, complete=False)
        self.assertIsNone(meta['received'])
        self.assertIn('no disponible', cs.keyword_line(meta))
        self.assertIn('Cobertura incompleta', cs.keyword_line(meta))

    def test_campaign_summary_uses_the_breakdown_not_the_raw_total(self):
        rows = [row('ENABLED'), row('ENABLED'), row('PAUSED')]
        meta = cs.keywords(rows, shown=1, limit=1, complete=True)
        sources = {
            'ads_config:campaigns/1': {
                'data': {'campaign': {'id': '1', 'name': 'Campaña', 'status': 'ENABLED', 'biddingStrategyType': 'MANUAL_CPC',
                                      'primaryStatus': 'ELIGIBLE', 'primaryStatusReasons': ['NONE']},
                         'campaignBudget': {'amountMicros': '3140000'}},
                'scope': {'campaign': 'Campaña', 'campaign_id': '1'}, 'rows': 4,
                'coverage': {'groups': {'received': 2}, 'ads': {'received': 1}, 'keyword_config': {'received': 3},
                             'keyword_breakdown': meta}},
            'ads_negatives:campaigns/1': {
                'data': {'conflicts': [], 'conflict_count': 0},
                'scope': {'campaign': 'Campaña', 'campaign_id': '1'}, 'rows': 68,
                'coverage': {'campaign_rows': 64, 'shared_rows': 4, 'rows_analyzed': 68}},
        }
        flow = type('Flow', (), {'sources': sources})()
        text = '\n'.join(ef.summary(flow))
        self.assertIn('muestra de positivas: 1 (truncada)', text)
        self.assertIn('positivas: 3', text)
        self.assertIn('Política: ELIGIBLE, NONE', text)
        # 68 total is 64 campaign + 4 shared: never one unexplained number.
        self.assertIn('campaña: 64, lista compartida: 4', text)
        self.assertIn('68 filas leídas', text)


if __name__ == '__main__':
    unittest.main()
