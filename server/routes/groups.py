"""Class groups: the batch mentor splits a batch into named groups (usually 4 or 5), each with a leader.

Group-wise activities are graded per group: every member gets the group's mark (see tasks.py).
The batch mentor manages the groups; the admin, academic head and the department's head can too.
Staff who can see the batch read them, and students see their own batch's groups.
"""
import random

from .. import auth
from ..db import bump_version, row, rows
from ..schemas import GroupAutoIn, GroupIn, given
from .common import ApiError, Ctx, DbRouter, Depends, _int, require, signed_in

router = DbRouter(tags=["groups"])

MAX_NAME, MAX_GROUPS = 60, 30


def can_manage(user, batch):
    return (user["role"] in auth.HEAD_ROLES
            or (user["role"] == "dept_head" and user["department_id"] == batch["department_id"])
            or (batch["mentor_id"] is not None and batch["mentor_id"] == user["id"]))


def batch_groups(c, bid):
    """The batch's groups with their current members (students still enrolled in the batch)."""
    groups = rows(c, "SELECT id, name, leader_id FROM batch_groups WHERE batch_id = ? ORDER BY id", (bid,))
    members = rows(c, """SELECT gm.group_id, u.id, u.name, e.roll_no FROM group_members gm
                         JOIN batch_groups g ON g.id = gm.group_id
                         JOIN enrollments e ON e.student_id = gm.student_id AND e.batch_id = g.batch_id
                         JOIN users u ON u.id = gm.student_id
                         WHERE g.batch_id = ? AND u.active = 1 ORDER BY u.name""", (bid,))
    for g in groups:
        g["members"] = [{"id": m["id"], "name": m["name"], "roll_no": m["roll_no"]} for m in members if m["group_id"] == g["id"]]
        ids = [m["id"] for m in g["members"]]
        if g["leader_id"] not in ids:
            g["leader_id"] = None  # the leader left the group or the batch
        g["leader_name"] = next((m["name"] for m in g["members"] if m["id"] == g["leader_id"]), None)
    return groups


def group_of(c, bid, student_id):
    """The group a student is in within this batch (with its members), or None."""
    return next((g for g in batch_groups(c, bid) if any(m["id"] == student_id for m in g["members"])), None)


def _batch(ctx, bid):
    b = row(ctx.conn, "SELECT id, name, department_id, mentor_id FROM batches WHERE id = ?", (bid,))
    if not b or bid not in auth.visible_batch_ids(ctx.conn, ctx.user):
        raise ApiError(404, "Batch not found.")
    return b


def _group(ctx, gid):
    g = row(ctx.conn, "SELECT * FROM batch_groups WHERE id = ?", (gid,))
    if not g:
        raise ApiError(404, "Group not found.")
    b = _batch(ctx, g["batch_id"])
    require(can_manage(ctx.user, b), "Only the batch mentor (or a head) can change the groups.")
    return g, b


def _clean_name(v):
    name = " ".join(str(v or "").split())
    if not name:
        raise ApiError(400, "Give the group a name.")
    if len(name) > MAX_NAME:
        raise ApiError(400, f"Keep group names under {MAX_NAME} characters.")
    return name


def _check_name(c, bid, name, not_id=None):
    if row(c, "SELECT 1 x FROM batch_groups WHERE batch_id = ? AND lower(name) = lower(?) AND id != ?", (bid, name, not_id or -1)):
        raise ApiError(400, f"There is already a group called {name} in this batch.")


def _members(c, bid, v, leader):
    """Validated student ids (enrolled in the batch); the leader is always a member."""
    if v in (None, ""):
        v = []
    if not isinstance(v, list):
        raise ApiError(400, "Choose the members from the list.")
    roster = {r["student_id"] for r in rows(c, """SELECT e.student_id FROM enrollments e JOIN users u ON u.id = e.student_id
                                                 WHERE e.batch_id = ? AND u.active = 1""", (bid,))}
    out = []
    for x in v + ([leader] if leader else []):
        i = _int(x)
        if i in out:
            continue
        if i not in roster:
            raise ApiError(400, "Group members must be students of this batch.")
        out.append(i)
    return out


def _set_members(c, bid, gid, ids):
    """Make the group exactly these students; a student moved here leaves their old group in the batch."""
    if ids:
        marks = ",".join("?" * len(ids))
        c.execute(f"""DELETE FROM group_members WHERE student_id IN ({marks}) AND group_id != ?
                      AND group_id IN (SELECT id FROM batch_groups WHERE batch_id = ?)""", (*ids, gid, bid))
    c.execute("DELETE FROM group_members WHERE group_id = ?", (gid,))
    c.executemany("INSERT INTO group_members(group_id, student_id) VALUES (?,?)", [(gid, i) for i in ids])


@router.get("/api/batches/{bid:int}/groups")
def list_groups(bid: int, ctx: Ctx = Depends(signed_in)):
    c = ctx.conn
    b = _batch(ctx, bid)
    groups = batch_groups(c, bid)
    grouped = {m["id"] for g in groups for m in g["members"]}
    out = {"batch": {"id": b["id"], "name": b["name"]}, "groups": groups,
           "can_manage": ctx.user["role"] != "student" and can_manage(ctx.user, b)}
    if ctx.user["role"] == "student":
        out["my_group_id"] = next((g["id"] for g in groups if ctx.user["id"] in [m["id"] for m in g["members"]]), None)
    else:
        out["ungrouped"] = [s for s in rows(c, """SELECT u.id, u.name, e.roll_no FROM enrollments e JOIN users u ON u.id = e.student_id
                                                  WHERE e.batch_id = ? AND u.active = 1 ORDER BY u.name""", (bid,))
                            if s["id"] not in grouped]
        mentor = row(c, "SELECT name FROM users WHERE id = ?", (b["mentor_id"],)) if b["mentor_id"] else None
        out["mentor"] = mentor["name"] if mentor else None
    return out


