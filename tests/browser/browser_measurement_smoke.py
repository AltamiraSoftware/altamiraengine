"""Optional Chromium QA for the Medición view.

Real browser against a synthetic, write-disabled HTTP fixture. Covers the B1
inventory, the B2 guided draft (with workspace write disabled) and the B3 GA4
candidate, plus client isolation. No provider, no Ads/GTM network.
"""
import copy
import json
import os
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
_read_text = Path.read_text
with patch.object(Path, 'read_text', lambda p, *a, **kw: '' if p.name == '.env' else _read_text(p, *a, **kw)):
    from altamira.core import engine as e
from altamira.web import app
from altamira.measurement import measurement as api
from tests.support import measurement_fixtures as fx
from tests.evidence.test_context_integration import ContextHTTP
from playwright.sync_api import sync_playwright, expect


def main():
    fxctx = ContextHTTP()
    fxctx.setUp()
    c = fxctx.clients[0]
    c.update(ga4_property=fx.PROPERTY, gtm_account=fx.ACCOUNT, gtm_container=fx.CONTAINER,
             gtm_test_workspace=fx.TEST_WORKSPACE, gtm_test_destination='G-ABC123')
    errors = []
    observed = copy.deepcopy(fx.GA4_OBSERVED)
    observed['rows'].append({'dimensionValues': [{'value': 'generate_lead'}], 'metricValues': [{'value': '9'}, {'value': '0'}]})

    def ga4_request(url, data=None, headers=None, **kwargs):
        if 'runReport' in url and isinstance(data, dict):
            value = data.get('dimensionFilter', {}).get('filter', {}).get('stringFilter', {}).get('value')
            rows = [r for r in observed['rows'] if r['dimensionValues'][0]['value'] == value]
            out = copy.deepcopy(observed); out['rows'] = rows; out['rowCount'] = len(rows)
            return out
        return copy.deepcopy(observed)

    try:
        with patch.object(api, 'get', side_effect=lambda url: fx.gtm_get(url)), \
             patch.object(e, 'request', side_effect=ga4_request), \
             patch.object(e, 'report', return_value=copy.deepcopy(fx.ADS_ACTIONS)), \
             patch.object(e, 'token', return_value='fixture'), \
             sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.environ.get('CHROMIUM_PATH'), headless=True, args=['--no-sandbox'])
            page = browser.new_page(viewport={'width': 1440, 'height': 1000})
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.goto(f'http://127.0.0.1:{fxctx.port}/')
            page.locator('#prompt').wait_for()
            page.locator('details.nav-advanced > summary').click()
            page.locator('[data-page="measurement"]').click()

            # B1 inventory (works without any AI provider).
            page.locator('#measure-inventory').click()
            inv = page.locator('#measure-result .measurement-inventory')
            expect(inv).to_contain_text('Inventario de medición')
            expect(inv).to_contain_text('Publicado')
            expect(inv).to_contain_text('lead_form_success')
            expect(inv).to_contain_text('generate_lead')
            expect(inv).to_contain_text('GA4 - Measurement ID')
            expect(inv.locator('.measurement-chain li')).to_have_count(7)
            # The measurement destination is shown; secret parameter values are not.
            assert 'G-ABC123' in inv.inner_text(), inv.inner_text()

            # B2 guided draft: reuses the Google tag; creation is gated off.
            page.fill('#measure-ws-id', fx.TEST_WORKSPACE)
            page.fill('#measure-ws-tag', 'GA4 - generate_lead')
            page.fill('#measure-ws-signal', 'lead_form_success')
            page.fill('#measure-ws-event', 'generate_lead')
            page.locator('#measure-ws-form').get_by_role('button', name='Preparar borrador').click()
            draft = page.locator('#measure-ws-draft')
            expect(draft).to_contain_text('Se creará')
            expect(draft).to_contain_text('Se reutiliza')
            expect(draft).to_contain_text('generate_lead')
            expect(draft).to_contain_text('G-ABC123')
            expect(draft.locator('.ws-create')).to_be_disabled()
            expect(draft).to_contain_text('ALLOW_GTM_WORKSPACE_WRITE')

            # B3 GA4 candidate (observed event -> candidate).
            page.fill('#measure-value', 'generate_lead')
            page.locator('#measure-candidate').click()
            expect(page.locator('#measure-candidate-out')).to_contain_text('candidate')
            expect(page.locator('#measure-candidate-out')).to_contain_text('analytics.edit')

            # Client isolation: another client has no measurement configuration.
            page.locator('#client').select_option('borja')
            page.locator('[data-page="measurement"]').click()
            page.locator('#measure-inventory').click()
            expect(page.locator('#measure-result')).to_contain_text('Configura GTM')

            assert not errors, errors
            browser.close()
        print(json.dumps({'browser': 'Chromium', 'measurement_inventory': True, 'workspace_draft_gated': True,
                          'ga4_candidate': True, 'client_isolation': True, 'page_errors': errors}))
    finally:
        fxctx.tearDown()


if __name__ == '__main__':
    main()
