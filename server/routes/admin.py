"""Settings and people & structure management (departments, batches, students, staff).

Admin and academic head manage everything here. Every write bumps the data version, so
dashboards, rankings and reports pick it up at once.
"""
import csv
import io
import json
import re
import secrets
from datetime import datetime

from .. import auth, security
from ..db import bump_version, get_settings, row, rows
from ..schemas import (AdminPasswordIn, BatchIn, DepartmentIn, FacultyAssignIn, ImportIn, NewUserIn,
                       SettingsIn, UserUpdateIn, given)
from .common import ApiError, Ctx, DbRouter, Depends, _int, require_roles
from .modules import module_teachers_for_new_subjects, sync_modules, teach_in_batches

router = DbRouter(tags=["admin"])


# ================================================================ admin
@router.put("/api/settings")
def put_settings(b: SettingsIn, ctx: Ctx = Depends(require_roles("admin", "academic_head"))):
    allowed_keys = {"w_activity_hour", "w_modules", "w_attendance", "w_assignment", "w_class_activity", "w_timeliness", "w_absolute", "w_percentile",
                    "min_closed_tasks", "min_completion", "at_risk_below", "institute_name",
                    "referral_reward", "ai_daily_limit",
                    "slots_offline", "slots_online", "day_plan_morning", "day_plan_afternoon", "day_plan_full_day", "referral_message"}
    from ..scheduler import parse_day_plan
    for k, v in b.model_dump(exclude_unset=True).items():
        if k.startswith("day_plan_") and str(v or "").strip() and not parse_day_plan(v):
            raise ApiError(400, "Write the day plan like: Mon-Thu 13:30-16:00 class, 16:00-16:30 activity; Fri 14:00-16:30 class")
    for k, v in b.model_dump(exclude_unset=True).items():
        if k in allowed_keys:
            ctx.conn.execute("INSERT OR REPLACE INTO settings(key, value) VALUES (?,?)", (k, str(v)))
    ctx.conn.commit()
    bump_version()
    return get_settings(ctx.conn)


# ================================================================ people & structure management
MANAGERS = {"admin", "academic_head"}
VIEWERS = MANAGERS | {"operations"}  # may read the lists below; only MANAGERS change anything
STAFF_KINDS = ("faculty", "mentor", "dept_head", "academic_head", "sales_head", "operations", "admin")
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
    # mentors, or faculty members who also mentor
    m = row(c, "SELECT id FROM users WHERE id = ? AND role IN ('mentor','faculty') AND active = 1", (_int(mid),))
    if not m:
        raise ApiError(400, "Choose an active mentor or faculty member.")
    return m["id"]


def _add_student(c, b: NewUserIn):
    name = (b.name or "").strip()
    if not name:
        raise ApiError(400, "Name is required.")
    email = _clean_email(b.email)
    _email_free(c, email)
    batch = _batch(c, b.batch_id)
    roll = (b.roll_no or "").strip() or _next_roll(c, batch)
    if row(c, "SELECT 1 x FROM enrollments WHERE roll_no = ?", (roll,)):
        raise ApiError(400, f"Roll number {roll} is already used.")
    pw = (b.password or "").strip() or _temp_password()
    uid = c.execute("""INSERT INTO users(name, email, password_hash, role, department_id, phone)
                       VALUES (?,?,?,?,?,?)""", (name, email, auth.hash_password(pw), "student",
                                                 batch["department_id"], (b.phone or "").strip() or None)).lastrowid
    c.execute("INSERT INTO enrollments(student_id, batch_id, roll_no, joined_on) VALUES (?,?,?,?)",
              (uid, batch["id"], roll, datetime.now().strftime("%Y-%m-%d")))
    c.execute("UPDATE users SET must_change_password = 1 WHERE id = ?", (uid,))  # choose own at first login
    return {"id": uid, "email": email, "roll_no": roll, "password": pw,
            "generated": not (b.password or "").strip()}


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


