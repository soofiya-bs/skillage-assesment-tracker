import { useQuery } from "@tanstack/react-query";
import { MyGroupCard } from "./Groups";
import { PendingLeavesCard } from "./Leaves";
import { ModuleRatingsCard, ModuleRatingTodoCard } from "./ModuleRatings";
import { UnreadNotificationsCard } from "./Notifications";
import { Link } from "react-router-dom";
import { useSession } from "../auth";
import { Icon } from "../components/Icon";
import { useModal } from "../components/overlay";
import { Badge, EmptyState, Kpi, Loaded, RoleBadge, StudentLink } from "../components/ui";
import { Champ, Clock, EventsList, LbTable, ProfileCard, Ticker } from "../components/widgets";
import { api } from "../lib/api";
import { batchTypeText, fmtDate, fmtDT, greeting, initials, inr, num, stripTitle } from "../lib/format";
import { BatchModal, DeptModal, ImportModal, MentorModal, QuickActions, StaffModal, StudentModal, TeacherModal } from "./manageModals";
import { RefBadge, ReferCard } from "./Refer";

export function Dashboard() {
  const { user } = useSession();
  // light auto-refresh: every minute while the tab is visible; React only redraws what changed
  const q = useQuery({ queryKey: ["dashboard"], queryFn: () => api("/api/dashboard"), refetchInterval: 60000 });
  return (
    <Loaded q={q}>
      {(d: any) => (user.role === "student" ? <StudentDashboard d={d} /> : user.role === "admin" ? <AdminDashboard d={d} /> : <StaffDashboard d={d} />)}
    </Loaded>
  );
}

function BestRows({ items, mode }: { items: any[]; mode?: boolean }) {
  return (
    <>
      {items.map((x: any, i: number) => (
        <div className="list-row" key={i}>
          <div className="grow">
            {mode ? (
              <>
                {x.batch_name} <Badge s={x.mode} />
              </>
            ) : (
              x.department_name
            )}
          </div>
          {x.student ? (
            <>
              <StudentLink id={x.student.id}>{x.student.name}</StudentLink>
              <b>{num(x.student.score)}</b>
            </>
          ) : (
            <span className="muted">–</span>
          )}
        </div>
      ))}
    </>
  );
}

function StaffDashboard({ d }: { d: any }) {
  const { user, canAsk, institute } = useSession();
  const st = d.stats,
    b = d.best;
  const greet = greeting();
  const fac = user.role === "faculty";
  return (
    <>
      <Ticker list={d.announcements} />
      <div className="head">
        <div>
          {fac ? (
            <>
              <h1>
                {greet}, {user.name}
              </h1>
              <div className="eyebrow" style={{ fontSize: 15 }}>
                It's your space
              </div>
            </>
          ) : (
            <>
              <div className="eyebrow">{greet}</div>
              <h1>{stripTitle(user.name).split(" ")[0]}'s dashboard</h1>
            </>
          )}
          <div className="muted">
            <span className="live-dot" />
            Live data. Reports update the moment a score is entered.
          </div>
        </div>
        <div className="head-actions">
          <Clock />
          {canAsk && (
            <Link className="btn primary" to="/assistant">
              <Icon n="mic" />
              Ask about a student
            </Link>
          )}
        </div>
      </div>
      <div className="kpis">
        <Kpi ic="users" l={fac ? "Students in my batches" : "Students"} v={st.students} />
        <Kpi ic="layers" l={fac ? "My batches" : "Batches"} v={st.batches} />
        <Kpi
          ic="activity"
          l={fac ? "My activities (7 days)" : "Activities (7 days)"}
          v={
            <>
              {st.activities_week} <span className="small muted">/ {st.activities}</span>
            </>
          }
        />
        <Kpi ic="tasks" l={["faculty", "mentor"].includes(user.role) ? "My pending evaluations" : "Pending evaluations"} v={st.pending_evaluations} alert={st.pending_evaluations > 0} />
        <Kpi ic="gauge" l="Average score" v={num(st.avg_score)} />
        <Kpi ic="alert" l="Students at risk" v={st.at_risk} alert={st.at_risk > 0} />
      </div>
      <PendingLeavesCard />
      <ModuleRatingTodoCard />
      <div className="grid g3 mb">
        <Champ title={`Best student · ${institute}`} s={b.skillage} sub={b.skillage && b.skillage.department_name} />
        <Champ title="Best online student" s={b.online} />
        <Champ title="Best offline student" s={b.offline} />
      </div>
      <div className="grid g-21">
        <div className="grid" style={{ alignContent: "start" }}>
          <div className="card">
            <div className="card-h">
              <h2>
                <Icon n="trophy" />
                Top 10 across {institute}
              </h2>
              <span className="spacer" />
              <Link to="/leaderboard">All rankings →</Link>
            </div>
            <LbTable list={d.leaderboard} showDept collapse={3} />
          </div>
          <div className="grid g2">
            <div className="card">
              <div className="card-h">
                <h2>
                  <Icon n="cap" />
                  Best per department
                </h2>
              </div>
              <BestRows items={b.departments} />
            </div>
            <div className="card">
              <div className="card-h">
                <h2>
                  <Icon n="layers" />
                  Best per batch
                </h2>
              </div>
              <BestRows items={b.batches} mode />
            </div>
          </div>
        </div>
        <div className="grid" style={{ alignContent: "start" }}>
          <div>
            <ReferCard />
          </div>
          <div className="card">
            <div className="card-h">
              <h2>
                <Icon n="calendar" />
                Next 7 days activities
              </h2>
              <span className="spacer" />
              <Link to="/schedule">{fac ? "Full timetable" : "Timetable"} →</Link>
            </div>
            {fac && (
              <div className="small muted" style={{ margin: "-6px 0 12px" }}>
                Your classes, plus staff meetings and events
              </div>
            )}
            <EventsList evs={d.upcoming} />
          </div>
        </div>
      </div>
    </>
  );
}

