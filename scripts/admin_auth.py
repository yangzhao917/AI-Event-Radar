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
from .repositories import accounts
from .repositories.accounts import SCHEMA as SCHEMA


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
        return accounts.is_admin(
            db, digest(token), now(), os.getenv("RADAR_PHONE_DIGEST", "")
        )


def same_origin():
    if request.headers.get("Origin") != os.environ.get(
        "RADAR_ORIGIN", request.host_url.rstrip("/")
    ):
        abort(403)


def register(app, storage):
    if storage.dsn:
        with storage.db() as db:
            admin = os.getenv("RADAR_PHONE_DIGEST", "")
            accounts.install(
                db,
                admin,
                bool(
                    re.fullmatch("[a-f0-9]{64}", admin)
                    and os.getenv("RADAR_PHONE_SECRET")
                ),
            )


def registrations(db, offset):
    return accounts.registrations(db, offset, now().date())
