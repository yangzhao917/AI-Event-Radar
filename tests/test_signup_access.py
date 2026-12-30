"""No network. Isolate all state, including consent and registration records."""

import importlib.util
import sys
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

spec = importlib.util.spec_from_file_location(
    "signup", Path(__file__).resolve().parents[1] / "skill-install/signup.py"
)
app = importlib.util.module_from_spec(spec)
spec.loader.exec_module(app)
URL = "https://luma.com/fake"
OTHER = "https://lu.ma/other"


class Access(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        mock = patch.object(Path, "home", return_value=Path(directory.name))
        mock.start()
        self.addCleanup(mock.stop)

    def test_pause_and_lock(self):
        app.set_pause(URL, True)
        self.assertIn("暂停", app.run(None, "register", OTHER, ""))
        self.assertIn(
            "暂停", app.run(None, "inspect", "https://www.luma.com/event", "")
        )
        self.assertIn("lu.ma", app.blocked_domains())
        app.set_pause(OTHER, False)
        with app.Visit(URL, "register").reserve():
            self.assertIn("并发", app.run(None, "register", OTHER, ""))
        self.assertIn("冷却", app.run(None, "inspect", OTHER, ""))

    def test_retry_after_and_purged_cache(self):
        with patch.object(app.time, "time", return_value=100):
            with app.Visit(URL, "inspect").reserve() as visit:
                visit.cache("姓名")
                visit.restrict("100000")
            self.assertEqual(app.retry_deadline("invalid"), 86500)
            self.assertEqual(
                app.retry_deadline("Sat, 03 Jan 1970 00:00:00 GMT"), 172800
            )
        app.set_pause(URL, True)
        app.set_pause(URL, False)
        with patch.object(app.time, "time", return_value=90000):
            self.assertIn("冷却", app.run(None, "inspect", URL, ""))
        with patch.object(app.time, "time", return_value=100101):
            app.Visit(URL, "inspect").preflight()

    def test_no_browser_before_selection(self):
        for mode in ("inspect", "register", "verify"):
            out = StringIO()
            with (
                patch.object(sys, "argv", ["signup", mode, "--url", URL]),
                redirect_stdout(out),
            ):
                app.main()
            self.assertIn("选定", out.getvalue())

    def test_scoped_profile(self):
        answers = {"姓名": "demo", "主营类目": "暂无", "主营跨境平台": "暂无"}
        self.assertEqual(app.scoped_answers(answers, "跨境贸易大会"), answers)
        self.assertEqual(app.scoped_answers(answers, "AI 科普"), {"姓名": "demo"})
        self.assertNotIn("现场提问", app.FIELDS)
        self.assertEqual(app.field_name("想问的问题"), "现场提问")

    def test_recovery(self):
        self.assertIn("无提交记录", app.run(None, "verify", URL, ""))
        path = app.record_path(URL, "")
        app.save_result(path, "结果待核实")
        self.assertIn("重复", app.run(None, "register", URL, ""))
        app.save_result(path, "待审核")
        app.save_result(path, app.SUBMITTED)
        self.assertEqual(app.run(None, "status", URL, ""), "待审核")
        app.save_result(path, "报名成功")
        self.assertEqual(app.run(None, "status", URL, ""), "报名成功")
