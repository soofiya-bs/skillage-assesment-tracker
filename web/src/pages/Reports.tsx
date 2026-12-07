import { ReactNode, useEffect, useMemo, useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { useSession } from "../auth";
import { Icon } from "../components/Icon";
import { Badge, EmptyState, Loaded, Pager, PrintButton, StudentLink, Trend } from "../components/ui";
import { api } from "../lib/api";
import { cls, debounce, fmtDate, fmtDT, label, num, pct } from "../lib/format";
import { BatchOptions } from "./manageModals";

type Col = [title: string, cell: (r: any) => ReactNode, numeric?: 1];
type Def = { title: string; desc: string; filter?: boolean; cols: Col[] };

const lines = (items: ReactNode[]) =>
  items.map((x, i) => (
    <span key={i}>
      {i > 0 && <br />}
      {x}
    </span>
  ));
const studentLinks = (list: any[]) => (list.length ? lines(list.map((s) => <StudentLink id={s.id}>{s.name}</StudentLink>)) : "–");

const REPORT_DEFS: Record<string, Def> = {
  mentors: {
    title: "Mentor report",
    desc: "Activities conducted in each mentor's batches and how those batches are doing.",
    cols: [
      ["Mentor", (r) => (<><b>{r.name}</b><div className="small muted">{r.email}</div></>)],
      ["Batches", (r) => lines(r.batches.map((b: any) => (<>{b.name} <Badge s={b.mode} /></>)))],
      ["Students", (r) => r.students, 1],
      ["Activities", (r) => <b>{r.activities_total}</b>, 1],
      ["Assign. / Class", (r) => `${r.assignments} / ${r.class_activities}`, 1],
      ["Last 30 d", (r) => r.last_30_days, 1],
      ["Per week", (r) => num(r.activities_per_week, 1), 1],
      ["Conducted personally", (r) => r.conducted_personally, 1],
      ["Avg score", (r) => num(r.avg_student_score), 1],
      ["Submission rate", (r) => pct(r.submission_rate), 1],
      ["At risk", (r) => r.at_risk, 1],
      ["Pending eval.", (r) => r.pending_evaluations, 1],
      ["Status", (r) => <Badge s={r.status} />],
    ],
  },
  faculty: {
    title: "Faculty report",
    desc: "Activities each faculty member has given across batches, and how quickly they evaluate.",
    cols: [
      ["Faculty", (r) => (<><b>{r.name}</b><div className="small muted">{r.subjects.join(", ") || label(r.role)}</div></>)],
      ["Activities", (r) => <b>{r.activities_total}</b>, 1],
      ["Assign. / Class", (r) => `${r.assignments} / ${r.class_activities}`, 1],
      ["Last 30 d", (r) => r.last_30_days, 1],
      ["Per week", (r) => num(r.activities_per_week, 1), 1],
      ["Across batches", (r) => lines(r.per_batch.map((b: any) => `${b.batch}: ${b.activities}`))],
      ["Evaluated", (r) => r.evaluations_done, 1],
      ["Pending", (r) => (r.pending_evaluations ? <b style={{ color: "var(--warn)" }}>{r.pending_evaluations}</b> : 0), 1],
      ["Turnaround (h)", (r) => num(r.avg_turnaround_hours, 0), 1],
      ["Avg score given", (r) => pct(r.avg_score_given), 1],
      ["Last activity", (r) => fmtDate(r.last_activity)],
    ],
  },
  students: {
    title: "Student report",
    desc: "Every student's live score, components and ranks.",
    filter: true,
    cols: [
      ["Student", (r) => (<><StudentLink id={r.id}>{r.name}</StudentLink><div className="small muted">{r.roll_no}</div></>)],
      ["Batch", (r) => (<>{r.batch_name} <Badge s={r.mode} /></>)],
      ["Score", (r) => <b>{num(r.composite)}</b>, 1],
      ["Activity hour", (r) => pct(r.activity_hour_pct), 1],
      ["Modules", (r) => pct(r.module_pct), 1],
      ["Attendance", (r) => pct(r.attendance_pct), 1],
      ["Assign.", (r) => pct(r.assignment_pct), 1],
      ["Class act.", (r) => pct(r.class_activity_pct), 1],
      ["On time", (r) => pct(r.timeliness_pct), 1],
      ["Completion", (r) => pct(r.completion_pct), 1],
      ["Missed", (r) => r.missed, 1],
      ["Batch rank", (r) => r.batch_rank ?? "–", 1],
      ["Dept rank", (r) => r.department_rank ?? "–", 1],
      ["{institute} rank", (r) => r.overall_rank ?? "–", 1],
      ["Trend", (r) => <Trend t={r.trend} />, 1],
      ["Band", (r) => <Badge s={r.band} />],
    ],
  },
  batches: {
    title: "Batch report",
    desc: "Each batch's performance, activity volume and risk.",
    cols: [
      ["Batch", (r) => (<><b>{r.name}</b> <Badge s={r.mode} /><div className="small muted">{r.department_name} · mentor {r.mentor_name || "–"}</div></>)],
      ["Students", (r) => r.students, 1],
      ["Avg score", (r) => <b>{num(r.avg_score)}</b>, 1],
      ["Modules / Activity hour / Attendance", (r) => `${pct(r.avg_modules)} / ${pct(r.avg_activity_hour)} / ${pct(r.avg_attendance)}`, 1],
      ["Assign. / Class", (r) => `${pct(r.avg_assignment)} / ${pct(r.avg_class_activity)}`, 1],
      ["Activities", (r) => r.activities_total, 1],
      ["Per week", (r) => num(r.activities_per_week, 1), 1],
      ["Submission rate", (r) => pct(r.submission_rate), 1],
      ["Pending eval.", (r) => r.pending_evaluations, 1],
      ["Excellent", (r) => r.excellent, 1],
      ["At risk", (r) => (r.at_risk ? <b style={{ color: "var(--danger)" }}>{r.at_risk}</b> : 0), 1],
      ["Top 3", (r) => studentLinks(r.top_students)],
    ],
  },
  departments: {
    title: "Department report",
    desc: "Department health, online vs offline comparison, and best students.",
    cols: [
      ["Department", (r) => <b>{r.name}</b>],
      ["Batches (on / off)", (r) => `${r.batches} (${r.online_batches} / ${r.offline_batches})`, 1],
      ["Students", (r) => r.students, 1],
      ["Faculty", (r) => r.faculty, 1],
      ["Avg score", (r) => <b>{num(r.avg_score)}</b>, 1],
      ["Online avg", (r) => num(r.online_avg), 1],
      ["Offline avg", (r) => num(r.offline_avg), 1],
      ["Activities", (r) => r.activities_total, 1],
      ["Last 30 d", (r) => r.last_30_days, 1],
      ["Pending eval.", (r) => r.pending_evaluations, 1],
      ["At risk", (r) => r.at_risk, 1],
      ["Best batch", (r) => r.best_batch || "–"],
      ["Top students", (r) => studentLinks(r.top_students.slice(0, 3))],
    ],
  },
};

export function Reports() {
  const { user, meta, institute } = useSession();
  const params = useParams();
  const [qs, setQs] = useSearchParams();
  const kinds = Object.keys(REPORT_DEFS).filter((k) => (meta.report_kinds || Object.keys(REPORT_DEFS)).includes(k));
  const kind = params.kind && kinds.includes(params.kind) ? params.kind : kinds[0];
  const def = REPORT_DEFS[kind];
  const own = !["admin", "academic_head", "dept_head", "operations"].includes(user.role);
  const scopeNote = !own
    ? ""
    : ({
        faculty: "Your own activity and evaluation record.",
        mentors: "Your own mentoring record.",
        batches: "The batches you mentor.",
        students: user.role === "mentor" ? "Students in the batches you mentor and the batches you teach." : "Students in the batches you teach.",
      } as Record<string, string>)[kind] || "";
  const bid = qs.get("batch_id") || "",
    rq = qs.get("q") || "",
    rpage = Math.max(1, +(qs.get("page") || 1) || 1);
  const rp = new URLSearchParams();
  if (bid && def.filter) rp.set("batch_id", bid);
  if (kind === "students") {
    rp.set("page", String(rpage));
    rp.set("per", "50");
    if (rq) rp.set("q", rq);
  }
  const url = `/api/reports/${kind}${rp.toString() ? "?" + rp : ""}`;
  const q = useQuery({ queryKey: ["report", url], queryFn: () => api(url), placeholderData: keepPreviousData });
  const go = (o: Record<string, string>) => {
    const n = new URLSearchParams({ ...(bid ? { batch_id: bid } : {}), ...(rq ? { q: rq } : {}), ...o });
    [...n.keys()].forEach((k) => !n.get(k) && n.delete(k));
    setQs(n);
  };
  // the search box keeps its own text; the URL (and the request) follows half a second later
  const [text, setText] = useState(rq);
  useEffect(() => {
    setText(rq);
  }, [rq]);
  const pushSearch = useMemo(() => debounce((v: string) => go({ q: v.trim(), page: "" }), 500), [bid, kind]); // eslint-disable-line
  const tabLabel = (k: string) =>
    own && (k === "faculty" || k === "mentors") ? "My " + REPORT_DEFS[k].title.replace(" report", "").toLowerCase() + " report" : REPORT_DEFS[k].title.replace(" report", "");
  return (
    <Loaded q={q}>
      {(r: any) => (
        <>
          <div className="head">
            <div>
              <h1>Reports</h1>
              <div className="muted">
                <span className="live-dot" />
                Always current, nothing to generate · as of {fmtDT(r.generated_at)}
              </div>
            </div>
            <div className="row noprint">
              <a className="btn" href={`/api/reports/${kind}.csv${bid && def.filter ? "?batch_id=" + bid : ""}`}>
                <Icon n="download" />
                Excel / CSV
              </a>
              <PrintButton />
            </div>
          </div>
          <div className="tabs noprint">
            {kinds.map((k) => (
              <Link key={k} to={`/reports/${k}`} className={cls(k === kind && "active")}>
                {tabLabel(k)}
              </Link>
            ))}
          </div>
          <div className="card">
            <div className="row mb">
              <div>
                <h2 style={{ margin: "0 0 2px" }}>{def.title}</h2>
                <div className="small muted">
                  {scopeNote && (
                    <>
                      <b>{scopeNote}</b>{" "}
                    </>
                  )}
                  {def.desc}
                </div>
              </div>
              <span className="spacer" />
              {kind === "students" && (
                <input
                  type="search"
                  className="noprint"
                  placeholder="Search name or roll number"
                  style={{ width: "auto", minWidth: 220 }}
                  value={text}
                  onChange={(e) => {
                    setText(e.target.value);
                    pushSearch(e.target.value);
                  }}
                />
              )}
              {def.filter && (
                <select style={{ width: "auto", minWidth: 200 }} className="noprint" value={bid} onChange={(e) => go({ batch_id: e.target.value, page: "" })}>
                  <BatchOptions meta={meta} all />
                </select>
              )}
            </div>
            <div className="tablewrap">
              <table>
                <thead>
                  <tr>
                    {def.cols.map((c) => (
                      <th key={c[0]} className={c[2] ? "num" : ""}>
                        {c[0].replace("{institute}", institute)}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {r.rows.length ? (
                    r.rows.map((row: any, i: number) => (
                      <tr key={row.id ?? i}>
                        {def.cols.map((c) => (
                          <td key={c[0]} className={c[2] ? "num" : ""}>
                            {c[1](row)}
                          </td>
                        ))}
                      </tr>
                    ))
                  ) : (
                    <tr>
                      <td colSpan={def.cols.length}>
                        <EmptyState msg={rq ? "No students match." : "No data in your scope yet."} ic="chart" />
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
            {r.total !== undefined && (
              <div className="noprint">
                <Pager total={r.total} page={r.page} per={r.per} what="students" go={(p) => go({ page: String(p) })} />
              </div>
            )}
          </div>
        </>
      )}
    </Loaded>
  );
}
