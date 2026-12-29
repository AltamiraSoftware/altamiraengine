import unittest

from altamira.measurement import measurement_certification as cert

SCOPE = {'customer': '1234567890', 'ga4_property': '99'}
ACTION = {'event_name': 'generate_lead', 'property_id': '99', 'owner_customer': 'customers/1234567890',
          'resource_name': 'customers/1234567890/conversionActions/7', 'status': 'ENABLED',
          'primary_for_goal': True, 'category': 'SUBMIT_LEAD_FORM'}
ROW = {'event': 'generate_lead', 'classification': 'MACRO', 'gtm': 'CONFIGURED_STATIC',
       'observed_count': 17, 'ga4_key_event': True, 'alternatives': []}


def fixture():
    return {
        'read_at': '2026-12-27T20:00:00Z',
        'ga4_stream': {'state': 'READ', 'data': {'state': 'MATCHED'}},
        'ads_conversions': {'state': 'READ', 'data': [dict(ACTION)]},
        'ads_link': {'state': 'READ', 'data': {'status': 'direct_link_found', 'adsPersonalizationEnabled': False}},
        'auto_tagging': {'state': 'READ', 'data': {'enabled': True}},
        'gsc': {'state': 'READ', 'data': {'state': 'MATCHED'}},
        'inventory': {
            'gtm': {'published': {'version': '2', 'truncated': False}},
            'ga4': {
                'key_events': {'status': 'rows', 'truncated': False},
                'observed': {'status': 'rows', 'possibly_truncated': False,
                             'row_count': 1, 'rows': [{'event': 'generate_lead', 'eventCount': 17}]},
            },
        },
    }


def statuses(checks):
    return {c['id']: c['status'] for c in checks}


class CertificationTests(unittest.TestCase):
    def test_even_perfect_static_inventory_is_not_certification(self):
        report = cert.assessment(SCOPE, fixture(), [ROW])
        self.assertEqual(report['status'], 'NOT_CERTIFIED')
        self.assertEqual(statuses(report['checks'])['consent'], 'NOT_TESTED')
        self.assertEqual(statuses(report['checks'])['gsc_link'], 'MANUAL_REQUIRED')
        s = statuses(report['events'][0]['checks'])
        self.assertEqual(s['gtm'], 'STATIC_MATCH')
        self.assertEqual(s['ga4_history'], 'OBSERVED_AGGREGATE')
        self.assertEqual(s['ga4_key'], 'STATIC_MATCH')
        self.assertEqual(s['ads_action'], 'STATIC_MATCH')
        for k in ('runtime', 'business', 'attribution', 'bidding'):
            self.assertEqual(s[k], 'NOT_TESTED')

    def test_owner_both_formats_and_exact_resource_scope(self):
        data = fixture()
        data['ads_conversions']['data'] += [
            {**ACTION, 'owner_customer': '9876543210'},
            {**ACTION, 'resource_name': 'customers/9876543210/conversionActions/7'},
            {**ACTION, 'property_id': '98'},
            {**ACTION, 'owner_customer': ''},
            {**ACTION, 'event_name': 'other'},
        ]
        self.assertEqual(cert.ads_matches(SCOPE, data, ROW['event']), [ACTION])
        data['ads_conversions']['data'][0]['owner_customer'] = SCOPE['customer']
        self.assertEqual(len(cert.ads_matches(SCOPE, data, ROW['event'])), 1)

    def test_incomplete_or_duplicate_inventory_blocks(self):
        data = fixture()
        data['inventory']['gtm']['published']['truncated'] = True
        data['inventory']['ga4']['key_events']['truncated'] = True
        data['inventory']['ga4']['observed']['possibly_truncated'] = True
        data['ads_conversions']['data'] += [{**ACTION, 'resource_name': 'customers/1234567890/conversionActions/8'}]
        s = statuses(cert.assessment(SCOPE, data, [ROW])['events'][0]['checks'])
        self.assertEqual(s['gtm'], 'REVIEW_REQUIRED')
        self.assertEqual(s['ga4_history'], 'UNAVAILABLE')
        self.assertEqual(s['ga4_key'], 'UNAVAILABLE')
        self.assertEqual(s['ads_action'], 'CONFLICT')
        data['ads_conversions']['data'] = [ACTION] * 200
        self.assertIsNone(cert.ads_matches(SCOPE, data, ROW['event']))

    def test_micro_primary_is_conflict_and_no_fake_business_certification(self):
        data = fixture()
        data['ads_conversions']['data'] = [{**ACTION, 'event_name': 'click_whatsapp'}]
        row = {**ROW, 'event': 'click_whatsapp', 'classification': 'MICRO', 'observed_count': None}
        s = statuses(cert.assessment(SCOPE, data, [row])['events'][0]['checks'])
        self.assertEqual(s['ads_action'], 'CONFLICT')
        self.assertEqual(s['ga4_key'], 'NOT_APPLICABLE')
        self.assertNotIn('business', s)

    def test_missing_event_distinct_from_zero_and_truncation(self):
        data = fixture()
        r = {**ROW, 'event': 'appointment_booked', 'observed_count': None}
        s = statuses(cert.assessment(SCOPE, data, [r])['events'][0]['checks'])
        self.assertEqual(s['ga4_history'], 'NOT_OBSERVED')
        data['inventory']['ga4']['observed']['row_count'] = 99
        s = statuses(cert.assessment(SCOPE, data, [r])['events'][0]['checks'])
        self.assertEqual(s['ga4_history'], 'UNAVAILABLE')
        data['inventory']['ga4']['observed'].update(row_count=1, rows=[{'event': r['event'], 'eventCount': 0}])
        s = statuses(cert.assessment(SCOPE, data, [{**r, 'observed_count': 0}])['events'][0]['checks'])
        self.assertEqual(s['ga4_history'], 'REPORTED_ZERO')

    def test_alternative_and_bad_ads_category_are_review_required(self):
        data = fixture()
        data['ads_conversions']['data'][0]['category'] = 'PAGE_VIEW'
        s = statuses(cert.assessment(SCOPE, data, [{**ROW, 'alternatives': ['form_submit']}])['events'][0]['checks'])
        self.assertEqual(s['gtm'], 'REVIEW_REQUIRED')
        self.assertEqual(s['ads_action'], 'REVIEW_REQUIRED')


if __name__ == '__main__':
    unittest.main()
