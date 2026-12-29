from datetime import datetime
from unittest import TestCase

from scripts.event_filters import prepare_filters
from scripts.catalog import expired
from scripts.event_query import query
from scripts.events import TZ
from scripts.conversation import plan_search

NOW = datetime(2026, 12, 29, 12, tzinfo=TZ)


def listing(city, **schedule):
    row = dict(tags=dict(city=[city]), text="", **schedule)
    prepare_filters(row)
    row["ended"] = expired(row, NOW)
    return row


class EventFilters(TestCase):
    def test_formats(self):
        rows = [listing(city) for city in ("线上", "线上+线下", "武汉", "未标明")]
        facets = query(rows, {})["facets"]
        self.assertNotIn("线上", facets["area"])
        self.assertEqual(set(facets["city"]), {"武汉", "未标明"})
        for mode in ("线上", "线下"):
            result = query(rows, dict(filters={"format": [mode]}))
            self.assertEqual(result["total"], 2)
        self.assertNotIn(
            "city", query(rows, dict(filters={"format": ["线上"]}))["facets"]
        )

    def test_time_boundaries(self):
        rows = [
            listing("上海", date="2026-12-30"),
            listing(
                "北京",
                date="2026-12-29",
                start="2026-12-29T04:00:00Z",
                end="2026-12-30T01:00:00Z",
            ),
            listing(
                "武汉",
                date="2026-12-29",
                start="2026-12-29T03:00:00Z",
                end="2026-12-29T04:00:00Z",
            ),
            listing("线上"),
        ]
        for status, expected in (
            ("已结束", [rows[2]]),
            ("进行中", [rows[0], rows[1], rows[3]]),
        ):
            result = query(rows, dict(period=status))
            self.assertEqual(result["items"], expected)
            self.assertEqual(set(result["facets"]["status"]), {"进行中", "已结束"})
        self.assertEqual(query(rows, dict(period="近30天已结束"))["total"], 1)
        self.assertEqual(query(rows, dict(period="未结束"))["total"], 3)

    def test_overnight_and_multi_day(self):
        for item in (
            dict(date="2026-12-28", time="23:30–01:30", text="活动"),
            dict(date="2026-12-27", text="12/27 周日 09:00 – 12/29 01:30 展会"),
        ):
            self.assertFalse(expired(item, NOW.replace(hour=1, minute=29)))
            self.assertTrue(expired(item, NOW.replace(hour=1, minute=30)))
        self.assertFalse(expired(dict(date="2026-12-29", text="展会"), NOW))

    def test_chat_filters(self):
        result = plan_search(
            "线上进行中的活动",
            "",
            NOW.date(),
            lambda *_: dict(changes=dict(city=["线上"]), reply=""),
        )
        self.assertEqual(result["changes"], dict(format=["线上"], status="进行中"))
