"""Synthetic copy of the pilot draft f2341931…: same id, seven health violations.

The real record lives in the operator's installation. Names, texts and keys here
are invented; only the shape of Google's answer follows the v26 reference.
"""
import io
import json
import urllib.error

from tests.support.google_account import Account

DRAFT = 'f23419313bd04861a7401a297bde767f'
POLICY = 'Health in personalized advertising'
KEYWORDS = ['terapia ansiedad', 'terapia depresion', 'psicologo ansiedad', 'psicologo depresion', 'tratamiento ansiedad', 'tratamiento insomnio', 'terapia insomnio']
PLAN = {'name': 'Piloto terapia online', 'monthly_budget': 90, 'max_cpc': 1, 'landing': 'https://example.com/terapia', 'geo_ids': ['100'], 'negatives': ['gratis'],
        'groups': [{'name': 'Terapia', 'keywords': [{'text': 'terapia online', 'match': 'PHRASE'}] + [{'text': k, 'match': 'PHRASE'} for k in KEYWORDS],
                    'headlines': ['Terapia online', 'Consulta disponibilidad', 'Solicita información'],
                    'descriptions': ['Pide información sobre nuestros servicios.', 'Consulta disponibilidad y horarios.']}]}


def violation(index, text, exemptible=True):
    details = {'externalPolicyName': POLICY, 'externalPolicyDescription': 'Restricción sintética de salud.', 'key': {'policyName': 'CLAVE_INTERNA_SALUD', 'violatingText': 'TEXTO-CLAVE ' + text}}
    if exemptible:
        details['isExemptible'] = True
    return {'errorCode': {'policyViolationError': 'POLICY_ERROR'}, 'message': 'A policy was violated.',
            'location': {'fieldPathElements': [{'fieldName': 'mutate_operations', 'index': index}, {'fieldName': 'ad_group_criterion_operation'}, {'fieldName': 'create'}]},
            'details': {'policyViolationDetails': details}}


def http_error(errors):
    body = {'error': {'code': 400, 'message': 'Request contains an invalid argument.', 'status': 'INVALID_ARGUMENT', 'details': [{'errors': errors}]}}
    return urllib.error.HTTPError('https://googleads.googleapis.com/', 400, 'Bad Request', {}, io.BytesIO(json.dumps(body).encode()))


class Google:
    """Stands where the network would be: rejects each health keyword sent without its key."""

    def __init__(self, refuse=()):
        self.sent, self.refuse, self.fail_apply = [], set(refuse), False
        self.account = Account()

    def __call__(self, request, timeout=None):
        body = json.loads(request.data)
        if 'query' in body:      # a reading, never counted as something sent to change the account
            return io.BytesIO(json.dumps([{'results': self.account.query(body['query'])}]).encode())
        self.sent.append(body)
        errors = []
        for i, op in enumerate(body['mutateOperations']):
            row = op.get('adGroupCriterionOperation')
            text = row['create']['keyword']['text'] if row else None
            if text in KEYWORDS and not any(k['violatingText'] == 'TEXTO-CLAVE ' + text for k in row.get('exemptPolicyViolationKeys', [])):
                errors.append(violation(i, text, text not in self.refuse))
        if errors:
            raise http_error(errors)
        if self.fail_apply and not body['validateOnly']:
            raise TimeoutError()
        answer = {} if body['validateOnly'] else self.account.create(body['mutateOperations'])
        return io.BytesIO(json.dumps(answer).encode())

    def keys_sent(self):
        return [sum('exemptPolicyViolationKeys' in v for op in b['mutateOperations'] for v in op.values()) for b in self.sent]
