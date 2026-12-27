"""Aggregate commercial truth, no client identities or live Ads mutations."""
from datetime import datetime, date, timedelta, timezone
from unittest.mock import patch
import json
import unittest
from altamira.business import business as b
from altamira.web import app
from altamira.core import engine as e
from altamira.evidence import learning as l
from tests.evidence import test_context_integration as integration
from tests.evidence.test_learning import row as ads_row

AT=datetime(2026,12,21,12,tzinfo=timezone.utc)

def daily(day='2026-12-01',**updates):
    return {'day':day,'received':4,'qualified':3,'booked':2,'customers':1,
            'ads_received':2,'ads_qualified':2,'ads_booked':1,'ads_customers':1,
            'coverage':'complete','attribution':'complete','cohort':'closed',**updates}

class BusinessHTTP(unittest.TestCase):
    def setUp(self):
        self.fixture=integration.ContextHTTP();self.fixture.setUp();self.addCleanup(self.fixture.tearDown)
        self.req=self.fixture.req;self.c=self.fixture.clients[0]
        self.c.update(verified_measurement=False,conversion_lag_days=3)
        p=patch.object(b,'now',return_value=AT);p.start();self.addCleanup(p.stop)
        p=patch.object(l,'now',return_value=AT);p.start();self.addCleanup(p.stop)
        p=patch.object(e,'report',return_value=[{'customer':{'id':'1111111111','currencyCode':'EUR','timeZone':'Europe/Madrid'}}]);p.start();self.addCleanup(p.stop)
    def import_rows(self,rows,**kwargs):
        body={'source':'consolidated','timezone':'Europe/Madrid','rows':rows,**kwargs}
        status,p=self.req('/api/business/preview',body);self.assertEqual(status,200,p)
        status,result=self.req('/api/business/commit',{**body,'fingerprint':p['fingerprint'],'reviewed':True})
        self.assertEqual(status,200,result);return result
    def scan(self):
        with patch.object(e,'query',side_effect=[[ads_row(100,70,20)],[ads_row(70,35,10)]]) as query:
            status,r=self.req('/api/learning/scan',{'days':7})
        self.assertEqual(status,200,r);self.assertEqual(query.call_count,2);return r
    def reconcile(self,scan_id):
        status,r=self.req('/api/business/reconcile',{'scan_id':scan_id})
        self.assertEqual(status,200,r);return r

    def test_preview_versioning_duplicate_stale_and_account_isolation(self):
        body={'source':'manual','timezone':'Europe/Madrid','rows':[daily()]}
        status,p=self.req('/api/business/preview',body);self.assertEqual(status,200,p)
        self.assertEqual(self.req('/api/business?client=daniela')[1]['summary']['recorded_days'],0)
        self.assertEqual(self.req('/api/business/commit',{**body,'fingerprint':p['fingerprint'],'reviewed':False})[0],400)
        self.assertEqual(self.req('/api/business/commit',{**body,'fingerprint':p['fingerprint'],'reviewed':True},client='borja')[0],400)
        self.assertEqual(self.req('/api/business/commit',{**body,'fingerprint':p['fingerprint'],'reviewed':True},authorized=False)[0],400)
        _,result=self.req('/api/business/commit',{**body,'fingerprint':p['fingerprint'],'reviewed':True})
        self.assertEqual(result['counts']['new'],1)
        self.assertEqual(self.req('/api/business/commit',{**body,'fingerprint':p['fingerprint'],'reviewed':True})[0],400)
        repeated=self.import_rows([daily()],source='manual')
        self.assertEqual(repeated['counts']['unchanged'],1)
        changed=self.import_rows([daily(received=5)],source='manual')
        self.assertEqual(changed['counts']['revision'],1)
        rev=self.req('/api/business/versions?client=daniela&day=2026-12-01')[1]['items']
        self.assertEqual([x['version'] for x in rev],[2,1])
        self.assertEqual([x['received'] for x in rev],[5,4])
        self.assertEqual(self.req('/api/business?client=borja')[1]['summary']['recorded_days'],0)

    def test_csv_aliases_unknown_columns_and_invalid_counts(self):
        body={'source':'crm_aggregate','timezone':'Europe/Madrid','csv':'Fecha;Solicitudes;Cualificadas;Citas;Nuevos clientes;Solicitudes Ads;Cualificadas Ads;Citas Ads;Clientes Ads;Cobertura;Atribución;Cohorte\n01/12/2026;4;3;2;1;2;2;1;1;completa;completa;cerrada'}
        status,p=self.req('/api/business/preview',body);self.assertEqual(status,200,p)
        self.assertEqual(p['rows'][0]['data'],daily())
        self.assertEqual(self.req('/api/business/commit',{**body,'fingerprint':p['fingerprint'],'reviewed':True})[0],200)
        self.assertEqual(self.req('/api/business/preview',{**body,'csv':'fecha,email,solicitudes\n2026-12-01,secret@example.com,1'})[0],400)
        for invalid in [daily(received=-1),daily(qualified=5),daily(ads_received=5),daily(ads_received=3,ads_qualified=1),daily(ads_received=None),daily(coverage='partial'),daily(day='2027-01-01'),daily(**{'email':'secret@example.com'})]:
            # daily's keyword args may replace base values; all rejected atomically.
            self.assertEqual(self.req('/api/business/preview',{'source':'manual','timezone':'Europe/Madrid','rows':[invalid]})[0],400,invalid)

    def test_reconciliation_full_cohorts_and_provider_context_idempotence(self):
        # Actual window 11–17 Dec, previous 4–10 Dec. Explicit days incl. zero.
        days=[(date(2026,12,4)+timedelta(days=n)).isoformat() for n in range(14)]
        rows=[daily(x) for x in days]
        self.import_rows(rows)
        scan=self.scan()
        self.assertEqual(scan['business_comparison']['status'],'COMPLETE')
        result=self.reconcile(scan['id'])
        self.assertEqual(result['id'],scan['business_comparison']['id'])
        self.assertEqual(result['current']['total_funnel']['received'],28)
        self.assertEqual(result['current']['google_ads_funnel']['received'],14)
        self.assertEqual(result['current']['period_cost_per_recorded_ads_inquiry_eur'],5)
        self.assertEqual(result['current']['period_cost_per_customer_eur'],10)
        self.assertEqual(result['current']['ads_report']['reported_conversions'],20)
        self.assertEqual(result['previous']['period_cost_per_recorded_ads_inquiry_eur'],2.5)
        self.assertFalse(result['stale'])
        self.assertEqual(self.reconcile(scan['id'])['id'],result['id'])
        self.assertEqual(self.req('/api/business/get?client=borja&id='+result['id'])[0],400)
        with patch.object(e,'request',return_value=integration.response('Contraste de cohortes')) as model:
            status,r=self.req('/api/chat',{'message':'Revisa resultados comerciales guardados.'})
        self.assertEqual(status,200,r)
        self.assertIn(result['id'],json.dumps(model.call_args.args[1]));self.assertIn(result['id'],json.dumps(r['references']))
        # A new revision cannot silently change old evidence.
        self.import_rows([daily(days[-1],received=5)])
        old=self.req('/api/business/get?client=daniela&id='+result['id'])[1]
        self.assertTrue(old['stale']);self.assertEqual(old['current']['total_funnel']['received'],28)
        new=self.reconcile(scan['id']);self.assertNotEqual(new['id'],result['id'])
        self.assertEqual(new['current']['total_funnel']['received'],29)
        self.assertFalse(new['stale'])
        self.assertFalse(self.c['verified_measurement'])

    def test_missing_unknown_open_and_wrong_timezone_are_not_zero(self):
        self.import_rows([daily('2026-12-11')])
        scan=self.scan();r=self.reconcile(scan['id'])
        self.assertEqual(r['status'],'INCOMPLETE')
        self.assertIsNone(r['current']['total_funnel'])
        self.assertIsNone(r['current']['period_cost_per_recorded_ads_inquiry_eur'])
        # Fill entire current window, leave paid attribution unknown.
        days=[(date(2026,12,11)+timedelta(days=n)).isoformat() for n in range(7)]
        self.import_rows([daily(x,attribution='unknown',ads_received=None,ads_qualified=None,ads_booked=None,ads_customers=None) for x in days])
        result=self.reconcile(scan['id'])['current']
        self.assertEqual(result['total_funnel']['received'],28);self.assertIsNone(result['google_ads_funnel'])
        # Full paid attribution, but open cohorts cannot support downstream costs.
        self.import_rows([daily(x,cohort='open') for x in days])
        result=self.reconcile(scan['id'])['current']
        self.assertEqual(result['period_cost_per_recorded_ads_inquiry_eur'],5)
        self.assertIsNone(result['period_cost_per_qualified_eur']);self.assertIsNone(result['qualification_rate_pct'])
        self.import_rows([daily(days[-1])],timezone='UTC')
        result=self.reconcile(scan['id'])['current']
        self.assertEqual(result['timezone_mismatch_days'],[days[-1]])
        self.assertIsNone(result['total_funnel'])
    def test_cli_preview_commit_and_scope_switch(self):
        import io,sys,os
        from pathlib import Path
        from altamira.business import business_import
        csv=Path(app.DB).parent/'aggregate.csv'
        csv.write_text('day,received,qualified,booked,customers,ads_received,ads_qualified,ads_booked,ads_customers,coverage,attribution,cohort\n2026-12-01,4,3,2,1,2,2,1,1,complete,complete,closed')
        argv=['business_import.py','--client','daniela','--file',str(csv),'--timezone','Europe/Madrid','--source','crm_aggregate']
        with patch.object(sys,'argv',argv),patch.object(sys,'stdout',io.StringIO()) as out:
            self.assertEqual(business_import.main(),0)
        fp=json.loads(out.getvalue())['fingerprint']
        self.assertEqual(self.req('/api/business?client=daniela')[1]['summary']['recorded_days'],0)
        with patch.object(sys,'argv',argv+['--commit',fp,'--reviewed']),patch.object(sys,'stdout',io.StringIO()) as out:
            self.assertEqual(business_import.main(),0)
        self.assertEqual(json.loads(out.getvalue())['counts']['new'],1)
        with patch.dict(os.environ,{'DANIELA_ADS_CUSTOMER_ID':'9999999999'}):
            self.assertEqual(self.req('/api/business?client=daniela')[1]['summary']['recorded_days'],0)
        self.fixture.network.assert_not_called()

    def test_explicit_zero_days_and_no_ads_rows_not_guessed(self):
        days=[(date(2026,12,4)+timedelta(days=n)).isoformat() for n in range(14)]
        blank={k:0 for k in (*b.STAGES,*b.PAID)}
        self.import_rows([daily(x,**blank) for x in days])
        with patch.object(e,'query',side_effect=[[],[ads_row(70,35,10)]]):
            status,scan=self.req('/api/learning/scan',{'days':7})
        self.assertEqual(status,200,scan)
        result=self.reconcile(scan['id'])
        self.assertEqual(result['current']['total_funnel']['received'],0)
        self.assertEqual(result['current']['google_ads_funnel']['received'],0)
        self.assertIsNone(result['current']['ads_report']['cost_eur'])
        self.assertIsNone(result['current']['period_cost_per_recorded_ads_inquiry_eur'])
        self.assertEqual(result['status'],'INCOMPLETE')

    def test_partial_scan_cannot_be_reconciled(self):
        with patch.object(e,'query',side_effect=[e.Problem('Cuota'),[]]):
            status,r=self.req('/api/learning/scan',{'days':7})
        self.assertEqual(status,200,r)
        self.assertEqual(self.req('/api/business/reconcile',{'scan_id':r['id']})[0],400)

if __name__=='__main__':unittest.main()
