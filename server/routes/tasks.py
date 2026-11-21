"""Tasks (assignments and class activities): list, create, open, delete, submit and grade."""
from .. import auth
from ..db import bump_version, row, rows
from ..schemas import EvaluateIn, SubmissionIn, TaskIn
from .common import ApiError, Ctx, DbRouter, Depends, _int, _now, require, require_roles, signed_in

router = DbRouter(tags=["tasks"])


# ================================================================ tasks
@router.get("/api/tasks")
def list_tasks(ctx: Ctx = Depends(signed_in)):
    c, u = ctx.conn, ctx.user
    allowed = auth.visible_batch_ids(c, u)
    bid = _int(ctx.q("batch_id"))
    ids = [bid] if bid and bid in allowed else list(allowed)
    idq = ",".join(map(str, ids)) or "-1"
    extra = ""
    # everyone on staff sees every task in the batches they can see (faculty: the batches they teach);
    # ?mine=1 narrows it to the tasks you gave. Grading is limited separately (_can_grade).
    if ctx.q("mine") == "1":
        extra = " AND t.created_by = %d" % u["id"]
    if ctx.q("kind") in ("assignment", "class_activity"):
        extra += " AND t.kind = '%s'" % ctx.q("kind")
    base = f"""SELECT t.*, b.name batch_name, b.mode, u.name created_by_name,
               (SELECT COUNT(*) FROM enrollments e WHERE e.batch_id=t.batch_id) roster,
               (SELECT COUNT(*) FROM submissions s WHERE s.task_id=t.id AND s.submitted_at IS NOT NULL) submitted,
               (SELECT COUNT(*) FROM submissions s WHERE s.task_id=t.id AND s.score IS NOT NULL) evaluated
               FROM tasks t JOIN batches b ON b.id=t.batch_id JOIN users u ON u.id=t.created_by
               WHERE t.batch_id IN ({idq}){extra}"""
    if u["role"] == "student":
        return rows(c, f"""SELECT x.*, s.submitted_at my_submitted_at, s.score my_score,
                   s.feedback my_feedback, s.content my_content, s.link my_link
                   FROM ({base}) x LEFT JOIN submissions s ON s.task_id=x.id AND s.student_id=?
                   ORDER BY x.assigned_on DESC""", (u["id"],))
    # paged: the page asks for 100 at a time and shows "Load more" while there are more
    limit, offset = min(300, max(1, _int(ctx.q("limit"), 300))), max(0, _int(ctx.q("offset"), 0))
    return rows(c, base + f" ORDER BY t.assigned_on DESC, t.id DESC LIMIT {limit} OFFSET {offset}")


@router.post("/api/tasks")
def create_task(b: TaskIn, ctx: Ctx = Depends(require_roles(auth.TASK_CREATOR_ROLES))):
    c, u = ctx.conn, ctx.user
    bid = b.batch_id
    require(bid in auth.visible_batch_ids(c, u), "You can only give tasks to your own batches.")
    if not (b.title or "").strip():
        raise ApiError(400, "Title is required.")
    kind = b.kind
    if kind not in ("assignment", "class_activity"):
        raise ApiError(400, "Invalid kind.")
    if kind == "assignment" and not b.due_date:
        raise ApiError(400, "Assignments need a due date.")
    due = b.due_date
    if due:
        due = due.replace("T", " ")
        due = due if len(due) > 10 else due + " 23:59:59"
        due = due if len(due) > 16 else due + ":00"
    cur = c.execute("""INSERT INTO tasks(title, description, kind, category, batch_id, created_by,
                       max_score, weight, assigned_on, due_date) VALUES (?,?,?,?,?,?,?,?,?,?)""",
                    (b.title.strip(), b.description, kind, b.category or "General",
                     bid, u["id"], float(b.max_score or 10), float(b.weight or 1),
                     (b.assigned_on or _now()).replace("T", " "), due if kind == "assignment" else None))
    c.commit()
    bump_version()
    return {"id": cur.lastrowid}


def _task_for(ctx, task_id):
    t = row(ctx.conn, """SELECT t.*, b.name batch_name, b.mode, u.name created_by_name FROM tasks t
                         JOIN batches b ON b.id=t.batch_id JOIN users u ON u.id=t.created_by
                         WHERE t.id=?""", (task_id,))
    if not t:
        raise ApiError(404, "Task not found.")
    require(t["batch_id"] in auth.visible_batch_ids(ctx.conn, ctx.user))
    return t


def _can_grade(user, t):
    """Faculty grade (and delete) only the tasks they gave; mentors and heads grade any task in their scope."""
    return user["role"] != "faculty" or t["created_by"] == user["id"]


