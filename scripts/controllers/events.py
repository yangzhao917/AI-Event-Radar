import gzip

from flask import abort, jsonify, request

from .. import admin_auth
from ..conversation import InputTooLong


def register(app, radar, planner):
    @app.get("/api/state")
    def state():
        run = request.args.get("run", type=int)
        if run is not None and not 0 < run < 2**63:
            abort(400)
        offset = request.args.get("offset", default=0, type=int)
        if not 0 <= offset <= 10000000:
            abort(400)
        view = request.args.get("view", "full")
        if view not in ("full", "discover", "health", "history", "saved", "bookmarks"):
            abort(400)
        # Check before reading either the shared cache or an individual run.
        if view in ("health", "history") or run is not None or offset:
            if not admin_auth.authorized(radar):
                abort(401)
            if offset and run is None and view == "history":
                return jsonify(radar.history(offset))
            if run is not None or offset:
                return jsonify(radar.state(run, offset))
        payload, hit = radar.view(view)
        compressed = request.accept_encodings["gzip"] > 0
        response = app.response_class(
            payload if compressed else gzip.decompress(payload),
            mimetype="application/json",
        )
        if compressed:
            response.headers["Content-Encoding"] = "gzip"
        response.headers["Vary"] = "Accept-Encoding"
        response.headers["X-Radar-Cache"] = hit
        return response

    @app.post("/api/events")
    def events():
        try:
            result, hit = radar.events(request.json)
        except ValueError:
            abort(400)
        response = jsonify(result)
        response.headers["X-Radar-Cache"] = hit
        return response

    @app.get("/api/status")
    def status():
        return jsonify(radar.status())

    @app.post("/api/chat")
    def chat():
        data = request.json
        question = data.get("question")
        context = data.get("context", "")
        if (
            not isinstance(question, str)
            or not question.strip()
            or not isinstance(context, str)
        ):
            abort(400)
        try:
            result = radar.chat(question, context, planner)
        except InputTooLong:
            return jsonify(error="已超出模型上下文长度，请缩短输入后重试。"), 413
        if result is None:
            return jsonify(error="今日 AI 搜索额度已用完，仍可用关键词和筛选条件"), 429
        return jsonify(result), 503 if "error" in result else 200
