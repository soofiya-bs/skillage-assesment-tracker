"""Leave requests: a student applies for leave (dates and a reason) and it goes to their batch mentor.

The batch mentor approves or rejects it, with an optional reply. If the batch has no mentor, the head of the
department or the academic head can decide instead (they can always step in). Approving marks the
batch's class days in that range as "Leave" in attendance; a day already marked present or late is kept.
A student can cancel a request while it is still pending. The Department of Operations can read them all.
A request can carry one supporting document (a PDF or a photo, e.g. a medical certificate); the student gets a
notification when it is approved or rejected.
"""
import base64
import binascii
import re
from datetime import date, timedelta

from ..db import row, rows
from ..schemas import LeaveDecisionIn, LeaveIn
from ..clock import now_ist
from .common import ApiError, Ctx, DbRouter, Depends, RawResponse, require, signed_in
from ..notify import notify

router = DbRouter(tags=["leaves"])

MAX_DAYS = 30
STATUSES = ("pending", "approved", "rejected", "cancelled")
DECIDE_ALL = {"academic_head"}  # may decide any request (the admin doesn't deal with leave)
READ_ALL = DECIDE_ALL | {"operations"}
DOC_MAX = 3 * 1024 * 1024  # the request (base64) must stay under the 4.5 MB Vercel / 5 MB app body limit
DOC_TYPES = {  # what a supporting document may be, recognised by its first bytes (the browser's type isn't trusted)
    "application/pdf": (lambda b: b[:5] == b"%PDF-", ".pdf"),
    "image/jpeg": (lambda b: b[:3] == b"\xff\xd8\xff", ".jpg"),
    "image/png": (lambda b: b[:8] == b"\x89PNG\r\n\x1a\n", ".png"),
    "image/webp": (lambda b: b[:4] == b"RIFF" and b[8:12] == b"WEBP", ".webp"),
}


def _document(v):
    """Check an uploaded document ({name, data: base64}); returns (filename, mime, size, base64) or None."""
    if not v:
        return None
    if not isinstance(v, dict) or not v.get("data"):
        raise ApiError(400, "The document didn't upload properly. Please choose it again.")
    data = str(v["data"])
    data = data.split(",", 1)[1] if data.startswith("data:") else data
    try:
        raw = base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError):
        raise ApiError(400, "The document didn't upload properly. Please choose it again.")
    if len(raw) > DOC_MAX:
        raise ApiError(400, "The document is too large: keep it under 3 MB.")
    mime = next((m for m, (ok, _) in DOC_TYPES.items() if ok(raw)), None)
    if not mime:
        raise ApiError(400, "The document must be a PDF or a photo (JPG, PNG or WEBP).")
    ext = DOC_TYPES[mime][1]
    stem = re.sub(r"[^A-Za-z0-9 ._-]+", "", str(v.get("name") or "document")).strip(" .")[:80] or "document"
    name = stem if stem.lower().endswith(ext) or (ext == ".jpg" and stem.lower().endswith(".jpeg")) else stem.rsplit(".", 1)[0] + ext
    return name, mime, len(raw), base64.b64encode(raw).decode("ascii")

_SELECT = """SELECT l.*, u.name student_name, b.name batch_name, b.mentor_id, b.department_id, b.class_days,
                    m.name mentor_name, dby.name decided_by_name, e.roll_no, d.filename doc_name, d.size doc_size
             FROM leave_requests l JOIN users u ON u.id = l.student_id
             LEFT JOIN leave_documents d ON d.leave_id = l.id
             LEFT JOIN batches b ON b.id = l.batch_id LEFT JOIN users m ON m.id = b.mentor_id
             LEFT JOIN users dby ON dby.id = l.decided_by
             LEFT JOIN enrollments e ON e.student_id = l.student_id AND e.batch_id = l.batch_id"""


def _day(v, what):
    try:
        return date.fromisoformat(str(v or "")[:10])
    except ValueError:
        raise ApiError(400, f"Give the {what} as YYYY-MM-DD.")


