"""User-supervised registration for one free event. Never log form values."""

import argparse
import hashlib
import ipaddress
import json
import re
import sys
import time
from contextlib import contextmanager, nullcontext
from pathlib import Path
from urllib.parse import parse_qsl, unquote, urlsplit

FIELDS = {
    "姓名": "姓名|真实姓名|名字|name|fullname|yourname|realname",
    "手机号": "手机|手机号|手机号码|联系电话|电话|phone|mobile|tel|phonenumber|mobilephone",
    "邮箱": "电子邮件|电子邮箱|邮箱|邮箱地址|常用邮箱|email|emailaddress|youremail",
    "公司": "公司|单位|公司名称|工作单位|所在公司|组织|机构|company|organization|employer",
    "微信": "微信|微信号|微信id|wechat|wechatid",
    "主营类目": "主营类目|主营品类|主营产品类目|主营产品类别",
    "主营跨境平台": "主营跨境平台|主要跨境平台|主营跨境电商平台",
    "职位": "职位|职务|岗位|jobtitle|position|role",
    "城市": "城市|所在城市|常驻城市|city",
    "个人主页": "个人主页|个人网站|website|homepage|personalwebsite",
    "个人介绍": "个人介绍|个人简介|自我介绍|bio|aboutyou",
    "兴趣方向": "兴趣方向|感兴趣的方向|interests",
}
BUSINESS = {"主营类目", "主营跨境平台"}
ONE_TIME = {
    "现场提问": "现场提问|想问的问题|想向嘉宾提问的问题|给嘉宾的问题",
    "报名理由": "报名理由|报名原因|申请理由",
    "参会目的": "参会目的|参与目的|参会目标",
}
SUBMITTED = "表单已提交，报名结果待核实"
STATUS = {
    "已报名": r"(?:您|你)?已(?:经)?报名|already registered|you['’]re registered",
    "待审核": (
        r"(?:报名|申请|报名申请)?(?:待|等待|请等待|请耐心等待|正在等待)(?:主办方|主办单位|组织方)?(?:审核|审批)"
        r"|(?:报名|申请|报名申请|主办方)?审核中|申请已提交|pending approval|request submitted|pending review"
    ),
    SUBMITTED: (
        r"(?:报名申请|报名信息|报名|表单|问卷|您的答卷|答卷)?(?:已(?:经)?提交|提交成功|提交完成)"
        r"|response submitted"
    ),
    "候补": r"已加入候补名单|已加入候补|候补中|on the waitlist|waitlisted",
    "报名成功": r"报名成功|提交报名成功|注册参会成功|registration (successful|confirmed)|you['’]re going",
    "报名失败": r"报名失败|提交失败|审核未通过|未通过审核|registration failed",
    "报名关闭": r"报名已截止|报名截止了|已售罄|名额已满|报名已结束|registration closed|sold out",
}
BLOCKED = re.compile(
    r"非免费|不免费|not free|已截止|报名结束|售罄|名额已满|已取消|已结束|(?<!视为)已报名|候补|已提交|未开放|"
    r"押金|已满员|名额不足|已过期|登录后|实名验证|身份证|护照|支付|付款|付费|收费|购票|票价|订单|保证金|验证码|人机验证|"
    r"[¥￥$€£]|\d\s*元|(?:价格|总价|合计|费用|报名费|服务费|手续费|price|total)\s*[:：]?\s*\d|"
    r"(?:\b(?:cny|rmb|usd)\s*\d|\d\s*(?:cny|rmb|usd)\b)|captcha|payment|checkout|sold out|"
    r"\bpaid\b|deposit|cancelled|canceled|waitlist|registration closed|already registered|verification code",
    re.IGNORECASE,
)
FREE = re.compile(
    r"免费(?:报名|参会|参加|注册|入场|票)|免票|免报名费|无需费用|(?:报名|参会|费用|活动费)[:： ]*免费|"
    r"free (?:registration|event|admission|ticket|entry|to attend)|(?:^|\n)\s*(?:免费|free)\s*(?:$|\n)",
    re.IGNORECASE,
)
SUBMIT = re.compile(
    r"^(提交报名|确认报名|立即报名|报名|提交申请|申请报名|提交问卷|提交|register|submit|request to join|sign up)$",
    re.IGNORECASE,
)
SERVICE = "ai-event-radar"
PROFILE = "registration-profile"


def secure_store():
    try:
        import keyring

        backend = keyring.get_keyring()
        if backend.__class__.__module__ in {
            "keyring.backends.macOS",
            "keyring.backends.Windows",
            "keyring.backends.SecretService",
            "keyring.backends.kwallet",
        }:
            return backend
    except (ImportError, RuntimeError, OSError):
        return None
    return None


def field_name(text):
    label = re.sub(r"[\s*＊:：_\-]", "", text).lower()
    label = re.sub(r"^(?:\d+[.、]?)?(?:请输入|请填写)?(?:您的|你的)?", "", label)
    label = re.sub(r"[（(](必填|required)[）)]$", "", label)
    parts = label.strip("\u200b").split("/")
    return next(
        (
            key
            for key, pattern in (FIELDS | ONE_TIME).items()
            if all(re.fullmatch(pattern, part) for part in parts)
        ),
        None,
    )


def origin(url):
    parsed = urlsplit(url)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username is not None
        or "\\" in url
        or any(c.isspace() for c in url)
    ):
        raise ValueError("仅接受公开 HTTPS 页面")
    try:
        ipaddress.ip_address(parsed.hostname)
    except ValueError:
        if re.fullmatch(
            r"[a-z0-9.-]+\.[a-z]{2,}", parsed.hostname
        ) and not parsed.hostname.endswith((".local", ".localhost", ".internal")):
            return "https://" + parsed.netloc.lower()
    raise ValueError("请选择公开报名网址")


# All installed copies and the repository helper share this per-user state.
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


def receipt(page):
    check_page(page)
    # Some sites render the receipt as plain lines, with no heading or ARIA role.
    # Match the whole visible line, never a nested keyword in instructions or a label.
    lines = page.evaluate(
        """() => {
            const ignored = 'nav,aside,footer,article,label,textarea,select,[contenteditable],'
                + '[aria-hidden=true],.agreement,.terms,.instructions,.description,.event-description';
            const lines = new Set();
            for (const node of document.querySelectorAll(
                'h1,h2,h3,button,[role=status],[role=alert],.submit-success,.success-title,'
                + '.base-form-container_success_title,body,div,p,span,section,main,li,td,dd'
            )) {
                if (!node.getClientRects().length || node.closest(ignored)) continue;
                if (!node.matches('button,h1,h2,h3,[role=status],[role=alert]')) {
                    if (node.closest('form') || node.querySelector(ignored)) continue;
                    if (getComputedStyle(node).display === 'inline' &&
                        !node.parentElement.innerText.split(String.fromCharCode(10))
                            .some(line => line.trim() === node.innerText.trim())) continue;
                    if (node.childElementCount && !node.querySelector(':scope > br') &&
                        ![...node.childNodes].some(n => n.nodeType === 3 && n.textContent.trim())) continue;
                }
                if (getComputedStyle(node).visibility !== 'visible') continue;
                for (const line of node.innerText.split(String.fromCharCode(10))) {
                    if (line.length <= 80 &&
                        /报名|审核|审批|提交|候补|答卷|参与|售罄|名额|参会|regist|waitlist|going|submit|pending|sold out/i.test(line))
                        lines.add(line.trim());
                }
            }
            return [...lines];
        }"""
    )
    return receipt_status(lines)


