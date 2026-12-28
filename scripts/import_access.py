"""One-time import of the radar-only interval of Nginx combined logs on Tencent Cloud.

Pipe access.log.1 then access.log to this process. Only allowlisted routes, timings,
status and anonymized views persist. Do not feed the mixed November files here.
"""

import argparse
import ipaddress
import re
import sys
import uuid
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

from .analytics import device, region, summary
from .storage import Storage

START = datetime(2026, 12, 28, 16, 35, 40)
STOP = datetime(2026, 12, 29, 2, 27, 47)
BATCH = "radar-combined-dec28-2026"
AGENT = re.compile(
    r"headless|bot|crawl|spider|preview|lighthouse|monitor|scan|wget|curl|python|httpclient|playwright|prerender|slurp|phantom|googleother",
    re.I,
)
ROUTES = {
    "/",
    "/api/status",
    "/api/state",
    "/api/chat",
    "/api/timer",
    "/api/refresh",
    "/api/events",
}


def route(path):
    if path in ROUTES:
        return path
    if path == "/index.html":
        return "/"
    if path in ("/app.js", "/radar.svg", "/style.css"):
        return "assets"
    if path.startswith("/skill/") or path == "/skill":
        return "skill"
    return "other"


def parse(lines):
    access = []
    activity = defaultdict(list)
    for line in lines:
        fields = line.split('"')
        if len(fields) < 7:
            raise ValueError("unexpected Nginx log format")
        prefix = fields[0]
        ts = datetime.strptime(
            prefix.split("[")[1].split("]")[0], "%d/%b/%Y:%H:%M:%S %z"
        )
        if ts.utcoffset() != timedelta(hours=8):
            raise ValueError("unexpected timezone")
        at = ts.replace(tzinfo=None)
        if not START <= at < STOP:
            continue
        parts = fields[1].split()
        path = route(parts[1].partition("?")[0]) if len(parts) > 1 else "other"
        status = int(fields[2].split()[0])
        access.append((at, path, status))
        if (
            path not in ("/", "/api/state")
            or status not in (200, 304)
            or parts[0] != "GET"
        ):
            continue
        ip = prefix.split()[0]
        ua = fields[5]
        if (
            not ipaddress.ip_address(ip).is_global
            or "Mozilla/" not in ua
            or AGENT.search(ua)
        ):
            continue
        activity[ip, ua].append((at, path))
    return access, activity


def views(activity):
    for (ip, ua), events in activity.items():
        loads = [t for t, p in events if p == "/api/state"]
        # Require an actual data load. A single data response cannot validate multiple visits.
        confirmed = []
        for at, path in sorted(events, reverse=True):
            if path != "/":
                continue
            match = max(
                (t for t in loads if 0 <= (t - at).total_seconds() <= 90), default=None
            )
            if match:
                confirmed.append(at)
                loads.remove(match)
        if confirmed:
            visitor = "nginx:" + uuid.uuid4().hex
            yield ip, ua, [(at, visitor, device(ua), region(ip)) for at in confirmed]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    access, activity = parse(sys.stdin)
    groups = list(views(activity))
    rows = [row for _, _, items in groups for row in items]
    print(
        "requests",
        len(access),
        "views",
        len(rows),
        "visitors",
        len(groups),
        "unique_ips",
        len({ip for ip, _, _ in groups}),
        "wechat",
        sum("MicroMessenger" in ua for _, ua, _ in groups),
    )
    for day in (START.date(), STOP.date()):
        entries = [r for r in rows if r[0].date() == day]
        print(day, len(entries), len(set(r[1] for r in entries)))
    if not args.apply:
        return
    if (
        len(access) < 8500
        or not rows
        or min(access)[0] > START + timedelta(minutes=5)
        or max(access)[0] < STOP - timedelta(seconds=5)
    ):
        raise ValueError("log interval incomplete")
    storage = Storage(Path("/var/lib/ai-event-radar"), dsn="dbname=ai_event_radar")
    with storage.db() as db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS radar_imports(batch text PRIMARY KEY, requests int, pv int, uv int)"
        )
        if not db.execute(
            "INSERT INTO radar_imports VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING",
            (BATCH, len(access), len(rows), len(groups)),
        ).rowcount:
            print("Already imported")
            return
        if (
            db.execute(
                "SELECT 1 FROM radar_access WHERE at<%s LIMIT 1", (STOP,)
            ).fetchone()
            or db.execute(
                "SELECT 1 FROM radar_actions WHERE at<%s LIMIT 1", (STOP,)
            ).fetchone()
        ):
            raise ValueError("overlap")
        db.execute("ALTER TABLE radar_access ALTER COLUMN ms DROP NOT NULL")
        with db.cursor() as cur:
            cur.executemany(
                "INSERT INTO radar_access(at,route,status) VALUES(%s,%s,%s)", access
            )
            cur.executemany(
                "INSERT INTO radar_actions(at,visitor,device,region,kind) VALUES(%s,%s,%s,%s,'view')",
                rows,
            )
        from psycopg.types.json import Jsonb

        day = START.date()
        db.execute(
            "INSERT INTO radar_daily VALUES (%s,%s) ON CONFLICT(day) DO UPDATE SET metrics=excluded.metrics",
            (day, Jsonb(summary(db, (day, day + timedelta(days=1))))),
        )


if __name__ == "__main__":
    main()