function StudentDashboard({ d }: { d: any }) {
  const { user } = useSession();
  const m = d.me;
  const pending = m.tasks.filter((t: any) => t.status === "pending");
  return (
    <>
      <Ticker list={d.announcements} />
      <div className="head">
        <div>
          <div className="eyebrow">Welcome back</div>
          <h1>Hi {user.name.split(" ")[0]}</h1>
          <div className="muted">
            {m.batch_name} · {m.department_name} · <Badge s={m.mode} />
          </div>
        </div>
        <div className="head-actions">
          <Clock />
        </div>
      </div>
      <div className="grid g-21">
        <div className="grid" style={{ alignContent: "start" }}>
          <UnreadNotificationsCard />
          <ProfileCard m={m} />
          <ModuleRatingsCard r={m.module_ratings} />
          <MyGroupCard />
          <div className="card">
            <div className="card-h">
              <h2>
                <Icon n="tasks" />
                To do
              </h2>
              <span className={"badge " + (pending.length ? "b-pending" : "b-evaluated")}>{pending.length} pending</span>
              <span className="spacer" />
              <Link to="/tasks">All tasks →</Link>
            </div>
            {pending.length ? (
              <div className="tablewrap">
                <table>
                  <tbody>
                    {pending.map((t: any) => (
                      <tr key={t.task_id}>
                        <td>
                          <Link to={`/task/${t.task_id}`}>{t.title}</Link>
                        </td>
                        <td className="muted">due {fmtDT(t.due_date)}</td>
                        <td className="num">
                          <Link className="btn" to={`/task/${t.task_id}`}>
                            Submit
                          </Link>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <EmptyState msg="All caught up. Nice work!" ic="check" />
            )}
          </div>
        </div>
        <div className="grid" style={{ alignContent: "start" }}>
          <div>
            <ReferCard />
          </div>
          <div className="card">
            <div className="card-h">
              <h2>
                <Icon n="calendar" />
                Next 7 days activities
              </h2>
            </div>
            <EventsList evs={d.upcoming} />
          </div>
        </div>
      </div>
    </>
  );
}

// shown to the admin until the institute has departments, batches and students
function GettingStarted({ c, o }: { c: any; o: any }) {
  const { open } = useModal();
  const staffed = o.batches.some((b: any) => b.subjects.some((x: any) => x.teachers.length));
  const steps: [boolean, string, string, () => void][] = [
    [c.departments > 0, "Add a department", "e.g. Digital Marketing, with a short code used in roll numbers", () => open((x) => <DeptModal close={x} />, "sm")],
    [c.batches > 0, "Create a batch", "Online or offline, its class days and the subjects taught", () => open((x) => <BatchModal close={x} />)],
    [c.faculty + c.mentors > 0, "Add staff", "Department heads, mentors and faculty: each gets an email and password to sign in", () => open((x) => <StaffModal close={x} presetRole="faculty" />)],
    [staffed, "Assign teachers to subjects", "Who teaches what in each batch", () => open((x) => <TeacherModal close={x} />, "sm")],
    [c.students > 0, "Add students", "One at a time, or import a list from Excel", () => open((x) => <ImportModal close={x} />)],
  ];
  const next = steps.findIndex((s) => !s[0]);
  return (
    <div className="card mb">
      <div className="card-h">
        <h2>
          <Icon n="spark" />
          Get started
        </h2>
        <span className="badge b-pending">
          {steps.filter((s) => s[0]).length} of {steps.length} done
        </span>
      </div>
      <div className="small muted mb">Set up your institute in this order. Rankings, timetables and reports fill in as teachers start giving tasks.</div>
      {steps.map(([done, t, sub, go], i) => (
        <div className="list-row" key={t}>
          <span className={"badge " + (done ? "b-evaluated" : "")}>{done ? "Done" : i + 1}</span>
          <div className="grow">
            <b>{t}</b>
            <div className="small muted">{sub}</div>
          </div>
          {!done && (
            <button className={"sm" + (i === next ? " primary" : "")} onClick={go}>
              {i === next ? "Start" : "Open"}
            </button>
          )}
        </div>
      ))}
    </div>
  );
}

const FIX: Record<string, string> = { no_mentor: "Assign mentor", no_faculty: "Assign teacher", no_students: "Add student", idle_faculty: "Assign to batch", idle_mentor: "Give a batch" };

function AdminDashboard({ d }: { d: any }) {
  const { user } = useSession();
  const { open } = useModal();
  const oq = useQuery({ queryKey: ["admin-overview"], queryFn: () => api("/api/admin/overview") });
  const rq = useQuery({ queryKey: ["admin-referrals"], queryFn: () => api<any[]>("/api/admin/referrals") });
  const q = { data: oq.data && rq.data ? { o: oq.data, refs: rq.data } : undefined, error: oq.error || rq.error, isLoading: oq.isLoading || rq.isLoading };
  return (
    <Loaded q={q}>
      {({ o, refs }: any) => {
        const c = o.counts;
        const rNew = refs.filter((x: any) => x.status === "new").length,
          rEnrolled = refs.filter((x: any) => x.status === "enrolled").length;
        const rUnpaid = refs.filter((x: any) => x.status === "enrolled" && !x.paid_at).reduce((a: number, x: any) => a + (x.reward || 0), 0);
        const mentor = (batchId?: any, mentorId?: any) => open((close) => <MentorModal close={close} batchId={batchId} mentorId={mentorId} />, "sm");
        const teacher = (batchId?: any, facultyId?: any, subject?: string) =>
          open((close) => <TeacherModal close={close} batchId={batchId} facultyId={facultyId} subject={subject} />, "sm");
        const student = (batchId: any) => open((close) => <StudentModal close={close} presetBatch={batchId} />);
        const fix = (it: any) =>
          ((
          {
            no_mentor: () => mentor(it.batch_id),
            no_faculty: () => teacher(it.batch_id, null, it.subject),
            no_students: () => student(it.batch_id),
            idle_faculty: () => teacher(null, it.user_id),
            idle_mentor: () => mentor(null, it.user_id),
          }) as Record<string, () => void>)[it.kind]?.();
        return (
          <>
            <Ticker list={d.announcements} />
            <div className="head">
              <div>
                <div className="eyebrow">Administration</div>
                <h1>
                  {greeting()}, {user.name}
                </h1>
                <div className="muted">Set up people, batches and who teaches what. Every dashboard, ranking and report is built from this.</div>
              </div>
              <div className="head-actions">
                <Clock />
              </div>
            </div>
            {(!c.departments || !c.batches || !c.students) && <GettingStarted c={c} o={o} />}
            <QuickActions />
            <div className="kpis">
              <Kpi ic="cap" l="Active students" v={c.students} />
              <Kpi ic="users" l="Faculty" v={c.faculty} />
              <Kpi ic="badge" l="Mentors" v={c.mentors} />
              <Kpi ic="layers" l="Batches" v={c.batches} />
              <Kpi ic="dashboard" l="Departments" v={c.departments} />
              <Kpi ic="alert" l="Setup to finish" v={o.issues.length} alert={o.issues.length > 0} />
            </div>
            <div className="grid g-21">
              <div className="card">
                <div className="card-h">
                  <h2>
                    <Icon n="layers" />
                    Batches
                  </h2>
                  <span className="spacer" />
                  <Link to="/manage/batches">Manage batches →</Link>
                </div>
                <div className="tablewrap">
                  <table>
                    <thead>
                      <tr>
                        <th>Batch</th>
                        <th>Mentor</th>
                        <th>Subjects &amp; teachers</th>
                        <th className="num">Students</th>
                        <th></th>
                      </tr>
                    </thead>
                    <tbody>
                      {o.batches.length ? (
                        o.batches.map((b: any) => {
                          const n = b.subjects.length,
                            ok = b.subjects.filter((x: any) => x.teachers.length).length;
                          const edit = () => open((close) => <BatchModal close={close} b={b} />);
                          return (
                            <tr key={b.id}>
                              <td>
                                <b>{b.name}</b> <Badge s={b.mode} />
                                <div className="small muted">
                                  {b.department_name} · {batchTypeText(b.class_days, b.timing)}
                                </div>
                              </td>
                              <td>
                                {b.mentor_name || (
                                  <button className="sm" onClick={() => mentor(b.id)}>
                                    <Icon n="plus" />
                                    Assign
                                  </button>
                                )}
                              </td>
                              <td>
                                {n ? (
                                  <>
                                    <span title={b.subjects.map((x: any) => x.subject + ": " + (x.teachers.map((t: any) => t.faculty_name).join(", ") || "no teacher")).join("\n")}>
                                      {ok}/{n} subjects staffed
                                    </span>
                                    {ok < n && (
                                      <>
                                        {" "}
                                        <button className="sm" onClick={() => teacher(b.id)}>
                                          <Icon n="plus" />
                                          Assign
                                        </button>
                                      </>
                                    )}
                                  </>
                                ) : (
                                  <button className="sm" onClick={edit}>
                                    <Icon n="plus" />
                                    Add subjects
                                  </button>
                                )}
                              </td>
                              <td className="num">
                                {b.students || (
                                  <button className="sm" onClick={() => student(b.id)}>
                                    <Icon n="plus" />
                                    Add
                                  </button>
                                )}
                              </td>
                              <td className="num">
                                <button className="sm ghost" aria-label="Edit batch" onClick={edit}>
                                  Edit
                                </button>
                              </td>
                            </tr>
                          );
                        })
                      ) : (
                        <tr>
                          <td colSpan={5}>
                            <EmptyState msg="No batches yet. Start with Create batch." ic="layers" />
                          </td>
                        </tr>
                      )}
                    </tbody>
                  </table>
                </div>
              </div>
              <div className="grid" style={{ alignContent: "start" }}>
                <div className="card">
                  <div className="card-h">
                    <h2>
                      <Icon n="alert" />
                      Setup to finish
                    </h2>
                    <span className={"badge " + (o.issues.length ? "b-pending" : "b-evaluated")}>{o.issues.length || "All set"}</span>
                  </div>
                  {o.issues.length ? (
                    <>
                      <div className="issues">
                        {o.issues.slice(0, 12).map((x: any, i: number) => (
                          <div className="list-row" key={i}>
                            <div className="grow">{x.text}</div>
                            <button className="sm" onClick={() => fix(x)}>
                              {FIX[x.kind]}
                            </button>
                          </div>
                        ))}
                      </div>
                      {o.issues.length > 12 && <div className="small muted">+ {o.issues.length - 12} more</div>}
                    </>
                  ) : (
                    <EmptyState msg={o.batches.length ? "Every batch has a mentor, teachers and students." : "Nothing to fix yet. Create your first batch to begin."} ic="check" />
                  )}
                </div>
                <div className="card">
                  <div className="card-h">
                    <h2>
                      <Icon n="gift" />
                      Refer &amp; Earn
                    </h2>
                    <span className="spacer" />
                    <Link to="/manage/referrals">All referrals →</Link>
                  </div>
                  <div className="refer-stats light">
                    <div>
                      <b>{rNew}</b>new leads
                    </div>
                    <div>
                      <b>{rEnrolled}</b>enrolled
                    </div>
                    <div>
                      <b>{inr(rUnpaid)}</b>to pay
                    </div>
                  </div>
                  {refs.length ? (
                    refs.slice(0, 3).map((x: any) => (
                      <div className="list-row" key={x.id}>
                        <div className="grow">
                          <b>{x.name}</b>
                          <div className="small muted">
                            by {x.referrer_name} · {fmtDate(x.created_at)}
                          </div>
                        </div>
                        <RefBadge s={x.status} />
                      </div>
                    ))
                  ) : (
                    <div className="small muted">No referrals yet.</div>
                  )}
                </div>
                <div className="card">
                  <div className="card-h">
                    <h2>
                      <Icon n="clock" />
                      Recently added
                    </h2>
                    <span className="spacer" />
                    <Link to="/manage/students">People →</Link>
                  </div>
                  {o.recent.map((u: any) => (
                    <div className="list-row" key={u.id}>
                      <div className="avatar sm">{initials(u.name)}</div>
                      <div className="grow">
                        <b>{u.name}</b>
                        <div className="small muted">{u.batch_name || ""}</div>
                      </div>
                      <RoleBadge r={u.role} />
                    </div>
                  ))}
                </div>
              </div>
            </div>
          </>
        );
      }}
    </Loaded>
  );
}
