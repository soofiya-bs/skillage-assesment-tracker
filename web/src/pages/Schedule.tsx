import { useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import { useChanged, useSession } from "../auth";
import { Icon } from "../components/Icon";
import { useModal, useToast } from "../components/overlay";
import { BusyButton, Loaded, useBusy } from "../components/ui";
import { formData, api, del, post } from "../lib/api";
import { cls, fmtDate, time, ymd } from "../lib/format";
import { BatchOptions } from "./manageModals";

// suggested slots come from Settings (one list for online batches, one for offline), narrowed to the
// batch's timing: morning batches get slots starting before 1 pm, afternoon batches the ones from noon
function slotsFor(b: { mode?: string; timing?: string | null } | undefined, settings: { slots_online?: unknown; slots_offline?: unknown; [k: string]: unknown }): string {
  const all = String((b && b.mode === "online" ? settings.slots_online : settings.slots_offline) || "")
    .split(",")
    .map((x) => x.trim())
    .filter(Boolean);
  const start = (x: string) => Number(x.slice(0, 2)) + Number(x.slice(3, 5)) / 60;
  const fit = all.filter((x) => (b?.timing === "morning" ? start(x) < 13 : b?.timing === "afternoon" ? start(x) >= 12 : true));
  return (fit.length ? fit : all).join(", ");
}

export function Schedule() {
  const { user, meta, isStaff, isHead } = useSession();
  const { open, confirm } = useModal();
  const toast = useToast();
  const changed = useChanged();
  const [qs, setQs] = useSearchParams();
  const base = qs.get("week") ? new Date(qs.get("week") + "T00:00") : new Date();
  const mon = new Date(base);
  mon.setDate(base.getDate() - ((base.getDay() + 6) % 7));
  mon.setHours(0, 0, 0, 0);
  const end = new Date(mon);
  end.setDate(mon.getDate() + 7);
  const bid = qs.get("batch_id") || "";
  const p = new URLSearchParams({ from: ymd(mon), to: ymd(end) });
  if (bid) p.set("batch_id", bid);
  const q = useQuery({ queryKey: ["events", p.toString()], queryFn: () => api<any[]>("/api/events?" + p), placeholderData: keepPreviousData });
  const shift = (n: number) => {
    const d = new Date(mon);
    d.setDate(mon.getDate() + n * 7);
    const s = new URLSearchParams({ week: ymd(d) });
    if (bid) s.set("batch_id", bid);
    setQs(s);
  };
  const canGen = ["admin", "academic_head", "dept_head", "mentor"].includes(user.role);
  return (
    <Loaded q={q}>
      {(evs) => {
        const sundayEv = (e: any) => new Date(e.start_at.replace(" ", "T")).getDay() === 0;
        const withSun = evs.some(sundayEv) || meta.batches.some((b) => String(b.class_days || "").split(",").includes("6"));
        const days = [...Array(withSun ? 7 : 6)].map((_, i) => {
          const d = new Date(mon);
          d.setDate(mon.getDate() + i);
          return d;
        });
        const today = ymd(new Date());
        return (
          <>
            <div className="head">
              <div>
                <h1>Timetable &amp; meetings</h1>
                <div className="muted">Week of {mon.toLocaleDateString("en-IN", { day: "numeric", month: "long", year: "numeric" })}</div>
              </div>
              <div className="row">
                {canGen && (
                  <button onClick={() => open((close) => <TimetableModal week={ymd(mon)} close={close} />)}>
                    <Icon n="bolt" />
                    Auto-generate timetable
                  </button>
                )}
                {isStaff && (
                  <button className="primary" onClick={() => open((close) => <EventModal close={close} />)}>
                    <Icon n="plus" />
                    Schedule class / meeting
                  </button>
                )}
              </div>
            </div>
            <div className="card mb">
              <div className="filters">
                <div className="seg">
                  <button aria-label="Previous week" onClick={() => shift(-1)}>
                    <Icon n="left" />
                  </button>
                  <button onClick={() => setQs(bid ? { batch_id: bid } : {})}>This week</button>
                  <button aria-label="Next week" onClick={() => shift(1)}>
                    <Icon n="right" />
                  </button>
                </div>
                {user.role !== "student" && (
                  <select
                    value={bid}
                    onChange={(e) => {
                      const s = new URLSearchParams({ week: ymd(mon) });
                      if (e.target.value) s.set("batch_id", e.target.value);
                      setQs(s);
                    }}
                  >
                    <BatchOptions meta={meta} all />
                  </select>
                )}
              </div>
            </div>
            <div className={cls("week", withSun && "w7")}>
              {days.map((d) => {
                const key = ymd(d),
                  items = evs.filter((e) => e.start_at.slice(0, 10) === key);
                return (
                  <div key={key} className={cls("day", key === today && "today")}>
                    <h4>{d.toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short" })}</h4>
                    {items.length ? (
                      items.map((e) => (
                        <div key={e.id} className={"ev " + e.kind}>
                          {isStaff && (e.created_by === user.id || isHead) && (
                            <button
                              className="x"
                              title="Delete"
                              aria-label="Delete"
                              onClick={() =>
                                confirm("Remove this booking?", `"${e.title}" will be removed from the timetable.`, "Remove", async () => {
                                  await del("/api/events/" + e.id);
                                  toast("Removed from timetable");
                                  changed();
                                })
                              }
                            >
                              <Icon n="x" />
                            </button>
                          )}
                          <b>
                            {time(e.start_at)}–{time(e.end_at)} {e.title}
                          </b>
                          {e.batch_name || e.department_name || "All"}
                          {e.host_name ? " · " + e.host_name : ""}
                          {e.location && <div className="muted">{e.location}</div>}
                        </div>
                      ))
                    ) : (
                      <div className="small muted">Free</div>
                    )}
                  </div>
                );
              })}
            </div>
          </>
        );
      }}
    </Loaded>
  );
}

function EventModal({ close }: { close: () => void }) {
  const { user, meta } = useSession();
  const toast = useToast();
  const changed = useChanged();
  const [busy, run] = useBusy();
  const [conflicts, setConflicts] = useState<any[] | null>(null);
  return (
    <>
      <h2>Schedule a class, meeting or event</h2>
      <div>
        {conflicts && (
          <div className="warnbox">
            <b>Clash detected</b>
            {conflicts.map((c, i) => (
              <div key={i}>
                {c.reason}: {c.title} {time(c.start_at)}–{time(c.end_at)}
              </div>
            ))}
            <div className="small">Change the time, or press "Book anyway".</div>
          </div>
        )}
      </div>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          const v = formData(e.currentTarget);
          run(async () => {
            if (v.end_at <= v.start_at) return toast("End time must be after the start time.", "error");
            try {
              const r = await post("/api/events", { ...v, force: !!conflicts });
              if (!r.created) return setConflicts(r.conflicts);
              close();
              toast("Scheduled");
              changed();
            } catch (err: any) {
              toast(err.message, "error");
            }
          });
        }}
      >
        <div className="form-grid">
          <div className="field" style={{ gridColumn: "1/-1" }}>
            <label>Title</label>
            <input name="title" required />
          </div>
          <div className="field">
            <label>Type</label>
            <select name="kind">
              <option value="class">Class</option>
              <option value="meeting">Meeting</option>
              <option value="exam">Exam</option>
              <option value="event">Event</option>
            </select>
          </div>
          <div className="field">
            <label>Batch (optional)</label>
            <select name="batch_id">
              <option value="">— none / staff —</option>
              <BatchOptions meta={meta} />
            </select>
          </div>
          <div className="field">
            <label>Host / faculty</label>
            <select name="host_id">
              <option value={user.id}>Me</option>
              {meta.staff.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name} ({s.role})
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label>Department (for dept-wide)</label>
            <select name="department_id">
              <option value="">—</option>
              {meta.departments.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.name}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label>Start</label>
            <input name="start_at" type="datetime-local" required />
          </div>
          <div className="field">
            <label>End</label>
            <input name="end_at" type="datetime-local" required />
          </div>
          <div className="field" style={{ gridColumn: "1/-1" }}>
            <label>Location / meeting link</label>
            <input name="location" placeholder="Room 3 or https://meet…" />
          </div>
        </div>
        <div className="modal-actions">
          <button type="button" onClick={close}>
            Cancel
          </button>
          <BusyButton busy={busy} className="primary">
            <Icon n={conflicts ? "alert" : "check"} />
            {conflicts ? "Book anyway" : "Save"}
          </BusyButton>
        </div>
      </form>
    </>
  );
}

