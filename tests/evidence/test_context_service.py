"""Synthetic SQLite/CSV tests: no app import, network, or real credentials."""
from contextlib import closing
import csv
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from altamira.core import engine as e
from altamira.evidence.context_service import ContextService, TOOLS, _matches, sanitize


SCHEMA = '''
CREATE TABLE plans(id TEXT PRIMARY KEY, client TEXT NOT NULL, payload TEXT NOT NULL,
 status TEXT NOT NULL, created TEXT NOT NULL, result TEXT);
CREATE TABLE work_items(id TEXT PRIMARY KEY, client TEXT NOT NULL, kind TEXT NOT NULL,
 payload TEXT NOT NULL, status TEXT NOT NULL, created TEXT NOT NULL, result TEXT);
CREATE TABLE audit(id INTEGER PRIMARY KEY, client TEXT, action TEXT, detail TEXT, created TEXT);
CREATE TABLE auto_grants(id TEXT PRIMARY KEY, client TEXT NOT NULL, customer TEXT NOT NULL,
 target TEXT NOT NULL, action TEXT NOT NULL, max_daily TEXT NOT NULL, expires TEXT NOT NULL,
 status TEXT NOT NULL, used TEXT);
'''


class ContextTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / 'research').mkdir()
        self.path = self.root / 'fixture.sqlite3'
        self.accounts = {'ALPHA_ADS_CUSTOMER_ID': '111-111-1111',
                         'BETA_ADS_CUSTOMER_ID': '2222222222',
                         'GAMMA_ADS_CUSTOMER_ID': '3333333333'}
        self.addCleanup(patch.stopall)
        patch.object(e, 'env', side_effect=lambda key: self.accounts.get(key, '')).start()
        patch.object(e, 'ROOT', self.root).start()
        # Any accidental remote reads/mutations fail immediately.
        for method in ('request', 'customer', 'research', 'ads', 'token'):
            patch.object(e, method, side_effect=AssertionError('remote/credential access forbidden')).start()
        with closing(self.db()) as conn,conn:
            conn.executescript(SCHEMA)
        for cid, account in [('alpha', '1111111111'), ('beta', '2222222222'), ('gamma', '3333333333')]:
            self.insert('work_items', cid + '-dx', cid, self.diagnosis(cid),
                        account, kind='diagnosis', status='COMPLETE')
            self.insert('plans', cid + '-plan', cid, {'name': cid + ' private'}, account)
            self.insert('work_items', cid + '-work', cid,
                        {'title': cid, 'actions': [{'type': 'pause_campaign', 'campaign_id': '5'}]},
                        account, result={'message': 'validated, not applied', 'fingerprint': 'private'})
            with closing(self.db()) as conn,conn:
                conn.execute('INSERT INTO auto_grants VALUES(?,?,?,?,?,?,?,?,NULL)',
                             (cid + '-grant', cid, account, 'campaigns/5', 'enable_campaign',
                              '2.00', '2027-01-01T00:00:00+00:00', 'ACTIVE'))
                conn.execute('INSERT INTO audit(client,action,detail,created) VALUES(?,?,?,?)',
                             (cid, 'attempt', 'UNSAFE_AUDIT Person person@example.invalid', '2026-12-20'))
        self.service = self.new_service()

    def db(self):
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        self.addCleanup(conn.close)
        return conn

    def new_service(self, cid='alpha'):
        return ContextService(self.db, {'id': cid, 'name': cid, 'domain': cid + '.invalid',
                                       'strategy_notes': 'contact me at person@example.invalid'})

    def diagnosis(self, cid):
        rows = [{'campaign': {'id': '5', 'name': cid}, 'adGroup': {'id': str(n % 2)},
                 'adGroupAd': {'ad': {'id': str(n)}},
                 'segments': {'date': '2026-12-10', 'conversionAction': 'actions/7'},
                 'metrics': {'clicks': n}} for n in range(63)]
        return {'period': ['2026-12-01', '2026-12-15'],
                'generated_at': '2026-12-16T13:14:15+00:00',
                'current': {'clicks': 123, 'cost': 45.25},
                'flags': [{'message': 'flag ' + str(n)} for n in range(12)],
                'data': {'campaign_performance': rows,
                         'term_performance': [{'searchTermView': {'searchTerm': 'PRIVATE_QUERY'}}],
                         'unknown': [{'secret': 'UNKNOWN'}]},
                'candidates': [{'keyword': 'candidate ' + str(n)} for n in range(30)]}

    def insert(self, table, ident, client, payload, account='1111111111',
               kind='optimization', status='VALIDATED', result=None, created='2026-12-20T12:00:00+00:00'):
        payload = dict(payload)
        if account is not None:
            payload['_context_customer'] = account
        fields = [ident, client]
        if table == 'work_items':
            fields.append(kind)
        fields += [json.dumps(payload), status, created, json.dumps(result) if result else None]
        with closing(self.db()) as conn,conn:
            conn.execute('INSERT INTO ' + table + ' VALUES(' + ','.join('?' for _ in fields) + ')', fields)

    def test_summary_contract_small_saved_and_restart(self):
        result = self.service.summary()
        self.assertEqual(result['latest_diagnosis']['id'], 'alpha-dx')
        self.assertEqual(result['latest_diagnosis']['period'], ['2026-12-01', '2026-12-15'])
        self.assertEqual(result['latest_diagnosis']['generated_at'], '2026-12-16T13:14:15+00:00')
        self.assertEqual(result['pending_proposals']['total'], 2)
        self.assertEqual(result, self.new_service().summary())
        self.assertEqual(len(result['references']), 3)
        self.assertLess(len(json.dumps(result)), 7000)
        self.assertNotIn('UNSAFE_AUDIT', json.dumps(result))
        self.assertNotIn('PRIVATE_QUERY', json.dumps(result))
        self.assertIn('saved_not_live', json.dumps(result))

    def test_empty_summary(self):
        result = self.new_service('empty').summary()
        self.assertIsNone(result['latest_diagnosis'])
        self.assertEqual(result['pending_proposals']['total'], 0)

    def test_dataset_all_pages_and_offset(self):
        args = {'diagnosis_id': 'alpha-dx', 'dataset': 'campaign_performance', 'limit': 25}
        ids, cursor = [], 0
        while cursor is not None:
            page = self.service.query('get_diagnosis', {**args, 'cursor': cursor})['rows']
            self.assertEqual(page['total'], 63)
            self.assertLessEqual(len(page['items']), 25)
            ids.extend(r['adGroupAd']['ad']['id'] for r in page['items'])
            cursor = page['next_cursor']
        self.assertEqual(ids, [str(n) for n in range(63)])
        offset = self.service.query('get_diagnosis', {**args, 'offset': 25})['rows']
        self.assertEqual(offset['items'][0]['adGroupAd']['ad']['id'], '25')

    def test_filters_ids_action_and_dates(self):
        args = {'diagnosis_id': 'alpha-dx', 'dataset': 'campaign_performance',
                'campaign_id': '5', 'group_id': '1', 'ad_id': '3', 'action': 'actions/7',
                'start': '2026-12-09', 'end': '2026-12-11'}
        self.assertEqual(self.service.query('get_diagnosis', args)['rows']['total'], 1)
        self.assertEqual(self.service.query('get_diagnosis', {**args, 'campaign_id': 'bad'})['rows']['total'], 0)
        self.assertEqual(self.service.query('get_diagnosis', {**args, 'end': '2026-12-09'})['rows']['total'], 0)

    def test_three_clients_cannot_mix(self):
        for client in ('alpha', 'beta', 'gamma'):
            service = self.new_service(client)
            self.assertEqual(service.summary()['latest_diagnosis']['id'], client + '-dx')
            for other in {'alpha', 'beta', 'gamma'} - {client}:
                for name, args in [('get_diagnosis', {'diagnosis_id': other + '-dx'}),
                                   ('get_proposal', {'proposal_id': other + '-work'}),
                                   ('get_execution_result', {'proposal_id': other + '-plan'})]:
                    with self.assertRaises(e.Problem):
                        service.query(name, args)
            grants = service.query('list_delegations')['items']
            self.assertEqual([r['id'] for r in grants], [client + '-grant'])

    def test_account_change_and_legacy_fail_closed(self):
        self.insert('work_items', 'legacy', 'alpha', self.diagnosis('old'), None, kind='diagnosis')
        self.insert('plans', 'legacy-plan', 'alpha', {}, None)
        self.insert('plans', 'other-account', 'alpha', {}, '9999999999')
        self.assertEqual(self.service.summary()['legacy_excluded'], 2)
        for ident in ('legacy-plan', 'other-account'):
            with self.assertRaises(e.Problem):
                self.service.query('get_proposal', {'proposal_id': ident})
        self.accounts['ALPHA_ADS_CUSTOMER_ID'] = '9999999999'
        self.assertIsNone(self.service.summary()['latest_diagnosis'])
        self.assertEqual(self.service.query('list_proposals')['items'][0]['id'], 'other-account')
        self.assertEqual(self.service.query('list_delegations')['total'], 0)
        self.assertEqual(self.new_service().summary(), self.service.summary())

    def test_no_account_allows_only_unbound_records(self):
        self.accounts['ALPHA_ADS_CUSTOMER_ID'] = ''
        self.insert('plans', 'legacy', 'alpha', {}, None)
        self.insert('plans', 'explicit-empty', 'alpha', {}, '')
        page = self.service.query('list_proposals')
        self.assertEqual({r['id'] for r in page['items']}, {'legacy', 'explicit-empty'})

    def test_proposal_kind_status_date_filters_and_execution_not_assumed(self):
        page = self.service.query('list_proposals', {'kind': 'work', 'status': 'VALIDATED',
                                                   'start': '2026-12-20', 'end': '2026-12-20',
                                                   'action': 'pause_campaign', 'campaign_id': '5'})
        self.assertEqual([r['id'] for r in page['items']], ['alpha-work'])
        for ident, kind in [('alpha-plan', 'plans'), ('alpha-work', 'work')]:
            record = self.service.query('get_proposal', {'proposal_id': ident, 'kind': kind})
            self.assertEqual(record['status'], 'VALIDATED')
            execution = self.service.query('get_execution_result', {'proposal_id': ident})
            self.assertEqual(execution['status'], 'VALIDATED')
            self.assertNotIn('applied', execution)
            self.assertNotIn('fingerprint', json.dumps(execution))
        with self.assertRaises(e.Problem):
            self.service.query('get_proposal', {'proposal_id': 'alpha-work', 'kind': 'plans'})

    def test_results_sanitized_and_large_arrays_paged(self):
        self.insert('plans', 'result', 'alpha', {'groups': [{'name': str(n)} for n in range(35)]},
                    result={'response': {'email': 'hidden@example.invalid',
                                         'text': 'Bearer do-not-send +34 612 345 678',
                                         'detail': 'PRIVATE_DETAIL'},
                            'checks': [{'verified': False} for _ in range(34)]})
        result = self.service.query('get_proposal', {'proposal_id': 'result', 'limit': 25})
        self.assertEqual(result['payload']['groups']['total'], 35)
        self.assertEqual(len(result['payload']['groups']['items']), 25)
        self.assertEqual(result['result']['checks']['total'], 34)
        raw = json.dumps(result)
        for text in ('hidden@example.invalid', 'do-not-send', '612 345 678', 'PRIVATE_DETAIL'):
            self.assertNotIn(text, raw)
        self.assertFalse(result['result']['checks']['items'][0]['verified'])

    def test_recursive_sanitization(self):
        value = {'access_token': 'x', 'api-key': 'x', 'nested': [
            {'term_performance': ['x'], 'searchTermView': 'x', 'search_term_view': 'x',
             'text': 'Email user@example.invalid phone +34 612 345 678 Bearer abc.xyz',
             'note': 'api_key=xyz secret=hidden', 'metrics': {'cost': 12.5}}]}
        result = sanitize(value)
        self.assertEqual(result['nested'][0]['metrics']['cost'], 12.5)
        for text in ('user@example.invalid', '612 345 678', 'abc.xyz', 'xyz', 'hidden',
                     'term_performance', 'searchTermView', 'search_term_view', 'access_token'):
            self.assertNotIn(text, json.dumps(result))

    def test_research_whitelist_filter_pagination_and_restart(self):
        with (self.root / 'research' / 'alpha.csv').open('w', newline='') as stream:
            writer = csv.DictWriter(stream, fieldnames=['keyword', 'cluster', 'priority', 'date',
                                                        'extra', 'password', 'unknown'])
            writer.writeheader()
            for n in range(31):
                writer.writerow({'keyword': 'service ' + str(n), 'cluster': 'local', 'priority': 'P1',
                                 'date': '2026-12-01', 'extra': 'SENSITIVE_EXTRA',
                                 'unknown': 'UNKNOWN_COLUMN', 'password': 'PRIVATE_PASSWORD'})
        args = {'query': 'service', 'cluster': 'LOCAL', 'priority': 'P1', 'limit': 25}
        first = self.service.query('search_research', args)
        self.assertEqual(first['total'], 31)
        self.assertTrue(first['available'])
        second = self.new_service().query('search_research', {**args, 'cursor': first['next_cursor']})
        self.assertEqual(len(second['items']), 6)
        self.assertIsNone(second['next_cursor'])
        self.assertTrue(self.service.summary()['research']['available'])
        for text in ('SENSITIVE_EXTRA', 'UNKNOWN_COLUMN', 'PRIVATE_PASSWORD'):
            self.assertNotIn(text, json.dumps(first))
        self.assertFalse(self.new_service('beta').query('search_research')['available'])

    def test_missing_dataset_is_not_zero_evidence(self):
        result = self.service.query('get_diagnosis', {'diagnosis_id': 'alpha-dx', 'dataset': 'daily'})
        self.assertFalse(result['available'])
        summary = self.service.query('get_diagnosis', {'diagnosis_id': 'alpha-dx'})
        self.assertEqual(summary['candidates']['total'], 30)
        self.assertNotIn('data', summary)
        self.assertNotIn('term_performance', summary['datasets'])

    def test_all_invalid_queries_rejected(self):
        for name, args in [('unknown', {}), ('list_saved_diagnoses', {'limit': 26}),
                           ('list_proposals', {'limit': True}), ('list_proposals', {'offset': -1}),
                           ('list_proposals', {'limit': '25'}),
                           ('list_proposals', {'cursor': 1, 'offset': 2}),
                           ('list_proposals', {'kind': 'audit'}),
                           ('list_proposals', {'start': '2026-12-30', 'end': '2026-01-01'}),
                           ('list_saved_diagnoses', {'start': 'yesterday'}),
                           ('get_proposal', {}), ('get_proposal', {'proposal_id': ''}),
                           ('get_client_context', {'client': 'beta'}),
                           ('get_diagnosis', {'diagnosis_id': 'alpha-dx', 'dataset': 'term_performance'}),
                           ('get_diagnosis', {'diagnosis_id': 'alpha-dx', 'dataset': 'searchTermView'}),
                           ('get_diagnosis', {'diagnosis_id': 'alpha-dx', 'dataset': 'unknown'})]:
            with self.subTest(name=name, args=args), self.assertRaises(e.Problem):
                self.service.query(name, args)

    def test_numeric_ids_preserved_but_contact_text_redacted(self):
        value = {'id': '123456789012', 'campaign_id': '123456789012',
                 'target': 'customers/1111111111/campaigns/123456789012',
                 'text': 'Call 612345678 or user@example.invalid'}
        result = sanitize(value)
        self.assertEqual(result['id'], value['id'])
        self.assertEqual(result['campaign_id'], value['campaign_id'])
        self.assertEqual(result['target'], value['target'])
        self.assertNotIn('612345678', result['text'])
        self.assertNotIn('user@example.invalid', result['text'])

    def test_gtm_profile_ids_preserved_only_as_typed_numeric_values(self):
        profile = {'gtm_account': '123456789012', 'gtm_container': '9876543210'}
        self.assertEqual(sanitize({'profile': profile}), {'profile': profile})
        for key in profile:
            self.assertIn('[REDACTED_PHONE]', sanitize({key: 'llamar +34 612 345 678'})[key])
            self.assertIn('[REDACTED_PHONE]', sanitize({key + '_note': profile[key]})[key + '_note'])

    def test_customer_and_ga4_ids_only_preserved_in_technical_fields(self):
        value = {'customer_id': '1111111111', 'customerId': '2222222222',
                 'customer': '3333333333', 'ga4_property': '123456789012',
                 'ga4PropertyId': 'properties/123456789012',
                 'text': '1111111111 123456789012 properties/123456789012',
                 'other': '123456789012', 'ga4_property_bad': '123456789012'}
        result = sanitize(value)
        for key in ('customer_id', 'customerId', 'customer', 'ga4_property', 'ga4PropertyId'):
            self.assertEqual(result[key], value[key])
        for key in ('text', 'other', 'ga4_property_bad'):
            self.assertNotIn('123456789012', result[key])
            self.assertNotIn('1111111111', result[key])
        self.assertNotIn('612345678', sanitize({'customer_id': 'Call 612345678'})['customer_id'])

    def test_valid_resources_survive_in_free_text_without_bypassing_redaction(self):
        resources = [
            'customers/1111111111/campaigns/123456789012',
            'customers/1111111111/adGroups/234567890123',
            'customers/1111111111/adGroupAds/234567890123~345678901234',
            'customers/1111111111/adGroupCriteria/234567890123~456789012345',
            'customers/1111111111/campaignCriteria/123456789012~456789012345',
            'customers/1111111111/conversionActions/456789012345',
            'campaigns/123456789012', 'adGroups/234567890123',
            'adGroupAds/234567890123~345678901234', 'actions/456789012345']
        for resource in resources:
            with self.subTest(resource=resource):
                result = sanitize({'message': resource + ' Call +34 612 345 678 '
                                   'user@example.invalid Bearer abc.xyz secret=hidden',
                                   'target': resource, 'resourceName': resource})
                self.assertIn(resource, result['message'])
                self.assertEqual(result['target'], resource)
                self.assertEqual(result['resourceName'], resource)
                for private in ('612 345 678', 'user@example.invalid', 'abc.xyz', 'hidden'):
                    self.assertNotIn(private, json.dumps(result))
                self.assertEqual(sanitize(result), result)
        credential = 'customers/1111111111/campaigns/123456789012'
        self.assertNotIn(credential, sanitize('Bearer ' + credential))
        self.assertNotIn(credential, sanitize('secret=' + credential))
        for malformed in ('customers/123/campaigns/123456789012',
                          'customers/1111111111/campaigns/123456789012~345678901234',
                          'customers/1111111111/adGroupAds/123456789012',
                          'customers/1111111111/unknown/123456789012'):
            with self.subTest(malformed=malformed):
                self.assertNotIn('123456789012', sanitize(malformed))

    def test_embedded_urls_minimized_in_every_field_and_key(self):
        url = 'https://alice:privatepass@example.invalid/path?opaque=PRIVATE_QUERY#PRIVATE_FRAGMENT'
        result = sanitize({'arbitrary': ['See ' + url], url: url,
                           'relative': '//alice:privatepass@example.invalid/path?q=PRIVATE_QUERY#PRIVATE_FRAGMENT',
                           'malformed': 'https://[broken?q=PRIVATE_QUERY#PRIVATE_FRAGMENT'})
        clean = 'https://example.invalid/path'
        self.assertEqual(result['arbitrary'], ['See ' + clean])
        self.assertEqual(result[clean], clean)
        self.assertEqual(result['relative'], '//example.invalid/path')
        self.assertEqual(result['malformed'], '[REDACTED_URL]')
        for private in ('alice', 'privatepass', 'PRIVATE_QUERY', 'PRIVATE_FRAGMENT'):
            self.assertNotIn(private, json.dumps(result))
        self.assertEqual(sanitize(result), result)

    def test_landing_research_and_profile_urls_minimized_at_query_boundary(self):
        url = 'https://alice:privatepass@example.invalid/service?opaque=PRIVATE_QUERY#PRIVATE_FRAGMENT'
        clean = 'https://example.invalid/service'
        self.insert('work_items', 'landing-dx', 'alpha',
                    {'data': {'landing': [{'landingPageView': {'unexpandedFinalUrl': url},
                                          'note': 'See ' + url}]}}, kind='diagnosis')
        page = self.service.query('get_diagnosis', {'diagnosis_id': 'landing-dx', 'dataset': 'landing'})
        self.assertEqual(page['rows']['items'][0]['landingPageView']['unexpandedFinalUrl'], clean)
        with (self.root / 'research' / 'alpha.csv').open('w', newline='') as stream:
            writer = csv.DictWriter(stream, fieldnames=['keyword', 'landing', 'source'])
            writer.writeheader()
            writer.writerow({'keyword': 'service', 'landing': url, 'source': 'See ' + url})
        research = self.service.query('search_research')
        self.assertEqual(research['items'][0]['landing'], clean)
        self.assertEqual(research['items'][0]['source'], 'See ' + clean)
        self.service.c.update({'landing_urls': [url], 'gsc_site': url,
                               'strategy_notes': 'See ' + url, 'ga4_property': '123456789012'})
        profile = self.service.query('get_client_context')['profile']
        self.assertEqual(profile['landing_urls'], [clean])
        self.assertEqual(profile['gsc_site'], clean)
        self.assertEqual(profile['notes'], 'See ' + clean)
        self.assertEqual(profile['ga4_property'], '123456789012')
        for private in ('alice', 'privatepass', 'PRIVATE_QUERY', 'PRIVATE_FRAGMENT'):
            self.assertNotIn(private, json.dumps([page, research, profile]))

    def test_target_filters_are_exact_and_resource_type_specific(self):
        cases = [
            ('campaigns/123456789012', {'campaign_id': '123456789012'}),
            ('adGroups/234567890123', {'group_id': '234567890123'}),
            ('adGroupAds/234567890123~345678901234',
             {'group_id': '234567890123', 'ad_id': '345678901234'})]
        for suffix, expected in cases:
            for prefix in ('', 'customers/1111111111/'):
                row = {'type': 'pause', 'target': prefix + suffix}
                with self.subTest(target=row['target']):
                    self.assertTrue(_matches(row, {**expected, 'action': 'pause'}))
                    for key in ('campaign_id', 'group_id', 'ad_id'):
                        self.assertFalse(_matches(row, {key: '123'}))
                        if key not in expected:
                            self.assertFalse(_matches(row, {key: suffix.rsplit('/', 1)[-1]}))
                    self.assertFalse(_matches(row, {**expected, 'action': 'pause_campaign'}))
        for target in ('campaigns/123456789012/extra', 'campaigns/123456789012~345678901234',
                       'customers/bad/campaigns/123456789012', 'prefix campaigns/123456789012',
                       'adGroups/123456789012', 'conversionActions/123456789012',
                       'adGroupCriteria/234567890123~345678901234'):
            with self.subTest(invalid_campaign_target=target):
                self.assertFalse(_matches({'target': target}, {'campaign_id': '123456789012'}))
        self.assertFalse(_matches({'target': 'adGroupCriteria/234567890123~345678901234'},
                                  {'group_id': '234567890123', 'ad_id': '345678901234'}))
        self.assertFalse(_matches({'target': 'campaigns/123456789012', 'campaign_id': '7'},
                                  {'campaign_id': '123456789012'}))
        self.assertFalse(_matches({'campaign': None, 'adGroup': '', 'segments': None},
                                  {'campaign_id': '123'}))
        self.assertFalse(_matches({}, {'campaign_id': 'None'}))
        self.assertFalse(_matches({'target': 'adGroupAds/234567890123'},
                                  {'group_id': '234567890123'}))
        action = 'customers/1111111111/conversionActions/456789012345'
        self.assertTrue(_matches({'segments': {'conversionAction': action}}, {'action': action}))
        for different in ('456789012345', 'conversionActions/456789012345',
                          'customers/2222222222/conversionActions/456789012345'):
            self.assertFalse(_matches({'segments': {'conversionAction': action}}, {'action': different}))

    def test_proposal_filters_resolve_action_targets_before_sanitization(self):
        for ident, action, suffix in (
                ('target-campaign', 'pause_campaign', 'campaigns/123456789012'),
                ('target-group', 'pause_group', 'adGroups/234567890123'),
                ('target-ad', 'pause_ad', 'adGroupAds/234567890123~345678901234')):
            self.insert('work_items', ident, 'alpha', {'actions': [
                {'type': action, 'target': 'customers/1111111111/' + suffix}]})
        for ident, filters in (
                ('target-campaign', {'campaign_id': '123456789012', 'action': 'pause_campaign'}),
                ('target-group', {'group_id': '234567890123', 'action': 'pause_group'}),
                ('target-ad', {'group_id': '234567890123', 'ad_id': '345678901234'})):
            with self.subTest(filters=filters):
                page = self.service.query('list_proposals', filters)
                self.assertEqual([r['id'] for r in page['items']], [ident])

    def test_lists_paginate_and_latest_diagnosis_is_chronological(self):
        for n in range(28):
            self.insert('work_items', 'dx-' + str(n), 'alpha', self.diagnosis('alpha'),
                        kind='diagnosis', status='COMPLETE', created='2026-12-19')
            self.insert('plans', 'plan-' + str(n), 'alpha', {})
        first = self.service.query('list_saved_diagnoses', {'limit': 25})
        second = self.service.query('list_saved_diagnoses', {'limit': 25, 'cursor': first['next_cursor']})
        self.assertEqual(first['total'], 29)
        self.assertEqual(len(second['items']), 4)
        ids = [r['id'] for r in first['items'] + second['items']]
        self.assertEqual(len(set(ids)), 29)
        self.assertEqual(ids[0], 'alpha-dx')
        self.assertEqual(self.service.summary()['latest_diagnosis']['id'], 'alpha-dx')
        pending = self.service.summary()['pending_proposals']
        self.assertEqual(pending['total'], 30)
        self.assertEqual(len(pending['items']), 5)
        self.assertEqual(pending['next_cursor'], 5)
        self.assertEqual(self.service.query('list_proposals', {'kind': 'plans'})['total'], 29)

    def test_execution_states_never_inferred_from_response(self):
        for status in ('DRAFT', 'VALIDATED', 'APPLYING', 'REVIEW_REQUIRED', 'APPLIED', 'VERIFIED'):
            self.insert('plans', status, 'alpha', {}, status=status,
                        result={'verification': {'all_verified': status == 'VERIFIED'},
                                'response': {'message': 'sent'}})
            result = self.service.query('get_execution_result', {'proposal_id': status})
            self.assertEqual(result['status'], status)
            self.assertEqual(result['result']['verification']['all_verified'], status == 'VERIFIED')
            self.assertNotIn('applied', result)
            self.assertNotIn('authorized', result)

    def test_tools_exact_names_and_schema(self):
        self.assertEqual({t['function']['name'] for t in TOOLS}, {
            'list_research_archive', 'search_research_archive', 'get_research_section',
            'list_saved_diagnoses', 'get_diagnosis', 'list_proposals', 'get_proposal',
            'get_execution_result', 'list_delegations', 'get_client_context', 'search_research',
            'list_measurement_plans', 'get_measurement_plan', 'read_organic_measurement',
            'list_review_runs', 'list_measurement_changes', 'list_client_documents', 'get_client_document', 'list_strategic_memory', 'get_strategic_memory', 'list_learning_evidence', 'get_learning_evidence', 'list_business_comparisons', 'get_business_comparison', 'list_business_days', 'list_seo_scans', 'get_seo_scan', 'list_cro_scans', 'get_cro_scan', 'list_experiments', 'get_experiment', 'list_official_knowledge', 'get_official_knowledge'})
        for tool in TOOLS:
            self.assertEqual(tool['type'], 'function')
            self.assertFalse(tool['function']['parameters']['additionalProperties'])

    def test_read_only_no_persistence_changes(self):
        def snapshot():
            with closing(self.db()) as conn,conn:
                return '\n'.join(conn.iterdump())
        before = snapshot()
        self.service.summary()
        for name in ('list_saved_diagnoses', 'list_proposals', 'list_delegations',
                     'get_client_context', 'search_research'):
            self.service.query(name)
        self.assertEqual(snapshot(), before)


if __name__ == '__main__':
    unittest.main()
