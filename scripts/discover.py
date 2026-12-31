"""Collect public event links. Never follow external links or log in."""

import argparse
import json
import os
import re
import ssl
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from html.parser import HTMLParser
from http.client import IncompleteRead
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zoneinfo import ZoneInfo

if __package__:
    from . import global_events as wide
    from . import kaggle_events as kaggle
    from . import modelscope_events as modelscope
    from .registrations import EXTRA, PARTNERS, fetch_public, supplements
else:
    import global_events as wide
    import kaggle_events as kaggle
    import modelscope_events as modelscope
    from registrations import EXTRA, PARTNERS, fetch_public, supplements

SITES = {
    "AIEventNow": ("https://aieventnow.com/events.ics", "/e/"),
    "联谱": ("https://lianpu.com/", "/event/"),
    "去探索": ("https://qutansuo.cn/events?sort=published", "/e/"),
    "AI Builder Lab": ("https://ai.builderlab.cn/", "/a/"),
    "活动行": ("https://www.huodongxing.com/events", "/event/"),
    "Luma": ("https://luma.com/discover", None),
    "WaytoAGI": ("https://events.waytoagi.com/", "/events/"),
    modelscope.SITE: (modelscope.URL, "/events/"),
    kaggle.SITE: (kaggle.URL, "/competitions/"),
}


COMPETITION_LISTS = {
    modelscope.SITE: ("modelscope", modelscope.collect),
    kaggle.SITE: ("kaggle", kaggle.collect),
}

# These sources publish stable public event identifiers and can safely reuse
# a short-lived list snapshot during frequent scheduled runs.
INCREMENTAL_SITES = {"Luma", "魔搭社区", "Kaggle", "AI Builder Lab"}
INCREMENTAL_CACHE_SECONDS = 600


def pages(site, template):
    yield template, "全站订阅" if site == "AIEventNow" else ""
    if site == "AIEventNow":
        yield "https://aieventnow.com/", "全站索引"


city_hint = wide.region


class Links(HTMLParser):
    def __init__(self, base, prefix):
        super().__init__()
        self.base, self.prefix = base, prefix
        self.active, self.labels = None, {}
        self.schedule = {}
        self.times = None
        self.card = None
        self.card_link = None
        self.title, self.in_title = "", False

    def handle_starttag(self, tag, attrs):
        if tag == "title":
            self.in_title = True
        if tag == "article" and self.prefix == "/a/":
            self.card, self.card_link = [], None
        if tag == "article" and urlsplit(self.base).hostname == "lianpu.com":
            self.times, self.card_link = [], None
            self.card = []
        if tag == "time" and self.times is not None:
            try:
                stamp = datetime.fromisoformat(
                    dict(attrs)["datetime"].replace("Z", "+00:00")
                )
                if stamp.tzinfo:
                    self.times.append(stamp.astimezone(ZoneInfo("Asia/Shanghai")))
            except (ValueError, KeyError, AttributeError):
                pass
        if tag != "a" or not self.prefix:
            return
        self.active = None
        link = urlsplit(urljoin(self.base, dict(attrs).get("href") or ""))
        if (
            link.scheme == "https"
            and link.netloc == urlsplit(self.base).netloc
            and link.path.startswith(self.prefix)
            and link.path[len(self.prefix) :].strip("/")
        ):
            self.active = "https://" + link.netloc + link.path
            if self.card is not None or self.times is not None:
                self.card_link = self.active
            self.parts = []

    def handle_data(self, text):
        if self.card is not None:
            self.card.append(text)
        if self.active:
            self.parts.append(text)
        if self.in_title:
            self.title += text

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False
        if tag == "article" and self.times is not None:
            if (
                self.card_link
                and len(self.times) == 2
                and self.times[1] > self.times[0]
            ):
                self.schedule[self.card_link] = dict(
                    start=self.times[0].isoformat(), end=self.times[1].isoformat()
                )
            self.times = None
        if tag == "article" and self.card is not None:
            if self.card_link:
                self.labels[self.card_link] = " ".join(" ".join(self.card).split())[
                    :400
                ]
            self.card = self.card_link = None
        if tag == "a" and self.active:
            label = " ".join(" ".join(self.parts).split())
            if len(label) > len(self.labels.get(self.active, "")):
                self.labels[self.active] = label[:400]
            self.active = None


