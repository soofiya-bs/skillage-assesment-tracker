import { useMemo, useState } from "react";
import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import { useSession } from "../auth";
import { Icon } from "../components/Icon";
import { useToast } from "../components/overlay";
import { BusyButton, EmptyState, Pager, RoleBadge, useBusy } from "../components/ui";
import { api, formData, put } from "../lib/api";
import { debounce, fmtDT, label } from "../lib/format";
import { Meta } from "../lib/types";
import { SlotEditor } from "../components/TimeInput";
import { parseSlots } from "../lib/time";

export function SettingsPage() {
  const { meta } = useSession();
  const s = meta.settings;
  const toast = useToast();
  const qc = useQueryClient();
  const [busy, run] = useBusy();
  const logQ = useQuery({ queryKey: ["assistant-log"], queryFn: () => api<any[]>("/api/assistant/log").catch(() => []) });
  const log = logQ.data || [];
  const [text, setText] = useState("");
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const pushSearch = useMemo(
    () =>
      debounce((v: string) => {
        setSearch(v);
        setPage(1);
      }),
    [],
  );
  const p = new URLSearchParams({ page: String(page) });
  if (search.trim()) p.set("q", search.trim());
  const aq = useQuery({ queryKey: ["audit", p.toString()], queryFn: () => api("/api/admin/audit?" + p), placeholderData: keepPreviousData });
  const a: any = aq.data;
  return (
    <>
      <div className="head">
        <div>
          <h1>Settings</h1>
          <div className="muted">Scoring rules for rankings. Changes apply instantly to every report.</div>
        </div>
      </div>
      <div className="grid g2">
        <div className="card">
          <div className="card-h">
            <h2>
              <Icon n="gauge" />
              Score weights
            </h2>
          </div>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              const v = formData(e.currentTarget);
              run(async () => {
                try {
                  const settings = await put("/api/settings", v);
                  qc.setQueryData<Meta>(["meta"], (m) => (m ? { ...m, settings } : m));
                  qc.invalidateQueries({ predicate: (q) => q.queryKey[0] !== "meta" });
                  toast("Saved. Rankings recalculated.");
                } catch (err: any) {
                  toast(err.message, "error");
                }
              });
            }}
          >
            <h3>Categories (the overall score and every rank)</h3>
            <div className="form-grid">
              <div className="field">
                <label>Activity hour</label>
                <input name="w_activity_hour" type="number" step="0.05" min="0" defaultValue={s.w_activity_hour ?? 0.5} />
              </div>
              <div className="field">
                <label>Modules (monthly module evaluation)</label>
                <input name="w_modules" type="number" step="0.05" min="0" defaultValue={s.w_modules ?? 0.5} />
              </div>
              <div className="field">
                <label>Attendance</label>
                <input name="w_attendance" type="number" step="0.05" min="0" defaultValue={s.w_attendance ?? 0.5} />
              </div>
            </div>
            <h3>Inside Activity hour</h3>
            <div className="form-grid">
              <div className="field">
                <label>Assignments</label>
                <input name="w_assignment" type="number" step="0.05" defaultValue={s.w_assignment} />
              </div>
              <div className="field">
                <label>Class activities (continuous)</label>
                <input name="w_class_activity" type="number" step="0.05" defaultValue={s.w_class_activity} />
              </div>
              <div className="field">
                <label>Timeliness</label>
                <input name="w_timeliness" type="number" step="0.05" defaultValue={s.w_timeliness} />
              </div>
            </div>
            <h3>Cross-batch fairness</h3>
            <div className="form-grid">
              <div className="field">
                <label>Absolute score weight</label>
                <input name="w_absolute" type="number" step="0.05" defaultValue={s.w_absolute} />
              </div>
              <div className="field">
                <label>Batch percentile weight</label>
                <input name="w_percentile" type="number" step="0.05" defaultValue={s.w_percentile} />
              </div>
            </div>
            <h3>Eligibility &amp; alerts</h3>
            <div className="form-grid">
              <div className="field">
                <label>Min. evaluated activities</label>
                <input name="min_closed_tasks" type="number" defaultValue={s.min_closed_tasks} />
              </div>
              <div className="field">
                <label>Min. completion (0–1)</label>
                <input name="min_completion" type="number" step="0.05" defaultValue={s.min_completion} />
              </div>
              <div className="field">
                <label>At-risk below</label>
                <input name="at_risk_below" type="number" defaultValue={s.at_risk_below} />
              </div>
              <div className="field">
                <label>Institute name</label>
                <input name="institute_name" defaultValue={s.institute_name} />
              </div>
              <div className="field">
                <label>Refer &amp; Earn: first friend (₹)</label>
                <input name="referral_reward_first" type="number" min="0" step="100" defaultValue={s.referral_reward_first ?? 2000} />
              </div>
              <div className="field">
                <label>Refer &amp; Earn: each friend after (₹)</label>
                <input name="referral_reward_next" type="number" min="0" step="100" defaultValue={s.referral_reward_next ?? 3000} />
                <div className="small muted" style={{ marginTop: 4 }}>
                  For students only; staff referrals earn no reward.
                </div>
              </div>
              <div className="field">
                <label>Voice questions per person per day</label>
                <input name="ai_daily_limit" type="number" min="0" step="10" defaultValue={s.ai_daily_limit ?? 100} />
                <div className="small muted" style={{ marginTop: 4 }}>
                  0 = no limit
                </div>
              </div>
            </div>
            <h3>QR attendance</h3>
            <div className="form-grid">
              <div className="field">
                <label>Attendance window (minutes)</label>
                <input name="att_window_minutes" type="number" min="1" max="60" defaultValue={s.att_window_minutes ?? 5} />
                <div className="small muted" style={{ marginTop: 4 }}>
                  Scans are accepted for this long after Start; then the session closes.
                </div>
              </div>
              <div className="field">
                <label>QR code changes every (seconds)</label>
                <input name="att_rotate_seconds" type="number" min="0" max="300" defaultValue={s.att_rotate_seconds ?? 15} />
                <div className="small muted" style={{ marginTop: 4 }}>
                  0 = never. A photo of the code stops working after about two changes. A class already running keeps its own settings.
                </div>
              </div>
            </div>
            <h3>Timetable &amp; Refer &amp; Earn</h3>
            <div className="form-grid">
              <div className="field">
                <label>Offline class slots</label>
                <SlotsField name="slots_offline" initial={s.slots_offline} />
              </div>
              <div className="field">
                <label>Online class slots</label>
                <SlotsField name="slots_online" initial={s.slots_online} />
              </div>
              <div className="field" style={{ gridColumn: "1/-1" }}>
                <div className="small muted" style={{ marginTop: -6 }}>
                  Suggested when scheduling a class and by "Auto-generate timetable" for batches whose timing has no day plan. Type times like 9:30 or 2 pm.
                </div>
              </div>
              {(["morning", "afternoon", "full_day"] as const).map((t) => (
                <div className="field" style={{ gridColumn: "1/-1" }} key={t}>
                  <label>{{ morning: "Morning", afternoon: "Afternoon", full_day: "Full-day" }[t]} batches: day plan</label>
                  <input name={`day_plan_${t}`} defaultValue={String(s[`day_plan_${t}`] ?? "")} placeholder="e.g. Mon-Thu 13:30-16:00 class, 16:00-16:30 activity; Fri 14:00-16:30 class" />
                </div>
              ))}
              <div className="field" style={{ gridColumn: "1/-1" }}>
                <div className="small muted" style={{ marginTop: -6 }}>
                  Each day's regular classes and activity hours (24-hour times; "activity" marks an activity hour; days like Mon-Thu or Fri; parts separated by ";"). Batches with a day plan get these times when
                  scheduling and in "Auto-generate timetable". Leave empty to use the slots above.
                </div>
              </div>
              <div className="field" style={{ gridColumn: "1/-1" }}>
                <label>Referral share message</label>
                <textarea name="referral_message" rows={3} style={{ minHeight: 70 }} defaultValue={s.referral_message ?? ""} />
                <div className="small muted" style={{ marginTop: 4 }}>
                  Sent with "Share on WhatsApp". <b>{"{code}"}</b> becomes the person's referral code and <b>{"{institute}"}</b> the institute name.
                </div>
              </div>
            </div>
            <BusyButton busy={busy} className="primary">
              <Icon n="check" />
              Save settings
            </BusyButton>
          </form>
        </div>
        <div className="card">
          <div className="card-h">
            <h2>
              <Icon n="mic" />
              Voice assistant log
            </h2>
          </div>
          <div className="tablewrap" style={{ maxHeight: 480 }}>
            <table>
              <thead>
                <tr>
                  <th>When</th>
                  <th>Who</th>
                  <th>Question</th>
                </tr>
              </thead>
              <tbody>
                {log.length ? (
                  log.map((l, i) => (
                    <tr key={i}>
                      <td className="small">{fmtDT(l.created_at)}</td>
                      <td>{l.user_name}</td>
                      <td>{l.question}</td>
                    </tr>
                  ))
                ) : (
                  <tr>
                    <td colSpan={3} className="empty">
                      No questions yet.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      </div>
      <div className="card" style={{ marginTop: 18 }}>
        <div className="card-h">
          <h2>
            <Icon n="shield" />
            Activity log
          </h2>
          <span className="small muted">Every change made by staff: who, what, when and from where.</span>
          <span className="spacer" />
          <input
            type="search"
            placeholder="Search action or person"
            style={{ width: "auto", minWidth: 220 }}
            value={text}
            onChange={(e) => {
              setText(e.target.value);
              pushSearch(e.target.value);
            }}
          />
        </div>
        <div className="tablewrap">
          <table>
            <thead>
              <tr>
                <th>When</th>
                <th>Who</th>
                <th>Action</th>
                <th>Details</th>
                <th>From</th>
              </tr>
            </thead>
            <tbody>
              {a && a.items.length ? (
                a.items.map((x: any, i: number) => (
                  <tr key={x.id ?? i}>
                    <td className="small">{fmtDT(x.created_at)}</td>
                    <td>
                      {x.user_name || "–"}
                      {x.user_role && (
                        <>
                          {" "}
                          <RoleBadge r={x.user_role} />
                        </>
                      )}
                    </td>
                    <td>
                      <b>{label(x.action)}</b>
                      <div className="small muted">{x.target || ""}</div>
                    </td>
                    <td className="small muted" style={{ maxWidth: 360, overflowWrap: "anywhere" }}>
                      {(x.detail || "").slice(0, 160)}
                    </td>
                    <td className="small muted">{x.ip || ""}</td>
                  </tr>
                ))
              ) : a ? (
                <tr>
                  <td colSpan={5}>
                    <EmptyState msg="No changes recorded yet." ic="shield" />
                  </td>
                </tr>
              ) : null}
            </tbody>
          </table>
        </div>
        <div>{a && <Pager total={a.total} page={a.page} per={a.per} what="changes" go={setPage} />}</div>
      </div>
    </>
  );
}

/** A slot list that submits with the settings form (as "09:30-11:00, 11:15-12:45"). */
function SlotsField({ name, initial }: { name: string; initial: unknown }) {
  const [slots, setSlots] = useState(() => parseSlots(initial));
  return <SlotEditor name={name} slots={slots} onChange={setSlots} />;
}
