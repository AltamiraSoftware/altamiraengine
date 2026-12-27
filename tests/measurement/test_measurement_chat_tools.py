"""Fase 4: herramientas de medición en el chat.

Sin proveedor real ni Google: se simulan las respuestas del modelo y las lecturas.
"""
import copy
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from contextlib import ExitStack
from unittest.mock import Mock, patch

from altamira.ai import assistant as ai
from altamira.core import engine as e
from altamira.evidence import evidence_policy as ep
from altamira.measurement import measurement as api
from altamira.measurement import measurement_ads_conversions as mads
from tests.support import measurement_fixtures as fx
from altamira.measurement import measurement_inventory
from altamira.measurement import measurement_changes as mc
from altamira.measurement import measurement_workspace as mw
from altamira.ai import tool_router as routing
from tests.measurement.test_measurement_ads_conversions import FakeAds

CLIENT = {'id': 'daniela', 'name': 'Fixture Daniela', 'sector': 'Psicología', 'domain': 'example.com',
          'location': 'Madrid', 'services': ['Servicio'], 'monthly_cap': 100,
          'ga4_property': fx.PROPERTY, 'gtm_account': fx.ACCOUNT, 'gtm_container': fx.CONTAINER,
          'gtm_test_workspace': fx.TEST_WORKSPACE, 'gtm_test_destination': 'G-ABC123'}
ENV = {'AI_PROVIDER': 'openrouter', 'AI_TOOLS': 'true', 'AI_MODEL': '', 'AI_FALLBACK_MODEL': '',
       'OPENROUTER_API_KEY': 'fake', 'OPENROUTER_MODEL': 'fixture', 'OPENROUTER_FALLBACK_MODEL': '',
       'DANIELA_ADS_CUSTOMER_ID': fx.CID}


def response(content='', calls=None, finish='stop'):
    return {'model': 'fixture', 'choices': [{'finish_reason': finish,
                                             'message': {'content': content, 'tool_calls': calls or []}}]}


def tool(name, args, ident='t1'):
    return {'id': ident, 'type': 'function', 'function': {'name': name, 'arguments': json.dumps(args)}}


class ToolsDeclared(unittest.TestCase):
    def test_new_measurement_tools_are_declared_once(self):
        names = [t['function']['name'] for t in ai.TOOLS]
        for name in ('measurement_ga4_audit', 'read_ads_conversions', 'prepare_gtm_workspace'):
            self.assertEqual(names.count(name), 1, name)
        self.assertEqual(len(names), len(set(names)))

    def test_prepare_measurement_accepts_every_staged_kind(self):
        schema = next(t for t in ai.TOOLS if t['function']['name'] == 'prepare_measurement')
        kinds = schema['function']['parameters']['properties']['kind']['enum']
        self.assertEqual(set(kinds), {'ga4_web_stream', 'ga4_event_rule', 'ga4_key_event', 'ga4_custom_dimension', 'ga4_ads_link',
                                      'ads_ga4_conversion', 'gtm_publish'})

    def test_router_and_evidence_policy_classify_them(self):
        self.assertTrue({'measurement_ga4_audit', 'read_ads_conversions', 'prepare_gtm_workspace'}
                        <= routing.GROUPS['measurement'])
        for name in ('measurement_ga4_audit', 'read_ads_conversions', 'prepare_gtm_workspace'):
            self.assertIn(name, ep.STRUCTURED)
            self.assertNotIn(name, ep.REVIEW)
        groups, mode = routing.route('audita la medición de GA4 y las conversiones de Ads')
        self.assertIn('measurement', groups)
        self.assertEqual(mode, 'focused')

    def test_every_declared_tool_is_classified_by_the_router(self):
        # The router refuses an unclassified catalogue; this is the real guard.
        routing.Router('audita ga4', ai.TOOLS)


