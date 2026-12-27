"""Every capability is reachable from ordinary requests and every tool answers.

Synthetic sources: this proves the wiring, not a reading of a real account.
"""
import re
import unittest

from altamira.ai import tool_router as router
from tests.support import launch_fixture as F
from tests.support.campaign_case import Case

REQUESTS = {
    'Audita la campaña Infantojuvenil': {'read_detail', 'diagnose_account', 'campaign_settings_audit', 'review_ads_optimization'},
    'Optimiza las keywords y las negativas': {'propose_changes', 'read_detail'},
    'Revisa los términos de búsqueda': {'read_ads', 'read_detail'},
    'Ajusta pujas y presupuesto': {'propose_changes', 'validate_draft'},
    'Audita el contenedor de GTM': {'read_gtm', 'gtm_versions', 'gtm_workspaces'},
    'Audita GA4 y sus eventos clave': {'read_ga4', 'read_ga4_admin', 'measurement_ga4_audit', 'prepare_measurement'},
    '¿Cómo va Search Console?': {'read_gsc', 'inspect_index'},
    'Investiga oportunidades SEO y SEM': {'compare_research_ads', 'read_research', 'read_gsc', 'read_ads'},
    'Audita las landings': {'audit_landing', 'check_landing', 'capture_cro_scan'},
    'Haz seguimiento de la campaña': {'read_ads', 'list_learning_evidence'},
    '¿Qué propuestas tengo pendientes?': {'list_proposals', 'get_proposal'},
}
WRITES = {'prepare_campaign', 'propose_changes'}
INTERNAL = re.compile(r"NoneType|subscriptable|has no attribute|Traceback|KeyError|unexpected keyword|positional argument|^'\w+'$")


def arguments(schema):
    out = {}
    for name in schema.get('required', []):
        spec = schema['properties'][name]
        kind = spec['type'][0] if isinstance(spec.get('type'), list) else spec.get('type')
        out[name] = 'https://example.com/' if name == 'url' else spec['enum'][0] if 'enum' in spec else {'string': 'x', 'integer': spec.get('minimum', 7), 'number': 1, 'boolean': False, 'array': [], 'object': {}}[kind]
    return out


class Capabilities(Case):
    def test_ordinary_requests_reach_their_tools(self):
        for request, needed in REQUESTS.items():
            with self.subTest(request):
                self.assertLessEqual(needed, router.names(router.route(request)[0]))

    def test_every_tool_answers_with_data_or_an_understandable_reason(self):
        self.f.chat('Auditoría integral', F.reply('Hecho.'))
        catalog = {t['function']['name']: t['function'] for t in self.f.sent[0]['tools']}
        self.assertGreater(len(catalog), 50)
        for name in sorted(set(catalog) - WRITES):
            with self.subTest(name):
                r = self.f.chat('Usa ' + name + ' en la auditoría integral', F.reply(calls=[F.call(name, arguments(catalog[name]['parameters']))]), F.reply('Hecho.'))
                answers = [m['content'] for m in self.f.sent[-1]['messages'] if m.get('role') == 'tool']
                self.assertTrue(answers, 'sin respuesta')
                self.assertNotRegex(answers[-1][:400], INTERNAL)
                self.assertNotRegex(answers[-1][:400], 'desconocida|no disponible en')
                self.assertEqual((r['plans'], r['changes']), ([], []))


if __name__ == '__main__':
    unittest.main()
