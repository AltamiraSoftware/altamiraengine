"""Phase A: policy rejections and supervised exemptions on the pilot case. No real Ads I/O."""
from contextlib import closing
import json
import os
import sqlite3
import unittest
from pathlib import Path
from unittest.mock import patch

from altamira.ads import policy
from altamira.ads.proposal_service import ProposalService
from altamira.core import engine as e
from altamira.core import runtime_control as control
from altamira.evidence.context_service import ContextService
from altamira.ops import backup
from altamira.web import app
from tests.support import policy_fixture as fx
from tests.support.pilot_http import PilotHTTP

PATH = '/api/policy'
DECLARED = {k: True for k in policy.DECLARATIONS}
REASON = 'Servicio sanitario autorizado; búsqueda por palabra clave, sin audiencias.'


class PolicyHTTP(PilotHTTP):
    def step(self, name, **body):
        return self.req(PATH + '/' + name, {'client': 'daniela', 'id': fx.DRAFT, **body})

    def validate(self):
        return self.req('/api/plans/validate', {'client': 'daniela', 'id': fx.DRAFT})

    def review(self):
        return self.req(PATH + '?client=daniela&id=' + fx.DRAFT)[1]

    def authorize(self):
        self.validate()
        out = self.step('prepare', declarations=DECLARED, justification=REASON)[1]
        return self.step('authorize', fingerprint=out['exemption']['fingerprint'], confirm=out['confirmation'])

    def test_seven_violations_are_tied_to_operation_and_revision(self):
        status, out = self.validate()
        self.assertEqual(status, 400)
        self.assertIn(fx.POLICY, out['error'])
        r = self.review()
        self.assertEqual((r['decision'], r['revision'], len(r['findings'])), ('REVIEWABLE', 1, 7))
        self.assertEqual([f['label'] for f in r['findings']], [k + ' (PHRASE)' for k in fx.KEYWORDS])
        ops = e.operations(self.clients[0], fx.PLAN)
        self.assertEqual([ops[f['operation']]['adGroupCriterionOperation']['create']['keyword']['text'] for f in r['findings']], fx.KEYWORDS)
        self.assertEqual({(f['policy'], f['exemptible']) for f in r['findings']}, {(fx.POLICY, True)})
        saved = app.get_plan(self.clients[0], fx.DRAFT)
        self.assertEqual((saved['status'], saved['result']['policy']['violations'], saved['result']['policy']['exemptible']), ('DRAFT', 7, 7))
        self.assertEqual(self.google.keys_sent(), [0])

    def test_keys_stay_in_the_local_store(self):
        self.authorize()
        c = self.clients[0]
        ctx = ContextService(app.db, c)
        with closing(app.db()) as d:
            self.assertEqual(d.execute("SELECT count(*) FROM policy_findings WHERE protected LIKE '%TEXTO-CLAVE%'").fetchone()[0], 7)
            audit = json.dumps([list(r) for r in d.execute('SELECT * FROM audit')], ensure_ascii=False)
            for sql in ("UPDATE policy_findings SET protected='x'", 'DELETE FROM policy_findings', "UPDATE policy_runs SET record='x'", 'DELETE FROM policy_runs', "UPDATE policy_exemptions SET record='x'"):
                with self.subTest(sql), self.assertRaises(sqlite3.IntegrityError):
                    d.execute(sql)
        seen = json.dumps([self.review(), self.validate()[1], app.get_plan(c, fx.DRAFT), ProposalService(app.db, c).list(), ctx.query('list_proposals', {}), ctx.query('get_proposal', {'proposal_id': fx.DRAFT}), ctx.summary()], ensure_ascii=False) + audit
        self.assertNotIn('TEXTO-CLAVE', seen)
        self.assertNotIn('CLAVE_INTERNA', seen)

    def test_nothing_is_requested_until_the_operator_authorizes_it(self):
        self.validate()
        self.assertEqual(self.step('prepare', declarations={**DECLARED, 'copy_reviewed': False}, justification=REASON)[0], 400)
        self.assertEqual(self.step('prepare', declarations=DECLARED, justification='corto')[0], 400)
        out = self.step('prepare', declarations=DECLARED, justification=REASON)[1]
        self.assertEqual(out['exemption']['status'], 'PREPARED')
        # Prepared is not authorized: validating again still sends no key.
        self.validate()
        self.assertEqual(self.review()['exemption']['status'], 'SUPERSEDED')
        out = self.step('prepare', declarations=DECLARED, justification=REASON)[1]
        for body in ({'fingerprint': 'x', 'confirm': out['confirmation']}, {'fingerprint': out['exemption']['fingerprint'], 'confirm': 'sí'}):
            self.assertEqual(self.step('authorize', **body)[0], 400)
        self.assertEqual(self.google.keys_sent(), [0, 0])

    def test_authorized_cycle_reaches_a_paused_campaign_once(self):
        self.assertEqual(self.authorize()[1]['exemption']['status'], 'AUTHORIZED')
        self.assertEqual(self.google.keys_sent(), [0])
        status, rec = self.validate()
        self.assertEqual((status, rec['status']), (200, 'VALIDATED'), rec)
        self.assertEqual(self.google.keys_sent(), [0, 7])
        self.assertTrue(self.google.sent[-1]['validateOnly'])
        mark = rec['result']['exemption']['fingerprint']
        body = {'client': 'daniela', 'id': fx.DRAFT, 'confirm': fx.PLAN['name']}
        self.assertEqual(self.req('/api/plans/apply', {**body, 'fingerprint': mark})[0], 400)       # writes are off
        with patch.dict(os.environ, {'ALLOW_ADS_WRITE': 'true'}):
            self.assertEqual(self.req('/api/plans/apply', body)[0], 400)                            # no exact stamp
            self.assertEqual(self.req('/api/plans/validate-apply', body)[0], 400)                   # general consent is not enough
            self.assertEqual(self.google.keys_sent(), [0, 7])
            status, rec = self.req('/api/plans/apply', {**body, 'fingerprint': mark})
        self.assertEqual(status, 200, rec)
        self.assertEqual([(b['validateOnly'], k) for b, k in zip(self.google.sent, self.google.keys_sent())], [(True, 0), (True, 7), (True, 7), (False, 7)])
        created = self.google.sent[-1]['mutateOperations']
        self.assertEqual(created[1]['campaignOperation']['create']['status'], 'PAUSED')
        self.assertEqual(created[-2]['adGroupCriterionOperation']['exemptPolicyViolationKeys'], [{'policyName': 'CLAVE_INTERNA_SALUD', 'violatingText': 'TEXTO-CLAVE ' + fx.KEYWORDS[-1]}])
        self.assertEqual(policy.review(app.db, self.clients[0], 'plans', app.get_plan(self.clients[0], fx.DRAFT))['exemption']['status'], 'SENT')

    def test_uncertain_send_never_reuses_the_authorization(self):
        self.authorize()
        mark = self.validate()[1]['result']['exemption']['fingerprint']
        self.google.fail_apply = True
        body = {'client': 'daniela', 'id': fx.DRAFT, 'confirm': fx.PLAN['name'], 'fingerprint': mark}
        with patch.dict(os.environ, {'ALLOW_ADS_WRITE': 'true'}):
            self.assertNotEqual(self.req('/api/plans/apply', body)[0], 200)
            sent = len(self.google.sent)
            self.assertEqual(self.req('/api/plans/apply', body)[0], 400)
        self.assertEqual(len(self.google.sent), sent)
        self.assertEqual((app.get_plan(self.clients[0], fx.DRAFT)['status'], self.review()['exemption']['status']), ('REVIEW_REQUIRED', 'UNCERTAIN'))

    def test_expired_cancelled_or_other_revision_is_not_used(self):
        c = self.clients[0]
        self.authorize()
        rec = app.get_plan(c, fx.DRAFT)
        changed = {**rec, 'plan': {**rec['plan'], 'max_cpc': '1.1'}}
        with self.assertRaisesRegex(e.Problem, 'no corresponde a esta revisión'):
            policy.authorized(app.db, c, changed)
        self.assertEqual(policy.review(app.db, c, 'plans', changed)['decision'], 'CHANGE_TEXT')
        with patch.object(policy, '_now', return_value=policy._now() + policy.timedelta(hours=25)):
            self.assertEqual(policy.authorized(app.db, c, rec), (None, None))
        new = self.req('/api/proposals/revise', {'client': 'daniela', 'kind': 'plans', 'id': fx.DRAFT, 'plan': fx.PLAN})[1]
        self.assertEqual(policy.authorized(app.db, c, new), (None, None))
        self.assertEqual(self.req(PATH + '?client=daniela&id=' + new['id'])[1]['decision'], 'NOT_RECORDED')
        self.assertEqual(self.req(PATH + '?client=borja&id=' + fx.DRAFT)[0], 400)

    def test_cancelling_after_validation_returns_to_draft(self):
        self.authorize()
        self.validate()
        self.assertEqual(self.step('cancel')[1]['exemption']['status'], 'CANCELLED')
        self.assertEqual(app.get_plan(self.clients[0], fx.DRAFT)['status'], 'DRAFT')

    def test_one_fixed_violation_blocks_the_whole_request(self):
        self.google.refuse = {fx.KEYWORDS[2]}
        self.validate()
        r = self.review()
        self.assertEqual(r['decision'], 'CHANGE_TEXT')
        self.assertEqual(next(x for x in r['checks'] if x['code'] == 'EXEMPTIBLE')['items'], [fx.KEYWORDS[2] + ' (PHRASE)'])
        status, out = self.step('prepare', declarations=DECLARED, justification=REASON)
        self.assertEqual(status, 400)
        self.assertIn('exige cambiarlos', out['error'])

    def test_transport_refuses_keys_without_the_permit(self):
        ops = policy.attach(e.operations(self.clients[0], fx.PLAN), {5: {'exemptPolicyViolationKeys': [{'policyName': 'x'}]}})
        for dry in (True, False):
            with self.subTest(dry=dry), control.operation(app.db), self.assertRaisesRegex(e.Problem, 'sin autorización específica'):
                e.ads(self.clients[0], 'mutate', {'mutateOperations': ops, 'validateOnly': dry})
        self.assertEqual(self.google.sent, [])

    def test_a_restored_copy_has_no_live_authorization(self):
        self.authorize()
        with closing(app.db()) as d:
            policy.revoke_all(d)
            d.commit()
        self.assertEqual(self.review()['exemption']['status'], 'CANCELLED')
        source = Path(backup.__file__).read_text(encoding='utf-8')
        self.assertIn('policy.revoke_all(db)', source)


