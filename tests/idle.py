#!/usr/bin/env python3
"""Idle watcher for one Minecraft server folder.

empty for PAUSE_AFTER seconds      -> pause (process frozen, wakes on connection)
paused for STOP_AFTER seconds more -> save and shut down
while shut down                    -> hold the port, start the server when someone joins

Usage: idle.py ~/survival16.1 [paper-jar-filename]
"""
import fcntl
import json
import os
import re
import signal
import socket
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path

PAUSE_AFTER = 60
STOP_AFTER = 600
AWAKE_AFTER_PING = 20      # stay awake this long after a connection with no player
STOP_TIMEOUT = 120
SLEEP_TEXT = "Server is sleeping. Join to wake it up!"
START_TEXT = "Server is starting. Join again in about a minute."
RESET_TEXT = "The world is being reset. Try again in a few minutes."


def log(text):
    print(time.strftime("[%m-%d %H:%M:%S]"), text, flush=True)


# ---------- Minecraft protocol ----------
def varint(n):
    n &= 0xFFFFFFFF
    out = b""
    while True:
        out += bytes([n & 0x7F | (0x80 if n > 0x7F else 0)])
        n >>= 7
        if not n:
            return out


def read_exact(s, n):
    data = b""
    while len(data) < n:
        chunk = s.recv(n - len(data))
        if not chunk:
            raise ConnectionError("closed")
        data += chunk
    return data


def read_varint(s):
    n = 0
    for i in range(5):
        b = read_exact(s, 1)[0]
        n |= (b & 0x7F) << 7 * i
        if not b & 0x80:
            return n
    raise ValueError("bad varint")


def read_packet(s):
    size = read_varint(s)
    if not 0 < size < 100_000:
        raise ValueError("bad packet size")
    return read_exact(s, size)


def take_varint(data):
    for i in range(5):
        if not data[i] & 0x80:
            return sum((data[k] & 0x7F) << 7 * k for k in range(i + 1)), data[i + 1:]
    raise ValueError("bad varint")


def packet(body):
    return varint(len(body)) + body


def text_packet(obj):
    raw = json.dumps(obj).encode()
    return packet(b"\x00" + varint(len(raw)) + raw)


def players_online(port):
    """Number of players, or None if the server does not answer (e.g. still loading)."""
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
            host = b"localhost"
            s.sendall(packet(b"\x00" + varint(-1) + varint(len(host)) + host
                             + struct.pack(">H", port) + b"\x01") + packet(b"\x00"))
            _, data = take_varint(read_packet(s))
            _, data = take_varint(data)
            return int(json.loads(data)["players"]["online"])
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        return None


# ---------- processes ----------
def java_servers():
    """{folder: pid} of this user's running Minecraft servers."""
    found = {}
    for proc in Path("/proc").glob("[0-9]*"):
        try:
            if (proc / "comm").read_text().strip() == "java":
                cwd = Path(os.readlink(proc / "cwd"))
                if (cwd / "server.properties").exists():
                    found[cwd] = int(proc.name)
        except OSError:
            pass
    return found


def is_frozen(pid):
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] == "T"
    except OSError:
        return False


def has_connection(port):
    """True if any client is connected (the kernel accepts even for a frozen process)."""
    for name in ("/proc/net/tcp", "/proc/net/tcp6"):
        try:
            rows = Path(name).read_text().splitlines()[1:]
        except OSError:
            continue
        for row in rows:
            f = row.split()
            if f[3] == "01" and int(f[1].rsplit(":", 1)[1], 16) == port:
                return True
    return False


