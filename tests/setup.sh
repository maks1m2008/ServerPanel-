#!/bin/bash
# rebuild the simulated laptop
pkill -u player; sleep .5; id player >/dev/null 2>&1 || useradd -m -s /bin/bash player
echo 'player:testpass' | chpasswd
H=/home/player; rm -rf $H/* $H/.mcpanel; crontab -r -u player 2>/dev/null
mkdir -p $H/java11/bin /usr/lib/jvm/temurin-25-jdk-amd64/bin /usr/lib/jvm/java-21-openjdk-amd64/bin $H/scripts $H/charts
for j in $H/java11/bin /usr/lib/jvm/temurin-25-jdk-amd64/bin; do cp /tmp/fakejava $j/java; done
cp /home/claude/srv/{idle.py,overlap_chart.py} $H/scripts/
mk(){ D=$H/$1; mkdir -p $D/logs $D/plugins $D/world/region; cp /home/claude/srv/start.sh $D/; head -c 200000 /dev/urandom > $D/$2
 printf '#Minecraft server properties\nserver-port=25565\nlevel-name=world\nmax-players=20\nonline-mode=false\ndifficulty=easy\ngamemode=survival\nmotd=A Minecraft Server\npvp=true\nview-distance=10\nlevel-seed=\n%s' "$3" > $D/server.properties
 echo old > $D/world/level.dat; head -c 4000000 /dev/urandom > $D/world/region/r.0.0.mca; echo '[]' > $D/whitelist.json; echo '[{"name":"Fr0","level":4}]' > $D/ops.json; echo '[{"name":"Fr0"},{"name":"Fr1"},{"name":"Fr2"},{"name":"Fr3"}]' > $D/usercache.json; }
mk survival16.1 paper-1.16.1-138.jar; mk parkour16.5 paper-1.16.5-794.jar
N=$'pause-when-empty-seconds=60\n'
mk arena26.3 paper-26.3-249.jar "$N"; mk hunt paper-1.21.11-133.jar "$N"; mk minecraft paper-26.3-249.jar "$N"; mk lobby paper-1.21.11-133.jar "$N"
for s in survival16.1 parkour16.5; do printf 'settings:\n  timeout-time: 86400\n' > $H/$s/spigot.yml; mkdir -p $H/$s/world_nether $H/$s/world_the_end; done
rm $H/minecraft/start.sh
head -c 30000000 /dev/urandom > $H/minecraft/server.zip; cp $H/minecraft/server.zip $H/arena26.3/; echo x > $H/minecraft/hs_err_pid12336.log; echo x > $H/minecraft/start_reg.bat
python3 - <<'EOF'
import gzip,zipfile,json,random
from datetime import datetime,timedelta
H='/home/player/'
def jar(p,n,v,d):
    with zipfile.ZipFile(p,'w') as z: z.writestr('plugin.yml',f'name: {n}\nversion: {v}\nmain: x.Y\ndescription: "{d}"\n')
jar(H+'minecraft/plugins/LuckPerms-Bukkit-5.5.71.jar','LuckPerms','5.5.71','A permissions plugin')
jar(H+'minecraft/plugins/DeathChests-0.1.0.jar','DeathChests','0.1.0','')
jar(H+'minecraft/plugins/ImageFrame-1.0.0.jar','ImageFrame','1.0.0','Put images on maps')
jar(H+'survival16.1/plugins/WorldReset-0.8.1.jar','WorldReset','0.8.1','World reset')
jar(H+'survival16.1/plugins/PlayerStats-2.8.0.jar','PlayerStats','2.8.0','Show player statistics in chat')
random.seed(4)
I=' [Server thread/INFO]: '
for srv in ('minecraft','parkour16.5','survival16.1'):
  for back in range(6,0,-1):
    day=datetime.now().replace(hour=0,minute=0,second=0,microsecond=0)-timedelta(days=back)
    if random.random()<.25: continue
    ev=[(day+timedelta(hours=16),'Starting minecraft server version 26.3'),(day+timedelta(hours=16,seconds=20),'Done (20.1s)! For help, type "help"')]
    for p in ('Fr1','Fr2','Fr3','Fr0'):
      if random.random()<.8:
        a=day+timedelta(hours=16.2+random.random()*3); b=a+timedelta(hours=.4+random.random()*2.5)
        ev+=[(a,f'{p}[/100.64.0.3:52000] logged in with entity id 7 at ([world]0,0,0)'),(a,f'{p} joined the game'),(b,f'{p} lost connection: Disconnected'),(b,f'{p} left the game')]
        t=a+(b-a)*.5
        ev+=[(t,random.choice([f'{p} was slain by Zombie',f'{p} fell from a high place',f'{p} has made the advancement [Diamonds!]',f'{p} issued server command: /spawn',f'<{p}> go to the nether?']))]
    ev.append((day+timedelta(hours=23),'Stopping server')); ev.sort(key=lambda x:x[0])
    with gzip.open(f'{H}{srv}/logs/{day:%Y-%m-%d}-1.log.gz','wt') as f:
      for t,m in ev: f.write(f'[{t:%H:%M:%S}]{I}{m}\n')
EOF
for f in ab cd; do mkdir -p /tmp/w/$f; done
chown -R player:player $H; chmod 700 $H
