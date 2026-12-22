import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams } from "react-router-dom";
import QRCode from "qrcode";
import { useSession } from "../auth";
import { Icon } from "../components/Icon";
import { useModal, useToast } from "../components/overlay";
import { BackButton, BusyButton, EmptyState, Kpi, Loaded, StudentLink, useBusy } from "../components/ui";
import { api, ApiError, cookie, noteSignOut, post, signedOutByServer } from "../lib/api";
import { cls, fmtDate, fmtDT, pct } from "../lib/format";

// QR attendance. Staff start a session for a batch and put its screen on the projector; the code on it changes
// every few seconds and is only valid for the session's window (5 minutes by default), by the server's clock.
// Students scan it with Scan QR in the app (or the phone's own camera: the code is a link to /#/scan/<code>).
// Everything that decides a mark happens on the server; this file only shows it.

const REASON_LABEL: Record<string, string> = {
  late: "Too late",
  expired: "QR expired",
  invalid: "Not a valid code",
  device: "Wrong phone",
  batch: "Not their batch",
  removed: "Mark removed",
};

export const MethodBadge = ({ m }: { m?: string | null }) =>
  m === "qr" ? <span className="badge b-good">QR</span> : m === "manual" ? <span className="badge">Manual</span> : null;

const hms = (s?: string | null) => (s ? s.slice(11, 19) : "");
const secs = (n?: number | null) => (n === null || n === undefined ? "" : n < 60 ? `+${n}s` : `+${Math.floor(n / 60)}m ${n % 60}s`);
const scanLink = (code: string) => `${location.origin}/#/scan/${code}`;

