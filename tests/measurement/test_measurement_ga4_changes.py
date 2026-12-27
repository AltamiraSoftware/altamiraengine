"""Phase 2: GA4 writes through the existing staged-change flow.

Only two additions to that flow: allowlisted custom dimensions and the Ads link
with personalized advertising disabled. Creating a key event keeps its existing
path. Every write needs an exact confirmation, a fingerprint, a human review and
its own permission flag, disabled by default.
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
from altamira.measurement import measurement_changes as mc
from tests.support import measurement_fixtures as fx


class FakeGA4:
    """Synthetic Admin API: key events, custom dimensions and Ads links with state."""

    def __init__(self, dimensions=None, links=None, key_events=None):
        self.dimensions = copy.deepcopy(dimensions if dimensions is not None else
                                        fx.CUSTOM_DIMENSIONS['customDimensions'])
        self.links = copy.deepcopy(links if links is not None else fx.GOOGLE_ADS_LINKS['googleAdsLinks'])
        self.key_events = copy.deepcopy(key_events if key_events is not None else
                                        fx.GA4_KEY_EVENTS['keyEvents'])
        self.writes = []
        self.next_id = 90

    def get(self, url):
        if 'customDimensions' in url:
            return {'customDimensions': copy.deepcopy(self.dimensions)}
        if 'googleAdsLinks' in url:
            return {'googleAdsLinks': copy.deepcopy(self.links)}
        if 'keyEvents' in url:
            return {'keyEvents': copy.deepcopy(self.key_events)}
        return fx.gtm_get(url)

    def request(self, url, data=None, headers=None, method=None, **kwargs):
        verb = (method or ('POST' if data is not None else 'GET')).upper()
        self.writes.append({'url': url, 'verb': verb, 'body': copy.deepcopy(data)})
        self.next_id += 1
        if url.endswith('/customDimensions'):
            self.dimensions.append({'name': 'properties/%s/customDimensions/%d' % (fx.PROPERTY, self.next_id),
                                    'displayName': data['displayName'], 'parameterName': data['parameterName'],
                                    'scope': data['scope'],
                                    'disallowAdsPersonalization': data.get('disallowAdsPersonalization')})
            return {'name': 'properties/%s/customDimensions/%d' % (fx.PROPERTY, self.next_id)}
        if url.endswith('/googleAdsLinks'):
            self.links.append({'name': 'properties/%s/googleAdsLinks/%d' % (fx.PROPERTY, self.next_id),
                               'customerId': data['customerId'],
                               'adsPersonalizationEnabled': data.get('adsPersonalizationEnabled', True)})
            return {'name': 'properties/%s/googleAdsLinks/%d' % (fx.PROPERTY, self.next_id)}
        if '/googleAdsLinks/' in url:
            if 'updateMask=' not in url or 'updateMask=adsPersonalizationEnabled' not in url:
                raise e.APIProblem(400, 'invalidArgument', 'updateMask requerido')
            resource = url.rsplit(api.ADMIN, 1)[-1].split('?', 1)[0]
            for link in self.links:
                if link['name'] == resource:
                    link['adsPersonalizationEnabled'] = data['adsPersonalizationEnabled']
            return {}
        if url.endswith('/keyEvents'):
            self.key_events.append({'name': 'properties/%s/keyEvents/%d' % (fx.PROPERTY, self.next_id),
                                    'eventName': data['eventName'],
                                    'countingMethod': data.get('countingMethod')})
            return {'name': 'properties/%s/keyEvents/%d' % (fx.PROPERTY, self.next_id)}
        raise AssertionError('Unexpected write ' + url)


class Base(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {'DANIELA_ADS_CUSTOMER_ID': fx.CID}, clear=False)
        self.env.start(); self.addCleanup(self.env.stop)
        for flag in ('ALLOW_MEASUREMENT_WRITE', 'ALLOW_GTM_PUBLISH'):
            os.environ.pop(flag, None)
        token = patch.object(e, 'token', return_value='fixture')
        token.start(); self.addCleanup(token.stop)
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'changes.sqlite3'
        self.invalidated = []
        self.ga4 = FakeGA4()
        self.use(self.ga4)

    def use(self, fake):
        for patcher in (patch.object(api, 'get', side_effect=fake.get),
                        patch.object(e, 'request', side_effect=fake.request)):
            patcher.start(); self.addCleanup(patcher.stop)

    def db(self):
        d = sqlite3.connect(self.path, timeout=10)
        d.row_factory = sqlite3.Row
        return d

    def invalidate(self, c):
        self.invalidated.append(c['id'])

    def confirm(self, item):
        return item['confirmation']


class CustomDimensionPreview(Base):
    def test_allowlisted_dimension_previews_as_create(self):
        detail = mc.dimension_preview(fx.CLIENT, 'EVENT:formulario')
        self.assertEqual(detail['operation'], 'create')
        self.assertEqual(detail['parameter_name'], 'formulario')
        self.assertEqual(detail['display_name'], 'Formulario')
        self.assertEqual(detail['scope'], 'EVENT')
        # disallowAdsPersonalization is documented for USER scope only: not claimed here.
        self.assertIsNone(detail['ads_personalization_field'])
        self.assertIn('VALORES', detail['values_warning'])
        self.assertEqual(self.ga4.writes, [])

    def test_dimension_outside_allowlist_is_rejected(self):
        for value in ('EVENT:email_paciente', 'USER:servicio_solicitado', 'EVENT:Servicio',
                      'servicio_solicitado', 'EVENT:diagnostico', ''):
            with self.assertRaises(e.Problem):
                mc.dimension_preview(fx.CLIENT, value)

    def test_personal_like_name_is_rejected_even_if_listed(self):
        with patch.dict(mc.ALLOWED_CUSTOM_DIMENSIONS, {'EVENT:email_cliente': 'Email cliente'}):
            with self.assertRaisesRegex(e.Problem, 'datos personales'):
                mc.dimension_preview(fx.CLIENT, 'EVENT:email_cliente')

    def test_existing_dimension_is_not_duplicated(self):
        self.ga4.dimensions.append({'name': 'properties/%s/customDimensions/2' % fx.PROPERTY,
                                    'parameterName': 'formulario', 'scope': 'EVENT',
                                    'displayName': 'Formulario'})
        with self.assertRaisesRegex(e.Problem, 'ya existe'):
            mc.dimension_preview(fx.CLIENT, 'EVENT:formulario')

    def test_truncated_inventory_blocks(self):
        with patch.object(api, 'custom_dimensions', return_value={'rows': [], 'truncated': True}):
            with self.assertRaisesRegex(e.Problem, 'incompleto'):
                mc.dimension_preview(fx.CLIENT, 'EVENT:formulario')

    def test_stage_uses_the_existing_flow(self):
        item = mc.stage(self.db, fx.CLIENT, 'ga4_custom_dimension', 'EVENT:formulario')
        self.assertEqual(item['status'], 'VALIDATED')
        self.assertEqual(item['confirmation'], 'CREAR DIMENSION EVENT:formulario')
        self.assertEqual(item['diff']['operation'], 'create')
        self.assertEqual(len(mc.list_changes(self.db, fx.CLIENT)), 1)


class CustomDimensionApprove(Base):
    def stage(self):
        return mc.stage(self.db, fx.CLIENT, 'ga4_custom_dimension', 'EVENT:formulario')

    def test_disabled_by_default(self):
        item = self.stage()
        with self.assertRaisesRegex(e.Problem, 'ALLOW_MEASUREMENT_WRITE'):
            mc.approve(self.db, fx.CLIENT, item['id'], item['fingerprint'], item['confirmation'], True, self.invalidate)
        self.assertEqual(self.ga4.writes, [])

    def test_requires_exact_confirmation_fingerprint_and_review(self):
        item = self.stage()
        with patch.dict(os.environ, {'ALLOW_MEASUREMENT_WRITE': 'true'}):
            with self.assertRaises(e.Problem):
                mc.approve(self.db, fx.CLIENT, item['id'], item['fingerprint'], 'CREAR DIMENSION otra', True, self.invalidate)
            with self.assertRaises(e.Problem):
                mc.approve(self.db, fx.CLIENT, item['id'], 'stale', item['confirmation'], True, self.invalidate)
            with self.assertRaises(e.Problem):
                mc.approve(self.db, fx.CLIENT, item['id'], item['fingerprint'], item['confirmation'], False, self.invalidate)
        self.assertEqual(self.ga4.writes, [])

    def test_creates_with_personalization_disabled_and_verifies(self):
        item = self.stage()
        with patch.dict(os.environ, {'ALLOW_MEASUREMENT_WRITE': 'true'}):
            out = mc.approve(self.db, fx.CLIENT, item['id'], item['fingerprint'], item['confirmation'], True, self.invalidate)
        self.assertEqual(out['status'], 'VERIFIED')
        self.assertFalse(out['result']['measurement_certified'])
        body = self.ga4.writes[0]['body']
        # The unsupported field is not sent for an EVENT-scope dimension.
        self.assertEqual(body, {'parameterName': 'formulario', 'displayName': 'Formulario', 'scope': 'EVENT'})
        self.assertEqual(out['result']['read_back'][0]['ads_personalization_field'],
                         'no aplicable a alcance EVENT')
        self.assertEqual(self.invalidated, [fx.CLIENT['id']])

    def test_unverified_read_back_is_review_required(self):
        item = self.stage()
        original = self.ga4.request

        def request(url, data=None, headers=None, method=None, **kwargs):
            result = original(url, data, headers, method, **kwargs)
            self.ga4.dimensions = []  # Google accepted it but the list does not show it yet
            return result
        with patch.dict(os.environ, {'ALLOW_MEASUREMENT_WRITE': 'true'}), \
             patch.object(e, 'request', side_effect=request):
            out = mc.approve(self.db, fx.CLIENT, item['id'], item['fingerprint'], item['confirmation'], True, self.invalidate)
        self.assertEqual(out['status'], 'REVIEW_REQUIRED')
        self.assertFalse(out['result']['verified'])

    def test_remote_error_never_retries(self):
        item = self.stage()
        calls = []

        def request(url, data=None, headers=None, method=None, **kwargs):
            calls.append(url)
            raise e.APIProblem(500, 'backendError', 'fallo remoto')
        with patch.dict(os.environ, {'ALLOW_MEASUREMENT_WRITE': 'true'}), \
             patch.object(e, 'request', side_effect=request):
            with self.assertRaisesRegex(e.Problem, 'Resultado incierto'):
                mc.approve(self.db, fx.CLIENT, item['id'], item['fingerprint'], item['confirmation'], True, self.invalidate)
        self.assertEqual(len(calls), 1)
        row = next(x for x in mc.list_changes(self.db, fx.CLIENT) if x['id'] == item['id'])
        self.assertEqual(row['status'], 'REVIEW_REQUIRED')


class AdsLink(Base):
    def test_create_requires_this_clients_ads_account(self):
        with self.assertRaisesRegex(e.Problem, 'cuenta de Google Ads del cliente'):
            mc.ads_link_preview(fx.CLIENT, '9999999999')

    def test_create_sends_personalization_false_explicitly(self):
        self.ga4.links = []
        detail = mc.ads_link_preview(fx.CLIENT, fx.CID)
        self.assertEqual(detail['operation'], 'create')
        self.assertFalse(detail['ads_personalization_enabled'])
        item = mc.stage(self.db, fx.CLIENT, 'ga4_ads_link', fx.CID)
        self.assertEqual(item['confirmation'], 'VINCULAR ADS ' + fx.CID)
        with patch.dict(os.environ, {'ALLOW_MEASUREMENT_WRITE': 'true'}):
            out = mc.approve(self.db, fx.CLIENT, item['id'], item['fingerprint'], item['confirmation'], True, self.invalidate)
        self.assertEqual(out['status'], 'VERIFIED')
        self.assertEqual(self.ga4.writes[0]['body'],
                         {'customerId': fx.CID, 'adsPersonalizationEnabled': False})
        self.assertFalse(out['result']['read_back'][0]['ads_personalization_enabled'])

    def test_existing_link_with_personalization_is_updated_with_patch(self):
        self.ga4.links = [dict(fx.GOOGLE_ADS_LINKS['googleAdsLinks'][0], adsPersonalizationEnabled=True)]
        detail = mc.ads_link_preview(fx.CLIENT, fx.CID)
        self.assertEqual(detail['operation'], 'update')
        item = mc.stage(self.db, fx.CLIENT, 'ga4_ads_link', fx.CID)
        with patch.dict(os.environ, {'ALLOW_MEASUREMENT_WRITE': 'true'}):
            out = mc.approve(self.db, fx.CLIENT, item['id'], item['fingerprint'], item['confirmation'], True, self.invalidate)
        self.assertEqual(out['status'], 'VERIFIED')
        self.assertEqual(self.ga4.writes[0]['verb'], 'PATCH')
        self.assertIn('/googleAdsLinks/1', self.ga4.writes[0]['url'])
        self.assertIn('updateMask=adsPersonalizationEnabled', self.ga4.writes[0]['url'])
        self.assertEqual(self.ga4.writes[0]['body'], {'adsPersonalizationEnabled': False})

    def test_already_disabled_is_not_a_change(self):
        with self.assertRaisesRegex(e.Problem, 'ya existe con la personalización'):
            mc.ads_link_preview(fx.CLIENT, fx.CID)

    def test_duplicate_links_block(self):
        link = fx.GOOGLE_ADS_LINKS['googleAdsLinks'][0]
        self.ga4.links = [link, dict(link, name=link['name'] + 'x')]
        with self.assertRaisesRegex(e.Problem, 'más de un vínculo'):
            mc.ads_link_preview(fx.CLIENT, fx.CID)

    def test_truncated_list_blocks(self):
        with patch.object(api, 'ads_links', return_value={'rows': [], 'other_links': 0, 'truncated': True}):
            with self.assertRaisesRegex(e.Problem, 'incompleto'):
                mc.ads_link_preview(fx.CLIENT, fx.CID)


class KeyEventRegression(Base):
    def test_key_event_path_still_works(self):
        # runReport filtered by the event name returns exactly one row, as GA4 does.
        observed = {'dimensionHeaders': [{'name': 'eventName'}],
                    'metricHeaders': [{'name': 'eventCount'}],
                    'rowCount': 1,
                    'rows': [{'dimensionValues': [{'value': 'generate_lead'}],
                              'metricValues': [{'value': '4'}]}]}
        with patch.object(e, 'request', side_effect=lambda *a, **k: copy.deepcopy(observed) if 'runReport' in a[0]
                          else self.ga4.request(*a, **k)):
            item = mc.stage(self.db, fx.CLIENT, 'ga4_key_event', 'generate_lead')
            self.assertEqual(item['confirmation'], 'CREAR EVENTO generate_lead')
            with patch.dict(os.environ, {'ALLOW_MEASUREMENT_WRITE': 'true'}):
                out = mc.approve(self.db, fx.CLIENT, item['id'], item['fingerprint'],
                                 item['confirmation'], True, self.invalidate)
        self.assertEqual(out['status'], 'VERIFIED')
        self.assertEqual(self.ga4.writes[0]['body']['eventName'], 'generate_lead')

    def test_unknown_kind_is_rejected(self):
        with self.assertRaises(e.Problem):
            mc.preview(fx.CLIENT, 'ga4_audience', 'x')


class PrepareEndpoint(Base):
    def test_stage_endpoint_accepts_the_new_kinds(self):
        from altamira.web import app
        from tests.evidence import test_context_integration as integration
        http = integration.ContextHTTP(); http.setUp(); self.addCleanup(http.tearDown)
        http.clients[0]['ga4_property'] = fx.PROPERTY
        with patch.object(api, 'get', side_effect=self.ga4.get):
            status, data = http.req('/api/measurement/prepare',
                                    {'kind': 'ga4_custom_dimension', 'value': 'EVENT:formulario'})
        self.assertEqual(status, 200, data)
        self.assertEqual(data['status'], 'VALIDATED')
        self.assertEqual(data['confirmation'], 'CREAR DIMENSION EVENT:formulario')


if __name__ == '__main__':
    unittest.main()
