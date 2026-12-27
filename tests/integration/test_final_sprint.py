"""No external calls. Synthetic native responses, aggregate sources and restore."""
from contextlib import closing
import base64,json,os,tempfile,sqlite3,unittest,io,zipfile
from datetime import datetime,timezone
from pathlib import Path
from unittest.mock import patch
from altamira.web import app
from altamira.business import business_sources as sources
from altamira.ads import experiments as exp
from altamira.evidence import knowledge, learning
from altamira.ops import backup
from altamira.core import engine as e
from tests.evidence import test_context_integration as integration
from altamira.measurement import measurement_gate as mg
from tests.business.test_business import daily

AT=datetime(2026,12,21,12,tzinfo=timezone.utc)
def protocol(**kw):
    return {'title':'Test RSA','hypothesis':'Mejor CPA','variable':'Titular','control_campaign':'100','metric':'CPA','goal':10,'min_clicks':30,'min_conversions':5,'split':50,'lag_days':3,'spend_alert':50,'start':'2026-12-22','end':'2027-01-04','reviewed':True,**kw}
def native_rows():
    resource='customers/1111111111/experiments/97'
    return [[{'experiment':{'experimentId':'97','type':'SEARCH_CUSTOM','status':'ENABLED','startDate':'2026-12-22','endDate':'2027-01-04'}}],
            [{'experimentArm':{'experiment':resource,'control':True,'campaigns':['customers/1111111111/campaigns/100'],'trafficSplit':50}},
             {'experimentArm':{'experiment':resource,'campaigns':['customers/1111111111/campaigns/200'],'trafficSplit':50}}]]
def metrics():
    return {'clicks':'300','controlClicks':'300','conversions':40,'controlConversions':20,'costMicros':'30000000','controlCostMicros':'30000000','costPerConversionChangePointEstimate':-.5,'costPerConversionPValue':.01,'costPerConversionMarginOfError':.1}

