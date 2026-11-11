"""Demo data so every screen and report has something real to show.

    python run.py --seed        (wipes and recreates data/skillage.db)
"""
import random
from datetime import datetime, timedelta

from . import scheduler
from .auth import hash_password
from .db import DB_PATH, backfill_batches, bump_version, connect_sqlite, init_db

FIRST = ["Aarav", "Ananya", "Vihaan", "Diya", "Arjun", "Ishita", "Kabir", "Meera", "Rohan", "Saanvi",
         "Aditya", "Riya", "Karthik", "Sneha", "Nikhil", "Pooja", "Rahul", "Kavya", "Siddharth", "Nisha",
         "Varun", "Tanvi", "Harsh", "Aisha", "Yash", "Shreya", "Dev", "Lakshmi", "Manav", "Neha",
         "Pranav", "Anjali", "Rehan", "Divya", "Sameer", "Fatima", "Gautam", "Priya", "Akash", "Zoya",
         "Omkar", "Bhavna", "Tejas", "Swati", "Imran", "Keerthi", "Abhishek", "Mansi", "Joel", "Sana"]
LAST = ["Sharma", "Iyer", "Reddy", "Nair", "Patel", "Gupta", "Menon", "Khan", "Das", "Joshi", "Rao",
        "Kulkarni", "Singh", "Pillai", "Verma", "Bose", "Shetty", "Mehta", "Chopra", "Thomas", "Hegde"]

DEPARTMENTS = [  # name, code, allowed modes, subjects
    ("Digital Marketing", "DM", "online,offline",
     ["SEO", "Social Media Marketing", "Google Ads", "Analytics", "Content Marketing"]),
    ("Business Administration and Hospital Management", "BAHM", "online,offline",
     ["Principles of Management", "Hospital Operations", "Healthcare Finance", "HR Management", "Business Communication"]),
    ("Accounting", "ACC", "offline",
     ["Financial Accounting", "GST & Income Tax", "Tally Prime", "Payroll", "Advanced Excel"]),
]

BATCHES = [  # name, dept code, mode, mentor key, weeks running, size
    ("DM Online 1", "DM", "online", "m1", 10, 16),
    ("DM Offline 1", "DM", "offline", "m2", 12, 15),
    ("BAHM Online 1", "BAHM", "online", "m3", 9, 15),
    ("BAHM Offline 1", "BAHM", "offline", "m3", 11, 14),
    ("ACC Offline 1", "ACC", "offline", "m4", 12, 15),
    ("ACC Offline 2", "ACC", "offline", "m4", 6, 14),
]
FIXED_STUDENTS = {"DM Online 1": ["Diya Chopra"]}  # the student demo login

DEPT_HEADS = {"DM": "Nandini Rao", "BAHM": "Dr. Sameer Joshi", "ACC": "Ramesh Iyer"}
MENTORS = {"m1": "Deepa Krishnan", "m2": "Suresh Babu", "m3": "Farah Siddiqui", "m4": "Vikram Malhotra"}
FACULTY = [  # name, dept, subjects
    ("Ravi Shankar", "DM", ["SEO", "Google Ads", "Analytics"]),
    ("Megha Nambiar", "DM", ["Social Media Marketing", "Content Marketing"]),
    ("Anita Desai", "BAHM", ["Principles of Management", "HR Management", "Business Communication"]),
    ("Mohan Kumar", "BAHM", ["Hospital Operations", "Healthcare Finance"]),
    ("Lavanya Prasad", "ACC", ["Financial Accounting", "GST & Income Tax"]),
    ("Arvind Swamy", "ACC", ["Tally Prime", "Payroll", "Advanced Excel"]),
]

ASSIGNMENT_TITLES = ["Mini project", "Practice set", "Case study", "Weekly assignment", "Lab exercise",
                     "Capstone milestone", "Research write-up"]
ACTIVITY_TITLES = ["In-class quiz", "Live coding round", "Group discussion", "Presentation",
                   "Whiteboard challenge", "Viva", "Peer review"]


def _fmt(d):
    return d.strftime("%Y-%m-%d %H:%M:%S")