@router.get("/api/tasks/{task_id:int}")
def get_task(task_id: int, ctx: Ctx = Depends(signed_in)):
    t = _task_for(ctx, int(task_id))
    t["can_evaluate"] = ctx.user["role"] != "student" and _can_grade(ctx.user, t)
    if ctx.user["role"] == "student":
        t["my"] = row(ctx.conn, "SELECT * FROM submissions WHERE task_id=? AND student_id=?",
                      (t["id"], ctx.user["id"]))
        return t
    t["roster"] = rows(ctx.conn, """SELECT u.id student_id, u.name, e.roll_no, s.id submission_id,
                    s.content, s.link, s.submitted_at, s.score, s.feedback, s.evaluated_at
                    FROM enrollments e JOIN users u ON u.id=e.student_id
                    LEFT JOIN submissions s ON s.task_id=? AND s.student_id=u.id
                    WHERE e.batch_id=? ORDER BY u.name""", (t["id"], t["batch_id"]))
    return t


@router.delete("/api/tasks/{task_id:int}")
def delete_task(task_id: int, ctx: Ctx = Depends(require_roles(auth.TASK_CREATOR_ROLES))):
    t = _task_for(ctx, int(task_id))
    require(t["created_by"] == ctx.user["id"] or ctx.user["role"] in auth.HEAD_ROLES,
            "Only the creator or an academic head can delete a task.")
    ctx.conn.execute("DELETE FROM tasks WHERE id=?", (t["id"],))
    ctx.conn.commit()
    bump_version()
    return {"ok": True}


@router.post("/api/tasks/{task_id:int}/submit")
def submit_task(task_id: int, b: SubmissionIn, ctx: Ctx = Depends(require_roles({"student"}))):
    t = _task_for(ctx, int(task_id))
    if t["kind"] != "assignment":
        raise ApiError(400, "Class activities are evaluated in class; nothing to submit.")
    if not (b.content or b.link):
        raise ApiError(400, "Add your answer or a link.")
    ex = row(ctx.conn, "SELECT * FROM submissions WHERE task_id=? AND student_id=?", (t["id"], ctx.user["id"]))
    if ex and ex["score"] is not None:
        raise ApiError(400, "Already evaluated; resubmission is closed.")
    ctx.conn.execute("""INSERT INTO submissions(task_id, student_id, content, link, submitted_at)
                        VALUES (?,?,?,?,?) ON CONFLICT(task_id, student_id) DO UPDATE SET
                        content=excluded.content, link=excluded.link, submitted_at=excluded.submitted_at""",
                     (t["id"], ctx.user["id"], b.content, b.link, _now()))
    ctx.conn.commit()
    bump_version()
    late = bool(t["due_date"] and _now() > t["due_date"])
    return {"ok": True, "late": late}


@router.post("/api/tasks/{task_id:int}/evaluate")
def evaluate_task(task_id: int, b: EvaluateIn, ctx: Ctx = Depends(require_roles(auth.TASK_CREATOR_ROLES))):
    """Bulk grading. Works for both kinds:
    assignments -> grade submitted work; class activities -> record in-class scores
    for the whole roster at once (blank = absent = 0 once evaluated)."""
    t = _task_for(ctx, int(task_id))
    require(_can_grade(ctx.user, t), "Only the teacher who gave this activity, the batch mentor or a head can grade it.")
    roster = {r["student_id"] for r in rows(ctx.conn, "SELECT student_id FROM enrollments WHERE batch_id=?",
                                            (t["batch_id"],))}
    n = 0
    for g in b.grades:
        sid = g.student_id
        if sid not in roster:
            continue
        score = g.score
        if score in (None, ""):
            continue
        score = float(score)
        if not 0 <= score <= t["max_score"]:
            raise ApiError(400, f"Scores must be between 0 and {t['max_score']:g}.")
        if t["kind"] == "assignment":
            ex = row(ctx.conn, "SELECT id FROM submissions WHERE task_id=? AND student_id=?", (t["id"], sid))
            if not ex:
                continue  # cannot grade work that was never submitted
        ctx.conn.execute("""INSERT INTO submissions(task_id, student_id, score, feedback, evaluated_by, evaluated_at)
                            VALUES (?,?,?,?,?,?) ON CONFLICT(task_id, student_id) DO UPDATE SET
                            score=excluded.score, feedback=excluded.feedback,
                            evaluated_by=excluded.evaluated_by, evaluated_at=excluded.evaluated_at""",
                         (t["id"], sid, score, g.feedback, ctx.user["id"], _now()))
        n += 1
    ctx.conn.commit()
    bump_version()
    return {"ok": True, "evaluated": n}
