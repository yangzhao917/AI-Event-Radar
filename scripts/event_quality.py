"""Public event identity, link selection and bounded background checks."""

import hashlib
import http.client
import re
from collections import Counter
from datetime import datetime
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from .events import TZ, local
from .registrations import registration
from .storage import OfflineDatabase


def public_url(url):
    if not isinstance(url, str) or not url or re.search(r"[\s\\\x00-\x1f]", url):
        return False
    try:
        parts = urlsplit(url)
        return bool(
            parts.scheme in {"https", "http"}
            and parts.hostname
            and parts.username is None
            and parts.port in (None, 80, 443)
        )
    except ValueError:
        return False


def canonical(url):
    # Identity only. Preserve the original URL (including invitation parameters) for navigation.
    known = registration(url)
    if known:
        return known[1]
    parts = urlsplit(url)
    query = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if not k.lower().startswith("utm_") and k.lower() not in {"gclid", "fbclid"}
    ]
    return urlunsplit(
        (
            parts.scheme,
            parts.netloc.lower(),
            parts.path.rstrip("/"),
            urlencode(query),
            parts.fragment,
        )
    )


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()[:32]


def ensure_tables(db):
    db.execute(
        "CREATE TABLE IF NOT EXISTS radar_event_ids(alias TEXT PRIMARY KEY, event_id TEXT NOT NULL)"
    )
    db.execute("""CREATE TABLE IF NOT EXISTS radar_link_checks(
        url TEXT PRIMARY KEY, checked BIGINT NOT NULL, misses INTEGER NOT NULL, status INTEGER NOT NULL)""")


def assign_ids(db, rows):
    # An alias identifies a dated occurrence. Never correlate via a generic form URL.
    groups = []
    for row in rows:
        urls = [row["url"], *(s["url"] for s in row.get("sources", []))]
        urls.extend(
            s["url"] for s in row.get("registrations", []) if registration(s["url"])
        )
        groups.append(
            sorted(
                {
                    digest((row.get("date") or "") + "\n" + canonical(url))
                    for url in urls
                }
            )
        )
    counts = Counter(key for keys in groups for key in keys)
    known = {
        r["alias"]: r["event_id"]
        for r in db.execute("SELECT alias,event_id FROM radar_event_ids")
    }
    used = set()
    updates = []
    # If a previously merged cluster splits, only one current occurrence inherits the ID.
    for keys, row in sorted(zip(groups, rows), key=lambda x: (x[0], x[1]["url"])):
        unique = [k for k in keys if counts[k] == 1]
        previous = Counter(known[k] for k in unique if k in known)
        candidates = sorted(previous, key=lambda k: (-previous[k], k))
        candidates.extend("evt_" + k for k in unique)
        candidates.append(
            "evt_" + digest(row["url"] + str(row.get("date")) + str(row.get("time")))
        )
        row["eventId"] = next(k for k in candidates if k not in used)
        used.add(row["eventId"])
        updates.extend(
            (k, row["eventId"]) for k in unique if known.get(k) != row["eventId"]
        )
    if updates:
        sql = """INSERT INTO radar_event_ids VALUES(%s,%s)
                 ON CONFLICT(alias) DO UPDATE SET event_id=excluded.event_id"""
        cursor = db.cursor()
        try:
            cursor.executemany(
                sql.replace("%s", "?") if isinstance(db, OfflineDatabase) else sql,
                sorted(updates),
            )
        finally:
            cursor.close()


def clean_links(row, dead, current):
    choices = {}
    for entry in row.get("registrations", []):
        url = entry.get("url")
        if not public_url(url) or url in dead:
            continue
        key = canonical(url)
        entry = dict(entry, stale=bool(entry.get("stale") or row.get("stale")))
        if key not in choices or link_rank(entry) > link_rank(choices[key]):
            choices[key] = entry
    links = sorted(choices.values(), key=link_rank, reverse=True)
    if "registrations" in row:
        row["registrations"] = links
    for field in ("registration", "signupStale", "linkChecked"):
        row.pop(field, None)
    if links:
        best = links[0]
        row.update(
            registration=best["url"],
            signupStale=best["stale"],
            linkChecked=best.get("checked"),
        )
    closed = False
    for key in ("registrationDeadline", "kaggleEntryDeadline"):
        if row.get(key):
            try:
                closed = closed or local(row[key]) <= current
            except (ValueError, TypeError):
                pass
    if row.get("ended"):
        row["signupStatus"] = "ended"
    elif closed:
        row["signupStatus"] = "deadline"
    elif row.get("signupStale") or row.get("stale"):
        row["signupStatus"] = "stale"
    else:
        row["signupStatus"] = "unknown"


def link_rank(entry):
    return not entry.get("stale"), entry.get("checked") or "", entry["url"]


# Probe only fixed, public event routes. Never follow redirects or request arbitrary form URLs.
PROBE_PATHS = {
    "aieventnow.com": r"/e/[\w-]+/?",
    "luma.com": r"/[\w-]+/?",
    "modelscope.cn": r"/events/\d+/?",
    "ai.builderlab.cn": r"/a/[\w-]+/?",
    "lianpu.com": r"/event/[\w-]+/?",
}


def probe(url, confirm):
    parts = urlsplit(url)
    conn = http.client.HTTPSConnection(parts.netloc, timeout=3)
    try:
        conn.request(
            "GET" if confirm else "HEAD",
            parts.path,
            headers={"User-Agent": "AI-Event-Radar/1.0"},
        )
        return conn.getresponse().status
    except (OSError, http.client.HTTPException):
        return 0
    finally:
        conn.close()


def check_links(storage, result, fetch=probe):
    now = int(datetime.now(TZ).timestamp())
    with storage.db() as db:
        history = {r["url"]: r for r in db.execute("SELECT * FROM radar_link_checks")}
    blocked = {
        urlsplit(url).netloc
        for url, r in history.items()
        if r["status"] in (0, 401, 403, 429, 503) and now - r["checked"] < 3600
    }
    targets = {}
    for item in result["candidates"]:
        for url in (item.get("url"), item.get("publicSignup")):
            if not public_url(url):
                continue
            parts = urlsplit(url)
            path = PROBE_PATHS.get(parts.netloc)
            if (
                parts.netloc in blocked
                or not path
                or parts.scheme != "https"
                or parts.query
                or parts.fragment
                or not parts.path.isascii()
                or not re.fullmatch(path, parts.path)
            ):
                continue
            old = history.get(url)
            if old and now - old["checked"] < (3600 if old["misses"] == 1 else 86400):
                continue
            targets[url] = (
                0 if old and old["misses"] == 1 else 1,
                (item.get("end") or "9999") < result["checked"],
                old["checked"] if old else 0,
                item.get("start") or "9999",
            )
    hosts = set()
    for url in sorted(targets, key=targets.get):
        host = urlsplit(url).netloc
        if host in hosts:
            continue
        hosts.add(host)
        misses = history[url]["misses"] if url in history else 0
        code = fetch(url, misses > 0)
        if code in (404, 410):
            misses = min(misses + 1, 2)
        elif 200 <= code < 300:
            misses = 0
        with storage.db() as db:
            db.execute(
                """INSERT INTO radar_link_checks VALUES(%s,%s,%s,%s)
                ON CONFLICT(url) DO UPDATE SET checked=excluded.checked,
                misses=excluded.misses,status=excluded.status""",
                (url, now, misses, code),
            )
        if len(hosts) >= 5:
            break
