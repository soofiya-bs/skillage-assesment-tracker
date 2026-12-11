"""Versioned database migrations, shared by SQLite (local) and Postgres (Vercel / Neon).

Each migration runs once per database and is recorded in `schema_migrations`. The server checks
the recorded version once per process (one small query); the full upgrade only runs when the
database is behind the code. Run it yourself before each deploy, so a broken upgrade shows up on
your machine and not on the live site:

    python -m server.migrations                 apply what is pending to the local database
    python -m server.migrations --live          ... to the live database (asks first; see server/live.py)
    python -m server.migrations --live --check  only report; exits with 1 when something is pending

Adding a change to the schema
-----------------------------
1. Append `(next_number, "what it does", step)` to MIGRATIONS below. `step(conn, pg)` gets the
   connection and whether it is Postgres; write the SQL for both databases.
2. Also add the new table / column to the CREATE TABLE text in db.py (PG_SCHEMA and SCHEMA), so a
   brand-new database gets it from the baseline. tests/test_schema.py fails when the two drift.
3. Keep every change additive (new tables, new nullable or defaulted columns): CHANGELOG.md promises
   that any release can be rolled back without losing data.

On Postgres every pending migration runs in one transaction under an advisory lock, so two server
instances never upgrade at the same time and a failed upgrade changes nothing.
"""
import sys

from . import clock
from . import db

ADVISORY_LOCK = 7264001  # the same lock the old per-request schema upgrade used


def _baseline(conn, pg):
    """Every table, trigger, view and backfill up to the 2026-12-08 release.

    Idempotent: on an existing database it only adds what is missing, exactly as the old
    start-up upgrade did, so it is safe to run against the live database."""
    if pg:
        conn.executescript(db.PG_SCHEMA)
        conn.executescript(db._view_sql())
    else:
        db.upgrade_old_sqlite(conn)
        conn.executescript(db.SCHEMA)
    db.backfill_batches(conn)


def _hash_session_tokens(conn, pg):
    """Store a SHA-256 of each session token instead of the token (see auth.session_key).
    Sessions already open keep working: their stored tokens are hashed in place."""
    from .auth import session_key
    for r in conn.execute("SELECT token FROM sessions").fetchall():
        t = r["token"]
        if len(t) == 64 and all(ch in "0123456789abcdef" for ch in t):
            continue  # already a hash
        conn.execute("UPDATE sessions SET token = ? WHERE token = ?", (session_key(t), t))


def _enrollment_history(conn, pg):
    """A record of the batches each student was in before their current one."""
    i = "BIGSERIAL" if pg else "INTEGER"
    n = "BIGINT" if pg else "INTEGER"
    conn.execute(f"""CREATE TABLE IF NOT EXISTS enrollment_history (
        id {i} PRIMARY KEY, student_id {n} NOT NULL REFERENCES users(id),
        batch_id {n} REFERENCES batches(id) ON DELETE SET NULL, batch_name TEXT NOT NULL, roll_no TEXT,
        joined_on TEXT, left_on TEXT NOT NULL, moved_by {n} REFERENCES users(id))""")
    conn.execute("CREATE INDEX IF NOT EXISTS ix_enroll_hist_student ON enrollment_history(student_id)")


