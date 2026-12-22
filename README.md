# Skillage AI Assessment Tracker

A web app where faculty give tasks, students submit them, faculty evaluate, and in-class work is scored as continuous evaluation. From that data it:

- finds the best student in each batch, each department and across Skillage (with separate online and offline champions)
- schedules the timetable, meetings and announcements
- takes daily attendance with check-in and check-out times, by hand or by students scanning a rotating QR code, and handles students' leave requests
- sends in-app notifications (for example when a leave request is decided)
- records the modules each batch covered every month from its timetable, each with a monthly evaluation of every student by its faculty
- lets an academic head ask about any student by voice
- keeps 5 reports live at all times, with nothing to generate

It needs Python 3.9 or newer and a few packages (FastAPI, uvicorn) installed with one command. The screens are a React + TypeScript app built into `public/`, which is not kept in git: build it once with Node.js 20+ (`npm install`, then `npm run build`; see [Frontend](#frontend-react--typescript)). Until then the pages show a notice saying so.

---

## 1. Run it (Windows)

1. Install Python 3.9+ from python.org. Tick **"Add Python to PATH"** during setup.
2. Once, in this folder: `pip install -r requirements.txt`
3. Double-click **`start.bat`** (or run `python run.py` in this folder).
4. Open **http://localhost:8000** in **Chrome or Edge**. Voice input needs one of these.

Interactive API docs are at **http://localhost:8000/api/docs** while it runs locally.

### First sign-in (a real institute)

The first run creates an **empty** `data/skillage.db`: no departments, batches, staff, students or activities, just **one admin account**. Its email (`admin@skillage.in`) and a temporary password are printed in the window and saved in `data/admin-login.txt`. Sign in, choose your own password, then follow **Get started** on the admin dashboard:

1. Add a department
2. Create a batch (online or offline, batch type, subjects and their teachers, mentor)
3. Add faculty and mentors (each gets a login to share)
4. Assign teachers to subjects
5. Add students (one at a time, or import a list from Excel)

Change the admin's name or email under **Manage → Faculty & staff**, and the institute name under **Settings**. Delete `data/admin-login.txt` once you've signed in.

To wipe everything and start empty again: `python run.py --fresh` (asks first, and keeps a backup copy of the old database). To choose the admin's details: `python -m server.fresh --email you@institute.in --name "Your Name" --institute "Your Institute"`.

### Demo data (optional, for trying it out)

`python run.py --seed` **replaces** the database with sample departments, batches, people and scores, and the sign-in page then shows one-click demo buttons. Don't use it on a database with real data; go back to an empty start with `python run.py --fresh`.

### Demo logins (only after `--seed`)

| Role | Email | Password |
|---|---|---|
| Academic head | head@skillage.in | head123 |
| Department head (Digital Marketing) | dm.head@skillage.in | staff123 |
| Mentor | suresh.mentor@skillage.in | staff123 |
| Faculty | ravi@skillage.in | staff123 |
| Student | diya.chopra@student.skillage.in | student123 |
| Admin | admin@skillage.in | admin123 |

With demo data loaded, the login screen also has one-click demo buttons. They never appear on an empty or real database, or on the deployed site.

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
| Take attendance (by hand or QR, any batch as a substitute for QR) | scan QR | ✓ | ✓ | ✓ | ✓ |
| Reset a student's registered phone | | | | | ✓ |
| Scoring settings, voice audit log | | | | | ✓ |

Every list, report and voice answer is filtered on the server to the batches the user is allowed to see.

### Setting up Skillage (admin and academic head)

The **admin dashboard** is the control room. Its quick actions add students (one at a time, or pasted from Excel/CSV), create batches, assign mentors, add faculty and mentors, assign teachers to batches by subject, and add departments. A **Setup to finish** list flags batches with no mentor, no teachers or no students, and staff who aren't assigned anywhere, with a button to fix each one.

**Manage** (admin and academic head) has four tabs: Students, Faculty & staff, Batches and Departments. Use them to edit, move a student to another batch, reset passwords and deactivate people. Deactivated people can't sign in, and students drop out of rankings, but their history is kept. Only an empty batch or department can be deleted.

**Faculty and mentors** can work in several departments, batches and modules at once. Their Add / Edit form has **Departments** (the first is their main one; every one of those department heads sees them), **Batches & subjects** (one row per batch, in any department, each with any number of subjects or modules) and a **Modules** checklist covering every department.

**Departments** each have a set of allowed batch modes, a **department head** and a list of **subjects**, all set in the department's Add / Edit form. Choosing a faculty member or mentor as head makes them a department head (someone who mentors a batch must hand it over first); a head who is removed there becomes faculty in the same department. **Modules** are the department's syllabus (Module 1, 2, 3 …), each with the faculty who manage it. The department head (and the admin / academic head) adds, renames, reorders and removes modules and assigns faculty on the **Modules** page in the menu (department tabs for the admin, academic head and operations; a department head goes straight to their department). Faculty who manage modules have **My modules** in the menu, and the staff list shows each person's modules. **The Modules page decides who teaches what.** Every department module is on each of the department's batch lists, and giving a module to a faculty member (on the Modules page, or with the **Modules** checklist in their profile) makes them its teacher in every batch of the department, so it appears straight away on their profile, in the batch's module list, their tasks and their evaluations; taking it away removes that teaching. A module nobody is given stays unassigned (flagged as having no teacher). New batches start with the department's modules and their faculty, and the order can still be changed per batch. When adding a faculty member (First class) or assigning a teacher, the **Subject** list shows the batch's subjects and then its department's modules; choosing a module adds it to the batch and makes that person one of the module's faculty. The demo data has Digital Marketing (online and offline), Business Administration and Hospital Management (online and offline) and Accounting (offline only). A batch can only use its department's modes, and a mode can't be removed while a batch still uses it.

**My department** (department heads; the admin, academic head and operations open any department from Manage / Departments) shows the department's mentors and faculty, with what they mentor, teach and manage, and each batch as its own card. Clicking a batch opens its **batch report**: students, average score, at-risk students, submission rate, activities, pending evaluations, score bands, top and at-risk students, teachers per subject, recent activities with their average marks, the full student list (with a CSV download) and the coming week's timetable. Mentors open the same report from My batches.

**Department heads** see only their own department: its batches, faculty, students, tasks, timetable (plus institute-wide events), reports, and announcements that are general or for their department.

**Creating a batch** asks for its name, department, **mode** (online/offline), a **batch type**, the **subjects** taught in it, a **teacher for each subject**, an optional **mentor** (a mentor or a faculty member) and dates. The batch types are **Mon–Fri · Morning**, **Mon–Fri · Afternoon**, **Mon–Wed · Full day** and **Thu–Sat · Full day**; for anything else pick the class days and the **timing** (morning, afternoon or full day) yourself. Batch cards and the dashboard show the type. There is no student-count field. The count is always taken from the student profiles enrolled in the batch. Teachers are assigned to one of the batch's own subjects. A subject that still has a teacher can't be removed (remove its teacher in the same form first). **Setup to finish** lists every subject that has no teacher. The timetable generator starts from the batch's class days and suggests only the time slots that fit its timing (morning: slots starting before 1 pm; afternoon: from noon).

When a password is left blank, one is generated and shown once with a copy button. Roll numbers are generated as department code + batch number + sequence (e.g. `CC07001`). Everything entered here immediately feeds every dashboard, timetable, ranking and report.

---

## 3. Tasks, submissions and continuous evaluation

There are two kinds of task:

- **Assignment.** The student submits text and/or a link before the due date, and the faculty evaluates it. Late submissions are flagged. Once a submission is evaluated, resubmission is locked.
- **Class activity.** The activity happens in class, so there is nothing to submit. The faculty opens it and types every student's score in one grid. A "fill blanks with full marks" button speeds this up. Students left blank are treated as absent.

Each task has a max score, a weight and the **module** it belongs to, chosen from the batch's modules (the same list, in the same order, as **Module order** and the faculty profiles). The module drives the student's strengths and weaknesses. **Faculty see and give tasks only for the modules they teach** in a batch (plus any task they gave themselves); the batch's **mentor** sees every module's tasks in their batch and can give tasks for any of them, or a **General** task not tied to a module; in another batch where a mentor only teaches, they see their own modules. The department head and the academic head / admin see everything. The task list can be filtered by module. Every activity shows its **module**, who **gave** it and who **evaluated** it (on its page, in the task lists, and next to each student's mark). **Edit** on its page changes the title and module; the batch's mentor (or a head) can also correct who gave it and who evaluated it, choosing the mentor or any of the batch's teachers (listed with the modules they teach); changing who evaluated it records every mark of the activity as entered by that person. **Work handed in before the app** (temporary): on an assignment's page the batch's mentor (or the academic head / admin) can **Mark as submitted** a student who hasn't submitted, or all of them at once, so their marks can be entered; it is dated the due date (on time) and can be undone until it is graded.

- **Groups.** The mentor of a batch (or a department head / the academic head) divides the batch into named groups, each with a leader, on the batch's **Groups** page, by hand or with an automatic split. Students see their group on the dashboard. **Team ranking:** the groups of a batch are ranked by their members' average overall score (Modules, Activity hour and Attendance; ties go to the better mark in group-wise activities), with each team's leader, group-activity average and best member. It is on the batch's Groups page and in **Best students → By team** (students see their own batch's teams, with theirs highlighted).
- **Individual or group evaluation.** A task or class activity is graded per student or per group. In a group task, one mark is entered per group and every member receives it; a group assignment submitted by one member counts for the whole group. "Evaluate by group" can be switched on until grading starts.

---

## 4. How the "best student" is decided

The scoring code is in `server/scoring.py`. All weights are editable in **Settings**.

**Everything institute-specific comes from your data and Settings**, so the app works for any institute without code changes:

- **Institute name:** used in rankings ("Whole …", "… champion", "… rank"), reports, announcements, page titles, the sign-in page, copied login details, password-reset emails and the voice assistant's answers.
- **Timetable slots:** the times "Auto-generate timetable" suggests, one list for offline batches and one for online.
- **Referral share message:** the WhatsApp text; `{code}` and `{institute}` are filled in.
- **Voice assistant examples:** built from each person's own batches, departments, faculty, mentors and best student.

The platform evaluates a student's overall academic performance in **three categories**, and every score and rank is calculated from all three:

| Category | Default weight | What it is |
|---|---|---|
| **Modules** | 0.5 | The average of the student's monthly module evaluations (engagement, activity submission when turned on, understanding; see [Module evaluation](#6-timetable-meetings-and-announcements)). Only complete evaluations count. |
| **Activity hour** | 0.5 | The day-to-day work in the student's own batch: assignments, class activities and timeliness (below). |
| **Attendance** | 0.5 | Days present or late out of the days marked in the batch. Leave days don't count against the student. |

Inside **Activity hour**:

| Component | Default weight | Rule |
|---|---|---|
| Assignments % | 0.45 | Weighted average of evaluated assignments. A missed deadline counts as 0. **Work that is submitted but not yet evaluated is not counted**, so a student is never penalised for a faculty member's delay. |
| Class activities % | 0.40 | Weighted average of in-class evaluations. Absent counts as 0. |
| Timeliness % | 0.15 | Share of submissions handed in before the deadline. |

**Composite score** = the weighted average of Modules, Activity hour and Attendance (equal weights by default, set in Settings). A category with no data yet for the student is left out and the others count on their own. It ranks students **within a batch**. The profile, the batch report, the student report and Best students show all three categories.

**Fairness across batches.** Batches get different tasks of different difficulty, so for department and Skillage rankings the app uses:

```
normalized = 0.70 × composite + 0.30 × percentile inside own batch
```

This way, topping a tough batch isn't buried under an easy one.

**Eligibility.** A student needs at least 3 evaluated activities (module evaluations count too) and at least 60% assignment completion before they can hold a title. This stops one 10/10 from winning.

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

- **Booking.** **Schedule class / meeting** (or the **+** on a day) opens a form with a date, and start and end times you simply type: "9:30", "930", "2pm" or "14:00" (without am/pm, 1–7 o'clock is taken as afternoon or evening). One click picks a standard **time slot** (Activity hour 9:30–10:00 am, Morning shift 10:00 am–12:30 pm, Activity hour 1:30–2:00 pm, Afternoon shift 2:00–4:30 pm, Activity hour 4:30–5:00 pm), which also sets class or activity hour; **Custom time** lets you type any start and end and offers length buttons. A summary shows the day, time and length before saving. **Repeat** books the same session (subject, faculty and time) on the chosen weekdays up to an end date (or 1, 2 or 4 weeks), for a module taught on several days running; every date is checked for clashes, and the form lists the dates before saving. Each session is **Offline** or **Online** (starting from the batch's mode) and has a **Location**: Russia, London, Japan, Canada, or **Other…** to type any place or meeting link. The timetable shows both. A class for a batch also takes its **Module** (one of the batch's subjects); picking it fills in the title and, when the module has one teacher, the host.
- **Import from Excel.** Staff can book a whole timetable from a spreadsheet: **Import from Excel** on the Timetable page offers a **template** (.xlsx) with the columns Date, Start, End, Batch, Type, Title, Module, Host, Mode and Location, three example rows, and a second sheet with help and the batches the person can schedule for. Only Date, Start, End and a title (or, for a class, its module) are needed: an empty Host means the uploader, an empty Type means Class, an empty Mode follows the batch. Dates can be Excel dates or written like 14-12-2026, 14/12/2026 or 14 Dec 2026, and times like 10:00, 2 pm or 14:30. CSV files work too. Uploading shows a **preview** of every row as Ready, Clash (with the timetable, or with another row of the file) or Problem (e.g. an unknown batch or teacher, or an unreadable time), with the reason. Nothing is booked until **Book** is pressed; rows with a problem are skipped, and clashing rows are booked only if ticked. Reading a photo of a timetable would need an AI service, so the import works from a spreadsheet instead. Up to 500 rows and 2 MB per file.
- **Day plans, activity hours and extra sessions.** Settings has a **day plan** for each batch timing (morning, afternoon, full day): each weekday's regular classes and activity hours, e.g. the afternoon plan "Mon-Thu 13:30-16:00 class, 16:00-16:30 activity; Fri 14:00-16:30 class" (a 2½-hour Digital Marketing class and a 30-minute activity hour; Friday 2:00–4:30 pm with no activity hour). **Auto-generate timetable** follows the plan: each day's class time, plus its activity hour hosted by that day's class teacher (can be turned off). **Activity hour** is a type of its own next to Class, Meeting, Exam and Event. Ticking **Extra class / Extra activity hour** books one beyond the regular day (e.g. on a Saturday); it shows an "Extra" tag on the timetable. A timing without a day plan uses the offline / online slots as before.
- **Department modules.** The **Modules** page lists each department's syllabus in order, with each module's length in **days** and who manages it. The department head (or the admin / academic head) adds modules there: as soon as a letter is typed in the name box, matching modules from every department are listed with their days (names starting with the text first, and a note when one is already in this department); picking one fills in the name and days. **Edit** changes a module's name or days. A batch without its own module list follows its department's syllabus.
- **Importing a batch's modules, hours and completion.** In **Tasks & Evaluation → Modules → All modules & faculty**, the batch's mentor (or the department head / academic head) uses **Import from Excel**: **Download the module sheet** gives the batch's modules as they are now (Module, Faculty, Hours) plus a sheet listing the staff and their emails; edit it in Excel or Google Sheets (one module per row, in teaching order; faculty by email or exact name, several separated by commas; planned hours) and upload it as .xlsx or .csv. A preview marks each row Ready or Problem (an unknown teacher, a duplicate module, hours that aren't a number) and lists the modules the file would take off the batch. Saving makes the file the batch's module list: its order, its teachers there and the planned hours. Modules not in the file leave the batch, with their teachers there; an empty Faculty or Hours keeps what the module has. Each module then shows its **progress**: hours taken of the planned hours, with a bar. The mentor enters the hours with **Hours**; the module's faculty (or the mentor) presses **Mark complete** when it is finished, which shows who marked it and when, and can **Reopen** it. A module with classes held this month that is no longer on the list still shows, marked "not in the module list", so its evaluation can be done. Faculty see a batch only while they teach one of its modules there.
- **Module evaluation.** Each batch has **its own list of modules in its own order**, set by its mentor (or the department head / academic head) with **Module order** in **Tasks & Evaluation → Modules → All modules & faculty**; a batch without its own list follows the department's syllabus. Every module a batch covers in a month has an evaluation. **From the timetable** (from today onwards): every class already held that month counts, by module (the timetable generator always sets the module; older classes count when their title is one of the batch's subjects). **For past months**, before the timetable was kept, the mentor ticks **Covered** for each module the batch took that month; a module that has been evaluated stays covered. The faculty assigned to the module (who taught its classes, or teaches it in the batch) evaluates each student from **Tasks & Evaluation → Modules**, 1–5 on each criterion: **engagement in class**, **activity submission** (only when the faculty turns it on for that module, e.g. when they gave an activity) and **overall understanding of the topic**, with an optional remark. The total is out of 15 (10 without the activity). The **deadline is the last day of the month**: evaluations still missing after that show as overdue, and ones entered later are marked late. Tasks & Evaluation has two categories, **Activity hour** (tasks and class activities) and **Modules**; the Modules view has **All modules & faculty** (each batch's modules in its own order with their assigned faculty, whether each was covered that month, flagging modules with no teacher in the batch, and how each one's evaluation stands for the month) and **Evaluations & deadlines**, which lists every module evaluation the person can see; both can be filtered by **department** (the batch list then shows only its batches), and the evaluations by batch, month, status (to complete, overdue, due this month, complete) and "Only mine". A module's faculty are the **active** staff assigned to it, as listed in **Manage → Faculty & staff** (deactivated accounts keep their history but no longer count). **Faculty see only the evaluations of their own modules** (the modules assigned to them in the batch, or that they taught), in the module list, the evaluations list, the evaluation sheet, the batch page and on a student's profile; the batch's mentor, the department head and the academic head / admin see all of them. The faculty's dashboard lists evaluations to complete, overdue first. The academic head / admin can evaluate too, e.g. when a teacher has left, and **once the deadline has passed the batch's mentor can also upload (or complete) the marks**; they count as late. Results appear on the student's profile, in their list of activities and on their own dashboard, and the batch report shows each month's modules with the evaluation status, how many are done and the average, plus each student's average.
- **Clash detection.** When you book a class or meeting, the app warns if the same faculty or the same batch is already booked at an overlapping time. You can still override.
- **Auto-generate timetable.** Pick a batch, the days, the time slots and the sessions per subject. The generator then:
  - respects every faculty member's bookings in **all** batches, so a faculty member who teaches both an online and an offline batch is never double-booked
  - spreads each subject across different days
  - uses backtracking when a simple slot-by-slot fill gets stuck
  - reports anything it couldn't place

  You preview the result, then add it.
- **Announcements.** Only the admin can announce to the whole of Skillage (or to a department, a role or a batch). Mentors and faculty can announce only to the batches they mentor or teach. Academic heads, department heads and students can read them but not post. Announcements can be marked important and can have an expiry date. Only the person who posted one, or the admin, can delete it.
- **Evaluation criteria (rubrics).** A task or class activity can have its own criteria, each with a maximum mark, e.g. a presentation scored on five criteria out of 5 (a one-click preset). The grading table then has **one column per criterion** and a live **Total**; the score saved is the total, and the student sees the marks per criterion. Add or edit criteria on an existing activity with **Add criteria / Edit criteria** (they must add up to the maximum once students are graded, and are fixed once marks are entered per criterion). Activities without criteria work as before.
- **Who sees which activities.** Every faculty member sees all the tasks and class activities in the batches they teach, by any teacher ("Only mine" narrows the list). They grade and delete only the ones they gave; another teacher's activity opens view-only. Mentors grade any activity in their batches, and heads grade everything.
- **My batches (mentors).** A mentor (or a faculty member who mentors a batch) has **My batches** in the menu: each batch they mentor with its department and type (who teaches each module is on the batch report and the Modules page), and every student's roll number, email, phone, score, band, rank and status, with search and a link to each student's profile.
- **Department of Operations.** A view-only role (added by the admin like any staff member) that sees every department: a **Departments** page (batches, staff and students, by department), all activities and scores, rankings, reports with CSV, the whole timetable, announcements and the assistant. It can't change people, batches, grades, bookings or settings, and doesn't see leads, the audit log or other people's grievances.
- **Suggestions.** The Department of Operations sends suggestions to any number of batches and departments at once. Each target is its own request: a batch's goes to its mentor, a department's to its department head. They reply and set the status (New, In progress, Done, Not taken up), and the menu shows how many are new. Each mentor or department head sees only the suggestions sent to them. Only the admin and Operations see all of them, and the admin receives those with no mentor or department head. A suggestion follows a change of mentor or head, and is deleted with its batch or department.
- **Grievances.** Students and staff raise a grievance from **Grievances** in the menu: a topic (academics, faculty, facilities, fees, harassment / safety, other), a subject and details, optionally hiding their name from the people handling it. Only the admin and academic head read grievances: they see every one, reply in a thread and set the status (Open → In review → Resolved / Closed). The person who raised it sees the replies, can add more, and a reply to a resolved grievance reopens it. Grievance text is kept out of the audit log; status changes are logged.
- **Refer & Earn.** Every dashboard except the admin's has a Refer & Earn card. It shows the person's referral code (e.g. `SK0026`), a **Refer a friend** form, a WhatsApp share button and their totals. **My referrals** lists each friend's status and reward. The admin and academic head work the leads under **Manage → Referrals**: New → Contacted → Enrolled / Not interested. A **Sales head** (added by the admin like any staff member) gets a **Leads** dashboard as their home page: every lead with call, WhatsApp and email links, search, status and course filters, a conversion rate and a status dropdown on each row. Sales heads see leads only (no marks, reports or people), and only the admin or academic head can mark a reward paid. Marking a referral Enrolled credits the reward to the referrer, and **Mark paid** records the payout. Rewards are for **students**: ₹2,000 for their first friend who enrols and ₹3,000 for every friend after that (both set in **Settings**). Staff can refer too, but earn no reward; their card shows no amounts and their enrolled referrals have nothing to pay. The same phone number or email can't be referred twice, and neither can an existing user. The WhatsApp message is set in **Settings**.

---

## 7. Attendance, leave and notifications

- **Taking attendance.** Faculty, mentors and department heads (and the academic head and admin) open **Attendance**, pick a batch and a day, and mark each student **Present**, **Late**, **Absent** or **Leave**, with check-in and check-out times and a note. Each person sees only the batches they work with: the ones they teach or mentor (a department head: the department's; the academic head: all). Their own batches are listed first; **All batches** adds the other batches they teach in. Future days can't be marked. Every record keeps who marked it and when (India time). The Department of Operations can read every batch.
- **QR attendance.** Any teacher (faculty, mentor, department head, academic head or admin) opens **Attendance → QR attendance**, picks the batch and, optionally, the module, and presses **Start**. Any active batch can be picked, so a substitute can take the class. The projector screen shows a QR code that changes every **15 seconds** and a countdown; the session is open for **5 minutes** from the start, timed by the server's clock (both can be changed in **Settings → QR attendance**; a running session keeps the values it started with). Students open **Scan QR** on their phone and point it at the screen (or open the link it holds). Each scan is checked on the server: the code's signature (HMAC-SHA256 with `ATTENDANCE_QR_SECRET`), that it is current, that the session is still open, that the student is enrolled in that batch, and the phone. A student's account is tied to the first phone they scan with, and a phone can belong to one student only, so one student can't mark for a friend; the admin or academic head frees a phone with **Reset phone** in **Manage → Students**. A second scan says **Already marked**. Every refused scan (too late, expired or forged code, wrong phone, wrong batch) is kept with the time, reason and IP address and shown on the session's page. When the time is up, everyone who didn't scan is marked absent.
- **One device per student.** A student can be signed in on one device at a time. Signing in on another phone or computer signs the first one out at its next step (within a minute, when the app next checks for notifications), and its sign-in page says why: *signed in on another device*. Staff can stay signed in on several devices (a laptop and the classroom PC).
- **Fixing a QR session by hand.** On a session's page the teacher can mark a student present or remove a mark, always with a reason. These are shown as **Manual** everywhere (on screen, in the CSV and in the register), with who did it and why.
- **How QR fits the daily attendance.** A student who scanned in any QR session of a day is **Present** that day (check-in: their first scan); one who missed every closed session is **Absent**. A day already marked by hand is never changed by QR. Attendance taken by hand before QR existed stays exactly as it was and shows as **Manual**. **Records** lists a batch's QR sessions and hand-marked days; **Show register** gives a grid of students × classes with a percentage, and both download as CSV.
- **Phones need HTTPS** for the camera. The live site (Vercel) is HTTPS; `python run.py` opened from a phone over the local network is not, so scan there with the link instead.
- **Reports and warnings.** The batch report covers any date range, with a percentage per student. Leave days don't count against a student. Attendance below **90%** is shown in red, and **two late days in a row** put a warning on the student's profile.
- **Leave requests.** Students apply from **My attendance**: the dates, a reason and, if they have one, a supporting document (a PDF or a photo up to 3 MB, e.g. a medical certificate). The request goes to the batch mentor, who sees it under **Leave requests** (with a count in the menu) and on the dashboard, and approves or rejects it with an optional reply. A department head or the academic head can decide too, for example when a batch has no mentor. Approving marks the batch's class days in that range as Leave (days already marked present or late are kept). A student can cancel a request while it's pending.
- **Notifications.** **Notifications** in the menu lists updates for the signed-in person, with an unread count; students also see new ones on their dashboard. A student is notified when their leave is approved or rejected. Notifications are in-app only (no email or SMS).

---

## 8. Voice assistant

Open **Ask (Voice)** and tap the mic (Chrome/Edge, Indian-English recognition). The answer is shown with a card and read aloud. Example questions:

- "Tell me about Diya Chopra." The answer gives score, ranks, components, missed or absent work, strengths, weaknesses, trend and mentor.
- "Who is the best offline student?" / "Top students in DM Online 1" / "Best student in accounting"
- "Students at risk in ACC Offline 2"
- "How is Ravi Shankar doing?" (faculty) / "Tell me about mentor Suresh Babu"
- "Pending evaluations" / "What is the schedule today?"
- "Tell me about Riya". When several students match, the app asks which one.

Name matching is fuzzy, so speech-to-text slips like "Dia Chopda" still find Diya Chopra. Roll numbers work too. **Every question is logged** (Settings → audit log).

Voice input only works on `http://localhost` or `https://`. To use it from other computers on your network, put the app behind HTTPS (see below).

---

## 9. Project structure

```
run.py              entry point (python run.py [--seed] [--port 8000])
start.bat           Windows double-click launcher
server/
  db.py             database connections (SQLite / Postgres), settings, small query helpers
  sql/              the full schema for new databases: postgres.sql and sqlite.sql
  clock.py          the one clock: India time for every timestamp and "today"
  live.py           the only way local tools reach the live database (--live, confirm by host name)
  migrations.py     versioned schema changes (python -m server.migrations)
  auth.py           PBKDF2 passwords, sessions, role scoping
  scoring.py        composite / normalized score, ranks, champions (per-batch, cached; pre-computed nightly)
  catalog.py        batch subjects and modules, who teaches what
  staffing.py       helpers the people and structure routes share
  batch_groups.py, announcements.py, notify.py   shared by several routers
  openapi.py        writes the API description the frontend types come from (npm run types)
  reports.py        mentor, faculty, student, batch, department reports + CSV
  scheduler.py      clash detection, events, timetable generator
  assistant.py      voice Q&A: Claude tool-use engine + offline rule engine
  app.py            FastAPI app: routers, error format, security headers/CSP, static files
  deps.py           per-request DB thread, auth/CSRF/role dependencies, audit-log hook
  schemas.py        Pydantic request bodies
  routes/           one router per area: account, insights (dashboard/reports), tasks, groups,
                    attendance, attendance_qr (QR sessions, scans, register), leaves, notifications, schedule (events/announcements), referrals,
                    grievances, suggestions, modules, module_ratings, overview (department/batch
                    reports), admin (settings, overviews), people (users), structure
                    (departments, batches, faculty)
  seed.py           demo data
  security.py       password rules, login limits, reset links + email, audit log
  pgcopy.py         copy SQLite data into Postgres (deploys; backs the live data up before --reset)
  pgbackup.py       back up the live Postgres database into a local SQLite file
web/                frontend source: React + TypeScript, built with Vite
  index.html        page shell (no inline scripts: the CSP forbids them)
  src/main.tsx      start-up: TanStack Query, hash router, service worker
  src/App.tsx       side menu and the list of routes (#/dashboard, #/tasks, ...)
  src/auth.tsx      session, forced password change, shared lists (/api/meta)
  src/lib/          API calls (cookie + X-CSRF-Token), formatting, types; openapi.d.ts is generated
  e2e/              Playwright browser tests (npm run e2e) and their demo-data server
  src/components/   icons, toast, modal/confirm, tables, clock, ticker, cards
  src/pages/        one file per screen; manageModals.tsx holds the admin forms
  src/styles.css    the Skillage palette and every style
  public/           sw.js, manifest, icons (copied as-is into public/)
public/             BUILD OUTPUT of `npm run build` (index.html, assets/, sw.js, manifest, icons);
                    served by run.py locally and straight from the CDN on Vercel. Not in git.
package.json        npm scripts: dev, build, typecheck, types, e2e
playwright.config.ts  browser test settings
tests/              API, access-control, migration and transaction tests (see "Tests" below)
.github/workflows/  CI: the tests on Postgres and SQLite, the frontend build and types, and the
                    browser tests, on every push
CHANGELOG.md        every release, with dates
```

### Frontend (React + TypeScript)

The screens live in `web/` and are built into `public/`. You need **Node.js 20 or newer** only when you change them.

```bash
npm install
npm run build
```

- **Building** type-checks the code, then writes `public/index.html` and `public/assets/*` (file names carry a hash, so browsers never use a stale copy). `public/` is not committed: Vercel builds it on every deploy.
- **Working on it live:** run `python run.py` in one terminal and `npm run dev` in another, then open **http://localhost:5173**. Vite reloads the page as you save, and passes `/api/...` calls to the Python server on port 8000.
- **How it fits together:** React Router with hash routes (`#/tasks?batch_id=3`, `#/reports/students?page=2`), so links and the back button work exactly as before. Every API call goes through TanStack Query (`useQuery` per screen); after a change, `useChanged()` reloads the affected data, and `useChanged(true)` also reloads the shared lists of batches, staff and departments. Pop-ups use `useModal().open(...)` and `confirm(...)`; messages use `useToast()`.
- **Request types:** `post()` and `put()` in `web/src/lib/api.ts` check each request body against the API's Pydantic models, through `web/src/lib/openapi.d.ts`. After changing `server/schemas.py` or an endpoint, run `npm run types` and commit the regenerated file; CI fails if it is out of date.
- **Security:** the session cookie is httpOnly; `web/src/lib/api.ts` copies the `sk_csrf` cookie into the `X-CSRF-Token` header on every change. The build never inlines scripts (the CSP only allows files from this site).
- **PWA:** `web/public/sw.js` keeps a copy of the app for quick reopening and offline start; data (`/api/...`) is never cached. Bump `CACHE` in it when you change what it pre-caches.

### Backend (FastAPI)

The API is a FastAPI app (`server/app.py`). Local runs use uvicorn (`python run.py`); Vercel runs the same ASGI `app` from `api/index.py`.

- **Adding an endpoint:** write a plain `def` handler in the right `server/routes/*.py` router and choose who may call it with a dependency: `ctx: Ctx = Depends(public)`, `Depends(signed_in)` or `Depends(require_roles(...))`. Put the request body in a Pydantic model in `server/schemas.py`. The handler gets the database connection as `ctx.conn`. It returns a dict or list (sent as JSON) or raises `ApiError(status, "message")`, which becomes `{"error": "message"}`.
- **Threads:** each request runs all its database work on one worker thread (`DbRouter` does this for you). SQLite connections can't be shared between threads.
- **One transaction per request:** a handler's `ctx.conn.commit()` is held back; `DbRouter` commits once after the handler returns, together with its audit-log entry, and rolls everything back if the handler raises. A request that fails halfway therefore saves nothing. Use `ctx.conn.commit_now()` only for a write that must stick even when the request fails (a failed-login count, a reset link saved before it is emailed, each line of a bulk import).
- **Errors:** an unexpected error answers with a short reference code ("reference 3f9a1c2e") and prints `ERROR ref=3f9a1c2e` with the full traceback to the server log, so a reported code finds the exact error (Vercel → Project → Logs).
- **Changing the database:** never edit a table by hand on the live site. Add a numbered step to `MIGRATIONS` in `server/migrations.py` (SQL for both Postgres and SQLite), add the table or column to `server/sql/postgres.sql` and `server/sql/sqlite.sql` for brand-new databases, and keep the change additive so any release can be rolled back. `python -m server.migrations` applies it; `tests/test_schema.py` fails if the SQLite and Postgres schemas drift apart.
- **Security:** browsers use the httpOnly `sk_session` cookie, and every change must send the `sk_csrf` cookie value back in `X-CSRF-Token`. API clients use `Authorization: Bearer <token>` (log in with `"want_token": true`). Login and password-reset attempts are rate limited. A student's sign-in ends their sessions on other devices (`auth.end_other_sessions`); each ended session's hash is kept for a day in `login_attempts` (`replaced:<hash>`) so that device's next request gets a 401 saying why. Every successful change by staff goes to the audit log under the handler's name.
- **Dates and times:** use `server/clock.py` (`clock.now()`, `clock.today()`, `clock.stamp()`), never `datetime.now()`: the live servers run in UTC, the institute in India time. A test fails if `datetime.now()` appears elsewhere.
- **Error alerts:** set `SENTRY_DSN` (Vercel environment variables) and every server error is also sent to Sentry with its reference code. Nothing personal is sent: no request bodies, cookies, user details or variable values.
- **API docs:** `/api/docs` (on by default locally; set `SKILLAGE_API_DOCS=1` to enable elsewhere).

### Tests

```bash
python -m unittest discover tests -v
```

That runs everything on SQLite. To run it on Postgres as well (what the live site uses), start a scratch Postgres, for example with Docker, and point `TEST_DATABASE_URL` at it. Never use the live database: the tests wipe it.

```bash
docker run -d --name skillage-pg -e POSTGRES_PASSWORD=test -e POSTGRES_DB=skillage_test -p 55432:5432 postgres:16
set TEST_DATABASE_URL=postgresql://postgres:test@127.0.0.1:55432/skillage_test
python -m unittest discover tests -v
```

The browser tests sign in and click through the main flows (giving and grading an activity, a student's view) in Chromium, on fresh demo data in a throwaway file. They never touch a real database:

```bash
npm install
npx playwright install chromium   # once
npm run build
npm run e2e
```

GitHub runs all of these, plus the frontend build and the request-type check, on every push (`.github/workflows/tests.yml`). Among them, `test_access_*` calls every endpoint as faculty, a mentor, a student and a department head and fails if anyone can see or change a batch, student, task, group or module outside their scope. When you add an endpoint, it is checked automatically.

### Main API endpoints

`POST /api/login` · `GET /api/dashboard` · `GET|POST /api/tasks` · `POST /api/tasks/{id}/submit` · `POST /api/tasks/{id}/evaluate` · `GET /api/leaderboard?scope=skillage|department|batch&id=&mode=` · `GET /api/batches/{id}/groups` (with the team `ranking`) · `GET /api/best` · `GET /api/reports/{mentors|faculty|students|batches|departments}[.csv]` · `GET /api/students/{id}` · `GET|POST /api/events` · `POST /api/timetable/generate` · `GET|POST /api/batches/{id}/module-ratings?month=YYYY-MM` · `GET /api/module-ratings/todo` · `GET /api/module-evaluations?batch_id=&month=&status=&mine=1` · `GET /api/module-catalog?batch_id=&month=&mine=1` · `GET|POST /api/announcements` · `POST /api/assistant/ask`

QR attendance: `POST /api/attendance/sessions` · `GET /api/attendance/sessions/{id}[/live|/csv]` · `POST /api/attendance/sessions/{id}/close` · `POST /api/attendance/sessions/{id}/marks` · `POST /api/attendance/device` · `POST /api/attendance/scan` · `GET /api/me/attendance/sessions` · `GET /api/batches/{id}/attendance/records` · `GET /api/batches/{id}/attendance/register[?format=csv]` · `GET /api/attendance/devices` · `POST /api/students/{id}/reset-device`

Admin: `GET /api/admin/overview` · `GET /api/admin/users?kind=students|staff` · `GET /api/admin/batches` · `POST /api/users` · `PUT /api/users/{id}` · `POST /api/users/{id}/password` · `POST /api/users/import` · `POST|PUT|DELETE /api/batches[/{id}]` · `POST|DELETE /api/batches/{id}/faculty` · `POST|PUT|DELETE /api/departments[/{id}]`

---

## 10. Running at scale (about 1,000 users)

Already built in:

- **Scores are kept per batch.** Database triggers mark a batch as changed when its tasks, submissions, students or settings change, and only that batch is recalculated. On Postgres the results are saved in `batch_scores`, so every server instance shares them. With 1,000 students on Postgres, the first dashboard after an evaluation dropped from ~7.4 s to ~0.3 s.
- **Reports use grouped queries** (the faculty report went from ~1.9 s to ~0.2 s at that size).
- **Database connections are reused** between requests on Postgres.
- **Big lists are searched and paged on the server:** Manage → Students and the student report show 50 per page, and tasks load 100 at a time.
- **Bulk import runs in chunks of 50 with a progress bar,** so a 1,000-row list never hits the hosting time limit.
- **Accounts:**
  - change your own password
  - forced password change at first login and after an admin reset
  - password rules: 8+ characters, letters and numbers
  - forgot password by email (see below)
- **Login protection:** 5 failed attempts lock an account for 15 minutes, and 30 failures lock a network address.
- **Sessions are httpOnly cookies with CSRF protection.** The browser's scripts never see the login token, and every change needs the CSRF header. The database stores only a SHA-256 of each token, so a copy of the database can't be used to sign in. There's also a Content-Security-Policy plus the other security headers.
- **An activity log (Settings) records every change made by staff:** who, what, when and from where.
- **A daily voice-question limit per person** (Settings, default 100).
- **The Claude voice engine has a 22-second budget** for all its steps, inside the 30-second hosting limit; a question that would take longer is answered by the built-in engine instead of failing.
- **Versioned migrations and backups:** see [DEPLOY.md](DEPLOY.md) (`python -m server.migrations --live`, `python -m server.pgbackup --live`).
- **A daily cleanup job** (Vercel Cron) removes expired sessions, old login attempts and used reset links.
- **Installable app (PWA)** with light auto-refresh of the dashboard. The frontend (React + TypeScript, built by Vite) is served straight from Vercel's CDN.

Settings to add in Vercel → Project → Settings → Environment Variables:

| Variable | What it does |
|---|---|
| `RESEND_API_KEY`, `MAIL_FROM` | Turn on "Forgot password?" emails (create a free account at resend.com, verify your domain, and use e.g. `Skillage <no-reply@yourdomain>`) |
| `APP_URL` | The site address used in reset emails, e.g. `https://skillage-assessment-tracker.vercel.app` |
| `CRON_SECRET` | Any long random text. Vercel sends it to the daily cleanup job, so nobody else can trigger it. |
| `ANTHROPIC_API_KEY` | Optional: the Claude engine for free-form voice questions |

Still to decide or do:

1. **Plans:** Vercel Hobby is non-commercial, so real use needs **Vercel Pro**. **Neon Launch** gives an always-on database and 7-day backups.
2. **Error tracking** (e.g. Sentry) and uptime alerts. Until then, errors carry a reference code that is in the Vercel logs.
3. **File uploads** for submissions (e.g. Vercel Blob). Today work is submitted as text or a link.
4. **Tests for the frontend** (e.g. Vitest + Testing Library, Playwright for the main flows). The frontend is React + TypeScript and the backend FastAPI.
5. **Attendance** as a score component, and WhatsApp or email copies of the in-app notifications.
