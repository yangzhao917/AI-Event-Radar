"""Read aggregate metrics for the dashboard and daily rollups."""

from .. import behavior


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


def breakdown(db, span, period):
    result = {}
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
