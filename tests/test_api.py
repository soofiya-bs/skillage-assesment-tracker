"""End-to-end API tests. Run:  python -m unittest discover tests -v"""
import json
import os
import sys
import tempfile
import threading
from urllib.parse import quote
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

TMP = tempfile.mkdtemp()
os.environ["SKILLAGE_DB"] = str(Path(TMP) / "test.db")
os.environ["SKILLAGE_QUIET"] = "1"
os.environ.pop("ANTHROPIC_API_KEY", None)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from server import app, seed  # noqa: E402

PORT = 8765
BASE = f"http://127.0.0.1:{PORT}"


def call(method, path, body=None, token=None, raw=False):
    req = urllib.request.Request(BASE + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json",
                                          **({"Authorization": "Bearer " + token} if token else {})})
    try:
        with urllib.request.urlopen(req) as r:
            data = r.read()
            return r.status, (data.decode(errors="replace") if raw else json.loads(data))
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def login(email, pw):
    s, r = call("POST", "/api/login", {"email": email, "password": pw, "want_token": True})
    assert s == 200, r
    return r["token"]


class ApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        seed.seed()
        pg = os.environ.get("TEST_DATABASE_URL")
        if pg:  # run the whole suite against Postgres instead (copy the seeded data over)
            from server import live
            if live.is_hosted(pg):
                raise RuntimeError("TEST_DATABASE_URL points at a hosted database; the tests wipe it. Use a scratch one.")
            from server import pgcopy
            pgcopy.copy(os.environ["SKILLAGE_DB"], pg, reset=True, quiet=True)
            os.environ["DATABASE_URL"] = pg
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", PORT), app.Handler)
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.head = login("head@skillage.in", "head123")
        cls.faculty = login("ravi@skillage.in", "staff123")
        cls.mentor = login("suresh.mentor@skillage.in", "staff123")
        cls.student = login("diya.chopra@student.skillage.in", "student123")
        cls.acc_head = login("acc.head@skillage.in", "staff123")

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()

    def test_auth_required_and_bad_login(self):
        self.assertEqual(call("GET", "/api/dashboard")[0], 401)
        self.assertEqual(call("POST", "/api/login", {"email": "head@skillage.in", "password": "x"})[0], 401)

    def test_assignment_flow_submit_evaluate_rank(self):
        s, me = call("GET", "/api/me", token=self.student)
        s, r = call("POST", "/api/tasks", {"title": "Test JS task", "kind": "assignment", "batch_id": me["batch_id"],
                                           "category": "SEO", "max_score": 20,
                                           "due_date": "2099-01-01T23:59"}, self.faculty)
        self.assertEqual(s, 200, r)
        tid = r["id"]
        s, r = call("POST", f"/api/tasks/{tid}/submit", {"content": "my answer", "link": "https://x.y"}, self.student)
        self.assertEqual(s, 200, r)
        self.assertFalse(r["late"])
        s, t = call("GET", f"/api/tasks/{tid}", token=self.faculty)
        row = [x for x in t["roster"] if x["student_id"] == me["id"]][0]
        self.assertIsNotNone(row["submitted_at"])
        # out-of-range score rejected
        s, r = call("POST", f"/api/tasks/{tid}/evaluate", {"grades": [{"student_id": me["id"], "score": 25}]}, self.faculty)
        self.assertEqual(s, 400)
        s, r = call("POST", f"/api/tasks/{tid}/evaluate", {"grades": [{"student_id": me["id"], "score": 19, "feedback": "Great"}]}, self.faculty)
        self.assertEqual(r["evaluated"], 1)
        # resubmission after evaluation is blocked
        s, r = call("POST", f"/api/tasks/{tid}/submit", {"content": "again"}, self.student)
        self.assertEqual(s, 400)
        s, d = call("GET", f"/api/students/{me['id']}", token=self.head)
        self.assertTrue(any(x["task_id"] == tid and x["status"] == "evaluated" for x in d["tasks"]))

    def test_class_activity_cannot_be_submitted_and_absent_counts_zero(self):
        s, me = call("GET", "/api/me", token=self.student)
        s, r = call("POST", "/api/tasks", {"title": "Live quiz", "kind": "class_activity", "batch_id": me["batch_id"],
                                           "category": "SEO", "max_score": 10}, self.faculty)
        tid = r["id"]
        self.assertEqual(call("POST", f"/api/tasks/{tid}/submit", {"content": "x"}, self.student)[0], 400)
        s, t = call("GET", f"/api/tasks/{tid}", token=self.faculty)
        others = [x["student_id"] for x in t["roster"] if x["student_id"] != me["id"]]
        s, r = call("POST", f"/api/tasks/{tid}/evaluate",
                    {"grades": [{"student_id": sid, "score": 8} for sid in others]}, self.faculty)
        self.assertEqual(r["evaluated"], len(others))
        s, d = call("GET", f"/api/students/{me['id']}", token=self.head)
        quiz = [x for x in d["tasks"] if x["task_id"] == tid][0]
        self.assertEqual(quiz["status"], "absent")

    def test_student_cannot_create_tasks_or_see_reports(self):
        self.assertEqual(call("POST", "/api/tasks", {"title": "x", "batch_id": 1}, self.student)[0], 403)
        self.assertEqual(call("GET", "/api/reports/mentors", token=self.student)[0], 403)
        self.assertEqual(call("POST", "/api/assistant/ask", {"question": "hi"}, self.student)[0], 403)

    def test_faculty_cannot_task_other_departments(self):
        s, meta = call("GET", "/api/meta", token=self.head)
        dm = [b for b in meta["batches"] if b["name"].startswith("ACC")][0]
        s, r = call("POST", "/api/tasks", {"title": "x", "kind": "class_activity", "batch_id": dm["id"]}, self.faculty)
        self.assertEqual(s, 403)

    def test_faculty_see_and_give_tasks_only_for_their_modules(self):
        _, me = call("GET", "/api/me", token=self.faculty)
        _, mine = call("GET", "/api/tasks?mine=1", token=self.faculty)
        self.assertTrue(mine)
        self.assertTrue(all(t["created_by"] == me["id"] for t in mine))
        _, meta = call("GET", "/api/meta", token=self.faculty)
        mymods = {(m["batch_id"], m["subject"].lower()) for m in meta["batch_modules"] if m["mine"]}
        self.assertTrue(mymods)
        self.assertTrue(set(meta["module_scope"].values()) <= {"own"})
        # faculty see only the tasks of the modules they teach (and the ones they gave)
        _, seen = call("GET", "/api/tasks", token=self.faculty)
        self.assertTrue(all(t["created_by"] == me["id"] or (t["batch_id"], (t["category"] or "").lower()) in mymods for t in seen))
        self.assertTrue({t["batch_id"] for t in seen} <= {b["id"] for b in meta["batches"]})
        # the mentor sees every module's tasks in their batch, and gives tasks for any module (or General)
        _, mm = call("GET", "/api/me", token=self.mentor)
        mmeta = call("GET", "/api/meta", token=self.mentor)[1]
        bid = next(b["id"] for b in mmeta["batches"] if b.get("mentor_id") == mm["id"])
        self.assertEqual(mmeta["module_scope"][str(bid)] if str(bid) in mmeta["module_scope"] else mmeta["module_scope"][bid], "all")
        mods = [m for m in mmeta["batch_modules"] if m["batch_id"] == bid]
        ravi = next(m["subject"] for m in mods if any(f["id"] == me["id"] for f in m["faculty"]))
        other = next(m["subject"] for m in mods if not any(f["id"] == me["id"] for f in m["faculty"]))
        ids = {}
        for subj in (ravi, other, "General"):
            s, r = call("POST", "/api/tasks", {"title": f"Mentor task {subj}", "kind": "class_activity", "batch_id": bid, "category": subj}, self.mentor)
            self.assertEqual(s, 200, r)
            ids[subj] = r["id"]
        self.assertEqual(call("GET", f"/api/tasks/{ids['General']}", token=self.mentor)[1]["category"], "General")
        _, ment = call("GET", f"/api/tasks?batch_id={bid}", token=self.mentor)
        self.assertGreater(len({t["created_by"] for t in ment}), 1)
        self.assertTrue({ids[ravi], ids[other], ids["General"]} <= {t["id"] for t in ment})
        _, fseen = call("GET", f"/api/tasks?batch_id={bid}", token=self.faculty)
        self.assertIn(ids[ravi], {t["id"] for t in fseen})
        self.assertFalse({ids[other], ids["General"]} & {t["id"] for t in fseen})
        self.assertEqual(call("GET", f"/api/tasks/{ids[other]}", token=self.faculty)[0], 404)
        self.assertEqual([t["id"] for t in call("GET", f"/api/tasks?batch_id={bid}&module={quote(other)}", token=self.mentor)[1]
                          if t["id"] == ids[other]], [ids[other]])
        # a task of their module given by someone else: they see it, but grade or delete only their own
        s, d = call("GET", f"/api/tasks/{ids[ravi]}", token=self.faculty)
        self.assertEqual((s, d["can_evaluate"]), (200, False))
        self.assertTrue(call("GET", f"/api/tasks/{mine[0]['id']}", token=self.faculty)[1]["can_evaluate"])
        self.assertEqual(call("POST", f"/api/tasks/{ids[ravi]}/evaluate", {"grades": []}, token=self.faculty)[0], 403)
        self.assertEqual(call("DELETE", f"/api/tasks/{ids[ravi]}", token=self.faculty)[0], 403)
        # faculty give tasks only for their own modules, always tied to a module
        base = {"title": "x", "kind": "class_activity", "batch_id": bid}
        self.assertEqual(call("POST", "/api/tasks", dict(base, category=other), self.faculty)[0], 403)
        self.assertEqual(call("POST", "/api/tasks", dict(base, category="General"), self.faculty)[0], 400)
        self.assertEqual(call("POST", "/api/tasks", base, self.faculty)[0], 400)
        self.assertEqual(call("POST", "/api/tasks", dict(base, category="Astronomy"), self.mentor)[0], 400)
        s, r = call("POST", "/api/tasks", dict(base, category=ravi.upper()), self.faculty)
        self.assertEqual(s, 200, r)
        self.assertEqual(call("GET", f"/api/tasks/{r['id']}", token=self.faculty)[1]["category"], ravi)
        self.assertEqual(call("PUT", f"/api/tasks/{r['id']}", {"category": other}, self.faculty)[0], 403)
        for t in list(ids.values()) + [r["id"]]:
            call("DELETE", f"/api/tasks/{t}", token=self.head)
        _, d = call("GET", "/api/dashboard", token=self.faculty)
        for e in d["upcoming"]:
            self.assertTrue(me["id"] in (e["host_id"], e["created_by"]) or e["batch_id"] is None, e)
        self.assertEqual(d["stats"]["activities"], len(mine))

    def test_mentor_sees_students_of_their_batches(self):
        _, me = call("GET", "/api/me", token=self.mentor)
        s, mb = call("GET", "/api/my-batches", token=self.mentor)
        self.assertEqual(s, 200, mb)
        self.assertTrue(mb)
        self.assertTrue(all(b["mentor_id"] == me["id"] for b in mb))
        studs = [x for b in mb for x in b["students"]]
        self.assertTrue(studs)
        self.assertTrue(all(x["email"] and x["roll_no"] for x in studs))
        # the same students the head sees in those batches
        _, allst = call("GET", "/api/admin/users?kind=students", token=self.head)
        expect = {u["id"] for u in allst if u["batch_id"] in {b["id"] for b in mb}}
        self.assertEqual({x["id"] for x in studs}, expect)
        # plain faculty and students have no mentor batches
        self.assertEqual(call("GET", "/api/my-batches", token=self.faculty)[0], 403)
        self.assertEqual(call("GET", "/api/my-batches", token=self.student)[0], 403)

    def test_report_scoping_for_faculty_and_mentor(self):
        _, fac = call("GET", "/api/me", token=self.faculty)
        _, men = call("GET", "/api/me", token=self.mentor)
        # faculty: only their own faculty row, and students of their batches
        s, r = call("GET", "/api/reports/faculty", token=self.faculty)
        self.assertEqual(s, 200)
        self.assertEqual([x["id"] for x in r["rows"]], [fac["id"]])
        for kind in ("mentors", "batches", "departments"):
            self.assertEqual(call("GET", f"/api/reports/{kind}", token=self.faculty)[0], 403, kind)
            self.assertEqual(call("GET", f"/api/reports/{kind}.csv", token=self.faculty, raw=True)[0], 403, kind)
        _, fb = call("GET", "/api/meta", token=self.faculty)
        taught = {x["batch_id"] for x in fb["faculty_batches"] if x["faculty_id"] == fac["id"]}
        _, st = call("GET", "/api/reports/students", token=self.faculty)
        self.assertTrue(st["rows"])
        self.assertTrue({x["batch_id"] for x in st["rows"]} <= taught)
        # mentor: own mentor row, own mentored batches, students of mentored + taught batches
        _, mr = call("GET", "/api/reports/mentors", token=self.mentor)
        self.assertEqual([x["id"] for x in mr["rows"]], [men["id"]])
        _, br = call("GET", "/api/reports/batches", token=self.mentor)
        mentored = {b["id"] for b in mr["rows"][0]["batches"]}
        self.assertEqual({b["id"] for b in br["rows"]}, mentored)
        self.assertEqual(call("GET", "/api/reports/departments", token=self.mentor)[0], 403)
        _, ms = call("GET", "/api/reports/students", token=self.mentor)
        self.assertTrue({x["batch_id"] for x in ms["rows"]} >= mentored)
        # academic head still sees every faculty member
        _, hr = call("GET", "/api/reports/faculty", token=self.head)
        self.assertGreater(len(hr["rows"]), 1)

    def test_refer_and_earn(self):
        admin = login("admin@skillage.in", "admin123")
        s, mine = call("GET", "/api/referrals/mine", token=self.student)
        self.assertEqual(s, 200)
        self.assertTrue(mine["code"].startswith("SK"))
        self.assertEqual(mine["stats"]["referred"], 0)
        s, r = call("POST", "/api/referrals", {"name": "Kiran Friend", "phone": "+91 98765 43210",
                                               "course": "Digital Marketing"}, token=self.student)
        self.assertEqual(s, 200, r)
        # duplicates, bad numbers and the admin account are refused
        self.assertEqual(call("POST", "/api/referrals", {"name": "Again", "phone": "9876543210"}, token=self.faculty)[0], 400)
        self.assertEqual(call("POST", "/api/referrals", {"name": "Short", "phone": "12345"}, token=self.student)[0], 400)
        self.assertEqual(call("POST", "/api/referrals", {"name": "Already", "phone": "9000000001",
                                                         "email": "ravi@skillage.in"}, token=self.student)[0], 400)
        self.assertEqual(call("POST", "/api/referrals", {"name": "X", "phone": "9000000002"}, token=admin)[0], 403)
        # only admin / academic head manage referrals
        self.assertEqual(call("GET", "/api/admin/referrals", token=self.faculty)[0], 403)
        self.assertEqual(call("PUT", f"/api/referrals/{r['id']}", {"status": "enrolled"}, token=self.student)[0], 403)
        self.assertEqual(call("PUT", f"/api/referrals/{r['id']}", {"paid": True}, token=admin)[0], 400)  # not enrolled yet
        self.assertEqual(call("PUT", f"/api/referrals/{r['id']}", {"status": "enrolled"}, token=admin)[0], 200)
        _, mine = call("GET", "/api/referrals/mine", token=self.student)
        self.assertEqual(mine["stats"]["earned"], 2000)  # a student's first friend
        self.assertEqual(mine["stats"]["pending"], 2000)
        self.assertEqual(call("PUT", f"/api/referrals/{r['id']}", {"paid": True}, token=admin)[0], 200)
        _, mine = call("GET", "/api/referrals/mine", token=self.student)
        self.assertEqual(mine["stats"]["pending"], 0)
        self.assertEqual(call("PUT", f"/api/referrals/{r['id']}", {"status": "contacted"}, token=admin)[0], 400)
        _, allr = call("GET", "/api/admin/referrals", token=admin)
        self.assertEqual(allr[0]["referrer_name"], "Diya Chopra")

    def test_student_rewards_2000_then_3000_and_none_for_staff(self):
        admin = login("admin@skillage.in", "admin123")
        # a student who hasn't referred anyone (the demo student's referrals are used by another test)
        _, people = call("GET", "/api/admin/users?kind=students", token=admin)
        stu = next(x for x in people if x["active"] and x["email"] != "diya.chopra@student.skillage.in")
        tok = login(stu["email"], "student123")
        s, mine = call("GET", "/api/referrals/mine", token=tok)
        self.assertTrue(mine["earns"])
        self.assertEqual(mine["rewards"], {"first": 2000, "next": 3000})
        self.assertEqual(mine["reward"], 2000)  # nothing earned yet: the first-friend amount
        ids = [call("POST", "/api/referrals", {"name": f"Friend {i}", "phone": f"970000000{i}"}, token=tok)[1]["id"]
               for i in range(3)]
        for rid in ids:
            self.assertEqual(call("PUT", f"/api/referrals/{rid}", {"status": "enrolled"}, token=admin)[0], 200)
        _, mine = call("GET", "/api/referrals/mine", token=tok)
        got = {x["id"]: x["reward"] for x in mine["items"]}
        self.assertEqual([got[i] for i in ids], [2000, 3000, 3000])
        self.assertEqual(mine["stats"]["earned"], 8000)
        self.assertEqual(mine["reward"], 3000)
        # a staff member can refer, but earns nothing and there is nothing to pay
        s, staff = call("GET", "/api/referrals/mine", token=self.faculty)
        self.assertFalse(staff["earns"])
        self.assertIsNone(staff["rewards"])
        self.assertEqual(staff["reward"], 0)
        _, lead = call("POST", "/api/referrals", {"name": "Staff Friend", "phone": "9700000099"}, token=self.faculty)
        self.assertEqual(call("PUT", f"/api/referrals/{lead['id']}", {"status": "enrolled"}, token=admin)[0], 200)
        _, staff = call("GET", "/api/referrals/mine", token=self.faculty)
        self.assertEqual((staff["items"][0]["reward"], staff["stats"]["earned"]), (0, 0))
        self.assertEqual(call("PUT", f"/api/referrals/{lead['id']}", {"paid": True}, token=admin)[0], 400)
        # the amounts are settings
        self.assertEqual(call("PUT", "/api/settings", {"referral_reward_first": 2500, "referral_reward_next": 3500}, token=admin)[0], 200)
        _, mine = call("GET", "/api/referrals/mine", token=tok)
        self.assertEqual(mine["rewards"], {"first": 2500, "next": 3500})
        call("PUT", "/api/settings", {"referral_reward_first": 2000, "referral_reward_next": 3000}, token=admin)

    def test_sales_head_follows_up_leads(self):
        admin = login("admin@skillage.in", "admin123")
        s, r = call("POST", "/api/users", {"role": "sales_head", "name": "Sana Sales", "email": "sana.sales@skillage.in",
                                           "password": "Sales2026go"}, token=admin)
        self.assertEqual(s, 200, r)
        sales = login("sana.sales@skillage.in", "Sales2026go")
        s, lead = call("POST", "/api/referrals", {"name": "Lead Person", "phone": "9123456780"}, token=self.mentor)
        self.assertEqual(s, 200, lead)
        s, leads = call("GET", "/api/admin/referrals", token=sales)
        self.assertEqual(s, 200)
        self.assertTrue(any(x["id"] == lead["id"] for x in leads))
        self.assertEqual(call("PUT", f"/api/referrals/{lead['id']}", {"status": "contacted"}, token=sales)[0], 200)
        self.assertEqual(call("PUT", f"/api/referrals/{lead['id']}", {"status": "enrolled"}, token=sales)[0], 200)
        # paying a reward stays with the admin / academic head (a mentor's lead earns none, so there is nothing to pay)
        self.assertEqual(call("PUT", f"/api/referrals/{lead['id']}", {"paid": True}, token=sales)[0], 403)
        self.assertEqual(call("PUT", f"/api/referrals/{lead['id']}", {"paid": True}, token=self.head)[0], 400)
        # leads only: no marks, reports, tasks or people management
        self.assertEqual(call("GET", "/api/reports/students", token=sales)[0], 403)
        self.assertEqual(call("POST", "/api/tasks", {"title": "x", "batch_id": 1}, token=sales)[0], 403)
        self.assertEqual(call("GET", "/api/admin/users?kind=students", token=sales)[0], 403)
        self.assertEqual(call("GET", "/api/students/1", token=sales)[0], 403)
        self.assertEqual(call("GET", "/api/meta", token=sales)[1]["batches"], [])
        # and other staff still can't open the leads list
        self.assertEqual(call("GET", "/api/admin/referrals", token=self.faculty)[0], 403)

    def test_grievance_redressal(self):
        admin = login("admin@skillage.in", "admin123")
        _, me = call("GET", "/api/me", token=self.student)
        s, g = call("POST", "/api/grievances", {"category": "facilities", "subject": "Lab AC broken",
                                                "description": "Secret detail: room 4 AC off all week", "anonymous": True},
                    token=self.student)
        self.assertEqual(s, 200, g)
        s, g2 = call("POST", "/api/grievances", {"category": "fees", "subject": "Salary slip", "description": "Missing"},
                     token=self.faculty)
        self.assertEqual(s, 200, g2)
        # bad input and the admin account are refused
        self.assertEqual(call("POST", "/api/grievances", {"category": "x", "subject": "a", "description": "b"}, token=self.student)[0], 400)
        self.assertEqual(call("POST", "/api/grievances", {"category": "other", "subject": "", "description": "b"}, token=self.student)[0], 400)
        self.assertEqual(call("POST", "/api/grievances", {"category": "other", "subject": "a", "description": "b"}, token=admin)[0], 403)
        # each person sees only their own; heads see all, without the anonymous person's name
        mine = call("GET", "/api/grievances", token=self.student)[1]
        self.assertEqual({x["id"] for x in mine}, {g["id"]})
        self.assertEqual(mine[0]["submitter_name"], me["name"])
        self.assertEqual(call("GET", f"/api/grievances/{g['id']}", token=self.faculty)[0], 404)
        self.assertEqual(call("GET", f"/api/grievances/{g['id']}", token=self.mentor)[0], 404)
        allg = {x["id"]: x for x in call("GET", "/api/grievances", token=self.head)[1]}
        self.assertEqual(allg[g["id"]]["submitter_name"], "Anonymous")
        self.assertIsNone(allg[g["id"]]["user_id"])
        _, fac = call("GET", "/api/me", token=self.faculty)
        self.assertEqual(allg[g2["id"]]["submitter_name"], fac["name"])
        # a head replies -> in review; the student sees it
        self.assertEqual(call("POST", f"/api/grievances/{g['id']}/messages", {"body": "Technician booked"}, token=self.head)[1]["status"], "in_review")
        d = call("GET", f"/api/grievances/{g['id']}", token=self.student)[1]
        self.assertEqual(d["messages"][0]["body"], "Technician booked")
        self.assertFalse(d["can_handle"])
        # only heads set the status; a reply from the student reopens a resolved grievance
        self.assertEqual(call("PUT", f"/api/grievances/{g['id']}", {"status": "resolved"}, token=self.student)[0], 403)
        self.assertEqual(call("PUT", f"/api/grievances/{g['id']}", {"status": "resolved"}, token=admin)[0], 200)
        self.assertEqual(call("POST", f"/api/grievances/{g['id']}/messages", {"body": "Still broken"}, token=self.student)[1]["status"], "open")
        d = call("GET", f"/api/grievances/{g['id']}", token=self.head)[1]
        self.assertEqual(d["messages"][1]["author_name"], "Anonymous")
        self.assertEqual(call("PUT", f"/api/grievances/{g['id']}", {"status": "closed"}, token=self.head)[0], 200)
        self.assertEqual(call("POST", f"/api/grievances/{g['id']}/messages", {"body": "x"}, token=self.student)[0], 400)
        # the confidential text never reaches the audit log
        log = call("GET", "/api/admin/audit?q=grievance", token=admin)[1]["items"]
        self.assertTrue(log)  # status changes are logged...
        self.assertFalse(any("Secret" in (x["detail"] or "") or "Technician" in (x["detail"] or "") for x in log))

    def test_faculty_can_also_mentor_a_batch(self):
        admin = login("admin@skillage.in", "admin123")
        _, me = call("GET", "/api/me", token=self.faculty)
        self.assertEqual(me["role"], "faculty")
        self.assertNotIn("base_role", me)
        _, meta = call("GET", "/api/meta", token=admin)
        b = next(x for x in meta["batches"] if x["mentor_id"])
        old_mentor = b["mentor_id"]
        # before: faculty can't do mentor-only things
        self.assertEqual(call("POST", "/api/timetable/generate", {"batch_id": b["id"], "slots": ["09:30-11:00"],
                                                                  "requirements": []}, token=self.faculty)[0], 403)
        self.assertEqual(call("PUT", f"/api/batches/{b['id']}", {"mentor_id": me["id"]}, token=admin)[0], 200)
        try:
            _, me2 = call("GET", "/api/me", token=self.faculty)
            self.assertEqual((me2["role"], me2["base_role"]), ("mentor", "faculty"))
            s, rep = call("GET", "/api/reports/mentors", token=self.faculty)
            self.assertEqual(s, 200, rep)
            self.assertEqual([r["id"] for r in rep["rows"]], [me["id"]])
            self.assertIn(b["id"], {x["id"] for x in call("GET", "/api/meta", token=self.faculty)[1]["batches"]})
            # the admin still sees a faculty member (who also mentors)
            staff = {u["id"]: u for u in call("GET", "/api/admin/users?kind=staff", token=admin)[1]}
            self.assertEqual(staff[me["id"]]["role"], "faculty")
            self.assertIn(b["id"], [m["id"] for m in staff[me["id"]]["mentoring"]])
            # can't be turned into a non-teaching role while mentoring
            self.assertEqual(call("PUT", f"/api/users/{me['id']}", {"role": "dept_head", "department_id": 1}, token=admin)[0], 400)
            # students, heads and other non-teaching staff still can't be made mentors
            _, stu = call("GET", "/api/me", token=self.student)
            self.assertEqual(call("PUT", f"/api/batches/{b['id']}", {"mentor_id": stu["id"]}, token=admin)[0], 400)
        finally:
            self.assertEqual(call("PUT", f"/api/batches/{b['id']}", {"mentor_id": old_mentor}, token=admin)[0], 200)
        _, me3 = call("GET", "/api/me", token=self.faculty)
        self.assertEqual(me3["role"], "faculty")

    def test_batch_types_and_timing(self):
        admin = login("admin@skillage.in", "admin123")
        _, meta = call("GET", "/api/meta", token=admin)
        dept = meta["departments"][0]
        mode = (dept.get("modes") or "online,offline").split(",")[0]
        base = {"department_id": dept["id"], "mode": mode, "subjects": ["Basics"]}
        s, r = call("POST", "/api/batches", {**base, "name": "Type Test MW", "class_days": [0, 1, 2], "timing": "full_day"}, token=admin)
        self.assertEqual(s, 200, r)
        s, r2 = call("POST", "/api/batches", {**base, "name": "Type Test AM", "class_days": [0, 1, 2, 3, 4], "timing": "morning"}, token=admin)
        self.assertEqual(s, 200, r2)
        self.assertEqual(call("POST", "/api/batches", {**base, "name": "Type Test Bad", "class_days": [0], "timing": "night"}, token=admin)[0], 400)
        s, r3 = call("POST", "/api/batches", {**base, "name": "Type Test Default", "class_days": [3, 4, 5]}, token=admin)
        self.assertEqual(s, 200, r3)
        got = {b["id"]: b for b in call("GET", "/api/admin/batches", token=admin)[1]}
        self.assertEqual((got[r["id"]]["class_days"], got[r["id"]]["timing"]), ([0, 1, 2], "full_day"))
        self.assertEqual(got[r2["id"]]["timing"], "morning")
        self.assertEqual(got[r3["id"]]["timing"], "full_day")  # not given: full day
        # editing other fields keeps the timing; it can be changed on its own
        self.assertEqual(call("PUT", f"/api/batches/{r2['id']}", {"name": "Type Test AM2"}, token=admin)[0], 200)
        self.assertEqual({b["id"]: b for b in call("GET", "/api/meta", token=admin)[1]["batches"]}[r2["id"]]["timing"], "morning")
        self.assertEqual(call("PUT", f"/api/batches/{r2['id']}", {"timing": "afternoon"}, token=admin)[0], 200)
        self.assertEqual({b["id"]: b for b in call("GET", "/api/meta", token=admin)[1]["batches"]}[r2["id"]]["timing"], "afternoon")
        for x in (r, r2, r3):  # leave the shared data as it was
            self.assertEqual(call("DELETE", f"/api/batches/{x['id']}", token=admin)[0], 200)

    def test_activity_criteria_columns(self):
        _, me = call("GET", "/api/me", token=self.student)
        crit = [{"name": "Research", "max": 5}, {"name": "Structure", "max": 5}, {"name": "Voice", "max": 10}]
        s, r = call("POST", "/api/tasks", {"title": "Talk with rubric", "kind": "class_activity", "batch_id": me["batch_id"],
                                           "category": "SEO", "max_score": 99, "criteria": crit}, self.faculty)
        self.assertEqual(s, 200, r)
        t = call("GET", f"/api/tasks/{r['id']}", token=self.faculty)[1]
        self.assertEqual(t["max_score"], 20)  # the total of the criteria, not the 99 sent
        self.assertEqual([c["name"] for c in t["criteria"]], ["Research", "Structure", "Voice"])
        others = [x["student_id"] for x in t["roster"] if x["student_id"] != me["id"]]
        url = f"/api/tasks/{r['id']}/evaluate"
        # partly filled or over a criterion's maximum is refused
        self.assertEqual(call("POST", url, {"grades": [{"student_id": me["id"], "criteria": [4, "", 7]}]}, self.faculty)[0], 400)
        self.assertEqual(call("POST", url, {"grades": [{"student_id": me["id"], "criteria": [6, 4, 7]}]}, self.faculty)[0], 400)
        s, ev = call("POST", url, {"grades": [{"student_id": me["id"], "criteria": [4, 3.5, 9], "feedback": "Good"},
                                              {"student_id": others[0], "criteria": ["", "", ""]}]}, self.faculty)
        self.assertEqual(ev["evaluated"], 1)
        row = next(x for x in call("GET", f"/api/tasks/{r['id']}", token=self.faculty)[1]["roster"] if x["student_id"] == me["id"])
        self.assertEqual((row["score"], row["criteria_scores"]), (16.5, [4, 3.5, 9]))
        mine = call("GET", f"/api/tasks/{r['id']}", token=self.student)[1]
        self.assertEqual(mine["my"]["criteria_scores"], [4, 3.5, 9])
        # once marks are entered per criterion, the criteria are fixed
        self.assertEqual(call("PUT", f"/api/tasks/{r['id']}", {"criteria": [{"name": "Other", "max": 20}]}, self.faculty)[0], 400)
        self.assertEqual(call("PUT", f"/api/tasks/{r['id']}", {"title": "Talk with rubric (renamed)"}, self.faculty)[0], 200)
        # criteria can be added to an activity that already has plain scores, if they add up to its maximum
        s, r2 = call("POST", "/api/tasks", {"title": "Plain talk", "kind": "class_activity", "batch_id": me["batch_id"],
                                            "category": "SEO", "max_score": 25}, self.faculty)
        call("POST", f"/api/tasks/{r2['id']}/evaluate", {"grades": [{"student_id": me["id"], "score": 20}]}, self.faculty)
        five = [{"name": f"C{i}", "max": 5} for i in range(5)]
        self.assertEqual(call("PUT", f"/api/tasks/{r2['id']}", {"criteria": five[:4]}, self.faculty)[0], 400)  # 20 != 25
        self.assertEqual(call("PUT", f"/api/tasks/{r2['id']}", {"criteria": five}, self.faculty)[0], 200)
        self.assertEqual(len(call("GET", f"/api/tasks/{r2['id']}", token=self.faculty)[1]["criteria"]), 5)
        # other teachers can't change it
        self.assertEqual(call("PUT", f"/api/tasks/{r2['id']}", {"criteria": []}, self.acc_head)[0], 403)
        for x in (r, r2):
            call("DELETE", f"/api/tasks/{x['id']}", token=self.faculty)

    def test_operations_sees_every_department_and_changes_nothing(self):
        admin = login("admin@skillage.in", "admin123")
        s, r = call("POST", "/api/users", {"role": "operations", "name": "Olive Operations", "email": "ops@skillage.in",
                                           "password": "Ops2026view"}, token=admin)
        self.assertEqual(s, 200, r)
        ops = login("ops@skillage.in", "Ops2026view")
        # reads: the same departments, batches, staff, students, tasks and reports as the academic head
        _, mh = call("GET", "/api/meta", token=self.head)
        _, mo = call("GET", "/api/meta", token=ops)
        for k in ("departments", "batches", "staff"):
            self.assertEqual({x["id"] for x in mo[k]}, {x["id"] for x in mh[k]}, k)
        for path in ("/api/admin/batches", "/api/admin/users?kind=students", "/api/admin/users?kind=staff", "/api/tasks?limit=300",
                     "/api/reports/mentors", "/api/reports/faculty", "/api/reports/batches", "/api/reports/departments",
                     "/api/reports/students"):
            (sh, dh), (so, do) = call("GET", path, token=self.head), call("GET", path, token=ops)
            self.assertEqual((sh, so), (200, 200), path)
            self.assertEqual(len(do["rows"] if isinstance(do, dict) else do), len(dh["rows"] if isinstance(dh, dict) else dh), path)
        dept = next(d for d in mo["departments"] if any(b["department_id"] == d["id"] and b["students"] for b in mo["batches"]))
        one = call("GET", f"/api/admin/users?kind=students&department_id={dept['id']}&page=1", token=ops)[1]
        self.assertEqual({x["department_name"] for x in one["items"]}, {dept["name"]})
        sid = one["items"][0]["id"]
        for path in (f"/api/students/{sid}", "/api/dashboard", "/api/leaderboard", "/api/best", "/api/announcements"):
            self.assertEqual(call("GET", path, token=ops)[0], 200, path)
        self.assertEqual(call("POST", "/api/assistant/ask", {"question": "pending evaluations"}, token=ops)[0], 200)
        # department-wide events of every department are visible
        s, ev = call("POST", "/api/events", {"title": "Dept only", "kind": "event", "start_at": "2099-03-02T10:00",
                                             "end_at": "2099-03-02T11:00", "department_id": dept["id"]}, token=self.head)
        self.assertEqual(s, 200, ev)
        seen = call("GET", "/api/events?from=2099-03-01&to=2099-03-04", token=ops)[1]
        self.assertIn(ev["id"], {x["id"] for x in seen})
        # changes nothing, and doesn't reach settings, the audit log, leads or people management
        t = call("GET", "/api/tasks", token=ops)[1][0]
        self.assertFalse(call("GET", f"/api/tasks/{t['id']}", token=ops)[1]["can_evaluate"])
        b = mo["batches"][0]["id"]
        for method, path, body in (
                ("POST", "/api/tasks", {"title": "x", "kind": "class_activity", "batch_id": b}),
                ("PUT", f"/api/tasks/{t['id']}", {"title": "x"}), ("DELETE", f"/api/tasks/{t['id']}", None),
                ("POST", f"/api/tasks/{t['id']}/evaluate", {"grades": []}),
                ("POST", "/api/users", {"name": "x"}), ("PUT", f"/api/users/{sid}", {"name": "x"}),
                ("POST", f"/api/users/{sid}/password", {}), ("POST", "/api/users/import", {"csv": "a,b"}),
                ("POST", "/api/batches", {"name": "x"}), ("PUT", f"/api/batches/{b}", {"name": "x"}),
                ("DELETE", f"/api/batches/{b}", None), ("POST", f"/api/batches/{b}/faculty", {}),
                ("DELETE", f"/api/batches/{b}/faculty?faculty_id=1&subject=x", None),
                ("POST", "/api/departments", {"name": "x", "code": "x"}), ("PUT", f"/api/departments/{dept['id']}", {"name": "x"}),
                ("DELETE", f"/api/departments/{dept['id']}", None),
                ("POST", "/api/events", {"title": "x"}), ("DELETE", f"/api/events/{ev['id']}", None),
                ("POST", "/api/timetable/generate", {"batch_id": b}), ("POST", "/api/announcements", {"title": "x", "body": "y"}),
                ("DELETE", "/api/announcements/1", None), ("PUT", "/api/settings", {"institute_name": "x"}),
                ("GET", "/api/admin/audit", None), ("GET", "/api/admin/overview", None), ("GET", "/api/assistant/log", None),
                ("GET", "/api/admin/referrals", None), ("PUT", "/api/referrals/1", {"status": "contacted"}),
                ("PUT", "/api/grievances/1", {"status": "closed"})):
            self.assertEqual(call(method, path, body, token=ops)[0], 403, (method, path))
        # grievances stay confidential: only their own
        s, g = call("POST", "/api/grievances", {"category": "other", "subject": "a", "description": "b"}, token=self.student)
        self.assertEqual(call("GET", "/api/grievances", token=ops)[1], [])
        self.assertEqual(call("GET", f"/api/grievances/{g['id']}", token=ops)[0], 404)
        call("DELETE", f"/api/events/{ev['id']}", token=self.head)

    def test_operations_suggestions_reach_the_mentor_and_head(self):
        admin = login("admin@skillage.in", "admin123")
        s, r = call("POST", "/api/users", {"role": "operations", "name": "Omar Ops", "email": "omar.ops@skillage.in",
                                           "password": "Ops2026send"}, token=admin)
        self.assertEqual(s, 200, r)
        ops = login("omar.ops@skillage.in", "Ops2026send")
        _, tg = call("GET", "/api/suggestions/targets", token=ops)
        _, ment = call("GET", "/api/me", token=self.mentor)
        _, dh = call("GET", "/api/me", token=self.acc_head)
        mine = next(b for b in call("GET", "/api/my-batches", token=self.mentor)[1])
        other = next(b for b in call("GET", "/api/admin/batches", token=admin)[1] if b["mentor_id"] and b["mentor_id"] != ment["id"])
        self.assertEqual(next(b for b in tg["batches"] if b["id"] == mine["id"])["recipient"], ment["name"])
        self.assertEqual(next(d for d in tg["departments"] if d["id"] == dh["department_id"])["recipient"], dh["name"])
        url = "/api/suggestions"
        before = call("GET", url + "/new-count", token=self.mentor)[1]["new"]
        # one request per target, and bad input is refused
        for bad in ({"title": "", "body": "x", "batch_ids": [mine["id"]]}, {"title": "x", "body": "", "batch_ids": [mine["id"]]},
                    {"title": "x", "body": "x"}, {"title": "x", "body": "x", "batch_ids": [999999]},
                    {"title": "x", "body": "x", "department_ids": "all"}):
            self.assertEqual(call("POST", url, bad, token=ops)[0], 400, bad)
        s, r = call("POST", url, {"title": "Start on time", "body": "Begin at 9:30", "batch_ids": [mine["id"], other["id"], mine["id"]],
                                  "department_ids": [dh["department_id"]]}, token=ops)
        self.assertEqual((s, r["created"]), (200, 3))
        b_mine, b_other, d_acc = r["ids"]
        ids = lambda tok: {x["id"] for x in call("GET", url, token=tok)[1]}
        # each goes to its own mentor / head, who sees only theirs; only operations and the admin see all three
        self.assertEqual(ids(self.mentor) & set(r["ids"]), {b_mine})
        self.assertEqual(ids(self.acc_head) & set(r["ids"]), {d_acc})
        for tok in (ops, admin):
            self.assertTrue(set(r["ids"]) <= ids(tok))
        self.assertEqual(ids(self.head) & set(r["ids"]), set())  # the academic head doesn't
        self.assertEqual(call("GET", f"{url}/{b_mine}", token=self.head)[0], 404)
        self.assertEqual(ids(self.faculty), set())
        self.assertEqual(ids(self.student), set())
        for tok in (self.faculty, self.student):
            self.assertEqual(call("GET", f"{url}/{b_mine}", token=tok)[0], 404)
            self.assertEqual(call("POST", f"{url}/{b_mine}/messages", {"body": "x"}, token=tok)[0], 404)
        self.assertEqual(call("GET", f"{url}/{b_other}", token=self.mentor)[0], 404)
        self.assertEqual(call("PUT", f"{url}/{d_acc}", {"status": "done"}, token=self.mentor)[0], 404)
        self.assertEqual(call("GET", url + "/new-count", token=self.mentor)[1]["new"], before + 1)
        self.assertEqual(call("GET", url + "/new-count", token=ops)[1]["new"], 0)
        # only operations sends them
        for tok in (admin, self.head, self.mentor, self.acc_head, self.faculty, self.student):
            self.assertEqual(call("POST", url, {"title": "x", "body": "x", "batch_ids": [mine["id"]]}, token=tok)[0], 403)
            self.assertEqual(call("GET", url + "/targets", token=tok)[0], 403)
        # the mentor replies (in progress), operations answers, the mentor marks it done; operations can't set the status
        self.assertEqual(call("POST", f"{url}/{b_mine}/messages", {"body": "From Monday"}, token=self.mentor)[1]["status"], "in_progress")
        self.assertEqual(call("GET", url + "/new-count", token=self.mentor)[1]["new"], before)
        self.assertEqual(call("POST", f"{url}/{b_mine}/messages", {"body": "Thanks"}, token=ops)[1]["status"], "in_progress")
        self.assertEqual(call("PUT", f"{url}/{b_mine}", {"status": "done"}, token=ops)[0], 403)
        self.assertEqual(call("PUT", f"{url}/{b_mine}", {"status": "later"}, token=self.mentor)[0], 400)
        self.assertEqual(call("PUT", f"{url}/{b_mine}", {"status": "done"}, token=self.mentor)[0], 200)
        d = call("GET", f"{url}/{b_mine}", token=ops)[1]
        self.assertEqual((d["status"], [m["body"] for m in d["messages"]], d["handler_name"]), ("done", ["From Monday", "Thanks"], ment["name"]))
        self.assertEqual({x["id"]: x["status"] for x in call("GET", url, token=ops)[1]}[b_other], "new")  # answered separately
        # it follows the batch: a new mentor (here a faculty member) gets it, the old one no longer does
        _, fac = call("GET", "/api/me", token=self.faculty)
        self.assertEqual(call("PUT", f"/api/batches/{mine['id']}", {"mentor_id": fac["id"]}, token=admin)[0], 200)
        try:
            self.assertIn(b_mine, ids(self.faculty))
            self.assertNotIn(b_mine, ids(self.mentor))
            # no mentor: the admin is the one it waits for
            call("PUT", f"/api/batches/{mine['id']}", {"mentor_id": None}, token=admin)
            call("PUT", f"{url}/{b_mine}", {"status": "new"}, token=admin)
            g = call("GET", f"{url}/{b_mine}", token=admin)[1]
            self.assertEqual((g["recipients"], g["for_me"]), ([], True))
            self.assertGreaterEqual(call("GET", url + "/new-count", token=admin)[1]["new"], 1)
            self.assertEqual(call("GET", f"{url}/{b_mine}", token=self.head)[0], 404)
        finally:
            self.assertEqual(call("PUT", f"/api/batches/{mine['id']}", {"mentor_id": ment["id"]}, token=admin)[0], 200)
        # deleting an (empty) batch or department that has suggestions still works
        _, nd = call("POST", "/api/departments", {"name": "Sugg Dept", "code": "SGD"}, token=admin)
        _, nb = call("POST", "/api/batches", {"name": "Sugg Batch", "department_id": nd["id"], "mode": "offline", "class_days": [0],
                                              "subjects": ["X"]}, token=admin)
        s, x = call("POST", url, {"title": "t", "body": "b", "batch_ids": [nb["id"]], "department_ids": [nd["id"]]}, token=ops)
        call("POST", f"{url}/{x['ids'][0]}/messages", {"body": "hi"}, token=admin)
        self.assertEqual(call("DELETE", f"/api/batches/{nb['id']}", token=admin)[0], 200)
        self.assertEqual(call("DELETE", f"/api/departments/{nd['id']}", token=admin)[0], 200)
        self.assertFalse(set(x["ids"]) & ids(ops))

    def test_department_head_and_subjects(self):
        admin = login("admin@skillage.in", "admin123")
        mk = lambda role, n: call("POST", "/api/users", {"role": role, "name": f"Dept {n}", "email": f"dept.{n}@skillage.in",
                                                          "password": "Dept2026x"}, token=admin)[1]["id"]
        f1, f2 = mk("faculty", "one"), mk("faculty", "two")
        s, d = call("POST", "/api/departments", {"name": "Robotics", "code": "RB", "subjects": ["Arduino", "arduino", " Sensors "],
                                                 "head_ids": [f1]}, token=admin)
        self.assertEqual(s, 200, d)
        dep = lambda: next(x for x in call("GET", "/api/meta", token=admin)[1]["departments"] if x["id"] == d["id"])
        self.assertEqual(dep()["subjects"], ["Arduino", "Sensors"])
        staff = lambda: {u["id"]: u for u in call("GET", "/api/admin/users?kind=staff", token=admin)[1]}
        self.assertEqual((staff()[f1]["role"], staff()[f1]["department_id"]), ("dept_head", d["id"]))  # faculty became head
        # the new head sees only this department
        h1 = login("dept.one@skillage.in", "Dept2026x")
        self.assertEqual({x["id"] for x in call("GET", "/api/meta", token=h1)[1]["departments"]}, {d["id"]})
        # replace the head: the old one goes back to faculty in the same department
        s, _ = call("PUT", f"/api/departments/{d['id']}", {"name": "Robotics", "code": "RB", "head_ids": [f2]}, token=admin)
        self.assertEqual(s, 200)
        st = staff()
        self.assertEqual((st[f2]["role"], st[f1]["role"], st[f1]["department_id"]), ("dept_head", "faculty", d["id"]))
        self.assertEqual(dep()["subjects"], ["Arduino", "Sensors"])  # not sent: unchanged
        # subjects can be changed or cleared; editing without head_ids leaves the heads alone
        call("PUT", f"/api/departments/{d['id']}", {"name": "Robotics", "code": "RB", "subjects": ["ROS"]}, token=admin)
        self.assertEqual((dep()["subjects"], staff()[f2]["role"]), (["ROS"], "dept_head"))
        call("PUT", f"/api/departments/{d['id']}", {"name": "Robotics", "code": "RB", "subjects": []}, token=admin)
        self.assertEqual(dep()["subjects"], [])
        # who can't be made head
        _, ment = call("GET", "/api/me", token=self.mentor)  # mentors a batch
        _, stu = call("GET", "/api/me", token=self.student)
        for bad in ([ment["id"]], [stu["id"]], [999999], "x"):
            self.assertEqual(call("PUT", f"/api/departments/{d['id']}", {"name": "Robotics", "code": "RB", "head_ids": bad},
                                  token=admin)[0], 400, bad)
        self.assertEqual(staff()[f2]["role"], "dept_head")  # a refused change leaves everything as it was
        self.assertEqual(call("PUT", "/api/departments/999999", {"name": "X", "code": "XX"}, token=admin)[0], 404)
        self.assertEqual(call("PUT", f"/api/departments/{d['id']}", {"name": "Robotics", "code": "RB", "head_ids": []},
                              token=self.head)[0], 200)  # the academic head manages departments too
        self.assertEqual(staff()[f2]["role"], "faculty")
        self.assertEqual(call("PUT", f"/api/departments/{d['id']}", {"name": "R", "code": "R", "head_ids": [f2]}, token=h1)[0], 403)
        for u in (f1, f2):
            call("PUT", f"/api/users/{u}", {"active": False}, token=admin)

    def test_department_modules_and_their_faculty(self):
        admin = login("admin@skillage.in", "admin123")
        mk = lambda role, n, extra=None: call("POST", "/api/users", {"role": role, "name": f"Mod {n}", "email": f"mod.{n}@skillage.in",
                                                                     "password": "Mod2026xx", **(extra or {})}, token=admin)[1]["id"]
        s, d = call("POST", "/api/departments", {"name": "Business Admin Test", "code": "BAT",
                                                 "subjects": ["Personal Grooming & Soft Skills", "Digital Competency"]}, token=admin)
        self.assertEqual(s, 200, d)
        did = d["id"]
        head_id = mk("dept_head", "head", {"department_id": did})
        fac1, fac2 = mk("faculty", "fac1"), mk("faculty", "fac2")
        head, f1 = login("mod.head@skillage.in", "Mod2026xx"), login("mod.fac1@skillage.in", "Mod2026xx")
        url = f"/api/departments/{did}/modules"
        names = lambda tok=head: [m["name"] for m in call("GET", url, token=tok)[1]["modules"]]
        self.assertEqual(names(), ["Personal Grooming & Soft Skills", "Digital Competency"])  # typed when adding the department
        # the department head adds, renames, reorders and assigns faculty
        s, m3 = call("POST", url, {"name": "  AI for   Business ", "faculty_ids": [fac1]}, token=head)
        self.assertEqual(s, 200, m3)
        self.assertEqual(call("POST", url, {"name": "ai for business"}, token=head)[0], 400)  # no duplicates
        self.assertEqual(call("POST", url, {"name": " "}, token=head)[0], 400)
        mods = call("GET", url, token=head)[1]
        self.assertTrue(mods["can_manage"])
        m1, m2 = mods["modules"][0]["id"], mods["modules"][1]["id"]
        self.assertEqual(names()[2], "AI for Business")
        self.assertEqual(call("PUT", f"/api/modules/{m1}", {"faculty_ids": [fac1, fac2, fac1]}, token=head)[0], 200)
        self.assertEqual(call("PUT", f"/api/modules/{m2}", {"name": "Digital Competency & Tools"}, token=head)[0], 200)
        self.assertEqual(call("PUT", f"{url}/order", {"ids": [m3["id"], m1, m2]}, token=head)[0], 200)
        self.assertEqual(names(), ["AI for Business", "Personal Grooming & Soft Skills", "Digital Competency & Tools"])
        self.assertEqual(call("PUT", f"{url}/order", {"ids": [m1, m2]}, token=head)[0], 400)  # must list every module
        # the faculty member's profile: the modules they manage, numbered, with who shares them
        mine = call("GET", "/api/me/modules", token=f1)[1]
        self.assertEqual([(m["number"], m["name"]) for m in mine], [(1, "AI for Business"), (2, "Personal Grooming & Soft Skills")])
        self.assertEqual({f["name"] for f in mine[1]["faculty"]}, {"Mod fac1", "Mod fac2"})
        staff = {u["id"]: u for u in call("GET", "/api/admin/users?kind=staff", token=admin)[1]}
        self.assertEqual({m["name"] for m in staff[fac2]["modules"]}, {"Personal Grooming & Soft Skills"})
        # new batches start with the modules (meta "subjects" follow them)
        dep = next(x for x in call("GET", "/api/meta", token=admin)[1]["departments"] if x["id"] == did)
        self.assertEqual(dep["subjects"], names())
        # only the department's head (or the admin / academic head) changes them; faculty and other heads read or nothing
        self.assertTrue(call("GET", url, token=self.head)[1]["can_manage"])  # academic head
        s, fm = call("GET", url, token=f1)  # module faculty can open their department's syllabus, read only
        self.assertEqual((s, fm["can_manage"]), (200, False))
        self.assertEqual(call("GET", url, token=self.faculty)[0], 404)  # unrelated faculty can't
        self.assertEqual(call("POST", url, {"name": "By admin"}, token=admin)[0], 200)
        for tok in (f1, self.acc_head, self.faculty, self.mentor):
            self.assertIn(call("POST", url, {"name": "Nope"}, token=tok)[0], (403, 404))
            self.assertIn(call("PUT", f"/api/modules/{m1}", {"name": "Nope"}, token=tok)[0], (403, 404))
            self.assertIn(call("DELETE", f"/api/modules/{m1}", token=tok)[0], (403, 404))
        self.assertEqual(call("GET", url, token=self.student)[0], 404)
        self.assertEqual(call("PUT", f"/api/modules/{m1}", {"faculty_ids": [999999]}, token=head)[0], 400)
        _, stu = call("GET", "/api/me", token=self.student)
        self.assertEqual(call("PUT", f"/api/modules/{m1}", {"faculty_ids": [stu["id"]]}, token=head)[0], 400)
        # the department form still edits them by name: kept modules keep their faculty
        call("PUT", f"/api/departments/{did}", {"name": "Business Admin Test", "code": "BAT",
                                                "subjects": ["Personal Grooming & Soft Skills", "Sales"]}, token=admin)
        self.assertEqual(names(), ["Personal Grooming & Soft Skills", "Sales"])
        self.assertEqual([m["name"] for m in call("GET", "/api/me/modules", token=f1)[1]], ["Personal Grooming & Soft Skills"])
        # removing a module removes its assignments
        keep = call("GET", url, token=head)[1]["modules"][0]["id"]
        self.assertEqual(call("DELETE", f"/api/modules/{keep}", token=head)[0], 200)
        self.assertEqual(call("GET", "/api/me/modules", token=f1)[1], [])
        for u in (head_id, fac1, fac2):
            call("PUT", f"/api/users/{u}", {"active": False}, token=admin)

    def test_department_and_batch_overview(self):
        admin = login("admin@skillage.in", "admin123")
        dm_head = login("dm.head@skillage.in", "staff123")
        _, me = call("GET", "/api/me", token=dm_head)
        did = me["department_id"]
        s, d = call("GET", f"/api/departments/{did}/overview", token=dm_head)
        self.assertEqual(s, 200, d)
        _, allb = call("GET", "/api/admin/batches", token=admin)
        mine = {b["id"] for b in allb if b["department_id"] == did}
        self.assertEqual({b["id"] for b in d["batches"]}, mine)
        self.assertEqual([h["name"] for h in d["heads"]], [me["name"]])
        # every mentor of the department's batches is listed as a mentor, with the batches they mentor
        mentors = {m["id"]: m for m in d["mentors"]}
        for b in allb:
            if b["department_id"] == did and b["mentor_id"]:
                self.assertIn(b["id"], [x["id"] for x in mentors[b["mentor_id"]]["mentoring"]])
        self.assertTrue(d["faculty"])
        self.assertFalse({f["id"] for f in d["faculty"]} & set(mentors))
        teach = {(t["faculty_id"], t["batch_id"]) for f in d["faculty"] + d["mentors"] for t in f["teaches"]}
        self.assertTrue(all(b in mine for _, b in teach))
        # other departments' heads, faculty and students can't open it; heads and operations can
        self.assertEqual(call("GET", f"/api/departments/{did}/overview", token=self.acc_head)[0], 403)
        self.assertEqual(call("GET", f"/api/departments/{did}/overview", token=self.faculty)[0], 403)
        self.assertEqual(call("GET", f"/api/departments/{did}/overview", token=self.student)[0], 403)
        self.assertEqual(call("GET", f"/api/departments/{did}/overview", token=self.head)[0], 200)
        self.assertEqual(call("GET", "/api/departments/999999/overview", token=admin)[0], 404)
        # a batch's overview report
        bid = d["batches"][0]["id"]
        s, o = call("GET", f"/api/batches/{bid}/overview", token=dm_head)
        self.assertEqual(s, 200, o)
        self.assertEqual(o["batch"]["students"], len(o["students"]))
        self.assertEqual(sum(o["bands"].values()), len(o["students"]))
        self.assertTrue(o["can_see_department"])
        rep = next(r for r in call("GET", "/api/reports/batches", token=dm_head)[1]["rows"] if r["id"] == bid)
        self.assertEqual((o["batch"]["avg_score"], o["batch"]["at_risk"]), (rep["avg_score"], rep["at_risk"]))
        self.assertTrue(all(t["evaluated"] <= o["batch"]["students"] for t in o["tasks"]))
        # the batch's mentor can open it; teachers and students of other batches can't
        mentor_tok = login(next(u["email"] for u in call("GET", "/api/admin/users?kind=staff", token=admin)[1]
                                if u["id"] == d["batches"][0]["mentor_id"]), "staff123")
        s, om = call("GET", f"/api/batches/{bid}/overview", token=mentor_tok)
        self.assertEqual((s, om["can_see_department"]), (200, False))
        other = next(b["id"] for b in allb if b["department_id"] != did)
        self.assertEqual(call("GET", f"/api/batches/{other}/overview", token=dm_head)[0], 404)
        self.assertEqual(call("GET", f"/api/batches/{bid}/overview", token=self.student)[0], 403)
        self.assertEqual(call("GET", f"/api/batches/{bid}/overview", token=self.acc_head)[0], 404)

    def test_module_as_a_teachers_subject(self):
        admin = login("admin@skillage.in", "admin123")
        s, d = call("POST", "/api/departments", {"name": "Hospital Mgmt Test", "code": "HMT", "modes": "offline",
                                                 "subjects": ["Front Office", "Medical Records"]}, token=admin)
        self.assertEqual(s, 200, d)
        s, b = call("POST", "/api/batches", {"name": "HMT Batch", "department_id": d["id"], "mode": "offline", "class_days": [0],
                                             "subjects": ["Front Office"]}, token=admin)
        self.assertEqual(s, 200, b)
        # adding a faculty member with a module that isn't yet a subject of the batch
        s, u = call("POST", "/api/users", {"role": "faculty", "name": "Mod Teacher", "email": "mod.teacher@skillage.in",
                                           "password": "Teach2026x", "batch_id": b["id"], "subject": "medical records"}, token=admin)
        self.assertEqual(s, 200, u)
        bat = next(x for x in call("GET", "/api/admin/batches", token=admin)[1] if x["id"] == b["id"])
        self.assertEqual(sorted(x["subject"] for x in bat["subjects"]), ["Front Office", "Medical Records"])  # module's own spelling
        self.assertEqual([t["faculty_id"] for t in bat["teachers"] if t["subject"] == "Medical Records"], [u["id"]])
        tok = login("mod.teacher@skillage.in", "Teach2026x")
        self.assertEqual([m["name"] for m in call("GET", "/api/me/modules", token=tok)[1]], ["Medical Records"])
        # assigning a teacher to a batch subject that is also a module links them to that module too
        _, ravi = call("GET", "/api/me", token=self.faculty)
        self.assertEqual(call("POST", f"/api/batches/{b['id']}/faculty", {"faculty_id": ravi["id"], "subject": "Front Office"},
                              token=admin)[0], 200)
        self.assertIn("Front Office", [m["name"] for m in call("GET", "/api/me/modules", token=self.faculty)[1]])
        # anything else is still refused, and refused requests change nothing
        self.assertEqual(call("POST", f"/api/batches/{b['id']}/faculty", {"faculty_id": ravi["id"], "subject": "Astronomy"},
                              token=admin)[0], 400)
        s, _ = call("POST", "/api/users", {"role": "faculty", "name": "No Mod", "email": "no.mod@skillage.in", "password": "Teach2026x",
                                           "batch_id": b["id"], "subject": "Astronomy"}, token=admin)
        self.assertEqual(s, 400)
        self.assertFalse(any(x["email"] == "no.mod@skillage.in" for x in call("GET", "/api/admin/users?kind=staff", token=admin)[1]))
        # tidy up: Ravi's assignment would otherwise show up in other tests
        call("DELETE", f"/api/batches/{b['id']}/faculty?faculty_id={ravi['id']}&subject=Front%20Office", token=admin)
        mods = call("GET", f"/api/departments/{d['id']}/modules", token=admin)[1]["modules"]
        fo = next(m for m in mods if m["name"] == "Front Office")
        call("PUT", f"/api/modules/{fo['id']}", {"faculty_ids": []}, token=admin)
        call("PUT", f"/api/users/{u['id']}", {"active": False}, token=admin)

    def test_faculty_in_many_departments_batches_and_modules(self):
        admin = login("admin@skillage.in", "admin123")
        _, meta = call("GET", "/api/meta", token=admin)
        with_batches = [d for d in meta["departments"] if any(b["department_id"] == d["id"] for b in meta["batches"])]
        d1, d2 = with_batches[0], with_batches[1]
        b1 = next(b for b in meta["batches"] if b["department_id"] == d1["id"])
        b2 = next(b for b in meta["batches"] if b["department_id"] == d2["id"])
        s1 = next(x["subject"] for x in meta["batch_subjects"] if x["batch_id"] == b1["id"])
        s2 = next(x["subject"] for x in meta["batch_subjects"] if x["batch_id"] == b2["id"])
        _, m1 = call("POST", f"/api/departments/{d1['id']}/modules", {"name": "Multi Mod A"}, token=admin)
        _, m2 = call("POST", f"/api/departments/{d2['id']}/modules", {"name": "Multi Mod B"}, token=admin)
        _, m3 = call("POST", f"/api/departments/{d2['id']}/modules", {"name": "Multi Mod C"}, token=admin)
        s, u = call("POST", "/api/users", {"role": "faculty", "name": "Many Hats", "email": "many.hats@skillage.in", "password": "Hats2026xx",
                                           "department_ids": [d1["id"], d2["id"]],
                                           "assignments": [{"batch_id": b1["id"], "subject": s1}, {"batch_id": b2["id"], "subject": s2},
                                                           {"batch_id": b2["id"], "subject": "Multi Mod C"}],
                                           "module_ids": [m1["id"], m2["id"]]}, token=admin)
        self.assertEqual(s, 200, u)
        staff = lambda: next(x for x in call("GET", "/api/admin/users?kind=staff", token=admin)[1] if x["id"] == u["id"])
        st = staff()
        self.assertEqual((st["department_id"], st["department_ids"]), (d1["id"], [d1["id"], d2["id"]]))
        # the modules given to them (A, B) are taught in every batch of their department, like the batch assignments
        auto = {(b["id"], "Multi Mod A") for b in meta["batches"] if b["department_id"] == d1["id"]} |                {(b["id"], "Multi Mod B") for b in meta["batches"] if b["department_id"] == d2["id"]}
        self.assertEqual({(t["batch_id"], t["subject"]) for t in st["teaches"]}, {(b1["id"], s1), (b2["id"], s2), (b2["id"], "Multi Mod C")} | auto)
        self.assertEqual({m["id"] for m in st["modules"]}, {m1["id"], m2["id"], m3["id"]})  # C came with its batch subject
        # each department's head sees them (in their staff list and department page)
        tok = login("many.hats@skillage.in", "Hats2026xx")
        self.assertEqual({d["id"] for d in call("GET", "/api/meta", token=tok)[1]["departments"]}, {d1["id"], d2["id"]})
        _, mods = call("GET", "/api/modules", token=admin)
        self.assertTrue({m1["id"], m2["id"], m3["id"]} <= {m["id"] for m in mods})
        self.assertEqual(call("GET", "/api/modules", token=self.faculty)[0], 403)
        for d in (d1, d2):
            o = call("GET", f"/api/departments/{d['id']}/overview", token=admin)[1]
            self.assertIn(u["id"], {x["id"] for x in o["faculty"] + o["mentors"]})
        # editing replaces each list that is sent; what isn't sent stays
        s, _ = call("PUT", f"/api/users/{u['id']}", {"department_ids": [d2["id"]], "assignments": [{"batch_id": b2["id"], "subject": s2}],
                                                    "module_ids": [m2["id"]]}, token=admin)
        self.assertEqual(s, 200)
        st = staff()
        self.assertEqual((st["department_id"], st["department_ids"]), (d2["id"], [d2["id"]]))
        self.assertEqual([(t["batch_id"], t["subject"]) for t in st["teaches"]], [(b2["id"], s2)])
        self.assertEqual({m["id"] for m in st["modules"]}, {m2["id"]})
        self.assertEqual(call("PUT", f"/api/users/{u['id']}", {"name": "Many Hats"}, token=admin)[0], 200)
        self.assertEqual({m["id"] for m in staff()["modules"]}, {m2["id"]})
        # bad input is refused and changes nothing
        for bad in ({"department_ids": [999999]}, {"module_ids": [999999]}, {"assignments": [{"batch_id": b1["id"], "subject": "Astronomy"}]},
                    {"assignments": [{"batch_id": b1["id"]}]}, {"assignments": "x"}):
            self.assertEqual(call("PUT", f"/api/users/{u['id']}", bad, token=admin)[0], 400, bad)
        self.assertEqual({m["id"] for m in staff()["modules"]}, {m2["id"]})
        _, ops = call("GET", "/api/me", token=self.head)
        self.assertEqual(call("PUT", f"/api/users/{ops['id']}", {"module_ids": []}, token=admin)[0], 400)  # not for heads
        call("PUT", f"/api/users/{u['id']}", {"active": False, "assignments": [], "module_ids": []}, token=admin)
        for m in (m1, m2, m3):
            call("DELETE", f"/api/modules/{m['id']}", token=admin)

    def test_faculty_with_several_modules_in_one_batch(self):
        admin = login("admin@skillage.in", "admin123")
        s, d = call("POST", "/api/departments", {"name": "One Batch Dept", "code": "OBD", "modes": "offline",
                                                 "subjects": ["Mod One", "Mod Two", "Mod Three"]}, token=admin)
        _, b = call("POST", "/api/batches", {"name": "OBD Batch", "department_id": d["id"], "mode": "offline", "class_days": [0],
                                             "subjects": ["Mod One"]}, token=admin)
        s, u = call("POST", "/api/users", {"role": "faculty", "name": "Three Mods", "email": "three.mods@skillage.in", "password": "Mods2026xx",
                                           "department_ids": [d["id"]],
                                           "assignments": [{"batch_id": b["id"], "subject": x} for x in ("Mod One", "Mod Two", "Mod Three")]},
                    token=admin)
        self.assertEqual(s, 200, u)
        st = next(x for x in call("GET", "/api/admin/users?kind=staff", token=admin)[1] if x["id"] == u["id"])
        self.assertEqual(sorted(t["subject"] for t in st["teaches"] if t["batch_id"] == b["id"]), ["Mod One", "Mod Three", "Mod Two"])
        self.assertEqual(sorted(m["name"] for m in st["modules"]), ["Mod One", "Mod Three", "Mod Two"])
        bat = next(x for x in call("GET", "/api/admin/batches", token=admin)[1] if x["id"] == b["id"])
        self.assertEqual(sorted(x["subject"] for x in bat["subjects"]), ["Mod One", "Mod Three", "Mod Two"])
        tok = login("three.mods@skillage.in", "Mods2026xx")
        self.assertEqual(len(call("GET", "/api/me/modules", token=tok)[1]), 3)
        o = call("GET", f"/api/batches/{b['id']}/overview", token=admin)[1]
        self.assertEqual(sorted(t["subject"] for t in o["teachers"] if t["id"] == u["id"]), ["Mod One", "Mod Three", "Mod Two"])
        # dropping one module from that batch keeps the other two
        call("PUT", f"/api/users/{u['id']}", {"assignments": [{"batch_id": b["id"], "subject": x} for x in ("Mod One", "Mod Three")]}, token=admin)
        st = next(x for x in call("GET", "/api/admin/users?kind=staff", token=admin)[1] if x["id"] == u["id"])
        self.assertEqual(sorted(t["subject"] for t in st["teaches"]), ["Mod One", "Mod Three"])
        call("PUT", f"/api/users/{u['id']}", {"active": False, "assignments": [], "module_ids": []}, token=admin)

    def test_batch_groups_and_group_wise_grading(self):
        admin = login("admin@skillage.in", "admin123")
        bid = call("GET", "/api/my-batches", token=self.mentor)[1][0]["id"]
        s, r = call("GET", f"/api/batches/{bid}/groups", token=self.mentor)
        self.assertEqual(s, 200, r)
        self.assertTrue(r["can_manage"])
        for g in r["groups"]:  # start clean
            call("DELETE", f"/api/groups/{g['id']}", token=self.mentor)
        studs = [x["id"] for x in call("GET", f"/api/batches/{bid}/groups", token=self.mentor)[1]["ungrouped"]]
        self.assertGreaterEqual(len(studs), 4)
        # group-wise activities need groups first
        s, e = call("POST", "/api/tasks", {"title": "Group pitch", "kind": "class_activity", "batch_id": bid, "max_score": 10,
                                          "group_wise": True}, token=self.mentor)
        self.assertEqual(s, 400, e)
        # the mentor creates a named group with a leader (the leader joins even if not listed)
        s, g = call("POST", f"/api/batches/{bid}/groups", {"name": "Falcons", "leader_id": studs[0], "member_ids": [studs[1]]},
                    token=self.mentor)
        self.assertEqual(s, 200, g)
        self.assertEqual(call("POST", f"/api/batches/{bid}/groups", {"name": "falcons"}, token=self.mentor)[0], 400)
        # faculty and students can't change groups
        self.assertIn(call("POST", f"/api/batches/{bid}/groups", {"name": "X"}, token=self.faculty)[0], (403, 404))
        self.assertIn(call("PUT", f"/api/groups/{g['id']}", {"name": "X"}, token=self.student)[0], (403, 404))
        # the rest are split at random into groups; nobody is left out
        s, a = call("POST", f"/api/batches/{bid}/groups/auto", {"count": 3}, token=self.mentor)
        self.assertEqual(s, 200, a)
        r = call("GET", f"/api/batches/{bid}/groups", token=self.mentor)[1]
        self.assertEqual(len(r["groups"]), 4)
        self.assertEqual(r["ungrouped"], [])
        self.assertTrue(all(x["leader_id"] for x in r["groups"]))
        falcons = next(x for x in r["groups"] if x["id"] == g["id"])
        self.assertEqual(falcons["leader_id"], studs[0])
        self.assertEqual(sorted(m["id"] for m in falcons["members"]), sorted(studs[:2]))
        # moving a student into Falcons takes them out of their old group
        other = next(x for x in r["groups"] if x["id"] != g["id"])
        moved = other["members"][0]["id"]
        self.assertEqual(call("PUT", f"/api/groups/{g['id']}", {"member_ids": studs[:2] + [moved]}, token=self.mentor)[0], 200)
        r = call("GET", f"/api/batches/{bid}/groups", token=self.mentor)[1]
        self.assertEqual(sum(1 for x in r["groups"] for m in x["members"] if m["id"] == moved), 1)
        falcons = next(x for x in r["groups"] if x["id"] == g["id"])
        # a group-wise activity: one mark for Falcons reaches every member
        s, t = call("POST", "/api/tasks", {"title": "Group pitch", "kind": "class_activity", "batch_id": bid, "max_score": 10,
                                          "group_wise": True}, token=self.mentor)
        self.assertEqual(s, 200, t)
        # switchable while nobody is graded; listed under the "group" filter
        self.assertEqual(call("PUT", f"/api/tasks/{t['id']}", {"group_wise": False}, token=self.mentor)[0], 200)
        self.assertNotIn(t["id"], [x["id"] for x in call("GET", "/api/tasks?kind=group", token=self.mentor)[1]])
        self.assertEqual(call("PUT", f"/api/tasks/{t['id']}", {"group_wise": True}, token=self.mentor)[0], 200)
        self.assertIn(t["id"], [x["id"] for x in call("GET", "/api/tasks?kind=group", token=self.mentor)[1]])
        s, ev = call("POST", f"/api/tasks/{t['id']}/evaluate", {"grades": [{"group_id": g["id"], "score": 8, "feedback": "Strong"}]},
                     token=self.mentor)
        self.assertEqual(s, 200, ev)
        self.assertEqual(call("PUT", f"/api/tasks/{t['id']}", {"group_wise": False}, token=self.mentor)[0], 400)  # graded: locked
        self.assertEqual(ev["evaluated"], len(falcons["members"]))
        task = call("GET", f"/api/tasks/{t['id']}", token=self.mentor)[1]
        self.assertTrue(task["group_wise"])
        self.assertEqual(len(task["groups"]), 4)
        fm = {m["id"] for m in falcons["members"]}
        for row_ in task["roster"]:
            if row_["student_id"] in fm:
                self.assertEqual((row_["score"], row_["group_id"]), (8, g["id"]))
            else:
                self.assertIsNone(row_["score"])
        # renaming and changing the leader
        self.assertEqual(call("PUT", f"/api/groups/{g['id']}", {"name": "Eagles", "leader_id": moved}, token=self.mentor)[0], 200)
        r = call("GET", f"/api/batches/{bid}/groups", token=self.mentor)[1]
        eg = next(x for x in r["groups"] if x["id"] == g["id"])
        self.assertEqual((eg["name"], eg["leader_id"]), ("Eagles", moved))
        call("DELETE", f"/api/tasks/{t['id']}", token=self.mentor)
        for x in r["groups"]:
            self.assertEqual(call("DELETE", f"/api/groups/{x['id']}", token=self.mentor)[0], 200)
        # a student sees their own group
        me = call("GET", "/api/me", token=self.student)[1]
        call("POST", f"/api/batches/{me['batch_id']}/groups/auto", {"count": 4}, token=admin)
        mine = call("GET", "/api/me/groups", token=self.student)[1]
        self.assertEqual(len(mine), 1)
        self.assertIn(me["id"], [m["id"] for m in mine[0]["members"]])
        sr = call("GET", f"/api/batches/{me['batch_id']}/groups", token=self.student)[1]
        self.assertFalse(sr["can_manage"])
        self.assertEqual(sr["my_group_id"], mine[0]["id"])
        self.assertNotIn("ungrouped", sr)
        for x in sr["groups"]:
            call("DELETE", f"/api/groups/{x['id']}", token=admin)

    def test_leave_requests_go_to_the_mentor(self):
        from datetime import date, timedelta
        bid = call("GET", "/api/my-batches", token=self.mentor)[1][0]["id"]
        sheet = call("GET", f"/api/batches/{bid}/attendance", token=self.mentor)[1]
        who = sheet["students"][-1]
        stu = login(who["name"].lower().replace(" ", ".") + "@student.skillage.in", "student123")
        today = date.fromisoformat(sheet["today"])
        mon = today - timedelta(days=21 + today.weekday())  # a Monday three weeks back: Mon, Tue, Wed are class days
        d1, d2, d3 = [(mon + timedelta(days=n)).isoformat() for n in (0, 1, 2)]
        # bad requests
        self.assertEqual(call("POST", "/api/leaves", {"from_day": d1, "to_day": d3}, token=stu)[0], 400)  # no reason
        self.assertEqual(call("POST", "/api/leaves", {"from_day": d3, "to_day": d1, "reason": "x"}, token=stu)[0], 400)
        self.assertEqual(call("POST", "/api/leaves", {"from_day": d1, "to_day": (today + timedelta(days=20)).isoformat(),
                                                      "reason": "x"}, token=stu)[0], 400)  # over 30 days
        self.assertEqual(call("POST", "/api/leaves", {"from_day": d1, "reason": "x"}, token=self.mentor)[0], 403)
        # already marked: absent on d1 (becomes leave), present on d2 (kept)
        call("POST", f"/api/batches/{bid}/attendance", {"day": d1, "records": [{"student_id": who["id"], "status": "absent"}]}, token=self.mentor)
        call("POST", f"/api/batches/{bid}/attendance", {"day": d2, "records": [{"student_id": who["id"], "status": "present"}]}, token=self.mentor)
        import base64
        pdf = b"%PDF-1.4 medical certificate %%EOF"
        doc = {"name": "certificate.pdf", "data": base64.b64encode(pdf).decode()}
        bad = {"name": "note.html", "data": base64.b64encode(b"<script>alert(1)</script>").decode()}
        self.assertEqual(call("POST", "/api/leaves", {"from_day": d1, "to_day": d3, "reason": "Fever", "document": bad}, token=stu)[0], 400)
        s, lv = call("POST", "/api/leaves", {"from_day": d1, "to_day": d3, "reason": "Fever", "document": doc}, token=stu)
        self.assertEqual((s, lv["status"], lv["batch_id"], lv["doc_name"], lv["doc_size"]), (200, "pending", bid, "certificate.pdf", len(pdf)), lv)
        self.assertNotIn("data", lv)
        # the mentor (and the student) can open the document; another student can't
        s, body = call("GET", f"/api/leaves/{lv['id']}/document", token=self.mentor, raw=True)
        self.assertEqual((s, body.encode()), (200, pdf))
        self.assertEqual(call("GET", f"/api/leaves/{lv['id']}/document", token=stu, raw=True)[0], 200)
        self.assertEqual(call("GET", f"/api/leaves/{lv['id']}/document", token=self.student)[0], 404)
        unread = call("GET", "/api/notifications/unread-count", token=stu)[1]["unread"]
        self.assertEqual(call("POST", "/api/leaves", {"from_day": d3, "reason": "again"}, token=stu)[0], 400)  # overlaps
        # it reaches the mentor (with a count for the menu); others can't decide
        self.assertGreaterEqual(call("GET", "/api/leaves/pending-count", token=self.mentor)[1]["pending"], 1)
        mine = next(x for x in call("GET", "/api/leaves", token=self.mentor)[1] if x["id"] == lv["id"])
        self.assertTrue(mine["can_decide"] and mine["for_me"])
        self.assertEqual(mine["days"], 3)
        self.assertNotIn(lv["id"], [x["id"] for x in call("GET", "/api/leaves", token=self.student)[1]])
        self.assertEqual(call("PUT", f"/api/leaves/{lv['id']}", {"status": "approved"}, token=self.faculty)[0], 403)
        self.assertEqual(call("PUT", f"/api/leaves/{lv['id']}", {"status": "maybe"}, token=self.mentor)[0], 400)
        s, r = call("PUT", f"/api/leaves/{lv['id']}", {"status": "approved", "reply": "Get well soon"}, token=self.mentor)
        self.assertEqual((s, r["status"], r["marked"], r["reply"]), (200, "approved", 2, "Get well soon"), r)
        for day, want in ((d1, "leave"), (d2, "present"), (d3, "leave")):
            st = call("GET", f"/api/batches/{bid}/attendance?day={day}", token=self.mentor)[1]
            self.assertEqual(next(x for x in st["students"] if x["id"] == who["id"])["status"], want, day)
        # the student is notified
        n = call("GET", "/api/notifications", token=stu)[1]
        self.assertEqual(n["unread"], unread + 1)
        self.assertEqual((n["items"][0]["kind"], n["items"][0]["link"]), ("leave_approved", "/attendance"))
        self.assertIn("approved", n["items"][0]["title"])
        self.assertIn("Get well soon", n["items"][0]["body"])
        self.assertEqual(call("POST", "/api/notifications/read", {"ids": [n["items"][0]["id"]]}, token=self.mentor)[1]["unread"],
                         call("GET", "/api/notifications/unread-count", token=self.mentor)[1]["unread"])  # not theirs: no change
        self.assertEqual(call("POST", "/api/notifications/read", {}, token=stu)[1]["unread"], 0)
        self.assertEqual(call("PUT", f"/api/leaves/{lv['id']}", {"status": "rejected"}, token=self.mentor)[0], 400)
        self.assertEqual(call("POST", f"/api/leaves/{lv['id']}/cancel", token=stu)[0], 400)
        mine = call("GET", "/api/leaves", token=stu)[1]
        self.assertEqual((mine[0]["status"], mine[0]["decided_by_name"] is not None), ("approved", True))
        # a later one: cancelled by the student; another rejected by a head
        later = (today + timedelta(days=5)).isoformat()
        l2 = call("POST", "/api/leaves", {"from_day": later, "reason": "Family function"}, token=stu)[1]
        self.assertEqual(call("POST", f"/api/leaves/{l2['id']}/cancel", token=self.mentor)[0], 403)
        self.assertEqual(call("POST", f"/api/leaves/{l2['id']}/cancel", token=stu)[0], 200)
        l3 = call("POST", "/api/leaves", {"from_day": later, "reason": "Family function"}, token=stu)[1]
        s, r = call("PUT", f"/api/leaves/{l3['id']}", {"status": "rejected", "reply": "Exam that day"}, token=self.head)
        self.assertEqual((s, r["status"], r["marked"]), (200, "rejected", 0))
        # the admin doesn't see or handle leave requests
        admin = login("admin@skillage.in", "admin123")
        self.assertEqual(call("GET", "/api/leaves", token=admin)[1], [])
        self.assertEqual(call("GET", "/api/leaves/pending-count", token=admin)[1]["pending"], 0)
        self.assertEqual(call("GET", f"/api/leaves/{lv['id']}/document", token=admin)[0], 404)
        self.assertEqual(call("PUT", f"/api/leaves/{l3['id']}", {"status": "approved"}, token=admin)[0], 403)
        n = call("GET", "/api/notifications", token=stu)[1]
        self.assertEqual((n["unread"], n["items"][0]["kind"]), (1, "leave_rejected"))
        self.assertEqual(call("GET", f"/api/leaves/{l3['id']}/document", token=stu)[0], 404)  # none attached

    def test_batch_modules_coverage_and_who_sees_what(self):
        meta = call("GET", "/api/meta", token=self.head)[1]
        me_m = call("GET", "/api/me", token=self.mentor)[1]
        me_f = call("GET", "/api/me", token=self.faculty)[1]
        bid = next(b["id"] for b in meta["batches"] if b.get("mentor_id") == me_m["id"])
        mine_subjects = {x["subject"] for x in meta["faculty_batches"] if x["batch_id"] == bid and x["faculty_id"] == me_f["id"]}
        self.assertTrue(mine_subjects)
        other = next(x["subject"] for x in meta["faculty_batches"] if x["batch_id"] == bid and x["faculty_id"] != me_f["id"]
                     and x["subject"] not in mine_subjects)
        # the batch's own module order: the mentor sets it, faculty can't
        s, mods = call("GET", f"/api/batches/{bid}/modules", token=self.mentor)
        self.assertEqual((s, mods["can_edit"]), (200, True), mods)
        self.assertFalse(call("GET", f"/api/batches/{bid}/modules", token=self.faculty)[1]["can_edit"])
        names = [m["subject"] for m in mods["modules"]]
        new = list(reversed(names)) + ["Website Planning"]
        url = f"/api/batches/{bid}/modules"
        self.assertEqual(call("PUT", url, {"modules": new}, token=self.faculty)[0], 403)
        self.assertEqual(call("PUT", url, {"modules": new[1:]}, token=self.mentor)[0], 400)  # drops a module with a teacher
        self.assertEqual(call("PUT", url, {"modules": []}, token=self.mentor)[0], 400)
        s, r = call("PUT", url, {"modules": new + ["website planning"]}, token=self.mentor)
        self.assertEqual((s, r["modules"]), (200, new), r)
        cat = call("GET", f"/api/module-catalog?batch_id={bid}", token=self.mentor)[1][0]
        self.assertEqual([m["subject"] for m in cat["modules"]], new)
        self.assertEqual(([m["number"] for m in cat["modules"]][:2], cat["can_manage"], cat["own_modules_only"]), ([1, 2], True, False))
        # the mentor marks modules covered in a past month (no classes on the timetable)
        this = call("GET", f"/api/batches/{bid}/module-ratings", token=self.head)[1]["this_month"]
        y, m = int(this[:4]), int(this[5:])
        y, m = (y - 1, m + 9) if m <= 3 else (y, m - 3)
        pm = f"{y}-{m:02d}"
        cov = f"/api/batches/{bid}/module-coverage"
        self.assertEqual(call("POST", cov, {"month": pm, "subject": other}, token=self.faculty)[0], 403)
        self.assertEqual(call("POST", cov, {"month": pm, "subject": "Underwater basket weaving"}, token=self.mentor)[0], 400)
        self.assertEqual(call("POST", cov, {"month": "2999-01", "subject": other}, token=self.mentor)[0], 400)
        mine_one = sorted(mine_subjects)[0]
        for subj in (other, mine_one, "Website Planning"):
            s, r = call("POST", cov, {"month": pm, "subject": subj.upper()}, token=self.mentor)
            self.assertEqual((s, r["subject"]), (200, subj), r)
        rows_ = {m["subject"]: m for m in call("GET", f"/api/module-catalog?batch_id={bid}&month={pm}", token=self.mentor)[1][0]["modules"]}
        self.assertEqual((rows_[other]["marked"], rows_[other]["sessions"], rows_[other]["status"]), (True, 0, "overdue"))
        # faculty see only their own modules: catalog, evaluations, the sheet
        fcat = call("GET", f"/api/module-catalog?batch_id={bid}&month={pm}", token=self.faculty)[1][0]
        self.assertTrue(fcat["own_modules_only"])
        self.assertNotIn(other, [m["subject"] for m in fcat["modules"]])
        self.assertIn(mine_one, [m["subject"] for m in fcat["modules"]])
        evs = call("GET", f"/api/module-evaluations?batch_id={bid}&month={pm}", token=self.faculty)[1]
        self.assertEqual({e["subject"] for e in evs}, {mine_one})
        self.assertEqual({e["subject"] for e in call("GET", f"/api/module-evaluations?batch_id={bid}&month={pm}", token=self.mentor)[1]},
                         {other, mine_one, "Website Planning"})
        sheet = call("GET", f"/api/batches/{bid}/module-ratings?month={pm}", token=self.faculty)[1]
        self.assertEqual([x["subject"] for x in sheet["modules"]], [mine_one])
        self.assertTrue(sheet["modules"][0]["can_rate"])
        # a head evaluates the other module; the faculty don't see it on the profile, the mentor does
        sid = sheet["students"][-1]["id"]  # not one the other module test checks
        rurl = f"/api/batches/{bid}/module-ratings"
        for subj in (other, mine_one):
            s, r = call("POST", rurl, {"month": pm, "subject": subj, "ratings": [{"student_id": sid, "engagement": 4, "understanding": 4}]}, token=self.head)
            self.assertEqual(s, 200, r)
        fprof = {x["subject"] for x in call("GET", f"/api/students/{sid}", token=self.faculty)[1]["module_ratings"]["items"] if x["month"] == pm}
        mprof = {x["subject"] for x in call("GET", f"/api/students/{sid}", token=self.mentor)[1]["module_ratings"]["items"] if x["month"] == pm}
        self.assertEqual((fprof, mprof), ({mine_one}, {other, mine_one}))
        # once evaluated, a marked module stays covered; one not evaluated can be unmarked
        self.assertEqual(call("POST", cov, {"month": pm, "subject": other, "covered": False}, token=self.mentor)[0], 400)
        self.assertEqual(call("POST", cov, {"month": pm, "subject": "Website Planning", "covered": False}, token=self.mentor)[0], 200)
        self.assertNotIn("Website Planning", {e["subject"] for e in call("GET", f"/api/module-evaluations?batch_id={bid}&month={pm}",
                                                                         token=self.mentor)[1]})
        # put the order back for the other tests
        self.assertEqual(call("PUT", url, {"modules": names}, token=self.head)[0], 200)

    def test_deactivated_teacher_is_not_a_modules_faculty(self):
        admin = login("admin@skillage.in", "admin123")
        meta = call("GET", "/api/meta", token=admin)[1]
        fb = next(x for x in meta["faculty_batches"] if x["faculty_name"] == "Ravi Shankar")
        bid, subject = fb["batch_id"], fb["subject"]
        s, r = call("POST", "/api/users", {"role": "faculty", "name": "Old Duplicate", "email": "old.duplicate@skillage.in",
                                           "password": "Teach2026x", "batch_id": bid, "subject": subject}, token=admin)
        self.assertEqual(s, 200, r)
        uid = r["id"]
        fac = lambda: next(m for m in call("GET", f"/api/module-catalog?batch_id={bid}", token=admin)[1][0]["modules"]
                           if m["subject"] == subject)["faculty"]
        self.assertIn("Old Duplicate", [f["name"] for f in fac()])
        self.assertEqual(call("PUT", f"/api/users/{uid}", {"active": False}, token=admin)[0], 200)
        # like the Staff page, a deactivated account no longer counts: not the module's faculty, not a teacher anywhere
        self.assertEqual([f["name"] for f in fac()], ["Ravi Shankar"])
        meta = call("GET", "/api/meta", token=admin)[1]
        self.assertNotIn("Old Duplicate", [x["faculty_name"] for x in meta["faculty_batches"]])
        ov = call("GET", f"/api/batches/{bid}/overview", token=admin)[1]
        self.assertNotIn("Old Duplicate", [t["name"] for t in ov["teachers"]])
        mods = call("GET", f"/api/batches/{bid}/modules", token=admin)[1]["modules"]
        self.assertEqual([f["name"] for f in next(m for m in mods if m["subject"] == subject)["faculty"]], ["Ravi Shankar"])

    def test_module_assignment_flows_to_batches_and_profiles(self):
        admin = login("admin@skillage.in", "admin123")
        meta = call("GET", "/api/meta", token=admin)[1]
        did = next(b["department_id"] for b in meta["batches"] if b["name"].startswith("DM"))
        bids = sorted(b["id"] for b in meta["batches"] if b["department_id"] == did)
        s, u = call("POST", "/api/users", {"role": "faculty", "name": "Module Flow", "email": "module.flow@skillage.in",
                                           "password": "Flow2026xx", "department_ids": [did]}, token=admin)
        self.assertEqual(s, 200, u)
        fid = u["id"]
        teaches = lambda: sorted((t["batch_id"], t["subject"]) for t in
                                 next(x for x in call("GET", "/api/admin/users?kind=staff", token=admin)[1] if x["id"] == fid)["teaches"])
        # a new module goes on every batch of the department; given to nobody, it stays unassigned
        _, m = call("POST", f"/api/departments/{did}/modules", {"name": "Flow Module"}, token=admin)
        bm = lambda name: [x for x in call("GET", "/api/meta", token=admin)[1]["batch_modules"] if x["subject"] == name]
        self.assertEqual(sorted(x["batch_id"] for x in bm("Flow Module")), bids)
        self.assertTrue(all(not x["faculty"] for x in bm("Flow Module")))
        self.assertEqual(teaches(), [])
        # the admin gives the module to them: it shows on their profile as taught in every batch, and on the batches
        self.assertEqual(call("PUT", f"/api/modules/{m['id']}", {"faculty_ids": [fid]}, token=admin)[0], 200)
        self.assertEqual(teaches(), [(b, "Flow Module") for b in bids])
        self.assertTrue(all([f["id"] for f in x["faculty"]] == [fid] for x in bm("Flow Module")))
        ftok = login("module.flow@skillage.in", "Flow2026xx")
        fmeta = call("GET", "/api/meta", token=ftok)[1]
        self.assertTrue(set(bids) <= {b["id"] for b in fmeta["batches"]})
        self.assertEqual(sorted(x["batch_id"] for x in fmeta["batch_modules"] if x["mine"]), bids)
        # renaming the module carries over to the batches
        self.assertEqual(call("PUT", f"/api/modules/{m['id']}", {"name": "Flow Module 2"}, token=admin)[0], 200)
        self.assertEqual(teaches(), [(b, "Flow Module 2") for b in bids])
        # a new batch of the department starts with the module and its teacher
        s, nb = call("POST", "/api/batches", {"name": "DM Flow Batch", "department_id": did, "mode": "offline",
                                              "class_days": [0, 1], "subjects": ["Flow Module 2"]}, token=admin)
        self.assertEqual(s, 200, nb)
        self.assertIn((nb["id"], "Flow Module 2"), teaches())
        # taking the module away removes the teaching
        self.assertEqual(call("PUT", f"/api/modules/{m['id']}", {"faculty_ids": []}, token=admin)[0], 200)
        self.assertEqual(teaches(), [])
        # giving it on their profile does the same
        self.assertEqual(call("PUT", f"/api/users/{fid}", {"module_ids": [m["id"]]}, token=admin)[0], 200)
        self.assertEqual(sorted(teaches()), sorted([(b, "Flow Module 2") for b in bids] + [(nb["id"], "Flow Module 2")]))
        self.assertEqual(call("PUT", f"/api/users/{fid}", {"module_ids": []}, token=admin)[0], 200)
        self.assertEqual(teaches(), [])
        # tidy up
        call("DELETE", f"/api/modules/{m['id']}", token=admin)
        call("DELETE", f"/api/batches/{nb['id']}", token=admin)
        call("PUT", f"/api/users/{fid}", {"active": False}, token=admin)

    def test_attendance_counts_in_the_overall_score(self):
        meta = call("GET", "/api/meta", token=self.head)[1]
        me_m = call("GET", "/api/me", token=self.mentor)[1]
        bid = next(b["id"] for b in meta["batches"] if b.get("mentor_id") == me_m["id"])
        sheet = call("GET", f"/api/batches/{bid}/attendance", token=self.mentor)[1]
        sid = sheet["students"][0]["id"]
        for day, st in (("2026-01-05", "present"), ("2026-01-06", "absent"), ("2026-01-07", "late"), ("2026-01-08", "leave")):
            s, r = call("POST", f"/api/batches/{bid}/attendance", {"day": day, "records": [{"student_id": sid, "status": st}]}, token=self.mentor)
            self.assertEqual(s, 200, r)
        d = call("GET", f"/api/students/{sid}", token=self.head)[1]
        self.assertIsNotNone(d["attendance_pct"])
        self.assertGreater(d["attendance_days"], 0)
        parts = [v for v in (d["activity_hour_pct"], d["module_pct"], d["attendance_pct"]) if v is not None]
        self.assertAlmostEqual(d["composite"], sum(parts) / len(parts), delta=0.15)  # equal weights by default
        self.assertEqual(float(meta["settings"]["w_attendance"]), 0.5)

    def test_team_ranking(self):
        me = call("GET", "/api/me", token=self.mentor)[1]
        meta = call("GET", "/api/meta", token=self.head)[1]
        bid = next(b["id"] for b in meta["batches"] if b.get("mentor_id") == me["id"])
        r = call("GET", f"/api/batches/{bid}/groups", token=self.mentor)[1]
        if not r["groups"]:
            self.assertEqual(call("POST", f"/api/batches/{bid}/groups/auto", {"count": 3}, token=self.mentor)[0], 200)
            r = call("GET", f"/api/batches/{bid}/groups", token=self.mentor)[1]
        rank = r["ranking"]
        self.assertEqual(sorted(g["id"] for g in rank), sorted(g["id"] for g in r["groups"]))
        scored = [g for g in rank if g["score"] is not None]
        self.assertTrue(scored)
        self.assertEqual([g["position"] for g in scored], list(range(1, len(scored) + 1)))
        self.assertEqual([g["score"] for g in scored], sorted((g["score"] for g in scored), reverse=True))
        # a team's score is its scored members' average overall score
        top = r["groups"][[g["id"] for g in r["groups"]].index(scored[0]["id"])]
        comps = [call("GET", f"/api/students/{m['id']}", token=self.mentor)[1]["composite"] for m in top["members"]]
        comps = [x for x in comps if x is not None]
        self.assertAlmostEqual(scored[0]["score"], sum(comps) / len(comps), delta=0.11)
        self.assertEqual(scored[0]["best"]["id"] in [m["id"] for m in top["members"]], True)

    def test_activity_shows_module_giver_and_evaluator(self):
        me = call("GET", "/api/me", token=self.mentor)[1]
        meta = call("GET", "/api/meta", token=self.head)[1]
        bid = next(b["id"] for b in meta["batches"] if b.get("mentor_id") == me["id"])
        mods = [m for m in meta["batch_modules"] if m["batch_id"] == bid and m["faculty"]]
        mod = mods[0]
        teacher = mod["faculty"][0]["id"]
        s, t = call("POST", "/api/tasks", {"title": "Who did what", "kind": "class_activity", "batch_id": bid,
                                           "category": mod["subject"], "max_score": 10, "weight": 1}, self.mentor)
        self.assertEqual(s, 200, t)
        tid = t["id"]
        d = call("GET", f"/api/tasks/{tid}", token=self.mentor)[1]
        self.assertEqual((d["category"], d["created_by"], d["evaluated_by_names"]), (mod["subject"], me["id"], []))
        self.assertTrue(d["can_edit"] and d["can_change_giver"])
        self.assertIn(teacher, [g["id"] for g in d["givers"]])
        # evaluated: the task, its list row and each mark say who entered it
        stu = d["roster"][0]["student_id"]
        self.assertEqual(call("POST", f"/api/tasks/{tid}/evaluate", {"grades": [{"student_id": stu, "score": 7}]}, self.mentor)[0], 200)
        d = call("GET", f"/api/tasks/{tid}", token=self.mentor)[1]
        self.assertEqual(d["evaluated_by_names"], [me["name"]])
        self.assertEqual(next(r for r in d["roster"] if r["student_id"] == stu)["evaluated_by_name"], me["name"])
        row_ = next(x for x in call("GET", f"/api/tasks?batch_id={bid}", token=self.mentor)[1] if x["id"] == tid)
        self.assertEqual(row_["evaluated_by_names"], [me["name"]])
        # the mentor corrects who gave it (a teacher of its module), but not to just anyone
        self.assertEqual(call("PUT", f"/api/tasks/{tid}", {"created_by": stu}, token=self.mentor)[0], 400)
        self.assertEqual(call("PUT", f"/api/tasks/{tid}", {"created_by": teacher}, token=self.mentor)[0], 200)
        self.assertEqual(call("GET", f"/api/tasks/{tid}", token=self.mentor)[1]["created_by"], teacher)
        # ...and who evaluated it: every mark is then recorded as entered by them
        self.assertEqual(call("PUT", f"/api/tasks/{tid}", {"evaluated_by": stu}, token=self.mentor)[0], 400)
        self.assertEqual(call("PUT", f"/api/tasks/{tid}", {"evaluated_by": teacher}, token=self.mentor)[0], 200)
        d = call("GET", f"/api/tasks/{tid}", token=self.mentor)[1]
        self.assertEqual(next(r for r in d["roster"] if r["student_id"] == stu)["evaluated_by"], teacher)
        self.assertEqual(len(d["evaluated_by_names"]), 1)
        self.assertNotEqual(d["evaluated_by_names"], [me["name"]])
        # and the module
        if len(mods) > 1:
            self.assertEqual(call("PUT", f"/api/tasks/{tid}", {"category": mods[1]["subject"]}, token=self.mentor)[0], 200)
            self.assertEqual(call("GET", f"/api/tasks/{tid}", token=self.mentor)[1]["category"], mods[1]["subject"])

    def test_mentor_marks_work_as_submitted(self):
        me = call("GET", "/api/me", token=self.mentor)[1]
        meta = call("GET", "/api/meta", token=self.head)[1]
        bid = next(b["id"] for b in meta["batches"] if b.get("mentor_id") == me["id"])
        tasks = [x for x in call("GET", "/api/tasks", token=self.mentor)[1] if x["batch_id"] == bid and x["kind"] == "assignment"]
        t = None
        for x in tasks:
            d = call("GET", f"/api/tasks/{x['id']}", token=self.mentor)[1]
            if not d.get("group_wise") and any(not r["submitted_at"] for r in d["roster"]):
                t = d
                break
        self.assertIsNotNone(t, "no assignment with a missing submission in the mentor's batch")
        self.assertTrue(t["can_mark_submitted"])
        missing = [r["student_id"] for r in t["roster"] if not r["submitted_at"]]
        a = missing[0]
        url = f"/api/tasks/{t['id']}/mark-submitted"
        # it can't be graded until it is marked as submitted
        call("POST", f"/api/tasks/{t['id']}/evaluate", {"grades": [{"student_id": a, "score": 5}]}, self.mentor)
        row_of = lambda sid: next(r for r in call("GET", f"/api/tasks/{t['id']}", token=self.mentor)[1]["roster"] if r["student_id"] == sid)
        self.assertIsNone(row_of(a)["score"])
        # only the batch's mentor (or a head)
        self.assertIn(call("POST", url, {"student_ids": [a]}, token=self.faculty)[0], (403, 404))
        self.assertEqual(call("POST", url, {"student_ids": [a]}, token=self.student)[0], 403)
        s, r = call("POST", url, {"student_ids": [a]}, token=self.mentor)
        self.assertEqual((s, r.get("changed")), (200, 1), r)
        self.assertIsNotNone(row_of(a)["submitted_at"])
        self.assertEqual(call("POST", url, {"student_ids": [999999]}, token=self.mentor)[0], 403)
        # undo while ungraded; then mark again and grade it
        self.assertEqual(call("POST", url, {"student_ids": [a], "submitted": False}, token=self.mentor)[0], 200)
        self.assertIsNone(row_of(a)["submitted_at"])
        call("POST", url, {"student_ids": missing}, token=self.mentor)
        self.assertTrue(all(row_of(x)["submitted_at"] for x in missing))
        s, r = call("POST", f"/api/tasks/{t['id']}/evaluate", {"grades": [{"student_id": a, "score": 5}]}, self.mentor)
        self.assertEqual((s, r["evaluated"]), (200, 1), r)
        self.assertEqual(row_of(a)["score"], 5)
        self.assertEqual(call("POST", url, {"student_ids": [a], "submitted": False}, token=self.mentor)[0], 400)  # graded
        # a student's own submission is never undone here
        own = next((r["student_id"] for r in t["roster"] if r["submitted_at"] and r["score"] is None), None)
        if own:
            self.assertEqual(call("POST", url, {"student_ids": [own], "submitted": False}, token=self.mentor)[0], 400)

    def test_mentor_enters_module_marks_after_the_deadline(self):
        me = call("GET", "/api/me", token=self.mentor)[1]
        meta = call("GET", "/api/meta", token=self.head)[1]
        bid = next(b["id"] for b in meta["batches"] if b.get("mentor_id") == me["id"])
        fb = next(x for x in meta["faculty_batches"] if x["batch_id"] == bid and x["faculty_id"] != me["id"])
        subject, fid = fb["subject"], fb["faculty_id"]
        this = call("GET", f"/api/batches/{bid}/module-ratings", token=self.head)[1]["this_month"]
        y, m = int(this[:4]), int(this[5:])
        pm = f"{y - 1}-12" if m == 1 else f"{y}-{m - 1:02d}"
        for month in (pm, this):  # a class of the module last month and this month
            r = call("POST", "/api/events", {"title": subject, "subject": subject, "kind": "class", "batch_id": bid, "host_id": fid,
                                             "force": True, "start_at": f"{month}-01T07:00", "end_at": f"{month}-01T07:30"}, self.head)[1]
            self.assertTrue(r["created"], r)
        url = f"/api/batches/{bid}/module-ratings"
        sheet = lambda month: call("GET", f"{url}?month={month}", token=self.mentor)[1]
        mod = lambda month: next(x for x in sheet(month)["modules"] if x["subject"].lower() == subject.lower())
        stu = sheet(pm)["students"][0]["id"]
        body = lambda month: {"month": month, "subject": subject, "ratings": [{"student_id": stu, "engagement": 4, "understanding": 4}]}
        # before the deadline it is the faculty's to do
        self.assertFalse(mod(this)["can_rate"])
        self.assertEqual(call("POST", url, body(this), token=self.mentor)[0], 403)
        # once the deadline has passed, the batch's mentor can upload the marks (they count as late)
        self.assertTrue(mod(pm)["can_rate"])
        s, r = call("POST", url, body(pm), token=self.mentor)
        self.assertEqual((s, r.get("saved")), (200, 1), r)
        self.assertTrue(mod(pm)["ratings"][str(stu)]["late"])
        # (a mentor of another batch still can't: see test_module_ratings_from_the_timetable)

    def test_module_ratings_from_the_timetable(self):
        import calendar
        module_end = lambda m: f"{m}-{calendar.monthrange(int(m[:4]), int(m[5:]))[1]:02d}"
        meta = call("GET", "/api/meta", token=self.head)[1]
        fb = next(x for x in meta["faculty_batches"] if x["faculty_id"] == call("GET", "/api/me", token=self.faculty)[1]["id"])
        bid, subject, fid = fb["batch_id"], fb["subject"], fb["faculty_id"]
        s, now = call("GET", f"/api/batches/{bid}/module-ratings", token=self.head)
        self.assertEqual(s, 200, now)
        y, m = int(now["this_month"][:4]), int(now["this_month"][5:])
        pm = f"{y - 1}-12" if m == 1 else f"{y}-{m - 1:02d}"
        # a class held last month, booked with its module; another whose title is the module's name
        for day, ev in (("10", {"title": "Session 4", "subject": subject}), ("12", {"title": subject.upper()})):
            r = call("POST", "/api/events", dict(ev, kind="class", batch_id=bid, host_id=fid, force=True,
                                                 start_at=f"{pm}-{day}T10:00", end_at=f"{pm}-{day}T11:00"), self.head)[1]
            self.assertTrue(r["created"], r)
        s, mr = call("GET", f"/api/batches/{bid}/module-ratings?month={pm}", token=self.faculty)
        self.assertEqual(s, 200, mr)
        mod = next(x for x in mr["modules"] if x["subject"].lower() == subject.lower())
        self.assertTrue(mod["can_rate"])
        self.assertGreaterEqual(mod["sessions"], 2)
        self.assertIn(fid, [f["id"] for f in mod["faculty"]])
        self.assertEqual((mod["status"], mod["due"], mod["activity_on"]), ("overdue", module_end(pm), False))  # last month, nothing done
        self.assertEqual([c["key"] for c in mr["criteria"]], ["engagement", "activity", "understanding"])
        a, b = mr["students"][0]["id"], mr["students"][1]["id"]
        url = f"/api/batches/{bid}/module-ratings"
        ok = {"month": pm, "subject": subject, "ratings": [{"student_id": a, "engagement": 5, "understanding": 4, "note": "Strong"},
                                                            {"student_id": b, "engagement": "2", "understanding": 3}]}
        # who and what can't be evaluated
        self.assertEqual(call("GET", f"{url}?month={pm}", token=self.student)[0], 404)
        self.assertEqual(call("POST", url, ok, token=self.student)[0], 403)
        self.assertEqual(call("POST", url, ok, token=self.mentor)[0], 403)  # only the assigned faculty (or a head)
        for bad in ({"engagement": 6, "understanding": 3}, {"engagement": 0, "understanding": 3},
                    {"engagement": 2.5, "understanding": 3}, {"engagement": 4}):
            self.assertEqual(call("POST", url, dict(ok, ratings=[dict(bad, student_id=a)]), token=self.faculty)[0], 400, bad)
        self.assertEqual(call("POST", url, dict(ok, subject="Underwater basket weaving"), token=self.faculty)[0], 400)
        self.assertEqual(call("POST", url, dict(ok, month="2999-01"), token=self.faculty)[0], 400)
        s, r = call("POST", url, ok, token=self.faculty)
        self.assertEqual((s, r["saved"]), (200, 2), r)
        get = lambda: next(x for x in call("GET", f"{url}?month={pm}", token=self.faculty)[1]["modules"] if x["subject"].lower() == subject.lower())
        mod = get()
        ra = mod["ratings"][str(a)]
        self.assertEqual((mod["rated"], mod["avg_pct"], mod["late"], mod["status"]), (2, 70, 2, "overdue"))  # (90 + 50) / 2; entered after the month
        self.assertEqual((ra["total"], ra["max"], ra["pct"], ra["note"], ra["late"]), (9, 10, 90, "Strong", True))
        # the faculty turns on activity submission: it then needs a mark, and counts out of 15
        self.assertEqual(call("POST", url + "/activity", {"month": pm, "subject": subject, "on": True}, token=self.mentor)[0], 403)
        self.assertEqual(call("POST", url + "/activity", {"month": pm, "subject": subject, "on": True}, token=self.faculty)[0], 200)
        mod = get()
        self.assertEqual((mod["activity_on"], mod["rated"]), (True, 0))  # both now miss the activity mark
        self.assertEqual(call("POST", url, ok, token=self.faculty)[0], 400)
        ok["ratings"][0]["activity"] = 3
        ok["ratings"][1]["activity"] = 1
        self.assertEqual(call("POST", url, ok, token=self.faculty)[1]["saved"], 2)
        mod = get()
        self.assertEqual((mod["rated"], mod["ratings"][str(a)]["total"], mod["ratings"][str(a)]["max"], mod["ratings"][str(a)]["pct"]), (2, 12, 15, 80))
        # it reaches the student's profile and the batch report
        prof = call("GET", f"/api/students/{a}", token=self.head)[1]["module_ratings"]
        item = next(x for x in prof["items"] if (x["month"], x["subject"]) == (pm, subject))
        self.assertEqual((item["engagement"], item["activity"], item["understanding"], item["total"], item["max"], item["late"]), (5, 3, 4, 12, 15, True))
        # the overall score (and so the rank) blends Modules, Activity hour and Attendance, equally by default
        d = call("GET", f"/api/students/{a}", token=self.head)[1]
        self.assertEqual((d["module_pct"], d["module_evals"]), (80.0, 1))
        self.assertIsNotNone(d["activity_hour_pct"])
        parts = [v for v in (d["activity_hour_pct"], 80, d["attendance_pct"]) if v is not None]
        self.assertAlmostEqual(d["composite"], sum(parts) / len(parts), delta=0.11)
        s, st = call("PUT", "/api/settings", {"w_activity_hour": 1, "w_modules": 0, "w_attendance": 0}, token=self.head)
        self.assertEqual(s, 200, st)
        self.assertAlmostEqual(call("GET", f"/api/students/{a}", token=self.head)[1]["composite"], d["activity_hour_pct"], delta=0.11)
        call("PUT", "/api/settings", {"w_activity_hour": 0.5, "w_modules": 0.5, "w_attendance": 0.5}, token=self.head)
        ov = call("GET", f"/api/batches/{bid}/overview", token=self.head)[1]
        month = next(x for x in ov["modules_covered"] if x["month"] == pm)
        self.assertEqual(next(x for x in month["modules"] if x["subject"].lower() == subject.lower())["rated"], 2)
        self.assertEqual(next(x for x in ov["students"] if x["id"] == a)["module_pct"], 80)
        todo = call("GET", "/api/module-ratings/todo", token=self.faculty)[1]
        mine = next(x for x in todo if (x["batch_id"], x["month"], x["subject"].lower()) == (bid, pm, subject.lower()))
        self.assertEqual((mine["status"], mine["pending"]), ("overdue", mine["students"] - 2))
        self.assertEqual(todo[0]["status"], "overdue")  # overdue ones come first
        # the Modules view of Tasks & Evaluation lists it, with filters
        lst = call("GET", f"/api/module-evaluations?batch_id={bid}&month={pm}", token=self.faculty)[1]
        it = next(x for x in lst if x["subject"].lower() == subject.lower())
        self.assertEqual((it["mine"], it["can_rate"], it["rated"], it["status"]), (True, True, 2, "overdue"))
        self.assertIn(it["subject"], [x["subject"] for x in call("GET", "/api/module-evaluations?status=overdue&mine=1", token=self.faculty)[1]])
        self.assertNotIn(it["subject"], [x["subject"] for x in call("GET", f"/api/module-evaluations?batch_id={bid}&month={pm}&status=complete",
                                                                     token=self.faculty)[1]])
        self.assertEqual(call("GET", "/api/module-evaluations", token=self.student)[1], [])
        # every module of the batch with its assigned faculty, and that month's evaluation
        cat = call("GET", f"/api/module-catalog?batch_id={bid}&month={pm}", token=self.faculty)[1]
        self.assertEqual([b["batch_id"] for b in cat], [bid])
        cm = next(x for x in cat[0]["modules"] if x["subject"].lower() == subject.lower())
        self.assertIn(fid, [f["id"] for f in cm["faculty"]])
        self.assertEqual((cm["status"], cm["rated"], cm["mine"]), ("overdue", 2, True))
        others = [x for x in cat[0]["modules"] if x["status"] == "not_taught"]
        self.assertTrue(all(x["sessions"] == 0 for x in others))
        mine_only = call("GET", f"/api/module-catalog?batch_id={bid}&month={pm}&mine=1", token=self.faculty)[1]
        self.assertTrue(all(m["mine"] for b in mine_only for m in b["modules"]))
        self.assertEqual(call("GET", "/api/module-catalog", token=self.student)[1], [])
        # all marks blank clears a student
        s, r = call("POST", url, dict(ok, ratings=[{"student_id": b}]), token=self.faculty)
        self.assertEqual((s, r["cleared"]), (200, 1), r)

    def test_attendance_with_times(self):
        from datetime import date, timedelta
        bid = call("GET", "/api/my-batches", token=self.mentor)[1][0]["id"]
        s, sheet = call("GET", f"/api/batches/{bid}/attendance", token=self.mentor)
        self.assertEqual(s, 200, sheet)
        self.assertTrue(sheet["can_mark"])
        day = (date.fromisoformat(sheet["today"]) - timedelta(days=1)).isoformat()
        ids = [x["id"] for x in sheet["students"]]
        self.assertGreaterEqual(len(ids), 4)
        recs = [{"student_id": ids[0], "status": "present", "check_in": "09:02", "check_out": "16:30"},
                {"student_id": ids[1], "status": "late", "check_in": "09:41", "note": "bus"},
                {"student_id": ids[2], "status": "absent", "check_in": "09:00"},  # times dropped for absent
                {"student_id": ids[3], "status": "leave"}]
        s, r = call("POST", f"/api/batches/{bid}/attendance", {"day": day, "records": recs}, token=self.mentor)
        self.assertEqual((s, r.get("saved")), (200, 4), r)
        sheet = call("GET", f"/api/batches/{bid}/attendance?day={day}", token=self.mentor)[1]
        by = {x["id"]: x for x in sheet["students"]}
        self.assertEqual((by[ids[0]]["status"], by[ids[0]]["check_in"], by[ids[0]]["check_out"]), ("present", "09:02", "16:30"))
        self.assertEqual((by[ids[1]]["status"], by[ids[1]]["note"]), ("late", "bus"))
        self.assertIsNone(by[ids[2]]["check_in"])
        self.assertTrue(by[ids[0]]["marked_at"] and by[ids[0]]["marked_by_name"])
        self.assertEqual(sheet["summary"]["pct"], round(100 * 2 / 3, 1))  # leave doesn't count against
        # bad input
        self.assertEqual(call("POST", f"/api/batches/{bid}/attendance", {"day": day, "records": [
            {"student_id": ids[0], "status": "present", "check_in": "9am"}]}, token=self.mentor)[0], 400)
        self.assertEqual(call("POST", f"/api/batches/{bid}/attendance", {"day": day, "records": [
            {"student_id": ids[0], "status": "present", "check_in": "10:00", "check_out": "09:00"}]}, token=self.mentor)[0], 400)
        future = (date.fromisoformat(sheet["today"]) + timedelta(days=2)).isoformat()
        self.assertEqual(call("POST", f"/api/batches/{bid}/attendance", {"day": future, "records": recs}, token=self.mentor)[0], 400)
        # clearing a mark
        r = call("POST", f"/api/batches/{bid}/attendance", {"day": day, "records": [{"student_id": ids[3], "status": ""}]},
                 token=self.mentor)[1]
        self.assertEqual(r["cleared"], 1)
        # report
        rep = call("GET", f"/api/batches/{bid}/attendance/report?from={day}&to={day}", token=self.mentor)[1]
        st = {x["id"]: x for x in rep["students"]}
        self.assertEqual((st[ids[0]]["present"], st[ids[0]]["pct"], st[ids[0]]["first_in"]), (1, 100.0, "09:02"))
        self.assertEqual(st[ids[2]]["pct"], 0.0)
        self.assertEqual(rep["days"][0]["day"], day)
        # students and outsiders can't read or mark the batch sheet
        self.assertEqual(call("GET", f"/api/batches/{bid}/attendance", token=self.student)[0], 404)
        me = call("GET", "/api/me", token=self.student)[1]
        mine = call("GET", "/api/me/attendance", token=self.student)[1]
        self.assertIn("summary", mine)
        # staff take attendance only in their own batches; a mentor's mentored batches come first
        admin_tok = login("admin@skillage.in", "admin123")
        mb = call("GET", "/api/attendance/batches", token=self.mentor)[1]
        mentored = {x["id"] for x in call("GET", "/api/my-batches", token=self.mentor)[1]}
        self.assertEqual({x["id"] for x in mb if x["mine"]}, mentored)
        mentor_visible = {x["id"] for x in call("GET", "/api/meta", token=self.mentor)[1]["batches"]}
        self.assertEqual({x["id"] for x in mb}, mentor_visible)
        fb = call("GET", "/api/attendance/batches", token=self.faculty)[1]
        visible = {x["id"] for x in call("GET", "/api/meta", token=self.faculty)[1]["batches"]}
        self.assertEqual({x["id"] for x in fb}, visible)
        self.assertEqual({x["id"] for x in fb if x["mine"]}, visible)
        all_batches = {x["id"] for x in call("GET", "/api/attendance/batches", token=admin_tok)[1]}
        outside = sorted(all_batches - visible)[0]
        self.assertEqual(call("GET", f"/api/batches/{outside}/attendance", token=self.faculty)[0], 404)
        self.assertEqual(call("POST", f"/api/batches/{outside}/attendance", {"day": day, "records": []},
                              token=self.faculty)[0], 404)
        s, r = call("POST", f"/api/batches/{bid}/attendance", {"day": day, "records": recs[:1]}, token=self.faculty)
        self.assertEqual(s, 200, r)
        self.assertEqual(call("GET", "/api/attendance/batches", token=self.student)[0], 403)
        # a student sees their own marks
        admin = login("admin@skillage.in", "admin123")
        call("POST", f"/api/batches/{me['batch_id']}/attendance", {"day": day, "records": [
            {"student_id": me["id"], "status": "late", "check_in": "10:05"}]}, token=admin)
        mine = call("GET", "/api/me/attendance", token=self.student)[1]
        self.assertEqual((mine["records"][0]["day"], mine["records"][0]["status"], mine["records"][0]["check_in"]), (day, "late", "10:05"))
        self.assertFalse(mine["info"]["late_warning"])  # one late day: no warning yet
        # late two days in a row: a warning on their profile (and in the batch sheet / report)
        before = (date.fromisoformat(day) - timedelta(days=1)).isoformat()
        call("POST", f"/api/batches/{me['batch_id']}/attendance", {"day": before, "records": [
            {"student_id": me["id"], "status": "late", "check_in": "10:20"}]}, token=admin)
        mine = call("GET", "/api/me/attendance", token=self.student)[1]
        self.assertEqual((mine["info"]["late_warning"], mine["info"]["late_streak"], mine["info"]["late_days"]), (True, 2, [day, before]))
        prof = call("GET", f"/api/students/{me['id']}", token=admin)[1]
        self.assertTrue(prof["attendance"]["late_warning"])
        self.assertEqual(prof["attendance"]["min_pct"], 90)
        sheet = call("GET", f"/api/batches/{me['batch_id']}/attendance?day={day}", token=admin)[1]
        self.assertEqual(next(x for x in sheet["students"] if x["id"] == me["id"])["late_streak"], 2)
        rep = call("GET", f"/api/batches/{me['batch_id']}/attendance/report?from={before}&to={day}", token=admin)[1]
        self.assertEqual(next(x for x in rep["students"] if x["id"] == me["id"])["late_streak"], 2)
        # coming on time ends the streak
        call("POST", f"/api/batches/{me['batch_id']}/attendance", {"day": sheet["today"], "records": [
            {"student_id": me["id"], "status": "present", "check_in": "09:00"}]}, token=admin)
        self.assertFalse(call("GET", "/api/me/attendance", token=self.student)[1]["info"]["late_warning"])

    def _raw(self, method, path, body=None, headers=None):
        """Request with full control over headers; returns (status, json, response headers)."""
        req = urllib.request.Request(BASE + path, method=method,
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Content-Type": "application/json", **(headers or {})})
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.loads(r.read() or b"{}"), r.headers
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}"), e.headers

    def test_cookie_session_and_csrf(self):
        s, r, h = self._raw("POST", "/api/login", {"email": "ravi@skillage.in", "password": "staff123"})
        self.assertEqual(s, 200)
        self.assertNotIn("token", r)  # the browser never sees the session token
        cookies = h.get_all("Set-Cookie")
        sess = next(c for c in cookies if c.startswith("sk_session="))
        csrf = next(c for c in cookies if c.startswith("sk_csrf="))
        self.assertIn("HttpOnly", sess)
        self.assertIn("SameSite=Lax", sess)
        self.assertNotIn("HttpOnly", csrf)
        jar = "; ".join(c.split(";")[0] for c in (sess, csrf))
        csrf_val = csrf.split(";")[0].split("=", 1)[1]
        # reading works with the cookie alone
        self.assertEqual(self._raw("GET", "/api/me", headers={"Cookie": jar})[0], 200)
        # a change without the CSRF header is refused; with it, allowed
        body = {"title": "CSRF probe", "body": "x", "scope": "batch", "scope_value": 1}
        _, meta = call("GET", "/api/meta", token=self.faculty)
        body["scope_value"] = meta["batches"][0]["id"]
        self.assertEqual(self._raw("POST", "/api/announcements", body, {"Cookie": jar})[0], 403)
        self.assertEqual(self._raw("POST", "/api/announcements", body, {"Cookie": jar, "X-CSRF-Token": "wrong"})[0], 403)
        self.assertEqual(self._raw("POST", "/api/announcements", body, {"Cookie": jar, "X-CSRF-Token": csrf_val})[0], 200)
        # the old ?token= query login is gone
        tok = login("ravi@skillage.in", "staff123")
        self.assertEqual(call("GET", f"/api/me?token={tok}")[0], 401)
        # logout clears the cookies and ends the session
        s, _, h = self._raw("POST", "/api/logout", {}, {"Cookie": jar, "X-CSRF-Token": csrf_val})
        self.assertTrue(any(c.startswith("sk_session=;") for c in h.get_all("Set-Cookie")))
        self.assertEqual(self._raw("GET", "/api/me", headers={"Cookie": jar})[0], 401)

    def test_a_student_is_signed_in_on_one_device_only(self):
        email = "pooja.das@student.skillage.in"  # a student no other test signs in as
        phone = login(email, "student123")
        self.assertEqual(call("GET", "/api/me", token=phone)[0], 200)
        laptop = login(email, "student123")  # signing in on another device ...
        self.assertEqual(call("GET", "/api/me", token=laptop)[0], 200)
        s, r = call("GET", "/api/me", token=phone)  # ... signs the first one out, and it is told why
        self.assertEqual(s, 401)
        self.assertIn("signed in on another device", r["error"])
        self.assertEqual(call("POST", "/api/attendance/device", {"device_id": "x" * 24}, token=phone)[0], 401)
        # signing in on the first device again moves the student back there
        phone = login(email, "student123")
        self.assertEqual(call("GET", "/api/me", token=phone)[0], 200)
        self.assertEqual(call("GET", "/api/me", token=laptop)[0], 401)
        # a session that simply ended (sign-out) gets the usual answer
        self.assertEqual(call("POST", "/api/logout", {}, token=phone)[0], 200)
        s, r = call("GET", "/api/me", token=phone)
        self.assertEqual((s, r["error"]), (401, "Please log in."))
        # staff can still be signed in on several devices (a laptop and the classroom PC)
        a, b = login("ravi@skillage.in", "staff123"), login("ravi@skillage.in", "staff123")
        self.assertEqual(call("GET", "/api/me", token=a)[0], 200)
        self.assertEqual(call("GET", "/api/me", token=b)[0], 200)

    def test_security_headers(self):
        s, _, h = self._raw("GET", "/api/config")
        self.assertIn("default-src 'self'", h["Content-Security-Policy"])
        self.assertEqual(h["X-Frame-Options"], "DENY")
        self.assertEqual(h["X-Content-Type-Options"], "nosniff")
        self.assertEqual(h["Cache-Control"], "no-store")

    def test_login_rate_limit(self):
        email = "mohan@skillage.in"
        for _ in range(5):
            self.assertEqual(call("POST", "/api/login", {"email": email, "password": "nope"})[0], 401)
        s, r = call("POST", "/api/login", {"email": email, "password": "staff123"})
        self.assertEqual(s, 429, r)  # even the right password waits once the account is locked
        self.assertIn("wait", r["error"])
        # other accounts from the same address are unaffected
        self.assertEqual(call("POST", "/api/login", {"email": "lavanya@skillage.in", "password": "staff123"})[0], 200)

    def test_password_change_and_first_login(self):
        admin = login("admin@skillage.in", "admin123")
        _, staff = call("GET", "/api/admin/users?kind=staff", token=admin)
        megha = next(u for u in staff if u["email"] == "megha@skillage.in")
        s, pw = call("POST", f"/api/users/{megha['id']}/password", {}, token=admin)
        self.assertEqual(s, 200)
        tok = login("megha@skillage.in", pw["password"])
        _, me = call("GET", "/api/me", token=tok)
        self.assertTrue(me["must_change_password"])
        # rules: too short, letters+numbers, wrong current password
        self.assertEqual(call("POST", "/api/me/password", {"current": pw["password"], "new": "short1"}, tok)[0], 400)
        self.assertEqual(call("POST", "/api/me/password", {"current": pw["password"], "new": "onlyletters"}, tok)[0], 400)
        self.assertEqual(call("POST", "/api/me/password", {"current": "wrong", "new": "GoodPass2026"}, tok)[0], 400)
        self.assertEqual(call("POST", "/api/me/password", {"current": pw["password"], "new": "GoodPass2026"}, tok)[0], 200)
        _, me = call("GET", "/api/me", token=tok)
        self.assertFalse(me["must_change_password"])
        login("megha@skillage.in", "GoodPass2026")
        # forgot-password says it isn't set up when no email service is configured
        s, r = call("POST", "/api/password/forgot", {"email": "megha@skillage.in"})
        self.assertEqual(s, 400)
        self.assertFalse(call("GET", "/api/config")[1]["password_reset"])
        self.assertEqual(call("POST", "/api/password/reset", {"token": "made-up", "password": "Another2026"})[0], 400)

    def test_reset_token_flow(self):
        from server import db, security
        c = db.connect()
        try:
            uid = c.execute("SELECT id FROM users WHERE email = ?", ("anita@skillage.in",)).fetchone()[0]
            token = security.create_reset(c, uid)
            c.commit()
        finally:
            c.close()
        self.assertEqual(call("POST", "/api/password/reset", {"token": token, "password": "weak"})[0], 400)
        # a rejected attempt doesn't burn the link
        self.assertEqual(call("POST", "/api/password/reset", {"token": token, "password": "Fresh2026pass"})[0], 200)
        self.assertEqual(call("POST", "/api/password/reset", {"token": token, "password": "Again2026pass"})[0], 400)
        login("anita@skillage.in", "Fresh2026pass")

    def test_audit_log_and_import_chunks(self):
        admin = login("admin@skillage.in", "admin123")
        _, meta = call("GET", "/api/meta", token=admin)
        b = meta["batches"][0]
        rows = "\n".join(f"Chunk Person {i},chunk{i}@student.skillage.in" for i in range(60))
        s, r = call("POST", "/api/users/import", {"csv": rows, "batch_id": b["id"]}, token=admin)
        self.assertEqual(s, 400)  # more than one chunk in a single request
        s, r = call("POST", "/api/users/import", {"csv": "Late Joiner,late@student.skillage.in", "batch_id": b["id"],
                                                  "line_offset": 50}, token=admin)
        self.assertEqual(s, 200, r)
        self.assertEqual(r["created"][0]["line"], 51)
        _, log = call("GET", "/api/admin/audit", token=admin)
        top = log["items"][0]
        self.assertEqual(top["action"], "import_students")
        self.assertEqual(top["user_name"], "System Admin")
        self.assertNotIn("password", top["detail"] or "")
        self.assertEqual(call("GET", "/api/admin/audit", token=self.faculty)[0], 403)

    def test_assistant_daily_limit_and_cron(self):
        admin = login("admin@skillage.in", "admin123")
        self.assertEqual(call("PUT", "/api/settings", {"ai_daily_limit": "2"}, admin)[0], 200)
        try:
            tok = login("vikram.mentor@skillage.in", "staff123")
            for _ in range(2):
                self.assertEqual(call("POST", "/api/assistant/ask", {"question": "pending evaluations"}, tok)[0], 200)
            s, r = call("POST", "/api/assistant/ask", {"question": "pending evaluations"}, tok)
            self.assertEqual(s, 429)
        finally:
            call("PUT", "/api/settings", {"ai_daily_limit": "100"}, admin)
        s, r = call("GET", "/api/cron/cleanup")
        self.assertEqual(s, 200)
        self.assertIn("sessions", r["removed"])
        self.assertGreater(r["scored_students"], 50)  # the day's scores are worked out ahead of time

    def test_zz_admin_builds_structure_and_it_flows_everywhere(self):
        admin = login("admin@skillage.in", "admin123")
        # non-managers are refused
        self.assertEqual(call("POST", "/api/batches", {"name": "X"}, token=self.faculty)[0], 403)
        self.assertEqual(call("GET", "/api/admin/overview", token=self.mentor)[0], 403)
        s, d = call("POST", "/api/departments", {"name": "Cloud Computing", "code": "cc"}, token=admin)
        self.assertEqual(s, 200, d)
        dept = d["id"]
        self.assertEqual(call("POST", "/api/departments", {"name": "Cloud 2", "code": "CC"}, token=admin)[0], 400)
        s, m = call("POST", "/api/users", {"role": "mentor", "name": "Meera Nair", "email": "meera.mentor@skillage.in"}, token=admin)
        self.assertEqual(s, 200, m)
        self.assertTrue(m["generated"] and m["password"])
        base = {"name": "CC Online 1", "department_id": dept, "mode": "online", "mentor_id": m["id"]}
        # class days and at least one subject are required; a student count is never taken from the form
        self.assertEqual(call("POST", "/api/batches", {**base, "subjects": ["AWS"]}, token=admin)[0], 400)
        self.assertEqual(call("POST", "/api/batches", {**base, "class_days": [0, 2]}, token=admin)[0], 400)
        self.assertEqual(call("POST", "/api/batches", {**base, "class_days": [9], "subjects": ["AWS"]}, token=admin)[0], 400)
        s, b = call("POST", "/api/batches", {**base, "class_days": [0, 2, 4], "subjects": ["AWS", "Azure", "aws"],
                                             "students": 40}, token=admin)
        self.assertEqual(s, 200, b)
        bid = b["id"]
        _, ab = call("GET", "/api/admin/batches", token=admin)
        nb = next(x for x in ab if x["id"] == bid)
        self.assertEqual(nb["class_days"], [0, 2, 4])
        self.assertEqual([x["subject"] for x in nb["subjects"]], ["AWS", "Azure"])
        self.assertEqual(nb["students"], 0)
        _, ov = call("GET", "/api/admin/overview", token=admin)
        self.assertIn("CC Online 1: AWS has no teacher", [x["text"] for x in ov["issues"]])
        # only mentors and faculty can be a batch's mentor (not heads or students)
        _, head = call("GET", "/api/me", token=self.head)
        self.assertEqual(call("PUT", f"/api/batches/{bid}", {"mentor_id": head["id"]}, token=admin)[0], 400)
        s, f = call("POST", "/api/users", {"role": "faculty", "name": "Kiran Rao", "email": "kiran.rao.new@skillage.in",
                                           "password": "kiran123", "batch_id": bid, "subject": "AWS"}, token=admin)
        self.assertEqual(s, 200, f)
        # assigning them again (e.g. already assigned through the module) is accepted and adds nothing
        s, r = call("POST", f"/api/batches/{bid}/faculty", {"faculty_id": f["id"], "subject": "AWS"}, token=admin)
        self.assertEqual((s, r.get("already")), (200, True))
        # teachers can only be given one of the batch's own subjects
        self.assertEqual(call("POST", f"/api/batches/{bid}/faculty", {"faculty_id": f["id"], "subject": "GCP"}, token=admin)[0], 400)
        self.assertEqual(call("POST", f"/api/batches/{bid}/faculty", {"faculty_id": f["id"], "subject": "Azure"}, token=admin)[0], 200)
        # a subject with a teacher can't be dropped; adding one works
        self.assertEqual(call("PUT", f"/api/batches/{bid}", {"subjects": ["AWS"]}, token=admin)[0], 400)
        self.assertEqual(call("PUT", f"/api/batches/{bid}", {"subjects": ["AWS", "Azure", "GCP"], "class_days": "0,1"}, token=admin)[0], 200)
        _, km = call("GET", "/api/meta", token=admin)
        self.assertIn("GCP", [x["subject"] for x in km["batch_subjects"] if x["batch_id"] == bid])
        s, st = call("POST", "/api/users", {"role": "student", "name": "Arjun Das", "email": "arjun@student.skillage.in",
                                            "batch_id": bid, "password": "arjun123"}, token=admin)
        self.assertEqual(s, 200, st)
        self.assertTrue(st["roll_no"].startswith("CC"))
        self.assertEqual(call("POST", "/api/users", {"role": "student", "name": "Dup", "email": "ARJUN@student.skillage.in",
                                                     "batch_id": bid}, token=admin)[0], 400)
        s, imp = call("POST", "/api/users/import", {"csv": "name,email,batch\nZara Ali,zara@student.skillage.in,CC Online 1\n"
                                                           "Bad Row,not-an-email,CC Online 1\nNo Batch,nb@x.in,Nowhere"},
                      token=admin)
        self.assertEqual(s, 200)
        self.assertEqual(len(imp["created"]), 1)
        self.assertEqual(len(imp["errors"]), 2)
        # new people can log in and see the new structure
        kiran = login("kiran.rao.new@skillage.in", "kiran123")
        _, meta = call("GET", "/api/meta", token=kiran)
        self.assertEqual([x["name"] for x in meta["batches"]], ["CC Online 1"])
        _, d = call("GET", "/api/dashboard", token=kiran)
        self.assertEqual(d["stats"]["students"], 2)
        meera = login("meera.mentor@skillage.in", m["password"])
        _, br = call("GET", "/api/reports/batches", token=meera)
        self.assertEqual([x["name"] for x in br["rows"]], ["CC Online 1"])
        arjun = login("arjun@student.skillage.in", "arjun123")
        self.assertEqual(call("GET", "/api/me", token=arjun)[1]["batch_name"], "CC Online 1")
        _, hb = call("GET", "/api/reports/batches", token=self.head)
        self.assertIn("CC Online 1", [x["name"] for x in hb["rows"]])
        # deactivate: login refused, student drops out of counts
        self.assertEqual(call("PUT", f"/api/users/{st['id']}", {"active": False}, token=admin)[0], 200)
        self.assertEqual(call("POST", "/api/login", {"email": "arjun@student.skillage.in", "password": "arjun123"})[0], 401)
        self.assertEqual(call("GET", "/api/dashboard", token=kiran)[1]["stats"]["students"], 1)
        # password reset works, admin cannot deactivate themself, academic head cannot touch admin
        _, pw = call("POST", f"/api/users/{f['id']}/password", {}, token=admin)
        login("kiran.rao.new@skillage.in", pw["password"])
        _, me = call("GET", "/api/me", token=admin)
        self.assertEqual(call("PUT", f"/api/users/{me['id']}", {"active": False}, token=admin)[0], 400)
        self.assertEqual(call("POST", f"/api/users/{me['id']}/password", {}, token=self.head)[0], 403)
        # non-empty batches and departments are protected
        self.assertEqual(call("DELETE", f"/api/batches/{bid}", token=admin)[0], 400)
        self.assertEqual(call("DELETE", f"/api/departments/{dept}", token=admin)[0], 400)
        _, ov = call("GET", "/api/admin/overview", token=admin)
        self.assertIn("CC Online 1", [x["name"] for x in ov["batches"]])

    def test_all_five_reports(self):
        for kind in ("mentors", "faculty", "students", "batches", "departments"):
            s, r = call("GET", f"/api/reports/{kind}", token=self.head)
            self.assertEqual(s, 200, kind)
            self.assertTrue(r["rows"], kind)
            s, csv = call("GET", f"/api/reports/{kind}.csv", token=self.head, raw=True)
            self.assertEqual(s, 200)
            self.assertGreater(len(csv.splitlines()), 1)
        s, r = call("GET", "/api/reports/mentors", token=self.head)
        self.assertTrue(all(m["activities_total"] > 0 for m in r["rows"]))

    def test_department_head_scope(self):
        h = self.acc_head
        _, me = call("GET", "/api/me", token=h)
        _, meta = call("GET", "/api/meta", token=h)
        acc = meta["departments"]
        self.assertEqual([d["name"] for d in acc], ["Accounting"])
        acc_batches = {b["id"] for b in meta["batches"]}
        self.assertTrue(acc_batches)
        self.assertTrue(all(b["department_name"] == "Accounting" for b in meta["batches"]))
        # staff list (used for hosts etc.) only has Accounting staff
        _, hm = call("GET", "/api/meta", token=self.head)
        acc_staff = {fb["faculty_id"] for fb in hm["faculty_batches"] if fb["batch_id"] in acc_batches} | \
                    {b["mentor_id"] for b in hm["batches"] if b["id"] in acc_batches}
        self.assertTrue({s["id"] for s in meta["staff"]} <= acc_staff | {s["id"] for s in hm["staff"] if s["department_id"] == me["department_id"]})
        self.assertLess(len(meta["staff"]), len(hm["staff"]))
        # every report: batches, students, faculty, mentors, departments stay inside Accounting
        _, r = call("GET", "/api/reports/batches", token=h)
        self.assertTrue(r["rows"]) and self.assertTrue(all(b["department_name"] == "Accounting" for b in r["rows"]))
        _, r = call("GET", "/api/reports/students", token=h)
        self.assertTrue(r["rows"])
        self.assertTrue(all(x["batch_id"] in acc_batches for x in r["rows"]))
        _, r = call("GET", "/api/reports/faculty", token=h)
        self.assertEqual({x["department_name"] for x in r["rows"]}, {"Accounting"})
        _, r = call("GET", "/api/reports/departments", token=h)
        self.assertEqual([x["name"] for x in r["rows"]], ["Accounting"])
        _, r = call("GET", "/api/reports/mentors", token=h)
        self.assertTrue(all(all(b["id"] in acc_batches for b in m["batches"]) for m in r["rows"]))
        # tasks and timetable: only Accounting batches (plus institute-wide / Accounting events)
        _, t = call("GET", "/api/tasks", token=h)
        self.assertTrue(t) and self.assertTrue(all(x["batch_id"] in acc_batches for x in t))
        _, ev = call("GET", "/api/events?from=2000-01-01&to=2100-01-01", token=h)
        self.assertTrue(ev)
        for e in ev:
            self.assertTrue(e["batch_id"] in acc_batches or (e["batch_id"] is None and e["department_id"] in (None, me["department_id"])), e)
        # a student from another department is off limits
        _, all_students = call("GET", "/api/reports/students", token=self.head)
        other = next(x for x in all_students["rows"] if x["batch_id"] not in acc_batches)
        self.assertEqual(call("GET", f"/api/students/{other['id']}", token=h)[0], 403)
        # announcements: general + Accounting only (no batch, role or other-department ones)
        _, ann = call("GET", "/api/announcements", token=h)
        self.assertTrue(ann)
        for a in ann:
            self.assertTrue(a["scope"] == "all" or (a["scope"] == "department" and a["scope_value"] == str(me["department_id"])), a)
        self.assertIn("GST filing workshop", [a["title"] for a in ann])
        self.assertNotIn("Campaign showcase registrations open", [a["title"] for a in ann])

    def test_accounting_is_offline_only(self):
        admin = login("admin@skillage.in", "admin123")
        _, meta = call("GET", "/api/meta", token=admin)
        acc = next(d for d in meta["departments"] if d["name"] == "Accounting")
        self.assertEqual(acc["modes"], "offline")
        base = {"department_id": acc["id"], "class_days": [0, 1, 2], "subjects": ["Tally Prime"]}
        s, r = call("POST", "/api/batches", {**base, "name": "ACC Online X", "mode": "online"}, token=admin)
        self.assertEqual(s, 400, r)
        self.assertIn("offline", r["error"])
        acc_b = next(b for b in meta["batches"] if b["department_id"] == acc["id"])
        self.assertEqual(call("PUT", f"/api/batches/{acc_b['id']}", {"mode": "online"}, token=admin)[0], 400)
        # Digital Marketing runs both; it can't drop "online" while it has an online batch
        dm = next(d for d in meta["departments"] if d["name"] == "Digital Marketing")
        self.assertEqual(dm["modes"], "online,offline")
        self.assertEqual(call("PUT", f"/api/departments/{dm['id']}", {"name": dm["name"], "code": dm["code"], "modes": ["offline"]}, token=admin)[0], 400)

    def test_best_students_everywhere(self):
        s, b = call("GET", "/api/best", token=self.head)
        self.assertIsNotNone(b["skillage"])
        self.assertIsNotNone(b["online"])
        self.assertIsNotNone(b["offline"])
        self.assertEqual(len(b["departments"]), 3)
        self.assertEqual(len(b["batches"]), 6)
        s, lb = call("GET", "/api/leaderboard?scope=skillage&mode=offline", token=self.head)
        self.assertTrue(all(x["mode"] == "offline" for x in lb))
        self.assertEqual([x["position"] for x in lb], list(range(1, len(lb) + 1)))

    def test_event_conflict_detection(self):
        s, meta = call("GET", "/api/meta", token=self.head)
        b = meta["batches"][0]
        ev = {"title": "Extra class", "kind": "class", "batch_id": b["id"],
              "start_at": "2099-03-02T10:00", "end_at": "2099-03-02T11:00"}
        s, r = call("POST", "/api/events", ev, self.head)
        self.assertTrue(r["created"])
        s, r = call("POST", "/api/events", dict(ev, start_at="2099-03-02T10:30", end_at="2099-03-02T11:30"), self.head)
        self.assertFalse(r["created"])
        self.assertTrue(r["conflicts"])
        s, r = call("POST", "/api/events", dict(ev, start_at="2099-03-02T10:30", end_at="2099-03-02T11:30", force=True), self.head)
        self.assertTrue(r["created"])

    def test_event_mode_and_location(self):
        s, meta = call("GET", "/api/meta", token=self.head)
        b = meta["batches"][0]
        ev = {"title": "Morning shift", "kind": "class", "batch_id": b["id"], "start_at": "2099-04-06T10:00",
              "end_at": "2099-04-06T12:30", "mode": "online", "location": "  London  "}
        s, r = call("POST", "/api/events", ev, self.head)
        self.assertTrue(r["created"], r)
        s, got = call("GET", "/api/events?from=2099-04-06&to=2099-04-07", token=self.head)
        mine = [e for e in got if e["id"] == r["id"]][0]
        self.assertEqual((mine["mode"], mine["location"]), ("online", "London"))
        # no mode given: the batch's own mode
        s, r = call("POST", "/api/events", dict(ev, mode=None, start_at="2099-04-07T10:00", end_at="2099-04-07T12:30"), self.head)
        got = call("GET", "/api/events?from=2099-04-07&to=2099-04-08", token=self.head)[1]
        self.assertEqual([e for e in got if e["id"] == r["id"]][0]["mode"], b["mode"])
        s, r = call("POST", "/api/events", dict(ev, mode="hybrid", start_at="2099-04-08T10:00", end_at="2099-04-08T12:30"), self.head)
        self.assertEqual(s, 400)
        s, r = call("POST", "/api/events", dict(ev, location="x" * 201, start_at="2099-04-08T10:00", end_at="2099-04-08T12:30"), self.head)
        self.assertEqual(s, 400)

    def test_repeating_session(self):
        s, meta = call("GET", "/api/meta", token=self.head)
        b = meta["batches"][0]
        fb = [x for x in meta["faculty_batches"] if x["batch_id"] == b["id"]][0]
        # Wed 2099-06-03 to Tue 2099-06-09, Mon-Fri: Wed, Thu, Fri, Mon, Tue
        ev = {"title": fb["subject"], "kind": "class", "batch_id": b["id"], "host_id": fb["faculty_id"],
              "subject": fb["subject"], "start_at": "2099-06-03T10:00", "end_at": "2099-06-03T12:30",
              "repeat": {"days": [0, 1, 2, 3, 4], "until": "2099-06-09"}}
        s, r = call("POST", "/api/events", ev, self.head)
        self.assertEqual(s, 200, r)
        self.assertTrue(r["created"], r)
        self.assertEqual(r["count"], 5)
        got = call("GET", f"/api/events?from=2099-06-01&to=2099-06-12&batch_id={b['id']}", token=self.head)[1]
        series = sorted((e["start_at"], e["end_at"]) for e in got if e["id"] in r["ids"])
        self.assertEqual([x[0][:10] for x in series], ["2099-06-03", "2099-06-04", "2099-06-05", "2099-06-08", "2099-06-09"])
        self.assertTrue(all(x[0][11:16] == "10:00" and x[1][11:16] == "12:30" for x in series))
        self.assertTrue(all(e["host_id"] == fb["faculty_id"] and e["subject"] == fb["subject"] for e in got if e["id"] in r["ids"]))

        # a clash on any one day stops the whole series, and nothing is booked
        before = len(call("GET", "/api/events?from=2099-06-01&to=2099-06-30", token=self.head)[1])
        clash = dict(ev, start_at="2099-06-01T11:00", end_at="2099-06-01T12:00", repeat={"days": [3], "until": "2099-06-30"})
        s, r = call("POST", "/api/events", clash, self.head)
        self.assertFalse(r["created"])
        self.assertEqual([c["start_at"][:10] for c in r["conflicts"]], ["2099-06-04"])
        self.assertEqual(len(call("GET", "/api/events?from=2099-06-01&to=2099-06-30", token=self.head)[1]), before)

        for bad in ({"days": [], "until": "2099-06-09"}, {"days": [7], "until": "2099-06-09"},
                    {"days": [1], "until": "2099-05-01"}, {"days": [1], "until": "soon"},
                    {"days": [0, 1, 2, 3, 4, 5, 6], "until": "2099-12-31"}):
            s, r = call("POST", "/api/events", dict(ev, start_at="2099-07-01T10:00", end_at="2099-07-01T11:00", repeat=bad), self.head)
            self.assertEqual(s, 400, (bad, r))

    def test_department_module_days(self):
        s, meta = call("GET", "/api/meta", token=self.head)
        d = meta["departments"][0]["id"]
        s, r = call("POST", f"/api/departments/{d}/modules", {"name": "Days Test Module", "days": "18"}, self.head)
        self.assertEqual(s, 200, r)
        mid = r["id"]
        mods = call("GET", f"/api/departments/{d}/modules", token=self.head)[1]["modules"]
        self.assertEqual(next(m["days"] for m in mods if m["id"] == mid), 18)
        # the list of every module (for suggestions) has the days too
        self.assertEqual(next(m["days"] for m in call("GET", "/api/modules", token=self.head)[1] if m["id"] == mid), 18)
        self.assertEqual(call("PUT", f"/api/modules/{mid}", {"days": "1.5"}, self.head)[0], 200)
        self.assertEqual(next(m["days"] for m in call("GET", f"/api/departments/{d}/modules", token=self.head)[1]["modules"] if m["id"] == mid), 1.5)
        for bad in ("lots", "0", "1.3", "400"):
            self.assertEqual(call("PUT", f"/api/modules/{mid}", {"days": bad}, self.head)[0], 400, bad)
        self.assertEqual(call("PUT", f"/api/modules/{mid}", {"days": ""}, self.head)[0], 200)
        self.assertIsNone(next(m["days"] for m in call("GET", f"/api/departments/{d}/modules", token=self.head)[1]["modules"] if m["id"] == mid))
        self.assertEqual(call("GET", "/api/modules", token=self.faculty)[0], 403)
        call("DELETE", f"/api/modules/{mid}", token=self.head)

    def test_modules_filter_by_department(self):
        s, meta = call("GET", "/api/meta", token=self.head)
        dept_of = {b["id"]: b["department_id"] for b in meta["batches"]}
        everyone = call("GET", "/api/module-catalog", token=self.head)[1]
        self.assertGreater(len({dept_of[b["batch_id"]] for b in everyone}), 1)
        for d in meta["departments"]:
            got = call("GET", f"/api/module-catalog?department_id={d['id']}", token=self.head)[1]
            self.assertEqual({b["batch_id"] for b in got}, {b["batch_id"] for b in everyone if dept_of[b["batch_id"]] == d["id"]})
            ev = call("GET", f"/api/module-evaluations?department_id={d['id']}", token=self.head)[1]
            self.assertTrue(all(dept_of[e["batch_id"]] == d["id"] for e in ev))
        # a batch from another department gives nothing
        b = everyone[0]["batch_id"]
        other = next(d["id"] for d in meta["departments"] if d["id"] != dept_of[b])
        self.assertEqual(call("GET", f"/api/module-catalog?department_id={other}&batch_id={b}", token=self.head)[1], [])

    def test_mentor_imports_modules_and_tracks_hours(self):
        import base64
        import io
        from openpyxl import load_workbook
        from server import auth, db as dbm
        c = dbm.connect()
        try:
            me = auth.user_from_token(c, self.mentor)
            b = c.execute("SELECT id, name FROM batches WHERE mentor_id = ? ORDER BY id LIMIT 1", (me["id"],)).fetchone()
            bid, bname = b["id"], b["name"]
            ravi = c.execute("SELECT id, name FROM users WHERE email = 'ravi@skillage.in'").fetchone()
            other = c.execute("""SELECT id, name, email FROM users WHERE role = 'faculty' AND active = 1 AND id != ?
                                 ORDER BY id LIMIT 1""", (ravi["id"],)).fetchone()
        finally:
            c.close()
        def cat(tok=self.mentor, listed=True):
            """The batch in the Modules tab; listed: only its module list (not modules shown because classes of
            them were held this month, which stay up for evaluation)."""
            b = next(x for x in call("GET", f"/api/module-catalog?batch_id={bid}", token=tok)[1] if x["batch_id"] == bid)
            if listed:
                b["modules"] = [m for m in b["modules"] if m["subject"].startswith("Imported") or not (m["sessions"] or m["marked"])]
            return b
        before = [m["subject"] for m in cat(listed=False)["modules"]]
        self.assertTrue(before)

        # the module sheet starts from the batch's list
        req = urllib.request.Request(BASE + f"/api/batches/{bid}/modules/template", headers={"Authorization": f"Bearer {self.mentor}"})
        with urllib.request.urlopen(req) as r:
            wb = load_workbook(io.BytesIO(r.read()))
        self.assertEqual([c.value for c in wb["Modules"][1]], ["Module", "Faculty", "Hours"])
        sheet = [r[0] for r in wb["Modules"].iter_rows(min_row=2, values_only=True)]
        self.assertTrue(sheet and set(sheet) <= set(before))

        csv_text = "\n".join([
            "Module,Faculty,Hours",
            f"Imported Basics,ravi@skillage.in,20",
            f"Imported Advanced,\"{ravi['name']}, {other['email']}\",30.5",
            "Imported Basics,,10",            # duplicate
            "Bad Hours,,lots",                # bad hours
            "Ghost,nobody@nowhere.in,5",      # unknown teacher
        ])
        body = {"filename": "m.csv", "data": base64.b64encode(csv_text.encode()).decode()}
        s, res = call("POST", f"/api/batches/{bid}/modules/import", body, self.mentor)
        self.assertEqual(s, 200, res)
        self.assertEqual([x["status"] for x in res["rows"]], ["ok", "ok", "error", "error", "error"])
        self.assertEqual(sorted(res["removed"]), sorted(sheet))
        self.assertEqual(res["saved"], 0)
        self.assertEqual([m["subject"] for m in cat(listed=False)["modules"]], before)  # the preview changed nothing
        # only the batch's mentor or a head
        self.assertEqual(call("POST", f"/api/batches/{bid}/modules/import", body, self.faculty)[0], 403)
        s, res = call("POST", f"/api/batches/{bid}/modules/import", dict(body, commit=True), self.mentor)
        self.assertEqual((s, res["saved"]), (200, 2), res)
        mods = cat()["modules"]
        self.assertEqual([m["subject"] for m in mods], ["Imported Basics", "Imported Advanced"])
        self.assertEqual([m["planned_hours"] for m in mods], [20, 30.5])
        self.assertEqual({f["id"] for f in mods[1]["faculty"]}, {ravi["id"], other["id"]})
        self.assertEqual([f["id"] for f in mods[0]["faculty"]], [ravi["id"]])

        # the mentor enters hours; the faculty can't, but can mark their module complete
        url = f"/api/batches/{bid}/modules/progress"
        s, r = call("PUT", url, {"subject": "imported basics", "hours_taken": "12.5"}, self.mentor)
        self.assertEqual((s, r["hours_taken"], r["planned_hours"]), (200, 12.5, 20), r)
        self.assertEqual(call("PUT", url, {"subject": "Imported Basics", "hours_taken": 3}, self.faculty)[0], 403)
        self.assertEqual(call("PUT", url, {"subject": "Imported Basics", "hours_taken": "x"}, self.mentor)[0], 400)
        self.assertEqual(call("PUT", url, {"subject": "Not a module", "complete": True}, self.mentor)[0], 400)
        s, r = call("PUT", url, {"subject": "Imported Basics", "complete": True}, self.faculty)
        self.assertEqual(s, 200, r)
        self.assertTrue(r["completed_at"])
        self.assertEqual(r["completed_by_name"], ravi["name"])
        m = next(x for x in cat(self.faculty)["modules"] if x["subject"] == "Imported Basics")
        self.assertTrue(m["can_complete"] and m["completed_at"])
        s, r = call("PUT", url, {"subject": "Imported Basics", "complete": False}, self.mentor)
        self.assertIsNone(r["completed_at"])
        self.assertEqual(r["hours_taken"], 12.5)
        # clearing the planned hours
        self.assertIsNone(call("PUT", url, {"subject": "Imported Basics", "planned_hours": ""}, self.mentor)[1]["planned_hours"])
        self.assertIn(call("PUT", url, {"subject": "Imported Basics", "complete": True}, self.student)[0], (403, 404))

        # importing again keeps the hours of modules still in the file
        again = "Module,Faculty,Hours\nImported Advanced,,\nImported Basics,,25\n"
        call("POST", f"/api/batches/{bid}/modules/import", {"filename": "m.csv", "data": base64.b64encode(again.encode()).decode(), "commit": True}, self.mentor)
        mods = cat()["modules"]
        self.assertEqual([(m["subject"], m["planned_hours"], m["hours_taken"]) for m in mods],
                         [("Imported Advanced", 30.5, None), ("Imported Basics", 25, 12.5)])
        self.assertEqual({f["id"] for f in mods[0]["faculty"]}, {ravi["id"], other["id"]})  # empty Faculty keeps them

    def test_timetable_import_from_excel_and_csv(self):
        import base64
        import io
        from openpyxl import Workbook, load_workbook
        s, meta = call("GET", "/api/meta", token=self.head)
        b = next(x for x in meta["batches"] if x["name"] == "DM Offline 1")
        fac = next(x for x in meta["faculty_batches"] if x["batch_id"] == b["id"])
        email = next(u["email"] for u in call("GET", "/api/admin/users?kind=staff", token=self.head)[1] if u["id"] == fac["faculty_id"])

        # the template is a real Excel file with the columns and the batch names
        req = urllib.request.Request(BASE + "/api/timetable/template", headers={"Authorization": f"Bearer {self.head}"})
        with urllib.request.urlopen(req) as r:
            wb = load_workbook(io.BytesIO(r.read()))
        self.assertEqual([c.value for c in wb["Timetable"][1]], ["Date", "Start", "End", "Batch", "Type", "Title", "Module", "Host", "Mode", "Location"])
        self.assertIn("DM Offline 1", [r[0] for r in wb["How to fill it"].iter_rows(values_only=True)])

        # an event already on 2099-08-03 10:00-11:00 for the batch, to clash with
        call("POST", "/api/events", {"title": "Existing", "kind": "class", "batch_id": b["id"],
                                     "start_at": "2099-08-03T10:00", "end_at": "2099-08-03T11:00"}, self.head)
        csv_text = "\n".join([
            "Date,Start,End,Batch,Type,Title,Module,Host,Mode,Location",
            f"04-08-2099,10:00,12:30,DM Offline 1,Class,,{fac['subject']},{email},Offline,London",  # ok
            "04-08-2099,9:30 am,10:00 am,DM Offline 1,Activity hour,,,,,",                          # ok (host: uploader)
            "03-08-2099,10:30,11:30,DM Offline 1,Class,Clashing class,,,,",                         # clashes with Existing
            "04-08-2099,11:00,12:00,DM Offline 1,Class,Overlap in file,,,,",                        # overlaps row 2
            "05-08-2099,10:00,12:30,No Such Batch,Class,X,,,,",                                     # unknown batch
            "05-08-2099,25:00,26:00,DM Offline 1,Class,Bad time,,,,",                               # bad time
            "05-08-2099,10:00,11:00,,Meeting,Staff meeting,,nobody@nowhere.in,,",                   # unknown host
        ])
        body = {"filename": "week.csv", "data": base64.b64encode(csv_text.encode()).decode()}
        s, res = call("POST", "/api/timetable/import", body, self.head)
        self.assertEqual(s, 200, res)
        st = [x["status"] for x in res["rows"]]
        self.assertEqual(st, ["ok", "ok", "clash", "clash", "error", "error", "error"])
        self.assertEqual(res["count"], {"ok": 2, "clash": 2, "error": 3})
        self.assertEqual(res["booked"], 0)
        self.assertEqual(res["rows"][0]["title"], fac["subject"])  # a class without a title takes its module
        self.assertEqual((res["rows"][0]["host_id"], res["rows"][0]["mode"], res["rows"][0]["location"]), (fac["faculty_id"], "offline", "London"))
        self.assertEqual((res["rows"][1]["kind"], res["rows"][1]["start"]), ("activity", "09:30"))
        self.assertIn("row 2", res["rows"][3]["message"])
        # previewing booked nothing
        self.assertEqual(len([e for e in call("GET", "/api/events?from=2099-08-04&to=2099-08-05", token=self.head)[1]
                              if e["batch_id"] == b["id"]]), 0)
        s, res = call("POST", "/api/timetable/import", dict(body, commit=True), self.head)
        self.assertEqual(res["booked"], 2)
        got = sorted((e["start_at"], e["title"]) for e in call("GET", "/api/events?from=2099-08-04&to=2099-08-05", token=self.head)[1]
                     if e["batch_id"] == b["id"])
        self.assertEqual(got, [("2099-08-04 09:30:00", "Activity hour"), ("2099-08-04 10:00:00", fac["subject"])])

        # the same from a real Excel file, with Excel dates and times
        from datetime import date, time
        wb = Workbook()
        ws = wb.active
        ws.append(["Date", "Start", "End", "Batch", "Type", "Title"])
        ws.append([date(2099, 8, 10), time(14, 0), time(16, 30), "DM Offline 1", "Class", "Afternoon shift"])
        buf = io.BytesIO()
        wb.save(buf)
        s, res = call("POST", "/api/timetable/import", {"filename": "t.xlsx", "data": base64.b64encode(buf.getvalue()).decode(), "commit": True}, self.head)
        self.assertEqual((s, res["booked"]), (200, 1), res)
        self.assertEqual((res["rows"][0]["date"], res["rows"][0]["start"], res["rows"][0]["end"]), ("2099-08-10", "14:00", "16:30"))

        # files it can't read, and people who can't schedule
        self.assertEqual(call("POST", "/api/timetable/import", {"filename": "a.pdf", "data": "aGVsbG8="}, self.head)[0], 400)
        self.assertEqual(call("POST", "/api/timetable/import", {"filename": "a.csv", "data": base64.b64encode(b"Name,Phone\nx,y").decode()}, self.head)[0], 400)
        self.assertEqual(call("POST", "/api/timetable/import", body, self.student)[0], 403)
        # faculty can't import into a batch they don't work with
        other = next(x for x in meta["batches"] if x["name"] != "DM Offline 1" and not x["name"].startswith("DM"))
        s, res = call("POST", "/api/timetable/import", {"filename": "o.csv", "data": base64.b64encode(
            f"Date,Start,End,Batch,Title\n06-08-2099,10:00,11:00,{other['name']},X".encode()).decode()}, self.faculty)
        self.assertEqual(res["rows"][0]["status"], "error")

    def test_timetable_generator_no_double_booking(self):
        s, meta = call("GET", "/api/meta", token=self.head)
        fb = [x for x in meta["faculty_batches"]]
        batch = [b for b in meta["batches"] if b["name"] == "DM Offline 1"][0]
        reqs = [{"subject": x["subject"], "faculty_id": x["faculty_id"], "sessions": 2}
                for x in fb if x["batch_id"] == batch["id"]]
        s, r = call("POST", "/api/timetable/generate", {"batch_id": batch["id"], "week_start": "2099-06-01",
                                                        "days": [0, 1, 2, 3, 4, 5],
                                                        "slots": ["09:30-11:00", "11:15-12:45", "14:00-15:30"],
                                                        "requirements": reqs, "commit": True}, self.head)
        self.assertEqual(s, 200, r)
        self.assertEqual(len(r["plan"]) + len(r["unplaced"]), sum(x["sessions"] for x in reqs))
        seen = set()
        for p in r["plan"]:
            self.assertNotIn((p["faculty_id"], p["start_at"]), seen)
            seen.add((p["faculty_id"], p["start_at"]))
        # Second batch sharing the same faculty must avoid those slots.
        other = [b for b in meta["batches"] if b["department_id"] == batch["department_id"] and b["id"] != batch["id"]][0]
        reqs2 = [{"subject": x["subject"], "faculty_id": x["faculty_id"], "sessions": 2}
                 for x in fb if x["batch_id"] == other["id"]]
        s, r2 = call("POST", "/api/timetable/generate", {"batch_id": other["id"], "week_start": "2099-06-01",
                                                         "days": [0, 1, 2, 3, 4, 5],
                                                         "slots": ["09:30-11:00", "11:15-12:45", "14:00-15:30"],
                                                         "requirements": reqs2}, self.head)
        for p in r2["plan"]:
            self.assertNotIn((p["faculty_id"], p["start_at"]), seen)

    def test_day_plan_activity_hours_and_extra_sessions(self):
        admin = login("admin@skillage.in", "admin123")
        meta = call("GET", "/api/meta", token=admin)[1]
        self.assertIn("Fri 14:00-16:30 class", meta["settings"]["day_plan_afternoon"])
        did = next(b["department_id"] for b in meta["batches"] if b["name"].startswith("DM"))
        s, nb = call("POST", "/api/batches", {"name": "DM Plan Batch", "department_id": did, "mode": "offline",
                                              "class_days": [0, 1, 2, 3, 4], "timing": "afternoon", "subjects": ["Plan Subject"]}, token=admin)
        self.assertEqual(s, 200, nb)
        fac = next(x for x in meta["staff"] if x["role"] == "faculty")
        body = {"batch_id": nb["id"], "week_start": "2099-03-04", "days": [0, 1, 2, 3, 4], "use_day_plan": True,
                "requirements": [{"subject": "Plan Subject", "faculty_id": fac["id"], "sessions": 5}]}
        s, r = call("POST", "/api/timetable/generate", {**body, "commit": True}, token=admin)
        self.assertEqual(s, 200, r)
        got = sorted((p["start_at"], p["end_at"], p.get("kind", "class")) for p in r["plan"])
        days = ["2099-03-02", "2099-03-03", "2099-03-04", "2099-03-05"]  # Mon-Thu: class 13:30-16:00, then the activity hour
        want = [x for d in days for x in ((f"{d} 13:30:00", f"{d} 16:00:00", "class"),
                                          (f"{d} 16:00:00", f"{d} 16:30:00", "activity"))]
        want.append(("2099-03-06 14:00:00", "2099-03-06 16:30:00", "class"))  # Friday: 14:00-16:30, no activity hour
        self.assertEqual(got, want)
        self.assertTrue(all(p["faculty_id"] == fac["id"] for p in r["plan"]))
        evs = call("GET", f"/api/events?from=2099-03-02&to=2099-03-09&batch_id={nb['id']}", token=admin)[1]
        self.assertEqual(sorted(e["kind"] for e in evs), ["activity"] * 4 + ["class"] * 5)
        self.assertTrue(all(e["subject"] is None for e in evs if e["kind"] == "activity"))
        # without activity hours: only the classes
        s, r = call("POST", "/api/timetable/generate", {**body, "week_start": "2099-03-11", "activity_hours": False}, token=admin)
        self.assertEqual([p.get("kind", "class") for p in r["plan"]], ["class"] * 5)
        # an extra activity hour (and an extra class) on a Saturday
        s, r = call("POST", "/api/events", {"title": "Activity hour", "kind": "activity", "batch_id": nb["id"], "extra": True,
                                            "start_at": "2099-03-07 10:00", "end_at": "2099-03-07 10:30"}, token=admin)
        self.assertTrue(r["created"], r)
        s, r = call("POST", "/api/events", {"title": "Extra SEO", "kind": "class", "batch_id": nb["id"], "extra": True,
                                            "start_at": "2099-03-07 11:00", "end_at": "2099-03-07 13:30"}, token=admin)
        self.assertTrue(r["created"], r)
        sat = [e for e in call("GET", f"/api/events?from=2099-03-07&to=2099-03-08&batch_id={nb['id']}", token=admin)[1]]
        self.assertEqual(sorted((e["kind"], e["extra"]) for e in sat), [("activity", 1), ("class", 1)])
        self.assertEqual(call("POST", "/api/events", {"title": "x", "kind": "party", "start_at": "2099-03-07 10:00",
                                                      "end_at": "2099-03-07 11:00"}, token=admin)[0], 400)
        # Settings: the day plan is checked, and can be changed
        self.assertEqual(call("PUT", "/api/settings", {"day_plan_morning": "whenever"}, token=admin)[0], 400)
        s, st = call("PUT", "/api/settings", {"day_plan_morning": "Mon-Fri 09:30-12:00 class, 12:00-12:30 activity"}, token=admin)
        self.assertEqual(s, 200)
        self.assertEqual(call("PUT", "/api/settings", {"day_plan_morning": ""}, token=admin)[0], 200)

    def test_announcement_scoping(self):
        admin = login("admin@skillage.in", "admin123")
        s, meta = call("GET", "/api/meta", token=self.head)
        dm = [b for b in meta["batches"] if b["name"].startswith("ACC")][0]
        s, r = call("POST", "/api/announcements", {"title": "ACC only", "body": "x", "scope": "batch",
                                                   "scope_value": dm["id"]}, admin)
        self.assertEqual(s, 200)
        s, lst = call("GET", "/api/announcements", token=self.student)  # student is in Digital Marketing, not Accounting
        self.assertFalse(any(a["title"] == "ACC only" for a in lst))
        # only the admin announces to the whole of Skillage
        s, r = call("POST", "/api/announcements", {"title": "Holiday", "body": "Closed Friday", "scope": "all"}, admin)
        self.assertEqual(s, 200)
        for tok in (self.faculty, self.mentor, self.head, self.acc_head):
            self.assertEqual(call("POST", "/api/announcements", {"title": "x", "body": "y", "scope": "all"}, tok)[0], 403)
        # academic and department heads, and students, cannot post at all
        for tok in (self.head, self.acc_head, self.student):
            self.assertEqual(call("POST", "/api/announcements", {"title": "x", "body": "y", "scope": "batch",
                                                                 "scope_value": dm["id"]}, tok)[0], 403)
        # faculty announce to a batch they teach, not to other batches
        _, fm = call("GET", "/api/meta", token=self.faculty)
        own = fm["batches"][0]["id"]
        s, mine = call("POST", "/api/announcements", {"title": "Bring laptops", "body": "Tomorrow", "scope": "batch",
                                                      "scope_value": own}, self.faculty)
        self.assertEqual(s, 200)
        self.assertEqual(call("POST", "/api/announcements", {"title": "x", "body": "y", "scope": "batch",
                                                             "scope_value": dm["id"]}, self.faculty)[0], 403)
        self.assertEqual(call("POST", "/api/announcements", {"title": "x", "body": "y", "scope": "role",
                                                             "scope_value": "student"}, self.faculty)[0], 403)
        # mentor announces to a batch they mentor
        _, mm = call("GET", "/api/meta", token=self.mentor)
        self.assertEqual(call("POST", "/api/announcements", {"title": "Mentor hour", "body": "4pm", "scope": "batch",
                                                             "scope_value": mm["batches"][0]["id"]}, self.mentor)[0], 200)
        # only the poster or the admin can delete
        self.assertEqual(call("DELETE", f"/api/announcements/{mine['id']}", token=self.head)[0], 403)
        self.assertEqual(call("DELETE", f"/api/announcements/{mine['id']}", token=admin)[0], 200)

    def test_voice_assistant_rules(self):
        s, r = call("POST", "/api/assistant/ask", {"question": "tell me about diya chopra"}, self.head)
        self.assertIn("Diya Chopra", r["answer"])
        self.assertEqual(r["cards"][0]["type"], "student")
        s, r = call("POST", "/api/assistant/ask", {"question": "who is the best offline student"}, self.head)
        self.assertIn("best student", r["answer"])
        # mentor of a DM batch cannot pull an Accounting student's details
        s, meta = call("GET", "/api/meta", token=self.head)
        s, rep = call("GET", "/api/reports/students", token=self.head)
        acct = [x for x in rep["rows"] if x["department_name"].startswith("Accounting")][0]
        s, r = call("POST", "/api/assistant/ask", {"question": f"tell me about {acct['name']}"}, self.mentor)
        self.assertNotIn(str(acct["roll_no"]), r["answer"])


    def test_moving_a_student_keeps_history_and_counts_no_earlier_work(self):
        """A moved student keeps a record of the old batch, and the new batch's work set before the move
        doesn't count as missed."""
        from server import db as dbm
        c = dbm.connect()
        try:
            me = call("GET", "/api/me", token=self.student)[1]
            r = dbm.row(c, """SELECT e.student_id, e.batch_id FROM enrollments e WHERE e.batch_id = ? AND e.student_id != ?
                              ORDER BY e.student_id DESC LIMIT 1""", (me["batch_id"], me["id"]))
            sid, old = r["student_id"], r["batch_id"]
            new = dbm.row(c, """SELECT t.batch_id FROM tasks t WHERE t.batch_id != ? AND t.kind = 'assignment'
                                AND t.due_date < ? GROUP BY t.batch_id ORDER BY COUNT(*) DESC LIMIT 1""",
                          (old, "2026-12-08 00:00:00"))["batch_id"]
        finally:
            c.close()
        admin = login("admin@skillage.in", "admin123")
        s, res = call("PUT", f"/api/users/{sid}", {"batch_id": new}, admin)
        self.assertEqual(s, 200, res)
        try:
            d = call("GET", f"/api/students/{sid}", token=self.head)[1]
            self.assertEqual(d["batch_id"], new)
            self.assertEqual([p["batch_id"] for p in d["previous_batches"]], [old])
            self.assertEqual(d["missed"], 0, "work set before the move must not count as missed")
            self.assertTrue(d["joined_on"])
        finally:
            self.assertEqual(call("PUT", f"/api/users/{sid}", {"batch_id": old}, admin)[0], 200)
        d = call("GET", f"/api/students/{sid}", token=self.head)[1]
        self.assertEqual([p["batch_id"] for p in d["previous_batches"]], [new, old])

    # ------------------------------------------------------------ access control, every endpoint
    # Attendance is open to all staff on purpose (server/routes/attendance.py: anyone on the teaching
    # staff may take attendance in any batch, e.g. when covering a class).
    OPEN_TO_ALL_STAFF = set()  # nothing is open to staff outside their own batches

    @staticmethod
    def _api_routes():
        """Every API route, read from the routers themselves (newer FastAPI versions no longer list
        included routes one by one in app.routes)."""
        from server.routes import ROUTERS
        return [r for router in ROUTERS for r in router.routes if getattr(r, "path", "").startswith("/api/")]

    def _scoped_users(self):
        from server import auth, db as dbm
        c = dbm.connect()
        try:
            out = []
            for name in ("faculty", "mentor", "student", "acc_head"):
                tok = getattr(self, name)
                u = auth.user_from_token(c, tok)
                out.append((name, tok, u, auth.visible_batch_ids(c, u), auth.visible_department_ids(c, u)))
            return c, out
        except Exception:
            c.close()
            raise

    def test_access_no_list_endpoint_shows_other_batches(self):
        """Every GET list, for every limited role: no batch or student outside what they may see."""
        from server.db import rows
        c, users = self._scoped_users()
        try:
            batch_of = {r["student_id"]: r["batch_id"] for r in rows(c, "SELECT student_id, batch_id FROM enrollments")}
        finally:
            c.close()
        paths = sorted({r.path for r in self._api_routes() if "GET" in r.methods
                        and "{" not in r.path and r.path != "/api/cron/cleanup"})
        self.assertGreater(len(paths), 20)
        for name, tok, u, batches, _ in users:
            for path in paths:
                s, data = call("GET", path, token=tok, raw=True)
                if s != 200 or not data.lstrip().startswith(("{", "[")):
                    continue
                leaks = set()

                def walk(x):
                    if isinstance(x, dict):
                        b, sid = x.get("batch_id"), x.get("student_id")
                        if isinstance(b, int) and b not in batches:
                            leaks.add(f"batch {b}")
                        if isinstance(sid, int) and sid in batch_of and batch_of[sid] not in batches:
                            leaks.add(f"student {sid}")
                        for v in x.values():
                            walk(v)
                    elif isinstance(x, list):
                        for v in x:
                            walk(v)
                walk(json.loads(data))
                self.assertFalse(leaks, f"{name} sees {sorted(leaks)[:5]} through GET {path}")

    def test_access_id_endpoints_refuse_other_batches(self):
        """Every endpoint that takes a batch, task, student, group, module or department id refuses
        one the caller may not see (any method; the request bodies are empty)."""
        from server.db import row
        c, users = self._scoped_users()
        try:
            for name, tok, u, batches, depts in users:
                notin = lambda ids: ",".join(map(str, ids)) or "0"  # noqa: E731
                ids = {
                    "bid": row(c, f"SELECT id FROM batches WHERE id NOT IN ({notin(batches)}) LIMIT 1"),
                    "did": row(c, f"SELECT id FROM departments WHERE id NOT IN ({notin(depts)}) LIMIT 1"),
                    "task_id": row(c, f"SELECT id FROM tasks WHERE batch_id NOT IN ({notin(batches)}) LIMIT 1"),
                    "sid": row(c, f"SELECT student_id id FROM enrollments WHERE batch_id NOT IN ({notin(batches)}) LIMIT 1"),
                    "gid": row(c, f"SELECT id FROM batch_groups WHERE batch_id NOT IN ({notin(batches)}) LIMIT 1"),
                    "mid": row(c, f"SELECT id FROM department_modules WHERE department_id NOT IN ({notin(depts)}) LIMIT 1"),
                }
                ids = {k: v["id"] for k, v in ids.items() if v}
                self.assertIn("bid", ids)
                tried = 0
                for r in self._api_routes():
                    path = r.path
                    if "{" not in path:
                        continue
                    for k, v in ids.items():
                        path = path.replace("{%s:int}" % k, str(v))
                    if "{" in path or (u["role"] != "student" and r.endpoint.__name__ in self.OPEN_TO_ALL_STAFF):
                        continue  # an id we have no out-of-scope example for (users, leaves, ...)
                    for m in r.methods:
                        s, res = call(m, path, None if m in ("GET", "DELETE") else {}, tok)
                        tried += 1
                        self.assertGreaterEqual(s, 400, f"{name} got {s} from {m} {path}: {str(res)[:120]}")
                self.assertGreater(tried, 20)
        finally:
            c.close()


if __name__ == "__main__":
    unittest.main()
