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
    def __getitem__(self, k):
        if isinstance(k, int):
            return list(self.values())[k]
        return super().__getitem__(k)


def _plain(v):
    if isinstance(v, decimal.Decimal):
        return float(v)
    if isinstance(v, bool):  # comparisons in SELECT lists: SQLite gives 1/0
        return int(v)
    return v


# tables whose rows get an auto id (INSERTs into these return it as lastrowid)
_ID_TABLES = {"departments", "users", "batches", "tasks", "submissions", "events", "audit_log",
              "announcements", "assistant_log", "referrals", "grievances", "grievance_messages",
              "suggestions", "suggestion_messages", "department_modules", "batch_groups", "attendance", "leave_requests", "notifications", "module_ratings", "module_evals", "module_coverage"}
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
        self._first = None
        if returns_id and cur is not None:
            r = cur.fetchone()
            self.lastrowid = r[0] if r else None

    def _row(self, r):
        if r is None:
            return None
        names = [d.name for d in self._cur.description]
        return Row(zip(names, (_plain(v) for v in r)))

    def fetchone(self):
        if self._cur is None or self._cur.description is None:
            return None
        return self._row(self._cur.fetchone())

    def fetchall(self):
        if self._cur is None or self._cur.description is None:
            return []
        return [self._row(r) for r in self._cur.fetchall()]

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


