from datetime import date
from unittest import TestCase

from scripts.conversation import plan_search
from scripts.event_filters import prepare_filters
from scripts.search_intent import SOURCES


def misleading_plan(*args):
    return dict(
        changes=dict(
            site=["联谱"],
            kind=["黑客松"],
            dates=["2026-12-29"] * 2,
            city=["北京"],
            format=["线上"],
            fee=["免费"],
            day=["周末"],
            keywords=["Kaggle", "竞赛", "黑客松"],
            exclude=True,
        ),
        reset=True,
        reply="今天线上免费",
    )


class SourceIntentTests(TestCase):
    def plan(self, text, context="来源 · Kaggle，进行中", planner=misleading_plan):
        result = plan_search(text, context, date(2026, 12, 29), planner)
        self.assertFalse(result["reset"])
        self.assertNotIn("今天线上免费", result["reply"])
        return result["changes"]

    def test_channels_and_aliases(self):
        aliases = {
            "魔搭社区": "ModelScope",
            "Kaggle": "KAGGLE",
            "Luma": "lu.ma",
            "联谱": "LianPu",
            "活动行": "huodongxing",
            "WaytoAGI": "通往AGI之路",
            "去探索": "qu tansuo",
            "AI Builder Lab": "AIBuilderLab",
            "AIEventNow": "AI Event Now",
        }
        self.assertEqual(set(aliases), set(SOURCES))
        for site, alias in aliases.items():
            for name in (site, alias):
                with self.subTest(name=name):
                    self.assertEqual(self.plan("换成" + name), dict(site=[site]))

    def test_two_turn_search(self):
        self.assertEqual(
            self.plan("Kaggle 进行中的竞赛", ""), dict(site=["Kaggle"], status="进行中")
        )
        self.assertEqual(
            self.plan("只把来源换成魔搭社区，其他条件不变"), dict(site=["魔搭社区"])
        )
        self.assertEqual(self.plan("换成线下活动"), dict(format=["线下"]))
        self.assertEqual(self.plan("改成已结束"), dict(status="已结束"))
        self.assertEqual(self.plan("取消来源限制"), dict(site=[]))
        self.assertEqual(self.plan("加上魔搭"), dict(site=["Kaggle", "魔搭社区"]))
        self.assertEqual(
            self.plan("去掉Kaggle", "来源 · Kaggle 或 联谱，进行中"),
            dict(site=["联谱"]),
        )
        self.assertEqual(self.plan("把Kaggle改成活动行"), dict(site=["活动行"]))

    def test_competition_filters(self):
        self.assertEqual(self.plan("只看普通竞赛"), dict(kind=["普通竞赛"]))
        self.assertEqual(self.plan("只看黑客松"), dict(kind=["黑客松"]))
        self.assertEqual(
            self.plan("魔搭社区的竞赛"),
            dict(site=["魔搭社区"], kind=["普通竞赛", "黑客松"]),
        )
        self.assertEqual(
            self.plan("换成魔搭社区", "活动属性 · 黑客松，来源 · Kaggle，进行中"),
            dict(site=["魔搭社区"]),
        )
        self.assertEqual(self.plan("标题包含Kaggle"), dict(keywords=["Kaggle"]))

    def test_local_fallback(self):
        def unavailable(*args):
            raise OSError()

        with self.assertLogs("scripts.conversation"):
            self.assertEqual(
                self.plan("Kaggle 进行中的竞赛", "", unavailable),
                dict(status="进行中", site=["Kaggle"]),
            )

    def test_cached_and_structured_kinds(self):
        for title, site, kind, expected in [
            ("Title", "Kaggle", None, "普通竞赛"),
            ("Open Hackathon", "Kaggle", None, "黑客松"),
            ("活动", "魔搭社区", "普通竞赛", "普通竞赛"),
            ("活动", "魔搭社区", "黑客松", "黑客松"),
            ("见面会", "魔搭社区", None, None),
        ]:
            item = dict(
                title=title, competitionKind=kind, tags=dict(site=[site], kind=[])
            )
            prepare_filters(item)
            self.assertEqual(item["tags"]["kind"], [expected] if expected else [])
