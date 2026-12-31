"""Versioned snapshots are shared by view, never by user. POST bodies never go into Redis."""

import gzip
import json
import os
import secrets
import threading
import time
from collections import Counter, defaultdict

from .event_query import collect_facets, event_start, facet_options
from .search import UNKNOWN


DISCOVERY_PAGE_SIZE = 16


def encode(data):
    return json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode()


def pack(data):
    return gzip.compress(encode(data), compresslevel=3, mtime=0)


def views(data):
    # Public views need only a freshness marker, never channel logs or run details.
    base = {
        **data,
        "items": [],
        "health": [],
        "more": False,
        "history": [
            {"id": r["id"], "count": r["count"], "checked": r["checked"]}
            for r in data["history"][:1]
        ],
    }
    rows = data["items"]
    # Discover returns only the first page. Build choices from the whole snapshot first.
    values = defaultdict(Counter)
    cities_by_area = defaultdict(set)
    for row in rows:
        for area in row["tags"].get("area", []):
            cities_by_area[area].update(row["tags"]["city"])
        collect_facets(values, row)
    options = {}
    for key, labels in data["options"].items():
        options[key] = [
            label
            for label in labels
            if label != UNKNOWN and (key != "area" or label in values[key])
        ]
        if UNKNOWN in values[key]:
            options[key].append(UNKNOWN)
    cities = values["city"]
    options["city"] = list(cities)
    options["site"] = sorted(values["site"])
    discover = dict(
        base,
        items=sorted(rows, key=event_start, reverse=True)[:DISCOVERY_PAGE_SIZE],
        total=len(rows),
        options=options,
        cityCounts=cities,
        facets=facet_options(values),
        citiesByArea={area: sorted(names) for area, names in cities_by_area.items()},
        # Old shared links should still match zero rows instead of dropping the filter.
        knownAreas=data["options"].get("area", []),
    )
    return {
        "full": dict(base, items=rows),
        "discover": discover,
        "saved": base,
        # Resolve old bookmarks across sources without uploading personal URLs.
        "bookmarks": dict(base, items=[r for r in rows if r.get("sources")]),
        "health": dict(base, health=data.get("health", [])),
        "history": dict(base, history=data["history"], more=data.get("more", False)),
    }


class RadarCache:
    def __init__(self):
        self.client = None
        self.lock = threading.Lock()
        self.invalidate()
        socket = os.getenv("RADAR_REDIS_SOCKET")
        url = os.getenv("RADAR_REDIS_URL")
        if socket or url:
            from redis import Redis
            from redis.exceptions import RedisError

            self.redis_error = RedisError
            self.client = (
                Redis.from_url(
                    url, socket_timeout=0.35, socket_connect_timeout=0.2
                )
                if url
                else Redis(
                    unix_socket_path=socket,
                    socket_timeout=0.35,
                    socket_connect_timeout=0.2,
                )
            )

    def invalidate(self):
        self.version = secrets.token_hex(10)

    def get(self, view, build, busy, *, minute=None):
        if self.client is None:
            return pack(views(build())[view]), "BYPASS"
        # Never use a previous minute's expiry decisions, or pre-review results.
        if minute is None:
            minute = int(time.time() // 60)
        prefix = f"radar:{self.version}:{minute}:{int(busy)}:"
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
                            pipe.set(prefix + name, value, ex=75)
                        pipe.execute()
                except self.redis_error:
                    return values[view], "BYPASS"
                return values[view], "MISS"
        except self.redis_error:
            return pack(views(build())[view]), "BYPASS"
