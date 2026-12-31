# Runs on the server over SSH. One JSON request per line in, one JSON message per line out.
import base64, collections, datetime as dt, fcntl, gzip, hashlib, hmac, http.client, json, os, re, shutil, signal, socket
import struct, subprocess, sys, tarfile, threading, time, traceback, uuid, zipfile
import urllib.error, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HOME = Path.home()
DATA = HOME / ".mcpanel"
TMP, TRASH, CONF = DATA / "tmp", DATA / "trash", DATA / "config.json"
BACKUPS, SCRIPTS, MYFILES = HOME / "backups", HOME / "scripts", HOME / "Files"
BUNDLE = {}
UA = "ServerPanel/1.0 (personal home server app; https://claude.ai)"
PAPER = os.environ.get("MCPANEL_PAPER_API", "https://fill.papermc.io/v3/projects/paper")
NAME_OK = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,40}$")


class Err(Exception):
    pass


out_lock = threading.Lock()


def send(msg):
    with out_lock:
        try:
            sys.stdout.write(json.dumps(msg) + "\n")
            sys.stdout.flush()
        except (OSError, ValueError):
            pass                      # app disconnected; running jobs still finish


# ---------------------------------------------------------------- helpers
def read_json(path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError):
        return default


def write_atomic(path, text):
    path = Path(path)
    tmp = path.with_name(path.name + ".mcpanel-tmp")
    tmp.write_text(text, encoding="utf-8")
    if path.exists():
        shutil.copymode(path, tmp)
    os.replace(tmp, path)


conf_lock = threading.Lock()


def conf_get():
    return read_json(CONF, {})


def conf_set(**kw):
    with conf_lock:
        c = conf_get()
        c.update(kw)
        write_atomic(CONF, json.dumps(c, indent=1))


def tree_size(path):
    path = Path(path)
    if not path.is_dir() or path.is_symlink():
        try:
            return path.lstat().st_size
        except OSError:
            return 0
    total = 0
    for root, _, files in os.walk(path):
        for f in files:
            try:
                total += os.lstat(os.path.join(root, f)).st_size
            except OSError:
                pass
    return total


def free_space():
    return shutil.disk_usage(HOME).free


def server_dir(name):
    d = HOME / str(name)
    if not NAME_OK.match(str(name)) or not (d / "server.properties").exists():
        raise Err(f"There is no server named {name}")
    return d.resolve()


def world_name(w):
    if not re.match(r"^[A-Za-z0-9_][A-Za-z0-9_. -]{0,60}$", str(w)):
        raise Err("Use only letters, digits, spaces, dots, - and _ in the world name")
    return w


# ---------------------------------------------------------------- properties
def unescape(v):
    v = re.sub(r"\\u([0-9a-fA-F]{4})", lambda m: chr(int(m[1], 16)), v)
    return re.sub(r"\\(.)", lambda m: {"n": "\n", "t": "\t"}.get(m[1], m[1]), v)


def escape(v):
    v = v.replace("\\", "\\\\").replace("\r", "").replace("\n", "\\n")
    return "".join(c if 32 <= ord(c) < 127 else "".join(
        "\\u%04X" % x for x in struct.unpack(f">{len(c.encode('utf-16-be')) // 2}H", c.encode("utf-16-be"))) for c in v)


def props_read(d):
    res = {}
    for line in (d / "server.properties").read_text(encoding="utf-8", errors="replace").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            res[k.strip()] = unescape(v.strip())
    return res


def props_write(d, changes):
    path, done, lines = d / "server.properties", set(), []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        k = line.split("=", 1)[0].strip()
        if "=" in line and not line.lstrip().startswith("#") and k in changes:
            line = f"{k}={escape(str(changes[k]))}"
            done.add(k)
        lines.append(line)
    lines += [f"{k}={escape(str(v))}" for k, v in changes.items() if k not in done]
    write_atomic(path, "\n".join(lines) + "\n")


def level_name(d):
    return props_read(d).get("level-name") or "world"


def level_parts(d, level):
    return [p for p in (level, level + "_nether", level + "_the_end") if (d / p).is_dir()]


# ---------------------------------------------------------------- processes
def proc_list():
    for p in Path("/proc").glob("[0-9]*"):
        try:
            yield p, (p / "comm").read_text().strip()
        except OSError:
            pass


def java_servers():
    found = {}
    for p, comm in proc_list():
        if comm == "java":
            try:
                cwd = Path(os.readlink(p / "cwd"))
                if (cwd / "server.properties").exists():
                    found[cwd] = int(p.name)
            except OSError:
                pass
    return found


def pid_of(d):
    return java_servers().get(d)


def watcher():
    """(pid, folder) of idle.py, or (None, None)."""
    for p, comm in proc_list():
        if comm.startswith("python") or comm == "idle.py":
            try:
                argv = (p / "cmdline").read_bytes().decode(errors="replace").split("\0")
            except OSError:
                continue
            for i, a in enumerate(argv):
                if a.endswith("/idle.py") and i + 1 < len(argv) and argv[i + 1]:
                    f = Path(argv[i + 1]).expanduser()
                    if not f.is_absolute():
                        try:
                            f = Path(os.readlink(p / "cwd")) / f
                        except OSError:
                            continue
                    return int(p.name), f.resolve()
    return None, None


def is_frozen(pid):
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] == "T"
    except OSError:
        return False


def proc_uptime(pid):
    try:
        start = int(Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[19])
        return float(Path("/proc/uptime").read_text().split()[0]) - start / os.sysconf("SC_CLK_TCK")
    except (OSError, IndexError):
        return 0


def resume(pid):
    if pid and is_frozen(pid):
        os.kill(pid, signal.SIGCONT)
        time.sleep(0.3)


def ascii_only(d, pid):
    """True if this running server turns Cyrillic into question marks: Java 11 started without a UTF-8 setting."""
    try:
        if not re.match(r"paper-1\.1[2-6]\b", jar_of(d)):   # newer servers run on Java 18+, which always uses UTF-8
            return False
        env = dict(x.split("=", 1) for x in Path(f"/proc/{pid}/environ").read_bytes()
                   .decode(errors="replace").split("\0") if "=" in x)
    except (OSError, Err):
        return False
    loc = env.get("LC_ALL") or env.get("LC_CTYPE") or env.get("LANG") or ""
    return not re.search(r"utf-?8", loc, re.I)


console_lock = threading.Lock()


def console(d, text):
    """Type a line into the server console."""
    pid = pid_of(d)
    if not pid:
        raise Err("The server is not running")
    text = re.sub(r"[\x00-\x1f\x7f]", " ", text).strip()
    if not text:
        return
    if len(text) > 700:
        raise Err("That is too long. Keep it under 700 characters")
    if not text.isascii() and ascii_only(d, pid):
        raise Err(f"Restart {d.name} once, then Cyrillic will work. Until then it would arrive as question marks")
    resume(pid)
    # screen silently drops anything over about 760 bytes, and a Cyrillic letter takes two: send it in parts
    parts, size = [""], 0
    for c in text:
        c = "\\" + c if c in "\\^$" else c
        n = len(c.encode())
        if size + n > 600:
            parts.append("")
            size = 0
        parts[-1] += c
        size += n
    parts[-1] += "\r"
    with console_lock:
        for part in parts:
            r = subprocess.run(["screen", "-S", d.name, "-p", "0", "-X", "stuff", part],
                               capture_output=True, text=True, errors="replace")
            if r.returncode:
                raise Err(f"The console is not reachable: {r.stdout.strip() or 'no screen session named ' + d.name}")


# ---------------------------------------------------------------- server list ping
def varint(n):
    n &= 0xFFFFFFFF
    o = b""
    while True:
        o += bytes([n & 0x7F | (0x80 if n > 0x7F else 0)])
        n >>= 7
        if not n:
            return o


def ping(port):
    def exact(s, n):
        b = b""
        while len(b) < n:
            c = s.recv(n - len(b))
            if not c:
                raise OSError
            b += c
        return b

    def rv(f):
        n = 0
        for i in range(5):
            b = f(1)[0]
            n |= (b & 127) << 7 * i
            if b < 128:
                break
        return n
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=3) as s:
            b = b"\x00" + varint(-1) + b"\x09localhost" + struct.pack(">H", port) + b"\x01"
            s.sendall(varint(len(b)) + b + b"\x01\x00")
            for _ in range(2):
                rv(lambda n: exact(s, n))
            p = json.loads(exact(s, rv(lambda n: exact(s, n))))["players"]
            return {"online": int(p["online"]), "max": int(p["max"])}
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        return None


# ---------------------------------------------------------------- logs
NAME = r"(\.?[A-Za-z0-9_]{1,16})"
LINE = re.compile(r"^\[(\d\d):(\d\d):(\d\d)[^\]]*\](?: \[[^\]]*\])*: (.*)$")
JOIN = re.compile(rf"^{NAME}(?: \(formerly known as .*\) joined the game| joined the game|\[/.*\] logged in with entity id .*)$")
LEAVE = re.compile(rf"^{NAME}(?: left the game| lost connection: .*)$")
CMD = re.compile(rf"^{NAME} issued server command: (.*)$")
CHAT = re.compile(r"^(?:\[Not Secure\] )?<([^>]{1,64})> (.*)$")
SAY = re.compile(r"^(?:\[Not Secure\] )?\[(?:Server|Rcon|CONSOLE)\] (.*)$", re.I)
SKIP = re.compile(r"^\S+ (?:moved |has the following|was kicked|\(|lost connection|issued |joined |left |[a-z]+ed too)")
COLOR = re.compile(r"\x1b\[[0-9;]*m|§.")
FILE = re.compile(r"^(\d{4}-\d\d-\d\d)-(\d+)\.log(\.gz)?$")
log_cache = {}


def log_files(d):
    logs = d / "logs"
    rot = []
    if logs.is_dir():
        for p in logs.iterdir():
            m = FILE.match(p.name)
            if m:
                rot.append((m[1], int(m[2]), p))
    files = [(p, dt.datetime.strptime(x, "%Y-%m-%d")) for x, _, p in sorted(rot)]
    if (logs / "latest.log").exists():
        files.append((logs / "latest.log", None))
    return files


def log_events(path, date):
    """[(datetime, kind, player, text)]"""
    st = path.stat()
    key = (str(path), st.st_size, st.st_mtime)
    if path in log_cache and log_cache[path][0] == key:
        return log_cache[path][1]
    rows, day, prev, seen = [], 0, None, set()
    op = gzip.open if path.suffix == ".gz" else open
    try:
        with op(path, "rt", encoding="utf-8", errors="replace") as f:
            for line in f:
                m = LINE.match(COLOR.sub("", line.rstrip()))
                if not m:
                    continue
                t = dt.timedelta(hours=int(m[1]), minutes=int(m[2]), seconds=int(m[3]))
                if prev is not None and t < prev - dt.timedelta(hours=12):
                    day += 1
                prev = t
                t += dt.timedelta(days=day)
                msg = m[4]
                if x := CHAT.match(msg):
                    ev = ("chat", x[1], x[2])
                elif x := SAY.match(msg):
                    ev = ("say", "Server", x[1])
                elif x := JOIN.match(msg):
                    seen.add(x[1])
                    ev = ("join", x[1], "")
                elif x := LEAVE.match(msg):
                    ev = ("leave", x[1], "")
                elif x := CMD.match(msg):
                    ev = ("command", x[1], x[2])
                elif msg.startswith("Starting minecraft server version"):
                    ev = ("start", "", msg.rsplit(" ", 1)[1])
                elif msg.startswith(("Stopping server", "Stopping the server")):
                    ev = ("stop", "", "")
                elif msg.startswith("Done ("):
                    ev = ("ready", "", "")
                elif re.match(r"^Server empty for \d+ seconds, pausing", msg):
                    ev = ("pause", "", "")
                elif msg.split(" ", 1)[0] in seen and " " in msg and not SKIP.match(msg):
                    n, rest = msg.split(" ", 1)
                    ev = ("advancement" if re.match(r"has (made the adv|completed|reached)", rest) else "event", n, rest)
                else:
                    ev = ("", "", "")
                rows.append((t, *ev))
    except (OSError, EOFError, gzip.BadGzipFile):
        pass
    if date is None:
        mt = dt.datetime.fromtimestamp(st.st_mtime)
        date = dt.datetime(mt.year, mt.month, mt.day) - dt.timedelta(days=day)
    last = date + rows[-1][0] if rows else None
    res = [(date + t, k, p, x) for t, k, p, x in rows if k], last
    log_cache[path] = (key, res)
    return res


SHORT = dt.timedelta(minutes=1)


def joined_up(done):
    """Someone who is back within a minute never really left: one session instead of two."""
    res, at = [], {}
    for p, a, b in sorted(done, key=lambda s: s[1]):
        if p in at and a - res[at[p]][2] < SHORT:
            res[at[p]][2] = max(b, res[at[p]][2])
        else:
            at[p] = len(res)
            res.append([p, a, b])
    return res


def sessions(d, days):
    cut = dt.datetime.now() - dt.timedelta(days=days) if days else dt.datetime.min
    active, done, events, last = {}, [], [], None

    def close(when):
        for p, s in active.items():
            done.append((p, s, max(s, when)))
        active.clear()
    for path, date in log_files(d):
        if date and date + dt.timedelta(days=2) < cut:
            continue
        evs, end = log_events(path, date)
        joined = set()
        for t, k, p, x in evs:
            dup = False
            if k == "start":
                close(last or t)
            elif k == "stop":
                close(t)
            elif k == "join":
                dup = p in active
                active.setdefault(p, t)
            elif k == "leave":
                dup = p not in active
                if not dup:
                    done.append((p, active.pop(p), t))
            if k not in ("ready", "pause") and not dup and t >= cut:
                events.append([t.timestamp(), k, p, x])
            last = t
        last = end or last
    online = dict(active)
    if active:
        close(dt.datetime.now() if pid_of(d) else last)
    return ([[p, max(a, cut).timestamp(), b.timestamp()] for p, a, b in joined_up(done) if b > cut and b > a],
            events, sorted(online))


def log_state(d):
    """(players online, natively paused, finished loading) since the last start.
    Minecraft begins a new log file at midnight, so the start may be in an older file."""
    act, paused, ready, evs = [], False, False, []
    for path, date in reversed(log_files(d)[-15:]):
        part = log_events(path, date)[0]
        evs = part + evs
        if any(e[1] == "start" for e in part):
            break
    for _, k, p, _ in evs:
        if k == "join":
            paused = False
            if p not in act:
                act.append(p)
        elif k == "leave" and p in act:
            act.remove(p)
        elif k == "pause":
            paused = True
        elif k == "start":
            act, paused, ready = [], False, False
        elif k == "ready":
            ready = True
    return act, paused, ready


tails = {}


def tail_loop(d, stop):
    path, pos, ino, buf = d / "logs" / "latest.log", None, None, b""
    while not stop.is_set():
        try:
            st = path.stat()
            if ino is not None and (st.st_ino != ino or st.st_size < pos):
                pos, buf = 0, b""
                send({"event": "log", "server": d.name, "lines": [], "reset": True})
            if pos is None:
                pos = st.st_size
            ino = st.st_ino
            if st.st_size > pos:
                with open(path, "rb") as f:
                    f.seek(pos)
                    buf += f.read(262144)
                    pos = f.tell()
                *lines, buf = buf.split(b"\n")
                lines = [COLOR.sub("", x.decode("utf-8", "replace").rstrip()) for x in lines]
                if time.time() < quiet.get(d, 0):        # answers to our own questions, not to the person's
                    lines = [x for x in lines if not ANSWER.search(x)]
                if lines:
                    send({"event": "log", "server": d.name, "lines": lines})
        except OSError:
            pass
        stop.wait(0.4)


# ---------------------------------------------------------------- players and where they are
# Paper 26.3 puts "System chat: " before every answer
ANSWER = re.compile(r"\]: (?:System chat: )?(?:(.*\S) has the following entity data: (.*)|Found no elements matching .*|No entity was found)$")
quiet, ask_lock = {}, threading.Lock()


def ask(d, commands, enough, wait=4):
    """Type commands into the console and read what the log says next, until enough(lines) or the time is up."""
    path, lines, buf = d / "logs/latest.log", [], b""
    with ask_lock:
        st = path.stat()
        pos, ino = st.st_size, st.st_ino
        quiet[d] = time.time() + wait + 2
        try:
            for c in commands:
                console(d, c)
            end = time.time() + wait
            while time.time() < end and not enough(lines):
                time.sleep(0.05)
                st = path.stat()
                if st.st_ino != ino:                     # midnight: the game began a new log
                    pos, ino, buf = 0, st.st_ino, b""
                with open(path, "rb") as f:
                    f.seek(pos)
                    buf += f.read()
                    pos = f.tell()
                *new, buf = buf.split(b"\n")
                lines += [COLOR.sub("", x.decode("utf-8", "replace").rstrip()) for x in new]
        finally:
            quiet[d] = time.time() + 1.5                 # the live console looks at the log every 0.4 s
    return lines


