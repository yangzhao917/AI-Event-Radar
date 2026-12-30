"""Exercise the shipped helper in Chrome. All network requests are intercepted."""

import runpy
import types
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
from urllib.parse import parse_qs

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1] / "skill-install"
helper = types.ModuleType("signup")
source = (
    (ROOT / "public/SKILL.md")
    .read_text()
    .split("# radar-signup-start\n")[1]
    .split("# radar-signup-end")[0]
)
assert source == runpy.run_path(str(ROOT / "bundle.py"))["bundle"]()
exec(compile(source, "signup.py", "exec"), helper.__dict__)  # noqa: S102 - exercise the embedded local release
URL = "https://signup.example.test/events/123"
FORM = """<form method=post action="/register"><h1>免费报名</h1>
<label>姓名<input required name=name></label><label>Email<input name=email type=email></label>
<label>职业密码<input name=unrelated></label><button>提交报名</button></form>"""


class Registration(unittest.TestCase):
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
        self.posts = []
        self.url = URL
        self.form = FORM
        self.response = "<h1>报名成功</h1>"
        self.cancel = None
        self.change = False
        self.folder = TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.record = Path(self.folder.name) / "test.status"
        self.browser.on("context", self.intercept)
        self.addCleanup(self.browser.remove_listener, "context", self.intercept)
        for mock in [
            patch.object(
                helper, "access_dir", return_value=Path(self.folder.name) / "access"
            ),
            patch.object(helper, "VISIT_GAP", 0),
            patch.object(helper, "record_path", return_value=self.record),
            patch.object(helper, "secure_store", return_value=None),
        ]:
            mock.start()
            self.addCleanup(mock.stop)

    def tearDown(self):
        for context in self.browser.contexts:
            context.close()

    def intercept(self, context):
        context.set_offline(True)

        def route(r):
            if r.request.url == self.url and r.request.method == "GET":
                self.page = r.request.frame.page
                return r.fulfill(
                    content_type="text/html; charset=utf-8", body=self.form
                )
            if (
                r.request.url == helper.origin(self.url) + "/register"
                and r.request.method == "POST"
            ):
                self.posts.append(parse_qs(r.request.post_data))
                return r.fulfill(
                    content_type="text/html; charset=utf-8", body=self.response
                )
            r.abort()

        context.route("**/*", route)

    def exercise(self, mode="register"):
        panel = helper.panel

        def controlled(ui, *args):
            wait = ui.wait_for_function

            def respond(*a, **kw):
                label = ui.locator("#ok").inner_text()
                if label == "授权填写":
                    self.assertIn(helper.origin(self.url), ui.locator("p").inner_text())
                    self.assertEqual(ui.locator("input").count(), 2)
                    ui.get_by_label("姓名").fill("测试用户")
                    ui.get_by_label("邮箱").fill("demo@example.test")
                if label == "确认提交一次" and self.change:
                    self.page.locator("input[name=name]").fill("changed")
                self.assertNotIn(label, ["重新检查", "重新检查报名表"])
                ui.locator(
                    "#cancel" if label in (self.cancel, "核验回执") else "#ok"
                ).click()
                return wait(*a, **kw)

            with patch.object(ui, "wait_for_function", respond):
                return panel(ui, *args)

        with patch.object(helper, "panel", controlled):
            return helper.run(self.browser, mode, self.url, "测试沙龙", "2099-01-01")

    def test_submit_once(self):
        self.assertEqual(self.exercise(), "报名成功")
        self.assertEqual(
            self.posts, [{"name": ["测试用户"], "email": ["demo@example.test"]}]
        )
        self.assertEqual(self.record.read_text(), "报名成功")
        self.assertIn("重复", self.exercise())
        self.assertEqual(len(self.posts), 1)

    def test_cancellation(self):
        for self.cancel in ["检查报名表", "授权填写", "确认提交一次"]:
            self.assertIn(self.exercise(), ["已取消", "未提交"])
            self.assertFalse(self.record.exists())
            self.assertFalse(self.posts)

    def test_change(self):
        self.change = True
        self.assertIn("变化", self.exercise())
        self.assertFalse(self.posts)

    def test_pending(self):
        self.response = "<h2>申请已提交</h2>"
        self.assertEqual(self.exercise(), "待审核")

    def test_unknown(self):
        self.response = "<p>报名成功后请查看邮件</p>"
        self.assertEqual(self.exercise(), "结果待核实")
        self.assertIn("重复", self.exercise())
        self.assertEqual(len(self.posts), 1)

    def test_manual(self):
        self.form = FORM.replace("<button>", '<button type="button">')
        self.assertIn("未自动提交", self.exercise())
        self.assertFalse(self.posts)

    def test_inspection(self):
        self.assertIn("姓名、邮箱", self.exercise("inspect"))
        page = self.page
        self.assertEqual(page.locator("[name=name]").input_value(), "")
        self.assertIsNone(helper.field_name("姓名/手机号"))
        page.set_content("提交问卷即视为已报名" + FORM)
        self.assertIsNotNone(helper.inspect_form(page)[1])
        for reason in [
            "付费",
            "验证码",
            "保证金",
            "报名已截止",
            "已报名",
            "not free",
            "paid",
            "押金",
        ]:
            page.set_content(reason + FORM)
            self.assertIsNone(helper.inspect_form(page)[1], reason)
        for invalid in [
            FORM * 2,
            FORM.replace("method=post", "method=get"),
            FORM.replace("免费报名", "报名赠送免费午餐"),
            FORM.replace("免费", ""),
            FORM.replace("/register", "https://other.example.test"),
            FORM.replace("<button>", '<button formaction="/other">'),
        ]:
            page.set_content(invalid)
            self.assertIsNone(helper.inspect_form(page)[1])
        for state in ["候补中", "报名成功", "报名失败", "待审核", "已报名"]:
            page.set_content("<h2>" + state + "</h2>")
            self.assertEqual(helper.receipt(page), state.removesuffix("中"))
        self.assertFalse(self.posts)

    def test_dynamic_forms(self):
        # A fresh mock origin and independent registration record per example.
        for url, container, question, label, control, button in [
            (
                "https://wj.qq.com/s2/123/test/",
                "survey-container",
                "question",
                "question-title",
                "<input>",
                "<button type=button>提交</button>",
            ),
            (
                "https://v.wjx.cn/vm/test.aspx",
                "wjx",
                "field",
                "field-label",
                "<textarea></textarea>",
                '<div id="ctlNext">提交</div>',
            ),
            (
                "https://demo.feishu.cn/share/base/form/test",
                "base-form-container",
                "base-form-container_field_wrapper",
                "base-form-container_title_wrapper",
                '<div contenteditable="true">\u200b</div>',
                "<button type=button>提交</button>",
            ),
            (
                "https://modelscope.cn/events/123/form",
                "ant-modal-content",
                "ant-form-item",
                "ant-form-item-label",
                "<input>",
                "<button type=button>提交报名</button>",
            ),
            (
                "https://www.huodongxing.com/event/123",
                "hdx-register-form",
                "el-form-item",
                "el-form-item__label",
                "<input>",
                "<button type=button>确认报名</button>",
            ),
            (
                "https://luma.com/test",
                "registration-form-container",
                "form-group",
                "title-text",
                "<input>",
                "<button type=submit>报名</button>",
            ),
        ]:
            with self.subTest(url=url):
                self.url = url
                self.form = f'<div class="{container}" id="{"divQuestion" if container == "wjx" else "test"}"><h1>免费报名</h1>'
                for name in ["1. 您的姓名：", "邮箱 / Email"]:
                    self.form += f'<div class="{question}"><span class="{label}">{name}</span>{control}</div>'
                self.form += button + "</div>"
                if "luma" in url:
                    self.form = (
                        self.form.replace(
                            '<div class="registration-form-container"',
                            '<form action="#" class="registration-form-container"',
                        )
                        .replace("免费报名", "你的信息")
                        .removesuffix("</div>")
                        + "</form>"
                    )
                    self.form += f'<script type="application/ld+json">{{"@type":"Event","url":"{url}","offers":[{{"@type":"Offer","url":"{url}","availability":"https://schema.org/InStock","price":0}}]}}</script>'
                self.form += """<script>
                document.querySelector("button,#ctlNext").onclick=async e=>{
                  e.preventDefault();
                  const values=[...document.querySelectorAll('input,textarea,[contenteditable]')].map(el=>el.value||el.innerText);
                  await fetch('/register',{method:'POST',body:new URLSearchParams({name:values[0],email:values[1]})});
                  document.body.innerHTML='<h2>提交成功</h2>';
                };</script>"""
                self.posts.clear()
                self.record.unlink(missing_ok=True)
                self.assertEqual(self.exercise(), "表单已提交，报名结果待核实")
                self.assertEqual(
                    self.posts, [{"name": ["测试用户"], "email": ["demo@example.test"]}]
                )

    def test_profile(self):
        store = Mock()
        store.get_password.return_value = "{}"
        self.assertIn("不可用", helper.profile(None, "profile"))
        with (
            patch.object(helper, "secure_store", return_value=store),
            patch.object(
                helper, "panel", return_value=[{"姓名": "demo", "公司": ""}, False]
            ),
        ):
            self.assertIn("已保存", helper.profile(None, "profile"))
            self.assertEqual(
                store.set_password.call_args.args[2],
                '{"姓名": "demo"}'.encode("unicode_escape").decode(),
            )
            self.assertIn("已删除", helper.profile(None, "forget"))
            store.delete_password.assert_called_once()


if __name__ == "__main__":
    unittest.main()
