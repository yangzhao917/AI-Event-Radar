import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from scripts.webapp import Radar
from scripts.dedup import consolidate, review_pending, decisions, candidates


def listing(site, title="人工智能开发者大会", city="北京", **changes):
    row = dict(
        text=title,
        title=title,
        tags=dict(city=[city], site=[site]),
        url="https://" + site,
        date="2026-12-29",
        time="09:00",
        ended=False,
    )
    return dict(row, **changes)


class DedupTests(unittest.TestCase):
    def test_links_and_filters(self):
        a, b = listing("a"), listing("b")
        for row in [a, b]:
            row["registrations"] = [
                dict(
                    name="Luma", url=row["url"] + "/join", checked="today", stale=False
                )
            ]
        b["signupSources"] = [dict(name="c", url="https://c")]
        merged, stats = consolidate([a, b], {})
        self.assertEqual(stats["removed"], 1)
        self.assertEqual(len(merged[0]["sources"]), 3)
        self.assertEqual(len(merged[0]["registrations"]), 2)
        self.assertEqual(merged[0]["tags"]["site"], ["a", "b"])

    def test_modelscope_deadline_survives_merge(self):
        deadline = "2026-12-28T17:00:00+08:00"
        rows = [listing("联谱"), listing("魔搭社区", registrationDeadline=deadline)]
        merged, _ = consolidate(rows, {})
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["registrationDeadline"], deadline)
        self.assertEqual(merged[0]["date"], "2026-12-29")

    def test_distinct_sessions(self):
        for changes in [dict(city="上海"), dict(date="2026-12-30"), dict(time="14:00")]:
            self.assertFalse(candidates([listing("a"), listing("b", **changes)]))

    def test_name_in_description(self):
        rows = [
            listing("a", "AI Memory Mini Hackathon 北京站"),
            listing(
                "b", "烂摊子接力赛", text="举办 AI Memory Mini Hackathon，现场组队"
            ),
        ]
        self.assertEqual(candidates(rows)[0][2], "review")
        rows[1]["time"] = "15:00"
        self.assertFalse(candidates(rows))

    def test_no_chain_merge(self):
        rows = [listing("a"), listing("b", time="时间待定"), listing("c", time="15:00")]
        merged, _ = consolidate(rows, {key: True for _, _, _, key in candidates(rows)})
        self.assertEqual(len(merged), 2)

    def test_cached_review(self):
        rows = [
            listing("a"),
            listing("b", "人工智能开发者大会 北京站", time="时间待定"),
        ]
        with TemporaryDirectory() as folder:
            storage = Radar(Path(folder))
            self.assertEqual(consolidate(rows, {})[1]["pending"], 1)
            self.assertEqual(
                review_pending(storage, rows, review=lambda batch: {1}), (1, 0)
            )
            self.assertEqual(
                review_pending(storage, rows[::-1], review=self.fail), (0, 0)
            )
            with storage.db() as db:
                merged, _ = consolidate(rows, decisions(db))
            self.assertEqual(len(merged), 1)
            self.assertEqual(merged[0]["time"], "09:00")
