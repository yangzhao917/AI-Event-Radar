from datetime import datetime
from unittest import TestCase
from scripts.analytics import charge, search_tags, device, region


class AnalyticsTests(TestCase):
    def test_allowlisted_search_labels_only(self):
        data = {
            "keyword": "上海免费 Agent 我叫王小明 13900000000",
            "filters": {
                "city": ["北京", "我的名字"],
                "site": ["AIEventNow", "13900000000"],
            },
        }
        words, cities, filters = search_tags(data)
        self.assertIn("Agent", words)
        self.assertEqual(set(cities), {"上海", "北京"})
        self.assertIn("来源 · AIEventNow", filters)
        self.assertNotIn("13900000000", str((words, cities, filters)))
        self.assertNotIn("我的名字", str(filters))

    def test_model_peak_and_cached_price(self):
        usage = dict(
            prompt_tokens=1000000,
            completion_tokens=1000000,
            prompt_tokens_details=dict(cached_tokens=500000),
        )
        for h, total in [(7, 4.51), (8, 9.02), (21, 9.02), (22, 4.51)]:
            self.assertEqual(charge(datetime(2026, 12, 29, h), usage)[-1], total)

    def test_device_and_local_region(self):
        self.assertEqual(device("Chrome Android Mobile"), "手机")
        self.assertEqual(region("127.0.0.1"), "内网")
