"""Inspect synthetic events only. Every Chrome context is offline and intercepted."""

import importlib.util
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from playwright.sync_api import sync_playwright

spec = importlib.util.spec_from_file_location(
    "signup", Path(__file__).resolve().parents[1] / "skill-install/signup.py"
)
helper = importlib.util.module_from_spec(spec)
spec.loader.exec_module(helper)

URL = "https://signup.example.test/event/100"
OTHER = "https://signup.example.test/event/200"
FORM = """
<form method="post">
  <h1>免费报名</h1>
  <label>姓名<input name="name"></label>
  <button>提交报名</button>
</form>
"""


class AccessProtection(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch(
            channel="chrome",
            args=[
                "--disable-background-networking",
                "--host-resolver-rules=MAP * ~NOTFOUND",
            ],
        )

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.requests = []
        self.response_status = 200
        self.html = FORM
        self.browser.on("context", self.intercept)
        self.addCleanup(self.browser.remove_listener, "context", self.intercept)
        for override in (
            patch.object(Path, "home", return_value=Path(folder.name)),
            patch.object(helper, "access_dir", return_value=Path(folder.name)),
        ):
            override.start()
            self.addCleanup(override.stop)

    def tearDown(self):
        for context in self.browser.contexts:
            context.close()
        self.assertEqual(self.requests, [("GET", URL)])

    def intercept(self, context):
        context.set_offline(True)
        context.route("**/*", self.route)

    def route(self, route):
        request = route.request
        self.requests.append((request.method, request.url))
        if self.requests != [("GET", URL)]:
            return route.abort()
        return route.fulfill(
            status=self.response_status,
            content_type="text/html; charset=utf-8",
            body=self.html,
        )

    def check_block(self):
        with patch.object(
            helper, "inspect_form", side_effect=AssertionError("blocked before parsing")
        ):
            for target in [URL, URL, OTHER]:
                self.assertIn("冷却", helper.run(self.browser, "inspect", target, ""))
                self.assertEqual(self.requests, [("GET", URL)])

    def test_forbidden(self):
        self.response_status = 403
        self.check_block()

    def test_rate_limited(self):
        self.response_status = 429
        self.check_block()

    def test_unavailable(self):
        self.response_status = 503
        self.check_block()

    def test_access_warning_in_success_response(self):
        self.html = "<h1>访问过于频繁，请稍后再试</h1>" + FORM
        self.check_block()

    def test_access_rewrite_without_loading_another_document(self):
        # Model a client-side redirect while allowing no extra network request.
        self.html = (
            "<script>history.replaceState(null,'','/rush/access_rewrite.html')</script>"
            + FORM
        )
        self.check_block()

    def test_cached_inspection_and_platform_interval(self):
        first = helper.run(self.browser, "inspect", URL, "")
        self.assertIn("姓名", first)
        self.assertIn("缓存", helper.run(self.browser, "inspect", URL, ""))
        self.assertIn("冷却", helper.run(self.browser, "inspect", OTHER, ""))

    def test_read_only_recovery(self):
        path = helper.record_path(URL, "")
        helper.save_result(path, "结果待核实")
        self.html = "<h1>报名成功</h1>"
        with patch.object(helper, "open_entry", side_effect=AssertionError("no form")):
            self.assertIn("报名成功", helper.run(self.browser, "verify", URL, ""))
        self.assertEqual(helper.local_status(path), "报名成功")
        self.assertIn("重复", helper.run(self.browser, "register", URL, ""))


class LoginReuse(unittest.TestCase):
    def test_opt_in_isolation_and_deletion(self):
        flags = [
            "--disable-background-networking",
            "--host-resolver-rules=MAP * ~NOTFOUND",
        ]
        with (
            TemporaryDirectory() as home,
            patch.object(Path, "home", return_value=Path(home)),
            sync_playwright() as pw,
        ):

            def session(remember=False, private=False, url=URL):
                return helper.login_session(pw.chromium, flags, url, remember, private)

            with session() as ctx:
                self.assertIsNone(ctx)
            with session(True) as ctx:
                ctx.add_cookies(
                    [
                        {
                            "name": "fixture",
                            "value": "test",
                            "url": URL,
                            "expires": 2000000000,
                        }
                    ]
                )
            with session(private=True) as ctx:
                self.assertIsNone(ctx)
            with session(url="https://other.example.test/") as ctx:
                self.assertIsNone(ctx)
            with session() as ctx:
                self.assertIn("fixture", [item["name"] for item in ctx.cookies(URL)])
            helper.forget_login(URL)
            with session() as ctx:
                self.assertIsNone(ctx)


if __name__ == "__main__":
    unittest.main()
