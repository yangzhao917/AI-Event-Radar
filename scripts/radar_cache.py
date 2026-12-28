"""Redis holds only public, versioned snapshots. POST bodies never go into Redis."""

import gzip
import json
import os
import secrets
import threading
import time
from collections import Counter

from .event_query import event_start


def encode(data):
    return json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode()


def pack(data):
    return gzip.compress(encode(data), compresslevel=3, mtime=0)


def views(data):
    # Only history needs the per-page details of the previous 50 runs.
    base = {
        **data,
        "items": [],
        "history": [
            {"id": r["id"], "count": r["count"], "checked": r["checked"]}
            for r in data["history"][:1]
        ],
    }
    rows = data["items"]
    cities = Counter(city for r in rows for city in r["tags"]["city"])
    options = {
        **data["options"],
        "city": list(cities),
        "site": sorted({s for r in rows for s in r["tags"]["site"]}),
    }
    discover = dict(
        base,
        items=sorted(rows, key=event_start, reverse=True)[:30],
        total=len(rows),
        options=options,
        cityCounts=cities,
    )
    return {
        "full": data,
        "discover": discover,
        "saved": base,
        # Resolve old bookmarks across sources without uploading personal URLs.
        "bookmarks": dict(base, items=[r for r in rows if r.get("sources")]),
        "health": base,
        "history": dict(base, history=data["history"]),
    }


class RadarCache:
    def __init__(self):
        self.client = None
        self.lock = threading.Lock()
        self.invalidate()
        socket = os.getenv("RADAR_REDIS_SOCKET")
        if socket:
            from redis import Redis
            from redis.exceptions import RedisError

            self.redis_error = RedisError
            self.client = Redis(
                unix_socket_path=socket, socket_timeout=0.35, socket_connect_timeout=0.2
            )

    def invalidate(self):
        self.version = secrets.token_hex(10)

    def get(self, view, build, busy):
        if self.client is None:
            return pack(views(build())[view]), "BYPASS"
        # Never use a previous minute's expiry decisions, or pre-review results.
        prefix = f"radar:{self.version}:{int(time.time() // 60)}:{int(busy)}:"
        try:
            payload = self.client.get(prefix + view)
            if payload is not None:
                return payload, "HIT"
            with self.lock:
                payload = self.client.get(prefix + view)
                if payload is not None:
                    return payload, "HIT"
                data = build()
                values = {name: pack(part) for name, part in views(data).items()}
                try:
                    with self.client.pipeline() as pipe:
                        for name, value in values.items():
                            pipe.set(prefix + name, value, ex=65)
                        pipe.execute()
                except self.redis_error:
                    return values[view], "BYPASS"
                return values[view], "MISS"
        except self.redis_error:
            return pack(views(build())[view]), "BYPASS"
