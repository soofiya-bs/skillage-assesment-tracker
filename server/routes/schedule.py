"""Schedule (events and the timetable generator) and announcements."""
from datetime import timedelta

from .. import clock
from .. import auth, scheduler, timetable_import
from ..db import bump_version, row
from ..schemas import AnnouncementIn, EventIn, TimetableImportIn, TimetableIn
from ..announcements import announcements_for
from .common import ApiError, Ctx, DbRouter, Depends, RawResponse, _int, require, require_roles, signed_in

router = DbRouter(tags=["schedule"])


# ================================================================ schedule
@router.get("/api/events")
def get_events(ctx: Ctx = Depends(signed_in)):
    start = ctx.q("from") or clock.now().strftime("%Y-%m-%d")
    end = ctx.q("to") or (clock.now() + timedelta(days=7)).strftime("%Y-%m-%d")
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
        return scheduler.generate_timetable(ctx.conn, bid, b.week_start or clock.now().strftime("%Y-%m-%d"),
                                            b.days or [0, 1, 2, 3, 4], b.slots or [],
                                            b.requirements or [], bool(b.commit), ctx.user,
                                            use_day_plan=bool(b.use_day_plan),
                                            activity_hours=b.activity_hours is None or bool(b.activity_hours))
    except (ValueError, KeyError) as e:
        raise ApiError(400, str(e))


@router.get("/api/timetable/template")
def timetable_template(ctx: Ctx = Depends(require_roles(auth.STAFF_ROLES))):
    """An Excel file to fill in: the columns, three example rows, and a sheet with help and the batch names."""
    body = timetable_import.template_xlsx(ctx.conn, auth.visible_batch_ids(ctx.conn, ctx.user))
    return RawResponse(body, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                       {"Content-Disposition": 'attachment; filename="timetable-template.xlsx"'})


@router.post("/api/timetable/import")
def timetable_import_file(b: TimetableImportIn, ctx: Ctx = Depends(require_roles(auth.STAFF_ROLES))):
    """Check an Excel / CSV timetable and show what it would book; with commit, book the good rows."""
    try:
        items = timetable_import.read_rows(b.filename, b.data)
    except timetable_import.FileProblem as e:
        raise ApiError(400, str(e))
    if not items:
        raise ApiError(400, "The file has no sessions under the heading row.")
    lines = timetable_import.check(ctx.conn, ctx.user, items, auth.visible_batch_ids(ctx.conn, ctx.user))
    count = {k: sum(1 for x in lines if x["status"] == k) for k in ("ok", "clash", "error")}
    booked = timetable_import.book(ctx.conn, ctx.user, lines, bool(b.include_clashes)) if b.commit else 0
    return {"rows": lines, "count": count, "booked": booked}


@router.get("/api/announcements")
def get_announcements(ctx: Ctx = Depends(signed_in)):
    return announcements_for(ctx.conn, ctx.user)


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
