"""Back up the live Postgres database into a local SQLite file.

    python -m server.pgbackup --live                writes data/backups/live-YYYYMMDD-HHMMSS.db
    python -m server.pgbackup --live --out my.db    choose the file

The backup is an ordinary database file of this app (same tables), so you can open it locally
(SKILLAGE_DB=data/backups/live-....db python run.py) or put it back on the live site with:

    python -m server.pgcopy --live --sqlite data/backups/live-....db --reset

`pgcopy --reset` takes one of these backups automatically before it replaces anything.
--live reads the address from .env.local (see server/live.py). The live database is only read.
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
    from . import live
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--live", action="store_true", help="back up the live database (address from .env.local)")
    p.add_argument("--out", help="the SQLite file to write (default: data/backups/live-<time>.db)")
    a = p.parse_args(argv)
    if not a.live:
        sys.exit("Pass --live to back up the live database (the address comes from .env.local).")
    url = live.live_url()
    print(f"Backing up the LIVE database at {live.host(url)} (read only) ...")
    backup(url, a.out)


if __name__ == "__main__":
    main()
