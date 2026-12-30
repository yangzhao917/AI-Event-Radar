import os

from flask import abort, jsonify, request

from .. import admin_auth
from ..services.radar import now


def register(app, radar):
    def manager():
        return not os.getenv("RADAR_ORIGIN") or admin_auth.authorized(radar)

    @app.post("/api/refresh")
    def refresh():
        try:
            result, status = radar.refresh(request.json.get("site"), manager)
        except ValueError:
            abort(400)
        return jsonify(result), status

    @app.post("/api/timer")
    def timer():
        if not manager():
            abort(403)
        if radar.dsn:
            admin_auth.same_origin()
        data = request.json
        try:
            radar.configure(
                data.get("enabled"),
                data.get("at"),
                now(),
                data.get("interval_minutes", 0),
            )
        except (ValueError, TypeError):
            abort(400)
        return jsonify(ok=True)
