"""Exercise profile reuse without access to a real credential store."""

import io
import json
import runpy
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

helper = runpy.run_path(
    str(Path(__file__).resolve().parents[1] / "skill-install/signup.py")
)
ask = helper["conversation"]
SITE = "https://signup.example.test"


class Conversation(unittest.TestCase):
    def exchange(self, fields, responses, old=None, persistent=True):
        out = io.StringIO()
        with (
            redirect_stdout(out),
            patch.dict(ask.__globals__, private_answer=Mock(side_effect=responses)),
        ):
            result = ask(fields, old or {}, persistent, SITE)
        self.assertNotIn("sample-private", out.getvalue())
        return result, out.getvalue()

    def test_ask_one_then_reuse(self):
        fields = ["姓名", "公司", "职位", "参会目的"]
        store = Mock()
        existing = {"公司": "sample-private-company", "城市": "sample-private-city"}
        answers = [
            '{"姓名":"sample-private-name","职位":"sample-private-role"}',
            '{"参会目的":"sample-private-goal"}',
            "保存并授权填写",
        ]
        (values, remember), log = self.exchange(fields, answers, existing)
        self.assertTrue(remember)
        self.assertIn("第 1/3 项 · 姓名", log)
        self.assertIn("第 3/3 项 · 参会目的", log)
        self.assertNotIn("项 · 职位", log)
        self.assertNotIn("项 · 公司", log)
        self.assertNotIn("城市", log)
        store.get_password.side_effect = lambda *_: store.set_password.call_args.args[2]
        helper["save_answers"](store, existing, values)
        cached = json.loads(store.get_password())
        self.assertNotIn("参会目的", cached)
        self.assertEqual(cached["城市"], existing["城市"])
        (reused, remember), log = self.exchange(fields[:3], ["授权填写"], cached)
        self.assertNotIn("项 ·", log)
        self.assertFalse(remember)
        self.assertEqual(reused, {k: cached[k] for k in fields[:3]})

    def test_only_missing_keys_and_explicit_decision(self):
        result, log = self.exchange(
            ["公司", "微信", "报名理由"],
            [
                '{"公司":"sample-private-change"}',
                '{"验证码":"sample-private-otp"}',
                "跳过",
                '{"报名理由":"sample-private-why"}',
                "继续",
                "授权填写",
            ],
            {"公司": "sample-private-old"},
        )
        self.assertEqual(
            result,
            (
                {
                    "公司": "sample-private-old",
                    "微信": "",
                    "报名理由": "sample-private-why",
                },
                False,
            ),
        )
        self.assertEqual(log.count("等待本场填写授权"), 2)
        self.assertEqual(log.count("请按缺项"), 2)

    def test_no_keychain_and_cancel(self):
        result, log = self.exchange(
            ["姓名"],
            ['{"姓名":"sample-private-name"}', "保存并授权填写", "取消"],
            persistent=False,
        )
        self.assertIsNone(result)
        self.assertIn("临时", log)
        self.assertNotIn("可保存至", log)
        self.assertEqual(self.exchange(["姓名"], ["本机填写"])[0], "local")

    def test_no_secret_fields(self):
        for key in ["密码", "手机验证码", "微信验证码", "证件号码", "签名", "银行卡"]:
            self.assertIsNone(helper["field_name"](key))
        for name in ["微信", "主营类目", "主营跨境平台", "报名理由", "参会目的"]:
            self.assertEqual(helper["field_name"](name), name)


if __name__ == "__main__":
    unittest.main()
