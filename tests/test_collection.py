from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from urllib.error import HTTPError

from scripts.discover import scan


class ScanTests(TestCase):
    @patch("scripts.discover.time.sleep")
    def test_retry_timeout_but_stop_on_access_denial(self, sleep):
        calls = []

        def fetch(url):
            calls.append(url)
            if len(calls) < 3:
                raise TimeoutError()
            return '<a href="/e/test">上海 AI</a>'

        result = scan(fetch, site="AIEventNow")
        self.assertEqual([p["attempts"] for p in result["coverage"]], [3, 1])
        self.assertEqual(sleep.call_count, 2)

        def deny(url):
            raise HTTPError(url, 403, "Forbidden", {}, None)

        result = scan(deny, site="活动行", per_page=True)
        self.assertEqual([p["attempts"] for p in result["coverage"]], [1])
        self.assertEqual(sleep.call_count, 2)

    def test_calendar_times(self):
        html = '<article><a href="/event/a">活动</a><time datetime="2099-12-28T01:00:00Z"></time><time datetime="2099-12-28T10:00:00Z"></time></article>'
        row = scan(lambda _: html, site="联谱")["candidates"][0]
        self.assertEqual(row["end"], "2099-12-28T18:00:00+08:00")


class CatalogTests(TestCase):
    def setUp(self):
        from scripts.storage import Storage

        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = Storage(Path(temp.name))

    def test_partial_recovery_and_per_source_runs(self):
        from scripts.catalog import catalog, record
        from scripts.events import TZ
        from scripts.storage import read_items

        current = datetime(2026, 12, 28, 8, tzinfo=TZ)

        def fetch(url):
            if url.endswith(".ics"):
                return '<a href="/e/sh">上海 AI</a>'
            return '<a href="/e/hz">杭州 AI</a>'

        def partial(url):
            if url.endswith(".ics"):
                return ""
            return fetch(url)

        with self.store.db() as db:
            record(db, scan(fetch, site="AIEventNow", per_page=True), "手动")
            record(db, scan(partial, site="AIEventNow", per_page=True), "定时")
            live, health, _ = catalog(db, current)
            self.assertEqual(len(live), 2)
            self.assertEqual(
                [i["tags"]["city"][0] for i in live if i["stale"]], ["上海"]
            )
            self.assertEqual(health[0]["successes"], 1)
            self.assertEqual(health[0]["total"], 2)
            record(
                db,
                scan(
                    lambda _: '<a href="/events/sh">上海 AI</a>',
                    site="WaytoAGI",
                    per_page=True,
                ),
                "单独刷新",
            )
            self.assertEqual(len(catalog(db, current)[0]), 3)
            record(db, scan(fetch, site="AIEventNow", per_page=True), "定时")
            runs = list(db.execute("select added,count,items from runs order by id"))
            self.assertEqual([r["count"] for r in runs], [2, 1, 1, 2])
            self.assertEqual(runs[-1]["added"], 0)
            self.assertFalse(any(e["stale"] for e in catalog(db, current)[0]))
            self.assertEqual(len(read_items(runs[1]["items"])), 1)

    def test_expiry_keeps_ongoing_and_unknown(self):
        from scripts.catalog import expired
        from scripts.events import TZ

        current = datetime(2026, 12, 28, 18, tzinfo=TZ)
        self.assertTrue(
            expired(dict(date="2026-12-28", text="活动", time="09:00–17:00"), current)
        )
        self.assertFalse(
            expired(
                dict(date="2026-12-12", text="12/12 周六 09:00 – 1/3 展会"), current
            )
        )
        self.assertFalse(expired(dict(text="未知"), current))
