import os; os.environ['XDG_CACHE_HOME']='/tmp/nocache'; exec(open('/home/claude/app/t_api.py').read())
L={"host":"127.0.0.1","port":2222,"user":"player","password":"testpass"}; N='survival16.1'
try:
    op.open(url); fp=req('/api/connect',L)['ERR']['detail']; ok('info' in req('/api/connect',{**L,'trust':fp}),'connected')
    r=call('positions',name=N); ok(r['players']==[] and r['online']==0,'server off',r)
    job('start',name=N); r=call('positions',name=N); ok(r['players']==[],'nobody online',r)
    ok('has the following' not in sh(f'cat {N}/logs/latest.log') and 'ran:' not in sh(f'cat {N}/logs/latest.log'),'no command sent for an empty server')
    for x in ('Fr1','Fr10'): call('command',name=N,text='fakejoin '+x)
    time.sleep(.6); r=call('positions',name=N); p={x['name']:x for x in r['players']}
    ok(p['Fr1']['pos']==[0.5,64.0,-20.25] and p['Fr10']['pos'][0]==10.5,'positions, name inside a team prefix',r)
    ok(p['Fr1']['dim']=='minecraft:overworld' and p['Fr1']['dir']==U+N+'/world/region','map folder',r)
    v=call('inventory',name=N,player='Fr1'); ok(v['health']==18.5 and v['food']==17 and v['level']==3,'health, food, level',v)
    i={x['slot']:x for x in v['items']}; ok(i[0]['name']=='Big "axe"' and i[0]['ench']=={'efficiency':4} and i['head']['id']=='iron_helmet' and i[9]['count']==64 and i[0]['damage']==40 and i[0]['inside']==[] and [(x['slot'],x['id'],x['count']) for x in i[10]['inside']]==[(0,'diamond',9),(4,'bundle',1)],'items',v)
    ok(i[10]['inside'][1]['inside'][0]['count']==5 and [(x['id'],x['count']) for x in i[11]['inside']]==[('apple',3),('bundle',1)] and i[11]['inside'][1]['inside'][0]['id']=='stone','bundles, also inside each other and from 1.17',v)
    r=req('/api/icons'); ok(r['ready'] is False and r['wear']['iron_axe']==250,'no pictures yet, wear known',r)
    ok('not online' in str(call('inventory',name=N,player='Fr9')),'player who is not online')
    ok(call('world_save',name=N,dir=p['Fr1']['dir']) is None,'save'); ok('ERR' in call('world_save',name=N,dir='/etc'),'save, wrong folder')
    from urllib.parse import quote as Q
    m=lambda d,r=64: req(f'/api/map?dir={Q(d)}&x=0&z=0&r={r}')
    x=m(p['Fr1']['dir']); ok('damaged' in str(x),'made-up world file',x); ok('ERR' in m('/etc') and 'ERR' in m(p['Fr1']['dir'],9999),'bad map requests')
    sh(f'pkill -STOP java'); s=srv(N); r=call('positions',name=N); ok(s['state']=='paused' and r['players']==[] and srv(N)['state']=='paused','a paused server is left alone',(s,r)); sh('pkill -CONT java')
    job('stop',name=N,off=True)
    # short breaks: 40 s and 60 s after leaving
    sh("cd lobby/logs && rm -f * && printf '[%s] [Server thread/INFO]: %s\\n' 10:00:00 'Fr1 joined the game' 10:10:00 'Fr1 left the game' 10:10:40 'Fr1 joined the game' 10:20:00 'Fr1 left the game' 10:21:00 'Fr1 joined the game' 10:30:00 'Fr1 left the game' > 2026-01-02-1.log")
    h=call('history',name='lobby',days=0); ok([round(b-a) for _,a,b in h['sessions']]==[1200,540] and len(h['events'])==6,'a break of under a minute is no break',h)
finally: P.kill(); print(n)
