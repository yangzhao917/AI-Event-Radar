"""Use the transaction supplied by the service. Keep row locks through commit."""

from datetime import timedelta

from ..analytics import now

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


def install(db):
    db.execute(SCHEMA)
    # Recover first login for accounts created before registration tracking.
    db.execute("""UPDATE radar_accounts a SET registered_at=s.created,phone_suffix=s.suffix
        FROM (SELECT account, min(expires)-interval '30 days' AS created,
                     min(suffix) AS suffix FROM member_sessions GROUP BY account) s
        WHERE s.account=a.id AND a.registered_at IS NULL""")


def sms_quota(db, client, account):
    db.execute("SELECT pg_advisory_xact_lock(743026154)")
    stamp = now()
    db.execute("DELETE FROM member_sms WHERE sent<=%s", (stamp - timedelta(days=1),))
    quota = db.execute(
        """
        SELECT count(*) AS total, count(*) FILTER (WHERE client=%s) AS ip,
            count(*) FILTER (WHERE account=%s) AS phone,
            max(sent) FILTER (WHERE account=%s) AS latest
        FROM member_sms""",
        (client, account, account),
    ).fetchone()
    return stamp, quota


def reserve_sms(db, challenge, account, client, stamp):
    db.execute("UPDATE member_sms SET proof=NULL WHERE account=%s", (account,))
    db.execute(
        "INSERT INTO member_sms(id,account,client,sent) VALUES (%s,%s,%s,%s)",
        (challenge, account, client, stamp),
    )


def activate_sms(db, challenge, proof):
    db.execute(
        "UPDATE member_sms SET proof=%s WHERE id=%s",
        (proof, challenge),
    )


def read_session(db, token_id, lock=False):
    return db.execute(
        "SELECT account, suffix, last_import FROM member_sessions WHERE id=%s AND expires>%s"
        + (" FOR UPDATE" if lock else ""),
        (token_id, now()),
    ).fetchone()


def account_version(db, account, change):
    return db.execute(
        "SELECT revision,role FROM radar_accounts WHERE id=%s"
        + (" FOR UPDATE" if change else ""),
        (account,),
    ).fetchone()


def bookmarks(db, account):
    return db.execute(
        "SELECT bookmarks FROM radar_accounts WHERE id=%s", (account,)
    ).fetchone()["bookmarks"]


def remember_import(db, import_id, token_id):
    db.execute(
        "UPDATE member_sessions SET last_import=%s WHERE id=%s",
        (import_id, token_id),
    )


def update_bookmarks(db, encoded, account):
    db.execute(
        "UPDATE radar_accounts SET bookmarks=%s::jsonb,revision=revision+1 WHERE id=%s",
        (encoded, account),
    )


def role(db, account):
    return db.execute(
        "SELECT role FROM radar_accounts WHERE id=%s", (account,)
    ).fetchone()["role"]


def latest_challenge(db, account):
    return db.execute(
        """
        SELECT * FROM member_sms WHERE account=%s ORDER BY sent DESC LIMIT 1 FOR UPDATE
    """,
        (account,),
    ).fetchone()


def active_session(db, token_id, account, stamp):
    return db.execute(
        """SELECT expires FROM member_sessions
           WHERE id=%s AND account=%s AND expires>%s""",
        (token_id, account, stamp),
    ).fetchone()


def failed_attempt(db, challenge):
    db.execute(
        "UPDATE member_sms SET attempts=attempts+1 WHERE id=%s",
        (challenge["id"],),
    )


def consume_challenge(db, challenge, previous_id, stamp, account, suffix):
    db.execute("UPDATE member_sms SET proof=NULL WHERE id=%s", (challenge["id"],))
    db.execute(
        "DELETE FROM member_sessions WHERE id=%s OR expires<=%s",
        (previous_id, stamp),
    )
    db.execute(
        """INSERT INTO radar_accounts(id,registered_at,phone_suffix) VALUES (%s,%s,%s)
        ON CONFLICT(id) DO UPDATE SET
        registered_at=coalesce(radar_accounts.registered_at, excluded.registered_at),
        phone_suffix=excluded.phone_suffix""",
        (account, stamp, suffix),
    )


def create_session(db, token_id, account, suffix, expires):
    db.execute(
        "INSERT INTO member_sessions(id,account,suffix,expires) VALUES (%s,%s,%s,%s)",
        (token_id, account, suffix, expires),
    )


def logout(db, token_id):
    db.execute("DELETE FROM member_sessions WHERE id=%s", (token_id,))
