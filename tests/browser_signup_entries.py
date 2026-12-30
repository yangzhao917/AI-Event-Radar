"""Exercise anonymous entry navigation in Chrome against fully intercepted pages."""

import json
import runpy
import unittest
from pathlib import Path

from playwright.sync_api import sync_playwright

signup = runpy.run_path(
    str(Path(__file__).resolve().parents[1] / "skill-install/signup.py")
)
LUMA = "https://luma.com/demo"
HDX = "https://www.huodongxing.com/event/123"
MODEL = "https://modelscope.cn/events/123"
TICKETS = """
<button type="button" onclick="window.wrong=true">立即报名</button>
<div id="hdx-submit-register-btn">
<button type="button" onclick="document.querySelector('article').hidden=false">立即报名</button>
</div>
<article id="hdx-tickets-pc" hidden>
<div class="ticket-item" onclick="this.classList.add('selected')">免费票</div>
<div class="ticket-item">付费票 10元</div>
<div class="hdx-forms-footer">共1张，合计：0.00 返回
<button type="button" onclick="window.advanced=true">下一步</button></div></article>
"""


class EntryTests(unittest.TestCase):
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
        self.context = self.browser.new_context(service_workers="block")
        self.addCleanup(self.context.close)
        self.pages = {}
        self.unexpected = []
        self.context.set_offline(True)
        self.context.route("**/*", self.intercept)
        self.page = self.context.new_page()
        self.page.set_default_timeout(2000)

    def intercept(self, route):
        req = route.request
        if req.method == "GET" and req.url in self.pages:
            return route.fulfill(
                body=self.pages[req.url], content_type="text/html; charset=utf-8"
            )
        self.unexpected.append(req.url)
        return route.abort()

    def tearDown(self):
        self.assertEqual(self.unexpected, [])

    def open(self, url, body):
        self.pages[url] = body
        self.page.goto(url)
        return signup["open_entry"](self.page)

    def test_hdx_select_one_free_ticket(self):
        self.open(HDX, TICKETS)
        self.assertTrue(self.page.evaluate("window.advanced && !window.wrong"))
        self.assertEqual(self.page.locator(".selected").inner_text(), "免费票")

    def test_hdx_decline_ambiguous_or_nonzero(self):
        for body in [
            TICKETS.replace("付费票 10元", "免费票"),
            TICKETS.replace("0.00", "0.01"),
            TICKETS.replace("共1张", "共2张"),
        ]:
            self.open(HDX, body)
            self.assertFalse(self.page.evaluate("window.advanced || window.wrong"))

    def test_luma_single_current_free_offer(self):
        offer = {
            "@type": "Offer",
            "url": LUMA,
            "price": 0,
            "availability": "https://schema.org/InStock",
        }
        for offers in [
            [offer],
            [offer, offer],
            [{**offer, "url": LUMA + "2"}],
            [{**offer, "price": 10}],
            [{**offer, "availability": "https://schema.org/SoldOut"}],
        ]:
            event = json.dumps({"@type": "Event", "url": LUMA, "offers": offers})
            self.open(
                LUMA,
                f"""<script type="application/ld+json">{event}</script>
                <div class="cta"><button type="button" onclick="document.querySelector('dialog').showModal()">报名</button></div>
                <dialog>报名表</dialog>""",
            )
            self.assertEqual(
                self.page.locator("dialog").is_visible(), offers == [offer]
            )

    def test_modelscope_localized_path(self):
        hint = self.open(
            MODEL + "/%E6%B4%BB%E5%8A%A8%E4%BB%8B%E7%BB%8D",
            "登录 / 注册<button type=button>立即报名</button>",
        )
        self.assertIn("登录", hint)

    def test_modelscope_dialog(self):
        self.open(
            MODEL,
            """<button type="button" aria-haspopup="dialog"
          onclick="document.querySelector('dialog').showModal()">立即报名</button><dialog>报名表</dialog>""",
        )
        self.assertTrue(self.page.locator("dialog").is_visible())

    def test_modelscope_navigate_own_form_only(self):
        self.pages[MODEL + "/form"] = "<h1>报名表</h1>"
        for dest in [MODEL + "/form", MODEL + "4/form", "https://example.test/form"]:
            self.open(MODEL, f'<a href="{dest}">去报名</a>')
            self.assertEqual(self.page.url, dest if dest in self.pages else MODEL)

    def test_modelscope_no_one_click_registration(self):
        button = (
            '<button type="button" onclick="window.submitted=true">立即报名</button>'
        )
        for text in ["请先登录", "扫码报名", ""]:
            self.open(MODEL, text + button)
            self.assertFalse(self.page.evaluate("window.submitted"))


if __name__ == "__main__":
    unittest.main()
