"""Student performance scoring and "best student" rankings.

Scoring model (all weights live in the settings table and can be tuned):

  assignment %      weighted average of evaluated assignments.
                    A missed assignment (deadline passed, nothing submitted) = 0.
                    Submitted-but-not-yet-evaluated work is NOT counted, so a
                    student is never penalised for a faculty member's delay.
  class activity %  weighted average of in-class continuous evaluations.
                    Once an activity is evaluated, an absent student = 0.
  timeliness %      share of submitted assignments handed in before the deadline.

  Activity hour = weighted mean of the three above that have data.
  Modules %         average of the student's monthly module evaluations (engagement,
                    activity submission when turned on, understanding; 1-5 each).
  Attendance %      days present or late out of the days marked in the batch (leave days
                    don't count against the student).

  composite = w_modules * Modules + w_activity_hour * Activity hour + w_attendance * Attendance
              (re-normalised when a student has no data in a category yet).

Fair comparison across batches
  Batches get different tasks of different difficulty, so raw composite is
  only used to rank inside a batch. For department-wide and Skillage-wide
  rankings we use:

      normalized = w_absolute * composite + w_percentile * (percentile in own batch)

  so a student who tops a tough batch is not buried below a student in an
  easy one.

Eligibility for titles
  A student must have at least `min_closed_tasks` evaluated tasks and an
  assignment completion rate of at least `min_completion`, so a student who
  did one task and scored 10/10 cannot be "best student".
"""
import json
import threading
from datetime import timedelta
from threading import Lock

from . import clock
from . import db, module_scores
from .db import get_settings, rows

# bumped whenever the metrics change shape, so scores saved by an older release are recalculated
SCORING_VERSION = "3"

# Scores are computed per batch and cached per batch. A batch is recomputed only when its
# signature changes: its change counter (bumped by database triggers on tasks, submissions,
# enrollments, users, batches, departments), the settings counter, how many of its
# deadlines have passed, and the date (for the 30-day trend). On Postgres the per-batch
# results are also saved in batch_scores so every server instance reuses them.
_batch_cache = {}                     # batch_id -> (signature, [student metrics])
_all = {"key": None, "value": None}   # the assembled, ranked result for the current signatures
_cache_lock = Lock()


def _wavg(pairs):
    tw = sum(w for _, w in pairs)
    return sum(v * w for v, w in pairs) / tw if tw else None


def band(score, at_risk):
    if score is None:
        return "no_data"
    if score >= 85:
        return "excellent"
    if score >= 70:
        return "good"
    if score >= at_risk:
        return "average"
    return "at_risk"


def _signatures(conn):
    now = clock.now().strftime("%Y-%m-%d %H:%M:%S")
    ver = {r["batch_id"]: r["version"] for r in rows(conn, "SELECT batch_id, version FROM batch_state")}
    due = {r["batch_id"]: r["n"] for r in rows(
        conn, "SELECT batch_id, COUNT(*) n FROM tasks WHERE due_date IS NOT NULL AND due_date < ? GROUP BY batch_id", (now,))}
    g = ver.get(0, 0)
    return {r["id"]: f"v{SCORING_VERSION}:{ver.get(r['id'], 0)}:{g}:{due.get(r['id'], 0)}:{now[:10]}"
            for r in rows(conn, "SELECT id FROM batches")}


_local = threading.local()  # per-request memo: one signature check per request, not per call


def begin_request():
    """Called by the HTTP handler at the start of every request."""
    _local.memo = None


def compute_all(conn):
    """Return {student_id: metrics} with batch, department, Skillage and mode ranks."""
    hit = getattr(_local, "memo", None)
    if hit is not None and hit[0] is conn:
        return hit[1]
    value = _compute_all(conn)
    _local.memo = (conn, value)
    return value


