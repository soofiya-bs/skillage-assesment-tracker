"""Tasks (assignments and class activities): list, create, open, delete, submit and grade.

Every task belongs to one of its batch's modules (stored in tasks.category; older tasks may have free text or
"General"). Faculty see and give tasks only for the modules they teach in a batch; the batch's mentor, the
department head and the heads see every module's tasks and can give tasks for any of them (or "General")."""
import json

from .. import auth
from ..db import bump_version, row, rows
from ..schemas import EvaluateIn, MarkSubmittedIn, SubmissionIn, TaskIn, TaskUpdateIn, given
from .common import ApiError, Ctx, DbRouter, Depends, _int, _now, require, require_roles, signed_in
from ..batch_groups import batch_groups, group_of
from ..catalog import modules_of_batches, sees_all_modules

router = DbRouter(tags=["tasks"])


GENERAL = "General"


def task_scope(c, user, bids):
    """{batch_id: None (every task) or the set of lower-case modules this person teaches there}."""
    bids = list(bids)
    if user["role"] == "student" or not bids:
        return {b: None for b in bids}
    mods = modules_of_batches(c, bids)
    out = {}
    for b in rows(c, "SELECT id, mentor_id, department_id FROM batches WHERE id IN (%s)" % ",".join(map(str, map(int, bids)))):
        out[b["id"]] = None if sees_all_modules(c, user, b) else             {m["subject"].lower() for m in mods.get(b["id"], []) if any(f["id"] == user["id"] for f in m["faculty"])}
    return out


def _scope_sql(scope, uid):
    """SQL limiting tasks to the scope (plus the tasks the person gave themselves), and its parameters."""
    parts, params = [], []
    for bid, mine in scope.items():
        if mine is None:
            parts.append("t.batch_id = %d" % int(bid))
        else:
            ph = ",".join("?" * len(mine))
            parts.append("(t.batch_id = %d AND (t.created_by = %d%s))" % (int(bid), int(uid), f" OR LOWER(t.category) IN ({ph})" if mine else ""))
            params += sorted(mine)
    return "(" + (" OR ".join(parts) or "1 = 0") + ")", params


def _module_for(c, user, bid, value):
    """The module a new task belongs to: one of the batch's modules this person may give tasks for."""
    mods = modules_of_batches(c, [bid]).get(bid, [])
    b = row(c, "SELECT id, mentor_id, department_id FROM batches WHERE id = ?", (bid,))
    all_ = sees_all_modules(c, user, b)
    name = " ".join(str(value or "").split())
    if all_ and name.lower() in ("", GENERAL.lower()):
        return GENERAL
    m = next((m for m in mods if m["subject"].lower() == name.lower()), None)
    if not m:
        raise ApiError(400, "Choose the module this task is for." if not name else f"{name} is not one of this batch's modules.")
    if not all_ and not any(f["id"] == user["id"] for f in m["faculty"]):
        raise ApiError(403, f"You can only give tasks for the modules you teach in this batch; {m['subject']} isn't one of them.")
    return m["subject"]


