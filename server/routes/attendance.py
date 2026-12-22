"""Attendance: one record per student per class day, with arrival (check-in) and leaving (check-out) times.

Staff take attendance only in their own batches: a mentor in the batches they mentor or teach, a faculty
member in the batches they teach, a department head in their department's batches. The admin and academic
head can take it in any batch, and the Department of Operations can read every batch. Students see their own
record.
Each record keeps who marked it and when (India time), so changes can be traced.
"""
import re
from datetime import date, timedelta

from .. import auth
from ..clock import now_ist  # noqa: F401  (also used by other modules through here before)
from ..db import row, rows
from ..reports import ATTENDANCE_MIN_PCT, LATE_WARN_DAYS, attendance_info, attendance_summary, late_streak
from ..schemas import AttendanceIn
from .common import ApiError, Ctx, DbRouter, Depends, require, signed_in

router = DbRouter(tags=["attendance"])

STATUSES = ("present", "late", "absent", "leave")
ATTENDED = ("present", "late")
TIME_RX = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def _day(v, default_today=True):
    if not v and default_today:
        return now_ist().date().isoformat()
    try:
        return date.fromisoformat(str(v)[:10]).isoformat()
    except ValueError:
        raise ApiError(400, "Give the date as YYYY-MM-DD.")


def _time(v, what):
    v = (v or "").strip()[:5]
    if not v:
        return None
    if not TIME_RX.match(v):
        raise ApiError(400, f"{what}: give the time as HH:MM.")
    return v


MARKERS = auth.HEAD_ROLES | {"dept_head", "mentor", "faculty"}  # take attendance (in the batches they may see)
READERS = MARKERS | {"operations"}


def allowed_batch_ids(c, user):
    """The batches this person may open for attendance: every batch for the heads and operations,
    otherwise the same batches they see everywhere else (auth.visible_batch_ids)."""
    return auth.visible_batch_ids(c, user)


def can_mark(c, user, batch):
    return user["role"] in MARKERS and batch["id"] in allowed_batch_ids(c, user)


def own_batch_ids(c, user):
    """The batches shown first: a mentor's batches, the ones a faculty member teaches, a head's department."""
    role = user["role"]
    if role == "mentor":
        own = {r["id"] for r in rows(c, "SELECT id FROM batches WHERE mentor_id = ?", (user["id"],))}
        return own or auth.visible_batch_ids(c, user)  # a mentor with no batch of their own: the ones they teach
    if role in ("faculty", "dept_head"):
        return auth.visible_batch_ids(c, user)
    return {r["id"] for r in rows(c, "SELECT id FROM batches")}


def _batch(ctx, bid):
    b = row(ctx.conn, "SELECT id, name, department_id, mentor_id, class_days, timing FROM batches WHERE id = ?", (bid,))
    if not b or ctx.user["role"] not in READERS or b["id"] not in allowed_batch_ids(ctx.conn, ctx.user):
        raise ApiError(404, "Batch not found.")
    return b


def _roster(c, bid):
    return rows(c, """SELECT u.id, u.name, e.roll_no FROM enrollments e JOIN users u ON u.id = e.student_id
                      WHERE e.batch_id = ? AND u.active = 1 ORDER BY e.roll_no, u.name""", (bid,))


_summary = attendance_summary  # leave days don't count against the student


def _streaks(c, bid):
    """Each student's current run of late days in this batch."""
    by = {}
    for r in rows(c, "SELECT student_id, day, status FROM attendance WHERE batch_id = ?", (bid,)):
        by.setdefault(r["student_id"], []).append(r)
    return {sid: late_streak(recs)[0] for sid, recs in by.items()}


def finalize_due(c):
    from .attendance_qr import finalize_due as run
    return run(c)


@router.get("/api/attendance/batches")
def attendance_batches(ctx: Ctx = Depends(signed_in)):
    """The batches this person may take attendance in, with their own batches marked (shown by default)."""
    require(ctx.user["role"] in READERS, "Only staff take attendance.")
    own = own_batch_ids(ctx.conn, ctx.user)
    allowed = allowed_batch_ids(ctx.conn, ctx.user)
    out = [b for b in rows(ctx.conn, """SELECT b.id, b.name, b.mode, d.name department_name, u.name mentor_name FROM batches b
                            JOIN departments d ON d.id = b.department_id LEFT JOIN users u ON u.id = b.mentor_id
                            ORDER BY d.name, b.name""") if b["id"] in allowed]
    for b in out:
        b["mine"] = b["id"] in own
    return out


@router.get("/api/batches/{bid:int}/attendance")
def day_sheet(bid: int, ctx: Ctx = Depends(signed_in)):
    """The batch's attendance for one day (?day=YYYY-MM-DD, default today)."""
    c = ctx.conn
    finalize_due(c)  # QR sessions whose time is up write their absences first
    b = _batch(ctx, bid)
    day = _day(ctx.q("day"))
    recs = {r["student_id"]: r for r in rows(c, """SELECT a.*, u.name marked_by_name FROM attendance a
                                                   LEFT JOIN users u ON u.id = a.marked_by
                                                   WHERE a.batch_id = ? AND a.day = ?""", (bid, day))}
    streak = _streaks(c, bid)
    students = []
    for s in _roster(c, bid):
        r = recs.get(s["id"]) or {}
        students.append(dict(s, late_streak=streak.get(s["id"], 0), status=r.get("status"), method=r.get("method"),
                             check_in=r.get("check_in"), check_out=r.get("check_out"),
                             note=r.get("note"), marked_by_name=r.get("marked_by_name"), marked_at=r.get("marked_at")))
    marked = [s for s in students if s["status"]]
    weekday = date.fromisoformat(day).weekday()  # Monday = 0, like batches.class_days
    days = [int(x) for x in str(b["class_days"] or "").split(",") if x.strip().isdigit()]
    return {"batch": {"id": b["id"], "name": b["name"], "timing": b["timing"]}, "day": day,
            "today": now_ist().date().isoformat(), "class_day": not days or weekday in days,
            "can_mark": can_mark(c, ctx.user, b), "students": students, "late_warn_days": LATE_WARN_DAYS,
            "summary": dict(_summary(marked), unmarked=len(students) - len(marked))}


