"""Chromium QA: subir un estudio de ~1,2 MB desde la interfaz real.

Antes fallaba en dos muros: el tope de cuerpo HTTP (500.000 bytes) y el límite de
400 KB del importador. Aquí se sube un CSV de 3.000 filas por el `<input type=file>`
real y se comprueba la notificación de filas importadas y el archivo en disco.

  CHROMIUM_PATH=/workspace/.playwright-browsers/<build>/chrome-linux64/chrome \
  LD_LIBRARY_PATH=/workspace/.pw-libs python3 tests/browser_study_limit_smoke.py
"""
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
from tests.evidence.test_context_integration import ContextHTTP
from tests.web.test_research_import_limit import study_csv
from playwright.sync_api import sync_playwright, expect


def main():
    fxctx = ContextHTTP()
    fxctx.setUp()
    errors = []
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / 'data'
        root.mkdir()
        # ROOT también sirve los estáticos: se enlazan para no romper la página.
        (root / 'static').symlink_to(e.ROOT / 'static')
        patch.object(app, 'ROOT', root).start()
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(executable_path=os.environ.get('CHROMIUM_PATH'),
                                             args=['--no-sandbox', '--disable-dev-shm-usage'])
                page = browser.new_page(viewport={'width': 1440, 'height': 1000})
                page.on('pageerror', lambda exc: errors.append(str(exc)))
                page.on('dialog', lambda d: d.accept())
                page.goto('http://127.0.0.1:%d/' % fxctx.port)
                page.locator('#prompt').wait_for()
                page.locator('details.nav-advanced > summary').click()
                page.locator('[data-page="research"]').click()

                # 1. The server publishes its limit and the UI uses it.
                limit = page.evaluate('() => [boot.limits.research_chars, studyMaxChars()]')
                assert limit == [e.RESEARCH_MAX_CHARS, e.RESEARCH_MAX_CHARS], limit

                # 2. A real 1,2 MB study (3.000 rows) goes in through the file input.
                raw = study_csv(3000)
                assert len(raw) > 400000
                study = Path(tmp) / 'semrush.csv'
                study.write_text(raw, encoding='utf-8')
                page.locator('#csvfile').set_input_files(str(study))
                page.locator('#csvimport').click()
                expect(page.get_by_text('Importadas 3000 filas')).to_be_visible(timeout=60000)
                saved = root / 'research' / 'daniela.csv'
                assert saved.exists(), 'el estudio no se escribió'
                assert saved.stat().st_size > 400000

                # 3. An oversized file is refused client-side with the real limit.
                too_big = Path(tmp) / 'enorme.csv'
                too_big.write_bytes(b'Keyword\n' + b'x' * (e.RESEARCH_MAX_CHARS + 1024))
                page.locator('#csvfile').set_input_files(str(too_big))
                page.locator('#csvimport').click()
                expect(page.get_by_text('Estudio demasiado grande. Máximo 8 MB')).to_be_visible()
                assert not errors, errors
                browser.close()
        finally:
            patch.stopall()
            fxctx.tearDown()
    print('OK browser_study_limit_smoke: estudio de 1,2 MB importado desde la interfaz')


if __name__ == '__main__':
    main()
