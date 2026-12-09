"""e-Clearance Hub REST API (Flask). Routes only: the logic lives in clearance.py, security.py, db.py.

Endpoints
    GET  /api/v1/health                                       public
    POST /api/v1/auth/login                                   public
    GET  /api/v1/me/clearance                                 student
    GET  /api/v1/students/<student_id>/clearance              staff, admin
    GET  /api/v1/clearance                                    staff (own office), admin
    POST /api/v1/clearance/<student_id>/<office>/hold         staff (own office), admin
    POST /api/v1/clearance/<student_id>/<office>/signoff      staff (own office), admin
    GET  /api/v1/audit-log                                    admin
    GET  /api/v1/imports/rejects                              admin
    GET  /api/v1/me/slip                                      student (only when fully cleared)
    POST /api/v1/slip/verify                                  staff, admin (token or short code)
    GET  /api/v1/reports/clearance?format=csv|json|xml        admin (masked IDs)
Run:  python backend/app.py      (needs HUB_SECRET_KEY in .env)
Spec: docs/api_spec.md
"""
import functools
import json
import os
import re
import sys
import time
from datetime import datetime

from flask import Flask, g, jsonify, request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import clearance  # noqa: E402
import config  # noqa: E402
import db  # noqa: E402
import holidays  # noqa: E402
import reports  # noqa: E402
import security  # noqa: E402
import slips  # noqa: E402

