"""Admin reporting and anonymous event tracking."""

from .. import admin_auth, analytics


class Reports:
    def __init__(self, storage):
        self.storage = storage

    def registrations(self, offset):
        with self.storage.db() as db:
            return admin_auth.registrations(db, offset)

    def statistics(self, period):
        if period not in ("today", "yesterday", "week", "month"):
            raise ValueError
        with self.storage.db() as db:
            return analytics.report(db, period)

    def track(self, data, address, agent):
        if self.storage.dsn:
            with self.storage.db() as db:
                analytics.action(db, data, address, agent)
