"""Dashboards, rankings, reports, student profiles and the voice assistant."""
import json
import os
from datetime import datetime, timedelta

from starlette.convertors import StringConvertor, register_url_convertor

from .. import assistant, auth, reports, scheduler, scoring
from ..db import get_settings, row, rows
from ..schemas import AskIn
from .common import ApiError, Ctx, DbRouter, Depends, RawResponse, _int, _now, require, require_roles, signed_in
from .modules import module_names
from .schedule import _announcements_for

router = DbRouter(tags=["insights"])


@router.get("/api/meta")
def meta(ctx: Ctx = Depends(signed_in)):
    allowed = auth.visible_batch_ids(ctx.conn, ctx.user)
    ids = ",".join(map(str, allowed)) or "-1"
    everyone = ctx.user["role"] in auth.VIEW_ALL_ROLES
    depts = auth.visible_department_ids(ctx.conn, ctx.user)
    dids = ",".join(str(int(d)) for d in depts if d) or "-1"
    # admin / academic head see every department and staff member; others only their own area
    staff_scope = "" if everyone else f"""AND (department_id IN ({dids})
                     OR id IN (SELECT user_id FROM user_departments WHERE department_id IN ({dids}))
                     OR id IN (SELECT faculty_id FROM faculty_batches WHERE batch_id IN ({ids}))
                     OR id IN (SELECT mentor_id FROM batches WHERE id IN ({ids}) AND mentor_id IS NOT NULL))"""
    return {
        "departments": [dict(d, subjects=module_names(ctx.conn, d["id"]) or _json_list(d.get("subjects"))) for d in rows(
            ctx.conn, "SELECT * FROM departments " + ("" if everyone else f"WHERE id IN ({dids}) ") + "ORDER BY name")],
        "batches": rows(ctx.conn, f"""SELECT b.*, d.name department_name, u.name mentor_name,
                        (SELECT COUNT(*) FROM enrollments e JOIN users su ON su.id=e.student_id WHERE su.active=1 AND e.batch_id=b.id) students
                        FROM batches b JOIN departments d ON d.id=b.department_id
                        LEFT JOIN users u ON u.id=b.mentor_id WHERE b.id IN ({ids}) ORDER BY b.name"""),
        "staff": rows(ctx.conn, f"""SELECT id, name, role, department_id FROM users
                                   WHERE role IN ('faculty','mentor') AND active=1 {staff_scope} ORDER BY name"""),
        "batch_subjects": rows(ctx.conn, f"""SELECT batch_id, subject FROM batch_subjects
                               WHERE batch_id IN ({ids}) ORDER BY subject"""),
        "faculty_batches": rows(ctx.conn, f"""SELECT fb.*, u.name faculty_name FROM faculty_batches fb
                                JOIN users u ON u.id=fb.faculty_id WHERE fb.batch_id IN ({ids}) AND u.active = 1"""),
        "settings": get_settings(ctx.conn),
        "report_kinds": list(auth.REPORT_ACCESS.get(ctx.user["role"],
                                                    ("mentors", "faculty", "students", "batches", "departments"))),
        "ai_enabled": bool(os.environ.get("ANTHROPIC_API_KEY")),
        **_module_meta(ctx.conn, ctx.user, allowed),
    }


def _module_meta(c, u, allowed):
    """Each batch's modules in its order with their faculty, and which of them this person works with: every module
    of a batch they mentor (or head), otherwise only the modules they teach. Reused by the staff form and tasks."""
    if u["role"] not in auth.REPORT_ROLES:
        return {"batch_modules": [], "module_scope": {}}
    from .module_ratings import modules_of_batches, sees_all_modules
    by = modules_of_batches(c, allowed)
    out, scope = [], {}
    for b in rows(c, "SELECT id, mentor_id, department_id FROM batches WHERE id IN (%s)" % (",".join(map(str, by)) or "-1")):
        all_ = sees_all_modules(c, u, b)
        scope[b["id"]] = "all" if all_ else "own"
        for m in by.get(b["id"], []):
            out.append(dict(m, batch_id=b["id"], mine=any(f["id"] == u["id"] for f in m["faculty"])))
    return {"batch_modules": out, "module_scope": scope}


# ================================================================ dashboard
def _json_list(v):
    try:
        out = json.loads(v) if v else []
    except ValueError:
        return []
    return out if isinstance(out, list) else []


@router.get("/api/dashboard")
def dashboard(ctx: Ctx = Depends(signed_in)):
    c, u = ctx.conn, ctx.user
    allowed = auth.visible_batch_ids(c, u)
    ids = ",".join(map(str, allowed)) or "-1"
    today = datetime.now().strftime("%Y-%m-%d")
    upcoming = scheduler.list_events(c, today + " 00:00:00",
                                     (datetime.now() + timedelta(days=7)).strftime("%Y-%m-%d 23:59:59"),
                                     None if u["role"] == "operations" else allowed, u)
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


# ================================================================ rankings
@router.get("/api/leaderboard")
def get_leaderboard(ctx: Ctx = Depends(signed_in)):
    allowed = auth.visible_batch_ids(ctx.conn, ctx.user)
    scope = ctx.q("scope") or "skillage"
    return scoring.leaderboard(ctx.conn, scope, _int(ctx.q("id")), ctx.q("mode") or None,
                               _int(ctx.q("limit"), 25), allowed,
                               eligible_only=ctx.q("all") != "1")


