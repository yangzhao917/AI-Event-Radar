"""Offline, synthetic end-to-end checks for Huodongxing's external next button."""

import importlib.util
import io
import json
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import sync_playwright

spec = importlib.util.spec_from_file_location(
    "signup", Path(__file__).resolve().parents[1] / "skill-install/signup.py"
)
signup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(signup)
URL = "https://www.huodongxing.com/event/123"
SAVED = {
    "姓名": "虚构用户",
    "手机号": "00000000000",
    "公司": "测试公司",
    "微信": "fake-wechat-id",
    "职位": "测试员",
    "主营类目": "测试商品",
    "主营跨境平台": "测试平台",
}


def fixture():
    fields = "".join(
        f'<div class="el-form-item is-required"><label class="el-form-item__label">{key}</label>'
        f'<input type="text" name="{key}"></div>'
        for key in SAVED
    )
    return (
        """
<div id="hdx-submit-register-btn">
  <button type="button" onclick="document.querySelector('#hdx-tickets-pc').hidden=false">立即报名</button>
</div>
<div id="hdx-tickets-pc" hidden>
  <div class="ticket-item selected">免费票</div>
  <div class="hdx-forms-footer">共1张，合计：￥0 返回
    <button type="button" onclick="showForm()">下一步</button>
  </div>
</div>
<div id="hdx-forms-pc" hidden>
  <div>已选票种</div><div>免费票</div><div>1张</div><div>价格</div><div>￥0</div>
  <div>总价</div><div>免费</div><div>请填写报名表单</div>
  <form id="event_home_register_form" action="/event/reg_submit?id=123" method="post">
    """
        + fields
        + """
    <label>我已阅读并同意服务协议及隐私政策<input type="checkbox" name="consent"></label>
  </form>
  <div class="hdx-forms-footer">
    <button type="button" onclick="document.querySelector('form').requestSubmit()">下一步</button>
  </div>
</div>
<script>
function showForm(){
    history.replaceState(null,'','?step=form');
    document.querySelector('#hdx-tickets-pc').hidden=true;
    document.querySelector('#hdx-forms-pc').hidden=false;
}
</script>"""
    )


