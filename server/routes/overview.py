"""Department overview (its mentors, faculty and batches) and the overview report of a single batch.

A department head opens their own department; the admin, academic head and Department of Operations
can open any. A batch overview is open to staff who can see that batch.
"""
from datetime import datetime, timedelta

from .. import auth, reports, scheduler
from ..db import row, rows
from .common import ApiError, Ctx, DbRouter, Depends, require_roles, signed_in
from . import module_ratings
from .modules import module_names

router = DbRouter(tags=["overview"])


def _batch_summaries(c, ids):
    if not ids:
        return []
    extra = {b["id"]: b for b in rows(c, f"""SELECT id, class_days, timing, mentor_id FROM batches
                                             WHERE id IN ({",".join(str(int(i)) for i in ids)})""")}
    out = []
    for b in reports.batch_report(c, set(ids)):
        x = extra.get(b["id"], {})
        out.append(dict(b, class_days=x.get("class_days"), timing=x.get("timing"), mentor_id=x.get("mentor_id")))
    return out


@router.get("/api/departments/{did:int}/overview")
def department_overview(did: int, ctx: Ctx = Depends(signed_in)):
    c, u = ctx.conn, ctx.user
    if not (u["role"] in auth.VIEW_ALL_ROLES or (u["role"] == "dept_head" and u["department_id"] == did)):
        raise ApiError(403, "Only this department's head (or the admin, academic head or operations) can open it.")
    d = row(c, "SELECT id, name, code, modes FROM departments WHERE id = ?", (did,))
    if not d:
        raise ApiError(404, "Department not found.")
    bids = [b["id"] for b in rows(c, "SELECT id FROM batches WHERE department_id = ? ORDER BY name", (did,))]
    batches = _batch_summaries(c, bids)
    ids = ",".join(str(int(i)) for i in bids) or "-1"
    staff = rows(c, f"""SELECT id, name, email, phone, role, department_id FROM users
                        WHERE active = 1 AND role IN ('faculty', 'mentor', 'dept_head')
                          AND (department_id = ? OR id IN (SELECT user_id FROM user_departments WHERE department_id = ?)
                               OR id IN (SELECT faculty_id FROM faculty_batches WHERE batch_id IN ({ids}))
                               OR id IN (SELECT mentor_id FROM batches WHERE id IN ({ids}) AND mentor_id IS NOT NULL)
                               OR id IN (SELECT mf.faculty_id FROM module_faculty mf
                                         JOIN department_modules dm ON dm.id = mf.module_id WHERE dm.department_id = ?))
                        ORDER BY name""", (did, did, did))
    teach = rows(c, f"""SELECT fb.faculty_id, fb.subject, b.id batch_id, b.name batch_name FROM faculty_batches fb
                        JOIN batches b ON b.id = fb.batch_id WHERE fb.batch_id IN ({ids}) ORDER BY b.name, fb.subject""")
    mods = rows(c, """SELECT mf.faculty_id, dm.name, dm.position FROM module_faculty mf
                      JOIN department_modules dm ON dm.id = mf.module_id WHERE dm.department_id = ? ORDER BY dm.position""", (did,))
    for s in staff:
        s["teaches"] = [t for t in teach if t["faculty_id"] == s["id"]]
        s["mentoring"] = [{"id": b["id"], "name": b["name"]} for b in batches if b["mentor_id"] == s["id"]]
        s["modules"] = [m["name"] for m in mods if m["faculty_id"] == s["id"]]
    heads = [s for s in staff if s["role"] == "dept_head" and s["department_id"] == did]
    others = [s for s in staff if s not in heads]
    return {
        "department": d,
        "heads": heads,
        "mentors": [s for s in others if s["mentoring"] or s["role"] == "mentor"],
        "faculty": [s for s in others if not s["mentoring"] and s["role"] != "mentor"],
        "batches": batches,
        "modules": module_names(c, did),
    }


@router.get("/api/batches/{bid:int}/overview")
def batch_overview(bid: int, ctx: Ctx = Depends(require_roles(auth.REPORT_ROLES))):
    """Everything about one batch on one page: numbers, teachers, best and at-risk students, activities, timetable."""
    c, u = ctx.conn, ctx.user
    if bid not in auth.visible_batch_ids(c, u):
        raise ApiError(404, "Batch not found.")
    b = _batch_summaries(c, [bid])
    if not b:
        raise ApiError(404, "Batch not found.")
    b = b[0]
    students = reports.student_report(c, {bid}, bid)
    bands = {k: sum(1 for s in students if s["band"] == k) for k in ("excellent", "good", "average", "at_risk", "no_data")}
    teachers = rows(c, """SELECT fb.subject, u.id, u.name, u.email FROM faculty_batches fb JOIN users u ON u.id = fb.faculty_id
                          WHERE fb.batch_id = ? ORDER BY fb.subject, u.name""", (bid,))
    mentor = row(c, """SELECT u.id, u.name, u.email, u.phone FROM batches b JOIN users u ON u.id = b.mentor_id
                       WHERE b.id = ?""", (bid,))
    tasks = rows(c, """SELECT t.id, t.title, t.kind, t.category, t.max_score, t.assigned_on, t.due_date, u.name created_by_name,
                              (SELECT COUNT(*) FROM submissions s WHERE s.task_id = t.id AND s.submitted_at IS NOT NULL) submitted,
                              (SELECT COUNT(*) FROM submissions s WHERE s.task_id = t.id AND s.score IS NOT NULL) evaluated,
                              (SELECT AVG(100.0 * s.score / t.max_score) FROM submissions s
                                 WHERE s.task_id = t.id AND s.score IS NOT NULL) avg_pct
                       FROM tasks t JOIN users u ON u.id = t.created_by WHERE t.batch_id = ?
                       ORDER BY t.assigned_on DESC, t.id DESC LIMIT 15""", (bid,))
    for t in tasks:
        t["avg_pct"] = round(t["avg_pct"], 1) if t["avg_pct"] is not None else None
    now = datetime.now()
    upcoming = scheduler.list_events(c, now.strftime("%Y-%m-%d 00:00:00"),
                                     (now + timedelta(days=7)).strftime("%Y-%m-%d 23:59:59"), {bid})
    subjects = [r["subject"] for r in rows(c, "SELECT subject FROM batch_subjects WHERE batch_id = ? ORDER BY subject", (bid,))]
    roster = [{"id": s["id"]} for s in students]
    covered = [{"month": m, "modules": mods} for m in module_ratings._prev_months(3)
               if (mods := module_ratings.month_summary(c, bid, m, None, roster))]
    avgs = {r["student_id"]: (round(r["a"], 1), r["n"]) for r in rows(
        c, "SELECT student_id, AVG(score) a, COUNT(*) n FROM module_ratings WHERE batch_id = ? GROUP BY student_id", (bid,))}
    for s in students:
        s["module_rating"], s["module_rated"] = avgs.get(s["id"], (None, 0))
    return {"modules_covered": covered, "batch": b, "mentor": mentor, "subjects": subjects, "teachers": teachers, "bands": bands,
            "students": students, "tasks": tasks, "upcoming": upcoming[:30],
            "can_see_department": u["role"] in auth.VIEW_ALL_ROLES or (u["role"] == "dept_head" and u["department_id"] == b["department_id"])}
