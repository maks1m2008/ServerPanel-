exec(open('/home/claude/app/t_api.py').read())
# create server: run the helper directly with the mock address
A=open('/home/claude/gp/src/mcpanel/remote/agent.py').read().replace('https://fill.papermc.io/v3/projects/paper','http://127.0.0.1:8099/paper'); open('/tmp/agent_t.py','w').write(A); os.chmod('/tmp/agent_t.py',0o644)
G=subprocess.Popen(['su','player','-c','cd ~; python3 -u /tmp/agent_t.py'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True)
i=0
def c(m,**k):
    global i; i+=1; G.stdin.write(json.dumps({"id":i,"method":m,"params":k})+'\n'); G.stdin.flush()
    while 1:
        r=json.loads(G.stdout.readline())
        if r.get('id')==i: return r.get('result',r.get('error'))
def w():
    while c('status')['jobs']: time.sleep(.3)
c('init',idle=open('/home/claude/srv/idle.py').read(),start=open('/home/claude/gp/src/mcpanel/remote/start.sh').read())
ok(c('versions')[:2]==['26.3','1.21.11'],'versions')
ok('EULA' in c('create',name='t1',version='1.21.11',eula=False),'eula needed')
c('create',name='bedwars',version='1.21.11',eula=True); w(); print(sh('ls bedwars; cat bedwars/server.properties'))
c('create',name='old16',version='1.16.5',eula=True,seed='abc'); w(); print(sh('ls old16; cat old16/server.properties old16/spigot.yml'))
c('start',name='bedwars'); w(); s=[x for x in c('status')['servers'] if x['name']=='bedwars'][0]; ok(s['state']=='running','created server runs',s)
c('stop',name='bedwars',off=True); w(); P.kill(); print(n)
