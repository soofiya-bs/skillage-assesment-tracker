"""Voice / chat assistant for academic heads, department heads and mentors.

The browser turns speech into text (Web Speech API) and speaks the answer
back. This module turns the question into an answer using one of two engines:

  1. Claude (when ANTHROPIC_API_KEY is set): Claude is given a set of tools
     (find_students, student_profile, top_students, ...) that read the live
     database, and composes a short spoken answer. Handles free-form questions
     like "compare Riya and Karthik" or "which offline batch is falling behind?".
  2. Built-in rule engine (always available, works offline): recognises the
     common questions -- student details, toppers, at-risk lists, batch /
     department / faculty / mentor summaries, today's schedule.

Every tool call is scoped to the batches the asking user is allowed to see,
and every question is written to assistant_log for accountability.
"""
import json
import os
import re
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from difflib import SequenceMatcher

from . import clock
from .auth import visible_batch_ids
from .db import institute_name, rows
from .reports import (batch_report, department_report, faculty_report, mentor_report,
                      student_detail)
from .scheduler import list_events
from .scoring import compute_all, leaderboard

API_URL = "https://api.anthropic.com/v1/messages"
# All Claude round trips of one question must finish inside this many seconds: the hosting function
# is stopped after 30 (vercel.json maxDuration), and the database work and reply need the rest.
TIME_BUDGET = 22
MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-5-5")

NUM_WORDS = {"zero": "0", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5",
             "six": "6", "seven": "7", "eight": "8", "nine": "9", "ten": "10", "first": "1",
             "second": "2", "third": "3", "fourth": "4", "fifth": "5", "to": "to", "for": "for"}


def norm(text):
    text = re.sub(r"[^a-z0-9 ]+", " ", (text or "").lower())
    toks = [NUM_WORDS.get(t, t) for t in text.split()]
    toks = [t.lstrip("0") or "0" if t.isdigit() else t for t in toks]
    return " ".join(toks)


def _ratio(a, b):
    return SequenceMatcher(None, a, b).ratio()