@router.get("/api/best")
def get_best(ctx: Ctx = Depends(signed_in)):
    return scoring.best_students(ctx.conn, auth.visible_batch_ids(ctx.conn, ctx.user))


# ================================================================ reports
REPORTS = {"mentors": reports.mentor_report, "faculty": reports.faculty_report,
           "batches": reports.batch_report, "departments": reports.department_report}


class ReportKind(StringConvertor):
    """Path segment that only matches a known report name (anything else is a 404)."""
    regex = "mentors|faculty|batches|departments|students"


register_url_convertor("report", ReportKind())


@router.get("/api/reports/{kind:report}")
def get_report(kind: str, ctx: Ctx = Depends(require_roles(auth.REPORT_ROLES))):
    return _report(ctx, kind, csv_ext=False)


@router.get("/api/reports/{kind:report}.csv")
def get_report_csv(kind: str, ctx: Ctx = Depends(require_roles(auth.REPORT_ROLES))):
    return _report(ctx, kind, csv_ext=True)


def _report(ctx, kind, csv_ext):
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


@router.get("/api/my-batches")
def my_batches(ctx: Ctx = Depends(require_roles("mentor"))):
    """A mentor's batches (including faculty members who mentor one) with their teachers and student list."""
    c, u = ctx.conn, ctx.user
    batches = rows(c, """SELECT b.*, d.name department_name FROM batches b JOIN departments d ON d.id = b.department_id
                         WHERE b.mentor_id = ? ORDER BY b.name""", (u["id"],))
    ids = ",".join(str(int(b["id"])) for b in batches) or "-1"
    studs = rows(c, f"""SELECT u.id, u.name, u.email, u.phone, u.active, e.roll_no, e.batch_id
                        FROM users u JOIN enrollments e ON e.student_id = u.id
                        WHERE e.batch_id IN ({ids}) ORDER BY e.roll_no""")
    teach = rows(c, f"""SELECT fb.batch_id, fb.subject, u.name FROM faculty_batches fb JOIN users u ON u.id = fb.faculty_id
                        WHERE fb.batch_id IN ({ids}) AND u.active = 1 ORDER BY fb.subject""")
    metrics = scoring.compute_all(c)
    for s in studs:
        m = metrics.get(s["id"]) or {}
        s.update({k: m.get(k) for k in ("composite", "band", "batch_rank", "evaluated_tasks", "missed", "eligible")})
    for b in batches:
        b["students"] = [s for s in studs if s["batch_id"] == b["id"]]
        b["teachers"] = [t for t in teach if t["batch_id"] == b["id"]]
    return batches


@router.get("/api/students/{sid:int}")
def get_student(sid: int, ctx: Ctx = Depends(signed_in)):
    sid = int(sid)
    require(auth.can_see_student(ctx.conn, ctx.user, sid))
    d = reports.student_detail(ctx.conn, sid)
    if not d:
        raise ApiError(404, "Student not found.")
    if ctx.user["id"] != sid and ctx.user["role"] in auth.STAFF_ROLES:
        _own_module_evaluations(ctx.conn, ctx.user, d)
    return d


def _own_module_evaluations(c, u, d):
    """Faculty see only the evaluations of their own modules on a student's profile."""
    from .module_ratings import module_teachers, sees_all_modules
    mr = d.get("module_ratings") or {}
    b = row(c, "SELECT id, mentor_id, department_id FROM batches WHERE id = ?", (d.get("batch_id"),))
    if not mr.get("items") or not b or sees_all_modules(c, u, b):
        return
    hosts = {(r["batch_id"], r["s"]) for r in rows(c, """SELECT DISTINCT batch_id, LOWER(subject) s FROM events
                                                       WHERE host_id = ? AND kind = 'class' AND subject IS NOT NULL""", (u["id"],))}
    batches = {}

    def mine(x):
        if (x["batch_id"], x["subject"].lower()) in hosts:
            return True
        bb = batches.setdefault(x["batch_id"], row(c, "SELECT id, department_id FROM batches WHERE id = ?", (x["batch_id"],)))
        return bool(bb) and any(t["id"] == u["id"] for t in module_teachers(c, bb, x["subject"]))
    items = [x for x in mr["items"] if mine(x)]
    pcts = [x["pct"] for x in items]
    d["module_ratings"] = {"items": items, "avg_pct": round(sum(pcts) / len(pcts)) if pcts else None, "own_modules_only": True}


# ================================================================ assistant
@router.post("/api/assistant/ask")
def ask(b: AskIn, ctx: Ctx = Depends(require_roles(auth.ASSISTANT_ROLES))):
    limit = int(get_settings(ctx.conn).get("ai_daily_limit", 100) or 0)
    if limit:
        today = datetime.now().strftime("%Y-%m-%d")
        used = row(ctx.conn, "SELECT COUNT(*) n FROM assistant_log WHERE user_id = ? AND created_at >= ?",
                   (ctx.user["id"], today))["n"]
        if used >= limit:
            raise ApiError(429, f"You've reached today's limit of {limit} questions. It resets at midnight.")
    return assistant.ask(ctx.conn, ctx.user, b.question)


@router.get("/api/assistant/log")
def ask_log(ctx: Ctx = Depends(require_roles(auth.HEAD_ROLES))):
    return rows(ctx.conn, """SELECT l.*, u.name user_name FROM assistant_log l
                             JOIN users u ON u.id=l.user_id ORDER BY l.id DESC LIMIT 100""")
