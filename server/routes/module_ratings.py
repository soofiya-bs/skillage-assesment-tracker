"""Monthly module evaluation.

Every module a batch covers in a month has an evaluation. A module counts as covered when the timetable has a class
of it already held that month (a class's module is the one picked when it was booked; older classes count when
their title matches one of the batch's subjects), or when the batch's mentor marked it covered for that month (for
months before the timetable was kept). Each batch has its own list of modules in its own order.

Faculty see only the evaluations of the modules assigned to them; the batch's mentor, the department head and the
academic head / admin see all of them.

The faculty assigned to the module (who taught its classes that month, or teaches it in the batch) evaluates every
student on three criteria, 1-5 each: engagement in class, activity submission (only when the faculty turns it on
for that module) and overall understanding of the topic. The deadline is the last day of the month; evaluations
still missing after that are overdue, and ones entered after it are marked late. The academic head / admin can
evaluate too, e.g. when a teacher has left. Results show on the student's profile and in the batch report.
"""
import re

from .. import auth, module_import, timetable_import
from ..db import bump_version, row, rows
from ..module_scores import CRITERIA, calc, due_at, month_end, score10
from ..schemas import BatchModulesIn, ModuleActivityIn, ModuleCoverageIn, ModuleImportIn, ModuleProgressIn, ModuleRatingsIn
from ..clock import now_ist
from ..catalog import batch_modules, batch_subjects, module_teachers, module_teachers_for_new_subjects, modules_of_batches, sees_all_modules
from .common import ApiError, Ctx, DbRouter, Depends, RawResponse, _int, require, signed_in

router = DbRouter(tags=["module evaluation"])

MONTH_RX = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
RATERS = auth.STAFF_ROLES  # who may evaluate at all (then per module, see can_rate)


def _now():
    return now_ist().strftime("%Y-%m-%d %H:%M:%S")


def this_month():
    return now_ist().strftime("%Y-%m")


def _month(v):
    v = (v or "").strip() or this_month()
    if not MONTH_RX.match(v):
        raise ApiError(400, "Give the month as YYYY-MM.")
    if v > this_month():
        raise ApiError(400, "That month hasn't started yet.")
    return v


def _next_month(m):
    y, mo = int(m[:4]), int(m[5:])
    return f"{y + (mo == 12)}-{(mo % 12) + 1:02d}"


def _prev_months(n):
    """The current month and the n-1 before it, newest first."""
    y, m = int(this_month()[:4]), int(this_month()[5:])
    out = []
    for _ in range(n):
        out.append(f"{y}-{m:02d}")
        y, m = (y - 1, 12) if m == 1 else (y, m - 1)
    return out


def my_modules(c, user, bid, mods=None):
    """The modules of a batch this person teaches (lower-case names), by the rules above."""
    mods = mods if mods is not None else modules_of_batches(c, [bid]).get(bid, [])
    return {m["subject"].lower() for m in mods if any(f["id"] == user["id"] for f in m["faculty"])}


def can_manage_modules(c, user, b):
    """Who sets a batch's module order and marks the modules it covered: its mentor, its department head, the heads."""
    return user["role"] in auth.HEAD_ROLES or b.get("mentor_id") == user["id"] or         (user["role"] == "dept_head" and b["id"] in auth.visible_batch_ids(c, user))


def covered(c, bid, month):
    """The modules a batch covered in a month: classes already held, grouped by module, with who taught them."""
    subjects = batch_subjects(c, bid)
    evs = rows(c, """SELECT e.title, e.subject, e.start_at, e.host_id, u.name host_name, u.active host_active FROM events e
                     LEFT JOIN users u ON u.id = e.host_id
                     WHERE e.batch_id = ? AND e.kind = 'class' AND e.start_at >= ? AND e.start_at < ? AND e.start_at <= ?
                     ORDER BY e.start_at""", (bid, f"{month}-01", f"{_next_month(month)}-01", _now()))
    out = {}
    for e in evs:
        name = (e["subject"] or "").strip() or subjects.get((e["title"] or "").strip().lower())
        if not name:
            continue  # a class that isn't tied to a module
        m = out.setdefault(name.lower(), {"subject": name, "sessions": 0, "first": e["start_at"][:10], "last": None, "faculty": {}})
        m["sessions"] += 1
        m["last"] = e["start_at"][:10]
        if e["host_id"] and e["host_active"]:  # a deactivated account no longer counts as the module's faculty
            m["faculty"][e["host_id"]] = e["host_name"]
    for m in out.values():
        m["faculty"] = [{"id": k, "name": v} for k, v in m["faculty"].items()]
        m["marked"] = False
    for r in rows(c, """SELECT mc.subject, mc.marked_at, u.name marked_by_name FROM module_coverage mc
                        LEFT JOIN users u ON u.id = mc.marked_by WHERE mc.batch_id = ? AND mc.month = ?""", (bid, month)):
        name = subjects.get(r["subject"].strip().lower(), r["subject"].strip())
        m = out.setdefault(name.lower(), {"subject": name, "sessions": 0, "first": None, "last": None, "faculty": []})
        m.update(marked=True, marked_by_name=r["marked_by_name"])
    return sorted(out.values(), key=lambda m: m["subject"].lower())


