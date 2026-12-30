"""One phone session for bookmarks and role-gated administration."""

import base64
import hmac
import json
import os
import re
import secrets
from datetime import timedelta
from urllib.parse import urlsplit

from ..admin_auth import account_id, digest
from ..analytics import now
from ..event_filters import FILTER_LABELS
from ..repositories import members as repo

LIFETIME = timedelta(days=30)


def initialize(storage):
    enabled = bool(
        storage.dsn
        and os.getenv("RADAR_MEMBER_SECRET")
        and os.getenv("RADAR_PHONE_SECRET")
    )
    if enabled:
        with storage.db() as db:
            repo.install(db)
    return enabled


def fingerprint(*fields):
    return hmac.new(
        os.environ["RADAR_MEMBER_SECRET"].encode(), ":".join(fields).encode(), "sha256"
    ).hexdigest()


def valid_url(value):
    if not isinstance(value, str) or len(value) > 8192 or "\x00" in value:
        return False
    try:
        parts = urlsplit(value)
        return bool(parts.scheme in ("http", "https") and parts.hostname)
    except ValueError:
        return False


def snapshot(row):
    # Keep older events that have left the public feed. Never fetch submitted URLs.
    if not isinstance(row, dict) or not valid_url(row.get("url")):
        raise ValueError
    data = {
        k: row[k]
        for k in (
            "url",
            "title",
            "text",
            "organizer",
            "venue",
            "date",
            "time",
            "start",
            "end",
            "kaggleEntryDeadline",
            "registrationDeadline",
            "lastSuccess",
            "linkChecked",
            "via",
            "mergeMethod",
            "change",
        )
        if isinstance(row.get(k), str)
    }
    if isinstance(row.get("eventId"), str) and re.fullmatch(r"evt_[a-f0-9]{32}", row["eventId"]):
        data["eventId"] = row["eventId"]
    if row.get("signupStatus") in ("deadline", "ended", "stale", "unknown"):
        data["signupStatus"] = row["signupStatus"]
    data.setdefault("text", data.get("title", ""))
    if row.get("date"):
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", data.get("date", "")):
            raise ValueError
    for k in ("ended", "stale", "signupStale"):
        data[k] = row.get(k) is True
    if valid_url(row.get("registration")):
        data["registration"] = row["registration"]
    for k in ("sources", "signupSources", "registrations"):
        links = row.get(k)
        if isinstance(links, list) and links:
            data[k] = [
                {
                    key: link[key]
                    for key in ("url", "name", "checked", "stale")
                    if isinstance(link.get(key), str)
                    or (key == "stale" and link.get(key) is True)
                }
                for link in links
                if isinstance(link, dict) and valid_url(link.get("url"))
            ]
    tags = row.get("tags")
    if not isinstance(tags, dict):
        raise ValueError
    data["tags"] = {}
    for k in FILTER_LABELS:
        values = tags.get(k, [])
        if not isinstance(values, list) or not all(isinstance(v, str) for v in values):
            raise ValueError
        if k != "format" or values:
            data["tags"][k] = values
    data["evidence"] = (
        {k: v for k, v in (row.get("evidence") or {}).items() if isinstance(v, str)}
        if isinstance(row.get("evidence"), dict)
        else {}
    )
    for k in ("variants", "reasons"):
        if isinstance(row.get(k), list):
            data[k] = [v for v in row[k] if isinstance(v, str)]
    if type(row.get("priority")) is int:
        data["priority"] = row["priority"]
    return data


def aliases(item):
    return {item["url"], item.get("registration", item["url"])} | {
        link["url"]
        for key in ("sources", "signupSources", "registrations")
        for link in item.get(key, [])
    }


def merge(rows, additions, remove):
    # Collapse transitive aliases, including a new listing combining old sources.
    result = {}
    owner = {}
    for index, item in enumerate(rows + additions):
        urls = aliases(item)
        if urls & remove:
            continue
        if item.get("eventId"):
            urls.add(item["eventId"])
        previous = {owner[url] for url in urls if url in owner}
        for key in previous:
            urls.update(result.pop(key)[1])
        result[index] = (item, urls)
        for url in urls:
            owner[url] = index
    return [item for item, _ in result.values()]


def send(storage, phone, address, bridge):
    if not isinstance(phone, str) or not re.fullmatch("1[3-9][0-9]{9}", phone):
        return dict(error="请输入正确的 11 位手机号。"), 400
    account = account_id(phone)
    client = fingerprint("ip", address)
    challenge = secrets.token_hex(16)
    with storage.db() as db:
        stamp, quota = repo.sms_quota(db, client, account)
        if quota["latest"] and stamp - quota["latest"] < timedelta(seconds=60):
            wait = 60 - int((stamp - quota["latest"]).total_seconds())
            return dict(error=f"请在 {wait} 秒后重新获取验证码。"), 429
        if quota["phone"] >= 6 or quota["ip"] >= 30 or quota["total"] >= 300:
            return dict(error="验证码请求次数已达上限，请稍后再试。"), 429
        repo.reserve_sms(db, challenge, account, client, stamp)
    code = f"{secrets.randbelow(1000000):06d}"
    try:
        result = bridge("member-send", code, phone)
    except OSError:
        result = "ERROR"
    if result != "PASS":
        return dict(
            error="短信未能发送，请稍后再试。"
        ), 429 if result == "LIMIT" else 503
    with storage.db() as db:
        repo.activate_sms(db, challenge, fingerprint("code", challenge, code))
    return None