class Parsing(unittest.TestCase):
    OPS = [{'campaignCriterionOperation': {'create': {'negative': True, 'keyword': {'text': 'salud', 'matchType': 'PHRASE'}}}},
           {'adGroupAdOperation': {'create': {'ad': {'responsiveSearchAd': {'headlines': [{'text': 'Uno'}, {'text': 'Dos'}]}}}}}]

    def parse(self, *errors):
        return policy.parse({'details': [{'errors': list(errors)}]}, {'mutateOperations': self.OPS})

    def test_index_zero_unmapped_and_absent_flag(self):
        zero = fx.violation(0, 'salud')
        del zero['location']['fieldPathElements'][0]['index']
        row, lost, fixed = self.parse(zero, fx.violation(9, 'x'), fx.violation(0, 'y', exemptible=False))
        self.assertEqual((row['operation'], row['label'], row['operation_type']), (0, 'salud (PHRASE) negativa', 'campaignCriterionOperation'))
        self.assertIsNone(lost['operation'])
        self.assertFalse(fixed['exemptible'])

    def test_ad_topics_use_the_validation_parameter(self):
        error = {'errorCode': {'policyFindingError': 'POLICY_FINDING'}, 'location': {'fieldPathElements': [{'fieldName': 'mutate_operations', 'index': 1}]},
                 'details': {'policyFindingDetails': {'policyTopicEntries': [{'topic': 'HEALTH_IN_PERSONALIZED_ADS', 'type': 'PROHIBITED'}]}}}
        row = self.parse(error)[0]
        self.assertEqual((row['label'], row['policy']), ('Anuncio: Uno | Dos', 'HEALTH_IN_PERSONALIZED_ADS'))
        saved = [{'protected': json.dumps(row['protected']), 'op_index': 1, 'op_type': 'adGroupAdOperation'}]
        out = policy.attach(self.OPS, policy._attachments(saved))
        self.assertEqual(out[1]['adGroupAdOperation']['policyValidationParameter'], {'ignorablePolicyTopics': ['HEALTH_IN_PERSONALIZED_ADS']})
        self.assertNotIn('policyValidationParameter', self.OPS[1]['adGroupAdOperation'])
        mixed = saved + [{'protected': json.dumps({'key': {'policyName': 'x'}}), 'op_index': 1, 'op_type': 'adGroupAdOperation'}]
        with self.assertRaisesRegex(e.Problem, 'no admite ambos'):
            policy._attachments(mixed)

    def test_other_errors_and_malformed_answers_do_not_break(self):
        rows = self.parse({'errorCode': {'fieldError': 'REQUIRED'}, 'message': 'x'}, None, {'errorCode': None}, fx.violation(0, 'salud'))
        self.assertEqual([x['code'] for x in rows], ['fieldError', 'unknown', 'policyViolationError'])
        self.assertEqual(len(policy.violations(rows)), 1)
        for bad in (None, {}, {'details': [None, {'errors': None}]}):
            self.assertEqual(policy.parse(bad, None), [])

    def test_copy_that_addresses_a_condition_is_flagged(self):
        self.assertTrue(policy.PERSONAL.search('¿Sufres ansiedad? Llámanos'))
        self.assertFalse(policy.PERSONAL.search('Terapia para la ansiedad en Madrid'))


if __name__ == '__main__':
    unittest.main()
