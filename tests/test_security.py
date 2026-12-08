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


if __name__ == "__main__":
    unittest.main()
