"""The conversion goal keeps one meaning from the design to the operations. Synthetic account."""
import copy
import unittest
from unittest.mock import patch

from altamira.ads import draft_match
from altamira.core import engine as e
from altamira.measurement import conversion_contract as cc
from altamira.measurement import measurement_gate as mg
from altamira.web import app
from tests.support import launch_fixture as F
from tests.support.campaign_case import Case

LEAD, VIEW = F.BASE + '/conversionActions/900', F.BASE + '/conversionActions/901'


def account(*goals):
    return [{'customerConversionGoal': {'category': a, 'origin': b, 'biddable': on}} for a, b, on in goals]


def action(resource, category, name='Acción', **extra):
    return {'conversionAction': {'id': resource.rsplit('/', 1)[-1], 'resourceName': resource, 'name': name, 'status': 'ENABLED', 'category': category, 'origin': 'WEBSITE', 'primaryForGoal': True, 'type': 'WEBPAGE', **extra}}


class Contract(Case):
    def setUp(self):
        super().setUp()
        self.goals = [('PAGE_VIEW', 'WEBSITE', True), ('SUBMIT_LEAD_FORM', 'WEBSITE', True)]
        self.actions = [action(LEAD, 'SUBMIT_LEAD_FORM', 'Solicitud'), action(VIEW, 'PAGE_VIEW', 'Visita')]
        plain = self.f.ads.query

        def query(c, gaql, cap=500):
            if ' FROM customer_conversion_goal' in gaql:
                return account(*self.goals)
            if ' FROM conversion_action' in gaql:
                return copy.deepcopy(self.actions)
            return plain(c, gaql, cap)
        self.enterContext(patch.object(e, 'query', side_effect=query))

    def certify(self):
        self.f.c.update(mg.declare(self.f.c, [LEAD], True))

    def draft(self):
        self.design()
        self.ident = self.f.chat('Guárdala')['plans'][0]
        return self.plan(self.ident)

    def test_without_certification_the_campaign_inherits_and_says_what(self):
        goal = cc.resolve(self.f.c)
        self.assertEqual((goal['level'], goal['status'], goal['pairs']), ('CUSTOMER', 'NOT_CERTIFIED', [['PAGE_VIEW', 'WEBSITE'], ['SUBMIT_LEAD_FORM', 'WEBSITE']]))
        self.assertEqual(cc.operations(F.CUSTOMER, '-2', goal), [])

    def test_certified_leads_become_goals_of_the_campaign_in_the_same_request(self):
        self.certify()
        saved = self.draft()
        goal = saved['conversion']
        self.assertEqual((goal['business'], goal['level'], goal['status'], goal['pairs']), ('Solicitud de primera sesión', 'CAMPAIGN', 'CERTIFIED', [['SUBMIT_LEAD_FORM', 'WEBSITE']]))
        ops = [x['campaignConversionGoalOperation'] for x in e.operations(self.f.c, saved) if 'campaignConversionGoalOperation' in x]
        self.assertEqual({x['update']['resourceName'].rsplit('/', 1)[-1]: x['update']['biddable'] for x in ops}, {'-2~PAGE_VIEW~WEBSITE': False, '-2~SUBMIT_LEAD_FORM~WEBSITE': True})
        self.assertTrue(all(x['updateMask'] == 'biddable' for x in ops))      # only an update: nothing is created or removed

    def test_changed_goals_block_validation_and_application(self):
        self.certify()
        saved = self.draft()
        self.goals.append(('CONTACT', 'WEBSITE', True))
        with patch.object(e, 'validate_remote') as remote, self.assertRaisesRegex(e.Problem, 'ya no son los del borrador'):
            app.validate_saved(self.f.c, 'plans', app.get_plan(self.f.c, self.ident))
        remote.assert_not_called()

    def test_withdrawn_certification_blocks_the_goals_of_the_campaign(self):
        self.certify()
        goal = cc.resolve(self.f.c)
        self.f.c.update(verified_measurement=False)
        with self.assertRaises(e.Problem):
            cc.gate(self.f.c, goal)

    def test_a_hand_written_goal_without_certification_is_refused(self):
        saved = self.draft()
        forged = {**saved, 'conversion': {**saved['conversion'], 'level': 'CAMPAIGN', 'pairs': [['PAGE_VIEW', 'WEBSITE']], 'status': 'CERTIFIED'}}
        plan = e.validate_plan(self.f.c, forged)
        with self.assertRaises(e.Problem):
            cc.gate(self.f.c, plan['conversion'])

    def test_unreadable_goals_explain_the_cause_and_block_only_what_depends_on_them(self):
        inherited = cc.resolve(self.f.c)
        self.certify()
        own = cc.resolve(self.f.c)
        with patch.object(e, 'query', side_effect=e.Problem('Sin permiso')):
            self.assertEqual(cc.resolve(self.f.c)['status'], 'UNRESOLVED')
            self.assertEqual(cc.gate(self.f.c, inherited)['state'], 'UNKNOWN')
            with self.assertRaisesRegex(e.Problem, 'Sin permiso'):
                cc.gate(self.f.c, own)

    def test_drift_between_validation_and_application(self):
        seen = cc.gate(self.f.c, None)
        self.assertEqual(seen['state'], 'NOT_RECORDED')                       # a draft from before this contract stays valid
        self.goals[0] = ('PAGE_VIEW', 'WEBSITE', False)
        with self.assertRaisesRegex(e.Problem, 'después de validar'):
            cc.gate(self.f.c, None, seen)

    def test_a_different_goal_is_a_variant_and_an_unknown_one_is_not(self):
        plan = self.draft()
        other = {**plan, 'conversion': {**plan['conversion'], 'level': 'CAMPAIGN', 'pairs': [['SUBMIT_LEAD_FORM', 'WEBSITE']]}}
        self.assertEqual(draft_match.compare(plan, other), 'VARIANT')
        self.assertEqual(draft_match.compare(plan, {**plan, 'conversion': cc.unresolved('sin lectura')}), 'SAME')

    def test_malformed_contracts_are_refused(self):
        good = cc.resolve(self.f.c)
        self.assertEqual(cc.clean(good)['pairs'], good['pairs'])
        for bad in ({}, {**good, 'level': 'X'}, {**good, 'pairs': [['INVENTED', 'WEBSITE']]}, {**good, 'account': [['A']]}, {**good, 'actions': [{'resource': 'x'}]}):
            with self.assertRaises(e.Problem):
                cc.clean(bad)


if __name__ == '__main__':
    unittest.main()
