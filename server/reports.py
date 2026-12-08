"""The five live reports. Each function reads current data on every call
(score computations are cached until data changes), so reports are always
up to date and never need to be "generated"."""
import csv
import io
from datetime import datetime, timedelta

from . import clock
from . import module_scores
from .db import get_settings, row, rows
from .scoring import compute_all, leaderboard


def _cut(days=30):
    return (clock.now() - timedelta(days=days)).strftime("%Y-%m-%d")


def _in(ids):
    ids = list(ids) or [-1]
    return "(%s)" % ",".join(str(int(i)) for i in ids)


def _avg(vals):
    vals = [v for v in vals if v is not None]
    return round(sum(vals) / len(vals), 1) if vals else None


def _weeks_since(date_str):
    try:
        d = datetime.strptime(date_str[:10], "%Y-%m-%d")
    except (TypeError, ValueError):
        return None
    return max(1.0, (clock.now() - d).days / 7.0)


def _task_stats_by_batch(conn, batch_ids):
    cut = _cut()
    return {r["batch_id"]: r for r in rows(conn, f"""
        SELECT batch_id, COUNT(*) total,
               SUM(CASE WHEN kind='assignment' THEN 1 ELSE 0 END) assignments, SUM(CASE WHEN kind='class_activity' THEN 1 ELSE 0 END) class_activities,
               SUM(CASE WHEN assigned_on >= ? THEN 1 ELSE 0 END) last_30_days, MAX(assigned_on) last_activity
        FROM tasks WHERE batch_id IN {_in(batch_ids)} GROUP BY batch_id""", (cut,))}


def _pending_by_batch(conn, batch_ids):
    return {r["batch_id"]: r["n"] for r in rows(conn, f"""
        SELECT t.batch_id, COUNT(*) n FROM submissions s JOIN tasks t ON t.id = s.task_id
        WHERE s.submitted_at IS NOT NULL AND s.score IS NULL AND t.batch_id IN {_in(batch_ids)}
        GROUP BY t.batch_id""")}


def _students_by_batch(conn, batch_ids):
    out = {}
    for s in compute_all(conn).values():
        if s["batch_id"] in batch_ids:
            out.setdefault(s["batch_id"], []).append(s)
    return out


# ---------------------------------------------------------------- 1. mentor
def mentor_report(conn, allowed):
    st = get_settings(conn)
    batches = rows(conn, f"""SELECT b.*, d.name department_name FROM batches b
                             JOIN departments d ON d.id = b.department_id
                             WHERE b.mentor_id IS NOT NULL AND b.id IN {_in(allowed)}""")
    ids = {b["id"] for b in batches}
    tstats, pend, studs = (_task_stats_by_batch(conn, ids), _pending_by_batch(conn, ids),
                           _students_by_batch(conn, ids))
    self_made = {r["created_by"]: r["n"] for r in rows(conn, f"""
        SELECT created_by, COUNT(*) n FROM tasks WHERE batch_id IN {_in(ids)} GROUP BY created_by""")}
    mentors = {}
    people = {u["id"]: u for u in rows(conn, f"SELECT id, name, email, phone FROM users WHERE id IN "
                                             f"{_in(b['mentor_id'] for b in batches)}")}
    for b in batches:
        m = mentors.get(b["mentor_id"])
        if not m:
            u = people[b["mentor_id"]]
            m = mentors[b["mentor_id"]] = dict(u, batches=[], students=0, activities_total=0,
                                               assignments=0, class_activities=0, last_30_days=0,
                                               pending_evaluations=0, at_risk=0, _scores=[],
                                               _due=0, _sub=0, _weeks=0.0, last_activity=None,
                                               conducted_personally=self_made.get(b["mentor_id"], 0))
        t = tstats.get(b["id"], {})
        ss = studs.get(b["id"], [])
        m["batches"].append(dict(id=b["id"], name=b["name"], mode=b["mode"],
                                 department=b["department_name"], students=len(ss),
                                 activities=t.get("total", 0) or 0))
        m["students"] += len(ss)
        for k in ("assignments", "class_activities", "last_30_days"):
            m[k] += t.get(k, 0) or 0
        m["activities_total"] += t.get("total", 0) or 0
        m["pending_evaluations"] += pend.get(b["id"], 0)
        m["at_risk"] += sum(1 for s in ss if s["band"] == "at_risk")
        m["_scores"] += [s["composite"] for s in ss]
        m["_due"] += sum(s["assignments_due"] for s in ss)
        m["_sub"] += sum(s["submitted"] for s in ss)
        m["_weeks"] += _weeks_since(b["start_date"]) or 0
        la = t.get("last_activity")
        if la and (not m["last_activity"] or la > m["last_activity"]):
            m["last_activity"] = la
    out = []
    for m in mentors.values():
        m["avg_student_score"] = _avg(m.pop("_scores"))
        due, sub = m.pop("_due"), m.pop("_sub")
        m["submission_rate"] = round(100.0 * sub / due, 1) if due else None
        weeks = m.pop("_weeks")
        m["activities_per_week"] = round(m["activities_total"] / weeks, 2) if weeks else None
        m["batch_count"] = len(m["batches"])
        m["status"] = ("needs_attention" if (m["activities_per_week"] or 0) < 1 or
                       (m["avg_student_score"] or 0) < st["at_risk_below"] else "on_track")
        out.append(m)
    return sorted(out, key=lambda m: -m["activities_total"])