def seed(path=None):
    rnd = random.Random(42)
    if DB_PATH.exists():
        DB_PATH.unlink()
    for ext in ("-wal", "-shm"):
        p = DB_PATH.with_name(DB_PATH.name + ext)
        if p.exists():
            p.unlink()
    conn = connect_sqlite()  # demo data is always built in SQLite (pgcopy moves it to Postgres)
    init_db(conn)
    now = datetime.now().replace(second=0, microsecond=0)
    pw = {k: hash_password(k) for k in ("admin123", "head123", "staff123", "student123")}

    def user(name, email, role, dept=None, password="staff123"):
        phone = "9" + "".join(str(rnd.randint(0, 9)) for _ in range(9))
        return conn.execute("""INSERT INTO users(name, email, password_hash, role, department_id, phone)
                               VALUES (?,?,?,?,?,?)""", (name, email, pw[password], role, dept, phone)).lastrowid

    dept_ids, subjects = {}, {}
    for name, code, modes, subs in DEPARTMENTS:
        dept_ids[code] = conn.execute("INSERT INTO departments(name, code, modes) VALUES (?,?,?)",
                                      (name, code, modes)).lastrowid
        subjects[code] = subs

    user("System Admin", "admin@skillage.in", "admin", password="admin123")
    user("Dr. Priya Raman", "head@skillage.in", "academic_head", password="head123")
    for code in dept_ids:
        user(DEPT_HEADS[code], f"{code.lower()}.head@skillage.in", "dept_head", dept_ids[code])

    mentor_ids = {}
    for key, name in MENTORS.items():
        mentor_ids[key] = user(name, name.split()[0].lower() + ".mentor@skillage.in", "mentor")
    fac_ids = {}
    for name, code, subs in FACULTY:
        fac_ids[name] = (user(name, name.split()[0].lower() + "@skillage.in", "faculty", dept_ids[code]), code, subs)

    roll_counter = {}
    used_names = set()
    student_profiles = {}
    batch_info = []
    for bname, code, mode, mkey, weeks, size in BATCHES:
        start = (now - timedelta(weeks=weeks)).strftime("%Y-%m-%d")
        bid = conn.execute("""INSERT INTO batches(name, department_id, mode, mentor_id, start_date, end_date)
                              VALUES (?,?,?,?,?,?)""",
                           (bname, dept_ids[code], mode, mentor_ids[mkey], start,
                            (now + timedelta(weeks=24 - weeks)).strftime("%Y-%m-%d"))).lastrowid
        # mentors get the department id of their first batch
        conn.execute("UPDATE users SET department_id = COALESCE(department_id, ?) WHERE id = ?",
                     (dept_ids[code], mentor_ids[mkey]))
        teachers = []
        for fname, (fid, fcode, fsubs) in fac_ids.items():
            if fcode == code:
                for s in fsubs:
                    conn.execute("INSERT INTO faculty_batches VALUES (?,?,?)", (fid, bid, s))
                    teachers.append((fid, s))
        studs = []
        fixed = list(FIXED_STUDENTS.get(bname, []))
        for _ in range(size):
            while True:
                n = fixed.pop(0) if fixed else f"{rnd.choice(FIRST)} {rnd.choice(LAST)}"
                if n not in used_names:
                    used_names.add(n)
                    break
            roll_counter[code] = roll_counter.get(code, 0) + 1
            roll = f"SK{code}{roll_counter[code]:03d}"
            email = n.lower().replace(" ", ".") + "@student.skillage.in"
            sid = user(n, email, "student", dept_ids[code], password="student123")
            conn.execute("INSERT INTO enrollments VALUES (?,?,?,?)", (sid, bid, roll, start))
            ability = min(97, max(30, rnd.gauss(68, 14)))
            diligence = min(0.99, max(0.45, rnd.gauss(0.85, 0.12)))
            drift = rnd.gauss(0, 0.3)  # weekly improvement / decline
            student_profiles[sid] = (ability, diligence, drift)
            studs.append(sid)
        batch_info.append((bid, bname, code, mode, mentor_ids[mkey], weeks, teachers, studs, start))

    # ------------------------------------------------------------- activities
    for bid, bname, code, mode, mentor_id, weeks, teachers, studs, start in batch_info:
        start_dt = datetime.strptime(start, "%Y-%m-%d")
        for w in range(weeks):
            week_start = start_dt + timedelta(weeks=w)
            # each teacher: ~1 assignment every week, ~1 class activity most weeks
            for fid, subject in teachers:
                if rnd.random() < 0.55:
                    _make_assignment(conn, rnd, bid, fid, subject, week_start, now, studs, student_profiles, w)
                if rnd.random() < 0.6:
                    _make_activity(conn, rnd, bid, fid, subject, week_start, now, studs, student_profiles, w)
            # mentor runs a class activity most weeks
            if rnd.random() < 0.75:
                _make_activity(conn, rnd, bid, mentor_id, "Soft Skills", week_start, now, studs,
                               student_profiles, w, title="Mentor session activity")

    # ------------------------------------------------------------- schedule
    backfill_batches(conn)  # class days + subject list for every batch
    conn.commit()
    head = conn.execute("SELECT id FROM users WHERE role='academic_head'").fetchone()[0]
    head_user = {"id": head}
    monday = (now - timedelta(days=now.weekday())).strftime("%Y-%m-%d")
    slot_sets = {"online": ["18:00-19:30", "19:45-21:00"], "offline": ["09:30-11:00", "11:15-12:45", "14:00-15:30"]}
    for bid, bname, code, mode, mentor_id, weeks, teachers, studs, start in batch_info:
        reqs = {}
        for fid, subject in teachers:
            reqs[(fid, subject)] = {"subject": subject, "faculty_id": fid, "sessions": 2 if mode == "offline" else 1}
        for wk in (monday, (datetime.strptime(monday, "%Y-%m-%d") + timedelta(days=7)).strftime("%Y-%m-%d")):
            days = [0, 1, 2, 3, 4, 5] if mode == "offline" else [0, 1, 2, 3, 4]
            scheduler.generate_timetable(conn, bid, wk, days, slot_sets[mode],
                                         list(reqs.values()), commit=True, user=head_user)
    d1 = now + timedelta(days=1)
    events = [
        ("Monthly faculty review", "meeting", d1.replace(hour=16, minute=0), 60, None, None, head, "Board room / Meet"),
        ("Digital Marketing campaign showcase", "event", (now + timedelta(days=3)).replace(hour=10, minute=0), 180, None,
         dept_ids["DM"], None, "Auditorium"),
        ("Accounting mid-term assessment", "exam", (now + timedelta(days=4)).replace(hour=10, minute=0), 120, None,
         dept_ids["ACC"], None, "Lab 2"),
        ("Hospital visit briefing", "meeting", (now + timedelta(days=2)).replace(hour=15, minute=0), 60, None,
         dept_ids["BAHM"], None, "Seminar hall / Meet"),
        ("Mentor sync", "meeting", now.replace(hour=17, minute=0), 45, None, None, head, "Google Meet"),
    ]
    for title, kind, st, mins, bid, did, host, loc in events:
        conn.execute("""INSERT INTO events(title, kind, start_at, end_at, batch_id, department_id, host_id,
                        location, created_by) VALUES (?,?,?,?,?,?,?,?,?)""",
                     (title, kind, _fmt(st), _fmt(st + timedelta(minutes=mins)), bid, did, host, loc, head))

    anns = [
        ("Diwali break schedule", "Offline batches will not meet on the festival days. Online batches continue as per timetable.",
         "all", None, "high"),
        ("Campaign showcase registrations open", "Submit your campaign idea to your mentor by Thursday.", "department",
         str(dept_ids["DM"]), "normal"),
        ("GST filing workshop", "Hands-on GST return filing session for all Accounting batches this Saturday.", "department",
         str(dept_ids["ACC"]), "normal"),
        ("Evaluation deadline reminder", "Please finish evaluating all pending submissions within 72 hours of the due date.",
         "role", "faculty", "normal"),
        ("New ranking policy", "Best Student titles now require at least 3 evaluated activities and 60% assignment completion.",
         "all", None, "normal"),
    ]
    for t, b, sc, sv, pr in anns:
        conn.execute("INSERT INTO announcements(title, body, scope, scope_value, priority, created_by) VALUES (?,?,?,?,?,?)",
                     (t, b, sc, sv, pr, head))
    # marks this database as demo data, so the sign-in page offers the one-click demo logins
    conn.execute("INSERT OR REPLACE INTO settings(key, value) VALUES ('demo_data', '1')")
    conn.commit()
    bump_version()
    n = conn.execute("SELECT COUNT(*) FROM users WHERE role='student'").fetchone()[0]
    t = conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
    conn.close()
    print(f"Seeded {n} students, {t} activities into {DB_PATH}")


