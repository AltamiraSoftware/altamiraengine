"""Regresiones de los cuatro puntos del informe del auditor.

Cada discrepancia reproducida tiene aquí su prueba negativa: el comportamiento
anterior (que la producía) hace fallar estas pruebas.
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
from altamira.measurement import measurement_inventory as mi
from altamira.measurement import measurement_onboarding as onboarding
from altamira.measurement import measurement_workspace as mw

CID = fx.CID
RESOURCE = 'customers/%s/conversionActions/777' % CID
OTHER_PROPERTY = '999888777'
CLIENT = dict(fx.CLIENT)


def ga4_action(*, status='ENABLED', primary=False, event='form_submit', property_id=fx.PROPERTY,
               owner=CID, resource=RESOURCE, action_id='777'):
    return {'conversionAction': {
        'id': action_id, 'resourceName': resource, 'name': 'Conversión ' + event, 'status': status,
        'primaryForGoal': primary, 'category': 'SUBMIT_LEAD_FORM', 'origin': 'GOOGLE_ANALYTICS_4',
        'type': 'GOOGLE_ANALYTICS_4_CUSTOM', 'ownerCustomer': 'customers/' + owner if owner else '',
        'googleAnalytics4Settings': {'propertyId': property_id, 'propertyName': 'Propiedad',
                                     'eventName': event}}}


class FakeAds:
    """Ads synthetic: conversion actions, evidence rows and goals."""

    def __init__(self, actions=None, conversion_rows=1, goals=None):
        self.actions = actions if actions is not None else [ga4_action(primary=False)]
        self.conversion_rows = conversion_rows
        self.goals = goals if goals is not None else [{'customerConversionGoal': {
            'category': 'SUBMIT_LEAD_FORM', 'origin': 'GOOGLE_ANALYTICS_4', 'biddable': True}}]
        self.writes = []

    def query(self, c, q, limit=500):
        if 'segments.date' in q:
            if not self.conversion_rows:
                return []
            return [{'segments': {'conversionAction': self.actions[0]['conversionAction']['resourceName']},
                     'metrics': {'conversions': 3.0}}]
        if 'customer_conversion_goal' in q:
            return copy.deepcopy(self.goals)
        if 'campaign_conversion_goal' in q:
            return [{'campaign': {'id': '10', 'name': 'Fixture campaña'},
                     'campaignConversionGoal': {'category': 'SUBMIT_LEAD_FORM', 'origin': 'GOOGLE_ANALYTICS_4',
                                                'biddable': True}}]
        if 'FROM campaign' in q:
            return [{'campaign': {'id': '10', 'name': 'Fixture campaña', 'status': 'ENABLED'}},
                    {'campaign': {'id': '11', 'name': 'Pausada', 'status': 'PAUSED'}}]
        if 'auto_tagging_enabled' in q:
            return [{'customer': {'id': CID, 'autoTaggingEnabled': True}}]
        assert 'GOOGLE_ANALYTICS_4_CUSTOM' in q, q
        return [copy.deepcopy(a) for a in self.actions]

    def request(self, url, data=None, headers=None, method=None, **kwargs):
        self.writes.append({'url': url, 'body': copy.deepcopy(data), 'method': method})
        return {}


class Base(unittest.TestCase):
    def setUp(self):
        self.stack = []
        env = patch.dict(os.environ, {'DANIELA_ADS_CUSTOMER_ID': CID}, clear=False)
        env.start(); self.addCleanup(env.stop)
        for flag in ('ALLOW_ADS_WRITE', 'ALLOW_ADS_CONVERSION_WRITE', 'ALLOW_MEASUREMENT_WRITE',
                     'ALLOW_GTM_PUBLISH', 'ALLOW_GTM_CREATE_VERSION', 'ALLOW_GTM_WORKSPACE_WRITE'):
            os.environ.pop(flag, None)
        token = patch.object(e, 'token', return_value='fixture')
        token.start(); self.addCleanup(token.stop)
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'changes.sqlite3'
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
        pass


# ───────────────────────── 1. Objetivos de Ads ─────────────────────────
class ProtectedGoals(Base):
    def test_foreign_property_is_blocked(self):
        self.ads.actions = [ga4_action(primary=False, property_id=OTHER_PROPERTY)]
        with self.assertRaisesRegex(e.Problem, 'otra propiedad GA4'):
            mads.plan(CLIENT, 'form_submit')

    def test_foreign_owner_is_blocked(self):
        self.ads.actions = [ga4_action(primary=False, owner='9999999999')]
        with self.assertRaisesRegex(e.Problem, 'titular'):
            mads.plan(CLIENT, 'form_submit')

    def test_foreign_customer_resource_is_blocked(self):
        self.ads.actions = [ga4_action(primary=False,
                                       resource='customers/9999999999/conversionActions/777')]
        with self.assertRaisesRegex(e.Problem, 'otra cuenta de Ads'):
            mads.plan(CLIENT, 'form_submit')

    def test_expected_event_mismatch_is_blocked(self):
        self.ads.actions = [ga4_action(primary=False, event='click_whatsapp')]
        with self.assertRaisesRegex(e.Problem, 'se esperaba form_submit'):
            mads.plan(CLIENT, '777', expected_event='form_submit')

    def test_promotion_without_attribution_rows_is_blocked(self):
        self.ads.actions = [ga4_action(primary=False)]
        self.ads.conversion_rows = 0
        with self.assertRaisesRegex(e.Problem, 'no se promueve a principal'):
            mads.plan(CLIENT, 'form_submit')

    def test_ambiguous_actions_are_blocked(self):
        self.ads.actions = [ga4_action(primary=False),
                            ga4_action(primary=False, action_id='778',
                                       resource='customers/%s/conversionActions/778' % CID)]
        with self.assertRaisesRegex(e.Problem, 'varias conversiones'):
            mads.plan(CLIENT, 'form_submit')

    def test_impact_is_shown_before_promoting(self):
        self.ads.actions = [ga4_action(primary=False),
                            ga4_action(status='ENABLED', primary=True, event='click_whatsapp',
                                       action_id='780', resource='customers/%s/conversionActions/780' % CID)]
        out = mads.plan(CLIENT, 'form_submit')
        self.assertEqual(out['operation'], 'primary')
        self.assertEqual(out['impact']['category'], 'SUBMIT_LEAD_FORM')
        self.assertEqual(out['impact']['customer_goals'], [{'biddable': True}])
        self.assertEqual([c['name'] for c in out['impact']['affected_campaigns']], ['Fixture campaña'])
        self.assertIn('no basta para preservar la señal', out['impact']['note'])
        self.assertTrue(any('no preserva la señal' in w for w in out['warnings']))
        self.assertTrue(any('Otras acciones principales' in w and 'click_whatsapp' in w
                            for w in out['warnings']))

    def test_unreadable_impact_blocks_the_promotion(self):
        self.ads.actions = [ga4_action(primary=False)]
        def query(c, q, limit=500):
            if 'customer_conversion_goal' in q:
                raise e.APIProblem(403, 'authorizationError', 'sin permiso')
            return FakeAds(actions=self.ads.actions).query(c, q, limit)
        with patch.object(e, 'query', side_effect=query):
            with self.assertRaisesRegex(e.Problem, 'efecto sobre objetivos'):
                mads.plan(CLIENT, 'form_submit')

    def test_conversions_have_their_own_permission(self):
        item = mc.stage(self.db, CLIENT, 'ads_ga4_conversion', 'form_submit')
        with patch.dict(os.environ, {'ALLOW_ADS_WRITE': 'true'}):
            with self.assertRaisesRegex(e.Problem, 'ALLOW_ADS_CONVERSION_WRITE'):
                mc.approve(self.db, CLIENT, item['id'], item['fingerprint'], item['confirmation'],
                           True, self.invalidate)
        self.assertEqual(self.ads.writes, [])

    def test_enabling_does_not_need_attribution_rows(self):
        # Importing a hidden conversion is how data starts flowing: no rows required.
        self.ads.actions = [ga4_action(status='HIDDEN', primary=False)]
        self.ads.conversion_rows = 0
        self.assertEqual(mads.plan(CLIENT, 'form_submit')['operation'], 'enable')


# ───────────────────────── 2. Escrituras GA4 ─────────────────────────
class Ga4Writes(Base):
    def setUp(self):
        super().setUp()
        from tests.measurement.test_measurement_ga4_changes import FakeGA4
        self.ga4 = FakeGA4()
        p = patch.object(api, 'get', side_effect=self.ga4.get)
        p.start(); self.addCleanup(p.stop)
        q = patch.object(e, 'request', side_effect=self._write)
        q.start(); self.addCleanup(q.stop)

    def _write(self, url, data=None, headers=None, method=None, **kwargs):
        self.ads.writes.append({'url': url, 'body': copy.deepcopy(data), 'method': method})
        return self.ga4.request(url, data, headers, method, **kwargs)

    def _get(self, **kw):
        from tests.measurement.test_measurement_ga4_changes import FakeGA4
        self.ga4 = FakeGA4(dimensions=kw.get('dimensions', {}).get('customDimensions')
                           if kw.get('dimensions') else None,
                           links=kw.get('ads_links', {}).get('googleAdsLinks') if kw.get('ads_links') else None)
        p = patch.object(api, 'get', side_effect=self.ga4.get)
        p.start(); self.addCleanup(p.stop)

    def test_ads_link_patch_always_carries_the_update_mask(self):
        self._get(ads_links={'googleAdsLinks': [dict(fx.GOOGLE_ADS_LINKS['googleAdsLinks'][0],
                                                     adsPersonalizationEnabled=True)]})
        detail = mc.ads_link_preview(CLIENT, CID)
        self.assertEqual(detail['operation'], 'update')
        item = mc.stage(self.db, CLIENT, 'ga4_ads_link', CID)
        with patch.dict(os.environ, {'ALLOW_MEASUREMENT_WRITE': 'true'}):
            out = mc.approve(self.db, CLIENT, item['id'], item['fingerprint'], item['confirmation'],
                             True, self.invalidate)
        self.assertEqual(out['status'], 'VERIFIED')
        patch_call = self.ads.writes[0]
        self.assertEqual(patch_call['method'], 'PATCH')
        self.assertIn('updateMask=adsPersonalizationEnabled', patch_call['url'])

    def test_event_dimension_never_sends_the_user_only_field(self):
        self._get(dimensions={'customDimensions': []})
        item = mc.stage(self.db, CLIENT, 'ga4_custom_dimension', 'EVENT:formulario')
        self.assertIsNone(item['diff']['ads_personalization_field'])
        with patch.dict(os.environ, {'ALLOW_MEASUREMENT_WRITE': 'true'}):
            mc.approve(self.db, CLIENT, item['id'], item['fingerprint'], item['confirmation'],
                       True, self.invalidate)
        body = self.ads.writes[0]['body']
        self.assertNotIn('disallowAdsPersonalization', body)
        self.assertEqual(body['scope'], 'EVENT')

    def test_dimension_read_back_does_not_claim_personalization(self):
        self._get(dimensions={'customDimensions': []})
        item = mc.stage(self.db, CLIENT, 'ga4_custom_dimension', 'EVENT:formulario')
        with patch.dict(os.environ, {'ALLOW_MEASUREMENT_WRITE': 'true'}):
            out = mc.approve(self.db, CLIENT, item['id'], item['fingerprint'], item['confirmation'],
                             True, self.invalidate)
        self.assertIn('no aplicable', out['result']['read_back'][0]['ads_personalization_field'])

    def test_dimension_with_lost_display_name_is_review_required(self):
        self._get(dimensions={'customDimensions': []})
        item = mc.stage(self.db, CLIENT, 'ga4_custom_dimension', 'EVENT:formulario')
        original = api.custom_dimensions

        def dimensions(c):
            out = original(c)
            for row in out['rows']:
                row['display_name'] = 'otro'
            return out
        with patch.dict(os.environ, {'ALLOW_MEASUREMENT_WRITE': 'true'}), \
             patch.object(api, 'custom_dimensions', side_effect=dimensions):
            out = mc.approve(self.db, CLIENT, item['id'], item['fingerprint'], item['confirmation'],
                             True, self.invalidate)
        self.assertEqual(out['status'], 'REVIEW_REQUIRED')

    def test_servicio_solicitado_is_out_of_the_pilot(self):
        with self.assertRaisesRegex(e.Problem, 'lista permitida'):
            mc.dimension_preview(CLIENT, 'EVENT:servicio_solicitado')

    def test_values_warning_is_always_shown(self):
        self._get(dimensions={'customDimensions': []})
        detail = mc.dimension_preview(CLIENT, 'EVENT:formulario')
        self.assertIn('VALORES', detail['values_warning'])
        self.assertIn('salud', detail['values_warning'])


# ───────────────────────── 3. Aprobación de versiones GTM ─────────────────────────
RAW_WORKSPACE = {
    'workspaceId': fx.TEST_WORKSPACE, 'name': 'Prueba medición', 'fingerprint': 'fp-ws',
    'tag': [{'tagId': '40', 'name': 'GA4 - form_submit', 'type': 'gaawe', 'firingTriggerId': ['12'],
             'parameter': [{'type': 'TEMPLATE', 'key': 'eventName', 'value': 'form_submit'},
                           {'type': 'TEMPLATE', 'key': 'measurementIdOverride', 'value': 'G-ABC123'}]}],
    'trigger': [{'triggerId': '12', 'name': 'Formularios-exito', 'type': 'customEvent',
                 'customEventFilter': [{'type': 'equals', 'parameter': [
                     {'type': 'template', 'key': 'arg0', 'value': '{{_event}}'},
                     {'type': 'template', 'key': 'arg1', 'value': 'lead_form_success'}]}]}],
    'variable': [{'variableId': '20', 'name': 'DLV - form_key', 'type': 'v',
                  'parameter': [{'type': 'TEMPLATE', 'key': 'name', 'value': 'form_key'}]}],
}


def raw_workspace(**over):
    ws = copy.deepcopy(RAW_WORKSPACE)
    for key, value in over.items():
        ws[key] = value
    return ws


class WorkspaceFingerprint(Base):
    def _read(self, ws):
        def get(url):
            if url.endswith('/tags'):
                return {'tag': copy.deepcopy(ws.get('tag', []))}
            if url.endswith('/triggers'):
                return {'trigger': copy.deepcopy(ws.get('trigger', []))}
            if url.endswith('/variables'):
                return {'variable': copy.deepcopy(ws.get('variable', []))}
            return {'workspaceId': fx.TEST_WORKSPACE, 'name': ws.get('name', 'Prueba'),
                    'fingerprint': 'fp-ws'}
        return get

    def fingerprint(self, ws):
        with patch.object(api, 'get', side_effect=self._read(ws)):
            return mw.inspection(CLIENT, fx.TEST_WORKSPACE)['fingerprint']

    def test_base_fingerprint_is_stable(self):
        self.assertEqual(self.fingerprint(raw_workspace()), self.fingerprint(raw_workspace()))

    def test_destination_change_moves_the_fingerprint(self):
        changed = raw_workspace(tag=[{**RAW_WORKSPACE['tag'][0],
                                     'parameter': [{'type': 'TEMPLATE', 'key': 'eventName', 'value': 'form_submit'},
                                                   {'type': 'TEMPLATE', 'key': 'measurementIdOverride',
                                                    'value': 'G-OTRA123'}]}])
        self.assertNotEqual(self.fingerprint(raw_workspace()), self.fingerprint(changed))

    def test_trigger_change_moves_the_fingerprint(self):
        changed = raw_workspace(trigger=[{**RAW_WORKSPACE['trigger'][0], 'triggerId': '13'}],
                                tag=[{**RAW_WORKSPACE['tag'][0], 'firingTriggerId': ['13']}])
        self.assertNotEqual(self.fingerprint(raw_workspace()), self.fingerprint(changed))

    def test_parameter_change_moves_the_fingerprint(self):
        changed = raw_workspace(variable=[{**RAW_WORKSPACE['variable'][0],
                                          'parameter': [{'type': 'TEMPLATE', 'key': 'name', 'value': 'otra_clave'}]}])
        self.assertNotEqual(self.fingerprint(raw_workspace()), self.fingerprint(changed))

    def test_stale_fingerprint_blocks_create_version(self):
        with patch.dict(os.environ, {'ALLOW_GTM_CREATE_VERSION': 'true'}):
            with patch.object(api, 'get', side_effect=self._read(raw_workspace())):
                fingerprint = mw.inspection(CLIENT, fx.TEST_WORKSPACE)['fingerprint']
            with patch.object(api, 'get', side_effect=self._read(raw_workspace(variable=[]))):
                with self.assertRaisesRegex(e.Problem, 'cambió desde la inspección'):
                    mw.create_version(CLIENT, fx.TEST_WORKSPACE, name='v6', fingerprint=fingerprint,
                                      confirm='CREAR VERSION 9', reviewed=True)


class CreateVersionOutcome(Base):
    def _env(self, response):
        calls = []

        def get(url):
            if url.endswith('/tags'):
                return {'tag': []}
            if url.endswith('/triggers'):
                return {'trigger': []}
            if url.endswith('/variables'):
                return {'variable': []}
            if '/version_headers' in url:
                return {'containerVersionHeader': [{'containerVersionId': '6', 'name': 'v6'}]}
            return {'workspaceId': fx.TEST_WORKSPACE, 'name': 'Prueba', 'fingerprint': 'fp-ws'}

        def request(url, data=None, headers=None, method=None, **kwargs):
            calls.append({'url': url, 'body': data})
            return response
        return get, request, calls

    def create(self, response):
        get, request, calls = self._env(response)
        with patch.dict(os.environ, {'ALLOW_GTM_CREATE_VERSION': 'true'}), \
             patch.object(api, 'get', side_effect=get), \
             patch.object(e, 'request', side_effect=request):
            fingerprint = mw.inspection(CLIENT, fx.TEST_WORKSPACE)['fingerprint']
            out = mw.create_version(CLIENT, fx.TEST_WORKSPACE, name='v6', fingerprint=fingerprint,
                                    confirm='CREAR VERSION 9', reviewed=True, db=self.db)
        return out, calls

    def test_response_without_version_id_is_review_required(self):
        out, _ = self.create({'containerVersion': {'name': 'v6'}})
        self.assertEqual(out['status'], 'REVIEW_REQUIRED')
        self.assertIn('ID de versión', out['message'])
        self.assertTrue(out['workspace_consumed'])

    def test_compiler_error_is_review_required(self):
        out, _ = self.create({'containerVersion': {'containerVersionId': '6', 'name': 'v6'},
                              'compilerError': True})
        self.assertEqual(out['status'], 'REVIEW_REQUIRED')
        self.assertIn('compilación', out['message'])

    def test_unsynchronized_workspace_is_review_required(self):
        out, _ = self.create({'containerVersion': {'containerVersionId': '6', 'name': 'v6'},
                              'syncStatus': False})
        self.assertEqual(out['status'], 'REVIEW_REQUIRED')
        self.assertIn('sincronización', out['message'])

    def test_version_missing_from_the_container_is_review_required(self):
        out, _ = self.create({'containerVersion': {'containerVersionId': '99', 'name': 'v6'}})
        self.assertEqual(out['status'], 'REVIEW_REQUIRED')
        self.assertIn('no aparece', out['message'])

    def test_success_states_that_google_consumed_the_workspace(self):
        out, calls = self.create({'containerVersion': {'containerVersionId': '6', 'name': 'v6'},
                                  'syncStatus': True})
        self.assertEqual(out['status'], 'VERSION_CREATED')
        self.assertTrue(out['workspace_consumed'])
        self.assertIn('CONSUME el workspace', out['note'])
        self.assertFalse(out['published'])

    def test_publication_of_a_foreign_version_is_blocked(self):
        # A version whose path/container is not the authorized sandbox container.
        def get(url):
            if url.endswith('/versions:live'):
                return {'containerVersionId': '5', 'path': 'accounts/%s/containers/%s/versions/5'
                        % (fx.ACCOUNT, fx.CONTAINER), 'fingerprint': 'fp'}
            if '/versions/' in url:
                return {'containerVersionId': '9', 'path': 'accounts/1/containers/2/versions/9',
                        'fingerprint': 'fp', 'accountId': '1', 'containerId': '2'}
            return {'containerVersionHeader': []}
        with patch.dict(os.environ, {'ALLOW_GTM_PUBLISH': 'true'}), \
             patch.object(api, 'get', side_effect=get):
            with self.assertRaisesRegex(e.Problem, 'no verificable|no pertenece al contenedor autorizado'):
                mc.compare_versions(CLIENT, '9')


# ───────────────────────── 4. Qué significa «verificado» ─────────────────────────
def published_snapshot(*, paused=False, wired=True, destination='G-ABC123', event='form_submit',
                       trigger=None, extra_tag=None):
    snapshot = {'state': 'published', 'version': '7',
                'tags': [{'tagId': '40', 'name': 'GA4 - ' + event, 'type': 'gaawe',
                          'firingTriggerId': ['12'] if wired else ['99'], 'paused': paused,
                          'event_name': event, 'measurement_id': destination,
                          'firingTriggerId_list': []}],
                'triggers': [trigger or {'triggerId': '12', 'name': 'Formularios-exito',
                                         'type': 'customEvent', 'event_names': ['lead_form_success'],
                                         'regex_patterns': []}],
                'variables': []}
    if extra_tag:
        snapshot['tags'].append(extra_tag)
    return snapshot


class VerifiedMeans(Base):
    def check(self, snapshot, expected='G-ABC123'):
        return mi.effective_check(snapshot, signal_event='lead_form_success', event_name='form_submit',
                                  expected_destination=expected)

    def test_active_wired_tag_is_verified(self):
        self.assertEqual(self.check(published_snapshot())['state'], 'comprobado')

    def test_paused_tag_is_not_verified(self):
        out = self.check(published_snapshot(paused=True))
        self.assertEqual(out['state'], 'pendiente')
        self.assertIn('pausada', out['reason'])

    def test_tag_disconnected_from_the_trigger_is_not_verified(self):
        out = self.check(published_snapshot(wired=False))
        self.assertEqual(out['state'], 'pendiente')
        self.assertIn('no dispara', out['reason'])

    def test_wrong_destination_is_a_conflict(self):
        out = self.check(published_snapshot(destination='G-OTRA123'))
        self.assertEqual(out['state'], 'conflicto')

    def test_uncertain_regex_is_pending(self):
        trigger = {'triggerId': '12', 'name': 'Dinámico', 'type': 'customEvent',
                   'event_names': [], 'regex_patterns': [r'lead_(?:\w+)$']}
        out = self.check(published_snapshot(trigger=trigger))
        self.assertEqual(out['state'], 'pendiente')
        self.assertIn('expresión regular', out['reason'])

    def test_two_active_tags_are_ambiguous(self):
        extra = {'tagId': '41', 'name': 'GA4 - form_submit (2)', 'type': 'gaawe', 'firingTriggerId': ['12'],
                 'paused': False, 'event_name': 'form_submit', 'measurement_id': 'G-ABC123'}
        out = self.check(published_snapshot(extra_tag=extra))
        self.assertEqual(out['state'], 'pendiente')
        self.assertIn('ambigua', out['reason'])

    def test_onboarding_and_inventory_agree(self):
        snapshot = published_snapshot(paused=True)
        chain = mi.diagnostic_chain({'published': snapshot, 'workspaces': {'rows': []}},
                                    {'property': fx.PROPERTY, 'stream': {'measurement_id': 'G-ABC123'},
                                     'observed': {'status': 'rows', 'rows': []},
                                     'key_events': {'rows': []}},
                                    {'rows': []}, event_name='lead_form_success',
                                    destination_event='form_submit')
        steps = {s['key']: s for s in chain['steps']}
        self.assertEqual(steps['tag']['state'], 'pendiente')
        self.assertIn('pausada', steps['tag']['detail'])
        self.assertEqual(self.check(snapshot)['state'], 'pendiente')

    def test_states_stay_independent(self):
        # Published config verified while the event is not observed and nothing is
        # attributed in Ads: three different facts, never collapsed.
        snapshot = published_snapshot()
        chain = mi.diagnostic_chain({'published': snapshot, 'workspaces': {'rows': []}},
                                    {'property': fx.PROPERTY, 'stream': {'measurement_id': 'G-ABC123'},
                                     'observed': {'status': 'no_rows', 'rows': []},
                                     'key_events': {'rows': []}},
                                    {'rows': []}, event_name='lead_form_success',
                                    destination_event='form_submit')
        steps = {s['key']: s for s in chain['steps']}
        self.assertEqual(steps['tag']['state'], 'comprobado')
        self.assertEqual(steps['observed']['state'], 'pendiente')
        self.assertEqual(steps['ads_action']['state'], 'pendiente')

    def test_onboarding_uses_the_same_checker_and_blocks_foreign_ads_action(self):
        snapshot = published_snapshot()
        with patch.object(api, 'get', side_effect=lambda url: fx.gtm_get(url)), \
             patch.object(mi, 'gtm_published', return_value=snapshot), \
             patch.object(e, 'query', side_effect=self.ads.query), \
             patch.object(e, 'request', side_effect=lambda *a, **k: {
                 'dimensionHeaders': [{'name': 'eventName'}],
                 'metricHeaders': [{'name': 'eventCount'}, {'name': 'keyEvents'}],
                 'rows': [{'dimensionValues': [{'value': 'form_submit'}],
                           'metricValues': [{'value': '9'}, {'value': '9'}]}], 'rowCount': 1}):
            self.ads.actions = [ga4_action(status='ENABLED', primary=True, property_id=OTHER_PROPERTY,
                                          resource='customers/9999999999/conversionActions/900')]
            out = onboarding.onboarding(CLIENT, 30, event='form_submit')
        steps = {s['key']: s for s in out['steps']}
        self.assertEqual(steps['ads_conversion']['state'], 'conflicto')
        self.assertIn('homónima', steps['ads_conversion']['detail'])

    def test_preview_step_explains_quick_preview(self):
        with patch.object(api, 'get', side_effect=lambda url: fx.gtm_get(url)), \
             patch.object(e, 'query', side_effect=self.ads.query), \
             patch.object(e, 'request', side_effect=lambda *a, **k: {'rows': [], 'status': 'rows'}):
            out = onboarding.onboarding(CLIENT, 30)
        preview = next(s for s in out['steps'] if s['key'] == 'preview')
        self.assertEqual(preview['state'], 'manual')
        self.assertIn('quick_preview', preview['detail'])
        self.assertIn('Tag Assistant', preview['action'])


if __name__ == '__main__':
    unittest.main()
