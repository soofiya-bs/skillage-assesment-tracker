import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useAuth, useSession } from "../auth";
import { Icon } from "./Icon";
import { Badge, Bar, EmptyState, StudentLink, Trend } from "./ui";
import { cls, fmtDate, fmtDT, num, pct, time, ymd } from "../lib/format";

// live date / day / time
export function Clock() {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const t = setInterval(() => setNow(new Date()), 1000);
    return () => clearInterval(t);
  }, []);
  const t = now.toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: true }).toUpperCase();
  const day = now.toLocaleDateString("en-IN", { weekday: "long" });
  const date = now.toLocaleDateString("en-IN", { day: "numeric", month: "long", year: "numeric" });
  return (
    <div className="clock" aria-label="Current date and time">
      <div className="ck-ico">
        <Icon n="clock" />
      </div>
      <div>
        <div className="ck-time">{t}</div>
        <div className="ck-date">
          <b>{day}</b> · {date}
        </div>
      </div>
    </div>
  );
}

// announcements slide in from the left, pause, and leave to the right, one at a time
export function Ticker({ list }: { list?: any[] }) {
  const [st, setSt] = useState({ i: 0, n: 0 }); // n counts every change so the animation always restarts
  const nav = useNavigate();
  if (!list || !list.length) return null;
  const k = st.i % list.length;
  const a = list[k];
  const go = (d: number) => setSt((x) => ({ i: (x.i + d + list.length) % list.length, n: x.n + 1 }));
  return (
    <div className="ticker" id="ticker" role="region" aria-label="Announcements">
      <Link className="ticker-label" to="/announcements">
        <Icon n="megaphone" />
        <span>Announcements</span>
      </Link>
      <div className="ticker-track" title="Open announcements" onClick={() => nav("/announcements")}>
        {/* a new key restarts the slide animation for each announcement */}
        <div className="ticker-item" id="tkItem" key={st.n} onAnimationEnd={() => go(1)}>
          {a.priority === "high" && <span className="badge">Important</span>}
          <b>{a.title}</b>
          <span className="tk-body">{a.body}</span>
          <span className="tk-meta">
            {a.author || ""} · {fmtDT(a.created_at)}
          </span>
        </div>
      </div>
      <div className="ticker-nav">
        {list.length > 1 && (
          <>
            <button aria-label="Previous announcement" onClick={() => go(-1)}>
              <Icon n="left" />
            </button>
            <span>
              {k + 1} / {list.length}
            </span>
            <button aria-label="Next announcement" onClick={() => go(1)}>
              <Icon n="right" />
            </button>
          </>
        )}
      </div>
    </div>
  );
}

export function Champ({ title, s, sub }: { title: string; s: any; sub?: string }) {
  if (!s)
    return (
      <div className="champ empty-champ">
        <div className="medal">
          <Icon n="trophy" />
        </div>
        <div>
          <div className="t">{title}</div>
          <div className="muted">Not enough data yet</div>
        </div>
      </div>
    );
  return (
    <div className="champ">
      <div className="medal">
        <Icon n="trophy" />
      </div>
      <div style={{ minWidth: 0 }}>
        <div className="t">{title}</div>
        <div className="n">
          <StudentLink id={s.id}>{s.name}</StudentLink>
        </div>
        <div className="small muted">
          {sub || s.batch_name} · score {num(s.score)}
        </div>
      </div>
    </div>
  );
}

