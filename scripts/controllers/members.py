import secrets

from flask import Blueprint, jsonify, request

from ..admin_auth import COOKIE, digest, same_origin
from ..services import members

LOGIN_BROWSER = "__Host-radar-login"


def session_id():
    return digest(request.cookies.get(COOKIE, ""))


def register(app, storage, bridge):
    api = Blueprint("member", __name__, url_prefix="/api/member")
    enabled = members.initialize(storage)

    @api.before_request
    def protect():
        if request.method == "POST":
            same_origin()
            if not enabled:
                return jsonify(error="暂时无法登录，仍可在本机收藏。"), 503

    @api.post("/send")
    def send():
        phone = request.json.get("phone")
        result = members.send(
            storage,
            phone,
            request.headers.get("X-Real-IP") or request.remote_addr or "",
            bridge,
        )
        if result is not None:
            return result
        response = jsonify(ok=True)
        response.set_cookie(
            LOGIN_BROWSER,
            secrets.token_urlsafe(32),
            secure=True,
            httponly=True,
            samesite="Strict",
            max_age=300,
        )
        return response

    @api.post("/login")
    def login():
        result = members.login(
            storage,
            request.json,
            request.cookies.get(LOGIN_BROWSER, ""),
            request.cookies.get(COOKIE),
        )
        if result is None:
            return jsonify(error="验证码有误或已过期，请重新获取。"), 403
        payload, token, lifetime = result
        response = jsonify(payload)
        response.set_cookie(
            COOKIE, token, secure=True, httponly=True, samesite="Lax", max_age=lifetime
        )
        return response

    @api.get("/session")
    @api.post("/favorites")
    def favorites():
        change = request.method == "POST"
        if enabled and COOKIE in request.cookies:
            result = members.favorites(
                storage,
                session_id(),
                request.json if change else None,
                request.headers.get("X-Favorites-Version"),
            )
            if result is not None:
                return result
        if change:
            return jsonify(error="登录已过期，请重新登录。"), 401
        return jsonify(authenticated=False, enabled=enabled)

    @app.post("/api/admin/logout")
    @api.post("/logout")
    def logout():
        same_origin()
        if not enabled:
            return jsonify(error="登录服务未启用"), 503
        if not members.logout(
            storage,
            session_id(),
            request.json.get("scope"),
            request.path == "/api/member/logout",
        ):
            return jsonify(error="账号已变化，请刷新页面。"), 409
        response = jsonify(authenticated=False, enabled=True)
        response.delete_cookie(
            "__Host-radar-session", secure=True, httponly=True, samesite="Strict"
        )
        response.delete_cookie(
            LOGIN_BROWSER, secure=True, httponly=True, samesite="Strict"
        )
        response.delete_cookie(COOKIE, secure=True, httponly=True, samesite="Lax")
        return response

    app.register_blueprint(api)
