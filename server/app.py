"""HTTP API + static file server (Python standard library only).

Run:  python run.py          (then open http://localhost:8000)
"""
import csv
import io
import json
import mimetypes
import os
import re
import secrets
import traceback
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from . import assistant, auth, reports, scheduler, scoring, security
from .auth import Forbidden, require
from .db import ROOT, acquire, bump_version, connect, ensure_schema, get_settings, init_db, release, row, rows

WEB = ROOT / "public"  # also served directly by the Vercel CDN
ROUTES = []


def route(method, pattern, roles=None, public=False):
    rx = re.compile("^" + pattern + "$")

    def deco(fn):
        ROUTES.append((method, rx, fn, roles, public))
        return fn
    return deco


class ApiError(Exception):
    def __init__(self, status, msg):
        super().__init__(msg)
        self.status, self.msg = status, msg


def _now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _int(v, default=None):
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


# ================================================================ auth
@route("POST", "/api/login", public=True)
def login(ctx):
    b = ctx.body
    email = (b.get("email") or "").strip()
    security.check_login_allowed(ctx.conn, email, ctx.ip)  # raises RateLimited -> 429
    res = auth.login(ctx.conn, email, b.get("password", ""))
    if not res:
        security.record_failed_login(ctx.conn, email, ctx.ip)
        raise ApiError(401, "Invalid email or password.")
    security.clear_failed_logins(ctx.conn, email)
    ctx.conn.commit()
    ctx.start_session(res[0])  # httpOnly cookie; the browser never sees the token itself
    out = {"user": res[1]}
    if b.get("want_token"):  # API clients and tests use a bearer token instead of cookies
        out["token"] = res[0]
    return out


@route("POST", "/api/logout", public=True)
def logout(ctx):
    tok = ctx.token or (ctx.handler._cookies().get("sk_session"))
    if tok:
        auth.logout(ctx.conn, tok)
    ctx.end_session()
    return {"ok": True}


@route("POST", "/api/me/password")
def change_own_password(ctx):
    """Change your own password (also clears the 'must change on first login' flag)."""
    b, u = ctx.body, ctx.user
    full = row(ctx.conn, "SELECT password_hash FROM users WHERE id = ?", (u["id"],))
    if not auth.verify_password(b.get("current") or "", full["password_hash"]):
        raise ApiError(400, "Your current password is not correct.")
    new = b.get("new") or ""
    problem = security.check_password_rules(new, u["email"])
    if problem:
        raise ApiError(400, problem)
    if new == (b.get("current") or ""):
        raise ApiError(400, "Choose a password different from the current one.")
    security.set_password(ctx.conn, u["id"], new, must_change=False, keep_session=ctx.token)
    security.audit(ctx, "password.change_own", u["email"])
    ctx.conn.commit()
    return {"ok": True}


@route("POST", "/api/password/forgot", public=True)
def forgot_password(ctx):
    """Email a one-hour reset link. Always answers the same way, so it can't reveal who has an account."""
    if not security.email_enabled():
        raise ApiError(400, "Password reset by email isn't set up yet. Please ask your admin to reset your password.")
    email = (ctx.body.get("email") or "").strip().lower()
    security.check_login_allowed(ctx.conn, email, ctx.ip)
    u = row(ctx.conn, "SELECT id, name, email FROM users WHERE lower(email) = ? AND active = 1", (email,))
    if u and security.reset_requests_recent(ctx.conn, email) < security.RESET_MAX_PER_EMAIL:
        security.record_reset_request(ctx.conn, email)
        token = security.create_reset(ctx.conn, u["id"])
        ctx.conn.commit()
        base = os.environ.get("APP_URL") or f"{'https' if ctx.secure else 'http'}://{ctx.handler.headers.get('Host', 'localhost')}"
        link = f"{base.rstrip('/')}/#/reset?token={token}"
        security.send_email(u["email"], "Reset your Skillage password", f"""
            <p>Hi {u['name'].split()[0]},</p>
            <p>Use the link below to choose a new password for the Skillage Assessment Tracker.
               It works once and expires in {security.RESET_HOURS} hour.</p>
            <p><a href="{link}">Choose a new password</a></p>
            <p>If you didn't ask for this, you can ignore this email.</p>""")
    return {"ok": True, "message": "If that email has an account, a reset link is on its way."}


@route("POST", "/api/password/reset", public=True)
def reset_password_with_token(ctx):
    b = ctx.body
    uid = security.consume_reset(ctx.conn, b.get("token"))
    if not uid:
        raise ApiError(400, "This reset link is invalid or has expired. Ask for a new one.")
    u = row(ctx.conn, "SELECT email FROM users WHERE id = ?", (uid,))
    problem = security.check_password_rules(b.get("password"), u["email"])
    if problem:
        ctx.conn.rollback()
        raise ApiError(400, problem)
    security.set_password(ctx.conn, uid, b["password"], must_change=False)
    ctx.conn.commit()
    return {"ok": True}


@route("GET", "/api/cron/cleanup", public=True)
def cron_cleanup(ctx):
    """Daily housekeeping (Vercel Cron). Requires CRON_SECRET when one is configured."""
    secret = os.environ.get("CRON_SECRET")
    if secret and (ctx.handler.headers.get("Authorization") or "") != f"Bearer {secret}":
        raise ApiError(401, "Not allowed.")
    return {"ok": True, "removed": security.cleanup(ctx.conn)}


def demo_mode():
    """One-click demo logins: on for local runs, off for a deployed (Postgres) copy unless SKILLAGE_DEMO=1."""
    v = os.environ.get("SKILLAGE_DEMO")
    if v is not None:
        return v == "1"
    from .db import using_postgres
    return not using_postgres()


@route("GET", "/api/config", public=True)
def public_config(ctx):
    return {"demo": demo_mode(), "password_reset": security.email_enabled()}


@route("GET", "/api/admin/audit", roles={"admin", "academic_head"})
def audit_log(ctx):
    """Recent changes: who did what, from where (newest first)."""
    page, per = max(1, _int(ctx.q("page"), 1)), 50
    q = (ctx.q("q") or "").strip().lower()
    where, params = "", []
    if q:
        where = "WHERE lower(a.action) LIKE ? OR lower(a.target) LIKE ? OR lower(COALESCE(u.name,'')) LIKE ?"
        params = [f"%{q}%"] * 3
    total = row(ctx.conn, f"SELECT COUNT(*) n FROM audit_log a LEFT JOIN users u ON u.id = a.user_id {where}", params)["n"]
    items = rows(ctx.conn, f"""SELECT a.*, u.name user_name, u.role user_role FROM audit_log a
                              LEFT JOIN users u ON u.id = a.user_id {where}
                              ORDER BY a.id DESC LIMIT {per} OFFSET {(page - 1) * per}""", params)
    return {"items": items, "total": total, "page": page, "per": per}


@route("GET", "/api/me")
def me(ctx):
    return ctx.user


@route("GET", "/api/meta")
def meta(ctx):
    allowed = auth.visible_batch_ids(ctx.conn, ctx.user)
    ids = ",".join(map(str, allowed)) or "-1"
    everyone = ctx.user["role"] in auth.HEAD_ROLES
    depts = auth.visible_department_ids(ctx.conn, ctx.user)
    dids = ",".join(str(int(d)) for d in depts if d) or "-1"
    # admin / academic head see every department and staff member; others only their own area
    staff_scope = "" if everyone else f"""AND (department_id IN ({dids})
                     OR id IN (SELECT faculty_id FROM faculty_batches WHERE batch_id IN ({ids}))
                     OR id IN (SELECT mentor_id FROM batches WHERE id IN ({ids}) AND mentor_id IS NOT NULL))"""
    return {
        "departments": rows(ctx.conn, "SELECT * FROM departments " + ("" if everyone else f"WHERE id IN ({dids}) ")
                            + "ORDER BY name"),
        "batches": rows(ctx.conn, f"""SELECT b.*, d.name department_name, u.name mentor_name,
                        (SELECT COUNT(*) FROM enrollments e JOIN users su ON su.id=e.student_id WHERE su.active=1 AND e.batch_id=b.id) students
                        FROM batches b JOIN departments d ON d.id=b.department_id
                        LEFT JOIN users u ON u.id=b.mentor_id WHERE b.id IN ({ids}) ORDER BY b.name"""),
        "staff": rows(ctx.conn, f"""SELECT id, name, role, department_id FROM users
                                   WHERE role IN ('faculty','mentor') AND active=1 {staff_scope} ORDER BY name"""),
        "batch_subjects": rows(ctx.conn, f"""SELECT batch_id, subject FROM batch_subjects
                               WHERE batch_id IN ({ids}) ORDER BY subject"""),
        "faculty_batches": rows(ctx.conn, f"""SELECT fb.*, u.name faculty_name FROM faculty_batches fb
                                JOIN users u ON u.id=fb.faculty_id WHERE fb.batch_id IN ({ids})"""),
        "settings": get_settings(ctx.conn),
        "report_kinds": list(auth.REPORT_ACCESS.get(ctx.user["role"],
                                                    ("mentors", "faculty", "students", "batches", "departments"))),
        "ai_enabled": bool(os.environ.get("ANTHROPIC_API_KEY")),
    }


