"""Phase 3: GA4-origin conversions in Google Ads.

The API cannot create an imported GA4 conversion (CREATION_NOT_SUPPORTED). It can
flip ``status`` HIDDEN -> ENABLED (that is the import) and set ``primary_for_goal``.
Everything here is additive: no other conversion is disabled or demoted, so
form_submit is never degraded, and every mutation runs validateOnly first.
"""
import copy
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from altamira.core import engine as e
from altamira.measurement import measurement as api
from altamira.measurement import measurement_ads_conversions as mads
from altamira.measurement import measurement_changes as mc
from tests.support import measurement_fixtures as fx

RESOURCE = 'customers/%s/conversionActions/777' % fx.CID
HIDDEN = {'conversionAction': {'id': '777', 'resourceName': RESOURCE, 'name': 'form_submit (web)',
                               'status': 'HIDDEN', 'primaryForGoal': False, 'category': 'SUBMIT_LEAD_FORM',
                               'origin': 'GOOGLE_ANALYTICS_4', 'type': 'GOOGLE_ANALYTICS_4_CUSTOM',
                               'googleAnalytics4Settings': {'propertyId': fx.PROPERTY,
                                                            'propertyName': 'Propiedad cliente',
                                                            'eventName': 'form_submit'}}}
WEB_PRIMARY = {'conversionAction': {'id': '99', 'resourceName': 'customers/%s/conversionActions/99' % fx.CID,
                                    'name': 'form_submit', 'status': 'ENABLED', 'primaryForGoal': True,
                                    'category': 'SUBMIT_LEAD_FORM', 'origin': 'WEBSITE',
                                    'type': 'WEBPAGE'}}


def enabled(primary=False):
    row = copy.deepcopy(HIDDEN)
    row['conversionAction'].update(status='ENABLED', primaryForGoal=primary)
    return row


class FakeAds:
    """Synthetic Ads: GAQL rows plus conversionActions:mutate with validateOnly."""

    def __init__(self, ga4_row=None, include_web=True, conversions=0.0):
        self.ga4_row = copy.deepcopy(ga4_row if ga4_row is not None else HIDDEN)
        self.extra = []          # additional GA4-origin rows
        self.include_web = include_web
        self.conversions = conversions
        self.calls = []

    def rows(self):
        return [copy.deepcopy(self.ga4_row)] + copy.deepcopy(self.extra)

    def query(self, c, q, limit=500):
        self.calls.append({'kind': 'query', 'query': q})
        if 'segments.date' in q:
            return [{'segments': {'conversionAction': self.ga4_row['conversionAction']['resourceName']},
                     'metrics': {'conversions': self.conversions}}]
        if 'auto_tagging_enabled' in q:
            return [{'customer': {'id': fx.CID, 'autoTaggingEnabled': True}}]
        if 'customer_conversion_goal' in q:
            return [{'customerConversionGoal': {'category': 'SUBMIT_LEAD_FORM', 'origin': 'GOOGLE_ANALYTICS_4',
                                                'biddable': True}}]
        if 'campaign_conversion_goal' in q:
            return [{'campaign': {'id': '10', 'name': 'Fixture campaña'}, 'campaignConversionGoal':
                     {'category': 'SUBMIT_LEAD_FORM', 'origin': 'GOOGLE_ANALYTICS_4', 'biddable': True}}]
        if 'FROM campaign' in q:
            return [{'campaign': {'id': '10', 'name': 'Fixture campaña', 'status': 'ENABLED'}}]
        # The inventory selects GA4 types only.
        assert "GOOGLE_ANALYTICS_4_CUSTOM" in q, q
        return [r for r in self.rows()
                if r['conversionAction']['type'].startswith('GOOGLE_ANALYTICS_4')]

    def request(self, url, data=None, headers=None, method=None, **kwargs):
        self.calls.append({'kind': 'mutate', 'url': url, 'body': copy.deepcopy(data)})
        assert url.endswith('conversionActions:mutate'), url
        if data.get('validateOnly') is not True:
            op = data['operations'][0]
            update = op['update']
            if op['updateMask'] == 'status':
                self.ga4_row['conversionAction']['status'] = update['status']
            elif op['updateMask'] == 'primary_for_goal':
                self.ga4_row['conversionAction']['primaryForGoal'] = True
        return {}