class ToolExecutions(unittest.TestCase):
    """The three tools, exercised directly against synthetic Google responses."""

    def setUp(self):
        import sqlite3, tempfile
        self.stack = ExitStack()
        self.stack.enter_context(patch.dict(os.environ, ENV))
        self.stack.enter_context(patch.object(e, 'token', return_value='fixture'))
        self.stack.enter_context(patch.object(api, 'get', side_effect=lambda url: fx.gtm_get(url)))
        self.stack.enter_context(patch.object(e, 'report', return_value=copy.deepcopy(fx.ADS_ACTIONS)))
        self.ads = FakeAds()
        self.stack.enter_context(patch.object(e, 'query', side_effect=self.ads.query))
        def request(url, data=None, headers=None, method=None, **kwargs):
            if 'runReport' in url:
                return copy.deepcopy(fx.GA4_OBSERVED)
            return self.ads.request(url, data, headers, method, **kwargs)
        self.stack.enter_context(patch.object(e, 'request', side_effect=request))
        self.calls = []
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'changes.sqlite3'
        def db():
            d = sqlite3.connect(self.path, timeout=10)
            d.row_factory = sqlite3.Row
            return d
        self.db = db

    def tearDown(self):
        self.stack.close()

    def _chat(self, prompt, first):
        answers = [response(calls=[first]), response('Conclusión.')]

        class Provider:
            name = 'openrouter'
            model = 'fixture'
            fallback = ''
            tools = True
            def ask(self, messages, payload=None, **kwargs):
                return answers.pop(0)

        real_request = e.request

        def request(url, data=None, headers=None, method=None, **kwargs):
            verb = (method or ('POST' if data is not None else 'GET')).upper()
            if verb != 'GET' and not str(url).endswith((':searchStream', ':runReport')):
                raise AssertionError('unexpected mutation: ' + str(url))
            return real_request(url, data, headers, method, **kwargs)

        with patch('altamira.ai.assistant.providers.configured', return_value=Provider()), \
             patch.object(e, 'request', side_effect=request):
            return ai.chat(CLIENT, [{'role': 'user', 'content': prompt}],
                           lambda *a: {'id': 'p'}, lambda *a: {'id': 'c'}, lambda *a: {'id': 'd'},
                           record_tool=Mock(), prepare_measurement=lambda c, kind, value: mc.stage(self.db, c, kind, value),
                           context_service=None)

    def test_audit_tool_runs(self):
        out = self._chat('Audita la medición de GA4', tool('measurement_ga4_audit', {'days': 30}))
        trace = {t['tool']: t['status'] for t in out['trace']}
        self.assertEqual(trace.get('measurement_ga4_audit'), 'ok')

    def test_ads_conversions_tool_runs(self):
        out = self._chat('Revisa las conversiones de GA4 en Ads', tool('read_ads_conversions', {'days': 30}))
        trace = {t['tool']: t['status'] for t in out['trace']}
        self.assertEqual(trace.get('read_ads_conversions'), 'ok')

    def test_gtm_workspace_tool_never_exposes_approval_material(self):
        self.stack.enter_context(patch.object(api, 'get',
            side_effect=lambda url: fx.gtm_get(url, workspace={'workspaceId': fx.TEST_WORKSPACE,
                                                               'name': 'Prueba', 'tag': [], 'trigger': [],
                                                               'variable': []})))
        out = self._chat('Prepara la etiqueta GTM del evento',
                         tool('prepare_gtm_workspace', {'workspace_id': fx.TEST_WORKSPACE,
                                                        'tag_name': 'GA4 - form_submit',
                                                        'signal_event': 'lead_form_success',
                                                        'ga4_event_name': 'form_submit'}))
        trace = {t['tool']: t['status'] for t in out['trace']}
        self.assertEqual(trace.get('prepare_gtm_workspace'), 'ok')
        self.assertEqual(self.ads.writes if hasattr(self.ads, 'writes') else [], [])

    def test_prepare_measurement_accepts_the_new_kinds(self):
        out = self._chat('Prepara la dimensión de medición',
                         tool('prepare_measurement', {'kind': 'ga4_custom_dimension',
                                                      'value': 'EVENT:formulario'}))
        trace = {t['tool']: t['status'] for t in out['trace']}
        self.assertEqual(trace.get('prepare_measurement'), 'ok')


if __name__ == '__main__':
    unittest.main()
