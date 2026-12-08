import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useParams } from "react-router-dom";
import { Icon } from "../components/Icon";
import { BackButton, Badge, Bar, EmptyState, Kpi, Loaded, StudentLink, Trend } from "../components/ui";
import { api } from "../lib/api";
import { batchTypeText, fmtDate, fmtDT, monthLabel, num, pct } from "../lib/format";
import { pctCls, StatusBadge } from "./ModuleRatings";

// Department overview (mentors, faculty, batches) and the overview report of one batch.

const BANDS: [string, string][] = [
  ["excellent", "Excellent"],
  ["good", "Good"],
  ["average", "Average"],
  ["at_risk", "At risk"],
  ["no_data", "No data yet"],
];

function PeopleTable({ list, kind }: { list: any[]; kind: "mentors" | "faculty" }) {
  if (!list.length) return <EmptyState msg={kind === "mentors" ? "No mentors in this department yet." : "No faculty in this department yet."} ic="users" />;
  return (
    <div className="tablewrap">
      <table>
        <thead>
          <tr>
            <th>Name</th>
            {kind === "mentors" && <th>Mentors</th>}
            <th>Teaches</th>
            <th>Modules</th>
            <th>Contact</th>
          </tr>
        </thead>
        <tbody>
          {list.map((s) => (
            <tr key={s.id}>
              <td>
                <b>{s.name}</b>
                {kind === "mentors" && s.role === "faculty" && <div className="small muted">Faculty, also a mentor</div>}
              </td>
              {kind === "mentors" && (
                <td>
                  {s.mentoring.length
                    ? s.mentoring.map((b: any, i: number) => (
                        <span key={b.id}>
                          {i > 0 && ", "}
                          <Link to={`/batch/${b.id}`}>{b.name}</Link>
                        </span>
                      ))
                    : <span className="muted">No batch yet</span>}
                </td>
              )}
              <td className="small">{s.teaches.map((t: any) => `${t.batch_name} · ${t.subject}`).join(", ") || "–"}</td>
              <td className="small">{s.modules.join(", ") || "–"}</td>
              <td className="small">
                <a href={"mailto:" + s.email}>{s.email}</a>
                {s.phone && (
                  <>
                    {" · "}
                    <a href={"tel:" + s.phone}>{s.phone}</a>
                  </>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function DepartmentOverviewPage() {
  const { id } = useParams();
  const q = useQuery({ queryKey: ["dept-overview", id], queryFn: () => api<any>(`/api/departments/${id}/overview`) });
  return (
    <Loaded q={q}>
      {(r) => {
        const bs: any[] = r.batches;
        const students = bs.reduce((a, b) => a + b.students, 0);
        const scored = bs.filter((b) => b.avg_score !== null && b.avg_score !== undefined);
        const avg = scored.length ? scored.reduce((a, b) => a + b.avg_score * b.students, 0) / Math.max(1, scored.reduce((a, b) => a + b.students, 0)) : null;
        return (
          <>
            <div className="head">
              <div>
                <h1>{r.department.name}</h1>
                <div className="muted">
                  {r.heads.length ? "Head: " + r.heads.map((h: any) => h.name).join(", ") : "No department head yet"} ·{" "}
                  <Link to={`/modules/${r.department.id}`}>{r.modules.length ? `${r.modules.length} modules` : "No modules yet"}</Link>
                </div>
              </div>
            </div>
            <div className="kpis">
              <Kpi ic="layers" l="Batches" v={bs.length} />
              <Kpi ic="users" l="Students" v={students} />
              <Kpi ic="gauge" l="Average score" v={num(avg)} />
              <Kpi ic="alert" l="Students at risk" v={bs.reduce((a, b) => a + b.at_risk, 0)} alert={bs.some((b) => b.at_risk)} />
              <Kpi ic="tasks" l="Pending evaluations" v={bs.reduce((a, b) => a + b.pending_evaluations, 0)} />
              <Kpi ic="badge" l="Mentors / faculty" v={`${r.mentors.length} / ${r.faculty.length}`} />
            </div>
            <h2 className="sec-h">Batches</h2>
            {bs.length ? (
              <div className="grid g3 mb">
                {bs.map((b) => (
                  <Link key={b.id} to={`/batch/${b.id}`} className="card batch-tile">
                    <div className="card-h">
                      <h2>{b.name}</h2>
                      <Badge s={b.mode} />
                    </div>
                    <div className="small muted">{batchTypeText(b.class_days, b.timing)}</div>
                    <div className="small">Mentor: {b.mentor_name || <span className="warn-text">none</span>}</div>
                    <div className="tile-stats">
                      <div>
                        <b>{b.students}</b>students
                      </div>
                      <div>
                        <b>{num(b.avg_score)}</b>avg score
                      </div>
                      <div>
                        <b className={b.at_risk ? "warn-text" : ""}>{b.at_risk}</b>at risk
                      </div>
                    </div>
                    <Bar v={b.avg_score} />
                    <div className="small" style={{ marginTop: 8 }}>
                      Open batch report <Icon n="right" />
                    </div>
                  </Link>
                ))}
              </div>
            ) : (
              <div className="card mb">
                <EmptyState msg="No batches in this department yet." ic="layers" />
              </div>
            )}
            <div className="card mb">
              <div className="card-h">
                <h2>
                  <Icon n="spark" />
                  Mentors ({r.mentors.length})
                </h2>
              </div>
              <PeopleTable list={r.mentors} kind="mentors" />
            </div>
            <div className="card">
              <div className="card-h">
                <h2>
                  <Icon n="users" />
                  Faculty ({r.faculty.length})
                </h2>
              </div>
              <PeopleTable list={r.faculty} kind="faculty" />
            </div>
          </>
        );
      }}
    </Loaded>
  );
}

export function BatchOverviewPage() {
  const { id } = useParams();
  const [text, setText] = useState("");
  const q = useQuery({ queryKey: ["batch-overview", id], queryFn: () => api<any>(`/api/batches/${id}/overview`) });
  return (
    <Loaded q={q}>
      {(r) => {
        const b = r.batch;
        const total = r.students.length || 1;
        const ql = text.trim().toLowerCase();
        const studs = r.students
          .filter((s: any) => !ql || (s.name + " " + s.roll_no).toLowerCase().includes(ql))
          .sort((x: any, y: any) => (y.composite ?? -1) - (x.composite ?? -1));
        const bySubject: Record<string, string[]> = {};
        r.teachers.forEach((t: any) => (bySubject[t.subject] = [...(bySubject[t.subject] || []), t.name]));
        return (
          <>
            <BackButton />
            <div className="head">
              <div>
                <h1>
                  {b.name} <Badge s={b.mode} />
                </h1>
                <div className="muted">
                  {b.department_name} · {batchTypeText(b.class_days, b.timing)} · Mentor: {r.mentor ? r.mentor.name : "none"}
                  {b.start_date ? ` · ${fmtDate(b.start_date)}${b.end_date ? " – " + fmtDate(b.end_date) : ""}` : ""}
                </div>
              </div>
              <div className="row">
                {r.can_see_department && (
                  <Link className="btn" to={`/department/${b.department_id}`}>
                    Department overview
                  </Link>
                )}
                <Link className="btn" to={`/batch/${b.id}/groups`}>
                  <Icon n="users" />
                  Groups
                </Link>
                <a className="btn" href={`/api/reports/students.csv?batch_id=${b.id}`}>
                  <Icon n="download" />
                  Students CSV
                </a>
              </div>
            </div>
            <div className="kpis">
              <Kpi ic="users" l="Students" v={b.students} />
              <Kpi ic="gauge" l="Average score" v={num(b.avg_score)} />
              <Kpi ic="alert" l="At risk" v={b.at_risk} alert={b.at_risk > 0} />
              <Kpi ic="check" l="Submission rate" v={pct(b.submission_rate)} />
              <Kpi ic="activity" l="Activities (30 days)" v={<>{b.last_30_days} <span className="small muted">/ {b.activities_total}</span></>} />
              <Kpi ic="tasks" l="Pending evaluations" v={b.pending_evaluations} alert={b.pending_evaluations > 0} />
            </div>
            <div className="grid g3 mb">
              <div className="card">
                <h3>Score bands</h3>
                <div className="band-bar" aria-label="Students by score band">
                  {BANDS.map(([k]) => r.bands[k] > 0 && <i key={k} className={"b-" + k} style={{ width: (100 * r.bands[k]) / total + "%" }} title={`${r.bands[k]} ${k}`} />)}
                </div>
                {BANDS.map(([k, l]) => (
                  <div className="list-row" key={k}>
                    <Badge s={k} txt={l} />
                    <span className="spacer" />
                    <b>{r.bands[k]}</b>
                  </div>
                ))}
                <div className="small muted" style={{ marginTop: 6 }}>
                  Modules avg {pct(b.avg_modules)} · activity hour avg {pct(b.avg_activity_hour)} · attendance avg {pct(b.avg_attendance)}
                  <br />
                  Assignments avg {pct(b.avg_assignment)} · class activities avg {pct(b.avg_class_activity)}
                </div>
              </div>
              <div className="card">
                <h3>Top students</h3>
                {b.top_students.length ? (
                  b.top_students.map((s: any) => (
                    <div className="list-row" key={s.id}>
                      <b>#{s.position}</b>
                      <StudentLink id={s.id}>{s.name}</StudentLink>
                      <span className="spacer" />
                      {num(s.composite)}
                    </div>
                  ))
                ) : (
                  <div className="small muted">Not enough graded work yet.</div>
                )}
                <h3 style={{ marginTop: 12 }}>Needs attention</h3>
                {b.at_risk_students.length ? (
                  b.at_risk_students.map((s: any) => (
                    <div className="list-row" key={s.id}>
                      <StudentLink id={s.id}>{s.name}</StudentLink>
                      <span className="spacer" />
                      <span className="warn-text">{num(s.composite)}</span>
                    </div>
                  ))
                ) : (
                  <div className="small muted">Nobody is at risk.</div>
                )}
              </div>
              <div className="card">
                <h3>Teachers</h3>
                {r.subjects.length ? (
                  r.subjects.map((x: string) => (
                    <div className="list-row" key={x}>
                      <div className="grow">
                        <b>{x}</b>
                        <div className="small muted">{(bySubject[x] || []).join(", ") || <span className="warn-text">No teacher</span>}</div>
                      </div>
                    </div>
                  ))
                ) : (
                  <div className="small muted">No subjects yet.</div>
                )}
                {r.mentor && (
                  <div className="small" style={{ marginTop: 8 }}>
                    Mentor: <b>{r.mentor.name}</b> · <a href={"mailto:" + r.mentor.email}>{r.mentor.email}</a>
                  </div>
                )}
              </div>
            </div>
            <div className="card mb">
              <div className="card-h">
                <h2>
                  <Icon n="cap" />
                  Modules covered and their evaluation
                </h2>
                <span className="spacer" />
                <Link to={`/tasks?category=modules&batch_id=${b.id}`}>Module evaluations →</Link>
              </div>
              {r.modules_covered.length ? (
                r.modules_covered.map((m: any) => (
                  <div key={m.month} className="mb">
                    <h3>{monthLabel(m.month)}</h3>
                    <div className="tablewrap">
                      <table>
                        <thead>
                          <tr>
                            <th>Module</th>
                            <th>Taught by</th>
                            <th className="num">Classes</th>
                            <th>Dates</th>
                            <th>Evaluation</th>
                            <th className="num">Evaluated</th>
                            <th className="num">Average</th>
                          </tr>
                        </thead>
                        <tbody>
                          {m.modules.map((x: any) => (
                            <tr key={x.subject}>
                              <td>
                                <b>{x.subject}</b>
                              </td>
                              <td>{x.faculty.map((f: any) => f.name).join(", ") || "–"}</td>
                              <td className="num">{x.sessions}</td>
                              <td className="small">{x.first === x.last ? fmtDate(x.first) : `${fmtDate(x.first)} – ${fmtDate(x.last)}`}</td>
                              <td>
                                <StatusBadge status={x.status} due={x.due} />
                                {x.activity_on && <div className="small muted">with activity submission</div>}
                              </td>
                              <td className={x.rated < x.students ? "num warn-text" : "num"}>
                                {x.rated}/{x.students}
                                {x.late > 0 && <div className="small muted">{x.late} late</div>}
                              </td>
                              <td className={"num " + pctCls(x.avg_pct)}>{x.avg_pct == null ? "–" : x.avg_pct + "%"}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                ))
              ) : (
                <EmptyState msg="No classes tied to a module in the last three months. Pick the module when booking a class, or use the timetable generator." ic="cap" />
              )}
            </div>
            <div className="card mb">
              <div className="card-h">
                <h2>
                  <Icon n="tasks" />
                  Recent activities
                </h2>
                <span className="spacer" />
                <Link to={`/tasks?batch_id=${b.id}`}>All activities →</Link>
              </div>
              {r.tasks.length ? (
                <div className="tablewrap">
                  <table>
                    <thead>
                      <tr>
                        <th>Activity</th>
                        <th>Type</th>
                        <th>By</th>
                        <th>Given</th>
                        <th className="num">Evaluated</th>
                        <th className="num">Average</th>
                      </tr>
                    </thead>
                    <tbody>
                      {r.tasks.map((t: any) => (
                        <tr key={t.id}>
                          <td>
                            <Link to={`/task/${t.id}`}>{t.title}</Link>
                            {t.due_date && <div className="small muted">due {fmtDT(t.due_date)}</div>}
                          </td>
                          <td>
                            <Badge s={t.kind} />
                          </td>
                          <td>{t.created_by_name}</td>
                          <td>{fmtDate(t.assigned_on)}</td>
                          <td className="num">
                            {t.evaluated}/{t.kind === "assignment" ? t.submitted : b.students}
                          </td>
                          <td className="num">{pct(t.avg_pct)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <EmptyState msg="No activities yet." ic="tasks" />
              )}
            </div>
            <div className="card mb">
              <div className="card-h">
                <h2>
                  <Icon n="users" />
                  Students ({r.students.length})
                </h2>
                <span className="spacer" />
                <input type="search" placeholder="Search name or roll no" style={{ maxWidth: 240 }} value={text} onChange={(e) => setText(e.target.value)} />
              </div>
              <div className="tablewrap">
                <table>
                  <thead>
                    <tr>
                      <th className="num">Rank</th>
                      <th>Student</th>
                      <th className="num">Score</th>
                      <th>Band</th>
                      <th className="num" title="Assignments, class activities and timeliness">Activity hour</th>
                      <th className="num" title="Average of the student's module evaluations">Modules</th>
                      <th className="num" title="Days present or late out of the days marked">Attendance</th>
                      <th className="num">Assignments</th>
                      <th className="num">Class activities</th>
                      <th className="num">Completion</th>
                      <th className="num">Missed</th>
                      <th className="num">Trend</th>
                    </tr>
                  </thead>
                  <tbody>
                    {studs.length ? (
                      studs.map((s: any) => (
                        <tr key={s.id}>
                          <td className="num">{s.eligible && s.batch_rank ? "#" + s.batch_rank : "–"}</td>
                          <td>
                            <StudentLink id={s.id}>{s.name}</StudentLink>
                            <div className="small muted">{s.roll_no}</div>
                          </td>
                          <td className="num">
                            <b>{num(s.composite)}</b>
                          </td>
                          <td>
                            <Badge s={s.band} txt={(BANDS.find(([k]) => k === s.band) || [])[1]} />
                          </td>
                          <td className="num">{pct(s.activity_hour_pct)}</td>
                          <td className={"num " + pctCls(s.module_pct)} title={s.module_evals ? `${s.module_evals} module evaluation(s)` : undefined}>
                            {pct(s.module_pct)}
                          </td>
                          <td className={"num " + (s.attendance_pct != null && s.attendance_pct < 90 ? "att-low" : "")}>{pct(s.attendance_pct)}</td>
                          <td className="num">{pct(s.assignment_pct)}</td>
                          <td className="num">{pct(s.class_activity_pct)}</td>
                          <td className="num">{pct(s.completion_pct)}</td>
                          <td className="num">{s.missed || 0}</td>
                          <td className="num">
                            <Trend t={s.trend} />
                          </td>
                        </tr>
                      ))
                    ) : (
                      <tr>
                        <td colSpan={11}>
                          <EmptyState msg={r.students.length ? "Nothing matches." : "No students in this batch yet."} ic="users" />
                        </td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </div>
            </div>
            <div className="card">
              <div className="card-h">
                <h2>
                  <Icon n="calendar" />
                  This week's timetable
                </h2>
                <span className="spacer" />
                <Link to={`/schedule?batch_id=${b.id}`}>Full timetable →</Link>
              </div>
              {r.upcoming.length ? (
                r.upcoming.map((e: any) => (
                  <div className="list-row" key={e.id}>
                    <Badge s={e.kind} txt={e.kind === "activity" ? "activity hour" : undefined} />
                    <div className="grow">
                      <b>{e.title}</b>
                      <div className="small muted">
                        {fmtDT(e.start_at)}
                        {e.host_name ? " · " + e.host_name : ""}
                        {e.location ? " · " + e.location : ""}
                      </div>
                    </div>
                  </div>
                ))
              ) : (
                <div className="small muted">Nothing scheduled in the next 7 days.</div>
              )}
            </div>
          </>
        );
      }}
    </Loaded>
  );
}
