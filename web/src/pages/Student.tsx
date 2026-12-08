import { useQuery } from "@tanstack/react-query";
import { useParams } from "react-router-dom";
import { Icon } from "../components/Icon";
import { BackButton, Badge, Loaded, PrintButton } from "../components/ui";
import { EventsList, ProfileCard } from "../components/widgets";
import { api } from "../lib/api";
import { fmtDate, monthLabel, num } from "../lib/format";
import { ModuleEval, ModuleRatingsCard } from "./ModuleRatings";

export function StudentPage() {
  const { id } = useParams();
  const q = useQuery({ queryKey: ["student", id], queryFn: () => api("/api/students/" + id) });
  return (
    <Loaded q={q}>
      {(m: any) => (
        <>
          <div className="head">
            <div>
              <BackButton />
              <h1>{m.name}</h1>
              <div className="muted">
                {m.roll_no} · {m.batch_name} · {m.department_name} <Badge s={m.mode} />
                {m.joined_on && <> · in this batch since {fmtDate(m.joined_on)}</>}
              </div>
              {m.previous_batches?.length > 0 && (
                <div className="muted">
                  Previously:{" "}
                  {m.previous_batches
                    .map((p: { batch_name: string; left_on: string }) => `${p.batch_name} (until ${fmtDate(p.left_on)})`)
                    .join("; ")}
                </div>
              )}
            </div>
            <div className="row noprint">
              <PrintButton />
            </div>
          </div>
          <div className="grid g-21">
            <div className="grid">
              <ProfileCard m={m} />
              <div className="card">
                <div className="card-h">
                  <h2>
                    <Icon n="activity" />
                    All activities
                  </h2>
                  <span className="badge">{m.tasks.length + (m.module_ratings?.items.length || 0)}</span>
                </div>
                <div className="tablewrap">
                  <table>
                    <thead>
                      <tr>
                        <th>Activity</th>
                        <th>Type</th>
                        <th>Given by</th>
                        <th>Date</th>
                        <th>Status</th>
                        <th className="num">Score</th>
                      </tr>
                    </thead>
                    <tbody>
                      {m.tasks.map((t: any, i: number) => (
                        <tr key={t.task_id ?? i}>
                          <td>
                            {t.title}
                            {t.feedback && <div className="small muted">“{t.feedback}”</div>}
                          </td>
                          <td>
                            <Badge s={t.kind} />
                          </td>
                          <td>{t.given_by}</td>
                          <td>{fmtDate(t.assigned_on)}</td>
                          <td>
                            <Badge s={t.status} />
                            {t.kind === "assignment" && !!t.submitted && !t.on_time && (
                              <>
                                {" "}
                                <span className="badge b-missed">late</span>
                              </>
                            )}
                          </td>
                          <td className="num">{t.score !== null ? `${num(t.score)}/${num(t.max_score)}` : "–"}</td>
                        </tr>
                      ))}
                      {(m.module_ratings?.items || []).map((x: ModuleEval) => (
                        <tr key={`me-${x.month}-${x.subject}`}>
                          <td>
                            Module evaluation · {x.subject}
                            <div className="small muted">{monthLabel(x.month)}</div>
                            {x.note && <div className="small muted">“{x.note}”</div>}
                          </td>
                          <td>
                            <span className="badge b-class">Module evaluation</span>
                          </td>
                          <td>{x.rated_by_name}</td>
                          <td>{fmtDate(x.due)}</td>
                          <td>
                            <Badge s="evaluated" />
                            {x.late && (
                              <>
                                {" "}
                                <span className="badge b-missed">late</span>
                              </>
                            )}
                          </td>
                          <td className="num">
                            {x.total}/{x.max}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            </div>
            <div className="grid" style={{ alignContent: "start" }}>
              <div className="card">
                <div className="card-h">
                  <h2>
                    <Icon n="users" />
                    Contact
                  </h2>
                </div>
                <div>{m.email}</div>
                <div>{m.phone || ""}</div>
                {m.mentor && (
                  <>
                    <h3 style={{ marginTop: 14 }}>Mentor</h3>
                    <div>{m.mentor.name}</div>
                    <div className="small muted">
                      {m.mentor.email} · {m.mentor.phone || ""}
                    </div>
                  </>
                )}
              </div>
              <ModuleRatingsCard r={m.module_ratings} />
              <div className="card">
                <div className="card-h">
                  <h2>
                    <Icon n="spark" />
                    Insights
                  </h2>
                </div>
                <div>
                  <b>Strengths:</b> {m.strengths.length ? m.strengths.join(", ") : "–"}
                </div>
                <div style={{ marginTop: 6 }}>
                  <b>Needs support:</b> {m.weaknesses.length ? m.weaknesses.join(", ") : "–"}
                </div>
                <div style={{ marginTop: 6 }}>
                  <b>Batch percentile:</b> {num(m.batch_percentile, 0)}
                </div>
              </div>
              <div className="card">
                <div className="card-h">
                  <h2>
                    <Icon n="calendar" />
                    Upcoming activities
                  </h2>
                </div>
                <EventsList evs={m.upcoming} />
              </div>
            </div>
          </div>
        </>
      )}
    </Loaded>
  );
}
