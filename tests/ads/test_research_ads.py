"""Imported study versus live Ads account. Synthetic only."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from altamira.ai import assistant as ai
from altamira.core import engine as e
from altamira.evidence import evidence_policy as ep
from altamira.evidence import integrated_audit as integrated
from altamira.ads import optimization as o
from altamira.ads import research_ads as ra
from altamira.ai import tool_router as router
from tests.ai.test_model_protocol import response, tool

BASE='customers/1111111111'
C={'id':'daniela','name':'F','sector':'Coaching','domain':'example.com','location':'Madrid','services':['Coaching'],'monthly_cap':100,'geo_ids':[]}
STUDY=('Keyword,Intent,Volume,Keyword Difficulty,CPC (EUR),Decision\n'
       'coaching madrid,Transactional,"1,300",34,0.80,\n'
       'psicóloga coaching,"Commercial, Transactional",590,20,1.40,\n'
       'qué es el coaching,Informational,5400,60,0.30,\n'
       'coach ejecutivo,Commercial,880,40,2.10,\n'
       'coaching de vida,Transactional,720,30,1.10,\n'
       'coaching madrid precio,Transactional,210,12,1.90,\n'
       'coaching gratis,Transactional,900,12,n/a,Excluir\n')


def keyword(i,text,match='PHRASE',status='ENABLED',negative=False):
    return {'campaign':{'id':'50'},'adGroup':{'id':'51'},'adGroupCriterion':{'resourceName':f'{BASE}/adGroupCriteria/51~{i}','status':status,
            'negative':negative,'keyword':{'text':text,'matchType':match}}}


def measured(i,clicks,cost,conversions):
    return {'adGroupCriterion':{'resourceName':f'{BASE}/adGroupCriteria/51~{i}'},
            'metrics':{'impressions':str(clicks*20),'clicks':str(clicks),'costMicros':str(cost*1000000),'conversions':conversions}}


ROWS={'campaign_config':[{'campaign':{'id':'50','name':'Coaching','status':'ENABLED'}}],
      'groups':[{'adGroup':{'id':'51','name':'Grupo','status':'ENABLED'}}],
      'keyword_config':[keyword(1,'coaching madrid'),keyword(2,'psicologa coaching'),keyword(3,'que es el coaching'),
                        keyword(4,'coach ejecutivo','EXACT','PAUSED'),keyword(5,'formacion barata')],
      'keyword_performance':[measured(1,100,150,8),measured(2,60,90,0),measured(3,40,30,1),measured(5,35,20,0)],
      'negatives':[{'campaign':{'id':'50'},'campaignCriterion':{'keyword':{'text':'precio','matchType':'PHRASE'}}}],
      'term_performance':[{'searchTermView':{'searchTerm':'BUSQUEDA-PRIVADA'},'metrics':{'clicks':'9','costMicros':'9000000','conversions':2}}]}


class StudyTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory();self.addCleanup(folder.cleanup)
        self.root=Path(folder.name);(self.root/'research').mkdir()
        self.save(STUDY)
        self.rows={k:list(v) for k,v in ROWS.items()}
        for p in (patch.object(e,'ROOT',self.root),patch.dict(os.environ,{'DANIELA_ADS_CUSTOMER_ID':'1111111111'}),
                  patch.object(o,'read',side_effect=self.read),patch.object(ra.kg,'read_shared',return_value={'entries':[]}),
                  patch.object(e,'report',return_value=[{'customer':{'id':'1111111111','currencyCode':'EUR'}}])):
            p.start();self.addCleanup(p.stop)

    def read(self,c,kind,*args,**kwargs):
        if isinstance(self.rows[kind],Exception):raise self.rows[kind]
        return self.rows[kind]

    def save(self,raw):
        """Same normalized file the import screen writes."""
        import csv
        with (self.root/'research'/'daniela.csv').open('w',encoding='utf-8',newline='') as f:
            w=csv.DictWriter(f,fieldnames=e.RESEARCH_COLUMNS);w.writeheader();w.writerows(e.parse_research(C,raw))

    def names(self,result,key):return [x['keyword'] for x in result[key]]

    def test_every_list(self):
        r=ra.compare(C,30)
        self.assertTrue(r['complete'])
        self.assertEqual((r['counts']['study'],r['counts']['bought'],r['counts']['active']),(7,4,3))
        # Covered by a broader keyword goes last; excluded and informational are out.
        self.assertEqual(self.names(r,'opportunities'),['coaching de vida','coaching madrid precio'])
        self.assertEqual(r['opportunities'][1]['covered_by'],['coaching madrid'])
        self.assertEqual(self.names(r,'spend_without_conversions'),['psicóloga coaching'])
        self.assertEqual(r['cpc_above_study'][0]['ratio'],1.88)
        self.assertEqual(self.names(r,'against_study'),['qué es el coaching'])
        self.assertEqual(self.names(r,'blocked_by_negatives'),['coaching madrid precio'])
        self.assertEqual(self.names(r,'paused'),['coach ejecutivo'])
        self.assertEqual(self.names(r,'not_in_study'),['formacion barata'])
        self.assertEqual([x['term'] for x in r['converting_terms_not_bought']],['busqueda-privada'])

    def test_explicit_seo_and_excluded_channels_are_not_paid_opportunities(self):
        self.save('Keyword,Intent,Canal recomendado\nsolo seo,Commercial,SEO\nmixta,Commercial,SEO+ADS\nsolo ads,Commercial,ADS\nno usar,Commercial,No priorizar\npendiente,Commercial,\n')
        r=ra.compare(C,30)
        self.assertEqual(set(self.names(r,'opportunities')),{'mixta','solo ads','pendiente'})
        self.assertEqual(r['opportunity_channels'],{'ADS':1,'SEO+ADS':1,'UNKNOWN':1})

    def test_missing_metric_rows_are_unknown_and_explicit_zero_survives(self):
        r=ra.compare(C,30)
        paused=r['paused'][0]
        self.assertIsNone(paused['clicks'])
        self.assertIsNone(paused['conversions'])
        self.assertEqual(paused['metric_rows_observed'],0)
        view=ra.model_view(r)
        self.assertEqual(view['spend_without_conversions'][0]['conversions'],0)
        self.assertEqual(r['coverage']['negative_entries'],1)

    def test_other_currency_is_not_compared(self):
        self.save(STUDY.replace('CPC (EUR)','CPC (USD)'))
        r=ra.compare(C,30)
        self.assertEqual(r['study_currency'],['USD']);self.assertEqual(r['cpc_above_study'],[])
        self.assertIn('CPC no comparado',r['note'])
        self.save(STUDY.replace('CPC (EUR)','CPC'))
        self.assertEqual(ra.compare(C,30)['cpc_above_study'],[])

    def test_failed_source_is_reported_not_zero(self):
        self.rows['negatives']=e.Problem('sin permiso')
        r=ra.compare(C,30)
        self.assertFalse(r['complete']);self.assertIn('negatives',r['errors'])
        self.rows['keyword_config']=e.Problem('sin permiso')
        with self.assertRaises(e.Problem):ra.compare(C,30)

    def test_missing_study(self):
        (self.root/'research'/'daniela.csv').unlink()
        self.assertFalse(ra.available(C))
        with self.assertRaisesRegex(e.Problem,'No hay estudio'):ra.compare(C,30)

    def test_numbers(self):
        for text,wanted in (('1,300',1300),('1.300',1300),('12.100',12100),('880',880),('100 – 1000',None),('n/a',None),('',None)):
            self.assertEqual(ra.number(text,integer=True),wanted,text)
        for text,wanted in (('0,85',.85),('1.20',1.2),('€2,10',2.1),('1.234,5',1234.5)):
            self.assertEqual(ra.number(text),wanted,text)

    def test_private_searches_never_reach_the_model(self):
        r=ra.compare(C,30)
        for view in (ra.model_view(r),ra.brief(r)):self.assertNotIn('busqueda-privada',json.dumps(view).casefold())
        self.assertLess(len(json.dumps(ra.model_view(r),ensure_ascii=False)),11000)

    def test_large_study_fits_the_tool_result(self):
        self.save('Keyword,Intent,Volume,CPC (EUR)\n'+'\n'.join(f'servicio de coaching profesional numero {i},Transactional,{i},1.1' for i in range(3000)))
        r=ra.compare(C,30)
        self.assertEqual(len(r['opportunities']),ra.LIMIT);self.assertEqual(r['counts']['opportunities'],3000)
        self.assertLess(len(json.dumps(ra.model_view(r),ensure_ascii=False)),11000)

    def test_chat_offers_and_runs_it(self):
        for text in ('Contrasta el estudio de Semrush con Google Ads','Compara Semrush con mis campañas'):
            self.assertIn('research',router.route(text)[0])
        self.assertEqual(ep.review_sources([{'tool':'compare_research_ads'}]),['compare_research_ads'])
        (self.root/'config').mkdir()
        (self.root/'config/playbook.md').write_text('x',encoding='utf-8')
        env={'OPENROUTER_API_KEY':'fixture','OPENROUTER_MODEL':'fixture','AI_PROVIDER':'openrouter'}
        with patch.dict(os.environ,env),patch.object(e,'request',side_effect=[response(calls=[tool('compare_research_ads',{})]),response('Hecho.')]) as model:
            r=ai.chat(C,[{'role':'user','content':'Contrasta Semrush con Google Ads'}],None,None,None)
        self.assertEqual([(t['tool'],t['status']) for t in r['trace']],[('compare_research_ads','ok')])
        self.assertIn('coaching de vida',json.dumps(model.call_args.args[1],ensure_ascii=False))

    def test_integrated_audit_includes_it(self):
        text='\n'.join(ra.report(ra.brief(ra.compare(C,30))))
        self.assertIn('Oportunidades sin comprar: 2 (coaching de vida, coaching madrid precio)',text)
        self.assertIn('Estudio de palabras clave',integrated.report({'errors':{},'study':ra.brief(ra.compare(C,30))}))


class BasicReportTests(unittest.TestCase):
    def test_basic_keyword_report_excludes_negative_criteria(self):
        with patch.object(e,'query',return_value=[]) as query:
            e.report(C,'keywords',30)
        self.assertIn('ad_group_criterion.negative = FALSE',query.call_args.args[1])


if __name__=='__main__':unittest.main()