# ================================================================ dashboard
@route("GET", "/api/dashboard")
def dashboard(ctx):
    c, u = ctx.conn, ctx.user
    allowed = auth.visible_batch_ids(c, u)
    ids = ",".join(map(str, allowed)) or "-1"
    today = datetime.now().strftime("%Y-%m-%d")
    upcoming = scheduler.list_events(c, today + " 00:00:00",
                                     (datetime.now() + timedelta(days=7)).strftime("%Y-%m-%d 23:59:59"),
                                     allowed, u)
    if u["role"] == "faculty":
        # a faculty member's own schedule: sessions they host or booked, plus staff-wide
        # meetings/events (no batch) for their department or for everyone
        upcoming = [e for e in upcoming if u["id"] in (e["host_id"], e["created_by"]) or (
            e["batch_id"] is None and e["department_id"] in (None, u["department_id"]))]
    out = {"announcements": _announcements_for(c, u)[:10], "upcoming": upcoming[:100]}
    if u["role"] == "student":
        out["me"] = reports.student_detail(c, u["id"])
        return out
    own = " AND created_by = %d" % u["id"] if u["role"] == "faculty" else ""
    stats = row(c, f"""SELECT
        (SELECT COUNT(*) FROM enrollments e JOIN users su ON su.id=e.student_id WHERE su.active=1 AND e.batch_id IN ({ids})) students,
        (SELECT COUNT(*) FROM tasks WHERE batch_id IN ({ids}){own}) activities,
        (SELECT COUNT(*) FROM tasks WHERE batch_id IN ({ids}){own} AND assigned_on >= '{(datetime.now() - timedelta(days=7)):%Y-%m-%d}') activities_week,
        (SELECT COUNT(*) FROM submissions s JOIN tasks t ON t.id=s.task_id
           WHERE t.batch_id IN ({ids}) AND s.submitted_at IS NOT NULL AND s.score IS NULL
           {"AND t.created_by = %d" % u["id"] if u["role"] in ("faculty", "mentor") else ""}) pending_evaluations""")
    stats["batches"] = len(allowed)
    data = [s for s in scoring.compute_all(c).values() if s["batch_id"] in allowed]
    stats["at_risk"] = sum(1 for s in data if s["band"] == "at_risk")
    scored = [s["composite"] for s in data if s["composite"] is not None]
    stats["avg_score"] = round(sum(scored) / len(scored), 1) if scored else None
    out["stats"] = stats
    out["best"] = scoring.best_students(c, allowed)
    out["leaderboard"] = scoring.leaderboard(c, "skillage", limit=10, allowed_batches=allowed)
    return out


# ================================================================ tasks
@route("GET", "/api/tasks")
def list_tasks(ctx):
    c, u = ctx.conn, ctx.user
    allowed = auth.visible_batch_ids(c, u)
    bid = _int(ctx.q("batch_id"))
    ids = [bid] if bid and bid in allowed else list(allowed)
    idq = ",".join(map(str, ids)) or "-1"
    extra = ""
    # faculty see only the tasks they gave; mentors see every task in their batches;
    # department and academic heads see everything in scope
    if ctx.q("mine") == "1" or u["role"] == "faculty":
        extra = " AND t.created_by = %d" % u["id"]
    if ctx.q("kind") in ("assignment", "class_activity"):
        extra += " AND t.kind = '%s'" % ctx.q("kind")
    base = f"""SELECT t.*, b.name batch_name, b.mode, u.name created_by_name,
               (SELECT COUNT(*) FROM enrollments e WHERE e.batch_id=t.batch_id) roster,
               (SELECT COUNT(*) FROM submissions s WHERE s.task_id=t.id AND s.submitted_at IS NOT NULL) submitted,
               (SELECT COUNT(*) FROM submissions s WHERE s.task_id=t.id AND s.score IS NOT NULL) evaluated
               FROM tasks t JOIN batches b ON b.id=t.batch_id JOIN users u ON u.id=t.created_by
               WHERE t.batch_id IN ({idq}){extra}"""
    if u["role"] == "student":
        return rows(c, f"""SELECT x.*, s.submitted_at my_submitted_at, s.score my_score,
                   s.feedback my_feedback, s.content my_content, s.link my_link
                   FROM ({base}) x LEFT JOIN submissions s ON s.task_id=x.id AND s.student_id=?
                   ORDER BY x.assigned_on DESC""", (u["id"],))
    # paged: the page asks for 100 at a time and shows "Load more" while there are more
    limit, offset = min(300, max(1, _int(ctx.q("limit"), 300))), max(0, _int(ctx.q("offset"), 0))
    return rows(c, base + f" ORDER BY t.assigned_on DESC, t.id DESC LIMIT {limit} OFFSET {offset}")


@route("POST", "/api/tasks", roles=auth.TASK_CREATOR_ROLES)
def create_task(ctx):
    c, u, b = ctx.conn, ctx.user, ctx.body
    bid = _int(b.get("batch_id"))
    require(bid in auth.visible_batch_ids(c, u), "You can only give tasks to your own batches.")
    if not (b.get("title") or "").strip():
        raise ApiError(400, "Title is required.")
    kind = b.get("kind", "assignment")
    if kind not in ("assignment", "class_activity"):
        raise ApiError(400, "Invalid kind.")
    if kind == "assignment" and not b.get("due_date"):
        raise ApiError(400, "Assignments need a due date.")
    due = b.get("due_date")
    if due:
        due = due.replace("T", " ")
        due = due if len(due) > 10 else due + " 23:59:59"
        due = due if len(due) > 16 else due + ":00"
    cur = c.execute("""INSERT INTO tasks(title, description, kind, category, batch_id, created_by,
                       max_score, weight, assigned_on, due_date) VALUES (?,?,?,?,?,?,?,?,?,?)""",
                    (b["title"].strip(), b.get("description"), kind, b.get("category") or "General",
                     bid, u["id"], float(b.get("max_score") or 10), float(b.get("weight") or 1),
                     (b.get("assigned_on") or _now()).replace("T", " "), due if kind == "assignment" else None))
    c.commit()
    bump_version()
    return {"id": cur.lastrowid}


def _task_for(ctx, task_id):
    t = row(ctx.conn, """SELECT t.*, b.name batch_name, b.mode, u.name created_by_name FROM tasks t
                         JOIN batches b ON b.id=t.batch_id JOIN users u ON u.id=t.created_by
                         WHERE t.id=?""", (task_id,))
    if not t:
        raise ApiError(404, "Task not found.")
    require(t["batch_id"] in auth.visible_batch_ids(ctx.conn, ctx.user))
    if ctx.user["role"] == "faculty":
        require(t["created_by"] == ctx.user["id"], "Faculty can only open tasks they created.")
    return t


@route("GET", r"/api/tasks/(\d+)")
def get_task(ctx, task_id):
    t = _task_for(ctx, int(task_id))
    if ctx.user["role"] == "student":
        t["my"] = row(ctx.conn, "SELECT * FROM submissions WHERE task_id=? AND student_id=?",
                      (t["id"], ctx.user["id"]))
        return t
    t["roster"] = rows(ctx.conn, """SELECT u.id student_id, u.name, e.roll_no, s.id submission_id,
                    s.content, s.link, s.submitted_at, s.score, s.feedback, s.evaluated_at
                    FROM enrollments e JOIN users u ON u.id=e.student_id
                    LEFT JOIN submissions s ON s.task_id=? AND s.student_id=u.id
                    WHERE e.batch_id=? ORDER BY u.name""", (t["id"], t["batch_id"]))
    return t


@route("DELETE", r"/api/tasks/(\d+)", roles=auth.TASK_CREATOR_ROLES)
def delete_task(ctx, task_id):
    t = _task_for(ctx, int(task_id))
    require(t["created_by"] == ctx.user["id"] or ctx.user["role"] in auth.HEAD_ROLES,
            "Only the creator or an academic head can delete a task.")
    ctx.conn.execute("DELETE FROM tasks WHERE id=?", (t["id"],))
    ctx.conn.commit()
    bump_version()
    return {"ok": True}