class Base(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {'DANIELA_ADS_CUSTOMER_ID': fx.CID}, clear=False)
        env.start(); self.addCleanup(env.stop)
        for flag in ('ALLOW_ADS_WRITE', 'ALLOW_ADS_CONVERSION_WRITE', 'ALLOW_MEASUREMENT_WRITE', 'ALLOW_GTM_PUBLISH'):
            os.environ.pop(flag, None)
        token = patch.object(e, 'token', return_value='fixture')
        token.start(); self.addCleanup(token.stop)
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'changes.sqlite3'
        self.invalidated = []
        self.ads = FakeAds()
        self.use(self.ads)

    def use(self, fake):
        for patcher in (patch.object(e, 'query', side_effect=fake.query),
                        patch.object(e, 'request', side_effect=fake.request)):
            patcher.start(); self.addCleanup(patcher.stop)

    def db(self):
        d = sqlite3.connect(self.path, timeout=10)
        d.row_factory = sqlite3.Row
        return d

    def invalidate(self, c):
        self.invalidated.append(c['id'])


class Inventory(Base):
    def test_inventory_lists_only_ga4_conversions_with_evidence(self):
        out = mads.inventory(fx.CLIENT, 30)
        self.assertEqual(out['state'], 'rows')
        self.assertEqual(len(out['rows']), 1)
        row = out['rows'][0]
        self.assertEqual(row['event_name'], 'form_submit')
        self.assertEqual(row['status'], 'HIDDEN')
        self.assertEqual(row['evidence']['conversions'], 0.0)
        self.assertEqual(out['primaries'], [])
        self.assertFalse(out['api_limits']['can_create'])

    def test_inventory_reports_error_without_raising(self):
        with patch.object(e, 'query', side_effect=e.APIProblem(403, 'authorizationError', 'sin permiso')):
            out = mads.inventory(fx.CLIENT, 30)
        self.assertEqual(out['state'], 'error')
        self.assertIn('authorizationError', out['detail'])

    def test_no_ga4_conversion_reports_no_rows_and_manual_steps(self):
        self.ads.ga4_row = copy.deepcopy(WEB_PRIMARY)
        out = mads.inventory(fx.CLIENT, 30)
        self.assertEqual(out['state'], 'no_rows')
        self.assertTrue(any('Importar' in step or 'crear' in step.lower() for step in out['manual_steps']))

    def test_primary_actions_are_reported(self):
        self.ads.ga4_row = enabled(primary=True)
        out = mads.inventory(fx.CLIENT, 30)
        self.assertEqual(out['primaries'][0]['event_name'], 'form_submit')


class Plan(Base):
    def test_hidden_conversion_plans_an_enable(self):
        out = mads.plan(fx.CLIENT, 'form_submit')
        self.assertEqual(out['operation'], 'enable')
        self.assertEqual(out['diff']['updateMask'], 'status')
        self.assertEqual(out['diff']['update'], {'resourceName': RESOURCE, 'status': 'ENABLED'})
        self.assertFalse(out['api_limits']['can_create'])
        self.assertTrue(out['manual_steps'])

    def test_enabled_but_not_primary_plans_primary(self):
        self.ads.ga4_row = enabled(primary=False)
        out = mads.plan(fx.CLIENT, '777')
        self.assertEqual(out['operation'], 'primary')
        self.assertEqual(out['diff']['updateMask'], 'primary_for_goal')
        self.assertEqual(out['diff']['update'], {'resourceName': RESOURCE, 'primaryForGoal': True})

    def test_already_enabled_and_primary_is_not_a_change(self):
        self.ads.ga4_row = enabled(primary=True)
        with self.assertRaisesRegex(e.Problem, 'ya está habilitada'):
            mads.plan(fx.CLIENT, 'form_submit')

    def test_unknown_event_explains_the_api_limit(self):
        with self.assertRaisesRegex(e.Problem, 'no puede crearla'):
            mads.plan(fx.CLIENT, 'generate_lead')

    def test_ambiguous_match_is_rejected(self):
        second = copy.deepcopy(HIDDEN)
        second['conversionAction'].update(id='778', resourceName=RESOURCE[:-3] + '778')
        self.ads.extra = [second]
        with self.assertRaisesRegex(e.Problem, 'varias conversiones'):
            mads.plan(fx.CLIENT, 'form_submit')

    def test_removed_conversion_is_rejected(self):
        self.ads.ga4_row['conversionAction']['status'] = 'REMOVED'
        with self.assertRaisesRegex(e.Problem, 'eliminada'):
            mads.plan(fx.CLIENT, 'form_submit')

    def test_primary_requires_enabled_state(self):
        with self.assertRaisesRegex(e.Problem, 'Habilita primero'):
            mads.plan(fx.CLIENT, 'primary:form_submit')
        self.ads.ga4_row = enabled(primary=False)
        with self.assertRaisesRegex(e.Problem, 'no corresponde'):
            mads.plan(fx.CLIENT, 'enable:form_submit')

    def test_plan_never_demotes_another_conversion(self):
        out = mads.plan(fx.CLIENT, 'form_submit')
        body = json.dumps(out['diff'])
        self.assertNotIn('"primaryForGoal": false', body)
        self.assertEqual(out['diff']['updateMask'], 'status')
        # form_submit (WEBPAGE primary) is only mentioned in the warning, never updated.
        self.assertNotIn('conversionActions/99', body)
        self.assertTrue(any('No se modifica ninguna otra conversión' in w for w in out['warnings']))

    def test_plan_without_recorded_conversions_says_so(self):
        out = mads.plan(fx.CLIENT, 'form_submit')
        self.assertEqual(out['evidence']['conversions'], 0.0)
        self.assertTrue(any('0 conversiones' in w for w in out['warnings']))

    def test_no_rows_is_not_reported_as_zero(self):
        def query(c, q, limit=500):
            return [] if 'segments.date' in q else self.ads.query(c, q, limit)
        with patch.object(e, 'query', side_effect=query):
            out = mads.plan(fx.CLIENT, 'form_submit')
        self.assertEqual(out['evidence']['status'], 'no_rows')
        self.assertTrue(any('no equivale a cero' in w for w in out['warnings']))

    def test_evidence_uses_a_valid_gaql_segment(self):
        # metrics.* is prohibited on the conversion_action resource itself.
        mads.plan(fx.CLIENT, 'form_submit')
        queries = [c['query'] for c in self.ads.calls if c['kind'] == 'query' and 'segments.date' in c['query']]
        self.assertEqual(len(queries), 1, queries)
        self.assertIn('segments.conversion_action', queries[0])
        self.assertIn('FROM campaign', queries[0])
        self.assertNotIn('FROM conversion_action', queries[0])

    def test_plan_is_read_only(self):
        mads.plan(fx.CLIENT, 'form_submit')
        self.assertEqual([c for c in self.ads.calls if c['kind'] == 'mutate'], [])


