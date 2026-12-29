import json
from unittest.mock import patch
from altamira.web import app
from altamira.core import engine as e
from tests.support.campaign_case import Case, SAVE


class Receipt(Case):
    def test_denial_wins_over_draft_language(self):
        data = self.design(SAVE + ', pero solo vista previa, sin guardar')
        self.assertFalse(self.f.drafts(), 'Se guardó a pesar de la negación')
        self.assertIn('Vista previa', data['receipt']['summary'])

    def test_validation_snapshot(self):
        saved = self.design(SAVE)
        with patch.object(e, 'ads', return_value={}):
            check = self.f.chat('Valida el borrador')
        receipt = check['receipt']
        self.assertIn(saved['plans'][0], receipt['summary'])
        self.assertIn('validateOnly', receipt['summary'])
        self.assertIn('DRAFT', saved['receipt']['summary'])
        self.assertNotIn('model_info', json.dumps(receipt))
