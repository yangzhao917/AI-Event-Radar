"""Role checks for the shared phone session. PNVS credentials stay isolated."""

import hashlib
import hmac
import json
import os
import re
import socket

from flask import abort, request
from .analytics import now

COOKIE = "__Host-radar-member"
SCHEMA = """
CREATE TABLE IF NOT EXISTS radar_accounts (
 id text PRIMARY KEY, role text NOT NULL DEFAULT 'user' CHECK(role IN ('user','admin')),
 revision bigint NOT NULL DEFAULT 0, bookmarks jsonb NOT NULL DEFAULT '[]'
);
ALTER TABLE radar_accounts ADD COLUMN IF NOT EXISTS registered_at timestamp;
ALTER TABLE radar_accounts ADD COLUMN IF NOT EXISTS phone_suffix text;
CREATE INDEX IF NOT EXISTS radar_registered ON radar_accounts(registered_at DESC);
"""


def bridge(task, code="", phone=None):
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(15)
        sock.connect("/run/radar-sms.sock")
        sock.sendall(
            json.dumps(dict(task=task, code=code, phone=phone)).encode() + b"\n"
        )
        return sock.makefile("rb").readline(32).strip().decode()


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def account_id(phone):
    # Both login surfaces identify the same account. Never accept a role from the browser.
    return hmac.new(
        os.environ["RADAR_PHONE_SECRET"].encode(), phone.encode(), "sha256"
    ).hexdigest()


def authorized(storage):
    token = request.cookies.get(COOKIE, "")
    if (
        not storage.dsn
        or not os.getenv("RADAR_MEMBER_SECRET")
        or not os.getenv("RADAR_PHONE_SECRET")
        or not re.fullmatch("[A-Za-z0-9_-]{43}", token)
    ):
        return False
    with storage.db() as db:
        return bool(
            db.execute(
                """SELECT 1 FROM member_sessions s JOIN radar_accounts a ON s.account=a.id
                   WHERE s.id=%s AND s.expires>%s AND a.role='admin' AND a.id=%s""",
                (digest(token), now(), os.getenv("RADAR_PHONE_DIGEST", "")),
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
            admin = os.getenv("RADAR_PHONE_DIGEST", "")
            db.execute(
                "UPDATE radar_accounts SET role='user' WHERE role='admin' AND id<>%s",
                (admin,),
            )
            if re.fullmatch("[a-f0-9]{64}", admin) and os.getenv("RADAR_PHONE_SECRET"):
                db.execute(
                    """INSERT INTO radar_accounts(id,role) VALUES(%s,'admin')
                              ON CONFLICT(id) DO UPDATE SET role='admin'""",
                    (admin,),
                )


def registrations(db, offset):
    today = now().date()
    counts = db.execute(
        """SELECT count(*) AS total,
          count(*) FILTER (WHERE registered_at >= %s) AS today
          FROM radar_accounts WHERE registered_at IS NOT NULL""",
        (today,),
    ).fetchone()
    rows = db.execute(
        """SELECT to_char(registered_at,'YYYY-MM-DD HH24:MI') AS registered,
                     role, phone_suffix AS suffix FROM radar_accounts
                     WHERE registered_at IS NOT NULL ORDER BY registered_at DESC,id
                     LIMIT 20 OFFSET %s""",
        (offset,),
    ).fetchall()
    return dict(
        **counts,
        items=rows,
        offset=offset,
        hasMore=offset + len(rows) < counts["total"],
    )
