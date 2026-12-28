"""Anonymous event batches and aggregate reports. Never expose visitor IDs to the dashboard."""

import hashlib
import re

SCHEMA = """
ALTER TABLE radar_actions ADD COLUMN IF NOT EXISTS page_id text,
 ADD COLUMN IF NOT EXISTS seq integer, ADD COLUMN IF NOT EXISTS event_key text,
 ADD COLUMN IF NOT EXISTS channel text, ADD COLUMN IF NOT EXISTS results int,
 ADD COLUMN IF NOT EXISTS seconds int, ADD COLUMN IF NOT EXISTS depth int;
CREATE UNIQUE INDEX IF NOT EXISTS radar_action_retry ON radar_actions(visitor,page_id,seq);
CREATE UNIQUE INDEX IF NOT EXISTS radar_action_exposed ON radar_actions(visitor,page_id,event_key) WHERE kind='exposure';
CREATE INDEX IF NOT EXISTS radar_action_retention ON radar_actions(visitor,at) WHERE kind='view';
CREATE INDEX IF NOT EXISTS radar_activity_lookup ON known_urls(url);
"""
SOURCES = {
    "wechat": "微信",
    "search": "搜索引擎",
    "github": "GitHub",
    "direct": "直接或未知",
    "internal": "站内",
    "other": "其他外站",
}
MODES = {"ai": "AI 对话", "keyword": "关键词", "filter": "筛选"}
EVENTS = {
    "open": "查看",
    "signup": "报名点击",
    "save": "收藏",
    "unsave": "取消收藏",
    "exposure": "曝光",
}
SKILL = {
    "skill_entry": "安装入口",
    "skill_copy": "复制指令",
    "skill_cli": "复制命令",
    "skill_codex": "打开 Codex",
    "skill_read": "查看原文",
    "skill_zip": "下载点击",
}
VIEWS = {"view": "访问", "skill_view": "安装页"}
LABELS = {**EVENTS, **SKILL, **VIEWS, "search": "搜索"}


def key(text):
    return hashlib.sha256(text.encode()).hexdigest()[:32]


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(
        r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", value
    ):
        raise ValueError()
    return key(value)


def number(value, minimum, maximum):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError()
    return value