const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

function TimetableModal({ week, close }: { week: string; close: () => void }) {
  const { meta } = useSession();
  const toast = useToast();
  const changed = useChanged();
  const [pvBusy, runPv] = useBusy();
  const [cmBusy, runCm] = useBusy();
  const defaults = (batchId: string) => {
    const b = meta.batches.find((x) => String(x.id) === batchId);
    const d = b && b.class_days ? String(b.class_days).split(",").map(Number) : [0, 1, 2, 3, 4];
    const fb = meta.faculty_batches.filter((x) => String(x.batch_id) === batchId);
    return {
      // suggested slots come from Settings (one list for online batches, one for offline)
      slots: slotsFor(b, meta.settings),
      days: d,
      fb,
      sessions: fb.map(() => 2),
    };
  };
  const [batch, setBatch] = useState(String(meta.batches[0]?.id ?? ""));
  const [weekStart, setWeekStart] = useState(week);
  const [st, setSt] = useState(() => defaults(String(meta.batches[0]?.id ?? "")));
  const [plan, setPlan] = useState<any | null>(null);
  const changeBatch = (v: string) => {
    setBatch(v);
    setSt(defaults(v));
    setPlan(null);
  };
  const body = (commit: boolean) => ({
    batch_id: +batch,
    week_start: weekStart,
    commit,
    days: [0, 1, 2, 3, 4, 5, 6].filter((i) => st.days.includes(i)),
    slots: st.slots.split(",").map((s) => s.trim()).filter(Boolean),
    requirements: st.fb.map((x, i) => ({ subject: x.subject, faculty_id: x.faculty_id, sessions: st.sessions[i] })).filter((r) => r.sessions > 0),
  });
  return (
    <>
      <h2>Auto-generate weekly timetable</h2>
      {!meta.batches.length && <div className="warnbox mb">There are no batches yet. Create a batch and assign its teachers first.</div>}
      <p className="small muted">
        Builds a clash-free week for one batch. It checks every faculty member's bookings in all batches, so nobody is double-booked between online and offline batches.
      </p>
      <form onSubmit={(e) => e.preventDefault()}>
        <div className="form-grid">
          <div className="field">
            <label>Batch</label>
            <select value={batch} onChange={(e) => changeBatch(e.target.value)}>
              <BatchOptions meta={meta} />
            </select>
          </div>
          <div className="field">
            <label>Week starting</label>
            <input type="date" value={weekStart} onChange={(e) => setWeekStart(e.target.value)} />
          </div>
        </div>
        <div className="field">
          <label>
            Days <span className="muted">(from the batch's class days)</span>
          </label>
          <div className="row">
            {WEEKDAYS.map((d, i) => (
              <label className="check" key={d}>
                <input
                  type="checkbox"
                  checked={st.days.includes(i)}
                  onChange={(e) => setSt({ ...st, days: e.target.checked ? [...st.days, i] : st.days.filter((x) => x !== i) })}
                />
                {d}
              </label>
            ))}
          </div>
        </div>
        <div className="field">
          <label>Time slots (comma separated)</label>
          <input value={st.slots} onChange={(e) => setSt({ ...st, slots: e.target.value })} />
        </div>
        <div className="field">
          <label>Subjects &amp; sessions per week</label>
          <div>
            {st.fb.length ? (
              st.fb.map((x, i) => (
                <div className="row" style={{ marginBottom: 6 }} key={i}>
                  <span style={{ flex: 1 }}>
                    {x.subject} <span className="muted">· {x.faculty_name}</span>
                  </span>
                  <input
                    type="number"
                    min="0"
                    max="10"
                    style={{ width: 70 }}
                    value={st.sessions[i]}
                    onChange={(e) => setSt({ ...st, sessions: st.sessions.map((s, j) => (j === i ? +e.target.value : s)) })}
                  />
                </div>
              ))
            ) : (
              <div className="muted">No faculty assigned to this batch.</div>
            )}
          </div>
        </div>
        <div>
          {plan && (
            <div className="card mb" style={{ padding: 10 }}>
              <b>{plan.plan.length} sessions placed</b>
              {plan.unplaced.length > 0 && (
                <div className="warnbox" style={{ marginTop: 8 }}>
                  Could not place: {plan.unplaced.map((u: any) => u.subject + " (" + u.faculty_name + ")").join(", ")}. Add slots or days.
                </div>
              )}
              <table>
                <tbody>
                  {plan.plan.map((p: any, i: number) => (
                    <tr key={i}>
                      <td>
                        {p.day} {fmtDate(p.date)}
                      </td>
                      <td>{p.slot}</td>
                      <td>{p.subject}</td>
                      <td>{p.faculty_name}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
        <div className="modal-actions">
          <button type="button" onClick={close}>
            Close
          </button>
          <BusyButton
            type="button"
            busy={pvBusy}
            className="dark"
            onClick={() =>
              runPv(async () => {
                try {
                  setPlan(await post("/api/timetable/generate", body(false)));
                } catch (e: any) {
                  toast(e.message, "error");
                }
              })
            }
          >
            Preview
          </BusyButton>
          <BusyButton
            type="button"
            busy={cmBusy}
            className="primary"
            disabled={!plan || !plan.plan.length}
            onClick={() =>
              runCm(async () => {
                try {
                  const r = await post("/api/timetable/generate", body(true));
                  close();
                  toast(`${r.created} classes added`);
                  changed();
                } catch (e: any) {
                  toast(e.message, "error");
                }
              })
            }
          >
            <Icon n="check" />
            Add to timetable
          </BusyButton>
        </div>
      </form>
    </>
  );
}