def receipt_status(lines):
    matches = set()
    for line in lines:
        line = re.sub(r"^(?:报名状态|申请状态|状态)\s*[:：]\s*", "", line)
        line = line.strip("\u200b \t\xa0\u3000!！。.")
        if re.fullmatch(
            r"(?:报名申请|报名信息|申请|表单)?(?:已提交|提交成功)[，,。！! ]+"
            + "(?:"
            + STATUS["待审核"]
            + ")",
            line,
        ):
            matches.add("待审核")
        for state, pattern in STATUS.items():
            if re.fullmatch(pattern, line, re.IGNORECASE):
                matches.add(state)
    if len(matches) > 1:
        matches.discard(SUBMITTED)
    if "待审核" in matches or "候补" in matches:
        matches.difference_update({"已报名", "报名成功"})
    if not matches:
        return None
    return matches.pop() if len(matches) == 1 else "结果待核实"


def platform(url):
    host = urlsplit(url).hostname or ""
    if host.endswith(".feishu.cn") or host == "feishu.cn":
        return "飞书表单"
    if host in {"wjx.cn", "wjx.top"} or host.endswith((".wjx.cn", ".wjx.top")):
        return "问卷星"
    return {
        "huodongxing.com": "活动行",
        "www.huodongxing.com": "活动行",
        "luma.com": "Luma",
        "lu.ma": "Luma",
        "modelscope.cn": "魔搭社区",
        "www.modelscope.cn": "魔搭社区",
        "wj.qq.com": "腾讯问卷",
    }.get(host, "通用")


def luma_free(page):
    if platform(page.url) != "Luma":
        return False
    # Accept only the current event's single, available, zero-price offer.
    event_url = page.url.split("?")[0].split("#")[0].rstrip("/")
    events = []
    for raw in page.locator('script[type="application/ld+json"]').all_text_contents():
        try:
            data = json.loads(raw)
        except ValueError:
            continue
        if isinstance(data, dict) and data.get("@type") == "Event":
            events.append(data)
    if len(events) != 1 or events[0].get("url") != event_url:
        return False
    offers = events[0].get("offers")
    if (
        not isinstance(offers, list)
        or len(offers) != 1
        or not isinstance(offers[0], dict)
    ):
        return False
    offer = offers[0]
    return bool(
        offer.get("@type") == "Offer"
        and offer.get("url") == event_url
        and offer.get("availability") == "https://schema.org/InStock"
        and re.fullmatch(r"0(?:\.0+)?", str(offer.get("price")))
    )


ZERO = r"0(?:\.0+)?"
FREE_TOTAL = rf"(?:免费|[¥￥]?\s*{ZERO}\s*元?)"


def price_text(text):
    # Only normalize complete amounts. Never consume the first zero of 0.01,
    # a price range or the last zero of 10元.
    from unicodedata import normalize

    text = normalize("NFKC", text)
    return re.sub(
        rf"(?<![\d.,+\-])(?:(?:票价|价格|总价|合计|报名费|费用)\s*:?\s*{FREE_TOTAL}|"
        rf"[¥￥]\s*{ZERO}\s*元?|{ZERO}\s*元)(?=\s*(?:$|\n))",
        "免费",
        text,
    )


def available_free_ticket(ticket):
    text = price_text(ticket.inner_text())
    return FREE.search(text) and not BLOCKED.search(text)


def free_ticket(page):
    check_page(page)
    tickets = page.locator("#hdx-tickets-pc:visible")
    choices = tickets.locator(".ticket-item:visible")
    eligible = [c for c in choices.all() if available_free_ticket(c)]
    if len(eligible) != 1:
        return "请核对票种，未找到唯一可用免费票。"
    ticket = eligible[0]
    selected = tickets.locator(".ticket-item.selected:visible")
    if not selected.count():
        ticket.click(timeout=2500)
        page.wait_for_timeout(400)
    footer = tickets.locator(".hdx-forms-footer:visible")
    if (
        selected.count() != 1
        or not ticket.evaluate("e=>e.classList.contains('selected')")
        or footer.count() != 1
    ):
        return "请手动核对已选票种。"
    total = re.sub(r"\s+", "", footer.inner_text())
    step = footer.get_by_role("button", name="下一步", exact=True)
    if (
        not re.fullmatch(rf"共1张[,，]合计[:：]{FREE_TOTAL}(?:返回)?下一步", total)
        or not available_free_ticket(ticket)
        or step.count() != 1
        or not step.is_enabled()
        or not step.evaluate("b=>b.type==='button' && !b.form")
    ):
        return "未确认单张免费票合计为零，请手动核对。"
    check_page(page)
    step.click(timeout=2500)
    return "已选择一张免费票，请核对票种并自行完成登录。"


def open_entry(page):
    # Only fresh, anonymous registration sessions. Never invoked for inspection.
    site = platform(page.url)
    path = urlsplit(page.url).path
    state = receipt(page)
    if state:
        return state
    if re.search("报名已截止|已停止收集|报名已结束", page.locator("body").inner_text()):
        return "报名关闭"
    if page.locator("dialog:visible,[role=dialog]:visible").count():
        return "请核对当前弹窗。"
    if site == "活动行" and re.fullmatch(r"/event/\d+/?", path):
        entry = page.locator(
            "#hdx-submit-register-btn button[type=button]:visible"
        ).filter(has_text=re.compile(r"^\s*立即报名\s*$"))
        if entry.count() == 1 and entry.is_enabled() and entry.evaluate("b=>!b.form"):
            entry.click(timeout=2500)
            page.wait_for_timeout(900)
            if (
                platform(page.url) == site
                and urlsplit(page.url).path == path
                and page.locator("#hdx-tickets-pc:visible").count() == 1
            ):
                return free_ticket(page)
        return "请核对活动行票种及登录要求。"
    if site == "Luma":
        entry = page.locator(".cta button[type=button]:visible").filter(
            has_text=re.compile(
                r"^\s*(报名|注册|Register|Register Now|Request to Join)\s*$",
                re.IGNORECASE,
            )
        )
        if (
            luma_free(page)
            and entry.count() == 1
            and entry.is_enabled()
            and entry.evaluate("b=>!b.form")
        ):
            entry.click(timeout=2500)
            page.wait_for_timeout(850)
            return "请核对 Luma 报名弹窗及参会要求。"
        return "请核对 Luma 票种及报名入口。"
    event_path = unquote(path).rstrip("/").removesuffix("/活动介绍")
    if site == "魔搭社区" and re.fullmatch(r"/events/\d+", event_path):
        text = page.locator("body").inner_text()
        if re.search("扫码报名|小程序报名|扫描二维码报名", text):
            return "魔搭提示扫码或小程序报名，请自行完成。"
        label = re.compile(r"^(立即报名|去报名|我要报名)$")
        link = page.get_by_role("link", name=label)
        if link.count() == 1:
            dest = link.evaluate("a=>a.href")
            if not dest or not dest.startswith(origin(page.url) + "/"):
                return "魔搭使用站外报名入口，请先核对目标网站。"
            if re.fullmatch(
                r"/events/\d+/(?:form|registration-form)/?", urlsplit(dest).path
            ) and dest.startswith(origin(page.url) + event_path + "/"):
                page.goto(dest, wait_until="domcontentloaded")
                return "请核对魔搭报名表。"
        entry = page.locator(
            "button[type=button][aria-haspopup=dialog]:visible"
        ).filter(has_text=label)
        if entry.count() == 1 and entry.is_enabled() and entry.evaluate("b=>!b.form"):
            entry.click(timeout=2500)
            page.wait_for_timeout(850)
            return "请核对魔搭报名弹窗。"
        if re.search(r"登录\s*/\s*注册|请先登录", text):
            return "请自行登录魔搭并打开报名表。"
        return "请核对魔搭报名入口，避免一键提交。"
    return ""


