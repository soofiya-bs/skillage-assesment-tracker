import { useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import { useSession } from "../auth";
import { Icon } from "../components/Icon";
import { useToast } from "../components/overlay";
import { BusyButton, EmptyState, Kpi, Loaded, StudentLink, useBusy } from "../components/ui";
import { api, post } from "../lib/api";
import { cls, fmtDate, fmtDT, pct } from "../lib/format";
import { LateWarning } from "../components/widgets";
import { MyLeaves } from "./Leaves";
import { MethodBadge, MyQrSessions, QrRecords, QrStart } from "./QrAttendance";

const MIN_PCT = 90; // below this, attendance is shown in red (server: reports.ATTENDANCE_MIN_PCT)

// Attendance: one mark per student per day (present / late / absent / leave) with check-in and check-out times.
// Teachers of a batch, its mentor and heads take it; operations can read it; students see their own.

const ST: [string, string, string][] = [
  ["present", "Present", "b-evaluated"],
  ["late", "Late", "b-pending"],
  ["absent", "Absent", "b-missed"],
  ["leave", "Leave", "b-good"],
];
const STATUS_LABEL = Object.fromEntries(ST.map(([k, l]) => [k, l]));
const STATUS_CLASS = Object.fromEntries(ST.map(([k, , c]) => [k, c]));
const nowHM = () => {
  const d = new Date();
  return String(d.getHours()).padStart(2, "0") + ":" + String(d.getMinutes()).padStart(2, "0");
};
const localDay = (d = new Date()) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const addDays = (day: string, n: number) => {
  const d = new Date(day + "T12:00:00");
  d.setDate(d.getDate() + n);
  return localDay(d);
};

export function AttendancePage() {
  const { user } = useSession();
  return user.role === "student" ? <MyAttendance /> : <StaffAttendance />;
}

function StaffAttendance() {
  const { user, isStaff } = useSession();
  const canTakeQr = isStaff; // every teaching role; operations only read
  const [qs, setQs] = useSearchParams();
  const bq = useQuery({ queryKey: ["attendance-batches"], queryFn: () => api<any[]>("/api/attendance/batches") });
  const all = bq.data || [];
  const mine = all.filter((b) => b.mine);
  const batch = qs.get("batch") || String((mine[0] || all[0])?.id ?? "");
  // your own batches by default (a mentor: the batches they mentor); "All batches" adds the other batches they teach in
  const chosen = all.find((b) => String(b.id) === batch);
  const showAll = qs.get("all") === "1" || (!!chosen && !chosen.mine) || !mine.length;
  const list = showAll ? all : mine;
  const tab = ["report", "qr", "records"].includes(qs.get("tab") || "") ? (qs.get("tab") as string) : "take";
  const set = (k: string, v: string) => {
    const n = new URLSearchParams(qs);
    n.set(k, v);
    setQs(n, { replace: true });
  };
  return (
    <>
      <div className="head">
        <div>
          <h1>Attendance</h1>
          <div className="muted">Mark each student present, late, absent or on leave by hand, or let students scan a QR code.</div>
        </div>
        <div className="row" style={{ gap: 10 }}>
          {mine.length > 0 && mine.length < all.length && (
            <label className="check">
              <input
                type="checkbox"
                checked={showAll}
                onChange={(e) => {
                  const n = new URLSearchParams(qs);
                  if (e.target.checked) n.set("all", "1");
                  else {
                    n.delete("all");
                    n.set("batch", String(mine[0].id));
                  }
                  setQs(n, { replace: true });
                }}
              />{" "}
              All batches
            </label>
          )}
          <select value={batch} style={{ maxWidth: 300 }} onChange={(e) => set("batch", e.target.value)} aria-label="Batch">
            {[...new Set(list.map((b) => b.department_name))].map((dn) => (
              <optgroup key={dn} label={dn}>
                {list
                  .filter((b) => b.department_name === dn)
                  .map((b) => (
                    <option key={b.id} value={b.id}>
                      {b.name}
                      {showAll && b.mine ? (user.role === "mentor" ? " (your batch)" : " (yours)") : ""}
                    </option>
                  ))}
              </optgroup>
            ))}
          </select>
        </div>
      </div>
      {chosen && !chosen.mine && mine.length > 0 && (
        <div className="infobox mb">
          {chosen.name} isn't one of your batches{chosen.mentor_name ? ` (mentor: ${chosen.mentor_name})` : ""}. You can still take its attendance.
        </div>
      )}
      <div className="tabs">
        {canTakeQr && (
          <a href="#" className={cls(tab === "qr" && "active")} onClick={(e) => (e.preventDefault(), set("tab", "qr"))}>
            QR attendance
          </a>
        )}
        <a href="#" className={cls(tab === "take" && "active")} onClick={(e) => (e.preventDefault(), set("tab", "take"))}>
          Take attendance
        </a>
        <a href="#" className={cls(tab === "records" && "active")} onClick={(e) => (e.preventDefault(), set("tab", "records"))}>
          Records
        </a>
        <a href="#" className={cls(tab === "report" && "active")} onClick={(e) => (e.preventDefault(), set("tab", "report"))}>
          Report
        </a>
      </div>
      {bq.isLoading ? null : tab === "qr" && canTakeQr ? (
        <QrStart bid={Number(batch)} />
      ) : !batch ? (
        <div className="card">
          <EmptyState msg="You don't have any batches yet." ic="users" />
        </div>
      ) : tab === "take" ? (
        <TakeAttendance key={qs.get("day") || ""} bid={Number(batch)} initialDay={qs.get("day")} />
      ) : tab === "records" ? (
        <QrRecords
          bid={Number(batch)}
          openDay={(day) => {
            const n = new URLSearchParams(qs);
            n.set("tab", "take");
            n.set("day", day);
            setQs(n, { replace: true });
          }}
        />
      ) : (
        <AttendanceReport bid={Number(batch)} />
      )}
    </>
  );
}

type Rec = { id: number; name: string; roll_no: string; late_streak?: number; status: string | null; method?: string | null; check_in: string | null; check_out: string | null; note: string | null; marked_by_name?: string; marked_at?: string };

function TakeAttendance({ bid, initialDay }: { bid: number; initialDay?: string | null }) {
  const toast = useToast();
  const qc = useQueryClient();
  const [busy, run] = useBusy();
  const [day, setDay] = useState(initialDay || localDay());
  const q = useQuery({ queryKey: ["attendance", bid, day], queryFn: () => api<any>(`/api/batches/${bid}/attendance?day=${day}`) });
  const [rows, setRows] = useState<Rec[]>([]);
  const [dirty, setDirty] = useState(false);
  useEffect(() => {
    if (q.data) {
      setRows(q.data.students);
      setDirty(false);
    }
  }, [q.data]);
  const isToday = q.data ? day === q.data.today : day === localDay();
  const patch = (id: number, p: Partial<Rec>) => {
    setRows((rs) => rs.map((r) => (r.id === id ? { ...r, ...p } : r)));
    setDirty(true);
  };
  const choose = (r: Rec, status: string) => {
    if (r.status === status) return patch(r.id, { status: null, check_in: null, check_out: null });
    const attended = status === "present" || status === "late";
    // marking someone present today stamps the current time as their arrival
    patch(r.id, { status, check_in: attended ? r.check_in || (isToday ? nowHM() : null) : null, check_out: attended ? r.check_out : null });
  };
  const counts = Object.fromEntries(ST.map(([k]) => [k, rows.filter((r) => r.status === k).length]));
  const unmarked = rows.filter((r) => !r.status).length;
  const save = () =>
    run(async () => {
      try {
        const records = rows.map((r) => ({ student_id: r.id, status: r.status || "", check_in: r.check_in || "", check_out: r.check_out || "", note: r.note || "" }));
        const res = await post(`/api/batches/${bid}/attendance`, { day, records });
        toast(`Attendance saved for ${fmtDate(day)}: ${res.saved} marked${res.cleared ? `, ${res.cleared} cleared` : ""}.`);
        await qc.invalidateQueries({ queryKey: ["attendance", bid] });
      } catch (e: any) {
        toast(e.message, "error");
      }
    });
  return (
    <Loaded q={q}>
      {(d) => {
        const can = d.can_mark;
        return (
          <div className="card">
            <div className="card-h att-bar">
              <button className="sm ghost" aria-label="Previous day" onClick={() => setDay(addDays(day, -1))}>
                <Icon n="left" />
              </button>
              <input type="date" value={day} max={d.today} onChange={(e) => e.target.value && setDay(e.target.value)} aria-label="Date" style={{ width: "auto" }} />
              <button className="sm ghost" aria-label="Next day" disabled={day >= d.today} onClick={() => setDay(addDays(day, 1))}>
                <Icon n="right" />
              </button>
              {!isToday && (
                <button className="sm" onClick={() => setDay(d.today)}>
                  Today
                </button>
              )}
              {!d.class_day && <span className="badge b-pending">Not a class day for this batch</span>}
              <span className="spacer" />
              {ST.map(([k, l, c]) => (
                <span key={k} className={"badge " + c}>
                  {l} {counts[k]}
                </span>
              ))}
              <span className="badge">Not marked {unmarked}</span>
            </div>
            {!can && <div className="infobox mb">View only: faculty, mentors and heads take attendance.</div>}
            {can && (
              <div className="row mb att-actions">
                <button
                  className="sm"
                  disabled={!unmarked}
                  onClick={() => {
                    setRows(rows.map((r) => (r.status ? r : { ...r, status: "present", check_in: isToday ? nowHM() : r.check_in })));
                    setDirty(true);
                  }}
                >
                  <Icon n="check" />
                  Mark the rest present
                </button>
                {isToday && (
                  <button
                    className="sm"
                    disabled={!rows.some((r) => (r.status === "present" || r.status === "late") && !r.check_out)}
                    onClick={() => {
                      const t = nowHM();
                      setRows(rows.map((r) => ((r.status === "present" || r.status === "late") && !r.check_out ? { ...r, check_out: t } : r)));
                      setDirty(true);
                    }}
                  >
                    <Icon n="clock" />
                    Check out all now
                  </button>
                )}
                <span className="spacer" />
                <BusyButton busy={busy} className="primary" onClick={save} disabled={!dirty}>
                  <Icon n="check" />
                  Save attendance
                </BusyButton>
              </div>
            )}
            {rows.length ? (
              <div className="tablewrap grade-wrap">
                <table className="att-table">
                  <thead>
                    <tr>
                      <th>Student</th>
                      <th>Status</th>
                      <th>Check-in</th>
                      <th>Check-out</th>
                      <th>Note</th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((r) => {
                      const attended = r.status === "present" || r.status === "late";
                      return (
                        <tr key={r.id}>
                          <td>
                            <StudentLink id={r.id}>{r.name}</StudentLink>
                            {(r.late_streak || 0) >= d.late_warn_days && (
                              <span className="badge b-missed att-flag" title="Late on their most recent days in a row">
                                Late {r.late_streak} days in a row
                              </span>
                            )}
                            <div className="small muted" title={r.marked_at ? `Marked by ${r.marked_by_name || "?"}, ${fmtDT(r.marked_at)}` : undefined}>
                              {r.roll_no}
                              {r.marked_at ? ` · marked ${r.marked_at.slice(11, 16)}` : ""}
                              {r.method === "qr" && (
                                <>
                                  {" "}
                                  <MethodBadge m="qr" />
                                </>
                              )}
                            </div>
                          </td>
                          <td>
                            {can ? (
                              <div className="seg att-seg" role="group" aria-label={`Status for ${r.name}`}>
                                {ST.map(([k, l]) => (
                                  <button key={k} type="button" className={cls(r.status === k && "on", "att-" + k)} aria-pressed={r.status === k} onClick={() => choose(r, k)}>
                                    {l}
                                  </button>
                                ))}
                              </div>
                            ) : r.status ? (
                              <span className={"badge " + STATUS_CLASS[r.status]}>{STATUS_LABEL[r.status]}</span>
                            ) : (
                              <span className="muted">–</span>
                            )}
                          </td>
                          <td>
                            <TimeCell can={can && attended} v={r.check_in} label={`Check-in for ${r.name}`} onChange={(v) => patch(r.id, { check_in: v })} />
                          </td>
                          <td>
                            <TimeCell can={can && attended} v={r.check_out} label={`Check-out for ${r.name}`} onChange={(v) => patch(r.id, { check_out: v })} />
                          </td>
                          <td>
                            {can ? (
                              <input value={r.note || ""} maxLength={200} placeholder="optional" aria-label={`Note for ${r.name}`} onChange={(e) => patch(r.id, { note: e.target.value })} />
                            ) : (
                              <span className="small">{r.note || ""}</span>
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
          </div>
        );
      }}
    </Loaded>
  );
}

function TimeCell({ can, v, label, onChange }: { can: boolean; v: string | null; label: string; onChange: (v: string | null) => void }) {
  if (!can) return <span className={v ? "" : "muted"}>{v || "–"}</span>;
  return (
    <div className="row" style={{ gap: 4, flexWrap: "nowrap" }}>
      <input type="time" value={v || ""} aria-label={label} style={{ width: 110 }} onChange={(e) => onChange(e.target.value || null)} />
      <button type="button" className="sm ghost" title="Now" aria-label={`${label}: now`} onClick={() => onChange(nowHM())}>
        <Icon n="clock" />
      </button>
    </div>
  );
}

function AttendanceReport({ bid }: { bid: number }) {
  const [to, setTo] = useState(localDay());
  const [from, setFrom] = useState(addDays(localDay(), -29));
  const q = useQuery({ queryKey: ["attendance-report", bid, from, to], queryFn: () => api<any>(`/api/batches/${bid}/attendance/report?from=${from}&to=${to}`) });
  return (
    <>
      <div className="card mb">
        <div className="filters">
          <label className="small muted">From</label>
          <input type="date" value={from} max={to} onChange={(e) => e.target.value && setFrom(e.target.value)} style={{ width: "auto" }} />
          <label className="small muted">To</label>
          <input type="date" value={to} min={from} onChange={(e) => e.target.value && setTo(e.target.value)} style={{ width: "auto" }} />
          <span className="small muted">Leave days don't count against attendance.</span>
        </div>
      </div>
      <Loaded q={q}>
        {(r) => (
          <>
            <div className="kpis">
              <Kpi ic="calendar" l="Days taken" v={r.days.length} />
              <Kpi ic="check" l="Attendance" v={<span className={r.summary.pct !== null && r.summary.pct < r.min_pct ? "att-low" : ""}>{pct(r.summary.pct)}</span>} />
              <Kpi ic="clock" l="Late marks" v={r.summary.late} alert={r.summary.late > 0} />
              <Kpi ic="alert" l="Absences" v={r.summary.absent} alert={r.summary.absent > 0} />
            </div>
            <div className="card mb">
              <h3>By student</h3>
              <div className="tablewrap">
                <table>
                  <thead>
                    <tr>
                      <th>Student</th>
                      <th className="num">Present</th>
                      <th className="num">Late</th>
                      <th className="num">Absent</th>
                      <th className="num">Leave</th>
                      <th className="num">Attendance</th>
                      <th>Earliest / latest check-in</th>
                    </tr>
                  </thead>
                  <tbody>
                    {r.students.map((s: any) => (
                      <tr key={s.id}>
                        <td>
                          <StudentLink id={s.id}>{s.name}</StudentLink>
                          {s.late_streak >= r.late_warn_days && (
                            <span className="badge b-missed att-flag" title="Late on their most recent days in a row">
                              Late {s.late_streak} days in a row
                            </span>
                          )}
                          <div className="small muted">{s.roll_no}</div>
                        </td>
                        <td className="num">{s.present}</td>
                        <td className="num">{s.late}</td>
                        <td className="num">{s.absent}</td>
                        <td className="num">{s.leave}</td>
                        <td className="num">
                          <b className={s.pct !== null && s.pct < r.min_pct ? "att-low" : ""}>{pct(s.pct)}</b>
                        </td>
                        <td>{s.first_in ? `${s.first_in} – ${s.last_in}` : <span className="muted">–</span>}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <div className="small muted" style={{ marginTop: 8 }}>
                Below {r.min_pct}% is shown in red. A warning shows when a student was late {r.late_warn_days} or more days in a row.
              </div>
            </div>
            <div className="card">
              <h3>By day</h3>
              {r.days.length ? (
                <div className="tablewrap">
                  <table>
                    <thead>
                      <tr>
                        <th>Date</th>
                        {ST.map(([k, l]) => (
                          <th key={k} className="num">
                            {l}
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {r.days.map((d: any) => (
                        <tr key={d.day}>
                          <td>{fmtDate(d.day)}</td>
                          {ST.map(([k]) => (
                            <td key={k} className="num">
                              {d[k]}
                            </td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <EmptyState msg="No attendance taken in these dates." ic="calendar" />
              )}
            </div>
          </>
        )}
      </Loaded>
    </>
  );
}

function MyAttendance() {
  const q = useQuery({ queryKey: ["my-attendance"], queryFn: () => api<any>("/api/me/attendance") });
  return (
    <>
      <div className="head">
        <div>
          <h1>My attendance</h1>
          <div className="muted">Your attendance and the times you checked in and out. Apply for leave here; approved leave days don't count against you.</div>
        </div>
        <Link className="btn primary" to="/scan">
          <Icon n="check" />
          Scan QR
        </Link>
      </div>
      <Loaded q={q}>
        {(r) => (
          <>
            <LateWarning a={r.info} you />
            <div className="kpis">
              <Kpi
                ic="check"
                l="Attendance"
                v={<span className={r.summary.pct !== null && r.summary.pct < MIN_PCT ? "att-low" : ""}>{pct(r.summary.pct)}</span>}
                alert={r.summary.pct !== null && r.summary.pct < MIN_PCT}
              />
              <Kpi ic="calendar" l="Present" v={r.summary.present} />
              <Kpi ic="clock" l="Late" v={r.summary.late} />
              <Kpi ic="alert" l="Absent" v={r.summary.absent} />
              <Kpi ic="inbox" l="Leave" v={r.summary.leave} />
            </div>
            <MyLeaves />
            <MyQrSessions />
            <div className="card">
              {r.records.length ? (
                <div className="tablewrap">
                  <table>
                    <thead>
                      <tr>
                        <th>Date</th>
                        <th>Status</th>
                        <th>How</th>
                        <th>Check-in</th>
                        <th>Check-out</th>
                        <th>Note</th>
                      </tr>
                    </thead>
                    <tbody>
                      {r.records.map((x: any) => (
                        <tr key={x.day + x.batch_name}>
                          <td>{fmtDate(x.day)}</td>
                          <td>
                            <span className={"badge " + STATUS_CLASS[x.status]}>{STATUS_LABEL[x.status]}</span>
                          </td>
                          <td>
                            <MethodBadge m={x.method} />
                          </td>
                          <td>{x.check_in || "–"}</td>
                          <td>{x.check_out || "–"}</td>
                          <td className="small">{x.note || ""}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <EmptyState msg="No attendance recorded yet." ic="calendar" />
              )}
            </div>
          </>
        )}
      </Loaded>
    </>
  );
}
