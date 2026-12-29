import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from altamira.core import engine as e
from altamira.measurement import measurement_runtime as rt

PROFILE = {
    'entry':'/','accept':'#accept','reject':'#reject','withdraw':'#withdraw',
    'submit':'#send','success':'#success','error':'#error',
    'fields':{'name':'#name','email':'#email'},
    'mock_path':'/api/test-lead','success_json':{'success':True},
    'error_json':{'success':False},'settle_ms':250,
}


class RuntimeTests(unittest.TestCase):
    def test_frozen_local_export_and_path_restrictions(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t)
            (p/'index.html').write_text('<html>fixture</html>')
            (p/'secret.env').write_text('never read')
            (p/'.hidden.html').write_text('never read')
            b = rt.Bundle(p)
            self.assertIn(b'fixture',b.get('/')[0])
            self.assertEqual(list(b.assets),['/index.html'])
            (p/'index.html').write_text('changed')
            self.assertIn(b'fixture',b.get('/')[0])
            self.assertNotEqual(b.fingerprint,rt.Bundle(p).fingerprint)
            for path in ('https://other.invalid/', '//other.invalid/', '/%2e%2e/x', '/foo%5cbar', '/x?token=abc','/.hidden.html'):
                with self.subTest(path=path),self.assertRaises(e.Problem):
                    b.get(path)

    def test_profile_closed_and_no_remote_submit(self):
        self.assertEqual(rt.profile(PROFILE),PROFILE)
        for change in ({'extra':True},{'mock_path':'https://example.com/submit'},
                       {'fields':{'password':'#pw'}},{'settle_ms':100000}):
            with self.subTest(change=change),self.assertRaises(e.Problem):
                rt.profile({**PROFILE,**change})

    def test_get_batch_and_wrong_destination(self):
        url='https://www.google-analytics.com/g/collect?tid=G-ABCD1234'
        out=rt.inspect_ga4(url+'&en=generate_lead',None,'generate_lead','G-ABCD1234')
        self.assertEqual(out['correct'],1)
        batch=rt.inspect_ga4(url,'en=generate_lead\nen=page_view','generate_lead','G-ABCD1234')
        self.assertEqual((batch['correct'],batch['other']),(1,1))
        wrong=rt.inspect_ga4(url+'&en=generate_lead','','generate_lead','G-WRONG123')
        self.assertEqual(wrong['wrong'],1)
        self.assertIsNone(rt.inspect_ga4('https://www.google-analytics.com.evil.invalid/g/collect?tid=G-ABCD1234&en=generate_lead','','generate_lead','G-ABCD1234'))
        malformed=rt.inspect_ga4(url+'&en=a&en=b','','generate_lead','G-ABCD1234')
        self.assertEqual(malformed['unknown'],1)

    def test_canaries_and_sensitive_parameter_names(self):
        url='https://www.google-analytics.com/g/collect?tid=G-ABCD1234&en=generate_lead'
        for body in ('ep.contact=altamira-qa-canary%40example.invalid','ep.email=redacted','ep.message=a'):
            self.assertEqual(rt.inspect_ga4(url,body,'generate_lead','G-ABCD1234')['privacy'],1)
        clean=rt.inspect_ga4(url,'ep.method=form','generate_lead','G-ABCD1234')
        self.assertEqual(clean['privacy'],0)
        self.assertNotIn('ep.method',str(clean))

    def test_consent_advanced_not_mistaken_for_basic_pass(self):
        counts=dict(correct=0,wrong=0,other=0,unknown=0,privacy=0,mock=1,blocked=0)
        after=dict(signal=0,privacy=0,defaultDenied=True,hooked=True,consent={k:'denied' for k in rt.FIELDS})
        self.assertEqual(rt.verdict('reject',counts,0,after,observed_ui=True,pre_consent=0)[0],'PASS')
        self.assertEqual(rt.verdict('reject',{**counts,'other':1},0,after,observed_ui=True,pre_consent=0)[0],'FAIL')
        self.assertEqual(rt.verdict('reject',{**counts,'blocked':1},0,after,observed_ui=True,pre_consent=0)[0],'INCONCLUSIVE')
        self.assertEqual(rt.verdict('accept',counts,0,{**after,'consent':{'analytics_storage':'granted'}},observed_ui=True,pre_consent=0)[0],'FAIL')

    def test_browser_is_optional_until_run(self):
        with self.assertRaises(e.Problem):
            rt.run_bundle('.',PROFILE,'click_whatsapp','G-ABCD1234')
