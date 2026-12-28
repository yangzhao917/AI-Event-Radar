"""Collect only explicit public registration information for active city events."""

import json
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

if __package__:
    from .global_events import in_window
    from .priority import priority
else:
    from global_events import in_window
    from priority import priority

TZ = ZoneInfo("Asia/Shanghai")
DETAIL = re.compile(r"https://lianpu\.com/event/[a-zA-Z0-9_-]+")
IMAGE = re.compile(
    r"https://assets\.qundaosys\.com/uploads/rich-text/[\w-]+\.(?:webp|png|jpe?g)"
)
QR_PAGES = {"https://lianpu.com/#huodongxing": "全站"}


def download(url):
    if not (DETAIL.fullmatch(url) or IMAGE.fullmatch(url)):
        raise ValueError("非公开详情或报名图片地址")
    response = subprocess.run(
        [
            "curl",
            "-q",
            "-sS",
            "--max-time",
            "8",
            "--max-filesize",
            "2000000",
            "-w",
            "%{http_code}",
            url,
        ],
        capture_output=True,
        timeout=10,
        check=False,
    )
    if response.returncode:
        raise OSError("联谱下载失败")
    if response.stdout[-3:] in (b"403", b"401", b"429"):
        raise PermissionError("联谱访问受限")
    if response.stdout[-3:] != b"200":
        raise OSError("联谱未返回详情")
    return response.stdout[:-3]


def decode_image(url):
    decoded = subprocess.run(
        [sys.executable, str(Path(__file__).with_name("signup_qr.py"))],
        input=download(url),
        capture_output=True,
        timeout=6,
        check=True,
    )
    links = json.loads(decoded.stdout)
    if not links:
        raise ValueError("二维码未能识别")
    return links


def parse_detail(body, url, city, registration, decode):
    for raw in re.findall(
        r'<script[^>]*type="application/ld\+json"[^>]*>(.*?)</script>', body, re.S
    ):
        obj = json.loads(raw)
        if (
            not isinstance(obj, dict)
            or obj.get("@type") != "Event"
            or obj.get("url") != url
        ):
            continue
        location = obj.get("location") or {}
        if city and city not in (location.get("name") or ""):
            return None
        section = body.partition("报名方式</h2>")[2].partition("</section>")[0]
        if not section:
            raise ValueError("缺少报名信息")
        targets = re.findall(r'<a [^>]*href="(https://[^"]+)"', section)
        for image in re.findall(
            r'<img [^>]*src="([^"]+)"[^>]*alt="报名二维码"', section
        )[:2]:
            if IMAGE.fullmatch(image):
                targets.extend(decode(image))
        for target in targets:
            link = registration(target)
            if link and link[0] == "活动行":
                return dict(
                    url=link[1],
                    venue=(location.get("address") or {}).get("name", "")[:90],
                    organizer=(obj.get("organizer") or {}).get("name", "")[:90],
                )
        return None
    raise ValueError("详情与来源不匹配")


def collect_qr(candidates, coverage, folder, registration, write_cache):
    path = folder / "lianpu-signups.json"
    now = datetime.now(TZ)
    stamp = now.timestamp()
    cache = json.loads(path.read_text()) if path.exists() else {}
    cache = {
        url: value
        for url, value in cache.items()
        if stamp - value["checked"] < 7 * 86400
    }
    stopped = False
    for page, city in QR_PAGES.items():
        begin = time.monotonic()
        result = dict(
            page=page, site="活动行", city=city + "联谱报名", count=0, attempts=0
        )
        coverage.append(result)
        base = page.split("#")[0]
        if not any(p.get("page") == base and "matched" in p for p in coverage):
            result["error"] = "联谱全站列表不可用"
            continue
        source = {
            e["url"]: e
            for e in candidates
            if e["page"] == base
            and DETAIL.fullmatch(e["url"])
            and e.get("end")
            and in_window(e, now)
        }
        pending = [
            row
            for url, row in source.items()
            if cache.get(url, {}).get("retry", 0) <= stamp
        ]
        pending.sort(
            key=lambda row: (
                datetime.fromisoformat(row["end"]) <= now,
                row["url"] in cache,
                -priority(dict(row, date=row["start"][:10]), now.date())[0],
            )
        )
        successes = errors = 0
        for row in pending:
            if stopped or successes + errors >= 10 or time.monotonic() - begin > 24:
                break
            url = row["url"]
            try:
                info = parse_detail(
                    download(url).decode(), url, "", registration, decode_image
                )
                cache[url] = dict(checked=stamp, retry=stamp + 86400, info=info)
                successes += 1
            except (
                ValueError,
                TypeError,
                AttributeError,
                OSError,
                subprocess.SubprocessError,
            ) as exc:
                errors += 1
                cache.setdefault(url, dict(checked=0, info=None))["retry"] = (
                    stamp + 1800
                )
                if isinstance(exc, PermissionError):
                    stopped = True
            time.sleep(0.45)
        write_cache(path, cache)
        rows = []
        for url, row in source.items():
            entry = cache.get(url, {})
            info = entry.get("info")
            if info:
                rows.append(
                    dict(
                        row,
                        **info,
                        site="活动行",
                        page=page,
                        via="联谱",
                        sourceUrl=url,
                        linkChecked=datetime.fromtimestamp(
                            entry["checked"], TZ
                        ).isoformat(timespec="seconds"),
                    )
                )
        fresh = sum(
            stamp - cache.get(url, {}).get("checked", 0) < 86400 for url in source
        )
        result.update(
            attempts=int(bool(successes + errors)),
            elapsed_ms=round((time.monotonic() - begin) * 1000),
            manual=f"联谱公开报名信息 · 24 小时内已核对 {fresh}/{len(source)} 场近期和未来活动，本轮失败 {errors} 场",
        )
        if (pending and not successes) or (source and not fresh and not rows):
            result["error"] = "联谱详情未更新，稍后重试"
        else:
            result.update(matched=len(rows), count=len(rows))
            candidates.extend(rows)
