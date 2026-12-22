"""Versioned migrations, and the SQLite and Postgres schemas staying identical.

The Postgres checks run when TEST_DATABASE_URL is set (CI sets it); each uses its own scratch
database so they never touch the one the API tests use."""
import os
import sys
import tempfile
import unittest
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from server import db, migrations  # noqa: E402

PG_URL = os.environ.get("TEST_DATABASE_URL")
if PG_URL:
    from server import live
    if live.is_hosted(PG_URL):
        raise RuntimeError("TEST_DATABASE_URL points at a hosted database; the tests wipe it. Use a scratch one.")
PG_ONLY_TABLES = {"app_state"}  # the shared "data changed" counter; SQLite keeps it in memory


def sqlite_columns(conn):
    out = {}
    for (t,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"):
        out[t] = {r[1] for r in conn.execute(f"PRAGMA table_info({t})")}
    return out


def pg_columns(conn):
    out = {}
    for r in conn.execute("""SELECT c.table_name, c.column_name FROM information_schema.columns c
                             JOIN information_schema.tables t ON t.table_name = c.table_name AND t.table_schema = c.table_schema
                             WHERE c.table_schema = 'public' AND t.table_type = 'BASE TABLE'""").fetchall():
        out.setdefault(r["table_name"], set()).add(r["column_name"])
    return out


class ScratchPg:
    """A throwaway Postgres database next to the test one."""

    def __enter__(self):
        import psycopg
        from psycopg.conninfo import conninfo_to_dict, make_conninfo
        self.name = "sk_" + uuid.uuid4().hex[:10]
        self.admin = psycopg.connect(PG_URL, autocommit=True)
        self.admin.execute(f"CREATE DATABASE {self.name}")
        info = conninfo_to_dict(PG_URL)
        info["dbname"] = self.name
        self.url = make_conninfo(**info)
        return self

    def __exit__(self, *exc):
        self.admin.execute(f"DROP DATABASE IF EXISTS {self.name} WITH (FORCE)")
        self.admin.close()


class SqliteMigrationsTest(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect_sqlite(Path(tempfile.mkdtemp()) / "m.db")

    def tearDown(self):
        self.conn.close()

    def test_new_database_is_at_latest_version(self):
        db.init_db(self.conn)
        self.assertEqual(migrations.current_version(self.conn), migrations.LATEST)
        self.assertEqual(migrations.pending(self.conn), [])

    def test_second_run_applies_nothing(self):
        db.init_db(self.conn)
        self.assertEqual(migrations.migrate(self.conn), [])

    def test_qr_migrations_keep_existing_attendance_and_roll_back(self):
        """A database at version 5 with manual attendance: migrating keeps every row exactly as it was and
        labels it 'manual'; rolling back to 5 gives back the version-5 tables with the same rows."""
        db.init_db(self.conn)
        migrations.rollback(self.conn, 5)
        self.assertEqual(migrations.current_version(self.conn), 5)
        c = self.conn
        c.execute("INSERT INTO departments(name, code) VALUES ('D', 'D')")
        c.execute("INSERT INTO batches(name, department_id, mode) VALUES ('B', 1, 'offline')")
        c.execute("INSERT INTO users(name, email, password_hash, role) VALUES ('S', 's@x.in', 'x', 'student')")
        c.execute("INSERT INTO users(name, email, password_hash, role) VALUES ('T', 't@x.in', 'x', 'faculty')")
        for day, st, cin in (("2026-12-01", "present", "09:30"), ("2026-12-02", "late", "10:05"),
                             ("2026-12-03", "absent", None), ("2026-12-04", "leave", None)):
            c.execute("INSERT INTO attendance(batch_id, student_id, day, status, check_in, note, marked_by, marked_at) "
                      "VALUES (1, 1, ?, ?, ?, 'n', 2, '2026-12-05 10:00:00')", (day, st, cin))
        c.commit()
        cols = "id, batch_id, student_id, day, status, check_in, check_out, note, marked_by, marked_at"
        before = [tuple(r) for r in c.execute(f"SELECT {cols} FROM attendance ORDER BY id")]
        self.assertEqual([v for v, _ in migrations.migrate(c)], [6, 7])
        self.assertEqual([tuple(r) for r in c.execute(f"SELECT {cols} FROM attendance ORDER BY id")], before)
        self.assertEqual({r[0] for r in c.execute("SELECT method FROM attendance")}, {"manual"})
        self.assertEqual({r[0] for r in c.execute("SELECT session_id FROM attendance")}, {None})
        self.assertEqual(migrations.rollback(c, 5), [7, 6])
        self.assertEqual([tuple(r) for r in c.execute(f"SELECT {cols} FROM attendance ORDER BY id")], before)
        self.assertNotIn("method", {r[1] for r in c.execute("PRAGMA table_info(attendance)")})
        self.assertIsNone(c.execute("SELECT 1 FROM sqlite_master WHERE name = 'attendance_sessions'").fetchone())

    def test_versions_are_unique_and_increasing(self):
        versions = [m[0] for m in migrations.MIGRATIONS]
        self.assertEqual(versions, sorted(set(versions)))


@unittest.skipUnless(PG_URL, "set TEST_DATABASE_URL to run the Postgres checks")
class PostgresSchemaTest(unittest.TestCase):
    def test_sqlite_and_postgres_have_the_same_tables_and_columns(self):
        lite = db.connect_sqlite(Path(tempfile.mkdtemp()) / "p.db")
        db.init_db(lite)
        want = sqlite_columns(lite)
        lite.close()
        with ScratchPg() as s:
            pg = db.PgConn(s.url)
            db.init_db(pg)
            got = pg_columns(pg)
            pg.close()
        self.assertEqual(set(got) - PG_ONLY_TABLES, set(want),
                         "a table exists in only one schema: add it to both PG_SCHEMA and SCHEMA in db.py")
        for t in want:
            self.assertEqual(got[t], want[t], f"columns of {t} differ between the SQLite and Postgres schemas")

    def test_live_database_from_before_migrations_upgrades_in_place(self):
        """The live database has every table but no schema_migrations yet: the baseline must
        record itself without touching the data."""
        with ScratchPg() as s:
            pg = db.PgConn(s.url)
            db.init_db(pg)
            pg.execute("INSERT INTO departments(name, code) VALUES ('Keep me', 'KM')")
            pg.execute("DROP TABLE schema_migrations")
            pg.commit()
            self.assertEqual(migrations.current_version(pg), 0)
            pg.rollback()
            applied = migrations.migrate(pg)
            self.assertEqual([v for v, _ in applied], [m[0] for m in migrations.MIGRATIONS])
            self.assertEqual(pg.execute("SELECT name FROM departments").fetchone()["name"], "Keep me")
            self.assertEqual(migrations.current_version(pg), migrations.LATEST)
            pg.close()

    def test_backup_and_restore_round_trip(self):
        """pgbackup writes a SQLite file that pgcopy can put back with every row intact."""
        from server import pgbackup, pgcopy, seed
        seeded = Path(tempfile.mkdtemp()) / "seed.db"
        old = db.DB_PATH
        with ScratchPg() as live, ScratchPg() as restored:
            try:
                db.DB_PATH = seed.DB_PATH = seeded
                seed.seed()
            finally:
                db.DB_PATH = seed.DB_PATH = old
            pgcopy.copy(seeded, live.url, reset=True, quiet=True)
            backup = pgbackup.backup(live.url, Path(tempfile.mkdtemp()) / "backup.db", quiet=True)
            pgcopy.copy(backup, restored.url, reset=True, quiet=True)
            a, b = db.PgConn(live.url), db.PgConn(restored.url)
            for t in pgcopy.TABLES:
                n = f"SELECT COUNT(*) n FROM {t}"
                self.assertEqual(a.execute(n).fetchone()["n"], b.execute(n).fetchone()["n"], t)
            a.close()
            b.close()

    def test_failed_migration_changes_nothing(self):
        with ScratchPg() as s:
            pg = db.PgConn(s.url)
            db.init_db(pg)

            def broken(conn, is_pg):
                conn.execute("CREATE TABLE half_done (id INTEGER)")
                conn.execute("SELECT * FROM no_such_table")

            saved = migrations.MIGRATIONS[:]
            migrations.MIGRATIONS.append((migrations.LATEST + 1, "broken", broken))
            try:
                with self.assertRaises(Exception):
                    migrations.migrate(pg)
            finally:
                migrations.MIGRATIONS[:] = saved
            self.assertEqual(migrations.current_version(pg), migrations.LATEST)
            self.assertFalse(pg.execute("SELECT to_regclass('half_done') IS NOT NULL ok").fetchone()["ok"])
            pg.close()


if __name__ == "__main__":
    unittest.main()
