# delayed stop: countdown, warnings in the players' languages, cancel, and going on after the app closes
exec(open('/home/claude/app/t_api.py').read())
L={"host":"127.0.0.1","port":2222,"user":"player","password":"testpass"}
N='survival16.1'; log=lambda: sh(f'cat {N}/logs/latest.log')
def told(): return [(l.split('minecraft:tellraw ')[1].split(' ',1)[0],json.loads(l.split('minecraft:tellraw ')[1].split(' ',1)[1])['text']) for l in log().splitlines() if 'tellraw' in l]
def connect():
    op.open(url); r=req('/api/connect',L); return r if 'info' in r else req('/api/connect',{**L,'trust':r['ERR']['detail']})
try:
    ok('info' in connect(),'connected')
    ok('ERR' in call('stop_later',name=N,minutes=5),'server is off: refused')
    job('start',name=N); ok('ERR' in call('stop_later',name=N,minutes=0) and 'ERR' in call('stop_later',name=N,minutes=9999),'bad time refused')
    ok(call('stop_later',name=N,minutes=30) is None and told()==[],'nobody online: nothing typed',told())
    p=srv(N).get('stopping'); ok(p and 1790<p['left']<=1800 and not p['off'],'countdown shown',p)
    for c in ('fakejoin Fr1','fakejoin Fr2'): call('command',name=N,text=c)
    time.sleep(1); sh("""echo '{"name:fr1":"pl_pl"}' > .mc-idle-langs.json""")
    call('stop_later',name=N,minutes=2,off=True); time.sleep(.5); t=told(); print(t)
    ok(sorted(t)==[('Fr1','Serwer zatrzyma się za 2 minuty.'),('Fr2','Сервер зупиниться через 2 хвилини.\nThe server will stop in 2 minutes.')],'each player in their language',t)
    ok(srv(N)['stopping']['off'] and srv(N)['stopping']['left']<=120,'new time replaces the old one')
    call('stop_cancel',name=N); time.sleep(.5); ok('stopping' not in srv(N) and len(told())==4 and 'anulowane' in str(told()[2:]),'cancelled and said so',told())
    ok('ERR' in call('stop_cancel',name=N),'nothing left to cancel')
    # the rest runs over a real minute, with the app closed and opened again on the way
    sh("""echo '{"name:fr1":"uk_ua","name:fr2":"uk_ua"}' > .mc-idle-langs.json"""); k=len(told()); t0=time.time()
    call('stop_later',name=N,minutes=1,off=True); call('stop_later',name='minecraft',minutes=1)
    P.kill(); time.sleep(3)
    P=subprocess.Popen(['/home/claude/app/panel','-no-window'],stdout=subprocess.PIPE,text=True,env=env); url=P.stdout.readline().strip(); base=url.split('/?')[0]; connect()
    p=srv(N).get('stopping'); ok(p and 45<p['left']<58,'countdown survives closing the app',p)
    job('restart',name=N); ok('stopping' in srv(N),'a restart keeps the countdown'); call('command',name=N,text='fakejoin Fr1'); time.sleep(.5)
    P.kill()
    while time.time()-t0<70 and sh('pgrep -x java'): time.sleep(.3)
    e=time.time()-t0; ok(59<e<64,'stopped on time with the app closed',e)
    t=[x[1] for x in told()]; ok(t==['Сервер зупиниться через 30 секунд.','Сервер зупиниться через 10 секунд.'],'last warnings',t)
    time.sleep(2); ok(sh('pgrep -f [i]dle.py; ls .mcpanel/stops')=='','turned off, no countdown left',sh('pgrep -af [i]dle.py; ls .mcpanel/stops')); ok(sh('pgrep -f "python3 -[u]"')=='','nothing left running on the laptop',sh('ps -u player -o args'))
finally: P.kill(); print(n)
