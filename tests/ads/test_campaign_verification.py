"""Creation, live check and policy eligibility are three different facts. Simulated Google."""
import os
import unittest
from unittest.mock import patch

from altamira.ads import campaign_verification as cv
from altamira.ads import optimization as o
from altamira.core import engine as e
from altamira.measurement import measurement_gate as mg
from altamira.web import app
from tests.support import policy_fixture as fx
from tests.support.google_account import BASE
from tests.support.pilot_http import PilotHTTP

TARGET = BASE + '/campaigns/77'
SAFE = {**fx.PLAN, 'name': 'Campaña sin salud', 'groups': [{**fx.PLAN['groups'][0], 'keywords': [{'text': 'terapia online', 'match': 'PHRASE'}, {'text': 'consulta online', 'match': 'EXACT'}]}]}
WRITE = {'ALLOW_ADS_WRITE': 'true'}


class Cycle(PilotHTTP):
    def setUp(self):
        super().setUp()
        self.c = self.clients[0]
        self.account = self.google.account
        self.stack.enter_context(patch.object(e, 'report', side_effect=self.live))

    def live(self, c, kind, *a):
        if kind == 'account':
            return [{'customer': {'currencyCode': 'EUR'}}]
        if kind == 'conversions':
            return self.account.query('SELECT x FROM conversion_action')
        return self.account.query('SELECT x FROM campaign') if kind == 'inventory' else []

    def launch(self, plan=None):
        self.rec = app.save_plan(self.c, plan or SAFE)
        body = {'client': 'daniela', 'id': self.rec['id'], 'confirm': SAFE['name']}
        with patch.dict(os.environ, WRITE):
            return self.req('/api/plans/validate-apply', body)

    def recheck(self):
        return self.req('/api/plans/verify', {'client': 'daniela', 'id': self.rec['id']})

    def made(self):
        return self.account.campaigns['77']

    def test_created_and_verified_piece_by_piece(self):
        status, rec = self.launch()
        self.assertEqual((status, rec['status']), (200, 'VERIFIED_PAUSED'), rec)
        found = rec['result']['verification']
        self.assertEqual((found['campaign'], found['campaign_status'], found['different'], found['unread']), (TARGET, 'PAUSED', [], []))
        self.assertEqual({x['item'] for x in found['checks'] if x['ok']}, {'Nombre', 'Estado', 'Tipo y puja', 'Presupuesto diario', 'Redes', 'Alcance geográfico', 'Ubicaciones', 'Negativas', 'Grupos', 'Keywords', 'Anuncios'})
        self.assertEqual(found['eligibility']['state'], 'ELIGIBLE')

    def test_each_difference_is_detected(self):
        self.launch()
        cases = {'Presupuesto diario': lambda m: m['budget'].update(amountMicros='9000000'), 'Ubicaciones': lambda m: m['criteria'].append({'type': 'LOCATION', 'location': {'geoTargetConstant': 'geoTargetConstants/2724'}}),
                 'Negativas': lambda m: m['criteria'].__setitem__(slice(None), [x for x in m['criteria'] if x['type'] == 'LOCATION']), 'Keywords': lambda m: m['keywords'].pop(), 'Anuncios': lambda m: m['ads'][0]['ad'].update(finalUrls=['https://other.example/']),
                 'Redes': lambda m: m['campaign']['networkSettings'].update(targetContentNetwork=True), 'Estado': lambda m: m['campaign'].update(status='ENABLED'), 'Grupos': lambda m: next(iter(m['groups'].values())).update(cpcBidMicros='5000000')}
        import copy
        clean = copy.deepcopy(self.made())
        for item, change in cases.items():
            with self.subTest(item):
                self.account.campaigns['77'] = copy.deepcopy(clean)
                change(self.made())
                found = cv.verify(self.c, self.rec['plan'], TARGET)
                self.assertEqual((found['state'], found['different']), ('REVIEW_REQUIRED', [item]))

    def test_unread_is_neither_correct_nor_wrong(self):
        self.launch()
        plain = e.query
        with patch.object(e, 'query', side_effect=lambda c, q, cap=500: (_ for _ in ()).throw(e.Problem('Sin permiso')) if ' FROM ad_group_ad ' in q else plain(c, q, cap)):
            status, rec = self.recheck()
        found = rec['result']['verification']
        self.assertEqual((status, rec['status'], found['unread'], found['eligibility']['state']), (200, 'CREATED_PAUSED', ['Anuncios'], 'ELIGIBILITY_UNKNOWN'))
        self.assertEqual(self.recheck()[1]['status'], 'VERIFIED_PAUSED')      # the next reading settles it, with nothing created again
        self.assertEqual(sum(not b['validateOnly'] for b in self.google.sent), 1)

    def test_negative_match_and_location_exclusion_are_reported(self):
        self.launch()
        criteria = self.made()['criteria']
        negative = next(x for x in criteria if x['type'] == 'KEYWORD')
        negative['keyword']['matchType'] = 'EXACT'
        location = next(x for x in criteria if x['type'] == 'LOCATION')
        criteria.append({**location, 'negative': True})
        status, rec = self.recheck()
        self.assertEqual((status, rec['status']), (200, 'REVIEW_REQUIRED'))
        self.assertEqual(rec['result']['verification']['different'], ['Ubicaciones', 'Negativas'])

    def test_own_goals_are_checked_after_the_creation(self):
        self.c.update(mg.declare(self.c, [BASE + '/conversionActions/900'], True))
        from altamira.measurement import conversion_contract as cc
        goal = cc.resolve(self.c)
        self.assertEqual(goal['level'], 'CAMPAIGN')
        rec = self.launch({**SAFE, 'conversion': {**goal, 'business': 'Solicitudes'}})[1]
        row = next(x for x in rec['result']['verification']['checks'] if x['item'] == 'Objetivos de conversión')
        self.assertEqual((rec['status'], row['ok'], row['found']), ('VERIFIED_PAUSED', True, [['SUBMIT_LEAD_FORM', 'WEBSITE']]))
        self.made()['goals'].clear()
        self.assertEqual(self.recheck()[1]['result']['verification']['different'], ['Objetivos de conversión'])
        self.account.goals = [('PAGE_VIEW', 'WEBSITE', False), ('SUBMIT_LEAD_FORM', 'WEBSITE', True)]
        status, rec = self.recheck()
        self.assertEqual((status, rec['status']), (200, 'REVIEW_REQUIRED'))
        self.assertEqual(rec['result']['verification']['different'], ['Objetivos de conversión'])
        row = next(x for x in rec['result']['verification']['checks'] if x['item'] == 'Objetivos de conversión')
        self.assertEqual((row['expected'], row['found']), ('Propios de la campaña', 'Heredados de la cuenta'))

    def test_uncertain_send_is_settled_by_reading(self):
        real = self.google.account.create
        with patch.object(self.google.account, 'create', side_effect=lambda ops: (real(ops), (_ for _ in ()).throw(TimeoutError()))[0]):
            self.assertNotEqual(self.launch()[0], 200)
        self.assertEqual(app.get_plan(self.c, self.rec['id'])['status'], 'REVIEW_REQUIRED')
        status, rec = self.recheck()
        self.assertEqual((status, rec['status']), (200, 'VERIFIED_PAUSED'), rec)
        self.assertEqual(sum(not b['validateOnly'] for b in self.google.sent), 1)

    def test_uncertain_send_without_campaign_stays_in_review(self):
        self.google.fail_apply = True
        self.assertNotEqual(self.launch()[0], 200)
        rec = self.recheck()[1]
        self.assertEqual(rec['status'], 'REVIEW_REQUIRED')
        self.assertIn('No se encuentra', rec['result']['verification_error'])

    def test_drafts_are_not_verifiable(self):
        self.rec = app.save_plan(self.c, SAFE)
        self.assertEqual(self.recheck()[0], 400)

    # -- eligibility --------------------------------------------------------

    def state(self, **policy):
        self.made()['ads'][0]['policySummary'] = policy
        return cv.eligibility(*cv.read(self.c, '77'))

    def test_real_api_values_are_mapped(self):
        self.launch()
        for policy, expected in (({'approvalStatus': 'APPROVED', 'reviewStatus': 'REVIEWED'}, 'ELIGIBLE'), ({'approvalStatus': 'APPROVED', 'reviewStatus': 'ELIGIBLE_MAY_SERVE'}, 'ELIGIBLE'), ({'approvalStatus': 'APPROVED_LIMITED', 'reviewStatus': 'REVIEWED'}, 'LIMITED'),
                                 ({'reviewStatus': 'REVIEW_IN_PROGRESS'}, 'PENDING_REVIEW'), ({'approvalStatus': 'DISAPPROVED', 'reviewStatus': 'UNDER_APPEAL'}, 'DISAPPROVED'), ({}, 'ELIGIBILITY_UNKNOWN'), ({'approvalStatus': 'NEW_VALUE'}, 'ELIGIBILITY_UNKNOWN')):
            self.assertEqual(self.state(**policy)['state'], expected, policy)

    def test_unresolved_policy_blocks_activation(self):
        self.launch()
        self.assertEqual(cv.gate(self.c, TARGET, automatic=True)['state'], 'ELIGIBLE')
        self.state(approvalStatus='APPROVED_LIMITED', reviewStatus='REVIEWED')
        self.assertEqual(cv.gate(self.c, TARGET, automatic=False)['state'], 'LIMITED')     # a person may accept it
        with self.assertRaisesRegex(e.Problem, 'Activación bloqueada'):
            cv.gate(self.c, TARGET, automatic=True)
        self.state(approvalStatus='APPROVED', reviewStatus='REVIEWED')
        self.made()['keywords'][1].update(approvalStatus='DISAPPROVED', disapprovalReasons=['HEALTH'])
        for automatic in (True, False):
            with self.assertRaisesRegex(e.Problem, 'consulta online'):
                cv.gate(self.c, TARGET, automatic=automatic)
        self.made()['keywords'][1]['status'] = 'PAUSED'                                    # paused pieces cannot serve
        self.assertEqual(cv.gate(self.c, TARGET, automatic=True)['state'], 'ELIGIBLE')

    def test_supervised_activation_meets_the_gate_before_google(self):
        self.launch()
        self.state(approvalStatus='DISAPPROVED', reviewStatus='REVIEWED')
        plan = o.action_plan(self.c, {'title': 'Activar', 'objective': 'Lanzar', 'evaluation': '14 días', 'actions': [{'type': 'enable_campaign', 'target': TARGET, 'reason': 'Revisada'}]})
        sent = len(self.google.sent)
        with patch.object(o, 'inventory', return_value={'ads': []}), patch.object(o, 'build', return_value={'diff': [], 'operations': [], 'fingerprint': 'x'}), self.assertRaisesRegex(e.Problem, 'revisión de políticas'):
            o.validate(self.c, plan)
        self.assertEqual(len(self.google.sent), sent)

    def test_summary_never_calls_a_paused_campaign_active(self):
        rec = self.launch()[1]
        text = '\n'.join(cv.describe(rec['result']['verification']))
        self.assertIn('en pausa', text)
        self.assertNotIn('activa', text)


if __name__ == '__main__':
    unittest.main()
