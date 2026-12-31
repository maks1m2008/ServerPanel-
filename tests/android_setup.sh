#!/bin/bash
# The simulated laptop for tests/android_e2e.js. Run as root, only on a throwaway machine (it wipes the user "player").
set -e
cd "$(dirname "$0")"
apt-get install -y -qq openssh-server cron screen >/dev/null
mkdir -p /home/claude/srv /run/sshd /run/screen; chmod 1777 /run/screen
cp idle.py overlap_chart.py start.sh /home/claude/srv/; chmod +x /home/claude/srv/*
(cd fakejava && GO111MODULE=off go build -o /tmp/fakejava main.go)
rm -f /usr/lib/jvm/{temurin-25-jdk,java-21-openjdk}-amd64/bin/java # it may be in use
bash setup.sh
mkdir -p /home/player/power/{AC,BAT0}
echo Mains > /home/player/power/AC/type; echo 1 > /home/player/power/AC/online
echo Battery > /home/player/power/BAT0/type; echo 64 > /home/player/power/BAT0/capacity; echo Charging > /home/player/power/BAT0/status
chown -R player: /home/player/power
ssh-keygen -A >/dev/null
cp sshd_cfg /tmp/sshd_cfg
echo 'SetEnv MCPANEL_FCM=http://127.0.0.1:8096 MCPANEL_FCM_TOKEN=http://127.0.0.1:8096/token MCPANEL_POWER=/home/player/power MCPANEL_TICK=1' >> /tmp/sshd_cfg
"$(command -v sshd || echo /usr/sbin/sshd)" -f /tmp/sshd_cfg
