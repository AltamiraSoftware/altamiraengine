"""Real browser: a natural launch request, a blocked provider turn and one card.

Optional QA dependency: Playwright, never used by the app. No external calls.
"""
import os
import sys
import threading
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
_read_text = Path.read_text
with patch.object(Path, 'read_text', lambda path, *a, **kw: '' if path.name == '.env' else _read_text(path, *a, **kw)):
    import engine as e
import app
import launch_fixture as F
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

            def ask(text, *script):
                f.script[:] = script
                before = page.locator('.message.bot:not(.pending)').count()
                page.locator('#prompt').fill(text)
                page.locator('#send').click()
                expect(page.locator('.message.bot:not(.pending)')).to_have_count(before + 1, timeout=30000)
                return page.locator('.message.bot:not(.pending)').last

            plan = ask(F.PROMPT, F.reply('Plan de lanzamiento.'))
            for finding in (F.SEARCH_NAME, '500 filas analizadas', 'Conclusiones del estudio'):
                expect(plan).to_contain_text(finding)
            assert not f.drafts()

            save = 'Prepara y guarda un borrador para la campaña ' + F.SEARCH_NAME + ' con keywords del grupo Infantil'
            call = lambda ident: [F.call('propose_changes', F.keyword_plan(), ident)]
            done = ask(save, F.reply(calls=call('c1'), **F.blocked()), F.reply(calls=call('c2')), F.reply('Propuesta lista.'))
            drafts = f.drafts()
            assert len(drafts) == 1 and drafts[0]['status'] == 'DRAFT', drafts
            expect(done).to_contain_text(drafts[0]['id'])
            page.locator('#tab-actions').click()
            card = page.locator('#chatApprovals .proposal-card')
            expect(card).to_have_count(1)
            expect(card).to_contain_text('Ampliar Infantil')
            expect(card).to_contain_text('(DRAFT)')

            with patch.object(e, 'ads', return_value={}) as ads:
                expect(ask('Valida el borrador')).to_contain_text('sin crear ni modificar recursos')
            assert ads.call_args.args[2]['validateOnly'] is True
            assert f.drafts()[0]['status'] == 'VALIDATED'
            browser.close()
        assert not errors, errors
        print('Evidence smoke: OK')
    finally:
        server.shutdown()
        server.server_close()
        f.close()


if __name__ == '__main__':
    main()
