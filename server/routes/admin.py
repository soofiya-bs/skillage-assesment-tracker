"""Settings and the admin views: the admin dashboard, and the full lists of batches and people.

Changes to people live in routes/people.py, departments and batches in routes/structure.py, and
the helpers they share in server/staffing.py.
"""
from ..db import bump_version, get_settings, row, rows
from ..schemas import SettingsIn
from .common import ApiError, Ctx, DbRouter, Depends, _int, require_roles

router = DbRouter(tags=["admin"])

MANAGERS = {"admin", "academic_head"}
VIEWERS = MANAGERS | {"operations"}
STAFF_KINDS = ("faculty", "mentor", "dept_head", "academic_head", "sales_head", "operations", "admin")


@router.put("/api/settings")
def put_settings(b: SettingsIn, ctx: Ctx = Depends(require_roles("admin", "academic_head"))):
    allowed_keys = {"w_activity_hour", "w_modules", "w_attendance", "w_assignment", "w_class_activity", "w_timeliness", "w_absolute", "w_percentile",
                    "min_closed_tasks", "min_completion", "at_risk_below", "institute_name",
                    "referral_reward_first", "referral_reward_next", "ai_daily_limit",
                    "slots_offline", "slots_online", "day_plan_morning", "day_plan_afternoon", "day_plan_full_day", "referral_message",
                    "att_window_minutes", "att_rotate_seconds"}
    from ..scheduler import parse_day_plan
    from .attendance_qr import check_qr_settings
    check_qr_settings(b.model_dump(exclude_unset=True))
    for k, v in b.model_dump(exclude_unset=True).items():
        if k.startswith("day_plan_") and str(v or "").strip() and not parse_day_plan(v):
            raise ApiError(400, "Write the day plan like: Mon-Thu 13:30-16:00 class, 16:00-16:30 activity; Fri 14:00-16:30 class")
    for k, v in b.model_dump(exclude_unset=True).items():
        if k in allowed_keys:
            ctx.conn.execute("INSERT OR REPLACE INTO settings(key, value) VALUES (?,?)", (k, str(v)))
    ctx.conn.commit()
    bump_version()
    return get_settings(ctx.conn)


def _days_list(v):
    return [int(x) for x in str(v or "").split(",") if x.strip().isdigit()]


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


@router.get("/api/admin/overview")
def admin_overview(ctx: Ctx = Depends(require_roles(MANAGERS))):
    c = ctx.conn
    counts = row(c, """SELECT
        (SELECT COUNT(*) FROM users u JOIN enrollments e ON e.student_id=u.id WHERE u.active=1) students,
        (SELECT COUNT(*) FROM users WHERE role='faculty' AND active=1) faculty,
        (SELECT COUNT(*) FROM users WHERE active=1 AND (role='mentor' OR id IN (SELECT mentor_id FROM batches))) mentors,
        (SELECT COUNT(*) FROM users WHERE role IN ('dept_head','academic_head','sales_head','operations','admin') AND active=1) leaders,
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
                        AND id NOT IN (SELECT faculty_id FROM faculty_batches)
                        AND id NOT IN (SELECT mentor_id FROM batches WHERE mentor_id IS NOT NULL) ORDER BY name"""):
        issues.append({"kind": "idle_faculty", "user_id": u["id"], "text": f"{u['name']} is not teaching any batch"})
    for u in rows(c, """SELECT id, name FROM users WHERE role='mentor' AND active=1
                        AND id NOT IN (SELECT mentor_id FROM batches WHERE mentor_id IS NOT NULL) ORDER BY name"""):
        issues.append({"kind": "idle_mentor", "user_id": u["id"], "text": f"{u['name']} is not mentoring any batch"})
    recent = rows(c, """SELECT u.id, u.name, u.role, u.created_at, b.name batch_name FROM users u
                        LEFT JOIN enrollments e ON e.student_id=u.id LEFT JOIN batches b ON b.id=e.batch_id
                        ORDER BY u.id DESC LIMIT 8""")
    return {"counts": counts, "issues": issues, "recent": recent, "batches": _batches_full(c)}


@router.get("/api/admin/batches")
def admin_batches(ctx: Ctx = Depends(require_roles(VIEWERS))):
    return _batches_full(ctx.conn)


@router.get("/api/admin/users")
def admin_users(ctx: Ctx = Depends(require_roles(VIEWERS))):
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
        if _int(ctx.q("department_id")):
            where.append("b.department_id = ?")
            params.append(_int(ctx.q("department_id")))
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
    mods = rows(c, """SELECT mf.faculty_id, dm.id, dm.name, d.name department_name FROM module_faculty mf
                      JOIN department_modules dm ON dm.id = mf.module_id JOIN departments d ON d.id = dm.department_id
                      ORDER BY d.name, dm.position, dm.id""")
    ud = rows(c, """SELECT ud.user_id, d.id, d.name FROM user_departments ud JOIN departments d ON d.id = ud.department_id
                    ORDER BY d.name""")
    for s in staff:
        extra = [x for x in ud if x["user_id"] == s["id"]]
        s["department_ids"] = ([s["department_id"]] if s["department_id"] else []) + \
            [x["id"] for x in extra if x["id"] != s["department_id"]]
        s["department_names"] = ([s["department_name"]] if s["department_name"] else []) + \
            [x["name"] for x in extra if x["id"] != s["department_id"]]
        s["modules"] = [{"id": m["id"], "name": m["name"], "department_name": m["department_name"]}
                        for m in mods if m["faculty_id"] == s["id"]]
        s["teaches"] = [t for t in teach if t["faculty_id"] == s["id"]]
        s["mentoring"] = [{"id": b["id"], "name": b["name"]} for b in ment if b["mentor_id"] == s["id"]]
    return staff