# ===================================================================== tools
class Tools:
    def __init__(self, conn, user):
        self.conn, self.user = conn, user
        self.allowed = visible_batch_ids(conn, user)

    # --- entity resolution -------------------------------------------------
    def _students(self):
        return [s for s in compute_all(self.conn).values() if s["batch_id"] in self.allowed]

    def find_students(self, query, limit=5):
        qn = norm(query)
        qt = qn.split()
        out = []
        for s in self._students():
            name = norm(s["name"])
            nt = name.split()
            best = 0.0
            if s["roll_no"] and norm(s["roll_no"]).replace(" ", "") in qn.replace(" ", ""):
                best = 1.0
            for k in {len(nt), 1}:
                for i in range(0, max(0, len(qt) - k + 1)):
                    win = " ".join(qt[i:i + k])
                    target = name if k == len(nt) else nt[0]
                    r = _ratio(win, target)
                    if k == 1 and len(nt) > 1:
                        r *= 0.92  # first-name-only is weaker evidence
                    best = max(best, r)
            if best >= 0.8:
                out.append((best, s))
        out.sort(key=lambda x: -x[0])
        if out and out[0][0] >= 0.97:
            out = [x for x in out if x[0] >= out[0][0] - 0.02]
        return [dict(id=s["id"], name=s["name"], roll_no=s["roll_no"], batch=s["batch_name"],
                     match=round(sc, 2)) for sc, s in out[:limit]]

    def _match_named(self, query, items, key="name", extra=None, threshold=0.78):
        qn = norm(query)
        best, hit = 0.0, None
        for it in items:
            cands = [norm(it[key])] + [norm(x) for x in (extra(it) if extra else [])]
            for c in cands:
                if not c:
                    continue
                if f" {c} " in f" {qn} ":
                    score = 1.0 + len(c) / 100.0
                else:
                    n = len(c.split())
                    qt = qn.split()
                    score = max([_ratio(" ".join(qt[i:i + n]), c)
                                 for i in range(max(1, len(qt) - n + 1))] or [0])
                if score > best:
                    best, hit = score, it
        return hit if best >= threshold else None

    def find_batch(self, query):
        bs = rows(self.conn, "SELECT b.*, d.code FROM batches b JOIN departments d ON d.id=b.department_id")
        bs = [b for b in bs if b["id"] in self.allowed]
        return self._match_named(query, bs, threshold=0.85)

    def find_department(self, query):
        ds = rows(self.conn, "SELECT * FROM departments")
        return self._match_named(query, ds, threshold=0.85, extra=lambda d: [
            d["code"], " ".join(d["name"].split()[:2]), d["name"].replace(" and ", " ")])

    def find_staff(self, query, role):
        if role == "mentor":  # faculty members who mentor a batch count as mentors
            us = rows(self.conn, """SELECT id, name, role FROM users WHERE active = 1 AND (role = 'mentor'
                                    OR id IN (SELECT mentor_id FROM batches WHERE mentor_id IS NOT NULL))""")
        else:
            us = rows(self.conn, "SELECT id, name, role FROM users WHERE role = ? AND active = 1", (role,))
        return self._match_named(query, us, threshold=0.84)

    # --- tools exposed to Claude / rule engine -----------------------------
    def student_profile(self, student_id):
        sid = int(student_id)
        if not any(s["id"] == sid for s in self._students()):
            return {"error": "Student not found or not in your scope."}
        d = student_detail(self.conn, sid)
        recent = [dict(title=t["title"], kind=t["kind"], status=t["status"], pct=t["pct"])
                  for t in d["tasks"][:8]]
        keep = ("id", "name", "roll_no", "email", "phone", "batch_name", "mode", "department_name",
                "composite", "assignment_pct", "class_activity_pct", "timeliness_pct",
                "completion_pct", "evaluated_tasks", "missed", "awaiting_evaluation", "open_tasks",
                "absent", "batch_rank", "department_rank", "overall_rank", "batch_size", "band",
                "trend", "strengths", "weaknesses", "categories", "eligible")
        out = {k: d.get(k) for k in keep}
        out["mentor"] = d["mentor"]["name"] if d.get("mentor") else None
        out["recent_tasks"] = recent
        return out

    def top_students(self, scope="skillage", name=None, mode=None, limit=5):
        scope_id = None
        if scope == "batch":
            b = self.find_batch(name or "")
            if not b:
                return {"error": f"No batch matching '{name}'."}
            scope_id, label = b["id"], b["name"]
        elif scope == "department":
            d = self.find_department(name or "")
            if not d:
                return {"error": f"No department matching '{name}'."}
            scope_id, label = d["id"], d["name"]
        else:
            label = institute_name(self.conn)
        lb = leaderboard(self.conn, scope, scope_id, mode, limit, allowed_batches=self.allowed)
        return {"scope": label, "mode": mode, "students": lb}

    def at_risk_students(self, name=None, limit=10):
        ss = self._students()
        label = "your batches"
        if name:
            b = self.find_batch(name)
            d = None if b else self.find_department(name)
            if b:
                ss, label = [s for s in ss if s["batch_id"] == b["id"]], b["name"]
            elif d:
                ss, label = [s for s in ss if s["department_id"] == d["id"]], d["name"]
        risk = sorted([s for s in ss if s["band"] == "at_risk"], key=lambda s: s["composite"] or 0)
        return {"scope": label, "count": len(risk), "students": [
            dict(id=s["id"], name=s["name"], batch=s["batch_name"], composite=s["composite"],
                 missed=s["missed"]) for s in risk[:limit]]}

    def batch_summary(self, name):
        b = self.find_batch(name)
        if not b:
            return {"error": f"No batch matching '{name}'."}
        r = [x for x in batch_report(self.conn, {b["id"]})][0]
        r.pop("category_avg", None)
        return r

    def department_summary(self, name):
        d = self.find_department(name)
        if not d:
            return {"error": f"No department matching '{name}'."}
        rep = [x for x in department_report(self.conn, self.allowed) if x["id"] == d["id"]]
        return rep[0] if rep else {"error": "No data for that department in your scope."}

    def faculty_summary(self, name):
        f = self.find_staff(name, "faculty") or self.find_staff(name, "mentor")
        if not f:
            return {"error": f"No faculty matching '{name}'."}
        rep = [x for x in faculty_report(self.conn, self.allowed) if x["id"] == f["id"]]
        return rep[0] if rep else {"error": "No activity for that faculty in your scope."}

    def mentor_summary(self, name):
        m = self.find_staff(name, "mentor")
        if not m:
            return {"error": f"No mentor matching '{name}'."}
        rep = [x for x in mentor_report(self.conn, self.allowed) if x["id"] == m["id"]]
        return rep[0] if rep else {"error": "That mentor has no batches in your scope."}

    def schedule(self, date="today", batch=None):
        if date in (None, "", "today"):
            day = clock.now()
        elif date == "tomorrow":
            day = clock.now() + timedelta(days=1)
        else:
            day = datetime.strptime(date[:10], "%Y-%m-%d")
        start = day.strftime("%Y-%m-%d 00:00:00")
        end = (day + timedelta(days=1)).strftime("%Y-%m-%d 00:00:00")
        ids = self.allowed
        if batch:
            b = self.find_batch(batch)
            if b:
                ids = {b["id"]}
        ev = list_events(self.conn, start, end, ids, self.user if not batch else None)
        return {"date": day.strftime("%A %d %B"), "events": [
            dict(title=e["title"], kind=e["kind"], start=e["start_at"][11:16], end=e["end_at"][11:16],
                 batch=e["batch_name"], host=e["host_name"], location=e["location"]) for e in ev]}

    def pending_evaluations(self):
        rep = faculty_report(self.conn, self.allowed)
        rep = [f for f in rep if f["pending_evaluations"]]
        rep.sort(key=lambda f: -f["pending_evaluations"])
        return {"total": sum(f["pending_evaluations"] for f in rep),
                "faculty": [dict(name=f["name"], pending=f["pending_evaluations"]) for f in rep[:8]]}

    def call(self, name, args):
        fn = TOOL_FUNCS.get(name)
        if not fn:
            return {"error": "unknown tool"}
        try:
            return getattr(self, fn)(**(args or {}))
        except Exception as e:  # tool errors go back to the model, not the user
            return {"error": str(e)}