SNBT = re.compile(r"""\s*(?:([{}\[\]:,;])|"((?:[^"\\]|\\.)*)"|'((?:[^'\\]|\\.)*)'|([^\s{}\[\]:,;"']+))""")


def snbt(text):
    """Minecraft's text form of its data, as Python values."""
    toks = []
    for m in SNBT.finditer(text):
        if m[1]:
            toks.append((m[1], None))
        else:
            q = m[2] if m[2] is not None else m[3]
            toks.append(("s", m[4]) if q is None else ("q", re.sub(r"\\(.)", r"\1", q)))
    toks.append(("", None))
    i = 0

    def value():
        nonlocal i
        t, v = toks[i]
        i += 1
        if t == "{":
            r = {}
            while toks[i][0] in ("s", "q"):
                k = toks[i][1]
                i += 2
                r[k] = value()
                i += toks[i][0] == ","
            i += 1
            return r
        if t == "[":
            r = []
            if toks[i][0] == "s" and toks[i + 1][0] == ";":
                i += 2
            while toks[i][0] not in ("]", ""):
                r.append(value())
                i += toks[i][0] == ","
            i += 1
            return r
        if t == "s":
            n = re.fullmatch(r"([-+]?[\d.]+(?:[eE][-+]?\d+)?)[bBsSlLfFdD]?", v)
            try:
                return v if not n else float(n[1]) if re.search(r"[.eE]", n[1]) else int(n[1])
            except ValueError:
                return v
        return v if t == "q" else None
    return value()


def has_players(d):
    """Names of the players online. Empty for a paused server, which must not be disturbed."""
    pid = pid_of(d)
    if not pid or is_frozen(pid):
        return []
    names, native, ready = log_state(d)
    return names if ready and not native else []


def region_dir(d, dim):
    """The folder with the map files of a dimension such as minecraft:the_nether, or None."""
    m = re.fullmatch(r"([a-z0-9_.-]+):([a-z0-9_./-]+)", str(dim))
    if not m or ".." in dim:
        return None
    lvl = level_name(d)
    w = d / lvl
    c = [w / "dimensions" / m[1] / m[2]]                 # since 26.1
    if dim == "minecraft:overworld":
        c += [w]
    elif dim == "minecraft:the_nether":
        c += [d / (lvl + "_nether") / "DIM-1", w / "DIM-1"]
    elif dim == "minecraft:the_end":
        c += [d / (lvl + "_the_end") / "DIM1", w / "DIM1"]
    else:                                                # a world made by a plugin
        for p in d.iterdir():
            if p.name.lower() == m[2] and p.is_dir():
                c += [p, p / "DIM-1", p / "DIM1"]
    return next((str(p / "region") for p in c if (p / "region").is_dir()), None)


def whose(shown, names):
    """The player in a name as the game shows it, which may have a team prefix or suffix."""
    return next((n for n in sorted(names, key=len, reverse=True)
                 if re.search(rf"(?<![A-Za-z0-9_.]){re.escape(n)}(?![A-Za-z0-9_])", shown)), None)


def positions(name):
    d = server_dir(name)
    names = has_players(d)
    res = {n: {"name": n} for n in names}
    if names:
        found = lambda ls: [m for m in map(ANSWER.search, ls) if m and m[1]]
        for m in found(ask(d, ["execute as @a run data get entity @s Pos",
                               "execute as @a run data get entity @s Dimension"],
                           lambda ls: len(found(ls)) >= 2 * len(names))):
            p, v = res.get(whose(m[1], names)), snbt(m[2])
            if p is None:
                continue
            if isinstance(v, list) and len(v) == 3 and all(isinstance(x, (int, float)) for x in v):
                p["pos"] = v
            elif isinstance(v, str):
                p["dim"], p["dir"] = v, region_dir(d, v)
    return {"players": [p for p in res.values() if "pos" in p and "dim" in p], "online": len(names), "now": time.time()}


def text_of(c):
    """Plain text of a name given to an item, in any of the forms used since 1.16."""
    if isinstance(c, str) and c[:1] in '{["':
        try:
            c = json.loads(c)
        except ValueError:
            pass
    if isinstance(c, list):
        return "".join(map(text_of, c))
    if isinstance(c, dict):
        return str(c.get("text", c.get("", c.get("translate", "")))) + text_of(c.get("extra", []))
    return COLOR.sub("", str(c))


def item(x, slot):
    old, new = x.get("tag") or {}, x.get("components") or {}
    short = lambda s: str(s).split(":")[-1]
    part = lambda k: new.get("minecraft:" + k)
    ench = part("enchantments") or part("stored_enchantments") or {}
    ench = {short(k): v for k, v in (ench.get("levels") or ench).items() if isinstance(v, int)}
    for e in old.get("Enchantments") or old.get("StoredEnchantments") or []:
        ench[short(e.get("id"))] = e.get("lvl")
    show = old.get("display") or {}
    called = part("custom_name") or show.get("Name")
    potion, color = part("potion_contents") or old.get("Potion"), part("dyed_color")
    if isinstance(potion, dict):
        color = potion.get("custom_color", color)
        potion = potion.get("potion")
    if isinstance(color, dict):                          # before 1.21.5
        color = color.get("rgb")
    if color is None:
        color = old.get("CustomPotionColor", show.get("color"))
    res = {"slot": slot, "id": short(x.get("id")), "count": x.get("count", x.get("Count", 1)),
           "name": text_of(called) if called else "", "ench": ench, "potion": short(potion or ""), "color": color,
           "damage": part("damage") or old.get("Damage") or 0, "wear": part("max_damage")}
    # what is in a shulker box or a bundle, which can hold more bundles
    box = [(i.get("slot"), i.get("item")) for i in part("container") or [] if isinstance(i, dict)] \
        + list(enumerate(part("bundle_contents") or old.get("Items") or [])) \
        + [(i.get("Slot"), i) for i in (old.get("BlockEntityTag") or {}).get("Items") or [] if isinstance(i, dict)]
    res["inside"] = [item(i, k) for k, i in box if isinstance(i, dict) and i.get("id")]
    return res


ARMOR = {100: "feet", 101: "legs", 102: "chest", 103: "head", -106: "offhand"}


def inventory(name, player):
    d = server_dir(name)
    if player not in has_players(d):
        raise Err(f"{player} is not online")
    keys = ["Health", "foodLevel", "XpLevel", "Inventory", "equipment"]
    found = lambda ls: [m for m in map(ANSWER.search, ls) if m]
    got = found(ask(d, [f'data get entity @a[name="{player}",limit=1] {k}' for k in keys],
                    lambda ls: len(found(ls)) >= len(keys)))
    if len(got) < len(keys) or not got[3][1]:
        raise Err("The server did not answer in time")
    v = {k: snbt(m[2]) if m[1] else None for k, m in zip(keys, got)}
    items = [item(x, ARMOR.get(x.get("Slot"), x.get("Slot"))) for x in v["Inventory"] if isinstance(x, dict)]
    items += [item(x, k) for k, x in (v["equipment"] or {}).items() if x]         # since 1.21.5
    return {"health": v["Health"], "food": v["foodLevel"], "level": v["XpLevel"], "items": items}


def world_save(name, dir):
    """Have the game write the world to disk, so the map shows it as it is now. dir: the player's map files."""
    d, folder = server_dir(name), Path(dir).resolve()
    if d not in folder.parents:
        raise Err("That is not a folder of this server")
    if not has_players(d):
        raise Err("Nobody is online")
    done = lambda ls: any(re.search(r"\]: (?:System chat: )?Saved the (?:game|world)", x) for x in ls)
    if not done(ask(d, ["save-all"], done, 30)):
        raise Err("The server did not finish saving in time")
    before, still, end = None, 0, time.time() + 12       # the files are written after the message, a few at a time
    while still < 4 and time.time() < end:
        time.sleep(0.4)
        state = [(p.name, p.stat().st_mtime_ns, p.stat().st_size) for p in folder.glob("*.mca")]
        still = still + 1 if state == before else 0
        before = state


# ---------------------------------------------------------------- jobs
jobs, jobs_lock = {}, threading.Lock()
switch_lock = threading.Lock()


class Job:
    def __init__(self, title, server):
        self.info = {"id": uuid.uuid4().hex[:8], "title": title, "server": server,
                     "text": "", "progress": None, "state": "running"}

    def say(self, text, progress=None):
        self.info.update(text=text, progress=progress)
        send({"event": "job", **self.info})


def job(title, server, fn):
    with jobs_lock:
        for j in jobs.values():
            if j.info["state"] == "running" and (server is None or j.info["server"] in (server, None)):
                raise Err(f"Wait until this finishes: {j.info['title']}")
        j = Job(title, server)
        jobs[j.info["id"]] = j

    def run():
        try:
            done = fn(j)
            j.info.update(state="done")
            j.say(done or "Done", 1)
        except Err as e:
            j.info.update(state="error")
            j.say(str(e))
        except Exception as e:
            j.info.update(state="error")
            j.say(f"{type(e).__name__}: {e}")
        finally:
            with jobs_lock:
                jobs.pop(j.info["id"], None)
    j.say("Starting")
    threading.Thread(target=run).start()     # not a daemon: finishes even if the app closes
    return j.info["id"]


class Busy:
    """Same lock file as reset.sh and idle.py: the watcher leaves the server alone."""
    def __init__(self, d):
        self.path = d / ".reset.lock"

    def __enter__(self):
        try:
            other = int(self.path.read_text())
            os.kill(other, 0)
            if other != os.getpid():
                raise Err("Another reset or backup of this server is still running")
        except (OSError, ValueError):
            pass
        self.path.write_text(str(os.getpid()))

    def __exit__(self, *a):
        self.path.unlink(missing_ok=True)


# ---------------------------------------------------------------- start / stop
def jars(d):
    return sorted(p.name for p in d.glob("*.jar") if p.name.startswith("paper"))


def jar_of(d):
    js = jars(d)
    want = conf_get().get("jars", {}).get(d.name)
    if want in js:
        return want
    if not js:
        raise Err(f"There is no paper-….jar in {d.name}")
    if len(js) > 1:
        raise Err(f"{d.name} has several Paper versions. Choose one in its settings")
    return js[0]


def utf8_start(d):
    """Add the UTF-8 setting to an existing start.sh and keep the rest of it, such as a changed -Xmx."""
    s = d / "start.sh"
    try:
        text = s.read_text(encoding="utf-8")
        if text.startswith("#!") and "LC_ALL" not in text:
            first, _, rest = text.partition("\n")
            write_atomic(s, f"{first}\nexport LC_ALL=C.UTF-8   # keeps Cyrillic readable\n{rest}")
    except (OSError, ValueError):
        pass


def ensure_scripts(d):
    s = d / "start.sh"
    if not s.exists() or "DETACHED" not in s.read_text(errors="replace"):
        if s.exists():
            s.rename(d / "start.sh.old")
        s.write_text(BUNDLE["start"])
    s.chmod(0o755)
    utf8_start(d)
    w = SCRIPTS / "idle.py"
    if not w.exists():
        SCRIPTS.mkdir(exist_ok=True)
        w.write_text(BUNDLE["idle"])
        w.chmod(0o755)


def watcher_stop():
    pid, _ = watcher()
    if pid:
        os.kill(pid, signal.SIGTERM)
        for _ in range(50):
            if watcher()[0] != pid:
                return
            time.sleep(0.1)
        raise Err("The sleep watcher did not stop")


def clean_env(**kw):
    e = {k: v for k, v in os.environ.items() if k != "STY"}
    e.update(kw)
    return e


