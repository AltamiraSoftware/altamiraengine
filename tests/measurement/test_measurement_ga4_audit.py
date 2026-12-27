"""Phase 1: read-only GA4 audit (streams, enhanced measurement, key events,
custom dimensions, retention, Google Signals, Ads link).

Everything here must remain read-only and must never turn a missing permission,
an API error or an empty list into a verified fact.
"""
import copy
import os
import unittest
from unittest.mock import patch

from altamira.core import engine as e
from altamira.measurement import measurement as api
from altamira.measurement import measurement_ga4_audit as audit
from tests.support import measurement_fixtures as fx

PROPERTY = fx.PROPERTY


class Base(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {'DANIELA_ADS_CUSTOMER_ID': fx.CID}, clear=False)
        env.start(); self.addCleanup(env.stop)
        token = patch.object(e, 'token', return_value='fixture')
        token.start(); self.addCleanup(token.stop)
        report = patch.object(e, 'report', return_value=copy.deepcopy(fx.ADS_ACTIONS))
        report.start(); self.addCleanup(report.stop)
        # GA4 Data API and Ads reads only: a real network call is impossible here.
        request = patch.object(e, 'request', side_effect=fx.ga4_request)
        request.start(); self.addCleanup(request.stop)

    def _patch_get(self, **kw):
        p = patch.object(api, 'get', side_effect=lambda url: fx.gtm_get(url, **kw))
        p.start(); self.addCleanup(p.stop)

    def run_audit(self, days=30, lead_event='form_submit', **kw):
        self._patch_get(**kw)
        out = audit.audit(fx.CLIENT, days, lead_event=lead_event)
        self.assertReadOnlyShape(out)
        return out, {f['key']: f for f in out['findings']}

    def assertReadOnlyShape(self, out):
        for f in out['findings']:
            self.assertIn(f['state'], ('comprobado', 'conflicto', 'pendiente', 'no_comprobado'))
            self.assertIsInstance(f['evidence'], dict)
        self.assertEqual(len(out['findings']), 9)
        for state in ('comprobado', 'conflicto', 'pendiente', 'no_comprobado'):
            self.assertIn(state, out['summary'])
        self.assertEqual(sum(out['summary'].values()), len(out['findings']))

    def assertNoPersonalData(self, out):
        raw = str(out).lower()
        for token in ('@', 'nombre cliente', 'telefono', 'historia clinica'):
            self.assertNotIn(token, raw)


class ReadOnly(Base):
    def test_audit_never_writes(self):
        def request(url, data=None, headers=None, method=None, **kwargs):
            verb = (method or ('POST' if data is not None else 'GET')).upper()
            if verb != 'GET' and not url.endswith((':searchStream', ':runReport')):
                raise AssertionError('audit must not write: ' + url)
            return fx.ga4_request(url, data, headers)
        with patch.object(api, 'get', side_effect=lambda url: fx.gtm_get(url)), \
             patch.object(e, 'request', side_effect=request):
            out = audit.audit(fx.CLIENT, 30)
        self.assertEqual(len(out['findings']), 9)

    def test_happy_path_findings(self):
        out, findings = self.run_audit()
        self.assertEqual(findings['data_stream']['state'], 'comprobado')
        self.assertEqual(findings['data_stream']['evidence']['measurement_id'], 'G-ABC123')
        self.assertEqual(findings['enhanced_measurement']['state'], 'comprobado')
        self.assertTrue(findings['enhanced_measurement']['evidence']['streams'][0]['formInteractionsEnabled'])
        self.assertEqual(findings['retention']['state'], 'comprobado')
        self.assertEqual(findings['retention']['evidence']['event_data_retention'], 'FOURTEEN_MONTHS')
        self.assertEqual(findings['google_signals']['state'], 'comprobado')
        self.assertEqual(findings['custom_dimensions']['state'], 'comprobado')
        self.assertEqual(findings['custom_dimensions']['evidence']['count'], 1)
        self.assertEqual(findings['ads_link']['state'], 'comprobado')
        self.assertFalse(findings['ads_link']['evidence']['ads_personalization_enabled'])
        self.assertNoPersonalData(out)