TOOL_FUNCS = {t: t for t in ("find_students", "student_profile", "top_students", "at_risk_students",
                             "batch_summary", "department_summary", "faculty_summary",
                             "mentor_summary", "schedule", "pending_evaluations")}

TOOL_SPECS = [
    {"name": "find_students", "description": "Fuzzy search students by (possibly mis-transcribed) name or roll number. Always call this before student_profile.",
     "input_schema": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}},
    {"name": "student_profile", "description": "Full live performance profile of one student: scores, ranks, missed/pending work, strengths, trend, mentor, recent tasks.",
     "input_schema": {"type": "object", "properties": {"student_id": {"type": "integer"}}, "required": ["student_id"]}},
    {"name": "top_students", "description": "Ranked best students. scope=skillage (whole institute), department or batch (give name). mode=online/offline optional.",
     "input_schema": {"type": "object", "properties": {
         "scope": {"type": "string", "enum": ["skillage", "department", "batch"]},
         "name": {"type": "string"}, "mode": {"type": "string", "enum": ["online", "offline"]},
         "limit": {"type": "integer"}}, "required": ["scope"]}},
    {"name": "at_risk_students", "description": "Students scoring below the at-risk threshold, optionally for one batch or department name.",
     "input_schema": {"type": "object", "properties": {"name": {"type": "string"}, "limit": {"type": "integer"}}}},
    {"name": "batch_summary", "description": "Batch report: students, averages, activities, submission rate, pending evaluations, top and at-risk students.",
     "input_schema": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}},
    {"name": "department_summary", "description": "Department report incl. online vs offline comparison and top students.",
     "input_schema": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}},
    {"name": "faculty_summary", "description": "Faculty report: activities given across batches, evaluations pending, turnaround.",
     "input_schema": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}},
    {"name": "mentor_summary", "description": "Mentor report: activities conducted in their batches, averages, at-risk count.",
     "input_schema": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}},
    {"name": "schedule", "description": "Timetable / meetings for a day ('today', 'tomorrow' or YYYY-MM-DD), optionally one batch.",
     "input_schema": {"type": "object", "properties": {"date": {"type": "string"}, "batch": {"type": "string"}}}},
    {"name": "pending_evaluations", "description": "Submissions waiting to be evaluated, by faculty.",
     "input_schema": {"type": "object", "properties": {}}},
]

