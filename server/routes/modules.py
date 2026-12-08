"""Department modules (the syllabus): an ordered list per department, each with the faculty who manage it.

The department head manages their department's modules (add, rename, reorder, remove, assign faculty);
the admin and academic head can too. Everyone on staff who can see the department can read them, and
each faculty member sees the modules they manage. New batches in a department start with its modules.

The modules page is the source for who teaches what: giving a module to a faculty member makes them its teacher in
every batch of the department (and puts the module on those batches' lists); taking it away removes that. The
batch assignments then show on their profile, the batch, tasks and evaluations. Modules nobody is given stay
unassigned.
"""
from .. import auth
from ..db import bump_version, row, rows
from ..schemas import ModuleIn, ModuleOrderIn, ModuleUpdateIn, given
from .common import ApiError, Ctx, DbRouter, Depends, _int, require, signed_in

router = DbRouter(tags=["modules"])

MAX_NAME, MAX_MODULES = 120, 100


def can_manage(user, dept_id):
    return user["role"] in auth.HEAD_ROLES or (user["role"] == "dept_head" and user["department_id"] == dept_id)


def module_names(c, dept_id):
    return [m["name"] for m in rows(c, "SELECT name FROM department_modules WHERE department_id = ? ORDER BY position, id",
                                    (dept_id,))]


def _with_faculty(c, mods):
    ids = ",".join(str(int(m["id"])) for m in mods) or "-1"
    fac = rows(c, f"""SELECT mf.module_id, u.id, u.name, u.role, u.active FROM module_faculty mf
                      JOIN users u ON u.id = mf.faculty_id WHERE mf.module_id IN ({ids}) ORDER BY u.name""")
    for m in mods:
        m["faculty"] = [{"id": f["id"], "name": f["name"], "role": f["role"], "active": f["active"]}
                        for f in fac if f["module_id"] == m["id"]]
    return mods


def _clean_name(v):
    name = " ".join(str(v or "").split())
    if not name:
        raise ApiError(400, "Give the module a name.")
    if len(name) > MAX_NAME:
        raise ApiError(400, f"Keep module names under {MAX_NAME} characters.")
    return name


def _faculty_ids(c, v):
    if v in (None, ""):
        return []
    if not isinstance(v, list):
        raise ApiError(400, "Choose the faculty from the list.")
    out = []
    for x in v:
        i = _int(x)
        if i in out:
            continue
        u = row(c, "SELECT id, role, active FROM users WHERE id = ?", (i,)) if i else None
        if not u or not u["active"] or u["role"] not in ("faculty", "mentor", "dept_head"):
            raise ApiError(400, "Modules can be given to active faculty, mentors or department heads.")
        out.append(i)
    return out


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


def module_faculty_ids(c, mid):
    return [r["faculty_id"] for r in rows(c, "SELECT faculty_id FROM module_faculty WHERE module_id = ?", (mid,))]


def _set_faculty(c, mid, ids):
    old = set(module_faculty_ids(c, mid))
    c.execute("DELETE FROM module_faculty WHERE module_id = ?", (mid,))
    c.executemany("INSERT INTO module_faculty(module_id, faculty_id) VALUES (?,?)", [(mid, i) for i in ids])
    m = row(c, "SELECT department_id, name FROM department_modules WHERE id = ?", (mid,))
    if m:
        teach_in_batches(c, m["department_id"], m["name"], add=[i for i in ids if i not in old], remove=[i for i in old if i not in ids])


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