def watcher_start(d):
    ensure_scripts(d)
    subprocess.run(["screen", "-dmS", "idle", str(SCRIPTS / "idle.py"), str(d), jar_of(d)],
                   env=clean_env(), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
    for _ in range(30):
        if watcher()[1] == d:
            return
        time.sleep(0.1)
    raise Err("The sleep watcher did not start. Run it in the terminal to see why: ~/scripts/idle.py " + str(d))


def stop_server(d, j, force=False):
    pid = pid_of(d)
    if not pid:
        return False
    j.say(f"Stopping {d.name} and saving its world")
    resume(pid)
    if force:
        os.kill(pid, signal.SIGTERM)
    else:
        console(d, "stop")
    for i in range(180):
        if pid_of(d) != pid:
            return True
        time.sleep(0.5)
        if force and i == 60:
            os.kill(pid, signal.SIGKILL)
    raise Err(f"{d.name} did not stop in 90 seconds. Nothing else was changed")


def start_server(d, j):
    ensure_scripts(d)
    jar = jar_of(d)
    j.say(f"Starting {d.name}")
    port = int(props_read(d).get("server-port") or 25565)
    r = subprocess.run(["./start.sh", jar], cwd=d, env=clean_env(DETACHED="1"), stdin=subprocess.DEVNULL,
                       capture_output=True, text=True, errors="replace")
    for _ in range(20):
        if pid_of(d):
            break
        time.sleep(0.25)
    else:
        raise Err(f"{d.name} did not start. {r.stdout.strip()}")
    time.sleep(1.5)                          # by now the sleep watcher has let go of the port
    for i in range(480):
        if not pid_of(d):
            raise Err(f"{d.name} stopped while loading. Its console shows the reason")
        if ping(port) or (i > 60 and log_state(d)[2]):      # the second: status is turned off
            return
        if i % 4 == 0:
            j.say(f"{d.name} is loading ({i // 2} s)")
        time.sleep(0.5)
    raise Err(f"{d.name} is still loading after 4 minutes. Check its console")


# ---------------------------------------------------------------- delayed stop
# A countdown lives in a file and its thread checks that file, so it goes on after the app closes,
# and the next copy of the app can show it and cancel it.
STOPS = DATA / "stops"
WARN_AT = (3600, 1800, 600, 300, 60, 30, 10)     # seconds before the stop
WARN_IN = {                                      # by game language; {} is the time
    "en": ("The server will stop in {}.", "The stop was cancelled. The server keeps running."),
    "uk": ("Сервер зупиниться через {}.", "Зупинку скасовано. Сервер працює далі."),
    "ru": ("Сервер остановится через {}.", "Остановка отменена. Сервер работает дальше."),
    "pl": ("Serwer zatrzyma się za {}.", "Zatrzymanie anulowane. Serwer działa dalej."),
}
UNITS = {                                        # after 1, after 2 to 4, after 5 and more
    "en": (("hour", "hours", "hours"), ("minute", "minutes", "minutes"), ("second", "seconds", "seconds")),
    "uk": (("годину", "години", "годин"), ("хвилину", "хвилини", "хвилин"), ("секунду", "секунди", "секунд")),
    "ru": (("час", "часа", "часов"), ("минуту", "минуты", "минут"), ("секунду", "секунды", "секунд")),
    "pl": (("godzinę", "godziny", "godzin"), ("minutę", "minuty", "minut"), ("sekundę", "sekundy", "sekund")),
}
LANG_FILE = HOME / ".mc-idle-langs.json"         # idle.py notes there which language each player's game uses
stop_threads = []


def time_words(lang, seconds):
    size, unit = next((s, u) for s, u in ((3600, 0), (60, 1), (1, 2)) if seconds % s == 0)
    n = seconds // size
    one = n == 1 if lang in ("en", "pl") else n % 10 == 1 and n % 100 != 11
    few = 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14
    return f"{n} {UNITS[lang][unit][0 if one else 1 if few else 2]}"


def tell_players(d, seconds=None):
    """Tell everyone online that the server stops in so many seconds, or that it does not stop after all."""
    names = has_players(d)
    known, groups = read_json(LANG_FILE, {}), {}
    for n in names:
        lang = str(known.get("name:" + n.lower(), "")).split("_")[0]
        groups.setdefault((lang,) if lang in WARN_IN else ("uk", "en"), []).append(n)
    for langs, who in groups.items():
        text = "\n".join(WARN_IN[x][1] if seconds is None else WARN_IN[x][0].format(time_words(x, seconds))
                         for x in langs)
        line = json.dumps({"text": text, "color": "gold"})     # plain ASCII, so it is readable on every server
        for n in ["@a"] if len(groups) == 1 else who:
            console(d, f"minecraft:tellraw {n} {line}")


def stop_plan(d):
    """The countdown of this server, or None. One whose process is gone (laptop restarted) does not count."""
    p = read_json(STOPS / (d.name + ".json"), None)
    try:
        if p and Path(f"/proc/{p['pid']}/stat").read_text().rsplit(")", 1)[1].split()[19] == p["born"]:
            return p
    except (OSError, KeyError, IndexError):
        pass
    return None


def stop_forget(d):
    (STOPS / (d.name + ".json")).unlink(missing_ok=True)


def stop_later(name, minutes, off=False):
    d = server_dir(name)
    if not isinstance(minutes, int) or not 1 <= minutes <= 720:
        raise Err("Choose between 1 minute and 12 hours")
    if not pid_of(d):
        raise Err("The server is not running")
    tell_players(d, minutes * 60)
    plan = {"id": uuid.uuid4().hex[:8], "at": time.time() + minutes * 60, "off": bool(off), "pid": os.getpid(),
            "born": Path("/proc/self/stat").read_text().rsplit(")", 1)[1].split()[19]}
    STOPS.mkdir(parents=True, exist_ok=True)
    write_atomic(STOPS / (d.name + ".json"), json.dumps(plan))
    stop_threads[:] = [t for t in stop_threads if t.is_alive()]
    t = threading.Thread(target=stop_wait, args=(d, plan, minutes * 60))
    stop_threads.append(t)
    t.start()


def stop_wait(d, plan, last):
    current = lambda: (stop_plan(d) or {}).get("id") == plan["id"]
    while (left := plan["at"] - time.time()) > 0:
        if not current():
            return
        due = [x for x in WARN_AT if left <= x < last]
        if due:
            last = min(due)
            try:
                tell_players(d, last)
            except (Err, OSError):
                pass                                 # the stop itself reports a console that does not work
        time.sleep(min(0.5, max(left, 0.01)))
    while current():
        if not pid_of(d) and not plan["off"] and not locked(d):
            return stop_forget(d)                    # it fell asleep by itself in the meantime
        try:
            if not locked(d):
                return do_stop(d.name, plan["off"])
        except Err:
            pass                                     # a backup or a restart is running: right after it
        time.sleep(1)


def locked(d):
    """True while a reset, restart or backup of this server runs, also one started by another copy of the app."""
    try:
        os.kill(int((d / ".reset.lock").read_text()), 0)
        return True
    except (OSError, ValueError):
        return False


def stop_cancel(name):
    d = server_dir(name)
    if not stop_plan(d):
        raise Err(f"{name} has no planned stop any more")
    stop_forget(d)
    tell_players(d)


def do_start(name):
    d = server_dir(name)
    jar_of(d)

    def run(j):
        with switch_lock:
            if pid_of(d):
                raise Err(f"{name} is already running")
            watcher_stop()
            stop_forget(d)
            for other in java_servers():
                stop_forget(other)
                stop_server(other, j)
            start_server(d, j)
            watcher_start(d)
        return f"{name} is running"
    return job(f"Start {name}", None, run)


def do_stop(name, off=False, force=False):
    d = server_dir(name)

    def run(j):
        with switch_lock:
            stop_forget(d)
            if off and watcher()[1] == d:
                watcher_stop()
            stop_server(d, j, force)
        return f"{name} is off" if off else f"{name} stopped"
    return job(f"Stop {name}", name, run)


def do_restart(name):
    d = server_dir(name)

    def run(j):
        with switch_lock, Busy(d):
            stop_server(d, j)
            start_server(d, j)
        return f"{name} restarted"
    return job(f"Restart {name}", name, run)


def do_sleep(name):
    """Let players wake this server: the watcher holds the port."""
    d = server_dir(name)
    jar_of(d)

    def run(j):
        with switch_lock:
            for other in java_servers():
                if other != d:
                    raise Err(f"{other.name} is running. Stop it first")
            watcher_stop()
            watcher_start(d)
        return f"{name} starts when someone joins"
    return job(f"Prepare {name}", name, run)


# ---------------------------------------------------------------- boot
def cron_lines():
    r = subprocess.run(["crontab", "-l"], capture_output=True, text=True)
    return r.stdout.splitlines() if r.returncode == 0 else []


def boot_server():
    for line in cron_lines():
        if line.startswith("@reboot") and "idle.py" in line:
            args = line.split("idle.py", 1)[1].split()
            if args:
                return Path(args[0].strip("\"'").replace("$HOME", str(HOME)).replace("~", str(HOME))).name
    return None


def set_boot(name):
    lines = [x for x in cron_lines() if "idle.py" not in x]
    if name:
        d = server_dir(name)
        ensure_scripts(d)
        lines.append(f"@reboot screen -dmS idle $HOME/scripts/idle.py $HOME/{d.name} {jar_of(d)}")
    r = subprocess.run(["crontab", "-"], input="\n".join(lines) + "\n", capture_output=True, text=True)
    if r.returncode:
        raise Err("Could not save the boot setting: " + r.stderr.strip())


# ---------------------------------------------------------------- status
cpu_prev = None


POWER = Path(os.environ.get("MCPANEL_POWER", "/sys/class/power_supply"))
BAT_LOG = DATA / "battery.json"         # how the charge moves, kept so that a new connection does not start over
bat_lock, bat_seen = threading.Lock(), collections.deque()      # (time, watts) since the state last changed
bat_state, bat_settled = None, 0


def charge_speed(now, state, energy, unit, known):
    """Remembers how fast the charge moves. Returns the speed per hour, and whether it moved at all.
    Many laptops do not say how many watts they use, and some only change the charge every few minutes."""
    try:
        boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    except OSError:
        boot = ""
    log = read_json(BAT_LOG, {})
    if not isinstance(log, dict) or log.get("unit") != unit:
        log = {"unit": unit, "speeds": {}, "seen": []}
    seen, speeds, was = log["seen"], log["speeds"], json.dumps(log)
    if log.get("state") != state or log.get("boot") != boot or seen and not 0 <= now - seen[-1][0] < 1800 \
            or seen and (energy > seen[-1][1]) == (state == "discharging") and energy != seen[-1][1]:
        seen.clear()                                 # another run: do not measure across it
    log.update(state=state, boot=boot)
    if not seen or energy != seen[-1][1] and now - seen[-1][0] >= 20:
        seen.append([now, energy])
    while len(seen) > 3 and seen[1][0] < now - 1800:
        del seen[1]
    # the first entry is not a moment when the charge changed, so measure from the second
    speed = known
    if not speed and len(seen) > 2 and seen[-1][0] - seen[1][0] >= 120:
        speed = abs(seen[-1][1] - seen[1][1]) / (seen[-1][0] - seen[1][0]) * 3600
    old = speeds.get(state, 0)
    if speed and abs(speed - old) > old * .05:
        speeds[state] = speed
    if json.dumps(log) != was and (not known or speeds.get(state) != old):
        try:
            write_atomic(BAT_LOG, json.dumps(log))
        except OSError:
            pass                                     # a full disk must not hide the battery
    return speed or old, len(seen) > 1


def battery(now=None):
    """Charge, whether it charges, and the time left at the average use of the last five minutes."""
    global bat_state, bat_settled
    now = time.time() if now is None else now
    level = energy = full = watts = 0
    states, plugged, limit, cells = set(), False, 100, 0
    for d in sorted(POWER.glob("*")):
        def num(*names):
            for n in names:
                try:
                    return abs(int((d / n).read_text())) / 1e6
                except (OSError, ValueError):
                    pass
            return None

        def text(n):
            try:
                return (d / n).read_text().strip()
            except OSError:
                return ""
        if text("scope") == "Device":                # a wireless mouse or keyboard
            continue
        if text("type") != "Battery":
            plugged = plugged or text("online") == "1"
            continue
        pct = num("capacity")
        if pct is None:
            continue
        pct *= 1e6
        cells, level = cells + 1, level + pct
        states.add(text("status"))
        volts = num("voltage_min_design", "voltage_now") or 1
        e, f, w = num("energy_now"), num("energy_full"), num("power_now")
        if e is None or not f:
            e, f = num("charge_now"), num("charge_full")
            e, f = (e * volts, f * volts) if e is not None and f else (None, None)
        if w is None:
            w = num("current_now")
            w = w * volts if w is not None else None
        if e is None:
            energy = None                            # only a percentage: no watt-hours to divide
        elif energy is not None:
            energy, full = energy + e, full + f
        watts += w or 0
        end = num("charge_control_end_threshold")
        if end and 0 < end * 1e6 < 100:
            limit = min(limit, round(end * 1e6))
    if not cells:
        return None
    level = level / cells if energy is None or not full else energy / full * 100 if cells > 1 else level
    level = max(0, min(100, level))
    if "Discharging" in states:
        state = "discharging"
    elif "Charging" in states:
        state = "charging"
    elif states == {"Full"}:
        state = "full"
    else:                                            # "Not charging" or "Unknown"
        state = "idle" if plugged or "Not charging" in states else "discharging"
    if energy is None:
        energy, full, watts = level, 100, 0          # count in percent instead
        real = False
    else:
        real = True
    with bat_lock:
        if state != bat_state:
            # the reading can lag behind the plug, so wait a little after a change seen while running
            bat_settled = now + 20 if bat_state else now
            bat_state = state
            bat_seen.clear()
        rate = 0
        if now >= bat_settled:
            # a running laptop never uses less than half a watt: such a reading is no reading
            bat_seen.append((now, watts if watts >= .5 or state == "charging" else 0))
            while bat_seen[0][0] < now - 300:
                bat_seen.popleft()
            use = [w for _, w in bat_seen if w]
            rate = known = sum(use) / len(use) if use else 0
            if state in ("charging", "discharging"):
                rate, moved = charge_speed(now, state, energy, "Wh" if real else "%", known)
                if state == "discharging" and plugged and not known and not moved:
                    state = "idle"                   # some laptops say "Discharging" while the charger only holds the charge
    left = None
    if limit <= level:
        limit = 100
    if rate and state in ("charging", "discharging"):
        left = (max(0, full * limit / 100 - energy) if state == "charging" else energy) / rate * 3600
        if left > 7 * 86400:
            left = None
    return {"level": round(level), "state": state, "plugged": plugged, "limit": limit, "left": left,
            "watts": rate if real and rate and left is not None else None}


def system():
    global cpu_prev
    f = [int(x) for x in Path("/proc/stat").read_text().split("\n", 1)[0].split()[1:9]]
    now = (sum(f), f[3] + f[4])
    cpu = None
    if cpu_prev and now[0] > cpu_prev[0]:
        cpu = 1 - (now[1] - cpu_prev[1]) / (now[0] - cpu_prev[0])
    cpu_prev = now
    mem = {x.split(":")[0]: int(x.split()[1]) * 1024 for x in Path("/proc/meminfo").read_text().splitlines()}
    disk = shutil.disk_usage(HOME)
    temps = []
    for h in Path("/sys/class/hwmon").glob("hwmon*"):
        try:
            if (h / "name").read_text().strip() in ("k10temp", "coretemp", "zenpower"):
                temps.append(int((h / "temp1_input").read_text()) / 1000)
        except (OSError, ValueError):
            pass
    return {"cpu": cpu, "mem": 1 - mem["MemAvailable"] / mem["MemTotal"], "memTotal": mem["MemTotal"],
            "disk": disk.used / disk.total, "diskFree": disk.free, "temp": max(temps, default=None),
            "battery": battery(), "uptime": float(Path("/proc/uptime").read_text().split()[0]),
            "host": socket.gethostname()}


def status():
    run, (wpid, wdir), boot = java_servers(), watcher(), boot_server()
    servers = []
    for sp in sorted(HOME.glob("*/server.properties")):
        d = sp.parent.resolve()
        if not NAME_OK.match(sp.parent.name):
            continue
        pr = props_read(d)
        js = jars(d)
        want = conf_get().get("jars", {}).get(d.name)
        jar = want if want in js else (js[0] if js else None)
        m = re.match(r"paper-([\d.]+)", jar or "")
        s = {"name": d.name, "jar": jar, "jars": js, "version": m[1] if m else None,
             "port": pr.get("server-port") or "25565", "level": pr.get("level-name") or "world",
             "watched": wdir == d, "boot": boot == d.name, "players": [], "online": 0,
             "max": int(pr["max-players"]) if pr.get("max-players", "").isdigit() else 20}
        plan = stop_plan(d)
        if plan and (plan["off"] or run.get(d)):
            s["stopping"] = {"id": plan["id"], "off": plan["off"], "left": max(0, plan["at"] - time.time())}
        try:
            s["last"] = (d / "logs/latest.log").stat().st_mtime
        except OSError:
            s["last"] = max((p.stat().st_mtime for p in d.glob("logs/*.log.gz")), default=None)
        pid = run.get(d)
        if pid:
            s["uptime"] = proc_uptime(pid)
            s["ascii"] = ascii_only(d, pid)
            players, native, ready = log_state(d)
            if is_frozen(pid):
                s["state"] = "paused"            # never ping it: that would wake it
            else:
                p = ping(int(s["port"])) if ready else None
                if p:
                    s.update(state="paused" if native and not p["online"] else "running",
                             online=p["online"], max=p["max"], players=players if p["online"] else [])
                else:
                    s["state"] = "running" if ready and s["uptime"] > 300 else "starting"
        else:
            s["state"] = "sleeping" if s["watched"] else "off"
        servers.append(s)
    return {"servers": servers, "system": system(), "jobs": [j.info for j in list(jobs.values())],
            "home": str(HOME)}


# ---------------------------------------------------------------- notifications on the phone and the PC
# A copy of this file stays on the laptop and runs as "agent.py notify". It watches the servers without ever
# connecting to them, and sends through Google's Firebase, which can wake a sleeping phone. The text is
# encrypted with a key that only the laptop and the phone have.
# The PC needs no Google: it keeps a connection open and reads the news file as it grows (notify.go).
PUSH, PUSH_CODE, PUSH_LOCK = DATA / "push.json", DATA / "agent.py", DATA / "notify.lock"
PC, NEWS = DATA / "pc-notify", DATA / "news.jsonl"
KINDS = ("paused", "sleep", "woke", "battery", "charger", "plugged")
FCM = os.environ.get("MCPANEL_FCM", "https://fcm.googleapis.com")
FCM_TOKEN = os.environ.get("MCPANEL_FCM_TOKEN", "https://oauth2.googleapis.com/token")
push_lock = threading.Lock()


def push_conf():
    return read_json(PUSH, {})


def push_save(c):
    PUSH.touch(mode=0o600)
    write_atomic(PUSH, json.dumps(c))


def b64u(b):
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def der(b, i=0):
    """One DER element at i: (its content, where the next one begins)."""
    n, i = b[i + 1], i + 2
    if n & 128:
        k = n & 127
        n, i = int.from_bytes(b[i:i + k], "big"), i + k
    return b[i:i + n], i + n


def rsa_key(pem):
    """(modulus, private exponent) of a PKCS#8 key, the form Google hands out."""
    b, _ = der(base64.b64decode("".join(x for x in pem.split("\n") if x and "-----" not in x)))
    _, i = der(b)
    _, i = der(b, i)
    b, _ = der(der(b, i)[0])
    nums, i = [], 0
    while len(nums) < 4:
        n, i = der(b, i)
        nums.append(int.from_bytes(n, "big"))
    return nums[1], nums[3]


def rs256(pem, data):
    n, d = rsa_key(pem)
    size = (n.bit_length() + 7) // 8
    tail = bytes.fromhex("3031300d060960864801650304020105000420") + hashlib.sha256(data).digest()
    return pow(int.from_bytes(b"\0\1" + b"\xff" * (size - len(tail) - 3) + b"\0" + tail, "big"), d, n).to_bytes(size, "big")


def seal(key, text):
    """Nonce, text XOR HMAC(nonce, counter), and an HMAC over both. The app's Seal.java opens it."""
    mac = lambda k, m: hmac.new(k, m, hashlib.sha256).digest()
    enc, auth, nonce, data = mac(key, b"encrypt"), mac(key, b"authenticate"), os.urandom(16), text.encode()
    pad = b"".join(mac(enc, nonce + i.to_bytes(4, "big")) for i in range(len(data) // 32 + 1))
    out = nonce + bytes(x ^ y for x, y in zip(data, pad))
    return base64.b64encode(out + mac(auth, out)).decode()


def web(url, body, headers):
    with urllib.request.urlopen(urllib.request.Request(url, body, headers), timeout=20) as r:
        return json.loads(r.read())


push_token = [None, 0, ""]


def push_auth(acc):
    if push_token[2] != acc["client_email"] or time.time() > push_token[1]:
        now = int(time.time())
        part = lambda x: b64u(json.dumps(x).encode())
        jwt = part({"alg": "RS256", "typ": "JWT"}) + "." + part({
            "iss": acc["client_email"], "scope": "https://www.googleapis.com/auth/firebase.messaging",
            "aud": "https://oauth2.googleapis.com/token", "iat": now, "exp": now + 3600})
        jwt += "." + b64u(rs256(acc["private_key"], jwt.encode()))
        t = web(FCM_TOKEN, urllib.parse.urlencode({"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                                                   "assertion": jwt}).encode(), {})
        push_token[:] = [t["access_token"], now + min(3000, t.get("expires_in", 3600) - 300), acc["client_email"]]
    return push_token[0]


def push_send(msg):
    """Send to every phone. Raises OSError without internet; forgets phones where the app is gone."""
    c = push_conf()
    if not c.get("devices"):
        return 0
    head = {"Authorization": "Bearer " + push_auth(c["account"]), "Content-Type": "application/json"}
    body, sent, gone = seal(base64.b64decode(c["key"]), json.dumps(msg)), 0, []
    for token in c["devices"]:
        try:
            web(f"{FCM}/v1/projects/{c['account']['project_id']}/messages:send", json.dumps({"message": {
                "token": token, "data": {"m": body}, "android": {"priority": "HIGH", "ttl": "3600s"}}}).encode(), head)
            sent += 1
        except urllib.error.HTTPError as e:
            if e.code == 404:                        # UNREGISTERED: the app was removed or got a new address
                gone.append(token)
            elif e.code != 400:
                raise
    if gone:
        with push_lock:
            c = push_conf()
            c["devices"] = {t: n for t, n in c.get("devices", {}).items() if t not in gone}
            push_save(c)
    return sent


def push_get():
    c = push_conf()
    if not c.get("account"):
        return {"ready": False}
    return {"ready": True, "app": c["app"], "key": c["key"], "project": c["account"]["project_id"],
            "kinds": {k: c.get("kinds", {}).get(k, True) for k in KINDS}, "devices": len(c.get("devices", {}))}


def push_setup(paths):
    """Take the two files from the Firebase website, in any order."""
    acc = app = None
    for p in paths:
        p = Path(p)
        if p.parent != TMP:
            raise Err("Invalid file")
        f = read_json(p, {})
        p.unlink(missing_ok=True)
        if not isinstance(f, dict):
            continue
        if f.get("type") == "service_account" and f.get("private_key") and f.get("client_email"):
            acc = {k: f.get(k) for k in ("project_id", "client_email", "private_key")}
        for cl in f.get("client") or []:
            info = cl.get("client_info", {})
            if info.get("android_client_info", {}).get("package_name") == "app.serverpanel":
                app = {"appId": info["mobilesdk_app_id"], "apiKey": cl["api_key"][0]["current_key"],
                       "projectId": f["project_info"]["project_id"], "senderId": f["project_info"]["project_number"]}
        if f.get("client") and not app:
            raise Err("google-services.json is for another app. Add an Android app called app.serverpanel in Firebase")
    if not acc or not app:
        raise Err("These are not the files from Firebase. Choose google-services.json and the private key file"
                  if not (acc or app) else "Choose both files together. " +
                  ("google-services.json" if acc else "The private key file") + " is missing")
    if acc["project_id"] != app["projectId"]:
        raise Err("The two files are from different Firebase projects")
    try:
        rs256(acc["private_key"], b"")
    except (ValueError, IndexError):
        raise Err("The private key file is damaged. Create a new one")
    with push_lock:
        old = push_conf()
        push_save({"account": acc, "app": app, "key": old.get("key") or base64.b64encode(os.urandom(32)).decode(),
                   "kinds": old.get("kinds", {}), "devices": {}})
    notify_start()
    return push_get()


def push_kinds(kinds):
    with push_lock:
        c = push_conf()
        c["kinds"] = {k: bool(kinds.get(k, True)) for k in KINDS}
        push_save(c)


def push_device(token, name="", old=""):
    with push_lock:
        c = push_conf()
        if not c.get("account"):
            raise Err("Notifications are not set up")
        c.setdefault("devices", {}).pop(old, None)
        c["devices"][token] = name
        push_save(c)


def push_test():
    try:
        n = push_send({"kind": "test", "title": "Notifications work", "text": "The laptop can reach this phone.", "at": time.time()})
    except urllib.error.HTTPError as e:
        raise Err(f"Google refused the message ({e.code}): {e.read(300).decode(errors='replace')}")
    except OSError as e:
        raise Err(f"The laptop could not reach Google: {e}")
    if not n:
        raise Err("No phone is registered yet. Open Notifications on the phone, it says there what is missing")


def pc_notify(on):
    """The PC wants the news, or no longer."""
    PC.touch() if on else PC.unlink(missing_ok=True)
    notify_start()


def pc_test():
    news_add({"kind": "test", "server": "", "title": "Notifications work", "text": "The laptop can reach this PC.", "at": time.time()})


def news_add(m):
    line = json.dumps(m) + "\n"
    old = NEWS.read_text(encoding="utf-8").splitlines(True) if NEWS.exists() else []
    if len(old) >= 200:                              # the PC's "tail -F" follows a replaced file, too
        write_atomic(NEWS, "".join(old[-40:]) + line)
    else:
        with open(NEWS, "a", encoding="utf-8") as f:
            f.write(line)


def notify_wanted():
    return PUSH.exists() or PC.exists()


def push_off():
    with push_lock:
        PUSH.unlink(missing_ok=True)
    notify_start()


def notify_running():
    """The watcher holds this lock for as long as it runs."""
    try:
        with open(PUSH_LOCK) as f:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return False
    except FileNotFoundError:
        return False
    except OSError:
        return True


def notify_start():
    """Start the watcher, now and at every laptop start, or remove it when notifications are off."""
    on = notify_wanted()
    src = BUNDLE.get("agent", "")
    same = PUSH_CODE.exists() and PUSH_CODE.read_text(encoding="utf-8") == src
    if on and src and not same:
        write_atomic(PUSH_CODE, src)
    lines, mine = cron_lines(), "@reboot python3 $HOME/.mcpanel/agent.py notify >/dev/null 2>&1 &"
    rest = [x for x in lines if ".mcpanel/agent.py notify" not in x]
    if lines != rest + [mine] * on:
        subprocess.run(["crontab", "-"], input="".join(x + "\n" for x in rest + [mine] * on), capture_output=True, text=True)
    if on and not notify_running():                  # a running one restarts itself when its file changes
        subprocess.Popen([sys.executable, str(PUSH_CODE), "notify"], start_new_session=True, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=clean_env(), cwd=HOME)


class ServerNews:
    """Turns what is seen of one server into the few things worth a notification."""

    def __init__(self):
        self.state = None                            # None until the first look, so a restart says nothing
        self.played = False                          # someone was online since the last "paused"
        self.empty_since = self.paused_at = None

    def look(self, name, state, players, watched, now):
        old, self.state, out = self.state, state, None
        if old is None:
            self.played = bool(players)
            self.paused_at = now if state == "paused" else None
        elif state == "paused" and old != "paused":
            self.paused_at = now if self.paused_at is None else self.paused_at
            if self.played:
                out = ("paused", f"{name} is paused", "Nobody is online. It wakes up when someone joins.")
                self.played = False
        elif state == "sleeping" and old not in ("sleeping", "off"):
            if self.paused_at is not None or self.empty_since is not None and now - self.empty_since > 300:
                out = ("sleep", f"{name} went to sleep", "Nobody was online. It starts again when someone joins.")
            self.paused_at, self.played = None, False
        elif old == "sleeping" and state in ("starting", "running") and watched:
            out = ("woke", f"{name} woke up", "Someone wants to join. It is starting.")
        elif players and self.paused_at is not None:
            out = ("woke", f"{name} woke up", f"{' and '.join(players[:2])}{' and others' if len(players) > 2 else ''} joined.")
        if players:
            self.played, self.paused_at, self.empty_since = True, None, None
        elif self.empty_since is None and state == "running":
            self.empty_since = now
        if state in ("off", "sleeping"):
            self.empty_since = None
        return out


class PowerNews:
    def __init__(self):
        self.on_battery, self.since, self.told, self.low = None, 0, False, 101
        self.back = False                            # the phone knows of running on battery, not yet of the charger

    def look(self, b, now, extra=""):
        if not b:
            return None
        on = b["state"] == "discharging"
        if self.on_battery is None:
            self.on_battery, self.told, self.low = on, on, min([x for x in (30, 15) if b["level"] <= x], default=101) if on else 101
        elif on != self.on_battery:
            self.back = self.told and not on
            self.on_battery, self.since, self.told, self.low = on, now, False, 101
        if not on:
            if not self.back or now - self.since < 10:   # it can wiggle while being plugged in
                return None
            self.back = False
            return ("plugged", "The charger is plugged in", f"Battery at {b['level']}%{', charging' if b['state'] == 'charging' else ''}.")
        left = f", about {hours(b['left'])} left" if b["left"] else ""
        step = min([x for x in (30, 15) if b["level"] <= x], default=101)
        if step < self.low:
            self.low, self.told = step, True
            return ("battery", f"Laptop battery is at {b['level']}%", f"On battery{left}.{extra}")
        if not self.told and now - self.since >= 40:     # by then the reading has settled
            self.told = True
            return ("charger", "The laptop is on battery", f"The charger is unplugged. Battery at {b['level']}%{left}.")
        return None


def hours(s):
    m = max(1, round(s / 300) * 5 if s >= 600 else round(s / 60))
    return f"{m // 60} h {m % 60} min" if m >= 60 else f"{m} min"


def notify_main():
    lock = open(PUSH_LOCK, "w")
    for i in range(50):
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except OSError:
            time.sleep(0.1)
    else:
        return
    signal.signal(signal.SIGHUP, signal.SIG_IGN)
    mine, news, power, queue, wait = PUSH_CODE.stat().st_mtime_ns, {}, PowerNews(), [], 0
    seen, tick = {}, float(os.environ.get("MCPANEL_TICK", 5))
    while notify_wanted():
        if PUSH_CODE.stat().st_mtime_ns != mine:     # a newer app put a newer copy here
            os.set_inheritable(lock.fileno(), False)
            os.execv(sys.executable, [sys.executable, str(PUSH_CODE), "notify"])
        now, found = time.monotonic(), []
        try:
            run, (_, wdir), up, live = java_servers(), watcher(), [], ""
            for sp in HOME.glob("*/server.properties"):
                d = sp.parent.resolve()
                pid, players = run.get(d), []
                if not pid:
                    state = "sleeping" if wdir == d else "off"
                else:
                    try:
                        st = (d / "logs/latest.log").stat()
                        key = (pid, st.st_ino, st.st_size)
                    except OSError:
                        key = (pid, 0, 0)
                    if seen.get(d, (None,))[0] != key:   # read the log only when it has grown
                        seen[d] = (key, log_state(d))
                    players, native, ready = seen[d][1]
                    state = "paused" if is_frozen(pid) or native and not players else "running" if ready else "starting"
                    live = live or d.name
                    if players:
                        up.append(f" {d.name} is running with {len(players)} player{'s' * (len(players) != 1)}.")
                found.append((d.name, news.setdefault(d, ServerNews()).look(sp.parent.name, state, players, wdir == d, now)))
            found.append((live, power.look(battery(), now, "".join(up))))
        except (OSError, ValueError):
            pass                                     # a server folder changed at this moment
        kinds = push_conf().get("kinds", {})
        for name, n in found:
            if not n:
                continue
            m = {"kind": n[0], "server": name, "title": n[1], "text": n[2], "at": time.time()}
            if PC.exists():
                try:
                    news_add(m)                      # the PC has its own choice of kinds
                except OSError:
                    pass                             # a full disk must not stop the watcher
            if kinds.get(n[0], True):
                queue.append(m)
        queue = [m for m in queue if time.time() - m["at"] < 3600][-10:]
        if queue and now >= wait:
            try:
                push_send(queue[0])
                queue.pop(0)
                continue
            except (OSError, ValueError, KeyError, http.client.HTTPException):
                wait = now + 30                      # no internet: keep it and try again
        time.sleep(tick)


# ---------------------------------------------------------------- worlds
def worlds(name):
    d = server_dir(name)
    lvl, res = level_name(d), []
    names = {p.parent.name for p in d.glob("*/level.dat")}
    for n in sorted(names):
        base = re.sub(r"_(nether|the_end)$", "", n)
        if base != n and base in names:
            continue
        parts = level_parts(d, n)
        res.append({"name": n, "active": n == lvl, "parts": parts,
                    "size": sum(tree_size(d / p) for p in parts),
                    "modified": (d / n / "level.dat").stat().st_mtime})
    if lvl not in [r["name"] for r in res]:
        res.insert(0, {"name": lvl, "active": True, "parts": [], "size": 0, "modified": None})
    return {"worlds": res, "backups": backups(d), "seed": props_read(d).get("level-seed", "")}


def backups(d):
    res = []
    for sub, kind in ((BACKUPS / d.name, "auto"), (BACKUPS / d.name / "saved", "saved")):
        if sub.is_dir():
            res += [{"path": str(p), "file": p.name, "kind": kind, "size": p.stat().st_size,
                     "time": p.stat().st_mtime} for p in sub.glob("*.tar.gz")]
    return sorted(res, key=lambda x: -x["time"])


def pack(d, parts, dest, j, text):
    dest.parent.mkdir(parents=True, exist_ok=True)
    total = sum(tree_size(d / p) for p in parts) or 1
    if free_space() < total + 500_000_000:
        raise Err("Not enough free space on the laptop for a backup")
    part, done, shown = dest.with_name(dest.name + ".part"), 0, 0

    def count(ti):
        nonlocal done, shown
        done += ti.size
        if time.time() - shown > 0.4:
            shown = time.time()
            j.say(text, min(done / total, 0.99))
        return None if ti.name.endswith("session.lock") else ti
    try:
        with tarfile.open(part, "w:gz", compresslevel=3) as t:
            for p in parts:
                t.add(d / p, arcname=p, filter=count)
        os.replace(part, dest)
    except BaseException:
        part.unlink(missing_ok=True)
        raise


def stamp():
    return time.strftime("%Y-%m-%d_%H-%M-%S")


def auto_backup(d, parts, j):
    if parts:
        folder = BACKUPS / d.name
        pack(d, parts, folder / f"{stamp()}.tar.gz", j, "Backing up the current world")
        for old in sorted(folder.glob("*.tar.gz"), key=lambda p: -p.stat().st_mtime)[3:]:
            old.unlink()


def with_stop(title, name, change):
    """Stop the server if needed, change files, start it again if it was running."""
    d = server_dir(name)

    def run(j):
        with switch_lock:
            with Busy(d):
                was = stop_server(d, j)
                done = change(d, j)
                if was:
                    start_server(d, j)
        return done
    return job(title, name, run)


def world_reset(name, keep_datapacks=True, seed=None):
    def change(d, j):
        lvl = level_name(d)
        world_name(lvl)
        parts = level_parts(d, lvl)
        auto_backup(d, parts, j)
        packs, keep = d / lvl / "datapacks", TMP / uuid.uuid4().hex
        j.say("Deleting the old world")
        if keep_datapacks and packs.is_dir():
            shutil.move(packs, keep)
        off = d / lvl / "datapacks_disabled"
        if keep_datapacks and off.is_dir():
            shutil.move(off, str(keep) + "-off")
        for p in parts:
            shutil.rmtree(d / p)
        for src, dst in ((keep, "datapacks"), (Path(str(keep) + "-off"), "datapacks_disabled")):
            if src.is_dir():
                (d / lvl).mkdir(exist_ok=True)
                shutil.move(src, d / lvl / dst)
        if seed is not None:
            props_write(d, {"level-seed": seed})
        return "The world was reset"
    return with_stop(f"Reset the world of {name}", name, change)


def world_activate(name, world):
    world_name(world)
    d = server_dir(name)
    if not (d / world / "level.dat").exists():
        raise Err(f"{world} is not a world folder")

    def change(d, j):
        props_write(d, {"level-name": world})
        return f"{name} now uses {world}"
    return with_stop(f"Switch {name} to {world}", name, change)


def world_delete(name, world):
    world_name(world)
    d = server_dir(name)
    if world == level_name(d):
        raise Err("This world is in use. Reset it, or switch to another world first")
    for p in level_parts(d, world):
        trash(d / p)


def world_backup(name, world):
    world_name(world)
    d = server_dir(name)
    parts = level_parts(d, world)
    if not parts:
        raise Err("There is no world to back up yet")

    def run(j):
        with Busy(d):
            live = pid_of(d) and world == level_name(d)
            if live:
                j.say("Saving the running world")
                console(d, "save-off")
                console(d, "save-all flush" if not (jar_of(d)).startswith(("paper-1.8", "paper-1.9", "paper-1.10")) else "save-all")
                time.sleep(5)
            try:
                pack(d, parts, BACKUPS / d.name / "saved" / f"{world}_{stamp()}.tar.gz", j, f"Backing up {world}")
            finally:
                if live and pid_of(d):
                    console(d, "save-on")
        return f"{world} is backed up"
    return job(f"Back up {world}", name, run)


def world_restore(name, path):
    d = server_dir(name)
    p = Path(path).resolve()
    if (BACKUPS / d.name).resolve() not in p.parents or not p.is_file():
        raise Err("That backup does not exist")

    def change(d, j):
        j.say("Checking the backup")
        with tarfile.open(p) as t:
            tops = {m.name.split("/")[0] for m in t.getmembers()}
            base = [x for x in tops if not re.search(r"_(nether|the_end)$", x)]
            if len(base) != 1:
                raise Err("This backup does not look like a world")
            new = TMP / uuid.uuid4().hex
            new.mkdir(parents=True)
            try:
                j.say("Unpacking the backup")
                t.extractall(new, filter="data")
                auto_backup(d, level_parts(d, base[0]), j)
                for x in level_parts(d, base[0]):
                    shutil.rmtree(d / x)
                for x in tops:
                    shutil.move(new / x, d / x)
            finally:
                shutil.rmtree(new, ignore_errors=True)
        props_write(d, {"level-name": base[0]})
        return f"{base[0]} was restored"
    return with_stop("Restore a backup", name, change)


def tmp_file(path):
    p = Path(path).resolve()
    if TMP.resolve() not in p.parents or not p.is_file():
        raise Err("The uploaded file is missing. Upload it again")
    return p


def open_zip(p):
    try:
        return zipfile.ZipFile(p)
    except zipfile.BadZipFile:
        raise Err("This is not a .zip file. If the map is a .rar or .7z, unpack it and zip it again")


def unzip(z, prefix, dest, j=None, text=""):
    """Extract everything under prefix into dest, refusing paths that escape it."""
    items = [i for i in z.infolist() if i.filename.startswith(prefix) and not i.is_dir()]
    total = sum(i.file_size for i in items) or 1
    if free_space() < total + 500_000_000:
        raise Err("Not enough free space on the laptop")
    dest.mkdir(parents=True, exist_ok=True)
    root, done, shown = dest.resolve(), 0, 0
    for i in items:
        rel = i.filename[len(prefix):]
        target = (root / rel).resolve()
        if root not in target.parents:
            raise Err("This zip contains unsafe paths")
        target.parent.mkdir(parents=True, exist_ok=True)
        with z.open(i) as a, open(target, "wb") as b:
            shutil.copyfileobj(a, b, 1 << 20)
        done += i.file_size
        if j and time.time() - shown > 0.4:
            shown = time.time()
            j.say(text, min(done / total, 0.99))


def map_roots(z):
    roots = sorted({n[:-len("level.dat")] for n in z.namelist() if n.split("/")[-1] == "level.dat"},
                   key=lambda r: (r.count("/"), r))
    names = {r.rstrip("/") for r in roots}
    return [r for r in roots if re.sub(r"_(nether|the_end)$", "", r.rstrip("/")) == r.rstrip("/")
            or re.sub(r"_(nether|the_end)$", "", r.rstrip("/")) not in names]


def map_inspect(path):
    p = tmp_file(path)
    try:
        with open_zip(p) as z:
            roots = map_roots(z)
    except Err:
        p.unlink(missing_ok=True)
        raise
    if not roots:
        p.unlink(missing_ok=True)
        raise Err("There is no Minecraft world in this zip (no level.dat inside)")
    return roots


def map_import(name, path, world, root, activate):
    world_name(world)
    d, p = server_dir(name), tmp_file(path)
    if (d / world).exists():
        raise Err(f"{name} already has a folder named {world}. Choose another name")

    def unpack(j):
        try:
            with open_zip(p) as z:
                if root not in map_roots(z):
                    raise Err("That world is not in the zip")
                parts = [(root, world)]
                if root:
                    parts += [(root.rstrip("/") + s + "/", world + s) for s in ("_nether", "_the_end")
                              if any(n.startswith(root.rstrip("/") + s + "/") for n in z.namelist())]
                try:
                    for pre, to in parts:
                        unzip(z, pre, d / to, j, f"Unpacking {to}")
                        for x in ("session.lock", "uid.dat"):
                            (d / to / x).unlink(missing_ok=True)
                except BaseException:
                    for _, to in parts:
                        shutil.rmtree(d / to, ignore_errors=True)
                    raise
        finally:
            p.unlink(missing_ok=True)
    if activate:
        def change(d, j):
            unpack(j)
            props_write(d, {"level-name": world})
            return f"{world} is ready and in use"
        return with_stop(f"Add map {world}", name, change)
    return job(f"Add map {world}", name, lambda j: unpack(j) or f"{world} was added")


# ---------------------------------------------------------------- datapacks and plugins
def pack_info(p):
    try:
        if p.is_dir():
            raw = (p / "pack.mcmeta").read_bytes()
        else:
            with zipfile.ZipFile(p) as z:
                raw = z.read("pack.mcmeta")
        desc = json.loads(raw.decode("utf-8-sig"))["pack"].get("description", "")

        def flat(x):
            if isinstance(x, list):
                return "".join(map(flat, x))
            if isinstance(x, dict):
                return str(x.get("text", x.get("translate", ""))) + flat(x.get("extra", []))
            return str(x)
        return COLOR.sub("", flat(desc))
    except (OSError, ValueError, KeyError, zipfile.BadZipFile, AttributeError):
        return None


def pack_dirs(d):
    w = d / level_name(d)
    return w / "datapacks", w / "datapacks_disabled"


def datapacks(name):
    d = server_dir(name)
    res = []
    for folder, on in zip(pack_dirs(d), (True, False)):
        if folder.is_dir():
            for p in folder.iterdir():
                if p.is_dir() or p.suffix == ".zip":
                    info = pack_info(p)
                    if p.name != "bukkit":
                        res.append({"name": p.name, "enabled": on, "info": info or "", "broken": info is None,
                                    "size": tree_size(p)})
    return {"world": level_name(d), "packs": sorted(res, key=lambda x: x["name"].lower())}


def child(folder, name):
    if "/" in name or name in ("", ".", "..") or not (folder / name).exists():
        raise Err(f"{name} does not exist")
    return folder / name


def reload_packs(d):
    if pid_of(d):
        console(d, "minecraft:reload")
        return "Datapacks were reloaded"
    return "This applies when the server starts"


def datapack_toggle(name, pack_name, enabled):
    d = server_dir(name)
    on, off = pack_dirs(d)
    src, dst = (off, on) if enabled else (on, off)
    p = child(src, pack_name)
    dst.mkdir(parents=True, exist_ok=True)
    if (dst / pack_name).exists():
        raise Err("A datapack with this name already exists there")
    shutil.move(p, dst / pack_name)
    return reload_packs(d)


def datapack_delete(name, pack_name, enabled):
    d = server_dir(name)
    trash(child(pack_dirs(d)[0 if enabled else 1], pack_name))
    return reload_packs(d) if enabled else "Moved to trash"


def pack_root(p):
    """The folder inside the zip that holds the datapack, normally the top."""
    with open_zip(p) as z:
        metas = sorted((n for n in z.namelist() if n.split("/")[-1] == "pack.mcmeta"), key=lambda n: n.count("/"))
        if not metas:
            raise Err("This is not a datapack (no pack.mcmeta inside)")
        root = metas[0][:-len("pack.mcmeta")]
        if not any(n.startswith(root + "data/") for n in z.namelist()):
            raise Err("This looks like a resource pack, not a datapack (no data folder inside)")
        return root


def datapack_add(name, path, filename):
    d, p = server_dir(name), tmp_file(path)
    fn = re.sub(r"[^\w.+() -]", "_", os.path.basename(filename))
    dst = pack_dirs(d)[0]
    try:
        root = pack_root(p)
        with open_zip(p) as z:
            dst.mkdir(parents=True, exist_ok=True)
            target = fn if not root else fn.removesuffix(".zip")
            if (dst / target).exists() or (pack_dirs(d)[1] / target).exists():
                raise Err(f"{target} is already installed. Delete it first")
            if root:                                     # packed one folder too deep: unpack it properly
                unzip(z, root, dst / target)
            else:
                shutil.copyfile(p, dst / target)
    finally:
        p.unlink(missing_ok=True)
    return f"{target} was added. " + reload_packs(d)


def plugin_info(p):
    try:
        with zipfile.ZipFile(p) as z:
            names = z.namelist()
            f = next(x for x in ("paper-plugin.yml", "plugin.yml") if x in names)
            txt = z.read(f).decode("utf-8", "replace")
        g = lambda k: (re.search(rf"^{k}:\s*[\"']?(.*?)[\"']?\s*$", txt, re.M) or [None, ""])[1]
        return {"title": g("name"), "version": g("version"), "info": g("description").strip("\"'>|- "), "main": g("main")}
    except (OSError, StopIteration, zipfile.BadZipFile, KeyError):
        return None


def plugins(name):
    return plugin_list(server_dir(name))


def plugin_list(d):
    res = []
    for folder in (d / "plugins", d / "disabled-plugins"):
        if folder.is_dir():
            for p in folder.iterdir():
                if p.is_file() and p.name.endswith((".jar", ".jar.disabled")):
                    i = plugin_info(p)
                    res.append({"file": p.name, "enabled": folder.name == "plugins" and p.suffix == ".jar",
                                "folder": folder.name, "broken": i is None, "size": p.stat().st_size,
                                **(i or {"title": p.name, "version": "", "info": "", "main": ""})})
    return sorted(res, key=lambda x: x["title"].lower())


def plugin_path(d, folder, file):
    if folder not in ("plugins", "disabled-plugins"):
        raise Err("Unknown folder")
    return child(d / folder, file)


def plugin_toggle(name, folder, file, enabled):
    d = server_dir(name)
    p = plugin_path(d, folder, file)
    base = file.removesuffix(".disabled")
    dst = d / "plugins" / (base if enabled else base + ".disabled")
    if dst.exists():
        raise Err("A plugin with this file name already exists")
    shutil.move(p, dst)


def plugin_add(name, path, filename):
    d, p = server_dir(name), tmp_file(path)
    fn = re.sub(r"[^\w.+() -]", "_", os.path.basename(filename))
    if not fn.endswith(".jar") or plugin_info(p) is None:
        p.unlink(missing_ok=True)
        raise Err("This is not a Paper plugin (.jar with plugin.yml inside)")
    dst = d / "plugins" / fn
    if dst.exists():
        p.unlink(missing_ok=True)
        raise Err(f"{fn} is already installed")
    dst.parent.mkdir(exist_ok=True)
    shutil.move(p, dst)


# ---------------------------------------------------------------- plugins and datapacks from the internet
# Bases can be pointed at a stand-in for tests: MCPANEL_ADDONS=http://127.0.0.1:8098
STANDIN = os.environ.get("MCPANEL_ADDONS")
SITES = {   # name shown, API address, hosts we may download from
    "modrinth": ("Modrinth", "https://api.modrinth.com/v2", ("modrinth.com",)),
    "hangar": ("Hangar", "https://hangar.papermc.io/api/v1", ("papermc.io",)),
    "spigot": ("SpigotMC", "https://api.spiget.org/v2", ("spiget.org",)),
    "curseforge": ("CurseForge", "https://api.curseforge.com/v1", ("curseforge.com", "forgecdn.net")),
}
LOADERS = ["paper", "spigot", "bukkit"]          # best first; a Paper server runs all three
MAX_ADDON = 300_000_000


class Unfit(Err):
    """This build can't run on this server; an older one may."""


def site_url(source, url):
    """Only https, and only the site's own hosts."""
    url = urllib.parse.quote(url, safe=":/?&=%+#,;@()!~*'$[]")
    u = urllib.parse.urlsplit(url)
    if STANDIN and url.startswith(STANDIN + "/"):
        return url
    if u.scheme != "https" or not any(u.hostname == h or (u.hostname or "").endswith("." + h) for h in SITES[source][2]):
        raise Err(f"{SITES[source][0]} points to a file on another website ({u.hostname})")
    return url


def site_open(source, url, body=None):
    class Redirects(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            return super().redirect_request(req, fp, code, msg, headers, site_url(source, newurl))
    head = {"User-Agent": UA, **({"Content-Type": "application/json"} if body else {})}
    if source == "curseforge":
        head["x-api-key"] = conf_get().get("curseforge_key", "")
    label = SITES[source][0]
    try:
        return urllib.request.build_opener(Redirects).open(
            urllib.request.Request(site_url(source, url), headers=head, data=body), timeout=20)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise FileNotFoundError(url)
        if source == "curseforge" and e.code in (401, 403):
            raise Err("CurseForge did not accept the API key")
        raise Err(f"{label} is limiting requests. Try again in a minute" if e.code == 429 else f"{label} answered with error {e.code}")
    except OSError as e:
        raise Err(f"{label} can't be reached: {getattr(e, 'reason', e)}")


def site_json(source, path, body=None, **params):
    base = f"{STANDIN}/{source}" if STANDIN else SITES[source][1]
    q = "?" + urllib.parse.urlencode(params, doseq=True) if params else ""
    try:
        with site_open(source, base + path + q, body and json.dumps(body).encode()) as r:
            return json.loads(r.read(20_000_000))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:
        raise Err(f"{SITES[source][0]} sent an unreadable answer: {e}")


def seg(x):
    return urllib.parse.quote(str(x), safe="")


def nums(v):
    return [int(x) for x in re.findall(r"\d+", str(v))[:3]]


def plain(s):
    return re.sub(r"[\W_]+", "", str(s).lower())


def server_version(d):
    m = re.match(r"paper-(\d+(?:\.\d+)+)", jar_of(d))
    if not m:
        raise Err("The Minecraft version can't be read from the name of the Paper file")
    return m[1]


def java_of(ver):
    """The Java that start.sh uses for this version."""
    v = nums(ver)
    return 11 if [1, 12] <= v < [1, 17] else 21 if [1, 17] <= v < [1, 21] else 25


def row(source, id, title, author, info, downloads, page, block=""):
    return {"source": source, "site": SITES[source][0], "id": str(id), "title": title or "?", "author": author or "",
            "info": info or "", "downloads": downloads or 0, "page": page, "block": block}


def with_others(q, fitting, every, name):
    """Results for this version, and those without one. The second list matters when nothing fits,
    or when the very thing that was asked for is missing: then the person should see why."""
    hits = fitting()
    if hits and any(plain(name(h)[1]) == plain(q) for h in hits):
        return hits, []
    have = {name(h)[0] for h in hits}
    return hits, [h for h in every() if name(h)[0] not in have and (not hits or plain(name(h)[1]) == plain(q))]


# Each search returns rows. "block" says why a result can't be installed.
def find_modrinth(q, kind, ver):
    loaders = [f"categories:{x}" for x in (LOADERS if kind == "plugin" else ["datapack"])]
    ask = lambda *facets: (site_json("modrinth", "/search", query=q, limit=10, facets=json.dumps(facets)) or {}).get("hits", [])
    hits, more = with_others(q, lambda: ask(loaders, [f"versions:{ver}"]), lambda: ask(loaders), lambda h: (h["project_id"], h["title"]))
    return [row("modrinth", h["project_id"], h["title"], h.get("author"), h.get("description"), h.get("downloads"),
                f"https://modrinth.com/{kind}/{seg(h.get('slug') or h['project_id'])}",
                f"No version for {ver}" if h in more else "") for h in hits + more]


def find_hangar(q, kind, ver):
    ask = lambda **kw: (site_json("hangar", "/projects", query=q, limit=10, platform="PAPER", **kw) or {}).get("result", [])
    hits, more = with_others(q, lambda: ask(version=ver), ask, lambda h: (h["namespace"]["slug"], h["name"]))
    return [row("hangar", h["namespace"]["slug"], h["name"], h["namespace"]["owner"], h.get("description"),
                (h.get("stats") or {}).get("downloads"),
                f"https://hangar.papermc.io/{seg(h['namespace']['owner'])}/{seg(h['namespace']['slug'])}",
                f"No version for {ver}" if h in more else "") for h in hits + more]


def spigot_block(r, ver):
    f = r.get("file") or {}
    if r.get("premium"):
        return "Paid. Buy and download it on the site"
    if r.get("external") or f.get("type") == "external":
        return "Kept on another website. Download it there"
    if f.get("type") != ".jar":
        return "Not a single .jar file. Download it on the site"
    if ".".join(ver.split(".")[:2]) not in [".".join(str(x).split(".")[:2]) for x in r.get("testedVersions") or []]:
        return f"Its author does not list {ver}"
    return ""


SPIGOT_FIELDS = "id,name,tag,premium,external,file,testedVersions,downloads,version"


def find_spigot(q, kind, ver):
    if kind != "plugin":
        return []
    hits = site_json("spigot", "/search/resources/" + seg(q), field="name", size=15, sort="-downloads", fields=SPIGOT_FIELDS) or []
    return [row("spigot", r["id"], r["name"], "", r.get("tag"), r.get("downloads"),
                f"https://www.spigotmc.org/resources/{int(r['id'])}/", spigot_block(r, ver)) for r in hits]


def curse_versions(ver):
    """Bukkit plugins there are often marked 1.16 rather than 1.16.1."""
    return list(dict.fromkeys([ver, ".".join(ver.split(".")[:2])]))


def find_curseforge(q, kind, ver):
    if not conf_get().get("curseforge_key"):
        return []
    p = dict(gameId=432, classId=5 if kind == "plugin" else 6945, searchFilter=q, sortField=2, sortOrder="desc", pageSize=10)
    ask = lambda **kw: (site_json("curseforge", "/mods/search", **p, **kw) or {}).get("data", [])
    hits, more = with_others(q, lambda: ask(gameVersions=json.dumps(curse_versions(ver) if kind == "plugin" else [ver])), ask,
                             lambda m: (m["id"], m["name"]))
    res = []
    for m in hits + more:
        page = str((m.get("links") or {}).get("websiteUrl") or "")
        if not page.startswith("https://www.curseforge.com/"):
            page = f"https://www.curseforge.com/projects/{int(m['id'])}"
        block = f"No version for {ver}" if m in more else ""
        if m.get("allowModDistribution") is False:
            block = "Its author allows downloads only on the site"
        res.append(row("curseforge", m["id"], m["name"], ", ".join(a["name"] for a in m.get("authors") or []),
                       m.get("summary"), m.get("downloadCount"), page, block))
    return res


FIND = {"modrinth": find_modrinth, "hangar": find_hangar, "spigot": find_spigot, "curseforge": find_curseforge}


def addon_kind(kind):
    if kind not in ("plugin", "datapack"):
        raise Err("Unknown kind")
    return kind


def addon_records(d):
    """{file name: [source, id, version]} for what was installed from a site."""
    return conf_get().get("addons", {}).get(d.name, {})


def addon_search(name, kind, query):
    d, q = server_dir(name), str(query).strip()[:100]
    addon_kind(kind)
    if len(q) < 2:
        raise Err("Type at least two letters of the name")
    ver, rows, problems = server_version(d), [], []
    use = [s for s in FIND if kind == "plugin" or s in ("modrinth", "curseforge")]
    with ThreadPoolExecutor(len(use)) as ex:
        for s, f in [(s, ex.submit(FIND[s], q, kind, ver)) for s in use]:
            try:
                rows += f.result()
            except Err as e:
                problems.append(str(e))
            except (KeyError, TypeError, ValueError, AttributeError):
                problems.append(f"{SITES[s][0]} changed its answer format, so its results are missing")
    if kind == "plugin":
        items = plugins(name)
        titles, files = {plain(p["title"]) for p in items}, {p["file"].removesuffix(".disabled") for p in items}
    else:
        titles, files = set(), {p["name"] for p in datapacks(name)["packs"]}
    known = {(r[0], r[1]) for f, r in addon_records(d).items() if f in files}
    want = plain(q)

    def rank(r):
        t = plain(r["title"])
        near = 3 if not want else 0 if t == want else 1 if t.startswith(want) else 2 if want in t else 3
        r["installed"] = (r["source"], r["id"]) in known or t in titles
        # exact names first. Spigot comes after the others there: it keeps only the newest file and gives no checksum
        return near > 0 and bool(r["block"]), near, near == 0 and (bool(r["block"]), r["source"] == "spigot"), -r["downloads"]
    rows = [(rank(r), r) for r in rows]
    # something that can't be installed is worth showing only if it is what was asked for
    rows = [r for k, r in sorted(rows, key=lambda x: x[0]) if not k[0] or k[1] < 3]
    return {"version": ver, "results": rows[:20], "problems": problems,
            "sites": [SITES[s][0] for s in use if s != "curseforge" or conf_get().get("curseforge_key")],
            "key": bool(conf_get().get("curseforge_key"))}


# Each of these returns the builds for this server, best first:
# {"version", "files": [(url, name, hash algorithm, hash)], "needs": [ids on the same site]}
# Modrinth and Hangar also take a list of versions, and add "for": the versions the build was made for.
def builds_modrinth(id, kind, ver):
    loaders = LOADERS if kind == "plugin" else ["datapack"]
    vs = site_json("modrinth", f"/project/{seg(id)}/version", loaders=json.dumps(loaders), game_versions=json.dumps([ver] if isinstance(ver, str) else ver)) or []
    order = {"release": 0, "beta": 1}
    vs.sort(key=lambda v: v["date_published"], reverse=True)
    vs.sort(key=lambda v: order.get(v["version_type"], 2))
    vs = [v for v in vs if v["version_type"] == vs[0]["version_type"]]      # betas only when there is no release
    # one release is often published as separate files for Paper and Spigot
    best = lambda v: min((LOADERS.index(x) for x in v["loaders"] if x in LOADERS), default=9)
    res = []
    while vs:
        same = [v for v in vs if v["version_type"] == vs[0]["version_type"] and v["date_published"][:10] == vs[0]["date_published"][:10]
                and nums(v["version_number"]) == nums(vs[0]["version_number"])]
        res += sorted(same, key=best)
        vs = [v for v in vs if v not in same]
    end = ".jar" if kind == "plugin" else ".zip"
    out = []
    for v in res:
        fs = [f for f in v["files"] if f["filename"].lower().endswith(end) and not f.get("file_type")]
        fs.sort(key=lambda f: not f.get("primary"))
        if fs:
            out.append({"version": v["version_number"], "files": [(f["url"], f["filename"], "sha512", f["hashes"]["sha512"]) for f in fs],
                        "needs": [x["project_id"] for x in v.get("dependencies") or [] if x["dependency_type"] == "required" and x.get("project_id")],
                        "for": v.get("game_versions") or []})
    return out


def builds_hangar(id, kind, ver):
    def ask(**kw):
        res, total = [], 1
        while len(res) < min(total, 100):            # the site gives 25 at a time
            r = site_json("hangar", f"/projects/{seg(id)}/versions", platform="PAPER", platformVersion=ver, limit=25, offset=len(res), **kw) or {}
            if not r.get("result"):
                break
            res += r["result"]
            total = (r.get("pagination") or {}).get("count", 0)
        return res
    vs = ask(channel="Release") or ask()             # some projects have 25 snapshots after each release
    vs.sort(key=lambda v: v.get("createdAt") or "", reverse=True)
    out, away = [], False
    for v in vs:
        f = (v.get("downloads") or {}).get("PAPER") or {}
        if not f.get("downloadUrl"):
            away = away or bool(f.get("externalUrl"))
            continue
        i = f["fileInfo"]
        out.append({"version": v["name"], "files": [(f["downloadUrl"], i["name"], "sha256", i["sha256Hash"])],
                    "needs": [x["projectId"] for x in (v.get("pluginDependencies") or {}).get("PAPER") or [] if x.get("required") and x.get("projectId")],
                    "for": (v.get("platformDependencies") or {}).get("PAPER") or []})
    if away and not out:
        raise Err("Its files are kept on another website. Open its page to download it")
    return out


def builds_spigot(id, kind, ver):
    r = site_json("spigot", f"/resources/{seg(id)}", fields=SPIGOT_FIELDS)
    if not r:
        raise Err("SpigotMC does not have this plugin any more")
    if block := spigot_block(r, ver):
        raise Err(block)
    v = site_json("spigot", f"/resources/{seg(id)}/versions/latest") or {}
    base = f"{STANDIN}/spigot" if STANDIN else SITES["spigot"][1]
    fn = (re.sub(r"[^\w.-]+", "", re.split(r"[|\[(]| - ", r["name"])[0]) or "plugin") + f"-{v.get('name') or 'latest'}.jar"
    return [{"version": v.get("name") or "", "files": [(f"{base}/resources/{seg(id)}/download", fn, None, None)], "needs": []}]


def builds_curseforge(id, kind, ver):
    fs = []
    for x in curse_versions(ver) if kind == "plugin" else [ver]:
        fs = (site_json("curseforge", f"/mods/{seg(id)}/files", gameVersion=x, pageSize=50) or {}).get("data", [])
        fs = [f for f in fs if f.get("isAvailable") and f["fileName"].lower().endswith(".jar" if kind == "plugin" else ".zip")]
        if fs:
            break
    if fs and not any(f.get("downloadUrl") for f in fs):
        raise Err("Its author allows downloads only on the CurseForge site")
    fs.sort(key=lambda f: f["fileDate"], reverse=True)
    fs = [f for f in fs if f["releaseType"] == min(x["releaseType"] for x in fs)]    # betas only when there is no release
    algo = {1: "sha1", 2: "md5"}
    out = []
    for f in fs:
        if f.get("downloadUrl"):
            h = min((x for x in f.get("hashes") or [] if x["algo"] in algo), key=lambda x: x["algo"], default=None)
            out.append({"version": f.get("displayName") or f["fileName"],
                        "files": [(f["downloadUrl"], f["fileName"], h and algo[h["algo"]], h and h["value"])],
                        "needs": [x["modId"] for x in f.get("dependencies") or [] if x["relationType"] == 3]})
    return out


BUILDS = {"modrinth": builds_modrinth, "hangar": builds_hangar, "spigot": builds_spigot, "curseforge": builds_curseforge}


def site_download(source, file, j):
    url, fn, algo, want = file
    tmp, got = TMP / f"{uuid.uuid4().hex}.upload", 0
    h = hashlib.new(algo) if algo else None
    try:
        with site_open(source, url) as r, open(tmp, "wb") as o:
            total, shown = int(r.headers.get("Content-Length") or 0), 0
            if max(total, 1) > MAX_ADDON or free_space() < total + 500_000_000:
                raise Err("The file is too big for the free space on the laptop")
            while c := r.read(1 << 17):
                o.write(c)
                got += len(c)
                if got > MAX_ADDON:
                    raise Err("The file is too big")
                if h:
                    h.update(c)
                if time.time() - shown > 0.4:
                    shown = time.time()
                    j.say(f"Downloading {fn}", got / total if total else None)
        if (total and got != total) or (h and h.hexdigest().lower() != str(want).lower()):
            raise Err("The download is damaged. Try again")
        return tmp
    except FileNotFoundError:
        tmp.unlink(missing_ok=True)
        raise Err(f"{SITES[source][0]} no longer has this file")
    except (OSError, http.client.HTTPException) as e:
        tmp.unlink(missing_ok=True)
        raise Err(f"The download stopped: {e}. Try again")
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def yml_list(txt, key):
    """The names in "key: [A, B]", "key: A" or a dashed list."""
    m = re.search(rf"^{key}:[ \t]*(.*(?:\n[ \t]*-.*)*)", txt, re.M)
    if not m:
        return []
    return [x for x in (y.split("#")[0].strip(" \t\r\"'") for y in re.split(r"[,\[\]\n]|^\s*-|\n\s*-", m[1])) for x in [x.removeprefix("-").strip(" \"'")] if x]


def plugin_fits(p, ver):
    """Raise Unfit if the server would refuse this plugin. Returns the plugins it depends on."""
    with zipfile.ZipFile(p) as z:
        names = set(z.namelist())
        paper_only = "plugin.yml" not in names
        txt = z.read("paper-plugin.yml" if paper_only else "plugin.yml").decode("utf-8", "replace")
        get = lambda k: (re.search(rf"^{k}:\s*[\"']?([\w.$-]+)", txt, re.M) or [None, ""])[1]
        cls = get("main").replace(".", "/") + ".class"
        head = b""
        if cls in names:
            with z.open(cls) as f:
                head = f.read(8)
    if paper_only and nums(ver) < [1, 19, 3]:
        raise Unfit(f"needs a newer Paper than {ver}")
    api = nums(get("api-version"))
    if api and api > nums(ver):
        raise Unfit(f"needs Minecraft {get('api-version')} or newer")
    if len(head) == 8 and head[:4] == b"\xca\xfe\xba\xbe":
        need = struct.unpack(">H", head[6:8])[0] - 44
        if need > java_of(ver):
            raise Unfit(f"needs Java {need}, and Minecraft {ver} runs on Java {java_of(ver)} here")
    return [] if paper_only else yml_list(txt, "depend")


def safe_name(fn):
    return re.sub(r"[^\w.+() -]", "_", os.path.basename(fn)).lstrip(".") or "file"


def addon_remember(d, file, rec, gone=()):
    with conf_lock:
        c = conf_get()
        mine = c.setdefault("addons", {}).setdefault(d.name, {})
        for x in gone:
            mine.pop(x, None)
        if rec:
            mine[file] = rec
        write_atomic(CONF, json.dumps(c, indent=1))


def fetch_build(d, kind, source, id, ver, j, builds=None):
    """Download the newest build that this server can run: (temporary file, file name, build, depends on)."""
    builds = builds or BUILDS[source](id, kind, ver)
    if not builds:
        raise Err(f"{SITES[source][0]} has no version of it for {'Paper' if kind == 'plugin' else 'Minecraft'} {ver}")
    def attempt(b):
        """(result, None), or (None, why this build can't be used)"""
        why = ""
        for f in b["files"]:
            tmp = site_download(source, f, j)
            try:
                if kind == "datapack":
                    pack_root(tmp)
                    return (tmp, safe_name(f[1]), b, []), None
                if plugin_info(tmp) is None:
                    raise Unfit("is not a Paper plugin")
                return (tmp, safe_name(f[1]), b, plugin_fits(tmp, ver)), None
            except (Err, zipfile.BadZipFile, KeyError) as e:
                tmp.unlink(missing_ok=True)
                why = why or (f"{b['version']} {e}" if isinstance(e, Unfit) else str(e))
        return None, why

    best, why = attempt(builds[0])
    if best:
        return best
    # Plugins move to newer Java over time, so the builds that still work are the older ones: halve the list
    # to find the newest of them, instead of downloading every build.
    j.say(f"{builds[0]['version']} does not work here. Looking for an older one")
    bad, good = 0, len(builds)
    while good - bad > 1:
        mid = len(builds) - 1 if good == len(builds) and bad == 0 else (bad + good) // 2
        res, _ = attempt(builds[mid])
        if not res:
            if mid == len(builds) - 1:
                break
            bad = mid
            continue
        if best:
            best[0].unlink(missing_ok=True)
        best, good = res, mid
    if best:
        return best
    raise Err(f"No version of it works on {d.name}: {why}")


def put_plugin(d, source, id, ver, j, notes, seen, extra=False, builds=None, like=None, later=None):
    """Returns the plugin's name. Notes collects what the person should know. With "like", the download
    must be that same plugin. "later" collects what it depends on, for when more plugins are on their way."""
    seen.add(str(id))
    tmp, fn, b, depends = fetch_build(d, "plugin", source, id, ver, j, builds)
    try:
        if like and not same_plugin(plugin_info(tmp), like):
            raise Err(f"{SITES[source][0]} has a different plugin under this name")
        title, there = place_plugin(d, tmp, fn, [source, str(id), b["version"]], notes, extra,
                                    f"It is the newest one that works on {ver}")
    finally:
        tmp.unlink(missing_ok=True)
    if there:
        return title
    for x in b["needs"]:
        if str(x) not in seen and len(seen) < 10:
            try:
                put_plugin(d, source, x, ver, j, notes, seen, True)
            except Err as e:
                notes.append(f"A plugin that {title} needs could not be added: {e}")
            except (KeyError, TypeError, ValueError, AttributeError):
                notes.append(f"A plugin that {title} needs could not be added: {SITES[source][0]} changed its answer format")
    if later is not None:
        later.append((title, depends))
    elif not extra:
        if missing := not_there(d, depends):
            notes.append(f"{title} also needs {', '.join(missing)}. Search for it here")
    return title


def not_there(d, depends):
    have = {p["title"].lower() for p in plugin_list(d) if p["enabled"]}
    return [x for x in depends if x.lower() not in have]


def place_plugin(d, tmp, fn, rec, notes, extra=False, newest=""):
    """Move a checked file into the plugins folder: (the plugin's name, whether nothing had to be done)."""
    i = plugin_info(tmp)
    title = i["title"] or fn
    old = [p for p in plugin_list(d) if p["title"].lower() == title.lower()]
    on = next((p for p in old if p["enabled"]), None)
    if old and extra:
        if not on:
            notes.append(f"Turn on {title}, which it needs")
        return title, True
    if on and on["version"] == i["version"]:
        notes.append(f"{title} {i['version']} is already installed" + (f". {newest}" if newest else ""))
        return title, True
    (d / "plugins").mkdir(exist_ok=True)
    dst = d / "plugins" / fn
    if dst.exists() and fn not in [p["file"] for p in old if p["folder"] == "plugins"]:
        raise Err(f"Another plugin already has the file name {fn}")
    for p in old:
        trash(d / p["folder"] / p["file"])
    shutil.move(tmp, dst)
    addon_remember(d, fn, rec, [p["file"].removesuffix(".disabled") for p in old])
    was = next((p["version"] for p in old), None)
    notes.append(f"{title} went from {was or 'an older version'} to {i['version']}. The old file is in the trash" if old
                 else f"{title} {i['version']} was installed" + (", because it is needed" if extra else ""))
    return title, False


def put_datapack(d, source, id, ver, j, notes):
    tmp, fn, b, _ = fetch_build(d, "datapack", source, id, ver, j)
    try:
        there = {p["name"]: p["enabled"] for p in datapacks(d.name)["packs"]}
        # the same project, or the same file name (a pack unpacked on arrival has no .zip)
        old = [f for f, r in addon_records(d).items() if f in there and r[:2] == [source, str(id)]]
        if any(addon_records(d)[f][2] == b["version"] and there[f] for f in old):
            notes.append(f"{old[0]} is already installed. It is the newest one that works on {ver}")
            return
        target = fn if not pack_root(tmp) else fn.removesuffix(".zip")
        if target in there and target not in old:
            raise Err(f"{target} is already installed. Delete it first")
        for f in old:
            trash(pack_dirs(d)[0 if there[f] else 1] / f)
        text = datapack_add(d.name, tmp, fn)
        addon_remember(d, target, [source, str(id), b["version"]], old)
        notes.append(text + (". The old version is in the trash" if old else ""))
    finally:
        tmp.unlink(missing_ok=True)


def addon_install(name, kind, source, id, title):
    d = server_dir(name)
    addon_kind(kind)
    if source not in SITES or not re.match(r"^[\w.-]+$", str(id)):
        raise Err("Unknown plugin")
    ver, title = server_version(d), str(title)[:60]

    def run(j):
        notes = []
        j.say(f"Looking for the version for {ver}")
        try:
            if kind == "plugin":
                put_plugin(d, source, id, ver, j, notes, set())
                if pid_of(d) and any("installed" in n or "went from" in n for n in notes if "already" not in n):
                    notes.append("Restart the server to use it")
            else:
                put_datapack(d, source, id, ver, j, notes)
        except (KeyError, TypeError, ValueError, AttributeError):
            traceback.print_exc()
            raise Err(f"{SITES[source][0]} changed its answer format. Use its page instead")
        return ". ".join(notes)
    return job(f"Install {title}", name, run)


def curseforge_key(key):
    """Save the key after trying it. An empty one turns CurseForge off."""
    key, old = str(key).strip(), conf_get().get("curseforge_key", "")
    if not re.match(r"^[\x21-\x7e]*$", key):
        raise Err("This does not look like an API key")
    conf_set(curseforge_key=key)
    CONF.chmod(0o600)
    if key:
        try:
            site_json("curseforge", "/games/432")
        except Err:
            conf_set(curseforge_key=old)
            raise


# ---------------------------------------------------------------- base plugins, and copying between servers
# The base set is a folder with its own plugins folder, so the functions above work on it.
# Its name can't be a server's name.
BASE = DATA / ".base"


def plugin_source(source):
    return BASE if source == BASE.name else server_dir(source)


def base_list():
    rec = addon_records(BASE)
    return [{**p, "site": SITES[rec[p["file"]][0]][0] if p["file"] in rec else ""} for p in plugin_list(BASE)]


def base_put(tmp, fn, rec):
    title = plugin_info(tmp)["title"].lower()
    old = [p["file"] for p in plugin_list(BASE) if p["title"].lower() == title]
    dst = BASE / "plugins" / fn
    if dst.exists() and fn not in old:
        raise Err(f"Another base plugin already has the file name {fn}")
    dst.parent.mkdir(parents=True, exist_ok=True)
    for f in old:
        (BASE / "plugins" / f).unlink()
    shutil.move(tmp, dst)
    addon_remember(BASE, fn, rec, old)


def base_add(name, files):
    """Put copies of a server's plugins into the base set."""
    d = server_dir(name)
    want = [p for p in plugin_list(d) if p["file"] in files and not p["broken"]]
    if not want:
        raise Err("Choose at least one plugin")
    try:
        known = origins(d, want)
    except Err:
        known = {}                       # they are looked up again when the base set is used
    for p in want:
        tmp = TMP / f"{uuid.uuid4().hex}.upload"
        try:
            shutil.copyfile(d / p["folder"] / p["file"], tmp)
            base_put(tmp, p["file"].removesuffix(".disabled"), known.get(p["file"]))
        finally:
            tmp.unlink(missing_ok=True)
    return f"{want[0]['title']} is in your base plugins" if len(want) == 1 else f"{len(want)} plugins are in your base plugins"


def base_upload(path, filename):
    p = tmp_file(path)
    try:
        if not filename.endswith(".jar") or plugin_info(p) is None:
            raise Err("This is not a Paper plugin (.jar with plugin.yml inside)")
        base_put(p, safe_name(filename), None)
    finally:
        p.unlink(missing_ok=True)


def base_remove(file):
    child(BASE / "plugins", file).unlink()
    addon_remember(BASE, file, None, [file])


def same_plugin(i, like):
    """The same name, from the same author as far as the package of its main class tells."""
    def pack(x):
        w = x["main"].lower().split(".")[:-1]
        return w[:3 if w[:1] == ["io"] or w[:2] in (["com", "github"], ["com", "gitlab"]) else 2]
    return bool(i) and i["title"].lower() == like["title"].lower() and pack(i) == pack(like)


def origins(d, items, problems=None):
    """{file: [site, id, version]} for the plugins a site knows: installed from it, or the very same file is there."""
    rec, res, hashes = addon_records(d), {}, {}
    for p in items:
        r = rec.get(p["file"].removesuffix(".disabled"))
        if r:
            res[p["file"]] = list(r)
        else:
            hashes[p["file"]] = (d / p["folder"] / p["file"]).read_bytes()
    if not hashes:
        return res

    def modrinth():
        by = {hashlib.sha512(b).hexdigest(): f for f, b in hashes.items()}
        got = site_json("modrinth", "/version_files", {"hashes": list(by), "algorithm": "sha512"}) or {}
        return {by[k]: ["modrinth", v["project_id"], v["version_number"]] for k, v in got.items() if k in by}

    def hangar(f):
        r = site_json("hangar", "/versions/hash/" + hashlib.sha256(hashes[f]).hexdigest())
        return {f: ["hangar", r["namespace"]["slug"], ""]} if r else {}
    found = guarded(modrinth, "modrinth", problems) or {}
    res.update(found)
    rest = [f for f in hashes if f not in found]
    with ThreadPoolExecutor(4) as ex:
        for r in ex.map(lambda f: guarded(lambda: hangar(f), "hangar", problems) or {}, rest):
            res.update(r)
    return res


def guarded(fn, source, problems=None):
    """fn(), or None with the reason added to problems: one site being down must not stop the others."""
    try:
        return fn()
    except Err as e:
        why = str(e)
    except (KeyError, TypeError, ValueError, AttributeError):
        why = f"{SITES[source][0]} changed its answer format"
    if problems is not None and why not in problems:
        problems.append(why)


def family(v):
    """1.21.4 and 1.21.11 belong together, and so do 26.1 and 26.3."""
    n = nums(v)
    return n[:2] if n[:1] == [1] else n[:1]


def relatives(ver):
    """Other versions a plugin for this one may have been marked with, closest first. Older before newer:
    Paper keeps old plugins working, not the other way round."""
    try:
        every = paper_versions()
    except Err:
        return []
    every = [v for v in dict.fromkeys(every) if family(v) == family(ver) and re.match(r"^[\d.]+$", v) and v != ver]
    older = sorted((v for v in every if nums(v) < nums(ver)), key=nums, reverse=True)
    return older + sorted((v for v in every if nums(v) > nums(ver)), key=nums)


def ways(d, p, ver, ver0, known, near, problems):
    """The ways to get this plugin for version ver, best first. ver0 is the version its file is used on now, if known."""
    if ver0 == ver:
        yield {"how": "copy"}
        return
    cands = [(known[0], str(known[1]))] if known else []

    def builds(c, v):
        mine = []
        b = guarded(lambda: BUILDS[c[0]](c[1], "plugin", v), c[0], mine)
        # "not for this version" is an answer, not a problem
        problems.extend(x for x in mine if x not in problems and re.search(r"limiting|can't be reached|error \d|unreadable|format", x))
        return b or []

    def exact(c):
        b = builds(c, ver)
        return b and {"how": "site", "source": c[0], "id": c[1], "builds": b, "like": None if known and c == cands[0] else p}
    for c in cands:
        if w := exact(c):
            yield w

    def named(s):
        hits = guarded(lambda: FIND[s](p["title"], "plugin", ver), s, problems) or []
        name = lambda t: plain(re.split(r"[|\[(]| - ", t)[0])
        return [(s, r["id"]) for r in hits if name(r["title"]) == plain(p["title"])
                and (not r["block"] or r["block"].startswith("No version") and s in ("modrinth", "hangar"))][:3]
    with ThreadPoolExecutor(4) as ex:
        more = [c for r in ex.map(named, FIND) for c in r if c not in cands]
    for c in more:
        if w := exact(c):
            yield w
    if near:
        for c in cands + more:
            if c[0] in ("modrinth", "hangar"):
                # Python keeps the order of equals: the newest build of the closest version is first
                close = lambda x: min((near.index(v) for v in x["for"] if v in near), default=99)
                if b := sorted(builds(c, near), key=close):
                    yield {"how": "near", "source": c[0], "id": c[1], "builds": b, "like": None if known and c == cands[0] else p,
                           "for": next((v for v in near if v in b[0]["for"]), "another version")}
    yield {"how": "same"}


def transfer_plan(name, source):
    """What copying each plugin to this server would do. Nothing is downloaded or changed."""
    d, s = server_dir(name), plugin_source(source)
    if s == d:
        raise Err("Choose another server")
    ver, ver0, problems = server_version(d), None if s == BASE else server_version(s), []
    items = [p for p in plugin_list(s) if not p["broken"]]
    have = {}
    for p in plugin_list(d):
        if p["enabled"] or p["title"].lower() not in have:
            have[p["title"].lower()] = p["version"]
    known = origins(s, items, problems) if ver != ver0 else {}
    near = relatives(ver) if ver != ver0 else []

    def one(p):
        r = {k: p[k] for k in ("file", "title", "version", "enabled")}
        r["installed"] = have.get(p["title"].lower())
        r["settings"] = (s / "plugins" / p["title"]).is_dir() if s != BASE and p["title"] else False
        w = next(ways(s, p, ver, ver0, known.get(p["file"]), near, problems))
        r["how"] = w["how"]
        if "builds" in w:
            r.update(to=w["builds"][0]["version"], site=SITES[w["source"]][0], made=w.get("for", ""))
        elif w["how"] == "same":
            try:
                plugin_fits(s / p["folder"] / p["file"], ver)
            except (Unfit, KeyError, zipfile.BadZipFile) as e:
                r.update(how="none", why=str(e) if isinstance(e, Unfit) else "can't be read")
        return r
    with ThreadPoolExecutor(5) as ex:
        return {"version": ver, "from": ver0, "plugins": list(ex.map(one, items)), "problems": problems,
                "running": bool(s != BASE and pid_of(s))}


def bring_plugins(d, s, items, settings, j):
    """Returns [{title, state: done / check / same / failed, text}]."""
    ver, ver0, problems = server_version(d), None if s == BASE else server_version(s), []
    j.say("Looking for the plugins on the sites")
    known = origins(s, items, problems) if ver != ver0 else {}
    near = relatives(ver) if ver != ver0 else []
    res, later = [], []
    for n, p in enumerate(items):
        j.say(f"{p['title']} ({n + 1} of {len(items)})", n / len(items))
        why, notes, state = "", [], "failed"
        for w in ways(s, p, ver, ver0, known.get(p["file"]), near, problems):
            notes = []
            try:
                if "builds" in w:
                    put_plugin(d, w["source"], w["id"], ver, j, notes, set(), builds=w["builds"], like=w["like"], later=later)
                    state = "done"
                    if w["how"] == "near":
                        state = "check"
                        notes.append(f"Made for {w['for']}, not {ver}, so check that it works")
                else:
                    tmp, src = TMP / f"{uuid.uuid4().hex}.upload", s / p["folder"] / p["file"]
                    try:
                        shutil.copyfile(src, tmp)
                        depends = plugin_fits(tmp, ver)
                        place_plugin(d, tmp, p["file"].removesuffix(".disabled"), known.get(p["file"]) or
                                     addon_records(s).get(p["file"].removesuffix(".disabled")), notes)
                    finally:
                        tmp.unlink(missing_ok=True)
                    later.append((p["title"], depends))
                    state = "done"
                    if w["how"] == "same":
                        state = "check"
                        notes.append(f"No version for {ver} was found, so this is the same file. Check that it works")
                if "already installed" in notes[0]:
                    state, notes = "same", notes[:1]
                break
            except Unfit as e:
                why = why or f"{p['version']} {e}"
            except (Err, OSError, KeyError, zipfile.BadZipFile) as e:
                why = why or (str(e) if isinstance(e, Err) else "The file can't be read")
            except (TypeError, ValueError, AttributeError):
                traceback.print_exc()
                why = why or "The site changed its answer format"
        if state == "failed":
            notes = [why or f"No version for {ver} was found"]
        elif settings and p["title"]:
            try:
                if note := bring_settings(d, s, p["title"], j):
                    notes.append(note)
            except (OSError, shutil.Error, Err) as e:
                notes.append(f"Its settings could not be copied: {str(e)[:200]}")
        res.append({"title": p["title"], "state": state, "text": ". ".join(notes)})
    for title, depends in later:
        if missing := not_there(d, depends):
            for r in res:
                if r["title"].lower() == title.lower():
                    r["text"] += f". It also needs {', '.join(missing)}"
                    r["state"] = "check"
    for x in problems:
        res.append({"title": "", "state": "check", "text": x})
    return res


def bring_settings(d, s, title, j):
    src, dst = s / "plugins" / title, d / "plugins" / title
    if "/" in title or title in (".", "..") or src.is_symlink() or not src.is_dir():
        return ""
    if os.path.lexists(dst):
        return "This server's own settings for it were kept"
    if free_space() < tree_size(src) + 500_000_000:
        raise Err("there is not enough free space on the laptop")
    j.say(f"Copying the settings of {title}")
    tmp = TMP / uuid.uuid4().hex
    try:
        shutil.copytree(src, tmp, symlinks=True)
        shutil.move(tmp, dst)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return "Its settings were copied"


def summary(j, d, res):
    """The one-line outcome. The full list goes to the app with the finished task."""
    j.info["report"] = res
    count = lambda *st: sum(1 for r in res if r["title"] and r["state"] in st)
    n = count("done", "check")
    parts = [f"{n} plugin{'' if n == 1 else 's'} added to {d.name}"]
    if n := count("same"):
        parts.append(f"{n} already there")
    if n := count("failed"):
        parts.append(f"{n} not added")
    return ", ".join(parts)


def transfer(name, source, files, settings=False):
    d, s = server_dir(name), plugin_source(source)
    if s == d:
        raise Err("Choose another server")
    items = [p for p in plugin_list(s) if p["file"] in files and not p["broken"]]
    if not items:
        raise Err("Choose at least one plugin")
    settings = bool(settings) and s != BASE
    if settings and pid_of(s):
        raise Err(f"Stop {s.name} first. Settings copied while it runs can be damaged")

    def run(j):
        res = bring_plugins(d, s, items, settings, j)
        text = summary(j, d, res)
        if pid_of(d) and any(r["state"] in ("done", "check") and r["title"] for r in res):
            text += ". Restart the server to use it"
        return text
    return job(f"Add plugins to {d.name}", name, run)


# ---------------------------------------------------------------- create / delete a server
def fetch(url):
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=30)


def paper_versions():
    try:
        with fetch(PAPER) as r:
            v = json.load(r)["versions"]
    except (OSError, ValueError, KeyError) as e:
        raise Err(f"Could not get the version list from papermc.io: {e}")
    return [x for g in (v.values() if isinstance(v, dict) else [v]) for x in g]


def create(name, version, eula, online_mode=False, seed="", gamemode="survival", difficulty="easy", base=False):
    if not NAME_OK.match(name):
        raise Err("Use only letters, digits, dots, - and _ in the name")
    if not eula:
        raise Err("Accept the Minecraft EULA first")
    if not re.match(r"^[\w.-]+$", version):
        raise Err("Choose a version")
    d = HOME / name
    if d.exists():
        raise Err(f"A folder named {name} already exists")

    def run(j):
        j.say(f"Looking for Paper {version}")
        with fetch(f"{PAPER}/versions/{version}/builds") as r:
            builds = json.load(r)
        if not builds:
            raise Err(f"Paper has no builds for {version}")
        builds.sort(key=lambda b: -b["id"])
        b = next((x for x in builds if x.get("channel") == "STABLE"), builds[0])
        f = b["downloads"]["server:default"]
        jar = f"paper-{version}-{b['id']}.jar"
        try:
            d.mkdir()
            sha, done = hashlib.sha256(), 0
            with fetch(f["url"]) as r, open(d / jar, "wb") as o:
                total = int(r.headers.get("Content-Length") or f.get("size") or 0)
                while c := r.read(1 << 18):
                    o.write(c)
                    sha.update(c)
                    done += len(c)
                    j.say(f"Downloading Paper {version}", done / total if total else None)
            want = (f.get("checksums") or {}).get("sha256")
            if want and want != sha.hexdigest():
                raise Err("The download is damaged. Try again")
            (d / "start.sh").write_text(BUNDLE["start"])
            (d / "start.sh").chmod(0o755)
            (d / "eula.txt").write_text("eula=true\n")
            (d / "server.properties").write_text("server-port=25565\nlevel-name=world\npause-when-empty-seconds=60\n")
            props_write(d, {"online-mode": "true" if online_mode else "false", "level-seed": seed,
                            "gamemode": gamemode, "difficulty": difficulty, "motd": name})
            v = [int(x) for x in re.findall(r"\d+", version)[:3]]
            if v < [1, 21, 2]:                          # no built-in pause: idle.py freezes it
                props = [x for x in (d / "server.properties").read_text().splitlines() if not x.startswith("pause-when")]
                (d / "server.properties").write_text("\n".join(props) + "\n")
                (d / "spigot.yml").write_text("settings:\n  timeout-time: 86400\n")
            (d / "plugins").mkdir()
        except BaseException:
            shutil.rmtree(d, ignore_errors=True)
            raise
        extra = ""
        items = [p for p in plugin_list(BASE) if not p["broken"]] if base else []
        if items:
            try:
                extra = ". " + summary(j, d, bring_plugins(d, BASE, items, False, j))
            except Exception as e:                      # the server itself is fine
                traceback.print_exc()
                extra = f". The base plugins could not be added: {e}"
        return f"{name} is ready. Start it to create its world{extra}"
    return job(f"Create {name}", name, run)


def server_delete(name):
    d = server_dir(name)
    if pid_of(d):
        raise Err("Stop the server first")
    if any(j.info["server"] == name for j in jobs.values()):
        raise Err("Wait until the current task finishes")
    if watcher()[1] == d:
        watcher_stop()
    if boot_server() == name:
        set_boot(None)
    trash(d)


# ---------------------------------------------------------------- files
def norm(path):
    return Path(os.path.abspath(os.path.expanduser(str(path))))


def protect(p):
    real = p.resolve()
    if real == HOME or real in HOME.parents or real == DATA or DATA in real.parents and TRASH not in real.parents:
        raise Err("This folder is needed by the system")
    if real in (HOME / ".ssh", SCRIPTS):
        raise Err(f"{real.name} is needed to run the servers")
    for d in java_servers():
        if real == d or real in d.parents:
            raise Err(f"{d.name} is running from this folder. Stop it first")


def ls(path):
    p = norm(path)
    items = []
    try:
        with os.scandir(p) as it:
            for e in it:
                try:
                    st = e.stat(follow_symlinks=True)
                    items.append({"name": e.name, "dir": e.is_dir(), "size": st.st_size, "time": st.st_mtime,
                                  "link": e.is_symlink()})
                except OSError:
                    items.append({"name": e.name, "dir": False, "size": 0, "time": 0, "link": True})
    except PermissionError:
        raise Err("You do not have permission to open this folder. The terminal with sudo can")
    except (FileNotFoundError, NotADirectoryError):
        raise Err("This folder does not exist")
    return {"path": str(p), "items": items, "writable": os.access(p, os.W_OK), "server": next(
        (x.name for x in (p, *p.parents) if x.parent == HOME and (x / "server.properties").exists()), None)}


def new_name(n):
    if not n or "/" in n or "\0" in n or n in (".", ".."):
        raise Err("This name is not allowed")
    return n


def mkdir(path, name):
    try:
        (norm(path) / new_name(name)).mkdir()
    except FileExistsError:
        raise Err(f"{name} already exists")


def rename(path, name):
    p = norm(path)
    protect(p)
    t = p.with_name(new_name(name))
    if os.path.lexists(t):
        raise Err(f"{name} already exists")
    p.rename(t)


def move(paths, to):
    to = norm(to)
    for x in paths:
        p = norm(x)
        protect(p)
        if os.path.lexists(to / p.name):
            raise Err(f"{p.name} already exists there")
        if p == to or p in to.parents:
            raise Err("A folder cannot be moved into itself")
        shutil.move(p, to / p.name)


def trash(p):
    p = norm(p)
    protect(p)
    if not os.path.lexists(p):
        raise Err(f"{p.name} does not exist")
    box = TRASH / f"{int(time.time() * 1000)}-{uuid.uuid4().hex[:4]}"
    box.mkdir(parents=True)
    size = tree_size(p)
    try:
        shutil.move(p, box / p.name)
    except BaseException:
        if not any(box.iterdir()):
            box.rmdir()
        raise
    (TRASH / (box.name + ".json")).write_text(json.dumps({"from": str(p), "time": time.time(), "size": size}))


def trash_list():
    res = []
    for m in TRASH.glob("*.json"):
        i = read_json(m, None)
        if i:
            res.append({"id": m.stem, "name": Path(i["from"]).name, **i})
    return sorted(res, key=lambda x: -x["time"])


def trash_restore(id):
    i = next((x for x in trash_list() if x["id"] == id), None)
    if not i:
        raise Err("This item is no longer in the trash")
    dst = Path(i["from"])
    if os.path.lexists(dst):
        raise Err(f"{dst} already exists")
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(TRASH / id / dst.name, dst)
    shutil.rmtree(TRASH / id, ignore_errors=True)
    (TRASH / (id + ".json")).unlink(missing_ok=True)


def trash_empty():
    shutil.rmtree(TRASH, ignore_errors=True)
    TRASH.mkdir(parents=True, exist_ok=True)


def text_read(path):
    p = norm(path)
    if p.stat().st_size > 1_500_000:
        raise Err("This file is too big to edit here. Download it instead")
    raw = p.read_bytes()
    if b"\0" in raw[:8000]:
        raise Err("This is not a text file")
    try:
        return {"text": raw.decode("utf-8"), "mtime": p.stat().st_mtime_ns.__str__(), "writable": os.access(p, os.W_OK)}
    except UnicodeDecodeError:
        return {"text": raw.decode("utf-8", "replace"), "mtime": "", "writable": False}


def text_write(path, text, mtime):
    p = norm(path)
    if str(p.stat().st_mtime_ns) != mtime:
        raise Err("The file changed on the server while you were editing. Reopen it first")
    write_atomic(p, text)
    return str(p.stat().st_mtime_ns)


def extract(path):
    p = norm(path)
    dst = p.with_suffix("")
    if dst.exists():
        raise Err(f"{dst.name} already exists")

    def run(j):
        with open_zip(p) as z:
            try:
                unzip(z, "", dst, j, f"Unpacking {p.name}")
            except BaseException:
                shutil.rmtree(dst, ignore_errors=True)
                raise
        return f"{p.name} was unpacked"
    return job(f"Unpack {p.name}", None, run)


def upload_done(tmp, path):
    """Put a finished upload in place without overwriting anything."""
    t, p = tmp_file(tmp), norm(path)
    stem, suf, n = p.stem, p.suffix, 1
    while os.path.lexists(p):
        p = p.with_name(f"{stem} ({n}){suf}")
        n += 1
    shutil.move(t, p)
    return p.name


# ---------------------------------------------------------------- cleanup
def cleanup():
    items, big = [], collections.defaultdict(list)

    def add(p, why, safe):
        items.append({"path": str(p), "size": tree_size(p), "why": why, "safe": safe})
    for sp in HOME.glob("*/server.properties"):
        d = sp.parent
        for p in d.iterdir():
            n = p.name
            if re.match(r"(hs_err|replay)_pid\d+\.log$", n):
                add(p, "Java crash report", True)
            elif n.endswith(".bat"):
                add(p, "Windows start file, not used on Linux", True)
            elif n in ("start.sh.old",):
                add(p, "Old start script", True)
            elif n.endswith(".zip"):
                big[p.stat().st_size].append(p)
            elif n == "WorldReset_BackUps" and p.is_dir():
                add(p, "World copies made by the WorldReset plugin", False)
            elif re.match(r"minecraft_server.*\.jar$", n) and jars(d):
                add(p, "Vanilla server; this folder runs Paper", False)
    for size, ps in big.items():
        ps.sort(key=lambda p: p.stat().st_mtime)
        seen = {}
        for p in ps:
            h = None
            if len(ps) > 1:
                h = hashlib.sha256()
                with open(p, "rb") as f:
                    while c := f.read(1 << 20):
                        h.update(c)
                h = h.hexdigest()
            if h and h in seen:
                add(p, f"Exact copy of {seen[h].relative_to(HOME)}", True)
            else:
                seen[h] = p
                add(p, "Archive left in the server folder", False)
    return sorted(items, key=lambda x: -x["size"])


# ---------------------------------------------------------------- requests
def subscribe(name):
    for s in tails.values():
        s.set()
    tails.clear()
    if not name:
        return []
    d = server_dir(name)
    stop = tails[name] = threading.Event()
    lines = []
    try:
        with open(d / "logs/latest.log", "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 200_000))
            lines = [COLOR.sub("", x.decode("utf-8", "replace").rstrip()) for x in f.read().split(b"\n")[-801:]]
    except OSError:
        pass
    threading.Thread(target=tail_loop, args=(d, stop), daemon=True).start()
    return lines


def history(name, days=7):
    d = server_dir(name)
    s, e, _ = sessions(d, int(days))
    return {"sessions": s, "events": e[-1500:], "now": time.time()}


def people(name):
    d = server_dir(name)
    n = lambda f: [x.get("name") for x in read_json(d / f, []) if isinstance(x, dict) and x.get("name")]
    return {"known": n("usercache.json"), "ops": n("ops.json"), "whitelist": n("whitelist.json"),
            "banned": n("banned-players.json")}


def set_jar(name, jar):
    d = server_dir(name)
    if jar not in jars(d):
        raise Err("That file is not in the server folder")
    c = conf_get().get("jars", {})
    c[name] = jar
    conf_set(jars=c)


def settings_set(name, changes):
    for k, v in changes.items():
        if not re.match(r"^[\w.-]+$", k) or not isinstance(v, str):
            raise Err("Invalid setting")
        if k == "level-name":
            world_name(v)
        if k == "server-port" and not (v.isdigit() and 1024 <= int(v) <= 65535):
            raise Err("The port must be between 1024 and 65535")
    props_write(server_dir(name), changes)


def init(idle, start, agent="", pc=False):
    BUNDLE.update(idle=idle, start=start, agent=agent)
    for p in (TMP, TRASH, MYFILES, BACKUPS):
        p.mkdir(parents=True, exist_ok=True)
    DATA.chmod(0o700)
    for p in TMP.iterdir():                              # leftovers older than a day
        if time.time() - p.stat().st_mtime > 86400:
            shutil.rmtree(p) if p.is_dir() else p.unlink()
    for p in HOME.glob("*/server.properties"):           # the sleep watcher also uses start.sh, at boot and on joins
        utf8_start(p.parent)
    if pc:                                               # the PC's background program has connected
        PC.touch()
    if agent and (notify_wanted() or PUSH_CODE.exists()):
        notify_start()
    return {"home": str(HOME), "files": str(MYFILES), "tmp": str(TMP), "user": os.environ.get("USER", "")}


METHODS = {
    "init": init, "status": status, "start": do_start, "stop": do_stop, "stop_later": stop_later,
    "stop_cancel": stop_cancel, "restart": do_restart, "sleep": do_sleep,
    "set_boot": set_boot, "command": lambda name, text: console(server_dir(name), text),
    "subscribe": subscribe, "history": history, "people": people,
    "positions": positions, "inventory": inventory, "world_save": world_save,
    "settings": lambda name: props_read(server_dir(name)), "settings_set": settings_set, "set_jar": set_jar,
    "saved_commands": lambda: conf_get().get("commands", []),
    "saved_commands_set": lambda commands: conf_set(commands=commands),
    "push_get": push_get, "push_setup": push_setup, "push_kinds": push_kinds, "push_device": push_device,
    "push_test": push_test, "push_off": push_off, "pc_notify": pc_notify, "pc_test": pc_test,
    "worlds": worlds, "world_reset": world_reset, "world_activate": world_activate, "world_delete": world_delete,
    "world_backup": world_backup, "world_restore": world_restore, "map_inspect": map_inspect, "map_import": map_import,
    "datapacks": datapacks, "datapack_toggle": datapack_toggle, "datapack_delete": datapack_delete,
    "datapack_add": datapack_add, "plugins": plugins, "plugin_toggle": plugin_toggle, "plugin_add": plugin_add,
    "plugin_delete": lambda name, folder, file: trash(plugin_path(server_dir(name), folder, file)),
    "addon_search": addon_search, "addon_install": addon_install, "curseforge_key": curseforge_key,
    "base_list": base_list, "base_add": base_add, "base_upload": base_upload, "base_remove": base_remove,
    "transfer_plan": transfer_plan, "transfer": transfer,
    "versions": paper_versions, "create": create, "server_delete": server_delete,
    "ls": ls, "mkdir": mkdir, "rename": rename, "move": move,
    "trash": lambda paths: [trash(p) for p in paths] and None, "trash_list": trash_list,
    "trash_restore": trash_restore, "trash_empty": trash_empty, "text_read": text_read, "text_write": text_write,
    "extract": extract, "upload_done": upload_done, "size": lambda path: tree_size(norm(path)), "cleanup": cleanup,
}


def handle(req):
    try:
        res = METHODS[req["method"]](**(req.get("params") or {}))
        send({"id": req["id"], "result": res})
    except Err as e:
        send({"id": req["id"], "error": str(e)})
    except PermissionError as e:
        send({"id": req["id"], "error": f"Permission denied: {e.filename}"})
    except FileNotFoundError as e:
        send({"id": req["id"], "error": f"Not found: {e.filename}"})
    except Exception as e:
        traceback.print_exc()
        send({"id": req["id"], "error": f"{type(e).__name__}: {e}"})


def main():
    signal.signal(signal.SIGHUP, signal.SIG_IGN)
    signal.signal(signal.SIGPIPE, signal.SIG_IGN)
    pool = ThreadPoolExecutor(8)
    for line in sys.stdin:
        pool.submit(handle, json.loads(line))
    pool.shutdown(wait=True)
    for t in stop_threads:               # the app closed: planned stops still happen
        t.join()


notify_main() if sys.argv[1:] == ["notify"] else main()
