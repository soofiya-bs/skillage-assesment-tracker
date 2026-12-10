import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useChanged, useSession } from "../auth";
import { useModal, useToast } from "../components/overlay";
import { EmptyState, Kpi, Loaded, RoleBadge } from "../components/ui";
import { api, put } from "../lib/api";
import { cls, fmtDate, inr } from "../lib/format";
import { REF_STATUS } from "./Refer";

// Leads come from Refer & Earn: anyone refers a friend, and the sales head (and the admin /
// academic head) follow each lead up and move it along: new -> contacted -> enrolled / not interested.

/** Sales head's home page. */
export function LeadsPage() {
  return (
    <>
      <div className="head">
        <div>
          <h1>Leads</h1>
          <div className="muted">Everyone referred through Refer &amp; Earn. Call or message them, then update the status.</div>
        </div>
      </div>
      <LeadsBoard />
    </>
  );
}

const waLink = (phone: string) => "https://wa.me/91" + String(phone || "").replace(/\D/g, "").slice(-10);

/** The leads list with filters and status updates (also Manage → Referrals for heads). */
export function LeadsBoard() {
  const { isHead } = useSession(); // heads also see rewards and mark them paid
  const { confirm } = useModal();
  const toast = useToast();
  const changed = useChanged();
  const q = useQuery({ queryKey: ["admin-referrals"], queryFn: () => api<any[]>("/api/admin/referrals") });
  const [text, setText] = useState("");
  const [st, setSt] = useState("");
  const [course, setCourse] = useState("");
  return (
    <Loaded q={q}>
      {(list) => {
        const count = (s: string) => list.filter((x) => x.status === s).length;
        const unpaid = list.filter((x) => x.status === "enrolled" && !x.paid_at).reduce((a, x) => a + (x.reward || 0), 0);
        const decided = count("enrolled") + count("not_interested");
        const conversion = decided ? Math.round((count("enrolled") / decided) * 100) + "%" : "–";
        const courses = Array.from(new Set(list.map((x) => x.course || "Not sure"))).sort();
        const ql = text.trim().toLowerCase();
        const f = list.filter(
          (x) =>
            (st === "" || (st === "unpaid" ? x.status === "enrolled" && !x.paid_at : x.status === st)) &&
            (!course || (x.course || "Not sure") === course) &&
            (!ql || (x.name + " " + x.phone + " " + (x.email || "") + " " + x.referrer_name + " " + x.referrer_code).toLowerCase().includes(ql)),
        );
        const statusTabs: [string, string][] = [["", "All"], ...Object.entries(REF_STATUS).map(([k, v]) => [k, v[0]] as [string, string])];
        if (isHead) statusTabs.push(["unpaid", "To pay"]);
        return (
          <>
            <div className="kpis">
              <Kpi ic="inbox" l="New leads" v={count("new")} alert={count("new") > 0} />
              <Kpi ic="users" l="Contacted" v={count("contacted")} />
              <Kpi ic="check" l="Enrolled" v={count("enrolled")} />
              {isHead ? (
                <Kpi ic="gift" l="Rewards to pay" v={inr(unpaid)} alert={unpaid > 0} />
              ) : (
                <Kpi ic="gauge" l="Conversion" v={conversion} />
              )}
            </div>
            <div className="card mb">
              <div className="filters">
                <input type="search" placeholder="Search name, phone or referrer" style={{ maxWidth: 280 }} value={text} onChange={(e) => setText(e.target.value)} />
                <div className="seg">
                  {statusTabs.map(([k, l]) => (
                    <button key={k} className={cls(st === k && "on")} onClick={() => setSt(k)}>
                      {l}
                    </button>
                  ))}
                </div>
                {courses.length > 1 && (
                  <select style={{ width: "auto" }} value={course} onChange={(e) => setCourse(e.target.value)} aria-label="Course">
                    <option value="">All courses</option>
                    {courses.map((c) => (
                      <option key={c} value={c}>
                        {c}
                      </option>
                    ))}
                  </select>
                )}
                <span className="spacer" />
                <span className="small muted">
                  {f.length} of {list.length}
                </span>
              </div>
            </div>
            <div className="card">
              <div className="tablewrap">
                <table>
                  <thead>
                    <tr>
                      <th>Lead</th>
                      <th>Interested in</th>
                      <th>Referred by</th>
                      <th>Date</th>
                      <th>Status</th>
                      {isHead && <th className="num">Reward</th>}
                    </tr>
                  </thead>
                  <tbody>
                    {f.length ? (
                      f.map((x) => (
                        <tr key={x.id}>
                          <td>
                            <b>{x.name}</b>
                            <div className="small">
                              <a href={"tel:" + x.phone}>{x.phone}</a>
                              {" · "}
                              <a href={waLink(x.phone)} target="_blank" rel="noopener noreferrer">
                                WhatsApp
                              </a>
                              {x.email ? (
                                <>
                                  {" · "}
                                  <a href={"mailto:" + x.email}>{x.email}</a>
                                </>
                              ) : null}
                            </div>
                            {x.note && <div className="small muted">“{x.note}”</div>}
                          </td>
                          <td>{x.course || "Not sure"}</td>
                          <td>
                            {x.referrer_name} <RoleBadge r={x.referrer_role} />
                            <div className="small muted">{x.referrer_code}</div>
                          </td>
                          <td>
                            {fmtDate(x.created_at)}
                            {x.updated_at && x.updated_at !== x.created_at && <div className="small muted">Updated {fmtDate(x.updated_at)}</div>}
                          </td>
                          <td>
                            <select
                              style={{ width: "auto" }}
                              disabled={!!x.paid_at}
                              value={x.status}
                              aria-label={"Status of " + x.name}
                              onChange={async (e) => {
                                const v = e.target.value;
                                try {
                                  await put("/api/referrals/" + x.id, { status: v });
                                  toast(v === "enrolled" ? "Marked enrolled. Reward credited to the referrer." : "Status updated");
                                } catch (err: any) {
                                  toast(err.message, "error");
                                }
                                changed();
                              }}
                            >
                              {Object.entries(REF_STATUS).map(([k, v]) => (
                                <option key={k} value={k}>
                                  {v[0]}
                                </option>
                              ))}
                            </select>
                          </td>
                          {isHead && (
                            <td className="num">
                              {x.status === "enrolled" && !x.reward ? (
                                <span className="small muted">No reward (staff)</span>
                              ) : x.status === "enrolled" ? (
                                <>
                                  <b>{inr(x.reward)}</b>
                                  <div>
                                    {x.paid_at ? (
                                      <span className="small muted">Paid {fmtDate(x.paid_at)}</span>
                                    ) : (
                                      <button
                                        className="sm primary"
                                        onClick={() =>
                                          confirm(`Mark ${inr(x.reward)} as paid to ${x.referrer_name}?`, "Use this once the reward has actually been paid. It can't be undone.", "Mark paid", async () => {
                                            await put("/api/referrals/" + x.id, { paid: true });
                                            toast("Reward marked as paid");
                                            changed();
                                          })
                                        }
                                      >
                                        Mark paid
                                      </button>
                                    )}
                                  </div>
                                </>
                              ) : (
                                "–"
                              )}
                            </td>
                          )}
                        </tr>
                      ))
                    ) : (
                      <tr>
                        <td colSpan={isHead ? 6 : 5}>
                          <EmptyState msg={list.length ? "Nothing matches." : "No leads yet. They appear here as soon as someone refers a friend."} ic="gift" />
                        </td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </div>
            </div>
          </>
        );
      }}
    </Loaded>
  );
}
