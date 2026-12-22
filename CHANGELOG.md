# Changelog

Every release of the Skillage AI Assessment Tracker, newest first. Times are when the release went live
(India Standard Time). Each release keeps the database compatible with the one before it, so any release
can be rolled back without losing data.

## 2026-12-22

### 11:08 · One device per student
- A student can be signed in on one device at a time: signing in on another phone or computer signs the first one
  out at its next step (within a minute), and its sign-in page says it was *signed in on another device*. Staff can
  still be signed in on several devices. No database change.

### 10:23 · QR attendance
- Teachers start a **QR attendance** session for a batch (and, optionally, a module) and show the code on the
  projector. The code changes every 15 seconds and the session closes 5 minutes after it starts (both in
  **Settings**). Every teacher can take it, for any batch, so substitutes can too.
- Students scan it with **Scan QR**. Their account is tied to one phone and a phone to one student; the admin or
  academic head can **Reset phone**. Late, expired, forged, wrong-phone and wrong-batch scans are refused and kept
  with their reason and IP address. Students who didn't scan are marked absent when the time is up.
- Teachers can mark a student present or remove a mark with a reason; these show as **Manual** everywhere.
- **Records** lists QR sessions and hand-marked days; a **register** (students × classes, with %) and each session
  download as CSV. Every attendance row now says how it was taken: existing ones are **Manual**.
- The admin now has **Attendance** in the menu.
- Database steps 6 and 7 add four new tables and two columns to `attendance` (existing rows become `manual`);
  both can be undone with `python -m server.migrations --live --rollback-to 5`. Needs `ATTENDANCE_QR_SECRET`
  on Vercel (see DEPLOY.md).

## 2026-12-19

### 12:29 · Team ranking
- A batch's groups (teams) are ranked by their members' average overall score (Modules, Activity hour and
  Attendance); ties go to the better mark in group-wise activities. Each team shows its leader, its group-activity
  average and its best member.
- Shown on the batch's **Groups** page and in **Best students → By team**, where students see their own batch's
  teams with theirs highlighted.

### 12:14 · Change who evaluated an activity
- **Edit** on an activity's page now also has **Evaluated by** (the batch's mentor or a head): every mark of the
  activity is then recorded as entered by that person. When several people entered marks, it is left as is unless
  one is chosen.
