import unittest
from datetime import date
from unittest.mock import Mock

from scripts.conversation import plan_search
from scripts.search_dates import date_range


class SearchDates(unittest.TestCase):
    today = date(2026, 12, 29)

    def test_inclusive_windows(self):
        for phrases, start, end in [
            (
                ["近一个月", "最近一个月", "过去30天", "近三十日", "最近 30 天"],
                "2026-11-30",
                "2026-12-29",
            ),
            (["未来一个月", "接下来的30天", "今后30天"], "2026-12-29", "2027-01-27"),
            (["近一周", "最近7天", "过去一个星期"], "2026-12-23", "2026-12-29"),
            (["未来一周", "未来7天", "从今天起未来七天"], "2026-12-29", "2027-01-04"),
            (["过去两周", "近14天"], "2026-12-16", "2026-12-29"),
            (["未来两周", "接下来十四天"], "2026-12-29", "2027-01-11"),
            (["本周", "这星期"], "2026-12-29", "2027-01-03"),
            (["上周", "上个星期"], "2026-12-21", "2026-12-27"),
            (["下周", "下个礼拜"], "2027-01-04", "2027-01-10"),
            (["本月", "这个月"], "2026-12-29", "2026-12-31"),
            (["上个月", "上月"], "2026-11-01", "2026-11-30"),
            (["下个月", "下月"], "2027-01-01", "2027-01-31"),
            (["下周末"], "2027-01-09", "2027-01-10"),
            (["下周一到周五"], "2027-01-04", "2027-01-08"),
            (["明天到后天"], "2026-12-30", "2026-12-31"),
            (["上周日", "前天"], "2026-12-27", "2026-12-27"),
        ]:
            for phrase in phrases:
                with self.subTest(phrase=phrase):
                    span = date_range(f"查湖北地区{phrase}的活动", self.today)
                    self.assertEqual([d.isoformat() for d in span], [start, end])

    def test_week_and_month_edges(self):
        sunday = date(2027, 1, 3)
        self.assertEqual(date_range("本周末", sunday), (sunday, sunday))
        self.assertEqual(
            date_range("上月", sunday), (date(2026, 12, 1), date(2026, 12, 31))
        )
        self.assertEqual(
            date_range("下个月", date(2028, 1, 31)),
            (date(2028, 2, 1), date(2028, 2, 29)),
        )

    def test_cloud_direction_overridden_and_local_agrees(self):
        question = "帮我查一下湖北地区近一个月的 AI 活动。"
        planner = Mock(
            return_value=dict(
                changes=dict(city=["武汉"], dates=["2026-12-29", "2027-01-29"]),
                reply="查未来一个月的武汉活动",
            )
        )
        result = plan_search(question, "", self.today, planner)
        planner.assert_called_once()
        self.assertNotIn("未来", result["reply"])
        self.assertEqual(
            result["changes"],
            dict(area=["湖北"], city=[], dates=["2026-11-30", "2026-12-29"]),
        )
        with self.assertLogs("scripts.conversation"):
            offline = plan_search(
                question, "", self.today, Mock(side_effect=TimeoutError())
            )
        self.assertEqual(offline["changes"], result["changes"])

    def test_followup_only_updates_dates(self):
        planner = Mock(side_effect=AssertionError("unexpected cloud call"))
        for phrase in [
            "改为近两周",
            "请把日期换成下个月",
            "换成下周一到周五",
            "改成过去7天",
            "把日期取消吧。",
        ]:
            result = plan_search(phrase, "湖北、免费、晚上", self.today, planner)
            self.assertEqual(list(result["changes"]), ["dates"])
            self.assertFalse(result["reset"])

    def test_complex_queries_are_not_rewritten(self):
        for phrase in [
            "不要下周",
            "明天以后",
            "上个月底",
            "今年12月30日到下周",
            "本周和下周",
            "周末",
            "查一下周末有哪些",
            "最近一次",
            "近0天",
            "12周",
            "未来7天发布的活动",
        ]:
            with self.subTest(phrase=phrase):
                self.assertIsNone(date_range(phrase, self.today))
