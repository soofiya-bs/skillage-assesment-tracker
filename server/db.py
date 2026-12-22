"""Database layer: schema, connection helpers, live reporting views.

Two backends share one set of queries:
  * SQLite (default) - zero installation, used for local runs and tests.
  * PostgreSQL - used when DATABASE_URL (or POSTGRES_URL) is set, e.g. on Vercel
    with Neon. PgConn translates the few SQLite-isms the queries use
    (? placeholders, INSERT OR IGNORE/REPLACE, lastrowid), and the Postgres
    schema adds datetime(), julianday() and SUM(boolean) so query text stays the same.
"""
import decimal
import functools
import os
import re
import sqlite3
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = Path(os.environ.get("SKILLAGE_DB", ROOT / "data" / "skillage.db"))
TIMEZONE = "Asia/Kolkata"
PG_TZ = "INTERVAL '+05:30' HOUR TO MINUTE"  # India has no DST; works without tz names installed

# Bumped on every write so cached score computations know when to refresh.
# (On Postgres the counter lives in the database, so every server instance sees it.)
_version_lock = threading.Lock()
_data_version = 0


def bump_version():
    global _data_version
    with _version_lock:
        _data_version += 1


def data_version(conn=None):
    if conn is not None and isinstance(conn, PgConn):
        r = conn.execute("SELECT version FROM app_state WHERE id = 1").fetchone()
        return ("pg", r[0] if r else 0)
    return _data_version


def database_url():
    return os.environ.get("DATABASE_URL") or os.environ.get("POSTGRES_URL") or ""


def using_postgres():
    return bool(database_url())


# ---------------------------------------------------------------- postgres adapter
class Row(dict):
    """A dict that also allows positional access (row[0]), like sqlite3.Row."""
    __slots__ = ()

    def __getitem__(self, k):
        if k.__class__ is int:
            return list(self.values())[k]
        return dict.__getitem__(self, k)


def _plain(v):
    t = v.__class__
    if t is decimal.Decimal:
        return float(v)
    if t is bool:  # comparisons in SELECT lists: SQLite gives 1/0
        return int(v)
    return v


# tables whose rows get an auto id (INSERTs into these return it as lastrowid)
_ID_TABLES = {"departments", "users", "batches", "tasks", "submissions", "events", "audit_log",
              "announcements", "assistant_log", "referrals", "grievances", "grievance_messages",
              "suggestions", "suggestion_messages", "department_modules", "batch_groups", "attendance", "leave_requests", "notifications", "module_ratings", "module_evals", "module_coverage", "enrollment_history",
              "attendance_sessions", "attendance_marks", "attendance_attempts"}
_INSERT_RX = re.compile(r"^\s*INSERT\s+(?:OR\s+(IGNORE|REPLACE)\s+)?INTO\s+(\w+)", re.I)


@functools.lru_cache(maxsize=1024)
def _translate(sql, has_params, many=False):
    """SQLite-flavoured SQL -> Postgres. Returns (sql, returns_id)."""
    if re.match(r"^\s*PRAGMA", sql, re.I):
        return None, False
    out, quote = [], None
    for ch in sql:  # ? -> %s outside string literals; escape % when params are bound
        if quote:
            out.append("%%" if ch == "%" and has_params else ch)
            if ch == quote:
                quote = None
        elif ch in ("'", '"'):
            quote = ch
            out.append(ch)
        elif ch == "?":
            out.append("%s")
        elif ch == "%" and has_params:
            out.append("%%")
        else:
            out.append(ch)
    sql = "".join(out).rstrip().rstrip(";")
    m = _INSERT_RX.match(sql)
    returns_id = False
    if m:
        mode, table = (m.group(1) or "").upper(), m.group(2).lower()
        sql = _INSERT_RX.sub(f"INSERT INTO {m.group(2)}", sql, count=1)
        if mode == "IGNORE":
            sql += " ON CONFLICT DO NOTHING"
        elif mode == "REPLACE":
            if table != "settings":
                raise ValueError("INSERT OR REPLACE is only translated for settings")
            sql += " ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value"
        if table in _ID_TABLES and not many and "RETURNING" not in sql.upper():
            sql += " RETURNING id"
            returns_id = True
    return sql, returns_id


