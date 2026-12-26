import subprocess, sys, time, http.client, collections
from concurrent.futures import ThreadPoolExecutor
P = subprocess.Popen([sys.argv[1]]); time.sleep(1)
def one(a):
    path, close, joined = a
    try:
        c = http.client.HTTPConnection("127.0.0.1", 8098, timeout=20)
        if joined:
            c.connect(); c.sock.sendall(f"POST {path} HTTP/1.1\r\nHost: x\r\nContent-Length: 2\r\n{'Connection: close' if close else 'X: y'}\r\n\r\n{{}}".encode())
            r = http.client.HTTPResponse(c.sock); r.begin()
        else:
            c.request("POST", path, b"{}", {"Connection": "close"} if close else {}); r = c.getresponse()
        r.read(); c.close(); return "ok"
    except Exception as e: return repr(e)[:90]
for path, n in (("/unread", 6000), ("/read", 6000), ("/unread0", 6000), ("/start", 400)):
    for close in (True, False):
        for joined in (False, True):
            t = time.time()
            with ThreadPoolExecutor(8) as x: print(path, "close" if close else "keep-alive", "one packet" if joined else "two packets", dict(collections.Counter(x.map(one, [(path, close, joined)] * n))), round(time.time() - t, 1), flush=True)
P.kill()
