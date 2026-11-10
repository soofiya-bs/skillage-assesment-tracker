# Skillage AI Assessment Tracker

A web app where faculty give tasks, students submit them, faculty evaluate, and in-class work is scored as continuous evaluation. From that data it:

- finds the best student in each batch, each department and across Skillage (with separate online and offline champions)
- schedules the timetable, meetings and announcements
- lets an academic head ask about any student by voice
- keeps 5 reports live at all times, with nothing to generate

It needs **no installation** beyond Python 3.9 or newer. It has no third-party packages and no build step.

---

## 1. Run it (Windows)

1. Install Python 3.9+ from python.org. Tick **"Add Python to PATH"** during setup.
2. Double-click **`start.bat`** (or run `python run.py` in this folder).
3. Open **http://localhost:8000** in **Chrome or Edge**. Voice input needs one of these.

The first run creates `data/skillage.db` with demo data. To reset the demo data at any time, run `python run.py --seed`.

### Demo logins

| Role | Email | Password |
|---|---|---|
| Academic head | head@skillage.in | head123 |
| Department head (FSD) | fsd.head@skillage.in | staff123 |
| Mentor | suresh.mentor@skillage.in | staff123 |
| Faculty | ravi@skillage.in | staff123 |
| Student | diya.chopra@student.skillage.in | student123 |
| Admin | admin@skillage.in | admin123 |

The login screen also has one-click demo buttons.

### Turn on the Claude AI voice engine (optional)

Voice works out of the box using the built-in engine. For free-form questions such as *"compare Riya Iyer and Karthik Khan"* or *"which offline batch is slipping this month?"*, set your Anthropic API key before starting:

```bat
set ANTHROPIC_API_KEY=sk-ant-...
python run.py
```

Optional: `set ANTHROPIC_MODEL=claude-sonnet-5-5` (this is the default).

---

## 2. What each role can do

| Feature | Student | Faculty | Mentor | Dept head | Academic head / Admin |
|---|---|---|---|---|---|
| See own tasks, submit assignments, see scores | ✓ | | | | |
| Give assignments and class activities to own batches | | ✓ | ✓ | ✓ (own dept) | ✓ |
| Evaluate submissions / record in-class scores | | ✓ | ✓ | ✓ | ✓ |
| Best-student rankings | own batch | own batches | own batches | own dept | all |
| Schedule classes and meetings (with clash check) | view | ✓ | ✓ | ✓ | ✓ |
| Auto-generate a weekly timetable | | | ✓ | ✓ | ✓ |
| Post announcements | | own batches | own batches | | admin: whole Skillage (academic head: read only) |
| 5 live reports + CSV / PDF | | own scope | own scope | own dept | all |
| Voice assistant | | | own batches | own dept | all |
| Scoring settings, voice audit log | | | | | ✓ |

Every list, report and voice answer is filtered on the server to the batches the user is allowed to see.

### Setting up Skillage (admin and academic head)

The **admin dashboard** is the control room. Its quick actions add students (one at a time, or pasted from Excel/CSV), create batches, assign mentors, add faculty and mentors, assign teachers to batches by subject, and add departments. A **Setup to finish** list flags batches with no mentor, no teachers or no students, and staff who aren't assigned anywhere, with a button to fix each one.

**Manage** (admin and academic head) has four tabs: Students, Faculty & staff, Batches and Departments. Use them to edit, move a student to another batch, reset passwords and deactivate people. Deactivated people can't sign in, and students drop out of rankings, but their history is kept. Only an empty batch or department can be deleted.

**Creating a batch** asks for its name, department, **mode** (online/offline), **active class days** (Mon–Sun, with Mon–Fri / Mon–Sat / Weekend shortcuts), the **subjects** taught in it, an optional mentor and dates. There is no student-count field. The count is always taken from the student profiles enrolled in the batch. Teachers are assigned to one of the batch's own subjects. A subject that still has a teacher can't be removed. **Setup to finish** lists every subject that has no teacher. The timetable generator starts from the batch's class days.

