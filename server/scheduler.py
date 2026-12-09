"""Timetable, meetings and conflict detection.

- check_conflicts(): an event clashes if the same host (faculty/mentor) or the
  same batch is already booked in an overlapping time window.
- generate_timetable(): builds a clash-free weekly timetable for a batch from
  "subject x faculty x sessions per week" requirements. It respects every
  faculty member's existing bookings across ALL batches (so a faculty member
  teaching an online and an offline batch is never double-booked), spreads a
  subject across different days, and uses backtracking when greedy placement
  gets stuck. A batch whose timing has a day plan (Settings) uses that day's
  class times, and gets the plan's activity hours too.
- Day plans: "Mon-Thu 13:30-16:00 class, 16:00-16:30 activity; Fri 14:00-16:30 class".
- create_event() books one session, or a repeating series ({"days": [0..6], "until": "YYYY-MM-DD"}):
  the chosen date and then every chosen weekday up to the end date, all checked for clashes first
  and saved together.
"""
import re
from datetime import datetime, timedelta

from .db import bump_version, row, rows

DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
KINDS = ("class", "activity", "meeting", "exam", "event")
MAX_REPEATS = 120  # sessions one repeating booking may create
REPEAT_SPAN_DAYS = 366
ACTIVITY_TITLE = "Activity hour"


def _hhmm(t):
    m = re.fullmatch(r"(\d{1,2})[:.](\d{2})", t.strip())
    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
        return None
    return f"{int(m.group(1)):02d}:{m.group(2)}"


def _days(text):
    out = set()
    for part in text.split(","):
        ends = [x.strip()[:3].title() for x in part.split("-")]
        if not all(e in DAY_NAMES for e in ends) or len(ends) > 2:
            return None
        a, b = DAY_NAMES.index(ends[0]), DAY_NAMES.index(ends[-1])
        out |= set(range(a, b + 1)) if a <= b else {a, b}
    return out


def parse_day_plan(text):
    """"Mon-Thu 13:30-16:00 class, 16:00-16:30 activity; Fri 14:00-16:30 class" ->
    {0: [{"start": "13:30", "end": "16:00", "kind": "class"}, ...], ..., 4: [...]}.
    A part without days applies to every day; unreadable pieces are skipped."""
    plan = {}
    for part in str(text or "").split(";"):
        part = part.strip()
        if not part:
            continue
        head, _, rest = part.partition(" ")
        days = _days(head) if re.match(r"[A-Za-z]", head) else None
        if days is None:
            days, rest = set(range(7)), part
        for item in rest.split(","):
            m = re.fullmatch(r"\s*([\d:.]+)\s*-\s*([\d:.]+)\s*([A-Za-z ]*)", item)
            if not m:
                continue
            a, b = _hhmm(m.group(1)), _hhmm(m.group(2))
            kind = "activity" if m.group(3).strip().lower().startswith("activ") else "class"
            if a and b and b > a:
                for d in days:
                    plan.setdefault(d, []).append({"start": a, "end": b, "kind": kind})
    for d in plan:
        plan[d].sort(key=lambda x: x["start"])
    return plan


def day_plan_for(conn, batch):
    """The batch timing's day plan from Settings ({} when it has none)."""
    r = row(conn, "SELECT value FROM settings WHERE key = ?", (f"day_plan_{batch.get('timing') or 'full_day'}",))
    return parse_day_plan(r["value"] if r else "")


def _overlaps(a_start, a_end, b_start, b_end):
    return a_start < b_end and a_end > b_start