class PgCursor:
    def __init__(self, cur, returns_id=False):
        self._cur, self.lastrowid = cur, None
        self._names = None
        if returns_id and cur is not None:
            r = cur.fetchone()
            self.lastrowid = r[0] if r else None

    def _columns(self):
        # read once per result: psycopg builds new column objects every time .description is read,
        # which made large results (the scores of thousands of students) several times slower
        if self._names is None:
            d = self._cur.description if self._cur is not None else None
            self._names = [c.name for c in d] if d is not None else ()
        return self._names

    def _row(self, r, names):
        if r is None:
            return None
        return Row(zip(names, map(_plain, r)))

    def fetchone(self):
        names = self._columns()
        if not names:
            return None
        return self._row(self._cur.fetchone(), names)

    def fetchall(self):
        names = self._columns()
        if not names:
            return []
        return [self._row(r, names) for r in self._cur.fetchall()]

    def __iter__(self):
        return iter(self.fetchall())


class PgConn:
    """Just enough of the sqlite3.Connection API for this app, on top of psycopg 3."""
    def __init__(self, url):
        import psycopg  # only needed when running on Postgres
        self._c = psycopg.connect(url, autocommit=False, prepare_threshold=None, connect_timeout=10)
        self._c.execute(f"SET TIME ZONE {PG_TZ}")

    def execute(self, sql, params=()):
        params = tuple(params or ())
        q, returns_id = _translate(sql, bool(params))
        if q is None:
            return PgCursor(None)
        cur = self._c.cursor()
        cur.execute(q, params or None)
        return PgCursor(cur, returns_id)

    def executemany(self, sql, seq):
        seq = [tuple(p) for p in seq]
        if not seq:
            return PgCursor(None)
        q, _ = _translate(sql, True, many=True)
        cur = self._c.cursor()
        cur.executemany(q, seq)
        return PgCursor(None)

    def executescript(self, script):
        self._c.execute(script)

    # While a request runs, commit() only notes that the handler wants its changes kept; the request
    # router commits once at the end (with the audit entry), or rolls everything back on an error.
    # commit_now() commits immediately, for the few writes that must stick even if the request fails.
    defer_commit = False
    commit_requested = False

    def commit(self):
        if self.defer_commit:
            self.commit_requested = True
            return
        self._c.commit()

    def commit_now(self):
        self._c.commit()

    def rollback(self):
        self._c.rollback()

    def close(self):
        self._c.close()


_SQL = Path(__file__).with_name("sql")
# The schemas for a brand-new database (server/sql/*.sql); existing ones are upgraded by server/migrations.py.
PG_SCHEMA = ((_SQL / "postgres.sql").read_text(encoding="utf-8")
             .replace("__NOW__", f"to_char(now() AT TIME ZONE {PG_TZ}, 'YYYY-MM-DD HH24:MI:SS')")
             .replace("__TZ__", PG_TZ))


SCHEMA = (_SQL / "sqlite.sql").read_text(encoding="utf-8")

DEFAULT_SETTINGS = {
    # The overall score blends two categories (re-normalised if a student has no data in one):
    # Activity hour (assignments, class activities, timeliness) and Modules (monthly module evaluations).
    "w_activity_hour": "0.5",
    "w_modules": "0.5",
    "w_attendance": "0.5",
    # Weights inside Activity hour (re-normalised if a component has no data).
    "w_assignment": "0.45",
    "w_class_activity": "0.40",
    "w_timeliness": "0.15",
    # Cross-batch fairness: blend of absolute score and rank inside own batch.
    "w_absolute": "0.70",
    "w_percentile": "0.30",
    # Eligibility for "best student" titles.
    "min_closed_tasks": "3",
    "min_completion": "0.6",
    "at_risk_below": "45",
    "institute_name": "Skillage",
    # Refer & Earn reward (in rupees) credited when a referred friend enrols.
    "referral_reward_first": "2000",  # a student's first friend who enrols
    "referral_reward_next": "3000",  # each friend after that (staff referrals earn nothing)
    # Voice assistant questions per person per day (0 = unlimited).
    "ai_daily_limit": "100",
    # Time slots suggested by "Auto-generate timetable" (comma separated, HH:MM-HH:MM).
    "slots_offline": "09:30-11:00, 11:15-12:45, 14:00-15:30",
    "slots_online": "18:00-19:30, 19:45-21:00",
    # Each batch timing's regular day: per weekday, its classes and activity hours ("activity"). Batches with a
    # day plan use it for the timetable and the quick times when scheduling; an empty plan uses the slots above.
    "day_plan_morning": "",
    "day_plan_afternoon": "Mon-Thu 13:30-16:00 class, 16:00-16:30 activity; Fri 14:00-16:30 class",
    "day_plan_full_day": "",
    # QR attendance: how long a session accepts scans, and how often its QR code changes (0 = never).
    # Each session keeps the values it started with.
    "att_window_minutes": "5",
    "att_rotate_seconds": "15",
    # Refer & Earn share message; {institute} and {code} are filled in.
    "referral_message": "Hi! I'm with {institute}. Use my referral code {code} when you join a {institute} course "
                        "(AI integrated, job-ready training). Ask me for details!",
}


