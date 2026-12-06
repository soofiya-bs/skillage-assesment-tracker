"""Suggestions from the Department of Operations to batches and departments.

A suggestion for a batch goes to that batch's mentor; one for a department goes to its department
head(s). Recipients are worked out when the list is read, so a suggestion follows a change of mentor
or head, and each mentor or head sees only the ones sent to them. The admin and Operations see them all;
the admin also receives the ones with nobody to go to.
"""
from ..db import row, rows
from ..schemas import SuggestionIn, SuggestionReplyIn, SuggestionStatusIn
from .common import ApiError, Ctx, DbRouter, Depends, _int, _now, require, require_roles, signed_in

router = DbRouter(tags=["suggestions"])

STATUSES = ("new", "in_progress", "done", "declined")
MAX_TITLE, MAX_TEXT, MAX_TARGETS = 200, 5000, 200

_SELECT = """SELECT s.*, a.name author_name, b.name batch_name, d.name department_name,
                    m.id mentor_id, m.name mentor_name, h.name handler_name,
                    (SELECT COUNT(*) FROM suggestion_messages x WHERE x.suggestion_id = s.id) replies
             FROM suggestions s JOIN users a ON a.id = s.created_by
             LEFT JOIN batches b ON b.id = s.batch_id
             LEFT JOIN departments d ON d.id = s.department_id
             LEFT JOIN users m ON m.id = b.mentor_id AND m.active = 1
             LEFT JOIN users h ON h.id = s.handled_by"""


def _dept_heads(c):
    out = {}
    for u in rows(c, """SELECT id, name, department_id FROM users
                        WHERE role = 'dept_head' AND active = 1 AND department_id IS NOT NULL ORDER BY name"""):
        out.setdefault(u["department_id"], []).append(u)
    return out


def _decorate(s, u, heads):
    """Adds who it goes to, and what this user may do with it."""
    if s["batch_id"]:
        people = [{"id": s["mentor_id"], "name": s["mentor_name"]}] if s["mentor_id"] else []
    else:
        people = heads.get(s["department_id"], [])
    s["recipients"] = [p["name"] for p in people]
    s["for_me"] = any(p["id"] == u["id"] for p in people) or (not people and u["role"] == "admin")
    s["can_handle"] = s["for_me"] or u["role"] == "admin"
    s["visible"] = s["can_handle"] or u["role"] == "operations"
    return s


def _list(ctx):
    heads = _dept_heads(ctx.conn)
    items = [_decorate(s, ctx.user, heads) for s in rows(ctx.conn, _SELECT + " ORDER BY s.id DESC LIMIT 1000")]
    return [s for s in items if s["visible"]]


def _load(ctx, sid):
    s = row(ctx.conn, _SELECT + " WHERE s.id = ?", (sid,))
    s = _decorate(s, ctx.user, _dept_heads(ctx.conn)) if s else None
    if not s or not s["visible"]:
        raise ApiError(404, "Suggestion not found.")
    return s


@router.get("/api/suggestions")
def list_suggestions(ctx: Ctx = Depends(signed_in)):
    """The admin and operations: all of them. Mentors / department heads: only the ones sent to them."""
    return _list(ctx)


@router.get("/api/suggestions/new-count")
def new_suggestions(ctx: Ctx = Depends(signed_in)):
    """How many new suggestions are waiting for this person (the number in the menu)."""
    return {"new": sum(1 for s in _list(ctx) if s["for_me"] and s["status"] == "new")}


@router.get("/api/suggestions/targets")
def suggestion_targets(ctx: Ctx = Depends(require_roles("operations"))):
    """Every batch and department, with who a suggestion to it would go to."""
    c, heads = ctx.conn, _dept_heads(ctx.conn)
    return {
        "batches": rows(c, """SELECT b.id, b.name, b.department_id, m.name recipient FROM batches b
                              LEFT JOIN users m ON m.id = b.mentor_id AND m.active = 1 ORDER BY b.name"""),
        "departments": [dict(d, recipient=", ".join(h["name"] for h in heads.get(d["id"], [])) or None)
                        for d in rows(c, "SELECT id, name FROM departments ORDER BY name")],
    }


