# Stand-ins for Modrinth, Hangar, Spiget and CurseForge, used by t3.py
import http.server,json,hashlib,io,zipfile,urllib.parse as U,struct,threading
B='http://127.0.0.1:8098'
def z(f):
    o=io.BytesIO()
    with zipfile.ZipFile(o,'w') as a:
        for k,v in f.items(): a.writestr(k,v)
    return o.getvalue()
def jar(n,v,java=8,api='1.13',extra='',main='x.Y'): return z({'plugin.yml':f'name: {n}\nversion: {v}\nmain: {main}\napi-version: "{api}"\n{extra}','x/Y.class':b'\xca\xfe\xba\xbe'+struct.pack('>HH',0,44+java)})
F={'/f/lp-5.5.jar':jar('LuckPerms','5.5',21),'/f/lp-5.4.jar':jar('LuckPerms','5.4',11),'/f/lp-5.3.jar':jar('LuckPerms','5.3',8),
 '/f/need.jar':jar('Shops','1.0',8,extra='depend: [Vault, Ghost]\n'),'/f/vault.jar':jar('Vault','1.7',8),'/f/newapi.jar':jar('NewApi','1',8,'1.21'),
 '/f/bad.jar':jar('Bad','1'),'/f/tree.zip':z({'pack.mcmeta':'{"pack":{"pack_format":5,"description":"Trees"}}','data/a':'1'}),'/f/tree2.zip':z({'pack.mcmeta':'{"pack":{"pack_format":5,"description":"Trees two"}}','data/a':'1'}),
 '/f/spig.jar':jar('SpigThing','2.0',8),'/f/hang.jar':jar('Hangy','3.0',8,extra='depend:\n  - LuckPerms\n  - "Vault"\n')}
# for t5.py: HashMe is known by its file and made for 1.16.5 at the closest, Twin is somebody else's plugin with the same name
F.update({'/f/hm-1.jar':jar('HashMe','1',8),'/f/hm-9.jar':jar('HashMe','9',21,'1.21'),'/f/twin.jar':jar('Twin','7',8,main='other.author.Twin')})
STATE={'tree':'/f/tree.zip'}
def mv(n,path,loaders,date,type='release',deps=(),bad=False):
    b=F[path]; return dict(version_number=n,version_type=type,loaders=loaders,date_published=date,game_versions=['1.16.1'],dependencies=list(deps),
      files=[dict(url=B+path,filename=path[3:],primary=True,file_type=None,size=len(b),hashes=dict(sha512='00' if bad else hashlib.sha512(b).hexdigest(),sha1='x'))])
HM=[dict(mv('1','/f/hm-1.jar',['paper'],'2024-01-01T00:00:00Z'),game_versions=['1.16.5']),dict(mv('9','/f/hm-9.jar',['paper'],'2026-01-01T00:00:00Z'),game_versions=['26.3'])]
def P(id,vers=()):
    if id=='HM': return [v for v in HM if set(v['game_versions'])&set(vers)]
    if id=='TWIN': return [mv('7','/f/twin.jar',['paper'],'2025-01-01T00:00:00Z')]
    return {'LP':[mv('5.3','/f/lp-5.3.jar',['bukkit'],'2024-01-01T00:00:00Z'),mv('5.5','/f/lp-5.5.jar',['bukkit','paper'],'2026-01-01T00:00:00Z'),mv('5.4','/f/lp-5.4.jar',['bukkit'],'2025-01-01T00:00:00Z'),mv('5.6b','/f/lp-5.3.jar',['paper'],'2026-05-01T00:00:00Z','beta')],
     'SHOP':[mv('1.0','/f/need.jar',['spigot'],'2025-01-01T00:00:00Z',deps=[{'dependency_type':'required','project_id':'VAULT'}])],'VAULT':[mv('1.7','/f/vault.jar',['bukkit'],'2025-01-01T00:00:00Z')],
     'API':[mv('1','/f/newapi.jar',['paper'],'2025-01-01T00:00:00Z')],'BAD':[mv('1','/f/bad.jar',['paper'],'2025-01-01T00:00:00Z',bad=True)],'TREE':[mv(STATE['tree'],STATE['tree'],['datapack'],'2025-01-01T00:00:00Z')]}.get(id,[])