@route("POST", r"/api/tasks/(\d+)/submit", roles={"student"})
def submit_task(ctx, task_id):
    t = _task_for(ctx, int(task_id))
    if t["kind"] != "assignment":
        raise ApiError(400, "Class activities are evaluated in class; nothing to submit.")
    b = ctx.body
    if not (b.get("content") or b.get("link")):
        raise ApiError(400, "Add your answer or a link.")
    ex = row(ctx.conn, "SELECT * FROM submissions WHERE task_id=? AND student_id=?", (t["id"], ctx.user["id"]))
    if ex and ex["score"] is not None:
        raise ApiError(400, "Already evaluated; resubmission is closed.")
    ctx.conn.execute("""INSERT INTO submissions(task_id, student_id, content, link, submitted_at)
                        VALUES (?,?,?,?,?) ON CONFLICT(task_id, student_id) DO UPDATE SET
                        content=excluded.content, link=excluded.link, submitted_at=excluded.submitted_at""",
                     (t["id"], ctx.user["id"], b.get("content"), b.get("link"), _now()))
    ctx.conn.commit()
    bump_version()
    late = bool(t["due_date"] and _now() > t["due_date"])
    return {"ok": True, "late": late}


@route("POST", r"/api/tasks/(\d+)/evaluate", roles=auth.TASK_CREATOR_ROLES)
def evaluate_task(ctx, task_id):
    """Bulk grading. Works for both kinds:
    assignments -> grade submitted work; class activities -> record in-class scores
    for the whole roster at once (blank = absent = 0 once evaluated)."""
    t = _task_for(ctx, int(task_id))
    roster = {r["student_id"] for r in rows(ctx.conn, "SELECT student_id FROM enrollments WHERE batch_id=?",
                                            (t["batch_id"],))}
    n = 0
    for g in ctx.body.get("grades", []):
        sid = _int(g.get("student_id"))
        if sid not in roster:
            continue
        score = g.get("score")
        if score in (None, ""):
            continue
        score = float(score)
        if not 0 <= score <= t["max_score"]:
            raise ApiError(400, f"Scores must be between 0 and {t['max_score']:g}.")
        if t["kind"] == "assignment":
            ex = row(ctx.conn, "SELECT id FROM submissions WHERE task_id=? AND student_id=?", (t["id"], sid))
            if not ex:
                continue  # cannot grade work that was never submitted
        ctx.conn.execute("""INSERT INTO submissions(task_id, student_id, score, feedback, evaluated_by, evaluated_at)
                            VALUES (?,?,?,?,?,?) ON CONFLICT(task_id, student_id) DO UPDATE SET
                            score=excluded.score, feedback=excluded.feedback,
                            evaluated_by=excluded.evaluated_by, evaluated_at=excluded.evaluated_at""",
                         (t["id"], sid, score, g.get("feedback"), ctx.user["id"], _now()))
        n += 1
    ctx.conn.commit()
    bump_version()
    return {"ok": True, "evaluated": n}


# ================================================================ rankings
@route("GET", "/api/leaderboard")
def get_leaderboard(ctx):
    allowed = auth.visible_batch_ids(ctx.conn, ctx.user)
    scope = ctx.q("scope") or "skillage"
    return scoring.leaderboard(ctx.conn, scope, _int(ctx.q("id")), ctx.q("mode") or None,
                               _int(ctx.q("limit"), 25), allowed,
                               eligible_only=ctx.q("all") != "1")


@route("GET", "/api/best")
def get_best(ctx):
    return scoring.best_students(ctx.conn, auth.visible_batch_ids(ctx.conn, ctx.user))


# ================================================================ reports
REPORTS = {"mentors": reports.mentor_report, "faculty": reports.faculty_report,
           "batches": reports.batch_report, "departments": reports.department_report}


@route("GET", r"/api/reports/(mentors|faculty|batches|departments|students)(\.csv)?", roles=auth.STAFF_ROLES)
def get_report(ctx, kind, csv_ext):
    c, u = ctx.conn, ctx.user
    role = u["role"]
    if role in auth.REPORT_ACCESS:
        require(kind in auth.REPORT_ACCESS[role], "This report is not available for your role.")
    allowed = auth.visible_batch_ids(c, u)
    if kind == "batches" and role == "mentor":
        # a mentor's batch report covers the batches they mentor, not every batch they teach
        allowed = {r["id"] for r in rows(c, "SELECT id FROM batches WHERE mentor_id = ?", (u["id"],))}
    if kind == "students":
        data = reports.student_report(c, allowed, _int(ctx.q("batch_id")))
    else:
        data = reports.faculty_report(c, allowed, {u["department_id"]}) if kind == "faculty" and role == "dept_head" \
            else REPORTS[kind](c, allowed)
    if kind in ("faculty", "mentors") and role in auth.REPORT_ACCESS:
        data = [r for r in data if r["id"] == u["id"]]  # only their own row
    if kind == "students" and ctx.q("q"):
        q = ctx.q("q").strip().lower()
        data = [r for r in data if q in (r["name"] + " " + str(r["roll_no"])).lower()]
    if csv_ext:  # the download always has every row
        return RawResponse(reports.to_csv(data), "text/csv",
                           {"Content-Disposition": f'attachment; filename="{kind}_report_{datetime.now():%Y%m%d}.csv"'})
    if kind == "students" and ctx.q("page") is not None:  # on screen: 50 a page
        page, per = max(1, _int(ctx.q("page"), 1)), min(200, max(10, _int(ctx.q("per"), 50)))
        return {"generated_at": _now(), "rows": data[(page - 1) * per: page * per], "total": len(data),
                "page": page, "per": per}
    return {"generated_at": _now(), "rows": data}


@route("GET", r"/api/students/(\d+)")
def get_student(ctx, sid):
    sid = int(sid)
    require(auth.can_see_student(ctx.conn, ctx.user, sid))
    d = reports.student_detail(ctx.conn, sid)
    if not d:
        raise ApiError(404, "Student not found.")
    return d


# ================================================================ schedule
@route("GET", "/api/events")
def get_events(ctx):
    start = ctx.q("from") or datetime.now().strftime("%Y-%m-%d")
    end = ctx.q("to") or (datetime.now() + timedelta(days=7)).strftime("%Y-%m-%d")
    allowed = auth.visible_batch_ids(ctx.conn, ctx.user)
    bid = _int(ctx.q("batch_id"))
    if bid:
        require(bid in allowed)
        return scheduler.list_events(ctx.conn, start, end, {bid})
    return scheduler.list_events(ctx.conn, start, end, allowed, ctx.user)


@route("POST", "/api/events", roles=auth.STAFF_ROLES)
def post_event(ctx):
    b = ctx.body
    if b.get("batch_id"):
        require(_int(b["batch_id"]) in auth.visible_batch_ids(ctx.conn, ctx.user))
    try:
        return scheduler.create_event(ctx.conn, b, ctx.user, force=bool(b.get("force")))
    except ValueError as e:
        raise ApiError(400, str(e))


@route("DELETE", r"/api/events/(\d+)", roles=auth.STAFF_ROLES)
def delete_event(ctx, eid):
    e = row(ctx.conn, "SELECT * FROM events WHERE id=?", (int(eid),))
    if not e:
        raise ApiError(404, "Not found")
    require(e["created_by"] == ctx.user["id"] or ctx.user["role"] in auth.HEAD_ROLES | {"dept_head"})
    ctx.conn.execute("DELETE FROM events WHERE id=?", (e["id"],))
    ctx.conn.commit()
    bump_version()
    return {"ok": True}


@route("POST", "/api/timetable/generate", roles={"admin", "academic_head", "dept_head", "mentor"})
def gen_timetable(ctx):
    b = ctx.body
    bid = _int(b.get("batch_id"))
    require(bid in auth.visible_batch_ids(ctx.conn, ctx.user))
    try:
        return scheduler.generate_timetable(ctx.conn, bid, b.get("week_start") or datetime.now().strftime("%Y-%m-%d"),
                                            b.get("days") or [0, 1, 2, 3, 4], b.get("slots") or [],
                                            b.get("requirements") or [], bool(b.get("commit")), ctx.user)
    except (ValueError, KeyError) as e:
        raise ApiError(400, str(e))


# ================================================================ announcements
def _announcements_for(c, u):
    allowed = auth.visible_batch_ids(c, u)
    out = []
    for a in rows(c, """SELECT a.*, u.name author FROM announcements a LEFT JOIN users u ON u.id=a.created_by
                        WHERE a.expires_at IS NULL OR a.expires_at > datetime('now','localtime')
                        ORDER BY a.priority='high' DESC, a.created_at DESC LIMIT 200"""):
        sv = a["scope_value"]
        if u["role"] == "dept_head":
            # department heads: general announcements and their own department's only
            if a["scope"] == "all" or (a["scope"] == "department" and _int(sv) == u["department_id"]):
                out.append(a)
            continue
        ok = (a["scope"] == "all" or a["created_by"] == u["id"] or u["role"] in auth.HEAD_ROLES
              or (a["scope"] == "role" and sv in (u["role"], "staff" if u["role"] in auth.STAFF_ROLES else ""))
              or (a["scope"] == "batch" and _int(sv) in allowed)
              or (a["scope"] == "department" and _int(sv) in auth.visible_department_ids(c, u)))
        if ok:
            out.append(a)
    return out