def check_conflicts(conn, start_at, end_at, batch_id=None, host_id=None, exclude_id=None):
    if not (batch_id or host_id):
        return []
    clauses, params = [], [end_at, start_at]
    if host_id:
        clauses.append("e.host_id = ?")
        params.append(host_id)
    if batch_id:
        clauses.append("e.batch_id = ?")
        params.append(batch_id)
    q = f"""SELECT e.id, e.title, e.kind, e.start_at, e.end_at, e.batch_id, e.host_id,
                   b.name batch_name, u.name host_name
            FROM events e LEFT JOIN batches b ON b.id = e.batch_id
            LEFT JOIN users u ON u.id = e.host_id
            WHERE e.start_at < ? AND e.end_at > ? AND ({' OR '.join(clauses)})"""
    if exclude_id:
        q += " AND e.id != ?"
        params.append(exclude_id)
    out = rows(conn, q, params)
    for c in out:
        reasons = []
        # IDs may arrive as text from the form; compare them as strings
        if host_id and str(c["host_id"]) == str(host_id):
            reasons.append(f"{c['host_name']} is already booked")
        if batch_id and str(c["batch_id"]) == str(batch_id):
            reasons.append(f"{c['batch_name']} already has a session")
        c["reason"] = " and ".join(reasons)
    return out


