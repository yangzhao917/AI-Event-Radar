"""Replay an immutable SQLite backup into an empty PostgreSQL radar database."""

import argparse
import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path

from .catalog import record
from .storage import Storage, read_items


def migrate(path, dsn):
    target = Storage(path.parent, dsn)
    with (
        closing(
            sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
        ) as source,
        target.db() as db,
    ):
        source.row_factory = sqlite3.Row
        if source.execute("pragma integrity_check").fetchone()[0] != "ok":
            raise ValueError("SQLite 完整性检查失败")
        if (
            db.execute("SELECT 1 FROM runs LIMIT 1").fetchone()
            or db.execute("SELECT 1 FROM usage LIMIT 1").fetchone()
        ):
            raise ValueError("目标库已有数据，拒绝覆盖")
        for row in source.execute("SELECT * FROM runs ORDER BY id"):
            rows = read_items(row["items"])
            coverage = json.loads(row["coverage"])
            if len(rows) != row["count"]:
                raise ValueError("历史数量不匹配")
            record(
                db,
                dict(checked=row["checked"], coverage=coverage, candidates=rows),
                row["reason"],
                row["id"],
            )
            saved = db.execute(
                "SELECT items,added FROM runs WHERE id=%s", (row["id"],)
            ).fetchone()
            if [(e["url"], e["text"]) for e in read_items(saved["items"])] != [
                (e["url"], e["text"]) for e in rows
            ]:
                raise ValueError("历史内容不一致")
            print(
                row["id"],
                row["checked"],
                row["count"],
                "added",
                row["added"],
                "->",
                saved["added"],
            )
        for row in source.execute("SELECT day,calls FROM usage"):
            db.execute("INSERT INTO usage VALUES(%s,%s)", tuple(row))
        timer = source.execute(
            "SELECT enabled,at,last,interval_minutes,next_due FROM timer WHERE id=1"
        ).fetchone()
        db.execute(
            "UPDATE timer SET enabled=%s,at=%s,last=%s,interval_minutes=%s,next_due=%s WHERE id=1",
            tuple(timer),
        )
        db.execute(
            "SELECT setval(pg_get_serial_sequence('runs','id'), COALESCE(max(id),1),count(*)>0) FROM runs"
        )
        print("timer", dict(timer))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("backup", type=Path)
    migrate(parser.parse_args().backup, os.environ["RADAR_DATABASE_URL"])
