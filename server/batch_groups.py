"""A batch's groups and which group a student is in (shared by the groups and tasks routes)."""
from .db import rows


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