class Approve(Base):
    def stage(self, value='form_submit'):
        return mc.stage(self.db, fx.CLIENT, 'ads_ga4_conversion', value)

    def test_requires_ads_write_permission(self):
        item = self.stage()
        self.assertEqual(item['status'], 'VALIDATED')
        self.assertEqual(item['confirmation'], 'CONVERSION ADS form_submit')
        with self.assertRaisesRegex(e.Problem, 'ALLOW_ADS_CONVERSION_WRITE'):
            mc.approve(self.db, fx.CLIENT, item['id'], item['fingerprint'], item['confirmation'], True, self.invalidate)
        self.assertEqual([c for c in self.ads.calls if c['kind'] == 'mutate'], [])

    def test_uses_validate_only_before_the_real_mutation(self):
        item = self.stage()
        with patch.dict(os.environ, {'ALLOW_ADS_CONVERSION_WRITE': 'true'}):
            out = mc.approve(self.db, fx.CLIENT, item['id'], item['fingerprint'],
                             item['confirmation'], True, self.invalidate)
        self.assertEqual(out['status'], 'VERIFIED')
        mutates = [c for c in self.ads.calls if c['kind'] == 'mutate']
        self.assertEqual([m['body']['validateOnly'] for m in mutates], [True, False])
        self.assertEqual(mutates[0]['body']['operations'][0]['updateMask'], 'status')
        self.assertEqual(mutates[1]['body']['operations'][0]['update'],
                         {'resourceName': RESOURCE, 'status': 'ENABLED'})
        self.assertEqual(out['result']['read_back']['status'], 'ENABLED')
        self.assertEqual(self.invalidated, [fx.CLIENT['id']])

    def test_validate_only_failure_never_sends_the_mutation(self):
        item = self.stage()

        def request(url, data=None, headers=None, method=None, **kwargs):
            if data.get('validateOnly') is True:
                raise e.APIProblem(400, 'invalidArgument', 'validateOnly rechazado')
            self.fail('the real mutation must not be sent')
        with patch.dict(os.environ, {'ALLOW_ADS_CONVERSION_WRITE': 'true'}), \
             patch.object(e, 'request', side_effect=request):
            with self.assertRaisesRegex(e.Problem, 'Resultado incierto'):
                mc.approve(self.db, fx.CLIENT, item['id'], item['fingerprint'],
                           item['confirmation'], True, self.invalidate)
        row = next(x for x in mc.list_changes(self.db, fx.CLIENT) if x['id'] == item['id'])
        self.assertEqual(row['status'], 'REVIEW_REQUIRED')

    def test_unverified_read_back_is_review_required(self):
        item = self.stage()
        original = self.ads.request

        def request(url, data=None, headers=None, method=None, **kwargs):
            out = original(url, data, headers, method, **kwargs)
            if data.get('validateOnly') is not True:
                self.ads.ga4_row['conversionAction']['status'] = 'HIDDEN'  # Ads did not apply it
            return out
        with patch.dict(os.environ, {'ALLOW_ADS_CONVERSION_WRITE': 'true'}), \
             patch.object(e, 'request', side_effect=request):
            out = mc.approve(self.db, fx.CLIENT, item['id'], item['fingerprint'],
                             item['confirmation'], True, self.invalidate)
        self.assertEqual(out['status'], 'REVIEW_REQUIRED')
        self.assertFalse(out['result']['verified'])

    def test_primary_flow_marks_the_new_conversion_without_demoting_others(self):
        self.ads.ga4_row = enabled(primary=False)
        item = self.stage('777')
        with patch.dict(os.environ, {'ALLOW_ADS_CONVERSION_WRITE': 'true'}):
            out = mc.approve(self.db, fx.CLIENT, item['id'], item['fingerprint'],
                             item['confirmation'], True, self.invalidate)
        self.assertEqual(out['status'], 'VERIFIED')
        mutates = [c for c in self.ads.calls if c['kind'] == 'mutate']
        masks = [m['body']['operations'][0]['updateMask'] for m in mutates]
        self.assertEqual(masks, ['primary_for_goal', 'primary_for_goal'])
        self.assertTrue(out['result']['read_back']['primary_for_goal'])
        # The WEBPAGE primary conversion is untouched in every mutate.
        for mutate in mutates:
            self.assertNotIn('conversionActions/99', json.dumps(mutate['body']))


