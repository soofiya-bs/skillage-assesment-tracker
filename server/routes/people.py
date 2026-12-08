"""People: add students and staff (one at a time or from a list), edit them, reset passwords.

Admin and academic head manage everyone. Every write bumps the data version, so dashboards,
rankings and reports pick it up at once.
"""
import csv
import io
import re
import secrets
from .. import clock
from .. import auth, security
from ..db import bump_version, row, rows
from ..schemas import AdminPasswordIn, ImportIn, NewUserIn, UserUpdateIn, given
from .common import ApiError, Ctx, DbRouter, Depends, _int, _now, require_roles
from ..catalog import teach_in_batches
from ..staffing import _batch, _teach_subject

router = DbRouter(tags=["people"])

MANAGERS = {"admin", "academic_head"}
STAFF_KINDS = ("faculty", "mentor", "dept_head", "academic_head", "sales_head", "operations", "admin")
EMAIL_RX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
IMPORT_CHUNK = 50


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


def _next_roll(c, batch):
    code = row(c, "SELECT code FROM departments WHERE id = ?", (batch["department_id"],))["code"]
    n = row(c, "SELECT COUNT(*) n FROM enrollments WHERE batch_id = ?", (batch["id"],))["n"]
    while True:
        n += 1
        roll = f"{code}{batch['id']:02d}{n:03d}"
        if not row(c, "SELECT 1 x FROM enrollments WHERE roll_no = ?", (roll,)):
            return roll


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
              (uid, batch["id"], roll, clock.now().strftime("%Y-%m-%d")))
    c.execute("UPDATE users SET must_change_password = 1 WHERE id = ?", (uid,))  # choose own at first login
    return {"id": uid, "email": email, "roll_no": roll, "password": pw,
            "generated": not (b.password or "").strip()}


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
            cur = row(c, """SELECT e.batch_id, e.roll_no, e.joined_on, b.name FROM enrollments e
                            JOIN batches b ON b.id = e.batch_id WHERE e.student_id = ?""", (uid,))
            if cur and cur["batch_id"] != batch["id"]:
                # keep a record of the old batch, and start the new one today: the new batch's work set
                # before the move doesn't count against the student (scores use the current batch only)
                today = _now()[:10]
                c.execute("""INSERT INTO enrollment_history(student_id, batch_id, batch_name, roll_no, joined_on, left_on, moved_by)
                             VALUES (?,?,?,?,?,?,?)""",
                          (uid, cur["batch_id"], cur["name"], cur["roll_no"], cur["joined_on"], today, ctx.user["id"]))
                c.execute("UPDATE enrollments SET batch_id = ?, joined_on = ? WHERE student_id = ?", (batch["id"], today, uid))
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