# Limit custom controls to the corresponding platform's registration surface.
ROOTS = {
    "活动行": "#hdx-forms-pc, #hdx-form-pc, .hdx-register-form",
    "Luma": "form.registration-form-container",
    "魔搭社区": ".ant-modal-content, .ant-drawer-content",
    "问卷星": "#form1, #divQuestion",
    "腾讯问卷": ".survey-container, .questionnaire, .survey-wrap, .survey-form",
    "飞书表单": ".base-form-container",
}
QUESTIONS = r"""
e=>{
 const labelled=e.getAttribute('aria-labelledby')?.split(/\s+/).map(id=>document.getElementById(id)?.innerText).join(' ');
 const question=e.closest('.base-form-container_field_wrapper,.field,.survey_question,.question,.question-item,.form-item,.el-form-item,.ant-form-item,.form-group');
 const title=question?.querySelector('.base-form-container_title_wrapper,.field-label,.topichtml,.question-title,.question_title,.title-text,.el-form-item__label,.ant-form-item-label,label');
 return labelled || e.labels?.[0]?.innerText || title?.innerText || e.getAttribute('aria-label') || e.placeholder || e.name || '';
}
"""


def field_value(field):
    return field.evaluate(
        r"""e=>e.isContentEditable ? e.innerText.replace(/[\u200b\ufeff]/g,'').trim() : e.value"""
    )


def mapped_fields(form, provider):
    mapping = {}
    controls = "input:visible,textarea:visible"
    if provider == "飞书表单":
        controls += ",.base-form-container_field_wrapper [contenteditable=true]:visible"
    for field in form.locator(controls).all():
        if not field.evaluate(
            """e=>(e.isContentEditable || (['text','tel','email','url','textarea'].includes(e.type) && e.form===e.closest('form'))) && !e.matches('[role=combobox],[aria-haspopup=listbox],[readonly],[disabled]')"""
        ):
            continue
        key = field_name(field.evaluate(QUESTIONS))
        if key:
            if key in mapping:
                return None
            mapping[key] = field.element_handle()
    return {k: v for k, v in mapping.items() if not field_value(v)}


def hdx_step(page, region, form, action, method):
    """Bind the external action to the selected ticket and current event."""
    from urllib.parse import parse_qs

    event = re.fullmatch(r"/event/(\d+)/?", urlsplit(page.url).path)
    if not event or not action or method != "post":
        return None
    destination = urlsplit(action)
    if (
        destination.path != "/event/reg_submit"
        or parse_qs(destination.query, keep_blank_values=True).get("id") != [event[1]]
        or form.get_attribute("id") != "event_home_register_form"
        or region.locator("form").count() != 1
        or region.locator(".hdx-forms-footer:visible").count() != 1
        or form.evaluate("""f=>[...f.elements].some(e=>
             !f.contains(e) || (['submit','image'].includes(e.type) && e.getClientRects().length))""")
    ):
        return None
    summary = re.sub(r"\s+", "", region.inner_text()).split("请填写报名表单")[0]
    if (
        re.findall(r"\d+张", summary) != ["1张"]
        or summary.count("总价") != 1
        or not re.fullmatch(
            rf"已选票种.+?1张(?:价格[:：]?{FREE_TOTAL})?总价[:：]?{FREE_TOTAL}",
            summary,
        )
    ):
        return None
    step = region.locator(".hdx-forms-footer button[type=button]:visible").filter(
        has_text=re.compile(r"^\s*下一步\s*$")
    )
    if step.count() != 1 or not step.evaluate(
        "b=>!b.form && !b.closest('form') && !b.hasAttribute('form')"
    ):
        return None
    return step


