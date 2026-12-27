"""Real clicks over a created campaign: what was approved, what Google holds and its review. Simulated Google."""
import os
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
_read_text = Path.read_text
with patch.object(Path, 'read_text', lambda path, *a, **kw: '' if path.name == '.env' else _read_text(path, *a, **kw)):
    from altamira.core import engine as e
from altamira.measurement import conversion_contract
from altamira.web import app
from tests.support import policy_fixture as fx
from tests.support.pilot_http import PilotHTTP
from playwright.sync_api import sync_playwright, expect

WORDS = [{'text': 'terapia online', 'match': 'PHRASE'}, {'text': 'consulta online', 'match': 'EXACT'}]
PROOF = {'dataset': None, 'study_rows': 500, 'excluded': {'SOLO_SEO': 167}, 'examples': {'SOLO_SEO': ['que es la terapia']},
         'keywords': [{**WORDS[0], 'origin': 'ESTUDIO', 'ref': 'E1', 'term': 'terapia online', 'channel': 'ADS', 'intent': 3, 'service': 'Terapia', 'volume': 320, 'cpc': 1.4, 'in_ads': 'NOT_BOUGHT', 'notes': []}, {**WORDS[1], 'origin': 'HIPOTESIS'}]}


def main():
    fixture, errors = PilotHTTP(), []
    fixture.setUp()
    account, c = fixture.google.account, fixture.clients[0]
    rows = {'account': lambda: [{'customer': {'currencyCode': 'EUR'}}], 'conversions': lambda: account.query('SELECT x FROM conversion_action'), 'inventory': lambda: account.query('SELECT x FROM campaign')}
    try:
        with patch.object(e, 'report', side_effect=lambda c, kind, *a: rows[kind]()):
            plan = {**fx.PLAN, 'name': 'Campaña comprobada', 'groups': [{**fx.PLAN['groups'][0], 'keywords': WORDS}], 'evidence': PROOF, 'conversion': {**conversion_contract.resolve(c), 'business': 'Solicitud de primera sesión'}}
            saved = app.save_plan(c, plan)
            with patch.dict(os.environ, {'ALLOW_ADS_WRITE': 'true'}):
                app.apply_campaign(c, app.validate_saved(c, 'plans', saved))
            writes = len(fixture.google.sent)
            with sync_playwright() as pw:
                browser = pw.chromium.launch(executable_path=os.environ.get('CHROMIUM_PATH') or None, headless=True, args=['--no-sandbox'])
                page = browser.new_page(viewport={'width': 1440, 'height': 1000})
                page.on('pageerror', lambda error: errors.append(str(error)))
                page.goto(f'http://127.0.0.1:{fixture.port}/')
                page.locator('#prompt').wait_for()
                page.locator('#tab-actions').click()
                page.locator('#proposal-status').select_option('')          # finished records are not in the pending list
                card = page.locator('.proposal-card[data-proposal-id="' + saved['id'] + '"]')
                expect(card).to_contain_text('Campaña creada en pausa y comprobada')
                expect(card).to_contain_text('coincide con el borrador aprobado')
                expect(card).to_contain_text('heredado de la cuenta')
                card.get_by_text('Por qué estas keywords (2)').click()
                expect(card).to_contain_text('hipótesis, no consta en el estudio')
                expect(card).to_contain_text('167 fuera porque el estudio la reserva para SEO')
                # Google finishes its review and someone edits the account.
                account.campaigns['77']['ads'][0]['policySummary'] = {'approvalStatus': 'DISAPPROVED', 'reviewStatus': 'REVIEWED', 'policyTopicEntries': [{'topic': 'HEALTH_IN_PERSONALIZED_ADS'}]}
                account.campaigns['77']['budget']['amountMicros'] = '9000000'
                card.locator('.chat-verify').click()
                expect(card).to_contain_text('Requiere revisión')
                expect(card).to_contain_text('distinta de la aprobada en Presupuesto diario')
                expect(card).to_contain_text('hay elementos rechazados')
                card.get_by_text('Revisión de políticas: por resolver (1)').click()
                expect(card).to_contain_text('HEALTH_IN_PERSONALIZED_ADS')
                expect(card.locator('.chat-run, .chat-apply')).to_have_count(0)
                if os.environ.get('SHOTS'):
                    page.set_viewport_size({'width': 1440, 'height': 2600})
                    page.wait_for_timeout(4500)      # the notice fades
                    card.screenshot(path=os.environ['SHOTS'] + '/verification.png')
                page.set_viewport_size({'width': 390, 'height': 844})
                assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
                browser.close()
            assert len(fixture.google.sent) == writes, 'checking must never write'
        assert not errors, errors
        print('OK browser_verification_smoke: configuración, revisión de políticas y nueva comprobación sin escribir')
    finally:
        fixture.tearDown()


if __name__ == '__main__':
    main()