class EngineAdsService(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {'DANIELA_ADS_CUSTOMER_ID': fx.CID})
        env.start(); self.addCleanup(env.stop)
        token = patch.object(e, 'token', return_value='fixture')
        token.start(); self.addCleanup(token.stop)

    def test_validate_only_is_sent_explicitly(self):
        calls = []
        with patch.object(e, 'request', side_effect=lambda url, data=None, headers=None, **kw: calls.append((url, data, headers)) or {}):
            e.ads_service(fx.CLIENT, 'conversionActions:mutate', {'operations': []}, validate_only=True)
            e.ads_service(fx.CLIENT, 'conversionActions:mutate', {'operations': []}, validate_only=False)
            e.ads_service(fx.CLIENT, 'conversionActions:mutate', {'operations': []})
        self.assertEqual(len(calls), 3)
        self.assertEqual([calls[0][1]['validateOnly'], calls[1][1]['validateOnly']], [True, False])
        # Without an explicit flag the body carries no validateOnly key at all.
        self.assertNotIn('validateOnly', calls[2][1])
        self.assertTrue(calls[0][0].endswith('/customers/%s/conversionActions:mutate' % fx.CID))
        self.assertIn('Authorization', calls[0][2])


class HTTP(Base):
    def test_inventory_endpoint(self):
        from tests.evidence import test_context_integration as integration
        http = integration.ContextHTTP(); http.setUp(); self.addCleanup(http.tearDown)
        with patch.object(e, 'query', side_effect=self.ads.query):
            status, data = http.req('/api/measurement/ads/conversions?client=daniela&days=30')
        self.assertEqual(status, 200, data)
        self.assertEqual(data['rows'][0]['event_name'], 'form_submit')
        self.assertFalse(data['api_limits']['can_create'])

    def test_prepare_and_gate_expose_ads_write(self):
        from tests.evidence import test_context_integration as integration
        http = integration.ContextHTTP(); http.setUp(); self.addCleanup(http.tearDown)
        http.clients[0]['ga4_property'] = fx.PROPERTY
        with patch.object(e, 'query', side_effect=self.ads.query):
            status, data = http.req('/api/measurement/prepare', {'kind': 'ads_ga4_conversion', 'value': 'form_submit'})
            self.assertEqual(status, 200, data)
            self.assertEqual(data['confirmation'], 'CONVERSION ADS form_submit')
            _, changes = http.req('/api/measurement/changes?client=daniela')
        self.assertFalse(changes['ads_write'])
        self.assertFalse(changes['ads_conversion_write'])


if __name__ == '__main__':
    unittest.main()
