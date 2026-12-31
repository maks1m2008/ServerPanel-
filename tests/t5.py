"""Base plugins and copying plugins between servers of different versions, against mock_sites.py."""
import sys; sys.path.insert(0,__file__.rsplit('/',1)[0])
import mock_sites; mock_sites.serve()
exec(open('/home/claude/app/t_api.py').read())
L={"host":"127.0.0.1","port":2222,"user":"player","password":"testpass"}
A,O='minecraft','survival16.1'                                  # 26.3 and 1.16.1
def put(server,file,data): p=f'{U}{server}/plugins/{file}'; os.makedirs(os.path.dirname(p),exist_ok=True); open(p,'wb').write(data); subprocess.run(['chown','-R','player:player',f'{U}{server}/plugins'])
def names(s): return {p['title']:p['version'] for p in call('plugins',name=s)}
def plan(s,src): return {p['title']:p for p in call('transfer_plan',name=s,source=src)['plugins']}
def files(l,*t): return [p['file'] for p in l if not t or p['title'] in t]
try:
    op.open(url); fp=req('/api/connect',L)['ERR']['detail']; r=req('/api/connect',{**L,'trust':fp}); ok('info' in r,'connected',r)
    put(A,'hm.jar',mock_sites.F['/f/hm-9.jar']); put(A,'NewOnly.jar',mock_sites.jar('NewOnly','3',8,'1.21')); put(A,'Twin.jar',mock_sites.jar('Twin','2',8,extra='depend: [Ghost]\n'))
    put(A,'LuckPerms/config.yml',b'server: a'); put(A,'DeathChests/data.yml',b'a'); put(O,'DeathChests/data.yml',b'kept')
    l=call('plugins',name=A); p=plan(O,A)
    ok(p['LuckPerms']['how']=='site' and p['LuckPerms']['to']=='5.5','found by name',p['LuckPerms'])
    ok(p['HashMe']['how']=='near' and p['HashMe']['made']=='1.16.5' and p['HashMe']['to']=='1','known by its file, closest version',p['HashMe'])
    ok(p['DeathChests']['how']=='same','not on any site',p['DeathChests']); ok(p['NewOnly']['how']=='none' and '1.21' in p['NewOnly']['why'],'too new',p['NewOnly'])
    ok(p['LuckPerms']['settings'] and not p['HashMe']['settings'] and p['LuckPerms']['installed'] is None,'settings seen',p)
    ok(names(O).keys()=={'WorldReset','PlayerStats'},'a plan changes nothing',names(O))
    r=job('transfer',name=O,source=A,files=files(l),settings=True); got=names(O); print('    ',got)
    ok(got.get('LuckPerms')=='5.4','newest one that Java 11 runs',got); ok(got.get('HashMe')=='1','closest version installed',got)
    ok(got.get('Twin')=='2','another plugin with the same name is not used',got); ok('NewOnly' not in got and got.get('DeathChests')=='0.1.0','same file where possible',got)
    ok(sh(f'cat {O}/plugins/LuckPerms/config.yml')=='server: a' and sh(f'cat {O}/plugins/DeathChests/data.yml')=='kept','settings copied, existing ones kept')
    p=plan(O,A); ok(p['LuckPerms']['installed']=='5.4','shown as installed',p['LuckPerms'])
    ok(all(x['how']=='copy' for x in plan('arena26.3',A).values()),'same version, same files'); job('transfer',name='arena26.3',source=A,files=files(l)); ok(names('arena26.3')==names(A),'copied',names('arena26.3')); ok(sh('ls arena26.3/plugins/LuckPerms')=='','settings only when asked')
    # base
    ok(call('base_list')==[],'base is empty'); r=call('base_add',name=A,files=files(l)); b=call('base_list'); ok(len(b)==len(l) and {x['title']:x['site'] for x in b}['HashMe']=='Modrinth','base filled',(r,b))
    call('base_add',name=O,files=files(call('plugins',name=O),'LuckPerms')); b=call('base_list'); ok([x['version'] for x in b if x['title']=='LuckPerms']==['5.4'],'one copy of each',b)
    ok(call('base_remove',file=files(b,'NewOnly')[0]) is None and len(call('base_list'))==len(l)-1,'removed'); ok('ERR' in call('base_remove',file='../config.json'),'bad name refused')
    ok('ERR' in call('base_upload',path=up(b'junk'),filename='a.jar') and call('base_upload',path=up(mock_sites.F['/f/vault.jar']),filename='vault.jar') is None,'upload'); ok('Vault' in str(call('base_list')),'uploaded')
    s=[x['name'] for x in call('status')['servers']]; ok('.base' not in s,'base is not a server',s)
    p=plan('hunt','.base'); ok(p['HashMe']['how']=='same','nothing for 1.21',p['HashMe']); job('transfer',name='hunt',source='.base',files=files(call('base_list'))); ok({'LuckPerms','HashMe','Vault','DeathChests'}<=set(names('hunt')),'base applied',names('hunt'))
    job('create',name='fresh',version='1.16.5',eula=True,base=True); ok({'LuckPerms','Vault','Twin'}<=set(names('fresh')),'new server gets the base',names('fresh')); job('create',name='bare',version='1.16.5',eula=True); ok(names('bare')=={},'or not')
    # refusals
    ok('ERR' in call('transfer_plan',name=A,source=A) and 'ERR' in call('transfer',name=A,source='../x',files=['a']) and 'ERR' in call('transfer',name=O,source=A,files=['nope']),'bad input refused')
    job('start',name=A); ok('Stop' in str(call('transfer',name='hunt',source=A,files=files(l),settings=True)),'no settings from a running server'); job('stop',name=A,off=True)
    ok(sh('ls .mcpanel/tmp')=='','no temporary files left',sh('ls .mcpanel/tmp'))
finally: P.kill(); print(n)
