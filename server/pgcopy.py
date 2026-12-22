"""Copy the SQLite database into Postgres (used once, before deploying).

    python -m server.pgcopy --live                    copy data/skillage.db -> the live database
    python -m server.pgcopy --live --reset            wipe the live tables first
    python -m server.pgcopy --live --new-passwords    give every account a fresh random password
                                                      and write them to data/deploy-logins.csv
    python -m server.pgcopy --live --sqlite FILE      copy another file (e.g. a backup from server.pgbackup)

--live reads the address from .env.local (see server/live.py) and asks you to type the database's
host name first. Before --reset replaces a database that has data, it saves a backup of it in
data/backups/ (see server/pgbackup.py).

The local SQLite file is only read, never changed.
"""
import argparse
import csv
import os
import secrets
import sqlite3
import sys
from pathlib import Path

from . import db
from .auth import hash_password

# parents before children, so foreign keys are satisfied while copying
TABLES = ["departments", "users", "batches", "batch_subjects", "enrollments", "faculty_batches", "tasks",
          "submissions", "events", "announcements", "settings", "assistant_log", "referrals",
          "grievances", "grievance_messages", "suggestions", "suggestion_messages",
          "department_modules", "module_faculty", "user_departments",
          "batch_groups", "group_members", "attendance", "leave_requests", "leave_documents", "notifications", "module_ratings", "module_evals", "module_coverage",
          "audit_log", "enrollment_history",
          "attendance_sessions", "attendance_marks", "attendance_attempts", "student_devices"]
SERIAL_TABLES = [t for t in TABLES if t in db._ID_TABLES]


def _reset(pg):
    pg.execute("DROP VIEW IF EXISTS v_student_task")
    for t in reversed(TABLES + ["sessions", "app_state", "batch_state", "batch_scores", "schema_migrations",
                               "login_attempts", "password_resets"]):
        pg.execute(f"DROP TABLE IF EXISTS {t} CASCADE")
    pg.commit()


def copy(sqlite_path, url, reset=False, quiet=False):
    src = sqlite3.connect(sqlite_path)
    src.row_factory = sqlite3.Row
    pg = db.PgConn(url)
    raw = pg._c
    if reset:
        _reset(raw)
    db.init_db(pg)  # creates tables, helpers and the view; inserts default settings
    has_users = raw.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    if has_users:
        raise SystemExit("Postgres already has data. Re-run with --reset to replace it.")
    raw.execute("DELETE FROM settings")
    raw.execute("DELETE FROM batch_subjects")
    counts = {}
    # bulk copy without per-row change triggers (we own these tables); every batch is marked changed after
    for t in TABLES:
        raw.execute(f"ALTER TABLE {t} DISABLE TRIGGER USER")
    for t in TABLES:
        cols_pg = [r[0] for r in raw.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_name = %s ORDER BY ordinal_position", (t,))]
        cols_src = [r[1] for r in src.execute(f"PRAGMA table_info({t})")]
        cols = [c for c in cols_src if c in cols_pg]
        if not cols:
            continue
        data = src.execute(f"SELECT {', '.join(cols)} FROM {t}").fetchall()
        with raw.cursor().copy(f"COPY {t} ({', '.join(cols)}) FROM STDIN") as cp:
            for r in data:
                cp.write_row(tuple(r))
        counts[t] = len(data)
    for t in SERIAL_TABLES:
        raw.execute(f"SELECT setval(pg_get_serial_sequence('{t}', 'id'), COALESCE((SELECT MAX(id) FROM {t}), 0) + 1, false)")
    for t in TABLES:
        raw.execute(f"ALTER TABLE {t} ENABLE TRIGGER USER")
    raw.execute("""INSERT INTO batch_state(batch_id, version) SELECT id, 1 FROM batches
                   ON CONFLICT (batch_id) DO UPDATE SET version = batch_state.version + 1""")
    raw.execute("UPDATE app_state SET version = version + 1 WHERE id = 1")
    raw.commit()
    # work out every batch's scores now and save them, so the live site never does it on a page load
    from . import scoring
    prev = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = url
    try:
        scoring.invalidate()
        scoring.compute_all(pg)
    finally:
        if prev is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = prev
        scoring.invalidate()
    pg.close()
    src.close()
    if not quiet:
        for t, n in counts.items():
            print(f"  {t:16s} {n:6d} rows")
    return counts


def new_passwords(url, out_file):
    """Random password for every account; the list is written to a local CSV only."""
    pg = db.PgConn(url)
    users = pg.execute("SELECT id, name, email, role FROM users ORDER BY role, name").fetchall()
    out = []
    for u in users:
        pw = secrets.token_urlsafe(9)
        pg.execute("UPDATE users SET password_hash = ?, must_change_password = 1 WHERE id = ?", (hash_password(pw), u["id"]))
        out.append((u["role"], u["name"], u["email"], pw))
    pg.execute("DELETE FROM sessions")
    pg.commit()
    pg.close()
    out_file = Path(out_file)
    out_file.parent.mkdir(parents=True, exist_ok=True)
    with open(out_file, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["role", "name", "email", "password"])
        w.writerows(out)
    return len(out)


def _live_rows(url):
    """How many accounts the Postgres database holds (0 when it has no tables yet)."""
    pg = db.PgConn(url)
    try:
        if not pg.execute("SELECT to_regclass('users') IS NOT NULL ok").fetchone()["ok"]:
            return 0
        return pg.execute("SELECT COUNT(*) n FROM users").fetchone()["n"]
    finally:
        pg.close()


def main():
    from . import live
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--live", action="store_true", help="copy into the live database (address from .env.local)")
    p.add_argument("--sqlite", default=str(db.DB_PATH))
    p.add_argument("--reset", action="store_true", help="drop the Postgres tables first")
    p.add_argument("--new-passwords", action="store_true", help="give every account a new random password")
    p.add_argument("--yes", action="store_true", help="skip the confirmation (a backup is still taken before --reset)")
    a = p.parse_args()
    if not a.live:
        sys.exit("Pass --live to copy into the live database (the address comes from .env.local).")
    url = live.live_url()
    if not Path(a.sqlite).is_file():
        sys.exit(f"{a.sqlite} not found. Run `python run.py --seed` once to create it.")
    has_data = _live_rows(url)
    if a.reset and has_data:
        live.confirm(url, f"DELETE everything and replace it with {a.sqlite}", a.yes)
        from .pgbackup import backup
        print("Saving a backup of the current data first ...")
        backup(url)
    else:
        live.confirm(url, f"copy {a.sqlite} into it", a.yes)
    print(f"Copying {a.sqlite} to Postgres ...")
    copy(a.sqlite, url, reset=a.reset)
    if a.new_passwords:
        f = db.ROOT / "data" / "deploy-logins.csv"
        n = new_passwords(url, f)
        print(f"New passwords set for {n} accounts. They are listed in {f} (keep it private).")
    print("Done.")


if __name__ == "__main__":
    main()