PG_SCHEMA = """
-- SQLite-compatible helpers so the same query text works on both databases
CREATE OR REPLACE FUNCTION datetime(a text, b text) RETURNS text LANGUAGE sql STABLE AS
  $f$ SELECT to_char(now() AT TIME ZONE __TZ__, 'YYYY-MM-DD HH24:MI:SS') $f$;
CREATE OR REPLACE FUNCTION julianday(a text) RETURNS double precision LANGUAGE sql STABLE AS
  $f$ SELECT extract(epoch FROM a::timestamp) / 86400.0 + 2440587.5 $f$;
CREATE OR REPLACE FUNCTION sk_bool_add(acc bigint, v boolean) RETURNS bigint LANGUAGE sql IMMUTABLE AS
  $f$ SELECT acc + CASE WHEN v THEN 1 ELSE 0 END $f$;
CREATE OR REPLACE AGGREGATE sum(boolean) (SFUNC = sk_bool_add, STYPE = bigint, INITCOND = '0');

CREATE TABLE IF NOT EXISTS departments (
    id BIGSERIAL PRIMARY KEY, name TEXT NOT NULL UNIQUE, code TEXT NOT NULL UNIQUE,
    modes TEXT NOT NULL DEFAULT 'online,offline', subjects TEXT);
ALTER TABLE departments ADD COLUMN IF NOT EXISTS modes TEXT NOT NULL DEFAULT 'online,offline';
-- the department's subjects (added later): JSON list; new batches start with them
ALTER TABLE departments ADD COLUMN IF NOT EXISTS subjects TEXT;
CREATE TABLE IF NOT EXISTS users (
    id BIGSERIAL PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('admin','academic_head','dept_head','mentor','faculty','student','sales_head','operations')),
    department_id BIGINT REFERENCES departments(id), phone TEXT,
    active INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL DEFAULT (__NOW__),
    must_change_password INTEGER NOT NULL DEFAULT 0);
ALTER TABLE users ADD COLUMN IF NOT EXISTS must_change_password INTEGER NOT NULL DEFAULT 0;
-- roles added later (sales_head, operations): widen the role check, only on databases that need it
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid = 'users'::regclass AND conname = 'users_role_check'
                 AND position('operations' in pg_get_constraintdef(oid)) > 0) THEN
    ALTER TABLE users DROP CONSTRAINT IF EXISTS users_role_check;
    ALTER TABLE users ADD CONSTRAINT users_role_check CHECK (role IN ('admin','academic_head','dept_head','mentor','faculty','student','sales_head','operations'));
  END IF;
END $$;
CREATE TABLE IF NOT EXISTS login_attempts (key TEXT NOT NULL, at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_login_attempts ON login_attempts(key, at);
CREATE TABLE IF NOT EXISTS password_resets (
    token_hash TEXT PRIMARY KEY, user_id BIGINT NOT NULL REFERENCES users(id),
    expires_at TEXT NOT NULL, used INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS audit_log (
    id BIGSERIAL PRIMARY KEY, user_id BIGINT REFERENCES users(id), action TEXT NOT NULL,
    target TEXT, detail TEXT, ip TEXT, created_at TEXT NOT NULL DEFAULT (__NOW__));
CREATE INDEX IF NOT EXISTS ix_audit_created ON audit_log(created_at);
CREATE TABLE IF NOT EXISTS batches (
    id BIGSERIAL PRIMARY KEY, name TEXT NOT NULL UNIQUE,
    department_id BIGINT NOT NULL REFERENCES departments(id),
    mode TEXT NOT NULL CHECK (mode IN ('online','offline')), mentor_id BIGINT REFERENCES users(id),
    start_date TEXT, end_date TEXT, active INTEGER NOT NULL DEFAULT 1, class_days TEXT,
    timing TEXT NOT NULL DEFAULT 'full_day');
-- batch timing (added later): morning | afternoon | full_day
ALTER TABLE batches ADD COLUMN IF NOT EXISTS timing TEXT NOT NULL DEFAULT 'full_day';
CREATE TABLE IF NOT EXISTS batch_subjects (
    batch_id BIGINT NOT NULL REFERENCES batches(id) ON DELETE CASCADE, subject TEXT NOT NULL,
    PRIMARY KEY (batch_id, subject));
CREATE TABLE IF NOT EXISTS enrollments (
    student_id BIGINT PRIMARY KEY REFERENCES users(id), batch_id BIGINT NOT NULL REFERENCES batches(id),
    roll_no TEXT NOT NULL UNIQUE, joined_on TEXT);
CREATE TABLE IF NOT EXISTS faculty_batches (
    faculty_id BIGINT NOT NULL REFERENCES users(id), batch_id BIGINT NOT NULL REFERENCES batches(id),
    subject TEXT NOT NULL, PRIMARY KEY (faculty_id, batch_id, subject));
CREATE TABLE IF NOT EXISTS tasks (
    id BIGSERIAL PRIMARY KEY, title TEXT NOT NULL, description TEXT,
    kind TEXT NOT NULL CHECK (kind IN ('assignment','class_activity')), category TEXT,
    batch_id BIGINT NOT NULL REFERENCES batches(id), created_by BIGINT NOT NULL REFERENCES users(id),
    max_score DOUBLE PRECISION NOT NULL DEFAULT 10 CHECK (max_score > 0),
    weight DOUBLE PRECISION NOT NULL DEFAULT 1 CHECK (weight > 0),
    assigned_on TEXT NOT NULL, due_date TEXT, created_at TEXT NOT NULL DEFAULT (__NOW__), criteria TEXT);
-- evaluation criteria (added later): JSON [{"name": ..., "max": ...}], per-criterion marks on submissions
ALTER TABLE tasks ADD COLUMN IF NOT EXISTS criteria TEXT;
-- group-wise evaluation (added later): one mark per group, given to every member
ALTER TABLE tasks ADD COLUMN IF NOT EXISTS group_wise INTEGER NOT NULL DEFAULT 0;
CREATE TABLE IF NOT EXISTS submissions (
    id BIGSERIAL PRIMARY KEY, task_id BIGINT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    student_id BIGINT NOT NULL REFERENCES users(id), content TEXT, link TEXT, submitted_at TEXT,
    score DOUBLE PRECISION, feedback TEXT, evaluated_by BIGINT REFERENCES users(id), evaluated_at TEXT,
    criteria_scores TEXT, UNIQUE (task_id, student_id));
ALTER TABLE submissions ADD COLUMN IF NOT EXISTS criteria_scores TEXT;
CREATE TABLE IF NOT EXISTS events (
    id BIGSERIAL PRIMARY KEY, title TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('class','activity','meeting','exam','event')),
    start_at TEXT NOT NULL, end_at TEXT NOT NULL, batch_id BIGINT REFERENCES batches(id),
    department_id BIGINT REFERENCES departments(id), host_id BIGINT REFERENCES users(id), mode TEXT,
    location TEXT, notes TEXT, created_by BIGINT REFERENCES users(id),
    created_at TEXT NOT NULL DEFAULT (__NOW__), CHECK (end_at > start_at));
-- the module / subject a class covers (added later; older classes fall back to a title matching a batch subject)
ALTER TABLE events ADD COLUMN IF NOT EXISTS subject TEXT;
-- activity hours (added later): a session kind of their own, and "extra" for sessions beyond the regular day plan
ALTER TABLE events ADD COLUMN IF NOT EXISTS extra INTEGER NOT NULL DEFAULT 0;
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid = 'events'::regclass AND conname = 'events_kind_check'
                 AND position('activity' in pg_get_constraintdef(oid)) > 0) THEN
    ALTER TABLE events DROP CONSTRAINT IF EXISTS events_kind_check;
    ALTER TABLE events ADD CONSTRAINT events_kind_check CHECK (kind IN ('class','activity','meeting','exam','event'));
  END IF;
END $$;
CREATE TABLE IF NOT EXISTS announcements (
    id BIGSERIAL PRIMARY KEY, title TEXT NOT NULL, body TEXT NOT NULL,
    scope TEXT NOT NULL CHECK (scope IN ('all','department','batch','role')), scope_value TEXT,
    priority TEXT NOT NULL DEFAULT 'normal' CHECK (priority IN ('normal','high')),
    created_by BIGINT REFERENCES users(id), created_at TEXT NOT NULL DEFAULT (__NOW__), expires_at TEXT);
CREATE TABLE IF NOT EXISTS sessions (
    token TEXT PRIMARY KEY, user_id BIGINT NOT NULL REFERENCES users(id), expires_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS assistant_log (
    id BIGSERIAL PRIMARY KEY, user_id BIGINT REFERENCES users(id), question TEXT NOT NULL, answer TEXT,
    engine TEXT, created_at TEXT NOT NULL DEFAULT (__NOW__));
CREATE TABLE IF NOT EXISTS referrals (
    id BIGSERIAL PRIMARY KEY, referrer_id BIGINT NOT NULL REFERENCES users(id), name TEXT NOT NULL,
    phone TEXT NOT NULL, email TEXT, course TEXT, note TEXT,
    status TEXT NOT NULL DEFAULT 'new' CHECK (status IN ('new','contacted','enrolled','not_interested')),
    reward DOUBLE PRECISION, paid_at TEXT, created_at TEXT NOT NULL DEFAULT (__NOW__), updated_at TEXT);

CREATE INDEX IF NOT EXISTS ix_ref_referrer ON referrals(referrer_id);

-- grievance redressal: raised by students and staff, handled by the admin / academic head
CREATE TABLE IF NOT EXISTS grievances (
    id BIGSERIAL PRIMARY KEY, user_id BIGINT NOT NULL REFERENCES users(id),
    category TEXT NOT NULL, subject TEXT NOT NULL, description TEXT NOT NULL,
    anonymous INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','in_review','resolved','closed')),
    handled_by BIGINT REFERENCES users(id),
    created_at TEXT NOT NULL DEFAULT (__NOW__), updated_at TEXT, resolved_at TEXT);
CREATE INDEX IF NOT EXISTS ix_griev_user ON grievances(user_id);
CREATE TABLE IF NOT EXISTS grievance_messages (
    id BIGSERIAL PRIMARY KEY, grievance_id BIGINT NOT NULL REFERENCES grievances(id) ON DELETE CASCADE,
    user_id BIGINT NOT NULL REFERENCES users(id), body TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (__NOW__));
CREATE INDEX IF NOT EXISTS ix_griev_msg ON grievance_messages(grievance_id);

-- suggestions from the Department of Operations: to a batch (its mentor) or a department (its head)
CREATE TABLE IF NOT EXISTS suggestions (
    id BIGSERIAL PRIMARY KEY, title TEXT NOT NULL, body TEXT NOT NULL,
    batch_id BIGINT REFERENCES batches(id) ON DELETE CASCADE,
    department_id BIGINT REFERENCES departments(id) ON DELETE CASCADE,
    status TEXT NOT NULL DEFAULT 'new' CHECK (status IN ('new','in_progress','done','declined')),
    created_by BIGINT NOT NULL REFERENCES users(id), handled_by BIGINT REFERENCES users(id),
    created_at TEXT NOT NULL DEFAULT (__NOW__), updated_at TEXT,
    CHECK ((batch_id IS NULL) <> (department_id IS NULL)));
CREATE INDEX IF NOT EXISTS ix_sugg_batch ON suggestions(batch_id);
CREATE INDEX IF NOT EXISTS ix_sugg_dept ON suggestions(department_id);
CREATE TABLE IF NOT EXISTS suggestion_messages (
    id BIGSERIAL PRIMARY KEY, suggestion_id BIGINT NOT NULL REFERENCES suggestions(id) ON DELETE CASCADE,
    user_id BIGINT NOT NULL REFERENCES users(id), body TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (__NOW__));
CREATE INDEX IF NOT EXISTS ix_sugg_msg ON suggestion_messages(suggestion_id);

-- department modules (the syllabus), in order, and the faculty who manage each one
CREATE TABLE IF NOT EXISTS department_modules (
    id BIGSERIAL PRIMARY KEY, department_id BIGINT NOT NULL REFERENCES departments(id) ON DELETE CASCADE,
    name TEXT NOT NULL, position INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (__NOW__));
CREATE INDEX IF NOT EXISTS ix_modules_dept ON department_modules(department_id, position);
CREATE TABLE IF NOT EXISTS module_faculty (
    module_id BIGINT NOT NULL REFERENCES department_modules(id) ON DELETE CASCADE,
    faculty_id BIGINT NOT NULL REFERENCES users(id),
    PRIMARY KEY (module_id, faculty_id));
CREATE INDEX IF NOT EXISTS ix_module_faculty ON module_faculty(faculty_id);

-- the departments a staff member works in (users.department_id is their main one)
CREATE TABLE IF NOT EXISTS user_departments (
    user_id BIGINT NOT NULL REFERENCES users(id),
    department_id BIGINT NOT NULL REFERENCES departments(id) ON DELETE CASCADE,
    PRIMARY KEY (user_id, department_id));
CREATE INDEX IF NOT EXISTS ix_user_departments ON user_departments(department_id);

-- class groups: the batch mentor splits the class into named groups, each with a leader
CREATE TABLE IF NOT EXISTS batch_groups (
    id BIGSERIAL PRIMARY KEY, batch_id BIGINT NOT NULL REFERENCES batches(id) ON DELETE CASCADE,
    name TEXT NOT NULL, leader_id BIGINT REFERENCES users(id),
    created_at TEXT NOT NULL DEFAULT (__NOW__));
CREATE INDEX IF NOT EXISTS ix_groups_batch ON batch_groups(batch_id);
CREATE TABLE IF NOT EXISTS group_members (
    group_id BIGINT NOT NULL REFERENCES batch_groups(id) ON DELETE CASCADE,
    student_id BIGINT NOT NULL REFERENCES users(id),
    PRIMARY KEY (group_id, student_id));
CREATE INDEX IF NOT EXISTS ix_group_members ON group_members(student_id);

-- attendance: one row per student per class day (status, arrival / leaving time, who marked it and when)
CREATE TABLE IF NOT EXISTS attendance (
    id BIGSERIAL PRIMARY KEY, batch_id BIGINT NOT NULL REFERENCES batches(id) ON DELETE CASCADE,
    student_id BIGINT NOT NULL REFERENCES users(id), day TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('present','late','absent','leave')),
    check_in TEXT, check_out TEXT, note TEXT,
    marked_by BIGINT REFERENCES users(id), marked_at TEXT NOT NULL DEFAULT (__NOW__),
    UNIQUE (batch_id, student_id, day));
CREATE INDEX IF NOT EXISTS ix_attendance_day ON attendance(batch_id, day);
CREATE INDEX IF NOT EXISTS ix_attendance_student ON attendance(student_id, day);

-- leave_requests: a student asks for leave; the batch mentor (or a head) approves or rejects it
CREATE TABLE IF NOT EXISTS leave_requests (
    id BIGSERIAL PRIMARY KEY, student_id BIGINT NOT NULL REFERENCES users(id), batch_id BIGINT REFERENCES batches(id) ON DELETE SET NULL,
    from_day TEXT NOT NULL, to_day TEXT NOT NULL, reason TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','approved','rejected','cancelled')),
    reply TEXT, decided_by BIGINT REFERENCES users(id), decided_at TEXT, created_at TEXT NOT NULL DEFAULT (__NOW__));
CREATE INDEX IF NOT EXISTS ix_leaves_batch ON leave_requests(batch_id, status);
CREATE INDEX IF NOT EXISTS ix_leaves_student ON leave_requests(student_id);
-- leave_documents: an optional supporting document for a leave request (PDF or image, base64; Vercel has no disk)
CREATE TABLE IF NOT EXISTS leave_documents (
    leave_id BIGINT PRIMARY KEY REFERENCES leave_requests(id) ON DELETE CASCADE,
    filename TEXT NOT NULL, mime TEXT NOT NULL, size BIGINT NOT NULL, data TEXT NOT NULL);

-- notifications: in-app messages for one person (e.g. "your leave was approved"); read_at is set once seen
CREATE TABLE IF NOT EXISTS notifications (
    id BIGSERIAL PRIMARY KEY, user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    kind TEXT NOT NULL, title TEXT NOT NULL, body TEXT, link TEXT, read_at TEXT,
    created_at TEXT NOT NULL DEFAULT (__NOW__));
CREATE INDEX IF NOT EXISTS ix_notifications_user ON notifications(user_id, id);

-- module_ratings: each month, the faculty who taught a module rates every student in the batch out of 10
CREATE TABLE IF NOT EXISTS module_ratings (
    id BIGSERIAL PRIMARY KEY, batch_id BIGINT NOT NULL REFERENCES batches(id) ON DELETE CASCADE,
    student_id BIGINT NOT NULL REFERENCES users(id), month TEXT NOT NULL, subject TEXT NOT NULL,
    score BIGINT NOT NULL CHECK (score BETWEEN 0 AND 10), note TEXT,
    rated_by BIGINT REFERENCES users(id), rated_at TEXT NOT NULL DEFAULT (__NOW__),
    UNIQUE (batch_id, student_id, month, subject));
CREATE INDEX IF NOT EXISTS ix_module_ratings_batch ON module_ratings(batch_id, month);
CREATE INDEX IF NOT EXISTS ix_module_ratings_student ON module_ratings(student_id);
-- each module's evaluation criteria (1-5 each): engagement in class, activity submission (only when the faculty
-- turns it on for that module and month), overall understanding; score keeps the total scaled to 0-10
ALTER TABLE module_ratings ADD COLUMN IF NOT EXISTS engagement BIGINT;
ALTER TABLE module_ratings ADD COLUMN IF NOT EXISTS activity BIGINT;
ALTER TABLE module_ratings ADD COLUMN IF NOT EXISTS understanding BIGINT;
-- module_evals: per batch, month and module, whether activity submission is one of the criteria
CREATE TABLE IF NOT EXISTS module_evals (
    id BIGSERIAL PRIMARY KEY, batch_id BIGINT NOT NULL REFERENCES batches(id) ON DELETE CASCADE,
    month TEXT NOT NULL, subject TEXT NOT NULL, activity_on BIGINT NOT NULL DEFAULT 0,
    updated_by BIGINT REFERENCES users(id), updated_at TEXT NOT NULL DEFAULT (__NOW__),
    UNIQUE (batch_id, month, subject));
-- module_coverage: the mentor marks the modules a batch covered in a month (for months before the timetable was
-- used); classes on the timetable count on their own
CREATE TABLE IF NOT EXISTS module_coverage (
    id BIGSERIAL PRIMARY KEY, batch_id BIGINT NOT NULL REFERENCES batches(id) ON DELETE CASCADE,
    month TEXT NOT NULL, subject TEXT NOT NULL,
    marked_by BIGINT REFERENCES users(id), marked_at TEXT NOT NULL DEFAULT (__NOW__),
    UNIQUE (batch_id, month, subject));
-- each batch's own module order
ALTER TABLE batch_subjects ADD COLUMN IF NOT EXISTS position BIGINT;
CREATE INDEX IF NOT EXISTS ix_tasks_batch ON tasks(batch_id);
CREATE INDEX IF NOT EXISTS ix_tasks_creator ON tasks(created_by);
CREATE INDEX IF NOT EXISTS ix_sub_student ON submissions(student_id);
CREATE INDEX IF NOT EXISTS ix_events_start ON events(start_at);
CREATE INDEX IF NOT EXISTS ix_enroll_batch ON enrollments(batch_id);
CREATE INDEX IF NOT EXISTS ix_tasks_due ON tasks(due_date);

-- Per-batch change counters (row 0 = scoring settings) and the saved per-batch scores,
-- so only changed batches are recalculated and every server instance shares the results.
CREATE TABLE IF NOT EXISTS batch_state (batch_id BIGINT PRIMARY KEY, version BIGINT NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS batch_scores (batch_id BIGINT PRIMARY KEY, signature TEXT NOT NULL, data TEXT NOT NULL);
CREATE OR REPLACE FUNCTION sk_bump_batch(b bigint) RETURNS void LANGUAGE sql AS
  $f$ INSERT INTO batch_state(batch_id, version) VALUES (b, 1)
      ON CONFLICT (batch_id) DO UPDATE SET version = batch_state.version + 1 $f$;
CREATE OR REPLACE FUNCTION sk_tr_batch_col() RETURNS trigger LANGUAGE plpgsql AS $f$ BEGIN
  -- tables with a batch_id column (tasks, enrollments)
  IF TG_OP <> 'INSERT' THEN PERFORM sk_bump_batch(OLD.batch_id); END IF;
  IF TG_OP <> 'DELETE' THEN PERFORM sk_bump_batch(NEW.batch_id); END IF;
  RETURN NULL; END $f$;
CREATE OR REPLACE FUNCTION sk_tr_submissions() RETURNS trigger LANGUAGE plpgsql AS $f$ BEGIN
  IF TG_OP = 'DELETE' THEN PERFORM sk_bump_batch(batch_id) FROM tasks WHERE id = OLD.task_id;
  ELSE PERFORM sk_bump_batch(batch_id) FROM tasks WHERE id = NEW.task_id; END IF;
  RETURN NULL; END $f$;
CREATE OR REPLACE FUNCTION sk_tr_users() RETURNS trigger LANGUAGE plpgsql AS $f$ BEGIN
  PERFORM sk_bump_batch(batch_id) FROM enrollments WHERE student_id = NEW.id; RETURN NULL; END $f$;
CREATE OR REPLACE FUNCTION sk_tr_batches() RETURNS trigger LANGUAGE plpgsql AS $f$ BEGIN
  PERFORM sk_bump_batch(NEW.id); RETURN NULL; END $f$;
CREATE OR REPLACE FUNCTION sk_tr_departments() RETURNS trigger LANGUAGE plpgsql AS $f$ BEGIN
  PERFORM sk_bump_batch(id) FROM batches WHERE department_id = NEW.id; RETURN NULL; END $f$;
CREATE OR REPLACE FUNCTION sk_tr_settings() RETURNS trigger LANGUAGE plpgsql AS $f$ BEGIN
  PERFORM sk_bump_batch(0); RETURN NULL; END $f$;
CREATE OR REPLACE TRIGGER bs_tasks AFTER INSERT OR UPDATE OR DELETE ON tasks FOR EACH ROW EXECUTE FUNCTION sk_tr_batch_col();
CREATE OR REPLACE TRIGGER bs_enrollments AFTER INSERT OR UPDATE OR DELETE ON enrollments FOR EACH ROW EXECUTE FUNCTION sk_tr_batch_col();
CREATE OR REPLACE TRIGGER bs_submissions AFTER INSERT OR UPDATE OR DELETE ON submissions FOR EACH ROW EXECUTE FUNCTION sk_tr_submissions();
CREATE OR REPLACE TRIGGER bs_users AFTER UPDATE ON users FOR EACH ROW EXECUTE FUNCTION sk_tr_users();
CREATE OR REPLACE TRIGGER bs_batches AFTER UPDATE ON batches FOR EACH ROW EXECUTE FUNCTION sk_tr_batches();
CREATE OR REPLACE TRIGGER bs_departments AFTER UPDATE ON departments FOR EACH ROW EXECUTE FUNCTION sk_tr_departments();
CREATE OR REPLACE TRIGGER bs_settings AFTER INSERT OR UPDATE ON settings FOR EACH ROW EXECUTE FUNCTION sk_tr_settings();
CREATE OR REPLACE TRIGGER bs_module_ratings AFTER INSERT OR UPDATE OR DELETE ON module_ratings FOR EACH ROW EXECUTE FUNCTION sk_tr_batch_col();
CREATE OR REPLACE TRIGGER bs_module_evals AFTER INSERT OR UPDATE OR DELETE ON module_evals FOR EACH ROW EXECUTE FUNCTION sk_tr_batch_col();
CREATE OR REPLACE TRIGGER bs_attendance AFTER INSERT OR UPDATE OR DELETE ON attendance FOR EACH ROW EXECUTE FUNCTION sk_tr_batch_col();
CREATE INDEX IF NOT EXISTS ix_users_email_lower ON users(lower(email));

-- a shared "data changed" counter, so the score cache refreshes on every server instance
CREATE TABLE IF NOT EXISTS app_state (id INTEGER PRIMARY KEY, version BIGINT NOT NULL);
INSERT INTO app_state VALUES (1, 0) ON CONFLICT DO NOTHING;
CREATE OR REPLACE FUNCTION sk_bump() RETURNS trigger LANGUAGE plpgsql AS
  $f$ BEGIN UPDATE app_state SET version = version + 1 WHERE id = 1; RETURN NULL; END $f$;
DO $f$ DECLARE t text; BEGIN
  FOREACH t IN ARRAY ARRAY['departments','users','batches','batch_subjects','enrollments',
                           'faculty_batches','tasks','submissions','settings'] LOOP
    EXECUTE format('CREATE OR REPLACE TRIGGER sk_bump_%1$s AFTER INSERT OR UPDATE OR DELETE ON %1$s
                    FOR EACH STATEMENT EXECUTE FUNCTION sk_bump()', t);
  END LOOP; END $f$;
""".replace("__NOW__", f"to_char(now() AT TIME ZONE {PG_TZ}, 'YYYY-MM-DD HH24:MI:SS')").replace("__TZ__", PG_TZ)


SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS departments (
    id          INTEGER PRIMARY KEY,
    name        TEXT NOT NULL UNIQUE,
    code        TEXT NOT NULL UNIQUE,
    modes       TEXT NOT NULL DEFAULT 'online,offline',  -- batch modes this department runs
    subjects    TEXT            -- the department's subjects (JSON list); new batches start with them
);

CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY,
    name          TEXT NOT NULL,
    email         TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    role          TEXT NOT NULL CHECK (role IN
                  ('admin','academic_head','dept_head','mentor','faculty','student','sales_head','operations')),
    department_id INTEGER REFERENCES departments(id),
    phone         TEXT,
    active        INTEGER NOT NULL DEFAULT 1,
    created_at    TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    must_change_password INTEGER NOT NULL DEFAULT 0   -- 1 after an admin sets/resets the password
);

-- failed logins and reset requests, for rate limiting (key = 'email:x' or 'ip:x')
CREATE TABLE IF NOT EXISTS login_attempts (key TEXT NOT NULL, at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_login_attempts ON login_attempts(key, at);
-- one-time password reset links (only a hash of the token is stored)
CREATE TABLE IF NOT EXISTS password_resets (
    token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id),
    expires_at TEXT NOT NULL, used INTEGER NOT NULL DEFAULT 0);
