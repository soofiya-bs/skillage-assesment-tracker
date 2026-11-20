import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useChanged, useSession } from "../auth";
import { Icon } from "../components/Icon";
import { useModal, useToast } from "../components/overlay";
import { BackButton, BusyButton, EmptyState, Kpi, Loaded, RoleBadge, useBusy } from "../components/ui";
import { api, formData, post, put } from "../lib/api";
import { cls, fmtDate, fmtDT } from "../lib/format";

// Grievance redressal: students and staff raise one (optionally without their name being shown)
// and follow the replies; the admin and academic head see them all, reply and set the status.

export const GRIEVANCE_CATEGORY: Record<string, string> = {
  academic: "Academics",
  faculty: "Faculty / teaching",
  facilities: "Facilities",
  fees: "Fees & administration",
  harassment: "Harassment / safety",
  other: "Something else",
};
export const GRIEVANCE_STATUS: Record<string, [string, string]> = {
  open: ["Open", "b-pending"],
  in_review: ["In review", "b-good"],
  resolved: ["Resolved", "b-evaluated"],
  closed: ["Closed", ""],
};
const StatusPill = ({ s }: { s: string }) => <span className={`badge ${GRIEVANCE_STATUS[s]?.[1] ?? ""}`}>{GRIEVANCE_STATUS[s]?.[0] ?? s}</span>;

function RaiseModal({ close }: { close: () => void }) {
  const toast = useToast();
  const changed = useChanged();
  const nav = useNavigate();
  const [busy, run] = useBusy();
  return (
    <>
      <h2>Raise a grievance</h2>
      <p className="muted">Tell us what went wrong. The admin and academic head will look into it and reply here.</p>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          const v = formData(e.currentTarget);
          run(async () => {
            try {
              const r = await post("/api/grievances", { ...v, anonymous: !!v.anonymous });
              close();
              toast("Grievance submitted. You'll see replies here.");
              await changed();
              nav("/grievances/" + r.id);
            } catch (err: any) {
              toast(err.message, "error");
            }
          });
        }}
      >
        <div className="form-grid">
          <div className="field" style={{ gridColumn: "1/-1" }}>
            <label>What is it about?</label>
            <select name="category" required defaultValue="">
              <option value="" disabled>
                Choose one
              </option>
              {Object.entries(GRIEVANCE_CATEGORY).map(([k, l]) => (
                <option key={k} value={k}>
                  {l}
                </option>
              ))}
            </select>
          </div>
          <div className="field" style={{ gridColumn: "1/-1" }}>
            <label>Subject</label>
            <input name="subject" required maxLength={200} placeholder="A short summary" />
          </div>
          <div className="field" style={{ gridColumn: "1/-1" }}>
            <label>Details</label>
            <textarea name="description" required maxLength={5000} rows={6} placeholder="What happened, when, and who was involved. Add anything that helps us fix it." />
          </div>
          <label className="checkline" style={{ gridColumn: "1/-1" }}>
            <input type="checkbox" name="anonymous" /> Don't show my name to the people handling this
          </label>
        </div>
        <div className="infobox mb">Only the admin and academic head can read grievances. Replies appear on this page.</div>
        <div className="modal-actions">
          <button type="button" onClick={close}>
            Cancel
          </button>
          <BusyButton busy={busy} className="primary">
            <Icon n="alert" />
            Submit
          </BusyButton>
        </div>
      </form>
    </>
  );
}

export function GrievancesPage() {
  const { isHead, user } = useSession();
  const { open } = useModal();
  const q = useQuery({ queryKey: ["grievances"], queryFn: () => api<any[]>("/api/grievances") });
  const canRaise = user.role !== "admin";
  return (
    <>
      <div className="head">
        <div>
          <h1>Grievances</h1>
          <div className="muted">
            {isHead ? "Every grievance raised by students and staff. Reply, then mark it resolved." : "Raise a problem and follow the replies. Only the admin and academic head can read it."}
          </div>
        </div>
        {canRaise && (
          <div className="row">
            <button className="primary" onClick={() => open((c) => <RaiseModal close={c} />)}>
              <Icon n="plus" />
              Raise a grievance
            </button>
          </div>
        )}
      </div>
      <Loaded q={q}>{(list) => (isHead ? <HandlerList list={list} /> : <MyList list={list} />)}</Loaded>
    </>
  );
}