When a password is left blank, one is generated and shown once with a copy button. Roll numbers are generated as department code + batch number + sequence (e.g. `CC07001`). Everything entered here immediately feeds every dashboard, timetable, ranking and report.

---

## 3. Tasks, submissions and continuous evaluation

There are two kinds of task:

- **Assignment.** The student submits text and/or a link before the due date, and the faculty evaluates it. Late submissions are flagged. Once a submission is evaluated, resubmission is locked.
- **Class activity.** The activity happens in class, so there is nothing to submit. The faculty opens it and types every student's score in one grid. A "fill blanks with full marks" button speeds this up. Students left blank are treated as absent.

Each task has a max score, a weight and a subject/category. The category drives the student's strengths and weaknesses.

---

## 4. How the "best student" is decided

The scoring code is in `server/scoring.py`. All weights are editable in **Settings**.

| Component | Default weight | Rule |
|---|---|---|
| Assignments % | 0.45 | Weighted average of evaluated assignments. A missed deadline counts as 0. **Work that is submitted but not yet evaluated is not counted**, so a student is never penalised for a faculty member's delay. |
| Class activities % | 0.40 | Weighted average of in-class evaluations. Absent counts as 0. |
| Timeliness % | 0.15 | Share of submissions handed in before the deadline. |

**Composite score** is the weighted mean of these components. It ranks students **within a batch**.

**Fairness across batches.** Batches get different tasks of different difficulty, so for department and Skillage rankings the app uses:

```
normalized = 0.70 × composite + 0.30 × percentile inside own batch
```

This way, topping a tough batch isn't buried under an easy one.

**Eligibility.** A student needs at least 3 evaluated activities and at least 60% assignment completion before they can hold a title. This stops one 10/10 from winning.

**Tie-breakers** are applied in this order: class activity %, then timeliness, then name.

Students are also given a band: excellent (85+), good (70+), average, or at risk (below 45). They also get a 30-day trend (improving or declining).

---

## 5. The five reports (always live)

Reports read straight from SQL views and a scoring cache that refreshes on every write. There is never a "generate report" step. Every report has **Excel/CSV download** and **Print/PDF** buttons.

| Report | Key measures |
|---|---|
| **Mentor** | Activities conducted in their batches (assignments / class), last 30 days, per week, activities conducted personally, avg student score, submission rate, at-risk count, pending evaluations, on-track / needs-attention status |
| **Faculty** | Activities given across batches (with per-batch breakdown), per week, evaluations done and pending, average evaluation turnaround in hours, average score given, last activity |
| **Student** | Score, each component, completion, missed work, batch / department / Skillage rank, trend, band. Click any student for a full profile with every activity, feedback, mentor contact and upcoming classes. |
| **Batch** | Students, average score, assignment vs class average, activity volume, submission rate, pending evaluations, excellent vs at-risk counts, top 3 |
| **Department** | Online vs offline batches and averages, students, faculty, activities, at-risk, best batch, top students |

---

## 6. Timetable, meetings and announcements

- **Clash detection.** When you book a class or meeting, the app warns if the same faculty or the same batch is already booked at an overlapping time. You can still override.
- **Auto-generate timetable.** Pick a batch, the days, the time slots and the sessions per subject. The generator then:
  - respects every faculty member's bookings in **all** batches, so a faculty member who teaches both an online and an offline batch is never double-booked
  - spreads each subject across different days
  - uses backtracking when a simple slot-by-slot fill gets stuck
  - reports anything it couldn't place

  You preview the result, then add it.
