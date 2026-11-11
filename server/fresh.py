"""Start with an empty database: no departments, batches, people or activities, just one admin account.

    python run.py --fresh                     wipe data/skillage.db and start empty (asks first)
    python -m server.fresh                    same, without starting the server
    python -m server.fresh --email you@institute.in --name "Your Name" --institute "Your Institute"

The admin gets a random temporary password, shown once here and saved in data/admin-login.txt
(never uploaded). They must choose their own password at first sign-in, then create departments,
batches, staff and students from the app (Manage, or the quick actions on the admin dashboard).

To give the live (Postgres) site the same clean start, run this first and then
    python -m server.pgcopy --reset --new-passwords
"""
import argparse
import secrets
import shutil
import sys
from datetime import datetime

from .auth import hash_password
from .db import DB_PATH, bump_version, connect_sqlite, init_db


def temp_password():
    return "Sk-" + secrets.token_urlsafe(8)


def fresh(email="admin@skillage.in", name="Admin", institute=None, backup=True, quiet=False):
    """Replace the local SQLite database with an empty one holding a single admin. Returns (email, password)."""
    if DB_PATH.exists() and backup:
        keep = DB_PATH.with_name(f"skillage-before-fresh-{datetime.now():%Y%m%d-%H%M%S}.db")
        shutil.copy2(DB_PATH, keep)
        if not quiet:
            print(f"Old database saved as {keep}")
    for p in (DB_PATH, DB_PATH.with_name(DB_PATH.name + "-wal"), DB_PATH.with_name(DB_PATH.name + "-shm")):
        if p.exists():
            p.unlink()
    conn = connect_sqlite()
    init_db(conn)  # empty tables + default settings
    if institute:
        conn.execute("INSERT OR REPLACE INTO settings(key, value) VALUES ('institute_name', ?)", (institute,))
    password = temp_password()
    conn.execute("""INSERT INTO users(name, email, password_hash, role, must_change_password)
                    VALUES (?,?,?,?,1)""", (name, email.strip().lower(), hash_password(password), "admin"))
    conn.commit()
    conn.close()
    bump_version()
    note = DB_PATH.parent / "admin-login.txt"  # next to the database (data/ for the normal one)
    note.write_text(f"Admin sign-in for a fresh start ({datetime.now():%d %b %Y %H:%M})\n"
                    f"Email:    {email.strip().lower()}\nPassword: {password}\n"
                    "You'll be asked to choose your own password at first sign-in. Delete this file afterwards.\n",
                    encoding="utf-8")
    if not quiet:
        print("\nEmpty database ready. Sign in as the admin:")
        print(f"    Email:    {email.strip().lower()}")
        print(f"    Password: {password}   (temporary: you'll choose your own at first sign-in)")
        print(f"Also saved in {note}\n")
    return email.strip().lower(), password


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--email", default="admin@skillage.in", help="the admin's sign-in email")
    p.add_argument("--name", default="Admin", help="the admin's name")
    p.add_argument("--institute", help="institute name (can also be changed later in Settings)")
    p.add_argument("--yes", action="store_true", help="don't ask before wiping an existing database")
    a = p.parse_args(argv)
    if DB_PATH.exists() and not a.yes:
        ans = input(f"This replaces everything in {DB_PATH} with an empty database "
                    "(a backup copy is kept). Continue? [y/N] ")
        if ans.strip().lower() not in ("y", "yes"):
            sys.exit("Nothing changed.")
    fresh(a.email, a.name, a.institute)


if __name__ == "__main__":
    main()
