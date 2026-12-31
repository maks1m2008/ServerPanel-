# battery forecast against made-up /sys/class/power_supply folders: python3 tests/t_battery.py
import os, shutil, subprocess, sys, tempfile
from pathlib import Path
T = Path(tempfile.mkdtemp()); os.environ["MCPANEL_POWER"] = str(T)
G = {"__name__": "agent"}
sys.stdin = open(os.devnull)          # the helper's main loop ends at once
exec((Path(__file__).parent.parent / "remote/agent.py").read_text(), G)
LOG = T.with_name(T.name + ".json"); G["BAT_LOG"] = LOG
n = [0, 0]


def ok(c, name, got=None):
    n[not c] += 1; print("ok  " if c else "FAIL", name, "" if c else got)


def put(dev, **f):
    (T / dev).mkdir(exist_ok=True)
    for k, v in f.items(): (T / dev / k).write_text(f"{v}\n")


def again(): G["bat_state"], G["bat_settled"] = None, 0; G["bat_seen"].clear()      # the app connects anew


def fresh():
    for x in T.iterdir(): shutil.rmtree(x)
    LOG.unlink(missing_ok=True)
    G["bat_state"], G["bat_settled"] = None, 0; G["bat_seen"].clear()


B = G["battery"]; near = lambda a, b: a is not None and abs(a - b) < b * .01
ok(B(0) is None, "no battery")
put("AC", type="Mains", online=0)
put("BAT0", type="Battery", capacity=50, status="Discharging", energy_now=25_000_000, energy_full=50_000_000, power_now=10_000_000)
r = B(0); ok(near(r["left"], 9000) and r["state"] == "discharging" and near(r["watts"], 10) and not r["plugged"], "2.5 h on battery", r)
put("BAT0", power_now=30_000_000); r = B(4); ok(near(r["watts"], 20) and near(r["left"], 4500), "a spike is averaged", r)
r = B(400); ok(near(r["watts"], 30), "old readings are dropped", r)
put("AC", online=1); put("BAT0", status="Charging", power_now=25_000_000)
r = B(404); ok(r["state"] == "charging" and r["left"] is None and r["plugged"], "waits after the plug", r)
r = B(430); ok(near(r["left"], 3600), "full in 1 h", r)
put("BAT0", charge_control_end_threshold=80); r = B(434); ok(r["limit"] == 80 and near(r["left"], 2160), "charge limit", r)
put("BAT0", capacity=80, status="Not charging", power_now=0); r = B(500); ok(r["state"] == "idle" and r["left"] is None, "held at the limit", r)
put("BAT0", capacity=100, status="Full"); r = B(600); ok(r["state"] == "full", "full", r)
fresh(); put("BAT0", type="Battery", capacity=50, status="Discharging", charge_now=2_000_000, charge_full=4_000_000, current_now=-1_000_000, voltage_min_design=11_000_000)
r = B(0); ok(near(r["left"], 7200) and near(r["watts"], 11), "charge in Ah, negative current", r)
fresh(); put("BAT0", type="Battery", capacity=50, status="Discharging"); r = B(0); ok(r["left"] is None, "percent only: no time yet", r)
put("BAT0", capacity=49); B(100); put("BAT0", capacity=48); r = B(400); ok(near(r["left"], 14400) and r["watts"] is None, "percent only: from the drop", r)
again(); r = B(500); ok(near(r["left"], 14400), "a new connection knows it at once", r)
put("BAT0", status="Charging"); B(600); r = B(630); ok(r["left"] is None, "charging speed is measured on its own", r)
put("BAT0", status="Discharging"); B(700); r = B(9000); ok(near(r["left"], 14400), "later, the last speed is used until measured again", r)
fresh(); put("BAT0", type="Battery", capacity=50, status="Discharging", energy_now=20_000_000, energy_full=40_000_000, power_now=0)
for k in range(9): put("BAT0", energy_now=20_000_000 - k * 100_000); again(); r = B(k * 30)
ok(near(r["watts"], 12) and near(r["left"], 5760), "no watts reported, reconnecting all the time", r)
put("AC", type="Mains", online=1); r = B(260); ok(r["state"] == "discharging" and r["plugged"], "plugged in but draining", r)
LOG.unlink(); again(); r = B(300); ok(r["state"] == "idle", "says discharging, but the charger holds the charge", r)
fresh(); put("BAT0", type="Battery", capacity=20, status="Unknown", energy_now=4_000_000, energy_full=20_000_000, power_now=0)
put("BAT1", type="Battery", capacity=100, status="Discharging", energy_now=20_000_000, energy_full=20_000_000, power_now=12_000_000)
put("mouse", type="Battery", scope="Device", capacity=3, status="Discharging")
r = B(0); ok(r["level"] == 60 and near(r["left"], 7200), "two batteries, mouse ignored", r)
fresh(); put("BAT0", type="Battery", capacity="x", status="Discharging"); ok(B(0) is None, "unreadable battery")
shutil.rmtree(T); LOG.unlink(missing_ok=True); print(n); sys.exit(n[1] > 0)