# ================================================================ tasks
@router.get("/api/tasks")
def list_tasks(ctx: Ctx = Depends(signed_in)):
    c, u = ctx.conn, ctx.user
    allowed = auth.visible_batch_ids(c, u)
    bid = _int(ctx.q("batch_id"))
    ids = [bid] if bid and bid in allowed else list(allowed)
    idq = ",".join(map(str, ids)) or "-1"
    extra, params = "", []
    if u["role"] != "student":  # faculty: only the modules they teach (and the tasks they gave)
        where, params = _scope_sql(task_scope(c, u, ids), u["id"])
        extra = " AND " + where
    if ctx.q("module"):
        extra += " AND LOWER(t.category) = ?"
        params.append(ctx.q("module").strip().lower())
    # everyone on staff sees every task in the batches they can see (faculty: the batches they teach);
    # ?mine=1 narrows it to the tasks you gave. Grading is limited separately (_can_grade).
    if ctx.q("mine") == "1":
        extra += " AND t.created_by = %d" % u["id"]
    if ctx.q("kind") in ("assignment", "class_activity"):
        extra += " AND t.kind = '%s'" % ctx.q("kind")
    elif ctx.q("kind") == "group":  # group evaluations of either kind
        extra += " AND t.group_wise = 1"
    base = f"""SELECT t.*, b.name batch_name, b.mode, u.name created_by_name,
               (SELECT COUNT(*) FROM enrollments e WHERE e.batch_id=t.batch_id) roster,
               (SELECT COUNT(*) FROM submissions s WHERE s.task_id=t.id AND s.submitted_at IS NOT NULL) submitted,
               (SELECT COUNT(*) FROM submissions s WHERE s.task_id=t.id AND s.score IS NOT NULL) evaluated
               FROM tasks t JOIN batches b ON b.id=t.batch_id JOIN users u ON u.id=t.created_by
               WHERE t.batch_id IN ({idq}){extra}"""
    if u["role"] == "student":
        return rows(c, f"""SELECT x.*, s.submitted_at my_submitted_at, s.score my_score,
                   s.feedback my_feedback, s.content my_content, s.link my_link, ev.name my_evaluated_by_name
                   FROM ({base}) x LEFT JOIN submissions s ON s.task_id=x.id AND s.student_id=?
                   LEFT JOIN users ev ON ev.id = s.evaluated_by
                   ORDER BY x.assigned_on DESC""", (*params, u["id"]))
    # paged: the page asks for 100 at a time and shows "Load more" while there are more
    limit, offset = min(300, max(1, _int(ctx.q("limit"), 300))), max(0, _int(ctx.q("offset"), 0))
    out = rows(c, base + f" ORDER BY t.assigned_on DESC, t.id DESC LIMIT {limit} OFFSET {offset}", params)
    names = _evaluators(c, [t["id"] for t in out])
    for t in out:
        t["evaluated_by_names"] = names.get(t["id"], [])
    return out


def _evaluators(c, task_ids):
    """{task id: [names of whoever entered its marks]}"""
    if not task_ids:
        return {}
    out = {}
    for r in rows(c, f"""SELECT DISTINCT s.task_id, u.name FROM submissions s JOIN users u ON u.id = s.evaluated_by
                          WHERE s.score IS NOT NULL AND s.task_id IN ({",".join(map(str, map(int, task_ids)))})
                          ORDER BY u.name"""):
        out.setdefault(r["task_id"], []).append(r["name"])
    return out


def _givers(c, t, module=None):
    """Who can be recorded as having given this task: the batch's mentor and any of its teachers (each with the
    modules they teach there), plus whoever gave it now."""
    b = row(c, "SELECT mentor_id FROM batches WHERE id = ?", (t["batch_id"],))
    teaches = {}
    for m in modules_of_batches(c, [t["batch_id"]]).get(t["batch_id"], []):
        for f in m["faculty"]:
            teaches.setdefault(f["id"], []).append(m["subject"])
    for r in rows(c, "SELECT faculty_id, subject FROM faculty_batches WHERE batch_id = ?", (t["batch_id"],)):
        if r["subject"] not in teaches.setdefault(r["faculty_id"], []):
            teaches[r["faculty_id"]].append(r["subject"])
    ids = {t["created_by"]} | set(teaches) | ({b["mentor_id"]} if b and b["mentor_id"] else set())
    ph = ",".join("?" * len(ids))
    out = rows(c, f"""SELECT id, name, role FROM users WHERE id IN ({ph}) AND role != 'student'
                      AND (active = 1 OR id = ?) ORDER BY name""", (*ids, t["created_by"]))
    for g in out:
        g["mentor"] = bool(b and g["id"] == b["mentor_id"])
        g["modules"] = teaches.get(g["id"], [])
    return out


MAX_CRITERIA = 12