class Watcher:
    def __init__(self, folder, jar):
        self.dir, self.name = folder, folder.name
        self.props = dict(
            line.strip().split("=", 1)
            for line in (folder / "server.properties").read_text(errors="replace").splitlines()
            if "=" in line and not line.startswith("#"))
        self.port = int(self.props.get("server-port") or 25565)
        self.jar = jar
        self.join = threading.Event()

    def pid(self):
        return java_servers().get(self.dir)

    def resetting(self):
        try:
            os.kill(int((self.dir / ".reset.lock").read_text()), 0)
            return True
        except (OSError, ValueError):
            return False

    def console_attached(self):
        """screen marks a session that someone is viewing with the x permission."""
        for base in ("/run/screen", "/var/run/screen", "/tmp/screens"):
            for s in Path(base).glob(f"S-*/*.{self.name}"):
                try:
                    if s.name.split(".", 1)[1] == self.name and s.stat().st_mode & 0o100:
                        return True
                except OSError:
                    pass
        return False

    def console(self, command):
        return subprocess.run(["screen", "-S", self.name, "-p", "0", "-X", "stuff", command + "\r"],
                              stdout=subprocess.DEVNULL).returncode == 0

    def pause_mode(self):
        """native = Minecraft 1.21.2+ pauses itself; freeze = we freeze it; none = unsafe."""
        try:
            if int(self.props.get("pause-when-empty-seconds", "0")) > 0:
                return "native"
        except ValueError:
            pass
        try:
            m = re.search(r"^\s*timeout-time:\s*(-?\d+)", (self.dir / "spigot.yml").read_text(), re.M)
            if m and int(m[1]) >= 2 * STOP_AFTER:
                return "freeze"
        except OSError:
            pass
        return "none"

    # ----- shut down: hold the port -----
    def client(self, s):
        try:
            with s:
                s.settimeout(5)
                _, data = take_varint(read_packet(s))
                proto, data = take_varint(data)
                size, data = take_varint(data)
                state = data[size + 2]
                busy = self.resetting()
                if state == 1:
                    read_packet(s)
                    s.sendall(text_packet({
                        "version": {"name": "sleeping", "protocol": proto},
                        "players": {"max": int(self.props.get("max-players") or 20), "online": 0},
                        "description": {"text": RESET_TEXT if busy else SLEEP_TEXT}}))
                    s.sendall(packet(read_packet(s)))     # ping -> pong
                elif state in (2, 3):
                    s.sendall(text_packet({"text": RESET_TEXT if busy else START_TEXT}))
                    s.shutdown(socket.SHUT_WR)
                    if not busy:
                        self.join.set()
                    while s.recv(1024):                   # let the message arrive
                        pass
        except (OSError, ValueError, IndexError):
            pass

    def sleep_until_join(self):
        """Return when a player joins or when somebody starts the server by hand."""
        self.join.clear()
        srv, told = None, False
        try:
            while True:
                running = java_servers()
                if self.dir in running:
                    log("Server was started by hand")
                    return False
                if running:                                # another server needs the port
                    if srv:
                        srv.close()
                        srv = None
                    if not told:
                        log(f"{next(iter(running)).name} is running. Waiting until it stops")
                        told = True
                    time.sleep(2)
                    continue
                if not srv:
                    try:
                        srv = socket.create_server(("", self.port))
                        srv.settimeout(0.5)
                        log(f"Sleeping. Waiting for players on port {self.port}")
                        told = False
                    except OSError as e:
                        if not told:
                            log(f"Port {self.port} is busy ({e.strerror}). Retrying")
                            told = True
                        time.sleep(2)
                        continue
                try:
                    c, _ = srv.accept()
                    threading.Thread(target=self.client, args=(c,), daemon=True).start()
                except TimeoutError:
                    pass
                if self.join.is_set():
                    if not self.resetting():
                        return True
                    self.join.clear()
        finally:
            if srv:
                srv.close()

    def start(self):
        log("Player joined. Starting the server")
        env = {k: v for k, v in os.environ.items() if k != "STY"}
        subprocess.run(["./start.sh", self.jar], cwd=self.dir, env={**env, "DETACHED": "1"},
                       stdin=subprocess.DEVNULL)
        for _ in range(20):
            if self.pid():
                return
            time.sleep(0.5)
        log("Server did not start. Run start.sh by hand to see the error")

    # ----- running -----
    def freeze(self, pid, deadline):
        """Freeze until a connection, the deadline, or somebody opens the console."""
        self.console("save-all")
        time.sleep(5)
        if has_connection(self.port) or self.console_attached():
            return
        os.kill(pid, signal.SIGSTOP)
        log("Paused")
        why = "resumed from outside"
        try:
            for _ in range(30):                            # the stop is not instant
                if is_frozen(pid):
                    break
                time.sleep(0.1)
            while is_frozen(pid):
                if has_connection(self.port):
                    why = "connection"
                elif self.console_attached():
                    why = "console opened"
                elif self.resetting():
                    why = "world reset"
                elif time.monotonic() >= deadline:
                    why = "time to shut down"
                else:
                    time.sleep(0.3)
                    continue
                break
        finally:
            try:
                os.kill(pid, signal.SIGCONT)
            except ProcessLookupError:
                why = "process ended"
        log(f"Unpaused ({why})")

    def shut_down(self):
        log("Shutting down the empty server")
        if not self.console("stop"):
            log(f"No screen session named {self.name}. Stop the server by hand")
        for _ in range(STOP_TIMEOUT):
            if not self.pid():
                return
            time.sleep(1)
        log("Server has not stopped yet")

    def watch(self):
        mode = self.pause_mode()
        log(f"Server is running. Pause mode: {mode}")
        if mode == "none":
            log("Pausing is off: set timeout-time in spigot.yml to 86400. Shutdown still works")
        empty_since = None
        not_before = 0
        while pid := self.pid():
            online = players_online(self.port)
            now = time.monotonic()
            if online != 0 or self.console_attached() or self.resetting():
                if online and empty_since:
                    log(f"Players online: {online}")
                empty_since = None
            else:
                if empty_since is None:
                    empty_since = now
                    log("Server is empty")
                deadline = empty_since + PAUSE_AFTER + STOP_AFTER
                if now >= deadline:
                    if not has_connection(self.port):
                        self.shut_down()
                elif mode == "freeze" and now >= max(empty_since + PAUSE_AFTER, not_before) \
                        and not has_connection(self.port):
                    self.freeze(pid, deadline)
                    not_before = time.monotonic() + AWAKE_AFTER_PING
            time.sleep(2)
        log("Server stopped")

    def run(self):
        log(f"Watching {self.name} on port {self.port}")
        pid = self.pid()
        if pid and is_frozen(pid):                         # left over from a killed watcher
            os.kill(pid, signal.SIGCONT)
        while True:
            if self.pid():
                self.watch()
            elif self.sleep_until_join():
                self.start()


