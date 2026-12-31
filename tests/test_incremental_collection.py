from datetime import datetime, timedelta
from pathlib import Path
import tempfile
import unittest

from scripts.events import TZ
from scripts.repositories.radar import RadarRepository


class IncrementalCollectionTests(unittest.TestCase):
    def test_full_scan_checkpoint_controls_incremental_window(self):
        with tempfile.TemporaryDirectory() as directory:
            repository = RadarRepository(Path(directory))
            current = datetime(2027, 1, 1, 10, 0, tzinfo=TZ)
            sites = ["Luma", "魔搭社区", "Kaggle", "AI Builder Lab"]

            self.assertTrue(repository.full_scan_due(current, sites))
            repository.mark_collection(current, sites, True, set(sites))
            self.assertFalse(repository.full_scan_due(current + timedelta(minutes=10), sites))

            repository.mark_collection(
                current + timedelta(minutes=10), sites, False, {"Luma", "Kaggle"}
            )
            self.assertFalse(repository.full_scan_due(current + timedelta(hours=5), sites))
            self.assertTrue(repository.full_scan_due(current + timedelta(hours=6), sites))

            with repository.db() as db:
                rows = {
                    row["site"]: dict(row)
                    for row in db.execute(
                        "SELECT site,last_incremental,last_full FROM collection_checkpoints"
                    )
                }
            self.assertEqual(rows["Luma"]["last_incremental"], "2027-01-01T10:10:00+08:00")
            self.assertEqual(rows["Luma"]["last_full"], "2027-01-01T10:00:00+08:00")
            self.assertEqual(rows["魔搭社区"]["last_incremental"], "2027-01-01T10:00:00+08:00")


if __name__ == "__main__":
    unittest.main()