@router.post("/api/users")
def create_user(b: NewUserIn, ctx: Ctx = Depends(require_roles(MANAGERS))):
    c = ctx.conn
    role = b.role or "student"
    try:
        if role == "student":
            res = _add_student(c, b)
        else:
            if role not in STAFF_KINDS:
                raise ApiError(400, "Unknown role.")
            _guard_admin_target(ctx, role)
            name = (b.name or "").strip()
            if not name:
                raise ApiError(400, "Name is required.")
            email = _clean_email(b.email)
            _email_free(c, email)
            dept = _int(b.department_id)
            if role == "dept_head" and not dept:
                raise ApiError(400, "A department head needs a department.")
            pw = (b.password or "").strip() or _temp_password()
            uid = c.execute("""INSERT INTO users(name, email, password_hash, role, department_id, phone)
                               VALUES (?,?,?,?,?,?)""", (name, email, auth.hash_password(pw), role, dept,
                                                         (b.phone or "").strip() or None)).lastrowid
            # faculty / mentors: departments, batch assignments (any number, any department) and modules
            if role in ("faculty", "mentor"):
                if b.batch_id and (b.subject or "").strip():  # the single "first class" older callers send
                    extra = [{"batch_id": b.batch_id, "subject": b.subject}]
                    b.assignments = (b.assignments if isinstance(b.assignments, list) else []) + extra
                if dept and not b.department_ids:
                    b.department_ids = [dept]
                _apply_teaching(c, uid, b, creating=True)
            c.execute("UPDATE users SET must_change_password = 1 WHERE id = ?", (uid,))
            res = {"id": uid, "email": email, "password": pw, "generated": not (b.password or "").strip()}
        c.commit()
    except ApiError:
        c.rollback()
        raise
    bump_version()
    return res


@router.put("/api/users/{uid:int}")
def update_user(uid: int, b: UserUpdateIn, ctx: Ctx = Depends(require_roles(MANAGERS))):
    c = ctx.conn
    u = row(c, "SELECT * FROM users WHERE id = ?", (uid,))
    if not u:
        raise ApiError(404, "User not found.")
    _guard_admin_target(ctx, u["role"])
    fields = {}
    if given(b, "name"):
        if not (b.name or "").strip():
            raise ApiError(400, "Name is required.")
        fields["name"] = b.name.strip()
    if given(b, "email"):
        fields["email"] = _clean_email(b.email)
        _email_free(c, fields["email"], uid)
    if given(b, "phone"):
        fields["phone"] = (b.phone or "").strip() or None
    if given(b, "active"):
        active = 1 if b.active in (True, 1, "1", "true") else 0
        if uid == ctx.user["id"] and not active:
            raise ApiError(400, "You cannot deactivate your own account.")
        fields["active"] = active
    if u["role"] != "student":
        if given(b, "role") and b.role != u["role"]:
            if b.role not in STAFF_KINDS:
                raise ApiError(400, "Staff cannot be changed into students.")
            _guard_admin_target(ctx, b.role)
            if uid == ctx.user["id"]:
                raise ApiError(400, "You cannot change your own role.")
            if b.role not in ("mentor", "faculty") and row(c, "SELECT 1 x FROM batches WHERE mentor_id = ?", (uid,)):
                raise ApiError(400, "Reassign this mentor's batches before changing the role.")
            fields["role"] = b.role
        if given(b, "department_id"):
            fields["department_id"] = _int(b.department_id)
        if fields.get("role", u["role"]) == "dept_head" and not fields.get("department_id", u["department_id"]):
            raise ApiError(400, "A department head needs a department.")
    else:
        if given(b, "batch_id") and _int(b.batch_id):
            batch = _batch(c, b.batch_id)
            c.execute("UPDATE enrollments SET batch_id = ? WHERE student_id = ?", (batch["id"], uid))
            c.execute("""DELETE FROM group_members WHERE student_id = ? AND group_id IN
                         (SELECT id FROM batch_groups WHERE batch_id != ?)""", (uid, batch["id"]))  # groups of the old batch
            fields["department_id"] = batch["department_id"]
        if given(b, "roll_no") and (b.roll_no or "").strip():
            roll = b.roll_no.strip()
            ex = row(c, "SELECT student_id FROM enrollments WHERE roll_no = ?", (roll,))
            if ex and ex["student_id"] != uid:
                raise ApiError(400, f"Roll number {roll} is already used.")
            c.execute("UPDATE enrollments SET roll_no = ? WHERE student_id = ?", (roll, uid))
    if fields:
        c.execute("UPDATE users SET " + ", ".join(f"{k} = ?" for k in fields) + " WHERE id = ?",
                  (*fields.values(), uid))
    role_now = fields.get("role", u["role"])
    if role_now in ("faculty", "mentor"):
        if given(b, "department_id") and not given(b, "department_ids"):  # older callers: main department only
            if fields.get("department_id"):
                c.execute("INSERT OR IGNORE INTO user_departments(user_id, department_id) VALUES (?,?)", (uid, fields["department_id"]))
        _apply_teaching(c, uid, b, creating=False)
    elif any(given(b, k) for k in ("department_ids", "assignments", "module_ids")):
        raise ApiError(400, "Departments, batch assignments and modules are for faculty and mentors.")
    if fields.get("active") == 0:
        c.execute("DELETE FROM sessions WHERE user_id = ?", (uid,))
    c.commit()
    bump_version()
    return {"ok": True}