def _batch(c, bid):
    b = row(c, "SELECT id, name, department_id, mentor_id FROM batches WHERE id = ?", (bid,))
    if not b:
        raise ApiError(404, "Batch not found.")
    return b


def can_rate(c, user, batch, module, month=None):
    """The faculty assigned to the module (taught it that month, or teaches it in the batch); heads as a fallback.
    Once the month's deadline has passed, the batch's mentor can enter (or complete) the marks too."""
    role, uid = user["role"], user["id"]
    if role not in RATERS:
        return False
    if role in auth.HEAD_ROLES or any(f["id"] == uid for f in module["faculty"]):
        return True
    if month and batch.get("mentor_id") == uid and _now() > due_at(month):
        return True
    return any(t["id"] == uid for t in module_teachers(c, batch, module["subject"]))


def _can_view(c, user, bid):
    if user["role"] in auth.REPORT_ROLES and bid in auth.visible_batch_ids(c, user):
        return True
    return user["role"] in RATERS and bool(row(c, "SELECT 1 x FROM events WHERE batch_id = ? AND host_id = ? AND kind = 'class'",
                                               (bid, user["id"])))


def _students(c, bid):
    return rows(c, """SELECT u.id, u.name, e.roll_no FROM enrollments e JOIN users u ON u.id = e.student_id
                      WHERE e.batch_id = ? AND u.active = 1 ORDER BY e.roll_no, u.name""", (bid,))


def _ratings(c, bid, month):
    return rows(c, """SELECT r.student_id, r.subject, r.score, r.engagement, r.activity, r.understanding, r.note, r.rated_at,
                             u.name rated_by_name FROM module_ratings r
                      LEFT JOIN users u ON u.id = r.rated_by WHERE r.batch_id = ? AND r.month = ?""", (bid, month))


def activity_flags(c, bid, month):
    """lower-case module -> whether activity submission is one of its criteria that month"""
    return {r["subject"].lower(): bool(r["activity_on"])
            for r in rows(c, "SELECT subject, activity_on FROM module_evals WHERE batch_id = ? AND month = ?", (bid, month))}


def _status(month, done):
    if done:
        return "complete"
    return "overdue" if _now() > due_at(month) else "open"


def month_summary(c, bid, month, user=None, students=None):
    """Each module evaluation of the month: sessions, teachers, criteria, deadline, how many are done, the average."""
    students = students if students is not None else _students(c, bid)
    ids = {s["id"] for s in students}
    recs = [r for r in _ratings(c, bid, month) if r["student_id"] in ids]
    flags = activity_flags(c, bid, month)
    batch = _batch(c, bid)
    due = due_at(month)
    out = []
    for m in covered(c, bid, month):
        on = flags.get(m["subject"].lower(), False)
        assigned = {t["id"]: t["name"] for t in module_teachers(c, batch, m["subject"])}
        assigned.update({f["id"]: f["name"] for f in m["faculty"]})
        done = [(r, calc(r, on)) for r in recs if r["subject"].lower() == m["subject"].lower()]
        done = [(r, x) for r, x in done if x["complete"]]
        pcts = [x["pct"] for _, x in done]
        out.append(dict(m, activity_on=on, due=month_end(month), rated=len(done), students=len(students),
                        late=sum(1 for r, _ in done if r["rated_at"] > due),
                        avg_pct=round(sum(pcts) / len(pcts)) if pcts else None,
                        status=_status(month, len(done) >= len(students) > 0),
                        assigned=[{"id": k, "name": v} for k, v in assigned.items()],
                        can_rate=can_rate(c, user, batch, m, month) if user else False))
    return out


