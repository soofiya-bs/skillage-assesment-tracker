import { useEffect, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { useChanged, useSession } from "../auth";
import { Icon } from "../components/Icon";
import { useToast } from "../components/overlay";
import { BusyButton, EmptyState, Loaded, StudentLink, useBusy } from "../components/ui";
import { api, post } from "../lib/api";
import { cls, fmtDate, monthLabel, ratingCls } from "../lib/format";
import { BatchOptions } from "./manageModals";

// Monthly module ratings: the modules a batch covered in a month come from its timetable, and the faculty
// who taught each one rates every student out of 10.

type Todo = { batch_id: number; batch_name: string; month: string; subject: string; sessions: number; rated: number; students: number; avg: number | null; pending: number };

const useTodo = (enabled = true) =>
  useQuery({ queryKey: ["module-ratings-todo"], queryFn: () => api<Todo[]>("/api/module-ratings/todo"), enabled });

const ratingUrl = (t: { batch_id: number; month: string; subject: string }) =>
  `/ratings/${t.batch_id}?month=${t.month}&module=${encodeURIComponent(t.subject)}`;

/** Dashboard card for faculty: modules they taught that still have students without a rating. */
export function ModuleRatingTodoCard() {
  const { isStaff } = useSession();
  const q = useTodo(isStaff);
  const open = (q.data || []).filter((t) => t.pending > 0);
  if (!open.length) return null;
  return (
    <div className="card mb">
      <div className="card-h">
        <h2>
          <Icon n="cap" />
          Rate your students <span className="badge b-pending">{open.length}</span>
        </h2>
        <span className="spacer" />
        <Link to="/ratings">Module ratings →</Link>
      </div>
      <div className="small muted mb">Modules you taught, from the timetable. Give each student a mark out of 10 for how they did.</div>
      <div className="tablewrap">
        <table>
          <tbody>
            {open.slice(0, 6).map((t) => (
              <tr key={`${t.batch_id}-${t.month}-${t.subject}`}>
                <td>
                  <b>{t.subject}</b>
                  <div className="small muted">
                    {t.batch_name} · {monthLabel(t.month)} · {t.sessions} class{t.sessions === 1 ? "" : "es"}
                  </div>
                </td>
                <td className="num small">
                  {t.rated}/{t.students} rated
                </td>
                <td style={{ textAlign: "right" }}>
                  <Link className="btn sm primary" to={ratingUrl(t)}>
                    Rate
                  </Link>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export function ModuleRatingsPage() {
  const { id } = useParams();
  return id ? <BatchRatings bid={id} /> : <RatingsHome />;
}

function RatingsHome() {
  const { meta, isStaff } = useSession();
  const nav = useNavigate();
  const q = useTodo(isStaff);
  return (
    <>
      <div className="head">
        <div>
          <h1>Module ratings</h1>
          <div className="muted">
            Each month, the modules a batch covered are taken from its timetable. The faculty who taught a module rates every student out of 10;
            the ratings show on the student's profile and in the batch report.
          </div>
        </div>
        <span className="spacer" />
        <select aria-label="Open a batch" value="" onChange={(e) => e.target.value && nav(`/ratings/${e.target.value}`)} style={{ maxWidth: 260 }}>
          <option value="">Open a batch…</option>
          <BatchOptions meta={meta} />
        </select>
      </div>
      {isStaff && (
        <div className="card">
          <h2>
            <Icon n="cap" />
            Modules you taught
          </h2>
          <Loaded q={q}>
            {(list) =>
              list.length ? (
                <div className="tablewrap">
                  <table>
                    <thead>
                      <tr>
                        <th>Module</th>
                        <th>Batch</th>
                        <th>Month</th>
                        <th className="num">Classes</th>
                        <th className="num">Rated</th>
                        <th className="num">Average /10</th>
                        <th />
                      </tr>
                    </thead>
                    <tbody>
                      {list.map((t) => (
                        <tr key={`${t.batch_id}-${t.month}-${t.subject}`}>
                          <td>
                            <b>{t.subject}</b>
                          </td>
                          <td>{t.batch_name}</td>
                          <td>{monthLabel(t.month)}</td>
                          <td className="num">{t.sessions}</td>
                          <td className={cls("num", t.pending > 0 && "warn-text")}>
                            {t.rated}/{t.students}
                          </td>
                          <td className={"num " + ratingCls(t.avg)}>{t.avg ?? "–"}</td>
                          <td style={{ textAlign: "right" }}>
                            <Link className={cls("btn sm", t.pending > 0 && "primary")} to={ratingUrl(t)}>
                              {t.pending > 0 ? "Rate" : "View"}
                            </Link>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <EmptyState msg="No modules taught in the last three months. Classes count once they're held, when they're booked with a module." ic="cap" />
              )
            }
          </Loaded>
        </div>
      )}
    </>
  );
}

type Rating = { score: number; note: string | null; rated_by_name: string | null; rated_at: string };
type Mod = {
  subject: string;
  sessions: number;
  first: string;
  last: string;
  faculty: { id: number; name: string }[];
  rated: number;
  students: number;
  avg: number | null;
  can_rate: boolean;
  ratings: Record<string, Rating>;
};
type Data = { batch: { id: number; name: string }; month: string; this_month: string; months: string[]; students: { id: number; name: string; roll_no: string }[]; modules: Mod[] };

function BatchRatings({ bid }: { bid: string }) {
  const [qs, setQs] = useSearchParams();
  const month = qs.get("month") || "";
  const q = useQuery({
    queryKey: ["module-ratings", bid, month],
    queryFn: () => api<Data>(`/api/batches/${bid}/module-ratings${month ? `?month=${month}` : ""}`),
  });
  return (
    <Loaded q={q}>
      {(d) => {
        const mod = d.modules.find((m) => m.subject === qs.get("module")) || d.modules[0];
        const go = (x: Record<string, string>) => setQs({ month: d.month, ...(mod ? { module: mod.subject } : {}), ...x }, { replace: true });
        return (
          <>
            <Link className="back" to="/ratings">
              <Icon n="left" />
              Module ratings
            </Link>
            <div className="head">
              <div>
                <h1>{d.batch.name} · module ratings</h1>
                <div className="muted">Modules covered in {monthLabel(d.month)}, from the classes held that month.</div>
              </div>
              <span className="spacer" />
              <select aria-label="Month" value={d.month} onChange={(e) => setQs({ month: e.target.value }, { replace: true })} style={{ maxWidth: 200 }}>
                {d.months.map((m) => (
                  <option key={m} value={m}>
                    {monthLabel(m)}
                    {m === d.this_month ? " (so far)" : ""}
                  </option>
                ))}
              </select>
              <Link className="btn" to={`/batch/${d.batch.id}`}>
                Batch report
              </Link>
            </div>
            {!d.modules.length ? (
              <div className="card">
                <EmptyState
                  msg={`No classes tied to a module were held in ${monthLabel(d.month)}. Pick the module when booking a class (the timetable generator does it for you).`}
                  ic="cap"
                />
              </div>
            ) : (
              <>
                <div className="seg mb" role="tablist" aria-label="Module">
                  {d.modules.map((m) => (
                    <button key={m.subject} role="tab" aria-selected={m === mod} className={cls(m === mod && "on")} onClick={() => go({ module: m.subject })}>
                      {m.subject}{" "}
                      <span className={cls("small", m.rated < m.students ? "warn-text" : "muted")}>
                        {m.rated}/{m.students}
                      </span>
                    </button>
                  ))}
                </div>
                {mod && <RatingSheet key={`${d.month}-${mod.subject}`} d={d} mod={mod} />}
              </>
            )}
          </>
        );
      }}
    </Loaded>
  );
}

function RatingSheet({ d, mod }: { d: Data; mod: Mod }) {
  const toast = useToast();
  const changed = useChanged();
  const [busy, run] = useBusy();
  const initial = useMemo(
    () => Object.fromEntries(d.students.map((s) => [s.id, { score: mod.ratings[s.id]?.score?.toString() ?? "", note: mod.ratings[s.id]?.note ?? "" }])),
    [d, mod],
  );
  const [vals, setVals] = useState(initial);
  useEffect(() => setVals(initial), [initial]);
  const edit = (sid: number, x: Partial<{ score: string; note: string }>) => setVals((v) => ({ ...v, [sid]: { ...v[sid], ...x } }));
  const bad = (t: string) => t.trim() !== "" && !(/^\d{1,2}$/.test(t.trim()) && +t <= 10);
  const dirty = d.students.filter((s) => vals[s.id].score.trim() !== initial[s.id].score || (vals[s.id].note || "") !== (initial[s.id].note || ""));
  const anyBad = d.students.some((s) => bad(vals[s.id].score));
  const scores = d.students.map((s) => vals[s.id].score.trim()).filter((t) => t !== "" && !bad(t)).map(Number);
  const avg = scores.length ? Math.round((10 * scores.reduce((a, b) => a + b, 0)) / scores.length) / 10 : null;
  const ro = !mod.can_rate;
  const save = () =>
    run(async () => {
      if (anyBad) return toast("Ratings are whole numbers from 0 to 10.", "error");
      try {
        const r = await post<{ saved: number; cleared: number }>(`/api/batches/${d.batch.id}/module-ratings`, {
          month: d.month,
          subject: mod.subject,
          ratings: dirty.map((s) => ({ student_id: s.id, score: vals[s.id].score.trim(), note: vals[s.id].note })),
        });
        toast(`Saved ${r.saved} rating${r.saved === 1 ? "" : "s"}${r.cleared ? `, cleared ${r.cleared}` : ""}`);
        changed();
      } catch (e: any) {
        toast(e.message, "error");
      }
    });
  return (
    <div className="card">
      <div className="card-h">
        <div>
          <h2>{mod.subject}</h2>
          <div className="small muted">
            {mod.sessions} class{mod.sessions === 1 ? "" : "es"} · {mod.first === mod.last ? fmtDate(mod.first) : `${fmtDate(mod.first)} – ${fmtDate(mod.last)}`}
            {mod.faculty.length > 0 && <> · taught by {mod.faculty.map((f) => f.name).join(", ")}</>}
          </div>
        </div>
        <span className="spacer" />
        <span className="small">
          Average <b className={ratingCls(avg)}>{avg ?? "–"}</b>/10 · {scores.length}/{d.students.length} rated
        </span>
      </div>
      {ro && <div className="rate-ro mb">Only the faculty who taught this module (or the mentor, the department head or the academic head) can rate it.</div>}
      {!ro && <div className="small muted mb">Type a mark from 0 to 10 for each student (Enter moves to the next one). Leave it blank to clear a rating.</div>}
      {d.students.length ? (
        <div className="tablewrap">
          <table className="rate-table">
            <thead>
              <tr>
                <th>Student</th>
                <th className="num">Rating /10</th>
                <th>Remark (optional)</th>
                <th className="small">Rated by</th>
              </tr>
            </thead>
            <tbody>
              {d.students.map((s, i) => {
                const v = vals[s.id];
                const r = mod.ratings[s.id];
                return (
                  <tr key={s.id}>
                    <td>
                      <StudentLink id={s.id}>{s.name}</StudentLink>
                      <div className="small muted">{s.roll_no}</div>
                    </td>
                    <td className="num">
                      {ro ? (
                        <b className={ratingCls(r?.score)}>{r?.score ?? "–"}</b>
                      ) : (
                        <input
                          id={`rate-${i}`}
                          className={cls("rate-in", bad(v.score) && "bad", !bad(v.score) && v.score.trim() !== "" && ratingCls(+v.score))}
                          inputMode="numeric"
                          aria-label={`Rating for ${s.name}`}
                          aria-invalid={bad(v.score) || undefined}
                          placeholder="–"
                          value={v.score}
                          onChange={(e) => edit(s.id, { score: e.target.value.replace(/[^\d]/g, "").slice(0, 2) })}
                          onKeyDown={(e) => {
                            if (e.key === "Enter" || e.key === "ArrowDown" || e.key === "ArrowUp") {
                              e.preventDefault();
                              document.getElementById(`rate-${i + (e.key === "ArrowUp" ? -1 : 1)}`)?.focus();
                            }
                          }}
                          onFocus={(e) => e.target.select()}
                        />
                      )}
                    </td>
                    <td>
                      {ro ? (
                        <span className="small">{r?.note || ""}</span>
                      ) : (
                        <input aria-label={`Remark for ${s.name}`} maxLength={300} value={v.note || ""} onChange={(e) => edit(s.id, { note: e.target.value })} placeholder="e.g. strong in practicals" />
                      )}
                    </td>
                    <td className="small muted">{r ? `${r.rated_by_name || ""} · ${fmtDate(r.rated_at)}` : ""}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      ) : (
        <EmptyState msg="No students in this batch yet." ic="users" />
      )}
      {!ro && d.students.length > 0 && (
        <div className="modal-actions sticky-actions">
          <span className="small muted">{dirty.length ? `${dirty.length} unsaved change${dirty.length === 1 ? "" : "s"}` : "All saved"}</span>
          <BusyButton busy={busy} className="primary" disabled={!dirty.length || anyBad} onClick={save}>
            <Icon n="check" />
            Save ratings
          </BusyButton>
        </div>
      )}
    </div>
  );
}

/** A student's module ratings, newest month first (student profile, and the student's own dashboard). */
export function ModuleRatingsCard({ r }: { r?: { items: { month: string; subject: string; score: number; note: string | null; rated_by_name: string | null }[]; avg: number | null } }) {
  if (!r) return null;
  const months = [...new Set(r.items.map((x) => x.month))];
  return (
    <div className="card">
      <div className="card-h">
        <h2>
          <Icon n="cap" />
          Module ratings
        </h2>
        <span className="spacer" />
        {r.avg != null && (
          <span className="small">
            Average <b className={ratingCls(r.avg)}>{r.avg}</b>/10
          </span>
        )}
      </div>
      {!r.items.length ? (
        <div className="small muted">No ratings yet. At the end of each module the faculty rates every student out of 10.</div>
      ) : (
        months.map((m) => (
          <div key={m} className="mb">
            <h3>{monthLabel(m)}</h3>
            <table>
              <tbody>
                {r.items
                  .filter((x) => x.month === m)
                  .map((x) => (
                    <tr key={x.subject}>
                      <td>
                        {x.subject}
                        {x.note && <div className="small muted">“{x.note}”</div>}
                        {x.rated_by_name && <div className="small muted">by {x.rated_by_name}</div>}
                      </td>
                      <td className="num">
                        <span className={"rating-pill " + ratingCls(x.score)}>{x.score}</span>
                        <span className="small muted">/10</span>
                      </td>
                    </tr>
                  ))}
              </tbody>
            </table>
          </div>
        ))
      )}
    </div>
  );
}