def _module_progress(conn, pg):
    """Each batch module's planned hours, hours taken so far, and when it was marked complete."""
    real = "DOUBLE PRECISION" if pg else "REAL"
    n = "BIGINT" if pg else "INTEGER"
    if pg:
        have = {r["column_name"] for r in conn.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_name = 'batch_subjects'").fetchall()}
    else:
        have = {r[1] for r in conn.execute("PRAGMA table_info(batch_subjects)").fetchall()}
    for col, typ in (("planned_hours", real), ("hours_taken", real), ("completed_at", "TEXT"),
                     ("completed_by", f"{n} REFERENCES users(id)")):
        if col not in have:
            conn.execute(f"ALTER TABLE batch_subjects ADD COLUMN {col} {typ}")


def _module_days(conn, pg):
    """How many days each department module takes."""
    if pg:
        conn.execute("ALTER TABLE department_modules ADD COLUMN IF NOT EXISTS days DOUBLE PRECISION")
    elif "days" not in {r[1] for r in conn.execute("PRAGMA table_info(department_modules)").fetchall()}:
        conn.execute("ALTER TABLE department_modules ADD COLUMN days REAL")


# (version, description, step(conn, pg)) - append only; never edit or renumber a released step
MIGRATIONS = [
    (1, "Baseline schema (tables, change triggers, reporting view) as of 2026-12-08", _baseline),
    (2, "Keep only a hash of each session token", _hash_session_tokens),
    (3, "Enrollment history: the batches a student was in before", _enrollment_history),
    (4, "Module progress: planned hours, hours taken, completed", _module_progress),
    (5, "Department modules: days", _module_days),
]
LATEST = MIGRATIONS[-1][0]

_TABLE_SQL = ("CREATE TABLE IF NOT EXISTS schema_migrations ("
              "version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at TEXT NOT NULL)")


def _has_table(conn, pg):
    if pg:
        return conn.execute("SELECT to_regclass('schema_migrations') IS NOT NULL ok").fetchone()["ok"]
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='schema_migrations'").fetchone() is not None


def current_version(conn):
    """The highest migration applied to this database (0 for one that predates migrations)."""
    pg = isinstance(conn, db.PgConn)
    if not _has_table(conn, pg):
        return 0
    r = conn.execute("SELECT MAX(version) v FROM schema_migrations").fetchone()
    return r["v"] or 0


def pending(conn):
    v = current_version(conn)
    return [m for m in MIGRATIONS if m[0] > v]


def migrate(conn, log=None):
    """Apply every pending migration and return the list of (version, name) applied."""
    pg = isinstance(conn, db.PgConn)
    if pg:
        conn.execute(f"SELECT pg_advisory_xact_lock({ADVISORY_LOCK})")  # released at commit / rollback
    conn.execute(_TABLE_SQL)
    todo = pending(conn)  # read again under the lock: another instance may have just finished
    done = []
    try:
        for version, name, step in todo:
            if log:
                log(f"  applying {version}: {name}")
            step(conn, pg)
            conn.execute("INSERT INTO schema_migrations(version, name, applied_at) VALUES (?, ?, ?)",
                         (version, name, _now()))
            if not pg:
                conn.commit()  # SQLite commits DDL as it goes; record each step as soon as it is done
            done.append((version, name))
        for k, v in db.DEFAULT_SETTINGS.items():  # new settings get their default
            conn.execute("INSERT OR IGNORE INTO settings(key, value) VALUES (?, ?)", (k, v))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return done


def _now():
    return clock.stamp()


def main(argv=None):
    import argparse
    from . import live
    p = argparse.ArgumentParser(description="Apply pending database migrations.")
    p.add_argument("--live", action="store_true", help="the live database (from .env.local) instead of the local one")
    p.add_argument("--check", action="store_true", help="only report pending migrations (exit 1 if any)")
    p.add_argument("--yes", action="store_true", help="skip the confirmation for --live")
    a = p.parse_args(argv)
    url = live.use_live() if a.live else None
    conn = db.connect()
    where = f"LIVE Postgres at {live.host(url)}" if url else (
        "Postgres (DATABASE_URL)" if isinstance(conn, db.PgConn) else str(db.DB_PATH))
    try:
        todo = pending(conn)
        print(f"Database: {where}")
        print(f"Schema version {current_version(conn)}; this code needs {LATEST}.")
        if a.check:
            for v, name, _ in todo:
                print(f"  pending {v}: {name}")
            return 1 if todo else 0
        if not todo:
            print("Nothing to do.")
            return 0
        conn.rollback()
        if url:
            live.confirm(url, f"apply {len(todo)} migration(s)", a.yes)
        done = migrate(conn, log=print)
        print(f"Applied {len(done)} migration(s). Schema version is now {LATEST}.")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
