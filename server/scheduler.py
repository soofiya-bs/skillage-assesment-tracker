"""Timetable, meetings and conflict detection.

- check_conflicts(): an event clashes if the same host (faculty/mentor) or the
  same batch is already booked in an overlapping time window.
- generate_timetable(): builds a clash-free weekly timetable for a batch from
  "subject x faculty x sessions per week" requirements. It respects every
  faculty member's existing bookings across ALL batches (so a faculty member
  teaching an online and an offline batch is never double-booked), spreads a
  subject across different days, and uses backtracking when greedy placement
  gets stuck.
"""
from datetime import datetime, timedelta

from .db import bump_version, row, rows

DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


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
    start, end = _norm(data["start_at"]), _norm(data["end_at"])
    if end <= start:
        raise ValueError("End time must be after start time.")
    batch_id = data.get("batch_id") or None
    host_id = data.get("host_id") or None
    conflicts = check_conflicts(conn, start, end, batch_id, host_id)
    if conflicts and not force:
        return {"created": False, "conflicts": conflicts}
    mode = data.get("mode")
    if not mode and batch_id:
        mode = row(conn, "SELECT mode FROM batches WHERE id = ?", (batch_id,))["mode"]
    subject = (str(data.get("subject") or "").strip() or None) if batch_id and data["kind"] == "class" else None
    cur = conn.execute("""INSERT INTO events(title, kind, start_at, end_at, batch_id, department_id,
                          host_id, mode, location, notes, created_by, subject)
                          VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                       (data["title"], data["kind"], start, end, batch_id,
                        data.get("department_id") or None, host_id, mode,
                        data.get("location"), data.get("notes"), user["id"], subject))
    conn.commit()
    bump_version()
    return {"created": True, "id": cur.lastrowid, "conflicts": conflicts}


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


def generate_timetable(conn, batch_id, week_start, days, slots, requirements, commit=False, user=None):
    """
    week_start   'YYYY-MM-DD' (any date; snapped to that week's Monday)
    days         list of weekday ints, Mon=0 ... Sat=5
    slots        ["09:30-11:00", "11:15-12:45", ...]
    requirements [{"subject": "Python", "faculty_id": 7, "sessions": 3}, ...]
    """
    batch = row(conn, "SELECT * FROM batches WHERE id = ?", (batch_id,))
    if not batch:
        raise ValueError("Unknown batch")
    ws = datetime.strptime(week_start[:10], "%Y-%m-%d")
    ws -= timedelta(days=ws.weekday())
    cells = []
    for d in sorted(set(int(x) for x in days)):
        date = (ws + timedelta(days=d)).strftime("%Y-%m-%d")
        for s in slots:
            a, b = [x.strip() for x in s.split("-")]
            cells.append(dict(day=d, date=date, slot=s, start=f"{date} {a}:00", end=f"{date} {b}:00"))
    if not cells:
        raise ValueError("No days/slots given.")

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
    created = 0
    if commit:
        loc = "Online - link shared on portal" if batch["mode"] == "online" else "Classroom"
        for p in plan:
            conn.execute("""INSERT INTO events(title, kind, start_at, end_at, batch_id, department_id,
                            host_id, mode, location, created_by, subject) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                         (p["subject"], "class", p["start_at"], p["end_at"], batch_id,
                          batch["department_id"], p["faculty_id"], batch["mode"], loc,
                          user["id"] if user else None, p["subject"]))
            created += 1
        conn.commit()
        bump_version()
    return {"batch": batch["name"], "plan": plan, "unplaced": unplaced, "created": created}
