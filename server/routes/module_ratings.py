"""Monthly module evaluation.

Every module a batch covers in a month has an evaluation. The modules come straight from the timetable: every
class already held that month, by module. A class's module is the one picked when it was booked (the timetable
generator always sets it); older classes count when their title matches one of the batch's subjects.

The faculty assigned to the module (who taught its classes that month, or teaches it in the batch) evaluates every
student on three criteria, 1-5 each: engagement in class, activity submission (only when the faculty turns it on
for that module) and overall understanding of the topic. The deadline is the last day of the month; evaluations
still missing after that are overdue, and ones entered after it are marked late. The academic head / admin can
evaluate too, e.g. when a teacher has left. Results show on the student's profile and in the batch report.
"""
import re

from datetime import datetime

from .. import auth, scheduler
from ..db import row, rows
from ..module_scores import CRITERIA, calc, due_at, month_end, score10
from ..schemas import ModuleActivityIn, ModuleClassesIn, ModuleRatingsIn
from .attendance import now_ist
from .common import ApiError, Ctx, DbRouter, Depends, _int, require, signed_in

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


def batch_subjects(c, bid):
    """The batch's subjects (lower-case name -> name): its subject list and what its teachers teach."""
    names = [r["subject"] for r in rows(c, "SELECT subject FROM batch_subjects WHERE batch_id = ?", (bid,))]
    names += [r["subject"] for r in rows(c, "SELECT DISTINCT subject FROM faculty_batches WHERE batch_id = ?", (bid,))]
    return {n.strip().lower(): n.strip() for n in names if n and n.strip()}


