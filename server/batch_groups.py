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


def group_ranking(c, bid):
    """The batch's teams (groups) ranked by their members' average overall score, best first. Each also has its
    average mark in group-wise activities (%), how many members are scored, and its best member."""
    from .scoring import compute_all  # (scoring imports nothing from here; kept local to avoid a cycle later)
    scores = compute_all(c)
    graded = rows(c, """SELECT t.id task_id, t.max_score, s.student_id, s.score FROM tasks t
                        JOIN submissions s ON s.task_id = t.id
                        WHERE t.batch_id = ? AND t.group_wise = 1 AND s.score IS NOT NULL""", (bid,))
    out = []
    for g in batch_groups(c, bid):
        ids = {m["id"] for m in g["members"]}
        mine = [scores[i] for i in ids if i in scores and scores[i].get("composite") is not None]
        per_task = {}
        for r in graded:
            if r["student_id"] in ids and r["max_score"]:
                per_task.setdefault(r["task_id"], []).append(100 * r["score"] / r["max_score"])
        acts = [sum(v) / len(v) for v in per_task.values()]
        best = max(mine, key=lambda s: s["composite"], default=None)
        out.append({"id": g["id"], "name": g["name"], "leader_name": g["leader_name"], "members": len(ids),
                    "scored": len(mine),
                    "score": round(sum(s["composite"] for s in mine) / len(mine), 1) if mine else None,
                    "group_activity_pct": round(sum(acts) / len(acts), 1) if acts else None,
                    "group_activities": len(acts),
                    "best": {"id": best["id"], "name": best["name"], "score": round(best["composite"], 1)} if best else None})
    out.sort(key=lambda g: (g["score"] is None, -(g["score"] or 0), -(g["group_activity_pct"] or 0), g["name"].lower()))
    for i, g in enumerate(out, 1):
        g["position"] = i if g["score"] is not None else None
    return out
