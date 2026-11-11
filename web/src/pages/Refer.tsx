import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { useChanged, useSession } from "../auth";
import { Icon } from "../components/Icon";
import { useModal, useToast } from "../components/overlay";
import { BusyButton, EmptyState, Kpi, Loaded, useBusy } from "../components/ui";
import { api, formData, post } from "../lib/api";
import { fmtDate, inr } from "../lib/format";

export const REF_STATUS: Record<string, [string, string]> = {
  new: ["New", "b-pending"],
  contacted: ["Contacted", "b-good"],
  enrolled: ["Enrolled", "b-evaluated"],
  not_interested: ["Not interested", ""],
};
export const RefBadge = ({ s }: { s: string }) => <span className={`badge ${REF_STATUS[s][1]}`}>{REF_STATUS[s][0]}</span>;
// the share message is written in Settings; {institute} and {code} are filled in
function useWaLink() {
  const { meta, institute } = useSession();
  const tpl = String(meta.settings.referral_message || "Use my referral code {code} when you join a {institute} course.");
  return (r: any) => "https://wa.me/?text=" + encodeURIComponent(tpl.split("{code}").join(r.code).split("{institute}").join(institute));
}

const useMine = () => useQuery({ queryKey: ["referrals-mine"], queryFn: () => api("/api/referrals/mine") });

function useCopy() {
  const toast = useToast();
  return (code: string) =>
    navigator.clipboard.writeText(code).then(
      () => toast("Referral code copied"),
      () => toast("Copy not allowed here. Select the code instead.", "error"),
    );
}

function ReferModal({ r, close }: { r: any; close: () => void }) {
  const { institute } = useSession();
  const toast = useToast();
  const changed = useChanged();
  const [busy, run] = useBusy();
  return (
    <>
      <h2>Refer a friend</h2>
      <p className="muted">
        When your friend enrols in a {institute} course, you earn <b>{inr(r.reward)}</b>.
      </p>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          const v = formData(e.currentTarget);
          run(async () => {
            try {
              await post("/api/referrals", v);
              close();
              toast("Referral sent. We'll keep you posted.");
              changed();
            } catch (err: any) {
              toast(err.message, "error");
            }
          });
        }}
      >
        <div className="form-grid">
          <div className="field" style={{ gridColumn: "1/-1" }}>
            <label>Friend's name</label>
            <input name="name" required placeholder="e.g. Arjun Kumar" />
          </div>
          <div className="field">
            <label>Mobile number</label>
            <input name="phone" required inputMode="tel" placeholder="10-digit number" />
          </div>
          <div className="field">
            <label>Email (optional)</label>
            <input name="email" type="email" />
          </div>
          <div className="field" style={{ gridColumn: "1/-1" }}>
            <label>Interested in</label>
            <select name="course">
              <option value="">Not sure yet</option>
              {r.courses.map((c: string) => (
                <option key={c}>{c}</option>
              ))}
            </select>
          </div>
          <div className="field" style={{ gridColumn: "1/-1" }}>
            <label>Note for our team (optional)</label>
            <textarea name="note" rows={2} style={{ minHeight: 60 }} placeholder="Best time to call, background, etc." />
          </div>
        </div>
        <div className="infobox mb">Our admissions team will call your friend. Please make sure they're happy to be contacted.</div>
        <div className="modal-actions">
          <button type="button" onClick={close}>
            Cancel
          </button>
          <BusyButton busy={busy} className="primary">
            <Icon n="gift" />
            Send referral
          </BusyButton>
        </div>
      </form>
    </>
  );
}

// loads on its own so the dashboard itself isn't held up; hidden if it fails
export function ReferCard() {
  const { institute } = useSession();
  const waLink = useWaLink();
  const q = useMine();
  const { open } = useModal();
  const copy = useCopy();
  const r = q.data;
  if (!r) return null;
  const s = r.stats;
  return (
    <div className="card refer">
      <div className="refer-top">
        <div>
          <div className="eyebrow" style={{ color: "#bff0e3" }}>
            Refer &amp; Earn
          </div>
          <h2>Earn {inr(r.reward)} for every friend who joins</h2>
          <p>Refer a friend to any {institute} course. When they enrol, the reward is yours.</p>
        </div>
        <div className="refer-gift">
          <Icon n="gift" />
        </div>
      </div>
      <div className="refer-code">
        <span>Your code</span>
        <b>{r.code}</b>
        <button className="sm ghost" aria-label="Copy code" onClick={() => copy(r.code)}>
          Copy
        </button>
      </div>
      <div className="refer-stats">
        <div>
          <b>{s.referred}</b>referred
        </div>
        <div>
          <b>{s.enrolled}</b>joined
        </div>
        <div>
          <b>{inr(s.earned)}</b>earned
        </div>
      </div>
      <div className="refer-actions">
        <button className="dark" onClick={() => open((close) => <ReferModal r={r} close={close} />)}>
          <Icon n="plus" />
          Refer a friend
        </button>
        <a className="btn" href={waLink(r)} target="_blank" rel="noopener">
          <Icon n="megaphone" />
          Share on WhatsApp
        </a>
      </div>
      <Link className="refer-link" to="/refer">
        My referrals →
      </Link>
    </div>
  );
}