def inspect_form(page):
    site = origin(page.url)
    provider = platform(page.url)
    state = receipt(page)
    if state:
        return state, None
    body = page.locator("body").inner_text()
    if re.search(
        r"不能再接受新的答卷|问卷已(?:经)?(?:关闭|结束)|停止收集|已停止收集|已停止填写|报名已截止",
        body,
    ):
        return "报名关闭", None
    if re.search(r"需要登录后作答|请先登录|登录后报名|扫码登录|登录后填写", body):
        return "请本人登录后再检查报名表", None
    dialogs = page.locator("dialog:visible,[role=dialog]:visible")
    if dialogs.count() > 1:
        return "多个弹窗，请手动核对", None
    scope = dialogs.first if dialogs.count() else page
    root = None
    if provider in ROOTS:
        for selector in ROOTS[provider].split(", "):
            matches = scope.locator(selector + ":visible")
            if matches.count() > 1:
                return "存在多个报名区域，请手动核对", None
            if matches.count():
                root = matches.first
                break
    if (
        root is None
        and not dialogs.count()
        and provider in ("活动行", "Luma", "魔搭社区")
    ):
        if provider == "活动行" and page.locator("#hdx-tickets-pc:visible").count():
            return "请核对票种、数量和总价", None
        if provider == "魔搭社区" and re.search(
            "小程序报名|扫码报名|扫描二维码报名", body
        ):
            return "请手动扫码报名", None
        if (
            not page.locator("form:visible input:visible:not([type=search])").count()
            or page.locator("#hdx-submit-register-btn:visible").count()
        ):
            if provider == "魔搭社区" and re.search(r"登录\s*/\s*注册", body):
                return "请本人登录魔搭并打开报名表", None
            return "请先打开报名入口", None
    region = root or scope
    native = region.locator("form:visible")
    if native.count() > 1:
        return "请打开唯一的报名表，或手动处理", None
    if not native.count() and region is page:
        return "未找到报名表，请手动处理", None
    form = native.first if native.count() else region
    if form.evaluate("e=>!!e.closest('form') && !e.matches('form')"):
        return "请手动核对外层表单", None
    text = price_text(region.inner_text() if region is not page else body)
    if (
        BLOCKED.search(text)
        or (region if root is not None else form)
        .locator(
            "input[type=password],input[autocomplete=one-time-code],iframe,input[type=file]"
        )
        .count()
    ):
        return "涉及限制、费用或验证，请手动核对", None
    is_luma = (
        provider == "Luma"
        and form.evaluate("f=>f.matches('form.registration-form-container')")
        and luma_free(page)
    )
    if not is_luma and not re.search(
        r"报名|参会|register|registration|sign up|request to join|rsvp",
        text,
        re.IGNORECASE,
    ):
        return "未识别活动报名表", None
    mapping = mapped_fields(form, provider)
    if mapping is None:
        return "出现重复字段，请手动核对", None
    if not is_luma and not FREE.search(text):
        hint = " · 识别到 " + "、".join(mapping) if mapping else ""
        return "表单未明确免费，请手动核对" + hint, None
    action, method, target = form.evaluate("f=>[f.action,f.method,f.target]")
    if (
        action
        and method != "post"
        and not (is_luma and form.get_attribute("action") == "#")
    ):
        return "表单可能在网址中暴露资料，请手动核对", None
    if action and (origin(action) != site or target not in ("", "_self")):
        return "请手动核对提交地址和方式", None
    selectors = "button:visible,input[type=submit]:visible"
    if root is not None:
        selectors += (
            ", [role=button]:visible, #ctlNext:visible, .survey-btn-submit:visible"
        )
    candidates = [
        btn
        for btn in region.locator(selectors).all()
        if SUBMIT.fullmatch(
            (btn.inner_text() or btn.get_attribute("value") or "").strip()
        )
    ]
    external = False
    steps = region.locator("button:visible, [role=button]:visible").filter(
        has_text=re.compile(r"^\s*下一步\s*$")
    )
    if steps.count():
        if provider != "活动行" or root is None or candidates or steps.count() != 1:
            return "请手动核对多步报名流程", None
        btn = hdx_step(page, region, form, action, method)
        if btn is None:
            return "请手动核对活动、票种和总价", None
        external = True
    elif len(candidates) == 1:
        btn = candidates[0]
    else:
        return "无法唯一确定报名按钮", None
    if btn.evaluate(
        """b=>['formaction','formmethod','formtarget','formnovalidate'].some(a=>b.hasAttribute(a)) || ('form' in b && b.form!==b.closest('form'))"""
    ):
        return "需手动核对提交按钮", None
    if not external and not form.evaluate("(f,b)=>f.contains(b)", btn.element_handle()):
        return "提交按钮不属于当前表单", None
    if not (is_luma or external) and (
        not FREE.search(price_text(form.inner_text()))
        or (root is None and (not action or btn.evaluate("b=>b.type!=='submit'")))
    ):
        btn = None
    if btn is None and not mapping:
        return "请在活动页手动报名", None
    return "可核对" if btn else "仅辅助填写，需手动提交", (form, btn, mapping)


def focus(page):
    page.bring_to_front()
    if sys.platform != "darwin":
        return
    # Foreground only the headed Chrome launched by this assistant.
    import subprocess

    from playwright.sync_api import Error

    try:
        session = page.context.browser.new_browser_cdp_session()
        try:
            processes = session.send("SystemInfo.getProcessInfo")["processInfo"]
            pid = next(
                int(item["id"]) for item in processes if item["type"] == "browser"
            )
        finally:
            session.detach()
        script = f"ObjC.import('AppKit');$.NSRunningApplication.runningApplicationWithProcessIdentifier({pid}).activateWithOptions(3)"
        subprocess.run(
            ["/usr/bin/osascript", "-l", "JavaScript", "-e", script],
            capture_output=True,
            timeout=3,
            check=False,
        )
    except (Error, StopIteration, OSError, subprocess.TimeoutExpired):
        return


def private_answer():
    import getpass
    import warnings

    if not sys.stdin.isatty():
        raise RuntimeError("需要独立终端")
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        return getpass.getpass("等待对话回复 > ").strip()


def save_answers(store, old, answers):
    selected = {k: v for k, v in answers.items() if k in FIELDS and v}
    if not selected:
        return
    merged = {k: v for k, v in (old | selected).items() if k in FIELDS and v}
    store.set_password(SERVICE, PROFILE, json.dumps(merged))
    if json.loads(store.get_password(SERVICE, PROFILE) or "{}") != merged:
        raise RuntimeError("资料未保存")


def conversation(mapping, old, store, site, temporary=()):
    """Only emit trusted field names. No values in argv, output or plaintext files."""
    values = {k: old.get(k, "") if k in FIELDS else "" for k in mapping}
    missing = [k for k in values if not values[k]]
    if not store:
        print("凭据库不可用，本次仅临时填写。", flush=True)
    if missing:
        print("本场缺项", "、".join(missing), flush=True)
    pending = set(missing)
    for key in missing:
        if key not in pending:
            continue
        while key in pending:
            n = len(missing) - len(pending) + 1
            print(
                f"第 {n}/{len(missing)} 项 · {key}"
                + ("（仅本次）" if key in ONE_TIME or key in temporary else ""),
                flush=True,
            )
            line = private_answer()
            if line == "取消":
                return None
            if line == "本机填写":
                return "local"
            if line == "跳过":
                pending.remove(key)
                break
            try:
                answer = json.loads(line)
            except ValueError:
                answer = None
            if (
                not isinstance(answer, dict)
                or not answer
                or not set(answer) <= pending
                or not all(
                    isinstance(v, str)
                    and v.strip()
                    and len(v) <= 1000
                    and v.isprintable()
                    for v in answer.values()
                )
            ):
                print("请按缺项名称提供非空文本。", flush=True)
                continue
            for name, value in answer.items():
                values[name] = value.strip()
                pending.remove(name)
    supplied = {k: v for k, v in values.items() if v}
    if not supplied:
        return "local"
    saveable = [k for k in missing if k in FIELDS and k not in temporary and values[k]]
    print("接收网站", site, "拟填写", "、".join(supplied), flush=True)
    if store and saveable:
        print("可保存至本机钥匙串", "、".join(saveable), flush=True)
    while True:
        print("等待本场填写授权（不提交）", flush=True)
        decision = private_answer()
        if decision == "取消":
            return None
        if decision == "本机填写":
            return "local"
        if decision == "授权填写":
            return values, False
        if decision == "保存并授权填写" and store and saveable:
            return values, True


