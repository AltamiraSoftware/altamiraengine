"""read_ads must state its own window and refuse mixed or future ranges."""
import unittest
from datetime import date, timedelta
from unittest.mock import patch

from altamira.core import engine as e

C = {'id': 'demo', 'name': 'Demo'}


class ReadAdsPeriod(unittest.TestCase):
    def test_default_window_is_explicit(self):
        with patch.object(e, 'report', return_value=[]) as report:
            out = e.read_ads(C, {'kind': 'campaigns', 'days': 7})
        start, end = out['start_date'], out['end_date']
        self.assertEqual(out['period'], [start, end])
        self.assertEqual(end, (date.today() - timedelta(days=1)).isoformat())
        self.assertEqual((date.fromisoformat(end) - date.fromisoformat(start)).days, 6)
        self.assertEqual(report.call_args.args[:3], (C, 'campaigns', 7))

    def test_explicit_range_is_inclusive_and_returned(self):
        end = (date.today() - timedelta(days=1)).isoformat()
        start = (date.today() - timedelta(days=8)).isoformat()
        with patch.object(e, 'report', return_value=[]):
            out = e.read_ads(C, {'kind': 'keywords', 'start_date': start, 'end_date': end})
        self.assertEqual((out['start_date'], out['end_date']), (start, end))

    def test_configuration_reports_carry_no_window(self):
        with patch.object(e, 'report', return_value=[]):
            out = e.read_ads(C, {'kind': 'account'})
        self.assertEqual((out['period'], out['start_date'], out['end_date']), (None, None, None))
        self.assertIn('Configuración actual', out['note'])

    def test_invalid_ranges_are_rejected(self):
        today = date.today().isoformat()
        for args in ({'kind': 'keywords', 'start_date': today, 'end_date': today},
                     {'kind': 'keywords', 'days': 7, 'start_date': '2026-01-01', 'end_date': '2026-01-08'},
                     {'kind': 'campaigns', 'start_date': '2026-01-01'},
                     {'kind': 'account', 'start_date': '2026-01-01', 'end_date': '2026-01-08'},
                     {'kind': 'campaigns', 'days': True}):
            with self.subTest(args=args), self.assertRaises(e.Problem):
                e.read_ads(C, args)


if __name__ == '__main__':
    unittest.main()
