"""Each request is one transaction: the handler's changes and its audit entry are saved together,
and a request that fails halfway saves nothing."""
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from server import db, deps  # noqa: E402


class RequestTransactionTest(unittest.TestCase):
    def setUp(self):
        self.path = Path(tempfile.mkdtemp()) / "tx.db"
        c = db.connect_sqlite(self.path)
        db.init_db(c)
        c.execute("INSERT INTO users(name, email, password_hash, role) VALUES ('Admin', 'a@x.in', 'h', 'admin')")
        c.commit()
        c.close()
        self.conn = db.connect_sqlite(self.path)
        deps._start_request(self.conn)

    def tearDown(self):
        db.release(self.conn)

    def ctx(self, method="POST"):
        return SimpleNamespace(conn=self.conn, user={"id": 1, "role": "admin"}, ip="127.0.0.1",
                               request=SimpleNamespace(method=method, url=SimpleNamespace(path="/api/x")),
                               raw_body={"name": "Dept"}, set_cookies=[])

    def count(self, sql):
        c = db.connect_sqlite(self.path)
        try:
            return c.execute(sql).fetchone()[0]
        finally:
            c.close()

    def test_failure_after_a_commit_saves_nothing(self):
        def handler(ctx):
            ctx.conn.execute("INSERT INTO departments(name, code) VALUES ('Half', 'HF')")
            ctx.conn.commit()  # held back until the request succeeds
            raise deps.ApiError(400, "second step failed")

        resp = deps._run_handler(handler, self.ctx(), {"ctx": self.ctx()})
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(self.count("SELECT COUNT(*) FROM departments"), 0)
        self.assertEqual(self.count("SELECT COUNT(*) FROM audit_log"), 0)

    def test_unexpected_error_saves_nothing(self):
        def handler(ctx):
            ctx.conn.execute("INSERT INTO departments(name, code) VALUES ('Half', 'HF')")
            ctx.conn.commit()
            raise RuntimeError("bug")

        with self.assertRaises(RuntimeError):
            deps._run_handler(handler, self.ctx(), {"ctx": self.ctx()})
        self.assertEqual(self.count("SELECT COUNT(*) FROM departments"), 0)

    def test_success_saves_the_change_and_its_audit_entry_together(self):
        def create_department(ctx):
            ctx.conn.execute("INSERT INTO departments(name, code) VALUES ('Whole', 'WH')")
            return {"ok": True}

        resp = deps._run_handler(create_department, self.ctx(), {"ctx": self.ctx()})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(self.count("SELECT COUNT(*) FROM departments"), 1)
        self.assertEqual(self.count("SELECT COUNT(*) FROM audit_log WHERE action = 'create_department'"), 1)

    def test_commit_now_survives_a_failed_request(self):
        def handler(ctx):
            ctx.conn.execute("INSERT INTO login_attempts(key, at) VALUES ('email:x', '2026-01-01 00:00:00')")
            ctx.conn.commit_now()
            raise deps.ApiError(401, "Invalid email or password.")

        deps._run_handler(handler, self.ctx(), {"ctx": self.ctx()})
        self.assertEqual(self.count("SELECT COUNT(*) FROM login_attempts"), 1)

    def test_get_that_writes_and_commits_is_saved(self):
        def handler(ctx):
            ctx.conn.execute("INSERT INTO departments(name, code) VALUES ('Read', 'RD')")
            ctx.conn.commit()
            return {"ok": True}

        deps._run_handler(handler, self.ctx("GET"), {"ctx": self.ctx("GET")})
        self.assertEqual(self.count("SELECT COUNT(*) FROM departments"), 1)


class ServerErrorTest(unittest.TestCase):
    def test_crash_answers_with_a_reference_that_is_in_the_log(self):
        import asyncio
        import contextlib
        import io
        import json
        from server.app import SecurityMiddleware

        async def crashing_app(scope, receive, send):
            raise RuntimeError("boom")

        sent = []

        async def send(msg):
            sent.append(msg)

        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}

        err = io.StringIO()
        scope = {"type": "http", "method": "GET", "path": "/api/x", "headers": []}
        with contextlib.redirect_stderr(err):
            asyncio.run(SecurityMiddleware(crashing_app)(scope, receive, send))
        self.assertEqual(sent[0]["status"], 500)
        msg = json.loads(b"".join(m.get("body", b"") for m in sent[1:]))["error"]
        ref = msg.split("reference ")[1].split(")")[0]
        self.assertIn(f"ref={ref} GET /api/x", err.getvalue())
        self.assertIn("RuntimeError: boom", err.getvalue())


class SentryTest(unittest.TestCase):
    def test_errors_go_to_sentry_with_their_reference_and_without_request_data(self):
        """With SENTRY_DSN set, a crash is sent with its reference code; no body, cookies or IP."""
        import json
        from unittest import mock
        import sentry_sdk
        from server import app as appmod
        sent = []

        class Capture(sentry_sdk.transport.Transport):
            def capture_envelope(self, envelope):
                sent.extend(i.payload.json for i in envelope.items if i.payload.json)

        # ask for local variables too: whatever this sentry-sdk version sends, the value must not leave
        sentry_sdk.init(dsn="https://key@example.invalid/1", transport=Capture, max_request_body_size="never",
                        data_collection={"stack_frame_variables": True},
                        default_integrations=False, auto_enabling_integrations=False, before_send=appmod.scrub_event)
        try:
            with mock.patch.object(appmod, "SENTRY", sentry_sdk):
                try:
                    password = "secret-pw-" + str(100 + 23)  # noqa: F841 - a value that must not be sent
                    raise RuntimeError("boom")
                except RuntimeError:
                    appmod.report_error("abc12345", "POST", "/api/login")
            sentry_sdk.flush()
        finally:
            sentry_sdk.init(dsn=None)
        self.assertEqual(len(sent), 1)
        ev = sent[0]
        self.assertEqual(ev["tags"]["ref"], "abc12345")
        self.assertEqual(ev["tags"]["endpoint"], "POST /api/login")
        self.assertNotIn("request", ev)
        self.assertNotIn("user", ev)
        self.assertNotIn("secret-pw-123", json.dumps(ev))


if __name__ == "__main__":
    unittest.main()