def sync_department_teaching(c, dept_id):
    """Bring a department's batches in line with its modules page: every batch lists every module, the module's
    (active) faculty teach it in every batch, and anyone teaching a module in a batch is one of its faculty.
    Modules with no faculty stay unassigned. Returns the changes made."""
    changes = []
    bids = _dept_batch_ids(c, dept_id)
    mods = rows(c, "SELECT id, name FROM department_modules WHERE department_id = ? ORDER BY position, id", (dept_id,))
    for m in mods:
        for bid in bids:
            if not row(c, "SELECT 1 x FROM batch_subjects WHERE batch_id = ? AND LOWER(subject) = LOWER(?)", (bid, m["name"])):
                _batch_subject(c, bid, m["name"])
                changes.append(("list", None, bid, m["name"]))
        for bid in bids:  # someone teaching it in a batch is one of the module's faculty
            for r in rows(c, """SELECT fb.faculty_id FROM faculty_batches fb JOIN users u ON u.id = fb.faculty_id
                                WHERE fb.batch_id = ? AND LOWER(fb.subject) = LOWER(?) AND u.active = 1""", (bid, m["name"])):
                if r["faculty_id"] not in module_faculty_ids(c, m["id"]):
                    c.execute("INSERT INTO module_faculty(module_id, faculty_id) VALUES (?,?)", (m["id"], r["faculty_id"]))
                    changes.append(("module", r["faculty_id"], None, m["name"]))
        fac = [r["id"] for r in rows(c, """SELECT u.id FROM module_faculty mf JOIN users u ON u.id = mf.faculty_id
                                          WHERE mf.module_id = ? AND u.active = 1""", (m["id"],))]
        changes += teach_in_batches(c, dept_id, m["name"], add=fac, bids=bids)
    return changes


def _taken(c, dept_id, name, not_id=None):
    return row(c, "SELECT 1 x FROM department_modules WHERE department_id = ? AND lower(name) = lower(?) AND id != ?",
               (dept_id, name, not_id or -1))


def add_module(c, dept_id, name, faculty=()):
    name = _clean_name(name)
    if _taken(c, dept_id, name):
        raise ApiError(400, f"{name} is already a module of this department.")
    if row(c, "SELECT COUNT(*) n FROM department_modules WHERE department_id = ?", (dept_id,))["n"] >= MAX_MODULES:
        raise ApiError(400, f"A department can have at most {MAX_MODULES} modules.")
    pos = row(c, "SELECT COALESCE(MAX(position), 0) + 1 n FROM department_modules WHERE department_id = ?", (dept_id,))["n"]
    mid = c.execute("INSERT INTO department_modules(department_id, name, position) VALUES (?,?,?)", (dept_id, name, pos)).lastrowid
    for bid in _dept_batch_ids(c, dept_id):  # a new module goes on every batch of the department
        _batch_subject(c, bid, name)
    _set_faculty(c, mid, list(faculty))
    return mid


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


def _dept(ctx, did):
    d = row(ctx.conn, "SELECT id, name FROM departments WHERE id = ?", (did,))
    if not d or ctx.user["role"] == "student":
        raise ApiError(404, "Department not found.")
    # staff who can see the department, and anyone who manages one of its modules
    if did not in auth.visible_department_ids(ctx.conn, ctx.user) and not row(
            ctx.conn, """SELECT 1 x FROM module_faculty mf JOIN department_modules dm ON dm.id = mf.module_id
                         WHERE mf.faculty_id = ? AND dm.department_id = ?""", (ctx.user["id"], did)):
        raise ApiError(404, "Department not found.")
    return d


def _module(ctx, mid):
    m = row(ctx.conn, "SELECT * FROM department_modules WHERE id = ?", (mid,))
    if not m:
        raise ApiError(404, "Module not found.")
    _dept(ctx, m["department_id"])
    require(can_manage(ctx.user, m["department_id"]), "Only the department head (or the admin / academic head) can change modules.")
    return m


@router.get("/api/departments/{did:int}/modules")
def list_modules(did: int, ctx: Ctx = Depends(signed_in)):
    d = _dept(ctx, did)
    mods = rows(ctx.conn, "SELECT id, name, position FROM department_modules WHERE department_id = ? ORDER BY position, id", (did,))
    heads = rows(ctx.conn, "SELECT name FROM users WHERE role = 'dept_head' AND department_id = ? AND active = 1 ORDER BY name", (did,))
    return {"department": d, "heads": [h["name"] for h in heads], "can_manage": can_manage(ctx.user, did),
            "modules": _with_faculty(ctx.conn, mods)}