def connect():
    """Postgres when DATABASE_URL is set, otherwise the local SQLite file."""
    if using_postgres():
        return PgConn(database_url())
    return connect_sqlite()


_pool, _pool_lock = [], threading.Lock()
_POOL_MAX = 4


def acquire():
    """A connection for one request. Postgres connections are reused between requests
    (opening one costs a TLS handshake); SQLite connections are cheap and per request."""
    if not using_postgres():
        return connect_sqlite()
    import time as _t
    while True:
        with _pool_lock:
            c = _pool.pop() if _pool else None
        if c is None:
            return PgConn(database_url())
        if c._c.closed or c._c.broken:
            continue
        if _t.monotonic() - getattr(c, "_last", 0) > 60:  # idle a while: make sure it's still alive
            try:
                c._c.execute("SELECT 1")
                c._c.rollback()
            except Exception:
                try:
                    c.close()
                except Exception:
                    pass
                continue
        return c


def release(c):
    c.defer_commit = c.commit_requested = False
    if not isinstance(c, PgConn):
        c.close()
        return
    import time as _t
    try:
        c.rollback()  # end whatever the request left open
    except Exception:
        try:
            c.close()
        except Exception:
            pass
        return
    if c._c.closed or c._c.broken:
        return
    c._last = _t.monotonic()
    with _pool_lock:
        if len(_pool) < _POOL_MAX:
            _pool.append(c)
            return
    c.close()


class SqliteConn(sqlite3.Connection):
    """sqlite3 connection with the same deferred commit() / commit_now() as PgConn."""
    defer_commit = False
    commit_requested = False

    def commit(self):
        if self.defer_commit:
            self.commit_requested = True
            return
        super().commit()

    def commit_now(self):
        super().commit()


def connect_sqlite(path=None):
    path = Path(path or DB_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10, factory=SqliteConn)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


_schema_ok = False


def ensure_schema(conn):
    """Request path: one small query per server process to confirm the database is up to date.

    The real upgrade is `python -m server.migrations`, run before deploying. If that step was
    missed, the first request of a process applies what is pending (under a lock, so only one
    instance does it) rather than failing every request."""
    global _schema_ok
    if _schema_ok:
        return
    from . import migrations
    if migrations.current_version(conn) < migrations.LATEST:
        print("Database schema is behind this code; applying migrations now. "
              "Run `python -m server.migrations` before deploying next time.")
        conn.rollback()
        migrations.migrate(conn, log=print)
    else:
        conn.rollback()  # end the read-only check's transaction
    _schema_ok = True


def init_db(conn=None):
    """Create or upgrade the schema (both databases) through the versioned migrations."""
    from . import migrations
    own = conn is None
    conn = conn or connect()
    try:
        migrations.migrate(conn)
    finally:
        if own:
            conn.close()