class EnhancedMeasurement(Base):
    def test_form_interactions_disabled_blocks(self):
        enhanced = dict(fx.ENHANCED, formInteractionsEnabled=False)
        out, findings = self.run_audit(enhanced=enhanced)
        self.assertEqual(findings['enhanced_measurement']['state'], 'conflicto')
        self.assertIn('formularios', findings['enhanced_measurement']['detail'])
        self.assertTrue(any(m['key'] == 'enhanced_measurement' for m in out['manual_review']))

    def test_stream_disabled_blocks(self):
        out, findings = self.run_audit(enhanced=dict(fx.ENHANCED, streamEnabled=False))
        self.assertEqual(findings['enhanced_measurement']['state'], 'conflicto')

    def test_permission_error_is_not_verified(self):
        def get(url):
            if 'enhancedMeasurementSettings' in url:
                raise e.APIProblem(403, 'insufficient_scope', 'forbidden')
            return fx.gtm_get(url)
        p = patch.object(api, 'get', side_effect=get); p.start(); self.addCleanup(p.stop)
        out = audit.audit(fx.CLIENT, 30)
        finding = next(f for f in out['findings'] if f['key'] == 'enhanced_measurement')
        self.assertEqual(finding['state'], 'no_comprobado')
        self.assertIn('insufficient_scope', finding['detail'])
        self.assertTrue(any(m['key'] == 'enhanced_measurement' for m in out['manual_review']))

    def test_no_web_stream_is_not_verified(self):
        out, findings = self.run_audit(streams={'dataStreams': []})
        self.assertEqual(findings['data_stream']['state'], 'conflicto')
        self.assertEqual(findings['enhanced_measurement']['state'], 'no_comprobado')


class KeyEvents(Base):
    def test_missing_key_event_is_pending_not_zero(self):
        # Fixture marks form_submit as key event; ask about another success event.
        out, findings = self.run_audit(lead_event='generate_lead')
        self.assertEqual(findings['key_events']['state'], 'pendiente')
        self.assertIn('generate_lead', findings['key_events']['detail'])

    def test_key_events_error_is_not_verified(self):
        def get(url):
            if 'keyEvents' in url:
                raise e.APIProblem(403, 'insufficient_scope', 'forbidden')
            return fx.gtm_get(url)
        p = patch.object(api, 'get', side_effect=get); p.start(); self.addCleanup(p.stop)
        out = audit.audit(fx.CLIENT, 30)
        finding = next(f for f in out['findings'] if f['key'] == 'key_events')
        self.assertEqual(finding['state'], 'no_comprobado')

    def test_observed_and_key_event_are_separate_findings(self):
        # form_submit is NOT in the observed fixture (lead_form_success is).
        out, findings = self.run_audit()
        self.assertEqual(findings['observed']['state'], 'pendiente')
        self.assertEqual(findings['key_events']['state'], 'comprobado')


class CustomDimensions(Base):
    def test_personal_like_dimension_blocks(self):
        dimensions = {'customDimensions': [
            {'name': 'properties/%s/customDimensions/1' % PROPERTY, 'displayName': 'Email del paciente',
             'parameterName': 'email_paciente', 'scope': 'USER'},
        ]}
        out, findings = self.run_audit(dimensions=dimensions)
        self.assertEqual(findings['custom_dimensions']['state'], 'conflicto')
        self.assertEqual(findings['custom_dimensions']['evidence']['personal_like'][0]['parameter_name'],
                         'email_paciente')
        self.assertTrue(any(m['key'] == 'custom_dimensions' for m in out['manual_review']))

    def test_health_like_dimension_blocks(self):
        dimensions = {'customDimensions': [
            {'name': 'properties/%s/customDimensions/1' % PROPERTY, 'displayName': 'Diagnóstico',
             'parameterName': 'diagnostico_consulta', 'scope': 'EVENT'},
        ]}
        _, findings = self.run_audit(dimensions=dimensions)
        self.assertEqual(findings['custom_dimensions']['state'], 'conflicto')

    def test_empty_dimension_list_is_pending(self):
        _, findings = self.run_audit(dimensions={'customDimensions': []})
        self.assertEqual(findings['custom_dimensions']['state'], 'pendiente')