# ---------------------------------------------------------------- 2. faculty
def faculty_report(conn, allowed, dept_ids=()):
    """Faculty teaching in the allowed batches; with dept_ids, also that department's
    faculty who have no classes yet (so a department head sees all of their faculty)."""
    cut = _cut()
    in_dept = f"OR (u.role = 'faculty' AND u.department_id IN {_in(dept_ids)})" if dept_ids else ""
    fac = rows(conn, f"""SELECT DISTINCT u.id, u.name, u.email, u.role, d.name department_name
        FROM users u LEFT JOIN departments d ON d.id = u.department_id
        WHERE u.active = 1 AND (u.role = 'faculty'
           OR u.id IN (SELECT created_by FROM tasks WHERE batch_id IN {_in(allowed)}))
          AND (u.id IN (SELECT faculty_id FROM faculty_batches WHERE batch_id IN {_in(allowed)})
           OR u.id IN (SELECT created_by FROM tasks WHERE batch_id IN {_in(allowed)}) {in_dept})""")
    out = []
    if not fac:
        return out
    fids = _in(f["id"] for f in fac)
    # four grouped queries for everyone, instead of five queries per faculty member
    tstats = {r["created_by"]: r for r in rows(conn, f"""SELECT created_by, COUNT(*) total,
                SUM(CASE WHEN kind='assignment' THEN 1 ELSE 0 END) assignments, SUM(CASE WHEN kind='class_activity' THEN 1 ELSE 0 END) class_activities,
                SUM(CASE WHEN assigned_on >= ? THEN 1 ELSE 0 END) last_30_days, COUNT(DISTINCT batch_id) batches_covered,
                MAX(assigned_on) last_activity, MIN(assigned_on) first_activity
                FROM tasks WHERE created_by IN {fids} AND batch_id IN {_in(allowed)} GROUP BY created_by""", (cut,))}
    per_batch_all = {}
    for r in rows(conn, f"""SELECT t.created_by, b.name batch, b.mode, COUNT(*) activities
                FROM tasks t JOIN batches b ON b.id = t.batch_id
                WHERE t.created_by IN {fids} AND t.batch_id IN {_in(allowed)}
                GROUP BY t.created_by, b.id, b.name, b.mode ORDER BY activities DESC"""):
        per_batch_all.setdefault(r.pop("created_by"), []).append(r)
    evs = {r["created_by"]: r for r in rows(conn, f"""SELECT t.created_by,
                SUM(CASE WHEN s.score IS NOT NULL THEN 1 ELSE 0 END) evaluated,
                SUM(CASE WHEN s.submitted_at IS NOT NULL AND s.score IS NULL THEN 1 ELSE 0 END) pending_evaluations,
                AVG(CASE WHEN s.score IS NOT NULL THEN 100.0*s.score/t.max_score END) avg_score_given,
                AVG(CASE WHEN s.evaluated_at IS NOT NULL AND s.submitted_at IS NOT NULL
                    THEN (julianday(s.evaluated_at) - julianday(s.submitted_at)) * 24 END) turnaround
                FROM submissions s JOIN tasks t ON t.id = s.task_id
                WHERE t.created_by IN {fids} AND t.batch_id IN {_in(allowed)} GROUP BY t.created_by""")}
    subj_all = {}
    for r in rows(conn, f"""SELECT DISTINCT faculty_id, subject FROM faculty_batches
                WHERE faculty_id IN {fids} AND batch_id IN {_in(allowed)} ORDER BY subject"""):
        subj_all.setdefault(r["faculty_id"], []).append(r["subject"])
    empty = {"total": 0, "assignments": 0, "class_activities": 0, "last_30_days": 0, "batches_covered": 0,
             "last_activity": None, "first_activity": None}
    for f in fac:
        t = tstats.get(f["id"], empty)
        ev = evs.get(f["id"], {"evaluated": 0, "pending_evaluations": 0, "avg_score_given": None, "turnaround": None})
        per_batch = per_batch_all.get(f["id"], [])
        subjects = subj_all.get(f["id"], [])
        weeks = _weeks_since(t["first_activity"]) if t["first_activity"] else None
        out.append(dict(
            f, subjects=subjects, activities_total=t["total"] or 0,
            assignments=t["assignments"] or 0, class_activities=t["class_activities"] or 0,
            last_30_days=t["last_30_days"] or 0, batches_covered=t["batches_covered"] or 0,
            per_batch=per_batch, last_activity=t["last_activity"],
            activities_per_week=round((t["total"] or 0) / weeks, 2) if weeks else None,
            evaluations_done=ev["evaluated"] or 0, pending_evaluations=ev["pending_evaluations"] or 0,
            avg_score_given=round(ev["avg_score_given"], 1) if ev["avg_score_given"] else None,
            avg_turnaround_hours=round(ev["turnaround"], 1) if ev["turnaround"] else None,
        ))
    return sorted(out, key=lambda f: -f["activities_total"])


