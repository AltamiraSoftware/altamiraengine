"""Pilot request in Chromium: preview, draft, validation, interruption and duplicates.

Synthetic account and scripted provider; no real Ads read, validation or change.
"""
import json
import os
import sys
import threading
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from altamira.core import engine as e
from altamira.web import app
from tests.support import launch_fixture as F
from playwright.sync_api import expect, sync_playwright


def main():
    f, errors = F.Launch(), []
    server = app.ThreadingHTTPServer(('127.0.0.1', 0), app.Handler)
    origin = f'127.0.0.1:{server.server_address[1]}'
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with patch.object(app, 'HOSTS', {origin}), patch.object(app, 'ORIGINS', {'http://' + origin}), sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.environ.get('CHROMIUM_PATH') or None, headless=True, args=['--no-sandbox'])
            page = browser.new_page(viewport={'width': 1440, 'height': 1000})
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.goto('http://' + origin + '/')
            strip = page.locator('#pending-task')

            def turn(act, *script):
                f.script[:] = script
                before = page.locator('.message.bot:not(.pending)').count()
                act()
                expect(page.locator('.message.bot:not(.pending)')).to_have_count(before + 1, timeout=30000)
                return page.locator('.message.bot:not(.pending)').last

            def ask(text, *script):
                page.locator('#prompt').fill(text)
                return turn(page.locator('#send').click, *script)

            def press(label, *script):
                return turn(strip.get_by_role('button', name=label).click, *script)

            cut = ask(F.REQUEST, F.compose(F.outline()), F.down)
            expect(cut).to_contain_text('Diseño sin terminar')
            expect(cut).not_to_contain_text('Análisis parcial')
            page.reload()                                   # the pending design survives the page
            expect(page.locator('.message.bot:not(.pending)')).to_have_count(1)     # history loaded, before counting again
            expect(strip).to_contain_text('Search Infantil Madrid')
            done = press('Continuar', F.compose(F.ads()))
            expect(done).to_contain_text('Pide tu primera sesión')
            assert not f.drafts()
            expect(strip).to_contain_text('Vista previa sin guardar')
            if os.environ.get('SHOTS'):
                page.screenshot(path=os.environ['SHOTS'] + '/campaign.png')
                page.set_viewport_size({'width': 390, 'height': 844})
                page.screenshot(path=os.environ['SHOTS'] + '/campaign-mobile.png')
                page.set_viewport_size({'width': 1440, 'height': 1000})
            press('Guardar borrador')
            assert [d['status'] for d in f.drafts()] == ['DRAFT']
            expect(strip).to_be_hidden()
            with patch.object(e, 'ads', return_value={}) as remote:
                expect(ask('Valida el borrador')).to_contain_text('sin crear ni modificar recursos')
            card = page.locator('.message.bot:not(.pending)').last
            page.context.grant_permissions(['clipboard-read', 'clipboard-write'])
            card.get_by_text('Copiar resumen').click()
            copied = page.evaluate('navigator.clipboard.readText()')
            with page.expect_download() as download:
                card.get_by_text('Exportar turno').click()
            receipt = json.loads(download.value.path().read_text(encoding='utf-8'))
            assert copied == receipt['summary'] and 'validateOnly' in copied and 'r1' in copied
            assert receipt['proposals'][0]['id'] == f.drafts()[0]['id']
            assert remote.call_args.args[2]['validateOnly'] is True
            again = ask(F.REQUEST + ', y guarda un borrador', F.compose(F.outline(monthly_budget=180)), F.compose(F.ads()))
            expect(again).to_contain_text('Ya tienes un borrador muy parecido')
            press('Actualizar el existente')
            assert sorted(d['status'] for d in f.drafts()) == ['DRAFT', 'SUPERSEDED'], f.drafts()

            old = next(d for d in f.drafts() if d['status'] == 'DRAFT')
            page.locator('#tab-actions').click()
            card = page.locator(f'.proposal-card[data-proposal-id="{old["id"]}"]')
            card.get_by_role('button', name='Editar borrador').click()
            editor = card.locator('.revision-editor')
            expect(editor.get_by_role('button', name='Quitar palabra clave')).to_have_count(3)
            editor.get_by_role('button', name='Quitar grupo 2', exact=True).click()
            expect(editor.get_by_role('button', name='Quitar grupo 1', exact=True)).to_be_disabled()
            editor.get_by_role('button', name='Quitar palabra clave 1', exact=True).click()
            expect(editor.get_by_role('button', name='Quitar palabra clave 1', exact=True)).to_be_disabled()
            editor.get_by_role('button', name='Guardar revisión').click()
            expect(card).to_have_count(0)
            revised = next(d for d in f.drafts() if d['status'] == 'DRAFT')
            assert revised['payload']['revision_of'] == old['id']
            assert revised['payload']['groups'] == [{**old['payload']['groups'][0], 'keywords': old['payload']['groups'][0]['keywords'][1:]}]
            assert app.get_plan(f.c, old['id'])['status'] == 'SUPERSEDED'
            new_card = page.locator(f'.proposal-card[data-proposal-id="{revised["id"]}"]')
            with patch.object(e, 'ads', return_value={}) as remote:
                new_card.get_by_role('button', name='Validar en Google · sin cambios', exact=True).click()
                expect(new_card).to_contain_text('Validada')
            operations = remote.call_args.args[2]
            assert operations['validateOnly'] is True
            criteria = [op['adGroupCriterionOperation']['create']['keyword']
                        for op in operations['mutateOperations'] if 'adGroupCriterionOperation' in op]
            assert criteria == [dict(text='psicologo infantil', matchType='EXACT')], criteria
            browser.close()
        assert not errors, errors
        print('Campaign smoke: OK')
    finally:
        server.shutdown()
        server.server_close()
        f.close()


if __name__ == '__main__':
    main()
