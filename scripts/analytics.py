"""PostgreSQL analytics for the public radar. All timestamps are Shanghai local time."""

import hashlib
import ipaddress
import json
import logging
import os
import re
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path

from . import behavior
from .events import TZ
from .global_events import PLACES
from .regions import AREA_OPTIONS, CITY_PROVINCE
from .event_filters import FILTER_LABELS as LABELS, FILTER_OPTIONS as OPTIONS, STATUSES
from .search import RULES

LOG = logging.getLogger(__name__)
ACCESS = Path("/var/log/ai-event-radar/access.log")
SCHEMA = """
CREATE TABLE IF NOT EXISTS radar_access (
 at timestamp NOT NULL, route text NOT NULL, status int NOT NULL, ms int
);
CREATE INDEX IF NOT EXISTS radar_access_time ON radar_access(at);
CREATE TABLE IF NOT EXISTS radar_offsets (inode bigint PRIMARY KEY, pos bigint NOT NULL);
CREATE TABLE IF NOT EXISTS radar_actions (
 at timestamp NOT NULL, kind text NOT NULL, visitor text, device text, region text,
 title text, keywords text[], cities text[], facets text[]
);
CREATE INDEX IF NOT EXISTS radar_actions_time ON radar_actions(at);
CREATE TABLE IF NOT EXISTS radar_inference (
 at timestamp NOT NULL, task text NOT NULL, ok boolean, prompt bigint, completion bigint, cached bigint, yuan numeric(18,8)
);
CREATE INDEX IF NOT EXISTS radar_inference_time ON radar_inference(at);
CREATE TABLE IF NOT EXISTS radar_daily(day date PRIMARY KEY, metrics jsonb NOT NULL);
"""


def now():
    return datetime.now(TZ).replace(tzinfo=None)


def install(storage):
    with storage.db() as db:
        db.execute(SCHEMA)
        db.execute(behavior.SCHEMA)


def ingest(db, path=ACCESS):
    # Save file position in the same transaction as its rows, including after rotation.
    for file in [path.with_suffix(".log.1"), path]:
        if not file.exists():
            continue
        with file.open("rb") as stream:
            info = os.fstat(stream.fileno())
            old = db.execute(
                "SELECT pos FROM radar_offsets WHERE inode=%s", (info.st_ino,)
            ).fetchone()
            if old and old["pos"] <= info.st_size:
                stream.seek(old["pos"])
            start = stream.tell()
            rows = []
            for _ in range(20000):
                line = stream.readline()
                if not line.endswith(b"\n"):
                    stream.seek(-len(line), 1)
                    break
                stamp, route, status, duration = line.decode("ascii").split()
                rows.append(
                    (
                        datetime.fromtimestamp(float(stamp), TZ).replace(tzinfo=None),
                        route,
                        int(status),
                        round(float(duration) * 1000),
                    )
                )
            if stream.tell() == start:
                continue
            with db.cursor() as cur:
                cur.executemany("INSERT INTO radar_access VALUES (%s,%s,%s,%s)", rows)
            db.execute(
                "INSERT INTO radar_offsets VALUES (%s,%s) ON CONFLICT(inode) DO UPDATE SET pos=excluded.pos",
                (info.st_ino, stream.tell()),
            )


def summary(db, span):
    access = db.execute(
        """SELECT count(*) AS requests, count(*) FILTER(WHERE status>=400) AS errors,
    count(*) FILTER(WHERE status=429) AS limited, count(*) FILTER(WHERE status>=500) AS failures,
    round(avg(ms))::int AS avg_ms,
    percentile_disc(0.95) WITHIN GROUP (ORDER BY ms) AS p95
    FROM radar_access WHERE at>=%s AND at<%s""",
        span,
    ).fetchone()
    actions = db.execute(
        """SELECT count(*) FILTER(WHERE kind='view') AS pv,
    count(distinct visitor) FILTER(WHERE kind='view') AS uv,
    count(*) FILTER(WHERE kind='view' AND left(visitor,6)='nginx:') AS legacy_pv,
    count(distinct visitor) FILTER(WHERE kind='view' AND left(visitor,6)='nginx:') AS legacy_uv,
    count(*) FILTER(WHERE kind='search') AS searches,
    count(*) FILTER(WHERE kind='open') AS opens,
    count(*) FILTER(WHERE kind='signup') AS signups
    FROM radar_actions WHERE at>=%s AND at<%s""",
        span,
    ).fetchone()
    ai = db.execute(
        """SELECT count(*) AS calls, count(*) FILTER(WHERE task='chat') AS chats,
    count(*) FILTER(WHERE NOT ok) AS ai_errors, count(*) FILTER(WHERE yuan IS NULL) AS unpriced,
    coalesce(sum(prompt),0)::bigint AS prompt, coalesce(sum(completion),0)::bigint AS completion,
    coalesce(sum(cached),0)::bigint AS cached, coalesce(sum(yuan),0)::float AS cost
    FROM radar_inference WHERE at>=%s AND at<%s""",
        span,
    ).fetchone()
    return dict(**access, **actions, **ai, **behavior.totals(db, span))


