"""The whole pilot in order: design, keep, validate, create paused, verify, and the gate before activating.

Google and the model are simulated. It reproduces the operator's literal requests; it is not
evidence of a real account.
"""
import os
import unittest
from unittest.mock import patch

from altamira.ads import campaign_verification as cv
from altamira.ai.answer_check import state
from altamira.core import engine as e
from altamira.web import app
from tests.ai.test_operator_intent import DESIGN, KEEP
from tests.support import launch_fixture as F
from tests.support.campaign_case import Case
from tests.support.google_account import Account


class Pilot(Case):
    def setUp(self):
        super().setUp()
        self.google, self.sent = Account(), []
        plain = self.f.ads.query

        def query(c, gaql, cap=500):
            made = 'campaign.id = 77' in gaql or '/campaigns/77' in gaql
            return self.google.query(gaql) if made or ' FROM customer_conversion_goal' in gaql or ' FROM conversion_action' in gaql else plain(c, gaql, cap)

        def ads(c, method, body):
            self.assertEqual(method, 'mutate')
            self.sent.append(body)
            return {} if body['validateOnly'] else self.google.create(body['mutateOperations'])
        self.enterContext(patch.object(e, 'query', side_effect=query))
        self.enterContext(patch.object(e, 'ads', side_effect=ads))
        self.enterContext(patch.object(e, 'token', return_value='fixture'))

    def test_from_the_request_to_a_verified_paused_campaign(self):
        c = self.f.c
        first = self.design(DESIGN)
        self.assertEqual((first['plans'], self.f.drafts(), self.sent), ([], [], []))
        kept = self.f.chat(KEEP)
        self.assertEqual((len(kept['plans']), self.f.sent, self.sent), (1, [], []))
        ident = kept['plans'][0]
        self.assertEqual(self.f.chat(KEEP)['plans'], [])                                 # repeated: nothing new
        self.assertEqual(len(self.f.drafts()), 1)

        checked = app.validate_saved(c, 'plans', app.get_plan(c, ident))
        self.assertEqual((checked['status'], [b['validateOnly'] for b in self.sent]), ('VALIDATED', [True]))
        with self.assertRaises(e.Problem):
            app.apply_campaign(c, checked)                                               # writes are off by default
        self.assertEqual(self.google.campaigns, {})

        with patch.dict(os.environ, {'ALLOW_ADS_WRITE': 'true'}):
            done = app.apply_campaign(c, checked)
        self.assertEqual(done['status'], 'VERIFIED_PAUSED', done['result'])
        self.assertEqual([b['validateOnly'] for b in self.sent], [True, True, False])
        self.assertEqual(self.sent[-1]['mutateOperations'], self.sent[0]['mutateOperations'])  # what was approved is what was sent
        self.assertEqual(done['result']['verification']['campaign_status'], 'PAUSED')
        self.assertNotIn('activa', state(done['status']))

        self.google.campaigns['77']['ads'][0]['policySummary'] = {'reviewStatus': 'REVIEW_IN_PROGRESS'}
        again = app.verify_campaign(c, app.get_plan(c, ident))
        self.assertEqual((again['status'], again['result']['verification']['eligibility']['state']), ('VERIFIED_PAUSED', 'PENDING_REVIEW'))
        with self.assertRaisesRegex(e.Problem, 'Activación bloqueada'):
            cv.gate(c, again['result']['verification']['campaign'], automatic=True)
        self.assertEqual(len(self.sent), 3)                                              # checking never writes
        card = next(d for d in self.f.drafts() if d['id'] == ident)
        self.assertTrue(card['facts']['verification_lines'])
        self.assertTrue(card['verifiable'])


if __name__ == '__main__':
    unittest.main()