def is_assigned(user, m):
    return any(f["id"] == user["id"] for f in m.get("assigned", []) + m.get("faculty", []))


def visible_modules(c, user, b, mods):
    """The module evaluations this person may see in a batch (see sees_all_modules)."""
    return mods if sees_all_modules(c, user, b) else [m for m in mods if is_assigned(user, m)]


def _module(c, bid, month, subject):
    name = (subject or "").strip().lower()
    m = next((m for m in covered(c, bid, month) if m["subject"].lower() == name), None)
    if not m:
        raise ApiError(400, "That module wasn't covered in this batch that month (no classes on the timetable, and the mentor "
                            "hasn't marked it), so there's nothing to evaluate yet.")
    return m


@router.get("/api/batches/{bid:int}/module-ratings")
def batch_module_ratings(bid: int, ctx: Ctx = Depends(signed_in)):
    """?month=YYYY-MM (default this month): each module evaluation of the month, every student and their marks."""
    c, u = ctx.conn, ctx.user
    b = _batch(c, bid)
    if not _can_view(c, u, bid):
        raise ApiError(404, "Batch not found.")
    month = _month(ctx.q("month"))
    students = _students(c, bid)
    by = {}
    for r in _ratings(c, bid, month):
        by.setdefault(r["subject"].lower(), {})[r["student_id"]] = r
    due = due_at(month)
    modules = visible_modules(c, u, b, month_summary(c, bid, month, u, students))
    for m in modules:
        m["ratings"] = {}
        for sid, r in by.get(m["subject"].lower(), {}).items():
            m["ratings"][sid] = dict(calc(r, m["activity_on"]), engagement=r["engagement"], activity=r["activity"],
                                     understanding=r["understanding"], note=r["note"], rated_by_name=r["rated_by_name"],
                                     rated_at=r["rated_at"], late=r["rated_at"] > due)
    return {"batch": {"id": b["id"], "name": b["name"]}, "month": month, "this_month": this_month(),
            "months": _prev_months(12), "students": students, "modules": modules,
            "criteria": [{"key": k, "label": l} for k, l in CRITERIA]}


def _mark(v, label):
    if v in (None, ""):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        raise ApiError(400, f"{label}: give a mark from 1 to 5.")
    if f != int(f) or not 1 <= f <= 5:
        raise ApiError(400, f"{label}: give a mark from 1 to 5.")
    return int(f)


@router.post("/api/batches/{bid:int}/module-ratings")
def save_module_ratings(bid: int, body: ModuleRatingsIn, ctx: Ctx = Depends(signed_in)):
    """Save evaluations (1-5 per criterion) for one module and month; all marks blank clears that student's."""
    c, u = ctx.conn, ctx.user
    b = _batch(c, bid)
    month = _month(body.month)
    module = _module(c, bid, month, body.subject)
    require(can_rate(c, u, b, module, month),
            "Only the faculty assigned to this module can evaluate it (the batch mentor too, once the deadline has passed).")
    on = activity_flags(c, bid, month).get(module["subject"].lower(), False)
    roster = {s["id"] for s in _students(c, bid)}
    stamp = _now()
    labels = dict(CRITERIA)
    saved = cleared = 0
    for r in body.ratings:
        if r.student_id not in roster:
            continue
        key = (bid, r.student_id, month, module["subject"])
        e, a, un = (_mark(r.engagement, labels["engagement"]), _mark(r.activity, labels["activity"]),
                    _mark(r.understanding, labels["understanding"]))
        if e is None and a is None and un is None:
            if row(c, "SELECT 1 x FROM module_ratings WHERE batch_id = ? AND student_id = ? AND month = ? AND subject = ?", key):
                c.execute("DELETE FROM module_ratings WHERE batch_id = ? AND student_id = ? AND month = ? AND subject = ?", key)
                cleared += 1
            continue
        if e is None or un is None or (on and a is None):
            need = [labels[k] for k, v in (("engagement", e), ("activity", a), ("understanding", un))
                    if v is None and (k != "activity" or on)]
            raise ApiError(400, "Give every mark for each student you evaluate (missing: " + ", ".join(need) + ").")
        x = calc({"engagement": e, "activity": a, "understanding": un}, on)
        c.execute("""INSERT INTO module_ratings(batch_id, student_id, month, subject, score, engagement, activity, understanding,
                                                 note, rated_by, rated_at)
                     VALUES (?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(batch_id, student_id, month, subject) DO UPDATE SET
                     score=excluded.score, engagement=excluded.engagement, activity=excluded.activity,
                     understanding=excluded.understanding, note=excluded.note, rated_by=excluded.rated_by,
                     rated_at=excluded.rated_at""",
                  (*key, score10(x["total"], x["max"]), e, a, un, (r.note or "").strip()[:300] or None, u["id"], stamp))
        saved += 1
    c.commit()
    return {"ok": True, "saved": saved, "cleared": cleared}


