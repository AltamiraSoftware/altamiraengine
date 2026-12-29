"""Actual Chromium test of the offline collector. All destinations intercepted."""
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from altamira.measurement import measurement_runtime as rt
from tests.measurement.test_measurement_runtime import PROFILE


def main():
    source=(ROOT/'tests/support/measurement_runtime.html').read_text(encoding='utf-8')
    exe=os.environ.get('CHROMIUM_PATH') or None
    with tempfile.TemporaryDirectory() as t:
        page=Path(t)/'index.html'
        page.write_text(source, encoding='utf-8')
        good=rt.run_bundle(t,PROFILE,'generate_lead','G-ABCD1234',chromium_path=exe)
        assert good['status']=='PASS', json.dumps(good,ensure_ascii=False)
        assert [x['scenario'] for x in good['scenarios']]==list(rt.SCENARIOS)
        assert good['google_receipt']=='NOT_TESTED' and good['business_backend']=='MOCKED'
        assert good['certification']=='NOT_CERTIFIED'
        page.write_text(source.replace('G-ABCD1234&en=generate_lead','G-WRONG123&en=generate_lead&ep.email=altamira-qa-canary%40example.invalid'),encoding='utf-8')
        bad=rt.run_bundle(t,PROFILE,'generate_lead','G-ABCD1234',chromium_path=exe)
        assert bad['status']=='FAIL',json.dumps(bad,ensure_ascii=False)
        assert any('WRONG_DESTINATION' in r['findings'] and 'SYNTHETIC_DATA_OR_SENSITIVE_KEY' in r['findings'] for r in bad['scenarios'])
        assert 'example.invalid' not in json.dumps(bad) and 'G-WRONG123' not in json.dumps(bad)
    print(json.dumps({'six_scenarios':'PASS','wrong_destination_and_privacy':'DETECTED','google_receipt':'NOT_TESTED'}))


if __name__=='__main__': main()