@router.post("/api/users/{uid:int}/password")
def reset_password(uid: int, b: AdminPasswordIn, ctx: Ctx = Depends(require_roles(MANAGERS))):
    c = ctx.conn
    u = row(c, "SELECT * FROM users WHERE id = ?", (uid,))
    if not u:
        raise ApiError(404, "User not found.")
    _guard_admin_target(ctx, u["role"])
    pw = (b.password or "").strip() or _temp_password()
    if b.password:
        problem = security.check_password_rules(pw, u["email"])
        if problem:
            raise ApiError(400, problem)
    # a password the admin knows is temporary: the person must choose their own at next login
    security.set_password(c, uid, pw, must_change=True, keep_session=ctx.token if uid == ctx.user["id"] else None)
    c.commit()
    return {"email": u["email"], "password": pw}


IMPORT_CHUNK = 50


@router.post("/api/users/import")
def import_students(b: ImportIn, ctx: Ctx = Depends(require_roles(MANAGERS))):
    """CSV lines: name, email, batch (name or id), roll_no (optional), phone (optional).
    A header line is skipped. Each line is added on its own; bad lines are reported.
    Big lists are sent in chunks (IMPORT_CHUNK rows per request, so each request stays well
    inside the hosting time limit); line_offset keeps the reported line numbers right."""
    c = ctx.conn
    batches = {r["name"].lower(): r["id"] for r in rows(c, "SELECT id, name FROM batches")}
    default_batch = b.batch_id
    offset = max(0, _int(b.line_offset, 0))
    lines = list(csv.reader(io.StringIO(b.csv or "")))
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
            res = _add_student(c, NewUserIn(name=name, email=email, batch_id=bid, roll_no=roll,
                                             phone=phone, password=b.password))
            c.commit_now()  # each line stands alone: a bad line later must not undo the good ones
            created.append({"line": n, "name": name, **res})
        except ApiError as e:
            c.rollback()
            errors.append({"line": n, "text": ",".join(line), "error": e.msg})
    if created:
        bump_version()
    return {"created": created, "errors": errors}


@router.post("/api/departments")
def create_department(b: DepartmentIn, ctx: Ctx = Depends(require_roles(MANAGERS))):
    c = ctx.conn
    name, code = (b.name or "").strip(), (b.code or "").strip().upper()
    if not name or not code:
        raise ApiError(400, "Name and short code are required.")
    if row(c, "SELECT 1 x FROM departments WHERE name = ? OR code = ?", (name, code)):
        raise ApiError(400, "A department with that name or code already exists.")
    cur = c.execute("INSERT INTO departments(name, code, modes) VALUES (?,?,?)", (name, code, _clean_modes(b.modes)))
    if _dept_subjects(b.subjects):
        sync_modules(c, cur.lastrowid, json.loads(_dept_subjects(b.subjects)))
    if given(b, "head_ids"):
        _set_heads(c, cur.lastrowid, b.head_ids)
    c.commit()
    bump_version()
    return {"id": cur.lastrowid}


