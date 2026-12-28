import os
import uuid
from datetime import timedelta
from unittest import TestCase, skipUnless
from scripts import analytics, behavior


class BehaviorTests(TestCase):
    def test_anonymous_key_matches_existing_view(self):
        uid = str(uuid.uuid4())
        self.assertEqual(behavior.identifier(uid), behavior.key(uid))
        for bad in [None, 123, "phone", "-" * 36, "https://example.com"]:
            with self.assertRaises(ValueError):
                behavior.identifier(bad)

    def test_invalid_event_batch(self):
        base = dict(uid=str(uuid.uuid4()), page=str(uuid.uuid4()))
        for items in [
            [],
            [{}] * 33,
            [dict(kind="view", seq=1, source="unknown URL")],
            [dict(kind="progress", seq=2, depth=101, seconds=0)],
            [dict(kind="search", seq=2, mode="ai", total=True)],
        ]:
            with self.assertRaises(ValueError):
                behavior.batch(None, dict(base, events=items), "127.0.0.1", "test")


@skipUnless(os.getenv("RADAR_TEST_PG"), "Requires isolated PostgreSQL schema")
class PostgresBehaviorTests(TestCase):
    def setUp(self):
        import psycopg
        from psycopg.rows import dict_row

        self.db = psycopg.connect(os.environ["RADAR_TEST_PG"], row_factory=dict_row)
        self.addCleanup(self.db.close)
        schema = "behavior_test_" + uuid.uuid4().hex
        self.db.execute("CREATE SCHEMA " + schema)
        self.db.execute("SET LOCAL search_path TO " + schema)
        self.db.execute("CREATE TABLE known_urls(url text,label text)")
        self.db.execute(
            "INSERT INTO known_urls VALUES ('one','测试活动'),('two','另一场')"
        )
        self.db.execute(analytics.SCHEMA)
        self.db.execute(behavior.SCHEMA)

    def test_funnel_and_replay(self):
        view = dict(kind="view", source="wechat")
        search = dict(kind="search", mode="keyword", total=0, keyword="上海 机密字串")

        def record(events, uid):
            page = str(uuid.uuid4())
            batch = dict(
                uid=uid,
                page=page,
                events=[dict(seq=i + 1, **v) for i, v in enumerate(events)],
            )
            for _ in range(2):
                behavior.batch(self.db, batch, "127.0.0.1", "test")

        uid = str(uuid.uuid4())
        record(
            [view, search]
            + [
                dict(kind=k, url="one")
                for k in [
                    "exposure",
                    "exposure",
                    "open",
                    "open",
                    "save",
                    "signup",
                    "unsave",
                ]
            ]
            + [dict(kind="progress", seconds=35, depth=75), dict(kind="skill_entry")],
            uid,
        )
        record(
            [dict(kind="skill_view", source="internal"), dict(kind="skill_zip")], uid
        )
        record(
            [
                view,
                search,
                dict(kind="open", url="one"),
                dict(kind="save", url="two"),
                dict(kind="signup", url="two"),
            ],
            str(uuid.uuid4()),
        )
        record(
            [view, dict(kind="signup", url="one"), dict(kind="signup", url="one")],
            str(uuid.uuid4()),
        )
        d = analytics.report(self.db, "today")
        b = d["behavior"]
        self.assertEqual(
            b["funnel"],
            dict(
                visits=3,
                searches=2,
                opens=2,
                saves=1,
                signups=3,
                full_path=1,
                direct=1,
                without_save=1,
                after_search=2,
                after_open=1,
                after_save=2,
            ),
        )
        self.assertEqual(
            (d["impressions"], b["clicks"], d["empty_searches"], d["zip_clicks"]),
            (1, 1, 2, 1),
        )
        self.assertEqual(b["engagement"]["avg_depth"], 75)
        self.assertNotIn("机密字串", str(d))
        self.assertNotIn(uid, str(d))

    def test_retention_excludes_partial_days(self):
        for gap in (1, 7, 30):
            for offset in [0, 1]:
                visitor = uuid.uuid4().hex
                for age in [gap + offset, offset]:
                    self.db.execute(
                        "INSERT INTO radar_actions(at,kind,visitor) VALUES(%s,'view',%s)",
                        (analytics.now() - timedelta(days=age), visitor),
                    )
        result = analytics.report(self.db, "yesterday")["behavior"]["retention"]
        self.assertEqual([(r["eligible"], r["returned"]) for r in result], [(1, 1)] * 3)
        # The visitor who arrived seven days ago also had a D1 observation day
        # inside this week, but did not return on that day.
        week = analytics.report(self.db, "week")["behavior"]["retention"]
        self.assertEqual(
            [(r["eligible"], r["returned"]) for r in week], [(2, 1), (1, 1), (1, 1)]
        )