def incomplete(form):
    # Include custom required fields and consent controls outside native validation.
    root = form.locator(
        "xpath=ancestor-or-self::*[@id='hdx-forms-pc' or @id='hdx-form-pc' or contains(concat(' ',normalize-space(@class),' '),' hdx-register-form ')][1]"
    )
    region = root if root.count() else form
    missing = []
    controls = region.locator(
        "input:visible,textarea:visible,select:visible,[contenteditable=true]:visible"
    )
    for field in controls.all():
        if field.evaluate("""e=>!e.disabled && (e.matches(':invalid,[aria-invalid=true]') ||
          ((e.required || e.getAttribute('aria-required')==='true' || e.closest('.is-required,.ant-form-item-required')) &&
          (e.type==='checkbox' ? !e.checked : !String(e.value??e.innerText).trim())))"""):
            missing.append(field_name(field.evaluate(QUESTIONS)) or "必填项")
    consent = region.evaluate("""r=>[...r.querySelectorAll('input[type=checkbox],[role=checkbox]')].some(e=>{
        const parent=e.closest('label,.el-checkbox,.agreement,.privacy,[role=checkbox]')||e.parentElement;
        return parent.getClientRects().length && /同意|已阅读|服务协议|隐私政策|I agree/i.test(parent.innerText) &&
            !(e.checked||e.getAttribute('aria-checked')==='true'||parent.classList.contains('is-checked'));
    })""")
    if consent:
        missing.append("请本人审阅协议")
    return list(dict.fromkeys(missing))


def panel(ui, title, note, accept, fields=(), initial=None, remember=False):
    # Isolated offline context, no remote scripts or interpolation of user values.
    ui.set_content("""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
    <title>AI 活动雷达 · 单场报名</title>
    <style>body{max-width:32rem;margin:0 auto;padding:1rem;font:16px/1.65 system-ui;color:#202038}
    p{white-space:pre-wrap;overflow-wrap:anywhere}label{display:block;margin:.25rem 0}
    input:not([type=checkbox]){display:block;width:95%;padding:.3rem;font:inherit}
    button{font:inherit;padding:.5rem 1rem;margin:.5rem .6rem 0 0;cursor:pointer}
    #ok{background:#613acc;color:white;border:0;border-radius:.4rem}</style>
    <h2></h2><p></p><main></main><button id="ok"></button><button id="cancel">取消</button></html>""")
    ui.evaluate(
        """({title,note,accept,fields,initial,remember})=>{
      window.choice=null;
      document.querySelector('h2').textContent=title;
      document.querySelector('p').textContent=note;
      const main=document.querySelector('main');
      for(const name of fields){
        const label=document.createElement('label'), input=document.createElement('input');
        label.textContent=name;input.name=name;input.autocomplete='off';input.value=initial[name]||'';
        label.append(input); main.append(label);
      }
      if(remember){
        const label=document.createElement('label'), c=document.createElement('input');
        c.type='checkbox';label.append(c,' 保存常用资料到系统钥匙串（跨境业务仅用于同类活动，活动问答不保存）');main.append(label);
      }
      const ok=document.querySelector('#ok');ok.textContent=accept;
      ok.onclick=()=>{ok.disabled=true;window.choice=true};
      document.querySelector('#cancel').onclick=()=>window.choice=false;
    }""",
        {
            "title": title,
            "note": note,
            "accept": accept,
            "fields": list(fields),
            "initial": initial or {},
            "remember": remember,
        },
    )
    print("本机窗口 ·", accept, flush=True)
    focus(ui)
    try:
        ui.wait_for_function("typeof window.choice==='boolean'", timeout=1200000)
    except Exception:  # noqa: BLE001 - closing a panel is cancellation, never confirmation
        return None
    if not ui.evaluate("window.choice"):
        return None
    return ui.evaluate(
        """()=>[Object.fromEntries([...document.querySelectorAll('input[name]')].map(e=>[e.name,e.value.trim()])),!!document.querySelector('input:checked')]"""
    )


def profile(ui, mode):
    store = secure_store()
    if mode != "register" and not store:
        return "系统钥匙串不可用，未保存资料"
    if mode == "forget":
        if not panel(ui, "删除报名资料", "仅删除本机钥匙串中的报名资料。", "确认删除"):
            return "已取消"
        if store.get_password(SERVICE, PROFILE):
            store.delete_password(SERVICE, PROFILE)
        return "已删除"
    try:
        old = json.loads(store.get_password(SERVICE, PROFILE) or "{}") if store else {}
        old = {k: v for k, v in old.items() if k in FIELDS and isinstance(v, str)}
    except Exception:  # noqa: BLE001 - never print credential backend errors
        if mode != "register":
            return "无法访问系统钥匙串"
        old, store = {}, None
    if mode == "profile":
        result = panel(
            ui, "报名资料", "空白字段不会保存。", "保存到系统钥匙串", FIELDS, old
        )
        if not result:
            return "已取消"
        store.set_password(
            SERVICE, PROFILE, json.dumps({k: v for k, v in result[0].items() if v})
        )
        return "资料已保存"
    return old, store


def record_identity(site):
    # Normalize only known event links. This does not grant trust to navigate aliases.
    from urllib.parse import parse_qs

    host = site.hostname or ""
    path = unquote(site.path).rstrip("/")
    if host == "huodongxing.com" or host.endswith(".huodongxing.com"):
        event = re.fullmatch(r"/event/(\d+)(?:/register|/signup)?", path, re.IGNORECASE)
        if event:
            return "www.huodongxing.com/event/" + event[1]
        if path.lower() in {"/event", "/event/detail", "/event/reg_submit"}:
            ids = [
                value
                for name, values in parse_qs(site.query).items()
                if name.lower() in {"id", "eventid", "event_id"}
                for value in values
            ]
            if len(ids) == 1 and re.fullmatch(r"\d+", ids[0]):
                return "www.huodongxing.com/event/" + ids[0]
    if host in {"luma.com", "lu.ma"} and re.fullmatch(r"/[a-zA-Z0-9_-]+", path):
        return "luma.com" + path
    if host in {"modelscope.cn", "www.modelscope.cn"}:
        event = re.fullmatch(
            r"(/events/\d+)(?:/活动介绍|/form|/registration-form)?", path
        )
        if event:
            return "modelscope.cn" + event[1]
    return site.netloc.lower() + site.path.rstrip("/")


def result_identity(site):
    # These routes may be read as receipts, never used as form destinations.
    path = site.path.rstrip("/").lower()
    host = site.hostname or ""
    if (host == "huodongxing.com" or host.endswith(".huodongxing.com")) and path in {
        "/event/success",
        "/event/result",
        "/event/reg_success",
        "/event/registration_success",
    }:
        ids = [
            v
            for k, v in parse_qsl(site.query, keep_blank_values=True)
            if k.lower() in {"eid", "id", "eventid", "event_id"}
        ]
        if len(ids) == 1 and re.fullmatch(r"[0-9]+", ids[0]):
            return "www.huodongxing.com/event/" + ids[0]
        return None
    return record_identity(site)


