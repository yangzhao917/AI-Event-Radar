import hashlib
import ipaddress
import json
import re
from pathlib import Path
from urllib.parse import parse_qsl, unquote, urlsplit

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


SERVICE = "ai-event-radar"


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


def records_dir():
    return Path.home() / ".local" / "state" / SERVICE


def record_keys(url, occurrence):
    origin(url)
    site = urlsplit(url)
    canonical = result_identity(site)
    if not canonical:
        raise ValueError("回执编号不明确")
    legacy = site.netloc.lower() + site.path.rstrip("/")
    if canonical == legacy and not canonical.startswith("www.huodongxing.com/event/"):
        identifiers = sorted(
            (k.lower(), v)
            for k, v in parse_qsl(site.query)
            if k.lower()
            in {
                "id",
                "eventid",
                "event_id",
                "eid",
                "formid",
                "form_id",
                "sessionid",
                "session_id",
            }
        )
        if identifiers:
            canonical += "?" + json.dumps(identifiers, separators=(",", ":"))
    return tuple(
        dict.fromkeys(
            hashlib.sha256((identity + "\n" + occurrence).encode()).hexdigest()
            for identity in (canonical, legacy)
        )
    )


def read_aliases():
    try:
        aliases = json.loads(
            (records_dir() / "aliases.json").read_text(encoding="utf8")
        )
    except FileNotFoundError:
        return {}
    if not isinstance(aliases, dict) or any(
        not isinstance(k, str) or not re.fullmatch("[0-9a-f]{64}", k)
        for k in (*aliases.keys(), *aliases.values())
    ):
        raise ValueError("本机报名关联索引无效")
    return aliases


def record_path(url, occurrence, aliases=None):
    if aliases is None:
        aliases = read_aliases()
    keys = record_keys(url, occurrence)
    directory = records_dir()
    candidates = list(dict.fromkeys([aliases.get(keys[0], keys[0]), *keys]))
    for k in candidates:
        path = directory / (k + ".status")
        if path.exists():
            return path
    return directory / (candidates[0] + ".status")


def associate(url, sources, occurrence, *, historical=False):
    """Caller holds the local index lock. Store hashes only and never copy status."""
    from tempfile import NamedTemporaryFile

    aliases = read_aliases()
    keys = set()
    for source in [url, *sources]:
        if urlsplit(source).path.rstrip("/") == "":
            raise ValueError("来源必须是具体活动页")
        # Shared receipt paths must not associate unrelated events on the same day.
        canonical, *legacy = record_keys(source, occurrence)
        keys.add(canonical)
        keys.update(k for k in legacy if (records_dir() / (k + ".status")).exists())
    keys.update(aliases.get(k, k) for k in tuple(keys))
    existing = {k for k in keys if (records_dir() / (k + ".status")).exists()}
    if len(existing) > 1:
        raise ValueError("关联的场次已有不同记录，请人工核对")
    if historical and not existing:
        raise ValueError("没有可关联的历史提交记录")
    root = next(iter(existing), record_path(url, occurrence, aliases).stem)
    keys.update(k for k, v in aliases.items() if v in keys)
    aliases.update(dict.fromkeys(keys, root))
    folder = records_dir()
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf8", dir=folder, delete=False) as f:
        json.dump(aliases, f, sort_keys=True)
    Path(f.name).replace(folder / "aliases.json")


def local_status(path):
    if not path.exists():
        return "本机无提交记录，不能据此判断官网状态"
    state = path.read_text(encoding="utf8").strip()
    return state if state in STATUS else "结果待核实"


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
