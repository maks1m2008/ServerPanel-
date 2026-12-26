import subprocess,os,time,sys,zipfile,json
from playwright.sync_api import sync_playwright
os.system("rm -rf /tmp/cfg shots; mkdir shots")
P=subprocess.Popen(['./panel','-no-window'],stdout=subprocess.PIPE,text=True,env={**os.environ,'XDG_CONFIG_HOME':'/tmp/cfg'}); url=P.stdout.readline().strip()
with zipfile.ZipFile('/tmp/dp.zip','w') as z: z.writestr('pack.mcmeta',json.dumps({"pack":{"pack_format":5,"description":"All items give random loot"}})); z.writestr('data/x/a.json','{}')
with zipfile.ZipFile('/tmp/map.zip','w') as z: z.writestr('Sky Wars/level.dat','x'); z.writestr('Sky Wars/region/r','1')
errs=[]
with sync_playwright() as pw:
    b=pw.chromium.launch(); c=b.new_context(viewport={'width':1240,'height':820},accept_downloads=True); p=c.new_page()
    p.on('pageerror',lambda e:errs.append(str(e))); p.on('console',lambda m:m.type=='error' and errs.append(m.text)); p.on('dialog',lambda d:d.accept())
    n=[0]
    def shot(t): n[0]+=1; p.wait_for_timeout(350); p.screenshot(path=f'shots/{n[0]:02d}-{t}.png')
    def idle():
        p.wait_for_timeout(500)
        for _ in range(120):
            if not p.evaluate("Object.values(toasts).some(t=>t.open)"): return
            p.wait_for_timeout(400)
        raise Exception('job never finished')
    def step(t,f):
        try: f(); print('ok  ',t,flush=True)
        except Exception as e: print('FAIL',t,str(e)[:300].replace('\n',' '),flush=True); shot('FAIL-'+t); p.keyboard.press('Escape')
    p.goto(url)
    def login():
        p.fill('[name=host]','127.0.0.1'); p.fill('[name=port]','2222'); p.fill('[name=password]','testpass'); shot('login'); p.click('text=Connect >> nth=-1'); p.click('text=Trust and connect'); p.wait_for_selector('.item')
    step('login',login); shot('servers-off')
    def st(): p.click('.item:has-text("survival16.1") >> text=Start'); p.wait_for_timeout(1200); shot('starting'); p.wait_for_selector('.hero:has-text("Running")',timeout=30000); idle()
    step('start',st)
    step('open server',lambda:(p.click('.hero a.name'),p.wait_for_selector('.tabs')))
    def con():
        p.click('.tabs >> text=Console'); p.wait_for_selector('.log span')
        for x in ['/fakejoin Fr1','fakejoin Fr2','fakelog <Fr1> привіт!','fakelog Fr1 was slain by Creeper']: p.fill('.entry input',x); p.click('.entry button'); p.wait_for_timeout(300)
        p.wait_for_selector('text=Fr2 joined the game'); shot('console')
    step('console',con)
    def chat(): p.click('.tabs >> text=Chat'); p.wait_for_selector('.entry.talk'); p.fill('.entry input','Граємо о 20:00?'); p.click('.entry button'); p.wait_for_selector('.chat >> text=Граємо о 20:00?'); shot('chat')
    step('chat',chat)
    def ov(): p.click('.tabs >> text=Overview'); p.wait_for_selector('.item:has-text("Fr2")',timeout=9000); p.click('button:text-is("Day")'); p.click('text=Add'); p.fill('dialog input >> nth=0','Keep inventory'); p.fill('dialog input >> nth=1','/gamerule keepInventory true'); p.click('dialog button.go'); p.wait_for_selector('button:text-is("Keep inventory")'); shot('overview'); p.click('.item:has-text("Fr2") >> text=Manage'); shot('player'); p.click('dialog >> text=Done')
    step('overview',ov)
    def dp():
        p.click('.tabs >> text=Datapacks')
        with p.expect_file_chooser() as fc: p.click('text=Add datapacks')
        fc.value.set_files('/tmp/dp.zip'); p.wait_for_selector('.item:has-text("random loot")'); p.click('.item input'); p.wait_for_selector('.item .soft b'); shot('datapacks')
    step('datapacks',dp)
    step('plugins',lambda:(p.click('.tabs >> text=Plugins'),p.wait_for_selector('.item'),p.click('.item input >> nth=0'),p.wait_for_selector('text=Restart the server to apply'),shot('plugins')))
    def worlds():
        p.click('.tabs >> text=Worlds'); p.wait_for_selector('.item'); shot('worlds')
        with p.expect_file_chooser() as fc: p.click('text=Add a map')
        fc.value.set_files('/tmp/map.zip'); p.wait_for_selector('dialog'); shot('map-dialog'); p.click('dialog button.go'); p.wait_for_selector('.item:has-text("Sky_Wars"):has-text("In use")',timeout=40000); idle()
        p.click('button:text-is("Reset")'); p.wait_for_selector('dialog'); shot('reset-dialog'); p.fill('dialog input >> nth=2','survival16.1'); p.click('dialog button.go'); p.wait_for_timeout(800); shot('reset-running'); idle(); p.wait_for_selector('text=made automatically'); shot('worlds-after')
    step('worlds',worlds)
    step('settings',lambda:(p.click('.tabs >> text=Settings'),p.wait_for_selector('text=Player limit'),p.fill('label:has-text("Text in the server list") input','Сервер Максима'),shot('settings'),p.click('button:text-is("Save")'),p.wait_for_selector('text=Settings apply')))
    def hist(): p.evaluate("location.hash='#/s/minecraft/history'"); p.wait_for_selector('.gantt svg',timeout=8000); shot('history')
    step('history',hist)
    def sw(): p.evaluate("location.hash='#/servers'"); p.wait_for_selector('.item'); p.click('.item:has-text("minecraft") >> text=Start'); p.wait_for_selector('dialog'); shot('switch-dialog'); p.click('dialog button.go'); p.wait_for_selector('.hero:has-text("minecraft"):has-text("Running")',timeout=40000); idle(); shot('servers-running')
    step('switch',sw)
    def files():
        p.click('nav >> text=Storage'); p.wait_for_selector('text=your own space'); p.click('text=New folder'); p.fill('dialog input','Навчання'); p.click('dialog button.go'); p.wait_for_selector('td:has-text("Навчання")')
        with p.expect_file_chooser() as fc: p.click('button:text-is("Upload")')
        fc.value.set_files('/tmp/map.zip'); p.wait_for_selector('td:has-text("map.zip")')
        with p.expect_download() as d: p.click('td.n:has-text("map.zip")')
        assert open(d.value.path(),'rb').read()==open('/tmp/map.zip','rb').read()
        p.click('tr:has-text("map.zip") input'); shot('files'); p.click('button:text-is("Unzip")'); p.wait_for_selector('td.n:text-is("map")',timeout=8000)
        p.select_option('select[aria-label="Server folders"]',label='minecraft: Everything'); p.wait_for_selector('td:has-text("server.properties")'); shot('files-server'); p.click('td.n:has-text("server.properties")'); p.wait_for_selector('dialog textarea'); shot('editor'); p.keyboard.press('Escape')
        p.click('text=Free up space'); p.wait_for_selector('text=Exact copy'); shot('cleanup'); p.click('button:has-text("to trash")'); p.wait_for_timeout(1500); p.evaluate("location.hash='#/files/trash'"); p.wait_for_selector('text=Restore'); shot('trash')
    step('files',files)
    def term():
        p.click('nav >> text=Terminal'); p.wait_for_timeout(1200); p.keyboard.type('echo $((6*7)) && ls --color=always\n'); p.wait_for_timeout(900); shot('terminal'); t=p.evaluate("[...Array(20).keys()].map(i=>T.term.buffer.active.getLine(i)?.translateToString()).join('|')"); assert '|42' in t,t
        p.click('nav >> text=Servers'); p.click('nav >> text=Terminal'); assert p.evaluate("T.dead")==False
    step('terminal',term)
    def lost(): os.system("pkill -f 'sshd.*player'"); p.wait_for_selector('.lost',timeout=9000); shot('lost'); p.wait_for_selector('.lost',state='detached',timeout=20000)
    step('reconnect',lost)
    p.emulate_media(color_scheme='dark'); p.evaluate("location.hash='#/servers'"); p.wait_for_timeout(800); shot('dark'); p.evaluate("location.hash='#/s/minecraft/settings'"); p.wait_for_timeout(900); shot('dark-settings')
    p.set_viewport_size({'width':390,'height':800}); p.wait_for_timeout(400); shot('phone-settings'); p.evaluate("location.hash='#/servers'"); p.wait_for_timeout(700); shot('phone-servers')
    ov=p.evaluate("document.documentElement.scrollWidth"); print('phone width',ov)
    def out(): p.set_viewport_size({'width':1240,'height':820}); p.click('text=Disconnect'); p.wait_for_selector('text=Connect to your server')
    step('disconnect',out)
    b.close()
P.kill(); print('ERRORS',errs)