def upgrade_old_sqlite(conn):
    """Bring a SQLite database created by an early release up to the baseline columns
    (part of migration 1; CREATE TABLE IF NOT EXISTS can't add columns to existing tables)."""
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='batches'").fetchone():
        # databases created before class days existed
        cols = {r[1] for r in conn.execute("PRAGMA table_info(batches)")}
        if "class_days" not in cols:
            conn.execute("ALTER TABLE batches ADD COLUMN class_days TEXT")
        if "timing" not in cols:
            conn.execute("ALTER TABLE batches ADD COLUMN timing TEXT NOT NULL DEFAULT 'full_day'")
        for table, col in (("tasks", "criteria"), ("submissions", "criteria_scores"), ("events", "subject")):
            tcols = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
            if tcols and col not in tcols:  # (a table that doesn't exist yet is created below with the column)
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} TEXT")
        mcols = {r[1] for r in conn.execute("PRAGMA table_info(module_ratings)")}
        for col in ("engagement", "activity", "understanding"):
            if mcols and col not in mcols:
                conn.execute(f"ALTER TABLE module_ratings ADD COLUMN {col} INTEGER")
        bscols = {r[1] for r in conn.execute("PRAGMA table_info(batch_subjects)")}
        if bscols and "position" not in bscols:
            conn.execute("ALTER TABLE batch_subjects ADD COLUMN position INTEGER")
        tcols = {r[1] for r in conn.execute("PRAGMA table_info(tasks)")}
        if tcols and "group_wise" not in tcols:
            conn.execute("ALTER TABLE tasks ADD COLUMN group_wise INTEGER NOT NULL DEFAULT 0")
        dcols = {r[1] for r in conn.execute("PRAGMA table_info(departments)")}
        if "modes" not in dcols:
            conn.execute("ALTER TABLE departments ADD COLUMN modes TEXT NOT NULL DEFAULT 'online,offline'")
        if "subjects" not in dcols:
            conn.execute("ALTER TABLE departments ADD COLUMN subjects TEXT")
        ucols = {r[1] for r in conn.execute("PRAGMA table_info(users)")}
        if "must_change_password" not in ucols:
            conn.execute("ALTER TABLE users ADD COLUMN must_change_password INTEGER NOT NULL DEFAULT 0")
        ecols = {r[1] for r in conn.execute("PRAGMA table_info(events)")}
        if ecols and "extra" not in ecols:
            conn.execute("ALTER TABLE events ADD COLUMN extra INTEGER NOT NULL DEFAULT 0")
        _widen_sqlite_role_check(conn)
        _widen_sqlite_check(conn, "events", "'activity'", r"\('class','meeting'", "('class','activity','meeting'")


def _widen_sqlite_role_check(conn):
    """Databases created before the sales_head / operations roles: allow them in users.role."""
    _widen_sqlite_check(conn, "users", "'operations'", r"'faculty','student'(,'sales_head')?\)",
                        "'faculty','student','sales_head','operations')")


def _widen_sqlite_check(conn, table, marker, pattern, repl):
    """Allow a new value in a CHECK constraint of an older database (users.role, events.kind).
    SQLite can't ALTER a CHECK constraint, so this edits the stored table definition, as the SQLite
    docs describe for constraint changes that don't affect stored rows (sqlite.org/lang_altertable.html)."""
    sql = (conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone() or [""])[0]
    if not sql or marker in sql:
        return
    new = re.sub(pattern, repl, sql, count=1)
    if new == sql:
        return  # unexpected definition: leave it alone
    conn.commit()
    version = conn.execute("PRAGMA schema_version").fetchone()[0]
    conn.execute("PRAGMA writable_schema = ON")
    conn.execute("UPDATE sqlite_master SET sql = ? WHERE type='table' AND name=?", (new, table))
    conn.execute(f"PRAGMA schema_version = {version + 1}")
    conn.execute("PRAGMA writable_schema = OFF")
    conn.commit()
    if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
        raise RuntimeError(f"database integrity check failed after widening the {table} check")


def _view_sql():
    """The live reporting view, shared by both databases (it is plain SQL)."""
    return "DROP VIEW IF EXISTS v_student_task;" + SCHEMA.split("DROP VIEW IF EXISTS v_student_task;", 1)[1]


def backfill_batches(conn):
    """Give older batches class days and a subject list (taken from current teacher assignments)."""
    conn.execute("""UPDATE batches SET class_days = CASE mode WHEN 'offline' THEN '0,1,2,3,4,5' ELSE '0,1,2,3,4' END
                    WHERE class_days IS NULL OR class_days = ''""")
    conn.execute("""INSERT OR IGNORE INTO batch_subjects(batch_id, subject)
                    SELECT DISTINCT batch_id, subject FROM faculty_batches""")


def tuples(conn, sql, params=()):
    """Rows as plain tuples (no column names): for the few hot queries that read many thousands of rows."""
    if isinstance(conn, PgConn):
        q, _ = _translate(sql, bool(params))
        cur = conn._c.cursor()
        cur.execute(q, tuple(params) or None)
        return cur.fetchall()
    return conn.execute(sql, params).fetchall()


def rows(conn, sql, params=()):
    return [dict(r) for r in conn.execute(sql, params).fetchall()]


def row(conn, sql, params=()):
    r = conn.execute(sql, params).fetchone()
    return dict(r) if r else None


def institute_name(conn):
    """The institute's name from Settings (shown in rankings, emails and the voice assistant)."""
    return str(get_settings(conn).get("institute_name") or "Skillage").strip() or "Skillage"


def get_settings(conn):
    s = dict(DEFAULT_SETTINGS)  # anything not saved yet falls back to its default
    s.update({r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM settings")})
    out = {}
    for k, v in s.items():
        try:
            out[k] = float(v)
        except ValueError:
            out[k] = v
    return out