def maintain(db, today):
    # Recompute yesterday for delayed records, backfill any missed summaries before deletion.
    first = db.execute("""SELECT min(d) AS d FROM (SELECT min(at)::date d FROM radar_access UNION ALL
    SELECT min(at)::date FROM radar_actions UNION ALL SELECT min(at)::date FROM radar_inference) t""").fetchone()[
        "d"
    ]
    if first:
        existing = {
            r["day"]
            for r in db.execute("SELECT day FROM radar_daily WHERE day>=%s", (first,))
        }
        while first < today:
            end = first + timedelta(days=1)
            if first not in existing or end == today:
                db.execute(
                    """INSERT INTO radar_daily VALUES (%s,%s::jsonb)
                ON CONFLICT(day) DO UPDATE SET metrics=excluded.metrics""",
                    (first, json.dumps(summary(db, (first, end)))),
                )
            first = end
    for table, days in [
        ("radar_access", 30),
        ("radar_actions", 90),
        ("radar_inference", 90),
    ]:
        db.execute(
            f"DELETE FROM {table} WHERE at < %s", (today - timedelta(days=days - 1),)
        )


def worker(storage):
    last = None
    wait = threading.Event()
    while True:
        try:
            current = now()
            with storage.db() as db:
                ingest(db)
                if last != current.date():
                    maintain(db, current.date())
            last = current.date()
        except Exception as exc:
            LOG.warning("统计日志导入延后 %s", type(exc).__name__)
        wait.wait(5)


def report(db, period):
    today = now().date()
    end = today if period == "yesterday" else today + timedelta(days=1)
    start = end - timedelta(
        days={"today": 1, "yesterday": 1, "week": 7, "month": 30}[period]
    )
    span = start, end
    result = summary(db, span)
    result["behavior"] = behavior.report(db, span, today)
    result["start"] = str(start)
    result["end"] = str(end - timedelta(days=1))
    for name, field, kind in [
        ("devices", "device", "view"),
        ("regions", "region", "view"),
        ("events", "title", "open"),
        ("joins", "title", "signup"),
        ("words", "unnest(keywords)", "search"),
        ("cities", "unnest(cities)", "search"),
        ("filters", "unnest(facets)", "search"),
    ]:
        result[name] = db.execute(
            f"""SELECT label,count(*) AS n FROM (SELECT {field} AS label FROM radar_actions
          WHERE at>=%s AND at<%s AND kind=%s) s WHERE label IS NOT NULL GROUP BY label ORDER BY n DESC,label LIMIT 10""",
            (*span, kind),
        ).fetchall()
    result["routes"] = db.execute(
        """SELECT route, count(*) AS n, round(avg(ms))::int AS ms,
      count(*) FILTER(WHERE status>=400) AS errors FROM radar_access WHERE at>=%s AND at<%s
      GROUP BY route ORDER BY n DESC""",
        span,
    ).fetchall()
    result["recent"] = db.execute(
        """SELECT to_char(at,'MM-DD HH24:MI:SS') AS stamp,route,status,ms FROM radar_access
      WHERE at>=%s AND at<%s AND (status>=400 OR ms>=2000) ORDER BY at DESC LIMIT 25""",
        span,
    ).fetchall()
    bucket = "hour" if period in ("today", "yesterday") else "day"
    result["trend"] = db.execute(
        f"""SELECT to_char(t,'{"HH24:MI" if bucket == "hour" else "MM-DD"}') AS label,
    count(visitor) AS pv,count(distinct visitor) AS uv,
    count(distinct visitor) FILTER(WHERE left(visitor,6)='nginx:') AS legacy_uv FROM generate_series(%s::timestamp,%s::timestamp-interval '1 {bucket}',interval '1 {bucket}') t
    LEFT JOIN radar_actions ON at>=t AND at<t+interval '1 {bucket}' AND kind='view' GROUP BY t ORDER BY t""",
        span,
    ).fetchall()
    return result


@lru_cache(maxsize=1)
def geo():
    from geoip2fast import GeoIP2Fast

    return GeoIP2Fast()


