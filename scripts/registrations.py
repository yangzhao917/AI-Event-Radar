"""Official public Luma calendars and explicit public registration links."""

import json
import re
import subprocess
import time

if __package__:
    from .global_events import in_window, region
    from .lianpu_signup import QR_PAGES, collect_qr
    from .priority import priority
else:
    from global_events import in_window, region
    from lianpu_signup import QR_PAGES, collect_qr
    from priority import priority
from datetime import datetime, timezone
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Asia/Shanghai")
FEEDS = {
    "AAIF 上海": "cal-L9ZpLArpDjNW2xm",
    "AI 跨栏": "cal-ffC5l8eODPFHpl8",
    "AI Hacker House": "cal-NGFO3AKr7y0Zoqu",
    "Talkspace 杭州": "cal-IEPcGGoudB5h9PP",
}
CALENDARS = {
    "https://api2.luma.com/ics/get?entity=calendar&id=" + key: name
    for name, key in FEEDS.items()
}
PARTNERS = {"活动行": "huodongxing", "Luma": "luma"}
EXTRA = {url: ("Luma", name) for url, name in CALENDARS.items()}
INDEXES = {
    "AIEventNow": "https://aieventnow.com/",
    "AI Builder Lab": "https://ai.builderlab.cn/",
    "WaytoAGI": "https://events.waytoagi.com/",
}
for site, slug in PARTNERS.items():
    for name, base in INDEXES.items():
        EXTRA[base + "#" + slug] = (site, name)
EXTRA.update({url: ("活动行", city + "联谱报名") for url, city in QR_PAGES.items()})


def registration(url):
    if not isinstance(url, str) or not url.startswith("https://"):
        return None
    link = urlsplit(url)
    path = link.path.rstrip("/")
    if link.netloc in (
        "www.huodongxing.com",
        "huodongxing.com",
        "sh.huodongxing.com",
        "hz.huodongxing.com",
    ) and re.fullmatch(r"/event/\d+", path):
        return "活动行", "https://www.huodongxing.com" + path
    if (
        link.netloc in ("luma.com", "lu.ma")
        and re.fullmatch(r"/[a-zA-Z0-9_-]+", path)
        and path not in ("/discover", "/user", "/calendar", "/login", "/home", "/event")
    ):
        return "Luma", "https://luma.com" + path


def calendar_rows(body, page):
    text = re.sub(r"\r?\n[ \t]", "", body).replace("\r", "").strip()
    if (
        not text.startswith("BEGIN:VCALENDAR\n")
        or not text.endswith("END:VCALENDAR")
        or "PRODID:-//Luma//" not in text
        or text.count("BEGIN:VEVENT") != text.count("END:VEVENT")
    ):
        raise ValueError("Luma 日历不完整")
    rows = []
    for block in re.findall(r"BEGIN:VEVENT\n(.*?)\nEND:VEVENT", text, re.S):
        fields = {
            line.split(";", 1)[0].split(":", 1)[0]: line.partition(":")[2]
            for line in block.splitlines()
        }
        if fields.get("STATUS") == "CANCELLED":
            continue
        title = fields["SUMMARY"].replace(r"\,", ",")
        place = fields.get("LOCATION", "")
        city = ""
        if fields.get("GEO"):
            lat, lon = map(float, fields["GEO"].split(";"))
            if 30.73 <= lat <= 31.88 and 121.0 <= lon <= 121.99:
                city = "上海"
            elif 29.88 <= lat <= 30.49 and 119.7 <= lon <= 120.55:
                city = "杭州"
        else:
            for name, pattern in (("上海", "上海|Shanghai"), ("杭州", "杭州|Hangzhou")):
                if re.search(
                    pattern,
                    place if place and not place.startswith("http") else title,
                    re.I,
                ):
                    city = name
                    break
        if not city:
            city = region(place + " " + title) or "未标明"
        m = re.match(
            r"Get up-to-date information at: (https://(?:luma\.com|lu\.ma)/[\w-]+)(?=\\|\s|$)",
            fields.get("DESCRIPTION", ""),
        )
        if not m or not registration(m[1]):
            continue

        def stamp(key, fields=fields):
            value = fields[key]
            if re.fullmatch(r"\d{8}", value):
                return datetime.strptime(value, "%Y%m%d").replace(tzinfo=TZ)
            return (
                datetime.strptime(value, "%Y%m%dT%H%M%SZ")
                .replace(tzinfo=timezone.utc)
                .astimezone(TZ)
            )

        start, end = stamp("DTSTART"), stamp("DTEND")
        if end <= start:
            continue
        rows.append(
            dict(
                site="Luma",
                page=page,
                city_hint=city,
                url=registration(m[1])[1],
                text=f"{title} {city}"[:400],
                start=start.isoformat(),
                end=end.isoformat(),
                verified=False,
                via=CALENDARS[page],
            )
        )
    return rows


def detail_link(html, url):
    for raw in re.findall(
        r'<script[^>]*type="application/ld\+json"[^>]*>(.*?)</script>', html, re.S
    ):
        obj = json.loads(raw)
        if (
            not isinstance(obj, dict)
            or obj.get("@type") != "Event"
            or obj.get("url") != url
        ):
            continue
        source = re.search(r'信息来源</h2>\s*<p>原文：<a href="([^"]+)"', html)
        if source and (link := registration(source[1])):
            return link
        offers = obj.get("offers") or {}
        return registration(offers.get("url")) if isinstance(offers, dict) else None
    raise ValueError("缺少活动结构化信息")


