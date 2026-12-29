import io
import json
import unittest
from datetime import date
from unittest.mock import patch

from scripts.conversation import FilteredPlan, InvalidPlan, decode_plan, plan_search


def payload(content, reason="stop", **fields):
    return dict(choices=[dict(finish_reason=reason, message=dict(content=content, **fields))])


class SearchResponses(unittest.TestCase):
    @patch.dict("os.environ", ATOMENGINE_API_KEY="test")
    @patch("scripts.conversation.build_opener")
    def test_filter_stops_retries_and_preserves_geography(self, opener):
        for question, area in (("中国大陆的活动", "中国大陆"), ("改成海外活动", "海外")):
            send = opener.return_value.open
            send.reset_mock()
            send.return_value = io.BytesIO(json.dumps(payload("private", "content_filter")).encode())
            with self.assertLogs("scripts.conversation") as logs:
                result = plan_search(question, "地区 · 港澳台，费用 · 免费", date.today())
            send.assert_called_once()
            self.assertNotIn("private", str(logs.output))
            self.assertIn("内容过滤", str(logs.output))
            self.assertNotIn("格式异常", result["reply"])
            self.assertEqual(result["engine"], "本地规则")
            self.assertEqual(result["changes"], dict(area=[area], city=[]))
            self.assertFalse(result["reset"])

    def test_refusal_overrides_parseable_content(self):
        with self.assertRaises(FilteredPlan):
            decode_plan(payload(dict(changes={}, reply="ok"), refusal="private"))

    def test_wrapped_and_segmented_plans(self):
        plan = dict(changes=dict(city=["武汉"]), reply="包含 {花括号}")
        text = json.dumps(plan)
        for content in (
            plan,
            "来源说明\n```json\n" + text + "\n```",
            [dict(type="text", text=text[:10]), dict(type="output_text", text=text[10:])],
        ):
            self.assertEqual(decode_plan(payload(content)), plan)

    def test_malformed_plans_are_not_applied(self):
        for body in (None, {}, dict(choices=[]), payload(None), payload("private"),
                     payload('{"changes":'), payload("{}{}"), payload({"changes": []}),
                     payload(dict(changes={}, reply="ok", reset="true"))):
            with self.assertRaises(InvalidPlan) as caught:
                decode_plan(body)
            self.assertNotIn("private", str(caught.exception))
