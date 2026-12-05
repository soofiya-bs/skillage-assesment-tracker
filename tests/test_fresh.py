"""A fresh start (python run.py --fresh, and the first run) gives an empty database with one admin."""
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from server import db, fresh  # noqa: E402


class FreshStartTest(unittest.TestCase):
    def test_empty_database_with_one_admin(self):
        path = Path(tempfile.mkdtemp()) / "fresh.db"
        with mock.patch.object(db, "DB_PATH", path), mock.patch.object(fresh, "DB_PATH", path):
            email, password = fresh.fresh("Head@Institute.in", "Principal", "Sunrise Academy", quiet=True)
        self.assertEqual(email, "head@institute.in")
        c = sqlite3.connect(path)
        for t in ("departments", "batches", "enrollments", "tasks", "submissions", "events",
                  "announcements", "referrals", "batch_subjects", "faculty_batches"):
            self.assertEqual(c.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0], 0, t)
        users = c.execute("SELECT name, email, role, must_change_password FROM users").fetchall()
        self.assertEqual(users, [("Principal", "head@institute.in", "admin", 1)])
        settings = dict(c.execute("SELECT key, value FROM settings").fetchall())
        self.assertEqual(settings["institute_name"], "Sunrise Academy")
        self.assertNotIn("demo_data", settings)  # no one-click demo logins on a real install
        note = (path.parent / "admin-login.txt").read_text(encoding="utf-8")
        self.assertIn(password, note)
        c.close()

    def test_existing_database_is_backed_up(self):
        path = Path(tempfile.mkdtemp()) / "fresh.db"
        path.write_bytes(b"old")
        with mock.patch.object(db, "DB_PATH", path), mock.patch.object(fresh, "DB_PATH", path):
            fresh.fresh(quiet=True)
        backups = [p for p in os.listdir(path.parent) if p.startswith("skillage-before-fresh-")]
        self.assertEqual(len(backups), 1)
        self.assertEqual((path.parent / backups[0]).read_bytes(), b"old")


if __name__ == "__main__":
    unittest.main()