@router.post("/api/batches/{bid:int}/module-ratings/activity")
def set_activity_criterion(bid: int, body: ModuleActivityIn, ctx: Ctx = Depends(signed_in)):
    """Turn the activity-submission criterion on or off for one module and month (the assigned faculty)."""
    c, u = ctx.conn, ctx.user
    b = _batch(c, bid)
    month = _month(body.month)
    module = _module(c, bid, month, body.subject)
    require(can_rate(c, u, b, module, month), "Only the faculty assigned to this module can change its criteria.")
    on = 1 if body.on else 0
    c.execute("""INSERT INTO module_evals(batch_id, month, subject, activity_on, updated_by, updated_at) VALUES (?,?,?,?,?,?)
                 ON CONFLICT(batch_id, month, subject) DO UPDATE SET activity_on=excluded.activity_on,
                 updated_by=excluded.updated_by, updated_at=excluded.updated_at""",
              (bid, month, module["subject"], on, u["id"], _now()))
    # keep the stored 0-10 score in step with the criteria that now count
    for r in rows(c, "SELECT * FROM module_ratings WHERE batch_id = ? AND month = ? AND LOWER(subject) = LOWER(?)",
                  (bid, month, module["subject"])):
        x = calc(r, bool(on))
        if x["complete"] and not x["legacy"]:
            c.execute("UPDATE module_ratings SET score = ? WHERE id = ?", (score10(x["total"], x["max"]), r["id"]))
    c.commit()
    return {"ok": True, "activity_on": bool(on)}


def _assigned(user, module, taught):
    """Whether this person is the faculty assigned to the module (taught it, or teaches it in the batch)."""
    return any(f["id"] == user["id"] for f in module["faculty"]) or (module["batch_id"], module["subject"].lower()) in taught


def _visible_bids(c, u):
    bids = set(auth.visible_batch_ids(c, u))
    if u["role"] in RATERS:  # plus the batches they taught a class in
        bids |= {r["batch_id"] for r in rows(c, """SELECT DISTINCT batch_id FROM events WHERE host_id = ? AND kind = 'class'
                                                   AND batch_id IS NOT NULL""", (u["id"],))}
        # and the batches where they evaluate a module they manage in the department (no teacher for it there)
        bids |= {r["id"] for r in rows(c, """SELECT DISTINCT b.id FROM module_faculty mf JOIN department_modules dm ON dm.id = mf.module_id
                                             JOIN batches b ON b.department_id = dm.department_id WHERE mf.faculty_id = ?""", (u["id"],))}
    return bids


def _batch_module(c, b, subject):
    """A module of this batch (or of its department's syllabus), by name, in its stored spelling."""
    name = (subject or "").strip().lower()
    for n in batch_modules(c, b) + [m["name"].strip() for m in rows(c, "SELECT name FROM department_modules WHERE department_id = ?",
                                                                        (b["department_id"],))]:
        if n.lower() == name:
            return n
    raise ApiError(400, "Pick one of this batch's modules.")