class AdsLinkAndSignals(Base):
    def test_personalization_enabled_blocks(self):
        links = {'googleAdsLinks': [dict(fx.GOOGLE_ADS_LINKS['googleAdsLinks'][0],
                                        adsPersonalizationEnabled=True)]}
        out, findings = self.run_audit(ads_links=links)
        self.assertEqual(findings['ads_link']['state'], 'conflicto')
        self.assertIn('personalización', findings['ads_link']['detail'])
        self.assertTrue(any(m['key'] == 'ads_link' for m in out['manual_review']))

    def test_unlinked_account_is_pending(self):
        _, findings = self.run_audit(ads_links={'googleAdsLinks': [
            {'name': 'properties/%s/googleAdsLinks/9' % PROPERTY, 'customerId': '9999999999',
             'adsPersonalizationEnabled': False}]})
        self.assertEqual(findings['ads_link']['state'], 'pendiente')
        self.assertEqual(findings['ads_link']['evidence']['other_links_not_shown'], 1)

    def test_signals_enabled_is_reported_with_consent_note(self):
        _, findings = self.run_audit(signals=dict(fx.GOOGLE_SIGNALS, state='GOOGLE_SIGNALS_ENABLED'))
        self.assertEqual(findings['google_signals']['state'], 'comprobado')
        self.assertIn('consentimiento', findings['google_signals']['detail'])

    def test_short_retention_is_reported(self):
        _, findings = self.run_audit(retention=dict(fx.DATA_RETENTION, eventDataRetention='TWO_MONTHS'))
        self.assertEqual(findings['retention']['state'], 'pendiente')

    def test_auto_tagging_disabled_blocks(self):
        with patch.object(api, 'auto_tagging', return_value={'enabled': False}):
            self._patch_get()
            out = audit.audit(fx.CLIENT, 30)
        finding = next(f for f in out['findings'] if f['key'] == 'auto_tagging')
        self.assertEqual(finding['state'], 'conflicto')

    def test_missing_property_is_reported_as_unverified(self):
        client = {k: v for k, v in fx.CLIENT.items() if k != 'ga4_property'}
        self._patch_get()
        out = audit.audit(client, 30)
        states = {f['key']: f['state'] for f in out['findings']}
        self.assertEqual(states['data_stream'], 'no_comprobado')
        self.assertEqual(states['key_events'], 'no_comprobado')
        self.assertTrue(out['manual_review'])


class HTTP(Base):
    def test_endpoint_returns_audit(self):
        from altamira.web import app
        from tests.evidence import test_context_integration as integration
        fx_http = integration.ContextHTTP(); fx_http.setUp(); self.addCleanup(fx_http.tearDown)
        try:
            fx_http.clients[0]['ga4_property'] = PROPERTY
            self._patch_get()
            with patch.object(e, 'request', side_effect=fx.ga4_request):
                status, data = fx_http.req('/api/measurement/ga4/audit?client=daniela&days=30')
            self.assertEqual(status, 200, data)
            self.assertEqual(len(data['findings']), 9)
            self.assertIn('manual_review', data)
            for finding in data['findings']:
                self.assertNotIn('@', str(finding))
        finally:
            pass

    def test_endpoint_rejects_bad_event_and_period(self):
        from tests.evidence import test_context_integration as integration
        fx_http = integration.ContextHTTP(); fx_http.setUp(); self.addCleanup(fx_http.tearDown)
        fx_http.clients[0]['ga4_property'] = PROPERTY
        self._patch_get()
        with patch.object(e, 'request', side_effect=fx.ga4_request):
            self.assertEqual(fx_http.req('/api/measurement/ga4/audit?client=daniela&days=0')[0], 400)
            self.assertEqual(fx_http.req('/api/measurement/ga4/audit?client=daniela&lead_event=Email%20Paciente')[0], 400)


if __name__ == '__main__':
    unittest.main()
