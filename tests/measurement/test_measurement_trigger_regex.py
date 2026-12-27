"""Activadores de evento personalizado: `equals` y `matchRegex` con alternancia.

Encontrado en producción: los activadores reales de un contenedor usaban
`matchRegex` con `^(lead_form_success|free_call_form_success)$`, y el lector solo
entendía `equals`, así que la versión publicada se declaraba sin etiqueta del
evento (falso negativo). Aquí se fija el comportamiento correcto.
"""
import copy
import os
import unittest
from unittest.mock import patch

from altamira.core import engine as e
from altamira.measurement import measurement as api
from tests.support import measurement_fixtures as fx
from altamira.measurement import measurement_inventory as mi
from altamira.measurement import measurement_onboarding as onboarding
from altamira.measurement import measurement_workspace as mw

CLIENT = dict(fx.CLIENT)

REGEX_TRIGGER = {'triggerId': '12', 'name': 'Formularios-exito', 'type': 'customEvent',
                 'customEventFilter': [{'type': 'matchRegex', 'parameter': [
                     {'type': 'template', 'key': 'arg0', 'value': '{{_event}}'},
                     {'type': 'template', 'key': 'arg1', 'value': '^(lead_form_success|free_call_form_success)$'}]}]}
EQUALS_TRIGGER = {'triggerId': '2', 'name': 'lead_form_success', 'type': 'customEvent',
                  'parameter': [{'type': 'TEMPLATE', 'key': 'eventName', 'value': 'lead_form_success'}]}
VARIABLE_TRIGGER = {'triggerId': '13', 'name': 'Dinámico', 'type': 'customEvent',
                    'customEventFilter': [{'type': 'equals', 'parameter': [
                        {'type': 'template', 'key': 'arg0', 'value': '{{_event}}'},
                        {'type': 'template', 'key': 'arg1', 'value': '{{dlv - nombre_evento}}'}]}]}
WILDCARD_TRIGGER = {'triggerId': '14', 'name': 'Todo lead_', 'type': 'customEvent',
                    'customEventFilter': [{'type': 'matchRegex', 'parameter': [
                        {'type': 'template', 'key': 'arg0', 'value': '{{_event}}'},
                        {'type': 'template', 'key': 'arg1', 'value': '^lead_.*$'}]}]}


def published_with(trigger, event_tag='form_submit'):
    version = copy.deepcopy(fx.PUBLISHED)
    version['trigger'] = [trigger]
    version['tag'] = [t for t in version['tag'] if t.get('type') != 'gaawe']
    version['tag'].append({'tagId': '40', 'name': 'GA4 - ' + event_tag, 'type': 'gaawe',
                           'firingTriggerId': [trigger['triggerId']],
                           'parameter': [{'type': 'TEMPLATE', 'key': 'eventName', 'value': event_tag}]})
    return version


class TriggerReading(unittest.TestCase):
    def test_equals_is_read(self):
        self.assertEqual(mi._trigger_events(EQUALS_TRIGGER), (['lead_form_success'], []))
        self.assertTrue(mi.covers_event(EQUALS_TRIGGER, 'lead_form_success'))
        self.assertFalse(mi.covers_event(EQUALS_TRIGGER, 'free_call_form_success'))

    def test_regex_alternation_is_expanded(self):
        names, patterns = mi._trigger_events(REGEX_TRIGGER)
        self.assertEqual(names, ['free_call_form_success', 'lead_form_success'])
        self.assertEqual(patterns, [])
        self.assertTrue(mi.covers_event(REGEX_TRIGGER, 'lead_form_success'))
        self.assertTrue(mi.covers_event(REGEX_TRIGGER, 'free_call_form_success'))
        self.assertFalse(mi.covers_event(REGEX_TRIGGER, 'form_submit_attempt'))

    def test_wildcard_regex_is_matched_not_guessed(self):
        names, patterns = mi._trigger_events(WILDCARD_TRIGGER)
        self.assertEqual(names, [])
        self.assertEqual(patterns, ['^lead_.*$'])
        self.assertTrue(mi.covers_event(WILDCARD_TRIGGER, 'lead_form_success'))
        self.assertFalse(mi.covers_event(WILDCARD_TRIGGER, 'click_whatsapp'))

    def test_variable_condition_covers_nothing(self):
        names, patterns = mi._trigger_events(VARIABLE_TRIGGER)
        self.assertEqual((names, patterns), ([], []))
        self.assertFalse(mi.covers_event(VARIABLE_TRIGGER, 'lead_form_success'))

    def test_trigger_meta_exposes_names_and_patterns(self):
        meta = mi._trigger_meta(REGEX_TRIGGER)
        self.assertEqual(meta['event_names'], ['free_call_form_success', 'lead_form_success'])
        self.assertEqual(meta['event_name'], 'free_call_form_success')
        self.assertEqual(meta['regex_patterns'], [])


