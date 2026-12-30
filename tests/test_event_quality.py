import unittest
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts.event_quality import assign_ids, check_links, clean_links, public_url
from scripts.event_query import query
from scripts.events import TZ
from scripts.repositories.radar import RadarRepository
from scripts.dedup import consolidate


def event(url, title="RAG 入门", **values):
    return (
        dict(
            url=url,
            title=title,
            text=title,
            date="2027-01-02",
            time="14:00",
            ended=False,
            tags={"city": ["上海"], "site": ["联谱"]},
        )
        | values
    )


class EventQuality(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.storage = RadarRepository(Path(folder.name))
        self.today = datetime(2027, 1, 1, tzinfo=TZ)

    def test_identity_survives_source_changes_and_split(self):
        a, b = event("https://a.cn/1", "上海大模型开发者大会"), event("https://b.cn/2", "上海大模型开发者大会")
        with self.storage.db() as db:
            assign_ids(db, [a])
            first = a["eventId"]
            merged, stats = consolidate([b, a], {})
            self.assertEqual(stats["after"], 1)
            assign_ids(db, merged)
            self.assertEqual(first, merged[0]["eventId"])
        with self.storage.db() as db:
            assign_ids(db, [b])
            self.assertEqual(first, b["eventId"])
            assign_ids(db, [b, a])
            self.assertNotEqual(a["eventId"], b["eventId"])
            later = dict(b, date="2027-01-03")
            assign_ids(db, [later, b])
            self.assertNotEqual(later["eventId"], b["eventId"])

    def test_tracking_link_is_not_a_second_session(self):
        a = event("https://a.cn/1?utm_source=feed", "技术交流")
        b = event("https://a.cn/1/", "另一渠道")
        self.assertEqual(len(consolidate([a, b], {})[0]), 1)
        b["time"] = "19:00"
        self.assertEqual(len(consolidate([a, b], {})[0]), 2)

    def test_link_selection_deadline_and_bad_urls(self):
        row = event(
            "https://a.cn",
            registrationDeadline="2026-12-31T23:59:59+08:00",
            registrations=[
                dict(url=url, stale=stale, checked=stamp)
                for url, stale, stamp in [
                    ("https://lu.ma/demo", True, "2027-01-01"),
                    ("https://luma.com/demo", False, "2026-12-30"),
                    ("https://a.cn/dead", False, "2027-01-01"),
                    ("javascript:alert(1)", False, "2027-01-01"),
                ]
            ],
        )
        clean_links(row, {"https://a.cn/dead"}, self.today)
        self.assertEqual("deadline", row["signupStatus"])
        self.assertFalse(row["ended"])
        self.assertEqual(row["registration"], "https://luma.com/demo")
        self.assertEqual(len(row["registrations"]), 1)
        self.assertFalse(public_url("https://[invalid"))

    def test_confirmation_and_recovery(self):
        url = "https://aieventnow.com/e/test/"
        data = dict(
            checked=self.today.isoformat(),
            candidates=[
                event("https://127.0.0.1/e/test/"),
                event("https://www.huodongxing.com/event/123"),
                event("https://aieventnow.com/e/test/?secret=1"),
                event(url),
            ],
        )
        calls = []
        for status, misses in [(404, 1), (429, 1), (410, 2), (200, 0)]:

            def fetch(target, confirm):
                calls.append((target, confirm))
                return status

            check_links(self.storage, data, fetch)
            check_links(self.storage, data, fetch)
            with self.storage.db() as db:
                self.assertEqual(
                    misses,
                    db.execute("SELECT misses FROM radar_link_checks").fetchone()[
                        "misses"
                    ],
                )
                db.execute("UPDATE radar_link_checks SET checked=0")
        self.assertEqual(calls, [(url, False), (url, True), (url, True), (url, True)])

    def test_search_relevance_and_paging(self):
        rows = [
            event("a", "storage training"),
            event("b", "讲座", text="RAG", date="2027-01-04"),
            event("c", "检索增强生成", eventId="c"),
            event("d", "ＲＡＧ、MCP", eventId="d"),
            event("e", "RAG MCP", ended=True),
        ]
        body = dict(topics=["RAG", "MCP"], expandTopics=True)
        results = query(rows, body)
        self.assertEqual([r["url"] for r in results["items"]], ["d", "c", "b", "e"])
        page = query(rows, dict(body, offset=1, limit=1))
        self.assertEqual(page["previousEventId"], "d")
        self.assertEqual(page["facets"], results["facets"])
        self.assertEqual(query(rows, dict(body, sort="date"))["items"][0]["url"], "b")
        self.assertEqual(query(rows, dict(body, expandTopics=False))["total"], 3)