@route("GET", "/api/announcements")
def get_announcements(ctx):
    return _announcements_for(ctx.conn, ctx.user)


@route("POST", "/api/announcements", roles=auth.ANNOUNCER_ROLES)
def post_announcement(ctx):
    """Admin announces to the whole of Skillage (or any department, role or batch).
    Mentors and faculty announce only to a batch they mentor or teach."""
    b, u, c = ctx.body, ctx.user, ctx.conn
    if not ((b.get("title") or "").strip() and (b.get("body") or "").strip()):
        raise ApiError(400, "Title and message are required.")
    scope = b.get("scope", "all")
    sv = str(b.get("scope_value") or "") or None
    if scope not in ("all", "department", "batch", "role"):
        raise ApiError(400, "Unknown audience.")
    if u["role"] != "admin":
        require(scope == "batch", "Mentors and faculty can announce only to their own batches.")
    if scope == "batch":
        require(_int(sv) in auth.visible_batch_ids(c, u), "You can announce only to batches you mentor or teach.")
    elif scope == "department":
        require(row(c, "SELECT 1 x FROM departments WHERE id = ?", (_int(sv),)) is not None, "Choose a department.")
    elif scope == "role":
        require(sv in ("student", "faculty", "mentor", "staff"), "Choose who should receive it.")
    cur = c.execute("""INSERT INTO announcements(title, body, scope, scope_value, priority, created_by, expires_at)
                       VALUES (?,?,?,?,?,?,?)""",
                    (b["title"], b["body"], scope, sv, b.get("priority") or "normal", u["id"],
                     b.get("expires_at") or None))
    c.commit()
    return {"id": cur.lastrowid}


@route("DELETE", r"/api/announcements/(\d+)", roles=auth.STAFF_ROLES)
def delete_announcement(ctx, aid):
    a = row(ctx.conn, "SELECT * FROM announcements WHERE id=?", (int(aid),))
    require(a and (a["created_by"] == ctx.user["id"] or ctx.user["role"] == "admin"),
            "Only the person who posted it or an admin can delete this announcement.")
    ctx.conn.execute("DELETE FROM announcements WHERE id=?", (a["id"],))
    ctx.conn.commit()
    return {"ok": True}


# ================================================================ refer & earn
REF_STATUSES = ("new", "contacted", "enrolled", "not_interested")


def referral_code(uid):
    return f"SK{uid:04d}"


def _digits(phone):
    return re.sub(r"\D", "", phone or "")[-10:]


@route("GET", "/api/referrals/mine")
def my_referrals(ctx):
    c, u = ctx.conn, ctx.user
    items = rows(c, "SELECT * FROM referrals WHERE referrer_id = ? ORDER BY id DESC", (u["id"],))
    earned = sum(r["reward"] or 0 for r in items if r["status"] == "enrolled")
    paid = sum(r["reward"] or 0 for r in items if r["paid_at"])
    return {"code": referral_code(u["id"]), "reward": get_settings(c).get("referral_reward", 1000),
            "courses": [d["name"] for d in rows(c, "SELECT name FROM departments ORDER BY name")],
            "items": items,
            "stats": {"referred": len(items), "enrolled": sum(1 for r in items if r["status"] == "enrolled"),
                      "earned": earned, "paid": paid, "pending": earned - paid}}


@route("POST", "/api/referrals")
def create_referral(ctx):
    c, u, b = ctx.conn, ctx.user, ctx.body
    if u["role"] == "admin":
        raise ApiError(403, "The admin account manages referrals rather than making them.")
    name = (b.get("name") or "").strip()
    phone = _digits(b.get("phone"))
    email = (b.get("email") or "").strip().lower() or None
    if not name:
        raise ApiError(400, "Enter your friend's name.")
    if len(phone) != 10:
        raise ApiError(400, "Enter a 10-digit mobile number.")
    if email and not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
        raise ApiError(400, "Enter a valid email address, or leave it blank.")
    for r in rows(c, "SELECT phone, email, status FROM referrals WHERE status != 'not_interested'"):
        if _digits(r["phone"]) == phone or (email and r["email"] == email):
            raise ApiError(400, "This person has already been referred.")
    if email and row(c, "SELECT 1 x FROM users WHERE lower(email) = lower(?)", (email,)):
        raise ApiError(400, "This person is already part of Skillage.")
    cur = c.execute("""INSERT INTO referrals(referrer_id, name, phone, email, course, note)
                       VALUES (?,?,?,?,?,?)""", (u["id"], name, phone, email,
                                                 (b.get("course") or "").strip() or None, (b.get("note") or "").strip() or None))
    c.commit()
    return {"id": cur.lastrowid}


@route("GET", "/api/admin/referrals", roles=auth.HEAD_ROLES)
def all_referrals(ctx):
    items = rows(ctx.conn, """SELECT r.*, u.name referrer_name, u.role referrer_role, u.email referrer_email
                              FROM referrals r JOIN users u ON u.id = r.referrer_id ORDER BY r.id DESC""")
    for r in items:
        r["referrer_code"] = referral_code(r["referrer_id"])
    return items


@route("PUT", r"/api/referrals/(\d+)", roles=auth.HEAD_ROLES)
def update_referral(ctx, rid):
    c, b = ctx.conn, ctx.body
    r = row(c, "SELECT * FROM referrals WHERE id = ?", (int(rid),))
    if not r:
        raise ApiError(404, "Referral not found.")
    status, reward, paid_at = r["status"], r["reward"], r["paid_at"]
    if "status" in b:
        if b["status"] not in REF_STATUSES:
            raise ApiError(400, "Unknown status.")
        if paid_at and b["status"] != "enrolled":
            raise ApiError(400, "The reward is already paid, so this referral must stay enrolled.")
        status = b["status"]
        if status == "enrolled" and reward is None:
            reward = get_settings(c).get("referral_reward", 1000)
        if status != "enrolled":
            reward = None
    if b.get("paid"):
        if status != "enrolled":
            raise ApiError(400, "Only enrolled referrals can be paid.")
        paid_at = paid_at or _now()
    c.execute("UPDATE referrals SET status = ?, reward = ?, paid_at = ?, updated_at = ? WHERE id = ?",
              (status, reward, paid_at, _now(), r["id"]))
    c.commit()
    return {"ok": True}


# ================================================================ assistant
@route("POST", "/api/assistant/ask", roles=auth.ASSISTANT_ROLES)
def ask(ctx):
    limit = int(get_settings(ctx.conn).get("ai_daily_limit", 100) or 0)
    if limit:
        today = datetime.now().strftime("%Y-%m-%d")
        used = row(ctx.conn, "SELECT COUNT(*) n FROM assistant_log WHERE user_id = ? AND created_at >= ?",
                   (ctx.user["id"], today))["n"]
        if used >= limit:
            raise ApiError(429, f"You've reached today's limit of {limit} questions. It resets at midnight.")
    return assistant.ask(ctx.conn, ctx.user, ctx.body.get("question", ""))


@route("GET", "/api/assistant/log", roles=auth.HEAD_ROLES)
def ask_log(ctx):
    return rows(ctx.conn, """SELECT l.*, u.name user_name FROM assistant_log l
                             JOIN users u ON u.id=l.user_id ORDER BY l.id DESC LIMIT 100""")


# ================================================================ admin
@route("PUT", "/api/settings", roles={"admin", "academic_head"})
def put_settings(ctx):
    allowed_keys = {"w_assignment", "w_class_activity", "w_timeliness", "w_absolute", "w_percentile",
                    "min_closed_tasks", "min_completion", "at_risk_below", "institute_name",
                    "referral_reward", "ai_daily_limit"}
    for k, v in ctx.body.items():
        if k in allowed_keys:
            ctx.conn.execute("INSERT OR REPLACE INTO settings(key, value) VALUES (?,?)", (k, str(v)))
    ctx.conn.commit()
    bump_version()
    return get_settings(ctx.conn)


# ================================================================ people & structure management
# Admin and academic head manage departments, batches, students and staff here.
# Every write bumps the data version, so dashboards, rankings and reports pick it up at once.
MANAGERS = {"admin", "academic_head"}
STAFF_KINDS = ("faculty", "mentor", "dept_head", "academic_head", "admin")
EMAIL_RX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _temp_password():
    return "Sk-" + secrets.token_urlsafe(6)