MH=[('LP','LuckPerms',900000),('SHOP','Shops',50),('API','NewApi',5),('BAD','Bad',5),('TREE','Tree pack',77),('OLD','Oldie',3),('TWIN','Twin',4)]
class H(http.server.BaseHTTPRequestHandler):
    def log_message(s,*a): pass
    def do_GET(s):
        u=U.urlsplit(s.path); q=dict(U.parse_qsl(u.query)); p=u.path; code=200; loc=None
        s2=p.split('/')
        if p in F: b=F[p]
        elif p=='/set': STATE['tree']=q['tree']; b=b'{}'
        elif p=='/evil': code,loc,b=302,'http://10.0.0.1/x.jar',b''
        else:
            r=None
            if p=='/modrinth/search':
                facets=json.loads(q['facets']); dp='categories:datapack' in facets[0]; ver=len(facets)==2
                r={'hits':[dict(project_id=i,slug=t.lower().replace(' ','-'),title=t,author='au',description='About '+t,downloads=n) for i,t,n in MH if q['query'].lower() in t.lower() and dp==(i=='TREE') and not(ver and i=='OLD')]}
            elif p.startswith('/modrinth/project/'): r=P(s2[3],json.loads(q.get('game_versions','[]')))
            elif p=='/hangar/projects': r={'result':[dict(name='Hangy',namespace=dict(owner='ho',slug='Hangy'),description='<b>x</b>',stats=dict(downloads=1234))] if q['query'].lower() in 'hangy luckperms' else []}
            elif p.startswith('/hangar/projects/Hangy/versions'): r={'result':[dict(name='9',createdAt='2027',channel=dict(name='Release'),downloads=dict(PAPER=dict(fileInfo=None,externalUrl='https://x.y',downloadUrl=None))),dict(name='3.0',createdAt='2026',channel=dict(name='Release'),downloads=dict(PAPER=dict(fileInfo=dict(name='hang.jar',sha256Hash=hashlib.sha256(F['/f/hang.jar']).hexdigest()),externalUrl=None,downloadUrl=B+'/f/hang.jar')))]}
            elif p.startswith('/spigot/search/'):
                base=dict(tag='t',downloads=10,file=dict(type='.jar'),testedVersions=['1.16','1.20'],premium=False,external=False)
                r=[x for x in [dict(base,id=1,name='SpigThing | best [1.8-1.21]'),dict(base,id=2,name='SpigThing Paid',premium=True),dict(base,id=3,name='SpigThing Ext',external=True),dict(base,id=4,name='SpigThing Old',testedVersions=['1.8']),dict(base,id=5,name='SpigThing Evil')] if U.unquote(s2[4]).lower() in x['name'].lower()] or None
            elif p in('/spigot/resources/1','/spigot/resources/5'): r=dict(id=1,name='SpigThing | best [1.8-1.21]',file=dict(type='.jar'),testedVersions=['1.16'],premium=False,external=False)
            elif p.endswith('/versions/latest'): r=dict(name='2.0')
            elif p=='/spigot/resources/1/download': code,loc,r=302,B+'/f/spig.jar',{}
            elif p=='/spigot/resources/5/download': code,loc,r=302,B+'/evil',{}
            elif p.startswith('/curseforge'):
                if s.headers.get('x-api-key')!='good$key': code,r=403,{}
                elif p.endswith('/games/432'): r={}
                elif p.endswith('/search'): r={'data':[dict(id=77,name='CurseThing',summary='s',authors=[dict(name='z')],downloadCount=5,allowModDistribution=True,links=dict(websiteUrl='https://www.curseforge.com/minecraft/bukkit-plugins/ct')),dict(id=78,name='CurseThing Closed',summary='s',authors=[],downloadCount=5,allowModDistribution=False,links={})] if q['searchFilter'].lower() in 'cursething' and q['classId']=='5' else []}
                elif 'files' in p: r={'data':[dict(id=1,isAvailable=True,fileName='spig.jar',displayName='CT 2',releaseType=1,fileDate='2026',downloadUrl=B+'/f/spig.jar',hashes=[dict(algo=2,value=hashlib.md5(F['/f/spig.jar']).hexdigest()),dict(algo=1,value=hashlib.sha1(F['/f/spig.jar']).hexdigest())],dependencies=[])] if q['gameVersion']=='1.16' else []}
            if r is None: code,r=404,{'error':'x'}
            b=json.dumps(r).encode()
        s.send_response(code)
        if loc: s.send_header('Location',loc)
        s.send_header('Content-Length',str(len(b))); s.end_headers(); s.wfile.write(b)
    def do_POST(s):
        q=json.loads(s.rfile.read(int(s.headers['Content-Length']))); known=hashlib.sha512(F['/f/hm-9.jar']).hexdigest()
        b=json.dumps({h:dict(project_id='HM',version_number='9') for h in q['hashes'] if h==known} if s.path=='/modrinth/version_files' else {}).encode()
        s.send_response(200); s.send_header('Content-Length',str(len(b))); s.end_headers(); s.wfile.write(b)
def serve(): threading.Thread(target=http.server.ThreadingHTTPServer(('127.0.0.1',8098),H).serve_forever,daemon=True).start()
if __name__=='__main__': serve(); threading.Event().wait()