def receipt_matches(target, current, action=""):
    try:
        if origin(current) != origin(target):
            return False
    except ValueError:
        return False
    source, dest = urlsplit(target), urlsplit(current)
    identity = result_identity(source)
    candidate = result_identity(dest)
    if not identity or not candidate:
        return False
    if identity != candidate:
        # Only the reviewed form's exact POST endpoint after our own click.
        return platform(target) == "通用" and current == action
    if site_key(target) == "huodongxing.com" and identity.startswith(
        "www.huodongxing.com/event/"
    ):
        expected_id = identity.rsplit("/", 1)[1]
        if expected_id.isdigit():
            return all(
                v == expected_id
                for k, v in parse_qsl(dest.query, keep_blank_values=True)
                if k.lower() in {"eid", "eventid", "event_id", "id"}
            )

    # Preserve identifying query parameters for shared form URLs.
    def params(site):
        return sorted(
            (k, v)
            for k, v in parse_qsl(site.query, keep_blank_values=True)
            if not k.lower().startswith("utm_") and k.lower() not in {"src", "ref"}
        )

    return params(source) == params(dest) and source.fragment == dest.fragment


def matched_receipt(page, target, action="", wait_for_result=False):
    # A completion tab may open while the original form waits for confirmation.
    tabs = page.context.pages
    if len(tabs) == 1:
        candidate = tabs[0]
    elif len(tabs) == 2 and page in tabs:
        candidate = next(tab for tab in tabs if tab != page)
        if result_identity(urlsplit(candidate.url)) == record_identity(
            urlsplit(candidate.url)
        ):
            return None
    else:
        return None
    current = candidate.url
    if not receipt_matches(target, current, action):
        return None
    if candidate != page and hasattr(page, "_radar_visit"):
        candidate._radar_visit = page._radar_visit
    state = receipt(candidate)
    site = urlsplit(current)
    if wait_for_result and not state and result_identity(site) != record_identity(site):
        # The page may have navigated before its result has rendered. Never click again.
        for _ in range(10):
            candidate.wait_for_timeout(200)
            if candidate.url != current:
                return "结果待核实"
            state = receipt(candidate)
            if state:
                break
        state = state or "结果待核实"
    if candidate.url != current:
        return None
    return state


def record_path(url, occurrence):
    site = urlsplit(url)
    directory = Path.home() / ".local" / "state" / SERVICE

    def path_for(identity):
        key = hashlib.sha256((identity + "\n" + occurrence).encode()).hexdigest()
        return directory / (key + ".status")

    canonical = path_for(result_identity(site) or record_identity(site))
    legacy = path_for(site.netloc.lower() + site.path.rstrip("/"))
    if canonical != legacy and legacy.exists() and not canonical.exists():
        return legacy
    return canonical


def same_event(page, url):
    return (
        len(page.context.pages) == 1
        and result_identity(urlsplit(url)) == record_identity(urlsplit(url))
        and receipt_matches(url, page.url)
        and record_identity(urlsplit(page.url)) == record_identity(urlsplit(url))
    )


def cancellation(page, url, path, fallback="未提交"):
    # A participant can finish on the official site while the assistant waits.
    status = matched_receipt(page, url, wait_for_result=True)
    if status and status != "报名关闭":
        save_result(path, status)
        return status
    return fallback


def review(form, btn, page):
    if (
        btn is None
        or incomplete(form)
        or not btn.is_enabled()
        or btn.get_attribute("aria-disabled") == "true"
        or not form.evaluate(
            """f=>!f.querySelector(':invalid,[aria-invalid=true]') && (!f.matches('form') || f.matches(':valid'))"""
        )
    ):
        return None
    # Keep this snapshot in process memory only. Never log it.
    return (
        page.url,
        form.evaluate("""f=>[f.action,f.method,f.innerText,
        f.closest('#hdx-forms-pc,#hdx-form-pc,.hdx-register-form')?.innerText,
        [...(f.elements || f.querySelectorAll('input,select,textarea,button'))].map(e=>[e.name,e.type,e.value,e.checked,e.disabled]),
        [...f.querySelectorAll('[aria-checked],[aria-selected]')].map(e=>[e.getAttribute('aria-checked'),e.getAttribute('aria-selected')])]"""),
        btn.evaluate("b=>b.outerHTML"),
    )


def submit_once(page, form, btn, expected, path):
    if expected:
        state = matched_receipt(page, expected[0], wait_for_result=True)
        if state:
            if state != "报名关闭":
                save_result(path, state)
            return state
    if page.is_closed() or not expected or not same_event(page, expected[0]):
        return "场次不匹配，未自动提交"
    check_page(page)
    state, info = inspect_form(page)
    if not info:
        return state
    if (
        info[1] is None
        or review(form, btn, page) != expected
        or not btn.evaluate(
            "(b,current)=>b.isConnected && b===current", info[1].element_handle()
        )
    ):
        return "页面或表单已变化，请重新核对"
    check_page(page)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        with path.open("x", encoding="utf8") as file:
            file.write("结果待核实")
    except FileExistsError:
        return "已有提交记录，停止重复提交"
    try:
        btn.click(timeout=5000)
        pending = None
        for attempt in range(30):
            page.wait_for_timeout(500)
            state = matched_receipt(page, expected[0], expected[1][0])
            if not state and not receipt_matches(expected[0], page.url, expected[1][0]):
                pending = None
                continue
            if state == SUBMITTED and attempt < 5:
                pending = state
                continue
            if state or (pending and attempt >= 5):
                state = state or pending
                path.write_text(state, encoding="utf8")
                return state
    except AccessStopped:
        raise
    except Exception:  # noqa: BLE001 - never expose browser errors containing private data
        return "结果待核实"
    return "结果待核实"


def scoped_answers(old, event):
    # Existing business answers are for cross-border commerce only.
    if re.search(r"跨境|出海电商|cross[- ]border", event, re.IGNORECASE):
        return old
    return {k: v for k, v in old.items() if k not in BUSINESS}


def local_status(path):
    if not path.exists():
        return "本机无提交记录，不能据此判断官网状态"
    state = path.read_text(encoding="utf8").strip()
    return state if state in STATUS else "结果待核实"


def login_dir(url):
    return (
        access_dir().parent
        / "browser"
        / hashlib.sha256(origin(url).encode()).hexdigest()
    )


def forget_login(url):
    import shutil

    folder = login_dir(url)
    if not folder.exists():
        return "没有该网站的专用浏览器资料"
    access_dir().mkdir(mode=0o700, parents=True, exist_ok=True)
    with site_lock(site_key(url)):
        shutil.rmtree(folder)
    return "已清除该网站的专用浏览器资料，未联网"


