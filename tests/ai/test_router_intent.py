"""Routing regressions for multi-intent and explicit measurement exclusion."""
import json,unittest
from unittest.mock import patch
from altamira.ai import assistant as ai, tool_router as router
from altamira.core import engine as e
from tests.ai.test_model_protocol import chat, user, response, C

MULTI = ('Dime el estado real de mis campañas de Google Ads: lista todas las campañas con tipo y '
         'presupuesto diario, si se respeta el techo de 120 €/mes, enumera las recomendaciones activas '
         'de la campaña en circulación, revisa la medición y conversiones, y confirma el sector y si es '
         'viable el remarketing sanitario.')
EXCLUDED = ('Sin consultar medición ni conversiones, dime el estado real de mis campañas de Google Ads: '
            'lista todas las campañas con su tipo, alertas de política y presupuesto diario exacto en euros.')


class RoutingIntent(unittest.TestCase):
    def test_multi_intent_reaches_the_model_instead_of_a_local_template(self):
        result, req, save, _ = chat(user(MULTI), [response('Inventario y recomendaciones leídos.')])
        self.assertEqual(result['completion'], 'model')
        self.assertGreaterEqual(req.call_count, 1)
        groups = set(result['routing']['initial_groups'])
        self.assertIn('ads', groups)
        self.assertIn('measurement', groups)
        self.assertNotIn('local', {result['completion']})
        save.assert_not_called()

    def test_explicit_exclusion_keeps_measurement_out_of_the_router(self):
        self.assertFalse(router.excludes_measurement('Revisa la medición y las conversiones.'))
        self.assertTrue(router.excludes_measurement(EXCLUDED))
        groups, mode = router.route(EXCLUDED)
        self.assertEqual(mode, 'focused')
        self.assertEqual(groups, {'ads'})
        result, req, _, _ = chat(user(EXCLUDED), [response('Inventario leído sin medición.')])
        self.assertEqual(result['routing']['initial_groups'], ['ads'])
        offered = {t['function']['name'] for t in req.call_args.args[1].get('tools', [])}
        self.assertNotIn('read_ads_conversions', offered)
        self.assertNotIn('measurement_audit', offered)
        self.assertNotIn('read_ga4', offered)
        self.assertTrue(e.OMIT_MEASUREMENT.get() is False)   # token reset after the turn


if __name__ == '__main__':
    unittest.main()
