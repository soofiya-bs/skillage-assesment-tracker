"""Authentication (PBKDF2 + session tokens) and role-based data scoping."""
import hashlib
import hmac
import os
import secrets
from datetime import timedelta

from . import clock
from .db import row, rows

SESSION_HOURS = 12
ITERATIONS = 200_000

HEAD_ROLES = {"admin", "academic_head"}
# leads (Refer & Earn): heads and the sales head see and update every lead; only heads mark rewards paid
LEAD_ROLES = HEAD_ROLES | {"sales_head"}
# Department of Operations: sees every department's data and sends suggestions to batches and departments;
# changes nothing else (no people management, grading, bookings, settings, audit log, leads or others' grievances)
VIEW_ALL_ROLES = HEAD_ROLES | {"operations"}
STAFF_ROLES = {"admin", "academic_head", "dept_head", "mentor", "faculty"}
TASK_CREATOR_ROLES = {"admin", "academic_head", "dept_head", "mentor", "faculty"}
REPORT_ROLES = STAFF_ROLES | {"operations"}
ASSISTANT_ROLES = {"admin", "academic_head", "dept_head", "mentor", "operations"}
# admin: whole Skillage; mentor/faculty: only batches they mentor or teach
ANNOUNCER_ROLES = {"admin", "mentor", "faculty"}
# Reports each restricted role may open. Roles not listed (admin, academic head,
# department head) see every report within their batch scope.
#   faculty: their own faculty row + students of the batches they teach
#   mentor:  their own mentor/faculty row + the batches they mentor
#            + students of the batches they mentor or teach
REPORT_ACCESS = {
    "faculty": ("faculty", "students"),
    "mentor": ("mentors", "faculty", "batches", "students"),
}


class Forbidden(Exception):
    pass


def hash_password(password):
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, ITERATIONS)
    return "pbkdf2${}${}${}".format(ITERATIONS, salt.hex(), dk.hex())


def verify_password(password, stored):
    try:
        _, it, salt, dk = stored.split("$")
        test = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), int(it))
        return hmac.compare_digest(test.hex(), dk)
    except Exception:
        return False


def session_key(token):
    """What the sessions table stores: a SHA-256 of the token, so a copy of the database (a backup,
    a leaked export) can't be used to sign in as anyone. The browser keeps the token itself."""
    return hashlib.sha256((token or "").encode()).hexdigest()


def login(conn, email, password):
    u = row(conn, "SELECT * FROM users WHERE lower(email) = lower(?) AND active = 1", ((email or '').strip(),))
    if not u or not verify_password(password, u["password_hash"]):
        return None
    token = secrets.token_urlsafe(32)
    exp = (clock.now() + timedelta(hours=SESSION_HOURS)).strftime("%Y-%m-%d %H:%M:%S")
    conn.execute("DELETE FROM sessions WHERE expires_at < datetime('now','localtime')")
    if u["role"] == "student":
        end_other_sessions(conn, u["id"])
    conn.execute("INSERT INTO sessions(token, user_id, expires_at) VALUES (?,?,?)",
                 (session_key(token), u["id"], exp))
    conn.commit()
    return token, public_user(conn, u)


REPLACED = "replaced:"  # login_attempts key of a session ended by a sign-in elsewhere (kept a day, then cleaned up)
REPLACED_MSG = "You were signed out because your account was signed in on another device."


def end_other_sessions(conn, user_id):
    """A student can be signed in on one device only: a new sign-in ends the others. Each ended
    session is remembered for a day, so that device is told why it was signed out."""
    now = clock.now().strftime("%Y-%m-%d %H:%M:%S")
    for r in conn.execute("SELECT token FROM sessions WHERE user_id = ?", (user_id,)).fetchall():
        conn.execute("INSERT INTO login_attempts(key, at) VALUES (?, ?)", (REPLACED + r["token"], now))
    conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))


def was_replaced(conn, token):
    """True when this token's session was ended by a sign-in on another device."""
    return bool(token) and row(conn, "SELECT 1 x FROM login_attempts WHERE key = ?", (REPLACED + session_key(token),)) is not None


def logout(conn, token):
    conn.execute("DELETE FROM sessions WHERE token = ?", (session_key(token),))
    conn.commit()


def user_from_token(conn, token):
    if not token:
        return None
    u = row(conn, """SELECT u.* FROM sessions s JOIN users u ON u.id = s.user_id
                     WHERE s.token = ? AND s.expires_at > datetime('now','localtime')
                       AND u.active = 1""", (session_key(token),))
    return public_user(conn, u) if u else None


def public_user(conn, u):
    out = {k: u[k] for k in ("id", "name", "email", "role", "department_id", "phone")}
    out["must_change_password"] = bool(u.get("must_change_password") if hasattr(u, "get") else u["must_change_password"])
    # a faculty member can also be a batch's mentor: while they mentor a batch they work as a mentor
    # (mentor permissions everywhere) and keep their faculty profile (base_role)
    if u["role"] == "faculty" and row(conn, "SELECT 1 x FROM batches WHERE mentor_id = ? LIMIT 1", (u["id"],)):
        out["role"], out["base_role"] = "mentor", "faculty"
    if u["role"] == "student":
        e = row(conn, """SELECT e.batch_id, e.roll_no, b.name batch_name, b.mode
                         FROM enrollments e JOIN batches b ON b.id = e.batch_id
                         WHERE e.student_id = ?""", (u["id"],))
        out.update(e or {})
    return out


# ---------------------------------------------------------------- scoping
def visible_batch_ids(conn, user):
    """Batches this user is allowed to see."""
    role = user["role"]
    if role in VIEW_ALL_ROLES:
        q, p = "SELECT id FROM batches", ()
    elif role == "dept_head":
        q, p = "SELECT id FROM batches WHERE department_id = ?", (user["department_id"],)
    elif role == "mentor":
        q = """SELECT id FROM batches WHERE mentor_id = ?
               UNION SELECT batch_id FROM faculty_batches WHERE faculty_id = ?"""
        p = (user["id"], user["id"])
    elif role == "faculty":
        q, p = "SELECT DISTINCT batch_id id FROM faculty_batches WHERE faculty_id = ?", (user["id"],)
    else:
        q, p = "SELECT batch_id id FROM enrollments WHERE student_id = ?", (user["id"],)
    return {r["id"] for r in rows(conn, q, p)}


def visible_department_ids(conn, user):
    if user["role"] in VIEW_ALL_ROLES:
        return {r["id"] for r in rows(conn, "SELECT id FROM departments")}
    if user["role"] == "dept_head":
        return {user["department_id"]}
    bids = visible_batch_ids(conn, user)
    out = set()
    if bids:
        q = "SELECT DISTINCT department_id FROM batches WHERE id IN (%s)" % ",".join("?" * len(bids))
        out = {r["department_id"] for r in rows(conn, q, tuple(bids))}
    if user["role"] in ("faculty", "mentor"):  # the departments they work in
        out |= {r["department_id"] for r in rows(conn, "SELECT department_id FROM user_departments WHERE user_id = ?",
                                                  (user["id"],))}
    return out


def can_see_student(conn, user, student_id):
    if user["role"] == "student":
        return user["id"] == student_id
    e = row(conn, "SELECT batch_id FROM enrollments WHERE student_id = ?", (student_id,))
    return bool(e) and e["batch_id"] in visible_batch_ids(conn, user)


def require(cond, msg="You do not have permission for this action."):
    if not cond:
        raise Forbidden(msg)