// ================================================================ staff: start a session, the ones running
export function QrStart({ bid }: { bid: number }) {
  const nav = useNavigate();
  const toast = useToast();
  const [busy, run] = useBusy();
  const q = useQuery({ queryKey: ["qr-options"], queryFn: () => api<any>("/api/attendance/qr/options"), refetchInterval: 15000 });
  const [batch, setBatch] = useState(String(bid || ""));
  const [subject, setSubject] = useState("");
  useEffect(() => setBatch(String(bid || "")), [bid]);
  return (
    <Loaded q={q}>
      {(d) => {
        const all: any[] = d.batches;
        const chosen = all.find((b) => String(b.id) === batch) || all.find((b) => b.mine) || all[0];
        const groups = [
          ["Your batches", all.filter((b) => b.mine)],
          ["Other batches (as a substitute)", all.filter((b) => !b.mine)],
        ] as const;
        const start = () =>
          run(async () => {
            try {
              const s = await post("/api/attendance/sessions", { batch_id: chosen.id, subject: subject || null });
              nav(`/attendance/session/${s.id}/screen`);
            } catch (e: any) {
              toast(e.message, "error");
            }
          });
        return (
          <>
            {d.live.length > 0 && (
              <div className="card mb">
                <h3>Running now</h3>
                <div className="tablewrap">
                  <table>
                    <tbody>
                      {d.live.map((s: any) => (
                        <LiveRow key={s.id} s={s} />
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}
            <div className="card">
              <h3>Take attendance with a QR code</h3>
              <p className="muted small">
                Start shows a QR code for the projector. Students tap <b>Scan QR</b> in the app and scan it. It accepts scans for{" "}
                <b>{d.window_minutes} minutes</b> by the server's clock
                {d.rotate_seconds ? (
                  <>
                    {" "}
                    and changes every <b>{d.rotate_seconds} seconds</b>, so a photo of it soon stops working
                  </>
                ) : null}
                . Then it closes, and everyone on the batch list who didn't scan is marked absent.
              </p>
              {chosen ? (
                <div className="form-grid">
                  <div className="field">
                    <label>Batch</label>
                    <select
                      value={String(chosen.id)}
                      onChange={(e) => {
                        setBatch(e.target.value);
                        setSubject("");
                      }}
                    >
                      {groups.map(([label, list]) =>
                        list.length ? (
                          <optgroup key={label} label={label}>
                            {list.map((b: any) => (
                              <option key={b.id} value={b.id}>
                                {b.name} ({b.department_name})
                              </option>
                            ))}
                          </optgroup>
                        ) : null,
                      )}
                    </select>
                  </div>
                  <div className="field">
                    <label>Module (optional)</label>
                    <select value={subject} onChange={(e) => setSubject(e.target.value)}>
                      <option value="">—</option>
                      {chosen.subjects.map((x: string) => (
                        <option key={x}>{x}</option>
                      ))}
                    </select>
                  </div>
                </div>
              ) : (
                <EmptyState msg="There are no active batches." ic="users" />
              )}
              {chosen && !chosen.mine && <div className="infobox mb">{chosen.name} isn't one of your batches. You can take its attendance as a substitute; the session records that you started it.</div>}
              {chosen && (
                <div className="row">
                  <span className="spacer" />
                  <BusyButton busy={busy} className="primary" onClick={start}>
                    <Icon n="check" />
                    Start and show the QR code
                  </BusyButton>
                </div>
              )}
            </div>
          </>
        );
      }}
    </Loaded>
  );
}

function LiveRow({ s }: { s: any }) {
  const qc = useQueryClient();
  const toast = useToast();
  const { confirm } = useModal();
  return (
    <tr>
      <td>
        <b>{s.title}</b>
        <div className="small muted">
          Started {s.started_at.slice(11, 16)} by {s.started_by_name}
          {s.open ? ` · open until ${s.ends_at.slice(11, 16)}` : " · closing"}
        </div>
      </td>
      <td className="num">
        {s.present} / {s.total} present
      </td>
      <td className="num">
        <div className="acts">
          <Link className="btn sm primary" to={`/attendance/session/${s.id}/screen`}>
            Open screen
          </Link>
          <Link className="btn sm" to={`/attendance/session/${s.id}`}>
            Details
          </Link>
          {s.open && (
            <button
              className="sm ghost danger"
              onClick={() =>
                confirm(`Close attendance for ${s.title} now?`, "No more scans are accepted. Students who haven't scanned are marked absent.", "Close now", async () => {
                  try {
                    await post(`/api/attendance/sessions/${s.id}/close`, {});
                    qc.invalidateQueries();
                  } catch (e: any) {
                    toast(e.message, "error");
                  }
                })
              }
            >
              Close now
            </button>
          )}
        </div>
      </td>
    </tr>
  );
}

// ================================================================ the QR code with the logo in the middle
function QrCanvas({ text, size }: { text: string; size: number }) {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    let alive = true;
    const c = ref.current;
    if (!c) return;
    // level H (30% can be covered) so the logo in the middle doesn't stop it scanning
    QRCode.toCanvas(c, text, { errorCorrectionLevel: "H", margin: 2, width: size, color: { dark: "#0b1d3a", light: "#ffffff" } }).then(() => {
      const img = new Image();
      img.onload = () => {
        if (!alive) return;
        const ctx = c.getContext("2d");
        if (!ctx) return;
        const w = c.width * 0.2;
        const x = (c.width - w) / 2;
        ctx.fillStyle = "#ffffff";
        ctx.beginPath();
        ctx.roundRect(x - 6, x - 6, w + 12, w + 12, 12);
        ctx.fill();
        ctx.drawImage(img, x, x, w, w);
      };
      img.src = "/icons/icon-192.png";
    });
    return () => {
      alive = false;
    };
  }, [text, size]);
  return <canvas ref={ref} className="qr-canvas" width={size} height={size} aria-label="Attendance QR code" />;
}

// ================================================================ projector screen
export function QrScreen() {
  const { id } = useParams();
  const nav = useNavigate();
  const toast = useToast();
  const { confirm } = useModal();
  const got = useRef(0);
  const q = useQuery({
    queryKey: ["qr-live", id],
    queryFn: async () => {
      const d = await api<any>(`/api/attendance/sessions/${id}/live`);
      got.current = performance.now();
      return d;
    },
    // every 2 s, and right when the code changes
    refetchInterval: (query) => {
      const d: any = query.state.data;
      if (!d) return 2000;
      if (!d.open) return false;
      return Math.max(300, Math.min(2000, (d.rotation_ms ?? 2000) + 150));
    },
    refetchIntervalInBackground: true,
  });
  const [, tick] = useState(0);
  useEffect(() => {
    const t = setInterval(() => tick((n) => n + 1), 250);
    return () => clearInterval(t);
  }, []);
  const [size, setSize] = useState(() => Math.floor(Math.min(window.innerHeight * 0.78, window.innerWidth * 0.52)));
  useEffect(() => {
    const on = () => setSize(Math.floor(Math.min(window.innerHeight * 0.78, window.innerWidth * 0.52)));
    window.addEventListener("resize", on);
    return () => window.removeEventListener("resize", on);
  }, []);
  const d = q.data;
  if (q.error) return <div className="qr-screen"><div className="card empty">{(q.error as Error).message} <BackButton /></div></div>;
  if (!d) return <div className="qr-screen" />;
  const since = performance.now() - got.current;
  const left = d.open ? Math.max(0, d.remaining_ms - since) : 0;
  const mm = Math.floor(left / 60000);
  const ss = Math.floor((left % 60000) / 1000);
  const rot = d.rotate_seconds ? Math.max(0, Math.min(1, (d.rotation_ms - since) / (d.rotate_seconds * 1000))) : null;
  const open = d.open && left > 0;
  const full = () => (document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen()).catch(() => {});
  return (
    <div className="qr-screen">
      <div className="qr-left">
        {open && d.code ? (
          <QrCanvas text={scanLink(d.code)} size={size} />
        ) : (
          <div className="qr-closed" style={{ width: size, height: size }}>
            <Icon n="check" />
            <div className="qr-closed-t">Attendance closed</div>
            <div className="qr-closed-n">
              {d.present} of {d.total} present
            </div>
            {open || <div className="muted">Closed at {hms(d.closed_at) || hms(d.ends_at)}</div>}
          </div>
        )}
      </div>
      <div className="qr-right">
        <div className="muted small">{fmtDate(d.day)} · started {d.started_at.slice(11, 16)} by {d.started_by_name}</div>
        <h1 className="qr-title">{d.title}</h1>
        {open ? (
          <>
            <div className="qr-count-l">Scan with Scan QR in the app</div>
            <div className={cls("qr-countdown", left < 60000 && "qr-hurry")} aria-live="polite">
              {mm}:{String(ss).padStart(2, "0")}
            </div>
            {rot !== null && (
              <div className="qr-rot" title="Time until the code changes">
                <i style={{ width: `${rot * 100}%` }} />
              </div>
            )}
          </>
        ) : (
          <div className="qr-countdown qr-done">Closed</div>
        )}
        <div className="qr-present">
          <b>{d.present}</b> / {d.total} present
        </div>
        <ul className="qr-recent">
          {d.recent.map((r: any) => (
            <li key={r.name + r.marked_at}>
              <Icon n="check" />
              {r.name}
              <span className="muted small">{hms(r.marked_at)}</span>
            </li>
          ))}
        </ul>
        <div className="row qr-btns">
          <button className="sm" onClick={full}>
            Full screen
          </button>
          {open && (
            <button
              className="sm ghost danger"
              onClick={() =>
                confirm("Close attendance now?", "No more scans are accepted. Students who haven't scanned are marked absent.", "Close now", async () => {
                  try {
                    await post(`/api/attendance/sessions/${id}/close`, {});
                    q.refetch();
                  } catch (e: any) {
                    toast(e.message, "error");
                  }
                })
              }
            >
              Close now
            </button>
          )}
          <button className="sm ghost" onClick={() => (document.fullscreenElement && document.exitFullscreen().catch(() => {}), nav(`/attendance/session/${id}`))}>
            Details
          </button>
        </div>
      </div>
    </div>
  );
}

// ================================================================ session details (present / absent, manual marks, rejected scans)
export function QrSessionPage() {
  const { id } = useParams();
  const q = useQuery({
    queryKey: ["qr-session", id],
    queryFn: () => api<any>(`/api/attendance/sessions/${id}`),
    refetchInterval: (query) => ((query.state.data as any)?.open ? 5000 : false),
  });
  const { open } = useModal();
  return (
    <Loaded q={q}>
      {(d) => {
        const pending = d.students.filter((s: any) => s.status === "pending").length;
        const mark = (s: any, status: string) => open((close) => <ReasonModal s={s} status={status} sid={d.id} close={close} />, "sm");
        return (
          <>
            <div className="head">
              <div>
                <BackButton />
                <h1>{d.title}</h1>
                <div className="muted">
                  {fmtDate(d.day)} · QR attendance started {hms(d.started_at)} by {d.started_by_name} ·{" "}
                  {d.open ? `open until ${hms(d.ends_at)}` : `closed ${hms(d.closed_at)}${d.closed_early ? ` (closed early by ${d.closed_by_name})` : ""}`} · window{" "}
                  {d.window_minutes} min{d.rotate_seconds ? `, code changes every ${d.rotate_seconds}s` : ""}
                </div>
              </div>
              <div className="row">
                {d.open && d.can_manage && (
                  <Link className="btn primary" to={`/attendance/session/${d.id}/screen`}>
                    Open screen
                  </Link>
                )}
                <a className="btn" href={`/api/attendance/sessions/${d.id}/csv`}>
                  <Icon n="download" />
                  CSV
                </a>
              </div>
            </div>
            <div className="kpis">
              <Kpi ic="check" l="Present" v={d.present} />
              <Kpi ic="alert" l="Absent" v={d.absent} alert={d.absent > 0} />
              {d.open && <Kpi ic="clock" l="Not scanned yet" v={pending} />}
              <Kpi ic="users" l="On the list" v={d.total} />
              <Kpi ic="shield" l="Rejected scans" v={d.attempts.length} alert={d.attempts.length > 0} />
            </div>
            <div className="card mb">
              <h3>Students</h3>
              <div className="tablewrap">
                <table>
                  <thead>
                    <tr>
                      <th>Student</th>
                      <th>Status</th>
                      <th>How</th>
                      <th>Time</th>
                      <th>Note</th>
                      {d.can_manage && <th />}
                    </tr>
                  </thead>
                  <tbody>
                    {d.students.map((s: any) => (
                      <tr key={s.id}>
                        <td>
                          <StudentLink id={s.id}>{s.name}</StudentLink>
                          <div className="small muted">
                            {s.roll_no}
                            {!s.on_list && " · no longer in this batch"}
                          </div>
                        </td>
                        <td>
                          <span className={"badge " + (s.status === "present" ? "b-evaluated" : s.status === "absent" ? "b-missed" : "b-pending")}>
                            {s.status === "pending" ? "Not scanned" : s.status === "present" ? "Present" : "Absent"}
                          </span>
                        </td>
                        <td>{s.status !== "pending" && <MethodBadge m={s.method} />}</td>
                        <td className="nowrap">
                          {s.status === "present" ? (
                            <>
                              {hms(s.marked_at)} <span className="muted small">{secs(s.seconds_after_start)}</span>
                            </>
                          ) : (
                            ""
                          )}
                        </td>
                        <td className="small">
                          {s.method === "manual" && (
                            <>
                              {s.reason} <span className="muted">— {s.marked_by_name}</span>
                            </>
                          )}
                          {s.day_method === "manual" && s.day_status && (
                            <div className="muted">Day marked {s.day_status} by hand (kept as it is)</div>
                          )}
                        </td>
                        {d.can_manage && (
                          <td className="num">
                            {s.status === "present" ? (
                              <button className="sm ghost danger" onClick={() => mark(s, "absent")}>
                                Remove mark
                              </button>
                            ) : (
                              <button className="sm" onClick={() => mark(s, "present")}>
                                Mark present
                              </button>
                            )}
                          </td>
                        )}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
            <div className="card">
              <h3>Rejected scans</h3>
              {d.attempts.length ? (
                <div className="tablewrap">
                  <table>
                    <thead>
                      <tr>
                        <th>Time</th>
                        <th>Student</th>
                        <th>Why</th>
                        <th>Details</th>
                        <th>Phone / network</th>
                      </tr>
                    </thead>
                    <tbody>
                      {d.attempts.map((a: any, i: number) => (
                        <tr key={i}>
                          <td className="nowrap">{hms(a.at)}</td>
                          <td>
                            {a.student_name} <span className="small muted">{a.roll_no}</span>
                          </td>
                          <td>
                            <span className="badge b-missed">{REASON_LABEL[a.reason] || a.reason}</span>
                          </td>
                          <td className="small">{a.detail}</td>
                          <td className="small muted">
                            {a.device_id ? `…${a.device_id}` : "–"} · {a.ip || "–"}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <EmptyState msg="No rejected scans." ic="shield" />
              )}
            </div>
          </>
        );
      }}
    </Loaded>
  );
}

function ReasonModal({ s, status, sid, close }: { s: any; status: string; sid: number; close: () => void }) {
  const qc = useQueryClient();
  const toast = useToast();
  const [busy, run] = useBusy();
  const [reason, setReason] = useState("");
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        run(async () => {
          try {
            const d = await post(`/api/attendance/sessions/${sid}/marks`, { student_id: s.id, status, reason });
            qc.setQueryData(["qr-session", String(sid)], d);
            qc.invalidateQueries({ predicate: (q) => q.queryKey[0] !== "qr-session" && q.queryKey[0] !== "meta" });
            close();
          } catch (err: any) {
            toast(err.message, "error");
          }
        });
      }}
    >
      <h2>
        {status === "present" ? "Mark" : "Remove"} {s.name} {status === "present" ? "present" : "from present"}
      </h2>
      <p className="muted small">This is recorded as a manual mark, with your name and the reason, in every view and export.</p>
      <div className="field">
        <label>Reason (required)</label>
        <input value={reason} onChange={(e) => setReason(e.target.value)} maxLength={300} required minLength={3}
               placeholder={status === "present" ? "e.g. phone not working, was in class" : "e.g. left after roll call"} />
      </div>
      <div className="modal-actions">
        <button type="button" onClick={close}>
          Cancel
        </button>
        <BusyButton busy={busy} className="primary" disabled={reason.trim().length < 3}>
          {status === "present" ? "Mark present" : "Remove mark"}
        </BusyButton>
      </div>
    </form>
  );
}

// ================================================================ records: QR sessions and days taken by hand, and the register
export function QrRecords({ bid, openDay }: { bid: number; openDay: (day: string) => void }) {
  const today = new Date();
  const ymd = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  const [to, setTo] = useState(ymd(today));
  const [from, setFrom] = useState(ymd(new Date(today.getTime() - 29 * 864e5)));
  const [showReg, setShowReg] = useState(false);
  const qs = `from=${from}&to=${to}`;
  const q = useQuery({ queryKey: ["att-records", bid, from, to], queryFn: () => api<any>(`/api/batches/${bid}/attendance/records?${qs}`) });
  const reg = useQuery({ queryKey: ["att-register", bid, from, to], queryFn: () => api<any>(`/api/batches/${bid}/attendance/register?${qs}`), enabled: showReg });
  return (
    <>
      <div className="card mb">
        <div className="filters">
          <label className="small muted">From</label>
          <input type="date" value={from} max={to} onChange={(e) => e.target.value && setFrom(e.target.value)} style={{ width: "auto" }} />
          <label className="small muted">To</label>
          <input type="date" value={to} min={from} onChange={(e) => e.target.value && setTo(e.target.value)} style={{ width: "auto" }} />
          <span className="spacer" />
          <button className="sm" onClick={() => setShowReg(!showReg)}>
            <Icon n="layers" />
            {showReg ? "Hide register" : "Show register"}
          </button>
          <a className="btn sm" href={`/api/batches/${bid}/attendance/register?${qs}&format=csv`}>
            <Icon n="download" />
            Register CSV
          </a>
        </div>
      </div>
      {showReg && (
        <div className="card mb">
          <h3>Register</h3>
          <Loaded q={reg}>
            {(r) =>
              r.columns.length ? (
                <div className="tablewrap">
                  <table className="reg-table">
                    <thead>
                      <tr>
                        <th>Student</th>
                        {r.columns.map((c: any) => (
                          <th key={c.key} title={c.label} className="reg-col">
                            {c.day.slice(8, 10)}/{c.day.slice(5, 7)}
                            <div className="small muted">{c.method === "qr" ? c.label.slice(11, 16) : "day"}</div>
                          </th>
                        ))}
                        <th className="num">%</th>
                      </tr>
                    </thead>
                    <tbody>
                      {r.students.map((s: any) => (
                        <tr key={s.id}>
                          <td className="nowrap">
                            {s.name} <span className="small muted">{s.roll_no}</span>
                          </td>
                          {r.columns.map((c: any) => (
                            <td key={c.key} className={cls("reg-cell", "reg-" + (s.cells[c.key] || "").replace("*", ""))}>
                              {s.cells[c.key]}
                            </td>
                          ))}
                          <td className="num">
                            <b className={s.pct !== null && s.pct < r.min_pct ? "att-low" : ""}>{pct(s.pct)}</b>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                  <div className="small muted" style={{ marginTop: 8 }}>
                    P present, L late, A absent, LV leave; * marked by hand in a QR session. "day" columns are days taken by hand on the day sheet. The % counts days, as in the
                    reports and scores.
                  </div>
                </div>
              ) : (
                <EmptyState msg="No attendance in these dates." ic="calendar" />
              )
            }
          </Loaded>
        </div>
      )}
      <Loaded q={q}>
        {(d) => (
          <div className="card">
            <h3>Sessions and days</h3>
            {d.records.length ? (
              <div className="tablewrap">
                <table>
                  <thead>
                    <tr>
                      <th>Date</th>
                      <th>Class</th>
                      <th>Method</th>
                      <th>By</th>
                      <th className="num">Present</th>
                      <th className="num">Absent</th>
                      <th />
                    </tr>
                  </thead>
                  <tbody>
                    {d.records.map((r: any) => (
                      <tr key={r.method + (r.id || r.day)}>
                        <td className="nowrap">
                          {fmtDate(r.day)}
                          {r.method === "qr" && <div className="small muted">{r.started_at.slice(11, 16)}</div>}
                        </td>
                        <td>
                          {r.method === "qr" ? r.title : "Day sheet"}
                          {r.open && <span className="badge b-pending" style={{ marginLeft: 6 }}>Open</span>}
                        </td>
                        <td>
                          <MethodBadge m={r.method} />
                        </td>
                        <td className="small">{r.method === "qr" ? r.started_by_name : r.marked_by}</td>
                        <td className="num">
                          {r.present}
                          {r.method === "manual" && r.late ? <span className="small muted"> ({r.late} late)</span> : null} / {r.total}
                        </td>
                        <td className="num">
                          {r.absent}
                          {r.method === "manual" && r.leave ? <span className="small muted"> +{r.leave} leave</span> : null}
                        </td>
                        <td className="num">
                          {r.method === "qr" ? (
                            <Link className="btn sm" to={`/attendance/session/${r.id}`}>
                              Open
                            </Link>
                          ) : (
                            <button className="sm" onClick={() => openDay(r.day)}>
                              Open day
                            </button>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <EmptyState msg="No attendance in these dates." ic="calendar" />
            )}
          </div>
        )}
      </Loaded>
    </>
  );
}

// ================================================================ students: Scan QR
const DEVICE_KEY = "sk_attendance_device";

/** A random id this phone keeps for QR attendance (the server ties a student's account to it). */
function deviceId(): string | null {
  try {
    let v = localStorage.getItem(DEVICE_KEY);
    if (!v) {
      const b = crypto.getRandomValues(new Uint8Array(24));
      v = btoa(String.fromCharCode(...b)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
      localStorage.setItem(DEVICE_KEY, v);
    }
    return v;
  } catch {
    return null;
  }
}

type Result = { ok: boolean; already?: boolean; result?: string; error?: string; marked_at?: string; session?: any };

const RESULT: Record<string, [string, string]> = {
  late: ["Too late", "clock"],
  expired: ["QR expired", "clock"],
  device: ["Wrong phone", "shield"],
  batch: ["Not your batch", "users"],
  invalid: ["Not an attendance code", "alert"],
  removed: ["Mark removed", "alert"],
  rate: ["Slow down", "alert"],
  error: ["Couldn't mark attendance", "alert"],
};

async function send(path: string, body: unknown): Promise<Result> {
  // the scan answer carries a result code with its error, so read it whatever the status
  const res = await fetch(path, {
    method: "POST",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json", "X-CSRF-Token": cookie("sk_csrf") },
    body: JSON.stringify(body),
  });
  const data = await res.json().catch(() => ({}));
  noteSignOut(res.status, data.error);
  if (res.status === 401) {
    signedOutByServer(); // back to the sign-in page, which says why
    throw new ApiError("Please sign in again.", 401);
  }
  if (!res.ok) return { ok: false, result: data.result || "error", error: data.error || "Something went wrong." };
  return data;
}

export function ScanPage() {
  const { user } = useSession();
  const { code: linkCode } = useParams();
  const qc = useQueryClient();
  const [phase, setPhase] = useState<"register" | "scan" | "sending" | "done">("register");
  const [res, setRes] = useState<Result | null>(null);
  const dev = useRef<string | null>(null);

  const submit = async (text: string) => {
    setPhase("sending");
    try {
      const r = await send("/api/attendance/scan", { code: text, device_id: dev.current });
      setRes(r);
      if (r.ok) qc.invalidateQueries({ predicate: (q) => String(q.queryKey[0]).startsWith("my-") });
    } catch (e: any) {
      setRes({ ok: false, result: "error", error: e.message });
    }
    setPhase("done");
    if (navigator.vibrate) navigator.vibrate(80);
  };

  useEffect(() => {
    if (user.role !== "student") return;
    dev.current = deviceId();
    if (!dev.current) {
      setRes({ ok: false, result: "device", error: "This browser won't let the app store data, so it can't be registered. Turn off private browsing and try again." });
      setPhase("done");
      return;
    }
    send("/api/attendance/device", { device_id: dev.current })
      .then((r) => {
        if (!r.ok) {
          setRes(r);
          setPhase("done");
        } else if (linkCode) {
          // don't leave the code in the address bar or history (without telling the router, which would remount this page)
          window.history.replaceState(window.history.state, "", "#/scan");
          submit(linkCode);
        } else setPhase("scan");
      })
      .catch((e) => {
        setRes({ ok: false, result: "error", error: e.message });
        setPhase("done");
      });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  if (user.role !== "student")
    return (
      <div className="card">
        <EmptyState msg={<>Students scan attendance codes here. To take attendance, open <Link to="/attendance?tab=qr">Attendance → QR attendance</Link>.</>} ic="check" />
      </div>
    );
  return (
    <div className="scan-page">
      <div className="head">
        <div>
          <h1>Scan QR</h1>
          <div className="muted">Point your camera at the code on the screen.</div>
        </div>
      </div>
      {phase === "register" && <div className="card empty">Getting ready…</div>}
      {phase === "scan" && <Scanner onCode={submit} />}
      {phase === "sending" && <div className="card empty">Marking your attendance…</div>}
      {phase === "done" && res && <ScanResult r={res} again={() => (setRes(null), setPhase("scan"))} />}
    </div>
  );
}

function ScanResult({ r, again }: { r: Result; again: () => void }) {
  const s = r.session;
  const good = r.ok;
  const [title, ic] = good ? [r.already ? "Already marked" : "You're marked present", "check"] : RESULT[r.result || "error"] || RESULT.error;
  return (
    <div className={cls("card scan-result", good ? "scan-ok" : "scan-bad")} role="status">
      <div className="scan-ic">
        <Icon n={ic} />
      </div>
      <h2>{title}</h2>
      {s && <div className="scan-class">{s.title}</div>}
      {good ? (
        <div className="muted">
          {r.already ? "You were marked present at " : "Marked at "}
          <b>{hms(r.marked_at)}</b> on {fmtDate(r.marked_at?.slice(0, 10))}
        </div>
      ) : (
        <p>{r.error}</p>
      )}
      <div className="row" style={{ justifyContent: "center", marginTop: 14 }}>
        {!good && r.result !== "device" && (
          <button className="primary" onClick={again}>
            Scan again
          </button>
        )}
        <Link className="btn" to="/attendance">
          My attendance
        </Link>
      </div>
    </div>
  );
}

function Scanner({ onCode }: { onCode: (text: string) => void }) {
  const video = useRef<HTMLVideoElement>(null);
  const cb = useRef(onCode);
  cb.current = onCode;
  const [err, setErr] = useState("");
  useEffect(() => {
    let stream: MediaStream | null = null;
    let stopped = false;
    let timer = 0;
    const canvas = document.createElement("canvas");
    const ctx = canvas.getContext("2d", { willReadFrequently: true });
    const found = (text: string) => {
      stopped = true;
      stream?.getTracks().forEach((t) => t.stop());
      cb.current(text);
    };
    (async () => {
      if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia) {
        setErr("The camera only works when the app is opened over https://. Ask your institute for the https link.");
        return;
      }
      try {
        stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: { ideal: "environment" } }, audio: false });
      } catch (e: any) {
        setErr(
          e?.name === "NotAllowedError"
            ? "Camera permission was refused. Allow the camera for this site in your browser's settings, then try again."
            : "The camera couldn't be started. Close other apps using it and try again.",
        );
        return;
      }
      if (stopped) {
        stream.getTracks().forEach((t) => t.stop());
        return;
      }
      const v = video.current!;
      v.srcObject = stream;
      await v.play().catch(() => {});
      // the browser's own QR reader where it has one (Chrome on Android); jsQR otherwise (iPhone)
      let detector: any = null;
      const BD = (window as any).BarcodeDetector;
      if (BD) {
        try {
          const formats: string[] | undefined = await BD.getSupportedFormats?.();
          if (!formats || formats.includes("qr_code")) detector = new BD({ formats: ["qr_code"] });
        } catch {
          detector = null;
        }
      }
      const jsQR = detector ? null : (await import("jsqr")).default;
      const scanFrame = async () => {
        if (stopped) return;
        if (v.readyState >= 2 && v.videoWidth) {
          try {
            if (detector) {
              const codes = await detector.detect(v);
              if (codes?.[0]?.rawValue) return found(codes[0].rawValue);
            } else if (jsQR && ctx) {
              const scale = Math.min(1, 720 / Math.max(v.videoWidth, v.videoHeight));
              canvas.width = Math.round(v.videoWidth * scale);
              canvas.height = Math.round(v.videoHeight * scale);
              ctx.drawImage(v, 0, 0, canvas.width, canvas.height);
              const img = ctx.getImageData(0, 0, canvas.width, canvas.height);
              const hit = jsQR(img.data, img.width, img.height, { inversionAttempts: "dontInvert" });
              if (hit?.data) return found(hit.data);
            }
          } catch {
            /* a frame that couldn't be read: try the next one */
          }
        }
        timer = window.setTimeout(scanFrame, 120);
      };
      scanFrame();
    })();
    return () => {
      stopped = true;
      clearTimeout(timer);
      stream?.getTracks().forEach((t) => t.stop());
    };
  }, []);
  if (err)
    return (
      <div className="card scan-result scan-bad">
        <div className="scan-ic">
          <Icon n="alert" />
        </div>
        <h2>Camera not available</h2>
        <p>{err}</p>
      </div>
    );
  return (
    <div className="scan-box">
      <video ref={video} playsInline muted aria-label="Camera" />
      <div className="scan-frame" aria-hidden="true" />
    </div>
  );
}

// ================================================================ students: their QR classes
export function MyQrSessions() {
  const q = useQuery({ queryKey: ["my-qr-sessions"], queryFn: () => api<any>("/api/me/attendance/sessions") });
  const d = q.data;
  if (!d || !d.sessions.length) return null;
  return (
    <div className="card mb">
      <h3>QR classes</h3>
      <div className="tablewrap">
        <table>
          <thead>
            <tr>
              <th>Class</th>
              <th>Result</th>
              <th>Scanned</th>
            </tr>
          </thead>
          <tbody>
            {d.sessions.map((s: any) => (
              <tr key={s.id}>
                <td>
                  {s.batch_name}
                  {s.subject ? ` · ${s.subject}` : ""}
                  <div className="small muted">{fmtDT(s.started_at)}</div>
                </td>
                <td>
                  <span className={"badge " + (s.status === "present" ? "b-evaluated" : "b-missed")}>{s.status === "present" ? "Present" : "Absent"}</span>{" "}
                  {s.method === "manual" && <MethodBadge m="manual" />}
                </td>
                <td className="small">{s.status === "present" ? `${hms(s.marked_at)} ${secs(s.seconds_after_start)}` : "–"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
