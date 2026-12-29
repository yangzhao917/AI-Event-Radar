"""Public event feeds and paginated directories. Geography never controls inclusion."""

import html
import json
import re
import time
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

if __package__:
    from .regions import CITY_PROVINCE, province_of
else:
    from regions import CITY_PROVINCE, province_of

TZ = ZoneInfo("Asia/Shanghai")
FEED = "https://aieventnow.com/events.ics"
PLACES = "北京 上海 广州 深圳 杭州 成都 南京 武汉 重庆 西安 天津 苏州 厦门 青岛 长沙 合肥 东莞 郑州 宁波 佛山 无锡 福州 济南 大连 珠海 南昌 沈阳 南宁 海口 三亚 长春 哈尔滨 昆明 贵阳 兰州 石家庄 南通 泉州 温州 嘉兴 常州 台州 金华 宁德 绍兴 太原 中山 惠州 徐州 芜湖 洛阳 烟台 西宁 乌鲁木齐 呼和浩特 银川 拉萨 盐城 昆山 张家口 大理 十堰 邯郸 香港 澳门 台北 新加坡 首尔 东京 伦敦 巴黎 纽约 旧金山 洛杉矶 迪拜 曼谷 吉隆坡 西雅图 悉尼 多伦多 温哥华 线上".split()
ALIASES = dict(
    zip(
        "beijing shanghai guangzhou shenzhen hangzhou chengdu nanjing wuhan chongqing xian tianjin suzhou xiamen qingdao changsha hefei dongguan zhengzhou ningbo foshan wuxi fuzhou jinan dalian zhuhai".split(),
        PLACES,
    )
)
ALIASES.update(
    {
        "hong kong": "香港",
        "singapore": "新加坡",
        "san francisco": "旧金山",
        "online": "线上",
        "virtual": "线上",
        "tokyo": "东京",
        "london": "伦敦",
        "new york": "纽约",
        "dubai": "迪拜",
    }
)


def region(text):
    if re.search(r"^线上|线上活动|纯线上|网络直播|^在线活动", text):
        return "线上"
    match = re.search("|".join(PLACES), text)
    if match:
        return match[0]
    for slug, city in ALIASES.items():
        if re.search(rf"\b{slug}\b", text, re.I):
            return city
    return ""


def clean_city(value):
    value = value.strip()
    if value in ("", "$undefined", "待定", "无", "未定", "-", "其他"):
        return ""
    if value.startswith("ex_"):
        return value[3:]
    if len(value) > 20:
        return region(value)
    value = (
        value.replace("臺灣", "台湾").replace("臺北", "台北").replace("澳門", "澳门")
    )
    if value in ("中国香港", "香港特别行政区"):
        return "香港"
    if value in ("中国澳门", "澳门特别行政区"):
        return "澳门"
    if value in ("中国台湾", "台湾省"):
        return "台湾"
    if value.startswith(("中国台湾", "台湾省")):
        value = value[4:] if value.startswith("中国") else value[3:]
    if value.startswith("中国") and len(value) > 2:
        value = value[2:]
    if value in CITY_PROVINCE:
        return value
    if value not in PLACES and value != "线上+线下":
        value = next((name for name in PLACES if value.startswith(name)), value)
    return value.removesuffix("市") if len(value) > 2 else value


def calendar_stamp(raw):
    if len(raw) == 8:
        return datetime.strptime(raw, "%Y%m%d").replace(tzinfo=TZ)
    return (
        datetime.strptime(raw, "%Y%m%dT%H%M%SZ")
        .replace(tzinfo=timezone.utc)
        .astimezone(TZ)
    )


def feed_rows(body):
    data = re.sub(r"\r?\n[ \t]", "", body).replace("\r", "")
    if not data.rstrip().endswith("END:VCALENDAR") or data.count(
        "BEGIN:VEVENT"
    ) != data.count("END:VEVENT"):
        raise ValueError("活动日历不完整")
    result = {}
    for block in re.findall(r"BEGIN:VEVENT\n(.*?)\nEND:VEVENT", data, re.S):
        obj = {
            k.split(";")[0]: v.replace(r"\,", ",").replace(r"\n", " ")
            for line in block.splitlines()
            for k, _, v in [line.partition(":")]
        }
        url = obj.get("URL", "")
        if not re.fullmatch(r"https://aieventnow\.com/e/[\w-]+/", url):
            continue
        venue = obj.get("LOCATION", "")
        city = (
            clean_city(venue.split("·")[0])
            if "·" in venue
            else region(venue) or (clean_city(venue) if len(venue) <= 5 else "")
        )
        title = obj["SUMMARY"]
        start, end = map(calendar_stamp, (obj["DTSTART"], obj["DTEND"]))
        result[url] = dict(
            city_hint=city,
            venue=venue,
            title=title,
            text=f"{title} {venue} {obj.get('DESCRIPTION', '').replace(url, '')}".strip()[
                :600
            ],
            start=start.isoformat(),
            end=end.isoformat(),
            allDay=len(obj["DTSTART"]) == 8,
        )
    return result