-- who changed what, for admins
CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY, user_id INTEGER REFERENCES users(id), action TEXT NOT NULL,
    target TEXT, detail TEXT, ip TEXT, created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')));
CREATE INDEX IF NOT EXISTS ix_audit_created ON audit_log(created_at);

CREATE TABLE IF NOT EXISTS batches (
    id            INTEGER PRIMARY KEY,
    name          TEXT NOT NULL UNIQUE,
    department_id INTEGER NOT NULL REFERENCES departments(id),
    mode          TEXT NOT NULL CHECK (mode IN ('online','offline')),
    mentor_id     INTEGER REFERENCES users(id),
    start_date    TEXT,
    end_date      TEXT,
    active        INTEGER NOT NULL DEFAULT 1,
    class_days    TEXT,           -- weekdays the batch meets, Mon=0 ... Sun=6, e.g. "0,1,2,3,4"
    timing        TEXT NOT NULL DEFAULT 'full_day'  -- morning | afternoon | full_day
);

-- Subjects taught in a batch. Teachers are assigned to one of these (faculty_batches).
CREATE TABLE IF NOT EXISTS batch_subjects (
    batch_id    INTEGER NOT NULL REFERENCES batches(id) ON DELETE CASCADE,
    subject     TEXT NOT NULL,
    position    INTEGER,          -- the batch's own module order (NULL: after the ordered ones)
    PRIMARY KEY (batch_id, subject)
);

