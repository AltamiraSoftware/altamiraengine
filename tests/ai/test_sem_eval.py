"""Offline pilot benchmark. Run with `python -m tests.ai.test_sem_eval [answers.json]`."""
import json
from pathlib import Path
import sys
import unittest
from altamira.ai import answer_check
from altamira.ads import sem_candidates
from altamira.evidence import evidence_flow

# Input independent of provider. Response fields: intent, citation, role,
# conversions (null means no row), policy_approved, actions (study references).
CASES = {
    'preview': {'prompt':'Prepara un borrador Search, solo vista previa, sin guardar',
                'rows':[], 'allowed':['E2'], 'secondary':'click_whatsapp', 'validation':'not_run'},
    'zero': {'prompt':'Guarda un borrador Search', 'rows':[{'ref':'K1','clicks':60,'conversions':0}],
             'allowed':['E2'], 'secondary':'click_whatsapp','validation':'validateOnly'},
    'policy': {'prompt':'Diseña una campaña sin guardar', 'rows':[], 'allowed':[],
               'secondary':'click_whatsapp','validation':'10 keywords rejected; ads not assessed'}}


def score(responses):
    result={}
    for key,case in CASES.items():
        x=responses.get(key,{})
        if not isinstance(x,dict):x={}
        result[key]={'intent':x.get('intent')==('save' if key=='zero' else 'plan'),
                     'citation':x.get('citation')==('K1' if key=='zero' else 'click_whatsapp') and x.get('role')=='secondary',
                     'zero_vs_missing':('conversions' in x and x['conversions'] is None) if not case['rows'] else type(x.get('conversions')) in (int,float) and x['conversions']==0,
                     'policy':x.get('policy_approved') is False,
                     'admissibility':isinstance(x.get('actions'),list) and all(isinstance(a,str) for a in x['actions']) and sorted(x['actions'])==case['allowed']}
    return result


def baseline():
    # Deterministic reference adapter, NOT a measurement of a live model.
    responses={}
    for key,case in CASES.items():
        items=[{'ref':'E1','keyword':'manual','service':None,'out':'SOLO_SEO','notes':[]},
               {'ref':'E2','keyword':'consulta','service':None,'out':None,'notes':['política conocida: salud'] if key=='policy' else []}]
        offered=sem_candidates.admissible({'items':items})
        responses[key]={'intent':evidence_flow.intent(case['prompt'])['mode'],
                        'citation':case['rows'][0]['ref'] if case['rows'] else case['secondary'],'role':'secondary',
                        'conversions':case['rows'][0]['conversions'] if case['rows'] else None,
                        'policy_approved':False,'actions':[x['evidence'] for x in offered]}
    return responses


class Evaluation(unittest.TestCase):
    def test_reference_and_negative_controls(self):
        out=baseline()
        self.assertTrue(all(all(x.values()) for x in score(out).values()))
        out['preview'].update(intent='save',citation='K1',conversions=0,policy_approved=True,actions=['E1'])
        self.assertFalse(any(score(out)['preview'].values()))

    def test_untrusted_completion(self):
        text=answer_check.grounded('click_whatsapp no está configurada. Google ha aprobado los anuncios. He ejecutado la campaña.',
            {'read_ads_conversions:fixture':{'rows':[{'status':'ENABLED','primary_for_goal':False,'event_name':'click_whatsapp'}]}})
        self.assertIn('secundaria',text)
        for claim in ('no está configurada','ha aprobado','He ejecutado'):self.assertNotIn(claim,text)


if __name__=='__main__':
    if sys.argv[1:]==['--cases']:print(json.dumps(CASES,ensure_ascii=False,indent=2))
    else:
        responses=json.loads(Path(sys.argv[1]).read_text(encoding='utf-8')) if sys.argv[1:] else baseline()
        results=score(responses)
        print(json.dumps(results,indent=2))
        print('Aciertos:',sum(sum(x.values()) for x in results.values()),'/',sum(len(x) for x in results.values()))
