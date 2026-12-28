from datetime import date, datetime
from unittest import TestCase
from scripts.conversation import interpret
from scripts.global_events import (
    TZ,
    scopes,
    in_window,
    feed_rows,
    clean_city,
    index_rows,
)


class Coverage(TestCase):
    def test_greater_china(self):
        for name in (
            "中国香港",
            "澳門",
            "臺北市",
            "台湾省高雄市",
            "澳门特别行政区",
            "台湾",
        ):
            groups = scopes(clean_city(name))
            self.assertIn("中国（含港澳台）", groups)
            self.assertIn("港澳台", groups)
        self.assertNotIn("港澳台", scopes("广州"))
        self.assertIn("海外", scopes("新加坡"))
        self.assertEqual(interpret("看看港澳台活动", date.today())["area"], ["港澳台"])
        self.assertEqual(interpret("台湾有哪些", date.today())["area"], ["台湾"])
        self.assertEqual(interpret("改为全国", date.today())["city"], [])

    def test_rolling_end_date_and_future(self):
        current = datetime(2026, 12, 28, 22, tzinfo=TZ)
        for end, keep in [
            ("2026-11-28T00:00:00+08:00", False),
            ("2026-11-28T00:01:00+08:00", True),
            ("2029-01-01T00:00:00+08:00", True),
        ]:
            self.assertEqual(in_window({"end": end}, current), keep)

    def test_calendar_and_public_index(self):
        url = "https://aieventnow.com/e/abc/"
        body = """BEGIN:VCALENDAR
BEGIN:VEVENT
DTSTART:20270101T170000Z
DTEND:20270101T180000Z
SUMMARY:香港 AI
 Meetup
LOCATION:香港·中环
URL:https://aieventnow.com/e/abc/
END:VEVENT
END:VCALENDAR"""
        row = feed_rows(body)[url]
        self.assertEqual(row["city_hint"], "香港")
        self.assertEqual(row["start"], "2027-01-02T01:00:00+08:00")
        with self.assertRaises(ValueError):
            feed_rows(body[:-4])
        page = '<script type="application/ld+json">{"mainEntity":{"itemListElement":[{"item":{"url":"https://aieventnow.com/e/abc/","name":"AI Meetup","startDate":"2027-01-02","location":{"address":{"addressLocality":"臺北市"}},"offers":{"url":"https://www.huodongxing.com/event/123"}}}]}}</script>'
        self.assertEqual(index_rows(page)[url]["city_hint"], "台北")
        self.assertEqual(
            index_rows(page)[url]["signupUrl"], "https://www.huodongxing.com/event/123"
        )
