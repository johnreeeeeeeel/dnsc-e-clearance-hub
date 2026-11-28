"""e-Clearance Hub REST API (Flask). Routes only: the logic lives in clearance.py, security.py, db.py.

PIECE 6: the first 4 endpoints
    GET  /api/v1/health                          public
    POST /api/v1/auth/login                      public
    GET  /api/v1/me/clearance                    student
    GET  /api/v1/students/<student_id>/clearance staff, admin
Run:  python backend/app.py      (needs HUB_SECRET_KEY in .env)
Spec: docs/api_spec.md
"""
import functools
import os
import re
import sys

from flask import Flask, g, jsonify, request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import clearance  # noqa: E402
import config  # noqa: E402
import db  # noqa: E402
import security  # noqa: E402

API = "/api/v1"
STUDENT_ID_RE = re.compile(r"^\d{4}-\d{5}$")
USERNAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
LOGIN_FIELDS = {"username", "password"}


def error(status, code, message, headers=None):
    resp = jsonify({"error": message, "code": code})
    resp.status_code = status
    for k, v in (headers or {}).items():
        resp.headers[k] = v
    return resp


def create_app(db_path=None, secret=None, cors_origins=None, throttle=None):
    app = Flask(__name__)
    app.json.sort_keys = False
    app.config["MAX_CONTENT_LENGTH"] = 16 * 1024          # request bodies are tiny; refuse big ones
    app.config["DB_PATH"] = db_path or config.database_path()
    app.config["SECRET"] = secret if secret is not None else config.get("HUB_SECRET_KEY", "")
    security._secret(app.config["SECRET"])                  # fail at start-up, not at first login
    origins = cors_origins if cors_origins is not None else [
        o.strip() for o in config.get("CORS_ORIGINS", "http://127.0.0.1:5500,http://localhost:5500").split(",") if o.strip()]
    app.config["THROTTLE"] = throttle or security.LoginThrottle()
    db.init_db(app.config["DB_PATH"])

    # ---------------------------------------------------------------- plumbing
    def get_db():
        if "db" not in g:
            g.db = db.get_conn(app.config["DB_PATH"])
        return g.db

    @app.teardown_appcontext
    def close_db(_exc):
        conn = g.pop("db", None)
        if conn is not None:
            conn.close()

    @app.after_request
    def add_headers(resp):
        resp.headers["Cache-Control"] = "no-store"
        resp.headers["X-Content-Type-Options"] = "nosniff"
        origin = request.headers.get("Origin")
        if origin and origin in origins:
            resp.headers["Access-Control-Allow-Origin"] = origin
            resp.headers["Vary"] = "Origin"
            resp.headers["Access-Control-Allow-Headers"] = "Authorization, Content-Type"
            resp.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
        return resp

    @app.errorhandler(400)
    def _400(_e):
        return error(400, "BAD_INPUT", "Bad request")

    @app.errorhandler(404)
    def _404(_e):
        return error(404, "NOT_FOUND", "Not found")

    @app.errorhandler(405)
    def _405(_e):
        return error(405, "METHOD_NOT_ALLOWED", "Method not allowed")

    @app.errorhandler(413)
    def _413(_e):
        return error(413, "TOO_LARGE", "Request body too large")

    @app.errorhandler(Exception)
    def _500(e):
        from werkzeug.exceptions import HTTPException
        if isinstance(e, HTTPException):
            return error(e.code, "HTTP_ERROR", e.name)
        app.logger.exception("Unhandled error")          # details go to the server log only
        return error(500, "SERVER_ERROR", "Something went wrong")

    def no_query():
        """Allow-list for query parameters (R11): these endpoints take none."""
        if request.args:
            return error(400, "BAD_INPUT", "Unexpected query parameters")
        return None

    def require_roles(*roles):
        def wrap(fn):
            @functools.wraps(fn)
            def inner(*a, **kw):
                header = request.headers.get("Authorization", "")
                if not header.startswith("Bearer ") or len(header) < 8:
                    return error(401, "NO_TOKEN", "Login required", {"WWW-Authenticate": "Bearer"})
                try:
                    payload = security.verify_token(header[7:].strip(), app.config["SECRET"])
                except security.TokenError as e:
                    return error(401, e.code, e.message, {"WWW-Authenticate": "Bearer"})
                user = db.get_user(get_db(), payload["sub"])
                if user is None:                                   # account was removed
                    return error(401, "BAD_TOKEN", "Invalid token", {"WWW-Authenticate": "Bearer"})
                if user["role"] not in roles:
                    return error(403, "FORBIDDEN", "Your role cannot use this endpoint")
                g.user = user
                return fn(*a, **kw)
            return inner
        return wrap

    # --------------------------------------------------------------- endpoints
    @app.get(API + "/health")
    def health():
        return jsonify({"status": "ok"})

    @app.post(API + "/auth/login")
    def login():
        body = request.get_json(silent=True)
        if (not isinstance(body, dict) or set(body) != LOGIN_FIELDS
                or not all(isinstance(body[k], str) for k in LOGIN_FIELDS)):
            return error(400, "BAD_INPUT", "Send JSON with exactly: username, password")
        username, password = body["username"], body["password"]
        if not USERNAME_RE.match(username) or not 1 <= len(password) <= security.MAX_PASSWORD_LENGTH:
            return error(400, "BAD_INPUT", "Invalid username or password format")

        throttle = app.config["THROTTLE"]
        wait = throttle.retry_after(username)
        if wait:
            return error(429, "TOO_MANY_ATTEMPTS", "Too many failed logins, try again later",
                         {"Retry-After": str(wait)})
        user = db.get_user(get_db(), username)
        if user is None:
            security.burn_time(password)                           # same time as a wrong password
            ok = False
        else:
            ok = security.verify_password(password, user["password_hash"], user["salt"])
        if not ok:
            throttle.record_failure(username)
            return error(401, "BAD_LOGIN", "Wrong username or password")   # same text for both cases
        throttle.reset(username)
        token = security.create_token(user["username"], user["role"], user["office"], app.config["SECRET"])
        return jsonify({"token": token, "role": user["role"], "office": user["office"],
                        "expires_in": security.TOKEN_TTL})

    @app.get(API + "/me/clearance")
    @require_roles("student")
    def my_clearance():
        bad = no_query()
        if bad:
            return bad
        data = clearance.student_clearance(get_db(), g.user["username"])   # a student's username is their ID
        if data is None:
            return error(404, "NOT_FOUND", "Student not found")
        keep = ("office", "label", "status", "reason", "updated_at")       # students do not see staff names
        return jsonify({"student_id": data["student_id"], "name": data["name"], "program": data["program"],
                        "year_level": data["year_level"], "overall": data["overall"],
                        "overall_reason": data["overall_reason"],
                        "offices": [{k: o[k] for k in keep} for o in data["offices"]]})

    @app.get(API + "/students/<student_id>/clearance")
    @require_roles("staff", "admin")
    def student_clearance(student_id):
        bad = no_query()
        if bad:
            return bad
        if not STUDENT_ID_RE.match(student_id):
            return error(400, "BAD_INPUT", "student_id must look like 2024-12345")
        data = clearance.student_clearance(get_db(), student_id)
        if data is None:
            return error(404, "NOT_FOUND", "Student not found")
        return jsonify(data)

    return app


if __name__ == "__main__":
    application = create_app()
    application.run(host="127.0.0.1", port=int(config.get("HUB_PORT", "5000")), debug=False)