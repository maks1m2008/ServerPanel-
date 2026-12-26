#!/usr/bin/env python3
"""Draw Minecraft player sessions and overlaps from a server's logs/ folder."""
import argparse
import gzip
import os
import re
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt

NAME = r"(\.?[A-Za-z0-9_]{1,16})"
LINE_RE = re.compile(r"^\[(\d\d):(\d\d):(\d\d)[^\]]*\](?: \[[^\]]*\])*: (.*)$")
JOIN_RE = re.compile(rf"^{NAME}(?: \(formerly known as .*\) joined the game| joined the game|\[/.*\] logged in with entity id .*)$")
LEAVE_RE = re.compile(rf"^{NAME}(?: left the game| lost connection: .*)$")
START_RE = re.compile(r"^Starting minecraft server version")
STOP_RE = re.compile(r"^Stopping (the )?server")
COLOR_RE = re.compile(r"\x1b\[[0-9;]*m|§.")
FILE_RE = re.compile(r"^(\d{4}-\d\d-\d\d)-(\d+)\.log(\.gz)?$")


def find_logs(logs_dir):
    """Rotated logs in true order (…-2 before …-10), latest.log last."""
    rotated = []
    for p in logs_dir.iterdir():
        m = FILE_RE.match(p.name)
        if m:
            rotated.append((m.group(1), int(m.group(2)), p))
    files = [(p, datetime.strptime(d, "%Y-%m-%d")) for d, _, p in sorted(rotated)]
    latest = logs_dir / "latest.log"
    if latest.exists():
        files.append((latest, None))
    return files


def read_log(path, date):
    """Return [(datetime, message)], handling logs that run past midnight."""
    opener = gzip.open if path.suffix == ".gz" else open
    rows, day, prev = [], 0, None
    with opener(path, "rt", encoding="utf-8", errors="replace") as f:
        for line in f:
            m = LINE_RE.match(COLOR_RE.sub("", line.rstrip()))
            if not m:
                continue
            t = timedelta(hours=int(m[1]), minutes=int(m[2]), seconds=int(m[3]))
            if prev is not None and t < prev - timedelta(hours=12):
                day += 1
            prev = t
            rows.append((timedelta(days=day) + t, m[4]))
    if date is None:  # latest.log: its modification time is the day of the LAST line
        mt = datetime.fromtimestamp(path.stat().st_mtime)
        date = datetime(mt.year, mt.month, mt.day) - timedelta(days=day)
    return [(date + off, msg) for off, msg in rows]


def server_running(server_dir):
    for proc in Path("/proc").glob("[0-9]*"):
        try:
            if (proc / "comm").read_text().strip() == "java" and \
                    Path(os.readlink(proc / "cwd")) == server_dir:
                return True
        except OSError:
            pass
    return False


def parse_sessions(files, running, now):
    active, sessions, last = {}, [], None

    def close_all(when):
        for player, start in active.items():
            sessions.append((player, start, max(start, when)))
        active.clear()

    for path, date in files:
        for t, msg in read_log(path, date):
            if START_RE.match(msg):
                close_all(last or t)      # crash: end at the last line before it
            elif STOP_RE.match(msg):
                close_all(t)
            elif m := JOIN_RE.match(msg):
                active.setdefault(m[1], t)
            elif m := LEAVE_RE.match(msg):
                if m[1] in active:
                    sessions.append((m[1], active.pop(m[1]), t))
            last = t
    if active:
        close_all(now if running else last)
    return [s for s in sessions if s[2] > s[1]]


def concurrency(sessions):
    """Return [(start, end, players_online)] segments."""
    events = sorted([(a, 1) for _, a, _ in sessions] + [(b, -1) for _, _, b in sessions])
    out, n, prev = [], 0, None
    for t, d in events:
        if prev is not None and t > prev:
            out.append((prev, t, n))
        n, prev = n + d, t
    return out


def hours(td):
    minutes = round(td.total_seconds() / 60)
    return f"{minutes // 60}h {minutes % 60:02d}m"


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("logs_dir", type=Path)
    ap.add_argument("-o", "--output", type=Path, default=Path("overlap_chart.png"))
    ap.add_argument("--days", type=int, default=7, help="last N days (0 = everything)")
    ap.add_argument("--title")
    args = ap.parse_args()

    logs = args.logs_dir.expanduser().resolve()
    if not logs.is_dir():
        raise SystemExit(f"Folder does not exist: {logs}")
    files = find_logs(logs)
    if not files:
        raise SystemExit(f"No log files in {logs}")

    now = datetime.now()
    sessions = parse_sessions(files, server_running(logs.parent), now)
    if args.days > 0:
        cut = now - timedelta(days=args.days)
        sessions = [(p, max(a, cut), b) for p, a, b in sessions if b > cut]
    if not sessions:
        raise SystemExit("No player sessions in this period. Try --days 0")

    totals = defaultdict(timedelta)
    for p, a, b in sessions:
        totals[p] += b - a
    players = sorted(totals, key=totals.get, reverse=True)
    segs = concurrency(sessions)
    together = sum((b - a for a, b, n in segs if n >= 2), timedelta())

    fig, (ax, ax2) = plt.subplots(
        2, 1, figsize=(13, max(5, 0.6 * len(players) + 3)), sharex=True,
        gridspec_kw={"height_ratios": [max(3, len(players)), 1.5]}, layout="constrained")
    num = mdates.date2num
    colors = plt.get_cmap("tab10").colors
    for i, p in enumerate(players):
        ax.broken_barh([(num(a), num(b) - num(a)) for q, a, b in sessions if q == p],
                       (i - 0.3, 0.6), facecolors=colors[i % 10], zorder=3)
    for a, b, n in segs:
        if n >= 2:
            for x in (ax, ax2):
                x.axvspan(a, b, color="#ffd166", alpha=0.35, lw=0, zorder=0)
    ax.set_yticks(range(len(players)), [f"{p}  ({hours(totals[p])})" for p in players])
    ax.set_ylim(len(players) - 0.4, -0.6)
    ax.grid(axis="x", ls="--", alpha=0.4)
    ax.set_title(f"{args.title or logs.parent.name}  |  2+ players online: {hours(together)}")

    ax2.stairs([n for *_, n in segs], [num(segs[0][0])] + [num(b) for _, b, _ in segs],
               fill=True, color="#457b9d", zorder=3)
    top = max(n for *_, n in segs)
    ax2.set_yticks(range(0, top + 1, max(1, top // 5)))
    ax2.set_ylabel("Online")
    ax2.grid(ls="--", alpha=0.4)
    loc = mdates.AutoDateLocator()
    ax2.xaxis.set_major_locator(loc)
    ax2.xaxis.set_major_formatter(mdates.ConciseDateFormatter(loc))

    args.output.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(args.output, dpi=150)
    for p in players:
        print(f"{p:<17} {hours(totals[p])}")
    print(f"2+ players online: {hours(together)}\nSaved {args.output}")


if __name__ == "__main__":
    main()