@router.post("/api/batches/{bid:int}/module-coverage")
def mark_module_covered(bid: int, body: ModuleCoverageIn, ctx: Ctx = Depends(signed_in)):
    """The mentor marks a module covered (or not) in a month, for months the timetable doesn't show. Classes held on
    the timetable count on their own; this only adds to them."""
    c, u = ctx.conn, ctx.user
    b = _batch(c, bid)
    require(can_manage_modules(c, u, b), "Only the batch's mentor or a head can mark the modules covered.")
    month = _month(body.month)
    subject = _batch_module(c, b, body.subject)
    if body.covered:
        c.execute("""INSERT INTO module_coverage(batch_id, month, subject, marked_by, marked_at) VALUES (?,?,?,?,?)
                     ON CONFLICT(batch_id, month, subject) DO NOTHING""", (bid, month, subject, u["id"], _now()))
    else:
        m = next((m for m in covered(c, bid, month) if m["subject"].lower() == subject.lower()), None)
        if m and not m["sessions"] and row(c, """SELECT 1 x FROM module_ratings WHERE batch_id = ? AND month = ?
                                                 AND LOWER(subject) = LOWER(?)""", (bid, month, subject)):
            raise ApiError(400, f"{subject} has already been evaluated for {month}, so it stays covered.")
        c.execute("DELETE FROM module_coverage WHERE batch_id = ? AND month = ? AND LOWER(subject) = LOWER(?)", (bid, month, subject))
    c.commit()
    return {"ok": True, "subject": subject, "month": month, "covered": bool(body.covered)}


@router.get("/api/batches/{bid:int}/modules")
def get_batch_modules(bid: int, ctx: Ctx = Depends(signed_in)):
    """The batch's modules in its order, with their assigned faculty, and the department's modules it doesn't have."""
    c, u = ctx.conn, ctx.user
    b = _batch(c, bid)
    if u["role"] not in auth.REPORT_ROLES or bid not in _visible_bids(c, u):
        raise ApiError(404, "Batch not found.")
    names = batch_modules(c, b)
    have = {n.lower() for n in names}
    dept = [m["name"].strip() for m in rows(c, "SELECT name FROM department_modules WHERE department_id = ? ORDER BY position, id",
                                             (b["department_id"],))]
    own = bool(row(c, "SELECT 1 x FROM batch_subjects WHERE batch_id = ?", (bid,)))
    return {"batch": {"id": b["id"], "name": b["name"]}, "can_edit": can_manage_modules(c, u, b), "own_list": own,
            "modules": [{"subject": n, "faculty": module_teachers(c, b, n)} for n in names],
            "available": [n for n in dept if n.lower() not in have]}


@router.put("/api/batches/{bid:int}/modules")
def set_batch_modules(bid: int, body: BatchModulesIn, ctx: Ctx = Depends(signed_in)):
    """Set the batch's modules and their order (the mentor, the department head or a head)."""
    c, u = ctx.conn, ctx.user
    b = _batch(c, bid)
    require(can_manage_modules(c, u, b), "Only the batch's mentor or a head can change its modules.")
    new = []
    for x in body.modules or []:
        x = " ".join(str(x or "").split())
        if x and x.lower() not in [n.lower() for n in new]:
            new.append(x)
    if not new:
        raise ApiError(400, "Keep at least one module.")
    if any(len(x) > 120 for x in new):
        raise ApiError(400, "Module names can be at most 120 characters.")
    old = {r["subject"].lower(): r["subject"] for r in rows(c, "SELECT subject FROM batch_subjects WHERE batch_id = ?", (bid,))}
    want = {x.lower() for x in new}
    gone = [v for k, v in old.items() if k not in want]
    busy = [x for x in gone if row(c, """SELECT 1 x FROM faculty_batches fb JOIN users u ON u.id = fb.faculty_id
                                         WHERE fb.batch_id = ? AND LOWER(fb.subject) = LOWER(?) AND u.active = 1""", (bid, x))]
    if busy:
        raise ApiError(400, f"Remove the teacher from {', '.join(busy)} before taking it off this batch.")
    for x in gone:
        c.execute("DELETE FROM batch_subjects WHERE batch_id = ? AND subject = ?", (bid, x))
    for i, x in enumerate(new, 1):
        if x.lower() in old:
            c.execute("UPDATE batch_subjects SET position = ? WHERE batch_id = ? AND subject = ?", (i, bid, old[x.lower()]))
        else:
            c.execute("INSERT INTO batch_subjects(batch_id, subject, position) VALUES (?,?,?)", (bid, x, i))
    module_teachers_for_new_subjects(c, bid, [x for x in new if x.lower() not in old])  # the module's faculty teach it here
    c.commit()
    bump_version()
    return {"ok": True, "modules": batch_modules(c, b)}