class SignupFlow(unittest.TestCase):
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
        self.record = Path(folder.name) / "mock.status"
        self.store = Mock()
        self.store.get_password.return_value = json.dumps(SAVED)
        self.posts = []
        self.panels = []
        self.requests = []
        self.browser.on("context", self.intercept)
        self.addCleanup(self.browser.remove_listener, "context", self.intercept)
        for name, stub in {
            "access_dir": Mock(return_value=Path(folder.name) / "access"),
            "VISIT_GAP": 0,
            "focus": Mock(),
            "secure_store": Mock(return_value=self.store),
            "record_path": Mock(return_value=self.record),
            "panel": self.panel,
        }.items():
            override = patch.object(signup, name, stub)
            override.start()
            self.addCleanup(override.stop)

    def tearDown(self):
        for ctx in self.browser.contexts:
            ctx.close()

    def intercept(self, ctx):
        ctx.set_offline(True)

        def handle(route):
            request = route.request
            self.requests.append(request.method)
            if request.url == URL and request.method == "GET":
                self.page = request.frame.page
                return route.fulfill(
                    content_type="text/html; charset=utf-8", body=fixture()
                )
            if (
                request.method == "POST"
                and urlsplit(request.url).path == "/event/reg_submit"
            ):
                self.posts.append(parse_qs(request.post_data))
                return route.fulfill(
                    content_type="text/html; charset=utf-8",
                    body="<div>报名已提交</div><div>待主办方审核</div>",
                )
            route.abort()

        ctx.route("**/*", handle)

    def panel(self, ui, title, note, accept, *params):
        self.panels.append(accept)
        if accept == "检查报名表":
            return True
        if accept == "授权填写":
            self.assertEqual(params[1], SAVED)
            return {**params[1], "职位": ""}, False
        if accept == "重新检查":
            self.assertEqual(self.posts, [])
            consent = self.page.locator("[name=consent]")
            self.assertFalse(consent.is_checked())
            self.assertIn("协议", note)
            job = self.page.locator("[name=职位]")
            if not job.input_value():
                self.assertIn("职位", note)
                job.fill(SAVED["职位"])
            else:
                # The test operator, never the helper, reviews the mock agreement.
                consent.check()
            return True
        if accept == "确认提交一次":
            self.assertFalse(self.posts)
            self.assertIn("下一步", note)
            self.assertTrue(self.page.locator("[name=consent]").is_checked())
            return self.confirm
        self.assertEqual(accept, "关闭窗口")
        self.assertEqual(title, "待审核")
        return True

    def exercise(self, chat=False, confirm=True):
        self.confirm = confirm
        text = io.StringIO()
        with (
            redirect_stdout(text),
            patch.object(signup.sys.stdin, "isatty", return_value=True),
            patch.object(signup, "private_answer", side_effect=["授权填写"]) as answers,
        ):
            result = signup.run(
                self.browser,
                "register",
                URL,
                "虚构跨境电商活动",
                "2099-02-03",
                chat=chat,
            )
            self.assertEqual(answers.call_count, int(chat))
        for value in SAVED.values():
            self.assertNotIn(value, text.getvalue())
        self.store.set_password.assert_not_called()
        return result

    def test_recheck_submit_and_duplicate(self):
        self.assertEqual(self.exercise(), "待审核")
        self.assertEqual(self.panels.count("重新检查"), 2)
        self.assertEqual(self.panels.count("确认提交一次"), 1)
        self.assertEqual(self.record.read_text(), "待审核")
        self.assertIn("重复", self.exercise())
        self.assertEqual(self.requests, ["GET", "POST"])
        self.assertEqual(
            self.posts, [{k: [v] for k, v in (SAVED | {"consent": "on"}).items()}]
        )

    def test_chat_reuses_all_fields_without_recollection(self):
        self.assertEqual(self.exercise(chat=True), "待审核")
        self.assertEqual(self.panels, ["重新检查", "确认提交一次", "关闭窗口"])
        self.assertEqual(len(self.posts), 1)

    def test_user_finished_when_panel_cancelled(self):
        original = self.panel

        def finish(ui, title, note, accept, *params):
            if accept == "重新检查":
                self.page.set_content("<div>报名已提交</div><div>待主办方审核</div>")
                return False
            return original(ui, title, note, accept, *params)

        with patch.object(signup, "panel", finish):
            self.assertEqual(self.exercise(), "待审核")
        self.assertEqual(self.record.read_text(), "待审核")
        self.assertFalse(self.posts)

    def test_event_change_at_confirmation(self):
        original = self.panel

        def change(ui, title, note, accept, *params):
            if accept == "确认提交一次":
                self.page.evaluate("history.replaceState(null,'','/event/999')")
                return True
            if accept == "关闭窗口":
                self.assertIn("场次不匹配", title)
                return True
            return original(ui, title, note, accept, *params)

        with patch.object(signup, "panel", change):
            self.assertIn("场次不匹配", self.exercise())
        self.assertFalse(self.record.exists())
        self.assertFalse(self.posts)

    def test_success_before_confirmation(self):
        original = self.panel

        def finished(ui, title, note, accept, *params):
            if accept == "确认提交一次":
                self.page.evaluate("""() => {
                    history.replaceState(null,'','/event/success?eid=123&layout=pc')
                    document.body.innerHTML='<div>报名成功 !</div><p>电子票</p>'
                }""")
                return True
            if accept == "关闭窗口":
                self.assertEqual(title, "报名成功")
                return True
            return original(ui, title, note, accept, *params)

        with patch.object(signup, "panel", finished):
            self.assertEqual(self.exercise(), "报名成功")
        self.assertEqual(self.requests, ["GET"])
        self.assertEqual(self.record.read_text(), "报名成功")
        self.assertIn("重复", self.exercise())
        self.assertFalse(self.posts)

    def test_receipt_in_new_tab_on_cancel(self):
        original = self.panel

        def finished(ui, title, note, accept, *params):
            if accept == "确认提交一次":
                tab = self.page.context.new_page()
                tab.route(
                    "**/*",
                    lambda r: r.fulfill(
                        content_type="text/html; charset=utf-8",
                        body="<h2>报名成功</h2><p>待审核</p>",
                    ),
                )
                tab.goto("https://www.huodongxing.com/event/success?eid=123")
                return False
            return original(ui, title, note, accept, *params)

        with patch.object(signup, "panel", finished):
            self.assertEqual(self.exercise(), "待审核")
        self.assertEqual(self.record.read_text(), "待审核")
        self.assertFalse(self.posts)

    def test_result_url_alone_is_not_proof(self):
        page = self.browser.new_context().new_page()
        page.goto(URL)
        page.evaluate("""() => {
            history.replaceState(null,'','/event/success?eid=123')
            document.body.innerHTML='<h2>报名成功后，请查看电子票</h2>'
        }""")
        self.assertFalse(signup.same_event(page, URL))
        button = Mock()
        self.assertEqual(
            signup.submit_once(page, None, button, (URL,), self.record), "结果待核实"
        )
        button.click.assert_not_called()
        self.assertEqual(self.record.read_text(), "结果待核实")
        self.assertEqual(self.requests, ["GET"])

    def test_wrong_event_success_is_ignored(self):
        page = self.browser.new_context().new_page()
        page.goto(URL)
        page.evaluate("""() => {
            history.replaceState(null,'','/event/success?eid=999')
            document.body.innerHTML='<h2>报名成功</h2>'
        }""")
        button = Mock()
        self.assertIn(
            "场次不匹配", signup.submit_once(page, None, button, (URL,), self.record)
        )
        button.click.assert_not_called()
        self.assertFalse(self.record.exists())
        self.assertEqual(self.requests, ["GET"])

    def test_cancel_does_not_submit(self):
        self.assertEqual(self.exercise(confirm=False), "未提交")
        self.assertFalse(self.record.exists())
        self.assertFalse(self.posts)


if __name__ == "__main__":
    unittest.main()