def batch(db, data, ip, agent):
    from .analytics import device, region, search_tags, now

    visitor = identifier(data.get("uid"))
    page = identifier(data.get("page"))
    events = data["events"]
    if not isinstance(events, list) or not 1 <= len(events) <= 32:
        raise ValueError()
    urls = set()
    for event in events:
        if not isinstance(event, dict) or not isinstance(event.get("kind"), str):
            raise ValueError()
        if event["kind"] in EVENTS:
            url = event.get("url")
            if not isinstance(url, str) or len(url) > 2048 or "\0" in url:
                raise ValueError()
            urls.add(url)
    names = {}
    if urls:
        names = {
            r["url"]: r["label"][:64]
            for r in db.execute(
                "SELECT url,label FROM known_urls WHERE url=ANY(%s)", (list(urls),)
            )
        }
    rows = []
    for e in events:
        kind = e["kind"]
        seq = number(e.get("seq"), 1, 2147483647)
        title = hardware = area = words = cities = facets = None
        channel = results = seconds = depth = activity = None
        if kind in VIEWS:
            source = e.get("source")
            if not isinstance(source, str) or source not in SOURCES or seq != 1:
                raise ValueError()
            channel = SOURCES[source]
            hardware = device(agent)
            area = region(ip)
        elif kind in EVENTS:
            if e["url"] not in names:
                continue
            title = names[e["url"]]
            activity = key(e["url"])
        elif kind == "search":
            results = number(e.get("total"), 0, 10000000)
            mode = e.get("mode")
            if not isinstance(mode, str) or mode not in MODES:
                raise ValueError()
            channel = MODES[mode]
            words, cities, facets = search_tags(e)
        elif kind == "progress":
            seconds = number(e.get("seconds"), 0, 90 * 86400)
            depth = number(e.get("depth"), 0, 100)
        elif kind not in SKILL:
            raise ValueError()
        rows.append(
            (
                now(),
                kind,
                visitor,
                hardware,
                area,
                title,
                words,
                cities,
                facets,
                page,
                seq,
                activity,
                channel,
                results,
                seconds,
                depth,
            )
        )
    if rows:
        with db.cursor() as cur:
            cur.executemany(
                """INSERT INTO radar_actions
            (at,kind,visitor,device,region,title,keywords,cities,facets,page_id,seq,event_key,channel,results,seconds,depth)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
                rows,
            )


def totals(db, span):
    return db.execute(
        """SELECT count(*) FILTER(WHERE kind='exposure') impressions,
    count(*) FILTER(WHERE kind='save') saves,count(*) FILTER(WHERE kind='unsave') unsaves,
    count(*) FILTER(WHERE results IS NOT NULL) measured_searches,count(*) FILTER(WHERE results=0) empty_searches,
    count(*) FILTER(WHERE kind='skill_view') skill_views,count(*) FILTER(WHERE kind='skill_zip') zip_clicks
    FROM radar_actions WHERE at>=%s AND at<%s AND page_id IS NOT NULL""",
        span,
    ).fetchone()


def report(db, span, today):
    out = {}
    # Join each card click to one exposure in the same page. Repeated clicks count once.
    cards = db.execute(
        """WITH per_card AS (
      SELECT visitor,page_id,event_key,max(title) title,bool_or(kind='exposure') seen,
      bool_or(kind IN ('open','signup')) clicked,count(*) FILTER(WHERE kind='save') saves,
      count(*) FILTER(WHERE kind='signup') joins
      FROM radar_actions WHERE at>=%s AND at<%s AND event_key IS NOT NULL GROUP BY visitor,page_id,event_key)
      SELECT event_key,max(title) label,count(*) FILTER(WHERE seen) impressions,
      count(*) FILTER(WHERE seen AND clicked) clicks,sum(saves)::int saves,sum(joins)::int joins
      FROM per_card GROUP BY event_key ORDER BY clicks DESC,impressions DESC,label""",
        span,
    ).fetchall()
    out["clicks"] = sum(row["clicks"] for row in cards)
    out["activities"] = [
        {k: v for k, v in row.items() if k != "event_key"} for row in cards[:15]
    ]
    out["engagement"] = db.execute(
        """WITH per_page AS (
        SELECT visitor,page_id,max(seconds) seconds,max(depth) depth FROM radar_actions
        WHERE at>=%s AND at<%s AND page_id IS NOT NULL GROUP BY visitor,page_id HAVING bool_or(kind='view'))
        SELECT count(*) pages,count(seconds) measured,round(avg(seconds))::int avg_seconds,
         round(avg(depth))::int avg_depth,count(*) FILTER(WHERE depth>=50) half,
         count(*) FILTER(WHERE depth>=90) bottom FROM per_page""",
        span,
    ).fetchone()
    for name, field, clause in [
        ("sources", "channel", "kind='view'"),
        ("modes", "channel", "kind='search'"),
        ("misses", "unnest(keywords||cities||facets)", "results=0"),
        ("favorites", "title", "kind='save'"),
    ]:
        out[name] = db.execute(
            f"""SELECT label,count(*) n FROM (
        SELECT DISTINCT visitor,page_id,seq,{field} label FROM radar_actions
        WHERE at>=%s AND at<%s AND page_id IS NOT NULL AND {clause}) s
        WHERE label IS NOT NULL GROUP BY label ORDER BY n DESC,label LIMIT 10""",
            span,
        ).fetchall()
    # Cohort is the first observed discovery visit. Exclude days still in progress.
    out["retention"] = db.execute(
        """WITH days AS (
      SELECT DISTINCT visitor,at::date d FROM radar_actions WHERE kind='view' AND visitor IS NOT NULL
      AND left(visitor,6)<>'nginx:'), first_visit AS (
      SELECT visitor,min(d) d FROM days GROUP BY visitor)
      SELECT n,count(f.visitor) eligible,count(r.visitor) returned FROM (VALUES(1),(7),(30)) AS lag(n)
      LEFT JOIN first_visit f ON f.d+n>=%s AND f.d+n<%s AND f.d+n<%s LEFT JOIN days r ON r.visitor=f.visitor AND r.d=f.d+n
      GROUP BY n ORDER BY n""",
        (*span, today),
    ).fetchall()
    # The primary conversion has no intermediate prerequisites. Classify the first
    # signup per visitor and retain the ordered five-step path as a separate breakdown.
    out["funnel"] = db.execute(
        """WITH actions AS (
      SELECT visitor,event_key,kind,at FROM radar_actions WHERE at>=%s AND at<%s AND page_id IS NOT NULL
      AND kind IN ('view','search','open','save','signup')),
    visits AS (SELECT visitor,min(at) t FROM actions WHERE kind='view' GROUP BY visitor),
    first_signup AS (
      SELECT DISTINCT ON (a.visitor) a.visitor,event_key,at AS clicked,v.t AS started
      FROM actions a JOIN visits v USING(visitor)
      WHERE kind='signup' AND at>=v.t ORDER BY a.visitor,at),
    prior AS (
      SELECT f.visitor,bool_or(a.kind='search') searched,
        bool_or(a.kind='open' AND a.event_key=f.event_key) opened,
        bool_or(a.kind='save' AND a.event_key=f.event_key) saved
      FROM first_signup f JOIN actions a USING(visitor)
      WHERE a.at>=f.started AND a.at<=f.clicked GROUP BY f.visitor),
    searches AS (SELECT a.visitor,min(at) t FROM actions a JOIN visits v USING(visitor)
       WHERE kind='search' AND at>=v.t GROUP BY a.visitor),
    opens AS (SELECT a.visitor,event_key,min(at) t FROM actions a JOIN searches s USING(visitor)
       WHERE kind='open' AND at>=s.t GROUP BY a.visitor,event_key),
    saves AS (SELECT a.visitor,event_key,min(at) t FROM actions a JOIN opens o USING(visitor,event_key)
       WHERE kind='save' AND at>=o.t GROUP BY a.visitor,event_key)
    SELECT (SELECT count(*) FROM visits) visits,(SELECT count(*) FROM searches) searches,
    (SELECT count(distinct visitor) FROM opens) opens,(SELECT count(distinct visitor) FROM saves) saves,
    (SELECT count(*) FROM prior) signups,
    (SELECT count(*) FROM prior WHERE NOT saved) without_save,
    (SELECT count(*) FROM prior WHERE NOT saved AND NOT opened AND NOT searched) direct,
    (SELECT count(*) FROM prior WHERE searched) after_search,
    (SELECT count(*) FROM prior WHERE opened) after_open,
    (SELECT count(*) FROM prior WHERE saved) after_save,
    count(distinct a.visitor) full_path FROM actions a JOIN saves s USING(visitor,event_key)
    WHERE kind='signup' AND at>=s.t""",
        span,
    ).fetchone()
    paths = db.execute(
        """WITH steps AS (
      SELECT visitor,at,seq,kind,lag(kind) OVER w prev,lag(at) OVER w previous_at FROM radar_actions
      WHERE at>=%s AND at<%s AND page_id IS NOT NULL AND kind NOT IN ('progress','exposure')
      WINDOW w AS (PARTITION BY visitor ORDER BY at,seq)),
    sessions AS (SELECT *,sum(CASE WHEN at-previous_at>interval '30 minutes' THEN 1 ELSE 0 END)
      OVER(PARTITION BY visitor ORDER BY at,seq) visit FROM steps),
    paths AS (SELECT visitor,visit,(array_agg(kind ORDER BY at,seq))[1:6] path
       FROM sessions WHERE kind IS DISTINCT FROM prev OR at-previous_at>interval '30 minutes' GROUP BY visitor,visit)
    SELECT path,count(*) n FROM paths WHERE cardinality(path)>1 GROUP BY path ORDER BY n DESC,path LIMIT 8""",
        span,
    ).fetchall()
    out["paths"] = [
        dict(label=" → ".join(LABELS.get(x, "其他") for x in row["path"]), n=row["n"])
        for row in paths
    ]
    skill = db.execute(
        """SELECT kind,count(*) n,count(distinct visitor) uv FROM radar_actions
      WHERE at>=%s AND at<%s AND left(kind,6)='skill_' GROUP BY kind""",
        span,
    ).fetchall()
    counts = {r["kind"]: r for r in skill}
    out["skill"] = [
        dict(
            label=label,
            n=counts.get(k, {}).get("n", 0),
            uv=counts.get(k, {}).get("uv", 0),
        )
        for k, label in {"skill_view": "访问安装页", **SKILL}.items()
    ]
    out["downloads"] = db.execute(
        """SELECT count(*) FILTER(WHERE route='skill_zip') zip,
       count(*) FILTER(WHERE route='skill_manifest') manifest FROM radar_access
       WHERE at>=%s AND at<%s AND status IN (200,206)""",
        span,
    ).fetchone()
    return out