def _dept_subjects(v):
    """The department's module names, cleaned, as JSON (or None when it has none)."""
    if v in (None, "", []):
        return None
    subs = _clean_subjects(v)
    if len(subs) > 100 or any(len(x) > 120 for x in subs):
        raise ApiError(400, "Use at most 100 modules, each under 120 characters.")
    return json.dumps(subs)


def _set_heads(c, did, head_ids):
    """Make exactly these people the department's heads.
    A faculty member or mentor chosen here becomes a department head; a department head from another
    department moves here; a head who is taken off becomes faculty (in the same department)."""
    if head_ids in (None, ""):
        head_ids = []
    if not isinstance(head_ids, list):
        raise ApiError(400, "Choose the department heads from the list.")
    wanted = []
    for x in head_ids:
        i = _int(x)
        if i is not None and i not in wanted:
            wanted.append(i)
    for uid in wanted:
        u = row(c, "SELECT id, name, role, active, department_id FROM users WHERE id = ?", (uid,))
        if not u or not u["active"] or u["role"] not in ("dept_head", "faculty", "mentor"):
            raise ApiError(400, "A department head must be an active department head, faculty member or mentor.")
        if u["role"] in ("faculty", "mentor") and row(c, "SELECT 1 x FROM batches WHERE mentor_id = ?", (uid,)):
            raise ApiError(400, f"{u['name']} mentors a batch. Give that batch another mentor first.")
        c.execute("UPDATE users SET role = 'dept_head', department_id = ? WHERE id = ?", (did, uid))
    for u in rows(c, "SELECT id FROM users WHERE role = 'dept_head' AND department_id = ? AND active = 1", (did,)):
        if u["id"] not in wanted:
            c.execute("UPDATE users SET role = 'faculty' WHERE id = ?", (u["id"],))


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


@router.put("/api/departments/{did:int}")
def update_department(did: int, b: DepartmentIn, ctx: Ctx = Depends(require_roles(MANAGERS))):
    c = ctx.conn
    name, code = (b.name or "").strip(), (b.code or "").strip().upper()
    if not name or not code:
        raise ApiError(400, "Name and short code are required.")
    if row(c, "SELECT 1 x FROM departments WHERE (name = ? OR code = ?) AND id != ?", (name, code, int(did))):
        raise ApiError(400, "A department with that name or code already exists.")
    modes = _clean_modes(b.modes) if given(b, "modes") else \
        (row(c, "SELECT modes FROM departments WHERE id = ?", (int(did),)) or {}).get("modes", "online,offline")
    clash = row(c, "SELECT name, mode FROM batches WHERE department_id = ? AND mode NOT IN (" +
                ",".join("?" * len(modes.split(","))) + ") LIMIT 1", (int(did), *modes.split(",")))
    if clash:
        raise ApiError(400, f"{clash['name']} is an {clash['mode']} batch. Change or remove it before dropping that mode.")
    if not row(c, "SELECT 1 x FROM departments WHERE id = ?", (did,)):
        raise ApiError(404, "Department not found.")
    c.execute("UPDATE departments SET name = ?, code = ?, modes = ? WHERE id = ?", (name, code, modes, int(did)))
    if given(b, "subjects"):  # the department's modules: kept ones keep their faculty
        subs = _dept_subjects(b.subjects)
        sync_modules(c, did, json.loads(subs) if subs else [])
        c.execute("UPDATE departments SET subjects = NULL WHERE id = ?", (did,))
    if given(b, "head_ids"):
        _set_heads(c, did, b.head_ids)
    c.commit()
    bump_version()
    return {"ok": True}