def _clean_email(v):
    v = (v or "").strip().lower()
    if not EMAIL_RX.match(v):
        raise ApiError(400, "Enter a valid email address.")
    return v


def _guard_admin_target(ctx, role):
    if role == "admin" and ctx.user["role"] != "admin":
        raise ApiError(403, "Only an admin can create or change admin accounts.")


def _email_free(c, email, uid=None):
    ex = row(c, "SELECT id FROM users WHERE lower(email) = lower(?)", (email,))
    if ex and ex["id"] != uid:
        raise ApiError(400, f"{email} is already registered.")


def _batch(c, bid):
    b = row(c, "SELECT * FROM batches WHERE id = ?", (_int(bid),))
    if not b:
        raise ApiError(400, "Choose a valid batch.")
    return b


def _next_roll(c, batch):
    code = row(c, "SELECT code FROM departments WHERE id = ?", (batch["department_id"],))["code"]
    n = row(c, "SELECT COUNT(*) n FROM enrollments WHERE batch_id = ?", (batch["id"],))["n"]
    while True:
        n += 1
        roll = f"{code}{batch['id']:02d}{n:03d}"
        if not row(c, "SELECT 1 x FROM enrollments WHERE roll_no = ?", (roll,)):
            return roll


def _check_mentor(c, mid):
    if mid in (None, ""):
        return None
    m = row(c, "SELECT id FROM users WHERE id = ? AND role = 'mentor' AND active = 1", (_int(mid),))
    if not m:
        raise ApiError(400, "Choose an active mentor.")
    return m["id"]


def _add_student(c, b):
    name = (b.get("name") or "").strip()
    if not name:
        raise ApiError(400, "Name is required.")
    email = _clean_email(b.get("email"))
    _email_free(c, email)
    batch = _batch(c, b.get("batch_id"))
    roll = (b.get("roll_no") or "").strip() or _next_roll(c, batch)
    if row(c, "SELECT 1 x FROM enrollments WHERE roll_no = ?", (roll,)):
        raise ApiError(400, f"Roll number {roll} is already used.")
    pw = (b.get("password") or "").strip() or _temp_password()
    uid = c.execute("""INSERT INTO users(name, email, password_hash, role, department_id, phone)
                       VALUES (?,?,?,?,?,?)""", (name, email, auth.hash_password(pw), "student",
                                                 batch["department_id"], (b.get("phone") or "").strip() or None)).lastrowid
    c.execute("INSERT INTO enrollments(student_id, batch_id, roll_no, joined_on) VALUES (?,?,?,?)",
              (uid, batch["id"], roll, datetime.now().strftime("%Y-%m-%d")))
    c.execute("UPDATE users SET must_change_password = 1 WHERE id = ?", (uid,))  # choose own at first login
    return {"id": uid, "email": email, "roll_no": roll, "password": pw,
            "generated": not (b.get("password") or "").strip()}


@route("GET", "/api/admin/overview", roles=MANAGERS)
def admin_overview(ctx):
    c = ctx.conn
    counts = row(c, """SELECT
        (SELECT COUNT(*) FROM users u JOIN enrollments e ON e.student_id=u.id WHERE u.active=1) students,
        (SELECT COUNT(*) FROM users WHERE role='faculty' AND active=1) faculty,
        (SELECT COUNT(*) FROM users WHERE role='mentor' AND active=1) mentors,
        (SELECT COUNT(*) FROM users WHERE role IN ('dept_head','academic_head','admin') AND active=1) leaders,
        (SELECT COUNT(*) FROM batches) batches,
        (SELECT COUNT(*) FROM departments) departments""")
    issues = []
    for b in rows(c, "SELECT id, name FROM batches WHERE mentor_id IS NULL ORDER BY name"):
        issues.append({"kind": "no_mentor", "batch_id": b["id"], "text": f"{b['name']} has no mentor"})
    for r in rows(c, """SELECT b.id, b.name, bs.subject FROM batch_subjects bs JOIN batches b ON b.id = bs.batch_id
                        WHERE NOT EXISTS (SELECT 1 FROM faculty_batches fb
                                          WHERE fb.batch_id = bs.batch_id AND fb.subject = bs.subject)
                        ORDER BY b.name, bs.subject"""):
        issues.append({"kind": "no_faculty", "batch_id": r["id"], "subject": r["subject"],
                       "text": f"{r['name']}: {r['subject']} has no teacher"})
    for b in rows(c, """SELECT id, name FROM batches WHERE id NOT IN
                        (SELECT e.batch_id FROM enrollments e JOIN users u ON u.id=e.student_id WHERE u.active=1)
                        ORDER BY name"""):
        issues.append({"kind": "no_students", "batch_id": b["id"], "text": f"{b['name']} has no students yet"})
    for u in rows(c, """SELECT id, name FROM users WHERE role='faculty' AND active=1
                        AND id NOT IN (SELECT faculty_id FROM faculty_batches) ORDER BY name"""):
        issues.append({"kind": "idle_faculty", "user_id": u["id"], "text": f"{u['name']} is not teaching any batch"})
    for u in rows(c, """SELECT id, name FROM users WHERE role='mentor' AND active=1
                        AND id NOT IN (SELECT mentor_id FROM batches WHERE mentor_id IS NOT NULL) ORDER BY name"""):
        issues.append({"kind": "idle_mentor", "user_id": u["id"], "text": f"{u['name']} is not mentoring any batch"})
    recent = rows(c, """SELECT u.id, u.name, u.role, u.created_at, b.name batch_name FROM users u
                        LEFT JOIN enrollments e ON e.student_id=u.id LEFT JOIN batches b ON b.id=e.batch_id
                        ORDER BY u.id DESC LIMIT 8""")
    return {"counts": counts, "issues": issues, "recent": recent, "batches": _batches_full(c)}


def _batches_full(c):
    out = rows(c, """SELECT b.*, d.name department_name, d.code department_code, m.name mentor_name,
                     (SELECT COUNT(*) FROM enrollments e JOIN users u ON u.id=e.student_id
                        WHERE e.batch_id=b.id AND u.active=1) students,
                     (SELECT COUNT(*) FROM tasks t WHERE t.batch_id=b.id) tasks
                     FROM batches b JOIN departments d ON d.id=b.department_id
                     LEFT JOIN users m ON m.id=b.mentor_id ORDER BY d.name, b.name""")
    teach = rows(c, """SELECT fb.batch_id, fb.faculty_id, fb.subject, u.name faculty_name FROM faculty_batches fb
                       JOIN users u ON u.id=fb.faculty_id ORDER BY fb.subject""")
    subs = rows(c, "SELECT batch_id, subject FROM batch_subjects ORDER BY subject")
    for b in out:
        b["teachers"] = [t for t in teach if t["batch_id"] == b["id"]]
        b["subjects"] = [{"subject": x["subject"], "teachers": [t for t in b["teachers"] if t["subject"] == x["subject"]]}
                         for x in subs if x["batch_id"] == b["id"]]
        b["class_days"] = _days_list(b["class_days"])
    return out


@route("GET", "/api/admin/batches", roles=MANAGERS)
def admin_batches(ctx):
    return _batches_full(ctx.conn)


@route("GET", "/api/admin/users", roles=MANAGERS)
def admin_users(ctx):
    c = ctx.conn
    if ctx.q("kind") == "students":
        # searched and paged on the server (50 a page), so the page stays fast with thousands of students
        where, params = ["u.role='student'"], []
        if ctx.q("q"):
            where.append("(lower(u.name) LIKE ? OR lower(u.email) LIKE ? OR lower(e.roll_no) LIKE ?)")
            params += [f"%{ctx.q('q').strip().lower()}%"] * 3
        if _int(ctx.q("batch_id")):
            where.append("e.batch_id = ?")
            params.append(_int(ctx.q("batch_id")))
        if ctx.q("status") in ("0", "1"):
            where.append("u.active = ?")
            params.append(int(ctx.q("status")))
        base = f"""FROM users u JOIN enrollments e ON e.student_id=u.id
                   JOIN batches b ON b.id=e.batch_id JOIN departments d ON d.id=b.department_id
                   WHERE {' AND '.join(where)}"""
        cols = """SELECT u.id, u.name, u.email, u.phone, u.active, u.created_at, e.roll_no, e.batch_id,
                  b.name batch_name, b.mode, d.name department_name """
        if ctx.q("page") is None:  # full list (scripts and older callers)
            return rows(c, cols + base + " ORDER BY u.active DESC, b.name, u.name", params)
        page, per = max(1, _int(ctx.q("page"), 1)), min(200, max(10, _int(ctx.q("per"), 50)))
        total = row(c, "SELECT COUNT(*) n " + base, params)["n"]
        items = rows(c, cols + base + f" ORDER BY u.active DESC, b.name, u.name LIMIT {per} OFFSET {(page - 1) * per}", params)
        return {"items": items, "total": total, "page": page, "per": per}
    staff = rows(c, f"""SELECT u.id, u.name, u.email, u.phone, u.role, u.active, u.department_id, u.created_at,
                        d.name department_name FROM users u LEFT JOIN departments d ON d.id=u.department_id
                        WHERE u.role IN ({",".join("'%s'" % r for r in STAFF_KINDS)})
                        ORDER BY u.active DESC, u.role, u.name""")
    teach = rows(c, """SELECT fb.faculty_id, fb.batch_id, fb.subject, b.name batch_name FROM faculty_batches fb
                       JOIN batches b ON b.id=fb.batch_id ORDER BY b.name""")
    ment = rows(c, "SELECT id, name, mentor_id FROM batches WHERE mentor_id IS NOT NULL ORDER BY name")
    for s in staff:
        s["teaches"] = [t for t in teach if t["faculty_id"] == s["id"]]
        s["mentoring"] = [{"id": b["id"], "name": b["name"]} for b in ment if b["mentor_id"] == s["id"]]
    return staff


