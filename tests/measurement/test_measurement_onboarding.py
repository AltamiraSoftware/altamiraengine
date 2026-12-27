"""Fase 5: recorrido de alta de cliente (GTM -> Preview -> publicación -> evento ->
evento clave -> conversión Ads), sin proveedor ni Google reales.
"""
import copy
import os
import unittest
from contextlib import ExitStack
from unittest.mock import patch

from altamira.core import engine as e
from altamira.measurement import measurement as api
from tests.support import measurement_fixtures as fx
from altamira.measurement import measurement_inventory
from altamira.measurement import measurement_onboarding as onboarding
from tests.measurement.test_measurement_ads_conversions import FakeAds, enabled

CLIENT = {'id': 'daniela', 'name': 'Fixture Daniela', 'sector': 'Psicología', 'domain': 'example.com',
          'location': 'Madrid', 'services': ['Servicio'], 'monthly_cap': 100,
          'ga4_property': fx.PROPERTY, 'gtm_account': fx.ACCOUNT, 'gtm_container': fx.CONTAINER,
          'gtm_test_workspace': fx.TEST_WORKSPACE, 'gtm_test_destination': 'G-ABC123'}
ENV = {'AI_PROVIDER': 'openrouter', 'AI_TOOLS': 'true', 'AI_MODEL': '', 'AI_FALLBACK_MODEL': '',
       'OPENROUTER_API_KEY': 'fake', 'OPENROUTER_MODEL': 'fixture', 'OPENROUTER_FALLBACK_MODEL': '',
       'DANIELA_ADS_CUSTOMER_ID': fx.CID}


class Onboarding(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(patch.dict(os.environ, ENV))
        self.stack.enter_context(patch.object(e, 'token', return_value='fixture'))
        self.ads = FakeAds()

    def compose(self, **kw):
        with patch.object(api, 'get', side_effect=lambda url: fx.gtm_get(url, **kw)), \
             patch.object(e, 'query', side_effect=self.ads.query), \
             patch.object(e, 'request', side_effect=lambda *a, **k: copy.deepcopy(fx.GA4_OBSERVED)), \
             patch.object(e, 'report', return_value=copy.deepcopy(fx.ADS_ACTIONS)):
            return onboarding.onboarding(CLIENT, 30)

    def test_six_steps_are_always_reported(self):
        out = self.compose()
        self.assertEqual([s['key'] for s in out['steps']],
                         ['gtm', 'preview', 'published', 'received', 'key_event', 'ads_conversion'])
        self.assertEqual(out['summary']['manual'], 1)

    def test_preview_is_always_manual(self):
        out = self.compose()
        step = next(s for s in out['steps'] if s['key'] == 'preview')
        self.assertEqual(step['state'], 'manual')
        self.assertIn('API', step['detail'])

    def test_hidden_conversion_keeps_the_last_step_pending(self):
        out = self.compose()
        step = next(s for s in out['steps'] if s['key'] == 'ads_conversion')
        self.assertEqual(step['state'], 'pendiente')
        self.assertIn('oculta', step['detail'])
        # The fixture's published version has no form_submit tag, so the first
        # unverified step is GTM, not the Ads conversion.
        self.assertEqual(out['next_step']['key'], 'gtm')

    def test_enabled_primary_conversion_verifies_the_whole_chain(self):
        self.ads.ga4_row = enabled(primary=True)
        observed = {'status': 'rows', 'rows': [{'event': 'form_submit', 'eventCount': 9, 'keyEvents': 9}],
                    'read_at': 'fixture'}
        keys = {'rows': [{'eventName': 'form_submit', 'countingMethod': 'ONCE_PER_EVENT'}], 'truncated': False}
        with patch.object(api, 'get', side_effect=lambda url: fx.gtm_get(url)), \
             patch.object(measurement_inventory, 'ga4_observed', return_value=observed), \
             patch.object(api, 'key_events', return_value=keys), \
             patch.object(e, 'query', side_effect=self.ads.query):
            out = onboarding.onboarding(CLIENT, 30)
        verified = {s['key'] for s in out['steps'] if s['state'] == 'verificado'}
        self.assertIn('ads_conversion', verified)
        self.assertIn('received', verified)
        self.assertIn('key_event', verified)
        # Preview can never be verified by the API, so it is always the next human step
        # once GTM is in place.
        self.assertIn(out['next_step']['key'], ('preview', 'gtm', 'published'))
        self.assertEqual(out['summary']['manual'], 1)

    def test_missing_gtm_configuration_is_pending_not_verified(self):
        client = {k: v for k, v in CLIENT.items() if k not in ('gtm_account', 'gtm_container')}
        with patch.object(api, 'get', side_effect=lambda url: fx.gtm_get(url)), \
             patch.object(e, 'query', side_effect=self.ads.query), \
             patch.object(e, 'request', side_effect=lambda *a, **k: copy.deepcopy(fx.GA4_OBSERVED)):
            out = onboarding.onboarding(client, 30)
        self.assertEqual(next(s for s in out['steps'] if s['key'] == 'gtm')['state'], 'pendiente')
        self.assertEqual(next(s for s in out['steps'] if s['key'] == 'published')['state'], 'pendiente')

    def test_api_error_is_not_comprobado(self):
        with patch.object(api, 'get', side_effect=lambda url: fx.gtm_get(url)), \
             patch.object(e, 'query', side_effect=e.APIProblem(403, 'authorizationError', 'sin permiso')), \
             patch.object(e, 'request', side_effect=lambda *a, **k: copy.deepcopy(fx.GA4_OBSERVED)):
            out = onboarding.onboarding(CLIENT, 30)
        self.assertEqual(next(s for s in out['steps'] if s['key'] == 'ads_conversion')['state'], 'no_comprobado')

    def test_endpoint(self):
        from tests.evidence import test_context_integration as integration
        http = integration.ContextHTTP(); http.setUp(); self.addCleanup(http.tearDown)
        http.clients[0].update(ga4_property=fx.PROPERTY, gtm_account=fx.ACCOUNT, gtm_container=fx.CONTAINER,
                               gtm_test_workspace=fx.TEST_WORKSPACE, gtm_test_destination='G-ABC123')
        with patch.object(api, 'get', side_effect=lambda url: fx.gtm_get(url)), \
             patch.object(e, 'query', side_effect=self.ads.query), \
             patch.object(e, 'request', side_effect=lambda *a, **k: copy.deepcopy(fx.GA4_OBSERVED)):
            status, data = http.req('/api/measurement/onboarding?client=daniela&days=30')
        self.assertEqual(status, 200, data)
        self.assertEqual(len(data['steps']), 6)
        self.assertIn('next_step', data)




if __name__ == '__main__':
    unittest.main()
