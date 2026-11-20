"""Grievance redressal.

Students and staff raise a grievance (optionally keeping their name from the people handling it)
and follow the replies. The admin and academic head see every grievance, reply and set its status:
open -> in review -> resolved / closed. A reply from the person who raised it reopens a resolved one.
"""
from .. import auth
from ..db import row, rows
from ..schemas import GrievanceIn, GrievanceReplyIn, GrievanceStatusIn
from .common import ApiError, Ctx, DbRouter, Depends, _now, require_roles, signed_in

router = DbRouter(tags=["grievances"])

HANDLERS = auth.HEAD_ROLES
CATEGORIES = ("academic", "faculty", "facilities", "fees", "harassment", "other")
STATUSES = ("open", "in_review", "resolved", "closed")
MAX_SUBJECT, MAX_TEXT = 200, 5000

_SELECT = """SELECT g.*, u.name submitter_name, u.role submitter_role, b.name submitter_batch,
                    h.name handler_name,
                    (SELECT COUNT(*) FROM grievance_messages m WHERE m.grievance_id = g.id) replies
             FROM grievances g JOIN users u ON u.id = g.user_id
             LEFT JOIN enrollments e ON e.student_id = g.user_id LEFT JOIN batches b ON b.id = e.batch_id
             LEFT JOIN users h ON h.id = g.handled_by"""


def _handler(u):
    return u["role"] in HANDLERS


def _shown(g, viewer):
    """What the viewer may see: an anonymous grievance hides who raised it from everyone else."""
    g = dict(g)
    g["mine"] = g["user_id"] == viewer["id"]
    g["anonymous"] = bool(g["anonymous"])
    if g["anonymous"] and not g["mine"]:
        g.update(user_id=None, submitter_name="Anonymous", submitter_batch=None)
    return g


def _load(ctx, gid):
    g = row(ctx.conn, _SELECT + " WHERE g.id = ?", (gid,))
    if not g or not (g["user_id"] == ctx.user["id"] or _handler(ctx.user)):
        raise ApiError(404, "Grievance not found.")
    return g


@router.get("/api/grievances")
def list_grievances(ctx: Ctx = Depends(signed_in)):
    """Handlers get every grievance; everyone else gets their own."""
    if _handler(ctx.user):
        items = rows(ctx.conn, _SELECT + " ORDER BY g.id DESC")
    else:
        items = rows(ctx.conn, _SELECT + " WHERE g.user_id = ? ORDER BY g.id DESC", (ctx.user["id"],))
    return [_shown(g, ctx.user) for g in items]


@router.post("/api/grievances")
def create_grievance(b: GrievanceIn, ctx: Ctx = Depends(signed_in)):
    if ctx.user["role"] == "admin":
        raise ApiError(403, "The admin account handles grievances rather than raising them.")
    category = (b.category or "").strip()
    subject = (b.subject or "").strip()
    text = (b.description or "").strip()
    if category not in CATEGORIES:
        raise ApiError(400, "Choose what the grievance is about.")
    if not subject:
        raise ApiError(400, "Add a short subject.")
    if not text:
        raise ApiError(400, "Describe the problem.")
    if len(subject) > MAX_SUBJECT or len(text) > MAX_TEXT:
        raise ApiError(400, f"Keep the subject under {MAX_SUBJECT} and the description under {MAX_TEXT} characters.")
    anonymous = 1 if b.anonymous in (True, 1, "1", "true", "on") else 0
    cur = ctx.conn.execute("""INSERT INTO grievances(user_id, category, subject, description, anonymous)
                              VALUES (?,?,?,?,?)""", (ctx.user["id"], category, subject, text, anonymous))
    ctx.conn.commit()
    return {"id": cur.lastrowid}


@router.get("/api/grievances/{gid:int}")
def get_grievance(gid: int, ctx: Ctx = Depends(signed_in)):
    raw = _load(ctx, gid)
    owner = raw["user_id"]
    g = _shown(raw, ctx.user)
    hidden = g["anonymous"] and not g["mine"]
    msgs = rows(ctx.conn, """SELECT m.id, m.user_id, m.body, m.created_at, u.name author_name, u.role author_role
                             FROM grievance_messages m JOIN users u ON u.id = m.user_id
                             WHERE m.grievance_id = ? ORDER BY m.id""", (gid,))
    for m in msgs:
        m["mine"] = m["user_id"] == ctx.user["id"]
        m["from_submitter"] = m["user_id"] == owner
        if hidden and m["from_submitter"]:
            m.update(user_id=None, author_name="Anonymous", author_role=None)
    g["messages"] = msgs
    g["can_handle"] = _handler(ctx.user)
    return g


@router.post("/api/grievances/{gid:int}/messages")
def reply_grievance(gid: int, b: GrievanceReplyIn, ctx: Ctx = Depends(signed_in)):
    g = _load(ctx, gid)
    text = (b.body or "").strip()
    if not text:
        raise ApiError(400, "Write a reply first.")
    if len(text) > MAX_TEXT:
        raise ApiError(400, f"Keep the reply under {MAX_TEXT} characters.")
    if g["status"] == "closed":
        raise ApiError(400, "This grievance is closed. Raise a new one if you need more help.")
    c, u, now = ctx.conn, ctx.user, _now()
    c.execute("INSERT INTO grievance_messages(grievance_id, user_id, body) VALUES (?,?,?)", (gid, u["id"], text))
    status, handled_by, resolved_at = g["status"], g["handled_by"], g["resolved_at"]
    if _handler(u) and u["id"] != g["user_id"]:
        handled_by = u["id"]
        if status == "open":
            status = "in_review"  # someone is on it
    elif status == "resolved":
        status, resolved_at = "open", None  # the person who raised it isn't satisfied: reopen
    c.execute("UPDATE grievances SET status = ?, handled_by = ?, resolved_at = ?, updated_at = ? WHERE id = ?",
              (status, handled_by, resolved_at, now, gid))
    c.commit()
    return {"ok": True, "status": status}


@router.put("/api/grievances/{gid:int}")
def update_grievance_status(gid: int, b: GrievanceStatusIn, ctx: Ctx = Depends(require_roles(HANDLERS))):
    g = _load(ctx, gid)
    if b.status not in STATUSES:
        raise ApiError(400, "Unknown status.")
    now = _now()
    resolved_at = (g["resolved_at"] or now) if b.status in ("resolved", "closed") else None
    ctx.conn.execute("UPDATE grievances SET status = ?, handled_by = ?, resolved_at = ?, updated_at = ? WHERE id = ?",
                     (b.status, ctx.user["id"], resolved_at, now, gid))
    ctx.conn.commit()
    return {"ok": True}