def _score(rnd, profile, week, max_score):
    ability, _, drift = profile
    pct = min(100, max(0, rnd.gauss(ability + drift * week * 2, 9)))
    return round(pct / 100 * max_score * 2) / 2


def _make_assignment(conn, rnd, bid, fid, subject, week_start, now, studs, profiles, w):
    assigned = week_start + timedelta(days=rnd.randint(0, 3), hours=rnd.randint(9, 16))
    if assigned > now:
        return
    due = (assigned + timedelta(days=rnd.choice([3, 5, 7]))).replace(hour=23, minute=59)
    max_score = rnd.choice([10, 20, 25, 50])
    tid = conn.execute("""INSERT INTO tasks(title, description, kind, category, batch_id, created_by, max_score,
                          weight, assigned_on, due_date) VALUES (?,?,?,?,?,?,?,?,?,?)""",
                       (f"{subject}: {rnd.choice(ASSIGNMENT_TITLES)} {w + 1}",
                        f"Complete the {subject} exercise shared in class and submit your work/link.",
                        "assignment", subject, bid, fid, max_score, rnd.choice([1, 1, 1.5, 2]),
                        _fmt(assigned), _fmt(due))).lastrowid
    for sid in studs:
        ability, diligence, _ = profiles[sid]
        if rnd.random() > diligence:
            continue
        late = rnd.random() < (1 - diligence) * 0.8
        sub_at = due + timedelta(hours=rnd.randint(2, 40)) if late else \
            assigned + (due - assigned) * rnd.uniform(0.2, 0.98)
        if sub_at > now:
            continue
        evaluated_at = sub_at + timedelta(hours=rnd.randint(4, 60))
        score = feedback = ev_by = None
        if evaluated_at < now and rnd.random() < 0.97:
            score = _score(rnd, profiles[sid], w, max_score)
            feedback = rnd.choice(["Good work", "Well structured", "Needs more depth", "Check edge cases",
                                   "Excellent", "Improve presentation", None])
            ev_by = fid
        else:
            evaluated_at = None
        conn.execute("""INSERT INTO submissions(task_id, student_id, content, link, submitted_at, score, feedback,
                        evaluated_by, evaluated_at) VALUES (?,?,?,?,?,?,?,?,?)""",
                     (tid, sid, "Submitted solution", f"https://github.com/student{sid}/task{tid}",
                      _fmt(sub_at), score, feedback, ev_by, _fmt(evaluated_at) if evaluated_at else None))


