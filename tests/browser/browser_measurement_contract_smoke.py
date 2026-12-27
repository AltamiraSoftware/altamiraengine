"""Optional Chromium QA for the synthetic lead-measurement contract.

Loads tests/measurement_contract.html in real Chromium and asserts the contract
behaviour: an invalid form or a server error never produces a lead; a success
produces exactly one lead_form_success and one generate_lead; a double click or
reload does not duplicate the signal; consent denial produces no lead; and no
signal payload carries form field values. Synthetic and local only.
"""
import json
import os
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright, expect

FORM_FIELDS = ('name', 'phone', 'email', 'symptoms')
SECRETS = ('Ana Fixture', '600000000', 'ana@example.com', 'dolor de espalda')


def signals(page):
    return page.evaluate('window.__signals')


def leads(rows):
    return [x for x in rows if x.get('event') in ('lead_form_success', 'generate_lead')]


def main():
    url = (Path(__file__).resolve().parents[1] / 'support/measurement_contract.html').as_uri()
    errors = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ.get('CHROMIUM_PATH'), headless=True, args=['--no-sandbox'])
        page = browser.new_page()
        page.on('pageerror', lambda error: errors.append(str(error)))

        # 1. Invalid form: attempt only, never a lead.
        page.goto(url)
        page.click('#submit')
        rows = signals(page)
        assert not leads(rows), rows
        assert any(x['event'] == 'form_submit_attempt' and x.get('valid') is False for x in rows), rows

        # 2. Server error: attempt with error, never a lead.
        page.goto(url)
        page.evaluate('window.__config.failServer=true')
        page.fill('#name', SECRETS[0]); page.fill('#phone', SECRETS[1])
        page.click('#submit')
        expect(page.locator('#status')).to_contain_text('Error')
        rows = signals(page)
        assert not leads(rows), rows
        assert any(x['event'] == 'form_submit_attempt' and x.get('error') is True for x in rows), rows

        # 3. Success: exactly one lead signal of each kind, payload free of form data.
        page.goto(url)
        page.fill('#name', SECRETS[0]); page.fill('#phone', SECRETS[1])
        page.fill('#email', SECRETS[2]); page.fill('#symptoms', SECRETS[3])
        page.click('#submit')
        expect(page.locator('#status')).to_contain_text('Solicitud recibida')
        rows = signals(page)
        success = [x for x in rows if x['event'] == 'lead_form_success']
        generated = [x for x in rows if x['event'] == 'generate_lead']
        assert len(success) == 1 and len(generated) == 1, rows
        blob = json.dumps(rows)
        for secret in SECRETS:
            assert secret not in blob, secret
        for key in FORM_FIELDS:
            assert key not in json.dumps(generated), key
        # Destination event matches the configured one.
        assert generated[0]['event'] == page.evaluate('window.__config.destination.event')

        # 4. Double click: still exactly one lead signal.
        page.goto(url)
        page.fill('#name', SECRETS[0]); page.fill('#phone', SECRETS[1])
        page.evaluate("document.getElementById('lead').requestSubmit();document.getElementById('lead').requestSubmit()")
        page.wait_for_timeout(120)
        rows = signals(page)
        assert len([x for x in rows if x['event'] == 'lead_form_success']) == 1, rows
        # Reload starts a fresh page: no signal is replayed.
        page.reload()
        assert signals(page) == [], signals(page)

        # 5. Consent denied: no lead signal.
        page.goto(url)
        page.evaluate('window.__config.consent.analytics=false')
        page.fill('#name', SECRETS[0]); page.fill('#phone', SECRETS[1])
        page.click('#submit')
        rows = signals(page)
        assert not leads(rows), rows

        assert not errors, errors
        browser.close()
    print(json.dumps({'browser': 'Chromium', 'invalid_no_lead': True, 'error_no_lead': True, 'success_single_signal': True,
                      'payload_without_form_data': True, 'double_click_single_signal': True, 'consent_no_lead': True,
                      'page_errors': errors}))


if __name__ == '__main__':
    main()
