"""A deterministic continuity block must degrade once and say why -- never loop."""
import json,unittest
from unittest.mock import patch
from altamira.ai import assistant as ai
from altamira.ai.provider_continuity import ContinuityError,_require_safe_text
from altamira.evidence.context_service import sanitize
from tests.ai.test_model_protocol import chat,user,response,C

class Blocked:
    """Same provider/model contract, but the replay guard rejects every message."""
    calls=0
    def __init__(self,provider):self.provider=provider
    def capture(self,message,visible):return None
    def attach(self,*args,**kwargs):
        Blocked.calls+=1
        raise ContinuityError('bloqueo simulado',cause='replay_mismatch',rule='tool_arguments')

class CaptureBlocked(unittest.TestCase):
    def test_single_clean_retry_then_local_fallback(self):
        Blocked.calls=0
        with patch.object(ai,'TurnContinuity',Blocked):
            result,req,save,record=chat(user('Consulta Google Ads'),[response('Conclusión.')])
        self.assertEqual(Blocked.calls,2,result['answer'])   # initial + one clean retry, not MAX_RESUMES
        self.assertEqual(result['completion'],'fallback')
        events=[c.args[2] for c in record.call_args_list if c.args[:2]==('provider_protocol','error') and 'cause' in c.args[2]]
        self.assertTrue(events)
        self.assertEqual((events[0]['reason'],events[0]['cause'],events[0]['rule'],events[0]['stage']),
                         ('capture_blocked','replay_mismatch','tool_arguments','attach'))
        self.assertNotIn('bloqueo simulado',json.dumps(events))
        self.assertNotIn('bloqueo simulado',result['answer'])
        save.assert_not_called()

    def test_ads_ids_in_reasoning_are_replayable_but_phones_are_not(self):
        from altamira.evidence.context_service import register_technical_ids, reset_technical_ids
        reset_technical_ids(); register_technical_ids(['23876520463', '1111111111'])
        # Technical ids actually read this turn may survive, resource name included.
        _require_safe_text('Reviso customers/1111111111/campaigns/23876520463 y 44852403 micros')
        # A real phone number is not an identifier we read: block, with cause.
        for unsafe in ('llama al +34 612 345 678', 'llama al 612345678', 'escribe a paciente@example.invalid', 'DNI 12345678Z'):
            with self.subTest(unsafe=unsafe), self.assertRaises(ContinuityError) as raised:
                _require_safe_text(unsafe)
            self.assertEqual(raised.exception.cause, 'unsafe_text')
            self.assertEqual(raised.exception.rule, 'reasoning_text')
        # The allowlist does not survive into another turn.
        reset_technical_ids()
        with self.assertRaises(ContinuityError):
            _require_safe_text('Reviso la campaña 23876520463')

    def test_ids_are_only_taken_from_real_ads_resource_paths(self):
        from altamira.evidence.context_service import register_ids_from, reset_technical_ids, TECHNICAL_IDS
        reset_technical_ids()
        # A free URL or an arbitrary slash-number never becomes a technical id.
        register_ids_from({'note': 'ver https://example.invalid/612345678',
                           'other': 'version 2026/612345678', 'path': '/tmp/612345678'})
        self.assertEqual(TECHNICAL_IDS.get(), frozenset())
        with self.assertRaises(ContinuityError):
            _require_safe_text('llama al 612345678')
        # A real Ads resource does register its ids.
        register_ids_from({'target': 'customers/1111111111/campaigns/23876520463',
                           'nested': ['customers/1111111111/adGroupAds/1~2']})
        self.assertTrue({'1111111111', '23876520463', '1', '2'} <= set(TECHNICAL_IDS.get()))
        _require_safe_text('reviso customers/1111111111/campaigns/23876520463')
        reset_technical_ids()

    def test_contact_text_still_redacted_by_sanitize(self):
        self.assertNotIn('612345678',sanitize('Call 612345678'))


if __name__=='__main__':
    unittest.main()