- **Announcements.** Only the admin can announce to the whole of Skillage (or to a department, a role or a batch). Mentors and faculty can announce only to the batches they mentor or teach. Academic heads, department heads and students can read them but not post. Announcements can be marked important and can have an expiry date. Only the person who posted one, or the admin, can delete it.
- **Refer & Earn.** Every dashboard except the admin's has a Refer & Earn card. It shows the person's referral code (e.g. `SK0026`), a **Refer a friend** form, a WhatsApp share button and their totals. **My referrals** lists each friend's status and reward. The admin and academic head work the leads under **Manage → Referrals**: New → Contacted → Enrolled / Not interested. Marking a referral Enrolled credits the reward to the referrer, and **Mark paid** records the payout. The reward amount (default ₹1,000) is set in **Settings**. The same phone number or email can't be referred twice, and neither can an existing Skillage user.

---

## 7. Voice assistant

Open **Ask (Voice)** and tap the mic (Chrome/Edge, Indian-English recognition). The answer is shown with a card and read aloud. Example questions:

- "Tell me about Diya Chopra." The answer gives score, ranks, components, missed or absent work, strengths, weaknesses, trend and mentor.
- "Who is the best offline student?" / "Top students in FSD Online 1" / "Best student in data science"
- "Students at risk in FSD Offline 2"
- "How is Ravi Shankar doing?" (faculty) / "Tell me about mentor Suresh Babu"
- "Pending evaluations" / "What is the schedule today?"
- "Tell me about Riya". When several students match, the app asks which one.

Name matching is fuzzy, so speech-to-text slips like "Dia Chopda" still find Diya Chopra. Roll numbers work too. **Every question is logged** (Settings → audit log).

Voice input only works on `http://localhost` or `https://`. To use it from other computers on your network, put the app behind HTTPS (see below).

---

## 8. Project structure

```
run.py              entry point (python run.py [--seed] [--port 8000])
start.bat           Windows double-click launcher
server/
  db.py             schema, live SQL view v_student_task, settings
  auth.py           PBKDF2 passwords, sessions, role scoping
  scoring.py        composite / normalized score, ranks, champions
  reports.py        mentor, faculty, student, batch, department reports + CSV
  scheduler.py      clash detection, events, timetable generator
  assistant.py      voice Q&A: Claude tool-use engine + offline rule engine
  app.py            HTTP API (stdlib) + static files
  seed.py           demo data
web/                index.html, styles.css, app.js (no framework, no build)
tests/test_api.py   12 end-to-end tests: python -m unittest discover tests -v
```

### Main API endpoints

`POST /api/login` · `GET /api/dashboard` · `GET|POST /api/tasks` · `POST /api/tasks/{id}/submit` · `POST /api/tasks/{id}/evaluate` · `GET /api/leaderboard?scope=skillage|department|batch&id=&mode=` · `GET /api/best` · `GET /api/reports/{mentors|faculty|students|batches|departments}[.csv]` · `GET /api/students/{id}` · `GET|POST /api/events` · `POST /api/timetable/generate` · `GET|POST /api/announcements` · `POST /api/assistant/ask`

Admin: `GET /api/admin/overview` · `GET /api/admin/users?kind=students|staff` · `GET /api/admin/batches` · `POST /api/users` · `PUT /api/users/{id}` · `POST /api/users/{id}/password` · `POST /api/users/import` · `POST|PUT|DELETE /api/batches[/{id}]` · `POST|DELETE /api/batches/{id}/faculty` · `POST|PUT|DELETE /api/departments[/{id}]`

---

## 9. Going to production (recommended next steps)

1. **Hosting.** Run it on a small cloud VM behind Nginx or Caddy with HTTPS. HTTPS is required for voice off-localhost.
2. **Database.** Move SQLite to PostgreSQL once you have more than a few hundred concurrent users. The schema is plain SQL, so the port is mechanical.
3. **Onboarding.** Add bulk import of students and faculty from Excel/CSV. A single-user `POST /api/users` endpoint exists today.
4. **Notifications.** Send announcements and deadline reminders to WhatsApp or email.
5. **Attendance.** Add attendance as a fourth score component if you want it to count.
6. **Login.** Add Google Workspace / Microsoft login, and replace the demo passwords.
7. **Backups.** Copy `data/skillage.db` nightly. It is a single file.
