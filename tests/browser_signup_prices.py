"""Isolated registration forms for free ticket and action recognition."""

import runpy
import unittest
from pathlib import Path

from playwright.sync_api import sync_playwright

signup = runpy.run_path(
    str(Path(__file__).resolve().parents[1] / "skill-install/signup.py")
)
URL = "https://www.huodongxing.com/event/123?source=demo"
FOOTER = '<div class="hdx-forms-footer"><button type=button>返回</button><button type=button>下一步</button></div>'
FORM = (
    """<div id="hdx-forms-pc">
<div>已选票种</div><div>免费票</div><div>1张</div><div>价格</div>
<div>￥0</div><div>总价</div><div>免费</div><div>请填写报名表单</div>
<form id="event_home_register_form" method=post action="/event/reg_submit?id=123">
<div class="el-form-item"><label class="el-form-item__label">姓名</label><input type=text></div>
<label>手机<input type=text value="demo"></label>
<label>公司<input type=text readonly></label>
<label>我已阅读并同意服务协议及隐私政策<input type=checkbox></label>
</form>"""
    + FOOTER
    + "</div>"
)


class PriceRecognition(unittest.TestCase):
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
        cls.page = cls.browser.new_page(service_workers="block")
        cls.page.set_default_timeout(1500)
        cls.page.route(
            "**/*",
            lambda r: (
                r.fulfill(body="<html></html>", content_type="text/html")
                if r.request.url == URL and r.request.method == "GET"
                else r.abort()
            ),
        )
        cls.page.context.set_offline(True)
        cls.page.goto(URL)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def inspect(self, html):
        self.page.set_content(html)
        return signup["inspect_form"](self.page)[1]

    def test_single_zero_total(self):
        for price, total in [
            ("￥0", "免费"),
            ("¥ 0.00", "￥0.00"),
            ("0元", "0"),
            ("0.0", "0元"),
        ]:
            with self.subTest(price=price, total=total):
                html = FORM.replace("￥0", price).replace(">免费<", ">" + total + "<")
                form, action, fields = self.inspect(html)
                self.assertEqual(action.inner_text(), "下一步")
                self.assertEqual(list(fields), ["姓名"])
                self.assertFalse(form.locator("[type=checkbox]").is_checked())

    def test_paid_or_uncertain(self):
        for mark in [
            "￥0.01",
            "¥10.00",
            "￥0起",
            "￥0-100",
            "10元",
            "10.0元",
            "￥0 + 服务费 1",
            "￥0\n另收￥5",
            "￥０．０１",
            "￥0\n收费",
            "价格待定",
        ]:
            with self.subTest(mark=mark):
                self.assertIsNone(self.inspect(FORM.replace("￥0", mark)))
        for variant in [
            FORM.replace("1张", "11张"),
            FORM.replace("1张", "1张另1张"),
            FORM.replace(">免费<", ">¥5<"),
            FORM.replace("总价", "单价"),
            FORM.replace(">免费<", ">暂无<"),
            FORM.replace("免费票", "押金票"),
        ]:
            self.assertIsNone(self.inspect(variant))

    def test_button_and_target_binding(self):
        for variant in [
            FORM.replace(FOOTER, FOOTER * 2),
            FORM.replace(FOOTER, FOOTER + "<button>提交</button>"),
            FORM.replace("hdx-forms-footer", "unrelated"),
            FORM.replace(
                FOOTER,
                FOOTER
                + '<input type=submit form=event_home_register_form value="确认">',
            ),
            FORM.replace(FOOTER, FOOTER + "<input autocomplete=one-time-code>"),
            FORM.replace("method=post", "method=get"),
            FORM.replace("id=123", "id=1234"),
            FORM.replace("id=123", "id=123&amp;id=456"),
            FORM.replace(
                "/event/reg_submit", "https://other.example.test/event/reg_submit"
            ),
            FORM.replace("type=button", 'type=button formaction="/other"'),
            FORM.replace(FOOTER, "") + FOOTER,
            FORM.replace("</form>", "</form><form hidden></form>"),
        ]:
            self.assertIsNone(self.inspect(variant))

    def test_unrelated_next_step(self):
        self.assertIsNone(
            self.inspect("<form method=post>免费报名<button>下一步</button></form>")
        )


if __name__ == "__main__":
    unittest.main()
