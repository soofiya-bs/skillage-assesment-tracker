"""Databases created before the sales_head role are upgraded so that role can be saved."""
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from server import db  # noqa: E402

OLD_USERS = """CREATE TABLE users (
    id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN
                  ('admin','academic_head','dept_head','mentor','faculty','student')),
    department_id INTEGER, phone TEXT, active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    must_change_password INTEGER NOT NULL DEFAULT 0)"""


class RoleUpgradeTest(unittest.TestCase):
    def test_old_database_accepts_sales_head(self):
        path = Path(tempfile.mkdtemp()) / "old.db"
        c = sqlite3.connect(path)
        c.execute(OLD_USERS)
        c.execute("INSERT INTO users(name, email, password_hash, role) VALUES ('A', 'a@x.in', 'h', 'admin')")
        c.execute("CREATE TABLE batches (id INTEGER PRIMARY KEY, class_days TEXT)")  # marks it as an existing db
        c.commit()
        with self.assertRaises(sqlite3.IntegrityError):
            c.execute("INSERT INTO users(name, email, password_hash, role) VALUES ('S', 's@x.in', 'h', 'sales_head')")
        c.close()
        c = db.connect_sqlite(path)
        db._widen_sqlite_role_check(c)
        db._widen_sqlite_role_check(c)  # running again changes nothing
        c.execute("INSERT INTO users(name, email, password_hash, role) VALUES ('S', 's@x.in', 'h', 'sales_head')")
        with self.assertRaises(sqlite3.IntegrityError):
            c.execute("INSERT INTO users(name, email, password_hash, role) VALUES ('B', 'b@x.in', 'h', 'boss')")
        self.assertEqual(c.execute("SELECT COUNT(*) FROM users").fetchone()[0], 2)
        self.assertEqual(c.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        c.close()

    def test_database_with_sales_head_accepts_operations(self):
        path = Path(tempfile.mkdtemp()) / "sales.db"
        c = sqlite3.connect(path)
        c.execute(OLD_USERS.replace("'faculty','student')", "'faculty','student','sales_head')"))
        c.commit()
        c.close()
        c = db.connect_sqlite(path)
        db._widen_sqlite_role_check(c)
        db._widen_sqlite_role_check(c)
        for i, role in enumerate(("sales_head", "operations")):
            c.execute("INSERT INTO users(name, email, password_hash, role) VALUES ('X', ?, 'h', ?)", (f"{i}@x.in", role))
        with self.assertRaises(sqlite3.IntegrityError):
            c.execute("INSERT INTO users(name, email, password_hash, role) VALUES ('B', 'b@x.in', 'h', 'boss')")
        c.close()

    def test_old_batches_get_full_day_timing(self):
        path = Path(tempfile.mkdtemp()) / "old2.db"
        c = sqlite3.connect(path)
        c.execute(OLD_USERS)
        c.execute("CREATE TABLE departments (id INTEGER PRIMARY KEY, name TEXT, code TEXT, modes TEXT NOT NULL DEFAULT 'online,offline')")
        c.execute("CREATE TABLE batches (id INTEGER PRIMARY KEY, name TEXT, department_id INTEGER, mode TEXT, mentor_id INTEGER, "
                  "start_date TEXT, end_date TEXT, active INTEGER NOT NULL DEFAULT 1, class_days TEXT)")
        c.execute("INSERT INTO batches(name, department_id, mode, class_days) VALUES ('Old', 1, 'offline', '0,1,2,3,4')")
        c.commit()
        c.close()
        c = db.connect_sqlite(path)
        db.init_db(c)
        self.assertEqual(c.execute("SELECT timing FROM batches").fetchone()[0], "full_day")
        c.close()


if __name__ == "__main__":
    unittest.main()