@router.post("/api/batches/{bid:int}/attendance")
def save_sheet(bid: int, b: AttendanceIn, ctx: Ctx = Depends(signed_in)):
    """Save a day's attendance. A record with a blank status clears that student's mark for the day."""
    c = ctx.conn
    batch = _batch(ctx, bid)
    require(can_mark(c, ctx.user, batch), "Only faculty, mentors and heads can take attendance.")
    day = _day(b.day)
    if day > now_ist().date().isoformat():
        raise ApiError(400, "Attendance can't be taken for a future date.")
    roster = {s["id"] for s in _roster(c, bid)}
    stamp = now_ist().strftime("%Y-%m-%d %H:%M:%S")
    saved = cleared = 0
    for r in b.records:
        if r.student_id not in roster:
            continue
        status = (r.status or "").strip().lower()
        if not status:
            key = (bid, r.student_id, day)
            if row(c, "SELECT 1 x FROM attendance WHERE batch_id = ? AND student_id = ? AND day = ?", key):
                c.execute("DELETE FROM attendance WHERE batch_id = ? AND student_id = ? AND day = ?", key)
                cleared += 1
            continue
        if status not in STATUSES:
            raise ApiError(400, "Status must be present, late, absent or leave.")
        cin, cout = _time(r.check_in, "Check-in"), _time(r.check_out, "Check-out")
        if status not in ATTENDED:
            cin = cout = None  # absent / on leave: no times
        if cin and cout and cout < cin:
            raise ApiError(400, "Check-out can't be before check-in.")
        # saved here by hand: method 'manual', so a QR session never changes it afterwards
        c.execute("""INSERT INTO attendance(batch_id, student_id, day, status, check_in, check_out, note, marked_by, marked_at, method)
                     VALUES (?,?,?,?,?,?,?,?,?,'manual') ON CONFLICT(batch_id, student_id, day) DO UPDATE SET
                     status=excluded.status, check_in=excluded.check_in, check_out=excluded.check_out, note=excluded.note,
                     marked_by=excluded.marked_by, marked_at=excluded.marked_at, method='manual'""",
                  (bid, r.student_id, day, status, cin, cout, (r.note or "").strip()[:200] or None, ctx.user["id"], stamp))
        saved += 1
    c.commit()
    return {"ok": True, "saved": saved, "cleared": cleared, "marked_at": stamp}


def _range(ctx):
    to = _day(ctx.q("to"))
    frm = _day(ctx.q("from"), default_today=False) if ctx.q("from") else (date.fromisoformat(to) - timedelta(days=29)).isoformat()
    if frm > to:
        raise ApiError(400, "The start date is after the end date.")
    return frm, to


@router.get("/api/batches/{bid:int}/attendance/report")
def batch_report(bid: int, ctx: Ctx = Depends(signed_in)):
    """Per-student totals and per-day counts between ?from and ?to (default: the last 30 days)."""
    c = ctx.conn
    finalize_due(c)  # QR sessions whose time is up write their absences first
    _batch(ctx, bid)
    frm, to = _range(ctx)
    recs = rows(c, "SELECT student_id, day, status, check_in FROM attendance WHERE batch_id = ? AND day BETWEEN ? AND ?",
                (bid, frm, to))
    streak = _streaks(c, bid)
    students = []
    for s in _roster(c, bid):
        mine = [r for r in recs if r["student_id"] == s["id"]]
        ins = sorted(r["check_in"] for r in mine if r["check_in"])
        students.append(dict(s, **_summary(mine), first_in=ins[0] if ins else None, last_in=ins[-1] if ins else None,
                             late_streak=streak.get(s["id"], 0)))
    days = {}
    for r in recs:
        d = days.setdefault(r["day"], {k: 0 for k in STATUSES})
        d[r["status"]] += 1
    return {"from": frm, "to": to, "students": students, "min_pct": ATTENDANCE_MIN_PCT, "late_warn_days": LATE_WARN_DAYS,
            "days": [dict(day=k, **v) for k, v in sorted(days.items(), reverse=True)], "summary": _summary(recs)}


@router.get("/api/me/attendance")
def my_attendance(ctx: Ctx = Depends(signed_in)):
    """A student's own attendance: totals and the days marked (newest first)."""
    if ctx.user["role"] != "student":
        return {"records": [], "summary": _summary([]), "info": None}
    finalize_due(ctx.conn)
    recs = rows(ctx.conn, """SELECT a.day, a.status, a.check_in, a.check_out, a.note, a.method, b.name batch_name FROM attendance a
                             JOIN batches b ON b.id = a.batch_id WHERE a.student_id = ? ORDER BY a.day DESC LIMIT 400""",
                (ctx.user["id"],))
    return {"records": recs, "summary": _summary(recs), "info": attendance_info(ctx.conn, ctx.user["id"])}