def main():
    if not 2 <= len(sys.argv) <= 3:
        raise SystemExit(__doc__)
    folder = Path(sys.argv[1]).expanduser().resolve()
    if not (folder / "server.properties").exists():
        raise SystemExit(f"No server.properties in {folder}")
    start = folder / "start.sh"
    if not start.exists() or "DETACHED" not in start.read_text():
        raise SystemExit(f"{start} is missing or does not support DETACHED")
    if len(sys.argv) == 3:
        jar = sys.argv[2]
    else:
        jars = [p.name for p in folder.glob("paper-*.jar")]
        if len(jars) != 1:
            raise SystemExit(f"Found {len(jars)} paper jars. Give the name: idle.py {sys.argv[1]} <jar>")
        jar = jars[0]
    if not (folder / jar).exists():
        raise SystemExit(f"{folder / jar} not found")

    lock = open(Path.home() / ".mc-idle.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        raise SystemExit("Another watcher is already running (screen -r idle)")
    for sig in (signal.SIGTERM, signal.SIGHUP):            # so a frozen server is always unfrozen
        signal.signal(sig, lambda *_: sys.exit(0))
    try:
        Watcher(folder, jar).run()
    except KeyboardInterrupt:
        log("Watcher stopped. The server keeps its current state")


if __name__ == "__main__":
    main()