// collapse: show only the first N ranks, with a "View more" button for the rest
export function LbTable({ list, showDept = true, collapse = 0 }: { list: any[]; showDept?: boolean; collapse?: number }) {
  const [open, setOpen] = useState(false);
  if (!list.length) return <EmptyState msg="No eligible students yet." ic="trophy" />;
  const extra = collapse && list.length > collapse ? list.length - collapse : 0;
  return (
    <div className={cls("lbwrap", extra && !open && "collapsed")} data-n={collapse} data-total={list.length}>
      <div className="tablewrap">
        <table className="lb">
          <thead>
            <tr>
              <th>#</th>
              <th>Student</th>
              <th>Batch</th>
              {showDept && <th>Department</th>}
              <th className="num">Score</th>
              <th className="num" title="Assignments, class activities and timeliness">Activity hour</th>
              <th className="num" title="Monthly module evaluations">Modules</th>
              <th className="num" title="Days present or late out of the days marked">Attendance</th>
              <th className="num">Trend</th>
            </tr>
          </thead>
          <tbody>
            {list.map((s, i) => (
              <tr key={s.id} className={extra && i >= collapse ? "lb-extra" : ""}>
                <td>
                  <span className={`pos p${s.position}`}>{s.position}</span>
                </td>
                <td>
                  <StudentLink id={s.id}>{s.name}</StudentLink>
                  <div className="small muted">{s.roll_no}</div>
                </td>
                <td>
                  {s.batch_name} <Badge s={s.mode} />
                </td>
                {showDept && <td>{s.department_name}</td>}
                <td className="num">
                  <b>{num(s.score)}</b>
                </td>
                <td className="num">{pct(s.activity_hour_pct)}</td>
                <td className="num">{pct(s.module_pct)}</td>
                <td className="num">{pct(s.attendance_pct)}</td>
                <td className="num">
                  <Trend t={s.trend} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {extra > 0 && (
        <div className="lb-toggle">
          <button className="sm" aria-expanded={open} onClick={() => setOpen(!open)}>
            <Icon n={open ? "up2" : "down"} />
            <span>{open ? `Show top ${collapse} only` : `View more · ranks ${collapse + 1}–${list.length}`}</span>
          </button>
        </div>
      )}
    </div>
  );
}

// activities grouped under a date chip per day
export function EventsList({ evs }: { evs: any[] }) {
  if (!evs.length) return <EmptyState msg="No activities scheduled in the next 7 days." ic="calendar" />;
  const groups: Record<string, any[]> = {};
  evs.forEach((e) => (groups[e.start_at.slice(0, 10)] ||= []).push(e));
  const today = ymd(new Date());
  const tm = new Date();
  tm.setDate(tm.getDate() + 1);
  const tomorrow = ymd(tm);
  return (
    <div className="agenda">
      {Object.entries(groups).map(([day, items]) => {
        const d = new Date(day + "T00:00");
        const name = day === today ? "Today" : day === tomorrow ? "Tomorrow" : d.toLocaleDateString("en-IN", { weekday: "long" });
        return (
          <div key={day} className={cls("evday", day === today && "is-today")}>
            <div className="evday-h">
              <span className="evdate">
                <b>{d.getDate()}</b>
                {d.toLocaleDateString("en-IN", { month: "short" })}
              </span>
              <div>
                <div className="t">{name}</div>
                <div className="small muted">
                  {items.length} {items.length === 1 ? "activity" : "activities"}
                </div>
              </div>
            </div>
            {items.map((e, j) => (
              <div key={e.id ?? j} className={"ev " + e.kind}>
                <div className="ev-time">
                  {time(e.start_at)}–{time(e.end_at)}
                </div>
                <div>
                  <b>{e.title}</b> <Badge s={e.kind} txt={e.kind === "activity" ? "activity hour" : undefined} />
                  <div className="muted">{[e.batch_name, e.host_name, e.location].filter(Boolean).join(" · ")}</div>
                </div>
              </div>
            ))}
          </div>
        );
      })}
    </div>
  );
}

export function ScoreRing({ v }: { v?: number | null }) {
  const x = v || 0;
  const c = x >= 85 ? "#12876f" : x >= 70 ? "#2563a8" : x >= 45 ? "#c2620a" : "#c0392b";
  return (
    <div className="ring" style={{ background: `conic-gradient(${c} ${x * 3.6}deg,#f0ece0 0)` }}>
      <div>
        <div>
          <b>{num(v, 0)}</b>
          <span className="small muted">/ 100</span>
        </div>
      </div>
    </div>
  );
}

/** Warning when a student was late on their most recent days in a row. */
export function LateWarning({ a, you = false }: { a: any; you?: boolean }) {
  if (!a?.late_warning) return null;
  const days = (a.late_days || []).map((d: string) => fmtDate(d)).join(", ");
  return (
    <div className="warnbox att-warn" role="alert">
      <Icon n="alert" />
      <span>
        <b>{you ? "You were" : "Late"} {you ? "late " : ""}{a.late_streak} days in a row</b>
        {days ? ` (${days})` : ""}.{you ? " Please be on time." : " Talk to the student about arriving on time."}
      </span>
    </div>
  );
}

export function ProfileCard({ m }: { m: any }) {
  const { institute } = useAuth();
  const { user } = useSession();
  const cats = Object.entries<number>(m.categories || {}).sort((a, b) => b[1] - a[1]);
  const att = m.attendance;
  return (
    <div className="card">
      <LateWarning a={att} you={user.role === "student"} />
      <div className="row" style={{ gap: 20, alignItems: "flex-start" }}>
        <ScoreRing v={m.composite} />
        <div style={{ flex: 1, minWidth: 220 }}>
          <div className="row">
            <Badge s={m.band} /> {m.eligible ? null : <span className="small muted">Not yet eligible for ranking</span>}
          </div>
          <div className="kpis" style={{ margin: "10px 0 0", gridTemplateColumns: "repeat(auto-fit,minmax(120px,1fr))" }}>
            <div className="kpi plain">
              <div className="l">Batch rank</div>
              <div className="v">
                {m.batch_rank ?? "–"}
                <span className="small muted"> / {m.batch_size || ""}</span>
              </div>
            </div>
            <div className="kpi plain">
              <div className="l">Department rank</div>
              <div className="v">{m.department_rank ?? "–"}</div>
            </div>
            <div className="kpi plain">
              <div className="l">{institute} rank</div>
              <div className="v">{m.overall_rank ?? "–"}</div>
            </div>
            <div className="kpi plain">
              <div className="l">30-day trend</div>
              <div className="v" style={{ fontSize: 20 }}>
                <Trend t={m.trend} />
              </div>
            </div>
          </div>
        </div>
      </div>
      <div className="grid g2" style={{ marginTop: 16 }}>
        <div>
          <h3>Score by category</h3>
          <div className="barrow">
            <span>
              <b>Activity hour</b>
            </span>
            <Bar v={m.activity_hour_pct} />
            <b>{pct(m.activity_hour_pct)}</b>
          </div>
          <div className="barrow">
            <span>
              <b>Modules</b>
            </span>
            <Bar v={m.module_pct} c="green" />
            <b>{pct(m.module_pct)}</b>
          </div>
          <div className="barrow">
            <span>
              <b>Attendance</b>
            </span>
            <Bar v={m.attendance_pct} />
            <b>{pct(m.attendance_pct)}</b>
          </div>
          <div className="small muted mb">
            The overall score blends all three; modules evaluated: {m.module_evals ?? 0}, attendance days marked: {m.attendance_days ?? 0}.
          </div>
          <h3>Activity hour</h3>
          <div className="barrow">
            <span>Assignments</span>
            <Bar v={m.assignment_pct} />
            <b>{pct(m.assignment_pct)}</b>
          </div>
          <div className="barrow">
            <span>Class activities</span>
            <Bar v={m.class_activity_pct} c="green" />
            <b>{pct(m.class_activity_pct)}</b>
          </div>
          <div className="barrow">
            <span>On-time</span>
            <Bar v={m.timeliness_pct} />
            <b>{pct(m.timeliness_pct)}</b>
          </div>
          <div className="barrow">
            <span>Completion</span>
            <Bar v={m.completion_pct} />
            <b>{pct(m.completion_pct)}</b>
          </div>
          <div className="small muted">
            Evaluated {m.evaluated_tasks} · missed {m.missed} · absent {m.absent} · awaiting evaluation {m.awaiting_evaluation}
          </div>
          {att && att.days > 0 && (
            <div className="barrow" style={{ marginTop: 10 }} title={`Below ${att.min_pct}% is shown in red`}>
              <span>Attendance</span>
              <Bar v={att.pct} c={att.low ? "red" : "green"} />
              <b className={att.low ? "att-low" : ""}>{pct(att.pct)}</b>
            </div>
          )}
          {att && att.days > 0 && (
            <div className="small muted">
              Present {att.present} · late {att.late} · absent {att.absent} · leave {att.leave}
            </div>
          )}
        </div>
        <div>
          <h3>By subject</h3>
          {cats.length ? (
            cats.map(([k, v]) => (
              <div className="barrow" key={k}>
                <span>{k}</span>
                <Bar v={v} c={v >= 70 ? "green" : ""} />
                <b>{num(v, 0)}</b>
              </div>
            ))
          ) : (
            <div className="muted">No data</div>
          )}
        </div>
      </div>
    </div>
  );
}
