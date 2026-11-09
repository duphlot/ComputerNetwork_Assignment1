import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from urllib.parse import parse_qsl

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
USERS_FILE = os.path.join(ROOT_DIR, "db", "users.json")
CHALLENGE = 'Basic realm="StreapRous", charset="UTF-8"'
INVALID_LOGIN_PAGE = (
    b"<html><body><h1>401 Unauthorized</h1>"
    b"<p>Invalid username or password.</p>"
    b'<a href="/login.html">Back to login</a></body></html>'
)

sessions = {}
sessions_lock = threading.Lock()


def hash_password(password, salt):
    secret = password.encode("utf-8")
    return hashlib.pbkdf2_hmac("sha256", secret, salt, 100000)


def load_users():
    if os.path.exists(USERS_FILE):
        with open(USERS_FILE, "r", encoding="utf-8") as handle:
            raw = json.load(handle)
        return {
            name: (bytes.fromhex(entry["salt"]), bytes.fromhex(entry["hash"]))
            for name, entry in raw.items()
        }
    salt = os.urandom(16)
    return {"admin": (salt, hash_password("password", salt))}


users = load_users()


def verify_user(username, password):
    entry = users.get(username)
    salt, expected = entry if entry else (bytes(16), bytes(32))
    digest = hash_password(password, salt)
    return hmac.compare_digest(digest, expected) and entry is not None


def read_credentials(headers, body):
    if "application/json" in headers.get("content-type", ""):
        try:
            payload = json.loads(body)
        except json.JSONDecodeError:
            return "", ""
        if not isinstance(payload, dict):
            return "", ""
        username = str(payload.get("username", ""))
        return username, str(payload.get("password", ""))
    form = dict(parse_qsl(body, keep_blank_values=True))
    return form.get("username", ""), form.get("password", "")


def create_session(username, ip=None, port=None):
    token = secrets.token_urlsafe(32)
    with sessions_lock:
        sessions[token] = {
            "username": username,
            "ip": ip,
            "port": int(port) if port else None,
            "expires_at": time.monotonic() + 3600,
            "logged_in_at": time.time(),
        }
    return token


def destroy_session(token):
    with sessions_lock:
        sessions.pop(token, None)


def session_user(token):
    if not token:
        return None
    with sessions_lock:
        entry = sessions.get(token)
        if entry is None:
            return None
        if entry["expires_at"] <= time.monotonic():
            del sessions[token]
            return None
        return entry["username"]


def online_sessions():
    now = time.monotonic()
    with sessions_lock:
        expired = [
            token for token, entry in sessions.items()
            if entry["expires_at"] <= now
        ]
        for token in expired:
            del sessions[token]
        return [
            {
                "username": entry["username"],
                "ip": entry["ip"],
                "port": entry["port"],
                "logged_in_at": entry["logged_in_at"],
            }
            for entry in sessions.values()
        ]


def session_cookie(value, max_age):
    template = "session={}; Path=/; HttpOnly; SameSite=Lax; Max-Age={}"
    return template.format(value, max_age)


def redirect(location, extra_headers=None):
    headers = {"Location": location}
    headers.update(extra_headers or {})
    return (303, headers, b"")


def unauthorized(body=b"401 Unauthorized"):
    return (401, {"WWW-Authenticate": CHALLENGE}, body)


def login_failed(headers):
    if "application/json" in headers.get("content-type", ""):
        return unauthorized(INVALID_LOGIN_PAGE)
    return (401, {"Content-Type": "text/html"}, INVALID_LOGIN_PAGE)


def login_required(handler):
    def wrapper(headers, body):
        if headers.get("x-user") is None:
            return unauthorized()
        return handler(headers, body)
    return wrapper
