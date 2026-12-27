"""Phase 2 real-browser clicks against a synthetic, write-disabled HTTP fixture.

Optional QA dependency: Playwright, never used by the app. No external Ads calls.
"""
from contextlib import closing
import json
import sys
import os
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
_read_text = Path.read_text
with patch.object(Path, 'read_text', lambda path, *a, **kw: '' if path.name == '.env' else _read_text(path, *a, **kw)):
    from altamira.core import engine as e
from altamira.web import app
from altamira.ads import optimization as o
from tests.evidence.test_context_integration import ContextHTTP
from playwright.sync_api import sync_playwright, expect


def main():
    fixture = ContextHTTP()
    fixture.setUp()
    errors = []
    try:
        fixture.clients[0]['geo_ids'] = ['100']
        fixture.diag['previous'] = {'clicks': 29, 'cost': 18}
        fixture.diag['data']['campaign_config'] = [
            {'campaign': {'id': str(100+i), 'name': 'Fixture campaña '+str(i), 'status': 'PAUSED'},
             'metrics': {'costMicros': '19000000'}} for i in range(31)]
        with patch.object(o, 'diagnosis', return_value=fixture.diag), sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.environ.get('CHROMIUM_PATH') or None,headless=True, args=['--no-sandbox'])
            page = browser.new_page(viewport={'width': 1440, 'height': 1000})
            page.on('pageerror', lambda error: errors.append(str(error)))
            requests=[]
            page.on('request',lambda req: requests.append(req.url))
            page.goto(f'http://127.0.0.1:{fixture.port}/')
            page.locator('#prompt').wait_for()
            expect(page.locator('#mode')).to_contain_text('Solo lectura')
            expect(page.locator('#send')).to_be_enabled()
            assert not any('/api/business?' in url or '/api/reviews?' in url for url in requests), requests

            # Emergency stop is visible even in read-only mode; explicit rearm.
            page.locator('#runtime-stop').click()
            expect(page.locator('#mode')).to_contain_text('Escrituras bloqueadas')
            expect(page.locator('#runtime-stop')).to_contain_text('Rearmar')
            page.once('dialog', lambda dialog: dialog.accept('REARMAR ESCRITURAS'))
            page.locator('#runtime-stop').click()
            expect(page.locator('#mode')).to_contain_text('Solo lectura')

            # Saved diagnosis, KPI comparison and filtered/paginated evidence in chat.
            page.locator('#chat-diagnose').click()
            diagnostic = page.locator('#shared-context .reference-card').last
            expect(diagnostic.locator('.diagnosis')).to_contain_text('Periodo anterior')
            expect(diagnostic.locator('.diagnosis')).to_contain_text('29')
            diagnostic.locator('[data-dataset="campaign_config"]').click()
            dataset = diagnostic.locator('.diagnosis-dataset')
            expect(dataset.locator('tbody tr')).to_have_count(25)
            dataset.locator('.dataset-next').click()
            expect(dataset.locator('tbody tr')).to_have_count(6)
            dataset.locator('[name="campaign_id"]').fill('125')
            dataset.get_by_role('button', name='Filtrar evidencia', exact=True).click()
            expect(dataset.locator('tbody tr')).to_have_count(1)
            expect(dataset.locator('tbody')).to_contain_text('Fixture campaña 25')
            # JSON stays secondary rather than the primary evidence display.
            expect(diagnostic.locator('pre').first).not_to_be_visible()

            # Create an optimization without editing JSON.
            page.locator('#tab-actions').click()
            page.locator('#chat-create').click()
            form = page.locator('#proposal-form')
            form.locator('[name="title"]').fill('Fixture propuesta guiada')
            form.locator('[name="objective"]').fill('Revisar campaña sintética')
            form.locator('[name="evaluation"]').fill('Comparar periodos de prueba')
            form.locator('[name="target"]').fill('customers/1111111111/campaigns/12')
            form.locator('[name="reason"]').fill('Evidencia sintética revisada')
            form.get_by_role('button', name='Guardar propuesta', exact=True).click()
            proposal = page.locator('#chatApprovals .proposal-card').filter(has_text='Fixture propuesta guiada')
            expect(proposal).to_contain_text('(DRAFT)')
            expect(proposal.locator('.chat-run')).to_be_disabled()
            expect(page.locator('#count')).to_have_text('1')
            status, records = fixture.req('/api/proposals?client=daniela')
            assert status == 200 and records['total'] == 1, records
            ident = records['items'][0]['id']

            # Validation is a mocked read/validate-only operation. Read back the exact ID.
            validated = {'fingerprint': 'fixture-fingerprint', 'diff': [
                {'action': 'pause_campaign', 'campaign': 'Fixture campaña',
                 'target': 'customers/1111111111/campaigns/12', 'before': 'ENABLED',
                 'after': 'PAUSED', 'reason': 'Evidencia sintética revisada'}]}
            with patch.object(o, 'validate', return_value=validated):
                proposal.locator('.chat-validate').click()
                # Every card carries a fixed «DRAFT/VALIDATED» note: wait for the
                # diff itself, or the mock is gone before the request arrives.
                expect(proposal.locator('table')).to_contain_text('Antes')
            expect(proposal).to_contain_text('(VALIDATED)')
            expect(proposal.locator('table')).to_contain_text('ENABLED')
            expect(proposal.locator('table')).to_contain_text('PAUSED')
            expect(proposal.locator('.chat-apply')).to_be_disabled()
            status, saved = fixture.req('/api/proposals/get?client=daniela&kind=work&id='+ident)
            assert status == 200 and saved['status'] == 'VALIDATED', saved

            # Error is readable next to the proposal/resource and state resets to DRAFT with validation_error.
            with patch.object(o, 'validate', side_effect=e.Problem('Fixture campo target: campaña no accesible')):
                proposal.locator('.chat-validate').click()
                expect(proposal).to_contain_text('(DRAFT)')
                alert = proposal.get_by_role('alert')
                expect(alert).to_have_count(1)
                expect(alert).to_contain_text('campaña no accesible')
                expect(alert).to_contain_text('campaigns/12')
                expect(proposal.locator('.chat-apply')).to_have_count(0)
                expect(proposal.locator('table')).to_have_count(0)
            status, saved = fixture.req('/api/proposals/get?client=daniela&kind=work&id='+ident)
            assert status == 200 and saved['status'] == 'DRAFT', saved

            # The same component/state is used on the unified Tasks page.
            page.locator('[data-page="tasks"]').click()
            task = page.locator('#task-list .proposal-card').filter(has_text='Fixture propuesta guiada')
            expect(task).to_contain_text('(DRAFT)')
            expect(task).to_contain_text('campaña no accesible')
            expect(task.locator('.chat-apply')).to_have_count(0)
            expect(task.locator('table')).to_have_count(0)
            page.locator('#task-kind').select_option('plans')
            expect(page.locator('#task-list .proposal-card')).to_have_count(0)
            page.locator('#new-task').click()
            form = page.locator('#proposal-form')
            form.locator('[name="name"]').fill('Fixture campaña guiada')
            form.locator('[name="monthly_budget"]').fill('60')
            form.locator('[name="max_cpc"]').fill('1')
            form.locator('[name="group_name"]').fill('Grupo de prueba')
            form.locator('[name="group_landing"]').fill('https://'+fixture.clients[0]['domain']+'/servicio')
            form.locator('[name="keywords"]').fill('servicio de prueba')
            form.locator('[name="headlines"]').fill('Servicio de prueba\nConsulta información\nSolicita disponibilidad')
            form.locator('[name="descriptions"]').fill('Información del servicio de prueba.\nConsulta la disponibilidad del servicio de prueba.')
            form.get_by_role('button', name='Guardar propuesta', exact=True).click()
            expect(page.locator('#task-list .proposal-card')).to_contain_text('Fixture campaña guiada')
            expect(page.locator('#task-list .proposal-card')).to_contain_text('Titulares')
            expect(page.locator('#task-list .proposal-card')).to_contain_text('/servicio')
            status, saved = fixture.req('/api/proposals?client=daniela&kind=plans')
            assert status == 200 and saved['total'] == 1, saved
            plan_id = saved['items'][0]['id']
            status, saved = fixture.req('/api/proposals/get?client=daniela&kind=plans&id='+plan_id)
            assert status == 200 and saved['status'] == 'DRAFT', saved

            # Legacy is explicitly requested, read-only, and never reassigned.
            with closing(app.db()) as db,db:
                payload = {'title': 'Fixture histórica sin cuenta', 'actions': []}
                db.execute('INSERT INTO work_items VALUES(?,?,?,?,?,?,NULL)',
                           ('legacy-fixture', 'daniela', 'optimization', json.dumps(payload), 'DRAFT', '2026-01-01'))
            page.locator('#task-kind').select_option('')
            expect(page.locator('#task-status')).to_have_value('PENDING')
            expect(page.locator('#task-legacy')).to_be_disabled()
            expect(page.locator('#task-list')).not_to_contain_text('Fixture histórica sin cuenta')
            page.locator('#task-status').select_option('')
            expect(page.locator('#task-legacy')).to_be_enabled()
            page.locator('#task-legacy').check()
            legacy = page.locator('#task-list .proposal-card').filter(has_text='Fixture histórica sin cuenta')
            expect(legacy).to_contain_text('Acciones no disponibles')
            expect(legacy.locator('button')).to_have_count(0)
            page.locator('#task-status').select_option('PENDING')
            expect(page.locator('#task-legacy')).not_to_be_checked()
            expect(page.locator('#task-legacy')).to_be_disabled()
            expect(legacy).to_have_count(0)
            with closing(app.db()) as db,db:
                payload = json.loads(db.execute("SELECT payload FROM work_items WHERE id='legacy-fixture'").fetchone()[0])
                assert '_context_customer' not in payload

            # Budget increases cannot use the combined shortcut, even when validated.
            increase = app.save_work(fixture.clients[0], 'optimization', {
                'title': 'Fixture aumento', 'objective': 'Prueba', 'evaluation': 'Prueba',
                'actions': [{'type': 'increase_budget', 'target': 'customers/1111111111/campaigns/12',
                             'daily_eur': '3', 'reason': 'Fixture'}]})
            app.work_state(fixture.clients[0], increase['id'], 'VALIDATED', {
                'fingerprint': 'fixture-increase', 'diff': [{'action': 'increase_budget', 'before': '2', 'after': '3'}]})
            page.reload()
            page.locator('#prompt').wait_for()
            page.locator('#tab-actions').click()
            increase_card = page.locator('#chatApprovals .proposal-card').filter(has_text='Fixture aumento')
            expect(increase_card.locator('.chat-run')).to_have_count(0)
            expect(increase_card).to_contain_text('AUTORIZO AUMENTO Fixture aumento')
            expect(increase_card.locator('.chat-apply')).to_be_disabled()
            # Reload retains both proposal kinds and exact validation status.
            expect(page.locator('#chatApprovals')).to_contain_text('Fixture campaña guiada')
            expect(page.locator('#chatApprovals .proposal-card').filter(has_text='Fixture propuesta guiada')).to_contain_text('(DRAFT)')
            # Screenshot only when an explicit output directory is provided.
            if os.environ.get('QA_SCREENSHOT_DIR'):
                page.screenshot(path=str(Path(os.environ['QA_SCREENSHOT_DIR'])/'phase2-chat.png'), full_page=True)
            page.locator('#client').select_option('borja')
            expect(page.locator('#chatApprovals .proposal-card')).to_have_count(0)
            expect(page.locator('#shared-context')).not_to_contain_text('Fixture campaña')
            assert not errors, errors
            fixture.network.assert_not_called()
            browser.close()
        print(json.dumps({'browser': 'Chromium', 'guided_optimization': True, 'guided_campaign': True,
                          'shared_proposals': True, 'readable_diff': True, 'diagnosis_tables_filters_paging': True,
                          'legacy_read_only': True, 'budget_consent_gate': True, 'validation_error': True,
                          'reload_and_client_isolation': True, 'ads_network_calls': 0, 'page_errors': errors}))
    finally:
        fixture.tearDown()


if __name__ == '__main__':
    main()
