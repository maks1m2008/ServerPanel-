"""Notifications: what is worth one, the encryption, and sending to a stand-in for Google. Runs anywhere: python3 tests/t_push.py"""
import base64, hashlib, hmac, json, os, subprocess, sys, tempfile, threading, time, types, urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

home = tempfile.mkdtemp()
got, codes = [], []


class Google(BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        got.append((self.path, dict(self.headers), body))
        code = codes.pop(0) if codes and self.path != "/token" else 200
        self.send_response(code)
        self.end_headers()
        self.wfile.write(b'{"access_token": "tok", "expires_in": 3600}')

    def log_message(self, *a):
        pass


g = HTTPServer(("127.0.0.1", 0), Google)
threading.Thread(target=g.serve_forever, daemon=True).start()
url = f"http://127.0.0.1:{g.server_port}"
os.environ.update(HOME=home, MCPANEL_FCM=url, MCPANEL_FCM_TOKEN=url + "/token", no_proxy="127.0.0.1")
src = (Path(__file__).parent.parent / "remote/agent.py").read_text().rsplit("\nnotify_main() if", 1)[0]
A = types.ModuleType("agent")
exec(compile(src, "agent", "exec"), A.__dict__)
A.notify_start = lambda: None
n = bad = 0


def ok(what, good, seen=""):
    global n, bad
    n += 1
    bad += not good
    print("ok  " if good else "FAIL", what, "" if good else seen)


# ---- what is worth a notification
def play(steps):
    s, out = A.ServerNews(), []
    for now, state, players, watched in steps:
        r = s.look("srv", state, players, watched, now)
        out.append(r and (r[0], r[2]) if r else None)
    return [x for x in out if x]


kinds = lambda steps: [k for k, _ in play(steps)]
A1, N = ["Al"], []
ok("paused after someone left", kinds([(0, "running", A1, True), (60, "running", N, True), (120, "paused", N, True)]) == ["paused"])
ok("paused and asleep, also when nobody joined since the start", kinds([(0, "off", N, False), (5, "starting", N, True), (30, "running", N, True), (95, "paused", N, True), (700, "running", N, True), (705, "sleeping", N, True)]) == ["paused", "sleep"])
ok("paused again after a stop and a new start", kinds([(0, "off", N, False), (5, "running", N, False), (70, "paused", N, False), (90, "off", N, False), (200, "running", N, False), (265, "paused", N, False)]) == ["paused", "paused"])
ok("paused, when the watcher itself was restarted before", kinds([(0, "running", N, True), (30, "paused", N, True)]) == ["paused"])
ok("a server list ping that wakes it for a moment says nothing", kinds([(0, "running", A1, True), (60, "running", N, True), (120, "paused", N, True), (130, "running", N, True), (150, "paused", N, True)]) == ["paused"])
r = play([(0, "paused", N, True), (60, "running", N, True), (65, "running", A1, True)])
ok("a join wakes a paused server, with the name", r == [("woke", "Al joined.")], r)
ok("sleep after a pause, also if it runs for a moment to save", kinds([(0, "running", A1, True), (60, "running", N, True), (120, "paused", N, True), (720, "running", N, True), (725, "sleeping", N, True)]) == ["paused", "sleep"])
ok("a join wakes a sleeping server", kinds([(0, "sleeping", N, True), (5, "starting", N, True), (60, "running", A1, True)]) == ["woke"])
ok("starting it in the app says nothing", kinds([(0, "sleeping", N, True), (5, "off", N, False), (10, "starting", N, False), (60, "running", N, True), (90, "running", A1, True)]) == [])
ok("stopping it in the app with players says nothing", kinds([(0, "running", A1, True), (5, "sleeping", N, True)]) == [])
ok("the first look says nothing", kinds([(0, "paused", N, True)]) == [] and kinds([(0, "running", A1, True)]) == [])


def drain(steps):
    p, out = A.PowerNews(), []
    for now, state, level in steps:
        r = p.look({"state": state, "level": level, "left": 2100}, now, " srv is running with 1 player.")
        if r:
            out.append((r[0], r[1], r[2]))
    return out


r = drain([(0, "full", 100), (10, "discharging", 100), (30, "discharging", 99), (60, "discharging", 98), (900, "discharging", 31), (1000, "discharging", 30), (1100, "discharging", 29), (2000, "discharging", 15), (2100, "discharging", 14)])
ok("unplugged, 30% and 15%, once each", [x[1] for x in r] == ["The laptop is on battery", "Laptop battery is at 30%", "Laptop battery is at 15%"], r)
ok("the text tells the time left and the players", r[2][2] == "On battery, about 35 min left. srv is running with 1 player.", r[-1])
ok("a charger wiggled out for a moment says nothing", drain([(0, "charging", 80), (10, "discharging", 80), (20, "charging", 80), (100, "charging", 81)]) == [])
ok("again after charging", len(drain([(0, "full", 100), (10, "discharging", 15), (20, "charging", 16), (30, "discharging", 15)])) == 2)
ok("started while low: no old news", drain([(0, "discharging", 12), (100, "discharging", 11)]) == [])

r = drain([(0, "charging", 80), (10, "discharging", 80), (60, "discharging", 79), (100, "charging", 79), (105, "charging", 79), (112, "charging", 79), (200, "full", 100)])
ok("plugged in again: said once, when it has settled", [x[0] for x in r] == ["charger", "plugged"] and r[1][2] == "Battery at 79%, charging.", r)
ok("plugged in for a moment says nothing", [x[0] for x in drain([(0, "discharging", 80), (10, "charging", 80), (15, "discharging", 80), (30, "discharging", 80)])] == [])
ok("on the charger at the first look says nothing", drain([(0, "full", 100), (100, "full", 100)]) == [])

# ---- setting up with made-up files
A.TMP.mkdir(parents=True)
pem = subprocess.run(["openssl", "genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:2048"], capture_output=True, text=True).stdout
Path(home, "k.pem").write_text(pem)
subprocess.run(["openssl", "pkey", "-in", home + "/k.pem", "-pubout", "-out", home + "/p.pem"], check=True)


def files(package="app.serverpanel", project="demo"):
    a, b = A.TMP / "a.upload", A.TMP / "b.upload"
    a.write_text(json.dumps({"type": "service_account", "project_id": "demo", "client_email": "x@demo.example", "private_key": pem}))
    b.write_text(json.dumps({"project_info": {"project_id": project, "project_number": "123"}, "client": [{"client_info": {"mobilesdk_app_id": "1:123:android:abc", "android_client_info": {"package_name": package}}, "api_key": [{"current_key": "KEY"}]}]}))
    return [str(b), str(a)]


def fails(fn, *a):
    try:
        fn(*a)
    except A.Err as e:
        return str(e)
    return ""


ok("one file is not enough", "Choose both files" in fails(A.push_setup, files()[:1]), "")
ok("another app's file is refused", "app.serverpanel" in fails(A.push_setup, files("com.other")))
ok("files of two projects are refused", "different" in fails(A.push_setup, files(project="other")))
ok("a path outside the upload folder is refused", "Invalid" in fails(A.push_setup, [home + "/k.pem"]) and Path(home, "k.pem").exists())
r = A.push_setup(files())
ok("both files are accepted", r["ready"] and r["app"] == {"appId": "1:123:android:abc", "apiKey": "KEY", "projectId": "demo", "senderId": "123"} and "private_key" not in json.dumps(r), r)
ok("only this account can read the key", A.PUSH.stat().st_mode & 0o777 == 0o600 and not list(A.TMP.iterdir()))
ok("no phone yet", "No phone" in fails(A.push_test))

# ---- sending
A.push_device("phone1", "Test")
A.push_test()
path, head, body = got[0]
jwt = urllib.parse.parse_qs(body.decode())["assertion"][0]
data, sig = jwt.rsplit(".", 1)
Path(home, "sig").write_bytes(base64.urlsafe_b64decode(sig + "=="))
v = subprocess.run(["openssl", "dgst", "-sha256", "-verify", home + "/p.pem", "-signature", home + "/sig"], input=data.encode(), capture_output=True)
ok("the sign-in to Google has a valid signature", b"Verified OK" in v.stdout, v)
path, head, body = got[1]
m = json.loads(body)["message"]
ok("sent to the phone, urgent", path == "/v1/projects/demo/messages:send" and head["Authorization"] == "Bearer tok" and m["token"] == "phone1" and m["android"]["priority"] == "HIGH", got[1])


def unseal(key, text):
    mac = lambda k, x: hmac.new(k, x, hashlib.sha256).digest()
    raw = base64.b64decode(text)
    assert hmac.compare_digest(mac(mac(key, b"authenticate"), raw[:-32]), raw[-32:])
    nonce, c = raw[:16], raw[16:-32]
    return bytes(x ^ mac(mac(key, b"encrypt"), nonce + (i // 32).to_bytes(4, "big"))[i % 32] for i, x in enumerate(c)).decode()


key = base64.b64decode(A.push_get()["key"])
ok("Google sees no text, the phone can read it", b"laptop" not in body and json.loads(unseal(key, m["data"]["m"]))["title"] == "Notifications work")
A.push_test()
ok("one sign-in for several messages", sum(p == "/token" for p, _, _ in got) == 1)
A.push_device("phone2", "Test", "phone1")
ok("a new address replaces the old one", list(A.push_conf()["devices"]) == ["phone2"])
codes.append(404)
ok("a phone without the app is forgotten", "No phone" in fails(A.push_test) and not A.push_conf()["devices"])
A.push_device("phone3")
codes.append(403)
ok("a refusal is shown", "refused" in fails(A.push_test))
A.push_kinds({"paused": False})
ok("kinds can be turned off", A.push_get()["kinds"] == {"paused": False, "sleep": True, "woke": True, "battery": True, "charger": True, "plugged": True})

# ---- the news file for the PC
A.pc_test()
ok("the PC reads the news from a file", json.loads(A.NEWS.read_text())["title"] == "Notifications work")
for i in range(250):
    A.news_add({"kind": "paused", "server": "srv", "title": str(i), "text": "", "at": i})
l = A.NEWS.read_text().splitlines()
ok("the file stays short and keeps the newest", len(l) <= 200 and json.loads(l[-1])["title"] == "249" and json.loads(l[-40])["title"] == "210", len(l))
A.push_off()
ok("nobody wants news", not A.notify_wanted())
A.pc_notify(True)
ok("the PC alone is enough", A.notify_wanted() and not A.PUSH.exists())
A.pc_notify(False)
ok("the PC can stop it", not A.notify_wanted())
print(f"{n - bad} of {n} passed")
sys.exit(bad > 0)