def create_event(conn, data, user, force=False):
    required = ("title", "kind", "start_at", "end_at")
    missing = [k for k in required if not data.get(k)]
    if missing:
        raise ValueError("Missing: " + ", ".join(missing))
    if data["kind"] not in KINDS:
        raise ValueError("Choose a type: class, activity hour, meeting, exam or event.")
    start, end = _norm(data["start_at"]), _norm(data["end_at"])
    if end <= start:
        raise ValueError("End time must be after start time.")
    mode = str(data.get("mode") or "").strip().lower() or None
    if mode not in (None, "online", "offline"):
        raise ValueError("Choose online or offline.")
    location = str(data.get("location") or "").strip() or None
    if location and len(location) > 200:
        raise ValueError("Keep the location under 200 characters.")
    batch_id = data.get("batch_id") or None
    host_id = data.get("host_id") or None
    times = _occurrences(start, end, data.get("repeat"))
    conflicts = [c for s_, e_ in times for c in check_conflicts(conn, s_, e_, batch_id, host_id)]
    if conflicts and not force:
        return {"created": False, "conflicts": conflicts, "count": len(times)}
    if not mode and batch_id:
        mode = row(conn, "SELECT mode FROM batches WHERE id = ?", (batch_id,))["mode"]
    subject = (str(data.get("subject") or "").strip() or None) if batch_id and data["kind"] == "class" else None
    extra = 1 if data.get("extra") and batch_id and data["kind"] in ("class", "activity") else 0
    ids = []
    for s_, e_ in times:
        cur = conn.execute("""INSERT INTO events(title, kind, start_at, end_at, batch_id, department_id,
                              host_id, mode, location, notes, created_by, subject, extra)
                              VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                           (data["title"], data["kind"], s_, e_, batch_id,
                            data.get("department_id") or None, host_id, mode,
                            location, data.get("notes"), user["id"], subject, extra))
        ids.append(cur.lastrowid)
    conn.commit()
    bump_version()
    return {"created": True, "id": ids[0], "ids": ids, "count": len(ids), "conflicts": conflicts}


def _occurrences(start, end, repeat):
    """The (start, end) of every session: just this one, or the repeating series - the first date, then
    each chosen weekday (0 = Monday) up to and including `until`, at the same times."""
    if not repeat:
        return [(start, end)]
    if not isinstance(repeat, dict):
        raise ValueError("Choose the days to repeat on.")
    try:
        days = {int(x) for x in repeat.get("days") or []}
    except (TypeError, ValueError):
        days = set()
    if not days or not days <= set(range(7)):
        raise ValueError("Choose the days to repeat on.")
    try:
        until = datetime.strptime(str(repeat.get("until") or ""), "%Y-%m-%d").date()
    except ValueError:
        raise ValueError("Choose the date to repeat until.")
    first, last = datetime.fromisoformat(start), datetime.fromisoformat(end)
    if until < first.date():
        raise ValueError("The repeat end date is before the first session.")
    if (until - first.date()).days > REPEAT_SPAN_DAYS:
        raise ValueError("Repeat for at most a year at a time.")
    out, day = [], first
    while day.date() <= until:
        if day == first or day.weekday() in days:
            out.append((day.strftime("%Y-%m-%d %H:%M:%S"), (day + (last - first)).strftime("%Y-%m-%d %H:%M:%S")))
        day += timedelta(days=1)
    if len(out) > MAX_REPEATS:
        raise ValueError(f"That would book {len(out)} sessions; repeat at most {MAX_REPEATS} at a time.")
    return out


def _norm(ts):
    ts = ts.replace("T", " ")
    return ts if len(ts) > 16 else ts + ":00"


def list_events(conn, start, end, batch_ids=None, user=None):
    q = """SELECT e.*, b.name batch_name, u.name host_name, d.name department_name
           FROM events e LEFT JOIN batches b ON b.id = e.batch_id
           LEFT JOIN users u ON u.id = e.host_id
           LEFT JOIN departments d ON d.id = e.department_id
           WHERE e.start_at < ? AND e.end_at > ?"""
    params = [end, start]
    if batch_ids is not None:
        ids = ",".join(str(int(i)) for i in batch_ids) or "-1"
        cond = f"e.batch_id IN ({ids})"
        if user:
            cond += " OR e.host_id = %d OR e.created_by = %d" % (user["id"], user["id"])
            if user.get("department_id"):
                cond += " OR (e.batch_id IS NULL AND e.department_id = %d%s)" % (
                    user["department_id"], " AND e.kind != 'meeting'" if user["role"] == "student" else "")
        cond += " OR (e.batch_id IS NULL AND e.department_id IS NULL"
        cond += " AND e.kind != 'meeting')" if user and user["role"] == "student" else ")"
        q += f" AND ({cond})"
    return rows(conn, q + " ORDER BY e.start_at", params)


def generate_timetable(conn, batch_id, week_start, days, slots, requirements, commit=False, user=None,
                       use_day_plan=False, activity_hours=True):
    """
    week_start   'YYYY-MM-DD' (any date; snapped to that week's Monday)
    days         list of weekday ints, Mon=0 ... Sat=5
    slots        ["09:30-11:00", "11:15-12:45", ...] (every day; ignored when the day plan is used)
    requirements [{"subject": "Python", "faculty_id": 7, "sessions": 3}, ...]
    use_day_plan take each day's class times from the batch timing's day plan, and add its activity hours
                 (hosted by that day's class teacher) when activity_hours is on
    """
    batch = row(conn, "SELECT * FROM batches WHERE id = ?", (batch_id,))
    if not batch:
        raise ValueError("Unknown batch")
    ws = datetime.strptime(week_start[:10], "%Y-%m-%d")
    ws -= timedelta(days=ws.weekday())
    plan_days = day_plan_for(conn, batch) if use_day_plan else {}
    if use_day_plan and not plan_days:
        raise ValueError("This batch's timing has no day plan. Set one in Settings, or type the time slots.")
    cells, activities = [], []
    for d in sorted(set(int(x) for x in days)):
        date = (ws + timedelta(days=d)).strftime("%Y-%m-%d")
        if use_day_plan:
            day_slots = [(x["start"], x["end"]) for x in plan_days.get(d, []) if x["kind"] == "class"]
            activities += [dict(day=d, date=date, start=f"{date} {x['start']}:00", end=f"{date} {x['end']}:00",
                                slot=f"{x['start']}-{x['end']}")
                           for x in plan_days.get(d, []) if x["kind"] == "activity"] if activity_hours else []
        else:
            day_slots = [tuple(x.strip() for x in s.split("-")) for s in slots]
        for a, b in day_slots:
            cells.append(dict(day=d, date=date, slot=f"{a}-{b}", start=f"{date} {a}:00", end=f"{date} {b}:00"))
    if not cells:
        raise ValueError("No days/slots given." if not use_day_plan else "The day plan has no classes on the chosen days.")

    week_end = (ws + timedelta(days=7)).strftime("%Y-%m-%d")
    existing = rows(conn, """SELECT start_at, end_at, host_id, batch_id FROM events
                             WHERE start_at < ? AND end_at > ?""", (week_end, ws.strftime("%Y-%m-%d")))

    sessions = []
    names = {}
    for r in requirements:
        fid = int(r["faculty_id"])
        if fid not in names:
            u = row(conn, "SELECT name FROM users WHERE id = ?", (fid,))
            if not u:
                raise ValueError(f"Unknown faculty id {fid}")
            names[fid] = u["name"]
        for _ in range(int(r.get("sessions", 1))):
            sessions.append(dict(subject=r["subject"].strip(), faculty_id=fid))

    n_days = len(set(c["day"] for c in cells))

    def free_for(cell, sess, placed):
        for e in existing:
            if _overlaps(cell["start"], cell["end"], e["start_at"], e["end_at"]):
                if e["batch_id"] == batch_id or e["host_id"] == sess["faculty_id"]:
                    return False
        for p in placed:
            if p["cell"] is cell:
                return False
            if p["faculty_id"] == sess["faculty_id"] and _overlaps(
                    cell["start"], cell["end"], p["cell"]["start"], p["cell"]["end"]):
                return False
        same_day = sum(1 for p in placed if p["subject"] == sess["subject"]
                       and p["cell"]["day"] == cell["day"])
        per_subject = sum(1 for s in sessions if s["subject"] == sess["subject"])
        max_per_day = -(-per_subject // n_days)  # ceil
        return same_day < max_per_day

    # Most constrained faculty first (fewest free cells).
    def freedom(s):
        return sum(1 for c in cells if free_for(c, s, []))
    sessions.sort(key=freedom)

    placed, unplaced = [], []
    budget = [20000]

    def solve(i):
        if i == len(sessions):
            return True
        budget[0] -= 1
        if budget[0] <= 0:
            return False
        s = sessions[i]
        load = {}
        for p in placed:
            load[p["cell"]["day"]] = load.get(p["cell"]["day"], 0) + 1
        options = [c for c in cells if free_for(c, s, placed)]
        options.sort(key=lambda c: (load.get(c["day"], 0), c["start"]))
        for c in options:
            placed.append(dict(s, cell=c))
            if solve(i + 1):
                return True
            placed.pop()
        return False

    if not solve(0):
        # Fall back to greedy: place what fits, report the rest.
        placed.clear()
        for s in sessions:
            opts = [c for c in cells if free_for(c, s, placed)]
            if opts:
                placed.append(dict(s, cell=opts[0]))
            else:
                unplaced.append(dict(s, faculty_name=names[s["faculty_id"]]))

    plan = sorted([dict(day=DAY_NAMES[p["cell"]["day"]], date=p["cell"]["date"],
                        slot=p["cell"]["slot"], start_at=p["cell"]["start"],
                        end_at=p["cell"]["end"], subject=p["subject"],
                        faculty_id=p["faculty_id"], faculty_name=names[p["faculty_id"]])
                   for p in placed], key=lambda x: x["start_at"])
    for a in activities:  # each activity hour goes with that day's class (its teacher hosts it), else the mentor
        if any(_overlaps(a["start"], a["end"], e["start_at"], e["end_at"]) and e["batch_id"] == batch_id for e in existing):
            continue
        before = [p for p in plan if p["date"] == a["date"] and p["end_at"] <= a["start"]]
        host = before[-1]["faculty_id"] if before else batch["mentor_id"]
        if not host:
            continue
        if host not in names:
            names[host] = (row(conn, "SELECT name FROM users WHERE id = ?", (host,)) or {"name": ""})["name"]
        plan.append(dict(day=DAY_NAMES[a["day"]], date=a["date"], slot=a["slot"], start_at=a["start"],
                         end_at=a["end"], subject=ACTIVITY_TITLE, kind="activity", faculty_id=host,
                         faculty_name=names[host]))
    plan.sort(key=lambda x: x["start_at"])
    created = 0
    if commit:
        loc = "Online - link shared on portal" if batch["mode"] == "online" else "Classroom"
        for p in plan:
            kind = p.get("kind", "class")
            conn.execute("""INSERT INTO events(title, kind, start_at, end_at, batch_id, department_id,
                            host_id, mode, location, created_by, subject) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                         (p["subject"], kind, p["start_at"], p["end_at"], batch_id,
                          batch["department_id"], p["faculty_id"], batch["mode"], loc,
                          user["id"] if user else None, p["subject"] if kind == "class" else None))
            created += 1
        conn.commit()
        bump_version()
    return {"batch": batch["name"], "plan": plan, "unplaced": unplaced, "created": created}
