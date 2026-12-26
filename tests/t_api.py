import subprocess,json,time,urllib.request,http.cookiejar,sys,os,zipfile,io,threading,http.server,hashlib
# mock of papermc.io
JAR=b'PK'+os.urandom(500000)
class M(http.server.BaseHTTPRequestHandler):
    def log_message(s,*a):pass
    def do_GET(s):
        if s.path.endswith('/paper'): b=json.dumps({"versions":{"26.3":["26.3"],"1.21":["1.21.11","1.21.4"],"1.16":["1.16.5"]}}).encode()
        elif 'builds' in s.path: b=json.dumps([{"id":9,"channel":"BETA","downloads":{}},{"id":7,"channel":"STABLE","downloads":{"server:default":{"url":"http://127.0.0.1:8099/f.jar","size":len(JAR),"checksums":{"sha256":hashlib.sha256(JAR).hexdigest()}}}}]).encode()
        else: b=JAR
        s.send_response(200); s.send_header('Content-Length',str(len(b))); s.end_headers(); s.wfile.write(b)
threading.Thread(target=http.server.ThreadingHTTPServer(('127.0.0.1',8099),M).serve_forever,daemon=True).start()
os.system("rm -rf /tmp/cfg"); env={**os.environ,'XDG_CONFIG_HOME':'/tmp/cfg','MCPANEL_DEBUG':'1'}
P=subprocess.Popen(['/home/claude/app/panel','-no-window'],stdout=subprocess.PIPE,text=True,env=env); url=P.stdout.readline().strip(); base=url.split('/?')[0]
op=urllib.request.build_opener(urllib.request.ProxyHandler({}),urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
def req(p,d=None,raw=False):
    r=urllib.request.Request(base+p,data=(d if raw else json.dumps(d).encode()) if d is not None else None)
    try: b=op.open(r,timeout=200).read(); return b if p.startswith('/api/down') else json.loads(b or b'null')
    except urllib.error.HTTPError as e:
        t=e.read(); 
        try: return {"ERR":json.loads(t)}
        except ValueError: return {"ERR":t.decode()}
n=[0,0]
def ok(c,t,x=''): n[0 if c else 1]+=1; print('PASS' if c else 'FAIL',t,'' if c else x,flush=True)
def call(m,**k): return req('/api/call',{"method":m,"params":k})
def srv(name): return next(s for s in call('status')['servers'] if s['name']==name)
def job(m,t=60,**k):
    r=call(m,**k)
    if isinstance(r,dict) and 'ERR' in r: return r
    t0=time.time()
    while time.time()-t0<t and call('status')['jobs']: time.sleep(.4)
    return r
def up(b): return req('/api/upload',b,raw=True)['tmp']
def z(files):
    o=io.BytesIO()
    with zipfile.ZipFile(o,'w') as f:
        for k,v in files.items(): f.writestr(k,v)
    return o.getvalue()
U='/home/player/'
def sh(c): return subprocess.run(['su','player','-c','cd ~; '+c],capture_output=True,text=True).stdout.strip()
