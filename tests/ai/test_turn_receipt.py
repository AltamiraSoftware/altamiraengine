import json
from unittest.mock import patch
from altamira.web import app
from altamira.core import engine as e
from tests.support.campaign_case import Case, SAVE


class Receipt(Case):
    def test_export_excludes_contact_and_provider_data(self):
        data=self.design()
        from altamira.ai import turn_store, turn_receipt
        for name in ('provider_usage','read_detail','turn_error'):
            turn_store.event(app.db,self.f.c,data['turn_id'],name,'error',{'error':'ana@example.com','secret':'PRIVATE','reasoning':'PRIVATE','rows':0})
        shared=turn_receipt.export(turn_store.get(app.db,self.f.c,data['turn_id']))
        self.assertEqual(shared['tools'][-1]['result']['rows'],0)
        for forbidden in ('PRIVATE','example.com','reasoning','provider_usage','customer','1111111111'):
            self.assertNotIn(forbidden,json.dumps(shared))

    def test_denial_wins_over_draft_language(self):
        data = self.design(SAVE + ', pero solo vista previa, sin guardar')
        self.assertFalse(self.f.drafts(), 'Se guardó a pesar de la negación')
        self.assertIn('Vista previa', data['receipt']['summary'])

    def test_preview_keeps_previous_revision_and_latest_link(self):
        from tests.support import launch_fixture as f
        from altamira.ai import turn_receipt
        first=self.design(SAVE)['plans'][0]
        preview=self.f.chat('Cambia el presupuesto a 180 y guarda el borrador, pero solo vista previa sin guardar',f.compose(f.outline(monthly_budget=180)))
        self.assertIn('Vista previa',preview['receipt']['summary'])
        self.assertEqual(self.plan(first)['monthly_budget'],'150')
        self.assertEqual([x['id'] for x in self.pending()],[first])
        new=self.f.chat('Guárdala')['plans'][0]
        history=turn_receipt.history(app.db,self.f.c)
        saved=next(x for x in history if x['role']=='assistant')
        self.assertIn('r1',saved['receipt']['summary'])
        self.assertEqual([(x['id'],x['revision']) for x in saved['references'] if x.get('relation')=='latest'],[(new,2)])

    def test_validation_snapshot(self):
        saved = self.design(SAVE)
        with patch.object(e, 'ads', return_value={}):
            check = self.f.chat('Valida el borrador')
        receipt = check['receipt']
        self.assertIn(saved['plans'][0], receipt['summary'])
        self.assertIn('validateOnly', receipt['summary'])
        self.assertIn('DRAFT', saved['receipt']['summary'])
        self.assertNotIn('model_info', json.dumps(receipt))
