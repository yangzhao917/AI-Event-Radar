"""One phone session for bookmarks and role-gated administration."""

import base64
import hmac
import json
import os
import re
import secrets
from datetime import timedelta
from urllib.parse import urlsplit

from flask import Blueprint, jsonify, request

from .admin_auth import (
    account_id,
    bridge,
    digest,
    same_origin,
    COOKIE,
)
from .analytics import now
from .event_filters import FILTER_LABELS

LOGIN_BROWSER = "__Host-radar-login"
LIFETIME = timedelta(days=30)
SCHEMA = """
CREATE TABLE IF NOT EXISTS member_sms (
    id text PRIMARY KEY, account text NOT NULL, client text NOT NULL,
    sent timestamp NOT NULL, proof text, attempts int NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS member_sms_sent ON member_sms(sent);
CREATE TABLE IF NOT EXISTS member_sessions (
    id text PRIMARY KEY, account text NOT NULL REFERENCES radar_accounts(id),
    suffix text NOT NULL, expires timestamp NOT NULL
);
ALTER TABLE member_sessions ADD COLUMN IF NOT EXISTS last_import text;
"""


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
        previous = {owner[url] for url in urls if url in owner}
        for key in previous:
            urls.update(result.pop(key)[1])
        result[index] = (item, urls)
        for url in urls:
            owner[url] = index
    return [item for item, _ in result.values()]


def session_id():
    return digest(request.cookies.get(COOKIE, ""))