def _class_days(lv):
    """The batch's class days in the leave's range (every day if the batch has no class days set)."""
    days = [int(x) for x in str(lv.get("class_days") or "").split(",") if x.strip().isdigit()]
    d, end, out = date.fromisoformat(lv["from_day"]), date.fromisoformat(lv["to_day"]), []
    while d <= end:
        if not days or d.weekday() in days:
            out.append(d.isoformat())
        d += timedelta(days=1)
    return out


def can_decide(user, lv):
    """The batch mentor, the head of the batch's department and the academic head (not the admin)."""
    role = user["role"]
    if role in DECIDE_ALL:
        return True
    if role == "dept_head" and lv.get("department_id") == user.get("department_id"):
        return True
    return bool(lv.get("mentor_id")) and lv["mentor_id"] == user["id"]


def _visible(ctx):
    """The requests this user can see, newest first."""
    c, u = ctx.conn, ctx.user
    role = u["role"]
    if role == "student":
        where, p = "l.student_id = ?", (u["id"],)
    elif role in READ_ALL:
        where, p = "1 = 1", ()
    elif role == "dept_head":
        where, p = "b.department_id = ?", (u["department_id"],)
    elif role == "mentor":
        where, p = "b.mentor_id = ?", (u["id"],)
    else:
        return []
    out = rows(c, f"{_SELECT} WHERE {where} ORDER BY l.id DESC LIMIT 500", p)
    for lv in out:
        lv["days"] = len(_class_days(lv))
        lv["can_decide"] = lv["status"] == "pending" and can_decide(u, lv)
        lv["for_me"] = lv["mentor_id"] == u["id"] or (not lv["mentor_id"] and lv["can_decide"])
        for k in ("class_days", "department_id"):
            lv.pop(k, None)
    return out


@router.get("/api/leaves")
def list_leaves(ctx: Ctx = Depends(signed_in)):
    """Students: their own requests. Mentors: their batches'. Department heads: their department's. The academic head and operations: all. The admin: none."""
    return _visible(ctx)


@router.get("/api/leaves/pending-count")
def pending_count(ctx: Ctx = Depends(signed_in)):
    """How many requests are waiting for this person's decision (the number in the menu)."""
    if ctx.user["role"] == "student":
        return {"pending": 0}
    return {"pending": sum(1 for lv in _visible(ctx) if lv["can_decide"] and lv["for_me"])}


@router.post("/api/leaves")
def apply_leave(b: LeaveIn, ctx: Ctx = Depends(signed_in)):
    c, u = ctx.conn, ctx.user
    require(u["role"] == "student", "Only students apply for leave.")
    e = row(c, "SELECT batch_id FROM enrollments WHERE student_id = ?", (u["id"],))
    if not e:
        raise ApiError(400, "You're not in a batch yet, so there's no mentor to send this to.")
    frm = _day(b.from_day, "start date")
    to = _day(b.to_day, "end date") if b.to_day else frm
    if to < frm:
        raise ApiError(400, "The end date is before the start date.")
    if (to - frm).days + 1 > MAX_DAYS:
        raise ApiError(400, f"A leave request can cover at most {MAX_DAYS} days.")
    reason = (b.reason or "").strip()
    if not reason:
        raise ApiError(400, "Please give a reason.")
    doc = _document(b.document)
    clash = row(c, """SELECT from_day, to_day FROM leave_requests WHERE student_id = ? AND status IN ('pending','approved')
                      AND from_day <= ? AND to_day >= ?""", (u["id"], to.isoformat(), frm.isoformat()))
    if clash:
        raise ApiError(400, f"You already have a leave request for {clash['from_day']} to {clash['to_day']}.")
    lid = c.execute("""INSERT INTO leave_requests(student_id, batch_id, from_day, to_day, reason, created_at)
                       VALUES (?,?,?,?,?,?)""",
                    (u["id"], e["batch_id"], frm.isoformat(), to.isoformat(), reason[:1000],
                     now_ist().strftime("%Y-%m-%d %H:%M:%S"))).lastrowid
    if doc:
        c.execute("INSERT INTO leave_documents(leave_id, filename, mime, size, data) VALUES (?,?,?,?,?)", (lid, *doc))
    c.commit()
    return row(c, f"{_SELECT} WHERE l.id = ?", (lid,))