-- One active batch per student.
CREATE TABLE IF NOT EXISTS enrollments (
    student_id  INTEGER PRIMARY KEY REFERENCES users(id),
    batch_id    INTEGER NOT NULL REFERENCES batches(id),
    roll_no     TEXT NOT NULL UNIQUE,
    joined_on   TEXT
);

-- Which faculty teach which subject in which batch.
CREATE TABLE IF NOT EXISTS faculty_batches (
    faculty_id  INTEGER NOT NULL REFERENCES users(id),
    batch_id    INTEGER NOT NULL REFERENCES batches(id),
    subject     TEXT NOT NULL,
    PRIMARY KEY (faculty_id, batch_id, subject)
);

-- kind = 'assignment'      -> students submit, faculty evaluates
-- kind = 'class_activity'  -> happens in class, no submission; continuous evaluation
CREATE TABLE IF NOT EXISTS tasks (
    id          INTEGER PRIMARY KEY,
    title       TEXT NOT NULL,
    description TEXT,
    kind        TEXT NOT NULL CHECK (kind IN ('assignment','class_activity')),
    category    TEXT,
    batch_id    INTEGER NOT NULL REFERENCES batches(id),
    created_by  INTEGER NOT NULL REFERENCES users(id),
    max_score   REAL NOT NULL DEFAULT 10 CHECK (max_score > 0),
    weight      REAL NOT NULL DEFAULT 1 CHECK (weight > 0),
    assigned_on TEXT NOT NULL,
    due_date    TEXT,
    created_at  TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    criteria    TEXT,           -- optional evaluation criteria: JSON [{"name": ..., "max": ...}]
    group_wise  INTEGER NOT NULL DEFAULT 0  -- 1 = graded per group (every member gets the group's mark)
);

-- For assignments: a row appears when the student submits.
-- For class activities: a row appears when the faculty records a score
-- (absent students get score 0 or no row; both count as 0 once evaluated).
CREATE TABLE IF NOT EXISTS submissions (
    id            INTEGER PRIMARY KEY,
    task_id       INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    student_id    INTEGER NOT NULL REFERENCES users(id),
    content       TEXT,
    link          TEXT,
    submitted_at  TEXT,
    score         REAL,
    feedback      TEXT,
    evaluated_by  INTEGER REFERENCES users(id),
    evaluated_at  TEXT,
    criteria_scores TEXT,         -- marks per criterion (JSON list), when the task has criteria
    UNIQUE (task_id, student_id)
);

CREATE TABLE IF NOT EXISTS events (
    id            INTEGER PRIMARY KEY,
    title         TEXT NOT NULL,
    kind          TEXT NOT NULL CHECK (kind IN ('class','activity','meeting','exam','event')),
    start_at      TEXT NOT NULL,
    end_at        TEXT NOT NULL,
    batch_id      INTEGER REFERENCES batches(id),
    department_id INTEGER REFERENCES departments(id),
    host_id       INTEGER REFERENCES users(id),
    subject       TEXT,           -- the module / subject a class covers
    extra         INTEGER NOT NULL DEFAULT 0,  -- 1: an extra class / activity hour beyond the regular day plan
    mode          TEXT,
    location      TEXT,
    notes         TEXT,
    created_by    INTEGER REFERENCES users(id),
    created_at    TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    CHECK (end_at > start_at)
);

CREATE TABLE IF NOT EXISTS announcements (
    id          INTEGER PRIMARY KEY,
    title       TEXT NOT NULL,
    body        TEXT NOT NULL,
    scope       TEXT NOT NULL CHECK (scope IN ('all','department','batch','role')),
    scope_value TEXT,
    priority    TEXT NOT NULL DEFAULT 'normal' CHECK (priority IN ('normal','high')),
    created_by  INTEGER REFERENCES users(id),
    created_at  TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    expires_at  TEXT
);

CREATE TABLE IF NOT EXISTS sessions (
    token       TEXT PRIMARY KEY,
    user_id     INTEGER NOT NULL REFERENCES users(id),
    expires_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- Every voice/assistant question is logged: who asked what, about whom.
CREATE TABLE IF NOT EXISTS assistant_log (
    id         INTEGER PRIMARY KEY,
    user_id    INTEGER REFERENCES users(id),
    question   TEXT NOT NULL,
    answer     TEXT,
    engine     TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

-- Refer & Earn: anyone signed in can refer a friend; admin tracks the lead and pays
-- the reward once the friend enrols.
CREATE TABLE IF NOT EXISTS referrals (
    id          INTEGER PRIMARY KEY,
    referrer_id INTEGER NOT NULL REFERENCES users(id),
    name        TEXT NOT NULL,
    phone       TEXT NOT NULL,
    email       TEXT,
    course      TEXT,
    note        TEXT,
    status      TEXT NOT NULL DEFAULT 'new'
                CHECK (status IN ('new','contacted','enrolled','not_interested')),
    reward      REAL,
    paid_at     TEXT,
    created_at  TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    updated_at  TEXT
);
CREATE INDEX IF NOT EXISTS ix_ref_referrer   ON referrals(referrer_id);

-- grievance redressal: raised by students and staff, handled by the admin / academic head
CREATE TABLE IF NOT EXISTS grievances (
    id          INTEGER PRIMARY KEY,
    user_id     INTEGER NOT NULL REFERENCES users(id),
    category    TEXT NOT NULL,
    subject     TEXT NOT NULL,
    description TEXT NOT NULL,
    anonymous   INTEGER NOT NULL DEFAULT 0,
    status      TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','in_review','resolved','closed')),
    handled_by  INTEGER REFERENCES users(id),
    created_at  TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    updated_at  TEXT,
    resolved_at TEXT
);
CREATE INDEX IF NOT EXISTS ix_griev_user ON grievances(user_id);
CREATE TABLE IF NOT EXISTS grievance_messages (
    id           INTEGER PRIMARY KEY,
    grievance_id INTEGER NOT NULL REFERENCES grievances(id) ON DELETE CASCADE,
    user_id      INTEGER NOT NULL REFERENCES users(id),
    body         TEXT NOT NULL,
    created_at   TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS ix_griev_msg ON grievance_messages(grievance_id);

-- suggestions from the Department of Operations: to a batch (its mentor) or a department (its head)
CREATE TABLE IF NOT EXISTS suggestions (
    id INTEGER PRIMARY KEY, title TEXT NOT NULL, body TEXT NOT NULL,
    batch_id INTEGER REFERENCES batches(id) ON DELETE CASCADE,
    department_id INTEGER REFERENCES departments(id) ON DELETE CASCADE,
    status TEXT NOT NULL DEFAULT 'new' CHECK (status IN ('new','in_progress','done','declined')),
    created_by INTEGER NOT NULL REFERENCES users(id), handled_by INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')), updated_at TEXT,
    CHECK ((batch_id IS NULL) <> (department_id IS NULL)));
CREATE INDEX IF NOT EXISTS ix_sugg_batch ON suggestions(batch_id);
CREATE INDEX IF NOT EXISTS ix_sugg_dept ON suggestions(department_id);
CREATE TABLE IF NOT EXISTS suggestion_messages (
    id INTEGER PRIMARY KEY, suggestion_id INTEGER NOT NULL REFERENCES suggestions(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id), body TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')));
CREATE INDEX IF NOT EXISTS ix_sugg_msg ON suggestion_messages(suggestion_id);

-- department modules (the syllabus), in order, and the faculty who manage each one
CREATE TABLE IF NOT EXISTS department_modules (
    id INTEGER PRIMARY KEY, department_id INTEGER NOT NULL REFERENCES departments(id) ON DELETE CASCADE,
    name TEXT NOT NULL, position INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')));
CREATE INDEX IF NOT EXISTS ix_modules_dept ON department_modules(department_id, position);
CREATE TABLE IF NOT EXISTS module_faculty (
    module_id INTEGER NOT NULL REFERENCES department_modules(id) ON DELETE CASCADE,
    faculty_id INTEGER NOT NULL REFERENCES users(id),
    PRIMARY KEY (module_id, faculty_id));
CREATE INDEX IF NOT EXISTS ix_module_faculty ON module_faculty(faculty_id);

-- the departments a staff member works in (users.department_id is their main one)
CREATE TABLE IF NOT EXISTS user_departments (
    user_id INTEGER NOT NULL REFERENCES users(id),
    department_id INTEGER NOT NULL REFERENCES departments(id) ON DELETE CASCADE,
    PRIMARY KEY (user_id, department_id));
CREATE INDEX IF NOT EXISTS ix_user_departments ON user_departments(department_id);

-- class groups: the batch mentor splits the class into named groups, each with a leader
CREATE TABLE IF NOT EXISTS batch_groups (
    id INTEGER PRIMARY KEY, batch_id INTEGER NOT NULL REFERENCES batches(id) ON DELETE CASCADE,
    name TEXT NOT NULL, leader_id INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')));
CREATE INDEX IF NOT EXISTS ix_groups_batch ON batch_groups(batch_id);
CREATE TABLE IF NOT EXISTS group_members (
    group_id INTEGER NOT NULL REFERENCES batch_groups(id) ON DELETE CASCADE,
    student_id INTEGER NOT NULL REFERENCES users(id),
    PRIMARY KEY (group_id, student_id));
CREATE INDEX IF NOT EXISTS ix_group_members ON group_members(student_id);

-- attendance: one row per student per class day (status, arrival / leaving time, who marked it and when)
CREATE TABLE IF NOT EXISTS attendance (
    id INTEGER PRIMARY KEY, batch_id INTEGER NOT NULL REFERENCES batches(id) ON DELETE CASCADE,
    student_id INTEGER NOT NULL REFERENCES users(id), day TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('present','late','absent','leave')),
    check_in TEXT, check_out TEXT, note TEXT,
    marked_by INTEGER REFERENCES users(id), marked_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    UNIQUE (batch_id, student_id, day));
CREATE INDEX IF NOT EXISTS ix_attendance_day ON attendance(batch_id, day);
CREATE INDEX IF NOT EXISTS ix_attendance_student ON attendance(student_id, day);

-- leave_requests: a student asks for leave; the batch mentor (or a head) approves or rejects it
CREATE TABLE IF NOT EXISTS leave_requests (
    id INTEGER PRIMARY KEY, student_id INTEGER NOT NULL REFERENCES users(id), batch_id INTEGER REFERENCES batches(id) ON DELETE SET NULL,
    from_day TEXT NOT NULL, to_day TEXT NOT NULL, reason TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','approved','rejected','cancelled')),
    reply TEXT, decided_by INTEGER REFERENCES users(id), decided_at TEXT, created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')));
CREATE INDEX IF NOT EXISTS ix_leaves_batch ON leave_requests(batch_id, status);
CREATE INDEX IF NOT EXISTS ix_leaves_student ON leave_requests(student_id);
-- leave_documents: an optional supporting document for a leave request (PDF or image, base64; Vercel has no disk)
CREATE TABLE IF NOT EXISTS leave_documents (
    leave_id INTEGER PRIMARY KEY REFERENCES leave_requests(id) ON DELETE CASCADE,
    filename TEXT NOT NULL, mime TEXT NOT NULL, size INTEGER NOT NULL, data TEXT NOT NULL);

-- notifications: in-app messages for one person (e.g. "your leave was approved"); read_at is set once seen
CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    kind TEXT NOT NULL, title TEXT NOT NULL, body TEXT, link TEXT, read_at TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')));
CREATE INDEX IF NOT EXISTS ix_notifications_user ON notifications(user_id, id);

-- module_ratings: each month, the faculty who taught a module rates every student in the batch out of 10
CREATE TABLE IF NOT EXISTS module_ratings (
    id INTEGER PRIMARY KEY, batch_id INTEGER NOT NULL REFERENCES batches(id) ON DELETE CASCADE,
    student_id INTEGER NOT NULL REFERENCES users(id), month TEXT NOT NULL, subject TEXT NOT NULL,
    score INTEGER NOT NULL CHECK (score BETWEEN 0 AND 10), note TEXT,
    engagement INTEGER, activity INTEGER, understanding INTEGER,
    rated_by INTEGER REFERENCES users(id), rated_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    UNIQUE (batch_id, student_id, month, subject));
CREATE INDEX IF NOT EXISTS ix_module_ratings_batch ON module_ratings(batch_id, month);
CREATE INDEX IF NOT EXISTS ix_module_ratings_student ON module_ratings(student_id);
-- each module's evaluation criteria (1-5 each): engagement in class, activity submission (only when the faculty
-- turns it on for that module and month), overall understanding; score keeps the total scaled to 0-10
-- module_evals: per batch, month and module, whether activity submission is one of the criteria
CREATE TABLE IF NOT EXISTS module_evals (
    id INTEGER PRIMARY KEY, batch_id INTEGER NOT NULL REFERENCES batches(id) ON DELETE CASCADE,
    month TEXT NOT NULL, subject TEXT NOT NULL, activity_on INTEGER NOT NULL DEFAULT 0,
    updated_by INTEGER REFERENCES users(id), updated_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    UNIQUE (batch_id, month, subject));
-- module_coverage: the mentor marks the modules a batch covered in a month (for months before the timetable was
-- used); classes on the timetable count on their own
CREATE TABLE IF NOT EXISTS module_coverage (
    id INTEGER PRIMARY KEY, batch_id INTEGER NOT NULL REFERENCES batches(id) ON DELETE CASCADE,
    month TEXT NOT NULL, subject TEXT NOT NULL,
    marked_by INTEGER REFERENCES users(id), marked_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    UNIQUE (batch_id, month, subject));

CREATE INDEX IF NOT EXISTS ix_tasks_batch     ON tasks(batch_id);
CREATE INDEX IF NOT EXISTS ix_tasks_creator   ON tasks(created_by);
CREATE INDEX IF NOT EXISTS ix_sub_student     ON submissions(student_id);
CREATE INDEX IF NOT EXISTS ix_events_start    ON events(start_at);
CREATE INDEX IF NOT EXISTS ix_enroll_batch    ON enrollments(batch_id);
CREATE INDEX IF NOT EXISTS ix_tasks_due       ON tasks(due_date);

-- Per-batch change counters: scores are recalculated only for batches whose counter moved.
-- Row 0 is the global counter (scoring settings).
CREATE TABLE IF NOT EXISTS batch_state (batch_id INTEGER PRIMARY KEY, version INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS batch_scores (batch_id INTEGER PRIMARY KEY, signature TEXT NOT NULL, data TEXT NOT NULL);
CREATE TRIGGER IF NOT EXISTS bs_tasks_i AFTER INSERT ON tasks BEGIN
  INSERT INTO batch_state(batch_id, version) VALUES (NEW.batch_id, 1) ON CONFLICT(batch_id) DO UPDATE SET version = version + 1; END;
CREATE TRIGGER IF NOT EXISTS bs_tasks_u AFTER UPDATE ON tasks BEGIN
  INSERT INTO batch_state(batch_id, version) VALUES (NEW.batch_id, 1) ON CONFLICT(batch_id) DO UPDATE SET version = version + 1;
  INSERT INTO batch_state(batch_id, version) VALUES (OLD.batch_id, 1) ON CONFLICT(batch_id) DO UPDATE SET version = version + 1; END;
CREATE TRIGGER IF NOT EXISTS bs_tasks_d AFTER DELETE ON tasks BEGIN
  INSERT INTO batch_state(batch_id, version) VALUES (OLD.batch_id, 1) ON CONFLICT(batch_id) DO UPDATE SET version = version + 1; END;
CREATE TRIGGER IF NOT EXISTS bs_sub_i AFTER INSERT ON submissions BEGIN
  INSERT INTO batch_state(batch_id, version) SELECT batch_id, 1 FROM tasks WHERE id = NEW.task_id
    ON CONFLICT(batch_id) DO UPDATE SET version = version + 1; END;
CREATE TRIGGER IF NOT EXISTS bs_sub_u AFTER UPDATE ON submissions BEGIN
  INSERT INTO batch_state(batch_id, version) SELECT batch_id, 1 FROM tasks WHERE id = NEW.task_id
    ON CONFLICT(batch_id) DO UPDATE SET version = version + 1; END;
CREATE TRIGGER IF NOT EXISTS bs_sub_d AFTER DELETE ON submissions BEGIN
  INSERT INTO batch_state(batch_id, version) SELECT batch_id, 1 FROM tasks WHERE id = OLD.task_id
    ON CONFLICT(batch_id) DO UPDATE SET version = version + 1; END;
CREATE TRIGGER IF NOT EXISTS bs_enr_i AFTER INSERT ON enrollments BEGIN
  INSERT INTO batch_state(batch_id, version) VALUES (NEW.batch_id, 1) ON CONFLICT(batch_id) DO UPDATE SET version = version + 1; END;
CREATE TRIGGER IF NOT EXISTS bs_enr_u AFTER UPDATE ON enrollments BEGIN
  INSERT INTO batch_state(batch_id, version) VALUES (NEW.batch_id, 1) ON CONFLICT(batch_id) DO UPDATE SET version = version + 1;
  INSERT INTO batch_state(batch_id, version) VALUES (OLD.batch_id, 1) ON CONFLICT(batch_id) DO UPDATE SET version = version + 1; END;
CREATE TRIGGER IF NOT EXISTS bs_enr_d AFTER DELETE ON enrollments BEGIN
  INSERT INTO batch_state(batch_id, version) VALUES (OLD.batch_id, 1) ON CONFLICT(batch_id) DO UPDATE SET version = version + 1; END;
CREATE TRIGGER IF NOT EXISTS bs_users_u AFTER UPDATE ON users BEGIN
  INSERT INTO batch_state(batch_id, version) SELECT batch_id, 1 FROM enrollments WHERE student_id = NEW.id
    ON CONFLICT(batch_id) DO UPDATE SET version = version + 1; END;
CREATE TRIGGER IF NOT EXISTS bs_batches_u AFTER UPDATE ON batches BEGIN
  INSERT INTO batch_state(batch_id, version) VALUES (NEW.id, 1) ON CONFLICT(batch_id) DO UPDATE SET version = version + 1; END;
CREATE TRIGGER IF NOT EXISTS bs_depts_u AFTER UPDATE ON departments BEGIN
  INSERT INTO batch_state(batch_id, version) SELECT id, 1 FROM batches WHERE department_id = NEW.id
    ON CONFLICT(batch_id) DO UPDATE SET version = version + 1; END;
CREATE TRIGGER IF NOT EXISTS bs_settings_i AFTER INSERT ON settings BEGIN
  INSERT INTO batch_state(batch_id, version) VALUES (0, 1) ON CONFLICT(batch_id) DO UPDATE SET version = version + 1; END;
CREATE TRIGGER IF NOT EXISTS bs_settings_u AFTER UPDATE ON settings BEGIN
  INSERT INTO batch_state(batch_id, version) VALUES (0, 1) ON CONFLICT(batch_id) DO UPDATE SET version = version + 1; END;
CREATE TRIGGER IF NOT EXISTS bs_mr_i AFTER INSERT ON module_ratings BEGIN
  INSERT INTO batch_state(batch_id, version) VALUES (NEW.batch_id, 1) ON CONFLICT(batch_id) DO UPDATE SET version = version + 1; END;
CREATE TRIGGER IF NOT EXISTS bs_mr_u AFTER UPDATE ON module_ratings BEGIN
  INSERT INTO batch_state(batch_id, version) VALUES (NEW.batch_id, 1) ON CONFLICT(batch_id) DO UPDATE SET version = version + 1; END;
CREATE TRIGGER IF NOT EXISTS bs_mr_d AFTER DELETE ON module_ratings BEGIN
  INSERT INTO batch_state(batch_id, version) VALUES (OLD.batch_id, 1) ON CONFLICT(batch_id) DO UPDATE SET version = version + 1; END;
CREATE TRIGGER IF NOT EXISTS bs_me_i AFTER INSERT ON module_evals BEGIN
  INSERT INTO batch_state(batch_id, version) VALUES (NEW.batch_id, 1) ON CONFLICT(batch_id) DO UPDATE SET version = version + 1; END;
CREATE TRIGGER IF NOT EXISTS bs_me_u AFTER UPDATE ON module_evals BEGIN
  INSERT INTO batch_state(batch_id, version) VALUES (NEW.batch_id, 1) ON CONFLICT(batch_id) DO UPDATE SET version = version + 1; END;
CREATE TRIGGER IF NOT EXISTS bs_me_d AFTER DELETE ON module_evals BEGIN
  INSERT INTO batch_state(batch_id, version) VALUES (OLD.batch_id, 1) ON CONFLICT(batch_id) DO UPDATE SET version = version + 1; END;
CREATE TRIGGER IF NOT EXISTS bs_att_i AFTER INSERT ON attendance BEGIN
  INSERT INTO batch_state(batch_id, version) VALUES (NEW.batch_id, 1) ON CONFLICT(batch_id) DO UPDATE SET version = version + 1; END;
CREATE TRIGGER IF NOT EXISTS bs_att_u AFTER UPDATE ON attendance BEGIN
  INSERT INTO batch_state(batch_id, version) VALUES (NEW.batch_id, 1) ON CONFLICT(batch_id) DO UPDATE SET version = version + 1; END;
CREATE TRIGGER IF NOT EXISTS bs_att_d AFTER DELETE ON attendance BEGIN
  INSERT INTO batch_state(batch_id, version) VALUES (OLD.batch_id, 1) ON CONFLICT(batch_id) DO UPDATE SET version = version + 1; END;

-- ---------------------------------------------------------------------
-- Live view: one row per (task x enrolled student). All reports read from
-- this, so they are always current -- nothing has to be "generated".
-- ---------------------------------------------------------------------
DROP VIEW IF EXISTS v_student_task;
CREATE VIEW v_student_task AS
SELECT
    t.id            AS task_id,
    t.title         AS title,
    t.kind          AS kind,
    t.category      AS category,
    t.batch_id      AS batch_id,
    t.created_by    AS created_by,
    t.weight        AS weight,
    t.max_score     AS max_score,
    t.assigned_on   AS assigned_on,
    t.due_date      AS due_date,
    e.student_id    AS student_id,
    s.id            AS submission_id,
    s.submitted_at  AS submitted_at,
    s.score         AS score,
    s.evaluated_at  AS evaluated_at,
    CASE WHEN s.score IS NOT NULL THEN 100.0 * s.score / t.max_score END AS pct,
    CASE WHEN s.submitted_at IS NOT NULL THEN 1 ELSE 0 END AS submitted,
    CASE WHEN s.submitted_at IS NOT NULL
              AND (t.due_date IS NULL OR s.submitted_at <= t.due_date)
         THEN 1 ELSE 0 END AS on_time,
    CASE
        WHEN t.kind = 'assignment'
            THEN CASE WHEN t.due_date IS NOT NULL
                           AND t.due_date < datetime('now','localtime') THEN 1 ELSE 0 END
        ELSE CASE WHEN EXISTS (SELECT 1 FROM submissions x
                               WHERE x.task_id = t.id AND x.score IS NOT NULL)
                  THEN 1 ELSE 0 END
    END AS closed
FROM tasks t
JOIN enrollments e ON e.batch_id = t.batch_id
                  AND (e.joined_on IS NULL OR e.joined_on <= substr(t.assigned_on,1,10))
LEFT JOIN submissions s ON s.task_id = t.id AND s.student_id = e.student_id;
"""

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
    "referral_reward": "1000",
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
