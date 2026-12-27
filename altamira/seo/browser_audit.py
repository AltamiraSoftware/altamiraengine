"""Optional Chromium rendering of public, explicitly authorized client landings.
Network is intercepted and fetched via pinned public IPs, not the user's browser profile.
"""
import http.client,socket,ssl,ipaddress,urllib.parse,time
from altamira.core import engine as e
from altamira.ads import optimization as o

class PinnedHTTPS(http.client.HTTPSConnection):
    def __init__(self,host,ip):
        super().__init__(host,443,timeout=8,context=ssl.create_default_context());self.ip=ip
    def connect(self):
        raw=socket.create_connection((self.ip,443),self.timeout)
        self.sock=self._context.wrap_socket(raw,server_hostname=self.host)

def public_fetch(url,allowed):
    u=urllib.parse.urlsplit(url)
    if u.scheme!='https' or u.hostname not in allowed or u.port not in (None,443) or u.username or u.password:raise e.Problem('URL no autorizada.')
    ips={x[4][0] for x in socket.getaddrinfo(u.hostname,443,type=socket.SOCK_STREAM)}
    if not ips or any(not ipaddress.ip_address(x).is_global for x in ips):raise e.Problem('DNS no público.')
    ip=sorted(ips,key=lambda x:(':' in x,x))[0]
    conn=PinnedHTTPS(u.hostname,ip)
    try:
        conn.request('GET',(u.path or '/')+('?' + u.query if u.query else ''),headers={'User-Agent':'AltamiraBrowserAudit/1.0','Accept-Encoding':'identity'})
        res=conn.getresponse();data=res.read(2_000_001)
        if len(data)>2_000_000:raise e.Problem('Recurso demasiado grande.')
        headers={k.lower():v for k,v in res.getheaders() if k.lower() in ('content-type','content-encoding','location')}
        if 300<=res.status<400 and 'location' in headers:
            dest=urllib.parse.urlsplit(urllib.parse.urljoin(url,headers['location']))
            if dest.scheme!='https' or dest.hostname not in allowed or dest.port not in (None,443):raise e.Problem('Redirección externa bloqueada.')
        return res.status,headers,data
    finally:conn.close()

def audit(c,url):
    if e.env('ALLOW_BROWSER').lower()!='true':raise e.Problem('Navegador opcional desactivado; configura ALLOW_BROWSER=true e instala Playwright.')
    url=o.landing(c,url)
    authorized={o.landing(c,x) for x in o.profile(c)['landing_urls']}|{'https://'+c['domain']+'/'}
    if url not in authorized:raise e.Problem('Añade la URL exacta en landings autorizadas del perfil.')
    try:from playwright.sync_api import sync_playwright
    except ImportError:raise e.Problem('Instala Playwright: python3 -m pip install playwright; python3 -m playwright install chromium.')
    host=c['domain'].removeprefix('www.');allowed={host,'www.'+host};requests=0;blocked=0;started=time.monotonic()
    with sync_playwright() as pw:
        browser=pw.chromium.launch(headless=True,chromium_sandbox=True,proxy={'server':'http://127.0.0.1:9'},args=['--proxy-bypass-list=<-loopback>','--disable-background-networking'])
        try:
            ctx=browser.new_context(viewport={'width':390,'height':844},service_workers='block',accept_downloads=False)
            def route(r):
                nonlocal requests,blocked
                requests+=1
                try:
                    if requests>60 or time.monotonic()-started>35 or r.request.method!='GET':raise e.Problem('Límite o método bloqueado.')
                    status,headers,data=public_fetch(r.request.url,allowed)
                    r.fulfill(status=status,headers=headers,body=data)
                except Exception:
                    blocked+=1;r.abort()
            ctx.route('**/*',route)
            ctx.route_web_socket('**/*',lambda ws:ws.close())
            page=ctx.new_page()
            res=page.goto(url,wait_until='domcontentloaded',timeout=40000)
            page.wait_for_timeout(1200)
            o.landing(c,page.url)
            data=page.evaluate("""() => ({title:document.title, h1:[...document.querySelectorAll('h1')].map(e=>e.innerText).slice(0,8),meta:document.querySelector('meta[name=description]')?.content||'',buttons:[...document.querySelectorAll('button,a[role=button],a[href^=tel],a[href*=wa.me]')].map(e=>e.innerText).filter(Boolean).slice(0,18),forms:document.forms.length,imagesWithoutAlt:[...document.images].filter(e=>!e.alt).length,horizontalOverflow:document.documentElement.scrollWidth>innerWidth,text:document.body?.innerText.slice(0,1800)||''})""")
            return {'url':url,'final_url':page.url,'status':res.status if res else None,'viewport':'390x844','blocked_requests':blocked,'data':data,'note':'Render móvil aislado: recursos externos y envíos bloqueados; no es una medición de Core Web Vitals ni prueba de formulario.'}
        finally:browser.close()
