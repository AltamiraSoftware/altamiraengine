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


def deliveries(page):
    return page.evaluate('window.__ga4')


def accepted(page):
    return page.evaluate('window.__accepted')


def leads(rows):
    return [x for x in rows if x.get('event') in ('lead_form_success', 'generate_lead')]


def main():
    url = (Path(__file__).resolve().parents[1] / 'support/measurement_contract.html').as_uri()
    errors = []
    external_requests = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ.get('CHROMIUM_PATH'), headless=True, args=['--no-sandbox'])
        page = browser.new_page(service_workers='block')
        def block_network(route):
            external_requests.append(route.request.url.split('?')[0])
            route.abort()
        page.route('http://**/*', block_network)
        page.route('https://**/*', block_network)
        page.on('pageerror', lambda error: errors.append(str(error)))

        # 1. Invalid form: attempt only, never a lead.
        page.goto(url)
        page.click('#submit')
        rows = signals(page)
        assert not leads(rows) and not deliveries(page) and accepted(page) == 0, rows
        assert any(x['event'] == 'form_submit_attempt' and x.get('valid') is False for x in rows), rows

        # 2. Server error: attempt with error, never a lead.
        page.goto(url)
        page.evaluate('window.__config.failServer=true')
        page.fill('#name', SECRETS[0]); page.fill('#phone', SECRETS[1])
        page.click('#submit')
        expect(page.locator('#status')).to_contain_text('Error')
        rows = signals(page)
        assert not leads(rows) and not deliveries(page) and accepted(page) == 0, rows
        assert any(x['event'] == 'form_submit_attempt' and x.get('error') is True for x in rows), rows

        # 3. Success: exactly one lead signal of each kind, payload free of form data.
        page.goto(url)
        page.fill('#name', SECRETS[0]); page.fill('#phone', SECRETS[1])
        page.fill('#email', SECRETS[2]); page.fill('#symptoms', SECRETS[3])
        page.click('#submit')
        expect(page.locator('#status')).to_contain_text('Solicitud recibida')
        rows = signals(page)
        success = [x for x in rows if x['event'] == 'lead_form_success']
        generated = deliveries(page)
        assert len(success) == 1 and len(generated) == 1 and accepted(page) == 1, rows
        assert success == [{'event': 'lead_form_success'}], success
        assert generated == [{'event': 'generate_lead', 'destination': 'G-TEST123'}], generated
        blob = json.dumps(rows + generated)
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
        expect(page.locator('#status')).to_contain_text('Solicitud recibida')
        rows = signals(page)
        assert len([x for x in rows if x['event'] == 'lead_form_success']) == 1, rows
        assert len(deliveries(page)) == 1 and accepted(page) == 1
        # Reload starts a fresh page: no signal is replayed.
        page.reload()
        assert signals(page) == [] and deliveries(page) == [] and accepted(page) == 0

        # 5. Consent denied: business submission succeeds, no analytics signal.
        page.goto(url)
        page.evaluate('window.__config.consent.analytics=false')
        page.fill('#name', SECRETS[0]); page.fill('#phone', SECRETS[1])
        page.click('#submit')
        expect(page.locator('#status')).to_contain_text('Solicitud recibida')
        assert accepted(page) == 1 and signals(page) == [] and deliveries(page) == []

        # 6. Withdrawing consent while the request is in flight must not emit.
        page.goto(url)
        page.fill('#name', SECRETS[0]); page.fill('#phone', SECRETS[1])
        page.evaluate("document.getElementById('lead').requestSubmit();window.__config.consent.analytics=false")
        expect(page.locator('#status')).to_contain_text('Solicitud recibida')
        assert accepted(page) == 1 and not leads(signals(page)) and not deliveries(page)

        assert not errors, errors
        assert not external_requests, 'The fixture must never contact an external service.'
        browser.close()
    print(json.dumps({'browser': 'Chromium', 'invalid_no_lead': True, 'error_no_lead': True, 'success_single_signal': True,
                      'payload_without_form_data': True, 'double_click_single_signal': True, 'consent_no_analytics_business_accepted': True, 'consent_withdrawal': True,
                      'page_errors': errors}))


if __name__ == '__main__':
    main()
