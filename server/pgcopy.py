"""Copy the SQLite database into Postgres (used once, before deploying).

    python -m server.pgcopy                     copy data/skillage.db -> $DATABASE_URL
    python -m server.pgcopy --reset             wipe the Postgres tables first
    python -m server.pgcopy --new-passwords     give every account a fresh random password
                                                and write them to data/deploy-logins.csv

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
          "batch_groups", "group_members", "attendance", "leave_requests", "leave_documents", "notifications", "module_ratings", "module_evals", "module_coverage"]
SERIAL_TABLES = [t for t in TABLES if t in db._ID_TABLES]


def _reset(pg):
    pg.execute("DROP VIEW IF EXISTS v_student_task")
    for t in reversed(TABLES + ["sessions", "app_state", "batch_state", "batch_scores"]):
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


def _load_env_file():
    """Read DATABASE_URL from .env.local (written by `vercel env pull`) if it isn't set."""
    for name in (".env.local", ".env"):
        p = db.ROOT / name
        if p.is_file():
            for line in p.read_text(encoding="utf-8").splitlines():
                k, _, v = line.partition("=")
                k, v = k.strip(), v.strip().strip('"').strip("'")
                if k in ("DATABASE_URL", "POSTGRES_URL") and v and not os.environ.get(k):
                    os.environ[k] = v


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--sqlite", default=str(db.DB_PATH))
    p.add_argument("--reset", action="store_true", help="drop the Postgres tables first")
    p.add_argument("--new-passwords", action="store_true", help="give every account a new random password")
    a = p.parse_args()
    _load_env_file()
    url = db.database_url()
    if not url:
        sys.exit("Set DATABASE_URL (or run `vercel env pull .env.local`) first.")
    if not Path(a.sqlite).is_file():
        sys.exit(f"{a.sqlite} not found. Run `python run.py --seed` once to create it.")
    print(f"Copying {a.sqlite} to Postgres ...")
    copy(a.sqlite, url, reset=a.reset)
    if a.new_passwords:
        f = db.ROOT / "data" / "deploy-logins.csv"
        n = new_passwords(url, f)
        print(f"New passwords set for {n} accounts. They are listed in {f} (keep it private).")
    print("Done.")


if __name__ == "__main__":
    main()
