import { useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { useSession } from "../auth";
import { Badge, EmptyState, Kpi, Loaded, Pager, RoleBadge, StatusBadge, StudentLink } from "../components/ui";
import { api } from "../lib/api";
import { batchTypeText, cls, debounce } from "../lib/format";

// Department of Operations: every department's batches, staff and students. View only.
const TABS: [string, string][] = [
  ["batches", "Batches"],
  ["staff", "Staff"],
  ["students", "Students"],
];

export function DepartmentsPage() {
  const { meta } = useSession();
  const [dept, setDept] = useState(0);
  const [tab, setTab] = useState("batches");
  const bq = useQuery({ queryKey: ["admin-batches"], queryFn: () => api<any[]>("/api/admin/batches") });
  const sq = useQuery({ queryKey: ["admin-staff"], queryFn: () => api<any[]>("/api/admin/users?kind=staff") });
  return (
    <>
      <div className="head">
        <div>
          <h1>Departments</h1>
          <div className="muted">Every department's batches, staff and students. View only.</div>
        </div>
      </div>
      <Loaded q={bq}>
        {(batches) => (
          <Loaded q={sq}>
            {(staff) => {
              const bs = batches.filter((b) => !dept || b.department_id === dept);
              // staff of a department: assigned to it, or teaching / mentoring one of its batches
              const ids = new Set(bs.map((b) => b.id));
              const st = staff.filter(
                (s) => s.active && (!dept || s.department_id === dept || s.teaches.some((t: any) => ids.has(t.batch_id)) || s.mentoring.some((m: any) => ids.has(m.id))),
              );
              return (
                <>
                  <div className="card mb">
                    <div className="filters">
                      <div className="seg">
                        <button className={cls(!dept && "on")} onClick={() => setDept(0)}>
                          All departments
                        </button>
                        {meta.departments.map((d) => (
                          <button key={d.id} className={cls(dept === d.id && "on")} onClick={() => setDept(d.id)}>
                            {d.name}
                          </button>
                        ))}
                      </div>
                    </div>
                  </div>
                  <div className="kpis">
                    <Kpi ic="dashboard" l="Departments" v={dept ? 1 : meta.departments.length} />
                    <Kpi ic="layers" l="Batches" v={bs.length} />
                    <Kpi ic="users" l="Active students" v={bs.reduce((a, b) => a + (b.students || 0), 0)} />
                    <Kpi ic="badge" l="Active staff" v={st.length} />
                  </div>
                  <div className="tabs">
                    {TABS.map(([k, l]) => (
                      <a
                        key={k}
                        href="#"
                        className={cls(tab === k && "active")}
                        onClick={(e) => {
                          e.preventDefault();
                          setTab(k);
                        }}
                      >
                        {l}
                      </a>
                    ))}
                  </div>
                  {!!dept && (
                    <div className="mb">
                      <Link to={`/department/${dept}`}>Department overview →</Link>
                      {" · "}
                      <Link to={`/modules/${dept}`}>Modules and who manages them →</Link>
                    </div>
                  )}
                  {tab === "batches" && <BatchTable list={bs} />}
                  {tab === "staff" && <StaffTable list={st} />}
                  {tab === "students" && <StudentTable key={dept} dept={dept} />}
                </>
              );
            }}
          </Loaded>
        )}
      </Loaded>
    </>
  );
}

function BatchTable({ list }: { list: any[] }) {
  return (
    <div className="card">
      {list.length ? (
        <div className="tablewrap">
          <table>
            <thead>
              <tr>
                <th>Batch</th>
                <th>Department</th>
                <th>Type</th>
                <th>Mentor</th>
                <th>Subjects &amp; teachers</th>
                <th className="num">Students</th>
                <th className="num">Tasks</th>
              </tr>
            </thead>
            <tbody>
              {list.map((b) => (
                <tr key={b.id}>
                  <td>
                    <Link to={`/batch/${b.id}`}>
                      <b>{b.name}</b>
                    </Link>{" "}
                    <Badge s={b.mode} />
                  </td>
                  <td>{b.department_name}</td>
                  <td>{batchTypeText(b.class_days, b.timing)}</td>
                  <td>{b.mentor_name || <span className="muted">No mentor</span>}</td>
                  <td className="small">
                    {b.subjects.map((x: any) => (
                      <div key={x.subject}>
                        {x.subject}: {x.teachers.map((t: any) => t.faculty_name).join(", ") || <span className="muted">no teacher</span>}
                      </div>
                    ))}
                  </td>
                  <td className="num">{b.students}</td>
                  <td className="num">{b.tasks}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <EmptyState msg="No batches here yet." ic="layers" />
      )}
    </div>
  );
}

function StaffTable({ list }: { list: any[] }) {
  return (
    <div className="card">
      {list.length ? (
        <div className="tablewrap">
          <table>
            <thead>
              <tr>
                <th>Name</th>
                <th>Role</th>
                <th>Department</th>
                <th>Teaches</th>
                <th>Mentors</th>
                <th>Contact</th>
              </tr>
            </thead>
            <tbody>
              {list.map((s) => (
                <tr key={s.id}>
                  <td>
                    <b>{s.name}</b>
                  </td>
                  <td>
                    <RoleBadge r={s.role} />
                  </td>
                  <td>{s.department_name || "–"}</td>
                  <td className="small">
                    {[...s.teaches.map((t: any) => `${t.batch_name} · ${t.subject}`), ...(s.modules || []).map((m: any) => `Module: ${m.name}`)].join(", ") || "–"}
                  </td>
                  <td className="small">{s.mentoring.map((m: any) => m.name).join(", ") || "–"}</td>
                  <td className="small">
                    {s.email}
                    {s.phone ? " · " + s.phone : ""}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <EmptyState msg="No staff here yet." ic="users" />
      )}
    </div>
  );
}

function StudentTable({ dept }: { dept: number }) {
  const [text, setText] = useState("");
  const [page, setPage] = useState(1);
  const [apply] = useState(() =>
    debounce((v: string) => {
      setPage(1);
      setText(v);
    }, 300),
  );
  const qs = new URLSearchParams({ kind: "students", page: String(page) });
  if (dept) qs.set("department_id", String(dept));
  if (text.trim()) qs.set("q", text.trim());
  const q = useQuery({
    queryKey: ["ops-students", dept, page, text],
    queryFn: () => api<any>("/api/admin/users?" + qs),
    placeholderData: keepPreviousData,
  });
  return (
    <div className="card">
      <div className="filters mb">
        <input type="search" placeholder="Search name, email or roll no" style={{ maxWidth: 280 }} onChange={(e) => apply(e.target.value)} />
      </div>
      <Loaded q={q}>
        {(d) => (
          <>
            <div className="tablewrap">
              <table>
                <thead>
                  <tr>
                    <th>Roll no</th>
                    <th>Student</th>
                    <th>Batch</th>
                    <th>Department</th>
                    <th>Email</th>
                    <th>Phone</th>
                    <th>Status</th>
                  </tr>
                </thead>
                <tbody>
                  {d.items.length ? (
                    d.items.map((s: any) => (
                      <tr key={s.id}>
                        <td>{s.roll_no}</td>
                        <td>
                          <StudentLink id={s.id}>{s.name}</StudentLink>
                        </td>
                        <td>{s.batch_name}</td>
                        <td>{s.department_name}</td>
                        <td>{s.email}</td>
                        <td>{s.phone || "–"}</td>
                        <td>
                          <StatusBadge a={s.active} />
                        </td>
                      </tr>
                    ))
                  ) : (
                    <tr>
                      <td colSpan={7}>
                        <EmptyState msg="No students found." ic="users" />
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
            <Pager total={d.total} page={d.page} per={d.per} what="students" go={setPage} />
          </>
        )}
      </Loaded>
    </div>
  );
}