export function ReferPage() {
  const { institute } = useSession();
  const waLink = useWaLink();
  const q = useMine();
  const { open } = useModal();
  const copy = useCopy();
  return (
    <Loaded q={q}>
      {(r: any) => {
        const s = r.stats;
        return (
          <>
            <div className="head">
              <div>
                <div className="eyebrow">Refer &amp; Earn</div>
                <h1>My referrals</h1>
                <div className="muted">Earn {inr(r.reward)} for every friend who enrols in a {institute} course.</div>
              </div>
              <div className="row">
                <a className="btn" href={waLink(r)} target="_blank" rel="noopener">
                  <Icon n="megaphone" />
                  Share on WhatsApp
                </a>
                <button className="primary" onClick={() => open((close) => <ReferModal r={r} close={close} />)}>
                  <Icon n="plus" />
                  Refer a friend
                </button>
              </div>
            </div>
            <div className="grid g-21 mb">
              <div className="card">
                <div className="card-h">
                  <h2>
                    <Icon n="spark" />
                    How it works
                  </h2>
                </div>
                <div className="steps">
                  <div>
                    <span>1</span>
                    <b>Share your code</b>
                    <small>
                      Send <b>{r.code}</b> to friends, or add them here so we can call them.
                    </small>
                  </div>
                  <div>
                    <span>2</span>
                    <b>We guide them</b>
                    <small>Our admissions team helps them pick the right course.</small>
                  </div>
                  <div>
                    <span>3</span>
                    <b>You earn {inr(r.reward)}</b>
                    <small>Credited as soon as your friend enrols.</small>
                  </div>
                </div>
                <div className="refer-code" style={{ marginTop: 14 }}>
                  <span>Your code</span>
                  <b>{r.code}</b>
                  <button className="sm" onClick={() => copy(r.code)}>
                    Copy
                  </button>
                </div>
              </div>
              <div className="kpis" style={{ gridTemplateColumns: "1fr 1fr", margin: 0 }}>
                <Kpi ic="users" l="Friends referred" v={s.referred} />
                <Kpi ic="check" l="Enrolled" v={s.enrolled} />
                <Kpi ic="gift" l="Total earned" v={inr(s.earned)} />
                <Kpi ic="clock" l="Payout pending" v={inr(s.pending)} alert={s.pending > 0} />
              </div>
            </div>
            <div className="card">
              <div className="card-h">
                <h2>
                  <Icon n="inbox" />
                  Friends you referred
                </h2>
              </div>
              <div className="tablewrap">
                <table>
                  <thead>
                    <tr>
                      <th>Friend</th>
                      <th>Interested in</th>
                      <th>Referred on</th>
                      <th>Status</th>
                      <th className="num">Reward</th>
                    </tr>
                  </thead>
                  <tbody>
                    {r.items.length ? (
                      r.items.map((x: any) => (
                        <tr key={x.id}>
                          <td>
                            <b>{x.name}</b>
                            <div className="small muted">
                              {x.phone}
                              {x.email ? " · " + x.email : ""}
                            </div>
                          </td>
                          <td>{x.course || "Not sure yet"}</td>
                          <td>{fmtDate(x.created_at)}</td>
                          <td>
                            <RefBadge s={x.status} />
                          </td>
                          <td className="num">
                            {x.status === "enrolled" ? (
                              <>
                                <b>{inr(x.reward)}</b>
                                <div className={"small " + (x.paid_at ? "muted" : "warn-text")}>{x.paid_at ? "Paid " + fmtDate(x.paid_at) : "Payout pending"}</div>
                              </>
                            ) : (
                              "–"
                            )}
                          </td>
                        </tr>
                      ))
                    ) : (
                      <tr>
                        <td colSpan={5}>
                          <EmptyState msg="You haven't referred anyone yet. Your first reward is one friend away." ic="gift" />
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
