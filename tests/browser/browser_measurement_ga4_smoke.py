"""Optional Chromium QA for the Phase 1/2 measurement surface.

Real browser against a synthetic, write-disabled HTTP fixture: the GA4 audit
renders findings and manual-review items, the new staged kinds show their own
confirmation text, and the approve control stays disabled while
ALLOW_MEASUREMENT_WRITE is off. No provider, no real Google call.

Run with the bundled browser:
  CHROMIUM_PATH=/workspace/.playwright-browsers/<build>/chrome-linux64/chrome \
  LD_LIBRARY_PATH=/workspace/.pw-libs python3 tests/browser_measurement_ga4_smoke.py
"""
import copy
import json
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
_read_text = Path.read_text
with patch.object(Path, 'read_text', lambda p, *a, **kw: '' if p.name == '.env' else _read_text(p, *a, **kw)):
    from altamira.core import engine as e
from altamira.web import app
from altamira.measurement import measurement as api
from altamira.measurement import measurement_changes as mc
from tests.support import measurement_fixtures as fx
from tests.evidence.test_context_integration import ContextHTTP
from tests.measurement.test_measurement_ga4_changes import FakeGA4
from tests.measurement.test_measurement_ads_conversions import FakeAds, HIDDEN as HIDDEN_CONVERSION
from playwright.sync_api import sync_playwright, expect