@router.delete("/api/departments/{did:int}")
def delete_department(did: int, ctx: Ctx = Depends(require_roles(MANAGERS))):
    c = ctx.conn
    if row(c, "SELECT 1 x FROM batches WHERE department_id = ?", (did,)) or \
       row(c, "SELECT 1 x FROM users WHERE department_id = ? AND role != 'student'", (did,)):
        raise ApiError(400, "Move or remove this department's batches and staff first.")
    c.execute("UPDATE events SET department_id = NULL WHERE department_id = ?", (did,))
    c.execute("DELETE FROM departments WHERE id = ?", (did,))
    c.commit()
    bump_version()
    return {"ok": True}


DAY_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
# when a batch meets during its class days (e.g. Mon-Fri morning, Mon-Wed full day)
TIMINGS = ("morning", "afternoon", "full_day")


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


def _teach_subject(c, batch, subject):
    """The subject a teacher is given in a batch: one of the batch's subjects, or a module of the batch's
    department (which is then added to the batch's subjects). Returns the subject's exact name."""
    if row(c, "SELECT 1 x FROM batch_subjects WHERE batch_id = ? AND subject = ?", (batch["id"], subject)):
        return subject
    m = row(c, "SELECT name FROM department_modules WHERE department_id = ? AND lower(name) = lower(?)",
            (batch["department_id"], subject))
    if not m:
        raise ApiError(400, f"{subject} is not a subject of this batch or a module of its department.")
    c.execute("INSERT OR IGNORE INTO batch_subjects(batch_id, subject) VALUES (?,?)", (batch["id"], m["name"]))
    return m["name"]


def _apply_teaching(c, uid, b, creating):
    """Faculty / mentors: their departments, batch assignments and modules, each replaced when sent.
    Teaching a subject that is one of the department's modules also makes them that module's faculty."""
    if given(b, "department_ids") or (creating and b.department_ids):
        dids = []
        for x in (b.department_ids if isinstance(b.department_ids, list) else []):
            i = _int(x)
            if i is None or not row(c, "SELECT 1 x FROM departments WHERE id = ?", (i,)):
                raise ApiError(400, "One of the chosen departments doesn't exist.")
            if i not in dids:
                dids.append(i)
        c.execute("DELETE FROM user_departments WHERE user_id = ?", (uid,))
        c.executemany("INSERT INTO user_departments(user_id, department_id) VALUES (?,?)", [(uid, i) for i in dids])
        c.execute("UPDATE users SET department_id = ? WHERE id = ?", (dids[0] if dids else None, uid))
    linked = set()
    wanted_assign = None
    if given(b, "assignments") or (creating and b.assignments):
        if not isinstance(b.assignments, list):
            raise ApiError(400, "Send the batch assignments as a list.")
        wanted_assign = []
        for a in b.assignments:
            a = a if isinstance(a, dict) else {}
            subject = str(a.get("subject") or "").strip()
            if not _int(a.get("batch_id")) or not subject:
                raise ApiError(400, "Each batch assignment needs a batch and a subject.")
            batch = _batch(c, a.get("batch_id"))
            subject = _teach_subject(c, batch, subject)
            if (batch["id"], subject) not in wanted_assign:
                wanted_assign.append((batch["id"], subject))
            m = row(c, "SELECT id FROM department_modules WHERE department_id = ? AND lower(name) = lower(?)",
                    (batch["department_id"], subject))
            if m:
                linked.add(m["id"])
        have = {(r["batch_id"], r["subject"]) for r in rows(c, "SELECT batch_id, subject FROM faculty_batches WHERE faculty_id = ?", (uid,))}
        for bid, subject in have - set(wanted_assign):
            c.execute("DELETE FROM faculty_batches WHERE faculty_id = ? AND batch_id = ? AND subject = ?", (uid, bid, subject))
        for bid, subject in wanted_assign:
            if (bid, subject) not in have:
                c.execute("INSERT INTO faculty_batches(faculty_id, batch_id, subject) VALUES (?,?,?)", (uid, bid, subject))
    if given(b, "module_ids") or (creating and b.module_ids):
        old_mods = {r["module_id"] for r in rows(c, "SELECT module_id FROM module_faculty WHERE faculty_id = ?", (uid,))}
        mids = set()
        for x in (b.module_ids if isinstance(b.module_ids, list) else []):
            i = _int(x)
            if i is None or not row(c, "SELECT 1 x FROM department_modules WHERE id = ?", (i,)):
                raise ApiError(400, "One of the chosen modules doesn't exist.")
            mids.add(i)
        chosen = set(mids)
        mids |= linked
        c.execute("DELETE FROM module_faculty WHERE faculty_id = ?", (uid,))
        c.executemany("INSERT INTO module_faculty(module_id, faculty_id) VALUES (?,?)", [(i, uid) for i in sorted(mids)])
        # a module given (or taken away) here: they teach it in every batch of its department (or stop)
        active = row(c, "SELECT active FROM users WHERE id = ?", (uid,))
        for i in sorted((chosen - old_mods - linked) if active and active["active"] else set()):
            m = row(c, "SELECT department_id, name FROM department_modules WHERE id = ?", (i,))
            teach_in_batches(c, m["department_id"], m["name"], add=[uid])
        for i in sorted(old_mods - mids):
            m = row(c, "SELECT department_id, name FROM department_modules WHERE id = ?", (i,))
            if m:
                teach_in_batches(c, m["department_id"], m["name"], remove=[uid])
    else:
        for i in linked:
            c.execute("INSERT OR IGNORE INTO module_faculty(module_id, faculty_id) VALUES (?,?)", (i, uid))