@router.get("/api/batches/{bid:int}/modules/template")
def batch_modules_template(bid: int, ctx: Ctx = Depends(signed_in)):
    """An Excel file of the batch's modules (Module, Faculty, Hours) to edit and upload, with help and the staff list."""
    b = _batch(ctx.conn, bid)
    require(can_manage_modules(ctx.conn, ctx.user, b), "Only the batch's mentor or a head can import its modules.")
    safe = re.sub(r"[^A-Za-z0-9]+", "-", b["name"]).strip("-").lower() or "batch"
    return RawResponse(module_import.template_xlsx(ctx.conn, b), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                       {"Content-Disposition": f'attachment; filename="modules-{safe}.xlsx"'})


@router.post("/api/batches/{bid:int}/modules/import")
def import_batch_modules(bid: int, body: ModuleImportIn, ctx: Ctx = Depends(signed_in)):
    """Check a modules file and show what it would set; with commit, make it the batch's module list."""
    c = ctx.conn
    b = _batch(c, bid)
    require(can_manage_modules(c, ctx.user, b), "Only the batch's mentor or a head can import its modules.")
    try:
        items = module_import.read_rows(body.filename, body.data)
    except timetable_import.FileProblem as e:
        raise ApiError(400, str(e))
    if not items:
        raise ApiError(400, "The file has no modules under the heading row.")
    lines, removed = module_import.check(c, b, items)
    count = {k: sum(1 for x in lines if x["status"] == k) for k in ("ok", "error")}
    saved = 0
    if body.commit:
        if not count["ok"]:
            raise ApiError(400, "No module in the file can be imported.")
        saved = module_import.apply(c, b, lines)
        c.commit()
        bump_version()
    return {"rows": lines, "count": count, "removed": removed, "saved": saved}


def _ensure_own_list(c, b):
    """Give a batch that shows its department's syllabus a module list of its own (same modules, same order), so a
    module's hours can be stored on it."""
    if not row(c, "SELECT 1 x FROM batch_subjects WHERE batch_id = ?", (b["id"],)):
        for i, n in enumerate(batch_modules(c, b), 1):
            c.execute("INSERT INTO batch_subjects(batch_id, subject, position) VALUES (?,?,?)", (b["id"], n, i))


def can_complete(c, u, b, subject):
    """The batch's mentor or a head, or a faculty member teaching the module in the batch."""
    return can_manage_modules(c, u, b) or any(t["id"] == u["id"] for t in module_teachers(c, b, subject))


@router.put("/api/batches/{bid:int}/modules/progress")
def set_module_progress(bid: int, body: ModuleProgressIn, ctx: Ctx = Depends(signed_in)):
    """A module's progress in a batch: the mentor sets the planned hours and the hours taken so far; the module's
    faculty or the mentor marks it complete (or not)."""
    c, u = ctx.conn, ctx.user
    b = _batch(c, bid)
    if bid not in _visible_bids(c, u):
        raise ApiError(404, "Batch not found.")
    sent = body.model_fields_set
    name = next((n for n in batch_modules(c, b) if n.lower() == (body.subject or "").strip().lower()), None)
    if not name:
        raise ApiError(400, "Pick one of this batch's modules.")
    if {"planned_hours", "hours_taken"} & sent:
        require(can_manage_modules(c, u, b), "Only the batch's mentor or a head can enter the hours.")
    if "complete" in sent:
        require(can_complete(c, u, b, name), "Only the module's faculty or the batch's mentor can mark it complete.")
    if not ({"planned_hours", "hours_taken", "complete"} & sent):
        raise ApiError(400, "Nothing to change.")
    _ensure_own_list(c, b)
    if not row(c, "SELECT 1 x FROM batch_subjects WHERE batch_id = ? AND subject = ?", (bid, name)):
        last = row(c, "SELECT MAX(position) p FROM batch_subjects WHERE batch_id = ?", (bid,))
        c.execute("INSERT INTO batch_subjects(batch_id, subject, position) VALUES (?,?,?)", (bid, name, (last["p"] or 0) + 1))
    for col in ("planned_hours", "hours_taken"):
        if col in sent:
            try:
                v = module_import.parse_hours(getattr(body, col))
            except ValueError as e:
                raise ApiError(400, str(e))
            c.execute(f"UPDATE batch_subjects SET {col} = ? WHERE batch_id = ? AND subject = ?", (v, bid, name))
    if "complete" in sent:
        if body.complete:
            c.execute("""UPDATE batch_subjects SET completed_at = ?, completed_by = ? WHERE batch_id = ? AND subject = ?
                         AND completed_at IS NULL""", (_now(), u["id"], bid, name))
        else:
            c.execute("UPDATE batch_subjects SET completed_at = NULL, completed_by = NULL WHERE batch_id = ? AND subject = ?",
                      (bid, name))
    c.commit()
    bump_version()
    return {"ok": True, **progress_of(c, bid).get(name.lower(), {})}


