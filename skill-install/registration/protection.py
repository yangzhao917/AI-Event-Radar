import hashlib
import json
import re
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

from .records import SERVICE, origin

VISIT_GAP = 60


INSPECTION_TTL = 15 * 60


RISK_COOLDOWN = 24 * 3600


RISK_STATUSES = {403, 429, 503}


RISK_URL = re.compile(
    r"/(?:rush/|access_rewrite(?:\.|/|$)|cdn-cgi/challenge-platform/|(?:403|429|503|50x)\.html)",
    re.IGNORECASE,
)


RISK_TEXT = re.compile(
    r"频繁访问|403 forbidden|访问过于频繁|访问太频繁|请求过于频繁|请求频率过高|访问受限|限制访问|异常访问|"
    r"系统正在升级|访问被拒绝|您的访问已被拦截|网络环境异常|IP.{0,10}(?:封禁|被封|限制访问)|"
    r"too many requests|access denied|you have been blocked|service unavailable|"
    r"(?:error|http)\s*(?:403|429|503)\b|just a moment\.\.\.|verify you are human",
    re.IGNORECASE,
)


GROUPS = {
    "huodongxing.com": "huodongxing.com",
    "luma.com": "luma.com",
    "lu.ma": "luma.com",
    "modelscope.cn": "modelscope.cn",
    "wj.qq.com": "wj.qq.com",
    "wjx.cn": "wjx.cn",
    "wjx.top": "wjx.cn",
    "feishu.cn": "feishu.cn",
}


def access_dir():
    return Path.home() / ".local" / "state" / SERVICE / "access"


def site_key(url):
    host = (urlsplit(url).hostname or "").rstrip(".").lower()
    for domain, key in GROUPS.items():
        if host == domain or host.endswith("." + domain):
            return key
    return host


def retry_deadline(value):
    from email.utils import parsedate_to_datetime

    now = time.time()
    try:
        wait = (
            int(value)
            if value.isdigit()
            else parsedate_to_datetime(value).timestamp() - now
        )
        return now + max(RISK_COOLDOWN, wait)
    except (ValueError, TypeError, OverflowError, OSError):
        return now + RISK_COOLDOWN


class AccessStopped(Exception):
    """Only fixed messages, never include URLs or browser exception text."""


def pause_file(key):
    return access_dir() / (key + ".paused")


def set_pause(url, paused):
    origin(url)
    folder = access_dir()
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    marker = pause_file(site_key(url))
    if paused:
        marker.touch(mode=0o600, exist_ok=True)
        return "已在本机暂停该平台，未联网。"
    marker.unlink(missing_ok=True)
    return "已解除本机手动暂停，风控冷却仍有效，未联网。"


def read_limits(key):
    path = access_dir() / (key + ".json")
    try:
        return json.loads(path.read_text(encoding="utf8"))
    except FileNotFoundError:
        return {}


def write_limits(key, data):
    from tempfile import NamedTemporaryFile

    with NamedTemporaryFile(
        mode="w", encoding="utf8", dir=access_dir(), delete=False
    ) as f:
        json.dump(data, f, ensure_ascii=False)
    Path(f.name).replace(access_dir() / (key + ".json"))


@contextmanager
def site_lock(key):
    # Never queue a retry. The OS releases this lock even on abnormal exit.
    with (access_dir() / (key + ".lock")).open("a+b") as lock:
        try:
            if sys.platform == "win32":
                import msvcrt

                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise AccessStopped("同平台已有任务，停止并发访问。") from exc
        yield


PAUSE_NOTICE = "本机已暂停该平台，未继续访问。"


RISK_NOTICE = "检测到访问限制，已停止请求并进入至少 24 小时冷却。请勿自动重试。"


