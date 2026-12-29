import json
import os
from unittest.mock import patch
from altamira.web import app
from altamira.core import engine as e
from altamira.ads import sem_candidates, proposal_service
from tests.support.pilot_http import PilotHTTP
from tests.support import policy_fixture as fx
from tests.ads.test_campaign_verification import SAFE
from tests.ads.test_research_ads import STUDY, ROWS
from altamira.ads import optimization, keyword_guard
from pathlib import Path


class SemCycle(PilotHTTP):
    def test_two_rejections_share_only_safe_keyword_and_match(self):
        c=self.clients[0]
        draft=app.save_plan(c,SAFE)
        with patch.object(fx,'KEYWORDS',['terapia online','consulta online']):
            receipt=app.run_chat(c,'Valida el borrador '+draft['id'])['receipt']
        self.assertEqual([(i['keyword'],i['match'],i['policy']) for i in receipt['issues']],
                         [('terapia online','PHRASE',fx.POLICY),('consulta online','EXACT',fx.POLICY)])
        for item in receipt['issues']:
            self.assertIn(item['keyword']+' ('+item['match']+')',receipt['summary'])
        for hidden in ('protected','CLAVE_INTERNA','TEXTO-CLAVE','violatingText','description','exemptPolicyViolationKeys'):
            self.assertNotIn(hidden,json.dumps(receipt))

    def test_sensitive_keyword_not_shared(self):
        from altamira.ai import turn_receipt
        from altamira.ads import policy
        for text in ('ana@example.com','tel 600 123 456','paciente Ana','https://example.com/privado','token secreto'):
            op={'adGroupCriterionOperation':{'create':{'keyword':{'text':text,'matchType':'EXACT'}}}}
            issues=policy.parse({'details':[{'errors':[fx.violation(0,text)]}]},{'mutateOperations':[op]})
            event={'tool':'validate_draft','status':'error','created':'now','evidence':{'issues':issues}}
            receipt=turn_receipt.export(dict(client='a',customer='b',created='',completed='',id='t',references=[],tools=[event]))
            self.assertNotIn('keyword',receipt['issues'][0])
            self.assertNotIn(text,json.dumps(receipt,ensure_ascii=False))
            self.assertIn('Op. 0',receipt['summary'])

    def test_ten_keywords_not_ads(self):
        c=self.clients[0]
        more=['consulta especial '+str(n) for n in range(3)]
        plan={**fx.PLAN,'name':'Caso diez','groups':[{**fx.PLAN['groups'][0],'keywords':fx.PLAN['groups'][0]['keywords']+[{'text':t,'match':'EXACT'} for t in more]}]}
        rec=app.save_plan(c,plan,separate=True)
        with patch.object(fx,'KEYWORDS',fx.KEYWORDS+more):
            result=app.run_chat(c,'Valida el borrador '+rec['id'])
        receipt=result['receipt']
        self.assertEqual(len(receipt['issues']),10)
        self.assertEqual({i['resource'] for i in receipt['issues']},{'keyword'})
        self.assertIn(fx.POLICY,receipt['summary'])
        self.assertNotIn('TEXTO-CLAVE',json.dumps(receipt))
        with self.assertRaisesRegex(e.Problem,'evidencia'):
            app.revise_proposal(c,'plans',rec['id'],SAFE)

    def test_validation_fingerprint(self):
        c=self.clients[0]
        draft=app.save_plan(c,SAFE)
        checked=app.validate_from_chat(c,'plans',draft['id'])
        checked['plan']['monthly_budget']=99
        with patch.dict(os.environ,{'ALLOW_ADS_WRITE':'true'}), self.assertRaisesRegex(e.Problem,'revisión validada'):
            app.apply_campaign(c,checked)
        self.assertTrue(all(x['validateOnly'] for x in self.google.sent))

    def test_study_to_verified_paused(self):
        c=self.clients[0]
        self.stack.enter_context(patch.object(e,'ROOT',Path(self.tmp)))
        (e.ROOT/'research').mkdir()
        (e.ROOT/'research'/'daniela.csv').write_text(STUDY,encoding='utf-8')
        with patch.object(optimization,'read',side_effect=lambda c,k,*a:ROWS[k]), patch.object(keyword_guard,'read_shared',return_value={'entries':[]}):
            capture=app.sem_snapshot.capture(app.db,c,30)['snapshot']
            sem=sem_candidates.build(c,app.db)
        group={**SAFE['groups'][0],'keywords':[{'text':'coaching de vida','match':'EXACT'}]}
        plan={**SAFE,'groups':[group]}
        plan['evidence']=sem_candidates.evidence(plan,sem)
        old=app.save_plan(c,plan)
        app.validate_from_chat(c,'plans',old['id'])
        rec=app.revise_proposal(c,'plans',old['id'],{**plan,'monthly_budget':95})
        card=proposal_service.ProposalService(app.db,c).get(rec['id'])
        action=card['facts']['actions'][0]
        self.assertIn(capture['id'],action['evidence'])
        body={'client':c['id'],'id':rec['id'],'confirm':plan['name']}
        with patch.dict(os.environ,{'ALLOW_ADS_WRITE':'true'}):
            for ident in (old['id'],rec['id']):
                self.assertNotEqual(self.req('/api/plans/apply',{**body,'id':ident})[0],200)
            self.assertTrue(all(x['validateOnly'] for x in self.google.sent))
            app.validate_from_chat(c,'plans',rec['id'])
            status,out=self.req('/api/plans/apply',body)
        self.assertEqual((status,out.get('status')),(200,'VERIFIED_PAUSED'),out)
        self.assertEqual(sum(not x['validateOnly'] for x in self.google.sent),1)
