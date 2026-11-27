import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { useSession } from "../auth";
import { Badge, EmptyState, Loaded, StatusBadge, StudentLink } from "../components/ui";
import { api } from "../lib/api";
import { batchTypeText, num } from "../lib/format";

// A mentor's batches (also faculty members who mentor one): teachers and the full student list.
const BAND: Record<string, [string, string]> = {
  excellent: ["Excellent", "b-evaluated"],
  good: ["Good", "b-good"],
  average: ["Average", "b-pending"],
  at_risk: ["At risk", "b-missed"],
};

export function MyBatchesPage() {
  const { user } = useSession();
  const q = useQuery({ queryKey: ["my-batches"], queryFn: () => api<any[]>("/api/my-batches") });
  const [text, setText] = useState("");
  const ql = text.trim().toLowerCase();
  return (
    <>
      <div className="head">
        <div>
          <h1>My batches</h1>
          <div className="muted">The batches you mentor, {user.name.split(" ")[0]}: who teaches what, and every student with their contact details and progress.</div>
        </div>
        <input type="search" placeholder="Search name, roll no, email or phone" style={{ maxWidth: 300 }} value={text} onChange={(e) => setText(e.target.value)} />
      </div>
      <Loaded q={q}>
        {(batches) =>
          batches.length ? (
            <>
              {batches.map((b) => {
                const studs = b.students.filter(
                  (s: any) => !ql || (s.name + " " + s.roll_no + " " + (s.email || "") + " " + (s.phone || "")).toLowerCase().includes(ql),
                );
                const active = b.students.filter((s: any) => s.active).length;
                return (
                  <div className="card mb" key={b.id}>
                    <div className="card-h">
                      <h2>
                        <Link to={`/batch/${b.id}`}>{b.name}</Link>
                      </h2>
                      <Badge s={b.mode} />
                      <span className="spacer" />
                      <span className="small muted">
                        {active} active student{active === 1 ? "" : "s"}
                      </span>
                      <Link className="btn sm" to={`/batch/${b.id}/groups`}>
                        Groups
                      </Link>
                      <Link className="btn sm" to={`/batch/${b.id}`}>
                        Batch report
                      </Link>
                    </div>
                    <div className="small muted mb">
                      {b.department_name} · {batchTypeText(b.class_days, b.timing)}
                      {b.teachers.length ? " · " + b.teachers.map((t: any) => `${t.subject}: ${t.name}`).join(", ") : " · no teachers assigned yet"}
                    </div>
                    <div className="tablewrap">
                      <table>
                        <thead>
                          <tr>
                            <th>Roll no</th>
                            <th>Student</th>
                            <th>Email</th>
                            <th>Phone</th>
                            <th className="num">Score</th>
                            <th>Band</th>
                            <th className="num">Rank</th>
                            <th>Status</th>
                          </tr>
                        </thead>
                        <tbody>
                          {studs.length ? (
                            studs.map((s: any) => (
                              <tr key={s.id}>
                                <td>{s.roll_no}</td>
                                <td>
                                  <StudentLink id={s.id}>{s.name}</StudentLink>
                                </td>
                                <td>{s.email ? <a href={"mailto:" + s.email}>{s.email}</a> : "–"}</td>
                                <td>{s.phone ? <a href={"tel:" + s.phone}>{s.phone}</a> : "–"}</td>
                                <td className="num">{s.composite != null ? num(s.composite) : "–"}</td>
                                <td>{s.band && BAND[s.band] ? <span className={"badge " + BAND[s.band][1]}>{BAND[s.band][0]}</span> : <span className="muted">–</span>}</td>
                                <td className="num">{s.eligible && s.batch_rank ? "#" + s.batch_rank : "–"}</td>
                                <td>
                                  <StatusBadge a={s.active} />
                                </td>
                              </tr>
                            ))
                          ) : (
                            <tr>
                              <td colSpan={8}>
                                <EmptyState msg={b.students.length ? "Nothing matches." : "No students in this batch yet."} ic="users" />
                              </td>
                            </tr>
                          )}
                        </tbody>
                      </table>
                    </div>
                  </div>
                );
              })}
            </>
          ) : (
            <div className="card">
              <EmptyState msg="You aren't the mentor of any batch yet. The admin assigns mentors under Manage → Batches." ic="layers" />
            </div>
          )
        }
      </Loaded>
    </>
  );
}