def _compute_all(conn):
    sigs = _signatures(conn)
    key = tuple(sorted(sigs.items()))
    with _cache_lock:
        if _all["key"] == key:
            return _all["value"]
        stale = [b for b, s in sigs.items() if _batch_cache.get(b, (None,))[0] != s]
    pg = isinstance(conn, db.PgConn)
    if stale and pg:  # another instance may already have saved these batches
        for r in rows(conn, "SELECT batch_id, signature, data FROM batch_scores WHERE batch_id IN (%s)"
                      % ",".join(str(int(b)) for b in stale)):
            if r["signature"] == sigs.get(r["batch_id"]):
                with _cache_lock:
                    _batch_cache[r["batch_id"]] = (r["signature"], json.loads(r["data"]))
        stale = [b for b in stale if _batch_cache.get(b, (None,))[0] != sigs[b]]
    if stale:
        st = get_settings(conn)
        fresh = {b: _compute_batch(conn, b, st) for b in stale}
        with _cache_lock:
            for b, data in fresh.items():
                _batch_cache[b] = (sigs[b], data)
        if pg:
            _save(fresh, sigs)
    with _cache_lock:
        for b in [b for b in _batch_cache if b not in sigs]:  # deleted batches
            del _batch_cache[b]
        m = {s["id"]: dict(s) for b in sigs for s in _batch_cache[b][1]}
    elig = [s for s in m.values() if s["eligible"]]
    _assign_rank(elig, lambda s: s["department_id"], "department_rank", by="normalized")
    _assign_rank(elig, lambda s: 0, "overall_rank", by="normalized")
    _assign_rank(elig, lambda s: s["mode"], "mode_rank", by="normalized")
    for s in m.values():
        for k in ("department_rank", "overall_rank", "mode_rank"):
            s.setdefault(k, None)
    with _cache_lock:
        _all["key"], _all["value"] = key, m
    return m


def _save(fresh, sigs):
    """Share freshly computed batches with other instances (separate connection, best effort)."""
    try:
        c = db.PgConn(db.database_url())
        try:
            c._c.cursor().executemany(
                """INSERT INTO batch_scores(batch_id, signature, data) VALUES (%s, %s, %s)
                   ON CONFLICT (batch_id) DO UPDATE SET signature = EXCLUDED.signature, data = EXCLUDED.data""",
                [(b, sigs[b], json.dumps(d)) for b, d in fresh.items()])
            c.commit()
        finally:
            c.close()
    except Exception:
        pass  # the in-memory copy still works; the next instance just recomputes


def invalidate():
    with _cache_lock:
        _batch_cache.clear()
        _all["key"] = None
    _local.memo = None


def _task_rows(conn, batch_id):
    """One row per (task, student enrolled when it was set): the same facts as the v_student_task view
    (see db.py), worked out here because this runs for thousands of rows. The view re-checks "has any
    student been graded?" on every row; here it is one query per batch, and only the needed columns
    are read, as plain tuples."""
    graded = {r[0] for r in db.tuples(conn, """SELECT DISTINCT s.task_id FROM submissions s JOIN tasks t ON t.id = s.task_id
                                               WHERE t.batch_id = ? AND s.score IS NOT NULL""", (batch_id,))}
    now = clock.stamp()
    for tid, kind, category, weight, mx, assigned_on, due, sid, sub_at, score in db.tuples(conn, """
            SELECT t.id, t.kind, t.category, t.weight, t.max_score, t.assigned_on, t.due_date,
                   e.student_id, s.submitted_at, s.score
            FROM tasks t
            JOIN enrollments e ON e.batch_id = t.batch_id
                              AND (e.joined_on IS NULL OR e.joined_on <= substr(t.assigned_on, 1, 10))
            LEFT JOIN submissions s ON s.task_id = t.id AND s.student_id = e.student_id
            WHERE t.batch_id = ?""", (batch_id,)):
        submitted = 1 if sub_at is not None else 0
        on_time = 1 if submitted and (due is None or sub_at <= due) else 0
        pct = 100.0 * score / mx if score is not None else None
        if kind == "assignment":
            closed = 1 if due is not None and due < now else 0
        else:
            closed = 1 if tid in graded else 0
        yield sid, kind, category, weight, assigned_on, submitted, on_time, pct, closed


