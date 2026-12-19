import { useEffect, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, Navigate, useParams, useSearchParams } from "react-router-dom";
import { useChanged, useSession } from "../auth";
import { Icon } from "../components/Icon";
import { useModal, useToast } from "../components/overlay";
import { Badge, BusyButton, EmptyState, Loaded, StudentLink, useBusy } from "../components/ui";
import { api, post, put } from "../lib/api";
import { cls, fmtDate, monthLabel } from "../lib/format";
import { BatchOptions } from "./manageModals";

// Monthly module evaluation: every module a batch covered in a month (from its timetable) is evaluated by its
// assigned faculty before the end of that month, 1–5 on each criterion.

type Status = "open" | "overdue" | "complete";
type Todo = {
  batch_id: number;
  batch_name: string;
  month: string;
  subject: string;
  sessions: number;
  rated: number;
  students: number;
  avg_pct: number | null;
  due: string;
  status: Status;
  activity_on: boolean;
  pending: number;
};

const CRIT_SHORT: Record<string, string> = { engagement: "Engagement", activity: "Activity", understanding: "Understanding" };

/** a percentage as a colour class: 80+ good, 50–79 middling, below 50 weak */
export const pctCls = (p: number | null | undefined) => (p == null ? "" : p >= 80 ? "rate-hi" : p >= 50 ? "rate-mid" : "rate-lo");

const daysLeft = (due: string) => Math.ceil((new Date(due + "T23:59:59").getTime() - Date.now()) / 86400000);

export function StatusBadge({ status, due }: { status: Status; due: string }) {
  if (status === "complete") return <span className="badge b-evaluated">Complete</span>;
  if (status === "overdue") return <span className="badge b-missed">Overdue · was due {fmtDate(due)}</span>;
  const d = daysLeft(due);
  return <span className={cls("badge", d <= 3 ? "b-pending" : "b-not_yet_held")}>Due {fmtDate(due)}{d <= 7 ? ` · ${d} day${d === 1 ? "" : "s"} left` : ""}</span>;
}

const useTodo = (enabled = true) => useQuery({ queryKey: ["module-ratings-todo"], queryFn: () => api<Todo[]>("/api/module-ratings/todo"), enabled });

const evalUrl = (t: { batch_id: number; month: string; subject: string }) => `/ratings/${t.batch_id}?month=${t.month}&module=${encodeURIComponent(t.subject)}`;

