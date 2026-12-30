import gzip
import json
import unittest
from unittest.mock import MagicMock, patch
from scripts.radar_cache import RadarCache, views
from scripts.event_query import query


def listing(i):
    return dict(
        url=str(i),
        text="活动",
        date="2030-01-01",
        ended=i % 2 == 0,
        variants=["上海 Agent 应用"],
        tags=dict(
            city=["上海"], site=["联谱", "活动行"], fee=["免费"], promotion=[], value=[]
        ),
    )


class RadarViews(unittest.TestCase):
    def setUp(self):
        self.data = dict(
            history=[dict(id=7, count=42, checked="2030-01-01", coverage=[])],
            items=[listing(i) for i in range(42)],
            options={},
        )

    def test_separate_views(self):
        parts = views(self.data)
        self.assertEqual(16, len(parts["discover"]["items"]))
        self.assertEqual(42, parts["discover"]["total"])
        self.assertEqual([], parts["health"]["items"])
        self.assertEqual([], parts["saved"]["items"])
        self.assertEqual(42, len(parts["full"]["items"]))
        self.assertIn("coverage", parts["history"]["history"][0])

    def test_operations_are_separate_from_public_views(self):
        self.data.update(health=[{"error": "private error"}], more=True)
        self.data["history"].append(dict(id=6, count=0, checked="old", coverage=[]))
        parts = views(self.data)
        for name in ("discover", "saved", "bookmarks", "full"):
            self.assertEqual(parts[name]["health"], [])
            self.assertFalse(parts[name]["more"])
            self.assertEqual(parts[name]["history"], [dict(id=7, count=42, checked="2030-01-01")])
        self.assertEqual(parts["health"]["health"], self.data["health"])
        self.assertEqual(parts["history"]["history"], self.data["history"])
        self.assertTrue(parts["history"]["more"])

    def test_visible_choices_use_whole_snapshot(self):
        self.data["options"] = dict(
            area=["上海", "湖北", "青海", "其他地区", "未标明"],
            fee=["免费", "收费"],
            day=["工作日", "周末"],
        )
        for row in self.data["items"]:
            row["tags"].update(area=["上海"], day=["工作日"])
        self.data["items"][-1]["tags"].update(
            area=["湖北"], city=["宜昌"], fee=["未标明"]
        )
        parts = views(self.data)
        options = parts["discover"]["options"]
        self.assertEqual(options["area"], ["上海", "湖北"])
        self.assertEqual(options["city"], ["上海", "宜昌"])
        self.assertEqual(options["fee"], ["免费", "收费", "未标明"])
        self.assertNotIn("未标明", options["site"])
        self.assertNotIn("未标明", options["day"])
        self.assertNotIn("未标明", parts["full"]["options"]["fee"])
        self.data["items"][-1]["tags"].update(
            area=["未标明"], site=["未标明"], city=["未标明"]
        )
        options = views(self.data)["discover"]["options"]
        for name in ("area", "city", "site"):
            self.assertEqual(options[name].count("未标明"), 1)
        self.data["items"] = []
        options = views(self.data)["discover"]["options"]
        for name in ("area", "city", "site"):
            self.assertEqual(options[name], [])
        self.assertNotIn("未标明", options["fee"])

    def test_linked_locations_cover_all_pages_and_shared_areas(self):
        rows = self.data["items"]
        for row in rows:
            row["tags"]["area"] = ["中国（含港澳台）", "上海"]
        rows[-2]["tags"].update(area=["中国（含港澳台）", "湖北"], city=["武汉"])
        rows[-1]["tags"].update(area=["中国（含港澳台）", "湖北"], city=["襄阳"])
        linked = views(self.data)["discover"]["citiesByArea"]
        self.assertEqual(linked["上海"], ["上海"])
        self.assertEqual(set(linked["湖北"]), {"武汉", "襄阳"})
        self.assertEqual(set(linked["中国（含港澳台）"]), {"上海", "武汉", "襄阳"})
        self.assertNotIn("青海", linked)

    def test_facets_respect_other_groups_and_pagination(self):
        rows = [listing(i) for i in range(6)]
        for row in rows:
            row["tags"].update(area=["湖北"], city=["武汉"], site=["甲"])
        rows[1]["tags"].update(city=["襄阳"], site=["乙"])
        rows[2]["tags"].update(fee=["收费"], site=["丙"])
        rows[3]["tags"].update(area=["江苏"], city=["南京"], site=["丁"])
        rows[4].update(date="2030-01-09")
        rows[4]["tags"].update(site=["戊"], fee=["未标明"])
        rows[5]["tags"].update(area=["江苏"], fee=["未标明"])
        params = dict(
            filters=dict(area=["湖北"], fee=["免费"]),
            dates=["2030-01-01", "2030-01-07"],
            limit=1,
        )
        result = query(rows, params)
        self.assertEqual(result["total"], 2)
        self.assertEqual(len(result["items"]), 1)
        facets = result["facets"]
        self.assertEqual(set(facets["city"]), {"武汉", "襄阳"})
        self.assertEqual(set(facets["fee"]), {"免费", "收费"})
        self.assertEqual(set(facets["site"]), {"甲", "乙"})
        self.assertEqual(set(facets["area"]), {"湖北", "江苏"})
        params["filters"]["fee"] = ["未标明"]
        empty = query(rows, params)
        self.assertEqual(empty["total"], 0)
        self.assertNotIn("city", empty["facets"])
        self.assertEqual(set(empty["facets"]["fee"]), {"免费", "收费"})
        self.assertEqual(empty["facets"]["area"], ["江苏"])

    def test_location_and_source_rank_follow_eligible_rows(self):
        rows = self.data["items"]
        for i, row in enumerate(rows):
            city, area, site = ("武汉", "湖北", "乙") if i >= 30 else ("上海", "上海", "甲")
            row["tags"].update(city=[city], area=[area], site=[site])
            if 0 < i < 30:
                row["tags"]["fee"] = ["收费"]
        initial = views(self.data)["discover"]["facets"]
        filtered = query(rows, dict(limit=1, filters=dict(fee=["免费"])))["facets"]
        for key, values in (("area", ["上海", "湖北"]), ("city", ["上海", "武汉"]), ("site", ["甲", "乙"])):
            self.assertEqual(initial[key], values)
            self.assertEqual(filtered[key], values[::-1])

    def test_search_status_and_promotion_limit_facets(self):
        rows = [listing(i) for i in range(5)]
        for i, row in enumerate(rows):
            row["tags"]["site"] = [str(i)]
        rows[1]["tags"]["promotion"] = ["高"]
        rows[2]["variants"] = []
        result = query(rows, dict(keyword="活动", topics=["Agent"], exclude=True, period="未结束"))
        self.assertEqual(result["facets"]["site"], ["3"])
        self.assertEqual(set(result["facets"]["status"]), {"进行中", "已结束"})
        self.assertEqual(set(result["facets"]["promotionFilter"]), {"推广", "非推广"})
        self.assertEqual(query(rows, {})["facets"], views(dict(self.data, items=rows))["discover"]["facets"])

    def test_start_order_before_limit(self):
        rows = self.data["items"]
        rows[0].update(date=None, time="18:00")
        rows[1].update(time="全天")
        rows[2].update(time="9:00–20:00")
        rows[3].update(time="14:00–16:00")
        rows[-1].update(date="2030-01-02")
        first_page = views(self.data)["discover"]["items"]
        self.assertEqual(first_page, query(rows, {"limit": 16})["items"])
        self.assertEqual(30, len(query(rows, {})["items"]))
        self.assertEqual(first_page[:4], [rows[-1], rows[3], rows[2], rows[1]])
        self.assertEqual(query(rows, dict(sort="date", limit=1))["items"], [rows[-1]])
        self.assertEqual(query(rows, dict(limit=50))["items"][-1], rows[0])

    def test_incremental_results(self):
        rows = self.data["items"]
        full = query(rows, dict(limit=50))
        page = query(rows, dict(offset=2, limit=2))
        self.assertEqual(page["items"], full["items"][2:4])
        self.assertEqual(page["previousUrl"], full["items"][1]["url"])
        self.assertEqual(page["total"], full["total"])
        self.assertEqual(query(rows, dict(offset=50))["items"], [])
        for invalid in (-1, True, "2", 50001):
            with self.assertRaises(ValueError):
                query(rows, dict(offset=invalid))

    def test_latest_first_within_priority_groups(self):
        rows = [dict(listing(i), ended=False, date=f"2030-01-0{i}") for i in range(1, 5)]
        for row in rows[:2]:
            row.update(change="新增", priority=10)
            row["tags"]["value"] = ["技术深度", "嘉宾资历", "人脉价值"]
        for sort in ("priority", "new", "技术深度", "嘉宾资历", "人脉价值"):
            with self.subTest(sort=sort):
                result = query(rows, dict(sort=sort))
                self.assertEqual([r["url"] for r in result["items"]], ["2", "1", "4", "3"])

    def test_filter(self):
        result = query(
            self.data["items"],
            dict(
                filters=dict(site=["其他", "联谱"], fee=["免费"]),
                keyword="上海 agent",
                period="未结束",
                limit=3,
            ),
        )
        self.assertEqual(result["total"], 21)
        self.assertEqual([r["url"] for r in result["items"]], ["1", "3", "5"])
        with self.assertRaises(ValueError):
            query([], dict(filters=dict(bad=["测试"])))

    @patch.dict("os.environ", RADAR_REDIS_SOCKET="")
    def test_invalidation_and_fallback(self):
        cache = RadarCache()
        db = {}
        client = cache.client = MagicMock()
        cache.redis_error = ConnectionError
        client.get.side_effect = db.get
        client.pipeline.return_value.__enter__.return_value.set.side_effect = (
            lambda k, v, ex: db.update({k: v})
        )
        build = MagicMock(return_value=self.data)
        with patch("scripts.radar_cache.time.time", return_value=120):
            self.assertEqual("MISS", cache.get("discover", build, False)[1])
            payload, hit = cache.get("full", build, False)
            self.assertEqual("HIT", hit)
            self.assertEqual(views(self.data)["full"], json.loads(gzip.decompress(payload)))
            build.assert_called_once()
            future = dict(self.data, today="next")
            cache.get("discover", lambda: future, False, minute=3)
            self.assertEqual(cache.get("full", build, False)[0], payload)
            with patch("scripts.radar_cache.time.time", return_value=180):
                next_payload, hit = cache.get("full", build, False)
                self.assertEqual(hit, "HIT")
                self.assertEqual(json.loads(gzip.decompress(next_payload)), views(future)["full"])
            build.assert_called_once()
            cache.invalidate()
            self.assertEqual("MISS", cache.get("discover", build, False)[1])
            self.assertEqual("MISS", cache.get("discover", build, True)[1])
        client.get.side_effect = ConnectionError()
        self.assertEqual("BYPASS", cache.get("discover", build, False)[1])
