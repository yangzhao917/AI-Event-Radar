"""Inclusive event start dates relative to the server's Shanghai calendar day."""

import re
from calendar import monthrange
from datetime import timedelta

DAY_OFFSETS = {
    "大前天": -3,
    "前天": -2,
    "昨天": -1,
    "今天": 0,
    "今日": 0,
    "明天": 1,
    "明日": 1,
    "后天": 2,
    "大后天": 3,
}
CALENDAR_OFFSETS = {"上上": -2, "上": -1, "本": 0, "这": 0, "下": 1, "下下": 2}
WEEKDAYS = "一二三四五六日"
PAST = {"近", "最近", "最近的", "过去", "过去的", "此前", "前"}
DIGITS = dict(zip("一二三四五六七八九", range(1, 10)))
DIGITS["两"] = 2
PERIOD = re.compile(
    r"(?P<direction>过去的?|最近的?|近|此前|前|未来的?|接下来的?|今后|往后|后)"
    r"(?P<count>\d{1,3}|[一二两三四五六七八九]?十[一二三四五六七八九]?|[一二两三四五六七八九])"
    r"个?(?P<unit>天|日|周|星期|礼拜|月)(?![份\d]|初|底)"
    r"|(?P<relative>大前天|大后天|前天|昨天|今天|今日|明天|明日|后天)"
    r"|(?P<week>上上|下下|上|下|本|这)个?(?:周|星期|礼拜)(?P<weekday>[一二三四五六日天末])?"
    r"|(?P<month>上上|下下|上|下|本|这)个?月(?!初|底|末)"
    r"|(?P<default>近期|最近(?![的半一二两三四五六七八九十几\d])|两周|(?<!\d)2周|(?<!\d)14天)"
)
RANGE_SEPARATOR = re.compile(r"(?:到|至|~|～|—|-)")


def quantity(text):
    if text.isdecimal():
        return int(text)
    if "十" in text:
        tens, ones = text.split("十")
        return 10 * DIGITS.get(tens, 1) + DIGITS.get(ones, 0)
    return DIGITS[text]


def bounds(match, today):
    if match["direction"]:
        days = quantity(match["count"]) * {"天": 1, "日": 1, "月": 30}.get(
            match["unit"], 7
        )
        if not days:
            return None
        offset = timedelta(days=days - 1)
        return (
            (today - offset, today)
            if match["direction"] in PAST
            else (today, today + offset)
        )
    if match["relative"]:
        day = today + timedelta(days=DAY_OFFSETS[match["relative"]])
        return day, day
    if match["week"]:
        shift = CALENDAR_OFFSETS[match["week"]]
        monday = today + timedelta(weeks=shift, days=-today.weekday())
        sunday = monday + timedelta(days=6)
        weekday = match["weekday"]
        if weekday and weekday != "末":
            day = monday + timedelta(days=WEEKDAYS.index(weekday.replace("天", "日")))
            return day, day
        start = monday + timedelta(days=5) if weekday == "末" else monday
        return (max(start, today) if shift == 0 else start), sunday
    if match["month"]:
        shift = CALENDAR_OFFSETS[match["month"]]
        year, month = divmod(today.month - 1 + shift, 12)
        first = today.replace(year=today.year + year, month=month + 1, day=1)
        last = first.replace(day=monthrange(first.year, first.month)[1])
        return (first if shift else today), last
    return today, today + timedelta(days=13)


def date_range(query, today, *, standalone=False):
    """Leave ambiguous combinations, negation and explicit dates to the planner."""
    text = re.sub(r"\s+", "", query).replace("一下周", "一下的周")
    # Expand the shared week in “下周一到周五” before interpreting the endpoints.
    text = re.sub(
        r"((?:上上|下下|上|下|本|这)周)([一二三四五六日天])(到|至|~|～|—|-)周?([一二三四五六日天])",
        r"\1\2\3\1\4",
        text,
    )
    text = re.sub(r"^(?:从)?今天(?:开始|起)?(?=未来|接下来)", "", text)
    if re.search(r"\d{1,2}月\d|20\d\d[-年/]|\d{1,2}月(?:份|初|底|末)|不限于", text):
        return None
    matches = list(PERIOD.finditer(text))
    if (
        len(matches) == 2
        and matches[0]["relative"] == "今天"
        and matches[1]["direction"]
        and text[matches[0].end() : matches[1].start()] in ("起", "开始")
    ):
        matches = matches[1:]
    if not matches or len(matches) > 2:
        return None
    first, last = matches[0], matches[-1]
    if standalone and (first.start() or last.end() != len(text)):
        return None
    if re.search(
        r"(?:不要|不是|排除|取消|去掉|不看|除了?|不含|截至|截止到?|早于|晚于)$",
        text[: first.start()],
    ):
        return None
    if re.match(
        r"(?:之?[前后]|以前|以后|以外|以来|起|开始到|至|到|和|或|、|内发布|发布|新增|报名截止)",
        text[last.end() :],
    ):
        return None
    if len(matches) == 1:
        return bounds(first, today)
    if not RANGE_SEPARATOR.fullmatch(text[first.end() : last.start()]):
        return None
    left, right = bounds(first, today), bounds(last, today)
    if left and right and left[0] <= right[1]:
        return left[0], right[1]
    return None