def region(ip):
    try:
        if not ipaddress.ip_address(ip).is_global:
            return "内网"
        place = geo().lookup(ip)
        return {
            "CN": "中国大陆",
            "TW": "中国台湾",
            "HK": "中国香港",
            "MO": "中国澳门",
            "US": "美国",
            "SG": "新加坡",
            "JP": "日本",
        }.get(place.country_code, place.country_name or "未知")
    except Exception:
        return "未知"


def device(agent):
    for name, pattern in [
        ("机器人", "bot|spider|slurp|crawler"),
        ("平板", "iPad|Tablet"),
        ("手机", "Android|iPhone|Mobile"),
    ]:
        if re.search(pattern, agent, re.I):
            return name
    return "桌面及其他"


TERMS = (
    set(PLACES)
    | {k for values in RULES.values() for k in values}
    | set(
        "DeepSeek ChatGPT Claude Codex OpenClaw OpenAI Gemini MCP RAG LLM AIGC AI 机器人 黑客松 开发者 大会 峰会 沙龙 读书会 创业 融资 招聘 免费 线下 线上 训练营 出海 大模型 智能体 具身智能 提示词 工作坊 创客".split()
    )
)


def search_tags(data):
    text = data.get("keyword", "")
    filters = data.get("filters", {})
    if not isinstance(text, str) or not isinstance(filters, dict):
        raise ValueError()
    # Only canonical public labels, never substrings supplied by the browser.
    words = sorted(
        t
        for t in TERMS
        if (
            re.search(r"(?<![a-z])" + re.escape(t) + r"(?![a-z])", text, re.I)
            if t.isascii()
            else t in text
        )
    )
    facets = []
    cities = set(words) & set(PLACES)
    for k, values in filters.items():
        if k not in LABELS or not isinstance(values, list):
            continue
        choices = (
            dict.fromkeys([*PLACES, *CITY_PROVINCE])
            if k == "city"
            else OPTIONS.get(k, [])
        )
        if k == "area":
            choices = AREA_OPTIONS
        if k == "site":
            from .discover import SITES

            choices = list(SITES) + ["活动行", "Luma"]
        for value in choices:
            if value in values:
                facets.append(LABELS[k] + " · " + value)
                if k == "city":
                    cities.add(value)
    if data.get("period") in ("未结束", "近30天已结束", *STATUSES):
        facets.append(data["period"])
    if data.get("exclude") is True:
        facets.append("排除推广")
    return words[:12], sorted(cities)[:12], facets[:25]


def action(db, data, ip, agent):
    if "events" in data:
        return behavior.batch(db, data, ip, agent)
    kind = data.get("kind")
    visitor = hardware = area = title = words = cities = facets = None
    if kind == "view":
        uid = data.get("uid")
        if not isinstance(uid, str) or not re.fullmatch("[a-f0-9-]{36}", uid):
            raise ValueError()
        visitor = hashlib.sha256(uid.encode()).hexdigest()[:32]
        hardware = device(agent)
        area = region(ip)
    elif kind == "search":
        words, cities, facets = search_tags(data)
    elif kind in ("open", "signup"):
        url = data.get("url")
        if not isinstance(url, str) or len(url) > 2048:
            raise ValueError()
        row = db.execute(
            "SELECT label FROM known_urls WHERE url=%s LIMIT 1", (url,)
        ).fetchone()
        if not row:
            raise ValueError()
        title = row["label"][:64]
    else:
        raise ValueError()
    db.execute(
        "INSERT INTO radar_actions(at,kind,visitor,device,region,title,keywords,cities,facets) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
        (now(), kind, visitor, hardware, area, title, words, cities, facets),
    )


def charge(stamp, usage):
    p = int(usage["prompt_tokens"])
    c = int(usage["completion_tokens"])
    cached = min(
        p,
        int(
            (usage.get("prompt_tokens_details") or {}).get(
                "cached_tokens", usage.get("prompt_cache_hit_tokens", 0)
            )
        ),
    )
    multiplier = 2 if 8 <= stamp.hour < 22 else 1
    return (
        p,
        c,
        cached,
        round(multiplier * (p - cached + 4 * c + 0.02 * cached) / 1000000, 8),
    )


@contextmanager
def meter(storage, task):
    stamp = now()
    usage = {}
    ok = False
    try:
        yield usage
        ok = True
    finally:
        if storage and storage.dsn:
            try:
                values = (
                    charge(stamp, usage)
                    if "prompt_tokens" in usage and "completion_tokens" in usage
                    else (None,) * 4
                )
                with storage.db() as db:
                    db.execute(
                        "INSERT INTO radar_inference VALUES (%s,%s,%s,%s,%s,%s,%s)",
                        (stamp, task, ok, *values),
                    )
            except Exception as exc:
                LOG.warning("计量未写入 %s", type(exc).__name__)