def _compute_batch(conn, batch_id, st):
    """Metrics for one batch, including percentile, normalized score and batch rank."""
    students = rows(conn, """
        SELECT u.id, u.name, u.email, u.phone, e.roll_no, e.batch_id, b.name AS batch_name,
               b.mode, b.department_id, d.name AS department_name, b.mentor_id
        FROM users u
        JOIN enrollments e ON e.student_id = u.id
        JOIN batches b ON b.id = e.batch_id
        JOIN departments d ON d.id = b.department_id
        WHERE u.role = 'student' AND u.active = 1 AND e.batch_id = ?""", (batch_id,))
    if not students:
        return []
    recent_cut = (clock.now() - timedelta(days=30)).strftime("%Y-%m-%d")

    m = {}
    for s in students:
        m[s["id"]] = dict(s, _a=[], _c=[], _m=[], _recent=[], _older=[], _cat={},
                          assignments_due=0, submitted=0, on_time=0,
                          missed=0, awaiting_evaluation=0, open_tasks=0,
                          class_activities=0, absent=0)

    for sid, kind, category, weight, assigned_on, submitted, on_time, pct, closed in _task_rows(conn, batch_id):
        s = m.get(sid)
        if s is None:
            continue
        counted = None
        if kind == "assignment":
            if closed or submitted:
                s["assignments_due"] += 1
                s["submitted"] += submitted
                s["on_time"] += on_time
            if pct is not None:
                counted = pct
            elif closed and not submitted:
                counted = 0.0
                s["missed"] += 1
            elif submitted:
                s["awaiting_evaluation"] += 1
            else:
                s["open_tasks"] += 1
            if counted is not None:
                s["_a"].append((counted, weight))
        else:
            if closed:
                counted = pct if pct is not None else 0.0
                s["class_activities"] += 1
                if pct is None:
                    s["absent"] += 1
                s["_c"].append((counted, weight))
        if counted is not None:
            (s["_recent"] if (assigned_on or "")[:10] >= recent_cut else s["_older"]).append((counted, weight))
            s["_cat"].setdefault(category or "General", []).append((counted, weight))

    # Modules: each complete module evaluation as a percentage
    for r in rows(conn, """SELECT r.student_id, r.score, r.engagement, r.activity, r.understanding,
                                  COALESCE(me.activity_on, 0) activity_on FROM module_ratings r
                           LEFT JOIN module_evals me ON me.batch_id = r.batch_id AND me.month = r.month AND me.subject = r.subject
                           WHERE r.batch_id = ?""", (batch_id,)):
        s = m.get(r["student_id"])
        x = module_scores.calc(r, bool(r["activity_on"])) if s is not None else None
        if x and x["complete"]:
            s["_m"].append(x["pct"])

    # Attendance: days present or late out of the days marked (leave doesn't count)
    att = {}
    for r in rows(conn, """SELECT student_id, status, COUNT(*) n FROM attendance WHERE batch_id = ?
                           GROUP BY student_id, status""", (batch_id,)):
        att.setdefault(r["student_id"], {})[r["status"]] = r["n"]

    wa, wc, wt = st["w_assignment"], st["w_class_activity"], st["w_timeliness"]
    wh, wm, wat = st.get("w_activity_hour", 0.5), st.get("w_modules", 0.5), st.get("w_attendance", 0.5)
    for s in m.values():
        a = _wavg(s["_a"])
        c = _wavg(s["_c"])
        t = (100.0 * s["on_time"] / s["submitted"]) if s["submitted"] else None
        comps = [(v, w) for v, w in ((a, wa), (c, wc), (t, wt)) if v is not None]
        hour = _wavg(comps) if comps else None
        mods = (sum(s["_m"]) / len(s["_m"])) if s["_m"] else None
        ad = att.get(s["id"], {})
        here, counted = ad.get("present", 0) + ad.get("late", 0), ad.get("present", 0) + ad.get("late", 0) + ad.get("absent", 0)
        attp = 100.0 * here / counted if counted else None
        cat = [(v, w) for v, w in ((hour, wh), (mods, wm), (attp, wat)) if v is not None]
        comp = _wavg(cat) if cat else None
        completion = (s["submitted"] / s["assignments_due"]) if s["assignments_due"] else None
        evaluated = len(s["_a"]) + len(s["_c"]) + len(s["_m"])
        recent, older = _wavg(s["_recent"]), _wavg(s["_older"])
        cats = {k: round(_wavg(v), 1) for k, v in s["_cat"].items()}
        s.update(
            assignment_pct=_r(a), class_activity_pct=_r(c), timeliness_pct=_r(t),
            activity_hour_pct=_r(hour), module_pct=_r(mods), module_evals=len(s["_m"]),
            attendance_pct=_r(attp), attendance_days=counted,
            composite=_r(comp),
            completion_pct=_r(completion * 100 if completion is not None else None),
            evaluated_tasks=evaluated,
            eligible=bool(comp is not None and evaluated >= st["min_closed_tasks"]
                          and (completion is None or completion >= st["min_completion"])),
            trend=(_r(recent - older) if len(s["_recent"]) >= 3 and len(s["_older"]) >= 3 else None),
            categories=cats,
            strengths=[k for k, v in sorted(cats.items(), key=lambda x: -x[1])[:2] if v >= 70],
            weaknesses=[k for k, v in sorted(cats.items(), key=lambda x: x[1])[:2] if v < 60],
            band=band(comp, st["at_risk_below"]),
        )
        for k in ("_a", "_c", "_m", "_recent", "_older", "_cat"):
            s.pop(k)

    # Percentile inside batch, then normalized score for cross-batch ranking.
    by_batch = {}
    for s in m.values():
        by_batch.setdefault(s["batch_id"], []).append(s)
    for group in by_batch.values():
        scored = sorted([s for s in group if s["composite"] is not None], key=_sort_key)
        n = len(scored)
        for i, s in enumerate(scored):
            s["batch_percentile"] = round(100.0 * (n - 1 - i) / (n - 1), 1) if n > 1 else 100.0
            s["normalized"] = round(st["w_absolute"] * s["composite"]
                                    + st["w_percentile"] * s["batch_percentile"], 2)
        for s in group:
            s.setdefault("batch_percentile", None)
            s.setdefault("normalized", None)

    # Rank inside the batch (eligible students only); cross-batch ranks are added in compute_all.
    elig = [s for s in m.values() if s["eligible"]]
    _assign_rank(elig, lambda s: s["batch_id"], "batch_rank", by="composite")
    for s in m.values():
        s.setdefault("batch_rank", None)
    return list(m.values())