@router.post("/api/departments/{did:int}/modules")
def create_module(did: int, b: ModuleIn, ctx: Ctx = Depends(signed_in)):
    _dept(ctx, did)
    require(can_manage(ctx.user, did), "Only the department head (or the admin / academic head) can add modules.")
    mid = add_module(ctx.conn, did, b.name, _faculty_ids(ctx.conn, b.faculty_ids))
    ctx.conn.commit()
    bump_version()
    return {"id": mid}


@router.put("/api/departments/{did:int}/modules/order")
def order_modules(did: int, b: ModuleOrderIn, ctx: Ctx = Depends(signed_in)):
    _dept(ctx, did)
    require(can_manage(ctx.user, did), "Only the department head (or the admin / academic head) can reorder modules.")
    have = {m["id"] for m in rows(ctx.conn, "SELECT id FROM department_modules WHERE department_id = ?", (did,))}
    ids = [_int(x) for x in (b.ids if isinstance(b.ids, list) else [])]
    if sorted(i for i in ids if i is not None) != sorted(have) or len(set(ids)) != len(ids):
        raise ApiError(400, "Send every module of the department once, in the new order.")
    ctx.conn.executemany("UPDATE department_modules SET position = ? WHERE id = ?", [(p, i) for p, i in enumerate(ids, 1)])
    ctx.conn.commit()
    return {"ok": True}


@router.put("/api/modules/{mid:int}")
def update_module(mid: int, b: ModuleUpdateIn, ctx: Ctx = Depends(signed_in)):
    m = _module(ctx, mid)
    if given(b, "name"):
        name = _clean_name(b.name)
        if _taken(ctx.conn, m["department_id"], name, mid):
            raise ApiError(400, f"{name} is already a module of this department.")
        ctx.conn.execute("UPDATE department_modules SET name = ? WHERE id = ?", (name, mid))
        for bid in _dept_batch_ids(ctx.conn, m["department_id"]):  # the batches' lists and teachers follow the new name
            for t in ("batch_subjects", "faculty_batches"):
                ctx.conn.execute(f"UPDATE {t} SET subject = ? WHERE batch_id = ? AND LOWER(subject) = LOWER(?)", (name, bid, m["name"]))
    if given(b, "faculty_ids"):
        _set_faculty(ctx.conn, mid, _faculty_ids(ctx.conn, b.faculty_ids))
    ctx.conn.commit()
    bump_version()
    return {"ok": True}


@router.delete("/api/modules/{mid:int}")
def delete_module(mid: int, ctx: Ctx = Depends(signed_in)):
    m = _module(ctx, mid)
    ctx.conn.execute("DELETE FROM department_modules WHERE id = ?", (mid,))
    ctx.conn.commit()
    bump_version()
    return {"ok": True, "department_id": m["department_id"]}


@router.get("/api/modules")
def all_modules(ctx: Ctx = Depends(signed_in)):
    """Every department's modules (for choosing someone's modules); admin, academic head and department heads."""
    require(ctx.user["role"] in auth.HEAD_ROLES | {"dept_head"}, "Only heads can see every department's modules.")
    mods = rows(ctx.conn, """SELECT dm.id, dm.name, dm.position, dm.department_id, d.name department_name
                             FROM department_modules dm JOIN departments d ON d.id = dm.department_id
                             ORDER BY d.name, dm.position, dm.id""")
    n = {}
    for m in mods:
        n[m["department_id"]] = n.get(m["department_id"], 0) + 1
        m["number"] = n[m["department_id"]]
    return mods


@router.get("/api/me/modules")
def my_modules(ctx: Ctx = Depends(signed_in)):
    """The modules this person manages (their profile), with who else shares each one."""
    mods = rows(ctx.conn, """SELECT dm.id, dm.name, dm.position, dm.department_id, d.name department_name,
                                    (SELECT COUNT(*) + 1 FROM department_modules x WHERE x.department_id = dm.department_id
                                       AND (x.position < dm.position OR (x.position = dm.position AND x.id < dm.id))) number
                             FROM module_faculty mf JOIN department_modules dm ON dm.id = mf.module_id
                             JOIN departments d ON d.id = dm.department_id
                             WHERE mf.faculty_id = ? ORDER BY d.name, dm.position, dm.id""", (ctx.user["id"],))
    return _with_faculty(ctx.conn, mods)
