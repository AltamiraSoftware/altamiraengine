import os, unittest, threading, http.client, json, socket
from unittest.mock import patch
from altamira.web import app
from altamira.core import engine
class HttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server=app.ThreadingHTTPServer(('127.0.0.1',0),app.Handler)
        cls.port=cls.server.server_address[1]
        cls.oldhosts=app.HOSTS;cls.oldorigins=app.ORIGINS
        app.HOSTS={f'127.0.0.1:{cls.port}'};app.ORIGINS={'http://'+next(iter(app.HOSTS))}
        cls.thread=threading.Thread(target=cls.server.serve_forever,daemon=True);cls.thread.start()
    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown();cls.server.server_close()
        app.HOSTS=cls.oldhosts;app.ORIGINS=cls.oldorigins
    def req(self,path,body=None,authorized=True,host=None):
        c=http.client.HTTPConnection('127.0.0.1',self.port,timeout=5)
        headers={'Host':host or f'127.0.0.1:{self.port}'}
        if authorized:headers.update({'Origin':next(iter(app.ORIGINS)),'X-Local-Token':app.SESSION})
        c.request('GET' if body is None else 'POST',path,None if body is None else json.dumps(body),headers)
        r=c.getresponse();data=r.read();c.close();return r.status,data
    def test_bootstrap(self):
        status,body=self.req('/api/bootstrap')
        self.assertEqual(status,200);data=json.loads(body)
        self.assertEqual(len(data['clients']),3);self.assertNotIn('secret',data)
    def test_page(self):
        status,body=self.req('/')
        self.assertEqual(status,200);self.assertIn(b'Marketing Engine',body)
    def test_several_tabs_can_connect_at_once(self):
        # Nobody is accepting yet: every connection has to wait in the backlog.
        server=app.Server(('127.0.0.1',0),app.Handler);self.addCleanup(server.server_close)
        for _ in range(30):
            s=socket.create_connection(server.server_address,timeout=3);self.addCleanup(s.close)
    def test_block_remote_host(self):
        self.assertEqual(self.req('/api/bootstrap',host='evil.example')[0],400)
    def test_block_cross_site_post(self):
        self.assertEqual(self.req('/api/report',{'client':'borja'},authorized=False)[0],400)
    def test_unknown_client(self):
        self.assertEqual(self.req('/api/plans?client=nope')[0],400)
    def test_report_mock(self):
        with patch.object(engine,'report',return_value=[{'campaign':{'name':'Test'}}]):
            status,body=self.req('/api/report',{'client':'borja','kind':'campaigns','days':30})
            self.assertEqual(status,200);self.assertEqual(json.loads(body)['rows'][0]['campaign']['name'],'Test')
if __name__=='__main__':unittest.main()