@contextmanager
def login_session(chromium, flags, url, remember, private):
    directory = login_dir(url)
    if private or not (remember or (directory / ".consent").is_file()):
        yield None
        return
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    if remember:
        (directory / ".consent").touch(mode=0o600)
    # Never attach to the user's everyday Chrome or export browser credentials.
    options = {
        "offline": True,
        "headless": False,
        "args": flags,
        "service_workers": "block",
        "accept_downloads": False,
    }
    from playwright.sync_api import Error

    try:
        ctx = chromium.launch_persistent_context(
            str(directory), channel="chrome", **options
        )
    except Error:
        ctx = chromium.launch_persistent_context(str(directory), **options)
    try:
        if len(ctx.pages) != 1 or ctx.pages[0].url != "about:blank":
            raise AccessStopped("专用浏览器未打开空白页，已停止。")
        yield ctx
    finally:
        ctx.close()


def run(browser, mode, url, event, occurrence="", chat=False, session=None):
    if mode in ("profile", "forget"):
        ui = browser.new_context(offline=True).new_page()
        return profile(ui, mode)
    origin(url)
    path = record_path(url, occurrence)
    event = f"{event} · {occurrence}"
    if mode == "status":
        return local_status(path)
    if mode == "verify" and not path.exists():
        return local_status(path)
    if mode == "register" and path.exists():
        return "已有提交记录，停止重复提交"
    visit = Visit(url, mode)
    try:
        with visit.reserve():
            try:
                with session or nullcontext() as ctx:
                    result = visit_event(
                        browser, mode, url, event, path, chat, visit, ctx
                    )
                visit.check()
            except Exception:
                visit.check()
                raise
            if mode == "inspect":
                visit.cache(result)
            return result
    except AccessStopped as exc:
        notice = str(exc)
        if mode == "register" and path.exists():
            notice += " 已有提交记录，请核对结果，不要重试。"
        return notice


def visit_event(browser, mode, url, event, path, chat, visit, ctx=None):
    page = (
        ctx.pages[0]
        if ctx
        else browser.new_context(
            accept_downloads=False, service_workers="block"
        ).new_page()
    )
    visit.attach(page)
    if ctx:
        ctx.set_offline(False)
    visit.check()
    page.set_default_timeout(4000)
    page.goto(url, wait_until="domcontentloaded", timeout=30000)
    check_page(page)
    readiness = {
        "Luma": ".cta button",
        "活动行": "#hdx-submit-register-btn button",
        "魔搭社区": 'button:text-is("立即报名"),a:text-is("立即报名"),.ant-modal-content',
        "飞书表单": ".base-form-container",
        "问卷星": "#form1,#divQuestion",
        "腾讯问卷": ".survey-container,.page-login,.questionnaire,.survey-wrap,.survey-form",
    }.get(platform(page.url))
    if readiness:
        from playwright.sync_api import TimeoutError as BrowserTimeout

        try:
            page.locator(readiness).first.wait_for(state="visible", timeout=5500)
        except BrowserTimeout:
            pass  # Other page layouts can still use native forms.
    else:
        page.wait_for_timeout(1200)
    check_page(page)
    if origin(page.url) != origin(url):
        return "跳转到其他网站，请先核对最终报名入口"
    if mode == "verify":
        if not receipt_matches(url, page.url):
            return "场次变化，保留原记录"
        state = matched_receipt(page, url, wait_for_result=True)
        if state in STATUS and state != "报名关闭":
            save_result(path, state)
            return "原页回执 · " + state
        return "未找到明确回执，保留原记录 · " + local_status(path)
    if mode == "inspect":
        state, info = inspect_form(page)
        return (
            platform(page.url)
            + " · "
            + state
            + (" · 可填字段 " + "、".join(info[2]) if info else "")
        )
    from playwright.sync_api import TimeoutError as NavigationTimeout

    if not same_event(page, url):
        return cancellation(page, url, path, "报名页面已变化，请核对场次")
    try:
        hint = open_entry(page)
    except NavigationTimeout:
        hint = "页面加载较慢，请手动核对当前步骤。不要重复点击。"
    changed = not same_event(page, url)
    if changed:
        hint = "报名入口指向其他页面，请手动核实接收网站，不会自动填写或提交。"
    check_page(page)
    ui = browser.new_context(offline=True).new_page()
    if platform(page.url) == "活动行" and not changed:
        try:
            page.locator(
                "#hdx-forms-pc:visible, #hdx-form-pc:visible, .hdx-register-form:visible"
            ).first.wait_for(timeout=3500)
        except NavigationTimeout:
            pass
    check_page(page)
    if chat:
        focus(page)
    if not chat and not panel(
        ui,
        event,
        (hint + "\n" if hint else "")
        + "请在活动标签页核对场次、免费票和报名表。登录或验证请亲自操作。\n"
        + origin(page.url),
        "检查报名表",
    ):
        return cancellation(page, url, path, "已取消")
    if changed or origin(page.url) != origin(url):
        return cancellation(page, url, path, "报名网站已变化，请重新核对入口")
    if len(page.context.pages) > 1:
        return cancellation(page, url, path, "打开了多个页面，请手动核对报名入口")
    while True:
        if not same_event(page, url):
            return cancellation(page, url, path, "报名入口已变化，未填写")
        state, info = inspect_form(page)
        if info:
            break
        if receipt(page) or state == "报名关闭":
            return report_result(ui, page, state, path, target_site=origin(url))
        if not panel(
            ui,
            state,
            (hint + "\n" if hint else "")
            + "请在活动页核对报名入口或亲自完成登录验证。不要重复报名。",
            "重新检查报名表",
        ):
            return cancellation(page, url, path, "已取消")
    form, btn, mapping = info
    if platform(page.url) == "Luma" and form.get_attribute("action") == "#":
        form.evaluate("f=>f.addEventListener('submit',e=>e.preventDefault())")
    target = page.url
    if mapping:
        saved, store = profile(ui, mode)
        old = scoped_answers(saved, event)
        result = (
            conversation(
                mapping,
                old,
                store,
                origin(target),
                mapping.keys() - scoped_answers(mapping, event).keys(),
            )
            if chat and sys.stdin.isatty()
            else "local"
        )
        if result == "local":
            result = panel(
                ui,
                event,
                origin(target) + "\n授权后仅填写非空项，网页可能即时保存。",
                "授权填写",
                mapping,
                {k: old[k] for k in mapping if k in old},
                bool(store),
            )
        if not result:
            return cancellation(page, url, path, "已取消")
        values, remember = result
        if remember:
            try:
                keep = scoped_answers(values, event)
                save_answers(store, saved, keep)
            except Exception:  # noqa: BLE001 - no keychain error details in output
                print("钥匙串保存未确认，资料只用于本次填写", flush=True)
        state, latest = inspect_form(page)
        if (
            not latest
            or not same_event(page, url)
            or page.url != target
            or latest[2].keys() != mapping.keys()
        ):
            return "页面或字段已变化，未填写"
        for name, field in mapping.items():
            if values[name]:
                _, current = inspect_form(page)
                if (
                    not same_event(page, url)
                    or page.url != target
                    or not current
                    or name not in current[2]
                    or not field.evaluate("(el,now)=>el===now", current[2][name])
                    or not field.is_visible()
                    or field_value(field)
                ):
                    return "字段已变化，请手动核对"
                check_page(page)
                field.fill(values[name], timeout=3000)
                field.press("Tab", timeout=2000)
        page.wait_for_timeout(350)
        if page.url != target:
            return "填写时页面已变化，请核对"
        failed = [
            name
            for name, field in mapping.items()
            if values[name]
            and (not field.is_visible() or field_value(field) != values[name])
        ]
        if failed:
            print("需核对字段", "、".join(failed), flush=True)
            if not panel(
                ui,
                event,
                "请在活动页核对这些字段并自行修正：" + "、".join(failed),
                "已核对字段",
            ):
                return cancellation(page, url, path)
        else:
            print(
                "已核对填入字段",
                "、".join(k for k, v in values.items() if v),
                flush=True,
            )
    focus(page)
    if btn is None:
        return manual_check(ui, page, path, target, "仅辅助填写，未自动提交")
    while True:
        if not same_event(page, target):
            return cancellation(page, target, path, "请核对报名网站，未自动提交")
        state, info = inspect_form(page)
        if not info or info[1] is None or page.url != target:
            if receipt(page):
                return report_result(ui, page, state, path, origin(target))
            return manual_check(ui, page, path, target, "页面变化，未自动提交")
        form, btn, _ = info
        expected = review(form, btn, page)
        if expected:
            break
        missing = incomplete(form)
        if not panel(
            ui,
            event,
            "请在报名网页补齐资料并亲自审阅协议，完成后返回。\n"
            + "、".join(missing or ["请检查页面提示"]),
            "重新检查",
        ):
            return cancellation(page, url, path)
    if not panel(
        ui,
        "确认提交报名",
        event
        + "\n"
        + origin(target)
        + "\n请切到报名页核对资料、场次、条款和费用。确认后只点击一次「"
        + (btn.inner_text().strip() or "提交")
        + "」，可能直接提交或要求验证。",
        "确认提交一次",
    ):
        return cancellation(page, url, path)
    state = submit_once(page, form, btn, expected, path)
    if state == "结果待核实" or "变化" in state:
        return manual_check(ui, page, path, target, state)
    return report_result(ui, page, state, path, origin(target))