def _clean_criteria(v):
    """[{"name", "max"}] -> cleaned list, or None for no criteria."""
    if v in (None, "", []):
        return None
    if not isinstance(v, list):
        raise ApiError(400, "Criteria must be a list.")
    out, seen = [], set()
    for x in v:
        name = str((x or {}).get("name") or "").strip() if isinstance(x, dict) else ""
        if not name:
            continue
        try:
            mx = float(x.get("max"))
        except (TypeError, ValueError):
            raise ApiError(400, f"Give a maximum mark for {name}.")
        if not 0 < mx <= 1000:
            raise ApiError(400, f"The maximum for {name} must be between 1 and 1000.")
        if name.lower() in seen:
            raise ApiError(400, f"{name} is listed twice.")
        seen.add(name.lower())
        out.append({"name": name[:80], "max": mx})
    if len(out) > MAX_CRITERIA:
        raise ApiError(400, f"Use at most {MAX_CRITERIA} criteria.")
    return out or None


def _parse(v):
    try:
        return json.loads(v) if v else None
    except ValueError:
        return None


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
    module = _module_for(c, u, bid, b.category)
    crit = _clean_criteria(b.criteria)
    group_wise = 1 if b.group_wise in (True, 1, "1", "true", "on") else 0
    if group_wise and not row(c, "SELECT 1 x FROM batch_groups WHERE batch_id = ?", (bid,)):
        raise ApiError(400, "This batch has no groups yet. The batch mentor creates them under My batches → Groups.")
    due = b.due_date
    if due:
        due = due.replace("T", " ")
        due = due if len(due) > 10 else due + " 23:59:59"
        due = due if len(due) > 16 else due + ":00"
    max_score = sum(x["max"] for x in crit) if crit else float(b.max_score or 10)
    cur = c.execute("""INSERT INTO tasks(title, description, kind, category, batch_id, created_by,
                       max_score, weight, assigned_on, due_date, criteria, group_wise) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (b.title.strip(), b.description, kind, module,
                     bid, u["id"], max_score, float(b.weight or 1),
                     (b.assigned_on or _now()).replace("T", " "), due if kind == "assignment" else None,
                     json.dumps(crit) if crit else None, group_wise))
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
    mine = task_scope(ctx.conn, ctx.user, [t["batch_id"]]).get(t["batch_id"])
    if mine is not None and t["created_by"] != ctx.user["id"] and (t["category"] or "").lower() not in mine:
        raise ApiError(404, "Task not found.")  # another teacher's module
    t["criteria"] = _parse(t.get("criteria"))
    return t


def _can_change_giver(user, t):
    """The batch mentor and the heads (not faculty) can correct who gave a task."""
    return user["role"] in auth.TASK_CREATOR_ROLES and user["role"] != "faculty"


def _can_grade(user, t):
    """Faculty grade (and delete) only the tasks they gave; mentors and heads grade any task in their scope."""
    if user["role"] not in auth.TASK_CREATOR_ROLES:
        return False  # e.g. operations: view only
    return user["role"] != "faculty" or t["created_by"] == user["id"]


@router.get("/api/tasks/{task_id:int}")
def get_task(task_id: int, ctx: Ctx = Depends(signed_in)):
    t = _task_for(ctx, int(task_id))
    t["can_evaluate"] = ctx.user["role"] != "student" and _can_grade(ctx.user, t)
    if ctx.user["role"] == "student":
        ev = row(ctx.conn, """SELECT u.name FROM submissions s JOIN users u ON u.id = s.evaluated_by
                              WHERE s.task_id = ? AND s.student_id = ?""", (t["id"], ctx.user["id"]))
        t["my_evaluated_by_name"] = ev["name"] if ev else None
    t["can_mark_submitted"] = t["kind"] == "assignment" and _can_mark_submitted(ctx.conn, ctx.user, t)
    if ctx.user["role"] == "student":
        t["my"] = row(ctx.conn, "SELECT * FROM submissions WHERE task_id=? AND student_id=?",
                      (t["id"], ctx.user["id"]))
        if t["my"]:
            t["my"]["criteria_scores"] = _parse(t["my"].get("criteria_scores"))
        if t["group_wise"]:
            t["my_group"] = group_of(ctx.conn, t["batch_id"], ctx.user["id"])
        return t
    t["roster"] = rows(ctx.conn, """SELECT u.id student_id, u.name, e.roll_no, s.id submission_id,
                    s.content, s.link, s.submitted_at, s.score, s.feedback, s.evaluated_at, s.criteria_scores,
                    s.evaluated_by, ev.name evaluated_by_name
                    FROM enrollments e JOIN users u ON u.id=e.student_id
                    LEFT JOIN submissions s ON s.task_id=? AND s.student_id=u.id
                    LEFT JOIN users ev ON ev.id = s.evaluated_by
                    WHERE e.batch_id=? ORDER BY u.name""", (t["id"], t["batch_id"]))
    t["evaluated_by_names"] = _evaluators(ctx.conn, [t["id"]]).get(t["id"], [])
    t["can_edit"] = _can_grade(ctx.user, t)
    t["can_change_giver"] = _can_change_giver(ctx.user, t)
    if t["can_change_giver"]:
        t["givers"] = _givers(ctx.conn, t)
    for r in t["roster"]:
        r["criteria_scores"] = _parse(r["criteria_scores"])
    if t["group_wise"]:
        t["groups"] = batch_groups(ctx.conn, t["batch_id"])
        where = {m["id"]: g["id"] for g in t["groups"] for m in g["members"]}
        for r in t["roster"]:
            r["group_id"] = where.get(r["student_id"])
    return t


@router.put("/api/tasks/{task_id:int}")
def update_task(task_id: int, b: TaskUpdateIn, ctx: Ctx = Depends(require_roles(auth.TASK_CREATOR_ROLES))):
    """Edit the title, instructions or evaluation criteria (whoever may grade the task)."""
    c = ctx.conn
    t = _task_for(ctx, int(task_id))
    require(_can_grade(ctx.user, t), "Only the teacher who gave this activity, the batch mentor or a head can change it.")
    f = {}
    if given(b, "title"):
        if not (b.title or "").strip():
            raise ApiError(400, "Title is required.")
        f["title"] = b.title.strip()
    if given(b, "description"):
        f["description"] = b.description
    if given(b, "category"):
        f["category"] = _module_for(c, ctx.user, t["batch_id"], b.category)
    if given(b, "created_by"):
        new = _int(b.created_by)
        if new != t["created_by"]:
            require(_can_change_giver(ctx.user, t), "Only the batch mentor or a head can change who gave this activity.")
            ok = {g["id"] for g in _givers(c, t)}
            if new not in ok:
                raise ApiError(400, "Choose the batch's mentor or one of its teachers.")
            f["created_by"] = new
    evaluator = None
    if given(b, "evaluated_by"):
        evaluator = _int(b.evaluated_by)
        cur = {r["evaluated_by"] for r in rows(c, "SELECT DISTINCT evaluated_by FROM submissions WHERE task_id = ? AND score IS NOT NULL",
                                              (t["id"],))}
        if cur != {evaluator}:
            require(_can_change_giver(ctx.user, t), "Only the batch mentor or a head can change who evaluated this activity.")
            if not cur:
                raise ApiError(400, "Nobody has been evaluated yet.")
            if evaluator not in {g["id"] for g in _givers(c, t)} | cur:
                raise ApiError(400, "Choose the batch's mentor or one of its teachers.")
        else:
            evaluator = None
    if given(b, "criteria"):
        crit = _clean_criteria(b.criteria)
        old = t["criteria"] or []
        names = lambda cs: [(x["name"], x["max"]) for x in cs or []]
        if names(crit) != names(old):
            if row(c, "SELECT 1 x FROM submissions WHERE task_id = ? AND criteria_scores IS NOT NULL", (t["id"],)):
                raise ApiError(400, "Marks are already entered per criterion, so the criteria can't be changed.")
            total = sum(x["max"] for x in crit) if crit else t["max_score"]
            if total != t["max_score"] and row(c, "SELECT 1 x FROM submissions WHERE task_id = ? AND score IS NOT NULL", (t["id"],)):
                raise ApiError(400, f"Students are already graded out of {t['max_score']:g}, so the criteria must add up to {t['max_score']:g}.")
            f["criteria"] = json.dumps(crit) if crit else None
            f["max_score"] = total
    if given(b, "group_wise"):
        gw = 1 if b.group_wise in (True, 1, "1", "true", "on") else 0
        if gw != (t["group_wise"] or 0):
            if row(c, "SELECT 1 x FROM submissions WHERE task_id = ? AND score IS NOT NULL", (t["id"],)):
                raise ApiError(400, "Students are already graded, so the evaluation can't switch between individual and group.")
            if gw and not row(c, "SELECT 1 x FROM batch_groups WHERE batch_id = ?", (t["batch_id"],)):
                raise ApiError(400, "This batch has no groups yet. The batch mentor creates them under My batches → Groups.")
            f["group_wise"] = gw
    if f:
        c.execute("UPDATE tasks SET " + ", ".join(f"{k} = ?" for k in f) + " WHERE id = ?", (*f.values(), t["id"]))
    if evaluator:  # every mark of the activity is recorded as entered by them
        c.execute("UPDATE submissions SET evaluated_by = ? WHERE task_id = ? AND score IS NOT NULL", (evaluator, t["id"]))
    if f or evaluator:
        c.commit()
        bump_version()
    return {"ok": True}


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
    who = [ctx.user["id"]]
    if t["group_wise"]:  # one hand-in for the whole group: every member sees it
        g = group_of(ctx.conn, t["batch_id"], ctx.user["id"])
        if g:
            who = [m["id"] for m in g["members"]]
    now = _now()
    for sid in who:
        ctx.conn.execute("""INSERT INTO submissions(task_id, student_id, content, link, submitted_at)
                            VALUES (?,?,?,?,?) ON CONFLICT(task_id, student_id) DO UPDATE SET
                            content=excluded.content, link=excluded.link, submitted_at=excluded.submitted_at""",
                         (t["id"], sid, b.content, b.link, now))
    ctx.conn.commit()
    bump_version()
    late = bool(t["due_date"] and _now() > t["due_date"])
    return {"ok": True, "late": late}


# ---------------------------------------------------------------- mark as submitted (temporary)
# For work handed in before the app was in use: the batch's mentor (or a head) marks a student's assignment as
# submitted, so it can be graded. Self-contained (this block, MarkSubmittedIn, the can_mark_submitted flag and the
# button on the task page) so it can be removed once the old marks are in.
MARKED_SUBMITTED = "(Marked as submitted by the mentor)"


def _can_mark_submitted(c, user, t):
    if user["role"] in auth.HEAD_ROLES:
        return True
    b = row(c, "SELECT mentor_id FROM batches WHERE id = ?", (t["batch_id"],))
    return bool(b and b["mentor_id"] == user["id"])


@router.post("/api/tasks/{task_id:int}/mark-submitted")
def mark_submitted(task_id: int, b: MarkSubmittedIn, ctx: Ctx = Depends(signed_in)):
    """Mark a student's assignment as submitted (submitted=False undoes it, while it is ungraded)."""
    c = ctx.conn
    t = _task_for(ctx, int(task_id))
    require(_can_mark_submitted(c, ctx.user, t), "Only the batch mentor (or a head) can mark work as submitted.")
    if t["kind"] != "assignment":
        raise ApiError(400, "Class activities have nothing to submit.")
    ids = [_int(x) for x in (b.student_ids or [])] + ([_int(b.student_id)] if b.student_id else [])
    roster = {r["student_id"] for r in rows(c, "SELECT student_id FROM enrollments WHERE batch_id = ?", (t["batch_id"],))}
    require(ids and all(i in roster for i in ids), "Choose students of this batch.")
    n = 0
    for sid in dict.fromkeys(ids):
        n += _mark_one(c, t, sid, b.submitted is not False)
    c.commit()
    bump_version()
    return {"ok": True, "changed": n}


def _mark_one(c, t, sid, on):
    who = [sid]
    if t["group_wise"]:  # one hand-in for the whole group, as when a student submits
        g = group_of(c, t["batch_id"], sid)
        if g:
            who = [m["id"] for m in g["members"]]
    marks = ",".join("?" * len(who))
    subs = rows(c, f"SELECT * FROM submissions WHERE task_id = ? AND student_id IN ({marks})", (t["id"], *who))
    if not on:
        if any(x["score"] is not None for x in subs):
            raise ApiError(400, "It has been graded already; clear the marks first.")
        if any(x["submitted_at"] and x["content"] != MARKED_SUBMITTED for x in subs):
            raise ApiError(400, "The student submitted this themselves; it can't be undone here.")
        c.execute(f"DELETE FROM submissions WHERE task_id = ? AND student_id IN ({marks}) AND content = ?",
                  (t["id"], *who, MARKED_SUBMITTED))
        return 1
    n = 0
    when = t["due_date"] if t["due_date"] and _now() > t["due_date"] else _now()  # on time: the due date once passed
    for one in who:
        if any(x["student_id"] == one and x["submitted_at"] for x in subs):
            continue  # already submitted
        c.execute("""INSERT INTO submissions(task_id, student_id, content, submitted_at) VALUES (?,?,?,?)
                     ON CONFLICT(task_id, student_id) DO UPDATE SET content=excluded.content,
                     submitted_at=excluded.submitted_at""", (t["id"], one, MARKED_SUBMITTED, when))
        n += 1
    return n


@router.post("/api/tasks/{task_id:int}/evaluate")
def evaluate_task(task_id: int, b: EvaluateIn, ctx: Ctx = Depends(require_roles(auth.TASK_CREATOR_ROLES))):
    """Bulk grading. Works for both kinds:
    assignments -> grade submitted work; class activities -> record in-class scores
    for the whole roster at once (blank = absent = 0 once evaluated)."""
    t = _task_for(ctx, int(task_id))
    require(_can_grade(ctx.user, t), "Only the teacher who gave this activity, the batch mentor or a head can grade it.")
    roster = {r["student_id"] for r in rows(ctx.conn, "SELECT student_id FROM enrollments WHERE batch_id=?",
                                            (t["batch_id"],))}
    groups = {g["id"]: [m["id"] for m in g["members"]] for g in batch_groups(ctx.conn, t["batch_id"])} if t["group_wise"] else {}
    n = 0
    for g in b.grades:
        sid = g.student_id
        members = None
        if g.group_id is not None:
            if g.group_id not in groups:
                continue  # not a group-wise task, or not a group of this batch
            members = groups[g.group_id]
            if not members:
                continue
        elif sid not in roster:
            continue
        crit_marks = None
        if t["criteria"] and isinstance(g.criteria, list):
            vals = list(g.criteria) + [None] * (len(t["criteria"]) - len(g.criteria))
            blank = [v in (None, "") for v in vals[:len(t["criteria"])]]
            if all(blank):
                continue  # not graded
            if any(blank):
                raise ApiError(400, "Fill in every criterion for a student, or leave them all blank.")
            crit_marks = []
            for cr, v in zip(t["criteria"], vals):
                try:
                    m = float(v)
                except (TypeError, ValueError):
                    raise ApiError(400, f"{cr['name']}: enter a number.")
                if not 0 <= m <= cr["max"]:
                    raise ApiError(400, f"{cr['name']} must be between 0 and {cr['max']:g}.")
                crit_marks.append(m)
            score = sum(crit_marks)
        else:
            score = g.score
            if score in (None, ""):
                continue
        score = float(score)
        if not 0 <= score <= t["max_score"]:
            raise ApiError(400, f"Scores must be between 0 and {t['max_score']:g}.")
        who = members or [sid]
        if t["kind"] == "assignment":
            marks = ",".join("?" * len(who))
            if not row(ctx.conn, f"SELECT 1 x FROM submissions WHERE task_id=? AND student_id IN ({marks}) AND submitted_at IS NOT NULL",
                       (t["id"], *who)):
                continue  # cannot grade work that was never submitted (a group's work counts for every member)
        for one in who:
            ctx.conn.execute("""INSERT INTO submissions(task_id, student_id, score, feedback, evaluated_by, evaluated_at,
                                criteria_scores) VALUES (?,?,?,?,?,?,?) ON CONFLICT(task_id, student_id) DO UPDATE SET
                                score=excluded.score, feedback=excluded.feedback,
                                evaluated_by=excluded.evaluated_by, evaluated_at=excluded.evaluated_at,
                                criteria_scores=excluded.criteria_scores""",
                             (t["id"], one, score, g.feedback, ctx.user["id"], _now(),
                              json.dumps(crit_marks) if crit_marks is not None else None))
            n += 1
    ctx.conn.commit()
    bump_version()
    return {"ok": True, "evaluated": n}
