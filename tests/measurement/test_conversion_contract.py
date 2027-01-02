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

    def test_secondary_inventory_overrides_model_goal(self):
        self.actions.append(action(F.BASE+'/conversionActions/903','CONTACT','click_whatsapp',primaryForGoal=False))
        preview=self.design(outline=F.outline(conversion_goal='click_whatsapp no está configurada'))
        self.assertIn('secundaria habilitada: click_whatsapp',preview['answer'])
        self.assertNotIn('no está configurada',preview['answer'])
        goal=self.plan(self.f.chat('Guárdala')['plans'][0])['conversion']
        self.assertEqual(goal['secondary'],['click_whatsapp'])
        self.assertNotIn('no está configurada',goal['business'])
        self.assertNotIn('click_whatsapp',[x['name'] for x in goal['actions']])

    def test_business_profile_and_saved_draft_do_not_override_certification(self):
        from altamira.ads import optimization as o
        self.f.c['lead_goal'] = 'Solicitud confirmada; verificar la medición'
        self.certify()
        profile = o.profile(self.f.c)
        self.assertTrue(profile['verified_measurement'])
        self.assertEqual(profile['lead_goal'], 'Solicitud confirmada')
        goal = cc.resolve(self.f.c)
        self.assertEqual(goal['status'], 'CERTIFIED')
        goal['business'] = self.f.c['lead_goal']  # legacy stored text
        self.assertEqual(cc.describe(goal)[0], 'Objetivo comercial: Solicitud confirmada')
        self.assertEqual(cc.clean(goal)['business'], 'Solicitud confirmada')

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

    def test_replacing_a_primary_action_blocks_a_recorded_and_a_legacy_draft(self):
        c = self.f.c
        goal = cc.resolve(c)
        seen = cc.gate(c, goal)
        legacy_seen = cc.gate(c, None)
        self.actions.reverse()
        self.assertEqual(cc.gate(c, goal, seen), seen)
        self.actions[1] = action(F.BASE + '/conversionActions/999', 'SUBMIT_LEAD_FORM')
        with self.assertRaisesRegex(e.Problem, 'acciones principales'):
            cc.gate(c, goal, seen)
        with self.assertRaisesRegex(e.Problem, 'después de validar'):
            cc.gate(c, None, legacy_seen)

    def test_losing_access_to_recorded_inherited_goals_blocks_application(self):
        c = self.f.c
        goal = cc.resolve(c)
        seen = cc.gate(c, goal)
        with patch.object(e, 'query', side_effect=e.Problem('Sin permiso')):
            with self.assertRaisesRegex(e.Problem, 'Sin permiso'):
                cc.gate(c, goal, seen)

    def test_new_conversion_goal_is_saved_separately_from_legacy_draft(self):
        plan = self.draft()
        self.assertEqual(draft_match.compare(plan, {**plan, 'conversion': cc.unresolved('sin lectura')}), 'VARIANT')
        other = {**plan, 'conversion': {**plan['conversion'], 'level': 'CAMPAIGN', 'pairs': [['SUBMIT_LEAD_FORM', 'WEBSITE']]}}
        self.assertEqual(draft_match.compare(plan, other), 'VARIANT')
        c = self.f.c
        legacy = app.save_plan(c, {key: value for key, value in plan.items() if key != 'conversion'})
        self.certify()
        goal = cc.resolve(c)
        new = app.save_plan(c, {**plan, 'conversion': goal})
        self.assertNotEqual(new['id'], legacy['id'])
        self.assertEqual(new['plan']['conversion']['level'], 'CAMPAIGN')
        self.assertNotIn('conversion', app.get_plan(c, legacy['id'])['plan'])

    def test_malformed_contracts_are_refused(self):
        good = cc.resolve(self.f.c)
        self.assertEqual(cc.clean(good)['pairs'], good['pairs'])
        for bad in ({}, {**good, 'level': 'X'}, {**good, 'pairs': [['INVENTED', 'WEBSITE']]}, {**good, 'account': [['A']]}, {**good, 'actions': [{'resource': 'x'}]}):
            with self.assertRaises(e.Problem):
                cc.clean(bad)


if __name__ == '__main__':
    unittest.main()