def dated(day, last, begin="", finish=""):
    first = date.fromisoformat(day)
    final = date.fromisoformat(last) if last and last != "$undefined" else first

    def stamp(d, t):
        return datetime.fromisoformat(f"{d}T{t.zfill(5)}").replace(tzinfo=TZ)

    start = stamp(first, begin or "00:00")
    end = stamp(final, finish) if finish else stamp(final + timedelta(days=1), "00:00")
    if end <= start:
        end += timedelta(days=1)
    return dict(
        start=start.isoformat(),
        end=end.isoformat(),
        allDay=not begin,
        openEnd=not finish,
    )


def cached_file(folder, key, ttl, load):
    path = folder / key
    if path.exists() and time.time() - path.stat().st_mtime < ttl:
        return path.read_text()
    value = load()
    if not value:
        raise ValueError("空列表")
    tmp = path.with_suffix(".tmp")
    tmp.write_text(value)
    tmp.replace(path)
    return value


def payload_rows(site, body, fetch, folder):
    parts = re.findall(r"self.__next_f.push\((\[1,.*?\])\)</script>", body)
    data = "".join(json.loads(part)[1] for part in parts)
    rows = {}
    lab = site == "AI Builder Lab"
    urls = {}
    if not lab and '"externalRegUrl"' in data:
        sitemap = fetch("https://events.waytoagi.com/sitemap.xml")
        for url in re.findall(
            r"<loc>(https://events.waytoagi.com/events/[^<]+)</loc>", sitemap
        ):
            if (
                re.fullmatch(r"https://events\.waytoagi\.com/events/[^/<>?#\s]+", url)
                and url.split("/")[-1] != "map"
            ):
                urls[url.split("-")[-1]] = url
    for match in re.finditer(r'\{"id":"', data):
        try:
            obj, _ = json.JSONDecoder().raw_decode(data, match.start())
        except ValueError:
            continue
        if (
            not {"title", "city", "date"} <= obj.keys()
            or obj.get("isTest")
            or obj.get("status") in ("cancelled", "draft")
        ):
            continue
        if lab:
            code = obj.get("shortCode") or ""
            if not re.fullmatch(r"[\w-]+", code):
                continue
            url = "https://ai.builderlab.cn/a/" + code
            begin, finish = obj.get("startTime"), obj.get("endTime")
        else:
            url = urls.pop(obj["id"], None)
            if not url:
                continue
            times = re.findall(r"\b\d{1,2}:\d{2}", obj.get("time") or "")
            begin, finish = (times + ["", ""])[:2]
        city = (
            "线上"
            if obj.get("eventMode") == "online"
            else clean_city(obj.get("city") or "")
        )
        venue = obj.get("location" if lab else "venue") or ""
        if venue == "$undefined":
            venue = ""
        title = obj["title"]
        summary = obj.get("highlights" if lab else "excerpt") or ""
        signup = obj.get("registrationLink" if lab else "externalRegUrl")
        row = dict(
            title=title,
            city_hint=city,
            venue=venue[:130],
            text=f"{title} {city} {venue} {summary}"[:500],
        )
        if signup and signup.startswith("https://"):
            row["signupUrl"] = signup
        try:
            row.update(dated(obj["date"], obj.get("endDate"), begin, finish))
        except (TypeError, ValueError):
            pass
        rows[url] = row
    if not lab and not rows and urls:
        raise ValueError("全量活动数据结构变化")
    for code, url in urls.items():
        if not re.fullmatch("e_[a-zA-Z0-9]+", code):
            continue

        def detail(url=url):
            body = fetch(url)
            for raw in re.findall(
                r"<script[^>]*ld\+json[^>]*>(.*?)</script>", body, re.S
            ):
                obj = json.loads(raw)
                if isinstance(obj, dict) and obj.get("@type") == "Event":
                    return raw
            raise ValueError("无结构化详情")

        raw = cached_file(folder, code + ".json", 86400, detail)
        event = json.loads(raw)
        location = event.get("location") or {}
        if isinstance(location, list):
            location = location[0] if location else {}
        city = (
            "线上"
            if "OnlineEvent" in event.get("eventAttendanceMode", "")
            else (location.get("address") or {}).get("addressLocality", "")
        )
        rows[url] = dict(
            title=event["name"],
            city_hint=city,
            text=(event["name"] + " " + city + " " + event.get("description", ""))[
                :500
            ],
            **dated(event["startDate"][:10], (event.get("endDate") or "")[:10]),
        )
    return rows


def lianpu_rows(body, url, parser):
    locations = {}
    for article in re.findall(r"<article\b.*?</article>", body, re.S):
        path = re.search(r'href="(/event/[^"?]+)', article)
        venue = re.search(r'<p class="line-clamp-1">([^<]+)</p>', article)
        if path and venue:
            locations["https://lianpu.com" + path[1]] = html.unescape(venue[1])
    links = parser(url, "/event/")
    links.feed(body)
    links.close()
    rows = {}
    for link, label in links.labels.items():
        venue = locations.get(link, "")
        city = (
            clean_city(venue.split(" / ")[0])
            if " / " in venue
            else region(venue or label)
        )
        rows[link] = dict(
            city_hint=city, venue=venue, text=label, **links.schedule.get(link, {})
        )
    return rows