def luma_links(html):
    # Discover mixes calendar, profile and event URLs at the same path depth.
    data = re.search(r'<script[^>]* id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.S)
    if not data:
        return {}
    initial = json.loads(data[1])["props"]["pageProps"]["initialData"]
    labels = {}
    for place in [initial.get("featured_place"), *initial.get("places", [])]:
        for entry in (place or {}).get("events") or []:
            event = entry["event"]
            slug = event.get("url") or ""
            if not re.fullmatch(r"[A-Za-z0-9_-]+", slug):
                continue
            address = event.get("geo_address_info") or {}
            location = (
                address.get("city_state")
                or address.get("city")
                or address.get("full_address")
            )
            fields = [location, event.get("start_at"), event.get("name")]
            labels["https://luma.com/" + slug] = " ".join(filter(None, fields))[:400]
    return labels


def huodongxing_links(url, html):
    # The city search also returns online events. Location sits outside the link.
    labels = {}
    for card in html.split('class="search-tab-content-item-mesh"')[1:]:
        location = re.search(r'class="item-dress-pp">([^<]+)', card)
        if not location:
            continue
        parser = Links(url, "/event/")
        parser.feed(card.split(location[0], 1)[0])
        for link, title in parser.labels.items():
            if re.fullmatch(r"/event/\d+", urlsplit(link).path):
                labels[link] = location[1].strip() + " " + title
    return labels


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def read(url):
    request = url if isinstance(url, Request) else Request(url)
    with build_opener(NoRedirect()).open(request, timeout=30) as response:
        body = response.read(5000001)
        if len(body) > 5000000 or (
            response.getheader("Content-Length")
            and len(body) != int(response.getheader("Content-Length"))
        ):
            raise ValueError("列表未完整下载")
        return body.decode("utf-8", "replace")


def dynamic_links(schedule):
    from html import escape

    process = subprocess.run(
        [sys.executable, str(Path(__file__).with_name("dynamic.py"))],
        env={
            "RADAR_CHROMIUM": os.environ["RADAR_CHROMIUM"],
            "HOME": "/tmp",
            "LANG": "C.UTF-8",
            "PATH": "/usr/bin:/bin",
        },
        capture_output=True,
        timeout=55,
    )
    if process.returncode:
        raise ValueError("动态页面未能加载公开活动")
    parser = Links(SITES["去探索"][0], "/e/")
    for path, label, start, period, venue in json.loads(process.stdout):
        if not re.fullmatch(r"/e/[a-zA-Z0-9-]+", path):
            continue
        parser.feed(f'<a href="{escape(path)}">{escape(label)}</a>')
        info = dict(city_hint=city_hint(venue) or city_hint(label), venue=venue)
        if start:
            begin = datetime.fromisoformat(start.replace("Z", "+00:00")).astimezone(
                wide.TZ
            )
            end = re.search(r"[–—-]\s*(?:(\d+)/(\d+)\s+)?(\d+):(\d+)", period)
            if end:
                month = int(end[1] or begin.month)
                day = int(end[2] or begin.day)
                finish = begin.replace(
                    year=begin.year + int(month < begin.month),
                    month=month,
                    day=day,
                    hour=int(end[3]),
                    minute=int(end[4]),
                )
                if finish <= begin:
                    finish += wide.timedelta(days=1)
                info.update(start=begin.isoformat(), end=finish.isoformat())
        schedule["https://qutansuo.cn" + path] = info
    parser.close()
    return parser.labels


def parse_page(site, url, prefix, html, render, schedule):
    parser = Links(url, prefix)
    parser.feed(html)
    parser.close()
    if re.search(
        "登录|验证码|安全验证|captcha|access denied|just a moment", parser.title, re.I
    ):
        raise PermissionError("需要验证")
    if site == "Luma":
        return luma_links(html)
    if site == "活动行":
        return huodongxing_links(url, html)
    if site == "去探索" and not parser.labels and render:
        return render(schedule)
    schedule.update(parser.schedule)
    return parser.labels


def fetch_page(url, fetch, result):
    for attempt in range(1, 4):
        result["attempts"] = attempt
        try:
            return fetch(url)
        except (TimeoutError, ConnectionError, URLError, IncompleteRead) as exc:
            if isinstance(exc, HTTPError) and exc.code not in (502, 503, 504):
                raise
            if isinstance(exc, URLError) and isinstance(
                exc.reason, ssl.SSLCertVerificationError
            ):
                raise
            if attempt == 3:
                raise
            time.sleep(2 ** (attempt - 1))


def scan_site(site, fetch, render, incremental=False):
    template, prefix = SITES[site]
    coverage = []
    rows = []
    mode = "incremental" if incremental else "full"
    blocked = False
    for url, city in pages(site, template):
        if blocked:
            break
        start = time.monotonic()
        result = dict(site=site, page=url, city=city, count=0, attempts=0)
        coverage.append(result)
        try:
            folder = (
                Path(os.getenv("RADAR_DATA", Path.home() / ".cache" / "ai-event-radar"))
                / "wide"
            )
            folder.mkdir(parents=True, exist_ok=True)
            schedule = {}
            if site in COMPETITION_LISTS:
                cache_name, collect = COMPETITION_LISTS[site]

                def load_page(link):
                    return fetch_page(link, fetch, result)

                def load_competitions():
                    return json.dumps(collect(load_page), ensure_ascii=False)

                if fetch is read:
                    key = cache_name + "-competition-kind.json"
                    ttl = INCREMENTAL_CACHE_SECONDS if incremental else 0
                    payload = wide.cached_file(folder, key, ttl, load_competitions)
                    result["checked"] = datetime.fromtimestamp(
                        (folder / key).stat().st_mtime, wide.TZ
                    ).isoformat(timespec="seconds")
                else:
                    payload = load_competitions()
                snapshot = json.loads(payload)
                schedule = snapshot["rows"]
                result["manual"] = (
                    f"读取公开列表 {snapshot['pages']} 页、{snapshot['total']} 条，每小时同步"
                )
                html = ""
            elif url == wide.FEED and fetch is read:
                ttl = INCREMENTAL_CACHE_SECONDS if incremental else 0
                html = wide.cached_file(
                    folder, "events.ics", ttl, lambda: wide.fetch_feed(wide.FEED)
                )
                result.update(
                    checked=datetime.fromtimestamp(
                        (folder / "events.ics").stat().st_mtime, wide.TZ
                    ).isoformat(timespec="seconds"),
                    manual="公开全量日历，按源站要求每 6 小时同步",
                )
            else:
                load_page = lambda: fetch_page(url, fetch, result)
                if fetch is read and incremental and site in INCREMENTAL_SITES:
                    html = wide.cached_file(
                        folder, site.lower().replace(" ", "-") + "-list.html",
                        INCREMENTAL_CACHE_SECONDS, load_page
                    )
                    result["manual"] = "增量模式 · 复用渠道列表缓存"
                else:
                    html = load_page()
            result["mode"] = mode
            if site == "AIEventNow" and "BEGIN:VCALENDAR" in html:
                schedule = wide.feed_rows(html)
            elif url == "https://aieventnow.com/" and "ld+json" in html:
                schedule = wide.index_rows(html)
            elif site == "联谱":
                schedule = wide.lianpu_rows(html, url, Links)
                if schedule:
                    last = max([1, *map(int, re.findall(r'href="/page/(\d+)"', html))])
                    for num in range(2, last + 1):
                        page_url = url + "page/" + str(num)

                        def load_chunk(page_url=page_url):
                            chunk = wide.lianpu_rows(fetch(page_url), page_url, Links)
                            if not chunk:
                                raise ValueError("联谱分页未完整返回")
                            time.sleep(0.35)
                            return json.dumps(chunk, ensure_ascii=False)

                        chunk = (
                            wide.cached_file(
                                folder,
                                f"lianpu-{num}.json",
                                min(21600, 300 * num),
                                load_chunk,
                            )
                            if fetch is read
                            else load_chunk()
                        )
                        schedule.update(json.loads(chunk))
                    result["manual"] = f"全站 {last} 页，首页每轮更新，后续分页错峰同步"
            elif site in ("AI Builder Lab", "WaytoAGI"):
                schedule = wide.payload_rows(site, html, fetch, folder)
            if schedule or site in COMPETITION_LISTS:
                labels = {link: raw["text"] for link, raw in schedule.items()}
            else:
                labels = parse_page(site, url, prefix, html, render, schedule)
            if site == "去探索" and not labels and not render:
                result["manual"] = "动态列表，需用浏览器补查精选和最新发布"
                continue
            if not labels and site not in COMPETITION_LISTS:
                raise ValueError("未解析到列表，不能推断为零场")
            if site == "去探索" and not render:
                result["manual"] = "浏览器补查精选和最新发布"
            if site == "Luma":
                result["manual"] = "推荐受地区影响，无法代表全站"
            candidates = []
            now = datetime.now(wide.TZ)
            for link, label in labels.items():
                fields = dict(schedule.get(link, {}))
                fields.pop("text", None)
                if not wide.in_window(fields, now):
                    continue
                hint = (
                    wide.clean_city(fields.pop("city_hint", "") or city_hint(label))
                    or "未标明"
                )
                candidates.append(
                    dict(
                        site=site,
                        city_hint=hint,
                        url=link,
                        text=label,
                        **fields,
                        verified=False,
                        page=url,
                    )
                )
            result.update(count=len(labels), matched=len(candidates))
            rows.extend(candidates)
        except Exception as exc:
            result["error"] = str(exc)[:140]
            blocked = isinstance(exc, (PermissionError, HTTPError)) and getattr(
                exc, "code", 0
            ) not in (502, 503, 504)
        finally:
            result["elapsed_ms"] = round(1000 * (time.monotonic() - start))
            result.setdefault(
                "checked", datetime.now(wide.TZ).isoformat(timespec="seconds")
            )
    return coverage, rows


def scan(fetch=read, site=None, *, per_page=False, incremental=False):
    sites = [site] if site else list(SITES)
    render = dynamic_links if fetch is read and os.getenv("RADAR_CHROMIUM") else None
    coverage = []
    candidates = []
    extra = fetch is read and bool(set(sites) & PARTNERS.keys())
    direct = sites.copy()
    if extra:
        if os.getenv("RADAR_PUBLIC_FEEDS_ONLY") == "1":
            direct = [name for name in sites if name not in PARTNERS]
        if "AIEventNow" not in direct:
            direct.append("AIEventNow")
        if "活动行" in sites and "联谱" not in direct:
            direct.append("联谱")
        for upstream in ("AI Builder Lab", "WaytoAGI"):
            if upstream not in direct:
                direct.append(upstream)
    # Only independent sources run concurrently. Stop a site after an access barrier.
    with ThreadPoolExecutor(max_workers=4) as pool:
        for results, rows in pool.map(
            lambda name: scan_site(name, fetch, render, incremental), direct
        ):
            if per_page and results:
                name = results[0]["site"]
                for url, city in list(pages(name, SITES[name][0]))[len(results) :]:
                    results.append(
                        dict(
                            site=name,
                            page=url,
                            city=city,
                            attempts=0,
                            count=0,
                            error="渠道访问受限，本页未请求",
                        )
                    )
            coverage.extend(results)
            candidates.extend(rows)
    if extra:
        folder = (
            Path(os.getenv("RADAR_DATA", Path.home() / ".cache" / "ai-event-radar"))
            / "subscriptions"
        )
        try:
            supplements(sites, candidates, coverage, fetch_public, folder)
        except (OSError, ValueError, TypeError, KeyError):
            completed = {row["page"] for row in coverage}
            for page, (name, city) in EXTRA.items():
                if name in sites and page not in completed:
                    coverage.append(
                        dict(
                            site=name,
                            page=page,
                            city=city,
                            count=0,
                            error="订阅缓存不可用",
                        )
                    )
        coverage = [row for row in coverage if row["site"] in sites]
        candidates = [row for row in candidates if row["site"] in sites]
    for candidate in candidates:
        candidate.pop("signupUrl", None)
    if not per_page:
        unique = {}
        for row in candidates:
            unique.setdefault(row["url"], row)
        candidates = list(unique.values())
    return dict(
        checked=datetime.now(ZoneInfo("Asia/Shanghai")).isoformat(timespec="seconds"),
        coverage=coverage,
        candidates=candidates,
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--previous", type=Path, help="previous discovery JSON")
    args = cli.parse_args()
    result = scan()
    if args.previous:
        known = {
            e["url"]
            for e in json.loads(args.previous.read_text(encoding="utf8"))["candidates"]
        }
        for e in result["candidates"]:
            e["new_link"] = e["url"] not in known
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if not result["candidates"]:
        sys.exit(2)
