import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useParams } from "react-router-dom";
import { useChanged, useSession } from "../auth";
import { Icon } from "../components/Icon";
import { useModal, useToast } from "../components/overlay";
import { BackButton, BusyButton, EmptyState, Kpi, Loaded, useBusy } from "../components/ui";
import { api, post, put } from "../lib/api";
import { cls, fmtDate, fmtDT, ROLE_LABEL } from "../lib/format";

// Suggestions from the Department of Operations. One for a batch goes to its mentor, one for a
// department to its head; the admin and academic head see them all.
const STATUS: Record<string, [string, string]> = {
  new: ["New", "b-pending"],
  in_progress: ["In progress", "b-good"],
  done: ["Done", "b-evaluated"],
  declined: ["Not taken up", ""],
};
const Pill = ({ s }: { s: string }) => <span className={`badge ${STATUS[s]?.[1] ?? ""}`}>{STATUS[s]?.[0] ?? s}</span>;
const goesTo = (s: any): string => (s.recipients.length ? s.recipients.join(", ") : "Admin & academic head");

type Target = { id: number; name: string; recipient: string | null };

function TargetList({ title, who, list, picked, set }: { title: string; who: string; list: Target[]; picked: number[]; set: (v: number[]) => void }) {
  const all = list.length > 0 && picked.length === list.length;
  return (
    <div className="field">
      <div className="row" style={{ justifyContent: "space-between" }}>
        <label style={{ margin: 0 }}>{title}</label>
        {list.length > 1 && (
          <button type="button" className="sm ghost" onClick={() => set(all ? [] : list.map((x) => x.id))}>
            {all ? "Clear" : "Select all"}
          </button>
        )}
      </div>
      <div className="pick-list">
        {list.map((x) => (
          <label className="checkline" key={x.id}>
            <input type="checkbox" checked={picked.includes(x.id)} onChange={(e) => set(e.target.checked ? [...picked, x.id] : picked.filter((y) => y !== x.id))} />
            <span>
              {x.name}
              <span className="small muted"> · {x.recipient ? `${who}: ${x.recipient}` : `no ${who} yet, goes to the admin & academic head`}</span>
            </span>
          </label>
        ))}
        {!list.length && <span className="small muted">None yet.</span>}
      </div>
    </div>
  );
}

function NewSuggestion({ close }: { close: () => void }) {
  const toast = useToast();
  const changed = useChanged();
  const [busy, run] = useBusy();
  const [title, setTitle] = useState("");
  const [body, setBody] = useState("");
  const [batches, setBatches] = useState<number[]>([]);
  const [depts, setDepts] = useState<number[]>([]);
  const q = useQuery({ queryKey: ["suggestion-targets"], queryFn: () => api<{ batches: Target[]; departments: Target[] }>("/api/suggestions/targets") });
  const n = batches.length + depts.length;
  return (
    <>
      <h2>New suggestion</h2>
      <p className="muted">Each batch's suggestion goes to its mentor, and each department's to its head. Every one is answered separately.</p>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (!n) return toast("Choose at least one batch or department.", "error");
          run(async () => {
            try {
              const r = await post("/api/suggestions", { title, body, batch_ids: batches, department_ids: depts });
              close();
              toast(r.created === 1 ? "Suggestion sent" : `${r.created} suggestions sent`);
              changed();
            } catch (err: any) {
              toast(err.message, "error");
            }
          });
        }}
      >
        <div className="field">
          <label htmlFor="sg-title">Title</label>
          <input id="sg-title" required maxLength={200} value={title} onChange={(e) => setTitle(e.target.value)} placeholder="A short summary" />
        </div>
        <div className="field">
          <label htmlFor="sg-body">Suggestion</label>
          <textarea id="sg-body" required maxLength={5000} rows={5} value={body} onChange={(e) => setBody(e.target.value)} placeholder="What you suggest, and why" />
        </div>
        <Loaded q={q}>
          {(t) => (
            <div className="form-grid">
              <TargetList title="Batches" who="mentor" list={t.batches} picked={batches} set={setBatches} />
              <TargetList title="Departments" who="department head" list={t.departments} picked={depts} set={setDepts} />
            </div>
          )}
        </Loaded>
        <div className="modal-actions">
          <button type="button" onClick={close}>
            Cancel
          </button>
          <BusyButton busy={busy} className="primary">
            <Icon n="spark" />
            {n > 1 ? `Send ${n} suggestions` : "Send suggestion"}
          </BusyButton>
        </div>
      </form>
    </>
  );
}

