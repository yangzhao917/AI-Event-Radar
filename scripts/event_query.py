"""Filter public event rows and return only the requested result window."""

import re
from collections import Counter, defaultdict
from itertools import islice

from .event_filters import FILTER_LABELS as LABELS
from .event_filters import STATUSES
from .search_topics import MAX_TOPICS, TOPIC_ALIASES, match_score, topic_key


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


def status_of(row):
    return "已结束" if row.get("ended") else "进行中"


def collect_facets(facets, row, failed=None):
    # A row missing just one condition can supply choices only for that group.
    if failed is None or failed == "活动状态":
        facets["status"][status_of(row)] += 1
    if failed is None or failed == "排除推广":
        facets["promotionFilter"]["推广" if promoted(row["tags"]) else "非推广"] += 1
    if failed is None:
        for key, values in row["tags"].items():
            facets[key].update(values)
    elif failed in LABELS:
        facets[failed].update(row["tags"].get(failed, []))


def promoted(tags):
    return "商业推广" in tags.get("value", []) or "高" in tags.get("promotion", [])


def facet_options(facets):
    # Rank long lists from all eligible events, independently of the page size.
    result = {}
    for key, counts in facets.items():
        if counts:
            if key in ("area", "city", "site"):
                result[key] = sorted(counts, key=lambda value: (-counts[value], value))
            else:
                result[key] = sorted(counts)
    return result


def query(rows, params):
    filters = params.get("filters", {})
    dates = params.get("dates", ["", ""])
    period = params.get("period", "全部")
    if period == "未结束":
        period = "进行中"
    elif period == "近30天已结束":
        period = "已结束"
    topics = params.get("topics", [])
    keyword = params.get("keyword", "")
    limit = params.get("limit", 30)
    offset = params.get("offset", 0)
    sort = params.get("sort", "")
    if (
        not isinstance(filters, dict)
        or not isinstance(dates, list)
        or len(dates) != 2
        or not isinstance(keyword, str)
        or len(keyword) > 500
        or not isinstance(sort, str)
        or type(offset) != int
        or not 0 <= offset <= 50000
        or type(limit) != int
        or not 1 <= limit <= 50000
        or period not in ("全部", *STATUSES)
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
    words = list(dict.fromkeys(topic_key(keyword).split()))
    expand = params.get("expandTopics") is True
    if expand and len(topics) > MAX_TOPICS:
        raise ValueError("主题数量过多")
    groups = {}
    for label in topics:
        term = topic_key(label)
        if term:
            aliases = TOPIC_ALIASES.get(term) if expand else None
            groups[tuple(map(topic_key, aliases)) if aliases else (term,)] = None
    scores = {}

    def misses(row):
        tags = row["tags"]
        if period != "全部" and status_of(row) != period:
            yield "活动状态"
        if params.get("exclude") and promoted(tags):
            yield "排除推广"
        day = row.get("date")
        if (dates[0] and (not day or day < dates[0])) or (
            dates[1] and (not day or day > dates[1])
        ):
            yield "日期范围"
        for key, selected in choices.items():
            if selected.isdisjoint(tags.get(key, [])):
                yield key
        if words or groups:
            keyword_ok, topic_ok, score = match_score(row, words, groups)
            if not keyword_ok:
                yield "搜索框关键词"
            if not topic_ok:
                yield "对话主题"
            scores[id(row)] = score

    found = []
    alternatives = Counter()
    facets = defaultdict(Counter)
    for row in rows:
        # Only a single failed condition can be relaxed independently.
        failed = list(islice(misses(row), 2))
        if not failed:
            found.append(row)
            collect_facets(facets, row)
        elif len(failed) == 1:
            key = failed[0]
            collect_facets(facets, row, key)
            if not found:
                alternatives[LABELS.get(key, key)] += 1
    # Stable grouping keeps the latest start first within each group.
    found.sort(key=event_start, reverse=True)
    if sort in ("", "relevance") and (words or groups):
        found.sort(key=lambda r: (bool(r.get("ended")), -scores[id(r)], bool(r.get("stale"))))
    elif sort == "priority":
        found.sort(key=exchange_priority)
    elif sort == "new":
        found.sort(key=lambda r: r.get("change") != "新增")
    elif sort and sort not in ("date", "relevance"):
        found.sort(key=lambda r: sort not in r["tags"]["value"])
    result = dict(items=found[offset : offset + limit], total=len(found), facets=facet_options(facets))
    if offset:
        # Detect a shifted page boundary after a background collection.
        result["previousUrl"] = found[offset - 1]["url"] if offset <= len(found) else None
        if offset <= len(found) and found[offset - 1].get("eventId"):
            result["previousEventId"] = found[offset - 1]["eventId"]
    if not found:
        result["alternatives"] = [
            dict(label=label, count=count)
            for label, count in alternatives.most_common(3)
        ]
    return result