def main():
    fxctx = ContextHTTP()
    fxctx.setUp()
    c = fxctx.clients[0]
    c.update(ga4_property=fx.PROPERTY, gtm_account=fx.ACCOUNT, gtm_container=fx.CONTAINER,
             gtm_test_workspace=fx.TEST_WORKSPACE, gtm_test_destination='G-ABC123')
    fake = FakeGA4()
    ads = FakeAds()
    errors = []

    def request(url, data=None, headers=None, method=None, **kwargs):
        if 'runReport' in url:
            return copy.deepcopy(fx.GA4_OBSERVED)
        if url.endswith(':searchStream'):
            return [{'results': [{'customer': {'id': fx.CID, 'autoTaggingEnabled': True}}]}]
        return fake.request(url, data, headers, method, **kwargs)

    def query(client, gaql, limit=500):
        # Ads reads only: conversion actions, their evidence and auto-tagging.
        if 'conversion_action' in gaql:
            return ads.query(client, gaql, limit)
        if 'auto_tagging_enabled' in gaql:
            return [{'customer': {'id': fx.CID, 'autoTaggingEnabled': True}}]
        raise AssertionError('Unexpected query ' + gaql)

    # Staged changes: a custom dimension, an Ads link and a GA4 conversion in Ads.
    patches = [patch.object(e, 'token', return_value='fixture'),
               patch.object(api, 'get', side_effect=fake.get),
               patch.object(e, 'query', side_effect=query),
               patch.object(e, 'request', side_effect=request),
               patch.object(e, 'report', return_value=copy.deepcopy(fx.ADS_ACTIONS))]
    for p in patches:
        p.start()

    dimension = mc.stage(app.db, c, 'ga4_custom_dimension', 'EVENT:formulario')
    fake.links = [dict(fx.GOOGLE_ADS_LINKS['googleAdsLinks'][0], adsPersonalizationEnabled=True)]
    link = mc.stage(app.db, c, 'ga4_ads_link', fx.CID)
    conversion = mc.stage(app.db, c, 'ads_ga4_conversion', 'form_submit')
    assert dimension['status'] == 'VALIDATED' and link['status'] == 'VALIDATED', (dimension, link)
    assert conversion['status'] == 'VALIDATED', conversion

    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.environ.get('CHROMIUM_PATH'),
                                         args=['--no-sandbox', '--disable-dev-shm-usage'])
            page = browser.new_page(viewport={'width': 1440, 'height': 1000})
            page.on('pageerror', lambda exc: errors.append(str(exc)))
            page.goto(f'http://127.0.0.1:{fxctx.port}/')
            page.locator('#prompt').wait_for()
            page.locator('[data-page="measurement"]').click()

            # 1. The action list offers the new staged kinds.
            select = page.locator('#measure-kind')
            expect(select).to_be_visible()
            values = select.locator('option').evaluate_all('nodes => nodes.map(n => n.value)')
            assert values == ['ga4_web_stream', 'ga4_event_rule', 'ga4_key_event', 'ga4_custom_dimension', 'ga4_ads_link',
                              'ads_ga4_conversion', 'gtm_publish'], values

            # 2. Choosing a kind updates the input hint instead of leaving the event one.
            select.select_option('ga4_custom_dimension')
            expect(page.locator('#measure-value')).to_have_attribute('placeholder', 'EVENT:formulario')
            select.select_option('ga4_ads_link')
            expect(page.locator('#measure-value')).to_have_attribute('placeholder', '1234567890')
            select.select_option('ads_ga4_conversion')
            expect(page.locator('#measure-value')).to_have_attribute('placeholder', 'form_submit')

            # 3. Auditing GA4 shows findings and the manual-review table.
            page.click('#measure-ga4-audit')
            expect(page.get_by_role('heading', name='Auditoría GA4 (30 días · evento form_submit)')).to_be_visible()
            expect(page.get_by_text('Revisión manual en Google')).to_be_visible()
            expect(page.get_by_text('Medición mejorada', exact=False).first).to_be_visible()

            # 4. GA4-origin Ads conversions: inventory, primaries and manual steps.
            page.click('#measure-ads-conversions')
            expect(page.get_by_role('heading', name='Conversiones de Ads (GA4)')).to_be_visible()
            expect(page.get_by_text('Pasos manuales (crear la conversión)')).to_be_visible()
            expect(page.get_by_text('form_submit').first).to_be_visible()
            expect(page.get_by_text('CREATION_NOT_SUPPORTED', exact=False).first).to_be_visible()

            # 5. Client onboarding walkthrough: six steps, always with next_step.
            page.click('#measure-onboarding')
            expect(page.get_by_role('heading', name='Alta de cliente: GTM → Preview → publicación → evento → evento clave → conversión Ads')).to_be_visible()
            expect(page.locator('#measure-result > p').filter(has_text='Prueba en Preview').first).to_be_visible()
            expect(page.locator('#measure-result > p').filter(has_text='Qué hacer:').first).to_be_visible()

            # 6. Each staged change renders its own confirmation, disabled by default.
            cards = page.locator('#measure-changes .approval-card')
            expect(cards).to_have_count(3)
            expect(page.get_by_text('Dimensión personalizada GA4: EVENT:formulario')).to_be_visible()
            expect(page.get_by_text('Vínculo con Google Ads: ' + fx.CID)).to_be_visible()
            expect(page.get_by_text('Conversión de Ads (GA4): form_submit')).to_be_visible()
            expect(page.get_by_text('Escribe exactamente CREAR DIMENSION EVENT:formulario')).to_be_visible()
            expect(page.get_by_text('Escribe exactamente CONVERSION ADS form_submit')).to_be_visible()
            expect(page.get_by_text('Escritura deshabilitada en .env.').first).to_be_visible()
            for i in range(cards.count()):
                assert cards.nth(i).locator('.measure-approve').is_disabled(), 'approve must be disabled'
            # The Ads conversion card is gated by ALLOW_ADS_WRITE, which is off here.
            expect(page.get_by_text('Habilitar (importar)').first).to_be_visible()

            page.screenshot(path=str(Path(tempfile.gettempdir())/'measurement-ga4-smoke.png'), full_page=True)
            browser.close()
    finally:
        for p in reversed(patches):
            p.stop()
        fxctx.tearDown()

    assert not errors, errors
    print('OK browser_measurement_ga4_smoke: auditoría GA4, conversiones Ads, alta de cliente y cambios preparados en la interfaz')


if __name__ == '__main__':
    main()
