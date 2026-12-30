"""Keep raw run results separate from the last successful output of each page."""

import json
import os
import re
from datetime import date, timedelta

from .discover import SITES, pages
from .events import local
from .global_events import in_window
from .priority import priority, schedule_info
from .registrations import EXTRA, PARTNERS
from .search import classify
from .storage import encode, pack, read_items, read_snapshot, save_labels, save_snapshot

PAGES = {
    url: (site, city)
    for site, (template, _) in SITES.items()
    for url, city in pages(site, template)
}
if os.getenv("RADAR_PUBLIC_FEEDS_ONLY") == "1":
    PAGES = {url: info for url, info in PAGES.items() if info[0] not in PARTNERS}
PAGES.update(EXTRA)


def enrich(row, checked):
    item = classify(row)
    item.update(schedule_info(item["text"], checked))
    if row.get("start") and row.get("end"):
        start, end = local(row["start"]), local(row["end"])
        item.update(
            date=start.date().isoformat(),
            end=end.isoformat(),
            time=start.strftime("%H:%M–")
            + end.strftime("%H:%M" if start.date() == end.date() else "%m/%d %H:%M"),
        )
    elif row.get("start") and row.get("site") == "Kaggle":
        start = local(row["start"])
        item.update(date=start.date().isoformat(), time=start.strftime("%H:%M"))
    elif row.get("end"):
        item["end"] = local(row["end"]).isoformat()
    if row.get("publicSignup"):
        item["registrations"] = [
            dict(name=row["site"], url=row["publicSignup"], checked=checked, stale=False)
        ]
    if row.get("allDay"):
        item["time"] = "全天" if not row.get("openEnd") else "时间待定"
        item["tags"]["period"] = ["未标明"]
    elif row.get("openEnd"):
        item["time"] = start.strftime("%H:%M")
    item.update(
        {
            key: row[key]
            for key in (
                "registrationDeadline",
                "kaggleEntryDeadline",
                "competitionKind",
                "sourceEnded",
                "via",
                "sourceUrl",
                "linkChecked",
                "venue",
                "organizer",
                "title",
            )
            if key in row
        }
    )
    return item


def expired(item, current):
    if item.get("sourceEnded"):
        return True
    if item.get("end"):
        return local(item["end"]) <= current
    if "Kaggle" in item.get("tags", {}).get("site", []):
        return False  # An open-ended competition does not end on its launch day.
    if not item.get("date"):
        return False
    start = date.fromisoformat(item["date"])
    text = item["text"]
    span = re.match(
        r"^\d+/\d+ 周.\s+(?:\d+:\d+\s*)?[–—-]\s*(\d+)/(\d+)(?:\s+(\d\d?:\d\d))?", text
    )
    if span:
        month, day = map(int, span.group(1, 2))
        try:
            last_day = date(start.year + (month < start.month), month, day)
        except ValueError:
            return False
        end_time = span[3]
    else:
        last_day = start
        end_time = None
        hours = re.fullmatch(r"(\d\d?:\d\d)\s*[–—-]\s*(\d\d?:\d\d)", item.get("time") or "")
        if hours:
            begin, end = (s.zfill(5) for s in hours.groups())
            if begin != end:
                end_time = end
                if end < begin:
                    last_day += timedelta(days=1)
    if last_day != current.date():
        return last_day < current.date()
    return bool(end_time and end_time.zfill(5) <= current.strftime("%H:%M"))


def successful(record):
    return not record.get("error") and "matched" in record


def page_of(item, coverage):
    # Before page attribution existed, city pages preceded the general list.
    site = item["tags"]["site"][0]
    city = item["tags"]["city"][0]
    for p in coverage:
        if (
            p.get("site") == site
            and successful(p)
            and PAGES.get(p.get("page"), ("", ""))[1] in ("", city)
        ):
            return p["page"]
    return site


