"""The one door from your machine to the LIVE database.

`.env.local` (written by `npx vercel env pull .env.local`) holds the production DATABASE_URL. Local
tools never read it on their own: a command reaches the live database only when you pass `--live`,
and anything that writes asks you to type the database's host name first.

    python -m server.migrations --live        upgrade the live database (asks first)
    python -m server.pgbackup --live          back it up (read only)
    python -m server.pgcopy --live ...        copy local data into it (asks first)

`python run.py` and the tests never read `.env.local`. The tests also refuse a Neon address, so they
can't wipe real data by mistake.
"""
import os
import sys

from . import db

ENV_FILES = (".env.local", ".env")
URL_KEYS = ("DATABASE_URL", "POSTGRES_URL")


def _from_env_file():
    for name in ENV_FILES:
        p = db.ROOT / name
        if not p.is_file():
            continue
        for line in p.read_text(encoding="utf-8").splitlines():
            k, _, v = line.partition("=")
            k, v = k.strip(), v.strip().strip('"').strip("'")
            if k in URL_KEYS and v:
                return v
    return ""


def host(url):
    from psycopg.conninfo import conninfo_to_dict
    return conninfo_to_dict(url).get("host") or "localhost"


def is_hosted(url):
    """True for a hosted database (Neon, Vercel Postgres): never something a test may wipe."""
    try:
        h = host(url)
    except Exception:
        return True  # unreadable: be safe
    return h.endswith((".neon.tech", ".vercel-storage.com", ".supabase.co", ".rds.amazonaws.com"))


def live_url():
    """The live database's address, from the environment or .env.local. Exits if there is none."""
    url = db.database_url() or _from_env_file()
    if not url:
        sys.exit("No live database address. Run `npx vercel env pull .env.local` first.")
    return url


def use_live():
    """Point this process at the live database (for code that reads DATABASE_URL) and say so."""
    url = live_url()
    os.environ["DATABASE_URL"] = url
    print(f"Using the LIVE database at {host(url)}")
    return url


def confirm(url, action, yes=False):
    """Ask the person to type the host name before a write to the live database."""
    h = host(url)
    print(f"This will {action} on the LIVE database at {h}.")
    if yes:
        return
    if input(f"Type the host name ({h}) to continue: ").strip() != h:
        sys.exit("Stopped; nothing was changed.")
