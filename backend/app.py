"""First three Hub REST API endpoints (Phase 2, item 6).

Run from the backend directory:
    python app.py

Student accounts must use the student's student_id as their username.
Staff/admin accounts may use their assigned usernames.
"""
from functools import wraps
import re

from flask import Flask, g, jsonify, request

import clearance
import config
import db
import security

app = Flask(__name__)
app.config["JSON_SORT_KEYS"] = False

STUDENT_ID_RE = re.compile(r"^\d{4}-\d{5}$")


def _response(data=None, message="OK", status=200):
    return jsonify({"success": True, "message": message, "data": data, "errors": None}), status


def _error(message, status):
    return jsonify({"success": False, "message": message, "data": None,
                    "errors": {"detail": message}}), status


def _get_conn():
    """Use a test-specific database path when supplied; otherwise use config.py."""
    return db.get_conn(app.config.get("DATABASE_PATH") or config.database_path())


def _require_auth(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        header = request.headers.get("Authorization", "")
        scheme, _, token = header.partition(" ")
        if scheme.lower() != "bearer" or not token.strip():
            return _error("A Bearer access token is required", 401)
        try:
            g.current_user = security.decode_access_token(token.strip())
        except security.TokenError as exc:
            return _error(str(exc), 401)
        return view(*args, **kwargs)
    return wrapped


def _require_roles(*roles):
    def decorator(view):
        @wraps(view)
        @_require_auth
        def wrapped(*args, **kwargs):
            if g.current_user["role"] not in roles:
                return _error("You do not have permission to access this resource", 403)
            return view(*args, **kwargs)
        return wrapped
    return decorator


@app.post("/api/v1/login", strict_slashes=False)
def login():
    """Authenticate a user and return a short-lived Bearer access token."""
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return _error("Request body must be valid JSON", 400)

    username = body.get("username")
    password = body.get("password")
    if not isinstance(username, str) or not isinstance(password, str):
        return _error("username and password are required", 400)

    username = username.strip()
    if not username or len(username) > 100 or not password or len(password) > 256:
        return _error("Invalid username or password", 400)

    conn = _get_conn()
    try:
        user = conn.execute(
            "SELECT username, password_hash, salt, role, office FROM users WHERE username = ?",
            (username,),
        ).fetchone()
    finally:
        conn.close()

    if user is None or not security.verify_password(password, user["salt"], user["password_hash"]):
        return _error("Invalid username or password", 401)

    try:
        token, expires_in = security.create_access_token(user["username"], user["role"])
    except RuntimeError:
        app.logger.exception("HUB_SECRET_KEY is not configured")
        return _error("Server authentication is not configured", 500)

    data = {
        "access_token": token,
        "token_type": "Bearer",
        "expires_in": expires_in,
        "user": {
            "username": user["username"],
            "role": user["role"],
            "office": user["office"],
        },
    }
    return _response(data, "Login successful")


@app.get("/api/v1/my-status", strict_slashes=False)
@_require_roles("student")
def my_status():
    """Return the clearance status belonging to the authenticated student."""
    student_id = g.current_user["sub"]
    if not STUDENT_ID_RE.fullmatch(student_id):
        return _error("Student account username must be a valid student ID", 400)

    conn = _get_conn()
    try:
        result = clearance.student_clearance(conn, student_id)
    finally:
        conn.close()

    if result is None:
        return _error("Student record not found", 404)
    return _response(result, "Student clearance status retrieved")


@app.get("/api/v1/students/<student_id>/status", strict_slashes=False)
@_require_roles("student", "staff", "admin")
def student_status(student_id):
    """Students may view only themselves; staff/admin may view any student."""
    if not STUDENT_ID_RE.fullmatch(student_id):
        return _error("student_id must use the format YYYY-NNNNN", 400)

    current = g.current_user
    if current["role"] == "student" and current["sub"] != student_id:
        return _error("Students may only view their own clearance status", 403)

    conn = _get_conn()
    try:
        result = clearance.student_clearance(conn, student_id)
    finally:
        conn.close()

    if result is None:
        return _error("Student record not found", 404)
    return _response(result, "Student clearance status retrieved")


@app.errorhandler(404)
def not_found(_error_value):
    return _error("Endpoint not found", 404)


@app.errorhandler(405)
def method_not_allowed(_error_value):
    return _error("Method not allowed", 405)


if __name__ == "__main__":
    db.init_db()
    app.run(host="127.0.0.1", port=5000, debug=False)
