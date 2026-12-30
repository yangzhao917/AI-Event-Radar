"""Use only synthetic records and mocked public queries."""

import hashlib
import json
import runpy
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1] / "skill-install"
sys.path.insert(0, str(ROOT))
from registration import personalization, records

sys.path.pop(0)
DAY = "2099-04-01"
SOURCE = "https://example.test/e/demo"
TARGET = "https://www.huodongxing.com/event/123"
ROW = {"url": SOURCE, "date": DAY, "title": "同名活动"}


class Links(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = patch.object(Path, "home", return_value=Path(tmp.name))
        home.start()
        self.addCleanup(home.stop)
        self.rows = [
            ROW,
            {**ROW, "date": "2099-04-02"},
            {**ROW, "url": SOURCE + "-other"},
        ]

    def search(self, mode="available", limit=10):
        def api(path, body):
            self.assertEqual(path, "/api/events")
            self.assertEqual(set(body) - {"limit", "offset"}, set())
            i = body.get("offset", 0)
            # Force several pages, including a page with no visible rows.
            return {
                "total": len(self.rows),
                "items": self.rows[i : i + 1],
                "previousUrl": self.rows[i - 1]["url"] if i else None,
            }

        return personalization.personal_query(api, {"limit": limit}, mode)

    def test_migrate_and_filter(self):
        digest = hashlib.sha256(
            ("www.huodongxing.com/event/123\n" + DAY).encode()
        ).hexdigest()
        path = records.records_dir() / (digest + ".status")
        path.parent.mkdir(parents=True)
        path.write_text("报名成功")
        stamp = path.stat().st_mtime_ns
        self.assertEqual(self.search()["total"], 3)
        for _ in range(2):
            records.associate(TARGET, [SOURCE + "?src=private"], DAY, historical=True)
        result = self.search(limit=1)
        self.assertEqual((result["total"], result["publicTotal"]), (2, 3))
        self.assertEqual(result["items"], self.rows[1:2])
        self.assertEqual(
            self.search("mine")["items"], [{**ROW, "registrationStatus": "报名成功"}]
        )
        self.assertEqual(self.search("all")["total"], 3)
        self.assertEqual(records.record_path(SOURCE, DAY), path)
        self.assertEqual(path.stat().st_mtime_ns, stamp)
        self.assertNotIn("private", json.dumps(records.read_aliases()))
        self.assertNotIn("example", json.dumps(records.read_aliases()))

    def test_save_after_association_and_later_status_change(self):
        records.associate(TARGET, [SOURCE], DAY)
        self.assertFalse(records.record_path(SOURCE, DAY).exists())
        path = records.record_path(TARGET, DAY)
        for state in (
            "待审核",
            "候补",
            "结果待核实",
            records.SUBMITTED,
            "报名成功",
            "已报名",
            "报名失败",
        ):
            path.write_text(state)
            self.assertEqual(self.search()["total"], 3 if state == "报名失败" else 2)
            self.assertEqual(
                self.search("mine")["items"][0]["registrationStatus"], state
            )

    def test_multi_source_without_alias(self):
        records.save_result(records.record_path(TARGET, DAY), "待审核")
        for field in ("registration", "sources", "signupSources", "registrations"):
            self.rows = [
                {**ROW, field: TARGET if field == "registration" else [{"url": TARGET}]}
            ]
            self.assertEqual(self.search()["total"], 0)
        self.assertFalse(records.read_aliases())

    def test_conflicts_and_missing_history(self):
        with self.assertRaises(ValueError):
            records.associate(TARGET, [SOURCE], DAY, historical=True)
        for url in (TARGET, SOURCE):
            records.save_result(records.record_path(url, DAY), "报名成功")
        with self.assertRaises(ValueError):
            records.associate(TARGET, [SOURCE], DAY)
        self.assertEqual(records.read_aliases(), {})

    def test_shared_paths_and_tracking(self):
        for prefix in (
            "https://example.test/form?id=",
            "https://www.huodongxing.com/event/success?eid=",
        ):
            records.associate(TARGET, [prefix + "123"], DAY)
            self.assertEqual(
                records.record_path(prefix + "123&src=a", DAY),
                records.record_path(TARGET, DAY),
            )
            self.assertNotEqual(
                records.record_path(prefix + "124", DAY),
                records.record_path(TARGET, DAY),
            )

    def test_shipped_code_matches_modules(self):
        text = (ROOT / "public/SKILL.md").read_text()
        code = text.split("# radar-records-start\n")[1].split("# radar-records-end")[0]
        self.assertEqual(
            code,
            runpy.run_path(str(ROOT / "bundle.py"))["bundle"](
                ("records", "personalization")
            ),
        )
        helper = runpy.run_path(str(Path(__file__).with_name("signup_standalone.py")))
        records.save_result(records.record_path(TARGET, DAY), "报名成功")
        records.associate(TARGET, [SOURCE], DAY, historical=True)
        self.assertEqual(helper["run"](None, "status", SOURCE, "", DAY), "报名成功")