/** Dashboard card for faculty: module evaluations still to complete, overdue first. */
export function ModuleRatingTodoCard() {
  const { isStaff } = useSession();
  const q = useTodo(isStaff);
  const open = (q.data || []).filter((t) => t.status !== "complete");
  if (!open.length) return null;
  const overdue = open.filter((t) => t.status === "overdue").length;
  return (
    <div className="card mb">
      <div className="card-h">
        <h2>
          <Icon n="cap" />
          Module evaluations to complete <span className={cls("badge", overdue ? "b-missed" : "b-pending")}>{open.length}</span>
        </h2>
        <span className="spacer" />
        <Link to="/tasks?category=modules&status=todo&mine=1">All module evaluations →</Link>
      </div>
      <div className="small muted mb">Modules you teach, from the timetable. Evaluate every student before the end of the month.</div>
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
                <td>
                  <StatusBadge status={t.status} due={t.due} />
                </td>
                <td className="num small">
                  {t.rated}/{t.students} done
                </td>
                <td style={{ textAlign: "right" }}>
                  <Link className="btn sm primary" to={evalUrl(t)}>
                    Evaluate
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
  return id ? <BatchRatings bid={id} /> : <Navigate to="/tasks?category=modules" replace />;
}

type EvalItem = Todo & { faculty: { id: number; name: string }[]; can_rate: boolean; mine: boolean; late: number };

const lastMonths = (n: number) => {
  const d = new Date();
  return Array.from({ length: n }, (_, i) => {
    const x = new Date(d.getFullYear(), d.getMonth() - i, 1);
    return `${x.getFullYear()}-${String(x.getMonth() + 1).padStart(2, "0")}`;
  });
};

type CatMod = {
  subject: string;
  number: number | null;
  faculty: { id: number; name: string }[];
  managers: { id: number; name: string }[];
  from_department: boolean;
  taught_by: { id: number; name: string }[];
  sessions: number;
  marked: boolean;
  marked_by_name: string | null;
  status: Status | "not_taught";
  rated: number;
  students: number;
  avg_pct: number | null;
  due: string;
  can_rate: boolean;
  activity_on: boolean;
  mine: boolean;
  planned_hours: number | null;
  hours_taken: number | null;
  completed_at: string | null;
  completed_by_name: string | null;
  can_complete: boolean;
  listed: boolean;
};
type CatBatch = {
  batch_id: number;
  batch_name: string;
  mode: string;
  department_name: string;
  students: number;
  month: string;
  modules: CatMod[];
  can_manage: boolean;
  own_modules_only: boolean;
};
type BatchMods = { batch: { id: number; name: string }; can_edit: boolean; own_list: boolean; modules: { subject: string; faculty: { id: number; name: string }[] }[]; available: string[] };

/** The batch's own module list and order: the mentor (or a head) moves modules up and down, adds and removes them. */
function BatchModulesModal({ bid, close }: { bid: number; close: () => void }) {
  const toast = useToast();
  const changed = useChanged();
  const [busy, run] = useBusy();
  const q = useQuery({ queryKey: ["batch-modules", bid], queryFn: () => api<BatchMods>(`/api/batches/${bid}/modules`) });
  const [list, setList] = useState<string[] | null>(null);
  const [extra, setExtra] = useState("");
  useEffect(() => {
    if (q.data && list === null) setList(q.data.modules.map((m) => m.subject));
  }, [q.data, list]);
  const fac = (n: string) => q.data?.modules.find((m) => m.subject === n)?.faculty || [];
  const move = (i: number, d: number) =>
    setList((l) => {
      if (!l) return l;
      const x = [...l];
      [x[i], x[i + d]] = [x[i + d], x[i]];
      return x;
    });
  const add = (n: string) => {
    n = n.trim().replace(/\s+/g, " ");
    if (!n || !list) return;
    if (list.some((x) => x.toLowerCase() === n.toLowerCase())) return toast(`${n} is already in the list`, "error");
    setList([...list, n]);
    setExtra("");
  };
  const available = (q.data?.available || []).filter((n) => !(list || []).some((x) => x.toLowerCase() === n.toLowerCase()));
  return (
    <>
      <h2>Modules of {q.data?.batch.name || "the batch"}</h2>
      <p className="muted">
        The order this batch takes its modules in. It sets the numbering in the module list and evaluations. A module that still has a teacher assigned in
        this batch can't be removed (take the teacher off first in Manage).
      </p>
      {!list ? (
        <p className="muted">Loading…</p>
      ) : (
        <>
          <ol className="mod-order">
            {list.map((n, i) => (
              <li key={n}>
                <span className="mod-n">{i + 1}</span>
                <span className="mod-name">
                  <b>{n}</b>
                  <span className="small muted">{fac(n).length ? " · " + fac(n).map((f) => f.name).join(", ") : q.data?.modules.some((m) => m.subject === n) ? " · no faculty" : " · new"}</span>
                </span>
                <button type="button" className="btn sm" aria-label={`Move ${n} up`} disabled={i === 0} onClick={() => move(i, -1)}>
                  ↑
                </button>
                <button type="button" className="btn sm" aria-label={`Move ${n} down`} disabled={i === list.length - 1} onClick={() => move(i, 1)}>
                  ↓
                </button>
                <button type="button" className="btn sm" aria-label={`Remove ${n}`} onClick={() => setList(list.filter((x) => x !== n))}>
                  <Icon n="x" />
                </button>
              </li>
            ))}
          </ol>
          <div className="form-grid">
            {available.length > 0 && (
              <div className="field">
                <label htmlFor="bm-add">Add from the department's modules</label>
                <select id="bm-add" value="" onChange={(e) => add(e.target.value)}>
                  <option value="">Choose a module…</option>
                  {available.map((n) => (
                    <option key={n} value={n}>
                      {n}
                    </option>
                  ))}
                </select>
              </div>
            )}
            <div className="field">
              <label htmlFor="bm-new">Or type a new module</label>
              <div style={{ display: "flex", gap: 6 }}>
                <input
                  id="bm-new"
                  value={extra}
                  onChange={(e) => setExtra(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") {
                      e.preventDefault();
                      add(extra);
                    }
                  }}
                  placeholder="Module name"
                />
                <button type="button" className="btn" onClick={() => add(extra)} disabled={!extra.trim()}>
                  Add
                </button>
              </div>
            </div>
          </div>
        </>
      )}
      <div className="modal-actions">
        <button type="button" onClick={close}>
          Cancel
        </button>
        <BusyButton
          busy={busy}
          className="primary"
          disabled={!list || !list.length}
          onClick={() =>
            run(async () => {
              try {
                await put(`/api/batches/${bid}/modules`, { modules: list ?? [] });
                toast("Module order saved");
                close();
                changed(true);
              } catch (err: any) {
                toast(err.message, "error");
              }
            })
          }
        >
          Save order
        </BusyButton>
      </div>
    </>
  );
}

/** Whether the module was covered in the month: classes on the timetable count on their own; the mentor ticks the rest. */
function CoveredCell({ b, m }: { b: CatBatch; m: CatMod }) {
  const toast = useToast();
  const changed = useChanged();
  const [busy, setBusy] = useState(false);
  const set = async (on: boolean) => {
    setBusy(true);
    try {
      await post(`/api/batches/${b.batch_id}/module-coverage`, { month: b.month, subject: m.subject, covered: on });
      await changed();
    } catch (err: any) {
      toast(err.message, "error");
    } finally {
      setBusy(false);
    }
  };
  const tick = b.can_manage ? (
    <label className="cov-tick" title={m.sessions ? "Covered on the timetable; ticking also keeps it covered without the classes" : "Mark covered this month"}>
      <input type="checkbox" aria-label={`${m.subject} covered in ${monthLabel(b.month)}`} checked={m.marked || m.sessions > 0} disabled={busy || (m.sessions > 0 && !m.marked)} onChange={(e) => set(e.target.checked)} />
      {m.sessions > 0 || m.marked ? "Covered" : "Not covered"}
    </label>
  ) : (
    <span style={{ whiteSpace: "nowrap" }}>{m.sessions > 0 || m.marked ? "Covered" : <span className="muted">Not covered</span>}</span>
  );
  return (
    <td>
      {tick}
      <div className="small muted">
        {m.sessions > 0 ? `${m.sessions} class${m.sessions === 1 ? "" : "es"} on the timetable` : m.marked ? `marked${m.marked_by_name ? " by " + m.marked_by_name : ""}` : ""}
      </div>
    </td>
  );
}