def progress_of(c, bid):
    """{module (lower case): its planned hours, hours taken and completion} for a batch."""
    return {r["subject"].lower(): {"planned_hours": r["planned_hours"], "hours_taken": r["hours_taken"],
                                   "completed_at": r["completed_at"], "completed_by_name": r["completed_by_name"]}
            for r in rows(c, """SELECT bs.subject, bs.planned_hours, bs.hours_taken, bs.completed_at, u.name completed_by_name
                                FROM batch_subjects bs LEFT JOIN users u ON u.id = bs.completed_by WHERE bs.batch_id = ?""", (bid,))}


def _in_department(c, bids, dept_id):
    """The batches among these that belong to a department (all of them when no department is chosen)."""
    if not dept_id:
        return bids
    return bids & {r["id"] for r in rows(c, "SELECT id FROM batches WHERE department_id = ?", (dept_id,))}


@router.get("/api/module-catalog")
def module_catalog(ctx: Ctx = Depends(signed_in)):
    """Every module of each batch, in the batch's own order, with its assigned faculty, whether it was covered in the
    month (classes on the timetable, or marked by the mentor) and how its evaluation stands.
    ?department_id= &batch_id= &month=YYYY-MM (default this month) &mine=1. Faculty see only their own modules."""
    c, u = ctx.conn, ctx.user
    if u["role"] not in auth.REPORT_ROLES:
        return []
    bids = _in_department(c, _visible_bids(c, u), _int(ctx.q("department_id")))
    want = _int(ctx.q("batch_id"))
    if want:
        bids &= {want}
    month = _month(ctx.q("month"))
    mine = ctx.q("mine") == "1"
    out = []
    for bid in sorted(bids):
        b = row(c, """SELECT b.id, b.name, b.mode, b.department_id, b.mentor_id, d.name department_name FROM batches b
                      JOIN departments d ON d.id = b.department_id WHERE b.id = ?""", (bid,))
        if not b:
            continue
        students = _students(c, bid)
        evals = {m["subject"].lower(): m for m in month_summary(c, bid, month, u, students)}
        teachers = {}
        for r in rows(c, """SELECT fb.subject, u.id, u.name FROM faculty_batches fb JOIN users u ON u.id = fb.faculty_id
                            WHERE fb.batch_id = ? AND u.active = 1 ORDER BY u.name""", (bid,)):
            teachers.setdefault(r["subject"].strip().lower(), []).append({"id": r["id"], "name": r["name"]})
        names = batch_modules(c, b)
        listed = {n.lower() for n in names}
        names += sorted({e["subject"] for k, e in evals.items() if k not in listed}, key=str.lower)
        all_ = sees_all_modules(c, u, b)
        manage = can_manage_modules(c, u, b)
        prog = progress_of(c, bid)
        mods = []
        for i, name in enumerate(names, 1):
            key = name.lower()
            fac = teachers.get(key, [])
            mgr = [] if fac else module_teachers(c, b, name)
            ev = evals.get(key)
            taught = ev["faculty"] if ev else []
            item = {"subject": name, "number": i, "faculty": fac, "from_department": not fac and bool(mgr),
                    "managers": mgr, "taught_by": taught, "sessions": ev["sessions"] if ev else 0,
                    "marked": bool(ev and ev.get("marked")), "marked_by_name": ev.get("marked_by_name") if ev else None,
                    "status": ev["status"] if ev else "not_taught", "rated": ev["rated"] if ev else 0,
                    "students": len(students), "avg_pct": ev["avg_pct"] if ev else None, "due": month_end(month),
                    "can_rate": ev["can_rate"] if ev else False, "activity_on": ev["activity_on"] if ev else False}
            item["mine"] = any(f["id"] == u["id"] for f in fac + taught + mgr)
            item.update(prog.get(key) or {"planned_hours": None, "hours_taken": None, "completed_at": None, "completed_by_name": None})
            item["listed"] = key in listed  # False: off the batch's list, shown for this month's classes
            item["can_complete"] = item["listed"] and (manage or any(f["id"] == u["id"] for f in (fac or mgr)))
            if (mine or not all_) and not item["mine"]:
                continue
            mods.append(item)
        if mods or manage:
            out.append({"batch_id": bid, "batch_name": b["name"], "mode": b["mode"], "department_name": b["department_name"],
                        "students": len(students), "month": month, "modules": mods, "can_manage": manage,
                        "own_modules_only": not all_})
    return out


