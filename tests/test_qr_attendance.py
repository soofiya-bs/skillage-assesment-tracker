"""QR attendance: every rule the server enforces. Runs on the demo data in a temporary database (never
data/skillage.db or the live one), with the server's clock moved forward instead of waiting.

    python -m unittest tests.test_qr_attendance -v
"""
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import timedelta
from http.server import ThreadingHTTPServer
from pathlib import Path

os.environ.setdefault("SKILLAGE_DB", str(Path(tempfile.mkdtemp()) / "test.db"))
os.environ.setdefault("SKILLAGE_QUIET", "1")
os.environ["ATTENDANCE_QR_SECRET"] = "test-secret-" + "x" * 40
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from server import app, clock, db, seed  # noqa: E402
from server.routes import attendance_qr as qr  # noqa: E402

PORT = 8766
BASE = f"http://127.0.0.1:{PORT}"
DEV = {n: f"device-{n}-" + "a" * 24 for n in ("one", "two", "three", "four")}


def call(method, path, body=None, token=None, raw=False):
    req = urllib.request.Request(BASE + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json",
                                          **({"Authorization": "Bearer " + token} if token else {})})
    try:
        with urllib.request.urlopen(req) as r:
            data = r.read()
            return r.status, (data.decode("utf-8-sig") if raw else json.loads(data))
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def login(email, pw):
    s, r = call("POST", "/api/login", {"email": email, "password": pw, "want_token": True})
    assert s == 200, r
    return r["token"]


class Clock:
    """Moves the server's clock forward (the routes read clock.now())."""
    offset = timedelta(0)
    real = staticmethod(clock.now)

    @classmethod
    def now(cls):
        return cls.real() + cls.offset


class QrAttendanceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        seed.seed()
        pg = os.environ.get("TEST_DATABASE_URL")
        if pg:
            from server import live, pgcopy
            if live.is_hosted(pg):
                raise RuntimeError("TEST_DATABASE_URL points at a hosted database; the tests wipe it. Use a scratch one.")
            pgcopy.copy(os.environ["SKILLAGE_DB"], pg, reset=True, quiet=True)
            os.environ["DATABASE_URL"] = pg
        clock.now = Clock.now
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", PORT), app.Handler)
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.head = login("head@skillage.in", "head123")
        cls.admin = login("admin@skillage.in", "admin123")
        cls.mentor = login("suresh.mentor@skillage.in", "staff123")
        cls.faculty = login("ravi@skillage.in", "staff123")
        c = db.connect()
        # the batch Suresh mentors (he takes its attendance); Ravi teaches elsewhere and acts as the substitute
        cls.bid = c.execute("""SELECT b.id FROM batches b JOIN users u ON u.id = b.mentor_id
                               WHERE u.email = 'suresh.mentor@skillage.in' ORDER BY b.id LIMIT 1""").fetchone()["id"]
        mates = [r["email"] for r in c.execute("""SELECT u.email FROM users u JOIN enrollments e ON e.student_id = u.id
                 WHERE e.batch_id = ? AND u.active = 1 ORDER BY u.id""", (cls.bid,)).fetchall()]
        other = c.execute("""SELECT u.email, e.batch_id FROM users u JOIN enrollments e ON e.student_id = u.id
                             WHERE e.batch_id <> ? AND u.active = 1 ORDER BY u.id LIMIT 1""", (cls.bid,)).fetchone()
        cls.other_bid = other["batch_id"]
        c.close()
        cls.emails = mates
        cls.s1 = login(mates[0], "student123")
        cls.s2 = login(mates[1], "student123")
        cls.s3 = login(mates[2], "student123")
        cls.outsider = login(other["email"], "student123")
        cls.ids = {t: call("GET", "/api/me", token=t)[1]["id"] for t in (cls.s1, cls.s2, cls.s3, cls.outsider)}

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        clock.now = Clock.real
        Clock.offset = timedelta(0)

    def setUp(self):
        Clock.offset = timedelta(0)
        conn = db.connect()  # a clean slate for every test: no sessions, phones, or QR day rows
        for t in ("attendance_attempts", "attendance_marks", "attendance_sessions", "student_devices"):
            conn.execute(f"DELETE FROM {t}")
        conn.execute("DELETE FROM attendance WHERE method = 'qr'")
        # the demo data marks today by hand; a session never overwrites that, so start today unmarked
        conn.execute("DELETE FROM attendance WHERE batch_id = ? AND day = ?", (self.bid, Clock.real().date().isoformat()))
        conn.execute("DELETE FROM login_attempts WHERE key LIKE 'scan:%'")
        conn.commit()
        conn.close()

    # ------------------------------------------------------------ helpers
    def start(self, token=None, bid=None):
        s, r = call("POST", "/api/attendance/sessions", {"batch_id": bid or self.bid}, token or self.mentor)
        self.assertEqual(s, 200, r)
        return r

    def code(self, sid, token=None):
        s, r = call("GET", f"/api/attendance/sessions/{sid}/live", token=token or self.mentor)
        self.assertEqual(s, 200, r)
        return r.get("code")

    def bind(self, token, dev):
        return call("POST", "/api/attendance/device", {"device_id": dev}, token)

    def scan(self, token, code, dev):
        return call("POST", "/api/attendance/scan", {"code": code, "device_id": dev}, token)

    def day_row(self, student_id, day):
        c = db.connect()
        r = c.execute("SELECT status, method, session_id, note FROM attendance WHERE batch_id = ? AND student_id = ? AND day = ?",
                      (self.bid, student_id, day)).fetchone()
        c.close()
        return dict(r) if r else None

    def attempts(self, sid):
        return call("GET", f"/api/attendance/sessions/{sid}", token=self.mentor)[1]["attempts"]

    # ------------------------------------------------------------ the rules
    def test_on_time_scan_marks_present_and_writes_the_day(self):
        sess = self.start()
        self.assertTrue(sess["open"])
        self.assertEqual((sess["window_minutes"], sess["rotate_seconds"]), (5, 15))
        self.assertEqual(self.bind(self.s1, DEV["one"])[0], 200)
        s, r = self.scan(self.s1, self.code(sess["id"]), DEV["one"])
        self.assertEqual(s, 200, r)
        self.assertTrue(r["ok"])
        self.assertFalse(r["already"])
        self.assertIn(sess["batch_name"], r["session"]["title"])
        row = self.day_row(self.ids[self.s1], sess["day"])
        self.assertEqual((row["status"], row["method"], row["session_id"]), ("present", "qr", sess["id"]))
        live = call("GET", f"/api/attendance/sessions/{sess['id']}/live", token=self.mentor)[1]
        self.assertEqual(live["present"], 1)
        self.assertEqual(live["recent"][0]["method"], "qr")

    def test_the_link_form_of_the_code_works_too(self):
        sess = self.start()
        self.bind(self.s1, DEV["one"])
        link = f"https://example.test/#/scan/{self.code(sess['id'])}"
        self.assertEqual(self.scan(self.s1, link, DEV["one"])[0], 200)

    def test_duplicate_scan_says_already_marked_and_stores_nothing_new(self):
        sess = self.start()
        self.bind(self.s1, DEV["one"])
        code = self.code(sess["id"])
        self.scan(self.s1, code, DEV["one"])
        s, r = self.scan(self.s1, code, DEV["one"])
        self.assertEqual(s, 200)
        self.assertTrue(r["already"])
        d = call("GET", f"/api/attendance/sessions/{sess['id']}", token=self.mentor)[1]
        self.assertEqual(sum(1 for x in d["students"] if x["status"] == "present"), 1)

    def test_late_scan_after_the_window_is_rejected_and_absentees_recorded(self):
        sess = self.start()
        self.bind(self.s1, DEV["one"])
        self.bind(self.s2, DEV["two"])
        self.scan(self.s1, self.code(sess["id"]), DEV["one"])
        code = self.code(sess["id"])
        Clock.offset = timedelta(minutes=5, seconds=1)
        s, r = self.scan(self.s2, code, DEV["two"])
        self.assertEqual(s, 410, r)
        self.assertEqual(r["result"], "late")
        self.assertIn("closed at", r["error"])
        live = call("GET", f"/api/attendance/sessions/{sess['id']}/live", token=self.mentor)[1]
        self.assertFalse(live["open"])
        self.assertNotIn("code", live)  # no code once closed
        self.assertEqual(live["present"], 1)
        self.assertEqual(live["absent"], live["total"] - 1)
        self.assertEqual(self.day_row(self.ids[self.s2], sess["day"])["status"], "absent")
        self.assertEqual(self.day_row(self.ids[self.s1], sess["day"])["status"], "present")
        self.assertEqual(self.attempts(sess["id"])[0]["reason"], "late")

    def test_expired_code_from_an_older_window_is_rejected(self):
        sess = self.start()
        self.bind(self.s1, DEV["one"])
        old = self.code(sess["id"])
        Clock.offset = timedelta(seconds=16)  # one rotation later: the previous code still works
        self.assertEqual(self.scan(self.s1, old, DEV["one"])[0], 200)
        self.bind(self.s2, DEV["two"])
        Clock.offset = timedelta(seconds=31)  # two rotations later: it doesn't
        s, r = self.scan(self.s2, old, DEV["two"])
        self.assertEqual((s, r["result"]), (400, "expired"))

    def test_forged_and_edited_codes_are_rejected(self):
        sess = self.start()
        self.bind(self.s1, DEV["one"])
        good = self.code(sess["id"])
        head, sig = good.rsplit(".", 1)
        forged = head + "." + ("0" if sig[0] != "0" else "1") + sig[1:]
        other_window = good.replace(f".{sess['id']}.0.", f".{sess['id']}.1.")
        for bad in (forged, other_window, "hello", f"SKA1.{sess['id']}.0.{'f' * 32}"):
            s, r = self.scan(self.s1, bad, DEV["one"])
            self.assertEqual((s, r["result"]), (400, "invalid"), bad)
        c = db.connect()
        n = c.execute("SELECT COUNT(*) n FROM attendance_attempts WHERE reason = 'invalid'").fetchone()["n"]
        c.close()
        self.assertEqual(n, 4)

    def test_wrong_phone_is_rejected(self):
        sess = self.start()
        self.bind(self.s1, DEV["one"])
        s, r = self.scan(self.s1, self.code(sess["id"]), DEV["two"])
        self.assertEqual((s, r["result"]), (403, "device"))
        # and registering a second phone for the same student is refused
        s, r = self.bind(self.s1, DEV["two"])
        self.assertEqual((s, r["result"]), (403, "device"))
        self.assertEqual(self.attempts(sess["id"])[0]["reason"], "device")

    def test_one_phone_cannot_belong_to_two_students(self):
        self.assertEqual(self.bind(self.s1, DEV["one"])[0], 200)
        s, r = self.bind(self.s2, DEV["one"])
        self.assertEqual((s, r["result"]), (403, "device"))

    def test_shared_phone_cannot_mark_twice_in_one_session(self):
        sess = self.start()
        self.bind(self.s1, DEV["one"])
        self.assertEqual(self.scan(self.s1, self.code(sess["id"]), DEV["one"])[0], 200)
        # the admin resets the first student's phone and the second student registers it
        self.assertEqual(call("POST", f"/api/students/{self.ids[self.s1]}/reset-device", {}, self.admin)[0], 200)
        self.assertEqual(self.bind(self.s2, DEV["one"])[0], 200)
        s, r = self.scan(self.s2, self.code(sess["id"]), DEV["one"])
        self.assertEqual((s, r["result"]), (403, "device"))

    def test_student_of_another_batch_is_rejected(self):
        sess = self.start()
        self.bind(self.outsider, DEV["four"])
        s, r = self.scan(self.outsider, self.code(sess["id"]), DEV["four"])
        self.assertEqual((s, r["result"]), (403, "batch"))
        self.assertEqual(self.attempts(sess["id"])[0]["reason"], "batch")

    def test_manual_override_needs_a_reason_and_is_flagged(self):
        sess = self.start()
        sid, who = sess["id"], self.ids[self.s3]
        s, r = call("POST", f"/api/attendance/sessions/{sid}/marks", {"student_id": who, "status": "present"}, self.mentor)
        self.assertEqual(s, 400)
        s, r = call("POST", f"/api/attendance/sessions/{sid}/marks",
                    {"student_id": who, "status": "present", "reason": "Phone battery dead"}, self.mentor)
        self.assertEqual(s, 200, r)
        mark = [x for x in r["students"] if x["id"] == who][0]
        self.assertEqual((mark["status"], mark["method"], mark["reason"]), ("present", "manual", "Phone battery dead"))
        self.assertTrue(mark["marked_by_name"])
        self.assertIn("by hand", self.day_row(who, sess["day"])["note"])
        csv = call("GET", f"/api/attendance/sessions/{sid}/csv", token=self.mentor, raw=True)[1]
        self.assertIn("manual", csv)
        self.assertIn("Phone battery dead", csv)
        # removing the mark: the student is no longer present, and can't scan themselves back in
        s, r = call("POST", f"/api/attendance/sessions/{sid}/marks",
                    {"student_id": who, "status": "absent", "reason": "Left after roll call"}, self.mentor)
        self.assertEqual([x for x in r["students"] if x["id"] == who][0]["status"], "absent")
        self.assertIsNone(self.day_row(who, sess["day"]))  # still open: nothing for the day yet
        self.bind(self.s3, DEV["three"])
        s, r = self.scan(self.s3, self.code(sid), DEV["three"])
        self.assertEqual((s, r["result"]), (400, "removed"))
        # students and other batches' staff can't mark
        self.assertEqual(call("POST", f"/api/attendance/sessions/{sid}/marks",
                              {"student_id": who, "status": "present", "reason": "x" * 5}, self.s1)[0], 404)

    def test_a_manual_day_mark_is_never_overwritten_by_a_session(self):
        sess = self.start()
        who = self.ids[self.s2]
        s, r = call("POST", f"/api/batches/{self.bid}/attendance",
                    {"day": sess["day"], "records": [{"student_id": who, "status": "leave"}]}, self.mentor)
        self.assertEqual(s, 200, r)
        Clock.offset = timedelta(minutes=6)
        call("GET", f"/api/attendance/sessions/{sess['id']}/live", token=self.mentor)  # closes it
        row = self.day_row(who, sess["day"])
        self.assertEqual((row["status"], row["method"]), ("leave", "manual"))
        d = call("GET", f"/api/attendance/sessions/{sess['id']}", token=self.mentor)[1]
        self.assertEqual([x for x in d["students"] if x["id"] == who][0]["day_status"], "leave")
        c = db.connect()
        c.execute("DELETE FROM attendance WHERE batch_id = ? AND student_id = ? AND day = ?", (self.bid, who, sess["day"]))
        c.commit()
        c.close()

    def test_close_early_and_one_open_session_per_batch(self):
        sess = self.start()
        s, r = call("POST", "/api/attendance/sessions", {"batch_id": self.bid}, self.faculty)
        self.assertEqual(s, 409)
        s, r = call("POST", f"/api/attendance/sessions/{sess['id']}/close", {}, self.mentor)
        self.assertEqual(s, 200, r)
        self.assertFalse(r["open"])
        self.assertTrue(r["closed_early"])
        self.bind(self.s1, DEV["one"])
        code = qr.make_code(sess["id"], 0)
        self.assertEqual(self.scan(self.s1, code, DEV["one"])[1]["result"], "late")

    def test_substitute_teacher_can_take_any_batch_and_students_cannot_start(self):
        sess = self.start(token=self.faculty, bid=self.other_bid)
        self.assertEqual(sess["batch_id"], self.other_bid)
        self.assertTrue(self.code(sess["id"], token=self.faculty))
        self.assertEqual(call("POST", "/api/attendance/sessions", {"batch_id": self.bid}, self.s1)[0], 403)
        self.assertEqual(call("GET", f"/api/attendance/sessions/{sess['id']}/live", token=self.s1)[0], 404)

    def test_scans_are_rate_limited(self):
        self.bind(self.s1, DEV["one"])
        results = [self.scan(self.s1, "junk", DEV["one"])[0] for _ in range(qr.SCAN_MAX_PER_MINUTE + 1)]
        self.assertEqual(results[-1], 429)

    def test_settings_are_validated_and_a_running_session_keeps_its_own(self):
        sess = self.start()
        self.assertEqual(call("PUT", "/api/settings", {"att_window_minutes": 0}, self.head)[0], 400)
        self.assertEqual(call("PUT", "/api/settings", {"att_rotate_seconds": 2}, self.head)[0], 400)
        s, st = call("PUT", "/api/settings", {"att_window_minutes": 10, "att_rotate_seconds": 0}, self.head)
        self.assertEqual(s, 200)
        try:
            live = call("GET", f"/api/attendance/sessions/{sess['id']}/live", token=self.mentor)[1]
            self.assertEqual((live["window_minutes"], live["rotate_seconds"]), (5, 15))
        finally:
            call("PUT", "/api/settings", {"att_window_minutes": 5, "att_rotate_seconds": 15}, self.head)

    def test_only_heads_reset_phones(self):
        self.bind(self.s1, DEV["one"])
        self.assertEqual(call("POST", f"/api/students/{self.ids[self.s1]}/reset-device", {}, self.mentor)[0], 403)
        devs = call("GET", "/api/attendance/devices", token=self.head)[1]
        self.assertIn(str(self.ids[self.s1]), devs)
        self.assertEqual(call("POST", f"/api/students/{self.ids[self.s1]}/reset-device", {}, self.head)[0], 200)
        self.assertNotIn(str(self.ids[self.s1]), call("GET", "/api/attendance/devices", token=self.head)[1])

    def test_records_and_register_include_manual_days(self):
        day = (Clock.real() - timedelta(days=3)).date().isoformat()
        who = self.ids[self.s1]
        call("POST", f"/api/batches/{self.bid}/attendance", {"day": day, "records": [{"student_id": who, "status": "present"}]}, self.mentor)
        sess = self.start()
        self.bind(self.s1, DEV["one"])
        self.scan(self.s1, self.code(sess["id"]), DEV["one"])
        q = f"?from={day}&to={sess['day']}"
        recs = call("GET", f"/api/batches/{self.bid}/attendance/records{q}", token=self.mentor)[1]["records"]
        self.assertEqual({r["method"] for r in recs}, {"qr", "manual"})
        reg = call("GET", f"/api/batches/{self.bid}/attendance/register{q}", token=self.mentor)[1]
        mine = [s for s in reg["students"] if s["id"] == who][0]
        manual_col = [c for c in reg["columns"] if c["method"] == "manual" and c["day"] == day][0]
        qr_col = [c for c in reg["columns"] if c.get("session_id") == sess["id"]][0]
        self.assertEqual((mine["cells"][manual_col["key"]], mine["cells"][qr_col["key"]]), ("P", "P"))
        csv = call("GET", f"/api/batches/{self.bid}/attendance/register{q}&format=csv", token=self.mentor, raw=True)[1]
        self.assertIn("day sheet", csv)
        self.assertIn("Attendance %", csv)
        # the student's own history: daily rows with their method, and their QR classes
        me = call("GET", "/api/me/attendance", token=self.s1)[1]
        self.assertEqual({r["method"] for r in me["records"] if r["day"] in (day, sess["day"])}, {"manual", "qr"})
        mine_s = call("GET", "/api/me/attendance/sessions", token=self.s1)[1]
        self.assertEqual(mine_s["sessions"][0]["status"], "present")


if __name__ == "__main__":
    unittest.main()