def record(db, result, reason, legacy=None):
    checked = result["checked"]
    coverage = result["coverage"]
    by_page = {p["page"]: [] for p in coverage if p.get("page") and successful(p)}
    unique = {}
    for row in result["candidates"]:
        item = enrich(row, checked) if "tags" not in row else dict(row)
        page = row.get("page") or page_of(item, coverage)
        if page in by_page or not coverage:
            by_page.setdefault(page, []).append(item)
        if page == "https://aieventnow.com/":
            unique[item["url"]] = item
        else:
            unique.setdefault(item["url"], item)
    # Old databases may have no page metadata. Read the most recent raw snapshot once.
    if not coverage and not db.execute("SELECT 1 FROM known_urls LIMIT 1").fetchone():
        previous = db.execute(
            "SELECT items FROM runs WHERE count>0 ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if previous:
            for old in read_snapshot(db, previous["items"]):
                if old["url"] in unique:
                    site = unique[old["url"]]["tags"]["site"][0]
                    db.execute(
                        "INSERT INTO known_urls VALUES(%s,%s,%s) ON CONFLICT DO NOTHING",
                        (site, old["url"], old["text"]),
                    )
    sites = {item["tags"]["site"][0] for item in unique.values()}
    old = {}
    for site in sites:
        old[site] = {
            row["url"]: row["label"]
            for row in db.execute(
                "SELECT url,label FROM known_urls WHERE site=%s", (site,)
            )
        }
    updates = []
    for link, item in unique.items():
        site = item["tags"]["site"][0]
        previous = old[site].get(link)
        item["change"] = ""
        if previous is None:
            if old[site]:
                item["change"] = "新增"
        elif previous != item["text"]:
            item["change"] = "变更"
        if previous != item["text"]:
            updates.append((site, link, item["text"]))
    if updates:
        save_labels(db, updates)
    items = list(unique.values())
    counts = [sum(e["change"] == label for e in items) for label in ("新增", "变更")]
    values = (
        checked,
        reason,
        encode(coverage),
        len(items),
        *counts,
        pack(items) if legacy is not None else save_snapshot(db, items),
    )
    if legacy is not None:
        db.execute(
            "INSERT INTO runs(id,checked,reason,coverage,count,added,changed,items) VALUES(%s,%s,%s,%s,%s,%s,%s,%s)",
            (legacy, *values),
        )
        run = legacy
    else:
        run = db.execute(
            "INSERT INTO runs(checked,reason,coverage,count,added,changed,items) VALUES(%s,%s,%s,%s,%s,%s,%s) RETURNING id",
            values,
        ).fetchone()["id"]
    for p in coverage:
        if not p.get("page"):
            continue
        db.execute(
            "INSERT INTO page_checks VALUES(%s,%s,%s,%s,%s)",
            (run, p["page"], p.get("checked", checked), int(successful(p)), encode(p)),
        )
    for page, rows in by_page.items():
        site = PAGES[page][0] if page in PAGES else page
        stamp = next(
            (
                p["checked"]
                for p in coverage
                if p.get("page") == page and p.get("checked")
            ),
            checked,
        )
        for item in rows:
            item["change"] = unique[item["url"]]["change"]
        db.execute(
            """INSERT INTO page_cache VALUES(%s,%s,%s,%s) ON CONFLICT(page)
            DO UPDATE SET checked=excluded.checked,items=excluded.items""",
            (page, site, stamp, pack(rows)),
        )
    return run


def catalog(db, current, include_recent=False, dead=()):
    cache = {r["page"]: r for r in db.execute("SELECT * FROM page_cache")}
    health = []
    unique = {}
    signups = {}
    for page in dict.fromkeys([*PAGES, *cache]):
        if (
            page not in PAGES
            and page.startswith("https://")
            and cache[page]["site"] in SITES
        ):
            continue
        site, city = PAGES.get(page, (page, ""))
        checks = db.execute(
            "SELECT * FROM page_checks WHERE page=%s ORDER BY run_id DESC LIMIT 50",
            (page,),
        ).fetchall()
        recent = checks[0] if checks else None
        detail = json.loads(recent["detail"]) if recent else {}
        cached = cache.get(page)
        records = read_items(cached["items"]) if cached else []
        stale = bool(cached and recent and not recent["ok"])
        health.append(
            dict(
                site=site,
                city=city,
                page=page,
                lastSuccess=cached["checked"] if cached else None,
                checked=recent["checked"] if recent else None,
                successes=sum(r["ok"] for r in checks),
                total=len(checks),
                error=detail.get("error"),
                manual=detail.get("manual"),
                elapsed=detail.get("elapsed_ms"),
                attempts=detail.get("attempts"),
                count=len(records),
                stale=stale,
            )
        )
        for item in records:
            if item["url"] in dead or item.get("sourceUrl") in dead:
                continue
            item.update(lastSuccess=cached["checked"], stale=stale)
            if item.get("sourceUrl"):
                signups.setdefault(item["url"], []).append(item)
            if (
                (page == "https://aieventnow.com/" and not stale)
                or item["url"] not in unique
                or (unique[item["url"]]["stale"] and not stale)
            ):
                unique[item["url"]] = item
    aliases = dict(unique)
    for link, entries in signups.items():
        entries.sort(key=lambda entry: (entry["stale"], entry["via"] != "AIEventNow"))
        matched = [
            entry
            for entry in entries
            if entry["sourceUrl"] in aliases
            and expired(aliases[entry["sourceUrl"]], current) == expired(entry, current)
        ]
        if not matched:
            continue
        representatives = {}
        for entry in matched:
            source = entry["sourceUrl"]
            other = aliases[source]
            # Reused sign-up pages may cover multiple sessions on the same day.
            clock = re.match(r"^(\d{1,2}:\d{2})", other.get("time") or "")
            key = (tuple(other["tags"]["city"]), other.get("date"),
                   clock[1].zfill(5) if clock else None,
                   (other.get("title") or other["text"]) if not other.get("date") else None)
            original = representatives.setdefault(key, other)
            original.setdefault("registration", link)
            original.setdefault("linkChecked", entry["linkChecked"])
            original.setdefault("signupStale", entry["stale"])
            original["tags"]["site"] = list(
                dict.fromkeys(
                    original["tags"]["site"]
                    + entry["tags"]["site"]
                    + other["tags"]["site"]
                )
            )
            refs = original.setdefault("signupSources", [])
            links = original.setdefault("registrations", [])
            for ref in [
                dict(name=entry["via"], url=source),
                *other.get("signupSources", []),
            ]:
                if ref not in refs:
                    refs.append(ref)
                aliases[ref["url"]] = original
            for signup in [
                dict(
                    name=entry["tags"]["site"][0],
                    url=link,
                    checked=entry["linkChecked"],
                    stale=entry["stale"],
                ),
                *other.get("registrations", []),
            ]:
                if not any(x["url"] == signup["url"] for x in links):
                    links.append(signup)
            for field in ("venue", "organizer"):
                if entry.get(field) and not original.get(field):
                    original[field] = entry[field]
            if other is not original:
                unique.pop(other["url"], None)
        unique.pop(link, None)
    active = [e for e in unique.values() if not expired(e, current)]
    finished = len(unique) - len(active)
    if include_recent:
        active.extend(
            e for e in unique.values() if expired(e, current) and in_window(e, current)
        )
    for item in active:
        item["ended"] = expired(item, current)
        item["priority"], item["reasons"] = priority(item, current.date())
    active.sort(
        key=lambda row: (
            row["ended"],
            "中国（含港澳台）" not in row["tags"].get("area", []),
            -date.fromisoformat(row["date"]).toordinal()
            if row["ended"] and row.get("date")
            else -row["priority"],
            row.get("date") or "9999",
            row.get("time", ""),
        )
    )
    return active, health, finished