- **Given by** and **Evaluated by** offer the batch's mentor and any of its teachers, each with the modules they
  teach there (before, only the teachers of the activity's module).

### 12:06 · Each activity shows its module, who gave it and who evaluated it
- An activity's page shows its **Module**, **Given by** and **Evaluated by**; each student's mark says who entered it.
  The task lists show the module and who evaluated, and a student's list shows the module and who marked them.
- **Edit** on the page changes the title and the module. The batch's mentor (or a head) can also change **who gave
  it**: the mentor or a teacher of that module in the batch.

### 11:08 · Mentors can mark work as submitted (temporary)
- For marks from before the app was in use: on an assignment's page the batch's **mentor** (or the academic head /
  admin) can **Mark as submitted** a student who hasn't submitted, or **Mark all not submitted as submitted**, and
  then enter their marks. It counts as handed in on time (dated the due date) and can be undone until it is graded.
  A student's own submission is never changed. This option is meant to be removed once the old marks are in.

### 10:53 · Mentors can upload module marks after the deadline
- Once a month's module evaluation deadline has passed, the **batch's mentor** can enter or complete the marks
  for any module of their batch (Tasks & Evaluation → Modules → Evaluate). They are marked late, as before.
  Before the deadline it stays with the module's faculty (and the heads). Task marks were already open to the
  mentor at any time.

## 2026-12-11

### 15:23 · Department modules: days, and suggestions as you type
- Each department module has its length in **days**, shown on the Modules page and set when adding or editing one
  (**Rename** is now **Edit**: name and days).
- Typing a new module's name lists matching modules from every department as soon as the first letter is typed
  (names starting with it first), with their days; picking one fills in the name and days.
- Database migration 5 adds the days to department modules (additive).

### 14:56 · Modules: filter by department
- Tasks & Evaluation → Modules has a **Department** choice (when there is more than one): both views show only that
  department's batches, and the batch list narrows to them.

### 14:41 · Import a batch's modules; hours taken and complete
- Mentors import a batch's modules from Excel or CSV (**Tasks & Evaluation → Modules → Import from Excel**): module,
  faculty and planned hours, one row per module in teaching order. The module sheet to download starts from the
  batch's current list; a preview shows problems and the modules the file would remove before saving.
- Each module shows its progress: hours taken of planned hours. The mentor enters the hours; the module's faculty or
  the mentor marks it **complete** (and can reopen it).
- Database migration 4 adds the planned hours, hours taken and completion to each batch's modules (additive).

## 2026-12-10

### 11:04 · Import a timetable from Excel
- **Import from Excel** on the Timetable page: download the template, fill one session per row (date, start, end,
  batch, type, title, module, host, mode, location), upload it as .xlsx or .csv, check the preview, then book.
- The preview marks each row Ready, Clash or Problem with the reason; it also catches rows of the file that
  overlap each other. Problem rows are skipped, and clashes are booked only when ticked.
- Excel dates and times, and text like 14-12-2026, 14 Dec 2026, 10:00 or 2 pm, are understood.

### 10:23 · Refer & Earn: ₹2,000, then ₹3,000; no rewards for staff
- A student's **first friend** who enrols earns **₹2,000**; **every friend after that** earns **₹3,000**. The card,
  the My referrals page and each enrolled referral show the right amount. Both amounts are in **Settings**
  (replacing the single reward amount).
- **Staff earn no referral reward.** They can still refer friends; their card and page show no amounts, and their
  enrolled referrals show "No reward (staff)" with nothing to mark paid.

## 2026-12-09

### 15:12 · Show password and a phone menu
- **Show password:** every password box (sign-in, first-time password, reset and change password) has an eye
  button to show or hide what was typed.
- **Menu button on phones:** on a small screen the top bar shows the page name and a menu button instead of a
  sideways-scrolling row of icons. The menu lists every page with its name, plus your name, change password and
  sign out; it closes when you pick a page, tap outside it or press Esc.
- **Slim top bar on phones:** on short pages (a grievance, an empty list) the top bar no longer stretches to a
  third of the screen.

### 14:07 · Repeat a session
- **Repeat** in the schedule form books the same session (subject, faculty, time, mode and location) on more days:
  pick the weekdays (starting from the batch's class days) and an end date, or **1 week / 2 weeks / 4 weeks**. The
  form lists the dates it will book. Every date is checked for clashes first; if any clashes, nothing is booked
  until you change it or press "Book anyway". Up to 120 sessions and a year at a time.

## 2026-12-08

### 20:11 · Scheduling: standard slots, custom time, mode and location
- **Time slots** in the schedule form are now the institute's standard sessions: Activity hour 9:30–10:00 am,
  Morning shift 10:00 am–12:30 pm, Activity hour 1:30–2:00 pm, Afternoon shift 2:00–4:30 pm and Activity hour
  4:30–5:00 pm. They replace the old usual slots and the day-plan buttons in that form. Picking one also sets the
  type (class or activity hour).
- **Custom time** shows the start and end boxes and the length buttons, for anything outside those slots.
- **Mode:** Offline or Online for each session (starts from the batch's mode). The timetable shows it.
- **Location:** Russia, London, Japan or Canada, or **Other…** to type any place or a meeting link.

### 17:21 · Safer tools, faster scores, history of batch moves
- **Students moved to another batch keep their history.** The move is recorded (old batch, roll number, dates, who
  moved them) and shown on the profile as "Previously: …". The new batch's score only counts work from the day they
  joined it; before, work given in the new batch before the move counted as missed. Migration 3 adds the
  `enrollment_history` table.
- **Attendance is limited to your own batches.** Faculty and mentors see and mark only the batches they teach or
  mentor, department heads their department's; other batches answer "not found".
- **Scores are about 8× faster.** A full recalculation for about 5,000 students on Postgres went from 39 s to under
  5 s, and every page that reads from Postgres is quicker (column names were rebuilt for every row). The nightly
  clean-up job also pre-computes every batch's scores at 02:00 India time.
- **One clock.** Every timestamp and "today" now comes from `server/clock.py` in India time; the live servers run
  in UTC, so some dates were a day off between midnight and 05:30.
- **The live database is only reached on purpose.** `migrations`, `pgbackup` and `pgcopy` work on the local
  database unless you pass `--live`, and changes to the live one ask you to type its host name. The tests refuse a
  hosted database.
- **Error alerts (optional):** with `SENTRY_DSN` set, every server error goes to Sentry with its reference code.
  No request bodies, cookies, user details or variable values are sent.
- **Checked request types:** the frontend's request bodies are typed from the API (`npm run types` generates
  `web/src/lib/openapi.d.ts`); CI fails if they drift apart. This found one mismatch (saving a batch's module order).
- **Browser tests** (Playwright, `npm run e2e`): sign-in, a teacher giving and grading a class activity, and a
  student's view, on demo data. They run in CI too.
- **Build output is no longer committed.** `public/` is built by `npm run build` (Vercel does it on every deploy);
  `python run.py` explains what to run when it is missing.
- **Smaller files:** the schema moved to `server/sql/`, the admin routes were split into `admin` (settings and
  overviews), `people` and `structure`, and helpers several routers share moved out of the route files.

### 12:36 · Reliability: migrations, atomic saves, backups and CI
- **Versioned database migrations** (`server/migrations.py`, `python -m server.migrations`). Each schema change runs
  once and is recorded in a new `schema_migrations` table. On Postgres all pending steps run in one transaction under
  a lock. The server no longer re-runs the whole schema on the first request of every instance: it checks the
  version with one query. Migration 1 is the existing schema (it runs safely against the live database);
  migration 2 stores session tokens hashed.
- **Every request is one transaction.** A change and its audit-log entry are saved together, and a request that
  fails halfway saves nothing. Previously each handler committed on its own and the audit entry separately.
- **Backups:** `python -m server.pgbackup` copies the live database into `data/backups/`. `pgcopy --reset` now takes
  such a backup and asks for the database host name before it replaces anything. It also clears old login attempts
  and reset links, and copies the activity log.
- **Server errors carry a reference code** that matches an `ERROR ref=…` line with the full traceback in the logs.
- **The Claude voice engine has a 22-second budget** (the hosting limit is 30 seconds); slower questions are
  answered by the built-in engine instead of failing.
- **Session tokens are stored as SHA-256 hashes.** Open sessions are converted, so nobody is signed out. Rolling
  back to an earlier release signs everyone out once.
- **Tests:** the suite now runs on Postgres too (`TEST_DATABASE_URL`), checks that the SQLite and Postgres schemas
  match, tests backup and restore, transactions and migrations, and calls every endpoint as faculty, mentor, student
  and department head to make sure nobody reaches another batch's data. GitHub runs it on every push
  (`.github/workflows/tests.yml`).
- **Exact package versions** (12:54) in `requirements.txt` (FastAPI 0.165.2 and friends). The loose `>=` ranges let each
  deploy pick up whatever was newest, so the live site could run versions nobody had tested.

### 11:15 · Day plans, activity hours and extra classes
- **Activity hour** is now a type of its own when scheduling, next to Class, Meeting, Exam and Event, with its own
  colour on the timetable.
- **Day plans** (Settings): each batch timing's regular day. Afternoon batches: Monday to Thursday a 2½-hour class
  1:30–4:00 pm and a 30-minute activity hour 4:00–4:30 pm; Friday a class 2:00–4:30 pm with no activity hour.
- Scheduling for such a batch offers that day's sessions as one-click times, and **Auto-generate timetable** follows
  the plan: each day's class, plus the activity hour (hosted by that day's class teacher; can be turned off).
- **Extra class / Extra activity hour:** a tick box books one beyond the regular day (for example on a Saturday); it
  shows an "Extra" tag on the timetable. The length buttons gain 2 h 30 min.

### 11:05 · My batches without the teacher list
- **My batches** no longer prints the long line of every subject and its teacher under each batch; it shows
  just the department and timing. Who teaches each module is on the batch report and the Modules page.

### 10:57 · Module assignments flow to batches and profiles
- **The Modules page is the source of who teaches what.** Giving a module to a faculty member (on the
  **Modules** page or in the **Modules** checklist of their profile) makes them its teacher in every batch of
  the department; it appears at once on their profile's batches and subjects, in the batch's module list, in
  their tasks and in their module evaluations. Taking the module away removes that teaching.
- Every department module is on each of the department's batch lists (in the batch's own order); a new module
  is added to all of them. Modules nobody is given stay unassigned and show as having no teacher.
- Renaming a module renames it in every batch and teaching assignment. A new batch, or a module newly added to
  a batch, gets the module's faculty as its teachers.
- Assigning a teacher who already teaches that subject in the batch is no longer an error.
- The live data was brought in line once: each batch now lists all of its department's modules, and each
  module's faculty teach it in all of the department's batches.

## 2026-12-07

### 17:03 · Modules reused for faculty profiles and tasks
- **One list of modules everywhere.** Each batch's modules, in the batch's own order with their active
  faculty, are now the same list in the faculty profile form, the new task form, the task filter and the module
  evaluations, numbered the same way ("Module 3: SEO").
- **Faculty profiles:** when giving a teacher their batches, the subjects are the batch's modules in its order
  with who teaches each; the department's other modules follow (choosing one adds it to the batch).
- **Tasks belong to a module.** The free-text "Subject / category" is replaced by a **Module** picker. Faculty
  can only pick the modules they teach in that batch; the batch's mentor (and the heads) can pick any of its
  modules or **General**. Task pages and the list show each task's module, and the list has a module filter.
- **Who sees which tasks:** faculty see only the tasks of the modules they teach (and the ones they gave); the
  mentor sees every module's tasks in the batches they mentor, and their own modules in other batches. The
  department head and the academic head / admin see everything. Older tasks keep their category; ones not tied
  to a faculty member's module stay visible to whoever gave them, the mentor and the heads.

### 16:34 · Deactivated staff no longer count as a module's faculty
- The faculty shown for a module, who can evaluate it, and the teachers on the batch page and in the timetable's
  module picker now come only from **active** staff, exactly as **Manage → Faculty & staff** shows them. A
  deactivated account (for example a duplicate login for the same person) no longer appears next to a module,
  even though its old teaching assignments are kept.
- A module whose only remaining teacher is deactivated can now be taken off the batch's module list.

### 16:26 · Overall performance: Modules, Activity hour and Attendance
- **Attendance is now a score category.** Every score and rank blends **Modules**, **Activity hour** and
  **Attendance** (days present or late out of the days marked; leave doesn't count against the student), equally
  by default; the weights are in Settings. Profiles, the batch page, reports and Best students show all three.
- **Each batch has its own module order.** The batch's mentor (or the department head / academic head) sets the
  batch's modules and their order with **Module order** in **Tasks & Evaluation → Modules**: move modules up and
  down, add from the department's syllabus or type a new one. The numbering in the module list follows it.
- **Modules covered in past months are ticked by the mentor.** In **All modules & faculty**, each module has a
  **Covered** tick for the selected month; ticking it opens the module's evaluation for its faculty. Classes on
  the timetable count on their own, from today onwards. A module already evaluated stays covered. This replaces
  the **Record classes** button (classes recorded with it stay on the timetable and still count).
- **Faculty see only their own modules' evaluations**: in the module list, the evaluations list, the evaluation
  sheet, the batch page and on a student's profile. The batch's mentor, the department head and the academic
  head / admin still see every module.

### 16:03 · Record classes held for a module
- **Tasks & Evaluation → Modules → All modules & faculty** has a **Record classes** button on each module, for
  classes that were held but never put on the timetable. Pick the month, the days (one click selects all of the
  batch's class days), the time and who taught it; the classes are added to the timetable, the module counts as
  covered that month and its evaluation opens for the faculty. Days that already have a class of that module are
  skipped, and only days that have passed can be recorded.
- The module's assigned faculty can record their own classes; the academic head / admin can record them for anyone.

### 15:46 · All modules and their faculty under Modules
- **Tasks & Evaluation → Modules** opens on **All modules & faculty**: one card per batch listing every module
  (the department's syllabus in order, then the batch's other subjects) with its assigned faculty, the classes
  held that month and how its evaluation stands. Modules with no teacher in the batch are flagged; when the
  department names who manages a module, they are shown instead.
- The previous list is now **Evaluations & deadlines**. Both views share the batch, month and "Only mine" filters.

### 15:27 · Module evaluation moved into Tasks & Evaluation
- The separate **Module evaluation** menu item is gone. **Tasks & Evaluation** now has two categories at the
  top: **Activity hour** (tasks and class activities, as before) and **Modules**, with a count of evaluations
  still to complete.
- The Modules view lists every module evaluation you can see, filtered by batch, month, status (to complete,
  overdue, due this month, complete) and "Only mine". Old links to the module evaluation page open it.

### 15:12 · Evaluation in two categories: Activity hour and Modules
- Scores and every rank (batch, department, institute, online / offline, best students) are now calculated from
  two categories: **Activity hour** (assignments, class activities and timeliness, as before) and **Modules**
  (the student's average monthly module evaluation). By default they count equally; the weights are in
  **Settings**. A student with no module evaluations yet is scored on Activity hour alone.
- The student profile, batch report, student report, batch report list and Best students show both categories.
- Module evaluations count towards the minimum number of evaluated activities for a title.
- New settings `w_activity_hour` and `w_modules`. Saved scores from the previous release are recalculated
  automatically.

### 15:01 · Module evaluation with three criteria and a monthly deadline
- Module ratings became **module evaluations**: each student gets 1–5 on engagement in class, activity
  submission and overall understanding of the topic (total out of 15). Activity submission counts only when the
  faculty turns it on for that module and month; without it the total is out of 10.
- Every module a batch covered in a month has an evaluation, **due on the last day of that month**. Missing ones
  show as overdue (first on the faculty's dashboard); ones entered after the deadline are marked late.
- Only the faculty assigned to the module evaluates it (the academic head / admin as a fallback); mentors and
  department heads can view.
- Evaluations appear in the student's list of activities as well as on the profile and the student's dashboard;
  the batch report shows each evaluation's status, how many are done, late entries and the average.
- New table `module_evals` (activity criterion per module and month); new columns `module_ratings.engagement`,
  `activity`, `understanding`. Ratings given out of 10 before this release are kept and shown as they were.

### 13:41 · Module ratings from the timetable
- Each class booked for a batch records its **module**. The booking form has a Module picker (it fills in the title
  and the module's teacher), and the timetable generator sets it automatically. Older classes count when their
  title is one of the batch's subjects.
- The modules a batch covered in a month are worked out from the classes already held that month.
- The faculty who taught a module rates every student out of 10 (with an optional remark) on the new
  **Module ratings** page; a **Rate your students** card on their dashboard lists modules still waiting. The
  mentor, the department head and the academic head / admin can rate too.
- Ratings show on the student's profile and the student's own dashboard. The batch report has a **Modules
  covered** section (last three months: classes, teacher, rated count, average) and a module-rating column per
  student.
- New table: `module_ratings`; new column `events.subject`.

## 2026-12-06

### 20:15 · Easier scheduling: type the time
- Start and end times are typed: "9", "930", "9:30", "2pm" or "14:00" all work, with the time read back as you
  type (↑ / ↓ move it by 15 minutes). Without am/pm, 1–7 o'clock means afternoon or evening.
- The booking form has a separate date (with Today / Tomorrow), one-click lengths (30 min to 2 h), the batch's
  usual slots, and a summary of the day and time. Changing the start keeps the length.
- A clash warning clears as soon as anything changes, so the new time is checked again before booking.
- Each day in the week view has a + to schedule on that day; the batch filter carries into the form.
- Time slots for the timetable generator and in Settings are edited one row per slot, with typed times,
  durations and an overlap warning.

### 19:51 · Suggestions visible only to the people they concern
- Only the admin and the Department of Operations see every suggestion. Mentors and department heads see only
  the ones sent to them; the academic head no longer sees them. Suggestions with no mentor or head go to the admin.

## 2026-12-05

### 23:07 · Attendance page hidden from the admin
- The admin no longer has **Attendance** in the menu. They still see each student's attendance in the student report.

### 23:00 · Leave requests are handled by mentors and heads, not the admin
- The admin no longer sees or decides leave requests. Mentors (their batches), department heads (their
  department) and the academic head (everything) decide; the Department of Operations can read them all.

### 22:22 · Notifications and supporting documents for leave
- **Notifications:** a new **Notifications** page with an unread count in the menu, and a "New for you" card on
  the student dashboard. Students are notified when their leave is approved or rejected, with the mentor's reply.
- **Supporting document:** a leave request can carry one document (PDF, JPG, PNG or WEBP, up to 3 MB), e.g. a
  medical certificate. Large photos are scaled down in the browser before upload. The file type is checked from
  its contents. Only the student, the people who can decide on the request and Operations can open it.
- New tables: `notifications`, `leave_documents`.

### 21:57 · Leave requests
- Students apply for leave (dates and a reason) from **My attendance** and can cancel while it is pending.
- The request goes to the batch mentor: a **Leave requests** page with a pending count in the menu, and a card on
  the mentor's dashboard. Approve or reject with an optional reply.
- Approving marks the batch's class days in that range as **Leave** in attendance (a day already marked present
  or late is kept). Leave days don't count against attendance.
- New table: `leave_requests`.

## 2026-12-01

### 10:19 · Attendance warnings
- Attendance below 90% is shown in red (profile, day sheet, report, My attendance).
- Two or more late days in a row show a warning on the student's profile.

### 10:11 · Attendance for any batch
- Any faculty member, mentor or department head can take attendance for any batch; each person's own batches
  are shown by default, with an **All batches** switch.

### 09:51 · Attendance
- Daily attendance per batch: present, late, absent or leave, with check-in and check-out times and a note.
  Each record keeps who marked it and when (India time).
- A report per batch for any date range, and **My attendance** for students.
- New table: `attendance`.

## 2026-11-30

### 14:53 · Group evaluation as a choice
- A new task or class activity is either **Individual** or **Group**; "Evaluate by group" can be switched on
  before grading. Tasks can be filtered by kind.

## 2026-11-27

### 11:45 · Class groups
- Mentors split a batch into named groups, each with a leader (by hand or automatically).
- Group work is graded once per group and the mark goes to every member. Students see a **My group** card.
- New tables: `batch_groups`, `group_members`; new column `tasks.group_wise`.

## 2026-11-26

### 13:33 · Modules in the side menu
- **Modules** and **My modules** moved into the sidebar.

### 12:38 · One row per batch in the faculty form
- Each row in the faculty form is one batch with any number of subjects or modules.

### 12:23 · Faculty across departments
- Faculty and mentors can belong to several departments, teach in many batches and manage modules in one form.
- New table: `user_departments`.

### 12:10 · Modules in the subject list
- Adding a faculty member or assigning a teacher offers the department's modules as subjects.

### 11:49 · My department and batch reports
- Department heads get **My department**: mentors, faculty and a card per batch.
- Each batch has a report: students, scores, at-risk students, submission rate, teachers, recent activities,
  the coming week's timetable and a CSV of students.

### 11:03 · Department modules
- Each department has a numbered syllabus of modules, each with the faculty who manage it.
- New tables: `department_modules`, `module_faculty`.

### 10:30 · Department heads and subjects
- The department form sets the department head(s) and the subject list; new batches start with those subjects.

### 09:40 · Easier grading of large batches
- The grading table keeps its headings and the student names in view while scrolling.

## 2026-11-25

### 11:24 · Suggestions from Operations
- The Department of Operations sends suggestions to batches and departments; mentors and department heads reply
  and set a status. The menu shows how many are new.
- New tables: `suggestions`, `suggestion_messages`.

### 10:34 · Department of Operations role
- A view-only role that sees every department, all activities, scores, reports and the timetable.

## 2026-11-21

### 14:28 · Evaluation criteria (rubrics)
- A task can have its own criteria, each with a maximum mark (with a 5 × 5 preset). The grading table has one
  column per criterion and a live total; students see their marks per criterion.

### 14:00 · Shared visibility of tasks; My batches
- Faculty see every task in the batches they teach (grading and deleting only their own).
- Mentors get **My batches**: each batch they mentor with its students.

### 12:21 · Batch types and timing
- Batch presets (Mon–Fri morning or afternoon, Mon–Wed or Thu–Sat full day, custom), a timing, and teachers per
  subject in the batch form. The timetable's default slots follow the timing.

### 12:07 · Reliable start-up after a release
- Database set-up now takes a lock, so two servers starting at once can't clash.

### 12:01 · Faculty can mentor a batch
- A faculty member can also be the mentor of a batch.

## 2026-11-20

### 16:05 · Grievances
- Students and staff raise grievances (optionally without their name). The admin and academic head reply in a
  thread and set the status.
- New tables: `grievances`, `grievance_messages`.

## 2026-11-14

### 10:36 · Sales head and leads
- New **Sales head** role with a **Leads** dashboard for following up referrals.

## 2026-11-11

### 13:56 · New frontend, institute settings, empty start
- The screens were rewritten in React + TypeScript (built with Vite), looking and working as before.
- The institute name, timetable slots and referral message are set in **Settings**.
- A new install starts empty with one admin account, who sets up departments, batches and people.
- Clash warnings in the timetable now say what they clash with.

### 13:41 · Backend moved to FastAPI
- The Python backend now runs on FastAPI with the same API, error messages and security checks.

### 11:05 · Account security and faster pages
- Password rules, sign-in rate limits, password-reset links by email (through Resend, when configured) and an
  audit log of staff changes.
- Scores are cached per batch and recalculated only when something in that batch changes.
- The pages are served as static files from `public/`, installable as an app (manifest, icons, service worker).

## 2026-11-10

### 20:05 – 20:20 · Hosting fixes
- Page addresses are passed correctly to the Python function on Vercel, and the app runs in the Singapore region.

### 20:03 · First release
- Tasks and class activities, submissions and evaluation, continuous evaluation.
- Best students per batch, department and institute (online and offline), with live rankings.
- Five live reports, timetable with clash detection and an automatic timetable generator, announcements.
- Voice assistant for the academic head.
- Refer & Earn.
- Runs on Vercel with a Postgres database.
