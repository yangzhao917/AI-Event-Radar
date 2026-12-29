import json
from datetime import datetime
from unittest import TestCase
from unittest.mock import patch

from scripts.catalog import enrich, expired
from scripts.discover import scan
from scripts.events import TZ
from scripts.modelscope_events import SITE, URL, event_row


def page(number, total, events):
    table = []

    def ref(value):
        index = len(table)
        table.append(None)
        if isinstance(value, dict):
            value = {f"_{ref(k)}": ref(v) for k, v in value.items()}
        elif isinstance(value, list):
            value = [ref(v) for v in value]
        table[index] = value
        return index

    ref(dict(raceListSeed=dict(page=number, total=total, list=events)))
    return (
        "window.__reactRouterContext.streamController.enqueue("
        + json.dumps(json.dumps(table))
        + ")"
    )


def listing(eid, **fields):
    return dict(
        Id=eid,
        Title="上海开发者大会",
        Status=1,
        RegistrationDeadline=4070880000,
        OrganizerInfo=[dict(Name="主办方")],
        **fields,
    )


class ModelScopeEvents(TestCase):
    @patch("scripts.modelscope_events.time.sleep")
    def test_paginated_list_and_signup(self, sleep):
        pages = {
            URL: page(1, 2, [listing(7, Category="Medal_Rewards")]),
            URL + "?page=2": page(
                2, 2, [listing(8, SignUpUrl="https://example.org/join")]
            ),
        }
        result = scan(pages.__getitem__, site=SITE)
        self.assertEqual(result["coverage"][0]["matched"], 1)
        item = enrich(result["candidates"][0], result["checked"])
        self.assertNotIn("date", item)
        self.assertEqual(item["url"], URL + "/8")
        self.assertEqual(item["tags"]["city"], ["上海"])
        self.assertEqual(item["organizer"], "主办方")
        self.assertEqual(item["registrations"][0]["url"], "https://example.org/join")
        self.assertFalse(expired(item, datetime(2100, 1, 1, tzinfo=TZ)))

    @patch("scripts.modelscope_events.time.sleep")
    def test_fail_closed_on_partial_pages(self, sleep):
        first = page(1, 2, [listing(1)])
        for second in (
            "登录",
            first,
            page(2, 2, [listing(1)]),
            page(2, 3, [listing(2)]),
        ):
            result = scan(lambda url: first if url == URL else second, site=SITE)
            self.assertIn("error", result["coverage"][0])
            self.assertNotIn("matched", result["coverage"][0])
            self.assertFalse(result["candidates"])

    def test_dates_and_unsafe_links(self):
        content = json.dumps(
            [
                dict(
                    content=[
                        "root",
                        {},
                        ["span", {}, "活动时间：2099年12月31日 23:30-01:00"],
                    ]
                )
            ]
        )
        row = event_row(listing(1, Content=content, SignUpUrl="javascript:void(0)"), "")
        self.assertEqual(row["start"], "2099-12-31T23:30:00+08:00")
        self.assertEqual(row["end"], "2100-01-01T01:00:00+08:00")
        self.assertNotIn("publicSignup", row)
        row = event_row(
            listing(2, Brief="报名将于12月31日截止", EventLocation="线上直播"), ""
        )
        self.assertNotIn("start", row)
        self.assertEqual(row["city_hint"], "线上")
        self.assertTrue(expired(dict(sourceEnded=True), datetime.now(TZ)))
