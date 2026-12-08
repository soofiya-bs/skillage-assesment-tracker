"""Schedule (events and the timetable generator) and announcements."""
from datetime import datetime, timedelta

from .. import auth, scheduler
from ..db import bump_version, row, rows
from ..schemas import AnnouncementIn, EventIn, TimetableIn
from .common import ApiError, Ctx, DbRouter, Depends, _int, require, require_roles, signed_in

router = DbRouter(tags=["schedule"])


# ================================================================ schedule
@router.get("/api/events")
def get_events(ctx: Ctx = Depends(signed_in)):
    start = ctx.q("from") or datetime.now().strftime("%Y-%m-%d")
    end = ctx.q("to") or (datetime.now() + timedelta(days=7)).strftime("%Y-%m-%d")
    allowed = auth.visible_batch_ids(ctx.conn, ctx.user)
    bid = _int(ctx.q("batch_id"))
    if bid:
        require(bid in allowed)
        return scheduler.list_events(ctx.conn, start, end, {bid})
    if ctx.user["role"] == "operations":  # every department's events, including department-wide ones
        allowed = None
    return scheduler.list_events(ctx.conn, start, end, allowed, ctx.user)


@router.post("/api/events")
def post_event(b: EventIn, ctx: Ctx = Depends(require_roles(auth.STAFF_ROLES))):
    if b.batch_id:
        require(_int(b.batch_id) in auth.visible_batch_ids(ctx.conn, ctx.user))
    try:
        return scheduler.create_event(ctx.conn, b.model_dump(exclude_unset=True), ctx.user, force=bool(b.force))
    except ValueError as e:
        raise ApiError(400, str(e))


@router.delete("/api/events/{eid:int}")
def delete_event(eid: int, ctx: Ctx = Depends(require_roles(auth.STAFF_ROLES))):
    e = row(ctx.conn, "SELECT * FROM events WHERE id=?", (int(eid),))
    if not e:
        raise ApiError(404, "Not found")
    require(e["created_by"] == ctx.user["id"] or ctx.user["role"] in auth.HEAD_ROLES | {"dept_head"})
    ctx.conn.execute("DELETE FROM events WHERE id=?", (e["id"],))
    ctx.conn.commit()
    bump_version()
    return {"ok": True}


@router.post("/api/timetable/generate")
def gen_timetable(b: TimetableIn, ctx: Ctx = Depends(require_roles("admin", "academic_head", "dept_head", "mentor"))):
    bid = b.batch_id
    require(bid in auth.visible_batch_ids(ctx.conn, ctx.user))
    try:
        return scheduler.generate_timetable(ctx.conn, bid, b.week_start or datetime.now().strftime("%Y-%m-%d"),
                                            b.days or [0, 1, 2, 3, 4], b.slots or [],
                                            b.requirements or [], bool(b.commit), ctx.user,
                                            use_day_plan=bool(b.use_day_plan),
                                            activity_hours=b.activity_hours is None or bool(b.activity_hours))
    except (ValueError, KeyError) as e:
        raise ApiError(400, str(e))


# ================================================================ announcements
def _announcements_for(c, u):
    allowed = auth.visible_batch_ids(c, u)
    out = []
    for a in rows(c, """SELECT a.*, u.name author FROM announcements a LEFT JOIN users u ON u.id=a.created_by
                        WHERE a.expires_at IS NULL OR a.expires_at > datetime('now','localtime')
                        ORDER BY a.priority='high' DESC, a.created_at DESC LIMIT 200"""):
        sv = a["scope_value"]
        if u["role"] == "dept_head":
            # department heads: general announcements and their own department's only
            if a["scope"] == "all" or (a["scope"] == "department" and _int(sv) == u["department_id"]):
                out.append(a)
            continue
        ok = (a["scope"] == "all" or a["created_by"] == u["id"] or u["role"] in auth.VIEW_ALL_ROLES
              or (a["scope"] == "role" and sv in (u["role"], u.get("base_role"),
                                                  "staff" if u["role"] in auth.STAFF_ROLES else ""))
              or (a["scope"] == "batch" and _int(sv) in allowed)
              or (a["scope"] == "department" and _int(sv) in auth.visible_department_ids(c, u)))
        if ok:
            out.append(a)
    return out


@router.get("/api/announcements")
def get_announcements(ctx: Ctx = Depends(signed_in)):
    return _announcements_for(ctx.conn, ctx.user)


@router.post("/api/announcements")
def post_announcement(b: AnnouncementIn, ctx: Ctx = Depends(require_roles(auth.ANNOUNCER_ROLES))):
    """Admin announces to the whole of Skillage (or any department, role or batch).
    Mentors and faculty announce only to a batch they mentor or teach."""
    u, c = ctx.user, ctx.conn
    if not ((b.title or "").strip() and (b.body or "").strip()):
        raise ApiError(400, "Title and message are required.")
    scope = b.scope
    sv = str(b.scope_value or "") or None
    if scope not in ("all", "department", "batch", "role"):
        raise ApiError(400, "Unknown audience.")
    if u["role"] != "admin":
        require(scope == "batch", "Mentors and faculty can announce only to their own batches.")
    if scope == "batch":
        require(_int(sv) in auth.visible_batch_ids(c, u), "You can announce only to batches you mentor or teach.")
    elif scope == "department":
        require(row(c, "SELECT 1 x FROM departments WHERE id = ?", (_int(sv),)) is not None, "Choose a department.")
    elif scope == "role":
        require(sv in ("student", "faculty", "mentor", "staff"), "Choose who should receive it.")
    cur = c.execute("""INSERT INTO announcements(title, body, scope, scope_value, priority, created_by, expires_at)
                       VALUES (?,?,?,?,?,?,?)""",
                    (b.title, b.body, scope, sv, b.priority or "normal", u["id"],
                     b.expires_at or None))
    c.commit()
    return {"id": cur.lastrowid}


@router.delete("/api/announcements/{aid:int}")
def delete_announcement(aid: int, ctx: Ctx = Depends(require_roles(auth.STAFF_ROLES))):
    a = row(ctx.conn, "SELECT * FROM announcements WHERE id=?", (int(aid),))
    require(a and (a["created_by"] == ctx.user["id"] or ctx.user["role"] == "admin"),
            "Only the person who posted it or an admin can delete this announcement.")
    ctx.conn.execute("DELETE FROM announcements WHERE id=?", (a["id"],))
    ctx.conn.commit()
    return {"ok": True}
