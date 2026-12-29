"""Chromium QA: la biblioteca de investigación desde la interfaz real.

Dos versiones contradictorias de un JSON maestro: se revisan, se guardan, se
consultan y se comparan sin perder la primera. Set SHOTS=<dir> to keep captures.
"""
import copy
import json
import os
import shutil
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
from tests.evidence.test_research_archive import MASTER
from playwright.sync_api import sync_playwright, expect


def main():
    fxctx = ContextHTTP()
    fxctx.setUp()
    errors = []
    first = {**copy.deepcopy(MASTER), 'business': {'domain': 'example.com'}, 'contacto': {'email': 'ana@persona.example'},
             'nota': '<img src=x onerror="window.injected=1">'}
    second = copy.deepcopy(first)
    second['obtained_at'] = '2026-12-20'
    second['keywords'][0]['volume'] = 210
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / 'data'
        root.mkdir()
        shutil.copytree(e.ROOT / 'static', root / 'static')
        patch.object(app, 'ROOT', root).start()
        patch.object(e, 'ROOT', root).start()
        master = Path(tmp) / 'maestro.json'
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(executable_path=os.environ.get('CHROMIUM_PATH'), args=['--no-sandbox', '--disable-dev-shm-usage'])
                page = browser.new_page(viewport={'width': 1440, 'height': 1000})
                page.on('pageerror', lambda exc: errors.append(str(exc)))
                page.on('dialog', lambda d: d.accept())

                def shot(name):
                    if os.environ.get('SHOTS'):
                        page.screenshot(path=str(Path(os.environ['SHOTS']) / (name + '.png')), full_page=True)
                page.goto('http://127.0.0.1:%d/' % fxctx.port)
                page.locator('#prompt').wait_for()
                page.locator('[data-page="research"]').click()
                library = page.locator('#research-library')
                expect(library.get_by_text('Aún no hay investigaciones')).to_be_visible()

                def review(doc):
                    master.write_text(json.dumps(doc, ensure_ascii=False), encoding='utf-8')
                    library.locator('.library-file').set_input_files(str(master))
                    library.locator('.library-review').click()
                    library.locator('.library-preview').wait_for()

                # 1. The preview shows phases and what stays out of the AI's reach.
                review(first)
                preview = library.locator('.library-preview')
                expect(preview.get_by_text('landing_audit')).to_be_visible()
                expect(preview.get_by_text('Fragmentos reservados a este equipo')).to_be_visible()
                shot('biblioteca-revision')
                preview.locator('[name=study]').select_option('append')
                preview.locator('[name=reviewed]').check()
                preview.get_by_role('button', name='Guardar investigación').click()
                expect(library.locator('.library-item')).to_have_count(1)
                expect(library.locator('.library-item summary').first).to_contain_text('Solo local')
                assert (root / 'research' / 'daniela.csv').exists()

                # 2. The second file is a new version; both values stay visible.
                review(second)
                expect(preview).to_contain_text('1 valores distintos')
                expect(preview.locator('[name=target]')).to_be_visible()
                preview.locator('[name=reviewed]').check()
                preview.locator('[name=shared]').check()
                preview.get_by_role('button', name='Guardar investigación').click()
                item = library.locator('.library-item')
                expect(item.locator('summary').first).to_contain_text('versión 2')
                expect(item.locator('summary').first).to_contain_text('IA habilitada')

                # The comparison stays on the version the operator chose until told otherwise.
                line = library.locator('.dataset-line')
                expect(line).to_contain_text('versión 1')
                expect(line).to_contain_text('hay una versión 2')
                item.locator('summary').first.click()
                item.locator('.library-activate[data-v="2"]').click()
                expect(line).to_contain_text('versión 2')
                expect(item.locator('.library-activate')).to_have_count(1)

                from altamira.ads import optimization, keyword_guard
                from tests.ads.test_research_ads import ROWS, keyword, measured
                source={**ROWS,'keyword_config':[keyword(1,'terapia de pareja'),keyword(2,'consulta online','EXACT','PAUSED')],
                        'keyword_performance':[measured(i,80,40,0) for i in (1,2)]}
                with patch.object(optimization,'read',side_effect=lambda c,k,*a:source[k]), patch.object(keyword_guard,'read_shared',return_value={'entries':[]}), patch.object(e,'report',return_value=[]):
                    page.locator('#semcapture').click()
                    expect(page.locator('.sem-list')).to_contain_text('Activa · Revisar medición y gasto')
                    evidence=page.locator('.sem-list details').filter(has_text='Pausada · Evidencia histórica')
                    evidence.locator('summary').click(timeout=5000)
                    expect(evidence).to_contain_text('originales')
                    expect(evidence).to_contain_text('Clics Ads: 80 · Conversiones: 0')
                    page.locator('#semreplay').click()
                    expect(page.locator('#researchresult')).to_contain_text('versión 2')
                library.locator('[name=q]').fill('terapia de pareja')
                library.locator('.library-search').get_by_role('button', name='Buscar').click()
                expect(library.locator('.library-differs').first).to_contain_text('170 (v1)')
                expect(library.locator('.library-differs').first).to_contain_text('210 (v2)')
                shot('biblioteca-busqueda')

                # 3. Contradiction decided without deleting an observation.
                item.locator('summary').first.click()
                item.get_by_role('button', name='Ver contradicciones').click()
                clash = item.locator('.library-conflict')
                expect(clash).to_have_count(1)
                clash.locator('summary').click()
                clash.locator('[name=chosen]').select_option('2')
                clash.locator('[name=decision]').fill('Dato más reciente')
                clash.get_by_role('button', name='Registrar decisión').click()
                expect(item.locator('.library-conflict .chip')).to_have_text('Decidido')
                item.locator('.library-conflict summary').click()
                shot('biblioteca-contradicciones')

                # 4. Reading and downloading the first version, byte for byte.
                item.locator('.library-open[data-v="1"]').click()
                item.locator('.library-into[data-p="/research_plan"]').click()
                item.locator('.library-into[data-p="/research_plan/phase_status"]').click()
                expect(item.locator('.library-detail')).to_contain_text('completed')
                with page.expect_download() as download:
                    item.locator('.library-download[data-v="1"]').click()
                assert json.loads(Path(download.value.path()).read_text(encoding='utf-8')) == first

                # 5. Narrow screen, other client, and no script from the file.
                page.set_viewport_size({'width': 390, 'height': 844})
                shot('biblioteca-movil')
                wide = page.evaluate('() => document.documentElement.scrollWidth - document.documentElement.clientWidth')
                assert wide <= 0, 'desborde horizontal de %d px' % wide
                page.locator('#client').select_option('borja')
                page.locator('[data-page="research"]').click()
                expect(page.locator('#research-library').get_by_text('Aún no hay investigaciones')).to_be_visible()
                assert page.evaluate('() => window.injected') is None
                assert not errors, errors
                browser.close()
        finally:
            patch.stopall()
            fxctx.tearDown()
    print('OK browser_research_library_smoke: versiones, contradicciones, lectura y aislamiento')


if __name__ == '__main__':
    main()
