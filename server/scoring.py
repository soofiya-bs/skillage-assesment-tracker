"""Student performance scoring and "best student" rankings.

Scoring model (all weights live in the settings table and can be tuned):

  assignment %      weighted average of evaluated assignments.
                    A missed assignment (deadline passed, nothing submitted) = 0.
                    Submitted-but-not-yet-evaluated work is NOT counted, so a
                    student is never penalised for a faculty member's delay.
  class activity %  weighted average of in-class continuous evaluations.
                    Once an activity is evaluated, an absent student = 0.
  timeliness %      share of submitted assignments handed in before the deadline.

  composite = weighted mean of the components that have data.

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
from datetime import datetime, timedelta
from threading import Lock

from .db import data_version, get_settings, rows

_cache = {"key": None, "value": None}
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


def compute_all(conn):
    """Return {student_id: metrics}. Cached until data changes (or hourly,
    because deadlines passing changes results)."""
    key = (data_version(conn), datetime.now().strftime("%Y-%m-%d %H"))
    with _cache_lock:
        if _cache["key"] == key:
            return _cache["value"]
    value = _compute(conn)
    with _cache_lock:
        _cache["key"], _cache["value"] = key, value
    return value


def invalidate():
    with _cache_lock:
        _cache["key"] = None


def _compute(conn):
    st = get_settings(conn)
    students = rows(conn, """
        SELECT u.id, u.name, u.email, u.phone, e.roll_no, e.batch_id, b.name AS batch_name,
               b.mode, b.department_id, d.name AS department_name, b.mentor_id
        FROM users u
        JOIN enrollments e ON e.student_id = u.id
        JOIN batches b ON b.id = e.batch_id
        JOIN departments d ON d.id = b.department_id
        WHERE u.role = 'student' AND u.active = 1""")
    recent_cut = (datetime.now() - timedelta(days=30)).strftime("%Y-%m-%d")

    m = {}
    for s in students:
        m[s["id"]] = dict(s, _a=[], _c=[], _recent=[], _older=[], _cat={},
                          assignments_due=0, submitted=0, on_time=0,
                          missed=0, awaiting_evaluation=0, open_tasks=0,
                          class_activities=0, absent=0)

    for r in rows(conn, "SELECT * FROM v_student_task"):
        s = m.get(r["student_id"])
        if s is None:
            continue
        counted = None
        if r["kind"] == "assignment":
            if r["closed"] or r["submitted"]:
                s["assignments_due"] += 1
                s["submitted"] += r["submitted"]
                s["on_time"] += r["on_time"]
            if r["pct"] is not None:
                counted = r["pct"]
            elif r["closed"] and not r["submitted"]:
                counted = 0.0
                s["missed"] += 1
            elif r["submitted"]:
                s["awaiting_evaluation"] += 1
            else:
                s["open_tasks"] += 1
            if counted is not None:
                s["_a"].append((counted, r["weight"]))
        else:
            if r["closed"]:
                counted = r["pct"] if r["pct"] is not None else 0.0
                s["class_activities"] += 1
                if r["pct"] is None:
                    s["absent"] += 1
                s["_c"].append((counted, r["weight"]))
        if counted is not None:
            (s["_recent"] if (r["assigned_on"] or "")[:10] >= recent_cut else s["_older"]).append(
                (counted, r["weight"]))
            cat = r["category"] or "General"
            s["_cat"].setdefault(cat, []).append((counted, r["weight"]))

    wa, wc, wt = st["w_assignment"], st["w_class_activity"], st["w_timeliness"]
    for s in m.values():
        a = _wavg(s["_a"])
        c = _wavg(s["_c"])
        t = (100.0 * s["on_time"] / s["submitted"]) if s["submitted"] else None
        comps = [(v, w) for v, w in ((a, wa), (c, wc), (t, wt)) if v is not None]
        comp = _wavg(comps) if comps else None
        completion = (s["submitted"] / s["assignments_due"]) if s["assignments_due"] else None
        evaluated = len(s["_a"]) + len(s["_c"])
        recent, older = _wavg(s["_recent"]), _wavg(s["_older"])
        cats = {k: round(_wavg(v), 1) for k, v in s["_cat"].items()}
        s.update(
            assignment_pct=_r(a), class_activity_pct=_r(c), timeliness_pct=_r(t),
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
        for k in ("_a", "_c", "_recent", "_older", "_cat"):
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

    # Ranks (eligible students only).
    elig = [s for s in m.values() if s["eligible"]]
    _assign_rank(elig, lambda s: s["batch_id"], "batch_rank", by="composite")
    _assign_rank(elig, lambda s: s["department_id"], "department_rank", by="normalized")
    _assign_rank(elig, lambda s: 0, "overall_rank", by="normalized")
    _assign_rank(elig, lambda s: s["mode"], "mode_rank", by="normalized")
    for s in m.values():
        for k in ("batch_rank", "department_rank", "overall_rank", "mode_rank"):
            s.setdefault(k, None)
    return m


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
            "department_name", "composite", "normalized", "assignment_pct",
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
                             "mode", "composite", "normalized")}
    out["score"] = s[by]
    return out
