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
        self.assertEqual(30, len(parts["discover"]["items"]))
        self.assertEqual(42, parts["discover"]["total"])
        self.assertEqual([], parts["health"]["items"])
        self.assertEqual([], parts["saved"]["items"])
        self.assertEqual(42, len(parts["full"]["items"]))
        self.assertIn("coverage", parts["history"]["history"][0])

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
            self.assertEqual(self.data, json.loads(gzip.decompress(payload)))
            build.assert_called_once()
            cache.invalidate()
            self.assertEqual("MISS", cache.get("discover", build, False)[1])
            self.assertEqual("MISS", cache.get("discover", build, True)[1])
        client.get.side_effect = ConnectionError()
        self.assertEqual("BYPASS", cache.get("discover", build, False)[1])
