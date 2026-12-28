from datetime import date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from scripts.catalog import catalog, record
from scripts.events import TZ
from scripts.priority import priority
from scripts.registrations import CALENDARS, calendar_rows, registration, supplements
from scripts.storage import Storage


class RegistrationTests(TestCase):
    def test_geo_and_folded_ical(self):
        page = next(iter(CALENDARS))
        body = r"""BEGIN:VCALENDAR
PRODID:-//Luma//Host//EN
BEGIN:VEVENT
SUMMARY:AI
 Meetup
DTSTART:20270103T170000Z
DTEND:20270103T190000Z
DESCRIPTION:Get up-to-date information at: https://luma.com/abcd1234\n
GEO:31.23;121.47
END:VEVENT
END:VCALENDAR"""
        (row,) = calendar_rows(body, page)
        self.assertEqual(row["start"], "2027-01-04T01:00:00+08:00")
        self.assertEqual(row["text"], "AIMeetup 上海")
        self.assertEqual(calendar_rows(body.replace("31.23", "51.23"), page)[0]["city_hint"], "未标明")
        with self.assertRaises(ValueError):
            calendar_rows(body[:-5], page)

    def test_public_link(self):
        for url in [
            "https://luma.com/discover",
            "https://lu.ma/user/aa",
            "https://luma.com.example.org/abc",
            "http://huodongxing.com/event/1",
        ]:
            self.assertIsNone(registration(url))
        self.assertEqual(
            registration("https://lu.ma/abc?k=private"),
            ("Luma", "https://luma.com/abc"),
        )

    def test_priority(self):
        today = date(2026, 12, 28)
        rows = [
            {"text": t}
            for t in [
                "01/02 周六 13:00 AI 开发者实战",
                "01/02 周六 13:00 AI",
                "AI 训练营",
            ]
        ]
        scores = [priority(row, today)[0] for row in rows]
        self.assertGreater(scores[0], scores[1])
        self.assertGreater(scores[1], scores[2])

    @patch("scripts.registrations.time.sleep")
    def test_registration_cache_and_merge(self, _):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            base = "https://aieventnow.com/"
            url = "https://aieventnow.com/e/a/"
            source = dict(
                site="AIEventNow", city_hint="上海", text="AI 实战", url=url, page=base
            )
            calls = []

            def fetch(link):
                calls.append(link)
                return '<script type="application/ld+json">{"@type":"Event","url":"https://aieventnow.com/e/a/","offers":{"url":"https://www.huodongxing.com/event/123?ref=xy"}}</script>'

            for _ in range(2):
                rows = [source]
                checks = [dict(site="AIEventNow", page=base, matched=1)]
                supplements(["活动行"], rows, checks, fetch, root)
            self.assertEqual(calls, [url])
            current = datetime.now(TZ)
            with Storage(root).db() as db:
                record(
                    db,
                    dict(checked=current.isoformat(), coverage=checks, candidates=rows),
                    "定时",
                )
                items, _, _ = catalog(db, current)
                self.assertEqual(len(items), 1)
                self.assertEqual(items[0]["tags"]["site"], ["AIEventNow", "活动行"])
                self.assertEqual(
                    items[0]["registration"], "https://www.huodongxing.com/event/123"
                )

    def test_original_source_without_offers(self):
        from scripts.registrations import detail_link

        page = '<script type="application/ld+json">{"@type":"Event","url":"https://aieventnow.com/e/a/"}</script><h2>信息来源</h2><p>原文：<a href="https://www.huodongxing.com/event/123?ref=abc">活动行</a>'
        self.assertEqual(
            detail_link(page, "https://aieventnow.com/e/a/"),
            ("活动行", "https://www.huodongxing.com/event/123"),
        )

    def test_public_signup_only(self):
        from scripts.lianpu_signup import parse_detail

        url = "https://lianpu.com/event/demo"
        body = '<script type="application/ld+json">{"@type":"Event","url":"https://lianpu.com/event/demo","location":{"name":"上海","address":{"name":"徐汇"}},"organizer":{"name":"AI Club"}}</script>报名方式</h2><img src="https://assets.qundaosys.com/uploads/rich-text/a.webp" alt="报名二维码"></section>'

        def decode(_):
            return [
                "https://example.org/event/1",
                "https://www.huodongxing.com/event/234?from=aa",
            ]

        self.assertEqual(
            parse_detail(body, url, "上海", registration, decode),
            dict(
                url="https://www.huodongxing.com/event/234",
                venue="徐汇",
                organizer="AI Club",
            ),
        )
        self.assertIsNone(parse_detail(body, url, "杭州", registration, decode))
        self.assertIsNone(
            parse_detail(
                body.replace("assets.qundaosys.com", "example.com"),
                url,
                "上海",
                registration,
                decode,
            )
        )

    def test_two_sources_one_signup(self):
        now = datetime.now(TZ)
        with TemporaryDirectory() as folder, Storage(Path(folder)).db() as db:
            candidates = []
            pages = []
            for site, base in (
                ("联谱", "https://lianpu.com/"),
                ("AIEventNow", "https://aieventnow.com/"),
            ):
                url = base + "/example"
                row = dict(
                    url=url, site=site, page=base, city_hint="上海", text="AI workshop"
                )
                candidates.extend(
                    [
                        row,
                        dict(
                            row,
                            site="活动行",
                            url="https://www.huodongxing.com/event/123",
                            page=base + "#huodongxing",
                            via=site,
                            sourceUrl=url,
                            linkChecked=now.isoformat(),
                            venue="徐汇" if site == "联谱" else "",
                        ),
                    ]
                )
                pages.extend(
                    [
                        dict(site=site, page=base, matched=1),
                        dict(site="活动行", page=base + "#huodongxing", matched=1),
                    ]
                )
            record(
                db,
                dict(checked=now.isoformat(), coverage=pages, candidates=candidates),
                "定时",
            )
            rows, _, _ = catalog(db, now)
            self.assertEqual(len(rows), 1)
            self.assertEqual(
                set(rows[0]["tags"]["site"]), {"活动行", "联谱", "AIEventNow"}
            )
            self.assertEqual(rows[0]["venue"], "徐汇")
            self.assertEqual(len(rows[0]["signupSources"]), 2)

    @patch("scripts.lianpu_signup.time.sleep")
    @patch("scripts.lianpu_signup.download", return_value=b"detail")
    @patch(
        "scripts.lianpu_signup.parse_detail",
        return_value={"url": "https://www.huodongxing.com/event/123"},
    )
    def test_scheduled_qr_skips_expired_and_reuses_good_results(
        self, parse, download, sleep
    ):
        from scripts.lianpu_signup import collect_qr
        from scripts.registrations import write_cache

        base = "https://lianpu.com/"
        with TemporaryDirectory() as tmp:
            for _ in range(2):
                checks = [dict(page=base, matched=2)]
                rows = [
                    dict(
                        site="联谱",
                        city_hint="上海",
                        text="AI 活动",
                        page=base,
                        url="https://lianpu.com/event/" + year,
                        start=year + "-01-01T13:00:00+08:00",
                        end=year + "-01-01T17:00:00+08:00",
                    )
                    for year in ("2000", "2099")
                ]
                collect_qr(rows, checks, Path(tmp), registration, write_cache)
                self.assertEqual(checks[1]["matched"], 1)
                self.assertEqual(rows[-1]["sourceUrl"], "https://lianpu.com/event/2099")
            download.assert_called_once_with("https://lianpu.com/event/2099")
            self.assertEqual(checks[1]["attempts"], 0)