const hrs = (h: number | null) => (h == null ? "–" : `${Math.round(h * 10) / 10}`);

function readBase64(f: File) {
  return new Promise<string>((ok, fail) => {
    const r = new FileReader();
    r.onload = () => ok(String(r.result).split(",")[1] || "");
    r.onerror = () => fail(new Error("Couldn't read that file."));
    r.readAsDataURL(f);
  });
}

/** The mentor uploads the batch's modules (module, faculty, planned hours) from Excel; a preview first. */
function ModuleImportModal({ b, close }: { b: CatBatch; close: () => void }) {
  const toast = useToast();
  const changed = useChanged();
  const [busy, run] = useBusy();
  const [file, setFile] = useState<{ name: string; data: string } | null>(null);
  const [res, setRes] = useState<any>(null);
  const url = `/api/batches/${b.batch_id}/modules/import`;
  const pick = (f?: File) => {
    if (!f) return;
    if (f.size > 2 * 1024 * 1024) return toast("The file is over 2 MB.", "error");
    run(async () => {
      try {
        const data = await readBase64(f);
        setFile({ name: f.name, data });
        setRes(await post(url, { filename: f.name, data, commit: false }));
      } catch (err: any) {
        setFile(null);
        setRes(null);
        toast(err.message, "error");
      }
    });
  };
  return (
    <>
      <h2>Import modules · {b.batch_name}</h2>
      <ol className="small muted import-steps">
        <li>
          <a href={`/api/batches/${b.batch_id}/modules/template`} download>
            Download the module sheet
          </a>{" "}
          (this batch's modules as they are now: Module, Faculty, Hours).
        </li>
        <li>Edit it in Excel or Google Sheets: one module per row, in teaching order; faculty by email or name; planned hours.</li>
        <li>Upload it, check the preview, then save. The file replaces this batch's module list.</li>
      </ol>
      <div className="field">
        <label htmlFor="mod-file">Modules file</label>
        <input id="mod-file" type="file" accept=".xlsx,.xlsm,.csv" disabled={busy} onChange={(e) => pick(e.target.files?.[0])} />
      </div>
      {res && (
        <>
          <div className="chips quick mb">
            <span className="badge b-evaluated">{res.count.ok} modules</span>
            {res.count.error > 0 && <span className="badge b-missed">{res.count.error} skipped</span>}
            {res.removed.length > 0 && <span className="badge b-pending">{res.removed.length} taken off the batch</span>}
          </div>
          <div className="tablewrap import-preview">
            <table>
              <thead>
                <tr>
                  <th>Row</th>
                  <th>Module</th>
                  <th>Faculty</th>
                  <th className="num">Hours</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {res.rows.map((x: any) => (
                  <tr key={x.row}>
                    <td className="muted">{x.row}</td>
                    <td>{x.module || "–"}</td>
                    <td>{x.faculty?.length ? x.faculty.map((f: any) => f.name).join(", ") : <span className="muted">{x.status === "ok" ? "unchanged" : "–"}</span>}</td>
                    <td className="num">{x.hours == null ? "–" : hrs(x.hours)}</td>
                    <td>
                      <span className={"badge " + (x.status === "ok" ? "b-evaluated" : "b-missed")}>{x.status === "ok" ? "Ready" : "Problem"}</span>
                      {x.message && <div className="small muted">{x.message}</div>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {res.removed.length > 0 && (
            <p className="small warn-text">
              Not in the file, so taken off this batch (with its teachers here): {res.removed.join(", ")}.
            </p>
          )}
        </>
      )}
      <div className="modal-actions">
        <button type="button" onClick={close}>
          Cancel
        </button>
        <BusyButton
          busy={busy}
          className="primary"
          disabled={!file || !res || !res.count.ok}
          onClick={() =>
            run(async () => {
              try {
                const r = await post(url, { filename: file!.name, data: file!.data, commit: true });
                close();
                toast(`Saved ${r.saved} module${r.saved === 1 ? "" : "s"} for ${b.batch_name}`);
                changed();
              } catch (err: any) {
                toast(err.message, "error");
              }
            })
          }
        >
          <Icon n="check" />
          {res?.count.ok ? `Save ${res.count.ok} module${res.count.ok === 1 ? "" : "s"}` : "Save"}
        </BusyButton>
      </div>
    </>
  );
}

/** The mentor enters a module's planned hours and the hours taken so far. */
function HoursModal({ b, m, close }: { b: CatBatch; m: CatMod; close: () => void }) {
  const toast = useToast();
  const changed = useChanged();
  const [busy, run] = useBusy();
  const [planned, setPlanned] = useState(m.planned_hours == null ? "" : String(m.planned_hours));
  const [taken, setTaken] = useState(m.hours_taken == null ? "" : String(m.hours_taken));
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        run(async () => {
          try {
            await put(`/api/batches/${b.batch_id}/modules/progress`, { subject: m.subject, planned_hours: planned, hours_taken: taken });
            close();
            toast(`Hours saved for ${m.subject}`);
            changed();
          } catch (err: any) {
            toast(err.message, "error");
          }
        });
      }}
    >
      <h2>Hours · {m.subject}</h2>
      <p className="small muted">{b.batch_name}</p>
      <div className="grid2">
        <div className="field">
          <label htmlFor="h-taken">Hours taken so far</label>
          <input id="h-taken" inputMode="decimal" autoFocus value={taken} onChange={(e) => setTaken(e.target.value)} placeholder="e.g. 12 or 12.5" />
        </div>
        <div className="field">
          <label htmlFor="h-planned">Planned hours</label>
          <input id="h-planned" inputMode="decimal" value={planned} onChange={(e) => setPlanned(e.target.value)} placeholder="e.g. 30" />
        </div>
      </div>
      <div className="modal-actions">
        <button type="button" onClick={close}>
          Cancel
        </button>
        <BusyButton busy={busy} className="primary">
          Save hours
        </BusyButton>
      </div>
    </form>
  );
}

/** A module's progress: hours taken of planned, or complete (marked by its faculty or the mentor). */
function ProgressCell({ b, m }: { b: CatBatch; m: CatMod }) {
  const toast = useToast();
  const changed = useChanged();
  const { open, confirm } = useModal();
  const [busy, run] = useBusy();
  const done = !!m.completed_at;
  if (!m.listed)
    return (
      <td className="mod-progress">
        <span className="small muted">Not in the module list; shown for this month's classes</span>
      </td>
    );
  const pct = m.planned_hours ? Math.min(100, Math.round(((m.hours_taken || 0) / m.planned_hours) * 100)) : null;
  const setComplete = (on: boolean) =>
    run(async () => {
      try {
        await put(`/api/batches/${b.batch_id}/modules/progress`, { subject: m.subject, complete: on });
        toast(on ? `${m.subject} marked complete` : `${m.subject} is no longer complete`);
        changed();
      } catch (err: any) {
        toast(err.message, "error");
      }
    });
  return (
    <td className="mod-progress">
      {done ? (
        <>
          <span className="badge b-evaluated">
            <Icon n="check" /> Complete
          </span>
          <div className="small muted">
            {m.completed_by_name ? `by ${m.completed_by_name}, ` : ""}
            {fmtDate(m.completed_at!.slice(0, 10))}
            {m.hours_taken != null && ` · ${hrs(m.hours_taken)} h`}
          </div>
        </>
      ) : (
        <>
          <div className="nowrap">
            <b>{hrs(m.hours_taken ?? (m.planned_hours != null ? 0 : null))}</b>
            {m.planned_hours != null && <span className="muted"> / {hrs(m.planned_hours)} h</span>}
            {m.planned_hours == null && m.hours_taken != null && <span className="muted"> h</span>}
          </div>
          {pct != null && (
            <div className={cls("bar", pct >= 100 && "green")} title={`${pct}% of the planned hours`}>
              <i style={{ width: pct + "%" }} />
            </div>
          )}
        </>
      )}
      <div className="row mod-actions">
        {b.can_manage && (
          <button className="btn sm" disabled={busy} onClick={() => open((close) => <HoursModal b={b} m={m} close={close} />, "sm")}>
            Hours
          </button>
        )}
        {m.can_complete &&
          (done ? (
            <button className="btn sm" disabled={busy} onClick={() => confirm(`Reopen ${m.subject}?`, "It will no longer show as complete for this batch.", "Reopen", async () => setComplete(false))}>
              Reopen
            </button>
          ) : (
            <button className="btn sm" disabled={busy} onClick={() => setComplete(true)}>
              Mark complete
            </button>
          ))}
      </div>
    </td>
  );
}

/** Every module of each batch, in the batch's order, with its assigned faculty, coverage and evaluation for the month. */
function ModuleCatalog() {
  const [qs] = useSearchParams();
  const { open } = useModal();
  const params = new URLSearchParams();
  ["department_id", "batch_id", "month", "mine"].forEach((k) => qs.get(k) && params.set(k, qs.get(k)!));
  const q = useQuery({ queryKey: ["module-catalog", params.toString()], queryFn: () => api<CatBatch[]>("/api/module-catalog?" + params) });
  const names = (l: { name: string }[]) => l.map((f) => f.name).join(", ");
  return (
    <Loaded q={q}>
      {(list) =>
        !list.length ? (
          <div className="card">
            <EmptyState msg="No modules match. Each batch's modules are set by its mentor; faculty see the modules assigned to them." ic="cap" />
          </div>
        ) : (
          <>
            {list.some((b) => b.can_manage) && (
              <p className="small muted mb">
                Modules count as covered in a month when the timetable has their classes. For months before the timetable was kept, tick <b>Covered</b> for
                each module the batch took; its faculty can then evaluate it.
              </p>
            )}
            {list.map((b) => {
              const unassigned = b.modules.filter((m) => m.listed && !m.faculty.length).length;
              const short = monthLabel(b.month).split(" ")[0];
              return (
                <div className="card mb" key={b.batch_id}>
                  <div className="card-h">
                    <h2>
                      <Link to={`/batch/${b.batch_id}`}>{b.batch_name}</Link> <Badge s={b.mode} />
                    </h2>
                    <span className="small muted">
                      {b.department_name} · {b.students} students · {b.own_modules_only ? "your " : ""}
                      {b.modules.length} module{b.modules.length === 1 ? "" : "s"}
                    </span>
                    <span className="spacer" />
                    {!b.own_modules_only && unassigned > 0 && <span className="badge b-missed">{unassigned} without a teacher in this batch</span>}
                    {b.can_manage && (
                      <button className="btn sm" onClick={() => open((close) => <ModuleImportModal b={b} close={close} />)}>
                        <Icon n="download" className="flip" />
                        Import from Excel
                      </button>
                    )}
                    {b.can_manage && b.modules.length > 0 && (
                      <button className="btn sm" onClick={() => open((close) => <BatchModulesModal bid={b.batch_id} close={close} />)}>
                        Module order
                      </button>
                    )}
                  </div>
                  {!b.modules.length ? (
                    <EmptyState msg={b.can_manage ? "No modules yet. Use Import from Excel to add this batch's modules, their faculty and hours." : "No modules yet. The batch's mentor adds them."} ic="cap" />
                  ) : (
                    <div className="tablewrap">
                      <table>
                        <thead>
                          <tr>
                            <th className="num">#</th>
                            <th>Module</th>
                            <th>Assigned faculty</th>
                            <th>Progress</th>
                            <th>{short}</th>
                            <th>Evaluation</th>
                            <th className="num">Evaluated</th>
                            <th className="num">Average</th>
                            <th />
                          </tr>
                        </thead>
                        <tbody>
                          {b.modules.map((m) => {
                            const others = m.taught_by.filter((t) => !m.faculty.some((f) => f.id === t.id));
                            return (
                              <tr key={m.subject}>
                                <td className="num muted">{m.number ?? "–"}</td>
                                <td>
                                  <b>{m.subject}</b>
                                  {m.activity_on && <div className="small muted">with activity submission</div>}
                                </td>
                                <td>
                                  {m.faculty.length ? (
                                    names(m.faculty)
                                  ) : m.from_department ? (
                                    <>
                                      {names(m.managers)}
                                      <div className="small muted">manages the module; not assigned to this batch</div>
                                    </>
                                  ) : m.listed ? (
                                    <span className="att-low">No faculty assigned</span>
                                  ) : (
                                    <span className="muted">–</span>
                                  )}
                                  {others.length > 0 && <div className="small muted">also taught by {names(others)}</div>}
                                </td>
                                <ProgressCell b={b} m={m} />
                                <CoveredCell b={b} m={m} />
                                <td>{m.status === "not_taught" ? <span className="small muted">–</span> : <StatusBadge status={m.status} due={m.due} />}</td>
                                <td className={cls("num", m.status !== "not_taught" && m.rated < m.students && "warn-text")}>
                                  {m.status === "not_taught" ? "–" : `${m.rated}/${m.students}`}
                                </td>
                                <td className={"num " + pctCls(m.avg_pct)}>{m.avg_pct == null ? "–" : m.avg_pct + "%"}</td>
                                <td style={{ textAlign: "right" }}>
                                  {m.status !== "not_taught" && (
                                    <Link
                                      className={cls("btn sm", m.can_rate && m.status !== "complete" && "primary")}
                                      to={evalUrl({ batch_id: b.batch_id, month: b.month, subject: m.subject })}
                                    >
                                      {m.can_rate && m.status !== "complete" ? "Evaluate" : "View"}
                                    </Link>
                                  )}
                                </td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>
              );
            })}
          </>
        )
      }
    </Loaded>
  );
}

/** The Modules view of Tasks & Evaluation: every module evaluation the person can see, with filters. */
export function ModuleEvaluationsPanel() {
  const { meta, user } = useSession();
  const [qs, setQs] = useSearchParams();
  const view = qs.get("view") === "evaluations" ? "evaluations" : "all";
  const params = new URLSearchParams();
  ["department_id", "batch_id", "month", "status", "mine"].forEach((k) => qs.get(k) && params.set(k, qs.get(k)!));
  const q = useQuery({
    queryKey: ["module-evaluations", params.toString()],
    queryFn: () => api<EvalItem[]>("/api/module-evaluations?" + params),
    enabled: view === "evaluations",
  });
  const apply = (k: string, v: string) => {
    const n = new URLSearchParams(qs);
    if (v) n.set(k, v);
    else n.delete(k);
    setQs(n, { replace: true });
  };
  const list = q.data || [];
  const overdue = list.filter((t) => t.status === "overdue").length;
  // the departments of the batches this person sees (the choice shows when there is more than one)
  const depts = meta.departments.filter((d) => meta.batches.some((b) => b.department_id === d.id));
  const dept = Number(qs.get("department_id")) || undefined;
  const pickDept = (v: string) => {
    const n = new URLSearchParams(qs);
    if (v) n.set("department_id", v);
    else n.delete("department_id");
    const b = meta.batches.find((x) => String(x.id) === qs.get("batch_id"));
    if (v && b && String(b.department_id) !== v) n.delete("batch_id"); // that batch is in another department
    setQs(n, { replace: true });
  };
  return (
    <>
      <div className="seg mb sub-seg" role="tablist" aria-label="Modules view">
        <button role="tab" aria-selected={view === "all"} className={cls(view === "all" && "on")} onClick={() => apply("view", "")}>
          All modules &amp; faculty
        </button>
        <button role="tab" aria-selected={view === "evaluations"} className={cls(view === "evaluations" && "on")} onClick={() => apply("view", "evaluations")}>
          Evaluations &amp; deadlines
        </button>
      </div>
      <div className="card mb">
        <div className="filters">
          {depts.length > 1 && (
            <select aria-label="Department" value={qs.get("department_id") || ""} onChange={(e) => pickDept(e.target.value)}>
              <option value="">All departments</option>
              {depts.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.name}
                </option>
              ))}
            </select>
          )}
          <select aria-label="Batch" value={qs.get("batch_id") || ""} onChange={(e) => apply("batch_id", e.target.value)}>
            <BatchOptions meta={meta} all departmentId={dept} />
          </select>
          <select aria-label="Month" value={qs.get("month") || ""} onChange={(e) => apply("month", e.target.value)}>
            <option value="">{view === "all" ? "This month" : "Last 3 months"}</option>
            {lastMonths(12).map((m) => (
              <option key={m} value={m}>
                {monthLabel(m)}
              </option>
            ))}
          </select>
          {view === "evaluations" && (
            <select aria-label="Status" value={qs.get("status") || ""} onChange={(e) => apply("status", e.target.value)}>
              <option value="">Any status</option>
              <option value="todo">To complete</option>
              <option value="overdue">Overdue</option>
              <option value="open">Due this month</option>
              <option value="complete">Complete</option>
            </select>
          )}
          {user.role !== "operations" && (
            <label className="check">
              <input type="checkbox" checked={!!qs.get("mine")} onChange={(e) => apply("mine", e.target.checked ? "1" : "")} /> Only mine
            </label>
          )}
          <span className="spacer" />
          {view === "evaluations" && (
            <span className="small muted">
              {list.length} evaluation{list.length === 1 ? "" : "s"}
              {overdue > 0 && <span className="att-low"> · {overdue} overdue</span>}
            </span>
          )}
        </div>
      </div>
      {view === "all" ? <ModuleCatalog /> : <>
      <div className="small muted mb">
        Each module a batch covered in a month (from the timetable) is evaluated by its faculty by the end of that month: engagement in class, activity
        submission (when turned on) and overall understanding, 1–5 each.
      </div>
      <Loaded q={q}>
        {() =>
          list.length ? (
            <div className="card">
              <div className="tablewrap">
                <table>
                  <thead>
                    <tr>
                      <th>Module</th>
                      <th>Batch</th>
                      <th>Month</th>
                      <th>Faculty</th>
                      <th className="num">Classes</th>
                      <th>Deadline</th>
                      <th className="num">Evaluated</th>
                      <th className="num">Average</th>
                      <th />
                    </tr>
                  </thead>
                  <tbody>
                    {list.map((t) => (
                      <tr key={`${t.batch_id}-${t.month}-${t.subject}`}>
                        <td>
                          <b>{t.subject}</b>
                          {t.activity_on && <div className="small muted">with activity submission</div>}
                        </td>
                        <td>{t.batch_name}</td>
                        <td>{monthLabel(t.month)}</td>
                        <td className="small">{t.faculty.map((f) => f.name).join(", ") || "–"}</td>
                        <td className="num">{t.sessions}</td>
                        <td>
                          <StatusBadge status={t.status} due={t.due} />
                        </td>
                        <td className={cls("num", t.rated < t.students && "warn-text")}>
                          {t.rated}/{t.students}
                          {t.late > 0 && <div className="small muted">{t.late} late</div>}
                        </td>
                        <td className={"num " + pctCls(t.avg_pct)}>{t.avg_pct == null ? "–" : t.avg_pct + "%"}</td>
                        <td style={{ textAlign: "right" }}>
                          <Link className={cls("btn sm", t.can_rate && t.status !== "complete" && "primary")} to={evalUrl(t)}>
                            {t.can_rate && t.status !== "complete" ? "Evaluate" : "View"}
                          </Link>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          ) : (
            <div className="card">
              <EmptyState msg="No module evaluations match. A module appears once its classes are held, when they're booked with a module." ic="cap" />
            </div>
          )
        }
      </Loaded>
      </>}
    </>
  );
}

type Rating = {
  engagement: number | null;
  activity: number | null;
  understanding: number | null;
  total: number | null;
  max: number;
  pct: number | null;
  complete: boolean;
  legacy: boolean;
  late: boolean;
  note: string | null;
  rated_by_name: string | null;
  rated_at: string;
};
type Mod = {
  subject: string;
  sessions: number;
  first: string;
  last: string;
  faculty: { id: number; name: string }[];
  rated: number;
  students: number;
  avg_pct: number | null;
  late: number;
  due: string;
  status: Status;
  activity_on: boolean;
  can_rate: boolean;
  ratings: Record<string, Rating>;
};
type Data = {
  batch: { id: number; name: string };
  month: string;
  this_month: string;
  months: string[];
  students: { id: number; name: string; roll_no: string }[];
  modules: Mod[];
  criteria: { key: string; label: string }[];
};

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
        return (
          <>
            <Link className="back" to="/tasks?category=modules">
              <Icon n="left" />
              Tasks & evaluation · Modules
            </Link>
            <div className="head">
              <div>
                <h1>{d.batch.name} · module evaluation</h1>
                <div className="muted">Modules covered in {monthLabel(d.month)}, from the classes held that month. Each is due by the end of the month.</div>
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
                    <button key={m.subject} role="tab" aria-selected={m === mod} className={cls(m === mod && "on")} onClick={() => setQs({ month: d.month, module: m.subject }, { replace: true })}>
                      {m.subject}{" "}
                      <span className={cls("small", m.status === "overdue" ? "att-low" : m.status === "complete" ? "muted" : "warn-text")}>
                        {m.rated}/{m.students}
                      </span>
                    </button>
                  ))}
                </div>
                {mod && <EvalSheet key={`${d.month}-${mod.subject}-${mod.activity_on}`} d={d} mod={mod} />}
              </>
            )}
          </>
        );
      }}
    </Loaded>
  );
}

