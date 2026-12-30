"""Run against an isolated PostgreSQL schema. SMS delivery is stubbed at the socket."""

import os
import secrets
import uuid
from unittest import TestCase, skipUnless
from unittest.mock import patch

from scripts import admin_auth, members
from scripts.webapp import create_app

ORIGIN = "https://localhost"
ADMIN = "13900000001"
USER = "13900000002"
OTHER = "13900000003"


@skipUnless(os.getenv("RADAR_TEST_PG"), "Requires PostgreSQL")
class AccountTests(TestCase):
    def setUp(self):
        import psycopg
        from psycopg.conninfo import make_conninfo

        schema = "account_test_" + uuid.uuid4().hex
        db = psycopg.connect(os.environ["RADAR_TEST_PG"], autocommit=True)
        self.addCleanup(db.close)
        db.execute("CREATE SCHEMA " + schema)
        self.addCleanup(db.execute, "DROP SCHEMA " + schema + " CASCADE")
        db.execute("SET search_path TO " + schema)
        self.db = db
        env = patch.dict(
            os.environ,
            RADAR_DATABASE_URL=make_conninfo(
                os.environ["RADAR_TEST_PG"], options="-csearch_path=" + schema
            ),
            RADAR_ORIGIN=ORIGIN,
            RADAR_PHONE_SECRET=secrets.token_hex(),
            RADAR_MEMBER_SECRET=secrets.token_hex(),
        )
        env.start()
        self.addCleanup(env.stop)
        os.environ["RADAR_PHONE_DIGEST"] = admin_auth.account_id(ADMIN)
        self.app = create_app(scheduler=False)
        self.app.testing = True
        self.a = self.app.test_client()
        self.b = self.app.test_client()
        sms = patch("scripts.members.bridge", return_value="PASS")
        self.sms = sms.start()
        self.addCleanup(sms.stop)

    def post(self, c, path, **data):
        return c.post(
            "/api/" + path, base_url=ORIGIN, json=data, headers={"Origin": ORIGIN}
        )

    def get(self, c, path="member/session"):
        return c.get("/api/" + path, base_url=ORIGIN)

    def login(self, c, phone=USER):
        self.assertEqual(self.post(c, "member/send", phone=phone).status_code, 200)
        task, code, to = self.sms.call_args.args
        self.assertEqual((task, to), ("member-send", phone))
        response = self.post(c, "member/login", phone=phone, code=code, role="admin")
        self.assertTrue(response.json["authenticated"])
        self.assertNotIn(phone, response.text)
        self.assertIn("HttpOnly", response.headers["Set-Cookie"])
        return response.json["scope"]

    def test_union_sync_logout_and_isolation(self):
        sa = self.login(self.a)
        row = dict(
            url="https://example.org/event",
            tags={},
            sources=[dict(url="https://example.org/alias")],
        )
        other = dict(url="https://example.org/other", tags={})

        def save(c, scope, **changes):
            return self.post(c, "member/favorites", scope=scope, **changes)

        save(self.a, sa, add=[row])
        self.db.execute("UPDATE member_sms SET sent=sent-interval '61 seconds'")
        sb = self.login(self.b)
        self.assertEqual(len(self.get(self.b).json["items"]), 1)
        self.assertEqual(len(save(self.b, sb, add=[row, other]).json["items"]), 2)
        self.assertEqual(len(self.get(self.a).json["items"]), 2)
        self.assertEqual(save(self.b, sa, remove=[other["url"]]).status_code, 409)
        save(self.a, sa, remove=[row["sources"][0]["url"]])
        self.assertEqual(self.get(self.b).json["items"][0]["url"], other["url"])
        self.assertEqual(
            save(
                self.b, sb, add=[dict(url="javascript:alert(1)", tags={})]
            ).status_code,
            400,
        )
        self.assertEqual(self.post(self.a, "member/logout", scope=sa).status_code, 200)
        self.assertFalse(self.get(self.a).json["authenticated"])
        self.assertEqual(save(self.a, sa, add=[row]).status_code, 401)
        self.login(self.a, OTHER)
        self.assertEqual(self.get(self.a).json["items"], [])
        self.assertEqual(len(self.get(self.b).json["items"]), 1)
        self.db.execute("UPDATE member_sessions SET expires=now() - interval '1 day'")
        self.assertFalse(self.get(self.b).json["authenticated"])

    def test_roles(self):
        self.login(self.a)
        self.assertEqual(self.get(self.a, "admin/stats").status_code, 401)
        self.assertEqual(self.post(self.a, "timer", enabled=True).status_code, 403)
        self.assertFalse(self.get(self.a, "admin/session").json["authenticated"])
        self.assertEqual(
            self.db.execute(
                "SELECT role FROM radar_accounts WHERE id=%s",
                (admin_auth.account_id(USER),),
            ).fetchone()[0],
            "user",
        )
        self.assertEqual(self.get(self.a, "admin/registrations").status_code, 401)
        self.assertEqual(self.get(self.a).json["role"], "user")
        scope = self.login(self.b, ADMIN)
        self.assertTrue(self.get(self.b, "admin/session").json["authenticated"])
        for path in ("state?view=history", "state?view=health", "state?view=history&offset=1",
                     "state?offset=1", "state?run=1"):
            self.assertEqual(self.get(self.a, path).status_code, 401)
            self.assertEqual(self.get(self.b, path).status_code, 200)
        self.assertEqual(self.get(self.b).json["role"], "admin")
        result = self.get(self.b, "admin/registrations")
        self.assertEqual(result.status_code, 200)
        self.assertNotIn(USER, result.text)
        self.assertNotIn(ADMIN, result.text)
        self.assertNotIn("bookmarks", result.text)
        data = result.json
        self.assertEqual((data["total"], data["today"]), (2, 2))
        self.assertEqual(
            [(r["role"], r["suffix"]) for r in data["items"]],
            [("admin", ADMIN[-4:]), ("user", USER[-4:])],
        )
        self.assertEqual(
            self.get(self.b, "admin/registrations?offset=2").json["items"], []
        )
        self.assertEqual(
            self.get(self.b, "admin/registrations?offset=-1").status_code, 400
        )
        self.db.execute("UPDATE radar_accounts SET role='user'")
        self.assertEqual(self.get(self.b, "state?view=history").status_code, 401)
        self.assertFalse(self.get(self.b, "admin/session").json["authenticated"])
        self.post(self.b, "member/logout", scope=scope)
        self.assertFalse(self.get(self.b).json["authenticated"])

    def test_registration_count_uses_first_login(self):
        self.login(self.a, USER)
        self.db.execute(
            "UPDATE radar_accounts SET registered_at=registered_at-interval '1 day'"
        )
        self.db.execute("UPDATE member_sms SET sent=sent-interval '2 minutes'")
        self.login(self.b, USER)
        self.login(self.a, ADMIN)
        data = self.get(self.a, "admin/registrations").json
        self.assertEqual((data["total"], data["today"]), (2, 1))

    def test_admin_logout_ends_shared_session(self):
        self.login(self.a, ADMIN)
        self.assertEqual(self.post(self.a, "admin/logout").status_code, 200)
        self.assertFalse(self.get(self.a).json["authenticated"])
        self.assertFalse(self.get(self.a, "admin/session").json["authenticated"])
        self.assertEqual(self.get(self.a, "admin/registrations").status_code, 401)

    def test_deferred_login_and_retry_after_concurrent_removal(self):
        self.post(self.a, "member/send", phone=USER)
        response = self.post(
            self.a,
            "member/login",
            phone=USER,
            code=self.sms.call_args.args[1],
            deferFavorites=True,
        )
        self.assertNotIn("items", response.json)
        scope = response.json["scope"]
        self.assertEqual(self.get(self.a).json["scope"], scope)
        item = dict(url="https://example.org/saved", tags={})
        other = dict(url="https://example.org/new", tags={})
        job = dict(scope=scope, importId=str(uuid.uuid4()), local=[item])
        self.assertEqual(self.post(self.b, "member/favorites", **job).status_code, 401)
        self.login(self.b, OTHER)
        self.assertEqual(self.post(self.b, "member/favorites", **job).status_code, 409)
        self.assertEqual(self.get(self.b).json["items"], [])
        self.assertEqual(
            self.post(self.a, "member/favorites", **job).json["importId"],
            job["importId"],
        )
        edit = self.post(
            self.a, "member/favorites", **job, remove=[item["url"]], add=[other]
        ).json
        retry = self.post(self.a, "member/favorites", **job).json
        self.assertEqual(edit["version"], retry["version"])
        self.assertEqual([x["url"] for x in retry["items"]], [other["url"]])

    def test_lost_login_response_recovers_only_original_session(self):
        self.post(self.a, "member/send", phone=USER)
        body = dict(
            phone=USER, code=self.sms.call_args.args[1], attempt=uuid.uuid4().hex
        )
        first = self.post(self.a, "member/login", **body)
        self.assertEqual(first.status_code, 200)
        self.a.delete_cookie(admin_auth.COOKIE, domain="localhost")
        self.assertFalse(self.get(self.a).json["authenticated"])
        self.assertEqual(self.post(self.b, "member/login", **body).status_code, 403)
        for change in [
            dict(attempt=uuid.uuid4().hex),
            dict(code="123456" if body["code"] != "123456" else "654321"),
        ]:
            self.assertEqual(
                self.post(self.a, "member/login", **(body | change)).status_code, 403
            )
        retry = self.post(self.a, "member/login", **body)
        self.assertEqual(first.json, retry.json)
        self.assertTrue(self.get(self.a).json["authenticated"])
        self.assertEqual(
            self.db.execute("SELECT count(*) FROM member_sessions").fetchone()[0], 1
        )
        self.post(self.a, "member/logout", scope=retry.json["scope"])
        self.assertEqual(self.post(self.a, "member/login", **body).status_code, 403)

    def test_expiry_limits_and_replay(self):
        self.assertEqual(
            self.a.post(
                "/api/member/send",
                base_url=ORIGIN,
                json=dict(phone=USER),
                headers={"Origin": "https://elsewhere.example"},
            ).status_code,
            403,
        )
        self.assertEqual(self.post(self.a, "member/send", phone=USER).status_code, 200)
        self.assertEqual(self.post(self.a, "member/send", phone=USER).status_code, 429)
        code = self.sms.call_args.args[1]
        wrong = "111111" if code != "111111" else "222222"
        for _ in range(5):
            self.assertEqual(
                self.post(self.a, "member/login", phone=USER, code=wrong).status_code,
                403,
            )
        self.assertEqual(
            self.post(self.a, "member/login", phone=USER, code=code).status_code, 403
        )
        self.login(self.a, OTHER)
        self.assertEqual(
            self.post(
                self.b, "member/login", phone=OTHER, code=self.sms.call_args.args[1]
            ).status_code,
            403,
        )
        self.post(self.b, "member/send", phone=ADMIN)
        self.db.execute("UPDATE member_sms SET sent=sent-interval '6 minutes'")
        self.assertEqual(
            self.post(
                self.b, "member/login", phone=ADMIN, code=self.sms.call_args.args[1]
            ).status_code,
            403,
        )
