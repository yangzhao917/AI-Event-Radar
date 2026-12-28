"""Shared schedule inference and event selection policy."""

import re
from datetime import date


def schedule_info(text, checked):
    """Use the closest year consistent with the printed weekday, never today's year blindly."""
    match = re.match(
        r"^(\d{1,2})/(\d{1,2}) 周([一二三四五六日])(?: (\d\d?:\d\d(?:[–-]\d\d?:\d\d)?))?(?:\s*–\s*\d+/\d+)?\s+",
        text,
    )
    if not match:
        return {}
    anchor = date.fromisoformat(checked[:10])
    for year in (anchor.year, anchor.year + 1, anchor.year - 1):
        try:
            day = date(year, int(match[1]), int(match[2]))
        except ValueError:
            continue
        if (
            abs((day - anchor).days) <= 183
            and "一二三四五六日"[day.weekday()] == match[3]
        ):
            title = re.split(
                r" (?:沙龙讲座|实战工作坊|大会峰会|项目路演|社群聚会|黑客松与竞赛|产业对接|展览展会|培训课程) ",
                text[match.end() :],
            )[0]
            return dict(date=day.isoformat(), time=match[4] or "", title=title[:65])
    return {}


def priority(row, today):
    text = row["text"]
    schedule = schedule_info(text, today.isoformat())
    day = row.get("date") or schedule.get("date")
    title = row.get("title") or schedule.get("title") or text[:80]
    days = (date.fromisoformat(day) - today).days if day else None
    reasons = []
    score = 0
    if days is not None and 0 <= days < 14:
        score += 10
        reasons.append("两周内")
    elif (
        days is not None
        and 14 <= days <= 60
        and re.search("峰会|大会|博览会|黑客松", text)
    ):
        score += 5
        reasons.append("近期大会")
    if re.search(
        "开发者|黑客松|hackathon|架构|开源|技术拆解|技术分享|meetup|源码|模型微调|智能体搭建",
        title,
        re.I,
    ):
        score += 8
        reasons.append("技术交流")
    elif re.search("实战|实操|工作坊|workshop", title, re.IGNORECASE):
        score += 3
        reasons.append("实战活动")
    if re.search("圆桌|闭门|自由交流|路演|供需对接", title):
        score += 2
        reasons.append("行业交流")
    if re.search(
        "招生|招商|代理招募|加盟|课程推介|产品推介|产品宣讲|训练营|培训班|销售转化|研修班|资料领取",
        text,
    ):
        return -10, []
    if re.search(
        "培训|总裁班|实战营|精品课|研修|特训|创业营|付费课|销售实战|考证|招生|获客|训练师",
        title,
    ):
        return -8, []
    if row.get("stale"):
        score -= 3
    return score, reasons
