"""Critical evidence always reaches the generator, and every keyword has a reason."""
import copy
import json
import unittest

from altamira.ads import campaign_builder as builder
from altamira.ads import sem_candidates as sem_rules
from altamira.evidence import campaign_brief
from altamira.web import app
from tests.ai.test_operator_intent import DESIGN
from tests.support import launch_fixture as F
from tests.support.campaign_case import Case

MANDATORY = ('cuenta', 'campana_relacionada', 'negativas', 'objetivos_conversion', 'medicion', 'candidatas_sem', 'exclusiones_estudio', 'landings', 'cobertura')


def words(*texts):
    out = F.outline()
    out['groups'] = [{**out['groups'][0], 'keywords': [{'text': t, 'match': 'PHRASE'} for t in texts]}]
    return out


class Brief(Case):
    def sent(self):
        return json.loads(self.f.sent[0]['messages'][-1]['content'])['evidencia']

    def test_pilot_request_receives_every_mandatory_source(self):
        # Reading hundreds of negatives used to push measurement out of the context.
        self.f.ads.negatives = [self.f.ads._negative(str(5000 + i), 'negativa larga de prueba numero ' + str(i)) for i in range(400)]
        r = self.design(DESIGN)
        self.assertEqual(r['completion'], 'campaign')
        evidence = self.sent()
        for name in MANDATORY:
            self.assertTrue(evidence.get(name), name)
            self.assertLessEqual(campaign_brief.size(evidence[name]), campaign_brief.BUDGET[name], name)
        self.assertIn('effective_primary', json.dumps(evidence['medicion']))
        self.assertEqual(evidence['objetivos_conversion']['pairs'], [['SUBMIT_LEAD_FORM', 'WEBSITE']])
        self.assertIn('negativas', evidence['muestras_recortadas'])          # shortened, and it says so
        self.assertEqual(evidence['candidatas_sem']['total_estudio'], 500)   # the whole study, not a sample of 25
        self.assertGreater(len(evidence['candidatas_sem']['filas']), 50)
        self.assertEqual({x['nombre'] for x in evidence['cuenta']['campanas']}, {F.SEARCH_NAME, F.VIDEO_NAME})

    def test_unreadable_source_is_named_and_not_omitted(self):
        self.f.ads.fail = {'customer_conversion_goal': 'Sin permiso de prueba'}
        r = self.design(DESIGN)
        goals = self.sent()['objetivos_conversion']
        self.assertEqual(goals['status'], 'UNRESOLVED')
        self.assertIn('Sin permiso de prueba', goals['reason'])
        self.assertIn('sin establecer', r['answer'])

    def test_a_long_source_never_affects_another(self):
        big = {'filas': [{'texto': 'x' * 200, 'n': i} for i in range(500)]}
        out, cut = campaign_brief.fit(big, 3000)
        self.assertLessEqual(campaign_brief.size(out), 3000)
        self.assertEqual(cut['filas'], [len(out['filas']), 500])
        self.assertEqual(len(big['filas']), 500)                             # the original is untouched
        self.assertEqual(campaign_brief.fit({'a': 1}, 3000), ({'a': 1}, {}))


