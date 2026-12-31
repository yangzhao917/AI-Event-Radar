"""Persistence for activity snapshots, scheduler claims and AI usage."""

import json

from ..catalog import catalog, record
from ..dedup import consolidate, decisions, review_table
from ..event_quality import ensure_tables, assign_ids, clean_links, public_url
from ..storage import Storage, read_snapshot


class RadarRepository(Storage):
    def __init__(self, folder, dsn=None):
        super().__init__(folder, dsn)
        with self.db() as db:
            review_table(db)
            ensure_tables(db)

    def save(self, result, reason):
        with self.db() as db:
            record(db, result, reason)

    @staticmethod
    def history_page(db, offset):
        history = [
            dict(row)
            for row in db.execute(
                "SELECT id,checked,reason,coverage,count,added,changed FROM runs ORDER BY id DESC LIMIT 51 OFFSET %s",
                (offset,),
            )
        ]
        for row in history:
            row["coverage"] = json.loads(row["coverage"])
        return history

    def snapshot(self, current, run, offset):
        with self.db() as db:
            history = self.history_page(db, offset)
            dead = {r["url"] for r in db.execute("SELECT url FROM radar_link_checks WHERE misses>=2")}
            live, health, _ = catalog(db, current, include_recent=True, dead=dead)
            live = [row for row in live if public_url(row["url"])]
            live, stats = consolidate(live, decisions(db))
            for row in live:
                clean_links(row, dead, current)
            assign_ids(db, live)
            browsing = run is None
            if run is None:
                latest = db.execute(
                    "SELECT id FROM runs WHERE count>0 ORDER BY id DESC LIMIT 1"
                ).fetchone()
                run = latest["id"] if latest else None
            result = db.execute(
                "SELECT items,checked FROM runs WHERE id=%s", (run,)
            ).fetchone()

            snapshot = (
                read_snapshot(db, result["items"]) if not browsing and result else []
            )
            timer = dict(db.execute("SELECT * FROM timer").fetchone())

        return history, live, health, stats, run, result, snapshot, timer

    def full_scan_due(self, current, sites, interval_seconds=21600):
        from datetime import datetime

        sites = list(sites)
        if not sites:
            return True
        with self.db() as db:
            if self.dsn:
                rows = {
                    row["site"]: row
                    for row in db.execute(
                        "SELECT site,last_full FROM collection_checkpoints WHERE site=ANY(%s)",
                        (sites,),
                    )
                }
            else:
                placeholders = ",".join("?" for _ in sites)
                rows = {
                    row["site"]: row
                    for row in db.execute(
                        "SELECT site,last_full FROM collection_checkpoints WHERE site IN (" + placeholders + ")",
                        tuple(sites),
                    )
                }
        now_stamp = current.timestamp()
        for site in sites:
            row = rows.get(site)
            stamp = row["last_full"] if row else None
            if not stamp:
                return True
            if now_stamp - datetime.fromisoformat(stamp).timestamp() >= interval_seconds:
                return True
        return False

    def mark_collection(self, current, sites, full, successful):
        stamp = current.isoformat(timespec="seconds")
        with self.db() as db:
            for site in successful:
                if self.dsn:
                    if full:
                        db.execute(
                            """INSERT INTO collection_checkpoints(site,last_incremental,last_full)
                               VALUES(%s,%s,%s)
                               ON CONFLICT(site) DO UPDATE SET
                               last_incremental=excluded.last_incremental,last_full=excluded.last_full""",
                            (site, stamp, stamp),
                        )
                    else:
                        db.execute(
                            """INSERT INTO collection_checkpoints(site,last_incremental,last_full)
                               VALUES(%s,%s,NULL)
                               ON CONFLICT(site) DO UPDATE SET last_incremental=excluded.last_incremental""",
                            (site, stamp),
                        )
                else:
                    if full:
                        db.execute(
                            """INSERT INTO collection_checkpoints(site,last_incremental,last_full)
                               VALUES(?,?,?)
                               ON CONFLICT(site) DO UPDATE SET
                               last_incremental=excluded.last_incremental,last_full=excluded.last_full""",
                            (site, stamp, stamp),
                        )
                    else:
                        db.execute(
                            """INSERT INTO collection_checkpoints(site,last_incremental,last_full)
                               VALUES(?,?,NULL)
                               ON CONFLICT(site) DO UPDATE SET last_incremental=excluded.last_incremental""",
                            (site, stamp),
                        )

    def current_rows(self, current):
        with self.db() as db:
            return catalog(db, current, include_recent=True)[0]

    def latest(self):
        with self.db() as db:
            return db.execute("SELECT max(id) AS latest FROM runs").fetchone()["latest"]

    def configure(self, enabled, at, last, interval_minutes, current):
        with self.db() as db:
            db.execute(
                """UPDATE timer SET enabled=%s, at=%s, last=%s, interval_minutes=%s,
                next_due=CASE WHEN enabled=1 AND interval_minutes=%s AND %s=1 THEN next_due ELSE %s END
                WHERE id=1""",
                (
                    int(enabled),
                    at,
                    last,
                    interval_minutes,
                    interval_minutes,
                    int(enabled),
                    int(current.timestamp()) if enabled and interval_minutes else 0,
                ),
            )

    def claim(self, scheduled):
        day = scheduled.date().isoformat()
        with self.db() as db:
            # Atomically claim one run. Skip missed intervals after downtime.
            stamp = int(scheduled.timestamp())
            timer = db.execute("SELECT * FROM timer WHERE id=1").fetchone()
            interval = timer["interval_minutes"] * 60
            deadline = timer["next_due"]
            next_due = (
                stamp + interval - (stamp - deadline) % interval if interval else 0
            )
            due = db.execute(
                """UPDATE timer SET last=%s,next_due=%s
                WHERE id=1 AND enabled=1 AND interval_minutes=%s AND next_due=%s AND (
                (interval_minutes=0 AND at<=%s AND last<%s) OR
                (interval_minutes>0 AND next_due<=%s))""",
                (
                    day,
                    next_due,
                    timer["interval_minutes"],
                    deadline,
                    scheduled.strftime("%H:%M"),
                    day,
                    stamp,
                ),
            )

            return bool(due.rowcount)

    def reserve_chat(self, today, limit):
        with self.db() as db:
            db.execute(
                "INSERT INTO usage VALUES(%s,0) ON CONFLICT DO NOTHING",
                (today.isoformat(),),
            )
            changed = db.execute(
                "UPDATE usage SET calls=calls+1 WHERE day=%s AND calls<%s",
                (today.isoformat(), limit),
            )
            return bool(changed.rowcount)
