from datetime import date, datetime, timedelta
import os
import tempfile
import threading
import unittest
from unittest.mock import patch

from scripts.conversation import plan_search, schedule_info
from scripts.events import TZ

try:
    import flask
except ModuleNotFoundError:
    raise unittest.SkipTest("Web tests require requirements-web.txt")

from scripts.webapp import Radar, create_app
from pathlib import Path


def sample(text):
    rows = (
        [dict(url="https://example.org/a", city_hint="上海", text=text, site="列表")]
        if text
        else []
    )
    return dict(checked="2026-12-28T09:00:00+08:00", candidates=rows, coverage=[])


class ServiceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)

    @patch.dict(os.environ, {}, clear=True)
    def test_web_contract(self):
        app = create_app(self.folder, scheduler=False)
        routes = {rule.rule: rule for rule in app.url_map.iter_rules()}
        for method, paths in {
            "GET": (
                "/", "/<name>", "/admin", "/api/state", "/api/status",
                "/api/admin/session", "/api/admin/stats", "/api/admin/registrations",
                "/api/member/session",
            ),
            "POST": (
                "/api/chat", "/api/events", "/api/track", "/api/refresh", "/api/timer",
                "/api/admin/logout", "/api/member/send", "/api/member/login",
                "/api/member/logout", "/api/member/favorites",
            ),
        }.items():
            for path in paths:
                with self.subTest(path=path):
                    self.assertIn(path, routes)
                    self.assertEqual(routes[path].methods - {"HEAD", "OPTIONS"}, {method})
        # Request-size guards depend on these Flask endpoint names.
        self.assertEqual(routes["/api/chat"].endpoint, "chat")
        self.assertEqual(routes["/api/member/favorites"].endpoint, "member.favorites")

        client = app.test_client()
        for path in ("/app.js", "/member.js", "/admin.js"):
            with self.subTest(path=path), client.get(path) as response:
                self.assertEqual(response.status_code, 200)
                self.assertIn("javascript", response.mimetype)
                self.assertTrue(response.cache_control.no_store)
        state = client.get("/api/state?view=discover")
        events = client.post("/api/events", json={})
        for response in (state, events):
            self.assertEqual(response.status_code, 200)
            self.assertIsInstance(response.json["items"], list)
            self.assertIsInstance(response.json["total"], int)
            self.assertIsInstance(response.json["facets"], dict)
        self.assertIn("topicGroups", state.json)
        self.assertIn("citiesByArea", state.json)
        self.assertIn("alternatives", events.json)

    @patch.dict(os.environ, {"RADAR_REQUIRE_POSTGRES": "1"}, clear=True)
    def test_production_requires_postgres(self):
        with self.assertRaisesRegex(RuntimeError, "RADAR_DATABASE_URL"):
            create_app(self.folder, scheduler=False)

    @patch.dict(os.environ, {}, clear=True)
    def test_warm_next_minute_at_midnight(self):
        radar = Radar(self.folder)
        current = datetime(2026, 12, 31, 23, 59, 54, tzinfo=TZ)
        boundary = datetime(2027, 1, 1, tzinfo=TZ)
        with patch.object(radar.cache, "get") as get:
            key = radar.warm_snapshot(current)
            self.assertEqual(get.call_args.kwargs["minute"], int(boundary.timestamp() // 60))
            self.assertEqual(get.call_args.args[1]()["today"], "2027-01-01")
            radar.warm_snapshot(boundary, key)
            get.assert_called_once()
            radar.cache.invalidate()
            radar.warm_snapshot(boundary, key)
            self.assertEqual(get.call_count, 2)

    def test_snapshots(self):
        service = Radar(self.folder)
        service.save(sample("上海 免费"), "手动")
        service.save(sample("上海 收费"), "手动")
        service.save(sample(""), "手动")
        state = Radar(self.folder).state()
        self.assertEqual(state["active"], 2)
        self.assertEqual(state["history"][1]["changed"], 1)
        self.assertEqual(service.state(1)["items"][0]["text"], "上海 免费")
        self.assertEqual(service.state(offset=1)["history"][0]["id"], 2)

    def test_schedule_and_single_collection(self):
        release = threading.Event()
        service = Radar(self.folder, lambda: sample("活动" if release.wait(3) else ""))
        before = datetime(2026, 12, 28, 8, 59, tzinfo=TZ)
        due = before.replace(hour=9)
        service.configure(True, "09:00", before)
        self.assertFalse(service.start(before))
        self.assertTrue(service.start(due))
        self.assertFalse(service.start())
        release.set()
        self.assertTrue(service.busy.acquire(timeout=4))
        service.busy.release()
        self.assertFalse(Radar(self.folder).start(due))
        self.assertEqual(service.state()["history"][0]["reason"], "定时")

    def test_interval_survives_restart_and_skips_missed_runs(self):
        current = datetime(2026, 12, 28, 23, 58, tzinfo=TZ)
        service = Radar(self.folder, lambda: sample("免费"))
        service.configure(True, "09:00", current, 5)
        for elapsed in (0, 300, 1210):
            service = Radar(self.folder, lambda: sample("免费"))
            instant = current + timedelta(seconds=elapsed)
            self.assertTrue(service.start(instant))
            self.assertTrue(service.busy.acquire(timeout=4))
            service.busy.release()
            self.assertFalse(service.start(instant + timedelta(seconds=1)))
            self.assertFalse(service.start(instant + timedelta(seconds=280)))
        self.assertEqual(
            service.state()["timer"]["next_due"], int(current.timestamp()) + 1500
        )
        self.assertEqual(len(service.state()["history"]), 3)
        service.configure(False, "09:00", current, 5)
        self.assertFalse(service.start(current + timedelta(hours=1)))
        with self.assertRaises(ValueError):
            service.configure(True, "09:00", current, 1)

    def test_legacy_timer_and_history(self):
        import sqlite3

        with sqlite3.connect(self.folder / "radar.sqlite3") as db:
            db.executescript("""
            CREATE TABLE timer(id INTEGER PRIMARY KEY, enabled INTEGER, at TEXT, last TEXT);
            INSERT INTO timer VALUES(1,1,'08:00','2026-12-27');
            """)
        service = Radar(self.folder)
        self.assertEqual(service.state()["timer"]["at"], "08:00")
        self.assertEqual(service.state()["timer"]["interval_minutes"], 0)
        with service.db() as db:
            db.execute("""INSERT INTO runs(checked,reason,coverage,count,added,changed,items)
            VALUES('2026-12-27','手动','[]',1,0,0,'[{"url":"https://example.org/a","text":"旧"}]')""")
        service.save(sample("新"), "定时")
        self.assertEqual(service.state(1)["items"][0]["text"], "旧")
        self.assertEqual(service.state()["items"][0]["change"], "变更")

    @patch.dict(
        os.environ,
        RADAR_ORIGIN="https://localhost",
        RADAR_MANAGER_KEY="demo-test",
        RADAR_CHAT_LIMIT="1",
    )
    def test_anonymous_access(self):
        client = create_app(self.folder, scheduler=False).test_client()
        with client.get("/") as response:
            self.assertEqual(response.status_code, 200)
        self.assertNotIn(b"demo-test", client.get("/api/state").data)
        for query in ("view=health", "view=history", "run=7", "offset=1", "view=history&offset=5"):
            self.assertEqual(client.get("/api/state?" + query).status_code, 401)
        body = dict(enabled=True, at="09:30")
        self.assertEqual(client.post("/api/timer", json=body).status_code, 403)
        headers = {"X-Radar-Key": "demo-test"}
        self.assertEqual(
            client.post("/api/timer", headers=headers, json=body).status_code, 403
        )
        with patch("scripts.webapp.admin_auth.authorized", return_value=True):
            self.assertEqual(client.post("/api/timer", json=body).status_code, 200)
            self.assertEqual(
                client.post(
                    "/api/timer", json=dict(enabled=True, at="28:00")
                ).status_code,
                400,
            )
        self.assertEqual(
            client.post(
                "/api/refresh", headers={"Origin": "https://example.org"}, json={}
            ).status_code,
            403,
        )
        with patch(
            "scripts.webapp.plan_search", return_value=dict(changes={"city": ["杭州"]})
        ):
            self.assertEqual(
                client.post("/api/chat", json={"question": "杭州"}).status_code, 200
            )
            self.assertEqual(
                client.post("/api/chat", json={"question": "杭州"}).status_code, 429
            )

    def test_plan_validation(self):
        def fake(*args):
            return {
                "changes": {"city": ["上海"], "fee": ["不存在"], "unexpected": ["x"]},
                "reply": "ok",
            }

        plan = plan_search("上海", "", date.today(), fake)
        self.assertEqual(plan["changes"], {"city": ["上海"]})
        fallback = plan_search("杭州周末", "", date.today(), lambda *args: {})
        self.assertEqual(fallback["changes"], {"city": ["杭州"], "day": ["周末"]})

    def test_event_year(self):
        self.assertEqual(
            schedule_info("1/8 周五 18:00 大会", "2026-12-28")["date"], "2027-01-08"
        )
        self.assertEqual(schedule_info("1/8 周日 18:00 大会", "2026-12-28"), {})