def _get(c, lid):
    lv = row(c, f"{_SELECT} WHERE l.id = ?", (lid,))
    if not lv:
        raise ApiError(404, "Leave request not found.")
    return lv


@router.put("/api/leaves/{lid:int}")
def decide_leave(lid: int, b: LeaveDecisionIn, ctx: Ctx = Depends(signed_in)):
    """Approve or reject a pending request. Approving marks the class days in the range as Leave."""
    c, u = ctx.conn, ctx.user
    lv = _get(c, lid)
    require(can_decide(u, lv), "Only the batch mentor or a head can decide on this leave.")
    status = (b.status or "").strip().lower()
    if status not in ("approved", "rejected"):
        raise ApiError(400, "Choose approve or reject.")
    if lv["status"] != "pending":
        raise ApiError(400, f"This request is already {lv['status']}.")
    stamp = now_ist().strftime("%Y-%m-%d %H:%M:%S")
    reply = (b.reply or "").strip()[:1000] or None
    c.execute("UPDATE leave_requests SET status = ?, reply = ?, decided_by = ?, decided_at = ? WHERE id = ?",
              (status, reply, u["id"], stamp, lid))
    marked = 0
    if status == "approved" and lv["batch_id"]:
        note = f"Approved leave: {lv['reason'][:150]}"
        for day in _class_days(lv):
            key = (lv["batch_id"], lv["student_id"], day)
            cur = row(c, "SELECT status FROM attendance WHERE batch_id = ? AND student_id = ? AND day = ?", key)
            if cur and cur["status"] in ("present", "late"):
                continue  # they came in after all
            if cur:
                c.execute("""UPDATE attendance SET status = 'leave', check_in = NULL, check_out = NULL, note = ?,
                             marked_by = ?, marked_at = ?, method = 'manual' WHERE batch_id = ? AND student_id = ? AND day = ?""",
                          (note, u["id"], stamp, *key))
            else:
                c.execute("""INSERT INTO attendance(batch_id, student_id, day, status, note, marked_by, marked_at)
                             VALUES (?,?,?,'leave',?,?,?)""", (*key, note, u["id"], stamp))
            marked += 1
    nice = lambda d: f"{date.fromisoformat(d).day} {date.fromisoformat(d):%b}"  # "14 Dec"
    span = nice(lv["from_day"]) if lv["from_day"] == lv["to_day"] else f"{nice(lv['from_day'])} to {nice(lv['to_day'])}"
    notify(c, lv["student_id"], f"leave_{status}", f"Your leave for {span} was {status}",
           f"{u['name']}: {reply}" if reply else f"By {u['name']}.", "/attendance")
    c.commit()
    return dict(_get(c, lid), marked=marked)


@router.post("/api/leaves/{lid:int}/cancel")
def cancel_leave(lid: int, ctx: Ctx = Depends(signed_in)):
    c = ctx.conn
    lv = _get(c, lid)
    require(lv["student_id"] == ctx.user["id"], "Only the student who applied can cancel this.")
    if lv["status"] != "pending":
        raise ApiError(400, f"This request is already {lv['status']}.")
    c.execute("UPDATE leave_requests SET status = 'cancelled' WHERE id = ?", (lid,))
    c.commit()
    return {"ok": True}


@router.get("/api/leaves/{lid:int}/document")
def leave_document(lid: int, ctx: Ctx = Depends(signed_in)):
    """The supporting document: for the student, whoever can decide on the request, and operations."""
    c, u = ctx.conn, ctx.user
    lv = _get(c, lid)
    if not (lv["student_id"] == u["id"] or can_decide(u, lv) or u["role"] in READ_ALL):
        raise ApiError(404, "Leave request not found.")
    d = row(c, "SELECT filename, mime, data FROM leave_documents WHERE leave_id = ?", (lid,))
    if not d:
        raise ApiError(404, "This request has no document.")
    how = "attachment" if ctx.q("download") else "inline"
    return RawResponse(base64.b64decode(d["data"]), d["mime"],
                       {"Content-Disposition": f'{how}; filename="{d["filename"]}"', "Cache-Control": "private, no-store"})