class Visit:
    def __init__(self, url, mode):
        origin(url)
        self.key = site_key(url)
        self.mode = mode
        self.digest = hashlib.sha256(url.split("#")[0].encode()).hexdigest()
        self.stop = ""
        self.finished = False
        self.data = {}

    def preflight(self):
        if pause_file(self.key).exists():
            raise AccessStopped(PAUSE_NOTICE)
        self.data = read_limits(self.key)
        now = time.time()
        if self.data.get("blocked_until", 0) > now:
            raise AccessStopped(RISK_NOTICE)
        if self.mode == "inspect":
            item = self.data.get("inspections", {}).get(self.digest)
            if item and item["until"] > now:
                raise AccessStopped("缓存检查结果（非实时） · " + item["summary"])
        if self.data.get("next", 0) > now:
            raise AccessStopped("同平台访问冷却中，请稍后再操作。")

    def persist(self):
        self.data["next"] = time.time() + VISIT_GAP
        write_limits(self.key, self.data)

    @contextmanager
    def reserve(self):
        access_dir().mkdir(mode=0o700, parents=True, exist_ok=True)
        with site_lock(self.key):
            self.preflight()
            self.persist()
            try:
                yield self
            finally:
                self.finished = True
                self.persist()

    def cache(self, summary):
        # Only a field-name/availability summary of a fresh anonymous inspection.
        now = time.time()
        history = self.data.get("inspections", {})
        history = {k: v for k, v in history.items() if v["until"] > now}
        history[self.digest] = {"summary": summary, "until": now + INSPECTION_TTL}
        self.data["inspections"] = history

    def restrict(self, retry_after=""):
        if self.finished:
            return
        if not self.stop:
            print(RISK_NOTICE, flush=True)
        self.stop = RISK_NOTICE
        self.data.pop("inspections", None)
        self.data["blocked_until"] = max(
            self.data.get("blocked_until", 0), retry_deadline(retry_after)
        )
        self.persist()

    def check(self):
        if self.stop:
            raise AccessStopped(self.stop)
        if pause_file(self.key).exists():
            raise AccessStopped(PAUSE_NOTICE)

    def route(self, route):
        url = route.request.url
        key = site_key(url)
        if self.mode in {"verify", "inspect"} and route.request.method not in {
            "GET",
            "HEAD",
            "OPTIONS",
        }:
            return route.abort()
        if self.finished or self.stop or pause_file(self.key).exists():
            return route.abort()
        if not re.fullmatch(r"[a-z0-9.-]+", key) or pause_file(key).exists():
            return route.abort()
        if key != self.key and read_limits(key).get("blocked_until", 0) > time.time():
            return route.abort()
        if RISK_URL.search(urlsplit(url).path):
            self.restrict()
            return route.abort()
        if route.request.is_navigation_request() and key != self.key:
            return route.abort()
        return route.fallback()

    def response(self, response):
        if self.finished:
            return
        location = response.headers.get("location", "")
        if (
            response.status in RISK_STATUSES
            or RISK_URL.search(urlsplit(response.url).path)
            or RISK_URL.search(urlsplit(location).path)
        ):
            self.restrict(response.headers.get("retry-after", ""))
        elif (
            response.status >= 400
            and response.request.is_navigation_request()
            and not self.stop
        ):
            self.stop = "报名页加载失败，未继续操作。"

    def attach(self, page):
        page._radar_visit = self
        context = page.context
        context.route("**/*", self.route)
        context.on("response", self.response)
        context.route_web_socket("**/*", lambda socket: socket.close())
        # Browser redirects may not invoke Playwright routing a second time.
        domains = blocked_domains()
        if domains:
            session = context.new_cdp_session(page)
            session.send("Network.enable")
            session.send(
                "Network.setBlockedURLs",
                {
                    "urls": [
                        p
                        for d in domains
                        for p in (
                            "*://" + d + "/*",
                            "*://*." + d + "/*",
                            "*://" + d + ":*/*",
                            "*://*." + d + ":*/*",
                        )
                    ]
                },
            )


def blocked_domains():
    folder = access_dir()
    names = {p.stem for p in folder.glob("*.paused")}
    for p in folder.glob("*.json"):
        if read_limits(p.stem).get("blocked_until", 0) > time.time():
            names.add(p.stem)
    names.update(domain for domain, key in GROUPS.items() if key in names)
    return sorted(n for n in names if re.fullmatch(r"[a-z0-9.-]+", n))


def check_page(page):
    visit = getattr(page, "_radar_visit", None)
    if visit is None or visit.finished:
        return
    visit.check()
    if RISK_URL.search(urlsplit(page.url).path) or RISK_TEXT.search(
        page.evaluate(
            "()=>document.title+' '+(document.body?.innerText?.slice(0,1500)||'')"
        )
    ):
        visit.restrict()
    visit.check()
