from flask import abort, send_from_directory


def register(app, WEB):
    @app.get("/")
    @app.get("/<name>")
    def asset(name="index.html"):
        if name not in (
            "index.html",
            "app.js",
            "member.js",
            "masonry.js",
            "telemetry.js",
            "style.css",
            "radar.svg",
            "admin.css",
            "admin.js",
        ):
            abort(404)
        return send_from_directory(WEB, name)

    @app.get("/admin")
    def dashboard():
        return send_from_directory(WEB, "admin.html")
