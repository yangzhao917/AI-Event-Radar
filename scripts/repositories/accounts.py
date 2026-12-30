SCHEMA = """
CREATE TABLE IF NOT EXISTS radar_accounts (
 id text PRIMARY KEY, role text NOT NULL DEFAULT 'user' CHECK(role IN ('user','admin')),
 revision bigint NOT NULL DEFAULT 0, bookmarks jsonb NOT NULL DEFAULT '[]'
);
ALTER TABLE radar_accounts ADD COLUMN IF NOT EXISTS registered_at timestamp;
ALTER TABLE radar_accounts ADD COLUMN IF NOT EXISTS phone_suffix text;
CREATE INDEX IF NOT EXISTS radar_registered ON radar_accounts(registered_at DESC);
"""


def is_admin(db, token_id, stamp, admin):
    return bool(
        db.execute(
            """SELECT 1 FROM member_sessions s JOIN radar_accounts a ON s.account=a.id
               WHERE s.id=%s AND s.expires>%s AND a.role='admin' AND a.id=%s""",
            (token_id, stamp, admin),
        ).fetchone()
    )


def install(db, admin, grant):
    db.execute(SCHEMA)
    db.execute(
        "UPDATE radar_accounts SET role='user' WHERE role='admin' AND id<>%s",
        (admin,),
    )
    if grant:
        db.execute(
            """INSERT INTO radar_accounts(id,role) VALUES(%s,'admin')
                      ON CONFLICT(id) DO UPDATE SET role='admin'""",
            (admin,),
        )


def registrations(db, offset, today):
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