@route("POST", "/api/users", roles=MANAGERS)
def create_user(ctx):
    b, c = ctx.body, ctx.conn
    role = b.get("role") or "student"
    try:
        if role == "student":
            res = _add_student(c, b)
        else:
            if role not in STAFF_KINDS:
                raise ApiError(400, "Unknown role.")
            _guard_admin_target(ctx, role)
            name = (b.get("name") or "").strip()
            if not name:
                raise ApiError(400, "Name is required.")
            email = _clean_email(b.get("email"))
            _email_free(c, email)
            dept = _int(b.get("department_id"))
            if role == "dept_head" and not dept:
                raise ApiError(400, "A department head needs a department.")
            pw = (b.get("password") or "").strip() or _temp_password()
            uid = c.execute("""INSERT INTO users(name, email, password_hash, role, department_id, phone)
                               VALUES (?,?,?,?,?,?)""", (name, email, auth.hash_password(pw), role, dept,
                                                         (b.get("phone") or "").strip() or None)).lastrowid
            # optional first teaching assignment for faculty / mentors
            if role in ("faculty", "mentor") and b.get("batch_id") and (b.get("subject") or "").strip():
                _batch(c, b["batch_id"])
                _require_batch_subject(c, _int(b["batch_id"]), b["subject"].strip())
                c.execute("INSERT INTO faculty_batches(faculty_id, batch_id, subject) VALUES (?,?,?)",
                          (uid, _int(b["batch_id"]), b["subject"].strip()))
            c.execute("UPDATE users SET must_change_password = 1 WHERE id = ?", (uid,))
            res = {"id": uid, "email": email, "password": pw, "generated": not (b.get("password") or "").strip()}
        c.commit()
    except ApiError:
        c.rollback()
        raise
    bump_version()
    return res


@route("PUT", r"/api/users/(\d+)", roles=MANAGERS)
def update_user(ctx, uid):
    c, b, uid = ctx.conn, ctx.body, int(uid)
    u = row(c, "SELECT * FROM users WHERE id = ?", (uid,))
    if not u:
        raise ApiError(404, "User not found.")
    _guard_admin_target(ctx, u["role"])
    fields = {}
    if "name" in b:
        if not (b["name"] or "").strip():
            raise ApiError(400, "Name is required.")
        fields["name"] = b["name"].strip()
    if "email" in b:
        fields["email"] = _clean_email(b["email"])
        _email_free(c, fields["email"], uid)
    if "phone" in b:
        fields["phone"] = (b["phone"] or "").strip() or None
    if "active" in b:
        active = 1 if b["active"] in (True, 1, "1", "true") else 0
        if uid == ctx.user["id"] and not active:
            raise ApiError(400, "You cannot deactivate your own account.")
        fields["active"] = active
    if u["role"] != "student":
        if "role" in b and b["role"] != u["role"]:
            if b["role"] not in STAFF_KINDS:
                raise ApiError(400, "Staff cannot be changed into students.")
            _guard_admin_target(ctx, b["role"])
            if uid == ctx.user["id"]:
                raise ApiError(400, "You cannot change your own role.")
            if u["role"] == "mentor" and row(c, "SELECT 1 x FROM batches WHERE mentor_id = ?", (uid,)):
                raise ApiError(400, "Reassign this mentor's batches before changing the role.")
            fields["role"] = b["role"]
        if "department_id" in b:
            fields["department_id"] = _int(b["department_id"])
        if fields.get("role", u["role"]) == "dept_head" and not fields.get("department_id", u["department_id"]):
            raise ApiError(400, "A department head needs a department.")
    else:
        if "batch_id" in b and _int(b["batch_id"]):
            batch = _batch(c, b["batch_id"])
            c.execute("UPDATE enrollments SET batch_id = ? WHERE student_id = ?", (batch["id"], uid))
            fields["department_id"] = batch["department_id"]
        if "roll_no" in b and (b["roll_no"] or "").strip():
            roll = b["roll_no"].strip()
            ex = row(c, "SELECT student_id FROM enrollments WHERE roll_no = ?", (roll,))
            if ex and ex["student_id"] != uid:
                raise ApiError(400, f"Roll number {roll} is already used.")
            c.execute("UPDATE enrollments SET roll_no = ? WHERE student_id = ?", (roll, uid))
    if fields:
        c.execute("UPDATE users SET " + ", ".join(f"{k} = ?" for k in fields) + " WHERE id = ?",
                  (*fields.values(), uid))
    if fields.get("active") == 0:
        c.execute("DELETE FROM sessions WHERE user_id = ?", (uid,))
    c.commit()
    bump_version()
    return {"ok": True}


@route("POST", r"/api/users/(\d+)/password", roles=MANAGERS)
def reset_password(ctx, uid):
    c, uid = ctx.conn, int(uid)
    u = row(c, "SELECT * FROM users WHERE id = ?", (uid,))
    if not u:
        raise ApiError(404, "User not found.")
    _guard_admin_target(ctx, u["role"])
    pw = (ctx.body.get("password") or "").strip() or _temp_password()
    if ctx.body.get("password"):
        problem = security.check_password_rules(pw, u["email"])
        if problem:
            raise ApiError(400, problem)
    # a password the admin knows is temporary: the person must choose their own at next login
    security.set_password(c, uid, pw, must_change=True, keep_session=ctx.token if uid == ctx.user["id"] else None)
    c.commit()
    return {"email": u["email"], "password": pw}


IMPORT_CHUNK = 50


@route("POST", "/api/users/import", roles=MANAGERS)
def import_students(ctx):
    """CSV lines: name, email, batch (name or id), roll_no (optional), phone (optional).
    A header line is skipped. Each line is added on its own; bad lines are reported.
    Big lists are sent in chunks (IMPORT_CHUNK rows per request, so each request stays well
    inside the hosting time limit); line_offset keeps the reported line numbers right."""
    c, b = ctx.conn, ctx.body
    batches = {r["name"].lower(): r["id"] for r in rows(c, "SELECT id, name FROM batches")}
    default_batch = _int(b.get("batch_id"))
    offset = max(0, _int(b.get("line_offset"), 0))
    lines = list(csv.reader(io.StringIO(b.get("csv") or "")))
    if len([x for x in lines if any(cell.strip() for cell in x)]) > IMPORT_CHUNK + 1:
        raise ApiError(400, f"Send at most {IMPORT_CHUNK} rows per request.")
    created, errors = [], []
    for n, line in enumerate(lines, 1 + offset):
        cells = [x.strip() for x in line]
        if not any(cells):
            continue
        if n == 1 and cells[0].lower() == "name":
            continue
        cells += [""] * (5 - len(cells))
        name, email, batch, roll, phone = cells[:5]
        bid = default_batch if not batch else (_int(batch) or batches.get(batch.lower()))
        try:
            if not bid:
                raise ApiError(400, f"unknown batch '{batch}'")
            res = _add_student(c, {"name": name, "email": email, "batch_id": bid, "roll_no": roll,
                                   "phone": phone, "password": b.get("password")})
            c.commit()
            created.append({"line": n, "name": name, **res})
        except ApiError as e:
            c.rollback()
            errors.append({"line": n, "text": ",".join(line), "error": e.msg})
    if created:
        bump_version()
    return {"created": created, "errors": errors}