def _link_module(c, batch, subject, faculty_id):
    """Teaching a subject that is one of the department's modules makes the teacher one of that module's faculty."""
    m = row(c, "SELECT id FROM department_modules WHERE department_id = ? AND lower(name) = lower(?)",
            (batch["department_id"], subject))
    if m:
        c.execute("INSERT OR IGNORE INTO module_faculty(module_id, faculty_id) VALUES (?,?)", (m["id"], faculty_id))


def _batch_fields(c, b: BatchIn, partial=False):
    f = {}
    if not partial or given(b, "class_days"):
        f["class_days"] = _clean_days(b.class_days)
    if not partial or given(b, "name"):
        f["name"] = (b.name or "").strip()
        if not f["name"]:
            raise ApiError(400, "Batch name is required.")
    if not partial or given(b, "department_id"):
        f["department_id"] = _int(b.department_id)
        if not row(c, "SELECT 1 x FROM departments WHERE id = ?", (f["department_id"],)):
            raise ApiError(400, "Choose a department.")
    if not partial or given(b, "mode"):
        f["mode"] = b.mode
        if f["mode"] not in ("online", "offline"):
            raise ApiError(400, "Mode must be online or offline.")
    if not partial or given(b, "mentor_id"):
        f["mentor_id"] = _check_mentor(c, b.mentor_id)
    if not partial or given(b, "timing"):
        f["timing"] = b.timing or "full_day"
        if f["timing"] not in TIMINGS:
            raise ApiError(400, "Timing must be morning, afternoon or full day.")
    for k in ("start_date", "end_date"):
        if not partial or given(b, k):
            f[k] = getattr(b, k) or None
    if f.get("start_date") and f.get("end_date") and f["end_date"] < f["start_date"]:
        raise ApiError(400, "End date must be after the start date.")
    return f


@router.post("/api/batches")
def create_batch(b: BatchIn, ctx: Ctx = Depends(require_roles(MANAGERS))):
    c = ctx.conn
    f = _batch_fields(c, b)
    _check_mode_allowed(c, f["department_id"], f["mode"])
    if row(c, "SELECT 1 x FROM batches WHERE name = ?", (f["name"],)):
        raise ApiError(400, f"A batch named {f['name']} already exists.")
    subjects = _clean_subjects(b.subjects)
    cur = c.execute("INSERT INTO batches(" + ", ".join(f) + ") VALUES (" + ",".join("?" * len(f)) + ")",
                    tuple(f.values()))
    c.executemany("INSERT INTO batch_subjects(batch_id, subject) VALUES (?,?)", [(cur.lastrowid, x) for x in subjects])
    module_teachers_for_new_subjects(c, cur.lastrowid, subjects)  # each module's faculty teach it here too
    c.commit()
    bump_version()
    return {"id": cur.lastrowid}


