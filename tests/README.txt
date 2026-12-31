Simulated laptop used to test the app. Run only in a throwaway Linux machine: it creates a user "player" and wipes that home folder.
The scripts use the paths of the original workspace (/home/claude/app, /home/claude/srv, /home/claude/gp/src/mcpanel, /tmp/fakejava). Adjust them first.
fakejava/main.go  stands in for Paper: log format, ping, console, world files. Build it as /tmp/fakejava
sshd_cfg          SSH on 127.0.0.1:2222
setup.sh          rebuilds the simulated laptop. If checks about screen sessions fail, clear /run/screen/S-player first
t1.py, t2.py      server actions through the real app core over SSH (64 checks) and creating servers
t3.py             finding and installing plugins and datapacks (28 checks) against mock_sites.py. Give sshd this line: SetEnv MCPANEL_ADDONS=http://127.0.0.1:8098
t_push.py         notifications: what is worth one, encryption, sending to a stand-in for Google (36 checks). Runs anywhere: python3 tests/t_push.py
android_setup.sh, android_e2e.js  the Android app on an emulated phone against the simulated laptop: sign-in, notifications, update. GitHub runs them
t_battery.py      battery level, charging and time left (14 checks) with made-up battery files. Runs anywhere: python3 tests/t_battery.py
t4.py             players: positions, inventory, map files (17 checks)
t5.py             base plugins and copying between servers (31 checks) against mock_sites.py, with the same SetEnv line as t3.py. Also set MCPANEL_PAPER_API there to the address in t_api.py
t6.py             delayed stop: countdown, warnings by language, cancel, app closed in between (15 checks, 90 seconds)
ui.py             clicks through every screen with Playwright and saves screenshots
signin_test.go (in the main folder)  checks every sign-in error message without a server: go test -run SignIn . with GOPATH set as in build.sh
itemicons_test.go (in the main folder)  draws made-up items: go test -run Icon .
worldmap_test.go (in the main folder)  reads made-up chunks in every format since 1.13: go test -run Map .
notify_test.go (in the main folder)  notifications on the PC against a made-up laptop: go test -run Notifier . On Windows, with PANEL_EXE set to the program, also the real thing. GitHub runs both
update_e2e.py     the one-click update from start to finish (14 checks) against a stand-in for GitHub. GitHub runs it on Windows before each release
