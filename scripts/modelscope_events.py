"""Read the public competition list embedded in ModelScope's rendered pages."""

import json
import re
import time
from datetime import date, datetime
from urllib.parse import urlsplit

if __package__:
    from .global_events import TZ, dated, region
else:
    from global_events import TZ, dated, region

URL = "https://modelscope.cn/events"
SITE = "魔搭社区"


def page_rows(html, page):
    # React Router's stream contains an indexed table. Read only the list seed;
    # never execute page scripts or persist forms, avatars or participant data.
    _, marker, stream = html.partition("streamController.enqueue(")
    if not marker:
        raise ValueError("魔搭公开列表未返回")
    table = json.loads(json.JSONDecoder().raw_decode(stream)[0])

    def obj(index):
        return {
            table[int(key[1:])]: table[ref]
            for key, ref in table[index].items()
            if ref >= 0
        }

    seed_key = f"_{table.index('raceListSeed')}"
    seed = next(
        (
            entry[seed_key]
            for entry in table
            if isinstance(entry, dict) and seed_key in entry
        ),
        None,
    )
    if seed is None or seed < 0:
        raise ValueError("魔搭列表数据结构变化")
    info = obj(seed)
    if info["page"] != page or not info["list"] or not 0 < info["total"] <= 5000:
        raise ValueError("魔搭分页未完整返回")
    rows = {}
    for index in info["list"]:
        event = obj(index)
        eid = event["Id"]
        if type(eid) is not int or eid <= 0 or not event["Title"].strip():
            raise ValueError("魔搭活动缺少编号或标题")
        hosts = [obj(i).get("Name") for i in event.get("OrganizerInfo") or []]
        rows[str(eid)] = event_row(event, "、".join(filter(None, hosts)))
    return info["total"], rows


def schedule(event, anchor):
    # Only explicit schedules. Registration and submission windows are separate.
    try:
        content = json.loads(event.get("Content") or "[]")
    except ValueError:
        content = []
    lines = [event["Title"], event.get("Brief") or ""]

    def visit(node):
        if isinstance(node, list):
            for part in node[2:]:
                if isinstance(part, str):
                    lines.append(part)
                else:
                    visit(part)

    if isinstance(content, list) and content and isinstance(content[0], dict):
        visit(content[0].get("content"))
    text = re.sub(r"[ \t\u3000]", "", "\n".join(lines))
    match = re.search(
        r"(?:活动时间[：:；]?|定于|将于|📅|(?:^|\n)(?=\d{1,2}月\d{1,2}日，来))【?(?:(20\d\d)年)?(\d{1,2})月(\d{1,2})日"
        r"(?:[至到—–-](?:(\d{1,2})月)?(\d{1,2})日)?"
        r"(?:[（(]周.[）)])?】?(?:(\d\d?:\d\d)(?:[至到—–-](\d\d?:\d\d))?)?",
        text,
    )
    if not match:
        return {}
    if re.match(
        r"(?:正式)?(?:截止|关闭报名|开放报名|启动报名|公布|公示|结束)",
        text[match.end() :],
    ):
        return {}
    year, month, day, last_month, last_day, begin, finish = match.groups()
    try:
        first = date(int(year or anchor.year), int(month), int(day))
        if not year:
            first = min(
                (
                    first.replace(year=y)
                    for y in range(anchor.year - 1, anchor.year + 2)
                ),
                key=lambda d: abs((d - anchor).days),
            )
        final_month = int(last_month or month)
        final = date(
            first.year + (final_month < first.month), final_month, int(last_day or day)
        )
        if final >= first:
            return dated(first.isoformat(), final.isoformat(), begin, finish)
    except ValueError:
        pass
    return {}


def event_row(event, organizer):
    title = event["Title"].strip()
    if event.get("Category") == "Medal_Rewards" or "测试专用" in title:
        return None
    venue = (event.get("EventLocation") or "").strip()
    brief = " ".join((event.get("Brief") or "").split())
    location = re.search(r"(?:在|地点[：:])([\u4e00-\u9fff]{2,10})", brief)
    city = (
        region(venue)
        or region(title)
        or (region(location[1]) if location else "")
        or "未标明"
    )
    if city in ("中国", "全国"):
        city = "未标明"
    if "线上" in venue or (not venue and "线上" in title):
        city = "线上"
    deadline = event.get("RegistrationDeadline")
    row = dict(
        title=title,
        city_hint=city,
        venue=venue[:130],
        organizer=organizer[:120],
        text=" ".join(dict.fromkeys(filter(None, [title, venue, organizer, brief])))[
            :600
        ],
        sourceEnded=event["Status"] == 9,
    )
    if event.get("Category") == "hackathon" or re.search("黑客松|hackathon", title, re.I):
        row["competitionKind"] = "黑客松"
    elif event.get("EventType") == "competition":
        row["competitionKind"] = "普通竞赛"
    if deadline:
        stamp = datetime.fromtimestamp(deadline, TZ)
        row["registrationDeadline"] = stamp.isoformat()
        row.update(schedule(event, stamp.date()))
    elif event.get("PublishTime"):
        row.update(
            schedule(
                event,
                datetime.fromisoformat(event["PublishTime"].replace("Z", "+00:00"))
                .astimezone(TZ)
                .date(),
            )
        )
    if event.get("EndTime") and not row.get("end"):
        row["end"] = datetime.fromtimestamp(event["EndTime"], TZ).isoformat()
    signup = (event.get("SignUpUrl") or "").strip()
    if signup.startswith("https://") and not re.search(r"[\s\\]", signup):
        parsed = urlsplit(signup)
        if parsed.hostname and not parsed.username and not parsed.password:
            row["publicSignup"] = signup
    return row


def collect(fetch):
    total, rows = page_rows(fetch(URL), 1)
    size = len(rows)
    pages = (total + size - 1) // size
    if pages > 100:
        raise ValueError("魔搭分页数量异常")
    for page in range(2, pages + 1):
        time.sleep(0.4)
        count, chunk = page_rows(fetch(f"{URL}?page={page}"), page)
        if count != total:
            raise ValueError("魔搭列表在翻页时变更")
        rows.update(chunk)
    if len(rows) != total:
        raise ValueError("魔搭分页重复或缺失")
    return dict(
        pages=pages,
        total=total,
        rows={f"{URL}/{eid}": row for eid, row in rows.items() if row},
    )
