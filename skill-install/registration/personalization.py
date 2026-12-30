"""Apply private registration filters after the public query, before truncation."""

from .records import local_status, read_aliases, record_path, records_dir


def event_urls(row):
    for field in ("url", "registration", "sources", "registrations", "signupSources"):
        value = row.get(field)
        for entry in value if isinstance(value, list) else [value]:
            url = entry.get("url") if isinstance(entry, dict) else entry
            if isinstance(url, str) and url.startswith("https://"):
                yield url


def registration_state(row, aliases, known):
    occurrence = row.get("date")
    if not occurrence:
        return None
    states = set()
    for url in set(event_urls(row)):
        try:
            path = record_path(url, occurrence, aliases)
        except ValueError:
            continue
        if path in known:
            states.add(known[path])
    if not states:
        return None
    return states.pop() if len(states) == 1 else "结果待核实"


def personal_query(api, body, mode):
    if mode not in {"available", "mine", "all"}:
        raise ValueError("请使用 available、mine 或 all")
    if mode == "all":
        return api("/api/events", body)
    aliases = read_aliases()
    known = {path: local_status(path) for path in records_dir().glob("*.status")}
    if not known and mode == "available":
        return api("/api/events", body)
    limit = body["limit"]
    request = {**body, "limit": max(limit, 500)}
    result = api("/api/events", request)
    total = result["total"]
    items = []
    matched = 0
    offset = 0
    page = result
    while True:
        for row in page["items"]:
            state = registration_state(row, aliases, known)
            if mode == "mine":
                if not state:
                    continue
                row = {**row, "registrationStatus": state}
            elif state and state not in {"报名失败", "报名关闭"}:
                continue
            matched += 1
            if len(items) < limit:
                items.append(row)
        offset += len(page["items"])
        if offset >= total:
            break
        if not page["items"] or offset > 50000:
            raise ValueError("查询结果不完整，请缩小范围")
        previous = page["items"][-1]
        page = api("/api/events", {**request, "offset": offset})
        same = (page["previousEventId"] == previous["eventId"]
                if previous.get("eventId") and page.get("previousEventId")
                else page.get("previousUrl") == previous["url"])
        if page["total"] != total or not same:
            raise ValueError("数据批次已变化，请重新查询")
    return {**result, "items": items, "total": matched, "publicTotal": total}
