"""Import anonymous Kaggle competition listings without credentials or user data."""

import json
import re
import time
from datetime import datetime
from urllib.request import Request

if __package__:
    from .global_events import TZ, in_window
else:
    from global_events import TZ, in_window

SITE = "Kaggle"
URL = "https://www.kaggle.com/competitions"
LIST_ENDPOINT = (
    "https://www.kaggle.com/api/i/competitions.CompetitionService/ListCompetitions"
)


def list_request(community, completed, token):
    selector = dict(
        listOption="LIST_OPTION_COMPLETED" if completed else "LIST_OPTION_ACTIVE",
        sortOption="SORT_OPTION_RECENTLY_CLOSED"
        if completed
        else "SORT_OPTION_DEFAULT",
    )
    if community:
        selector["hostSegmentIdFilter"] = 10
        if not completed:
            selector["participationFilter"] = "PARTICIPATION_FILTER_OPEN"
    body = dict(
        selector=selector,
        pageSize=100,
        pageToken=token,
        readMask="competitions,totalResults",
    )
    return Request(
        LIST_ENDPOINT, json.dumps(body).encode(), {"Content-Type": "application/json"}
    )


def timestamp(value):
    stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if not stamp.tzinfo:
        raise ValueError("Kaggle 时间缺少时区")
    return stamp.astimezone(TZ).isoformat(timespec="seconds")


def competition_row(event):
    slug = event["competitionName"]
    title = event["title"].strip()
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", slug) or not title:
        raise ValueError("Kaggle 竞赛链接或标题无效")
    start = timestamp(event["dateEnabled"])
    end = timestamp(event["deadline"]) if event.get("deadline") else None
    if end and end <= start:
        raise ValueError("Kaggle 竞赛时间异常")
    host = event.get("hostName") or (event.get("organization") or {}).get("name", "")
    hackathon = event.get("hackathon") or re.search(r"黑客松|hackathon", title, re.I)
    kind = "黑客松" if hackathon else "竞赛"
    summary = " ".join((event.get("briefDescription") or "").split())
    row = dict(
        title=title,
        competitionKind="黑客松" if hackathon else "普通竞赛",
        organizer=host,
        city_hint="线上",
        start=start,
        text=f"{title} Kaggle {kind} {host} {summary}".strip()[:600],
    )
    if end:
        row["end"] = end
    if event.get("prohibitNewEntrantsExplicitDeadline"):
        row["kaggleEntryDeadline"] = timestamp(
            event["prohibitNewEntrantsExplicitDeadline"]
        )
    return f"{URL}/{slug}", row


def collect(fetch):
    current = datetime.now(TZ)
    rows = {}
    pages = 0
    for community in (False, True):
        for completed in (False, True):
            tokens = set()
            token = ""
            seen = set()
            while True:
                if token in tokens or len(tokens) >= 50:
                    raise ValueError("Kaggle 翻页异常")
                tokens.add(token)
                if pages:
                    time.sleep(0.4)
                data = json.loads(fetch(list_request(community, completed, token)))
                pages += 1
                batch = data.get("competitions", [])
                if not batch and (
                    token or data.get("totalResults") != 0 or data.get("nextPageToken")
                ):
                    raise ValueError("Kaggle 列表未完整返回")
                last_row = None
                for event in batch:
                    url, row = competition_row(event)
                    if completed and "end" not in row:
                        raise ValueError("Kaggle 已结束竞赛缺少截止日期")
                    last_row = row
                    seen.add(url)
                    rows[url] = row
                token = data.get("nextPageToken")
                if not token:
                    if len(seen) < data["totalResults"]:
                        raise ValueError("Kaggle 分页缺失")
                    break
                # Closed lists are ordered by submission deadline, newest first.
                if completed and last_row and not in_window(last_row, current):
                    break
    if not rows:
        raise ValueError("Kaggle 竞赛列表为空")
    return dict(rows=rows, pages=pages, total=len(rows))
