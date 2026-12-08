"""Account security: password rules, rate limits, password-reset links, email and audit log.

Email (for "forgot password") is sent through Resend when RESEND_API_KEY and MAIL_FROM are
set; without them the feature reports itself as unavailable and admins reset passwords instead.
"""
import hashlib
import json
import os
import secrets
import urllib.error
import urllib.request
from datetime import timedelta

from . import clock
from .auth import hash_password
from .db import row

LOGIN_MAX_PER_EMAIL = 5      # failed logins per account ...
LOGIN_MAX_PER_IP = 30        # ... and per network address
LOGIN_WINDOW_MIN = 15        # within this many minutes
RESET_MAX_PER_EMAIL = 3      # reset emails per account per hour
RESET_HOURS = 1              # reset links expire after this long
MIN_PASSWORD = 8


class RateLimited(Exception):
    def __init__(self, minutes):
        super().__init__(f"Too many attempts. Please wait {minutes} minutes and try again.")
        self.minutes = minutes


def _now(delta_min=0):
    return (clock.now() + timedelta(minutes=delta_min)).strftime("%Y-%m-%d %H:%M:%S")


# ---------------------------------------------------------------- rate limiting
def _count(conn, key, minutes):
    return row(conn, "SELECT COUNT(*) n FROM login_attempts WHERE key = ? AND at > ?",
               (key, _now(-minutes)))["n"]


def check_login_allowed(conn, email, ip):
    if _count(conn, "email:" + (email or "").lower(), LOGIN_WINDOW_MIN) >= LOGIN_MAX_PER_EMAIL or \
       _count(conn, "ip:" + (ip or ""), LOGIN_WINDOW_MIN) >= LOGIN_MAX_PER_IP:
        raise RateLimited(LOGIN_WINDOW_MIN)


def record_failed_login(conn, email, ip):
    now = _now()
    conn.execute("INSERT INTO login_attempts(key, at) VALUES (?,?)", ("email:" + (email or "").lower(), now))
    conn.execute("INSERT INTO login_attempts(key, at) VALUES (?,?)", ("ip:" + (ip or ""), now))
    conn.commit_now()  # must count even though the login request then fails


def clear_failed_logins(conn, email):
    conn.execute("DELETE FROM login_attempts WHERE key = ?", ("email:" + (email or "").lower(),))


# ---------------------------------------------------------------- passwords
def check_password_rules(pw, email=""):
    pw = pw or ""
    if len(pw) < MIN_PASSWORD:
        return f"Use at least {MIN_PASSWORD} characters."
    if pw.lower() in {"password", "password1", "12345678", "123456789", "skillage", "skillage123", "qwerty123"}:
        return "That password is too common. Choose another."
    if email and pw.lower() == email.lower().split("@")[0]:
        return "Don't use your email name as the password."
    if not any(c.isdigit() for c in pw) or not any(c.isalpha() for c in pw):
        return "Use both letters and numbers."
    return None


def set_password(conn, user_id, pw, must_change=False, keep_session=None):
    conn.execute("UPDATE users SET password_hash = ?, must_change_password = ? WHERE id = ?",
                 (hash_password(pw), 1 if must_change else 0, user_id))
    # sign the account out everywhere else
    from .auth import session_key
    conn.execute("DELETE FROM sessions WHERE user_id = ? AND token != ?",
                 (user_id, session_key(keep_session) if keep_session else ""))


# ---------------------------------------------------------------- reset links
def email_enabled():
    return bool(os.environ.get("RESEND_API_KEY") and os.environ.get("MAIL_FROM"))


def _hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def create_reset(conn, user_id):
    token = secrets.token_urlsafe(32)
    conn.execute("INSERT INTO password_resets(token_hash, user_id, expires_at) VALUES (?,?,?)",
                 (_hash(token), user_id, _now(RESET_HOURS * 60)))
    return token


def consume_reset(conn, token):
    """Return the user id for a valid, unused, unexpired token (and mark it used)."""
    r = row(conn, "SELECT * FROM password_resets WHERE token_hash = ?", (_hash(token or ""),))
    if not r or r["used"] or r["expires_at"] < _now():
        return None
    conn.execute("UPDATE password_resets SET used = 1 WHERE token_hash = ?", (r["token_hash"],))
    return r["user_id"]


def reset_requests_recent(conn, email):
    return _count(conn, "reset:" + (email or "").lower(), 60)


def record_reset_request(conn, email):
    conn.execute("INSERT INTO login_attempts(key, at) VALUES (?,?)", ("reset:" + (email or "").lower(), _now()))


def send_email(to, subject, html):
    """Send through Resend's HTTP API. Returns True on success."""
    req = urllib.request.Request(
        "https://api.resend.com/emails", method="POST",
        data=json.dumps({"from": os.environ["MAIL_FROM"], "to": [to], "subject": subject, "html": html}).encode(),
        headers={"Authorization": "Bearer " + os.environ["RESEND_API_KEY"], "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return 200 <= r.status < 300
    except (urllib.error.URLError, TimeoutError):
        return False


# ---------------------------------------------------------------- audit log
def audit(ctx, action, target="", detail=None):
    """Record an admin-level change. Never raises (an audit failure must not block the action)."""
    try:
        ctx.conn.execute("INSERT INTO audit_log(user_id, action, target, detail, ip) VALUES (?,?,?,?,?)",
                         (ctx.user["id"] if ctx.user else None, action, str(target)[:200],
                          json.dumps(detail, default=str)[:2000] if detail is not None else None, ctx.ip))
    except Exception:
        pass


# ---------------------------------------------------------------- housekeeping
def cleanup(conn):
    """Remove expired sessions, old login attempts and used/expired reset links."""
    n = {}
    for label, sql, params in (
        ("sessions", "DELETE FROM sessions WHERE expires_at < ?", (_now(),)),
        ("login_attempts", "DELETE FROM login_attempts WHERE at < ?", (_now(-24 * 60),)),
        ("password_resets", "DELETE FROM password_resets WHERE used = 1 OR expires_at < ?", (_now(),)),
    ):
        cur = conn.execute(sql, params)
        n[label] = getattr(getattr(cur, "_cur", cur), "rowcount", None)
    conn.commit()
    return n