def payload(db, session, token_id, data=None, client_version=None):
    change = data is not None
    account = session["account"]
    scope = fingerprint("session", token_id)
    if change and data.get("scope") != scope:
        return dict(error="登录账号已变化，请刷新页面。"), 409
    current = repo.account_version(db, account, change)
    revision = current["revision"]
    role = current["role"]
    version = f"{scope}.{role}.{revision}"
    if not change and client_version == version:
        return dict(unchanged=True)
    rows = repo.bookmarks(db, account)
    if change:
        add = data.get("add", [])
        import_id = data.get("importId")
        local = data.get("local", [])
        if import_id is not None and not (
            isinstance(import_id, str)
            and re.fullmatch("[0-9a-f-]{36}", import_id)
            and isinstance(local, list)
            and local
        ):
            return dict(error="本机收藏格式无效。"), 400
        remove = data.get("remove", [])
        if (
            not isinstance(add, list)
            or not isinstance(remove, list)
            or not all(map(valid_url, remove))
        ):
            return dict(error="收藏格式无效，请刷新后重试。"), 400
        try:
            # The session row is locked. A concurrent edit can finish the
            # import first, and a lost response must not resurrect removals.
            importing = import_id and import_id != session["last_import"]
            if importing:
                rows = merge(rows, [snapshot(item) for item in local], set())
            rows = merge(rows, [snapshot(item) for item in add], set(remove))
            encoded = json.dumps(rows, ensure_ascii=False, allow_nan=False)
            if "\\u0000" in encoded or len(encoded.encode()) > 12 * 1024 * 1024:
                raise ValueError
        except (ValueError, TypeError):
            return dict(error="收藏内容无效或过多，未能同步。请检查后重试。"), 400
        if importing:
            repo.remember_import(db, import_id, token_id)
        if importing or add or remove:
            repo.update_bookmarks(db, encoded, account)
            version = f"{scope}.{role}.{revision + 1}"
    return dict(
        authenticated=True,
        role=role,
        suffix=session["suffix"],
        scope=scope,
        version=version,
        items=rows,
        importId=import_id if change else None,
    )


def login_response(db, account, suffix, token, lifetime, defer):
    if defer:
        role = repo.role(db, account)
        response = dict(
            authenticated=True,
            role=role,
            suffix=suffix,
            scope=fingerprint("session", digest(token)),
        )
    else:
        response = payload(db, dict(account=account, suffix=suffix), digest(token))
    return response, token, lifetime


def login(storage, data, browser, previous):
    previous_id = digest(previous or "")
    defer = data.get("deferFavorites") is True
    phone, code = data.get("phone"), data.get("code")
    if not (
        isinstance(phone, str)
        and re.fullmatch("1[3-9][0-9]{9}", phone)
        and isinstance(code, str)
        and re.fullmatch("[0-9]{6}", code)
    ):
        return None
    account = account_id(phone)
    with storage.db() as db:
        challenge = repo.latest_challenge(db, account)
        stamp = now()
        if (
            not challenge
            or challenge["attempts"] >= 5
            or stamp - challenge["sent"] >= timedelta(minutes=5)
        ):
            return None
        # An interrupted response can be delivered again only to the original
        # browser and submission. Never create another session for a used code.
        attempt = data.get("attempt")
        token = None
        if (
            re.fullmatch("[A-Za-z0-9_-]{43}", browser)
            and isinstance(attempt, str)
            and re.fullmatch("[a-f0-9]{32}", attempt)
        ):
            key = fingerprint("login", challenge["id"], browser, attempt, code)
            token = base64.urlsafe_b64encode(bytes.fromhex(key)).decode().rstrip("=")
        if not challenge["proof"]:
            if token:
                existing = repo.active_session(db, digest(token), account, stamp)
                if existing and (previous is None or previous_id == digest(token)):
                    return login_response(
                        db,
                        account,
                        phone[-4:],
                        token,
                        existing["expires"] - stamp,
                        defer,
                    )
            return None
        if not hmac.compare_digest(
            challenge["proof"], fingerprint("code", challenge["id"], code)
        ):
            repo.failed_attempt(db, challenge)
            return None
        repo.consume_challenge(db, challenge, previous_id, stamp, account, phone[-4:])
        token = token or secrets.token_urlsafe(32)
        repo.create_session(db, digest(token), account, phone[-4:], stamp + LIFETIME)
        return login_response(db, account, phone[-4:], token, LIFETIME, defer)


def favorites(storage, token_id, data, client_version):
    with storage.db() as db:
        session = repo.read_session(db, token_id, data is not None)
        if session:
            return payload(db, session, token_id, data, client_version)
    return None


def logout(storage, token_id, scope, check_scope):
    if check_scope and scope != fingerprint("session", token_id):
        return False
    with storage.db() as db:
        repo.logout(db, token_id)
    return True