SYSTEM = """You are the academic assistant for {inst}, answering {role} {name} by VOICE.
Today is {today}. Use the tools to read live data; never invent numbers.
Answer in 2-5 short spoken sentences: no markdown, no bullet points, no tables.
Say numbers naturally ("86 percent", "rank 2 of 18"). Do not use gendered pronouns
for students; use their name. If several students match a name, list them briefly
and ask which one. If something is outside the user's scope, say so."""


# ================================================================ engines
def ask(conn, user, question):
    question = (question or "").strip()
    if not question:
        return {"answer": "Please ask a question.", "engine": "none", "cards": []}
    tools = Tools(conn, user)
    key = os.environ.get("ANTHROPIC_API_KEY")
    result = None
    if key:
        try:
            result = _ask_claude(tools, question, key)
        except Exception as e:
            result = _ask_rules(tools, question)
            result["note"] = f"AI engine unavailable ({type(e).__name__}); used built-in engine."
    if result is None:
        result = _ask_rules(tools, question)
    conn.execute("INSERT INTO assistant_log(user_id, question, answer, engine) VALUES (?,?,?,?)",
                 (user["id"], question, result["answer"], result["engine"]))
    conn.commit()
    return result


def _ask_claude(tools, question, key):
    from .db import get_settings
    inst = get_settings(tools.conn).get("institute_name", "Skillage")
    system = SYSTEM.format(inst=inst, role=tools.user["role"].replace("_", " "),
                           name=tools.user["name"], today=clock.now().strftime("%A %d %B %Y"))
    messages = [{"role": "user", "content": question}]
    cards = []
    deadline = time.monotonic() + TIME_BUDGET
    for _ in range(6):
        left = deadline - time.monotonic()
        if left < 3:  # not enough time for another round trip: the built-in engine answers instead
            raise TimeoutError("AI answer took too long")
        body = json.dumps({"model": MODEL, "max_tokens": 600, "system": system,
                           "tools": TOOL_SPECS, "messages": messages}).encode()
        req = urllib.request.Request(API_URL, data=body, headers={
            "content-type": "application/json", "x-api-key": key,
            "anthropic-version": "2023-06-01"})
        with urllib.request.urlopen(req, timeout=left) as r:
            resp = json.loads(r.read())
        messages.append({"role": "assistant", "content": resp["content"]})
        uses = [c for c in resp["content"] if c["type"] == "tool_use"]
        if not uses:
            text = " ".join(c["text"] for c in resp["content"] if c["type"] == "text").strip()
            return {"answer": text, "engine": "claude", "cards": cards}
        results = []
        for u in uses:
            out = tools.call(u["name"], u["input"])
            if u["name"] == "student_profile" and "error" not in out:
                cards.append({"type": "student", "data": out})
            elif u["name"] == "top_students" and "error" not in out:
                cards.append({"type": "leaderboard", "data": out})
            results.append({"type": "tool_result", "tool_use_id": u["id"],
                            "content": json.dumps(out, default=str)[:12000]})
        messages.append({"role": "user", "content": results})
    return {"answer": "That needed too many steps; please ask a narrower question.",
            "engine": "claude", "cards": cards}


# --------------------------------------------------------------- rule engine
def _pct(v):
    return "no data" if v is None else f"{v:.0f} percent"


