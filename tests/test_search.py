import unittest

from scripts.search import classify, matches, render, UNKNOWN


def candidate(text="", **extra):
    return classify(dict(text=text, site="示例来源", city_hint="上海",
                         url="https://example.org/activity") | extra)


class SearchTests(unittest.TestCase):
    def test_combination(self):
        item = candidate("1/9 周六 18:00 智能体 AI 创业技术沙龙 实战 免费，需审核")
        filters = dict(tech=["大模型", "Agent"], business=["AI 创业"], kind=["沙龙"],
                       fee=["免费"], access=["审核制"], day=["周末"], period=["晚上"],
                       value=["技术深度"], city=["上海"])
        self.assertTrue(matches(item, filters, "AI  智能体"))
        self.assertFalse(matches(item, filters, "AI 杭州"))
        self.assertFalse(matches(item, dict(filters, period=["白天"]), ""))
        self.assertEqual(item["evidence"]["技术深度"], "实战")
        self.assertFalse(item["verified"])

    def test_time_and_unknowns(self):
        tags = candidate(start="2027-01-01T22:00:00Z")["tags"]
        self.assertEqual((tags["day"], tags["period"]), (["周末"], ["白天"]))
        tags = candidate("1/8 周五 晚宴，截止 19:00")["tags"]
        self.assertEqual(tags["day"], ["工作日"])
        self.assertEqual(tags["period"], [UNKNOWN])
        self.assertEqual(tags["fee"], [UNKNOWN])
        self.assertEqual(candidate("分享会")["tags"]["day"], [UNKNOWN])

    def test_terms_and_promotion(self):
        item = candidate("训练营 免费领取资料", terms="无需审核，邀请制，¥100")
        self.assertEqual(item["tags"]["fee"], ["收费"])
        self.assertEqual(set(item["tags"]["access"]), {"免审核", "邀请制"})
        self.assertFalse(matches(item, {}, "", exclude_promo=True))
        self.assertEqual(candidate("无需审批")["tags"]["access"], ["免审核"])
        self.assertEqual(candidate("免费 / ¥20")["tags"]["fee"], ["免费", "收费"])

    def test_override(self):
        item = candidate("技术实战", facets={"value": [], "access": ["邀请制"]})
        self.assertEqual(item["tags"]["value"], [UNKNOWN])
        self.assertEqual(item["evidence"], {"邀请制": "手工标注"})
        with self.assertRaises(ValueError):
            candidate(facets={"fee": ["任意"]})

    def test_manual_ratings(self):
        item = candidate("教授 技术实战", facets={"depth": ["高"], "promotion": ["高"]})
        self.assertTrue(matches(item, {"depth": ["高"]}, ""))
        self.assertEqual(item["tags"]["speakers"], [UNKNOWN])
        self.assertFalse(matches(item, {}, "", exclude_promo=True))
        with self.assertRaises(ValueError):
            candidate(facets={"speakers": ["高", "低"]})

    def test_safe_page(self):
        page = render([candidate("</script><script>alert(1)</script>")], "")
        self.assertNotIn("</script><script>", page)
        with self.assertRaises(ValueError):
            candidate(url="javascript:alert(1)")
