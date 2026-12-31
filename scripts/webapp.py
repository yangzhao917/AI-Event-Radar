"""Gunicorn composition root and local CLI."""

import argparse
import json
import os
import threading
from pathlib import Path

from flask import Flask

from . import admin_auth, analytics, members
from .controllers import admin, collection, events, pages, security
from .conversation import plan_search
from .services.admin import Reports
from .services.radar import Radar as Radar
from .services.radar import now as now

WEB = Path(__file__).resolve().parents[1] / "web"
HOME = Path.home() / "Library/Application Support/AI-Event-Radar"


def create_app(folder=None, seed=None, scheduler=True):
    if os.getenv("RADAR_REQUIRE_POSTGRES") == "1" and not os.getenv(
        "RADAR_DATABASE_URL"
    ):
        raise RuntimeError("生产环境必须配置 RADAR_DATABASE_URL 使用 PostgreSQL")
    app = Flask(__name__, static_folder=None)
    app.config["MAX_CONTENT_LENGTH"] = 16384
    radar = Radar(folder or Path(os.getenv("RADAR_DATA", HOME)))
    if seed and not radar.state()["history"]:
        radar.save(json.loads(seed.read_text(encoding="utf8")), "导入")

    security.install(app)
    pages.register(app, WEB)
    events.register(app, radar, lambda *args, **kw: plan_search(*args, **kw))
    collection.register(app, radar)
    admin.register(app, radar, Reports(radar))
    admin_auth.register(app, radar)
    members.register(app, radar)
    if radar.dsn:
        analytics.install(radar)
        if scheduler:
            threading.Thread(
                target=analytics.worker, args=(radar,), daemon=True
            ).start()

    if scheduler:
        threading.Thread(target=radar.tick, daemon=True).start()
    return app


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--port", type=int, default=8765)
    cli.add_argument("--data", type=Path, default=HOME)
    cli.add_argument("--seed", type=Path)
    args = cli.parse_args()
    create_app(args.data, args.seed).run(host="127.0.0.1", port=args.port)
