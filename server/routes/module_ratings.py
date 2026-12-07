"""Monthly module ratings.

The modules a batch covered in a month come straight from its timetable: every class already held that month,
by module. A class's module is the one picked when it was booked (the timetable generator always sets it);
older classes count when their title matches one of the batch's subjects.

At the end of a month (or during it), the faculty who taught a module rates every student in the batch out of
10. The batch mentor, the department head and the academic head / admin can rate too, e.g. when a teacher has
left. Ratings show on the student's profile and in the batch report.
"""
import re
from .. import auth
from ..db import row, rows
from ..schemas import ModuleRatingsIn
from .attendance import now_ist
from .common import ApiError, Ctx, DbRouter, Depends, require, signed_in

router = DbRouter(tags=["module ratings"])

MONTH_RX = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
RATERS = auth.STAFF_ROLES  # who may rate at all (then per module, see can_rate)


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
    now = now_ist().strftime("%Y-%m-%d %H:%M:%S")
    subjects = batch_subjects(c, bid)
    evs = rows(c, """SELECT e.title, e.subject, e.start_at, e.host_id, u.name host_name FROM events e
                     LEFT JOIN users u ON u.id = e.host_id
                     WHERE e.batch_id = ? AND e.kind = 'class' AND e.start_at >= ? AND e.start_at < ? AND e.start_at <= ?
                     ORDER BY e.start_at""", (bid, f"{month}-01", f"{_next_month(month)}-01", now))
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
    """The faculty who taught the module that month, its teachers in the batch, the mentor, the department head, heads."""
    role, uid = user["role"], user["id"]
    if role not in RATERS:
        return False
    if role in auth.HEAD_ROLES or batch["mentor_id"] == uid:
        return True
    if role == "dept_head" and user.get("department_id") == batch["department_id"]:
        return True
    if any(f["id"] == uid for f in module["faculty"]):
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
    return rows(c, """SELECT r.student_id, r.subject, r.score, r.note, r.rated_at, u.name rated_by_name FROM module_ratings r
                      LEFT JOIN users u ON u.id = r.rated_by WHERE r.batch_id = ? AND r.month = ?""", (bid, month))


def month_summary(c, bid, month, user=None, students=None):
    """Each module covered that month with its sessions, teachers, how many students are rated and the average."""
    students = students if students is not None else _students(c, bid)
    ids = {s["id"] for s in students}
    recs = [r for r in _ratings(c, bid, month) if r["student_id"] in ids]
    batch = _batch(c, bid) if user else None
    out = []
    for m in covered(c, bid, month):
        mine = [r["score"] for r in recs if r["subject"].lower() == m["subject"].lower()]
        out.append(dict(m, rated=len(mine), students=len(students),
                        avg=round(sum(mine) / len(mine), 1) if mine else None,
                        can_rate=can_rate(c, user, batch, m) if user else False))
    return out


@router.get("/api/batches/{bid:int}/module-ratings")
def batch_module_ratings(bid: int, ctx: Ctx = Depends(signed_in)):
    """?month=YYYY-MM (default this month): the modules covered, every student and their ratings."""
    c, u = ctx.conn, ctx.user
    b = _batch(c, bid)
    if not _can_view(c, u, bid):
        raise ApiError(404, "Batch not found.")
    month = _month(ctx.q("month"))
    students = _students(c, bid)
    by = {}
    for r in _ratings(c, bid, month):
        by.setdefault(r["subject"].lower(), {})[r["student_id"]] = r
    modules = month_summary(c, bid, month, u, students)
    for m in modules:
        m["ratings"] = {sid: {"score": r["score"], "note": r["note"], "rated_by_name": r["rated_by_name"], "rated_at": r["rated_at"]}
                        for sid, r in by.get(m["subject"].lower(), {}).items()}
    return {"batch": {"id": b["id"], "name": b["name"]}, "month": month, "this_month": this_month(),
            "months": _prev_months(12), "students": students, "modules": modules}


@router.post("/api/batches/{bid:int}/module-ratings")
def save_module_ratings(bid: int, body: ModuleRatingsIn, ctx: Ctx = Depends(signed_in)):
    """Save ratings (0-10) for one module and month; a blank score clears that student's rating."""
    c, u = ctx.conn, ctx.user
    b = _batch(c, bid)
    month = _month(body.month)
    name = (body.subject or "").strip().lower()
    module = next((m for m in covered(c, bid, month) if m["subject"].lower() == name), None)
    if not module:
        raise ApiError(400, "That module has no classes held in this batch that month, so there's nothing to rate yet.")
    require(can_rate(c, u, b, module), "Only the faculty who taught this module (or the mentor / a head) can rate it.")
    roster = {s["id"] for s in _students(c, bid)}
    stamp = now_ist().strftime("%Y-%m-%d %H:%M:%S")
    saved = cleared = 0
    for r in body.ratings:
        if r.student_id not in roster:
            continue
        key = (bid, r.student_id, month, module["subject"])
        if r.score in (None, ""):
            if row(c, "SELECT 1 x FROM module_ratings WHERE batch_id = ? AND student_id = ? AND month = ? AND subject = ?", key):
                c.execute("DELETE FROM module_ratings WHERE batch_id = ? AND student_id = ? AND month = ? AND subject = ?", key)
                cleared += 1
            continue
        try:
            score = float(r.score)
        except (TypeError, ValueError):
            raise ApiError(400, "Ratings are whole numbers from 0 to 10.")
        if score != int(score) or not 0 <= score <= 10:
            raise ApiError(400, "Ratings are whole numbers from 0 to 10.")
        c.execute("""INSERT INTO module_ratings(batch_id, student_id, month, subject, score, note, rated_by, rated_at)
                     VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(batch_id, student_id, month, subject) DO UPDATE SET
                     score=excluded.score, note=excluded.note, rated_by=excluded.rated_by, rated_at=excluded.rated_at""",
                  (*key, int(score), (r.note or "").strip()[:300] or None, u["id"], stamp))
        saved += 1
    c.commit()
    return {"ok": True, "saved": saved, "cleared": cleared}


@router.get("/api/module-ratings/todo")
def my_rating_todo(ctx: Ctx = Depends(signed_in)):
    """The modules this person taught in the last three months, per batch, with how many students still need a rating."""
    c, u = ctx.conn, ctx.user
    if u["role"] not in RATERS:
        return []
    months = _prev_months(3)
    bids = [r["batch_id"] for r in rows(c, """SELECT DISTINCT batch_id FROM events WHERE host_id = ? AND kind = 'class'
                                              AND batch_id IS NOT NULL AND start_at >= ?""", (u["id"], f"{months[-1]}-01"))]
    out = []
    for bid in bids:
        b = row(c, "SELECT id, name FROM batches WHERE id = ?", (bid,))
        if not b:
            continue
        students = _students(c, bid)
        for month in months:
            for m in month_summary(c, bid, month, None, students):
                if any(f["id"] == u["id"] for f in m["faculty"]):
                    out.append({"batch_id": bid, "batch_name": b["name"], "month": month, "subject": m["subject"],
                                "sessions": m["sessions"], "rated": m["rated"], "students": m["students"], "avg": m["avg"],
                                "pending": m["students"] - m["rated"]})
    out.sort(key=lambda x: (x["pending"] == 0, -int(x["month"].replace("-", "")), x["batch_name"], x["subject"]))
    return out