def covered(c, bid, month):
    """The modules a batch covered in a month: classes already held, grouped by module, with who taught them."""
    subjects = batch_subjects(c, bid)
    evs = rows(c, """SELECT e.title, e.subject, e.start_at, e.host_id, u.name host_name FROM events e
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
        if e["host_id"]:
            m["faculty"][e["host_id"]] = e["host_name"]
    for m in out.values():
        m["faculty"] = [{"id": k, "name": v} for k, v in m["faculty"].items()]
    return sorted(out.values(), key=lambda m: m["subject"].lower())


def _batch(c, bid):
    b = row(c, "SELECT id, name, department_id, mentor_id FROM batches WHERE id = ?", (bid,))
    if not b:
        raise ApiError(404, "Batch not found.")
    return b


def can_rate(c, user, batch, module):
    """The faculty assigned to the module (taught it that month, or teaches it in the batch); heads as a fallback."""
    role, uid = user["role"], user["id"]
    if role not in RATERS:
        return False
    if role in auth.HEAD_ROLES or any(f["id"] == uid for f in module["faculty"]):
        return True
    return bool(row(c, "SELECT 1 x FROM faculty_batches WHERE faculty_id = ? AND batch_id = ? AND LOWER(subject) = LOWER(?)",
                    (uid, batch["id"], module["subject"])))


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
    batch = _batch(c, bid) if user else None
    due = due_at(month)
    out = []
    for m in covered(c, bid, month):
        on = flags.get(m["subject"].lower(), False)
        done = [(r, calc(r, on)) for r in recs if r["subject"].lower() == m["subject"].lower()]
        done = [(r, x) for r, x in done if x["complete"]]
        pcts = [x["pct"] for _, x in done]
        out.append(dict(m, activity_on=on, due=month_end(month), rated=len(done), students=len(students),
                        late=sum(1 for r, _ in done if r["rated_at"] > due),
                        avg_pct=round(sum(pcts) / len(pcts)) if pcts else None,
                        status=_status(month, len(done) >= len(students) > 0),
                        can_rate=can_rate(c, user, batch, m) if user else False))
    return out


def _module(c, bid, month, subject):
    name = (subject or "").strip().lower()
    m = next((m for m in covered(c, bid, month) if m["subject"].lower() == name), None)
    if not m:
        raise ApiError(400, "That module has no classes held in this batch that month, so there's nothing to evaluate yet.")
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
    modules = month_summary(c, bid, month, u, students)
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
    require(can_rate(c, u, b, module), "Only the faculty assigned to this module can evaluate it.")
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
    require(can_rate(c, u, b, module), "Only the faculty assigned to this module can change its criteria.")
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
    return bids


def module_teachers(c, b, subject):
    """The faculty assigned to a module in a batch: its teachers there, else whoever manages it in the department."""
    t = rows(c, """SELECT u.id, u.name FROM faculty_batches fb JOIN users u ON u.id = fb.faculty_id
                   WHERE fb.batch_id = ? AND LOWER(fb.subject) = LOWER(?) ORDER BY u.name""", (b["id"], subject))
    if t:
        return t
    return rows(c, """SELECT u.id, u.name FROM department_modules dm JOIN module_faculty mf ON mf.module_id = dm.id
                      JOIN users u ON u.id = mf.faculty_id
                      WHERE dm.department_id = ? AND LOWER(TRIM(dm.name)) = LOWER(?) ORDER BY u.name""",
                (b["department_id"], subject))


TIME_RX = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


@router.post("/api/batches/{bid:int}/module-classes")
def record_module_classes(bid: int, body: ModuleClassesIn, ctx: Ctx = Depends(signed_in)):
    """Record classes of a module that were already held but never booked on the timetable, so the module counts as
    covered for those months. Adds one class per date to the timetable. The module's assigned faculty (for
    themselves) or a head may do it; a day that already has a class of this module is skipped."""
    c, u = ctx.conn, ctx.user
    require(u["role"] in RATERS and bid in _visible_bids(c, u))
    b = _batch(c, bid)
    name = (body.subject or "").strip()
    known = batch_subjects(c, bid)
    known.update({m["name"].strip().lower(): m["name"].strip() for m in
                  rows(c, "SELECT name FROM department_modules WHERE department_id = ?", (b["department_id"],))})
    subject = known.get(name.lower())
    if not subject:
        raise ApiError(400, "Pick one of this batch's modules.")
    teachers = module_teachers(c, b, subject)
    head = u["role"] in auth.HEAD_ROLES
    if not head and not any(t["id"] == u["id"] for t in teachers):
        raise ApiError(403, "Only the faculty assigned to this module, or the academic head, can record its classes.")
    host = body.host_id or u["id"]
    if not head and host != u["id"]:
        raise ApiError(403, "You can only record classes you taught yourself.")
    hu = row(c, "SELECT id, name, role FROM users WHERE id = ? AND active = 1", (host,))
    if not hu or hu["role"] not in RATERS:
        raise ApiError(400, "Pick who taught the classes.")
    start, end = (body.start or "").strip(), (body.end or "").strip()
    if not TIME_RX.match(start) or not TIME_RX.match(end) or end <= start:
        raise ApiError(400, "Give a start and end time (HH:MM), with the end after the start.")
    today = now_ist().strftime("%Y-%m-%d")
    dates = set()
    for d in body.dates or []:
        d = str(d or "").strip()
        try:
            datetime.strptime(d, "%Y-%m-%d")
        except ValueError:
            raise ApiError(400, f"Not a date: {d or '(blank)'}. Use YYYY-MM-DD.")
        if d > today:
            raise ApiError(400, f"{d} hasn't happened yet: book upcoming classes on the Schedule instead.")
        dates.add(d)
    if not dates:
        raise ApiError(400, "Pick at least one date.")
    if len(dates) > 31:
        raise ApiError(400, "Record at most 31 dates at a time.")
    added, skipped = [], []
    for d in sorted(dates):
        if f"{d} {start}:00" > _now():
            raise ApiError(400, f"The class on {d} at {start} hasn't happened yet.")
        dup = row(c, """SELECT 1 x FROM events WHERE batch_id = ? AND kind = 'class' AND start_at >= ? AND start_at < ?
                        AND LOWER(COALESCE(subject, title)) = LOWER(?)""", (bid, d, d + " 99", subject))
        if dup:
            skipped.append(d)
            continue
        r = scheduler.create_event(c, {"title": subject, "kind": "class", "subject": subject, "batch_id": bid,
                                       "host_id": host, "start_at": f"{d} {start}", "end_at": f"{d} {end}",
                                       "notes": "Recorded after the class was held"}, u, force=True)
        added.append({"date": d, "id": r["id"]})
    return {"ok": True, "subject": subject, "host": {"id": hu["id"], "name": hu["name"]},
            "added": added, "skipped": skipped, "months": sorted({d[:7] for d in dates})}


@router.get("/api/module-catalog")
def module_catalog(ctx: Ctx = Depends(signed_in)):
    """Every module of each batch with its assigned faculty, and its evaluation for one month.
    ?batch_id= &month=YYYY-MM (default this month) &mine=1. Modules are the department's syllabus (in order), then
    any other subject of the batch; the assigned faculty are the batch's teachers of that module, or, when the
    batch has none, the faculty who manage the module in the department."""
    c, u = ctx.conn, ctx.user
    if u["role"] not in auth.REPORT_ROLES:
        return []
    bids = _visible_bids(c, u)
    want = _int(ctx.q("batch_id"))
    if want:
        bids &= {want}
    month = _month(ctx.q("month"))
    mine = ctx.q("mine") == "1"
    out = []
    for bid in sorted(bids):
        b = row(c, """SELECT b.id, b.name, b.mode, b.department_id, d.name department_name FROM batches b
                      JOIN departments d ON d.id = b.department_id WHERE b.id = ?""", (bid,))
        if not b:
            continue
        students = _students(c, bid)
        evals = {m["subject"].lower(): m for m in month_summary(c, bid, month, u, students)}
        teachers = {}
        for r in rows(c, """SELECT fb.subject, u.id, u.name FROM faculty_batches fb JOIN users u ON u.id = fb.faculty_id
                            WHERE fb.batch_id = ? ORDER BY u.name""", (bid,)):
            teachers.setdefault(r["subject"].strip().lower(), []).append({"id": r["id"], "name": r["name"]})
        dept = rows(c, "SELECT id, name, position FROM department_modules WHERE department_id = ? ORDER BY position, id",
                    (b["department_id"],))
        managers = {}
        if dept:
            ids = ",".join(str(int(m["id"])) for m in dept)
            for r in rows(c, f"""SELECT mf.module_id, u.id, u.name FROM module_faculty mf JOIN users u ON u.id = mf.faculty_id
                                 WHERE mf.module_id IN ({ids}) ORDER BY u.name"""):
                managers.setdefault(r["module_id"], []).append({"id": r["id"], "name": r["name"]})
        names, seen = [], set()
        for i, m in enumerate(dept, 1):
            names.append((m["name"].strip(), i, managers.get(m["id"], [])))
            seen.add(m["name"].strip().lower())
        extra = sorted({n for n in batch_subjects(c, bid).values() if n.lower() not in seen} |
                       {e["subject"] for e in evals.values() if e["subject"].lower() not in seen}, key=str.lower)
        names += [(n, None, []) for n in extra]
        mods = []
        for name, number, mgr in names:
            key = name.lower()
            fac = teachers.get(key, [])
            ev = evals.get(key)
            taught = ev["faculty"] if ev else []
            item = {"subject": name, "number": number, "faculty": fac, "from_department": not fac and bool(mgr),
                    "managers": mgr, "taught_by": taught, "sessions": ev["sessions"] if ev else 0,
                    "status": ev["status"] if ev else "not_taught", "rated": ev["rated"] if ev else 0,
                    "students": len(students), "avg_pct": ev["avg_pct"] if ev else None, "due": month_end(month),
                    "can_rate": ev["can_rate"] if ev else False, "activity_on": ev["activity_on"] if ev else False}
            item["can_record"] = u["role"] in RATERS and (u["role"] in auth.HEAD_ROLES or
                                                          any(f["id"] == u["id"] for f in (fac or mgr)))
            item["mine"] = any(f["id"] == u["id"] for f in fac + taught + (mgr if not fac else []))
            if mine and not item["mine"]:
                continue
            mods.append(item)
        if mods:
            out.append({"batch_id": bid, "batch_name": b["name"], "mode": b["mode"], "department_name": b["department_name"],
                        "students": len(students), "month": month, "modules": mods})
    return out


@router.get("/api/module-evaluations")
def list_module_evaluations(ctx: Ctx = Depends(signed_in)):
    """Module evaluations across the batches this person can see, for the Tasks & Evaluation page.
    ?batch_id= &month=YYYY-MM (default: the last three months) &status=open|overdue|complete|todo &mine=1"""
    c, u = ctx.conn, ctx.user
    if u["role"] not in auth.REPORT_ROLES:
        return []
    bids = _visible_bids(c, u)
    want = _int(ctx.q("batch_id"))
    if want:
        bids &= {want}
    months = [_month(ctx.q("month"))] if ctx.q("month") else _prev_months(3)
    status, mine = ctx.q("status") or "", ctx.q("mine") == "1"
    taught = {(r["batch_id"], r["s"]) for r in rows(c, "SELECT batch_id, LOWER(subject) s FROM faculty_batches WHERE faculty_id = ?",
                                                    (u["id"],))}
    out = []
    for bid in sorted(bids):
        b = row(c, "SELECT id, name FROM batches WHERE id = ?", (bid,))
        if not b:
            continue
        students = _students(c, bid)
        for month in months:
            for m in month_summary(c, bid, month, u, students):
                m = dict(m, batch_id=bid, batch_name=b["name"], month=month)
                m["mine"] = _assigned(u, m, taught)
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
    mine = {(t["batch_id"], t["s"]) for t in taught}
    out = []
    for bid in sorted(bids):
        b = row(c, "SELECT id, name FROM batches WHERE id = ?", (bid,))
        if not b:
            continue
        students = _students(c, bid)
        for month in months:
            for m in month_summary(c, bid, month, None, students):
                if any(f["id"] == u["id"] for f in m["faculty"]) or (bid, m["subject"].lower()) in mine:
                    out.append({"batch_id": bid, "batch_name": b["name"], "month": month, "subject": m["subject"],
                                "sessions": m["sessions"], "rated": m["rated"], "students": m["students"],
                                "avg_pct": m["avg_pct"], "due": m["due"], "status": m["status"], "activity_on": m["activity_on"],
                                "pending": m["students"] - m["rated"]})
    order = {"overdue": 0, "open": 1, "complete": 2}
    out.sort(key=lambda x: (order[x["status"]], x["due"], x["batch_name"], x["subject"]))
    return out
