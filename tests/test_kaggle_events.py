import json
from datetime import datetime
from unittest import TestCase
from unittest.mock import patch

from scripts.catalog import enrich, expired
from scripts.dedup import consolidate
from scripts.discover import scan
from scripts.event_filters import prepare_filters
from scripts.events import TZ
from scripts.kaggle_events import SITE, URL, competition_row


def contest(slug, **extra):
    return dict(
        competitionName=slug,
        title="Test competition",
        dateEnabled="2098-12-31T18:00:00Z",
        **extra,
    )


class KaggleTests(TestCase):
    def test_deadlines_and_online(self):
        url, row = competition_row(
            contest(
                "demo",
                deadline="2099-02-28T23:59:00Z",
                prohibitNewEntrantsExplicitDeadline="2099-02-21T23:59:00Z",
                hackathon=True,
            )
        )
        item = enrich(dict(row, url=url, site=SITE), "2099-01-01")
        self.assertEqual(item["date"], "2099-01-01")
        self.assertEqual(item["kaggleEntryDeadline"], "2099-02-22T07:59:00+08:00")
        now = datetime(2099, 2, 25, tzinfo=TZ)
        self.assertFalse(expired(item, now))
        self.assertTrue(expired(item, datetime(2099, 3, 1, 7, 59, tzinfo=TZ)))
        prepare_filters(item)
        self.assertEqual(item["tags"]["format"], ["线上"])
        self.assertEqual(item["tags"]["city"], [])
        self.assertIn("黑客松", item["tags"]["kind"])

    @patch("scripts.kaggle_events.time.sleep")
    def test_page_tokens_and_open_ended(self, sleep):
        def fetch(req):
            body = json.loads(req.data)
            if body["selector"]["listOption"] == "LIST_OPTION_COMPLETED":
                return json.dumps(
                    dict(
                        competitions=[
                            dict(
                                contest("old"),
                                dateEnabled="2000-01-01T00:00:00Z",
                                deadline="2001-01-01T00:00:00Z",
                            )
                        ],
                        totalResults=300,
                        nextPageToken="older",
                    )
                )
            if not body["pageToken"]:
                return json.dumps(
                    dict(
                        competitions=[contest("first")],
                        nextPageToken="next",
                        totalResults=2,
                    )
                )
            self.assertEqual(body["pageToken"], "next")
            return json.dumps(dict(competitions=[contest("second")], totalResults=2))

        result = scan(fetch, site=SITE)
        rows = [enrich(row, result["checked"]) for row in result["candidates"]]
        self.assertEqual([r["url"] for r in rows], [URL + "/first", URL + "/second"])
        for row in rows:
            row["ended"] = expired(row, datetime(2100, 1, 1, tzinfo=TZ))
            self.assertFalse(row["ended"])
            self.assertEqual(row["date"], "2099-01-01")
        self.assertEqual(len(consolidate(rows, {})[0]), 2)

    @patch("scripts.kaggle_events.time.sleep")
    def test_bad_page_does_not_replace_previous_results(self, sleep):
        for token in ("", "repeat"):
            result = scan(
                lambda req: json.dumps(
                    dict(
                        competitions=[contest("demo")],
                        totalResults=2,
                        nextPageToken=token,
                    )
                ),
                site=SITE,
            )
            self.assertIn("error", result["coverage"][0])
            self.assertFalse(result["candidates"])
        with self.assertRaises(ValueError):
            competition_row(contest("../bad"))
