"""Cross-channel evidence tests, synthetic Google responses only."""
from contextlib import closing
import copy
import json
import sqlite3
import tempfile
import unittest
from datetime import datetime,timezone
from pathlib import Path
from unittest.mock import patch
from altamira.core import engine as e
from altamira.measurement import measurement_gate as mg
from altamira.ads import optimization as o
from altamira.seo import cro_intelligence as cro
from altamira.evidence.context_service import ContextService
from altamira.evidence import strategic_memory as sm

STAMP=datetime(2026,12,21,2,tzinfo=timezone.utc)
URL='https://example.com/therapy'
URL2='https://example.com/contact'

class CROTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'fixture.sqlite'
        self.c={'id':'alpha','domain':'example.com','services':['Service A','Service B'],'ga4_property':'1234',
                'gsc_site':'sc-domain:example.com','verified_measurement':True,'min_clicks':30,'target_cpa':10,'conversion_lag_days':5}
        self.accounts={'ALPHA_ADS_CUSTOMER_ID':'1111111111','BETA_ADS_CUSTOMER_ID':'2222222222'}
        self.queries=[];self.remote=[]
        self.addCleanup(patch.stopall)
        patch.object(e,'env',side_effect=lambda k:self.accounts.get(k,'')).start()
        self.c.update(mg.declare(self.c,['customers/1111111111/conversionActions/99'],True))
        patch.object(e,'client',side_effect=lambda c:self.c if c=='alpha' else {**self.c,'id':c}).start()
        patch.object(e,'report',return_value=[{'customer':{'id':'1111111111','currencyCode':'EUR','timeZone':'Europe/Madrid'}}]).start()
        self.query=patch.object(e,'query',side_effect=self.ads).start()
        self.request=patch.object(e,'request',side_effect=self.google).start()
        patch.object(e,'token',return_value='fixture').start()
        self.audit=patch.object(o,'check_landing',return_value={'status':200,'final_url':URL,'canonical':URL,'title':'Title','h1':['Heading'],'description':'Description','forms':0,'contact_links':0}).start()
        self.body={'pages':[{'service':'Service A','url':URL},{'service':'Service A','url':URL2}],
                   'ga4_domain_confirmed':True,'lead_event':'generate_lead','reviewed':True}
    def db(self):
        d=sqlite3.connect(self.path);d.row_factory=sqlite3.Row;return d
    def ads(self,c,q,limit):
        self.queries.append(q)
        if 'FROM landing_page_view' in q:
            return [
                {'campaign':{'id':'123'},'landingPageView':{'unexpandedFinalUrl':URL},'metrics':{'clicks':'40','impressions':'1000','costMicros':'21000000','conversions':0}},
                {'campaign':{'id':'124'},'landingPageView':{'unexpandedFinalUrl':URL},'metrics':{'clicks':'5','impressions':'40','costMicros':'1100000','conversions':0}},
                {'campaign':{'id':'123'},'landingPageView':{'unexpandedFinalUrl':URL+'?email=private@example.com'},'metrics':{'clicks':'999'}}]
        if 'FROM ad_group_ad' in q:
            def ad(gid,urls,ident):
                return {'campaign':{'id':'123','status':'ENABLED'},'adGroup':{'id':gid,'status':'ENABLED'},
                        'adGroupAd':{'status':'ENABLED','ad':{'id':ident,'finalUrls':urls},'policySummary':{'approvalStatus':'APPROVED'}}}
            return [ad('11',[URL],'21'),ad('12',[URL],'22'),ad('12',[URL2],'23')]
        if 'FROM ad_group_criterion' in q:
            def kw(gid,text,override=None):
                return {'campaign':{'id':'123'},'adGroup':{'id':gid},'adGroupCriterion':{'status':'ENABLED','keyword':{'text':text,'matchType':'EXACT'},'finalUrls':override or []}}
            return [kw('11','therapy'),kw('11','other destination',[URL2]),kw('12','ambiguous'),kw('11','private@example.com')]
        raise AssertionError(q)
    def google(self,url,payload,headers):
        self.remote.append((url,copy.deepcopy(payload)))
        if 'analyticsdata.googleapis.com' in url:
            # Header order deliberately reversed to verify indexing by name.
            metrics=[x['name'] for x in payload['metrics']][::-1]
            def row(path,channel,sessions,engaged,rate):
                values={'sessions':sessions,'engagedSessions':engaged,'keyEvents':12,'sessionKeyEventRate':.4,'sessionKeyEventRate:generate_lead':rate}
                return {'dimensionValues':[{'value':channel},{'value':path}], 'metricValues':[{'value':str(values[m])} for m in metrics]}
            return {'dimensionHeaders':[{'name':'sessionDefaultChannelGroup'},{'name':'landingPage'}],
                    'metricHeaders':[{'name':m} for m in metrics],'rowCount':3,'metadata':{'timeZone':'Europe/Madrid'},
                    'rows':[row('/therapy','Paid Search',40,4,0),row('/therapy','Organic Search',40,25,.15),
                            row('/private@example.com','Paid Search',400,2,0)]}
        if 'searchAnalytics/query' in url:
            return {'responseAggregationType':'byPage','rows':[{'keys':[URL],'clicks':2,'impressions':500,'position':9,'ctr':.004}]}
        raise AssertionError(url)
    def scan(self,**kwargs):
        return cro.scan(self.db,self.c,28,now=STAMP,**kwargs)
    def test_exact_join_and_distinct_metrics(self):
        cro.configure(self.db,self.c,self.body)
        data=self.scan(audit_pages=True)
        self.assertEqual(data['status'],'COMPLETE',data)
        r=data['result']
        self.assertEqual(r['period'],['2026-11-17','2026-12-14'])
        page=next(x for x in r['pages'] if x['url']==URL)
        self.assertEqual(page['ads']['metrics']['clicks'],45)
        self.assertEqual(page['ads']['metrics']['cost'],22.10)
        self.assertEqual(page['gsc']['clicks'],2)
        self.assertEqual(page['ga4']['Paid Search']['sessions'],40)
        self.assertEqual(page['ga4']['Paid Search']['all_key_events'],12)
        self.assertEqual(page['ga4']['Paid Search']['lead_event_session_rate_pct'],0)
        self.assertEqual(page['groups'][0]['keywords'],[{'text':'therapy','match':'EXACT'}])
        self.assertEqual(r['coverage']['inventory']['unresolved_groups'],1)
        self.assertIn('paid_landing_hypothesis',[x['code'] for x in page['actions']])
        self.assertIn('channel_gap',[x['code'] for x in page['actions']])
        other=next(x for x in r['pages'] if x['url']==URL2)
        self.assertIsNone(other['ads']);self.assertIsNone(other['ga4']);self.assertIsNone(other['gsc'])
        self.assertEqual(r['services'][0]['ads_observed_pages'],1)
        self.assertEqual(r['services'][0]['mapped_pages'],2)
        self.assertNotIn('private@example.com',json.dumps(data))
        self.assertNotIn('ambiguous',json.dumps(page))
        self.assertEqual(self.scan(audit_pages=True)['id'],data['id'])
        self.assertEqual(len(self.queries),3)
        self.assertEqual(len(self.remote),2)
        self.assertEqual(self.audit.call_count,2)
        self.assertEqual(sm._reference(self.db,self.c,{'kind':'cro_scan','id':data['id']},True)['id'],data['id'])
        out=ContextService(self.db,self.c).query('get_cro_scan',{'scan_id':data['id'],'limit':1,'service':'Service A'})
        self.assertEqual(out['rows']['total'],2)
        self.assertEqual(out['rows']['next_cursor'],1)
        kws=ContextService(self.db,self.c).query('get_cro_scan',{'scan_id':data['id'],'dataset':'keywords','group_id':'11'})
        self.assertEqual(kws['rows']['total'],1)
        self.assertEqual(kws['rows']['items'][0]['text'],'therapy')
        services=ContextService(self.db,self.c).query('get_cro_scan',{'scan_id':data['id'],'dataset':'services'})
        self.assertEqual(services['rows']['items'][0]['ads_clicks_observed'],45)
    def test_mapping_guard_and_isolation(self):
        with self.assertRaises(e.Problem):cro.configure(self.db,self.c,{**self.body,'reviewed':False})
        for url in ('https://evil.com/therapy','https://example.com/therapy?gclid=123','https://example.com/pacientes/secret','https://example.com/a/../b','https://example.com/%65mail'):
            with self.assertRaises(e.Problem):cro.configure(self.db,self.c,{**self.body,'pages':[{'service':'Service A','url':url}]})
        with self.assertRaises(e.Problem):cro.configure(self.db,self.c,{**self.body,'pages':[{'service':'Service A','url':URL},{'service':'Service B','url':URL}]})
        cro.configure(self.db,self.c,self.body);r=self.scan()
        with self.assertRaises(e.Problem):cro.get(self.db,{**self.c,'id':'beta'},r['id'])
        with self.assertRaises(e.Problem):cro.get(self.db,{**self.c,'ga4_property':'9999'},r['id'])
        cro.configure(self.db,self.c,{**self.body,'pages':[self.body['pages'][0]]})
        self.assertEqual(cro.history(self.db,self.c),[])
        with self.assertRaises(e.Problem):cro.get(self.db,self.c,r['id'])
    def test_unverified_measurement_and_partial_sources(self):
        self.c['verified_measurement']=False
        cro.configure(self.db,self.c,{**self.body,'ga4_domain_confirmed':False})
        r=self.scan()
        self.assertEqual(r['status'],'PARTIAL')
        self.assertIn('ga4',r['result']['errors'])
        self.assertTrue(all('analyticsdata' not in x[0] for x in self.remote))
        self.assertIn('measurement',[a['code'] for p in r['result']['pages'] for a in p['actions']])
        with self.assertRaises(e.Problem):sm._reference(self.db,self.c,{'kind':'cro_scan','id':r['id']},True)
        cro.configure(self.db,self.c,self.body)
        data=self.scan()
        self.assertEqual(data['status'],'COMPLETE')
        ga=next(x for x in self.remote if 'analyticsdata' in x[0])[1]
        self.assertNotIn('sessionKeyEventRate:generate_lead',json.dumps(ga))
        self.assertIsNone(next(p for p in data['result']['pages'] if p['url']==URL)['ga4']['Paid Search']['lead_event_session_rate_pct'])
    def test_thresholding_and_event_fallback(self):
        def response(url,payload,headers):
            if 'analyticsdata' in url and any(':' in x['name'] for x in payload['metrics']):
                raise e.Problem('event not registered')
            data=self.google(url,payload,headers)
            if 'analyticsdata' in url:data['metadata']['subjectToThresholding']=True
            return data
        cro.configure(self.db,self.c,self.body)
        self.request.side_effect=response
        data=self.scan()
        self.assertEqual(data['status'],'PARTIAL')
        self.assertTrue(data['result']['coverage']['ga4']['thresholded'])
        self.assertTrue(data['result']['coverage']['ga4']['lead_rate_unavailable'])
        self.assertNotIn('engagement',[a['code'] for p in data['result']['pages'] for a in p['actions']])
    def test_capped_inventory_not_mapped(self):
        def response(c,q,limit):
            out=self.ads(c,q,limit)
            if 'FROM ad_group_ad' in q:return [out[0]]*500
            return out
        self.query.side_effect=response
        cro.configure(self.db,self.c,self.body)
        data=self.scan()
        self.assertEqual(data['status'],'PARTIAL')
        self.assertTrue(data['result']['coverage']['inventory']['at_limit'])
        self.assertTrue(all(not p['groups'] for p in data['result']['pages']))
    def test_read_only_unconfigured(self):
        self.assertFalse(cro.summary(self.db,self.c)['configured'])
        with closing(self.db()) as d,d:self.assertEqual(d.execute('SELECT COUNT(*) FROM sqlite_master').fetchone()[0],0)
        with self.assertRaises(e.Problem):self.scan()
        self.query.assert_not_called();self.request.assert_not_called()
    def test_changed_configuration_during_capture(self):
        cro.configure(self.db,self.c,self.body)
        original=self.google
        def changed(url,payload,headers):
            res=original(url,payload,headers)
            self.c['ga4_property']='9999'
            return res
        self.request.side_effect=changed
        with self.assertRaises(e.Problem):self.scan()
        with closing(self.db()) as d,d:self.assertEqual(d.execute('SELECT COUNT(*) FROM cro_scans').fetchone()[0],0)

if __name__=='__main__':unittest.main()