def register(app, storage):
    api = Blueprint("member", __name__, url_prefix="/api/member")
    enabled = bool(
        storage.dsn
        and os.getenv("RADAR_MEMBER_SECRET")
        and os.getenv("RADAR_PHONE_SECRET")
    )
    if enabled:
        with storage.db() as db:
            db.execute(SCHEMA)
            # Recover first login for accounts created before registration tracking.
            db.execute("""UPDATE radar_accounts a SET registered_at=s.created,phone_suffix=s.suffix
                FROM (SELECT account, min(expires)-interval '30 days' AS created,
                             min(suffix) AS suffix FROM member_sessions GROUP BY account) s
                WHERE s.account=a.id AND a.registered_at IS NULL""")

    @api.before_request
    def protect():
        if request.method == "POST":
            same_origin()
            if not enabled:
                return jsonify(error="暂时无法登录，仍可在本机收藏。"), 503

    @api.post("/send")
    def send():
        phone = request.json.get("phone")
        if not isinstance(phone, str) or not re.fullmatch("1[3-9][0-9]{9}", phone):
            return jsonify(error="请输入正确的 11 位手机号。"), 400
        account = account_id(phone)
        client = fingerprint(
            "ip", request.headers.get("X-Real-IP") or request.remote_addr or ""
        )
        challenge = secrets.token_hex(16)
        with storage.db() as db:
            # Reserve quota before contacting the provider, including failed sends.
            db.execute("SELECT pg_advisory_xact_lock(743026154)")
            stamp = now()
            db.execute(
                "DELETE FROM member_sms WHERE sent<=%s", (stamp - timedelta(days=1),)
            )
            quota = db.execute(
                """
                SELECT count(*) AS total, count(*) FILTER (WHERE client=%s) AS ip,
                    count(*) FILTER (WHERE account=%s) AS phone,
                    max(sent) FILTER (WHERE account=%s) AS latest
                FROM member_sms""",
                (client, account, account),
            ).fetchone()
            if quota["latest"] and stamp - quota["latest"] < timedelta(seconds=60):
                wait = 60 - int((stamp - quota["latest"]).total_seconds())
                return jsonify(error=f"请在 {wait} 秒后重新获取验证码。"), 429
            if quota["phone"] >= 6 or quota["ip"] >= 30 or quota["total"] >= 300:
                return jsonify(error="验证码请求次数已达上限，请稍后再试。"), 429
            db.execute("UPDATE member_sms SET proof=NULL WHERE account=%s", (account,))
            db.execute(
                "INSERT INTO member_sms(id,account,client,sent) VALUES (%s,%s,%s,%s)",
                (challenge, account, client, stamp),
            )
        code = f"{secrets.randbelow(1000000):06d}"
        try:
            result = bridge("member-send", code, phone)
        except OSError:
            result = "ERROR"
        if result != "PASS":
            return jsonify(
                error="短信未能发送，请稍后再试。"
            ), 429 if result == "LIMIT" else 503
        with storage.db() as db:
            db.execute(
                "UPDATE member_sms SET proof=%s WHERE id=%s",
                (fingerprint("code", challenge, code), challenge),
            )
        response = jsonify(ok=True)
        response.set_cookie(
            LOGIN_BROWSER,
            secrets.token_urlsafe(32),
            secure=True,
            httponly=True,
            samesite="Strict",
            max_age=300,
        )
        return response

    def read_session(db, lock=False):
        return db.execute(
            "SELECT account, suffix, last_import FROM member_sessions WHERE id=%s AND expires>%s"
            + (" FOR UPDATE" if lock else ""),
            (session_id(), now()),
        ).fetchone()

    def payload(db, session, token_id, change=False):
        account = session["account"]
        scope = fingerprint("session", token_id)
        if change and request.json.get("scope") != scope:
            return jsonify(error="登录账号已变化，请刷新页面。"), 409
        current = db.execute(
            "SELECT revision,role FROM radar_accounts WHERE id=%s"
            + (" FOR UPDATE" if change else ""),
            (account,),
        ).fetchone()
        revision = current["revision"]
        role = current["role"]
        version = f"{scope}.{role}.{revision}"
        if not change and request.headers.get("X-Favorites-Version") == version:
            return jsonify(unchanged=True)
        rows = db.execute(
            "SELECT bookmarks FROM radar_accounts WHERE id=%s", (account,)
        ).fetchone()["bookmarks"]
        if change:
            add = request.json.get("add", [])
            import_id = request.json.get("importId")
            local = request.json.get("local", [])
            if import_id is not None and not (
                isinstance(import_id, str)
                and re.fullmatch("[0-9a-f-]{36}", import_id)
                and isinstance(local, list)
                and local
            ):
                return jsonify(error="本机收藏格式无效。"), 400
            remove = request.json.get("remove", [])
            if (
                not isinstance(add, list)
                or not isinstance(remove, list)
                or not all(map(valid_url, remove))
            ):
                return jsonify(error="收藏格式无效，请刷新后重试。"), 400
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
                return jsonify(
                    error="收藏内容无效或过多，未能同步。请检查后重试。"
                ), 400
            if importing:
                db.execute(
                    "UPDATE member_sessions SET last_import=%s WHERE id=%s",
                    (import_id, token_id),
                )
            if importing or add or remove:
                db.execute(
                    "UPDATE radar_accounts SET bookmarks=%s::jsonb,revision=revision+1 WHERE id=%s",
                    (encoded, account),
                )
                version = f"{scope}.{role}.{revision + 1}"
        return jsonify(
            authenticated=True,
            role=role,
            suffix=session["suffix"],
            scope=scope,
            version=version,
            items=rows,
            importId=import_id if change else None,
        )

    def login_response(db, account, suffix, token, lifetime):
        if request.json.get("deferFavorites") is True:
            role = db.execute(
                "SELECT role FROM radar_accounts WHERE id=%s", (account,)
            ).fetchone()["role"]
            response = jsonify(
                authenticated=True,
                role=role,
                suffix=suffix,
                scope=fingerprint("session", digest(token)),
            )
        else:
            response = payload(db, dict(account=account, suffix=suffix), digest(token))
        response.set_cookie(
            COOKIE, token, secure=True, httponly=True, samesite="Lax", max_age=lifetime
        )
        return response

    @api.post("/login")
    def login():
        phone, code = request.json.get("phone"), request.json.get("code")
        invalid = jsonify(error="验证码有误或已过期，请重新获取。"), 403
        if not (
            isinstance(phone, str)
            and re.fullmatch("1[3-9][0-9]{9}", phone)
            and isinstance(code, str)
            and re.fullmatch("[0-9]{6}", code)
        ):
            return invalid
        account = account_id(phone)
        with storage.db() as db:
            challenge = db.execute(
                """
                SELECT * FROM member_sms WHERE account=%s ORDER BY sent DESC LIMIT 1 FOR UPDATE
            """,
                (account,),
            ).fetchone()
            stamp = now()
            if (
                not challenge
                or challenge["attempts"] >= 5
                or stamp - challenge["sent"] >= timedelta(minutes=5)
            ):
                return invalid
            # An interrupted response can be delivered again only to the original
            # browser and submission. Never create another session for a used code.
            browser = request.cookies.get(LOGIN_BROWSER, "")
            attempt = request.json.get("attempt")
            token = None
            if (
                re.fullmatch("[A-Za-z0-9_-]{43}", browser)
                and isinstance(attempt, str)
                and re.fullmatch("[a-f0-9]{32}", attempt)
            ):
                key = fingerprint("login", challenge["id"], browser, attempt, code)
                token = (
                    base64.urlsafe_b64encode(bytes.fromhex(key)).decode().rstrip("=")
                )
            if not challenge["proof"]:
                if token:
                    existing = db.execute(
                        """SELECT expires FROM member_sessions
                           WHERE id=%s AND account=%s AND expires>%s""",
                        (digest(token), account, stamp),
                    ).fetchone()
                    if existing and (
                        COOKIE not in request.cookies or session_id() == digest(token)
                    ):
                        return login_response(
                            db, account, phone[-4:], token, existing["expires"] - stamp
                        )
                return invalid
            if not hmac.compare_digest(
                challenge["proof"], fingerprint("code", challenge["id"], code)
            ):
                db.execute(
                    "UPDATE member_sms SET attempts=attempts+1 WHERE id=%s",
                    (challenge["id"],),
                )
                return invalid
            db.execute(
                "UPDATE member_sms SET proof=NULL WHERE id=%s", (challenge["id"],)
            )
            db.execute(
                "DELETE FROM member_sessions WHERE id=%s OR expires<=%s",
                (session_id(), stamp),
            )
            db.execute(
                """INSERT INTO radar_accounts(id,registered_at,phone_suffix) VALUES (%s,%s,%s)
                ON CONFLICT(id) DO UPDATE SET
                registered_at=coalesce(radar_accounts.registered_at, excluded.registered_at),
                phone_suffix=excluded.phone_suffix""",
                (account, stamp, phone[-4:]),
            )
            token = token or secrets.token_urlsafe(32)
            db.execute(
                "INSERT INTO member_sessions(id,account,suffix,expires) VALUES (%s,%s,%s,%s)",
                (digest(token), account, phone[-4:], stamp + LIFETIME),
            )
            return login_response(db, account, phone[-4:], token, LIFETIME)

    @api.get("/session")
    @api.post("/favorites")
    def favorites():
        change = request.method == "POST"
        if enabled and COOKIE in request.cookies:
            with storage.db() as db:
                session = read_session(db, change)
                if session:
                    return payload(db, session, session_id(), change)
        if change:
            return jsonify(error="登录已过期，请重新登录。"), 401
        return jsonify(authenticated=False, enabled=enabled)

    @app.post("/api/admin/logout")
    @api.post("/logout")
    def logout():
        same_origin()
        if not enabled:
            return jsonify(error="登录服务未启用"), 503
        with storage.db() as db:
            if request.path == "/api/member/logout" and request.json.get(
                "scope"
            ) != fingerprint("session", session_id()):
                return jsonify(error="账号已变化，请刷新页面。"), 409
            db.execute("DELETE FROM member_sessions WHERE id=%s", (session_id(),))
        response = jsonify(authenticated=False, enabled=True)
        response.delete_cookie(
            "__Host-radar-session", secure=True, httponly=True, samesite="Strict"
        )
        response.delete_cookie(
            LOGIN_BROWSER, secure=True, httponly=True, samesite="Strict"
        )
        response.delete_cookie(COOKIE, secure=True, httponly=True, samesite="Lax")
        return response

    app.register_blueprint(api)