def fetch_public(url):
    if url not in CALENDARS and not re.fullmatch(
        r"https://aieventnow\.com/e/[a-zA-Z0-9_-]+/", url
    ):
        raise ValueError("订阅地址无效")
    response = subprocess.run(
        [
            "curl",
            "-q",
            "-sS",
            "--max-time",
            "12",
            "--compressed",
            "--max-filesize",
            "5000000",
            "-w",
            "%{http_code}",
            url,
        ],
        check=False,
        capture_output=True,
        timeout=14,
    )
    status = response.stdout[-3:]
    if response.returncode:
        raise OSError("订阅下载失败")
    if status != b"200":
        raise PermissionError("订阅不可用 HTTP " + status.decode())
    return response.stdout[:-3].decode()


def supplements(sites, candidates, coverage, fetch, folder):
    folder.mkdir(parents=True, exist_ok=True)

    def check(page, load):
        site, city = EXTRA[page]
        result = dict(page=page, site=site, city=city, count=0, attempts=0)
        begin = time.monotonic()
        try:
            rows = [row for row in load(result) if in_window(row, datetime.now(TZ))]
            candidates.extend(rows)
            result.update(count=len(rows), matched=len(rows))
        except Exception as exc:
            result["error"] = str(exc)[:120]
        result.update(elapsed_ms=round((time.monotonic() - begin) * 1000))
        coverage.append(result)

    if "Luma" in sites:
        for page in CALENDARS:

            def feed(result, page=page):
                path = folder / (page.split("=")[-1] + ".json")
                if path.exists() and time.time() - path.stat().st_mtime < 43200:
                    result.update(
                        checked=datetime.fromtimestamp(
                            path.stat().st_mtime, TZ
                        ).isoformat(timespec="seconds"),
                        manual="官方订阅 · 按日历要求每 12 小时更新",
                    )
                    return json.loads(path.read_text())
                result.update(attempts=1, manual="官方订阅 · 按日历要求每 12 小时更新")
                rows = calendar_rows(fetch(page), page)
                write_cache(path, rows)
                return rows

            check(page, feed)
    if "活动行" in sites:
        collect_qr(candidates, coverage, folder, registration, write_cache)
    path = folder / "offers.json"
    cache = json.loads(path.read_text()) if path.exists() else {}
    now = time.time()
    cache = {url: entry for url, entry in cache.items() if now - entry[0] < 7 * 86400}
    stopped = False
    failures_path = folder / "retry.json"
    failures = json.loads(failures_path.read_text()) if failures_path.exists() else {}
    failures = {url: t for url, t in failures.items() if t > now}
    today = datetime.now(TZ).date()
    for upstream, base in INDEXES.items():
        if not any(p.get("site") == upstream for p in coverage):
            continue
        deadline = time.monotonic() + 24
        source_by_url = {}
        for row in candidates:
            if row["site"] != upstream:
                continue
            source_by_url[row["url"]] = row
        source = list(source_by_url.values())
        for row in source:
            target = registration(row.get("signupUrl"))
            if target:
                cache[row["url"]] = [now, target]
        if upstream != "AIEventNow":
            for row in source:
                if not row.get("signupUrl"):
                    cache.pop(row["url"], None)
        pending = [
            row
            for row in source
            if upstream == "AIEventNow"
            and re.fullmatch(r"https://aieventnow\.com/e/[a-zA-Z0-9_-]+/", row["url"])
            and now - cache.get(row["url"], [0])[0] >= 86400
        ]
        pending.sort(
            key=lambda row: (
                bool(row.get("end") and row["end"] < today.isoformat()),
                row["url"] in cache,
                -priority(dict(row, date=row.get("start", "")[:10]), today)[0],
            )
        )
        attempts = 0
        for row in pending:
            url = row["url"]
            if url in failures:
                continue
            if stopped or attempts >= 8 or time.monotonic() > deadline:
                break
            try:
                attempts += 1
                cache[url] = [now, detail_link(fetch(url), url)]
                time.sleep(0.25)
            except Exception as exc:
                failures[url] = now + 1800
                if isinstance(exc, PermissionError):
                    stopped = True
                    break
                continue
        write_cache(path, cache)
        write_cache(failures_path, failures)
        for name, slug in PARTNERS.items():
            if name not in sites:
                continue
            page = base + "#" + slug

            def links(
                result,
                source=source,
                upstream=upstream,
                stopped=stopped,
                pending=pending,
                name=name,
                page=page,
            ):
                if not source and not any(
                    p.get("site") == upstream and "matched" in p for p in coverage
                ):
                    raise ValueError(upstream + " 列表不可用")
                available = [row for row in source if row["url"] in cache]
                result.update(
                    attempts=1,
                    manual=f"{upstream} · 已检查 {len(source)} 条公开记录的报名信息"
                    + (
                        "，部分详情受限" if stopped and upstream == "AIEventNow" else ""
                    ),
                )
                if not available and pending:
                    raise ValueError("未取得报名信息")
                rows = []
                for row in available:
                    stamp, link = cache[row["url"]]
                    if link and link[0] == name:
                        rows.append(
                            dict(
                                row,
                                site=name,
                                url=link[1],
                                page=page,
                                via=upstream,
                                sourceUrl=row["url"],
                                linkChecked=datetime.fromtimestamp(stamp, TZ).isoformat(
                                    timespec="seconds"
                                ),
                            )
                        )
                return rows

            check(page, links)


def write_cache(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False))
    tmp.replace(path)