export function SuggestionsPage() {
  const { isOps, isHead } = useSession();
  const { open } = useModal();
  const [st, setSt] = useState("");
  const [text, setText] = useState("");
  const q = useQuery({ queryKey: ["suggestions"], queryFn: () => api<any[]>("/api/suggestions") });
  return (
    <>
      <div className="head">
        <div>
          <h1>Suggestions</h1>
          <div className="muted">
            {isOps
              ? "Suggestions you send to batches (their mentor) and departments (their head), with their replies."
              : isHead
                ? "Every suggestion from the Department of Operations, and who it went to."
                : "Suggestions from the Department of Operations for your batches or department. Reply and set the status."}
          </div>
        </div>
        {isOps && (
          <div className="row">
            <button className="primary" onClick={() => open((c) => <NewSuggestion close={c} />)}>
              <Icon n="plus" />
              New suggestion
            </button>
          </div>
        )}
      </div>
      <Loaded q={q}>
        {(list) => {
          const count = (k: string) => list.filter((s) => s.status === k).length;
          const ql = text.trim().toLowerCase();
          const f = list.filter(
            (s) => (!st || s.status === st) && (!ql || (s.title + " " + (s.batch_name || s.department_name) + " " + goesTo(s)).toLowerCase().includes(ql)),
          );
          return (
            <>
              <div className="kpis">
                <Kpi ic="inbox" l="New" v={count("new")} alert={!isOps && count("new") > 0} />
                <Kpi ic="clock" l="In progress" v={count("in_progress")} />
                <Kpi ic="check" l="Done" v={count("done")} />
                <Kpi ic="x" l="Not taken up" v={count("declined")} />
              </div>
              <div className="card mb">
                <div className="filters">
                  <input type="search" placeholder="Search title, batch or department" style={{ maxWidth: 280 }} value={text} onChange={(e) => setText(e.target.value)} />
                  <div className="seg">
                    {[["", "All"], ...Object.entries(STATUS).map(([k, v]) => [k, v[0]])].map(([k, l]) => (
                      <button key={k} className={cls(st === k && "on")} onClick={() => setSt(k)}>
                        {l}
                      </button>
                    ))}
                  </div>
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
                        <th>Suggestion</th>
                        <th>For</th>
                        <th>Goes to</th>
                        <th>Sent</th>
                        <th>Status</th>
                      </tr>
                    </thead>
                    <tbody>
                      {f.length ? (
                        f.map((s) => (
                          <tr key={s.id}>
                            <td>
                              <Link to={"/suggestions/" + s.id}>
                                <b>{s.title}</b>
                              </Link>
                              <div className="small muted">
                                {s.replies} {s.replies === 1 ? "reply" : "replies"}
                              </div>
                            </td>
                            <td>
                              {s.batch_name || s.department_name}
                              <div className="small muted">{s.batch_id ? "Batch" : "Department"}</div>
                            </td>
                            <td>{goesTo(s)}</td>
                            <td>{fmtDate(s.created_at)}</td>
                            <td>
                              <Pill s={s.status} />
                            </td>
                          </tr>
                        ))
                      ) : (
                        <tr>
                          <td colSpan={5}>
                            <EmptyState msg={list.length ? "Nothing matches." : "No suggestions yet."} ic="spark" />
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
    </>
  );
}

export function SuggestionPage() {
  const { id } = useParams();
  const toast = useToast();
  const changed = useChanged();
  const [busy, run] = useBusy();
  const [reply, setReply] = useState("");
  const q = useQuery({ queryKey: ["suggestion", id], queryFn: () => api<any>("/api/suggestions/" + id) });
  return (
    <Loaded q={q}>
      {(s) => (
        <>
          <BackButton>Suggestions</BackButton>
          <div className="head">
            <div>
              <h1>{s.title}</h1>
              <div className="muted">
                {s.batch_id ? "Batch" : "Department"}: {s.batch_name || s.department_name} · goes to {goesTo(s)} · sent {fmtDT(s.created_at)} by {s.author_name}
              </div>
            </div>
            <div className="row">
              {s.can_handle ? (
                <select
                  style={{ width: "auto" }}
                  value={s.status}
                  aria-label="Status"
                  onChange={async (e) => {
                    try {
                      await put("/api/suggestions/" + s.id, { status: e.target.value });
                      toast("Status updated");
                    } catch (err: any) {
                      toast(err.message, "error");
                    }
                    changed();
                  }}
                >
                  {Object.entries(STATUS).map(([k, v]) => (
                    <option key={k} value={k}>
                      {v[0]}
                    </option>
                  ))}
                </select>
              ) : (
                <Pill s={s.status} />
              )}
            </div>
          </div>
          <div className="card mb">
            <div className="grv-text">{s.body}</div>
          </div>
          <div className="card">
            <h3>Replies</h3>
            {s.messages.length ? (
              <div className="grv-thread">
                {s.messages.map((m: any) => (
                  <div key={m.id} className={cls("grv-msg", m.author_role !== "operations" && "from-staff", m.mine && "mine")}>
                    <div className="small muted">
                      <b>{m.mine ? "You" : m.author_name}</b>
                      {!m.mine && ` · ${ROLE_LABEL[m.author_role] || m.author_role}`} · {fmtDT(m.created_at)}
                    </div>
                    <div className="grv-text">{m.body}</div>
                  </div>
                ))}
              </div>
            ) : (
              <div className="small muted mb">No replies yet.</div>
            )}
            <form
              onSubmit={(e) => {
                e.preventDefault();
                run(async () => {
                  try {
                    await post(`/api/suggestions/${s.id}/messages`, { body: reply });
                    setReply("");
                    toast("Reply sent");
                    changed();
                  } catch (err: any) {
                    toast(err.message, "error");
                  }
                });
              }}
            >
              <div className="field">
                <label htmlFor="sg-reply">Reply</label>
                <textarea id="sg-reply" rows={3} maxLength={5000} required value={reply} onChange={(e) => setReply(e.target.value)} />
              </div>
              <div className="row" style={{ justifyContent: "flex-end" }}>
                <BusyButton busy={busy} className="primary">
                  Send reply
                </BusyButton>
              </div>
            </form>
          </div>
        </>
      )}
    </Loaded>
  );
}
