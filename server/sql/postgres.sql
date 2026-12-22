-- The Postgres schema (live site). Placeholders: __NOW__ = now in India time as text, __TZ__ = the
-- India offset. A brand-new database gets everything here; changes to an existing one go through
-- server/migrations.py. Keep in step with sqlite.sql (tests/test_schema.py checks).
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
ALTER TABLE department_modules ADD COLUMN IF NOT EXISTS days DOUBLE PRECISION;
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
    method TEXT NOT NULL DEFAULT 'manual',  -- 'manual' (day sheet, leave) or 'qr' (worked out from QR sessions)
    session_id BIGINT,                      -- the QR session that made it present (no FK: see migration 7)
    UNIQUE (batch_id, student_id, day));
CREATE INDEX IF NOT EXISTS ix_attendance_day ON attendance(batch_id, day);
CREATE INDEX IF NOT EXISTS ix_attendance_student ON attendance(student_id, day);

-- attendance_sessions: one QR attendance session (a class), open for window_minutes from started_at (server time).
-- window_minutes / rotate_seconds are copied from Settings when it starts, so changing Settings never affects it.
CREATE TABLE IF NOT EXISTS attendance_sessions (
    id BIGSERIAL PRIMARY KEY, batch_id BIGINT NOT NULL REFERENCES batches(id) ON DELETE CASCADE,
    subject TEXT, day TEXT NOT NULL,
    started_by BIGINT REFERENCES users(id), started_at TEXT NOT NULL, ends_at TEXT NOT NULL,
    closed_at TEXT, closed_by BIGINT REFERENCES users(id),
    window_minutes INTEGER NOT NULL, rotate_seconds INTEGER NOT NULL,
    finalized INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS ix_att_sessions_batch ON attendance_sessions(batch_id, day);
CREATE INDEX IF NOT EXISTS ix_att_sessions_open ON attendance_sessions(finalized, ends_at);
-- attendance_marks: each student's result in a session (a scan, a manual mark with its reason, or absent at closing)
CREATE TABLE IF NOT EXISTS attendance_marks (
    id BIGSERIAL PRIMARY KEY, session_id BIGINT NOT NULL REFERENCES attendance_sessions(id) ON DELETE CASCADE,
    student_id BIGINT NOT NULL REFERENCES users(id),
    status TEXT NOT NULL CHECK (status IN ('present','absent')),
    method TEXT NOT NULL CHECK (method IN ('qr','manual')),
    marked_at TEXT NOT NULL, seconds_after_start INTEGER,
    device_id TEXT, ip TEXT, marked_by BIGINT REFERENCES users(id), reason TEXT,
    UNIQUE (session_id, student_id), UNIQUE (session_id, device_id));
-- attendance_attempts: every rejected scan (late, expired, invalid, device, batch, removed)
CREATE TABLE IF NOT EXISTS attendance_attempts (
    id BIGSERIAL PRIMARY KEY, at TEXT NOT NULL,
    session_id BIGINT REFERENCES attendance_sessions(id) ON DELETE CASCADE,
    student_id BIGINT REFERENCES users(id) ON DELETE CASCADE,
    reason TEXT NOT NULL, detail TEXT, ip TEXT, device_id TEXT);
CREATE INDEX IF NOT EXISTS ix_att_attempts_session ON attendance_attempts(session_id);
CREATE INDEX IF NOT EXISTS ix_att_attempts_student ON attendance_attempts(student_id, at);
-- student_devices: the one phone each student marks attendance from (an admin can reset it)
CREATE TABLE IF NOT EXISTS student_devices (
    student_id BIGINT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    device_id TEXT NOT NULL UNIQUE, bound_at TEXT NOT NULL, user_agent TEXT);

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
ALTER TABLE batch_subjects ADD COLUMN IF NOT EXISTS planned_hours DOUBLE PRECISION;
ALTER TABLE batch_subjects ADD COLUMN IF NOT EXISTS hours_taken DOUBLE PRECISION;
ALTER TABLE batch_subjects ADD COLUMN IF NOT EXISTS completed_at TEXT;
ALTER TABLE batch_subjects ADD COLUMN IF NOT EXISTS completed_by BIGINT REFERENCES users(id);
-- enrollment_history: the batches a student was in before their current one (enrollments holds the current one)
CREATE TABLE IF NOT EXISTS enrollment_history (
    id BIGSERIAL PRIMARY KEY, student_id BIGINT NOT NULL REFERENCES users(id),
    batch_id BIGINT REFERENCES batches(id) ON DELETE SET NULL, batch_name TEXT NOT NULL, roll_no TEXT,
    joined_on TEXT, left_on TEXT NOT NULL, moved_by BIGINT REFERENCES users(id));
CREATE INDEX IF NOT EXISTS ix_enroll_hist_student ON enrollment_history(student_id);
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
