import unittest
from scripts.discover import scan
from scripts.events import upcoming, report, picker, local, notice
from test_events import a, now, data


class RadarTests(unittest.TestCase):
    def test_scan(self):
        def fetch(url):
            if 'lianpu' in url:
                return '<title>安全验证</title>'
            if 'waytoagi' in url:
                return '<a href="/events/hz">杭州 AI</a><a href="/events/bj">北京</a>'
            if 'aieventnow' not in url:
                return ''
            return ('<a href="/e/1/?utm=1">上海</a><a href="/e/1/">上海 AI</a>'
                    '<a href="https://example.org/e/2/">外站</a>')
        result = scan(fetch)
        blocked = [page for page in result["coverage"] if page["site"] == "联谱"]
        self.assertEqual(len(blocked), 1)
        self.assertIn("需要验证", blocked[0]["error"])
        self.assertTrue(any("manual" in page for page in result["coverage"] if page["site"] == "去探索"))
        self.assertEqual([x["text"] for x in result["candidates"]], ["上海 AI", "杭州 AI","北京"])
        self.assertFalse(any(x["verified"] for x in result["candidates"]))

    def test_public_sources(self):
        def fetch(url):
            if "qutansuo" in url:
                return '<a href="/e/abc?ref=x">上海 AI</a><a href="/events">上海</a>'
            if "builderlab" in url:
                return ('<article>杭州 <b>AI 沙龙</b><a href="/a/demo">详情页</a></article>'
                        '<article>北京<a href="/a/other">详情页</a></article>')
            if "huodongxing" in url:
                return ''.join(f'<div class="search-tab-content-item-mesh">'
                               f'<a href="/event/{number}?utm=x">上海 AI</a>'
                               f'<span class="item-dress-pp">{place}</span></div>'
                               for number, place in enumerate(["线上活动", "上海浦东", "浙江杭州"]))
            if "luma" in url:
                return ('<a href="/calendar">Shanghai</a><script id="__NEXT_DATA__">'
                        '{"props":{"pageProps":{"initialData":{"featured_place":{"events":['
                        '{"event":{"url":"ai-day","name":"AI","geo_address_info":{"city":"Shanghai"}}},'
                        '{"event":{"url":"//evil.org","name":"上海"}},'
                        '{"event":{"url":"other","name":"Beijing"}}]}}}}}</script>')
            if "lianpu" in url:
                return '<a href="/event/one">杭州 AI</a>' if "shanghai" not in url else '<a href="/event/two">上海</a>'
            return ""

        result = scan(fetch)
        self.assertEqual({page["site"] for page in result["coverage"] if "manual" in page},
                         {"Luma", "去探索","联谱"})
        rows = {row["url"]: row for row in result["candidates"]}
        self.assertEqual(len(rows), 9)
        self.assertEqual(rows["https://www.huodongxing.com/event/0"]["city_hint"], "线上")
        self.assertEqual(rows["https://luma.com/other"]["city_hint"], "北京")
        self.assertEqual(rows["https://qutansuo.cn/e/abc"]["city_hint"], "上海")
        self.assertIn("AI 沙龙", rows["https://ai.builderlab.cn/a/demo"]["text"])
        self.assertEqual(rows["https://luma.com/ai-day"]["city_hint"], "上海")
        self.assertEqual(rows["https://www.huodongxing.com/event/1"]["city_hint"], "上海")
        self.assertEqual(rows["https://www.huodongxing.com/event/2"]["city_hint"], "杭州")
        self.assertEqual(rows["https://lianpu.com/event/one"]["city_hint"], "杭州")
        self.assertFalse(any(row["verified"] for row in rows.values()))

    def test_missing_city_list_does_not_hide_other_pages(self):
        def fetch(url):
            if url == "https://lianpu.com/":
                return '<a href="/event/demo">杭州 AI</a>'
            return ""

        result = scan(fetch)
        self.assertEqual([row["url"] for row in result["candidates"]],
                         ["https://lianpu.com/event/demo"])

    def test_deadline(self):
        prev = {a["id"]: dict(a, deadline=now.isoformat())}
        items = upcoming(prev, now)
        self.assertIn("可申请 → 报名关闭", report(items, prev))
        self.assertNotIn(a["url"], picker(items))
        with self.assertRaises(ValueError):
            notice(data, items, 1800)

    def test_status(self):
        for status in ("unknown", "closed", "full", "cancelled"):
            self.assertNotIn(a["url"], picker([(False, dict(a, status=status))]))
        self.assertIn("候补", notice(data, [(False, dict(a, status="waitlist"))], 1800)[0])
