"""Optional Chromium QA: conversation-first navigation, documents, customer isolation.
Runs only synthetic fixtures, no provider or Ads network."""
import os
import sys
import threading
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
sys.path.insert(0,str(Path(__file__).resolve().parent))
_read_text=Path.read_text
with patch.object(Path,'read_text',lambda p,*a,**kw:'' if p.name=='.env' else _read_text(p,*a,**kw)):
    import engine as e
import app
from test_context_integration import ContextHTTP, response
from playwright.sync_api import sync_playwright,expect

def main():
    fx=ContextHTTP();fx.setUp()
    event=threading.Event();release=threading.Event()
    def model(url,data,headers,**kwargs):
        assert url.startswith('https://openrouter.ai/')
        if any(m.get('content')=='Consulta A' for m in data['messages']):
            event.set();assert release.wait(12)
            return response('Respuesta A')
        return response('Respuesta B')
    try:
        with patch.object(e,'request',side_effect=model),sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.environ.get('CHROMIUM_PATH') or None,headless=True,args=['--no-sandbox'])
            page=browser.new_page(viewport={'width':1440,'height':1000})
            errors=[];page.on('pageerror',lambda error:errors.append(str(error)))
            page.goto(f'http://127.0.0.1:{fx.port}/')
            expect(page.locator('#tab-context')).to_have_attribute('aria-selected','true')
            page.locator('#openfiles').click()
            expect(page.locator('#tab-files')).to_have_attribute('aria-selected','true')
            page.get_by_text('Añadir referencia de texto',exact=True).click()
            form=page.locator('#doc-form')
            form.locator('[name=title]').fill('Briefing fixture')
            form.locator('[name=content]').fill('Solicitudes de primera cita.')
            form.locator('[name=reviewed]').check()
            form.locator('[name=shared]').check()
            form.get_by_role('button',name='Guardar referencia').click()
            card=page.locator('.doc-card').filter(has_text='Briefing fixture')
            expect(card).to_contain_text('IA habilitada')
            card.locator('summary').click()
            card.get_by_role('button',name='Consultar en el chat').click()
            expect(page.locator('#prompt')).to_have_value(__import__('re').compile('Briefing fixture'))
            page.locator('#prompt').fill('Consulta A');page.locator('#send').click();assert event.wait(5)
            page.locator('#client').select_option('borja')
            expect(page.locator('#send')).to_be_enabled()
            page.locator('#openfiles').click()
            expect(page.locator('.doc-card')).to_have_count(0)
            page.locator('#prompt').fill('Consulta B');page.locator('#send').click()
            expect(page.locator('#messages')).to_contain_text('Respuesta B')
            release.set()
            page.locator('#client').select_option('daniela')
            expect(page.locator('#messages')).to_contain_text('Respuesta A')
            expect(page.locator('#messages')).not_to_contain_text('Respuesta B')
            page.reload()
            expect(page.locator('#messages')).to_contain_text('Respuesta A')
            page.locator('#openfiles').click()
            card=page.locator('.doc-card').filter(has_text='Briefing fixture')
            card.locator('summary').click();card.get_by_role('button',name='Retirar acceso IA').click()
            expect(card).to_contain_text('Solo local')
            # Validate the new operator declaration UI and account isolation.
            page.locator('[data-page="settings"]').click()
            expect(page.locator('#measured')).not_to_be_checked()
            page.locator('#lead-actions').fill('customers/1111111111/conversionActions/99')
            page.locator('#measured').check()
            page.locator('#strategyForm').get_by_role('button',name='Guardar perfil').click()
            expect(page.locator('#toast')).to_contain_text('Perfil guardado')
            page.locator('[data-page="assistant"]').click()
            expect(page.locator('.workspace-status')).to_contain_text('Medición declarada para automatización')
            page.locator('#client').select_option('borja')
            expect(page.locator('.workspace-status')).to_contain_text('Medición pendiente')
            page.locator('#client').select_option('daniela')
            expect(page.locator('.workspace-status')).to_contain_text('Medición declarada para automatización')
            page.set_viewport_size({'width':390,'height':844})
            expect(page.locator('#prompt')).to_be_visible()
            assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth'), 'Horizontal overflow on mobile'
            assert not errors,errors
            browser.close()
    finally:
        release.set();fx.tearDown()

if __name__=='__main__':main()