def _r(v, d=1):
    return round(v, d) if v is not None else None


def _sort_key(s, by="composite"):
    return (-(s[by] or 0), -(s["class_activity_pct"] or 0), -(s["timeliness_pct"] or 0), s["name"])


def _assign_rank(students, group_fn, field, by):
    groups = {}
    for s in students:
        groups.setdefault(group_fn(s), []).append(s)
    for g in groups.values():
        g.sort(key=lambda s: _sort_key(s, by))
        for i, s in enumerate(g, 1):
            s[field] = i


def leaderboard(conn, scope="skillage", scope_id=None, mode=None, limit=10,
                allowed_batches=None, eligible_only=True):
    """scope: 'skillage' | 'department' | 'batch'. mode: 'online'|'offline'|None."""
    data = compute_all(conn).values()
    out = []
    for s in data:
        if allowed_batches is not None and s["batch_id"] not in allowed_batches:
            continue
        if eligible_only and not s["eligible"]:
            continue
        if s["composite"] is None:
            continue
        if scope == "department" and s["department_id"] != scope_id:
            continue
        if scope == "batch" and s["batch_id"] != scope_id:
            continue
        if mode and s["mode"] != mode:
            continue
        out.append(s)
    by = "composite" if scope == "batch" else "normalized"
    out.sort(key=lambda s: _sort_key(s, by))
    res = []
    for i, s in enumerate(out[: int(limit)], 1):
        res.append(dict(position=i, score=s[by], **{k: s[k] for k in (
            "id", "name", "roll_no", "batch_id", "batch_name", "mode", "department_id",
            "department_name", "composite", "normalized", "activity_hour_pct", "module_pct", "attendance_pct", "assignment_pct",
            "class_activity_pct", "timeliness_pct", "evaluated_tasks", "trend")}))
    return res


def best_students(conn, allowed_batches=None):
    """Champion per batch, per department and for the whole institute
    (overall plus separate online / offline champions)."""
    data = [s for s in compute_all(conn).values()
            if s["eligible"] and (allowed_batches is None or s["batch_id"] in allowed_batches)]

    def top(items, by):
        items = sorted(items, key=lambda s: _sort_key(s, by))
        return _brief(items[0], by) if items else None

    batches, depts = {}, {}
    for s in data:
        batches.setdefault((s["batch_id"], s["batch_name"], s["mode"]), []).append(s)
        depts.setdefault((s["department_id"], s["department_name"]), []).append(s)
    return {
        "skillage": top(data, "normalized"),
        "online": top([s for s in data if s["mode"] == "online"], "normalized"),
        "offline": top([s for s in data if s["mode"] == "offline"], "normalized"),
        "departments": sorted(
            [dict(department_id=k[0], department_name=k[1], student=top(v, "normalized"))
             for k, v in depts.items()], key=lambda x: x["department_name"]),
        "batches": sorted(
            [dict(batch_id=k[0], batch_name=k[1], mode=k[2], student=top(v, "composite"))
             for k, v in batches.items()], key=lambda x: x["batch_name"]),
    }


def _brief(s, by):
    out = {k: s[k] for k in ("id", "name", "roll_no", "batch_name", "department_name",
                             "mode", "composite", "normalized", "activity_hour_pct", "module_pct", "attendance_pct")}
    out["score"] = s[by]
    return out