def _speak_student(p, inst="Skillage"):
    parts = [f"{p['name']}, roll number {p['roll_no']}, is in {p['batch_name']}, "
             f"{p['department_name']}, {p['mode']}."]
    if p["composite"] is None:
        parts.append("There are no evaluated activities yet.")
        return " ".join(parts)
    rank = (f" Rank {p['batch_rank']} of {p['batch_size']} in the batch and "
            f"{p['overall_rank']} across {inst}." if p["batch_rank"] else
            " Not ranked yet because there are not enough evaluated activities.")
    parts.append(f"Overall score {p['composite']:.0f} out of 100, rated {p['band'].replace('_', ' ')}.{rank}")
    parts.append(f"Assignments {_pct(p['assignment_pct'])}, class activities "
                 f"{_pct(p['class_activity_pct'])}, on-time submission {_pct(p['timeliness_pct'])}.")
    issues = []
    if p["missed"]:
        issues.append(f"missed {p['missed']} assignment{'s' if p['missed'] > 1 else ''}")
    if p["absent"]:
        issues.append(f"was absent for {p['absent']} class activit{'ies' if p['absent'] > 1 else 'y'}")
    if p["awaiting_evaluation"]:
        issues.append(f"has {p['awaiting_evaluation']} submission{'s' if p['awaiting_evaluation'] > 1 else ''} awaiting evaluation")
    if issues:
        parts.append(p["name"].split()[0] + " " + ", ".join(issues) + ".")
    if p["strengths"]:
        parts.append("Strongest in " + " and ".join(p["strengths"]) + ".")
    if p["weaknesses"]:
        parts.append("Needs support in " + " and ".join(p["weaknesses"]) + ".")
    if p["trend"] is not None and abs(p["trend"]) >= 3:
        parts.append(f"Performance is {'improving' if p['trend'] > 0 else 'declining'} by "
                     f"{abs(p['trend']):.0f} points over the last 30 days.")
    if p.get("mentor"):
        parts.append(f"Mentor: {p['mentor']}.")
    return " ".join(parts)