@router.post("/api/batches/{bid:int}/groups")
def create_group(bid: int, b: GroupIn, ctx: Ctx = Depends(signed_in)):
    c = ctx.conn
    batch = _batch(ctx, bid)
    require(ctx.user["role"] != "student" and can_manage(ctx.user, batch), "Only the batch mentor (or a head) can create groups.")
    name = _clean_name(b.name)
    _check_name(c, bid, name)
    if row(c, "SELECT COUNT(*) n FROM batch_groups WHERE batch_id = ?", (bid,))["n"] >= MAX_GROUPS:
        raise ApiError(400, f"A batch can have at most {MAX_GROUPS} groups.")
    ids = _members(c, bid, b.member_ids, b.leader_id)
    gid = c.execute("INSERT INTO batch_groups(batch_id, name, leader_id) VALUES (?,?,?)", (bid, name, b.leader_id)).lastrowid
    _set_members(c, bid, gid, ids)
    c.commit()
    bump_version()
    return {"id": gid}


@router.post("/api/batches/{bid:int}/groups/auto")
def auto_groups(bid: int, b: GroupAutoIn, ctx: Ctx = Depends(signed_in)):
    """Split the students who have no group yet, at random, into `count` new groups (the first member leads)."""
    c = ctx.conn
    batch = _batch(ctx, bid)
    require(ctx.user["role"] != "student" and can_manage(ctx.user, batch), "Only the batch mentor (or a head) can create groups.")
    have = batch_groups(c, bid)
    grouped = {m["id"] for g in have for m in g["members"]}
    left = [s["student_id"] for s in rows(c, """SELECT e.student_id FROM enrollments e JOIN users u ON u.id = e.student_id
                                                WHERE e.batch_id = ? AND u.active = 1""", (bid,)) if s["student_id"] not in grouped]
    n = b.count or 0
    if not 1 <= n <= MAX_GROUPS:
        raise ApiError(400, f"Choose between 1 and {MAX_GROUPS} groups.")
    if not left:
        raise ApiError(400, "Every student is already in a group.")
    if len(have) + n > MAX_GROUPS:
        raise ApiError(400, f"A batch can have at most {MAX_GROUPS} groups.")
    n = min(n, len(left))
    random.shuffle(left)
    names = {g["name"].lower() for g in have}
    k, made = 1, []
    for i in range(n):
        while f"group {k}" in names:
            k += 1
        names.add(f"group {k}")
        part = left[i::n]
        gid = c.execute("INSERT INTO batch_groups(batch_id, name, leader_id) VALUES (?,?,?)", (bid, f"Group {k}", part[0])).lastrowid
        _set_members(c, bid, gid, part)
        made.append(gid)
    c.commit()
    bump_version()
    return {"ok": True, "created": len(made)}


@router.put("/api/groups/{gid:int}")
def update_group(gid: int, b: GroupIn, ctx: Ctx = Depends(signed_in)):
    c = ctx.conn
    g, _ = _group(ctx, gid)
    f = {}
    if given(b, "name"):
        f["name"] = _clean_name(b.name)
        _check_name(c, g["batch_id"], f["name"], gid)
    leader = b.leader_id if given(b, "leader_id") else g["leader_id"]
    if given(b, "member_ids"):
        ids = _members(c, g["batch_id"], b.member_ids, leader)
        if leader not in ids:
            leader = None
        _set_members(c, g["batch_id"], gid, ids)
    elif given(b, "leader_id") and leader:
        current = [m["id"] for x in batch_groups(c, g["batch_id"]) if x["id"] == gid for m in x["members"]]
        if leader not in current:
            ids = _members(c, g["batch_id"], current, leader)  # make the new leader a member
            _set_members(c, g["batch_id"], gid, ids)
    if given(b, "leader_id") or given(b, "member_ids"):
        f["leader_id"] = leader
    if f:
        c.execute("UPDATE batch_groups SET " + ", ".join(f"{k} = ?" for k in f) + " WHERE id = ?", (*f.values(), gid))
    c.commit()
    bump_version()
    return {"ok": True}


@router.delete("/api/groups/{gid:int}")
def delete_group(gid: int, ctx: Ctx = Depends(signed_in)):
    """Remove a group (its members become ungrouped). Marks already given stay with each student."""
    g, _ = _group(ctx, gid)
    ctx.conn.execute("DELETE FROM group_members WHERE group_id = ?", (gid,))
    ctx.conn.execute("DELETE FROM batch_groups WHERE id = ?", (gid,))
    ctx.conn.commit()
    bump_version()
    return {"ok": True}


@router.get("/api/me/groups")
def my_groups(ctx: Ctx = Depends(signed_in)):
    """A student's group in each of their batches (name, leader, members)."""
    if ctx.user["role"] != "student":
        return []
    out = []
    for bid in sorted(auth.visible_batch_ids(ctx.conn, ctx.user)):
        g = group_of(ctx.conn, bid, ctx.user["id"])
        if g:
            b = row(ctx.conn, "SELECT name FROM batches WHERE id = ?", (bid,))
            out.append(dict(g, batch_id=bid, batch_name=b["name"] if b else ""))
    return out
