"""Single administrator SMS login. The isolated PNVS helper owns the SMS credentials."""

import hashlib
import hmac
import json
import os
import re
import secrets
import socket
from datetime import timedelta

from flask import abort, jsonify, request
from .analytics import now

COOKIE = "__Host-radar-session"
SCHEMA = """
CREATE TABLE IF NOT EXISTS radar_login(id int PRIMARY KEY, sent timestamp, attempts int DEFAULT 0, active boolean DEFAULT false);
INSERT INTO radar_login(id) VALUES (1) ON CONFLICT DO NOTHING;
CREATE TABLE IF NOT EXISTS radar_sms_quota(at timestamp NOT NULL);
CREATE TABLE IF NOT EXISTS radar_sessions(id text PRIMARY KEY, expires timestamp NOT NULL);
"""


def bridge(task, code=""):
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(15)
        sock.connect("/run/radar-sms.sock")
        sock.sendall(json.dumps(dict(task=task, code=code)).encode() + b"\n")
        return sock.makefile("rb").readline(32).strip().decode()


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def authorized(storage):
    token = request.cookies.get(COOKIE, "")
    if not storage.dsn or not re.fullmatch("[A-Za-z0-9_-]{43}", token):
        return False
    with storage.db() as db:
        return bool(
            db.execute(
                "SELECT 1 FROM radar_sessions WHERE id=%s AND expires>%s",
                (digest(token), now()),
            ).fetchone()
        )


def same_origin():
    if request.headers.get("Origin") != os.environ.get(
        "RADAR_ORIGIN", request.host_url.rstrip("/")
    ):
        abort(403)


def register(app, storage):
    if storage.dsn:
        with storage.db() as db:
            db.execute(SCHEMA)

    @app.post("/api/admin/logout")
    def logout():
        same_origin()
        if storage.dsn:
            with storage.db() as db:
                db.execute(
                    "DELETE FROM radar_sessions WHERE id=%s",
                    (digest(request.cookies.get(COOKIE, "")),),
                )
        response = jsonify(ok=True)
        response.delete_cookie(COOKIE, secure=True, httponly=True, samesite="Strict")
        return response

    @app.post("/api/admin/send")
    @app.post("/api/admin/login")
    def login():
        same_origin()
        phone = request.json.get("phone")
        code = request.json.get("code")
        send = request.path.endswith("/send")
        generic = (jsonify(error="手机号或验证码无效，请重试"), 403)
        if (
            not storage.dsn
            or not isinstance(phone, str)
            or not re.fullmatch(r"1[3-9][0-9]{9}", phone)
        ):
            return generic
        if not send and (
            not isinstance(code, str) or not re.fullmatch("[0-9]{6}", code)
        ):
            return generic
        expected = os.environ.get("RADAR_PHONE_DIGEST", "")
        secret = os.environ.get("RADAR_PHONE_SECRET", "")
        if not secret or not hmac.compare_digest(
            expected, hmac.new(secret.encode(), phone.encode(), "sha256").hexdigest()
        ):
            return (jsonify(ok=True), 200) if send else generic
        with storage.db() as db:
            state = db.execute(
                "SELECT * FROM radar_login WHERE id=1 FOR UPDATE"
            ).fetchone()
            stamp = now()
            if send:
                db.execute(
                    "DELETE FROM radar_sms_quota WHERE at<%s",
                    (stamp - timedelta(days=1),),
                )
                if state["sent"] and stamp - state["sent"] < timedelta(seconds=60):
                    remaining = 60 - int((stamp - state["sent"]).total_seconds())
                    return jsonify(
                        error=(
                            "请直接输入已收到的验证码并登录。"
                            if state["active"]
                            else ""
                        )
                        + f"{remaining} 秒后可重新发送。",
                        retryAfter=remaining,
                    ), 429
                if (
                    db.execute("SELECT count(*) AS n FROM radar_sms_quota").fetchone()[
                        "n"
                    ]
                    >= 6
                ):
                    return jsonify(error="过去 24 小时内已请求 6 次，请稍后再试"), 429
                db.execute("INSERT INTO radar_sms_quota VALUES (%s)", (stamp,))
                db.execute(
                    "UPDATE radar_login SET sent=%s,attempts=0,active=false WHERE id=1",
                    (stamp,),
                )
            else:
                if (
                    not state["active"]
                    or state["attempts"] >= 5
                    or stamp - state["sent"] >= timedelta(minutes=5)
                ):
                    return generic
                db.execute("UPDATE radar_login SET attempts=attempts+1 WHERE id=1")
            try:
                result = bridge("send" if send else "verify", code or "")
            except OSError:
                result = "ERROR"
            if result == "LIMIT":
                return jsonify(error="验证码请求频繁，请稍后再试"), 429
            if result == "FAIL":
                return generic
            if result != "PASS":
                return jsonify(error="短信服务暂时不可用，请稍后重试"), 503
            if send:
                db.execute("UPDATE radar_login SET active=true WHERE id=1")
                return jsonify(ok=True)
            db.execute("UPDATE radar_login SET active=false WHERE id=1")
            db.execute("DELETE FROM radar_sessions WHERE expires<=%s", (stamp,))
            token = secrets.token_urlsafe(32)
            db.execute(
                "INSERT INTO radar_sessions VALUES (%s,%s)",
                (digest(token), stamp + timedelta(hours=12)),
            )
        response = jsonify(ok=True)
        response.set_cookie(
            COOKIE, token, max_age=43200, secure=True, httponly=True, samesite="Strict"
        )
        return response