def _ids(v, known, what):
    if v in (None, "", []):
        return []
    if not isinstance(v, list):
        raise ApiError(400, f"Choose {what} from the list.")
    out = []
    for x in v:
        i = _int(x)
        if i not in known:
            raise ApiError(400, f"One of the chosen {what} doesn't exist.")
        if i not in out:
            out.append(i)
    return out


@router.post("/api/suggestions")
def create_suggestion(b: SuggestionIn, ctx: Ctx = Depends(require_roles("operations"))):
    """One suggestion per chosen batch and department, so each goes to its own mentor or head."""
    c = ctx.conn
    title, text = (b.title or "").strip(), (b.body or "").strip()
    if not title:
        raise ApiError(400, "Add a short title.")
    if not text:
        raise ApiError(400, "Write the suggestion.")
    if len(title) > MAX_TITLE or len(text) > MAX_TEXT:
        raise ApiError(400, f"Keep the title under {MAX_TITLE} and the suggestion under {MAX_TEXT} characters.")
    batches = _ids(b.batch_ids, {r["id"] for r in rows(c, "SELECT id FROM batches")}, "batches")
    depts = _ids(b.department_ids, {r["id"] for r in rows(c, "SELECT id FROM departments")}, "departments")
    if not batches and not depts:
        raise ApiError(400, "Choose at least one batch or department.")
    if len(batches) + len(depts) > MAX_TARGETS:
        raise ApiError(400, f"Choose at most {MAX_TARGETS} batches and departments at a time.")
    made = []
    for bid, did in [(x, None) for x in batches] + [(None, x) for x in depts]:
        made.append(c.execute("INSERT INTO suggestions(title, body, batch_id, department_id, created_by) VALUES (?,?,?,?,?)",
                              (title, text, bid, did, ctx.user["id"])).lastrowid)
    c.commit()
    return {"ids": made, "created": len(made)}


@router.get("/api/suggestions/{sid:int}")
def get_suggestion(sid: int, ctx: Ctx = Depends(signed_in)):
    s = _load(ctx, sid)
    s["messages"] = rows(ctx.conn, """SELECT m.id, m.user_id, m.body, m.created_at, u.name author_name, u.role author_role
                                      FROM suggestion_messages m JOIN users u ON u.id = m.user_id
                                      WHERE m.suggestion_id = ? ORDER BY m.id""", (sid,))
    for m in s["messages"]:
        m["mine"] = m["user_id"] == ctx.user["id"]
    return s


@router.post("/api/suggestions/{sid:int}/messages")
def reply_suggestion(sid: int, b: SuggestionReplyIn, ctx: Ctx = Depends(signed_in)):
    s = _load(ctx, sid)
    text = (b.body or "").strip()
    if not text:
        raise ApiError(400, "Write a reply first.")
    if len(text) > MAX_TEXT:
        raise ApiError(400, f"Keep the reply under {MAX_TEXT} characters.")
    c, u = ctx.conn, ctx.user
    c.execute("INSERT INTO suggestion_messages(suggestion_id, user_id, body) VALUES (?,?,?)", (sid, u["id"], text))
    # a first reply from the mentor / head means someone is on it
    status = "in_progress" if s["can_handle"] and s["status"] == "new" else s["status"]
    c.execute("UPDATE suggestions SET status = ?, handled_by = ?, updated_at = ? WHERE id = ?",
              (status, u["id"] if s["can_handle"] else s["handled_by"], _now(), sid))
    c.commit()
    return {"ok": True, "status": status}


@router.put("/api/suggestions/{sid:int}")
def update_suggestion(sid: int, b: SuggestionStatusIn, ctx: Ctx = Depends(signed_in)):
    s = _load(ctx, sid)
    require(s["can_handle"], "Only the mentor or head it was sent to (or the admin) can change the status.")
    if b.status not in STATUSES:
        raise ApiError(400, "Unknown status.")
    ctx.conn.execute("UPDATE suggestions SET status = ?, handled_by = ?, updated_at = ? WHERE id = ?",
                     (b.status, ctx.user["id"], _now(), sid))
    ctx.conn.commit()
    return {"ok": True}