@router.put("/api/batches/{bid:int}")
def update_batch(bid: int, b: BatchIn, ctx: Ctx = Depends(require_roles(MANAGERS))):
    c = ctx.conn
    cur_b = _batch(c, bid)
    f = _batch_fields(c, b, partial=True)
    _check_mode_allowed(c, f.get("department_id", cur_b["department_id"]), f.get("mode", cur_b["mode"]))
    if "name" in f and row(c, "SELECT 1 x FROM batches WHERE name = ? AND id != ?", (f["name"], bid)):
        raise ApiError(400, f"A batch named {f['name']} already exists.")
    if given(b, "subjects"):
        new = _clean_subjects(b.subjects)
        old = [r["subject"] for r in rows(c, "SELECT subject FROM batch_subjects WHERE batch_id = ?", (bid,))]
        gone = [x for x in old if x not in new]
        busy_ = [x for x in gone if row(c, "SELECT 1 x FROM faculty_batches WHERE batch_id = ? AND subject = ?", (bid, x))]
        if busy_:
            raise ApiError(400, f"Remove the teacher from {', '.join(busy_)} before taking it off this batch.")
        c.executemany("DELETE FROM batch_subjects WHERE batch_id = ? AND subject = ?", [(bid, x) for x in gone])
        c.executemany("INSERT OR IGNORE INTO batch_subjects(batch_id, subject) VALUES (?,?)", [(bid, x) for x in new])
        module_teachers_for_new_subjects(c, bid, [x for x in new if x not in old])
    if f:
        c.execute("UPDATE batches SET " + ", ".join(f"{k} = ?" for k in f) + " WHERE id = ?", (*f.values(), bid))
        if "department_id" in f:
            c.execute("""UPDATE users SET department_id = ? WHERE id IN
                         (SELECT student_id FROM enrollments WHERE batch_id = ?)""", (f["department_id"], bid))
    c.commit()
    bump_version()
    return {"ok": True}


@router.delete("/api/batches/{bid:int}")
def delete_batch(bid: int, ctx: Ctx = Depends(require_roles(MANAGERS))):
    c = ctx.conn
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


@router.post("/api/batches/{bid:int}/faculty")
def assign_faculty(bid: int, b: FacultyAssignIn, ctx: Ctx = Depends(require_roles(MANAGERS))):
    c = ctx.conn
    batch = _batch(c, bid)
    f = row(c, "SELECT id FROM users WHERE id = ? AND role IN ('faculty','mentor') AND active = 1",
            (_int(b.faculty_id),))
    subject = (b.subject or "").strip()
    if not f:
        raise ApiError(400, "Choose an active faculty member.")
    if not subject:
        raise ApiError(400, "Subject is required.")
    subject = _teach_subject(c, batch, subject)
    if row(c, "SELECT 1 x FROM faculty_batches WHERE faculty_id=? AND batch_id=? AND subject=?",
           (f["id"], batch["id"], subject)):
        return {"ok": True, "already": True}  # e.g. assigned already through the module
    c.execute("INSERT INTO faculty_batches(faculty_id, batch_id, subject) VALUES (?,?,?)",
              (f["id"], batch["id"], subject))
    _link_module(c, batch, subject, f["id"])
    c.commit()
    bump_version()
    return {"ok": True}


@router.delete("/api/batches/{bid:int}/faculty")
def unassign_faculty(bid: int, ctx: Ctx = Depends(require_roles(MANAGERS))):
    c = ctx.conn
    c.execute("DELETE FROM faculty_batches WHERE batch_id = ? AND faculty_id = ? AND subject = ?",
              (int(bid), _int(ctx.q("faculty_id")), ctx.q("subject") or ""))
    c.commit()
    bump_version()
    return {"ok": True}