API = "/api/v1"
STUDENT_ID_RE = re.compile(r"^\d{4}-\d{5}$")
USERNAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
LOGIN_FIELDS = {"username", "password"}
REJECT_SOURCES = {"library", "accounting", "registrar"}
STATUS_FOR = {"NOT_FOUND": 404, "BAD_INPUT": 400, "CONFLICT": 409}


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

    # make sure the slips table exists (safe to run every start-up)
    _c = db.get_conn(app.config["DB_PATH"])
    slips.ensure_table(_c)
    _c.commit()
    _c.close()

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

    def paging(extra_allowed=()):
        """Read and check page and size. Returns (page, size, None) or (None, None, error response)."""
        if set(request.args) - ({"page", "size"} | set(extra_allowed)):
            return None, None, error(400, "BAD_INPUT", "Unexpected query parameters")
        try:
            page = int(request.args.get("page", 1))
            size = int(request.args.get("size", 20))
        except ValueError:
            return None, None, error(400, "BAD_INPUT", "page and size must be integers")
        if page < 1 or not 1 <= size <= 50:
            return None, None, error(400, "BAD_INPUT", "page >= 1 and 1 <= size <= 50")
        return page, size, None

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
                        "deadline": holidays.deadline_info(get_db()),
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

    # ---- staff and admin: clearance table, sign off, hold
    @app.get(API + "/clearance")
    @require_roles("staff", "admin")
    def clearance_list():
        page, size, bad = paging(("office", "status"))
        if bad:
            return bad
        office = request.args.get("office") or None
        status = request.args.get("status") or None
        if g.user["role"] == "staff":                      # staff only see their own office
            if office and office != g.user["office"]:
                return error(403, "FORBIDDEN", "You can only view your own office")
            office = g.user["office"]
        try:
            total, rows = clearance.list_clearance(get_db(), office, status, page, size)
        except ValueError:
            return error(400, "BAD_INPUT", "Invalid filter or paging")
        for r in rows:
            student = db.get_student(get_db(), r["student_id"])
            r["name"] = clearance.full_name(student) if student else r["student_id"]
        return jsonify({"page": page, "size": size, "total": total, "data": rows})

    def act(student_id, office, action):
        if not STUDENT_ID_RE.match(student_id):
            return error(400, "BAD_INPUT", "student_id must look like 2024-12345")
        if g.user["role"] == "staff" and g.user["office"] != office:
            return error(403, "FORBIDDEN", "You can only act on your own office")
        key = "reason" if action == "hold" else "note"
        body = request.get_json(silent=True)
        if not isinstance(body, dict) or set(body) != {key} or not isinstance(body[key], str):
            return error(400, "BAD_INPUT", f"Send JSON with exactly: {key}")
        fn = clearance.put_hold if action == "hold" else clearance.sign_off
        try:
            return jsonify(fn(get_db(), student_id, office, g.user["username"], body[key]))
        except clearance.ClearanceError as e:
            return error(STATUS_FOR[e.code], e.code, e.message)

    @app.post(API + "/clearance/<student_id>/<office>/hold")
    @require_roles("staff", "admin")
    def clearance_hold(student_id, office):
        return act(student_id, office, "hold")

    @app.post(API + "/clearance/<student_id>/<office>/signoff")
    @require_roles("staff", "admin")
    def clearance_signoff(student_id, office):
        return act(student_id, office, "signoff")

    # ---- admin only: audit log and import rejects
    @app.get(API + "/audit-log")
    @require_roles("admin")
    def audit_log():
        page, size, bad = paging()
        if bad:
            return bad
        conn = get_db()
        total = conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]
        cur = conn.execute(
            """SELECT "when", who, action, student_id, office, detail
               FROM audit_log ORDER BY id DESC LIMIT ? OFFSET ?""",
            (size, (page - 1) * size))
        return jsonify({"page": page, "size": size, "total": total, "data": [dict(r) for r in cur]})

    @app.get(API + "/imports/rejects")
    @require_roles("admin")
    def import_rejects():
        page, size, bad = paging(("source",))
        if bad:
            return bad
        source = request.args.get("source") or None
        if source is not None and source not in REJECT_SOURCES:
            return error(400, "BAD_INPUT", "Unknown source")
        conn = get_db()
        params = (source, source)
        where = "WHERE (? IS NULL OR source = ?)"
        total = conn.execute("SELECT COUNT(*) FROM reject_log " + where, params).fetchone()[0]
        cur = conn.execute(
            "SELECT source, source_file, position, student_id, reasons, logged_at FROM reject_log "
            + where + " ORDER BY id DESC LIMIT ? OFFSET ?",
            params + (size, (page - 1) * size))
        rows = []
        for r in cur:
            d = dict(r)
            try:
                d["reasons"] = json.loads(d["reasons"])
            except ValueError:
                d["reasons"] = [d["reasons"]]
            rows.append(d)
        return jsonify({"page": page, "size": size, "total": total, "data": rows})

    # ---- clearance slip (QR code)
    @app.get(API + "/me/slip")
    @require_roles("student")
    def my_slip():
        bad = no_query()
        if bad:
            return bad
        conn = get_db()
        data = clearance.student_clearance(conn, g.user["username"])
        if data is None:
            return error(404, "NOT_FOUND", "Student not found")
        if data["overall"] != "CLEARED":
            return error(409, "NOT_CLEARED", "Your slip is available once all four offices have cleared you")
        slip = slips.issue_slip(conn, g.user["username"], app.config["SECRET"])
        try:
            svg = slips.qr_svg(slip["token"], slip["code"])
        except ImportError:
            return error(503, "NO_QR_LIBRARY", "QR codes are unavailable: run pip install qrcode")
        if slip["new"]:                                        # log only a newly issued slip
            db.add_audit(conn, g.user["username"], "SLIP_ISSUED", g.user["username"], None, slip["code"])
        conn.commit()
        return jsonify({"token": slip["token"], "short_code": slip["code"], "qr_svg": svg,
                        "expires_at": datetime.fromtimestamp(slip["expires_at"], config.PH_TZ).isoformat(),
                        "expires_in": max(0, slip["expires_at"] - int(time.time()))})

    @app.post(API + "/slip/verify")
    @require_roles("staff", "admin")
    def verify_slip():
        body = request.get_json(silent=True)
        if (not isinstance(body, dict) or len(body) != 1 or not set(body) <= {"token", "code"}
                or not isinstance(next(iter(body.values())), str)):
            return error(400, "BAD_INPUT", "Send JSON with exactly one of: token, code")
        token, code = body.get("token"), body.get("code")
        if token is not None and not 1 <= len(token.strip()) <= 1024:
            return error(400, "BAD_INPUT", "Invalid token")
        if code is not None:
            code = code.strip().upper()
            if not slips.CODE_RE.match(code):
                return error(400, "BAD_INPUT", "code must look like XXXX-XXXX-XXXX")
        try:
            info = slips.verify_slip(get_db(), token.strip() if token else None, code, app.config["SECRET"])
        except security.TokenError as e:
            return jsonify({"valid": False, "reason": e.code, "message": e.message})
        data = clearance.student_clearance(get_db(), info["student_id"])
        if data is None:
            return jsonify({"valid": False, "reason": "NOT_FOUND", "message": "Student not found"})
        if data["overall"] != "CLEARED":                       # a hold placed after the slip was issued
            return jsonify({"valid": False, "reason": "NOT_CLEARED", "message": "Student is no longer cleared"})
        return jsonify({"valid": True, "student_id": data["student_id"], "name": data["name"],
                        "program": data["program"], "year_level": data["year_level"],
                        "expires_at": datetime.fromtimestamp(info["expires_at"], config.PH_TZ).isoformat()})

    # ---- admin: report download (masked IDs)
    @app.get(API + "/reports/clearance")
    @require_roles("admin")
    def clearance_report():
        if set(request.args) - {"format"}:
            return error(400, "BAD_INPUT", "Unexpected query parameters")
        fmt = request.args.get("format", "csv")
        if fmt not in reports.FORMATS:
            return error(400, "BAD_INPUT", "format must be csv, json or xml")
        conn = get_db()
        payload, mimetype = reports.build_report(conn, fmt)
        db.add_audit(conn, g.user["username"], "REPORT", None, None, fmt)
        conn.commit()
        resp = app.response_class(payload, mimetype=mimetype)
        resp.headers["Content-Disposition"] = f'attachment; filename="clearance_report.{fmt}"'
        return resp

    return app


if __name__ == "__main__":
    application = create_app()
    application.run(host="127.0.0.1", port=int(config.get("HUB_PORT", "5000")), debug=False)