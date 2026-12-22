-- The SQLite schema (local runs and tests). Keep in step with postgres.sql (tests/test_schema.py
-- checks); changes to an existing database go through server/migrations.py.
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
    planned_hours REAL,           -- hours the module should take (from the mentor's import)
    hours_taken REAL,             -- hours taught so far, entered by the mentor
    completed_at TEXT,            -- when the module's faculty or the mentor marked it complete
    completed_by INTEGER REFERENCES users(id),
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
    created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    days REAL);                   -- how many days the module takes (the syllabus plan)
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
    method TEXT NOT NULL DEFAULT 'manual',  -- 'manual' (day sheet, leave) or 'qr' (worked out from QR sessions)
    session_id INTEGER,                     -- the QR session that made it present (no FK: see migration 7)
    UNIQUE (batch_id, student_id, day));
CREATE INDEX IF NOT EXISTS ix_attendance_day ON attendance(batch_id, day);
CREATE INDEX IF NOT EXISTS ix_attendance_student ON attendance(student_id, day);

-- attendance_sessions: one QR attendance session (a class), open for window_minutes from started_at (server time).
-- window_minutes / rotate_seconds are copied from Settings when it starts, so changing Settings never affects it.
CREATE TABLE IF NOT EXISTS attendance_sessions (
    id INTEGER PRIMARY KEY, batch_id INTEGER NOT NULL REFERENCES batches(id) ON DELETE CASCADE,
    subject TEXT, day TEXT NOT NULL,
    started_by INTEGER REFERENCES users(id), started_at TEXT NOT NULL, ends_at TEXT NOT NULL,
    closed_at TEXT, closed_by INTEGER REFERENCES users(id),
    window_minutes INTEGER NOT NULL, rotate_seconds INTEGER NOT NULL,
    finalized INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS ix_att_sessions_batch ON attendance_sessions(batch_id, day);
CREATE INDEX IF NOT EXISTS ix_att_sessions_open ON attendance_sessions(finalized, ends_at);
-- attendance_marks: each student's result in a session (a scan, a manual mark with its reason, or absent at closing)
CREATE TABLE IF NOT EXISTS attendance_marks (
    id INTEGER PRIMARY KEY, session_id INTEGER NOT NULL REFERENCES attendance_sessions(id) ON DELETE CASCADE,
    student_id INTEGER NOT NULL REFERENCES users(id),
    status TEXT NOT NULL CHECK (status IN ('present','absent')),
    method TEXT NOT NULL CHECK (method IN ('qr','manual')),
    marked_at TEXT NOT NULL, seconds_after_start INTEGER,
    device_id TEXT, ip TEXT, marked_by INTEGER REFERENCES users(id), reason TEXT,
    UNIQUE (session_id, student_id), UNIQUE (session_id, device_id));
-- attendance_attempts: every rejected scan (late, expired, invalid, device, batch, removed)
CREATE TABLE IF NOT EXISTS attendance_attempts (
    id INTEGER PRIMARY KEY, at TEXT NOT NULL,
    session_id INTEGER REFERENCES attendance_sessions(id) ON DELETE CASCADE,
    student_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
    reason TEXT NOT NULL, detail TEXT, ip TEXT, device_id TEXT);
CREATE INDEX IF NOT EXISTS ix_att_attempts_session ON attendance_attempts(session_id);
CREATE INDEX IF NOT EXISTS ix_att_attempts_student ON attendance_attempts(student_id, at);
-- student_devices: the one phone each student marks attendance from (an admin can reset it)
CREATE TABLE IF NOT EXISTS student_devices (
    student_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    device_id TEXT NOT NULL UNIQUE, bound_at TEXT NOT NULL, user_agent TEXT);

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

-- enrollment_history: the batches a student was in before their current one (enrollments holds the current one)
CREATE TABLE IF NOT EXISTS enrollment_history (
    id INTEGER PRIMARY KEY, student_id INTEGER NOT NULL REFERENCES users(id),
    batch_id INTEGER REFERENCES batches(id) ON DELETE SET NULL, batch_name TEXT NOT NULL, roll_no TEXT,
    joined_on TEXT, left_on TEXT NOT NULL, moved_by INTEGER REFERENCES users(id));
CREATE INDEX IF NOT EXISTS ix_enroll_hist_student ON enrollment_history(student_id);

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