function MyList({ list }: { list: any[] }) {
  if (!list.length)
    return (
      <div className="card">
        <EmptyState msg="You haven't raised any grievances." ic="alert" />
      </div>
    );
  return (
    <div className="card">
      <div className="tablewrap">
        <table>
          <thead>
            <tr>
              <th>Subject</th>
              <th>About</th>
              <th>Raised</th>
              <th>Last update</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            {list.map((g) => (
              <tr key={g.id}>
                <td>
                  <Link to={"/grievances/" + g.id}>
                    <b>{g.subject}</b>
                  </Link>
                  <div className="small muted">
                    {g.replies} {g.replies === 1 ? "reply" : "replies"}
                    {g.anonymous ? " · name hidden" : ""}
                  </div>
                </td>
                <td>{GRIEVANCE_CATEGORY[g.category] || g.category}</td>
                <td>{fmtDate(g.created_at)}</td>
                <td>{fmtDate(g.updated_at || g.created_at)}</td>
                <td>
                  <StatusPill s={g.status} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function HandlerList({ list }: { list: any[] }) {
  const [st, setSt] = useState("active");
  const [cat, setCat] = useState("");
  const [text, setText] = useState("");
  const count = (s: string) => list.filter((g) => g.status === s).length;
  const ql = text.trim().toLowerCase();
  const f = list.filter(
    (g) =>
      (st === "" || (st === "active" ? ["open", "in_review"].includes(g.status) : g.status === st)) &&
      (!cat || g.category === cat) &&
      (!ql || (g.subject + " " + g.submitter_name + " " + (g.submitter_batch || "")).toLowerCase().includes(ql)),
  );
  const tabs: [string, string][] = [["active", "Needs action"], ...Object.entries(GRIEVANCE_STATUS).map(([k, v]) => [k, v[0]] as [string, string]), ["", "All"]];
  return (
    <>
      <div className="kpis">
        <Kpi ic="alert" l="Open" v={count("open")} alert={count("open") > 0} />
        <Kpi ic="clock" l="In review" v={count("in_review")} />
        <Kpi ic="check" l="Resolved" v={count("resolved")} />
        <Kpi ic="inbox" l="Total" v={list.length} />
      </div>
      <div className="card mb">
        <div className="filters">
          <input type="search" placeholder="Search subject, name or batch" style={{ maxWidth: 260 }} value={text} onChange={(e) => setText(e.target.value)} />
          <div className="seg">
            {tabs.map(([k, l]) => (
              <button key={k} className={cls(st === k && "on")} onClick={() => setSt(k)}>
                {l}
              </button>
            ))}
          </div>
          <select style={{ width: "auto" }} value={cat} onChange={(e) => setCat(e.target.value)} aria-label="Category">
            <option value="">All topics</option>
            {Object.entries(GRIEVANCE_CATEGORY).map(([k, l]) => (
              <option key={k} value={k}>
                {l}
              </option>
            ))}
          </select>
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
                <th>Subject</th>
                <th>From</th>
                <th>About</th>
                <th>Raised</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {f.length ? (
                f.map((g) => (
                  <tr key={g.id}>
                    <td>
                      <Link to={"/grievances/" + g.id}>
                        <b>{g.subject}</b>
                      </Link>
                      <div className="small muted">
                        {g.replies} {g.replies === 1 ? "reply" : "replies"}
                        {g.handler_name ? " · " + g.handler_name : ""}
                      </div>
                    </td>
                    <td>
                      {g.submitter_name} {g.submitter_role && <RoleBadge r={g.submitter_role} />}
                      {g.submitter_batch && <div className="small muted">{g.submitter_batch}</div>}
                    </td>
                    <td>{GRIEVANCE_CATEGORY[g.category] || g.category}</td>
                    <td>{fmtDate(g.created_at)}</td>
                    <td>
                      <StatusPill s={g.status} />
                    </td>
                  </tr>
                ))
              ) : (
                <tr>
                  <td colSpan={5}>
                    <EmptyState msg={list.length ? "Nothing matches." : "No grievances yet."} ic="alert" />
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
    </>
  );
}

export function GrievancePage() {
  const { id } = useParams();
  const toast = useToast();
  const changed = useChanged();
  const [busy, run] = useBusy();
  const [reply, setReply] = useState("");
  const q = useQuery({ queryKey: ["grievance", id], queryFn: () => api<any>("/api/grievances/" + id) });
  return (
    <Loaded q={q}>
      {(g) => (
        <>
          <BackButton>All grievances</BackButton>
          <div className="head">
            <div>
              <h1>{g.subject}</h1>
              <div className="muted">
                {GRIEVANCE_CATEGORY[g.category] || g.category} · raised {fmtDT(g.created_at)}
                {g.mine ? (g.anonymous ? " by you (name hidden)" : " by you") : " by " + g.submitter_name}
                {!g.mine && g.submitter_batch ? " · " + g.submitter_batch : ""}
              </div>
            </div>
            <div className="row">
              {g.can_handle && !g.mine ? (
                <select
                  style={{ width: "auto" }}
                  value={g.status}
                  aria-label="Status"
                  onChange={async (e) => {
                    try {
                      await put("/api/grievances/" + g.id, { status: e.target.value });
                      toast("Status updated");
                    } catch (err: any) {
                      toast(err.message, "error");
                    }
                    changed();
                  }}
                >
                  {Object.entries(GRIEVANCE_STATUS).map(([k, v]) => (
                    <option key={k} value={k}>
                      {v[0]}
                    </option>
                  ))}
                </select>
              ) : (
                <StatusPill s={g.status} />
              )}
            </div>
          </div>
          <div className="card mb">
            <div className="grv-text">{g.description}</div>
          </div>
          <div className="card">
            <h3>Replies</h3>
            {g.messages.length ? (
              <div className="grv-thread">
                {g.messages.map((m: any) => (
                  <div key={m.id} className={cls("grv-msg", m.from_submitter ? "from-them" : "from-staff", m.mine && "mine")}>
                    <div className="small muted">
                      <b>{m.mine ? "You" : m.author_name}</b>
                      {!m.mine && m.author_role ? <> · {m.author_role === "admin" ? "Admin" : m.author_role === "academic_head" ? "Academic head" : ""}</> : null} · {fmtDT(m.created_at)}
                    </div>
                    <div className="grv-text">{m.body}</div>
                  </div>
                ))}
              </div>
            ) : (
              <div className="small muted mb">No replies yet.</div>
            )}
            {g.status === "closed" ? (
              <div className="infobox">This grievance is closed. Raise a new one if you still need help.</div>
            ) : (
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  run(async () => {
                    try {
                      const r = await post(`/api/grievances/${g.id}/messages`, { body: reply });
                      setReply("");
                      toast(r.status === "open" && g.status === "resolved" ? "Reply sent. The grievance is open again." : "Reply sent");
                      changed();
                    } catch (err: any) {
                      toast(err.message, "error");
                    }
                  });
                }}
              >
                <div className="field">
                  <label>{g.mine ? "Add more details or reply" : "Reply to " + (g.anonymous ? "the person who raised this" : g.submitter_name)}</label>
                  <textarea rows={3} maxLength={5000} required value={reply} onChange={(e) => setReply(e.target.value)} />
                </div>
                <div className="row" style={{ justifyContent: "flex-end" }}>
                  <BusyButton busy={busy} className="primary">
                    Send reply
                  </BusyButton>
                </div>
              </form>
            )}
          </div>
        </>
      )}
    </Loaded>
  );
}
