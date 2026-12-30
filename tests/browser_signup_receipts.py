"""Offline receipt parsing and duplicate guards using fake events and a temp home."""

import hashlib
import runpy
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

signup = runpy.run_path(
    str(Path(__file__).resolve().parents[1] / "skill-install/signup.py")
)
receipt = signup["receipt"]
record_path = signup["record_path"]
DAY = "2099-04-02"


class Receipts(unittest.TestCase):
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
        cls.page = cls.browser.new_page(offline=True, service_workers="block")
        cls.page.route("**/*", lambda route: route.abort())

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def check(self, html, expected):
        with self.subTest(html=html):
            self.page.set_content(html)
            self.assertEqual(receipt(self.page), expected)

    def test_plain_text_pending(self):
        for html in [
            "<div>报名已提交</div><p>待主办方审核</p>",
            "<section><span>已提交</span><br><span>待主办方审核</span></section>",
            "<h1>报名成功</h1><div>状态：等待主办方审核。</div>",
            "<div>申请已提交，请等待主办方审核！</div>",
            "<div>提交成功</div><span>待审核</span>",
            "<p>Pending review</p>",
        ]:
            self.check(html, "待审核")

    def test_submission_is_not_approval(self):
        for text in [
            "已提交",
            "报名已提交",
            "报名申请已提交",
            "问卷提交成功",
            "提交完成",
        ]:
            self.check(f"<div>{text}</div>", signup["SUBMITTED"])
        self.check("<div>已提交</div><div>已加入候补名单</div>", "候补")
        self.check("<div>提交成功</div><div>审核未通过</div>", "报名失败")
        self.check("<h2>报名成功</h2><div>报名失败</div>", "结果待核实")
        self.check("<div role=status>报名成功！</div>", "报名成功")

    def test_non_receipts(self):
        for html in [
            "<p>提交问卷即视为已报名</p>",
            "<div>报名成功后请查看邮箱</div>",
            "<p>如显示<span>待主办方审核</span>请等待</p>",
            "<div class=terms><span>报名成功</span></div>",
            "<article>如看到<div>已提交</div>请查收通知</article>",
            "<form><label>已提交</label><textarea>待审核</textarea></form>",
            "<div contenteditable=true>已提交</div>",
            "<p hidden>已提交</p><div aria-hidden=true>待审核</div>",
            "<div style='visibility:hidden'>审核中</div>",
        ]:
            self.check(html, None)


class DuplicateGuard(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        guard = patch.object(Path, "home", return_value=self.home)
        guard.start()
        self.addCleanup(guard.stop)

    def old_record(self, identity):
        key = hashlib.sha256((identity + "\n" + DAY).encode()).hexdigest()
        path = self.home / ".local" / "state" / "ai-event-radar" / (key + ".status")
        path.parent.mkdir(parents=True)
        path.write_text("待审核")
        return path

    def test_receipt_identity_is_not_form_permission(self):
        base = "https://www.huodongxing.com/event/"
        target = base + "123?step=form"
        match = signup["receipt_matches"]
        for tail in [
            "success?eid=123&layout=pc",
            "result?eventId=123",
            "reg_success/?event_id=123",
        ]:
            self.assertTrue(match(target, base + tail))
            self.assertEqual(record_path(target, DAY), record_path(base + tail, DAY))
            self.assertNotEqual(
                signup["record_identity"](urlsplit(base + tail)),
                signup["record_identity"](urlsplit(target)),
            )
        for tail in [
            "success",
            "success?eid=124",
            "success?eid=123&id=124",
            "success?eid=123&eid=",
            "123?eid=999",
            "fake?eid=123",
            "999",
        ]:
            self.assertFalse(match(target, base + tail))
        self.assertFalse(
            match(target, "https://other.example.test/event/success?eid=123")
        )
        self.assertFalse(
            match("https://example.test/form?id=1", "https://example.test/form?id=2")
        )
        self.assertFalse(match("https://luma.com/a", "https://luma.com/b"))
        self.assertTrue(
            match(
                "https://modelscope.cn/events/123",
                "https://modelscope.cn/events/123/form",
            )
        )
        self.assertFalse(
            match(
                "https://modelscope.cn/events/123",
                "https://modelscope.cn/events/124/form",
            )
        )

    def test_old_main_record_blocks_other_links(self):
        path = self.old_record("www.huodongxing.com/event/123")
        for url in [
            "https://wh.huodongxing.com/event/123/?src=test#form",
            "https://huodongxing.com/event/123",
            "https://www.huodongxing.com/event/123?registration=1",
            "https://m.huodongxing.com/event/detail?eventId=123",
            "https://www.huodongxing.com/event/reg_submit?id=123",
        ]:
            with self.subTest(url=url):
                self.assertEqual(record_path(url, DAY), path)
                result = signup["run"](None, "register", url, "示例", DAY)
                self.assertIn("重复", result)
        self.assertEqual(path.read_text(), "待审核")

    def test_old_alias_and_distinct_events(self):
        path = self.old_record("wh.huodongxing.com/event/123")
        self.assertEqual(
            record_path("https://wh.huodongxing.com/event/123?x=1", DAY), path
        )
        url = "https://www.huodongxing.com/event/123"
        reference = record_path(url, DAY)
        self.assertNotEqual(record_path(url, "2099-04-03"), reference)
        self.assertNotEqual(record_path(url + "4", DAY), reference)
        self.assertNotEqual(
            record_path("https://not-huodongxing.com/event/123", DAY), reference
        )

    def test_other_platforms(self):
        self.assertEqual(
            record_path("https://lu.ma/example", DAY),
            record_path("https://luma.com/example/", DAY),
        )
        self.assertEqual(
            record_path("https://modelscope.cn/events/12/活动介绍", DAY),
            record_path("https://www.modelscope.cn/events/12/form", DAY),
        )


if __name__ == "__main__":
    unittest.main()
