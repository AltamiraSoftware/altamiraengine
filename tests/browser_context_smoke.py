"""Optional real-browser Phase 1 smoke test. Run with a Playwright-enabled Python.
No live credentials, APIs or client data are used; all state lives in a temp DB.
"""
import json
import sys
import os
import threading
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
sys.path.insert(0,str(Path(__file__).resolve().parent))
# Import without touching the operator's secret file.
_read_text=Path.read_text
with patch.object(Path,'read_text',lambda path,*a,**kw:'' if path.name=='.env' else _read_text(path,*a,**kw)):
    import engine as e
from test_context_integration import ContextHTTP, response
import optimization as o
from playwright.sync_api import sync_playwright, expect


def main():
    fixture=ContextHTTP('test_tab_diagnosis_is_available_without_live_account_read')
    fixture.setUp()
    started=threading.Event();release=threading.Event()
    payloads=[]
    def model(url,data,headers,**kwargs):
        assert url.startswith('https://openrouter.ai/'), 'Unexpected external API'
        payloads.append(data)
        started.set()
        assert release.wait(15), 'Fixture response not released'
        return response('RECOMENDACION-FIXTURE: revisa la medición del diagnóstico guardado.')
    try:
        with patch.object(o,'diagnosis',return_value=fixture.diag),patch.object(e,'request',side_effect=model),sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.environ.get('CHROMIUM_PATH'),headless=True,args=['--no-sandbox'])
            page=browser.new_page(viewport={'width':1440,'height':1000})
            errors=[];page.on('pageerror',lambda error:errors.append(str(error)))
            page.goto(f'http://127.0.0.1:{fixture.port}/')
            page.locator('#prompt').wait_for()
            page.locator('[data-page="intel"]').click()
            page.locator('#diagnose').click()
            page.locator('#diagnosis-readable h3').filter(has_text='Diagnóstico guardado').wait_for()
            page.locator('[data-page="assistant"]').click()
            page.locator('#prompt').fill('Revisa el diagnóstico guardado: ¿qué recomiendas?')
            page.locator('#send').click()
            assert started.wait(10)
            page.locator('#client').select_option('borja')
            page.locator('#prompt').wait_for()
            release.set()
            page.wait_for_timeout(600)
            assert 'RECOMENDACION-FIXTURE' not in page.locator('#messages').inner_text()
            page.locator('#client').select_option('daniela')
            page.get_by_text('RECOMENDACION-FIXTURE: revisa la medición del diagnóstico guardado.',exact=False).wait_for()
            # Returning while the job finishes rebuilds the chat once more.
            expect(page.locator('#messages .pending')).to_have_count(0)
            page.locator('#messages .reference-card summary').first.click()
            page.locator('#messages').get_by_role('button',name='Ver evidencia guardada').first.click()
            expect(page.locator('#messages .reference-card .diagnosis').first).to_contain_text('2026-12-01')
            page.get_by_text('Trazabilidad del turno',exact=True).last.click()
            page.get_by_role('button',name='Ver fuentes y herramientas').last.click()
            expect(page.locator('.trace table').last).to_contain_text('get_client_context')
            page.reload()
            page.get_by_text('RECOMENDACION-FIXTURE: revisa la medición del diagnóstico guardado.',exact=False).wait_for()
            expect(page.locator('[data-context-id]').first).to_be_attached()
            fixture.legacy_record()
            page.reload()
            page.get_by_role('button',name='Revisar registros sin cuenta').click()
            page.once('dialog',lambda dialog:dialog.accept('VINCULAR legacy A 1111111111'))
            page.get_by_role('button',name='Confirmar cuenta de este registro').click()
            expect(page.locator('#toast')).to_contain_text('Registro vinculado')
            expect(page.locator('#context-legacy')).to_have_count(0)
            status,legacy=fixture.req('/api/context/query',{'tool':'get_diagnosis','arguments':{'diagnosis_id':'legacy'}})
            assert status==200 and legacy['id']=='legacy'
            page.reload()
            expect(page.locator('#shared-context')).to_be_visible()
            expect(page.locator('#context-legacy')).to_have_count(0)
            assert 'PRIVATE-TERM' not in json.dumps(payloads)
            assert not errors,errors
            print(json.dumps({'browser':'Chromium','diagnosis_from_tab':True,'chat_uses_saved_evidence':True,
                              'evidence_click':True,'turn_trace_click':True,'reload':True,
                              'pending_client_switch_isolated':True,'legacy_attribution_click_and_reload':True,
                              'page_errors':errors,'model_calls':len(payloads)}))
            browser.close()
    finally:
        release.set();fixture.tearDown()


if __name__=='__main__':main()
