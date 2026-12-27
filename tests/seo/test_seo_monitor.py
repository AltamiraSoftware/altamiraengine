"""Synthetic Search Console snapshots, no external traffic or AI."""
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import json
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from altamira.core import engine as e
from altamira.seo import seo_monitor as m
from altamira.evidence.context_service import ContextService
from altamira.evidence import strategic_memory as sm

STAMP=datetime(2026,12,21,2,tzinfo=timezone.utc)

def row(keys,clicks=10,impressions=200,position=10):
    return {'keys':keys,'clicks':clicks,'impressions':impressions,'ctr':clicks/impressions,'position':position}

class MonitorTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'test.sqlite'
        self.c={'id':'alpha','domain':'example.com','gsc_site':'sc-domain:example.com'}
        self.other={**self.c,'id':'beta'}
        self.calls=[]
        self.addCleanup(patch.stopall)
        patch.object(e,'client',side_effect=lambda cid:self.c if cid=='alpha' else self.other).start()
        self.token=patch.object(e,'token',return_value='fake').start()
        self.request=patch.object(e,'request',side_effect=self.response).start()
        patch.object(e,'env',return_value='').start()
    def db(self):
        d=sqlite3.connect(self.path);d.row_factory=sqlite3.Row;return d
    def response(self,url,payload,headers):
        self.calls.append(payload)
        self.assertIn('sc-domain%3Aexample.com',url)
        self.assertEqual(payload['dataState'],'final')
        self.assertEqual(payload['type'],'web')
        cur=payload['endDate']=='2026-12-16'
        dim=payload['dimensions']
        if not dim:rows=[row([],100 if cur else 140,1000,9)]
        elif dim==['page']:
            rows=[row(['https://example.com/a'],2 if cur else 30,200,12 if cur else 8)]
            rows+=[row(['https://example.com/b' if cur else 'https://example.com/old'],3)]
            rows+=[row(['https://other.example/unsafe'])]
        else:
            rows=[row(['THERAPY (A)+','https://example.com/a'],2,100),
                  row(['therapy (a)+','https://example.com/b'],2,40),
                  row(['unapproved private@example.com','https://example.com/a'])]
        return {'rows':rows,'responseAggregationType':payload['aggregationType']}
    def scan(self):
        return m.scan(self.db,self.c,28,now=STAMP)
    def test_comparison_and_final_pt_windows(self):
        r=self.scan();v=r['result']
        self.assertEqual(v['period'],['2026-11-19','2026-12-16'])
        self.assertEqual(v['previous_period'],['2026-10-22','2026-11-18'])
        self.assertEqual(v['site']['current']['clicks'],100)
        self.assertEqual(v['site']['previous']['clicks'],140)
        self.assertEqual(r['status'],'COMPLETE')
        self.assertEqual(len(self.calls),4)
        self.assertEqual(v['coverage']['pages.current']['omitted'],1)
        old=next(x for x in v['pages'] if x['url'].endswith('/old'))
        self.assertIsNone(old['current'])
        self.assertEqual(old['observations'],[])
        self.assertEqual(len(v['opportunities'][0]['observations']),3)
        self.assertEqual(self.scan()['id'],r['id'])
        self.assertEqual(len(self.calls),4)
        self.assertEqual(self.token.call_count,1)
    def test_terms_privacy_and_revocation(self):
        with self.assertRaises(e.Problem):m.configure(self.db,self.c,['therapy'],False)
        with self.assertRaises(e.Problem):m.configure(self.db,self.c,['private@example.com'],True)
        m.configure(self.db,self.c,['therapy (a)+','THERAPY (A)+'],True)
        r=self.scan()
        self.assertEqual(len(self.calls),6)
        self.assertEqual(len(r['result']['keywords']),2)
        self.assertEqual(len(r['result']['overlap']),1)
        filters=self.calls[-1]['dimensionFilterGroups'][0]['filters'][0]
        self.assertEqual(filters['expression'],r'(?i)^(?:therapy \(a\)\+)$')
        self.assertNotIn('private@example.com',json.dumps(r))
        with closing(self.db()) as d,d:
            raw=d.execute('SELECT result FROM seo_scans').fetchone()[0]
            self.assertNotIn('private@example.com',raw)
        svc=ContextService(self.db,self.c)
        out=svc.query('get_seo_scan',{'scan_id':r['id'],'dataset':'keywords','limit':1})
        self.assertEqual(len(out['rows']['items']),1)
        self.assertEqual(out['rows']['next_cursor'],1)
        m.configure(self.db,self.c,[],True)
        self.assertEqual(m.get(self.db,self.c,r['id'])['result']['keywords'],[])
        self.assertEqual(m.history(self.db,self.c)[0]['overlap_count'],0)
        self.assertNotEqual(self.scan()['id'],r['id'])
    def test_scope_and_no_ads_dependency(self):
        r=self.scan()
        with self.assertRaises(e.Problem):m.get(self.db,self.other,r['id'])
        self.assertEqual(m.history(self.db,self.other),[])
        self.c['gsc_site']='https://example.com/'
        self.assertEqual(m.history(self.db,self.c),[])
        with self.assertRaises(e.Problem):m.get(self.db,self.c,r['id'])
        self.c['gsc_site']='sc-domain:other.example'
        self.assertFalse(m.summary(self.db,self.c)['configured'])
        with self.assertRaises(e.Problem):self.scan()
    def test_partial_retry_and_memory_evidence(self):
        def fail(url,payload,headers):
            if payload['dimensions']==['page'] and payload['endDate']=='2026-12-16':
                raise e.Problem('private@example.com')
            return self.response(url,payload,headers)
        self.request.side_effect=fail
        r=self.scan()
        self.assertEqual(r['status'],'PARTIAL')
        self.assertEqual(r['result']['pages'],[])
        self.assertNotIn('private@example.com',json.dumps(r))
        with self.assertRaises(e.Problem):sm._reference(self.db,self.c,{'kind':'seo_scan','id':r['id']},True)
        self.request.side_effect=self.response
        updated=self.scan()
        self.assertEqual(updated['id'],r['id'])
        self.assertEqual(updated['status'],'COMPLETE')
        self.assertEqual(sm._reference(self.db,self.c,{'kind':'seo_scan','id':r['id']},True)['id'],r['id'])
    def test_empty_rows_and_no_schema_on_read(self):
        self.assertIsNone(m.summary(self.db,self.c)['latest'])
        with closing(self.db()) as d,d:self.assertEqual(d.execute('SELECT COUNT(*) FROM sqlite_master').fetchone()[0],0)
        self.request.side_effect=lambda *a:{}
        r=self.scan()
        self.assertEqual(r['status'],'COMPLETE')
        self.assertIsNone(r['result']['site']['current'])
        self.assertEqual(r['result']['opportunities'],[])
    def test_duplicates_and_nonfinite(self):
        def duplicate(url,payload,headers):
            if payload['dimensions']==['page']:
                return {'rows':[row(['https://example.com/a']),row(['https://example.com/a'])]}
            return {'rows':[dict(row([]),ctr=float('nan'))]}
        self.request.side_effect=duplicate
        self.assertEqual(self.scan()['status'],'PARTIAL')
    def test_capped_report_explicit_coverage(self):
        self.request.side_effect=lambda url,payload,headers:{'rows':[row(['https://example.com/'+str(i)]) for i in range(m.LIMIT)] if payload['dimensions']==['page'] else []}
        r=self.scan()
        self.assertTrue(r['result']['coverage']['pages.current']['at_limit'])
        self.assertEqual(len(r['result']['pages']),m.LIMIT)
    def test_changed_property_during_scan(self):
        def change(*args):
            result=self.response(*args)
            self.c['gsc_site']='https://example.com/'
            return result
        self.request.side_effect=change
        with self.assertRaises(e.Problem):self.scan()
        with closing(self.db()) as d,d:self.assertEqual(d.execute('SELECT COUNT(*) FROM seo_scans').fetchone()[0],0)

if __name__=='__main__':unittest.main()
