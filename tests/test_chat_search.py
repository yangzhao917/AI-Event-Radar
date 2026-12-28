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