@router.get("/api/module-evaluations")
def list_module_evaluations(ctx: Ctx = Depends(signed_in)):
    """Module evaluations across the batches this person can see, for the Tasks & Evaluation page.
    ?department_id= &batch_id= &month=YYYY-MM (default: the last three months) &status=open|overdue|complete|todo &mine=1"""
    c, u = ctx.conn, ctx.user
    if u["role"] not in auth.REPORT_ROLES:
        return []
    bids = _in_department(c, _visible_bids(c, u), _int(ctx.q("department_id")))
    want = _int(ctx.q("batch_id"))
    if want:
        bids &= {want}
    months = [_month(ctx.q("month"))] if ctx.q("month") else _prev_months(3)
    status, mine = ctx.q("status") or "", ctx.q("mine") == "1"
    taught = {(r["batch_id"], r["s"]) for r in rows(c, "SELECT batch_id, LOWER(subject) s FROM faculty_batches WHERE faculty_id = ?",
                                                    (u["id"],))}
    out = []
    for bid in sorted(bids):
        b = row(c, "SELECT id, name, mentor_id FROM batches WHERE id = ?", (bid,))
        if not b:
            continue
        students = _students(c, bid)
        all_ = sees_all_modules(c, u, b)
        for month in months:
            for m in month_summary(c, bid, month, u, students):
                m = dict(m, batch_id=bid, batch_name=b["name"], month=month)
                m["mine"] = _assigned(u, m, taught) or is_assigned(u, m)
                if not all_ and not m["mine"]:
                    continue
                if mine and not m["mine"]:
                    continue
                if status == "todo" and m["status"] == "complete" or status in ("open", "overdue", "complete") and m["status"] != status:
                    continue
                out.append(m)
    order = {"overdue": 0, "open": 1, "complete": 2}
    out.sort(key=lambda x: (order[x["status"]], -int(x["month"].replace("-", "")), x["batch_name"], x["subject"]))
    return out


@router.get("/api/module-ratings/todo")
def my_rating_todo(ctx: Ctx = Depends(signed_in)):
    """The module evaluations assigned to this person in the last three months, with what is still to do."""
    c, u = ctx.conn, ctx.user
    if u["role"] not in RATERS:
        return []
    months = _prev_months(3)
    bids = {r["batch_id"] for r in rows(c, """SELECT DISTINCT batch_id FROM events WHERE host_id = ? AND kind = 'class'
                                              AND batch_id IS NOT NULL AND start_at >= ?""", (u["id"], f"{months[-1]}-01"))}
    taught = rows(c, "SELECT batch_id, LOWER(subject) s FROM faculty_batches WHERE faculty_id = ?", (u["id"],))
    bids |= {t["batch_id"] for t in taught}
    # batches of departments where they manage a module (they evaluate it where the batch has no teacher for it)
    bids |= {r["id"] for r in rows(c, """SELECT DISTINCT b.id FROM module_faculty mf JOIN department_modules dm ON dm.id = mf.module_id
                                         JOIN batches b ON b.department_id = dm.department_id WHERE mf.faculty_id = ?""", (u["id"],))}
    mine = {(t["batch_id"], t["s"]) for t in taught}
    out = []
    for bid in sorted(bids):
        b = row(c, "SELECT id, name FROM batches WHERE id = ?", (bid,))
        if not b:
            continue
        students = _students(c, bid)
        for month in months:
            for m in month_summary(c, bid, month, None, students):
                if is_assigned(u, m) or (bid, m["subject"].lower()) in mine:
                    out.append({"batch_id": bid, "batch_name": b["name"], "month": month, "subject": m["subject"],
                                "sessions": m["sessions"], "rated": m["rated"], "students": m["students"],
                                "avg_pct": m["avg_pct"], "due": m["due"], "status": m["status"], "activity_on": m["activity_on"],
                                "pending": m["students"] - m["rated"]})
    order = {"overdue": 0, "open": 1, "complete": 2}
    out.sort(key=lambda x: (order[x["status"]], x["due"], x["batch_name"], x["subject"]))
    return out
