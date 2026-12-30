"""AI Event Radar. Serve via a single threaded Gunicorn worker behind Nginx."""

import argparse
import gzip
import json
import os
import re
import threading
import time
import traceback
from datetime import datetime
from pathlib import Path

from flask import Flask, abort, jsonify, request, send_from_directory

from . import admin_auth, analytics, members
from .catalog import catalog, record
from .conversation import MODEL, TOPIC_GROUPS, InputTooLong, plan_search
from .dedup import consolidate, decisions, review_pending, review_table
from .discover import SITES, scan
from .events import TZ
from .event_filters import AREAS, FILTER_LABELS, FILTER_OPTIONS, prepare_filters
from .radar_cache import RadarCache
from .event_query import query
from .search import RATINGS, UNKNOWN
from .storage import Storage, read_snapshot

WEB = Path(__file__).resolve().parents[1] / "web"
HOME = Path.home() / "Library/Application Support/AI-Event-Radar"


def now():
    return datetime.now(TZ)


class Radar(Storage):
    def __init__(self, folder, collector=scan, dsn=None):
        super().__init__(folder, dsn)
        with self.db() as db:
            review_table(db)
        self.cache = RadarCache()
        self.collector = collector
        self.busy = threading.Lock()

    def save(self, result, reason):
        with self.db() as db:
            record(db, result, reason)
        self.cache.invalidate()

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

    def state(self, run=None, offset=0):
        current = now()
        with self.db() as db:
            history = self.history_page(db, offset)
            live, health, _ = catalog(db, current, include_recent=True)
            live, stats = consolidate(live, decisions(db))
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
        items = live if browsing else snapshot
        # Older snapshots already contain tags. Apply new scopes without rewriting stored runs.
        for item in items:
            prepare_filters(item)
        return dict(
            history=history[:50],
            more=len(history) > 50,
            active=run,
            activeChecked=result["checked"] if result else None,
            health=health,
            expired=len(live) - stats["after"],
            dedup=stats,
            liveCount=sum(not item["ended"] for item in live),
            items=items,
            timer=timer,
            busy=self.busy.locked(),
            local=not os.getenv("RADAR_ORIGIN"),
            model=MODEL if os.getenv("ATOMENGINE_API_KEY") else None,
            labels=FILTER_LABELS,
            topicGroups=TOPIC_GROUPS,
            options=dict(FILTER_OPTIONS, area=AREAS),
            ratings=RATINGS,
            unknown=UNKNOWN,
            today=current.date().isoformat(),
        )

    def configure(self, enabled, at, current, interval_minutes=0):
        if type(interval_minutes) is not int or interval_minutes not in (
            0,
            5,
            10,
            15,
            30,
            60,
        ):
            raise ValueError("不支持的采集间隔")
        if type(enabled) is not bool or not re.fullmatch(
            r"(?:[01]\d|2[0-3]):[0-5]\d", at
        ):
            raise ValueError("请使用 24 小时时间")
        last = current.date().isoformat() if current.strftime("%H:%M") > at else ""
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

        self.cache.invalidate()

    def collect(self, reason, site):
        try:
            result = (
                self.collector(site=site, per_page=True)
                if self.collector is scan
                else self.collector()
            )
            self.save(result, reason)
            if self.collector is scan and os.getenv("ATOMENGINE_API_KEY"):
                try:
                    with self.db() as db:
                        rows, _, _ = catalog(db, now(), include_recent=True)
                    review_pending(self, rows)
                except Exception as exc:
                    print("活动复核延后", type(exc).__name__, flush=True)
        except Exception as exc:
            traceback.print_exc()
            self.save(
                dict(
                    checked=now().isoformat(timespec="seconds"),
                    candidates=[],
                    coverage=[dict(site="采集任务", error=str(exc)[:160])],
                ),
                reason,
            )
        finally:
            self.cache.invalidate()
            self.busy.release()
            if self.cache.client is not None:
                self.cache.get("discover", self.state, False)

    def start(self, scheduled=None, site=None):
        if not self.busy.acquire(blocking=False):
            return False
        try:
            if scheduled:
                day = scheduled.date().isoformat()
                with self.db() as db:
                    # Atomically claim one run. Skip missed intervals after downtime.
                    stamp = int(scheduled.timestamp())
                    timer = db.execute("SELECT * FROM timer WHERE id=1").fetchone()
                    interval = timer["interval_minutes"] * 60
                    deadline = timer["next_due"]
                    next_due = (
                        stamp + interval - (stamp - deadline) % interval
                        if interval
                        else 0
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
                    if not due.rowcount:
                        self.busy.release()
                        return False
            threading.Thread(
                target=self.collect,
                args=(
                    "定时" if scheduled else "单独刷新 · " + site if site else "手动",
                    site,
                ),
                daemon=True,
            ).start()
            return True
        except Exception:
            self.busy.release()
            raise

    def tick(self):
        delay = threading.Event()
        warmed_minute = None
        while True:
            try:
                current = now()
                self.start(current)
                if (
                    self.cache.client is not None
                    and not self.busy.locked()
                    and current.minute != warmed_minute
                ):
                    warmed_minute = current.minute
                    self.cache.get("discover", self.state, False)
            except Exception:
                traceback.print_exc()
            delay.wait(5)


def create_app(folder=None, seed=None, scheduler=True):
    app = Flask(__name__, static_folder=None)
    app.config["MAX_CONTENT_LENGTH"] = 16384
    radar = Radar(folder or Path(os.getenv("RADAR_DATA", HOME)))
    if seed and not radar.state()["history"]:
        radar.save(json.loads(seed.read_text(encoding="utf8")), "导入")

    # Keep large anonymous prompts from occupying all worker threads and memory.
    long_prompt = threading.BoundedSemaphore(1)

    @app.teardown_request
    def release_prompt_slot(error):
        if request.environ.pop("radar.long_prompt", False):
            long_prompt.release()

    @app.before_request
    def guard():
        origin = os.getenv("RADAR_ORIGIN")
        if origin and "https://" + request.host != origin:
            abort(403)
        if not origin and request.host.split(":")[0] not in ("localhost", "127.0.0.1"):
            abort(403)
        if request.method == "POST":
            if not request.is_json or request.headers.get("Origin") not in (
                None,
                origin or request.host_url.rstrip("/"),
            ):
                abort(403)
            if request.endpoint == "member.favorites":
                request.max_content_length = 8 * 1024 * 1024
            if request.endpoint == "chat":
                request.max_content_length = 8 * 1024 * 1024
                if (
                    request.content_length is None
                    or request.content_length > 256 * 1024
                ):
                    if not long_prompt.acquire(blocking=False):
                        return jsonify(error="正在处理另一条长文本，请稍后再试。"), 429
                    request.environ["radar.long_prompt"] = True
            if not isinstance(request.json, dict):
                abort(400)

    @app.after_request
    def headers(response):
        response.headers["Cache-Control"] = "no-store"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.get("/")
    @app.get("/<name>")
    def asset(name="index.html"):
        if name not in (
            "index.html",
            "app.js",
            "member.js",
            "masonry.js",
            "telemetry.js",
            "style.css",
            "radar.svg",
            "admin.css",
            "admin.js",
        ):
            abort(404)
        return send_from_directory(WEB, name)

    @app.get("/api/state")
    def state():
        run = request.args.get("run", type=int)
        if run is not None and not 0 < run < 2**63:
            abort(400)
        offset = request.args.get("offset", default=0, type=int)
        if not 0 <= offset <= 10000000:
            abort(400)
        if offset and run is None and request.args.get("view") == "history":
            with radar.db() as db:
                entries = radar.history_page(db, offset)
            return jsonify(history=entries[:50], more=len(entries) > 50)
        if run is not None or offset:
            return jsonify(radar.state(run, offset))
        view = request.args.get("view", "full")
        if view not in ("full", "discover", "health", "history", "saved", "bookmarks"):
            abort(400)
        payload, hit = radar.cache.get(view, radar.state, radar.busy.locked())
        compressed = request.accept_encodings["gzip"] > 0
        response = app.response_class(
            payload if compressed else gzip.decompress(payload),
            mimetype="application/json",
        )
        if compressed:
            response.headers["Content-Encoding"] = "gzip"
        response.headers["Vary"] = "Accept-Encoding"
        response.headers["X-Radar-Cache"] = hit
        return response

    @app.post("/api/events")
    def events():
        payload, hit = radar.cache.get("full", radar.state, radar.busy.locked())
        rows = json.loads(gzip.decompress(payload))["items"]
        try:
            result = query(rows, request.json)
        except ValueError:
            abort(400)
        response = jsonify(result)
        response.headers["X-Radar-Cache"] = hit
        return response

    @app.get("/api/status")
    def status():
        with radar.db() as db:
            latest = db.execute("SELECT max(id) AS latest FROM runs").fetchone()[
                "latest"
            ]
        return jsonify(busy=radar.busy.locked(), latest=latest)

    refresh_lock = threading.Lock()
    last_refresh = {}

    admin_auth.register(app, radar)
    members.register(app, radar)
    if radar.dsn:
        analytics.install(radar)
        if scheduler:
            threading.Thread(
                target=analytics.worker, args=(radar,), daemon=True
            ).start()

    def manager():
        return not os.getenv("RADAR_ORIGIN") or admin_auth.authorized(radar)

    @app.get("/api/admin/session")
    def admin_session():
        return jsonify(authenticated=admin_auth.authorized(radar))

    @app.get("/admin")
    def dashboard():
        return send_from_directory(WEB, "admin.html")

    @app.get("/api/admin/registrations")
    def registrations():
        if not admin_auth.authorized(radar):
            abort(401)
        offset = request.args.get("offset", default=0, type=int)
        if not 0 <= offset <= 10_000_000:
            abort(400)
        with radar.db() as db:
            return jsonify(admin_auth.registrations(db, offset))

    @app.get("/api/admin/stats")
    def statistics():
        if not admin_auth.authorized(radar):
            abort(401)
        period = request.args.get("period", "today")
        if period not in ("today", "yesterday", "week", "month"):
            abort(400)
        with radar.db() as db:
            return jsonify(analytics.report(db, period))

    @app.post("/api/track")
    def track():
        admin_auth.same_origin()
        if radar.dsn:
            try:
                with radar.db() as db:
                    analytics.action(
                        db,
                        request.json,
                        request.headers.get("X-Real-IP", request.remote_addr),
                        request.user_agent.string,
                    )
            except ValueError:
                abort(400)
        return "", 204

    @app.post("/api/refresh")
    def refresh():
        site = request.json.get("site")
        if site is not None and (not isinstance(site, str) or site not in SITES):
            abort(400)
        targets = [site] if site else list(SITES)
        with refresh_lock:
            if radar.busy.locked():
                return jsonify(error="正在采集，请稍后重试"), 409
            remaining = int(os.getenv("RADAR_REFRESH_SECONDS", "120")) - (
                time.monotonic()
                - max(last_refresh.get(name, -float("inf")) for name in targets)
            )
            if remaining > 0 and not manager():
                return jsonify(
                    error=f"刚刚已刷新，请 {int(remaining) + 1} 秒后重试"
                ), 429
            started = radar.start(site=site)
            if started:
                last_refresh.update(dict.fromkeys(targets, time.monotonic()))
            return jsonify(started=started)

    @app.post("/api/timer")
    def timer():
        if not manager():
            abort(403)
        if radar.dsn:
            admin_auth.same_origin()
        data = request.json
        try:
            radar.configure(
                data.get("enabled"),
                data.get("at"),
                now(),
                data.get("interval_minutes", 0),
            )
        except (ValueError, TypeError):
            abort(400)
        return jsonify(ok=True)

    @app.post("/api/chat")
    def chat():
        data = request.json
        question = data.get("question")
        context = data.get("context", "")
        if (
            not isinstance(question, str)
            or not question.strip()
            or not isinstance(context, str)
        ):
            abort(400)
        today = now().date()
        with radar.db() as db:
            db.execute(
                "INSERT INTO usage VALUES(%s,0) ON CONFLICT DO NOTHING",
                (today.isoformat(),),
            )
            changed = db.execute(
                "UPDATE usage SET calls=calls+1 WHERE day=%s AND calls<%s",
                (today.isoformat(), int(os.getenv("RADAR_CHAT_LIMIT", "400"))),
            )
            if not changed.rowcount:
                return jsonify(
                    error="今日 AI 搜索额度已用完，仍可用关键词和筛选条件"
                ), 429
        try:
            result = plan_search(question.strip(), context, today, storage=radar)
        except InputTooLong:
            return jsonify(error="已超出模型上下文长度，请缩短输入后重试。"), 413
        return jsonify(result), 503 if "error" in result else 200

    if scheduler:
        threading.Thread(target=radar.tick, daemon=True).start()
    return app


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--port", type=int, default=8765)
    cli.add_argument("--data", type=Path, default=HOME)
    cli.add_argument("--seed", type=Path)
    args = cli.parse_args()
    create_app(args.data, args.seed).run(host="127.0.0.1", port=args.port)
