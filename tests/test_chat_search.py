from pathlib import Path
import io
import json
import tempfile
import unittest
from datetime import date
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from scripts.conversation import MODEL, plan_search
from scripts.event_query import query
from scripts.global_events import scopes
from scripts.regions import PROVINCE_CITIES


def response(reason, content):
    choice = dict(finish_reason=reason, message=dict(content=content))
    return io.BytesIO(json.dumps(dict(choices=[choice])).encode())


class ChatSearchTests(unittest.TestCase):
    @patch.dict("os.environ", ATOMENGINE_API_KEY="test")
    @patch("scripts.conversation.build_opener")
    def test_truncated_then_success(self, opener):
        send = opener.return_value.open
        send.side_effect = [
            response("length", ""),
            response("stop", '{"changes":{"city":["上海"]},"reply":"上海"}'),
        ]
        with self.assertLogs("scripts.conversation") as logs:
            result = plan_search("重新搜上海", "周末", date.today())
        self.assertIn("截断", logs.output[0])
        self.assertTrue(result["reset"])
        self.assertEqual(result["engine"], MODEL)
        self.assertEqual(send.call_count, 2)
        body = json.loads(send.call_args.args[0].data)
        self.assertEqual(body["max_tokens"], 393216)
        self.assertEqual(body["thinking"]["type"], "disabled")
        self.assertNotIn("周末", body["messages"][-1]["content"])

    def test_fallback_and_safe_logs(self):
        for exc, attempts, label in [
            (ValueError("private"), 2, "格式异常"),
            (TimeoutError("private"), 1, "超时"),
            (HTTPError("", 503, "private", {}, None), 1, "HTTP 503"),
        ]:
            planner = Mock(side_effect=exc)
            with self.assertLogs("scripts.conversation") as logs:
                plan = plan_search("日期不限，只看周末", "上海", date.today(), planner)
            self.assertNotIn("private", str(logs.output))
            self.assertIn(label, plan["reply"])
            self.assertEqual(planner.call_count, attempts, str(logs.output))
            self.assertEqual(plan["changes"], dict(day=["周末"], dates=["", ""]))
            self.assertFalse(plan["reset"])

    def test_province_survives_date_cancellation_and_correction(self):
        today = date(2026, 12, 29)
        planner = Mock(
            return_value=dict(
                changes=dict(city=["武汉"], dates=["2026-11-30", "2026-12-29"]),
                keywords=["湖北地区"],
                reply="以武汉为主",
            )
        )
        first = plan_search("查湖北地区近一个月活动", "", today, planner)
        self.assertEqual(
            first["changes"],
            dict(
                area=["湖北"],
                city=[],
                dates=["2026-11-30", "2026-12-29"],
            ),
        )
        self.assertNotIn("武汉", first["reply"])
        planner.return_value = dict(
            changes=dict(city=[], area=[]), reset=True, reply=""
        )
        for text in (
            "把日期取消吧。",
            "取消日期限制",
            "日期不限",
            "请帮我去掉日期筛选",
            "取消日期，其他条件不变",
        ):
            plan = plan_search(text, "地区 · 湖北，费用 · 免费", today, planner)
            self.assertEqual(plan["changes"], dict(dates=["", ""]))
            self.assertFalse(plan["reset"])
        correction = plan_search("我说的是湖北地区。", "城市 · 武汉", today, planner)
        self.assertEqual(correction["changes"], dict(area=["湖北"], city=[]))
        self.assertFalse(correction["reset"])
        planner.assert_called_once()

    def test_hubei_scope_and_explicit_city(self):
        for city in [*PROVINCE_CITIES["湖北"], "湖北省宜昌市", "神农架林区", "恩施州"]:
            self.assertEqual(scopes(city), ["中国（含港澳台）", "湖北"])
        for city in ("上海", "长沙", "上海市湖北路", "未标明"):
            self.assertNotIn("湖北", scopes(city))
        offline = Mock(side_effect=TimeoutError())
        with self.assertLogs("scripts.conversation"):
            plan = plan_search("湖北地区近一个月活动", "", date(2026, 12, 29), offline)
            city = plan_search("湖北宜昌的活动", "", date.today(), offline)
        self.assertEqual(plan["changes"]["area"], ["湖北"])
        self.assertEqual(plan["changes"]["dates"], ["2026-11-30", "2026-12-29"])
        self.assertEqual(city["changes"]["city"], ["宜昌"])
        self.assertEqual(city["changes"]["area"], ["湖北"])

    def test_all_province_scopes_and_old_labels(self):
        self.assertEqual(len(PROVINCE_CITIES), 34)
        for province, cities in PROVINCE_CITIES.items():
            for city in cities:
                with self.subTest(province=province, city=city):
                    self.assertIn(province, scopes(city))
                    self.assertIn("中国（含港澳台）", scopes(city))
        for label, area in [
            ("广东省佛山市", "广东"),
            ("广西壮族自治区柳州市", "广西"),
            ("中国江苏省昆山市", "江苏"),
            ("海南藏族自治州", "青海"),
            ("新疆维吾尔自治区乌鲁木齐市", "新疆"),
            ("臺北市", "台湾"),
        ]:
            self.assertIn(area, scopes(label))

    def test_province_queries_override_capital_city_guess(self):
        planner = Mock(
            return_value=dict(
                changes=dict(city=["广州"], fee=["免费"]),
                reply="只看广州",
                keywords=["广州", "智能体"],
            )
        )
        for text, areas in [
            ("广东省的免费活动", ["广东"]),
            ("浙江全省的活动", ["浙江"]),
            ("广西壮族自治区的活动", ["广西"]),
            ("江苏、浙江的活动", ["江苏", "浙江"]),
            ("看江浙沪的活动", ["江苏", "浙江", "上海"]),
            ("京津冀有哪些活动", ["北京", "天津", "河北"]),
            ("吉林省的活动", ["吉林"]),
            ("甘肃的商业合作活动", ["甘肃"]),
        ]:
            with self.subTest(text=text):
                plan = plan_search(text + "，只看免费智能体主题", "", date.today(), planner)
                self.assertEqual(
                    plan["changes"],
                    dict(area=areas, city=[], fee=["免费"], keywords=["智能体"]),
                )
        for text, cities, areas in [
            ("广东省深圳市的活动", ["深圳"], ["广东"]),
            ("吉林市的活动", ["吉林"], []),
            ("四川成都和重庆", ["成都", "重庆"], ["四川", "重庆"]),
            ("浙江温州和宁波", ["宁波", "温州"], ["浙江"]),
            ("青海省海南藏族自治州的活动", ["海南州"], ["青海"]),
        ]:
            with self.subTest(text=text):
                plan = plan_search(text, "", date.today(), planner)
                self.assertEqual(plan["changes"]["city"], cities)
                self.assertEqual(plan["changes"]["area"], areas)

    def test_clear_city_preserves_explicit_province_and_fee(self):
        planner = Mock(return_value=dict(changes=dict(city=["武汉"], fee=["免费"]), reply=""))
        first = plan_search("找湖北武汉的免费活动", "", date.today(), planner)
        filters = first["changes"]
        self.assertEqual(filters, dict(area=["湖北"], city=["武汉"], fee=["免费"]))
        for question in ("取消城市限制，其他不变。", "把城市取消吧", "不限城市"):
            follow = plan_search(question, "湖北 武汉 免费", date.today(), planner)
            self.assertFalse(follow["reset"])
            self.assertEqual(follow["changes"], dict(city=[]))
        planner.assert_called_once()

    def test_only_location_changes_on_region_switch(self):
        planner = Mock(side_effect=AssertionError("unnecessary cloud call"))
        for question, provinces in [
            ("换成江苏省", ["江苏"]),
            ("我说的是四川地区。", ["四川"]),
            ("改成广西壮族自治区", ["广西"]),
            ("只看江浙沪", ["江苏", "浙江", "上海"]),
        ]:
            plan = plan_search(question, "免费，湖北，本月", date.today(), planner)
            self.assertFalse(plan["reset"])
            self.assertEqual(plan["changes"], dict(area=provinces, city=[]))

    def test_generic_ai_does_not_imply_any_topic(self):
        planner = Mock(
            return_value=dict(
                changes=dict(
                    tech=[
                        "大模型",
                        "Agent",
                        "AI 编程",
                        "多模态",
                        "具身智能",
                        "AI Infra",
                    ],
                    kind=["技术交流"],
                    business=["AI 创业"],
                    depth=["高"],
                ),
                keywords=["AI", "人工智能", "智能体"],
                reply="只看大模型",
            )
        )
        for phrase in (
            "AI",
            "ai",
            "ＡＩ",
            "人工智能相关",
            "Artificial Intelligence",
            "",
        ):
            with self.subTest(phrase=phrase):
                plan = plan_search(
                    f"帮我查一下本周有哪些 {phrase} 活动？",
                    "技术方向 · Agent",
                    date(2026, 12, 29),
                    planner,
                )
                self.assertEqual(
                    plan["changes"], dict(dates=["2026-12-29", "2027-01-03"])
                )
                self.assertFalse(plan["reset"])
                self.assertNotIn("大模型", plan["reply"])
        for phrase in ("关于人工智能的活动", "有哪些 AI 活动", "AI 相关的活动"):
            self.assertEqual(
                plan_search(phrase, "", date.today(), planner)["changes"], {}
            )

    def test_generic_ai_keeps_specific_filters(self):
        planner = Mock(
            return_value=dict(
                changes=dict(
                    fee=["免费"], city=["武汉"], tech=["Agent"], keywords=["AI 活动"]
                ),
                reply="武汉",
            )
        )
        result = plan_search("湖北武汉免费的 AI 技术沙龙", "", date.today(), planner)
        self.assertEqual(
            result["changes"],
            dict(area=["湖北"], city=["武汉"], fee=["免费"], kind=["沙龙"]),
        )
        with self.assertLogs("scripts.conversation"):
            plan = plan_search(
                "人工智能活动", "", date.today(), Mock(side_effect=TimeoutError())
            )
        self.assertEqual(plan["changes"], {})

    def test_specific_ai_topics_and_explicit_keywords(self):
        for name, changes in [
            ("AI 编程", dict(tech=["AI 编程"])),
            ("AI Infra", dict(tech=["AI Infra"])),
            ("AI 创业", dict(business=["AI 创业"])),
            ("Agent", dict(tech=["Agent"])),
            ("AI 医疗", dict(keywords=["AI 医疗"])),
            ("人工智能治理", dict(keywords=["人工智能治理"])),
            ("AIGC", dict(keywords=["AIGC"])),
            ("标题包含 AI", dict(keywords=["AI"])),
        ]:
            with self.subTest(name=name):
                planner = Mock(return_value=dict(changes=changes, reply=name))
                result = plan_search(f"查{name}的活动", "", date.today(), planner)
                self.assertEqual(result["changes"], changes)
        planner = Mock(return_value=dict(changes={}, keywords=["AI"], reply=""))
        plan = plan_search("关于机器人灵巧手的 AI 活动", "", date.today(), planner)
        self.assertEqual(plan["changes"], dict(keywords=["机器人灵巧手", "灵巧手", "dexterous hand"]))
        plan = plan_search("不限主题的 AI 活动", "灵巧手", date.today(), planner)
        self.assertEqual(plan["changes"], dict(keywords=[]))

    def test_category_aliases_do_not_become_extra_required_text(self):
        for term in ("大模型或智能体", "LLM、Agent", "智能体", "大模型和 AI Agent"):
            for keywords in (None, [], [term], ["大模型", "智能体"]):
                with self.subTest(term=term, keywords=keywords):
                    planner = Mock(return_value=dict(
                        changes=dict(tech=["大模型", "Agent"]), keywords=keywords, reply=""
                    ))
                    plan = plan_search(f"关于{term}的活动", "", date.today(), planner)
                    self.assertEqual(plan["changes"]["tech"], ["大模型", "Agent"])
                    self.assertFalse(plan["changes"].get("keywords"))

        for term in ("医疗智能体", "大模型推理加速", "Cursor", "智能体安全"):
            planner = Mock(return_value=dict(
                changes=dict(tech=["大模型", "Agent", "AI 编程"]), reply=""
            ))
            plan = plan_search(f"关于{term}的活动", "", date.today(), planner)
            self.assertEqual(plan["changes"]["keywords"], [term])

    def test_topic_survives_nested_or_missing_keywords(self):
        expected = ["机器人灵巧手", "灵巧手", "dexterous hand"]
        for keywords in (["灵巧手", "dexterous hand"], [], ["机器人", "机械手"]):
            planner = Mock(
                return_value=dict(
                    changes=dict(city=["广州"], keywords=keywords), reply="广东下周"
                )
            )
            result = plan_search(
                "请查广东下周关于机器人灵巧手的 AI 活动。",
                "",
                date(2026, 12, 29),
                planner,
            )
            self.assertEqual(result["changes"]["keywords"], expected)
            self.assertEqual(result["changes"]["area"], ["广东"])
            self.assertEqual(result["changes"]["dates"], ["2027-01-04", "2027-01-10"])

    def test_stable_synonyms_across_different_model_outputs(self):
        expected = ["人工智能安全", "AI安全", "AI 安全", "AI Safety"]
        for question in (
            "有哪些关于人工智能安全的活动？",
            "看看 AI 安全活动",
            "ai SAFETY",
            "本周的ＡＩ安全活动",
        ):
            for words in (
                None,
                [],
                ["AI安全", "大模型安全"],
                ["AI Safety", "ai safety", "人工智能安全"],
            ):
                with self.subTest(question=question, words=words):
                    planner = Mock(
                        return_value=dict(
                            changes=dict(
                                tech=["大模型"], area=["中国（含港澳台）"], fee=["免费"]
                            ),
                            keywords=words,
                            reply="",
                        )
                    )
                    plan = plan_search(question, "", date.today(), planner)
                    self.assertEqual(plan["changes"]["keywords"], expected)
                    self.assertNotIn("tech", plan["changes"])
                    self.assertNotIn("area", plan["changes"])
                    self.assertNotIn("fee", plan["changes"])
        with self.assertLogs("scripts.conversation"):
            plan = plan_search(
                "有哪些关于人工智能安全的活动？",
                "",
                date.today(),
                Mock(side_effect=TimeoutError()),
            )
        self.assertEqual(plan["changes"]["keywords"], expected)

    def test_explicit_scope_survives_alias_expansion(self):
        planner = Mock(return_value=dict(changes=dict(fee=["免费"]), reply=""))
        plan = plan_search(
            "湖北本周免费的人工智能安全活动", "", date(2026, 12, 29), planner
        )
        self.assertEqual(plan["changes"]["area"], ["湖北"])
        self.assertEqual(plan["changes"]["fee"], ["免费"])
        self.assertEqual(plan["changes"]["dates"], ["2026-12-29", "2027-01-03"])
        self.assertIn("AI Safety", plan["changes"]["keywords"])

    def test_topic_scope_literals_and_multiple_topics(self):
        for question, words, expected in [
            ("关于人工智能安全治理的活动", ["人工智能安全"], ["人工智能安全治理"]),
            ("标题包含 AI安全 的活动", ["AI安全", "大模型安全"], ["AI安全"]),
            (
                "关于人工智能安全或灵巧手的活动",
                [],
                [
                    "人工智能安全",
                    "机器人灵巧手",
                    "AI安全",
                    "灵巧手",
                    "AI 安全",
                    "dexterous hand",
                    "AI Safety",
                ],
            ),
            ("关于医疗知识图谱的活动", ["知识图谱", "医疗AI"], ["医疗知识图谱"]),
            ("查一下Foo或Bar活动", ["bar", "FOO", "foo", "FooBar"], ["Foo", "Bar"]),
        ]:
            planner = Mock(return_value=dict(changes={}, keywords=words, reply=""))
            plan = plan_search(question, "", date.today(), planner)
            self.assertEqual(plan["changes"]["keywords"], expected, question)

    def test_many_topics_keep_aliases_and_deduplicate_before_limit(self):
        names = [
            "人工智能安全",
            "AI Safety",
            "灵巧手",
            "提示词工程",
            "MCP",
            "RAG",
            "大模型安全",
        ]
        planner = Mock(return_value=dict(changes={}, reply=""))
        question = "关于" + "、".join(names) + "的活动"
        words = plan_search(question, "", date.today(), planner)["changes"]["keywords"]
        self.assertEqual(len(words), 21)
        for name in names + [
            "dexterous hand",
            "LLM Safety",
            "retrieval-augmented generation",
        ]:
            self.assertEqual(words.count(name), 1)

        terms = [f"生物计算专题{i:02d}" for i in range(13)]
        planner = Mock(
            return_value=dict(changes={}, keywords=[terms[0]] + terms, reply="")
        )
        for question in (
            "找找" + "、".join(terms),
            "关于" + "、".join(terms) + "的活动",
        ):
            result = plan_search(question, "", date.today(), planner)
            self.assertEqual(result["changes"]["keywords"], terms[:12])

    def test_topic_labels_preserve_first_user_spelling_and_order(self):
        planner = Mock(return_value=dict(changes={}, reply=""))
        plan = plan_search("关于灵巧手、RAG、AI Safety或人工智能安全的活动", "", date.today(), planner)
        self.assertEqual(plan["topicLabels"], ["灵巧手", "RAG", "AI Safety"])
        self.assertEqual(len(plan["changes"]["keywords"]), 11)
        self.assertIn("检索增强生成", plan["changes"]["keywords"])

    def test_single_relaxation_counts(self):
        rows = [
            dict(tags=dict(city=[city]), date=day, text="活动")
            for city, day in [
                ("上海", "2026-12-29"),
                ("上海", "2026-12-30"),
                ("杭州", "2027-01-01"),
                ("杭州", "2026-12-29"),
            ]
        ]
        result = query(
            rows, dict(filters=dict(city=["上海"]), dates=["2027-01-01", ""])
        )
        self.assertEqual(result["total"], 0)
        self.assertEqual(
            result["alternatives"],
            [dict(label="日期范围", count=2), dict(label="城市", count=1)],
        )

    def test_long_input_and_route_limits(self):
        from scripts.webapp import create_app
        from scripts.conversation import InputTooLong

        with (
            tempfile.TemporaryDirectory() as folder,
            patch("scripts.webapp.plan_search", return_value={}) as plan,
        ):
            client = create_app(Path(folder), scheduler=False).test_client()
            payload = dict(question="上海活动" * 16000, context="当前条件" * 200)
            self.assertEqual(client.post("/api/chat", json=payload).status_code, 200)
            self.assertEqual(
                plan.call_args.args[:2], (payload["question"], payload["context"])
            )
            plan.side_effect = InputTooLong
            self.assertEqual(client.post("/api/chat", json=payload).status_code, 413)
            self.assertEqual(client.post("/api/events", json=payload).status_code, 413)