class Candidates(Case):
    def test_seo_terms_are_not_accepted_as_paid_keywords(self):
        # In the fixture, i % 3: 0 = SEO + Ads, 1 = SEO, 2 = Ads.
        r = self.design(DESIGN, words('psicologo infantil prueba 1', 'psicologo infantil prueba 2', 'psicologo infantil prueba 3', 'terapia inventada'), F.ads(1))
        plan = builder.preview(self.f.c, self.task()['payload']['work'])['plan']
        self.assertEqual([k['text'] for k in plan['groups'][0]['keywords']], ['psicologo infantil prueba 2', 'psicologo infantil prueba 3', 'terapia inventada'])
        proof = {x['text']: x for x in plan['evidence']['keywords']}
        self.assertEqual(proof['psicologo infantil prueba 2']['origin'], 'ESTUDIO')
        self.assertEqual((proof['psicologo infantil prueba 2']['channel'], proof['psicologo infantil prueba 2']['volume'], proof['psicologo infantil prueba 2']['landing']), ('ADS', 12, '/infantil'))
        self.assertEqual(proof['terapia inventada']['origin'], 'HIPOTESIS')
        self.assertEqual(plan['evidence']['excluded'], {'SOLO_SEO': 167})
        self.assertIn('Keyword «psicologo infantil prueba 1» descartada: el estudio la reserva para SEO', r['answer'])
        self.assertIn('«terapia inventada»: **hipótesis**', r['answer'])
        self.assertIn('167 fuera porque el estudio la reserva para SEO', r['answer'])

    def test_all_terms_ruled_out_asks_the_model_again_with_the_reason(self):
        self.f.chat(DESIGN, F.compose(words('psicologo infantil prueba 1')), F.compose(words('psicologo infantil prueba 2')), F.compose(F.ads(1)))
        second = json.loads(self.f.sent[1]['messages'][-1]['content'])
        self.assertTrue(any('la reserva para SEO' in x for x in second['corrige']), second.get('corrige'))

    def test_the_operator_may_ask_for_an_seo_term_and_it_is_said(self):
        sem = sem_rules.build(self.f.c, app.db)
        for request, kept in (('Incluye psicólogo infantil prueba 1 en la campaña', True), ('No uses psicologo infantil prueba 1', False), ('Diseña una campaña', False), ('Quiero psicologo infantil prueba 10', False)):
            outline = copy.deepcopy(words('psicologo infantil prueba 1'))
            sem_rules.enforce(outline, sem, request)
            self.assertEqual(bool(outline['groups'][0]['keywords']), kept, request)
        proof = sem_rules.evidence(words('psicologo infantil prueba 1'), sem)
        self.assertIn('pedida por ti, aunque el estudio la reserva para SEO', sem_rules.describe(proof)[0][0])

    def test_classification_does_not_depend_on_the_order_or_the_model(self):
        first, second = sem_rules.build(self.f.c, app.db), sem_rules.build(self.f.c, app.db)
        self.assertEqual(first, second)
        self.assertEqual(sum(not x['out'] for x in first['items']) + sum(sem_rules.counts(first).values()), 500)
        self.assertFalse(any(x['channel'] == 'SEO' and not x['out'] for x in first['items']))

    def test_account_state_and_negative_conflicts_are_shown(self):
        self.f.ads.keywords.append(self.f.ads._keyword('301', '499', 'psicologo infantil prueba 2'))
        self.f.ads.negatives.append(self.f.ads._negative('599', 'prueba 3'))
        rows = {x['keyword']: x for x in sem_rules.build(self.f.c, app.db)['items']}
        active = rows['psicologo infantil prueba 2']
        self.assertEqual((active['in_ads'] in ('ACTIVE', 'PAUSED'), rows['psicologo infantil prueba 5']['in_ads']), (True, rows['psicologo infantil prueba 5']['in_ads']))
        self.assertNotEqual(active['in_ads'], 'NOT_BOUGHT')
        self.assertTrue(any('conflicto con negativas' in n for n in rows['psicologo infantil prueba 3']['notes']), rows['psicologo infantil prueba 3'])

    def test_unreadable_account_is_unknown_and_not_new(self):
        self.f.ads.fail = {'ad_group_criterion': 'Sin permiso'}
        sem = sem_rules.build(self.f.c, app.db)
        self.assertFalse(sem['account']['complete'])
        if all(x['in_ads'] is None for x in sem['items']):
            self.assertEqual(sem_rules.brief(sem['items'][0])[sem_rules.COLUMNS.index('en_ads')], 'sin comprobar')

    def test_edited_draft_keeps_the_evidence_of_what_it_still_has(self):
        self.design(DESIGN, words('psicologo infantil prueba 2'), F.ads(1))
        ident = self.f.chat('Guárdala')['plans'][0]
        saved = self.plan(ident)
        edited = {k: v for k, v in copy.deepcopy(saved).items() if k not in ('conversion', 'evidence')}
        edited['groups'][0]['keywords'].append({'text': 'añadida a mano', 'match': 'EXACT'})
        new = app.revise_proposal(self.f.c, 'plans', ident, edited)['plan']
        self.assertEqual([(x['text'], x['origin']) for x in new['evidence']['keywords']], [('psicologo infantil prueba 2', 'ESTUDIO'), ('añadida a mano', 'HIPOTESIS')])
        self.assertEqual(new['conversion'], saved['conversion'])


if __name__ == '__main__':
    unittest.main()
