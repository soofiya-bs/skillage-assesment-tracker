"""Each department's modules and who teaches them in every batch.

Shared by the routes for tasks, module evaluations, the Modules page, people management and the
reports, so none of those route files has to import another. (Moved out of routes/modules.py and
routes/module_ratings.py; the behaviour is unchanged.)"""
from . import auth
from .db import row, rows
from .deps import ApiError

MAX_NAME = 120  # longest module name


def module_names(c, dept_id):
    return [m["name"] for m in rows(c, "SELECT name FROM department_modules WHERE department_id = ? ORDER BY position, id",
                                    (dept_id,))]


def _clean_name(v):
    name = " ".join(str(v or "").split())
    if not name:
        raise ApiError(400, "Give the module a name.")
    if len(name) > MAX_NAME:
        raise ApiError(400, f"Keep module names under {MAX_NAME} characters.")
    return name


def _dept_batch_ids(c, dept_id):
    return [r["id"] for r in rows(c, "SELECT id FROM batches WHERE department_id = ? ORDER BY id", (dept_id,))]


def _batch_subject(c, bid, name):
    """The module on the batch's list (its stored spelling), adding it at the end when it isn't there yet."""
    have = row(c, "SELECT subject FROM batch_subjects WHERE batch_id = ? AND LOWER(subject) = LOWER(?)", (bid, name))
    if have:
        return have["subject"]
    c.execute("INSERT INTO batch_subjects(batch_id, subject, position) VALUES (?, ?, (SELECT MAX(position) + 1 FROM batch_subjects WHERE batch_id = ?))",
              (bid, name, bid))
    return name


def teach_in_batches(c, dept_id, name, add=(), remove=(), bids=None):
    """Make faculty teach (or stop teaching) a department module in its batches. Returns the changes made."""
    changes = []
    for bid in (bids if bids is not None else _dept_batch_ids(c, dept_id)):
        if add:
            subj = _batch_subject(c, bid, name)
            for fid in add:
                if not row(c, "SELECT 1 x FROM faculty_batches WHERE faculty_id = ? AND batch_id = ? AND LOWER(subject) = LOWER(?)",
                           (fid, bid, subj)):
                    c.execute("INSERT INTO faculty_batches(faculty_id, batch_id, subject) VALUES (?,?,?)", (fid, bid, subj))
                    changes.append(("teach", fid, bid, subj))
        for fid in remove:
            args = (fid, bid, name)
            if row(c, "SELECT 1 x FROM faculty_batches WHERE faculty_id = ? AND batch_id = ? AND LOWER(subject) = LOWER(?)", args):
                c.execute("DELETE FROM faculty_batches WHERE faculty_id = ? AND batch_id = ? AND LOWER(subject) = LOWER(?)", args)
                changes.append(("stop", fid, bid, name))
    return changes


def module_teachers_for_new_subjects(c, batch_id, subjects):
    """A batch got these subjects: the department's faculty for each one that is a module start teaching it there."""
    b = row(c, "SELECT department_id FROM batches WHERE id = ?", (batch_id,))
    if not b:
        return
    for s in subjects:
        m = row(c, "SELECT id, name FROM department_modules WHERE department_id = ? AND LOWER(name) = LOWER(?)", (b["department_id"], s))
        if m:
            fac = [r["id"] for r in rows(c, """SELECT u.id FROM module_faculty mf JOIN users u ON u.id = mf.faculty_id
                                              WHERE mf.module_id = ? AND u.active = 1""", (m["id"],))]
            teach_in_batches(c, b["department_id"], s, add=fac, bids=[batch_id])


def sync_modules(c, dept_id, names):
    """Make the department's modules exactly these names, in this order (kept modules keep their faculty)."""
    clean = []
    for n in names:
        n = _clean_name(n)
        if n.lower() not in [x.lower() for x in clean]:
            clean.append(n)
    have = {m["name"].lower(): m["id"] for m in rows(c, "SELECT id, name FROM department_modules WHERE department_id = ?", (dept_id,))}
    for key, mid in have.items():
        if key not in [x.lower() for x in clean]:
            c.execute("DELETE FROM department_modules WHERE id = ?", (mid,))
    for pos, n in enumerate(clean, 1):
        if n.lower() in have:
            c.execute("UPDATE department_modules SET position = ? WHERE id = ?", (pos, have[n.lower()]))
        else:
            c.execute("INSERT INTO department_modules(department_id, name, position) VALUES (?,?,?)", (dept_id, n, pos))


def batch_subjects(c, bid):
    """The batch's subjects (lower-case name -> name): its subject list and what its teachers teach."""
    names = [r["subject"] for r in rows(c, "SELECT subject FROM batch_subjects WHERE batch_id = ?", (bid,))]
    names += [r["subject"] for r in rows(c, """SELECT DISTINCT fb.subject FROM faculty_batches fb JOIN users u ON u.id = fb.faculty_id
                                               WHERE fb.batch_id = ? AND u.active = 1""", (bid,))]
    return {n.strip().lower(): n.strip() for n in names if n and n.strip()}


