"""Back up the live Postgres database into a local SQLite file.

    python -m server.pgbackup                   writes data/backups/live-YYYYMMDD-HHMM.db
    python -m server.pgbackup --out my.db       choose the file

The backup is an ordinary database file of this app (same tables), so you can open it locally
(SKILLAGE_DB=data/backups/live-....db python run.py) or put it back on the live site with:

    python -m server.pgcopy --sqlite data/backups/live-....db --reset

`pgcopy --reset` takes one of these backups automatically before it replaces anything.
Reads DATABASE_URL (or .env.local from `vercel env pull`). The live database is only read.
"""
import argparse
import sys
from datetime import datetime
from pathlib import Path

from . import db

BACKUP_DIR = db.ROOT / "data" / "backups"


def backup(url, out=None, quiet=False):
    """Copy every table of the Postgres database at `url` into a new SQLite file; returns its path."""
    from .pgcopy import TABLES
    out = Path(out) if out else BACKUP_DIR / f"live-{datetime.now():%Y%m%d-%H%M%S}.db"
    if out.exists():
        raise SystemExit(f"{out} already exists; choose another file.")
    out.parent.mkdir(parents=True, exist_ok=True)
    dst = db.connect_sqlite(out)
    db.init_db(dst)
    dst.execute("PRAGMA foreign_keys = OFF")
    src = db.PgConn(url)
    counts = {}
    try:
        for t in TABLES:
            src_cols = [r["column_name"] for r in src.execute(
                "SELECT column_name FROM information_schema.columns WHERE table_schema = 'public' AND table_name = ? "
                "ORDER BY ordinal_position", (t,)).fetchall()]
            dst_cols = {r[1] for r in dst.execute(f"PRAGMA table_info({t})")}
            cols = [c for c in src_cols if c in dst_cols]
            if not cols:
                continue
            data = [tuple(r.values()) for r in src.execute(f"SELECT {', '.join(cols)} FROM {t}").fetchall()]
            dst.execute(f"DELETE FROM {t}")  # drop the defaults a new database starts with (settings, ...)
            dst.executemany(f"INSERT INTO {t} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", data)
            counts[t] = len(data)
        dst.commit()
    except BaseException:
        dst.close()
        out.unlink(missing_ok=True)
        raise
    finally:
        src.close()
    dst.close()
    if not quiet:
        print(f"Backed up {sum(counts.values())} rows from {len(counts)} tables to {out}")
    return out


def main(argv=None):
    from .pgcopy import _load_env_file
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", help="the SQLite file to write (default: data/backups/live-<time>.db)")
    a = p.parse_args(argv)
    _load_env_file()
    url = db.database_url()
    if not url:
        sys.exit("Set DATABASE_URL (or run `vercel env pull .env.local`) first.")
    backup(url, a.out)


if __name__ == "__main__":
    main()
