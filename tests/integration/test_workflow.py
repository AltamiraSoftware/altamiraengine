from contextlib import closing
import os,unittest,sqlite3,tempfile,threading,http.client,json
from unittest.mock import patch
from pathlib import Path
from altamira.web import app
from altamira.core import engine as e
from altamira.ads import optimization as o
class Workflow(unittest.TestCase):
 def setUp(self):
    self.tmp=tempfile.TemporaryDirectory()
    self.old_db=app.DB;app.DB=Path(self.tmp.name)/'test.sqlite'
    with closing(app.db()) as d,d:
      d.executescript('CREATE TABLE plans(id TEXT PRIMARY KEY,client TEXT,payload TEXT,status TEXT,created TEXT,result TEXT);CREATE TABLE work_items(id TEXT PRIMARY KEY,client TEXT,kind TEXT,payload TEXT,status TEXT,created TEXT,result TEXT);CREATE TABLE audit(id INTEGER PRIMARY KEY,client TEXT,action TEXT,detail TEXT,created TEXT);CREATE TABLE auto_grants(id TEXT PRIMARY KEY,client TEXT,customer TEXT,target TEXT,action TEXT,max_daily TEXT,expires TEXT,status TEXT,used TEXT);')
    self.server=app.ThreadingHTTPServer(('127.0.0.1',0),app.Handler);self.port=self.server.server_address[1]
    self.hosts=app.HOSTS;self.origins=app.ORIGINS;app.HOSTS={f'127.0.0.1:{self.port}'};app.ORIGINS={'http://'+next(iter(app.HOSTS))}
    threading.Thread(target=self.server.serve_forever,daemon=True).start()
    self.env=patch.dict(os.environ,{'BORJA_ADS_CUSTOMER_ID':'1234567890','ALLOW_ADS_WRITE':'true'});self.env.start()
 def tearDown(self):
    self.server.shutdown();self.server.server_close();app.DB=self.old_db;app.HOSTS=self.hosts;app.ORIGINS=self.origins;self.env.stop();self.tmp.cleanup()
 def req(self,path,body):
    c=http.client.HTTPConnection('127.0.0.1',self.port,timeout=5);h={'Origin':next(iter(app.ORIGINS)),'X-Local-Token':app.SESSION,'Content-Type':'application/json'}
    c.request('POST',path,json.dumps({'client':'borja',**body}),h);r=c.getresponse();data=json.loads(r.read());c.close();return r.status,data
 def test_flow(self):
    p={'title':'Test plan','objective':'Test','evaluation':'Test','actions':[{'type':'pause_campaign','target':'customers/1234567890/campaigns/12','reason':'Reviewed'}]}
    status,r=self.req('/api/work/create',{'plan':p});self.assertEqual(status,200);i=r['id']
    with patch.object(o,'execute') as exe:
      self.assertEqual(self.req('/api/work/apply',{'id':i,'confirm':'Test plan','fingerprint':'abc'})[0],400);exe.assert_not_called()
    with patch.object(o,'validate',return_value={'fingerprint':'abc','diff':[],'operations':[]}):
      self.assertEqual(self.req('/api/work/validate',{'id':i})[1]['status'],'VALIDATED')
    with patch.object(o,'execute',return_value={'mutateOperationResponses':[]}) as exe,patch.object(o,'verify',return_value={'all_verified':True,'checks':[]}):
      self.assertEqual(self.req('/api/work/apply',{'id':i,'confirm':'wrong'})[0],400);exe.assert_not_called()
      self.assertEqual(self.req('/api/work/apply',{'id':i,'confirm':'Test plan','fingerprint':'abc'})[1]['status'],'VERIFIED')
      self.assertEqual(self.req('/api/work/apply',{'id':i,'confirm':'Test plan','fingerprint':'abc'})[0],400);exe.assert_called_once()
 def test_validate_apply(self):
    p={'title':'Auto','objective':'Test','evaluation':'Test','actions':[{'type':'pause_campaign','target':'customers/1234567890/campaigns/12','reason':'Reviewed'}]}
    i=self.req('/api/work/create',{'plan':p})[1]['id']
    with patch.object(o,'validate',side_effect=e.Problem('Policy error')),patch.object(o,'execute') as exe:
      self.assertEqual(self.req('/api/work/validate-apply',{'id':i,'confirm':'Auto'})[0],400)
      self.assertEqual(app.get_work(e.client('borja'),i)['status'],'DRAFT')
      exe.assert_not_called()
    with patch.object(o,'validate',return_value={'fingerprint':'abc','diff':[],'operations':[]}),patch.object(o,'execute',return_value={}) as exe,patch.object(o,'verify',return_value={'all_verified':True}):
      self.assertEqual(self.req('/api/work/validate-apply',{'id':i,'confirm':'wrong'})[0],400)
      with patch.dict(os.environ,{'ALLOW_ADS_WRITE':'false'}):
        self.assertEqual(self.req('/api/work/validate-apply',{'id':i,'confirm':'Auto'})[0],400)
      exe.assert_not_called()
      self.assertEqual(self.req('/api/work/validate-apply',{'id':i,'confirm':'Auto'})[1]['status'],'VERIFIED')
      self.assertEqual(self.req('/api/work/validate-apply',{'id':i,'confirm':'Auto'})[0],400)
      exe.assert_called_once()
 def test_already_validated_shortcut_preserves_previous_diff(self):
    p={'title':'Auto','objective':'Test','evaluation':'Test','actions':[{'type':'pause_campaign','target':'customers/1234567890/campaigns/12','reason':'Reviewed'}]}
    i=self.req('/api/work/create',{'plan':p})[1]['id']
    with patch.object(o,'validate',return_value={'fingerprint':'approved-version','diff':[],'operations':[]}):
      self.assertEqual(self.req('/api/work/validate',{'id':i})[0],200)
    with patch.object(o,'validate') as val,patch.object(o,'execute',side_effect=e.Problem('Estado de Google Ads ha cambiado; vuelve a validar el plan.')) as exe:
      self.assertEqual(self.req('/api/work/validate-apply',{'id':i,'confirm':'Auto'})[0],400)
      val.assert_not_called()
      self.assertEqual(exe.call_args.args[2],'approved-version')
      self.assertEqual(app.get_work(e.client('borja'),i)['status'],'REVIEW_REQUIRED')
 def test_auto_increase_and_activation_blocked(self):
    c=e.client('borja')
    for typ,extra in [('increase_budget',{'daily_eur':2}),('enable_campaign',{})]:
      p={'title':'Restricted','objective':'Test','evaluation':'Test','actions':[{'type':typ,'target':'customers/1234567890/campaigns/12','reason':'Reviewed',**extra}]}
      i=self.req('/api/work/create',{'plan':p})[1]['id']
      with patch.object(o,'validate',return_value={'fingerprint':'abc','diff':[],'operations':[]}) as val,patch.object(o,'execute') as exe:
        self.assertEqual(self.req('/api/work/validate-apply',{'id':i,'confirm':'Restricted'})[0],400)
        r=app.execute_chat_drafts(c,{'changes':[i]})
        self.assertEqual(r[0]['status'],'VALIDATED' if typ=='increase_budget' else 'DRAFT')
        if typ=='increase_budget':val.assert_called_once()
        else:val.assert_not_called()
        exe.assert_not_called()
 def test_create_paused_after_landing_and_remote_validation(self):
    from tests.core.test_engine import PLAN,CLIENT
    c=dict(CLIENT)
    p=app.save_plan(c,PLAN)
    with patch.object(e,'client',return_value=c),patch.object(o,'check_landing',return_value={'status':404}),patch.object(e,'validate_remote') as val,patch.object(e,'apply_remote') as apply:
      self.assertEqual(self.req('/api/plans/validate-apply',{'id':p['id'],'confirm':PLAN['name']})[0],400)
      val.assert_not_called();apply.assert_not_called()
    with patch.object(e,'client',return_value=c),patch.object(o,'check_landing',return_value={'status':200}),patch.object(e,'validate_remote',return_value={}) as val,patch.object(e,'apply_remote',return_value={'mutateOperationResponses':[{'campaignResult':{'resourceName':'customers/1234567890/campaigns/12'}}]}) as apply,patch.object(e,'report',return_value=[{'campaign':{'id':'12','name':PLAN['name'],'status':'PAUSED'}}]):
      # Created, but the rest of its pieces cannot be read here: that is not a verification.
      self.assertEqual(self.req('/api/plans/validate-apply',{'id':p['id'],'confirm':PLAN['name']})[1]['status'],'CREATED_PAUSED')
      self.assertEqual(self.req('/api/plans/validate-apply',{'id':p['id'],'confirm':PLAN['name']})[0],400)
      val.assert_called_once();apply.assert_called_once()
 def test_redirect(self):
    c=e.client('borja');url='https://'+c['domain']+'/'
    with patch('altamira.seo.browser_audit.public_fetch',side_effect=[(308,{'location':'/tratamiento'},b''),(200,{},b'<title>OK</title>')]):
      r=o.check_landing(c,url);self.assertEqual(r['status'],200);self.assertEqual(r['final_url'],url+'tratamiento')
    with patch('altamira.seo.browser_audit.public_fetch',return_value=(308,{'location':'https://example.org/'},b'')):
      with self.assertRaises(e.Problem):o.check_landing(c,url)
 def test_increase_approval(self):
    p={'title':'Up','objective':'Test','evaluation':'Test','actions':[{'type':'increase_budget','target':'customers/1234567890/campaigns/12','daily_eur':2,'reason':'Reviewed'}]}
    i=self.req('/api/work/create',{'plan':p})[1]['id']
    with patch.object(o,'validate',return_value={'fingerprint':'abc','diff':[],'operations':[]}):
      self.req('/api/work/validate',{'id':i})
    with patch.object(o,'execute',return_value={}) as exe,patch.object(o,'verify',return_value={'all_verified':True}):
      self.assertEqual(self.req('/api/work/apply',{'id':i,'confirm':'Up','fingerprint':'abc'})[0],400)
      self.assertEqual(self.req('/api/work/apply',{'id':i,'confirm':'AUTORIZO AUMENTO Up','fingerprint':'old'})[0],400)
      self.assertEqual(app.auto_apply(e.client('borja'),[i]),[])
      exe.assert_not_called()
      self.assertEqual(self.req('/api/work/apply',{'id':i,'confirm':'AUTORIZO AUMENTO Up','fingerprint':'abc'})[0],200)
      self.assertTrue(exe.call_args.kwargs['budget_consent'])
 def test_autonomous_one_shot(self):
    c=e.client('borja');target='customers/1234567890/campaigns/12'
    p={'title':'Activate','objective':'Test','evaluation':'Test','actions':[{'type':'enable_campaign','target':target,'reason':'Reviewed'}]}
    i=app.save_work(c,'optimization',p)['id']
    with patch.object(o,'execute',return_value={}) as exe,patch.object(o,'verify',return_value={'all_verified':True}),patch.object(o,'inventory',return_value={}),patch.object(o,'autonomous_preflight',return_value={}),patch.object(o,'validate',return_value={'fingerprint':'abc','diff':[],'operations':[]}):
      self.assertEqual(app.auto_apply(c,[i]),[]);exe.assert_not_called()
      with closing(app.db()) as d,d:d.execute('INSERT INTO auto_grants VALUES(?,?,?,?,?,?,?,?,NULL)',('g','borja','1234567890',target,'enable_campaign','3','2099-01-01','ACTIVE'))
      self.assertEqual(app.auto_apply(c,[i])[0]['status'],'VERIFIED')
      self.assertFalse(exe.call_args.kwargs['budget_consent'])
      j=app.save_work(c,'optimization',p)['id']
      self.assertEqual(app.auto_apply(c,[j]),[]);exe.assert_called_once()
if __name__=='__main__':unittest.main()