def batch_modules(c, b):
    """The batch's modules in its own order: its subject list (ordered by the mentor; modules not placed yet follow
    in the department's syllabus order), plus anything its teachers teach. A batch without a list of its own uses
    the department's syllabus."""
    dept = [m["name"].strip() for m in rows(c, "SELECT name FROM department_modules WHERE department_id = ? ORDER BY position, id",
                                             (b["department_id"],))]
    dpos = {n.lower(): i for i, n in enumerate(dept)}
    own = rows(c, "SELECT subject, position FROM batch_subjects WHERE batch_id = ?", (b["id"],))
    own = [(r["subject"].strip(), r["position"]) for r in own if r["subject"] and r["subject"].strip()]
    if not own:
        names = list(dept)
    else:
        own.sort(key=lambda x: (x[1] is None, x[1] if x[1] is not None else 0, dpos.get(x[0].lower(), 10 ** 6), x[0].lower()))
        names = [n for n, _ in own]
    seen = {n.lower() for n in names}
    for n in sorted(batch_subjects(c, b["id"]).values(), key=str.lower):
        if n.lower() not in seen:
            names.append(n)
            seen.add(n.lower())
    return names


def modules_of_batches(c, bids):
    """{batch_id: [{"subject", "n", "faculty": [{"id", "name"}]}]} for many batches at once, by the same rules as
    batch_modules and module_teachers (the batch's own order; its active teachers, else the active staff who manage
    the module in the department). The one source of a batch's modules for the staff form, tasks and evaluations."""
    bids = sorted({int(b) for b in bids if b})
    if not bids:
        return {}
    ids = ",".join(map(str, bids))
    batches = {b["id"]: b for b in rows(c, f"SELECT id, department_id FROM batches WHERE id IN ({ids})")}
    dids = ",".join(str(int(b["department_id"])) for b in batches.values()) or "-1"
    dept = {}
    for m in rows(c, f"SELECT id, department_id, name FROM department_modules WHERE department_id IN ({dids}) ORDER BY position, id"):
        dept.setdefault(m["department_id"], []).append(m["name"].strip())
    managers = {}
    for r in rows(c, f"""SELECT dm.department_id, LOWER(TRIM(dm.name)) n, u.id, u.name FROM module_faculty mf
                        JOIN department_modules dm ON dm.id = mf.module_id JOIN users u ON u.id = mf.faculty_id
                        WHERE dm.department_id IN ({dids}) AND u.active = 1 ORDER BY u.name"""):
        managers.setdefault((r["department_id"], r["n"]), []).append({"id": r["id"], "name": r["name"]})
    teachers = {}
    for r in rows(c, f"""SELECT fb.batch_id, fb.subject, u.id, u.name FROM faculty_batches fb JOIN users u ON u.id = fb.faculty_id
                        WHERE fb.batch_id IN ({ids}) AND u.active = 1 ORDER BY u.name"""):
        teachers.setdefault((r["batch_id"], r["subject"].strip().lower()), []).append({"id": r["id"], "name": r["name"]})
        teachers.setdefault((r["batch_id"], "__names__"), []).append(r["subject"].strip())
    own = {}
    for r in rows(c, f"SELECT batch_id, subject, position FROM batch_subjects WHERE batch_id IN ({ids})"):
        if r["subject"] and r["subject"].strip():
            own.setdefault(r["batch_id"], []).append((r["subject"].strip(), r["position"]))
    out = {}
    for bid, b in batches.items():
        dl = dept.get(b["department_id"], [])
        dpos = {n.lower(): i for i, n in enumerate(dl)}
        if bid in own:
            lst = sorted(own[bid], key=lambda x: (x[1] is None, x[1] if x[1] is not None else 0, dpos.get(x[0].lower(), 10 ** 6), x[0].lower()))
            names = [n for n, _ in lst]
        else:
            names = list(dl)
        seen = {n.lower() for n in names}
        for n in sorted(set(teachers.get((bid, "__names__"), [])), key=str.lower):
            if n.lower() not in seen:
                names.append(n)
                seen.add(n.lower())
        out[bid] = [{"subject": n, "n": i,
                     "faculty": teachers.get((bid, n.lower())) or managers.get((b["department_id"], n.lower()), [])}
                    for i, n in enumerate(names, 1)]
    return out


def sees_all_modules(c, user, b):
    """The batch's mentor, its department head and the academic head / admin / operations see every module's
    evaluation; anyone else (faculty) only the modules assigned to them."""
    role = user["role"]
    if role in auth.VIEW_ALL_ROLES or b.get("mentor_id") == user["id"]:
        return True
    return role == "dept_head" and b["id"] in auth.visible_batch_ids(c, user)


def module_teachers(c, b, subject):
    """The faculty assigned to a module in a batch: its teachers there, else whoever manages it in the department."""
    t = rows(c, """SELECT u.id, u.name FROM faculty_batches fb JOIN users u ON u.id = fb.faculty_id
                   WHERE fb.batch_id = ? AND LOWER(fb.subject) = LOWER(?) AND u.active = 1 ORDER BY u.name""", (b["id"], subject))
    if t:
        return t
    return rows(c, """SELECT u.id, u.name FROM department_modules dm JOIN module_faculty mf ON mf.module_id = dm.id
                      JOIN users u ON u.id = mf.faculty_id
                      WHERE dm.department_id = ? AND LOWER(TRIM(dm.name)) = LOWER(?) AND u.active = 1 ORDER BY u.name""",
                (b["department_id"], subject))
