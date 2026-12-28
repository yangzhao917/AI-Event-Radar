"""Filter public event rows and return only the requested result window."""

from .search import LABELS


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
    found = []
    for row in rows:
        tags = row["tags"]
        if period != "全部" and (period == "未结束") == row["ended"]:
            continue
        if params.get("exclude") and (
            "商业推广" in tags["value"] or "高" in tags["promotion"]
        ):
            continue
        day = row.get("date")
        if (dates[0] and (not day or day < dates[0])) or (
            dates[1] and (not day or day > dates[1])
        ):
            continue
        if any(v.isdisjoint(tags.get(k, [])) for k, v in choices.items()):
            continue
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
            if not all(w in text for w in words) or (
                topics and not any(w in text for w in topics)
            ):
                continue
        found.append(row)
    if sort == "date":
        found.sort(key=lambda r: (r.get("date") or "9999", r.get("time") or ""))
    elif sort == "new":
        found.sort(key=lambda r: r.get("change") != "新增")
    elif sort:
        found.sort(key=lambda r: sort not in r["tags"]["value"])
    return dict(items=found[:limit], total=len(found))
