"""B3 GA4 observed-event -> candidate flow, with explicit operation separation."""
import copy
import os
import unittest
from unittest.mock import patch

from altamira.core import engine as e
from altamira.measurement import measurement as api
from altamira.measurement import measurement_changes as mc
from tests.support import measurement_fixtures as fx


def observed_with(*events):
    out = copy.deepcopy(fx.GA4_OBSERVED)
    out['rows'] = [{'dimensionValues': [{'value': name}], 'metricValues': [{'value': str(count)}, {'value': '0'}]}
                   for name, count in events]
    out['rowCount'] = len(out['rows'])
    return out


class CandidateUnit(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {'DANIELA_ADS_CUSTOMER_ID': fx.CID})
        self.env.start(); self.addCleanup(self.env.stop)
        self.token = patch.object(e, 'token', return_value='fixture')
        self.token.start(); self.addCleanup(self.token.stop)

    def test_non_lead_events_are_not_eligible(self):
        for event in ('page_view', 'click_whatsapp', 'form_submit_attempt'):
            out = mc.ga4_candidate(fx.CLIENT, event)
            self.assertEqual(out['state'], 'not_eligible')
            self.assertFalse(out['already_key'])

    def test_observed_event_becomes_candidate(self):
        with patch.object(api, 'get', side_effect=lambda url: fx.gtm_get(url)), \
             patch.object(e, 'request', side_effect=lambda *a, **k: observed_with(('generate_lead', 9))):
            out = mc.ga4_candidate(fx.CLIENT, 'generate_lead')
        self.assertEqual(out['state'], 'candidate')
        self.assertEqual(out['observed_count'], 9)
        self.assertEqual(out['required_scope'], ['analytics.edit'])
        self.assertEqual({o['key'] for o in out['operations']}, {'ga4_event_rule', 'web_delivery', 'ga4_key_event', 'ads_import'})

    def test_already_key_is_not_duplicated(self):
        keys = {'keyEvents': [{'name': 'properties/%s/keyEvents/1' % fx.PROPERTY, 'eventName': 'generate_lead'}]}
        with patch.object(api, 'get', side_effect=lambda url: keys if 'keyEvents' in url else fx.gtm_get(url)):
            out = mc.ga4_candidate(fx.CLIENT, 'generate_lead')
        self.assertEqual(out['state'], 'already_key')
        self.assertTrue(out['already_key'])

    def test_missing_evidence_is_pending(self):
        with patch.object(api, 'get', side_effect=lambda url: fx.gtm_get(url)), \
             patch.object(e, 'request', side_effect=lambda *a, **k: observed_with(('page_view', 5))):
            out = mc.ga4_candidate(fx.CLIENT, 'generate_lead')
        self.assertEqual(out['state'], 'pending_evidence')
        self.assertIsNone(out['observed_count'])

    def test_candidate_never_touches_ads(self):
        # Importing a conversion into Ads is out of scope here: the candidate must
        # never call the Ads API, even for an eligible observed event.
        with patch.object(api, 'get', side_effect=lambda url: fx.gtm_get(url)), \
             patch.object(e, 'request', side_effect=lambda *a, **k: observed_with(('generate_lead', 9))), \
             patch.object(e, 'ads', side_effect=AssertionError('candidate must not touch Ads')):
            out = mc.ga4_candidate(fx.CLIENT, 'generate_lead')
        self.assertEqual(out['state'], 'candidate')
        ads_note = next(o for o in out['operations'] if o['key'] == 'ads_import')
        self.assertIn('Fuera de alcance', ads_note['note'])


if __name__ == '__main__':
    unittest.main()
