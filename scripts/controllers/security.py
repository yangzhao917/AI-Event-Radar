"""HTTP request guards. Endpoint names also control request size limits."""

import os
import threading

from flask import abort, jsonify, request


def install(app):
    # Keep large anonymous prompts from occupying all worker threads and memory.
    long_prompt = threading.BoundedSemaphore(1)

    @app.teardown_request
    def release_prompt_slot(error):
        if request.environ.pop("radar.long_prompt", False):
            long_prompt.release()

    @app.before_request
    def guard():
        origin = os.getenv("RADAR_ORIGIN")
        if origin and "https://" + request.host != origin:
            abort(403)
        if not origin and request.host.split(":")[0] not in ("localhost", "127.0.0.1"):
            abort(403)
        if request.method == "POST":
            if not request.is_json or request.headers.get("Origin") not in (
                None,
                origin or request.host_url.rstrip("/"),
            ):
                abort(403)
            if request.endpoint == "member.favorites":
                request.max_content_length = 8 * 1024 * 1024
            if request.endpoint == "chat":
                request.max_content_length = 8 * 1024 * 1024
                if (
                    request.content_length is None
                    or request.content_length > 256 * 1024
                ):
                    if not long_prompt.acquire(blocking=False):
                        return jsonify(error="正在处理另一条长文本，请稍后再试。"), 429
                    request.environ["radar.long_prompt"] = True
            if not isinstance(request.json, dict):
                abort(400)

    @app.after_request
    def headers(response):
        response.headers["Cache-Control"] = "no-store"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response
