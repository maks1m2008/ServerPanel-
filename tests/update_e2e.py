"""Checks the one-click update from start to finish against a stand-in for GitHub.
Usage: update_e2e.py OLD NEW [RUNNER]
OLD and NEW are builds of version 1.0.0 and 1.1.0 made with UPDATE_REPO=o/r and
EXTRA_LDFLAGS="-X main.updateAPI=http://127.0.0.1:8097 -X main.updateSite=http://127.0.0.1:8097".
RUNNER is for running Windows builds elsewhere, such as wine. No SSH server is needed."""
import glob, hashlib, http.cookiejar, http.server, json, os, shutil, subprocess, sys, tempfile, threading, time, urllib.error, urllib.request

old, new, runner = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3:]
B = "http://127.0.0.1:8097"
OLD, NEW = open(old, "rb").read(), open(new, "rb").read()
G = {}


def publish(tag="v1.1.0", data=NEW, digest=None, url=B + "/o/r/releases/download/x/ServerPanel.exe", size=None):
    G.update(data=data, rel={"tag_name": tag, "body": "- One\n- Two", "assets": [{"name": "ServerPanel.exe", "browser_download_url": url,
             "size": size or len(data), "digest": "sha256:" + (digest or hashlib.sha256(data).hexdigest())}]})


class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def do_GET(self):
        if self.path == "/repos/o/r/releases/latest": b = json.dumps(G["rel"]).encode()
        elif self.path.startswith("/o/r/releases/download/"): b = G["data"]
        else: return self.send_error(404)
        self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)


http.server.ThreadingHTTPServer.allow_reuse_address = True
threading.Thread(target=http.server.ThreadingHTTPServer(("127.0.0.1", 8097), H).serve_forever, daemon=True).start()
bad = 0


def ok(c, t, x=""):
    global bad
    bad += not c
    print("PASS" if c else "FAIL", t, "" if c else x, flush=True)


def window(u):
    o = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    o.open(u, timeout=20).read()
    def req(path, post=False):
        try: return json.loads(o.open(urllib.request.Request(u.split("/?")[0] + path, data=b"{}" if post else None), timeout=100).read())
        except urllib.error.HTTPError as e: return json.loads(e.read())
    return req


d = tempfile.mkdtemp()
exe = os.path.join(d, "ServerPanel.exe")
shutil.copy(old, exe); os.chmod(exe, 0o755)
env = {**os.environ, "XDG_CONFIG_HOME": d + "/conf", "NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1", "WINEDEBUG": "-all"}
P = subprocess.Popen(runner + [exe, "-no-window"], stdout=subprocess.PIPE, text=True, env=env)
w = window(P.stdout.readline().strip())
content = lambda: open(exe, "rb").read()
kept = lambda: content() == OLD and os.listdir(d).count("ServerPanel.exe.new") == 0 and not glob.glob(exe + ".old*")

publish("v1.0.0"); x = w("/api/update"); ok(x["version"] == "1.0.0" and "release" not in x, "same version is not offered", x)
publish("v0.9.9"); ok("release" not in w("/api/update"), "older version is not offered")
publish("nightly"); ok("release" not in w("/api/update"), "a release without a version is not offered")
publish(url="http://127.0.0.1:8097/elsewhere/ServerPanel.exe"); ok("error" in w("/api/update"), "file from another place refused")
publish(digest="0" * 64); x = w("/api/update", True); ok("nothing was changed" in x.get("error", "") and kept(), "wrong checksum refused", x)
publish(data=NEW[:5000], size=len(NEW)); x = w("/api/update", True); ok("error" in x and kept(), "cut-off download refused", x)
publish(data=b"not a program" * 999); x = w("/api/update", True); ok("old one was kept" in x.get("error", "") and kept(), "program that does not start is rolled back", x)
publish(); x = w("/api/update"); ok(x.get("release", {}).get("version") == "1.1.0" and x["release"]["notes"] == "- One\n- Two", "new version offered", x)
x = w("/api/update", True); ok("url" in x, "update runs", x)
if "url" in x:
    n = window(x["url"]); y = n("/api/update")
    ok(y == {"version": "1.1.0", "from": "1.0.0"}, "new version answers and knows where it came from", y)
    ok(content() == NEW, "program file replaced")
    ok("saved" in n("/api/state"), "new version works")
    try: P.wait(15); ok(True, "old version closed")
    except subprocess.TimeoutExpired: ok(False, "old version closed")
    for _ in range(20):
        if not glob.glob(exe + ".old*"): break
        time.sleep(1)
    ok(not glob.glob(exe + ".old*"), "old file removed", os.listdir(d))
# the new version was started by the old one, so it is found by its file
if os.name == "nt": subprocess.run(["powershell", "-c", "Get-Process ServerPanel -ErrorAction Ignore | Where-Object Path -eq '%s' | Stop-Process" % exe])
else: subprocess.run(["pkill", "-f", exe.replace(".", r"\.") if not runner else r"ServerPanel\.exe.-takeover"])
print("FAILED" if bad else "All update checks passed")
sys.exit(bool(bad))
