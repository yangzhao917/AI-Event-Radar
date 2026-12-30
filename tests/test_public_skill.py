"""Exercise the standalone installation example against a fixed public snapshot."""

import io
import runpy
import tempfile
import json
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
from zipfile import ZipFile


PUBLIC = Path(__file__).resolve().parents[1] / "skill-install" / "public"


class SkillReleaseTests(unittest.TestCase):
    def test_embedded_check_uses_manifest_only_for_current_install(self):
        namespace = runpy.run_path(str(PUBLIC.parent / "update.py"))
        checker = namespace["check"]
        artifact = (PUBLIC / "SKILL.md").read_bytes()
        manifest = (PUBLIC / "version.json").read_bytes()
        version = json.loads(manifest)["version"]
        embedded = artifact.split(b"# radar-update-start\n")[1].split(
            b"# radar-update-end"
        )[0]
        self.assertEqual(embedded, (PUBLIC.parent / "update.py").read_bytes())
        signup = artifact.split(b"# radar-signup-start\n")[1].split(b"# radar-signup-end")[0]
        self.assertEqual(signup, runpy.run_path(str(PUBLIC.parent / "bundle.py"))["bundle"]().encode())
        self.assertIn(f'version: "{version}"', artifact.decode())
        self.assertIn(
            f'version: "{version}"', (PUBLIC.parents[1] / "SKILL.md").read_text()
        )
        self.assertIn(version, (PUBLIC / "index.html").read_text())
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "ai-event-radar" / "SKILL.md"
            target.parent.mkdir()
            target.write_bytes(artifact)
            with patch.dict(
                checker.__globals__,
                fetch=lambda name, limit: {"version.json": manifest}[name],
            ):
                self.assertEqual(checker(target), "current " + version)
                target.write_bytes(artifact + b"local edits")
                self.assertEqual(checker(target), "preserved")
                self.assertTrue(target.read_bytes().endswith(b"local edits"))


class PublicSkillTests(unittest.TestCase):
    def test_package_matches_installation(self):
        with ZipFile(PUBLIC / "ai-event-radar.zip") as archive:
            self.assertEqual(archive.namelist(), ["ai-event-radar/SKILL.md"])
            self.assertEqual(
                archive.read("ai-event-radar/SKILL.md"),
                (PUBLIC / "SKILL.md").read_bytes(),
            )

    def setUp(self):
        snapshot = dict(
            today="2026-12-29",
            activeChecked="test",
            labels=dict(site="来源", kind="活动属性", area="", city="", fee="", format="", period=""),
            citiesByArea={"湖北": ["武汉", "襄阳"], "江苏": ["南京"]},
            topicGroups=[["人工智能安全", "AI Safety"], ["灵巧手", "机器人灵巧手"]],
        )

        def respond(request, timeout):
            path = urlsplit(request.full_url).path
            if path == "/api/state":
                return io.BytesIO(json.dumps(snapshot).encode())
            self.assertEqual(path, "/api/events")
            return io.BytesIO(
                json.dumps(
                    dict(items=[], total=0, body=json.loads(request.data))
                ).encode()
            )

        source = (
            (PUBLIC / "SKILL.md").read_text().split("```python\n")[1].split("\n```")[0]
        )
        env = {}
        with patch("urllib.request.urlopen", respond), redirect_stdout(io.StringIO()):
            exec(source, env)
        self.search = env["search"]

    def test_source_followups(self):
        c, r, _ = self.search(site=["Kaggle"], status="进行中", kind=["竞赛"])
        self.assertEqual(r["body"]["filters"], {"site": ["Kaggle"]})
        self.assertEqual(r["body"]["dates"], ["", ""])
        c, r, link = self.search(c, site=["ModelScope", "魔搭"])
        self.assertEqual(r["body"]["filters"], {"site": ["魔搭社区"]})
        self.assertEqual(r["body"]["period"], "进行中")
        self.assertEqual(parse_qs(urlsplit(link).query)["site"], ["魔搭社区"])
        for kind in ("黑客松", "普通竞赛"):
            filtered, _, _ = self.search(c, kind=[kind])
            _, r, _ = self.search(filtered, site=[])
            self.assertEqual(r["body"]["filters"], {"kind": [kind]})
        _, r, _ = self.search(c, kind=["竞赛"])
        self.assertEqual(r["body"]["filters"]["kind"], ["普通竞赛", "黑客松"])

    def test_source_aliases(self):
        from scripts.search_intent import SOURCES
        names = ["ai-event-now", "LianPu", "QuTanSuo", "AIBuilderLab", "HuoDongXing",
                 "lu.ma", "通往AGI之路", "ModelScope.cn", "KAGGLE.COM"]
        _, r, _ = self.search(site=names)
        self.assertCountEqual(r["body"]["filters"]["site"], SOURCES)
        with self.assertRaises(ValueError):
            self.search(site=["未知平台"])

    def test_linked_filters(self):
        c, r, _ = self.search(area=["湖北"], window="week", fee=["免费"])
        self.assertEqual(r["body"]["dates"], ["2026-12-29", "2027-01-03"])
        c, r, link = self.search(c, window="all", city=["武汉"])
        self.assertEqual(r["body"]["dates"], ["", ""])
        self.assertNotIn("from=", link)
        _, r, _ = self.search(c, city=[])
        self.assertEqual(r["body"]["filters"], {"area": ["湖北"], "fee": ["免费"]})
        _, r, _ = self.search(c, city=["南京"], window="nextWeek")
        self.assertNotIn("area", r["body"]["filters"])
        self.assertEqual(r["body"]["dates"], ["2027-01-04", "2027-01-10"])

    def test_location_scope_and_followup(self):
        c, _, _ = self.search(city=["武汉"], fee=["免费"])
        c, r, link = self.search(c, area=["全国"])
        self.assertEqual(r["body"]["filters"], dict(area=["中国大陆", "港澳台"], fee=["免费"]))
        self.assertEqual(parse_qs(urlsplit(link).query)["area"], ["中国大陆", "港澳台"])
        c, r, _ = self.search(c, area=["湖北"], city=["武汉"])
        _, r, _ = self.search(c, area=[])
        self.assertEqual(r["body"]["filters"], dict(city=["武汉"], fee=["免费"]))

    def test_status_format_and_time(self):
        c, _, _ = self.search(window="week", status="未结束", format=["线上"], period=["晚上"])
        c, r, link = self.search(c, format=["线下"])
        self.assertEqual(r["body"]["period"], "进行中")
        self.assertEqual(r["body"]["dates"], ["2026-12-29", "2027-01-03"])
        self.assertEqual(r["body"]["filters"], dict(format=["线下"], period=["晚上"]))
        self.assertEqual(parse_qs(urlsplit(link).query)["status"], ["进行中"])
        _, r, _ = self.search(c, status="近30天已结束", format=[])
        self.assertEqual(r["body"]["period"], "已结束")
        self.assertNotIn("format", r["body"]["filters"])

    def test_subject_link_and_literal(self):
        names = ["AI Safety", "灵巧手", "RAG"]
        c, r, link = self.search(topics=names + ["人工智能安全"], keyword="A + B & #")
        self.assertEqual(r["body"]["topics"], names)
        self.assertTrue(r["body"]["expandTopics"])
        self.assertEqual(
            parse_qs(urlsplit(link).fragment), {"q": ["A + B & #"], "subject": names}
        )
        _, r, link = self.search(c, topics=["RAG"], literal=True, keyword="")
        self.assertFalse(r["body"]["expandTopics"])
        self.assertEqual(urlsplit(link).fragment, "topic=RAG")
