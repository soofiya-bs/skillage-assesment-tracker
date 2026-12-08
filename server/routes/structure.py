"""Departments and batches: create, edit and delete them, and assign teachers to a batch's subjects.

Admin and academic head manage these. Every write bumps the data version, so dashboards,
rankings and reports pick it up at once.
"""
import json
from ..db import bump_version, row, rows
from ..schemas import BatchIn, DepartmentIn, FacultyAssignIn, given
from .common import ApiError, Ctx, DbRouter, Depends, _int, require_roles
from ..catalog import module_teachers_for_new_subjects, sync_modules
from ..staffing import _batch, _teach_subject

router = DbRouter(tags=["structure"])

MANAGERS = {"admin", "academic_head"}
TIMINGS = ("morning", "afternoon", "full_day")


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


def _link_module(c, batch, subject, faculty_id):
    """Teaching a subject that is one of the department's modules makes the teacher one of that module's faculty."""
    m = row(c, "SELECT id FROM department_modules WHERE department_id = ? AND lower(name) = lower(?)",
            (batch["department_id"], subject))
    if m:
        c.execute("INSERT OR IGNORE INTO module_faculty(module_id, faculty_id) VALUES (?,?)", (m["id"], faculty_id))


def _check_mentor(c, mid):
    if mid in (None, ""):
        return None
    # mentors, or faculty members who also mentor
    m = row(c, "SELECT id FROM users WHERE id = ? AND role IN ('mentor','faculty') AND active = 1", (_int(mid),))
    if not m:
        raise ApiError(400, "Choose an active mentor or faculty member.")
    return m["id"]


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