# ---------------------------------------------------------------- 3. student
STUDENT_COLS = ("id", "name", "roll_no", "batch_name", "mode", "department_name", "composite",
                "normalized", "activity_hour_pct", "module_pct", "module_evals", "attendance_pct",
                "assignment_pct", "class_activity_pct", "timeliness_pct",
                "completion_pct", "evaluated_tasks", "missed", "awaiting_evaluation",
                "open_tasks", "batch_rank", "department_rank", "overall_rank", "band",
                "trend", "eligible")


def student_report(conn, allowed, batch_id=None):
    out = [dict({k: s[k] for k in STUDENT_COLS}, batch_id=s["batch_id"])
           for s in compute_all(conn).values()
           if s["batch_id"] in allowed and (batch_id is None or s["batch_id"] == batch_id)]
    return sorted(out, key=lambda s: (s["batch_name"], -(s["composite"] or -1)))


# ---------------------------------------------------------------- attendance
ATTENDANCE_MIN_PCT = 90   # below this, attendance is shown in red
LATE_WARN_DAYS = 2        # this many late days in a row (most recent marked days) puts a warning on the profile


def attendance_summary(records):
    """Totals and % for attendance records (each with a "status"); leave days don't count against the student."""
    out = {k: sum(1 for r in records if r["status"] == k) for k in ("present", "late", "absent", "leave")}
    counted = out["present"] + out["late"] + out["absent"]
    out["days"] = len(records)
    out["pct"] = round(100.0 * (out["present"] + out["late"]) / counted, 1) if counted else None
    return out


def late_streak(records):
    """How many of the most recent marked days in a row were late (records: dicts with "day" and "status").
    Leave days are skipped; any other status ends the streak. Returns (count, those days newest first)."""
    days = []
    for r in sorted(records, key=lambda r: r["day"], reverse=True):
        if r["status"] == "leave":
            continue
        if r["status"] != "late":
            break
        days.append(r["day"])
    return len(days), days


def attendance_info(conn, student_id):
    recs = rows(conn, "SELECT day, status, check_in FROM attendance WHERE student_id = ? ORDER BY day DESC", (student_id,))
    n, days = late_streak(recs)
    return dict(attendance_summary(recs), late_streak=n, late_days=days, late_warning=n >= LATE_WARN_DAYS,
                min_pct=ATTENDANCE_MIN_PCT, low=(lambda p: p is not None and p < ATTENDANCE_MIN_PCT)(attendance_summary(recs)["pct"]))