type Row = { engagement: number | null; activity: number | null; understanding: number | null; note: string };
type Key = "engagement" | "activity" | "understanding";

function Marks({ value, onChange, label, disabled }: { value: number | null; onChange: (v: number | null) => void; label: string; disabled?: boolean }) {
  return (
    <div className="marks" role="radiogroup" aria-label={label}>
      {[1, 2, 3, 4, 5].map((n) => (
        <button
          type="button"
          key={n}
          role="radio"
          aria-checked={value === n}
          disabled={disabled}
          className={cls(value === n && "on", value === n && `m${n}`)}
          onClick={() => onChange(value === n ? null : n)}
          title={value === n ? "Click again to clear" : `${n} of 5`}
        >
          {n}
        </button>
      ))}
    </div>
  );
}

function EvalSheet({ d, mod }: { d: Data; mod: Mod }) {
  const toast = useToast();
  const changed = useChanged();
  const [busy, run] = useBusy();
  const [actBusy, runAct] = useBusy();
  const crit = d.criteria.filter((c) => c.key !== "activity" || mod.activity_on);
  const keys = crit.map((c) => c.key as Key);
  const initial = useMemo<Record<number, Row>>(
    () =>
      Object.fromEntries(
        d.students.map((s) => {
          const r = mod.ratings[s.id];
          return [s.id, { engagement: r?.engagement ?? null, activity: r?.activity ?? null, understanding: r?.understanding ?? null, note: r?.note ?? "" }];
        }),
      ),
    [d, mod],
  );
  const [vals, setVals] = useState(initial);
  useEffect(() => setVals(initial), [initial]);
  const edit = (sid: number, x: Partial<Row>) => setVals((v) => ({ ...v, [sid]: { ...v[sid], ...x } }));
  const filled = (r: Row) => keys.filter((k) => r[k] != null).length;
  const same = (a: Row, b: Row) => keys.every((k) => a[k] === b[k]) && (a.note || "") === (b.note || "");
  const dirty = d.students.filter((s) => !same(vals[s.id], initial[s.id]));
  const partial = d.students.filter((s) => {
    const n = filled(vals[s.id]);
    return n > 0 && n < keys.length;
  });
  const max = 5 * keys.length;
  const totals = d.students.map((s) => (filled(vals[s.id]) === keys.length ? keys.reduce((a, k) => a + (vals[s.id][k] || 0), 0) : null));
  const done = totals.filter((t) => t != null) as number[];
  const avgPct = done.length ? Math.round((100 * done.reduce((a, b) => a + b, 0)) / (done.length * max)) : null;
  const ro = !mod.can_rate;
  const save = () =>
    run(async () => {
      if (partial.length) return toast(`Give every mark for ${partial[0].name}${partial.length > 1 ? ` and ${partial.length - 1} more` : ""}, or clear them.`, "error");
      try {
        const r = await post<{ saved: number; cleared: number }>(`/api/batches/${d.batch.id}/module-ratings`, {
          month: d.month,
          subject: mod.subject,
          ratings: dirty.map((s) => ({ student_id: s.id, ...vals[s.id], activity: mod.activity_on ? vals[s.id].activity : null })),
        });
        toast(`Saved ${r.saved} evaluation${r.saved === 1 ? "" : "s"}${r.cleared ? `, cleared ${r.cleared}` : ""}`);
        changed();
      } catch (e: any) {
        toast(e.message, "error");
      }
    });
  const toggleActivity = (on: boolean) =>
    runAct(async () => {
      if (dirty.length && !window.confirm("You have unsaved marks. Changing the criteria reloads the sheet and discards them. Continue?")) return;
      try {
        await post(`/api/batches/${d.batch.id}/module-ratings/activity`, { month: d.month, subject: mod.subject, on });
        toast(on ? "Activity submission is now a criterion" : "Activity submission removed from the criteria");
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
        <StatusBadge status={mod.status} due={mod.due} />
        <span className="small">
          Average <b className={pctCls(avgPct)}>{avgPct == null ? "–" : avgPct + "%"}</b> · {done.length}/{d.students.length} done
        </span>
      </div>
      <div className="eval-crit mb">
        <span className="small muted">Criteria, 1–5 each:</span>
        {d.criteria.map((c) =>
          c.key === "activity" ? (
            <label key={c.key} className={cls("crit-chip", mod.activity_on && "on")}>
              <input type="checkbox" checked={mod.activity_on} disabled={ro || actBusy} onChange={(e) => toggleActivity(e.target.checked)} />
              {c.label}
              {!mod.activity_on && <span className="muted"> (off · turn on if you gave an activity)</span>}
            </label>
          ) : (
            <span key={c.key} className="crit-chip on">
              {c.label}
            </span>
          ),
        )}
        <span className="small muted">Total out of {max}.</span>
      </div>
      {ro && (
        <div className="rate-ro mb">
          Only the faculty assigned to this module (or the academic head) can evaluate it. The batch mentor can also enter the marks once the deadline ({fmtDate(mod.due)}) has passed.
        </div>
      )}
      {mod.status === "overdue" && !ro && <div className="warnbox mb">The deadline ({fmtDate(mod.due)}) has passed. Evaluations entered now are marked late.</div>}
      {d.students.length ? (
        <div className="tablewrap">
          <table className="rate-table">
            <thead>
              <tr>
                <th>Student</th>
                {crit.map((c) => (
                  <th key={c.key} title={c.label}>
                    {CRIT_SHORT[c.key] || c.label}
                  </th>
                ))}
                <th className="num">Total</th>
                <th>Remark (optional)</th>
                <th className="small">Evaluated by</th>
              </tr>
            </thead>
            <tbody>
              {d.students.map((s, i) => {
                const v = vals[s.id];
                const r = mod.ratings[s.id];
                const t = totals[i];
                const half = filled(v) > 0 && t == null;
                return (
                  <tr key={s.id}>
                    <td>
                      <StudentLink id={s.id}>{s.name}</StudentLink>
                      <div className="small muted">{s.roll_no}</div>
                    </td>
                    {keys.map((k) => (
                      <td key={k}>
                        <Marks value={v[k]} onChange={(x) => edit(s.id, { [k]: x })} label={`${CRIT_SHORT[k]} for ${s.name}`} disabled={ro} />
                      </td>
                    ))}
                    <td className="num">
                      {t != null ? (
                        <b className={pctCls((100 * t) / max)}>
                          {t}/{max}
                        </b>
                      ) : half ? (
                        <span className="small att-low">incomplete</span>
                      ) : (
                        <span className="muted">–</span>
                      )}
                    </td>
                    <td>
                      {ro ? (
                        <span className="small">{r?.note || ""}</span>
                      ) : (
                        <input aria-label={`Remark for ${s.name}`} maxLength={300} value={v.note || ""} onChange={(e) => edit(s.id, { note: e.target.value })} placeholder="e.g. strong in practicals" />
                      )}
                    </td>
                    <td className="small muted">
                      {r ? (
                        <>
                          {r.rated_by_name} · {fmtDate(r.rated_at)}
                          {r.late && (
                            <>
                              {" "}
                              <span className="badge b-missed">late</span>
                            </>
                          )}
                        </>
                      ) : (
                        ""
                      )}
                    </td>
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
          <span className="small muted">
            {partial.length ? `${partial.length} student${partial.length === 1 ? "" : "s"} with missing marks · ` : ""}
            {dirty.length ? `${dirty.length} unsaved change${dirty.length === 1 ? "" : "s"}` : "All saved"}
          </span>
          <BusyButton busy={busy} className="primary" disabled={!dirty.length} onClick={save}>
            <Icon n="check" />
            Save evaluations
          </BusyButton>
        </div>
      )}
    </div>
  );
}

export type ModuleEval = {
  month: string;
  subject: string;
  batch_name: string;
  engagement: number | null;
  activity: number | null;
  understanding: number | null;
  activity_on: boolean;
  total: number;
  max: number;
  pct: number;
  note: string | null;
  rated_by_name: string | null;
  rated_at: string;
  due: string;
  late: boolean;
};

/** A student's module evaluations, newest month first (student profile, and the student's own dashboard). */
export function ModuleRatingsCard({ r }: { r?: { items: ModuleEval[]; avg_pct: number | null } }) {
  if (!r) return null;
  const months = [...new Set(r.items.map((x) => x.month))];
  return (
    <div className="card">
      <div className="card-h">
        <h2>
          <Icon n="cap" />
          Module evaluation
        </h2>
        <span className="spacer" />
        {r.avg_pct != null && (
          <span className="small">
            Average <b className={pctCls(r.avg_pct)}>{r.avg_pct}%</b>
          </span>
        )}
      </div>
      {!r.items.length ? (
        <div className="small muted">No evaluations yet. By the end of each month the faculty evaluates every module the batch covered.</div>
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
                        <b>{x.subject}</b>
                        <div className="small muted">
                          {x.engagement != null ? (
                            <>
                              Engagement {x.engagement}
                              {x.activity_on && <> · Activity {x.activity}</>} · Understanding {x.understanding}
                            </>
                          ) : (
                            "Rated out of 10"
                          )}
                        </div>
                        {x.note && <div className="small muted">“{x.note}”</div>}
                        {x.rated_by_name && <div className="small muted">by {x.rated_by_name}</div>}
                      </td>
                      <td className="num" style={{ whiteSpace: "nowrap" }}>
                        <span className={"rating-pill " + pctCls(x.pct)}>
                          {x.total}/{x.max}
                        </span>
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
