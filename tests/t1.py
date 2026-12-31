exec(open('/home/claude/app/t_api.py').read())
L={"host":"127.0.0.1","port":2222,"user":"player","password":"testpass"}
try:
    r=urllib.request.Request(base+'/api/state'); 
    try: urllib.request.build_opener(urllib.request.ProxyHandler({})).open(r); ok(0,'no token refused')
    except urllib.error.HTTPError as e: ok(e.code==403,'no token refused')
    op.open(url)
    r=req('/api/connect',L); ok(r['ERR']['code']=='key_new','new key asked',r); fp=r['ERR']['detail']
    ok(req('/api/connect',{**L,'password':'bad','trust':fp})['ERR']['code']=='auth','bad password')
    ok(req('/api/connect',{**L,'port':2229})['ERR']['code']=='network','closed port')
    r=req('/api/connect',{**L,'trust':fp}); ok(r.get('info',{}).get('files')==U+'Files','connected',r)
    r=req('/api/connect',L); ok('info' in r,'known key accepted',r)
    s=call('status'); ok(len(s['servers'])==6,'6 servers',s); ok(all(x['state']=='off' for x in s['servers']),'all off'); print(json.dumps(s['system']))
    print({x['name']:x['version'] for x in s['servers']})
    job('set_boot',name='survival16.1'); ok('idle.py $HOME/survival16.1 paper' in sh('crontab -l'),'boot saved',sh('crontab -l')); ok(srv('survival16.1')['boot'],'boot shown')
    job('start',name='survival16.1'); x=srv('survival16.1'); ok(x['state']=='running' and x['watched'],'start 1.16',x)
    for c in ['fakejoin Fr1','fakejoin Fr2',r'say Привіт ^M \101 $HOME "q" 100%']: call('command',name='survival16.1',text=c); time.sleep(.4)
    # midnight: the log rolls over while the server runs
    sh('cd survival16.1/logs; gzip -c latest.log > $(date +%F)-9.log.gz; : > latest.log'); x=srv('survival16.1'); ok(x['state']=='running' and x['players']==['Fr1','Fr2'],'players known after midnight',x); sh('zcat survival16.1/logs/$(date +%F)-9.log.gz > survival16.1/logs/latest.log')
    log=call('subscribe',name='survival16.1'); ok(r'[Server] Привіт ^M \101 $HOME "q" 100%' in log[-1] or r'[Server] Привіт ^M \101 $HOME "q" 100%' in log[-2],'console text exact',log[-3:])
    x=srv('survival16.1'); ok(x['online']==2 and x['players']==['Fr1','Fr2'],'players',x)
    r=job('start',name='minecraft'); a,b=srv('survival16.1'),srv('minecraft'); ok(a['state']=='off' and b['state']=='running' and b['watched'],'switch, missing start.sh created',(a,b))
    r=job('stop',name='minecraft'); ok(srv('minecraft')['state']=='sleeping','stop -> sleeping',srv('minecraft'))
    job('stop',name='minecraft',off=True); ok(srv('minecraft')['state']=='off','turn off',srv('minecraft')); ok(sh('pgrep -x idle.py; screen -ls | grep idle')=='','watcher gone',sh('pgrep -af idle.py'))
    # datapacks
    dp={'pack.mcmeta':json.dumps({"pack":{"pack_format":5,"description":{"text":"Ten times loot"}}}),'data/x/a.json':'{}'}
    print(call('datapack_add',name='survival16.1',path=up(z(dp)),filename='Loot x10.zip'))
    print(call('datapack_add',name='survival16.1',path=up(z({'Nested/'+k:v for k,v in dp.items()})),filename='nested.zip'))
    r=call('datapack_add',name='survival16.1',path=up(z({'pack.mcmeta':'{}','assets/x':''})),filename='rp.zip'); ok('resource pack' in r['ERR']['error'],'resource pack refused',r)
    p=call('datapacks',name='survival16.1')['packs']; ok([x['name'] for x in p]==['Loot x10.zip','nested'] and p[0]['info']=='Ten times loot' and not p[1]['broken'],'datapacks listed',p)
    call('datapack_toggle',name='survival16.1',pack_name='nested',enabled=False); ok(call('datapacks',name='survival16.1')['packs'][1]['enabled'] is False,'disabled')
    # reset
    sh('touch survival16.1/world/marker'); job('start',name='survival16.1'); job('world_reset',name='survival16.1',keep_datapacks=True,seed='123')
    ok(srv('survival16.1')['state']=='running','reset restarts'); ok(sh('ls survival16.1/world/marker')=='' ,'old world gone'); p=call('datapacks',name='survival16.1')['packs']; ok(len(p)==2 and p[1]['enabled'] is False,'datapacks kept',p)
    w=call('worlds',name='survival16.1'); ok(len(w['backups'])==1 and w['seed']=='123' and len(w['worlds'])==1,'backup made',w)
    ok('Lock' not in sh('ls -a survival16.1') and '.reset.lock' not in sh('ls -a survival16.1'),'lock removed')
    job('world_restore',name='survival16.1',path=w['backups'][0]['path']); ok(sh('ls survival16.1/world/marker')!='','restored'); ok(srv('survival16.1')['state']=='running','running after restore')
    job('world_backup',name='survival16.1',world='world'); b=call('worlds',name='survival16.1')['backups']; ok(sorted(x['kind'] for x in b)==['auto','auto','saved'],'live backup',b); ok('save-on' in sh('tail -5 survival16.1/logs/latest.log'),'saving back on')
    # map
    t=up(z({'Death Map/level.dat':'x','Death Map/region/r':'1','Death Map/DIM-1/a':'2','readme.txt':''})); r=call('map_inspect',path=t); ok(r==['Death Map/'],'map found',r)
    job('map_import',name='survival16.1',path=t,world='Death_Map',root=r[0],activate=True); ok(srv('survival16.1')['level']=='Death_Map' and srv('survival16.1')['state']=='running','map active',srv('survival16.1'))
    ok('ERR' in call('world_delete',name='survival16.1',world='Death_Map'),'active world protected'); 
    t=up(z({'m/level.dat':'x','m/../../../evil':'1'})); call('map_import',name='survival16.1',path=t,world='evil',root='m/',activate=False); time.sleep(1); ok(sh('ls evil survival16.1/evil')=='','zip escape refused',sh('ls evil survival16.1/evil'))
    job('world_activate',name='survival16.1',world='world'); ok(call('world_delete',name='survival16.1',world='Death_Map') is None,'world deleted'); ok(len(call('worlds',name='survival16.1')['worlds'])==1,'gone')
    ok('ERR' in call('map_inspect',path=up(b'Rar!junk')),'rar refused')
    # plugins
    p=call('plugins',name='minecraft'); ok(len(p)==3,'plugins',p); call('plugin_toggle',name='minecraft',folder=p[0]['folder'],file=p[0]['file'],enabled=False); q=call('plugins',name='minecraft')[0]; ok(not q['enabled'],'plugin off',q); call('plugin_toggle',name='minecraft',folder=q['folder'],file=q['file'],enabled=True); ok(call('plugins',name='minecraft')[0]['enabled'],'plugin on')
    # settings
    call('settings_set',name='minecraft',changes={'motd':'Сервер = мій \\ §a!','pvp':'false'}); s=call('settings',name='minecraft'); ok(s['motd']=='Сервер = мій \\ §a!' and s['pvp']=='false','settings roundtrip',s); print(sh('grep motd minecraft/server.properties'))
    # history
    h=call('history',name='minecraft',days=0); ok(len(h['sessions'])>3,'history',len(h['sessions'])); print(len(h['events']),{e[1] for e in h['events']})
    # create (server helper must use the mock)
    v=call('versions'); print('versions',str(v)[:60])
    # files
    call('mkdir',path=U+'Files',name='Фото'); t=up(b'hello'*1000); n1=call('upload_done',tmp=t,path=U+"Files/Фото/a'b.txt"); n2=call('upload_done',tmp=up(b'2'),path=U+"Files/Фото/a'b.txt"); ok(n2=="a'b (1).txt",'no overwrite',(n1,n2))
    from urllib.parse import quote as Q
    ok(req('/api/download?path='+Q(U+"Files/Фото/a'b.txt"))==b'hello'*1000,'download'); d=req('/api/download?path='+Q(U+"Files/Фото")); ok(len(zipfile.ZipFile(io.BytesIO(d)).namelist())==2,'folder as zip')
    x=call('text_read',path=U+'minecraft/server.properties'); r=call('text_write',path=U+'minecraft/server.properties',text=x['text']+'#hi\n',mtime=x['mtime']); ok(isinstance(r,str),'edit',r); ok('ERR' in call('text_write',path=U+'minecraft/server.properties',text='',mtime=x['mtime']),'edit conflict')
    for bad in (U,'/','/home',U+'survival16.1',U+'.mcpanel',U+'.ssh'): ok('ERR' in call('trash',paths=[bad]),'protected '+bad)
    ok(call('trash',paths=[U+'Files/Фото']) is None,'trash'); t=call('trash_list'); call('trash_restore',id=t[0]['id']); ok("a'b.txt" in sh('ls Files/Фото'),'restore from trash')
    ok('permission' in str(call('ls',path='/root')).lower(),'root denied',call('ls',path='/root')); ok(len(call('ls',path='/')['items'])>5,'whole laptop')
    c=call('cleanup'); [print(' ',i['size'],i['path'],'|',i['why'],i['safe']) for i in c]
    ok('ERR' in call('server_delete',name='survival16.1'),'running server not deletable'); ok('ERR' in call('settings',name='../etc'),'bad name')
    ok(srv('survival16.1')['state']=='running','still running')
    # connection loss + reconnect, job survives
    call('world_reset',name='survival16.1'); time.sleep(.3); subprocess.run("pkill -f 'sshd.*player'",shell=True); time.sleep(1); print('after drop',str(call('status'))[:80]); time.sleep(9); x=call('status'); ok('servers' in x,'reconnected',x); ok(srv('survival16.1')['state'] in('running','starting'),'interrupted reset finished',srv('survival16.1')); ok(sh('ls -a survival16.1 | grep lock')=='','no lock left')
    job('stop',name='survival16.1',off=True); ok(call('server_delete',name='survival16.1') is None and sh('crontab -l')=='','delete server',sh('crontab -l'))
finally: P.kill(); print(n)