def _ask_rules(t, question):
    q = norm(question)
    mode = "online" if " online" in f" {q}" else "offline" if " offline" in f" {q}" else None
    batch = t.find_batch(question)
    dept = None if batch else t.find_department(question)
    cards = []

    def done(answer):
        return {"answer": answer, "engine": "built-in", "cards": cards}

    if re.search(r"\b(top|best|topper|toppers|rank|ranking|leader|leaderboard|highest)\b", q):
        if batch:
            r = t.top_students("batch", batch["name"], None, 5)
        elif dept:
            r = t.top_students("department", dept["name"], mode, 5)
        else:
            r = t.top_students("skillage", None, mode, 5)
        if "error" in r:
            return done(r["error"])
        cards.append({"type": "leaderboard", "data": r})
        if not r["students"]:
            return done(f"No eligible students yet for {r['scope']}.")
        s = r["students"]
        label = r["scope"] + (f" {mode}" if mode and not batch else "")
        rest = ", ".join(f"{x['name']} {x['score']:.0f}" for x in s[1:4])
        return done(f"The best student in {label} is {s[0]['name']} from {s[0]['batch_name']} "
                    f"with a score of {s[0]['score']:.0f}." + (f" Followed by {rest}." if rest else ""))

    if re.search(r"\b(risk|weak|struggling|low|poor|failing|behind)\b", q):
        r = t.at_risk_students(batch["name"] if batch else dept["name"] if dept else None)
        if not r["count"]:
            return done(f"No students are at risk in {r['scope']}.")
        names = ", ".join(f"{s['name']} at {s['composite']:.0f}" for s in r["students"][:5])
        return done(f"{r['count']} student{'s are' if r['count'] > 1 else ' is'} at risk in "
                    f"{r['scope']}: {names}.")

    if re.search(r"\b(schedule|timetable|time table|class|classes|meeting|meetings|today|tomorrow)\b", q) \
            and not t.find_students(question):
        r = t.schedule("tomorrow" if "tomorrow" in q else "today", batch["name"] if batch else None)
        if not r["events"]:
            return done(f"Nothing is scheduled for {r['date']}.")
        items = "; ".join(f"{e['start']} {e['title']}" + (f" for {e['batch']}" if e["batch"] else "")
                          for e in r["events"][:8])
        return done(f"{len(r['events'])} item{'s' if len(r['events']) > 1 else ''} on {r['date']}: {items}.")

    if re.search(r"\b(pending|evaluate|evaluation|evaluations|grading|correction)\b", q):
        r = t.pending_evaluations()
        if not r["total"]:
            return done("All submissions have been evaluated.")
        who = ", ".join(f"{f['name']} {f['pending']}" for f in r["faculty"][:5])
        return done(f"{r['total']} submissions are waiting for evaluation. {who}.")

    if "mentor" in q:
        m = t.find_staff(question, "mentor")
        if m:
            r = t.mentor_summary(m["name"])
            if "error" not in r:
                return done(f"{r['name']} mentors {r['batch_count']} batch{'es' if r['batch_count'] > 1 else ''} "
                            f"with {r['students']} students. {r['activities_total']} activities conducted, "
                            f"{r['last_30_days']} in the last 30 days, about {r['activities_per_week']} per week. "
                            f"Average student score {r['avg_student_score']}, {r['at_risk']} at risk, "
                            f"{r['pending_evaluations']} evaluations pending.")

    fac = t.find_staff(question, "faculty")
    if fac:
        r = t.faculty_summary(fac["name"])
        if "error" not in r:
            return done(f"{r['name']} has given {r['activities_total']} activities across "
                        f"{r['batches_covered']} batches: {r['assignments']} assignments and "
                        f"{r['class_activities']} class activities, {r['last_30_days']} in the last 30 days. "
                        f"{r['pending_evaluations']} evaluations pending" +
                        (f", average turnaround {r['avg_turnaround_hours']:.0f} hours." if r['avg_turnaround_hours'] else "."))

    matches = t.find_students(question)
    if matches:
        top = matches[0]
        close = [m for m in matches if m["match"] >= top["match"] - 0.03]
        if len(close) > 1:
            cards.append({"type": "choices", "data": close})
            names = "; ".join(f"{m['name']} in {m['batch']}" for m in close[:4])
            return done(f"I found {len(close)} students matching that name: {names}. Which one?")
        p = t.student_profile(top["id"])
        cards.append({"type": "student", "data": p})
        return done(_speak_student(p, institute_name(t.conn)))

    if batch:
        r = t.batch_summary(batch["name"])
        cards.append({"type": "batch", "data": r})
        top = r["top_students"][0]["name"] if r["top_students"] else "not decided yet"
        return done(f"{r['name']} is an {r['mode']} batch in {r['department_name']} with {r['students']} "
                    f"students, mentored by {r['mentor_name']}. Average score {r['avg_score']}, "
                    f"submission rate {_pct(r['submission_rate'])}. {r['activities_total']} activities so far, "
                    f"{r['pending_evaluations']} evaluations pending, {r['at_risk']} at risk. "
                    f"Topper: {top}.")
    if dept:
        r = t.department_summary(dept["name"])
        if "error" in r:
            return done(r["error"])
        top = r["top_students"][0]["name"] if r["top_students"] else "not decided yet"
        split = (f": online {r['online_avg']}, offline {r['offline_avg']}"
                 if r["online_avg"] is not None and r["offline_avg"] is not None else "")
        return done(f"{r['name']} has {r['batches']} batch{'es' if r['batches'] != 1 else ''}, "
                    f"{r['online_batches']} online and {r['offline_batches']} offline, with {r['students']} "
                    f"students. Average score {r['avg_score']}{split}. "
                    f"Best batch {r['best_batch']}. Top student {top}. {r['at_risk']} students at risk.")

    outside = Tools.__new__(Tools)
    outside.conn, outside.user, outside.allowed = t.conn, t.user, {s["batch_id"] for s in
                                                                   compute_all(t.conn).values()}
    if outside.find_students(question):
        return done("That student is not in the batches you have access to. "
                    "Please ask the academic head or the student's department head.")

    mine = sorted(t._students(), key=lambda s: -(s.get("composite") or 0))
    example = f" For example: tell me about {mine[0]['name']}." if mine else ""
    return done(f"I can tell you about any student by name, the top students in {institute_name(t.conn)}, "
                "a department or a batch, students at risk, a faculty member's or mentor's activity, pending "
                f"evaluations, or today's schedule.{example}")