def fetch_feed(url):
    import subprocess

    response = subprocess.run(
        [
            "curl",
            "-q",
            "-fsS",
            "--compressed",
            "--max-time",
            "35",
            "--max-filesize",
            "15000000",
            url,
        ],
        capture_output=True,
        timeout=38,
        check=True,
    )
    body = response.stdout.decode()
    if not feed_rows(body):
        raise ValueError("订阅中没有活动")
    return body


DOMESTIC = set(
    PLACES[: PLACES.index("新加坡")]
    + "台湾 台中 台南 高雄 新北 新竹 桃园 基隆 花莲 宜兰 彰化 苗栗 屏东 嘉义 澎湖 金门 中国 全国 桂林 珠海 哈尔滨 沈阳 湖州 西宁 柳州 惠州 昆山 绵阳 张家界 武夷山 海口 大连 保定 青岛 漳州 义乌 济宁 厦门 长沙 珠海 唐山 中山 潍坊 包头 常德 镇江 汕头 鄂尔多斯 丽江 泉州 嘉峪关 淮安 湛江 海宁 德阳".split()
)
DOMESTIC.update(
    "临沂 廊坊 株洲 雄安新区 威海 日照 平顶山 衡水 江门 聊城 江阴 池州 衢州 宜宾 扬州 丽水 鄂州 中卫 金门 连江 基隆 澎湖 云林 南投 屏东 宜兰 台东 桃園 臺東".split()
)
PLACES.extend("山景城 布里斯班 拉斯维加斯 波士顿 柏林 雅加达 硅谷".split())
PLACES.extend(sorted(DOMESTIC - set(PLACES)))


def area(city):
    if city in ("线上", "在线", "线上+线下"):
        return "线上"
    if city in ("", "未标明"):
        return "未标明"
    if (
        city in CITY_PROVINCE
        or city in DOMESTIC
        or re.search(r"中国|香港|澳门|台湾|台北|臺北|臺灣|澳門", city)
    ):
        return "中国（含港澳台）"
    if (
        city in PLACES
        or re.fullmatch("[A-Z]{2}", city)
        or re.search(
            "美国|日本|韩国|加拿大|英国|德国|法国|湾区硅谷|硅谷|拉斯维加斯|曼谷|迪拜|波士顿|柏林|雅加达|首尔|马来西亚|新加坡",
            city,
        )
    ):
        return "海外"
    return "其他地区"


def in_window(row, now):
    # If no event schedule is published, use the signup deadline for retention only.
    cutoff = row.get("end") or row.get("registrationDeadline")
    return not cutoff or datetime.fromisoformat(cutoff) > datetime.combine(
        now.date() - timedelta(days=30), datetime.min.time(), TZ
    )


def index_rows(body):
    rows = {}
    summaries = {
        path: html.unescape(re.sub("<[^>]+>", " ", text)).strip()
        for path, text in re.findall(
            r'<li><a href="(e/[\w-]+/)">.*?<br>(.*?)</li>', body, re.S
        )
    }
    for raw in re.findall(r"<script[^>]*ld\+json[^>]*>(.*?)</script>", body, re.S):
        obj = json.loads(raw)
        for wrapper in obj.get("mainEntity", {}).get("itemListElement", []):
            event = wrapper["item"]
            url = event["url"]
            if not re.fullmatch(r"https://aieventnow\.com/e/[\w-]+/", url):
                continue
            title = event["name"]
            place = event.get("location") or {}
            city = (
                "线上"
                if "OnlineEvent" in event.get("eventAttendanceMode", "")
                else clean_city((place.get("address") or {}).get("addressLocality", ""))
            )
            venue = place.get("name") or ""
            host = (event.get("organizer") or {}).get("name", "")
            offer = event.get("offers") or {}
            fee = (
                "免费"
                if event.get("isAccessibleForFree") is True
                else ("¥" + str(offer["price"]) if offer.get("price") else "")
            )
            text = " ".join(
                filter(
                    None,
                    [
                        title,
                        city,
                        venue,
                        host,
                        fee,
                        summaries.get(url.split(".com/")[1]),
                    ],
                )
            )[:600]
            row = dict(
                title=title, text=text, city_hint=city, organizer=host, venue=venue
            )
            begin = event["startDate"]
            finish = event.get("endDate") or ""
            if len(begin) > 10 and len(finish) > 10:
                row.update(start=begin, end=finish)
            else:
                row.update(dated(begin[:10], finish[:10], begin[11:16]))
            if offer.get("url"):
                row["signupUrl"] = offer["url"]
            rows[url] = row
    if not rows:
        raise ValueError("公开活动索引未完整返回")
    return rows


def scopes(city):
    province = province_of(city)
    if not province:
        return [area(city)]
    groups = ["中国（含港澳台）", province]
    if province in ("香港", "澳门", "台湾"):
        groups.append("港澳台")
    return groups
