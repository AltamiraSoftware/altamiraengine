import unittest
from unittest.mock import patch

from altamira.measurement import measurement_organic as org
from altamira.measurement import measurement_progress as progress
from altamira.measurement import measurement_plan as mp
from altamira.core import engine as e

CLIENT = {'id': 'demo', 'domain': 'example.com', 'ga4_property': '123',
          'gsc_site': 'sc-domain:example.com', 'landing_urls': ['https://example.com/contacto']}


class OrganicTests(unittest.TestCase):
    def test_numeric_unknown_not_zero(self):
        for value in (None, '', 'nan', 'inf', -1, True):
            self.assertIsNone(org._number(value))
        self.assertEqual(org._number('0'), 0)

    def test_gsc_only_exact_authorized_urls(self):
        raw = {'rows': [{'keys': ['https://example.com/contacto'], 'clicks': 5},
                        {'keys': ['https://example.com/private'], 'clicks': 100}]}
        with patch.object(mp, 'gsc_discovery', return_value={'state': 'MATCHED', 'configured': 'sc-domain:example.com'}), patch.object(org, '_request', return_value=raw):
            result = org.gsc_pages(CLIENT, ('2025-01-01', '2025-01-02'), org.approved_pages(CLIENT))
        self.assertEqual(list(result['rows']), ['https://example.com/contacto'])
        self.assertIsNone(result['rows']['https://example.com/contacto']['impressions'])

    def test_link_signal_never_certifies_identity(self):
        raw = {'metricHeaders': [{'name': n} for n in ('organicGoogleSearchClicks', 'organicGoogleSearchImpressions')],
               'rows': [{'metricValues': [{'value': '1'}, {'value': '3'}]}]}
        with patch.object(org, '_ga4', return_value=raw):
            result = org.native_link_signal(CLIENT, ('a','b'))
        self.assertEqual(result['state'], 'ACTIVE_LINK_SIGNAL')
        self.assertFalse(result['identity_verified'])
        with patch.object(org, '_ga4', return_value={}):
            self.assertEqual(org.native_link_signal(CLIENT, ('a','b'))['state'], 'UNKNOWN')

    def test_path_ambiguity_and_partial_reads(self):
        c = dict(CLIENT, landing_urls=['https://www.example.com/'])
        with patch.object(org, 'gsc_pages', side_effect=e.Problem('error')), patch.object(mp, 'web_stream', return_value={'state':'MATCHED', 'stream':'properties/123/dataStreams/456'}), patch.object(org, 'ga4_pages', return_value={'rows':{'/':{'sessions':10,'keyEvents':2}}}), patch.object(org, 'native_link_signal', return_value={'state':'UNKNOWN','identity_verified':False}):
            result = org.report(c, 10)
        self.assertEqual(result['gsc']['state'], 'UNAVAILABLE')
        self.assertTrue(all(x['ga4'] is None and x['comparison'] == 'AMBIGUOUS_PATH' for x in result['pages']))

    def test_ga4_filters_stream_and_google_organic(self):
        raw = {'dimensionHeaders':[{'name':'landingPage'}], 'metricHeaders':[{'name':'sessions'},{'name':'keyEvents'}],
               'rows':[{'dimensionValues':[{'value':'/contacto'}], 'metricValues':[{'value':'7'},{'value':'1'}]}]}
        with patch.object(org, '_ga4', return_value=raw) as req:
            result = org.ga4_pages(CLIENT, ('a','b'), ['/contacto'], {'stream':'properties/123/dataStreams/456'})
        self.assertEqual(result['rows']['/contacto']['sessions'], 7)
        self.assertIn('streamId', str(req.call_args))
        self.assertIn('456', str(req.call_args))
        self.assertIn('organic', str(req.call_args))

    def test_progress_does_not_certify_commercial_leads(self):
        plan = {'id':'p', 'plan':{'events':[{'id':'generate_lead'}]}}
        with patch.dict('os.environ', {'DEMO_ADS_CUSTOMER_ID':'1234567890'}):
            evidence = {'scope':mp.scope(CLIENT), 'inventory':{}, 'ads_conversions':{'state':'READ','data':[]}}
            out = progress.from_evidence(CLIENT, plan, evidence)['events'][0]
        self.assertEqual(out['runtime'], 'NOT_TESTED')
        self.assertEqual(out['business_conversion'], 'NOT_CERTIFIED')
        self.assertEqual(out['ads_state'], 'NOT_OBSERVED')
        self.assertIn('lead_form_success', out['web_contract'])