def student_detail(conn, student_id):
    s = compute_all(conn).get(student_id)
    if not s:
        return None
    s = dict(s)
    s["mentor"] = row(conn, "SELECT name, email, phone FROM users WHERE id = ?", (s["mentor_id"],)) \
        if s.get("mentor_id") else None
    s["joined_on"] = (row(conn, "SELECT joined_on FROM enrollments WHERE student_id = ?", (student_id,)) or {}).get("joined_on")
    s["previous_batches"] = rows(conn, """SELECT batch_id, batch_name, roll_no, joined_on, left_on FROM enrollment_history
                                          WHERE student_id = ? ORDER BY left_on DESC, id DESC""", (student_id,))
    s["tasks"] = rows(conn, """
        SELECT v.task_id, v.title, v.kind, v.category, v.assigned_on, v.due_date, v.max_score,
               v.score, v.pct, v.submitted, v.on_time, v.closed, v.submitted_at,
               u.name AS given_by, sub.feedback, sub.link, sub.content
        FROM v_student_task v JOIN users u ON u.id = v.created_by
        LEFT JOIN submissions sub ON sub.id = v.submission_id
        WHERE v.student_id = ? ORDER BY v.assigned_on DESC""", (student_id,))
    for t in s["tasks"]:
        if t["kind"] == "assignment":
            t["status"] = ("evaluated" if t["score"] is not None else
                           "awaiting_evaluation" if t["submitted"] else
                           "missed" if t["closed"] else "pending")
        else:
            t["status"] = ("evaluated" if t["score"] is not None else
                           "absent" if t["closed"] else "not_yet_held")
        if t["pct"] is not None:
            t["pct"] = round(t["pct"], 1)
    s["batch_size"] = row(conn, "SELECT COUNT(*) n FROM enrollments WHERE batch_id = ?",
                          (s["batch_id"],))["n"]
    s["upcoming"] = rows(conn, """SELECT title, kind, start_at, end_at, location FROM events
        WHERE (batch_id = ? OR (batch_id IS NULL AND kind != 'meeting'
                                AND (department_id IS NULL OR department_id = ?)))
          AND start_at >= datetime('now','localtime') ORDER BY start_at LIMIT 5""",
                         (s["batch_id"], s["department_id"]))
    s["attendance"] = attendance_info(conn, student_id)
    s["module_ratings"] = module_ratings_info(conn, student_id)
    return s


def module_ratings_info(conn, student_id):
    """This student's module evaluations (1-5 per criterion), newest month first, with the average percentage."""
    recs = rows(conn, """SELECT r.batch_id, r.month, r.subject, r.score, r.engagement, r.activity, r.understanding, r.note, r.rated_at,
               u.name rated_by_name, b.name batch_name, COALESCE(me.activity_on, 0) activity_on
        FROM module_ratings r LEFT JOIN users u ON u.id = r.rated_by JOIN batches b ON b.id = r.batch_id
        LEFT JOIN module_evals me ON me.batch_id = r.batch_id AND me.month = r.month AND me.subject = r.subject
        WHERE r.student_id = ? ORDER BY r.month DESC, r.subject""", (student_id,))
    items = []
    for r in recs:
        x = module_scores.calc(r, bool(r["activity_on"]))
        if x["complete"]:
            items.append(dict(r, **x, activity_on=bool(r["activity_on"]), due=module_scores.month_end(r["month"]),
                              late=r["rated_at"] > module_scores.due_at(r["month"])))
    pcts = [x["pct"] for x in items]
    return {"items": items, "avg_pct": round(sum(pcts) / len(pcts)) if pcts else None}


