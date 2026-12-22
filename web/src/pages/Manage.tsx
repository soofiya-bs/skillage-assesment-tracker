import { ReactNode, useMemo, useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { useChanged, useSession } from "../auth";
import { Icon } from "../components/Icon";
import { useModal, useToast } from "../components/overlay";
import { Badge, EmptyState, Loaded, Pager, RoleBadge, StatusBadge, StudentLink } from "../components/ui";
import { api, del } from "../lib/api";
import { batchTypeText, cls, DAYS, daysOf, debounce, fmtDate, initials } from "../lib/format";
import { BatchModal, BatchOptions, DeptModal, DeptOptions, ImportModal, MentorModal, StaffModal, StudentModal, TeacherModal, useAccountActions } from "./manageModals";
import { LeadsBoard } from "./Leads";

const MANAGE_TABS = [
  ["students", "Students"],
  ["staff", "Faculty & staff"],
  ["batches", "Batches"],
  ["departments", "Departments"],
  ["referrals", "Referrals"],
];

function Head({ tab, children }: { tab: string; children?: ReactNode }) {
  return (
    <>
      <div className="head">
        <div>
          <h1>Manage</h1>
          <div className="muted">People, batches and departments. Changes show up on every page straight away.</div>
        </div>
        <div className="row">{children}</div>
      </div>
      <div className="tabs">
        {MANAGE_TABS.map(([k, l]) => (
          <Link key={k} to={`/manage/${k}`} className={cls(k === tab && "active")}>
            {l}
          </Link>
        ))}
      </div>
    </>
  );
}

export function Manage() {
  const { tab: t } = useParams();
  const tab = MANAGE_TABS.some((x) => x[0] === t) ? t! : "students";
  if (tab === "students") return <ManageStudents />;
  if (tab === "staff") return <ManageStaff />;
  if (tab === "batches") return <ManageBatches />;
  if (tab === "referrals") return <ManageReferrals />;
  return <ManageDepartments />;
}

// ------------------------------------------------------------------ students (paged on the server)
function ManageStudents() {
  const { meta } = useSession();
  const { open } = useModal();
  const acts = useAccountActions();
  const [qs] = useSearchParams();
  const [text, setText] = useState(qs.get("q") || "");
  const [search, setSearch] = useState(text);
  const [batch, setBatch] = useState(qs.get("batch_id") || "");
  const [status, setStatus] = useState("1");
  const [page, setPage] = useState(1);
  const pushSearch = useMemo(
    () =>
      debounce((v: string) => {
        setSearch(v);
        setPage(1);
      }),
    [],
  );
  const p = new URLSearchParams({ kind: "students", page: String(page), per: "50", status });
  if (search.trim()) p.set("q", search.trim());
  if (batch) p.set("batch_id", batch);
  const q = useQuery({ queryKey: ["admin-users", p.toString()], queryFn: () => api("/api/admin/users?" + p), placeholderData: keepPreviousData });
  // when each student registered their phone for QR attendance (admin / academic head)
  const devQ = useQuery({ queryKey: ["att-devices"], queryFn: () => api<Record<string, string>>("/api/attendance/devices") });
  const r: any = q.data;
  return (
    <>
      <Head tab="students">
        <button onClick={() => open((c) => <ImportModal close={c} />)}>
          <Icon n="download" />
          Import
        </button>
        <button className="primary" onClick={() => open((c) => <StudentModal close={c} presetBatch={batch} />)}>
          <Icon n="plus" />
          Add student
        </button>
      </Head>
      <div className="card mb">
        <div className="filters">
          <input
            type="search"
            placeholder="Search name, email or roll number"
            style={{ maxWidth: 300 }}
            value={text}
            onChange={(e) => {
              setText(e.target.value);
              pushSearch(e.target.value);
            }}
          />
          <select
            value={batch}
            onChange={(e) => {
              setBatch(e.target.value);
              setPage(1);
            }}
          >
            <BatchOptions meta={meta} all />
          </select>
          <div className="seg">
            {[
              ["1", "Active"],
              ["0", "Inactive"],
              ["", "All"],
            ].map(([k, l]) => (
              <button
                key={k}
                className={cls(status === k && "on")}
                onClick={() => {
                  setStatus(k);
                  setPage(1);
                }}
              >
                {l}
              </button>
            ))}
          </div>
        </div>
      </div>
      <div className="card">
        <div className="tablewrap">
          <table>
            <thead>
              <tr>
                <th>Student</th>
                <th>Roll no.</th>
                <th>Batch</th>
                <th>Phone</th>
                <th>Status</th>
                <th className="num">Actions</th>
              </tr>
            </thead>
            <tbody>
              {q.error && !r ? (
                <tr>
                  <td colSpan={6}>{(q.error as Error).message}</td>
                </tr>
              ) : !r ? (
                <tr>
                  <td colSpan={6}>
                    <div className="skel" style={{ height: 120 }} />
                  </td>
                </tr>
              ) : r.items.length ? (
                r.items.map((s: any) => (
                  <tr key={s.id}>
                    <td>
                      <StudentLink id={s.id}>{s.name}</StudentLink>
                      <div className="small muted">{s.email}</div>
                    </td>
                    <td>{s.roll_no}</td>
                    <td>
                      {s.batch_name} <Badge s={s.mode} />
                    </td>
                    <td>{s.phone || "–"}</td>
                    <td>
                      <StatusBadge a={s.active} />
                    </td>
                    <td className="num">
                      <div className="acts">
                        <button className="sm" onClick={() => open((c) => <StudentModal close={c} st={s} />)}>
                          Edit
                        </button>
                        <button className="sm ghost" title="Reset password" onClick={() => acts.resetPassword(s)}>
                          Password
                        </button>
                        <button
                          className="sm ghost"
                          disabled={!devQ.data?.[String(s.id)]}
                          title={devQ.data?.[String(s.id)] ? `Phone registered for QR attendance on ${fmtDate(devQ.data[String(s.id)])}` : "No phone registered for QR attendance yet"}
                          onClick={() => acts.resetPhone(s)}
                        >
                          Reset phone
                        </button>
                        <button className={cls("sm ghost", s.active && "danger")} onClick={() => acts.toggleActive({ ...s, role: "student" })}>
                          {s.active ? "Deactivate" : "Reactivate"}
                        </button>
                      </div>
                    </td>
                  </tr>
                ))
              ) : (
                <tr>
                  <td colSpan={6}>
                    <EmptyState msg={r.total || text ? "No students match." : "No students yet. Add one or import a list."} ic="cap" />
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
        <div>{r && <Pager total={r.total} page={r.page} per={r.per} what="students" go={setPage} />}</div>
      </div>
    </>
  );
}

// ------------------------------------------------------------------ staff
function ManageStaff() {
  const { user } = useSession();
  const { open } = useModal();
  const acts = useAccountActions();
  const q = useQuery({ queryKey: ["admin-staff"], queryFn: () => api<any[]>("/api/admin/users?kind=staff") });
  const [text, setText] = useState("");
  const [role, setRole] = useState("");
  const [inact, setInact] = useState(false);
  const staff = (p: string) => open((c) => <StaffModal close={c} presetRole={p} />);
  return (
    <>
      <Head tab="staff">
        <button onClick={() => staff("mentor")}>
          <Icon n="plus" />
          Add mentor
        </button>
        <button onClick={() => staff("dept_head")}>
          <Icon n="plus" />
          Add head / admin
        </button>
        <button className="primary" onClick={() => staff("faculty")}>
          <Icon n="plus" />
          Add faculty
        </button>
      </Head>
      <Loaded q={q}>
        {(list) => {
          const ql = text.trim().toLowerCase();
          const rows = list.filter(
            (s) =>
              (inact || s.active) &&
              (!role || (role === "lead" ? ["dept_head", "academic_head", "sales_head", "operations", "admin"].includes(s.role) : role === "mentor" ? s.role === "mentor" || s.mentoring.length > 0 : s.role === role)) &&
              (!ql || (s.name + " " + s.email).toLowerCase().includes(ql)),
          );
          return (
            <>
              <div className="card mb">
                <div className="filters">
                  <input type="search" placeholder="Search name or email" style={{ maxWidth: 280 }} value={text} onChange={(e) => setText(e.target.value)} />
                  <div className="seg">
                    {[
                      ["", "All"],
                      ["faculty", "Faculty"],
                      ["mentor", "Mentors"],
                      ["lead", "Heads & admins"],
                    ].map(([k, l]) => (
                      <button key={k} className={cls(role === k && "on")} onClick={() => setRole(k)}>
                        {l}
                      </button>
                    ))}
                  </div>
                  <label className="check">
                    <input type="checkbox" checked={inact} onChange={(e) => setInact(e.target.checked)} /> Show inactive
                  </label>
                  <span className="spacer" />
                  <span className="small muted">{rows.length} people</span>
                </div>
              </div>
              <div className="card">
                <div className="tablewrap">
                  <table>
                    <thead>
                      <tr>
                        <th>Name</th>
                        <th>Role</th>
                        <th>Department</th>
                        <th>Teaches</th>
                        <th>Mentors</th>
                        <th>Status</th>
                        <th className="num">Actions</th>
                      </tr>
                    </thead>
                    <tbody>
                      {rows.length ? (
                        rows.map((s) => (
                          <tr key={s.id}>
                            <td>
                              <b>{s.name}</b>
                              <div className="small muted">{s.email}</div>
                            </td>
                            <td>
                              <RoleBadge r={s.role} />
                              {s.role === "faculty" && s.mentoring.length > 0 && (
                                <>
                                  {" "}
                                  <RoleBadge r="mentor" />
                                </>
                              )}
                            </td>
                            <td>{(s.department_names?.length ? s.department_names.join(", ") : s.department_name) || "–"}</td>
                            <td>
                              {["faculty", "mentor"].includes(s.role) ? (
                                <div className="tags">
                                  {s.teaches.map((t: any, i: number) => (
                                    <span className="tag" key={i}>
                                      {t.batch_name} · {t.subject}
                                    </span>
                                  ))}
                                  {(s.modules || []).map((m: any) => (
                                    <span className="tag mod-tag" key={"m" + m.id} title={m.department_name + " module"}>
                                      Module: {m.name}
                                    </span>
                                  ))}
                                  <button className="sm ghost" onClick={() => open((c) => <TeacherModal close={c} facultyId={s.id} />, "sm")}>
                                    <Icon n="plus" />
                                  </button>
                                </div>
                              ) : (
                                <span className="muted">–</span>
                              )}
                            </td>
                            <td>
                              {s.role === "mentor" || s.role === "faculty" ? (
                                s.mentoring.map((b: any) => b.name).join(", ") || (
                                  <button className="sm" onClick={() => open((c) => <MentorModal close={c} mentorId={s.id} />, "sm")}>
                                    <Icon n="plus" />
                                    Give a batch
                                  </button>
                                )
                              ) : (
                                <span className="muted">–</span>
                              )}
                            </td>
                            <td>
                              <StatusBadge a={s.active} />
                            </td>
                            <td className="num">
                              <div className="acts">
                                <button className="sm" onClick={() => open((c) => <StaffModal close={c} u={s} />)}>
                                  Edit
                                </button>
                                <button className="sm ghost" onClick={() => acts.resetPassword(s)}>
                                  Password
                                </button>
                                {s.id !== user.id && (
                                  <button className={cls("sm ghost", s.active && "danger")} onClick={() => acts.toggleActive(s)}>
                                    {s.active ? "Deactivate" : "Reactivate"}
                                  </button>
                                )}
                              </div>
                            </td>
                          </tr>
                        ))
                      ) : (
                        <tr>
                          <td colSpan={7}>
                            <EmptyState msg="No one matches." ic="users" />
                          </td>
                        </tr>
                      )}
                    </tbody>
                  </table>
                </div>
              </div>
            </>
          );
        }}
      </Loaded>
    </>
  );
}

// ------------------------------------------------------------------ batches
function ManageBatches() {
  const { meta } = useSession();
  const { open, confirm } = useModal();
  const toast = useToast();
  const changed = useChanged();
  const q = useQuery({ queryKey: ["admin-batches"], queryFn: () => api<any[]>("/api/admin/batches") });
  const [dept, setDept] = useState("");
  const after = async (msg: string) => {
    await changed(true);
    toast(msg);
  };
  return (
    <>
      <Head tab="batches">
        <button onClick={() => open((c) => <MentorModal close={c} />, "sm")}>
          <Icon n="badge" />
          Assign mentor
        </button>
        <button className="primary" onClick={() => open((c) => <BatchModal close={c} />)}>
          <Icon n="plus" />
          Create batch
        </button>
      </Head>
      <Loaded q={q}>
        {(list) => {
          const shown = list.filter((b) => !dept || String(b.department_id) === dept);
          return (
            <>
              <div className="card mb">
                <div className="filters">
                  <select value={dept} onChange={(e) => setDept(e.target.value)}>
                    <DeptOptions meta={meta} blank="All departments" />
                  </select>
                  <span className="spacer" />
                  <span className="small muted">{list.length} batches</span>
                </div>
              </div>
              <div className="bgrid">
                {shown.length ? (
                  shown.map((b) => (
                    <div className="card bcard" key={b.id}>
                      <div className="card-h">
                        <h2>{b.name}</h2>
                        <Badge s={b.mode} />
                        <span className="spacer" />
                        <button className="sm ghost" onClick={() => open((c) => <BatchModal close={c} b={b} />)}>
                          Edit
                        </button>
                      </div>
                      <div className="small muted" style={{ margin: "-8px 0 10px" }}>
                        {b.department_name}
                        {b.start_date ? " · " + fmtDate(b.start_date) + (b.end_date ? " – " + fmtDate(b.end_date) : "") : ""}
                      </div>
                      <div className="small" style={{ margin: "-4px 0 8px" }}>
                        <b>{batchTypeText(b.class_days, b.timing)}</b>
                      </div>
                      <div className="daychips">
                        {DAYS.map((d, i) => (
                          <span key={d} className={daysOf(b.class_days).includes(i) ? "on" : ""}>
                            {d}
                          </span>
                        ))}
                      </div>
                      <div className="bstats">
                        <div>
                          <b>{b.students}</b>students<small>from profiles</small>
                        </div>
                        <div>
                          <b>{b.subjects.length}</b>subjects
                        </div>
                        <div>
                          <b>{b.tasks}</b>tasks
                        </div>
                      </div>
                      <h3>Mentor</h3>
                      <div className="list-row" style={{ paddingTop: 0 }}>
                        {b.mentor_name ? (
                          <>
                            <div className="avatar sm">{initials(b.mentor_name)}</div>
                            <div className="grow">{b.mentor_name}</div>
                            <button className="sm ghost" onClick={() => open((c) => <MentorModal close={c} batchId={b.id} />, "sm")}>
                              Change
                            </button>
                          </>
                        ) : (
                          <>
                            <div className="grow warn-text">No mentor yet</div>
                            <button className="sm primary" onClick={() => open((c) => <MentorModal close={c} batchId={b.id} />, "sm")}>
                              Assign
                            </button>
                          </>
                        )}
                      </div>
                      <h3 style={{ marginTop: 12 }}>Subjects &amp; teachers</h3>
                      {b.subjects.length ? (
                        b.subjects.map((x: any) => (
                          <div className="list-row" key={x.subject}>
                            <div className="grow">
                              <b>{x.subject}</b>
                              {!x.teachers.length && (
                                <>
                                  {" "}
                                  <span className="warn-text small">· no teacher</span>
                                </>
                              )}
                            </div>
                            {x.teachers.map((t: any) => (
                              <span className="tag" key={t.faculty_id}>
                                {t.faculty_name}{" "}
                                <button
                                  className="tag-x"
                                  title={`Remove ${t.faculty_name}`}
                                  aria-label="Remove"
                                  onClick={() =>
                                    confirm("Remove this teacher from the batch?", `${t.subject} in ${b.name}. Their past tasks and scores stay.`, "Remove", async () => {
                                      await del(`/api/batches/${b.id}/faculty?faculty_id=${t.faculty_id}&subject=${encodeURIComponent(t.subject)}`);
                                      after("Teacher removed");
                                    })
                                  }
                                >
                                  <Icon n="x" />
                                </button>
                              </span>
                            ))}
                            {!x.teachers.length && (
                              <button className="sm primary" onClick={() => open((c) => <TeacherModal close={c} batchId={b.id} subject={x.subject} />, "sm")}>
                                Assign
                              </button>
                            )}
                          </div>
                        ))
                      ) : (
                        <div className="small muted mb">No subjects yet. Edit the batch to add them.</div>
                      )}
                      <div className="row" style={{ marginTop: 10 }}>
                        <button className="sm" onClick={() => open((c) => <TeacherModal close={c} batchId={b.id} />, "sm")}>
                          <Icon n="plus" />
                          Teacher
                        </button>
                        <button className="sm" onClick={() => open((c) => <StudentModal close={c} presetBatch={b.id} />)}>
                          <Icon n="plus" />
                          Student
                        </button>
                        <span className="spacer" />
                        {!(b.students || b.tasks) && (
                          <button
                            className="sm ghost danger"
                            onClick={() =>
                              confirm(`Delete ${b.name}?`, "The batch and its timetable entries are removed.", "Delete", async () => {
                                await del("/api/batches/" + b.id);
                                after("Batch deleted");
                              })
                            }
                          >
                            <Icon n="trash" />
                            Delete
                          </button>
                        )}
                      </div>
                    </div>
                  ))
                ) : (
                  <EmptyState msg="No batches yet." ic="layers" />
                )}
              </div>
            </>
          );
        }}
      </Loaded>
    </>
  );
}

// ------------------------------------------------------------------ departments
function ManageDepartments() {
  const { meta } = useSession();
  const { open, confirm } = useModal();
  const toast = useToast();
  const changed = useChanged();
  const sq = useQuery({ queryKey: ["admin-staff"], queryFn: () => api<any[]>("/api/admin/users?kind=staff") });
  const bq = useQuery({ queryKey: ["admin-batches"], queryFn: () => api<any[]>("/api/admin/batches") });
  const q = { data: sq.data && bq.data ? { staff: sq.data, batches: bq.data } : undefined, error: sq.error || bq.error, isLoading: false };
  return (
    <>
      <Head tab="departments">
        <button className="primary" onClick={() => open((c) => <DeptModal close={c} />, "sm")}>
          <Icon n="plus" />
          Add department
        </button>
      </Head>
      <Loaded q={q}>
        {({ staff, batches }) => (
          <div className="card">
            <div className="tablewrap">
              <table>
                <thead>
                  <tr>
                    <th>Department</th>
                    <th>Code</th>
                    <th>Modes</th>
                    <th className="num">Batches</th>
                    <th className="num">Students</th>
                    <th className="num">Staff</th>
                    <th>Head &amp; modules</th>
                    <th className="num">Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {meta.departments.length ? (
                    meta.departments.map((d) => {
                      const bs = batches.filter((b) => b.department_id === d.id),
                        st = staff.filter((s) => s.department_id === d.id && s.active);
                      const heads = st.filter((s) => s.role === "dept_head").map((s) => s.name);
                      return (
                        <tr key={d.id}>
                          <td>
                            <b>{d.name}</b>
                          </td>
                          <td>{d.code}</td>
                          <td>
                            {String(d.modes || "online,offline")
                              .split(",")
                              .map((m) => (
                                <span key={m}>
                                  <Badge s={m} />{" "}
                                </span>
                              ))}
                          </td>
                          <td className="num">{bs.length}</td>
                          <td className="num">{bs.reduce((a, b) => a + b.students, 0)}</td>
                          <td className="num">{st.length}</td>
                          <td>
                            {heads.length ? heads.join(", ") : <span className="warn-text">None</span>}
                            <div className="small">
                              <Link to={`/department/${d.id}`}>Overview</Link>
                              {" · "}
                              <Link to={`/modules/${d.id}`}>{d.subjects?.length ? `${d.subjects.length} modules` : "Add modules"} →</Link>
                            </div>
                          </td>
                          <td className="num">
                            <div className="acts">
                              <button className="sm" onClick={() => open((c) => <DeptModal close={c} d={d} />)}>
                                Edit
                              </button>
                              {!(bs.length || st.length) && (
                                <button
                                  className="sm ghost danger"
                                  onClick={() =>
                                    confirm(`Delete ${d.name}?`, "This department has no batches or staff.", "Delete", async () => {
                                      await del("/api/departments/" + d.id);
                                      await changed(true);
                                      toast("Department deleted");
                                    })
                                  }
                                >
                                  Delete
                                </button>
                              )}
                            </div>
                          </td>
                        </tr>
                      );
                    })
                  ) : (
                    <tr>
                      <td colSpan={7}>
                        <EmptyState msg="No departments yet." ic="dashboard" />
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </Loaded>
    </>
  );
}

// ------------------------------------------------------------------ referrals (leads)
function ManageReferrals() {
  return (
    <>
      <Head tab="referrals" />
      <LeadsBoard />
    </>
  );
}
