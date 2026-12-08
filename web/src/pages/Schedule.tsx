import { useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import { useChanged, useSession } from "../auth";
import { Icon } from "../components/Icon";
import { useModal, useToast } from "../components/overlay";
import { BusyButton, Loaded, useBusy } from "../components/ui";
import { api, del, post } from "../lib/api";
import { cls, fmtDate, time, ymd } from "../lib/format";
import { BatchOptions } from "./manageModals";
import { SlotEditor, TimeInput } from "../components/TimeInput";
import { addMinutes, dayPlanFor, fmt12, fmtDuration, fromMinutes, parseSlots, PlanItem, Slot, slotsText, toMinutes } from "../lib/time";

// suggested slots come from Settings (one list for online batches, one for offline), narrowed to the
// batch's timing: morning batches get slots starting before 1 pm, afternoon batches the ones from noon
export function slotsFor(b: { mode?: string; timing?: string | null } | undefined, settings: { slots_online?: unknown; slots_offline?: unknown; [k: string]: unknown }): string {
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
                  <button className="primary" onClick={() => open((close) => <EventModal close={close} batchId={bid} />)}>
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
                    <h4>
                      {d.toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short" })}
                      {isStaff && key >= today && (
                        <button className="day-add" title="Schedule on this day" aria-label={`Schedule on ${key}`} onClick={() => open((close) => <EventModal close={close} day={key} batchId={bid} />)}>
                          <Icon n="plus" />
                        </button>
                      )}
                    </h4>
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
                            {!!e.extra && <span className="ev-tag">Extra</span>}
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

const KINDS: [string, string][] = [
  ["class", "Class"],
  ["activity", "Activity hour"],
  ["meeting", "Meeting"],
  ["exam", "Exam"],
  ["event", "Event"],
];
const DURATIONS = [30, 45, 60, 90, 120, 150];
const KIND_LABEL: Record<string, string> = { class: "Class", activity: "Activity hour" };

/** The next quarter hour from now, e.g. 10:07 → 10:15 (between 8 am and 7 pm, otherwise 9:30 am). */
function nextQuarter() {
  const n = new Date();
  const m = Math.ceil((n.getHours() * 60 + n.getMinutes()) / 15) * 15;
  return m >= 8 * 60 && m <= 19 * 60 ? fromMinutes(m) : "09:30";
}

function EventModal({ close, day, batchId, kind, extra }: { close: () => void; day?: string; batchId?: string; kind?: string; extra?: boolean }) {
  const { user, meta } = useSession();
  const toast = useToast();
  const changed = useChanged();
  const [busy, run] = useBusy();
  const [conflicts, setConflicts] = useState<any[] | null>(null);
  const [f, setF] = useState(() => {
    const start = nextQuarter();
    return { title: kind === "activity" ? "Activity hour" : "", kind: kind || "class", batch_id: batchId || "", host_id: String(user.id), department_id: "", date: day || ymd(new Date()), start, end: addMinutes(start, 60), location: "", subject: "", extra: !!extra };
  });
  const set = (x: Partial<typeof f>) => {
    setF((o) => ({ ...o, ...x }));
    setConflicts(null); // anything changed: check for clashes again before booking
  };
  const len = f.start && f.end ? toMinutes(f.end) - toMinutes(f.start) : 0;
  const batch = meta.batches.find((b) => String(b.id) === f.batch_id);
  // the batch timing's regular day (Settings → day plan) for the chosen date, else the usual slots
  const plan = dayPlanFor(batch, meta.settings);
  const hasPlan = Object.keys(plan).length > 0;
  const weekday = f.date ? (new Date(f.date + "T00:00").getDay() + 6) % 7 : -1;
  const planToday: PlanItem[] = plan[weekday] || [];
  const slots = hasPlan ? [] : parseSlots(slotsFor(batch, meta.settings));
  const sessionKind = f.kind === "class" || f.kind === "activity";
  const inPlan = planToday.some((x) => x.kind === f.kind && x.start === f.start && x.end === f.end);
  const pickPlan = (x: PlanItem) =>
    set({
      kind: x.kind,
      start: x.start,
      end: x.end,
      extra: false,
      title: x.kind === "activity" && (!f.title || f.title === f.subject) ? "Activity hour" : x.kind === "class" && f.title === "Activity hour" ? f.subject : f.title,
    });
  const teaching = meta.faculty_batches.filter((x) => String(x.batch_id) === f.batch_id);
  const modules = [...new Set([...meta.batch_subjects.filter((x) => String(x.batch_id) === f.batch_id).map((x) => x.subject), ...teaching.map((x) => x.subject)])].sort();
  const pickModule = (subject: string) => {
    const who = teaching.filter((x) => x.subject === subject);
    // the module's teacher hosts it, when there is exactly one
    const title = !f.title || f.title === f.subject ? subject : f.title;
    set(who.length === 1 ? { subject, host_id: String(who[0].faculty_id), title } : { subject, title });
  };
  const dayLabel = f.date ? new Date(f.date + "T00:00").toLocaleDateString("en-IN", { weekday: "long", day: "numeric", month: "long" }) : "";
  const tomorrow = (() => {
    const d = new Date();
    d.setDate(d.getDate() + 1);
    return ymd(d);
  })();
  return (
    <>
      <h2>Schedule a class, meeting or event</h2>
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
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (!f.start || !f.end) return toast("Type the start and end time, e.g. 9:30 or 2 pm.", "error");
          if (len <= 0) return toast("End time must be after the start time.", "error");
          run(async () => {
            try {
              const { date, start, end, subject, extra, ...rest } = f;
              const r = await post("/api/events", { ...rest, subject: rest.kind === "class" ? subject : "", extra: sessionKind && !!f.batch_id && extra, start_at: `${date} ${start}`, end_at: `${date} ${end}`, force: !!conflicts });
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
        <div className="field">
          <label htmlFor="ev-title">Title</label>
          <input id="ev-title" required value={f.title} onChange={(e) => set({ title: e.target.value })} placeholder="e.g. SEO basics, Parents' meeting" />
        </div>
        <div className="field">
          <label>Type</label>
          <div className="seg">
            {KINDS.map(([k, l]) => (
              <button
                type="button"
                key={k}
                className={cls(f.kind === k && "on")}
                onClick={() => set(k === "activity" && !f.title ? { kind: k, title: "Activity hour" } : k !== "activity" && f.title === "Activity hour" ? { kind: k, title: "" } : { kind: k })}
              >
                {l}
              </button>
            ))}
          </div>
        </div>
        <div className="form-grid">
          <div className="field">
            <label htmlFor="ev-batch">Batch</label>
            <select id="ev-batch" value={f.batch_id} onChange={(e) => set({ batch_id: e.target.value, subject: "" })}>
              <option value="">None (staff / whole department)</option>
              <BatchOptions meta={meta} />
            </select>
          </div>
          <div className="field">
            <label htmlFor="ev-host">Host / faculty</label>
            <select id="ev-host" value={f.host_id} onChange={(e) => set({ host_id: e.target.value })}>
              <option value={user.id}>Me</option>
              {meta.staff
                .filter((x) => x.id !== user.id)
                .map((x) => (
                  <option key={x.id} value={x.id}>
                    {x.name} ({x.role})
                  </option>
                ))}
            </select>
          </div>
          {f.kind === "class" && !!f.batch_id && (
            <div className="field">
              <label htmlFor="ev-module">Module</label>
              <select id="ev-module" value={f.subject} onChange={(e) => pickModule(e.target.value)}>
                <option value="">{modules.length ? "Choose the module this class covers" : "No modules set for this batch"}</option>
                {modules.map((m) => (
                  <option key={m} value={m}>
                    {m}
                  </option>
                ))}
              </select>
              <div className="small muted">Counts towards the modules covered this month, which the faculty then rates.</div>
            </div>
          )}
          {!f.batch_id && (
            <div className="field">
              <label htmlFor="ev-dept">Department (optional)</label>
              <select id="ev-dept" value={f.department_id} onChange={(e) => set({ department_id: e.target.value })}>
                <option value="">All</option>
                {meta.departments.map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.name}
                  </option>
                ))}
              </select>
            </div>
          )}
        </div>
        <div className="when">
          <div className="field">
            <label htmlFor="ev-date">Date</label>
            <input id="ev-date" type="date" required value={f.date} onChange={(e) => set({ date: e.target.value })} />
            <div className="chips quick">
              <button type="button" className={cls("chip", f.date === ymd(new Date()) && "on")} onClick={() => set({ date: ymd(new Date()) })}>
                Today
              </button>
              <button type="button" className={cls("chip", f.date === tomorrow && "on")} onClick={() => set({ date: tomorrow })}>
                Tomorrow
              </button>
            </div>
          </div>
          <div className="field">
            <label htmlFor="ev-start">Starts</label>
            <TimeInput
              id="ev-start"
              required
              value={f.start}
              onChange={(v) => set(v && f.start && len > 0 ? { start: v, end: addMinutes(v, len) } : { start: v })} // keep the length
            />
          </div>
          <div className="field">
            <label htmlFor="ev-end">Ends</label>
            <TimeInput id="ev-end" required value={f.end} onChange={(v) => set({ end: v })} invalid={!!f.start && !!f.end && len <= 0} />
          </div>
        </div>
        <div className="field">
          <div className="chips quick">
            <span className="small muted">Length</span>
            {DURATIONS.map((d) => (
              <button type="button" key={d} className={cls("chip", len === d && "on")} disabled={!f.start} onClick={() => set({ end: addMinutes(f.start, d) })}>
                {fmtDuration(d)}
              </button>
            ))}
          </div>
          {hasPlan && (
            <div className="chips quick">
              <span className="small muted">
                {batch!.name} on {f.date ? new Date(f.date + "T00:00").toLocaleDateString("en-IN", { weekday: "long" }) : "this day"}
              </span>
              {planToday.length ? (
                planToday.map((x) => (
                  <button type="button" key={x.kind + x.start} className={cls("chip", f.kind === x.kind && f.start === x.start && f.end === x.end && "on")} onClick={() => pickPlan(x)}>
                    {KIND_LABEL[x.kind]} {fmt12(x.start)} – {fmt12(x.end)}
                  </button>
                ))
              ) : (
                <span className="small muted">no regular sessions (anything booked is extra)</span>
              )}
            </div>
          )}
          {slots.length > 0 && (
            <div className="chips quick">
              <span className="small muted">{batch ? `${batch.name} slots` : "Usual slots"}</span>
              {slots.map((x) => (
                <button type="button" key={x.start} className={cls("chip", f.start === x.start && f.end === x.end && "on")} onClick={() => set({ start: x.start, end: x.end })}>
                  {fmt12(x.start)} – {fmt12(x.end)}
                </button>
              ))}
            </div>
          )}
        </div>
        <div className={cls("when-sum", len <= 0 && "bad")}>
          <Icon n="calendar" />
          {f.start && f.end && len > 0 ? (
            <span>
              <b>{dayLabel}</b> · {fmt12(f.start)} – {fmt12(f.end)} <span className="muted">({fmtDuration(len)})</span>
            </span>
          ) : (
            <span>{f.start && f.end ? "The end time is before the start time." : "Type a start and end time, e.g. 9:30 or 2 pm."}</span>
          )}
        </div>
        {sessionKind && !!f.batch_id && (
          <label className="check mb">
            <input type="checkbox" checked={f.extra} onChange={(e) => set({ extra: e.target.checked })} />
            Extra {f.kind === "activity" ? "activity hour" : "class"}{" "}
            <span className="small muted">
              (beyond the batch's regular day{hasPlan && !inPlan && !f.extra ? "; this time isn't one of its regular sessions" : ""})
            </span>
          </label>
        )}
        <div className="field">
          <label htmlFor="ev-loc">Location / meeting link</label>
          <input id="ev-loc" value={f.location} onChange={(e) => set({ location: e.target.value })} placeholder="Room 3 or https://meet…" />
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
const TIMING_WORD: Record<string, string> = { morning: "morning", afternoon: "afternoon", full_day: "full-day" };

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
      slots: parseSlots(slotsFor(b, meta.settings)) as Slot[],
      days: d,
      fb,
      sessions: fb.map(() => 2),
      // a batch whose timing has a day plan (Settings) follows it: each day's class times and activity hours
      usePlan: Object.keys(dayPlanFor(b, meta.settings)).length > 0,
      activity: true,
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
    slots: slotsText(st.slots.filter((s) => s.start && s.end && s.end > s.start)).split(", ").filter(Boolean),
    requirements: st.fb.map((x, i) => ({ subject: x.subject, faculty_id: x.faculty_id, sessions: st.sessions[i] })).filter((r) => r.sessions > 0),
    use_day_plan: st.usePlan,
    activity_hours: st.activity,
  });
  const curBatch = meta.batches.find((x) => String(x.id) === batch);
  const dayPlan = dayPlanFor(curBatch, meta.settings);
  const hasPlan = Object.keys(dayPlan).length > 0;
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
        {hasPlan && (
          <div className="field">
            <label className="check">
              <input type="checkbox" checked={st.usePlan} onChange={(e) => setSt({ ...st, usePlan: e.target.checked })} />
              Follow the {TIMING_WORD[curBatch?.timing || "full_day"]} day plan <span className="muted">(Settings)</span>
            </label>
            {st.usePlan && (
              <>
                <div className="small muted" style={{ margin: "4px 0 6px" }}>
                  {WEEKDAYS.map((d, i) =>
                    st.days.includes(i) ? (
                      <div key={d}>
                        <b>{d}</b>: {(dayPlan[i] || []).map((x) => `${x.kind === "activity" ? "Activity hour" : "Class"} ${fmt12(x.start)}–${fmt12(x.end)}`).join(", ") || "no regular sessions"}
                      </div>
                    ) : null,
                  )}
                </div>
                <label className="check">
                  <input type="checkbox" checked={st.activity} onChange={(e) => setSt({ ...st, activity: e.target.checked })} />
                  Add the activity hours too <span className="muted">(hosted by that day's class teacher)</span>
                </label>
              </>
            )}
          </div>
        )}
        {!(hasPlan && st.usePlan) && (
          <div className="field">
            <label>
              Time slots <span className="muted">(type times like 9:30 or 2 pm)</span>
            </label>
            <SlotEditor slots={st.slots} onChange={(slots) => setSt({ ...st, slots })} />
          </div>
        )}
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
                      <td>
                        {p.subject}
                        {p.kind === "activity" && <span className="ev-tag">activity</span>}
                      </td>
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