# ---------------------------------------------------------------- 4. batch
def batch_report(conn, allowed):
    st = get_settings(conn)
    batches = rows(conn, f"""SELECT b.id, b.name, b.mode, b.start_date, b.end_date,
               d.name department_name, b.department_id, u.name mentor_name
        FROM batches b JOIN departments d ON d.id = b.department_id
        LEFT JOIN users u ON u.id = b.mentor_id WHERE b.id IN {_in(allowed)} ORDER BY b.name""")
    ids = {b["id"] for b in batches}
    tstats, pend, studs = (_task_stats_by_batch(conn, ids), _pending_by_batch(conn, ids),
                           _students_by_batch(conn, ids))
    out = []
    for b in batches:
        ss = studs.get(b["id"], [])
        t = tstats.get(b["id"], {})
        due = sum(s["assignments_due"] for s in ss)
        cats = {}
        for s in ss:
            for k, v in s["categories"].items():
                cats.setdefault(k, []).append(v)
        weeks = _weeks_since(b["start_date"])
        out.append(dict(
            b, students=len(ss), avg_score=_avg([s["composite"] for s in ss]),
            avg_activity_hour=_avg([s["activity_hour_pct"] for s in ss]),
            avg_modules=_avg([s["module_pct"] for s in ss]),
            avg_attendance=_avg([s.get("attendance_pct") for s in ss]),
            avg_assignment=_avg([s["assignment_pct"] for s in ss]),
            avg_class_activity=_avg([s["class_activity_pct"] for s in ss]),
            activities_total=t.get("total", 0) or 0, assignments=t.get("assignments", 0) or 0,
            class_activities=t.get("class_activities", 0) or 0,
            last_30_days=t.get("last_30_days", 0) or 0,
            activities_per_week=round((t.get("total", 0) or 0) / weeks, 2) if weeks else None,
            submission_rate=round(100.0 * sum(s["submitted"] for s in ss) / due, 1) if due else None,
            pending_evaluations=pend.get(b["id"], 0),
            at_risk=sum(1 for s in ss if s["band"] == "at_risk"),
            excellent=sum(1 for s in ss if s["band"] == "excellent"),
            category_avg={k: _avg(v) for k, v in cats.items()},
            top_students=leaderboard(conn, "batch", b["id"], limit=3, allowed_batches=allowed),
            at_risk_students=[dict(id=s["id"], name=s["name"], composite=s["composite"])
                              for s in sorted(ss, key=lambda s: s["composite"] or 0)
                              if s["band"] == "at_risk"][:5],
        ))
    return out


# ---------------------------------------------------------------- 5. department
def department_report(conn, allowed):
    batches = batch_report(conn, allowed)
    depts = {}
    for b in batches:
        d = depts.setdefault(b["department_id"], dict(
            id=b["department_id"], name=b["department_name"], batches=0, online_batches=0,
            offline_batches=0, students=0, activities_total=0, last_30_days=0,
            pending_evaluations=0, at_risk=0, _on=[], _off=[], _all=[], batch_ranking=[]))
        d["batches"] += 1
        d["online_batches" if b["mode"] == "online" else "offline_batches"] += 1
        for k in ("students", "activities_total", "last_30_days", "pending_evaluations", "at_risk"):
            d[k] += b[k] or 0
        d["batch_ranking"].append(dict(name=b["name"], mode=b["mode"], avg_score=b["avg_score"],
                                       activities=b["activities_total"]))
    scores = compute_all(conn)
    for s in scores.values():
        d = depts.get(s["department_id"])
        if d is None or s["batch_id"] not in allowed or s["composite"] is None:
            continue
        d["_all"].append(s["composite"])
        d["_on" if s["mode"] == "online" else "_off"].append(s["composite"])
    for d in depts.values():
        d["avg_score"] = _avg(d.pop("_all"))
        d["online_avg"] = _avg(d.pop("_on"))
        d["offline_avg"] = _avg(d.pop("_off"))
        d["batch_ranking"].sort(key=lambda b: -(b["avg_score"] or 0))
        d["best_batch"] = d["batch_ranking"][0]["name"] if d["batch_ranking"] else None
        d["faculty"] = row(conn, f"""SELECT COUNT(DISTINCT fb.faculty_id) n FROM faculty_batches fb
                           JOIN batches b ON b.id = fb.batch_id
                           WHERE b.department_id = ? AND b.id IN {_in(allowed)}""", (d["id"],))["n"]
        d["top_students"] = leaderboard(conn, "department", d["id"], limit=5, allowed_batches=allowed)
    return sorted(depts.values(), key=lambda d: d["name"])


# ---------------------------------------------------------------- CSV export
def to_csv(items):
    if not items:
        return ""
    flat = []
    for it in items:
        r = {}
        for k, v in it.items():
            if isinstance(v, (list, dict)):
                if k in ("batches", "per_batch", "top_students", "batch_ranking"):
                    r[k] = "; ".join(str(x.get("name") or x.get("batch") or "") for x in v)
                continue
            r[k] = v
        flat.append(r)
    cols = list(dict.fromkeys(k for r in flat for k in r))
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=cols)
    w.writeheader()
    w.writerows(flat)
    return buf.getvalue()
