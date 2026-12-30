from flask import abort, jsonify, request

from .. import admin_auth


def register(app, radar, reports):
    @app.get("/api/admin/session")
    def admin_session():
        return jsonify(authenticated=admin_auth.authorized(radar))

    @app.get("/api/admin/registrations")
    def registrations():
        if not admin_auth.authorized(radar):
            abort(401)
        offset = request.args.get("offset", default=0, type=int)
        if not 0 <= offset <= 10_000_000:
            abort(400)
        return jsonify(reports.registrations(offset))

    @app.get("/api/admin/stats")
    def statistics():
        if not admin_auth.authorized(radar):
            abort(401)
        period = request.args.get("period", "today")
        try:
            return jsonify(reports.statistics(period))
        except ValueError:
            abort(400)

    @app.post("/api/track")
    def track():
        admin_auth.same_origin()
        try:
            reports.track(
                request.json,
                request.headers.get("X-Real-IP", request.remote_addr),
                request.user_agent.string,
            )
        except ValueError:
            abort(400)
        return "", 204
