"""Finding and installing plugins and datapacks, against stand-ins for the sites (mock_sites.py)."""
import sys; sys.path.insert(0,__file__.rsplit('/',1)[0])
import mock_sites; mock_sites.serve()
exec(open('/home/claude/app/t_api.py').read())
L={"host":"127.0.0.1","port":2222,"user":"player","password":"testpass"}
S='survival16.1'
def last(): 
    return res[-1] if res else ''
# results of tasks arrive only as events, so read them from the socket
import base64,socket
def events():
    s=socket.create_connection(('127.0.0.1',int(base.rsplit(':',1)[1]))); ck='; '.join(f'{c.name}={c.value}' for h in op.handlers if hasattr(h,'cookiejar') for c in h.cookiejar)
    s.sendall(f'GET /api/events HTTP/1.1\r\nHost: {base[7:]}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: {base64.b64encode(os.urandom(16)).decode()}\r\nSec-WebSocket-Version: 13\r\nCookie: {ck}\r\n\r\n'.encode())
    f=s.makefile('rb')
    while f.readline().strip(): pass
    while True:
        h=f.read(2); n=h[1]&127
        if n==126: n=int.from_bytes(f.read(2),'big')
        e=json.loads(f.read(n))
        if e.get('event')=='job' and e['state']!='running': res.append((e['state'],e['text']))
res=[]
def inst(kind,source,id,title='X'):
    k=len(res); r=call('addon_install',name=S,kind=kind,source=source,id=id,title=title)
    if isinstance(r,dict): return ('refused',r['ERR']['error'])
    t0=time.time()
    while len(res)==k and time.time()-t0<30: time.sleep(.05)
    time.sleep(.1); return last()
def find(q,kind='plugin'): return call('addon_search',name=S,kind=kind,query=q)
def names(): return {p['title']:p for p in call('plugins',name=S)}
def show(t,x): print('    ',t,'->',x)
try:
    op.open(url); fp=req('/api/connect',L)['ERR']['detail']; r=req('/api/connect',{**L,'trust':fp}); ok('info' in r,'connected',r)
    threading.Thread(target=events,daemon=True).start(); time.sleep(.3)
    r=find('luckperms'); ok([x['title'] for x in r['results']]==['LuckPerms','Hangy'] and r['version']=='1.16.1','search',r); ok(not r['key'] and 'CurseForge' not in r['sites'] and r['problems']==[],'no key, no CurseForge')
    r=inst('plugin','modrinth','LP'); show('LuckPerms',r); ok(names()['LuckPerms']['version']=='5.4','newest release that Java 11 can run',names())
    ok(find('luckperms')['results'][0]['installed'],'shown as installed'); r=inst('plugin','modrinth','LP'); show('again',r); ok('already installed' in r[1],'no reinstall',r)
    r=inst('plugin','modrinth','SHOP'); show('Shops',r); ok({'Shops','Vault'}<=set(names()) and 'Ghost' in r[1] and 'needs Vault' not in r[1],'dependencies',r)
    r=inst('plugin','modrinth','API'); show('NewApi',r); ok(r[0]=='error' and '1.21' in r[1] and 'NewApi' not in names(),'api-version refused',r)
    r=inst('plugin','modrinth','BAD'); show('bad hash',r); ok(r[0]=='error' and 'damaged' in r[1],'hash checked',r)
    r=find('oldie'); ok(r['results'][0]['block']=='No version for 1.16.1','other version shown',r); r=inst('plugin','modrinth','OLD'); show('Oldie',r); ok(r[0]=='error','no build',r)
    r=inst('plugin','hangar','Hangy'); show('Hangy',r); ok('Hangy' in names() and 'also needs' not in r[1],'hangar, skipping a file kept elsewhere',r)
    r=find('spigthing'); b={x['title']:x['block'] for x in r['results']}; show('blocks',b); ok(len(b)==5 and not b['SpigThing | best [1.8-1.21]'] and all(b['SpigThing '+k] for k in('Paid','Ext','Old')),'spigot limits',r)
    r=inst('plugin','spigot','1'); show('SpigThing',r); ok(names()['SpigThing']['file']=='SpigThing-2.0.jar','spigot install',names())
    r=inst('plugin','spigot','5'); show('redirect elsewhere',r); ok(r[0]=='error' and 'another website' in r[1],'foreign redirect refused',r)
    r=call('curseforge_key',key='wrong'); ok('did not accept' in str(r),'bad key refused',r); ok(not find('cursething')['key'],'bad key not kept'); ok(call('curseforge_key',key='good$key') is None,'good key')
    r=find('cursething'); ok([bool(x['block']) for x in r['results']]==[False,True],'curseforge search',r); r=inst('plugin','curseforge','77'); show('CurseThing',r); ok('already installed' in r[1],'same plugin from another site recognised',r); ok(sh('stat -c %a .mcpanel/config.json')=='600','key file private')
    r=find('tree','datapack'); ok([x['title'] for x in r['results']]==['Tree pack'],'datapack search',r); r=inst('datapack','modrinth','TREE'); show('Tree',r); ok([p['name'] for p in call('datapacks',name=S)['packs']]==['tree.zip'],'datapack installed')
    ok('already' in inst('datapack','modrinth','TREE')[1],'datapack not twice'); urllib.request.build_opener(urllib.request.ProxyHandler({})).open('http://127.0.0.1:8098/set?tree=/f/tree2.zip'); r=inst('datapack','modrinth','TREE'); show('Tree 2',r); ok([p['name'] for p in call('datapacks',name=S)['packs']]==['tree2.zip'],'old datapack replaced')
    call('plugin_delete',name=S,folder='plugins',file='lp-5.4.jar'); sh('cd survival16.1/plugins; python3 -c "import zipfile;z=zipfile.ZipFile(\'LP-old.jar\',\'w\');z.writestr(\'plugin.yml\',\'name: LuckPerms\\nversion: 5.0\\n\')"')
    r=inst('plugin','modrinth','LP'); show('update',r); ok(names()['LuckPerms']['file']=='lp-5.4.jar' and 'LP-old' not in sh('ls survival16.1/plugins') and any(t['name']=='LP-old.jar' for t in call('trash_list')),'update keeps the old file in trash',r)
    ok('ERR' in find('x') and inst('plugin','modrinth','../x')[0]=='refused' and inst('plugin','evil','x')[0]=='refused','bad input refused'); ok(sh('ls .mcpanel/tmp')=='','no temporary files left',sh('ls .mcpanel/tmp'))
finally: P.kill(); print(n)
