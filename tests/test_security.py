"""Session tokens are stored hashed, and the AI assistant never outlives the hosting time limit."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from server import assistant, auth, db, migrations  # noqa: E402
from server.auth import hash_password  # noqa: E402


class SessionTokenTest(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect_sqlite(Path(tempfile.mkdtemp()) / "s.db")
        db.init_db(self.conn)
        self.conn.execute("INSERT INTO users(name, email, password_hash, role) VALUES ('Admin', 'a@x.in', ?, 'admin')",
                          (hash_password("secret123"),))
        self.conn.commit()

    def tearDown(self):
        self.conn.close()

    def test_database_holds_only_a_hash_of_the_token(self):
        token, user = auth.login(self.conn, "a@x.in", "secret123")
        stored = [r[0] for r in self.conn.execute("SELECT token FROM sessions")]
        self.assertEqual(stored, [auth.session_key(token)])
        self.assertNotIn(token, stored)
        self.assertEqual(auth.user_from_token(self.conn, token)["id"], user["id"])
        self.assertIsNone(auth.user_from_token(self.conn, stored[0]), "the stored value must not work as a token")
        auth.logout(self.conn, token)
        self.assertIsNone(auth.user_from_token(self.conn, token))

    def test_sessions_open_before_the_upgrade_keep_working(self):
        self.conn.execute("DELETE FROM schema_migrations WHERE version >= 2")
        self.conn.execute("INSERT INTO sessions(token, user_id, expires_at) VALUES ('old-raw-token', 1, '2999-01-01 00:00:00')")
        self.conn.commit()
        migrations.migrate(self.conn)
        self.assertEqual(auth.user_from_token(self.conn, "old-raw-token")["email"], "a@x.in")


class AssistantTimeBudgetTest(unittest.TestCase):
    def test_slow_ai_falls_back_to_the_built_in_engine_in_time(self):
        conn = db.connect_sqlite(Path(tempfile.mkdtemp()) / "a.db")
        db.init_db(conn)
        conn.execute("INSERT INTO users(name, email, password_hash, role) VALUES ('Head', 'h@x.in', 'h', 'admin')")
        user = {"id": 1, "name": "Head", "role": "admin", "department_id": None}
        calls = []

        def slow_urlopen(req, timeout):
            calls.append(timeout)
            raise TimeoutError("timed out")

        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "test"}), \
                mock.patch.object(assistant.urllib.request, "urlopen", slow_urlopen):
            res = assistant.ask(conn, user, "who is the best student?")
        conn.close()
        self.assertEqual(res["engine"], "built-in")
        self.assertIn("unavailable", res["note"])
        self.assertTrue(calls and all(t <= assistant.TIME_BUDGET for t in calls))

    def test_budget_fits_inside_the_function_limit(self):
        import json
        cfg = json.loads((db.ROOT / "vercel.json").read_text(encoding="utf-8"))
        self.assertLess(assistant.TIME_BUDGET, cfg["functions"]["api/index.py"]["maxDuration"] - 5)


class ClockTest(unittest.TestCase):
    def test_clock_is_india_time_whatever_the_server_timezone(self):
        from datetime import datetime, timedelta, timezone
        from server import clock
        expected = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=5, minutes=30)
        self.assertLess(abs((clock.now() - expected).total_seconds()), 5)

    def test_no_server_code_reads_the_local_clock(self):
        """Every clock read goes through server/clock.py (seed, fresh and backup file names excepted)."""
        allowed = {"clock.py", "seed.py", "fresh.py", "pgbackup.py"}
        for p in list((db.ROOT / "server").rglob("*.py")):
            if p.name in allowed:
                continue
            self.assertNotIn("datetime.now()", p.read_text(encoding="utf-8"), f"use clock.now() in {p.name}")


class LiveDatabaseGuardTest(unittest.TestCase):
    def test_hosted_databases_are_recognised(self):
        from server import live
        self.assertTrue(live.is_hosted("postgresql://u:p@ep-x-pooler.c-3.ap-southeast-1.aws.neon.tech/db"))
        self.assertFalse(live.is_hosted("postgresql://postgres:test@127.0.0.1:55432/skillage_test"))

    def test_tools_ignore_env_local_without_live(self):
        """A .env.local with a live address must not change where local tools point."""
        from server import live
        with mock.patch.dict(os.environ, {}, clear=False),                 mock.patch.object(live, "_from_env_file", return_value="postgresql://u:p@ep-x.neon.tech/db"):
            os.environ.pop("DATABASE_URL", None)
            os.environ.pop("POSTGRES_URL", None)
            self.assertFalse(db.using_postgres())
            self.assertEqual(live.live_url(), "postgresql://u:p@ep-x.neon.tech/db")  # only on request

    def test_confirmation_refuses_a_wrong_host(self):
        from server import live
        with mock.patch("builtins.input", return_value="something-else"), self.assertRaises(SystemExit):
            live.confirm("postgresql://u:p@ep-x.neon.tech/db", "test")


if __name__ == "__main__":
    unittest.main()