def save_result(path, state):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not path.exists() or path.read_text(encoding="utf8") in {
        "结果待核实",
        SUBMITTED,
        "待审核",
        "候补",
        "",
    }:
        if (
            state == SUBMITTED
            and path.exists()
            and local_status(path) in {"待审核", "候补"}
        ):
            return
        path.write_text(state, encoding="utf8")


def report_result(ui, page, state, path, target_site):
    if (
        not page.is_closed()
        and origin(page.url) == target_site
        and state in STATUS
        and state != "报名关闭"
    ):
        save_result(path, state)
    print("报名状态", state, flush=True)
    panel(
        ui,
        state,
        "请在活动页核对回执并自行保存凭证。结果不明时不要重复报名。",
        "关闭窗口",
    )
    return state


def manual_check(ui, page, path, target, state):
    site = origin(target)
    while not page.is_closed() and origin(page.url) == site:
        current = matched_receipt(page, target)
        if current and current != "结果待核实":
            return report_result(ui, page, current, path, site)
        if not panel(
            ui,
            state,
            "请切到活动页核对，若有验证请本人完成。不要重复报名。取消将关闭窗口。",
            "核验回执",
        ):
            current = matched_receipt(page, target)
            if current in STATUS and current != "报名关闭":
                save_result(path, current)
                return current
            break
    return state


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "mode",
        choices=[
            "inspect",
            "profile",
            "forget",
            "register",
            "pause",
            "resume",
            "status",
            "verify",
            "forget-login",
        ],
    )
    parser.add_argument("--url", default="")
    parser.add_argument("--event", default="")
    parser.add_argument("--date", default="")
    parser.add_argument("--chat", action="store_true")
    parser.add_argument("--selected", action="store_true", help="用户已明确选定这一场")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--remember-login", action="store_true")
    group.add_argument("--private", action="store_true")
    args = parser.parse_args()
    if args.mode not in {"profile", "forget"}:
        try:
            origin(args.url)
        except ValueError:
            parser.error("请指定公开 HTTPS 网址")
    if args.mode == "forget-login":
        try:
            print(forget_login(args.url))
        except (AccessStopped, OSError):
            print("清除失败，请先关闭本网站的专用窗口。")
        return
    if args.mode in {"pause", "resume"}:
        print(set_pause(args.url, args.mode == "pause"))
        return
    if args.mode in {"inspect", "register", "verify"} and not args.selected:
        print("请先让用户选定单场活动，未联网。")
        return
    if args.mode in {"verify", "status", "register"}:
        from datetime import date

        try:
            if args.mode == "register" and (
                not args.event.strip() or date.fromisoformat(args.date) < date.today()
            ):
                raise ValueError
            args.date = date.fromisoformat(args.date).isoformat()
        except ValueError:
            parser.error("需要活动名和未过期的日期 YYYY-MM-DD")
        record = record_path(args.url, args.date)
        if args.mode == "status" or (args.mode == "verify" and not record.exists()):
            print(local_status(record))
            return
        if args.mode == "register" and record.exists():
            print("已有提交记录，停止重复提交 · " + local_status(record))
            return
    try:
        if args.mode in {"inspect", "register", "verify"}:
            Visit(args.url, args.mode).preflight()
        from playwright.sync_api import Error, sync_playwright

        flags = ["--disable-background-networking", "--dns-prefetch-disable"]
        domains = blocked_domains()
        if domains:
            rules = [
                rule
                for d in domains
                for rule in ("MAP " + d + " ~NOTFOUND", "MAP *." + d + " ~NOTFOUND")
            ]
            flags.append("--host-resolver-rules=" + ", ".join(rules))
        with sync_playwright() as pw:
            try:
                browser = pw.chromium.launch(
                    channel="chrome", headless=args.mode == "inspect", args=flags
                )
            except Error:
                browser = pw.chromium.launch(
                    headless=args.mode == "inspect", args=flags
                )
            session = (
                login_session(
                    pw.chromium, flags, args.url, args.remember_login, args.private
                )
                if args.mode in {"register", "verify"}
                else None
            )
            print(
                run(
                    browser,
                    args.mode,
                    args.url,
                    args.event,
                    args.date,
                    args.chat,
                    session,
                )
            )
            browser.close()
    except AccessStopped as exc:
        print(str(exc))
    except ImportError:
        print("需要 Python Playwright 和可用的 Chrome 或 Chromium")
    except Exception:  # noqa: BLE001 - redact credential store and browser errors
        print("操作中断，请人工核对平台状态，不要重复提交。")


if __name__ == "__main__":
    main()