@route("POST", "/api/departments", roles=MANAGERS)
def create_department(ctx):
    c, b = ctx.conn, ctx.body
    name, code = (b.get("name") or "").strip(), (b.get("code") or "").strip().upper()
    if not name or not code:
        raise ApiError(400, "Name and short code are required.")
    if row(c, "SELECT 1 x FROM departments WHERE name = ? OR code = ?", (name, code)):
        raise ApiError(400, "A department with that name or code already exists.")
    cur = c.execute("INSERT INTO departments(name, code, modes) VALUES (?,?,?)",
                    (name, code, _clean_modes(b.get("modes", "online,offline"))))
    c.commit()
    bump_version()
    return {"id": cur.lastrowid}


def _clean_modes(v):
    if isinstance(v, str):
        v = v.split(",")
    modes = [m for m in ("online", "offline") if m in {str(x).strip().lower() for x in (v or [])}]
    if not modes:
        raise ApiError(400, "Pick at least one mode (online or offline) for the department.")
    return ",".join(modes)


def _check_mode_allowed(c, dept_id, mode):
    d = row(c, "SELECT name, modes FROM departments WHERE id = ?", (dept_id,))
    if d and mode not in (d["modes"] or "online,offline").split(","):
        raise ApiError(400, f"{d['name']} runs {' and '.join((d['modes'] or '').split(','))} batches only.")


@route("PUT", r"/api/departments/(\d+)", roles=MANAGERS)
def update_department(ctx, did):
    c, b = ctx.conn, ctx.body
    name, code = (b.get("name") or "").strip(), (b.get("code") or "").strip().upper()
    if not name or not code:
        raise ApiError(400, "Name and short code are required.")
    if row(c, "SELECT 1 x FROM departments WHERE (name = ? OR code = ?) AND id != ?", (name, code, int(did))):
        raise ApiError(400, "A department with that name or code already exists.")
    modes = _clean_modes(b.get("modes")) if "modes" in b else \
        (row(c, "SELECT modes FROM departments WHERE id = ?", (int(did),)) or {}).get("modes", "online,offline")
    clash = row(c, "SELECT name, mode FROM batches WHERE department_id = ? AND mode NOT IN (" +
                ",".join("?" * len(modes.split(","))) + ") LIMIT 1", (int(did), *modes.split(",")))
    if clash:
        raise ApiError(400, f"{clash['name']} is an {clash['mode']} batch. Change or remove it before dropping that mode.")
    c.execute("UPDATE departments SET name = ?, code = ?, modes = ? WHERE id = ?", (name, code, modes, int(did)))
    c.commit()
    bump_version()
    return {"ok": True}


@route("DELETE", r"/api/departments/(\d+)", roles=MANAGERS)
def delete_department(ctx, did):
    c, did = ctx.conn, int(did)
    if row(c, "SELECT 1 x FROM batches WHERE department_id = ?", (did,)) or \
       row(c, "SELECT 1 x FROM users WHERE department_id = ? AND role != 'student'", (did,)):
        raise ApiError(400, "Move or remove this department's batches and staff first.")
    c.execute("UPDATE events SET department_id = NULL WHERE department_id = ?", (did,))
    c.execute("DELETE FROM departments WHERE id = ?", (did,))
    c.commit()
    bump_version()
    return {"ok": True}


DAY_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def _days_list(v):
    return [int(x) for x in str(v or "").split(",") if x.strip().isdigit()]


def _clean_days(v):
    if isinstance(v, str):
        v = v.split(",")
    try:
        days = sorted({int(x) for x in (v or []) if str(x).strip() != ""})
    except (TypeError, ValueError):
        raise ApiError(400, "Class days are invalid.")
    if not days or any(d < 0 or d > 6 for d in days):
        raise ApiError(400, "Pick at least one class day.")
    return ",".join(map(str, days))


def _clean_subjects(v):
    if isinstance(v, str):
        v = v.split(",")
    out = []
    for x in v or []:
        x = str(x).strip()
        if x and x.lower() not in [o.lower() for o in out]:
            out.append(x)
    if not out:
        raise ApiError(400, "Add at least one subject.")
    return out


def _require_batch_subject(c, bid, subject):
    if not row(c, "SELECT 1 x FROM batch_subjects WHERE batch_id = ? AND subject = ?", (bid, subject)):
        raise ApiError(400, f"{subject} is not a subject of this batch. Add it to the batch first.")


def _batch_fields(c, b, partial=False):
    f = {}
    if not partial or "class_days" in b:
        f["class_days"] = _clean_days(b.get("class_days"))
    if not partial or "name" in b:
        f["name"] = (b.get("name") or "").strip()
        if not f["name"]:
            raise ApiError(400, "Batch name is required.")
    if not partial or "department_id" in b:
        f["department_id"] = _int(b.get("department_id"))
        if not row(c, "SELECT 1 x FROM departments WHERE id = ?", (f["department_id"],)):
            raise ApiError(400, "Choose a department.")
    if not partial or "mode" in b:
        f["mode"] = b.get("mode")
        if f["mode"] not in ("online", "offline"):
            raise ApiError(400, "Mode must be online or offline.")
    if not partial or "mentor_id" in b:
        f["mentor_id"] = _check_mentor(c, b.get("mentor_id"))
    for k in ("start_date", "end_date"):
        if not partial or k in b:
            f[k] = b.get(k) or None
    if f.get("start_date") and f.get("end_date") and f["end_date"] < f["start_date"]:
        raise ApiError(400, "End date must be after the start date.")
    return f


@route("POST", "/api/batches", roles=MANAGERS)
def create_batch(ctx):
    c = ctx.conn
    f = _batch_fields(c, ctx.body)
    _check_mode_allowed(c, f["department_id"], f["mode"])
    if row(c, "SELECT 1 x FROM batches WHERE name = ?", (f["name"],)):
        raise ApiError(400, f"A batch named {f['name']} already exists.")
    subjects = _clean_subjects(ctx.body.get("subjects"))
    cur = c.execute("INSERT INTO batches(" + ", ".join(f) + ") VALUES (" + ",".join("?" * len(f)) + ")",
                    tuple(f.values()))
    c.executemany("INSERT INTO batch_subjects(batch_id, subject) VALUES (?,?)", [(cur.lastrowid, x) for x in subjects])
    c.commit()
    bump_version()
    return {"id": cur.lastrowid}


@route("PUT", r"/api/batches/(\d+)", roles=MANAGERS)
def update_batch(ctx, bid):
    c, bid = ctx.conn, int(bid)
    cur_b = _batch(c, bid)
    f = _batch_fields(c, ctx.body, partial=True)
    _check_mode_allowed(c, f.get("department_id", cur_b["department_id"]), f.get("mode", cur_b["mode"]))
    if "name" in f and row(c, "SELECT 1 x FROM batches WHERE name = ? AND id != ?", (f["name"], bid)):
        raise ApiError(400, f"A batch named {f['name']} already exists.")
    if "subjects" in ctx.body:
        new = _clean_subjects(ctx.body["subjects"])
        old = [r["subject"] for r in rows(c, "SELECT subject FROM batch_subjects WHERE batch_id = ?", (bid,))]
        gone = [x for x in old if x not in new]
        busy_ = [x for x in gone if row(c, "SELECT 1 x FROM faculty_batches WHERE batch_id = ? AND subject = ?", (bid, x))]
        if busy_:
            raise ApiError(400, f"Remove the teacher from {', '.join(busy_)} before taking it off this batch.")
        c.executemany("DELETE FROM batch_subjects WHERE batch_id = ? AND subject = ?", [(bid, x) for x in gone])
        c.executemany("INSERT OR IGNORE INTO batch_subjects(batch_id, subject) VALUES (?,?)", [(bid, x) for x in new])
    if f:
        c.execute("UPDATE batches SET " + ", ".join(f"{k} = ?" for k in f) + " WHERE id = ?", (*f.values(), bid))
        if "department_id" in f:
            c.execute("""UPDATE users SET department_id = ? WHERE id IN
                         (SELECT student_id FROM enrollments WHERE batch_id = ?)""", (f["department_id"], bid))
    c.commit()
    bump_version()
    return {"ok": True}


@route("DELETE", r"/api/batches/(\d+)", roles=MANAGERS)
def delete_batch(ctx, bid):
    c, bid = ctx.conn, int(bid)
    if row(c, "SELECT 1 x FROM enrollments WHERE batch_id = ?", (bid,)) or \
       row(c, "SELECT 1 x FROM tasks WHERE batch_id = ?", (bid,)):
        raise ApiError(400, "Only empty batches can be deleted. Move its students and remove its tasks first.")
    c.execute("DELETE FROM faculty_batches WHERE batch_id = ?", (bid,))
    c.execute("DELETE FROM batch_subjects WHERE batch_id = ?", (bid,))
    c.execute("DELETE FROM events WHERE batch_id = ?", (bid,))
    c.execute("DELETE FROM batches WHERE id = ?", (bid,))
    c.commit()
    bump_version()
    return {"ok": True}


