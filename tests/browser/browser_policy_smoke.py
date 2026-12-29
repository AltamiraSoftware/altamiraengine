"""Real clicks over the pilot draft: rejection, audit, request, authorization. Simulated Google."""
import json
import os
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
_read_text = Path.read_text
with patch.object(Path, 'read_text', lambda path, *a, **kw: '' if path.name == '.env' else _read_text(path, *a, **kw)):
    from altamira.core import engine as e  # noqa: F401
from tests.support import policy_fixture as fx
from tests.support.pilot_http import PilotHTTP
from playwright.sync_api import sync_playwright, expect


def main():
    fixture, errors = PilotHTTP(), []
    fixture.setUp()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.environ.get('CHROMIUM_PATH') or None, headless=True, args=['--no-sandbox'])
            page = browser.new_page(viewport={'width': 1440, 'height': 1000})
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.goto(f'http://127.0.0.1:{fixture.port}/')
            page.locator('#prompt').wait_for()
            page.locator('#tab-actions').click()
            card = page.locator('.proposal-card[data-proposal-id="' + fx.DRAFT + '"]')
            card.locator('.chat-validate').click()
            expect(card).to_contain_text('Google rechaza 7 textos por política')
            card.locator('.chat-policy').click()
            box = card.locator('.policy-review')
            expect(box.locator('.policy-findings li')).to_have_count(7)
            expect(box).to_contain_text('Google indica exención posible en las 7 infracciones')
            assert 'TEXTO-CLAVE' not in page.content()
            form = box.locator('.policy-prepare')
            for tick in form.locator('input[type=checkbox]').all():
                tick.check()
            form.locator('textarea').fill('Servicio sanitario autorizado, sin audiencias ni remarketing.')
            form.locator('button[type=submit]').click()
            allow = box.locator('.policy-authorize')
            expect(allow).to_contain_text('Todavía no se envía nada')
            assert fixture.google.keys_sent() == [0]
            allow.locator('input').fill('SOLICITO EXENCION ' + fx.PLAN['name'])
            if os.environ.get('SHOTS'):
                page.set_viewport_size({'width': 1440, 'height': 2600})
                box.screenshot(path=os.environ['SHOTS'] + '/policy.png')
                page.set_viewport_size({'width': 1440, 'height': 1000})
            allow.locator('button[type=submit]').click()
            expect(box).to_contain_text('Autorizada: se enviará al validar')
            assert fixture.google.keys_sent() == [0]
            card.locator('.chat-validate').click()
            expect(card).to_contain_text('lleva una solicitud de exención autorizada')
            assert fixture.google.keys_sent() == [0, 7] and all(b['validateOnly'] for b in fixture.google.sent)
            # Read-only installation: applying stays off, and there is no shortcut.
            expect(card.locator('.chat-run')).to_have_count(0)
            expect(card.locator('.chat-apply')).to_be_disabled()
            page.set_viewport_size({'width': 390, 'height': 844})
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
            from altamira.web import app
            from tests.ads.test_campaign_verification import SAFE
            draft=app.save_plan(fixture.clients[0],SAFE)
            chat=browser.new_page(permissions=['clipboard-read','clipboard-write'])
            chat.on('pageerror', lambda error: errors.append(str(error)))
            chat.goto(f'http://127.0.0.1:{fixture.port}/')
            chat.locator('#prompt').fill('Valida el borrador '+draft['id'])
            with patch.object(fx,'KEYWORDS',['terapia online','consulta online']):
                chat.locator('#send').click()
                chat.get_by_text('Copiar resumen',exact=True).click(timeout=10000)
            copied=chat.evaluate('navigator.clipboard.readText()')
            with chat.expect_download() as download:
                chat.get_by_text('Exportar turno',exact=True).click()
            raw=download.value.path().read_text(encoding='utf-8')
            receipt=json.loads(raw)
            assert copied==receipt['summary'] and copied.count(fx.POLICY)==2
            assert 'terapia online (PHRASE)' in copied and 'consulta online (EXACT)' in copied
            assert not any(k in raw for k in ('TEXTO-CLAVE','CLAVE_INTERNA','violatingText','protected','description'))
            assert all(b['validateOnly'] for b in fixture.google.sent)
            browser.close()
        assert not errors, errors
        print('OK browser_policy_smoke: rechazo, auditoría, solicitud y autorización sin envío prematuro')
    finally:
        fixture.tearDown()


if __name__ == '__main__':
    main()
