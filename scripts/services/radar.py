import gzip
import json
import os
import re
import threading
import time
import traceback
from datetime import datetime

from ..conversation import MODEL, TOPIC_GROUPS
from ..dedup import review_pending
from ..event_quality import check_links
from ..discover import SITES, scan
from ..event_filters import AREAS, FILTER_LABELS, FILTER_OPTIONS, prepare_filters
from ..event_query import query
from ..events import TZ
from ..radar_cache import RadarCache
from ..repositories.radar import RadarRepository
from ..search import RATINGS, UNKNOWN


def now():
    return datetime.now(TZ)


class Radar:
    def __init__(self, folder, collector=scan, dsn=None):
        self.repository = RadarRepository(folder, dsn)
        self.dsn = self.repository.dsn
        self.path = self.repository.path
        self.refresh_lock = threading.Lock()
        self.last_refresh = {}
        self.cache = RadarCache()
        self.collector = collector
        self.busy = threading.Lock()

    def db(self):
        return self.repository.db()

    history_page = staticmethod(RadarRepository.history_page)

    def save(self, result, reason):
        self.repository.save(result, reason)
        self.cache.invalidate()

    def history(self, offset):
        with self.db() as db:
            rows = self.repository.history_page(db, offset)
        return dict(history=rows[:50], more=len(rows) > 50)

    def state(self, run=None, offset=0, *, current=None):
        current = current or now()
        browsing = run is None
        history, live, health, stats, run, result, snapshot, timer = (
            self.repository.snapshot(current, run, offset)
        )
        items = live if browsing else snapshot
        # Older snapshots already contain tags. Apply new scopes without rewriting stored runs.
        for item in items:
            prepare_filters(item)
        return dict(
            history=history[:50],
            more=len(history) > 50,
            active=run,
            activeChecked=result["checked"] if result else None,
            health=health,
            expired=len(live) - stats["after"],
            dedup=stats,
            liveCount=sum(not item["ended"] for item in live),
            items=items,
            timer=timer,
            busy=self.busy.locked(),
            local=not os.getenv("RADAR_ORIGIN"),
            model=MODEL if os.getenv("ATOMENGINE_API_KEY") else None,
            labels=FILTER_LABELS,
            topicGroups=TOPIC_GROUPS,
            options=dict(FILTER_OPTIONS, area=AREAS),
            ratings=RATINGS,
            unknown=UNKNOWN,
            today=current.date().isoformat(),
        )

    def configure(self, enabled, at, current, interval_minutes=0):
        if type(interval_minutes) is not int or interval_minutes not in (
            0,
            5,
            10,
            15,
            30,
            60,
        ):
            raise ValueError("不支持的采集间隔")
        if type(enabled) is not bool or not re.fullmatch(
            r"(?:[01]\d|2[0-3]):[0-5]\d", at
        ):
            raise ValueError("请使用 24 小时时间")
        last = current.date().isoformat() if current.strftime("%H:%M") > at else ""

        self.repository.configure(enabled, at, last, interval_minutes, current)
        self.cache.invalidate()

    def collect(self, reason, site, incremental=False):
        try:
            result = (
                self.collector(site=site, per_page=True, incremental=incremental)
                if self.collector is scan
                else self.collector()
            )
            self.save(result, reason)
            if self.collector is scan:
                covered = {}
                for entry in result.get("coverage", []):
                    covered.setdefault(entry.get("site"), []).append(entry)
                successful = {
                    name for name, entries in covered.items()
                    if name and all(not entry.get("error") for entry in entries)
                }
                self.repository.mark_collection(now(), covered, not incremental, successful)
                try:
                    check_links(self, result)
                except Exception as exc:
                    print("活动链接复查延后", type(exc).__name__, flush=True)
            if self.collector is scan and os.getenv("ATOMENGINE_API_KEY"):
                try:
                    rows = self.repository.current_rows(now())
                    review_pending(self, rows)
                except Exception as exc:
                    print("活动复核延后", type(exc).__name__, flush=True)
        except Exception as exc:
            traceback.print_exc()
            self.save(
                dict(
                    checked=now().isoformat(timespec="seconds"),
                    candidates=[],
                    coverage=[dict(site="采集任务", error=str(exc)[:160])],
                ),
                reason,
            )
        finally:
            self.cache.invalidate()
            self.busy.release()
            if self.cache.client is not None:
                self.cache.get("discover", self.state, False)

    def start(self, scheduled=None, site=None):
        if not self.busy.acquire(blocking=False):
            return False
        try:
            if scheduled and not self.repository.claim(scheduled):
                self.busy.release()
                return False
            full = not scheduled or self.repository.full_scan_due(
                now(), [site] if site else list(SITES)
            )
            reason = (
                "定时"
                if scheduled and full
                else "增量采集"
                if scheduled
                else "单独刷新 · 完整校验"
                if full
                else "增量采集"
            )
            threading.Thread(
                target=self.collect,
                args=(
                    reason,
                    site,
                    not full,
                ),
                daemon=True,
            ).start()
            return True
        except Exception:
            self.busy.release()
            raise

    def warm_snapshot(self, current, previous=None):
        # The scheduler wakes every five seconds. Prepare the next minute before
        # the boundary, evaluating expiry and day changes at that exact instant.
        minute = int(current.timestamp() // 60)
        if current.second >= 52:
            minute += 1
            current = datetime.fromtimestamp(minute * 60, TZ)
        busy = self.busy.locked()
        key = self.cache.version, minute, busy
        if key != previous:
            self.cache.get(
                "discover", lambda: self.state(current=current), busy, minute=minute
            )
        return key

    def tick(self):
        delay = threading.Event()
        warmed = None
        while True:
            try:
                current = now()
                self.start(current)
                if self.cache.client is not None:
                    warmed = self.warm_snapshot(current, warmed)
            except Exception:
                traceback.print_exc()
            delay.wait(5)

    def view(self, name):
        return self.cache.get(name, self.state, self.busy.locked())

    def events(self, params):
        payload, hit = self.view("full")
        return query(json.loads(gzip.decompress(payload))["items"], params), hit

    def status(self):
        return dict(busy=self.busy.locked(), latest=self.repository.latest())

    def chat(self, question, context, planner):
        today = now().date()
        if not self.repository.reserve_chat(
            today, int(os.getenv("RADAR_CHAT_LIMIT", "400"))
        ):
            return None
        return planner(question.strip(), context, today, storage=self)

    def refresh(self, site, manager):
        if site is not None and (not isinstance(site, str) or site not in SITES):
            raise ValueError("未知渠道")
        targets = [site] if site else list(SITES)
        with self.refresh_lock:
            if self.busy.locked():
                return dict(error="正在采集，请稍后重试"), 409
            remaining = int(os.getenv("RADAR_REFRESH_SECONDS", "120")) - (
                time.monotonic()
                - max(self.last_refresh.get(name, -float("inf")) for name in targets)
            )
            if remaining > 0 and not manager():
                return dict(error=f"刚刚已刷新，请 {int(remaining) + 1} 秒后重试"), 429
            started = self.start(site=site)
            if started:
                self.last_refresh.update(dict.fromkeys(targets, time.monotonic()))
            return dict(started=started), 200
