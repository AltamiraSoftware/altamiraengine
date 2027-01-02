"""Turn boundaries are enforced before dispatch, including forged native calls."""
import json, os, unittest
from unittest.mock import Mock, patch
from altamira.ai import assistant as ai, tool_router as router
from altamira.measurement import measurement_reporting as mr
from altamira.core import engine as e
from tests.ai.test_model_protocol import C, ENV, tool, user, response
from tests.measurement.test_measurement_reporting import PROMPT as MEASUREMENT

Q='Sin consultar medición ni conversiones, dime el estado real de mis campañas: inventario, techo, recomendaciones y restricciones de remarketing.'

class StatusScope(unittest.TestCase):
    def test_measurement_shortcut_is_exclusive(self):
        self.assertTrue(mr.requested(MEASUREMENT))
        for q in (Q+' Revisa Ads en solo lectura.', 'Audita medición y presupuestos de campañas. Solo lectura.', 'Revisa recomendaciones y conversiones de Ads, sin cambios.'):
            with self.subTest(q=q):self.assertFalse(mr.requested(q))

    def test_negative_scope_survives_full_mode_and_overlap(self):
        for text in (Q,'Audita toda la cuenta pero no revises las conversiones.', 'Excluye GA4 y GTM del diagnóstico de Ads'):
            for mode in ('full','focused'):
                with self.subTest(text=text,mode=mode):
                    r=router.Router(text,ai.TOOLS+ai.CONTEXT_TOOLS,mode)
                    offered,hidden=r.offer(); schemas={x['function']['name']:x['function'] for x in offered}
                    self.assertNotIn('measurement',hidden);self.assertNotIn('measurement',r.active)
                    self.assertNotIn('measurement_audit',schemas); self.assertNotIn('diagnose_account',schemas)
                    self.assertNotIn('conversions',schemas['read_ads']['parameters']['properties']['kind']['enum'])
                    self.assertNotIn('daily',schemas['read_detail']['parameters']['properties']['kind']['enum'])

    def test_provider_reads_and_context(self):
        for q in (Q, 'Dime el estado real de mis campañas'):
            ctx=Mock(); ctx.summary.side_effect=AssertionError('broad summary'); ctx.db.side_effect=AssertionError('unrelated task')
            record=Mock(); save=Mock(); history=user('SECRET_OLD_DRAFT')+[{'role':'assistant','content':'SECRET_OLD_AUDIT'}]+user(q)
            replies=([response(calls=[tool('read_ads',{'kind':'conversions','days':30},'bad'),tool('read_detail',{'kind':'daily'},'bad2'),tool('read_detail',{'kind':'campaign_config'},'ok')])] if q==Q else [])+[response('Comprobado.')]
            with patch.dict(os.environ,ENV),patch.object(e,'request',side_effect=replies) as provider,patch.object(e,'query',return_value=[]) as transport:
                result=ai.chat({**C,'gtm_container':'SECRET_CONTAINER'},history,save,save,save,context_service=ctx,record_tool=record,revise=Mock())
            self.assertFalse(result['references']); self.assertFalse(save.called)
            for call in provider.call_args_list:
                self.assertNotIn('SECRET_',json.dumps(call.args[1]))
            if q==Q:
                sql=' '.join(call.args[1] for call in transport.call_args_list);self.assertIn('FROM campaign',sql);self.assertNotIn('conversion',sql.lower())
                self.assertGreaterEqual(sum(t['status']=='error' for t in result['trace']),2)
