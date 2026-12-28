"""Filter public event rows and return only the requested result window."""

import re
from collections import Counter
from itertools import islice

from .search import LABELS


def event_start(row):
    day = row.get("date")
    clock = re.match(r"^(\d{1,2}):(\d{2})", row.get("time") or "") if day else None
    minutes = int(clock[1]) * 60 + int(clock[2]) if clock else -1
    return day or "", minutes


def exchange_priority(row):
    return (
        bool(row.get("ended")),
        "中国（含港澳台）" not in row["tags"].get("area", []),
        0 if row.get("ended") else -row.get("priority", 0),
    )


def query(rows, params):
    filters = params.get("filters", {})
    dates = params.get("dates", ["", ""])
    period = params.get("period", "全部")
    topics = params.get("topics", [])
    keyword = params.get("keyword", "")
    limit = params.get("limit", 30)
    sort = params.get("sort", "")
    if (
        not isinstance(filters, dict)
        or not isinstance(dates, list)
        or len(dates) != 2
        or not isinstance(keyword, str)
        or len(keyword) > 500
        or not isinstance(sort, str)
        or type(limit) != int
        or not 1 <= limit <= 50000
        or period not in ("全部", "未结束", "近30天已结束")
        or any(key not in LABELS for key in filters)
        or any(
            not isinstance(v, list)
            or len(v) > 500
            or not all(isinstance(s, str) for s in v)
            for v in [dates, topics, *filters.values()]
        )
    ):
        raise ValueError("筛选条件无效")
    choices = {k: set(v) for k, v in filters.items() if v}
    words = keyword.lower().split()
    topics = [s.lower() for s in topics]

    def misses(row):
        tags = row["tags"]
        if period != "全部" and (period == "未结束") == row["ended"]:
            yield "活动状态"
        if params.get("exclude") and (
            "商业推广" in tags["value"] or "高" in tags["promotion"]
        ):
            yield "排除推广"
        day = row.get("date")
        if (dates[0] and (not day or day < dates[0])) or (
            dates[1] and (not day or day > dates[1])
        ):
            yield "日期范围"
        for key, selected in choices.items():
            if selected.isdisjoint(tags.get(key, [])):
                yield LABELS[key]
        if words or topics:
            text = " ".join(
                filter(
                    None,
                    [
                        row["text"],
                        row.get("title"),
                        row.get("organizer"),
                        row.get("venue"),
                        *row.get("variants", []),
                    ],
                )
            ).lower()
            if not all(w in text for w in words):
                yield "搜索框关键词"
            if topics and not any(w in text for w in topics):
                yield "对话主题"

    found = []
    alternatives = Counter()
    for row in rows:
        # Only a single failed condition can be relaxed independently.
        failed = list(islice(misses(row), 1 if found else 2))
        if not failed:
            found.append(row)
        elif len(failed) == 1 and not found:
            alternatives[failed[0]] += 1
    # Stable grouping keeps the latest start first within each group.
    found.sort(key=event_start, reverse=True)
    if sort == "priority":
        found.sort(key=exchange_priority)
    elif sort == "new":
        found.sort(key=lambda r: r.get("change") != "新增")
    elif sort and sort != "date":
        found.sort(key=lambda r: sort not in r["tags"]["value"])
    result = dict(items=found[:limit], total=len(found))
    if not found:
        result["alternatives"] = [
            dict(label=label, count=count)
            for label, count in alternatives.most_common(3)
        ]
    return result