def _make_activity(conn, rnd, bid, fid, subject, week_start, now, studs, profiles, w, title=None):
    held = week_start + timedelta(days=rnd.randint(0, 5), hours=rnd.randint(9, 17))
    if held > now:
        return
    max_score = rnd.choice([5, 10, 10, 20])
    tid = conn.execute("""INSERT INTO tasks(title, description, kind, category, batch_id, created_by, max_score,
                          weight, assigned_on) VALUES (?,?,?,?,?,?,?,?,?)""",
                       (f"{subject}: {title or rnd.choice(ACTIVITY_TITLES)} {w + 1}",
                        "Conducted in class - continuous evaluation.", "class_activity", subject, bid, fid,
                        max_score, 1, _fmt(held))).lastrowid
    if held > now - timedelta(hours=20) and rnd.random() < 0.5:
        return  # held recently, not yet evaluated
    for sid in studs:
        ability, diligence, _ = profiles[sid]
        if rnd.random() < 0.08 + (1 - diligence) * 0.2:
            continue  # absent
        conn.execute("""INSERT INTO submissions(task_id, student_id, score, evaluated_by, evaluated_at)
                        VALUES (?,?,?,?,?)""",
                     (tid, sid, _score(rnd, profiles[sid], w, max_score), fid,
                      _fmt(held + timedelta(hours=1))))


if __name__ == "__main__":
    seed()