class FinalSprintHTTP(unittest.TestCase):
    def setUp(self):
        self.fixture=integration.ContextHTTP();self.fixture.setUp();self.addCleanup(self.fixture.tearDown)
        self.req=self.fixture.req;self.c=self.fixture.clients[0]
        self.c.update(conversion_lag_days=3)
        self.c.update(mg.declare(self.c,['customers/1111111111/conversionActions/99'],True))
        p=patch.object(learning,'now',return_value=AT);self.clock=p.start();self.addCleanup(p.stop)
        p=patch.object(e,'report',return_value=[{'customer':{'id':'1111111111','currencyCode':'EUR','timeZone':'Europe/Madrid'}}]);p.start();self.addCleanup(p.stop)
    def test_chat_proposes_without_protection_until_human_registers(self):
        plan=protocol();plan.pop('reviewed')
        with patch.object(e,'request',side_effect=[integration.response('',[integration.tool('prepare_experiment',{'protocol':plan})]),integration.response('Protocolo propuesto.')]):
            status,r=self.req('/api/chat',{'message':'Prepara un protocolo de experimento para comparar un titular.'})
        self.assertEqual(status,200,r)
        items=self.req('/api/experiments?client=daniela')[1]['items']
        self.assertEqual(len(items),1);r=items[0];self.assertEqual(r['status'],'PROPOSED')
        self.assertIsNone(exp.blocked(app.db,self.c,'100'))
        self.assertEqual(self.req('/api/experiments/register',{'id':r['id'],'confirm':'wrong'})[0],400)
        self.assertEqual(self.req('/api/experiments/register',{'id':r['id'],'confirm':r['id']})[0],200)
        self.assertEqual(exp.blocked(app.db,self.c,'100'),r['id'])
    def test_native_experiment_lifecycle_and_isolation(self):
        status,r=self.req('/api/experiments/prepare',protocol());self.assertEqual(status,200,r)
        ident=r['id'];self.assertEqual(exp.blocked(app.db,self.c,'100'),ident)
        self.assertEqual(self.req('/api/experiments/prepare',protocol())[0],400)
        self.assertEqual(self.req('/api/experiments/get?client=borja&id='+ident)[0],400)
        self.assertEqual(self.req('/api/experiments/bind',{'id':ident,'native_id':'97','confirm':'wrong'})[0],400)
        with patch.object(e,'query',side_effect=native_rows()):
            status,r=self.req('/api/experiments/bind',{'id':ident,'native_id':'97','confirm':ident+':97'})
        self.assertEqual(status,200,r);self.assertEqual(exp.blocked(app.db,self.c,'200'),ident)
        # Exact measurement profile remains unchanged; final window matured.
        self.clock.return_value=datetime(2027,1,9,12,tzinfo=timezone.utc)
        with patch.object(e,'query',side_effect=native_rows()+[[{'experiment':{'experimentId':'97'},'metrics':metrics()}]]):
            status,r=self.req('/api/experiments/capture',{'id':ident})
        self.assertEqual(status,200,r);self.assertEqual(r['captures'][0]['status'],'REVIEW_CANDIDATE');self.assertTrue(r['captures'][0]['spend_alert'])
        self.assertEqual(self.req('/api/experiments/archive',{'id':ident,'confirm':ident})[0],200)
        self.assertIsNone(exp.blocked(app.db,self.c,'200'))
    def test_no_conclusion_missing_data_or_measurement(self):
        p=protocol()
        for m,mature,valid in [(metrics(),False,True),(metrics(),True,False),({},True,True),({**metrics(),'controlConversions':0},True,True),({**metrics(),'costPerConversionPValue':.2},True,True),({**metrics(),'costPerConversionMarginOfError':.6},True,True)]:
            self.assertNotEqual(exp.evaluate(p,m,mature,valid)['status'],'REVIEW_CANDIDATE')
    def test_source_preview_missing_and_changed(self):
        envelope={'format':sources.FORMAT,'client':'daniela','customer':'1111111111','timezone':'Europe/Madrid','source':'crm_aggregate','period':['2026-12-01','2026-12-02'],'rows':[daily()]}
        payload={'start':'2026-12-01','end':'2026-12-02','timezone':'Europe/Madrid'}
        with patch.object(sources,'supabase',return_value=envelope):
            status,r=self.req('/api/business/source/preview',payload);self.assertEqual(status,200,r);self.assertEqual(r['missing_days'],['2026-12-02'])
        with patch.object(sources,'supabase',return_value={**envelope,'rows':[daily(received=8)]}):
            self.assertEqual(self.req('/api/business/source/commit',{**payload,'fingerprint':r['fingerprint'],'reviewed':True})[0],400)
        with patch.object(sources,'supabase',return_value=envelope):
            self.assertEqual(self.req('/api/business/source/commit',{**payload,'fingerprint':r['fingerprint'],'reviewed':True})[0],200)
        with self.assertRaises(e.Problem):sources.normalize(self.c,{**envelope,'customer':'2222222222'})
        with self.assertRaises(e.Problem):sources.normalize(self.c,{**envelope,'rows':[daily(email='bad@example.com')]})
    def test_docx_extraction_is_local_and_reviewed(self):
        buf=io.BytesIO()
        with zipfile.ZipFile(buf,'w') as archive:
            archive.writestr('word/document.xml','<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>Texto de estrategia</w:t></w:r></w:p></w:body></w:document>')
        body={'kind':'docx','data':base64.b64encode(buf.getvalue()).decode(),'reviewed':True}
        self.assertEqual(self.req('/api/documents/extract',{**body,'reviewed':False})[0],400)
        status,r=self.req('/api/documents/extract',body);self.assertEqual(status,200,r);self.assertEqual(r['text'],'Texto de estrategia')
        self.assertEqual(self.req('/api/documents?client=daniela')[1]['items'],[])
    def test_no_service_role(self):
        token='x.'+base64.urlsafe_b64encode(b'{"role":"service_role"}').decode().rstrip('=')+'.x'
        with patch.object(sources,'config',return_value=('a'*20,token,token)),patch.object(sources,'_get') as getter:
            with self.assertRaises(e.Problem):sources.supabase(self.c,'2026-12-01','2026-12-02','Europe/Madrid')
            getter.assert_not_called()
    def test_knowledge_version_approval(self):
        ident='ads-experiments';raw=b'<html>'+b'official documentation '*80+b'</html>'
        with patch.object(knowledge.browser_audit,'public_fetch',return_value=(200,{'content-type':'text/html'},raw)):
            status,r=self.req('/api/knowledge/check',{'id':ident})
        self.assertEqual(status,200,r);self.assertEqual(r['status'],'NEEDS_REVIEW')
        body={'id':ident,'digest':r['check']['digest'],'summary':'Resumen revisado','reviewed':True}
        self.assertEqual(self.req('/api/knowledge/approve',{**body,'digest':'0'*64})[0],400)
        status,r=self.req('/api/knowledge/approve',body);self.assertEqual(status,200,r);self.assertEqual(r['status'],'CURRENT')
        self.assertEqual(r['approved']['version'],1)
        with patch.object(knowledge.browser_audit,'public_fetch',return_value=(200,{'content-type':'text/html'},raw+b' changed')):
            r=self.req('/api/knowledge/check',{'id':ident})[1]
        self.assertEqual(r['status'],'NEEDS_REVIEW');self.assertEqual(r['approved']['summary'],'Resumen revisado')
        self.assertNotIn('official documentation',json.dumps(r))

class BackupTest(unittest.TestCase):
    def test_restore_new_file_only(self):
        try:backup.crypto()
        except RuntimeError:self.skipTest('cryptography no disponible')
        with tempfile.TemporaryDirectory() as tmp:
            src=Path(tmp)/'source.db';enc=Path(tmp)/'snapshot.enc';dest=Path(tmp)/'restore.db'
            with closing(sqlite3.connect(src)) as d,d:d.execute('CREATE TABLE state(val)');d.execute('INSERT INTO state VALUES(42)')
            password='test phrase for backup'
            backup.create(src,enc,password);self.assertTrue(backup.verify(enc,password))
            backup.restore(enc,dest,password)
            with closing(sqlite3.connect(dest)) as d,d:self.assertEqual(d.execute('SELECT val FROM state').fetchone()[0],42)
            if os.name!='nt':self.assertEqual(dest.stat().st_mode & 0o777,0o600)  # Windows no tiene modos POSIX
            with self.assertRaises(FileExistsError):backup.restore(enc,dest,password)
            with self.assertRaises(Exception):backup.restore(enc,Path(tmp)/'wrong.db','wrong phrase for backup')
            enc.write_bytes(enc.read_bytes()[:-1]+bytes([enc.read_bytes()[-1]^1]))
            with self.assertRaises(Exception):backup.restore(enc,Path(tmp)/'corrupt.db',password)
            self.assertFalse((Path(tmp)/'corrupt.db').exists())

if __name__=='__main__':unittest.main()