class ChainWithRegex(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {'DANIELA_ADS_CUSTOMER_ID': fx.CID}, clear=False)
        env.start(); self.addCleanup(env.stop)
        token = patch.object(e, 'token', return_value='fixture')
        token.start(); self.addCleanup(token.stop)

    def patch(self, **kw):
        p = patch.object(api, 'get', side_effect=lambda url: fx.gtm_get(url, **kw))
        p.start(); self.addCleanup(p.stop)

    def test_published_version_with_regex_trigger_counts_as_configured(self):
        self.patch(published_version=published_with(REGEX_TRIGGER))
        pub = mi.gtm_published(CLIENT)
        chain = mi.diagnostic_chain({'published': pub, 'workspaces': {'rows': []}},
                                    {'observed': {'status': 'rows', 'rows': [{'event': 'form_submit', 'eventCount': 5}]},
                                     'key_events': {'rows': [{'eventName': 'form_submit'}]}},
                                    {'rows': []}, event_name='lead_form_success', destination_event='form_submit')
        states = {s['key']: s['state'] for s in chain['steps']}
        self.assertEqual(states['trigger'], 'comprobado')
        self.assertEqual(states['tag'], 'comprobado')

    def test_draft_reuses_a_workspace_regex_trigger(self):
        workspace = {'workspaceId': fx.TEST_WORKSPACE, 'name': 'Prueba medición', 'tag': [], 'variable': [],
                     'trigger': [REGEX_TRIGGER]}
        self.patch(workspace=workspace)
        draft = mw.draft(CLIENT, {'kind': 'ga4_event_from_success', 'workspace_id': fx.TEST_WORKSPACE,
                                  'tag_name': 'GA4 - form_submit', 'signal_event': 'lead_form_success',
                                  'ga4_event_name': 'form_submit'})
        self.assertEqual(draft['status'], 'DRAFT')
        self.assertEqual([x['entity'] for x in draft['create']], ['tag'])
        self.assertEqual({x['entity']: x for x in draft['reuse']}['trigger']['id'], '12')

    def test_onboarding_verifies_publication_with_regex_trigger(self):
        self.patch(published_version=published_with(REGEX_TRIGGER))
        with patch.object(e, 'query', side_effect=lambda *a, **k: []), \
             patch.object(e, 'request', side_effect=lambda *a, **k: {'rows': [], 'dimensionHeaders': [{'name': 'eventName'}],
                                                                    'metricHeaders': [{'name': 'eventCount'}, {'name': 'keyEvents'}]}):
            out = onboarding.onboarding(CLIENT, 30)
        published = next(s for s in out['steps'] if s['key'] == 'published')
        gtm = next(s for s in out['steps'] if s['key'] == 'gtm')
        self.assertEqual(published['state'], 'verificado')
        self.assertEqual(gtm['state'], 'verificado')


if __name__ == '__main__':
    unittest.main()