@route("POST", r"/api/batches/(\d+)/faculty", roles=MANAGERS)
def assign_faculty(ctx, bid):
    c, b = ctx.conn, ctx.body
    batch = _batch(c, bid)
    f = row(c, "SELECT id FROM users WHERE id = ? AND role IN ('faculty','mentor') AND active = 1",
            (_int(b.get("faculty_id")),))
    subject = (b.get("subject") or "").strip()
    if not f:
        raise ApiError(400, "Choose an active faculty member.")
    if not subject:
        raise ApiError(400, "Subject is required.")
    _require_batch_subject(c, batch["id"], subject)
    if row(c, "SELECT 1 x FROM faculty_batches WHERE faculty_id=? AND batch_id=? AND subject=?",
           (f["id"], batch["id"], subject)):
        raise ApiError(400, "This teacher already teaches that subject in this batch.")
    c.execute("INSERT INTO faculty_batches(faculty_id, batch_id, subject) VALUES (?,?,?)",
              (f["id"], batch["id"], subject))
    c.commit()
    bump_version()
    return {"ok": True}


@route("DELETE", r"/api/batches/(\d+)/faculty", roles=MANAGERS)
def unassign_faculty(ctx, bid):
    c = ctx.conn
    c.execute("DELETE FROM faculty_batches WHERE batch_id = ? AND faculty_id = ? AND subject = ?",
              (int(bid), _int(ctx.q("faculty_id")), ctx.q("subject") or ""))
    c.commit()
    bump_version()
    return {"ok": True}


# ================================================================ plumbing
class RawResponse:
    def __init__(self, body, ctype, headers=None):
        self.body, self.ctype, self.headers = body, ctype, headers or {}


class Ctx:
    def __init__(self, handler, conn, user, token, body, query):
        self.handler, self.conn, self.user, self.token, self.body, self._q = handler, conn, user, token, body, query
        self.ip = handler.client_ip()
        self.secure = handler.is_https()
        self.set_cookies = []

    def q(self, k):
        v = self._q.get(k)
        return v[0] if v else None

    def start_session(self, token):
        """Log-in cookies: the session token is httpOnly (scripts can't read it); the CSRF
        token is readable so the page can echo it back in a header on every change."""
        age = auth.SESSION_HOURS * 3600
        sec = "; Secure" if self.secure else ""
        self.set_cookies.append(f"sk_session={token}; Path=/; Max-Age={age}; HttpOnly; SameSite=Lax{sec}")
        self.set_cookies.append(f"sk_csrf={secrets.token_urlsafe(24)}; Path=/; Max-Age={age}; SameSite=Lax{sec}")

    def end_session(self):
        for name in ("sk_session", "sk_csrf"):
            self.set_cookies.append(f"{name}=; Path=/; Max-Age=0; SameSite=Lax")


# Content-Security-Policy: only our own scripts; fonts from Google; no framing by other sites.
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
       "font-src 'self' https://fonts.gstatic.com; img-src 'self' data:; connect-src 'self'; "
       "manifest-src 'self'; worker-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'")
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "microphone=(self), camera=(), geolocation=()",
    "Content-Security-Policy": CSP,
}
MAX_BODY = 5 * 1024 * 1024

# every successful change by staff goes to the audit log, except these routine actions
AUDIT_SKIP = {"login", "logout", "ask", "assistant_ask", "change_own_password", "submit_task", "create_referral"}


def _audit_detail(body):
    out = {}
    for k, v in (body or {}).items():
        if "password" in k.lower() or k in ("token", "current", "new"):
            continue
        if k == "csv":
            out["csv_rows"] = len([x for x in str(v).splitlines() if x.strip()])
        elif k == "grades" and isinstance(v, list):
            out["grades"] = len(v)
        else:
            out[k] = v if not isinstance(v, str) else v[:200]
    return out


class Handler(BaseHTTPRequestHandler):
    server_version = "SkillageTracker/1.0"

    def log_message(self, fmt, *args):
        if os.environ.get("SKILLAGE_QUIET") != "1":
            super().log_message(fmt, *args)

    def do_GET(self):
        self._dispatch("GET")

    def do_POST(self):
        self._dispatch("POST")

    def do_PUT(self):
        self._dispatch("PUT")

    def do_DELETE(self):
        self._dispatch("DELETE")

    def client_ip(self):
        fwd = self.headers.get("X-Forwarded-For") or self.headers.get("X-Real-IP") or ""
        return fwd.split(",")[0].strip() or (self.client_address[0] if self.client_address else "")

    def is_https(self):
        return (self.headers.get("X-Forwarded-Proto") or "").lower() == "https"

    def _cookies(self):
        out = {}
        for part in (self.headers.get("Cookie") or "").split(";"):
            k, _, v = part.strip().partition("=")
            if k:
                out[k] = v
        return out

    def _send(self, status, body, ctype="application/json", headers=None, cookies=()):
        data = body if isinstance(body, bytes) else (
            body.encode() if isinstance(body, str) else json.dumps(body, default=str).encode())
        self.send_response(status)
        self.send_header("Content-Type", ctype + ("; charset=utf-8" if ctype.startswith(("text", "application/j")) else ""))
        self.send_header("Content-Length", str(len(data)))
        for k, v in SECURITY_HEADERS.items():
            self.send_header(k, v)
        if self.is_https():
            self.send_header("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        if ctype == "application/json":
            self.send_header("Cache-Control", "no-store")
        for c in cookies:
            self.send_header("Set-Cookie", c)
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _static(self, path):
        if path in ("", "/"):
            path = "/index.html"
        f = (WEB / path.lstrip("/")).resolve()
        if not str(f).startswith(str(WEB.resolve())) or not f.is_file():
            f = WEB / "index.html"
        ctype = mimetypes.guess_type(str(f))[0] or "application/octet-stream"
        if f.suffix == ".webmanifest":
            ctype = "application/manifest+json"
        self._send(200, f.read_bytes(), ctype, {"Cache-Control": "no-cache"})

    def _dispatch(self, method):
        url = urlparse(self.path)
        if not url.path.startswith("/api/"):
            if method == "GET":
                return self._static(url.path)
            return self._send(404, {"error": "Not found"})
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_BODY:
            return self._send(413, {"error": "That request is too large."})
        try:
            scoring.begin_request()
            conn = acquire()
        except Exception:
            traceback.print_exc()
            return self._send(503, {"error": "The database is not reachable right now. Please try again shortly."})
        ctx = None
        try:
            ensure_schema(conn)
            body = {}
            if n:
                body = json.loads(self.rfile.read(n) or b"{}")
            cookies = self._cookies()
            bearer = (self.headers.get("Authorization") or "").replace("Bearer ", "").strip()
            token = bearer or cookies.get("sk_session") or None
            for m, rx, fn, roles, public in ROUTES:
                mt = rx.match(url.path)
                if m != method or not mt:
                    continue
                # cookie-authenticated changes must echo the CSRF cookie in a header (a forged
                # cross-site request can send the cookie but cannot read it to copy it)
                if method != "GET" and not bearer and cookies.get("sk_session") and not public:
                    sent = self.headers.get("X-CSRF-Token") or ""
                    if not sent or not secrets.compare_digest(sent, cookies.get("sk_csrf") or ""):
                        return self._send(403, {"error": "Your session check failed. Please reload the page."})
                user = None if public else auth.user_from_token(conn, token)
                if not public and not user:
                    return self._send(401, {"error": "Please log in."})
                if roles and user["role"] not in roles:
                    return self._send(403, {"error": "Your role cannot do this."})
                ctx = Ctx(self, conn, user, token, body, parse_qs(url.query))
                res = fn(ctx, *mt.groups())
                if method != "GET" and user and user["role"] != "student" and fn.__name__ not in AUDIT_SKIP:
                    security.audit(ctx, fn.__name__, url.path, _audit_detail(body))
                    conn.commit()
                if isinstance(res, RawResponse):
                    return self._send(200, res.body, res.ctype, res.headers, ctx.set_cookies)
                return self._send(200, res, cookies=ctx.set_cookies)
            self._send(404, {"error": "Unknown endpoint"})
        except ApiError as e:
            self._send(e.status, {"error": e.msg}, cookies=ctx.set_cookies if ctx else ())
        except security.RateLimited as e:
            self._send(429, {"error": str(e)})
        except Forbidden as e:
            self._send(403, {"error": str(e)})
        except json.JSONDecodeError:
            self._send(400, {"error": "Invalid JSON"})
        except Exception:
            traceback.print_exc()
            self._send(500, {"error": "Internal error - see server log."})
        finally:
            release(conn)


def serve(host="0.0.0.0", port=8000):
    init_db()
    httpd = ThreadingHTTPServer((host, port), Handler)
    print(f"Skillage Assessment Tracker running on http://localhost:{port}")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
