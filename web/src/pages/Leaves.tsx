import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { useChanged, useSession } from "../auth";
import { Icon } from "../components/Icon";
import { useModal, useToast } from "../components/overlay";
import { BusyButton, EmptyState, Kpi, Loaded, StudentLink, useBusy } from "../components/ui";
import { api, post, put } from "../lib/api";
import { cls, fmtDate, fmtDT } from "../lib/format";

// Leave requests: a student applies (dates and a reason) and the request goes to their batch mentor, who approves
// or rejects it. Approving marks those class days as Leave in attendance. Heads and department heads can decide too.

type Leave = {
  id: number;
  student_id: number;
  student_name: string;
  roll_no: string | null;
  batch_id: number | null;
  batch_name: string | null;
  mentor_name: string | null;
  from_day: string;
  to_day: string;
  days: number;
  reason: string;
  doc_name: string | null;
  doc_size: number | null;
  status: "pending" | "approved" | "rejected" | "cancelled";
  reply: string | null;
  decided_by_name: string | null;
  decided_at: string | null;
  created_at: string;
  can_decide: boolean;
  for_me: boolean;
};

const STATUS: Record<string, [string, string]> = {
  pending: ["Pending", "b-pending"],
  approved: ["Approved", "b-evaluated"],
  rejected: ["Rejected", "b-missed"],
  cancelled: ["Cancelled", ""],
};

const Status = ({ s }: { s: string }) => <span className={"badge " + (STATUS[s]?.[1] || "")}>{STATUS[s]?.[0] || s}</span>;

const dates = (l: Leave) => (l.from_day === l.to_day ? fmtDate(l.from_day) : `${fmtDate(l.from_day)} – ${fmtDate(l.to_day)}`);
const dayCount = (l: Leave) => `${l.days} class day${l.days === 1 ? "" : "s"}`;

const DOC_MAX = 3 * 1024 * 1024; // server: leaves.DOC_MAX
const DOC_ACCEPT = "application/pdf,image/jpeg,image/png,image/webp";
const kb = (n: number) => (n >= 1024 * 1024 ? (n / 1024 / 1024).toFixed(1) + " MB" : Math.max(1, Math.round(n / 1024)) + " KB");

const toDataUrl = (f: Blob) =>
  new Promise<string>((ok, fail) => {
    const r = new FileReader();
    r.onload = () => ok(String(r.result));
    r.onerror = () => fail(new Error("Couldn't read that file."));
    r.readAsDataURL(f);
  });

/** Big phone photos are scaled down (longest side 2000px, JPEG) so they upload quickly and fit the limit. */
async function shrinkImage(f: File): Promise<Blob> {
  if (!f.type.startsWith("image/") || f.size <= 1.5 * 1024 * 1024) return f;
  const img = await createImageBitmap(f).catch(() => null);
  if (!img) return f;
  const k = Math.min(1, 2000 / Math.max(img.width, img.height));
  const cv = document.createElement("canvas");
  cv.width = Math.round(img.width * k);
  cv.height = Math.round(img.height * k);
  cv.getContext("2d")!.drawImage(img, 0, 0, cv.width, cv.height);
  const out = await new Promise<Blob | null>((ok) => cv.toBlob(ok, "image/jpeg", 0.85));
  return out && out.size < f.size ? out : f;
}

/** A link that opens the request's supporting document in a new tab. */
export function DocLink({ l }: { l: Leave }) {
  if (!l.doc_name) return null;
  return (
    <a className="leave-doc" href={`/api/leaves/${l.id}/document`} target="_blank" rel="noopener" title={`Open ${l.doc_name}`}>
      <Icon n="download" />
      {l.doc_name}
      {l.doc_size ? <span className="muted"> · {kb(l.doc_size)}</span> : null}
    </a>
  );
}

const useLeaves = (enabled = true) => useQuery({ queryKey: ["leaves"], queryFn: () => api<Leave[]>("/api/leaves"), enabled });

function Decision({ l }: { l: Leave }) {
  if (l.status === "pending" || l.status === "cancelled") return null;
  return (
    <div className="small muted" style={{ marginTop: 4 }}>
      {l.decided_by_name && `${l.decided_by_name} · ${fmtDT(l.decided_at)}`}
      {l.reply && <div className="leave-reply">“{l.reply}”</div>}
    </div>
  );
}

// ------------------------------------------------------------------ student side

function ApplyModal({ close }: { close: () => void }) {
  const toast = useToast();
  const changed = useChanged();
  const [busy, run] = useBusy();
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [reason, setReason] = useState("");
  const [file, setFile] = useState<File | null>(null);
  return (
    <>
      <h2>Apply for leave</h2>
      <p className="muted">Your request goes to your batch mentor. Once it's approved, those class days are marked as Leave and don't count against your attendance.</p>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          run(async () => {
            try {
              let document = null;
              if (file) {
                const blob = await shrinkImage(file);
                if (blob.size > DOC_MAX) throw new Error("The document is too large: keep it under 3 MB.");
                document = { name: file.name, data: await toDataUrl(blob) };
              }
              await post("/api/leaves", { from_day: from, to_day: to || from, reason, document });
              close();
              toast("Leave request sent to your mentor");
              await changed();
            } catch (err: any) {
              toast(err.message, "error");
            }
          });
        }}
      >
        <div className="form-grid">
          <div className="field">
            <label htmlFor="lv-from">From</label>
            <input
              id="lv-from"
              type="date"
              required
              value={from}
              onChange={(e) => {
                setFrom(e.target.value);
                if (!to || to < e.target.value) setTo(e.target.value);
              }}
            />
          </div>
          <div className="field">
            <label htmlFor="lv-to">To</label>
            <input id="lv-to" type="date" required min={from || undefined} value={to} onChange={(e) => setTo(e.target.value)} />
          </div>
        </div>
        <div className="field">
          <label htmlFor="lv-reason">Reason</label>
          <textarea id="lv-reason" required maxLength={1000} rows={4} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Why you need leave" />
        </div>
        <div className="field">
          <label htmlFor="lv-doc">Supporting document (optional)</label>
          <input
            id="lv-doc"
            type="file"
            accept={DOC_ACCEPT}
            onChange={(e) => {
              const f = e.target.files?.[0] || null;
              if (f && !f.type.startsWith("image/") && f.size > DOC_MAX) {
                toast("That file is too large: keep it under 3 MB.", "error");
                e.target.value = "";
                return setFile(null);
              }
              setFile(f);
            }}
          />
          <div className="small muted">A medical certificate or letter showing the reason, if you have one. PDF or a photo (JPG, PNG), up to 3 MB.</div>
        </div>
        <div className="modal-actions">
          <button type="button" onClick={close}>
            Cancel
          </button>
          <BusyButton busy={busy} className="primary">
            <Icon n="calendar" />
            Send request
          </BusyButton>
        </div>
      </form>
    </>
  );
}

/** The student's leave requests (on their attendance page), with "Apply for leave". */
export function MyLeaves() {
  const { open, confirm } = useModal();
  const toast = useToast();
  const changed = useChanged();
  const q = useLeaves();
  return (
    <div className="card mb">
      <div className="card-h">
        <h2>
          <Icon n="calendar" />
          Leave requests
        </h2>
        <span className="spacer" />
        <button className="primary" onClick={() => open((c) => <ApplyModal close={c} />)}>
          <Icon n="plus" />
          Apply for leave
        </button>
      </div>
      <Loaded q={q}>
        {(list) =>
          list.length ? (
            <div className="tablewrap">
              <table>
                <thead>
                  <tr>
                    <th>Dates</th>
                    <th>Reason</th>
                    <th>Status</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {list.map((l) => (
                    <tr key={l.id}>
                      <td>
                        {dates(l)}
                        <div className="small muted">{dayCount(l)}</div>
                      </td>
                      <td className="leave-reason">
                        {l.reason}
                        <DocLink l={l} />
                      </td>
                      <td>
                        <Status s={l.status} />
                        {l.status === "pending" && <div className="small muted">With {l.mentor_name || "your mentor"}</div>}
                        <Decision l={l} />
                      </td>
                      <td style={{ textAlign: "right" }}>
                        {l.status === "pending" && (
                          <button
                            className="sm"
                            onClick={() =>
                              confirm("Cancel this leave request?", `${dates(l)}: ${l.reason}`, "Cancel request", async () => {
                                await post(`/api/leaves/${l.id}/cancel`);
                                toast("Leave request cancelled");
                                await changed();
                              })
                            }
                          >
                            Cancel
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <EmptyState msg="No leave requests yet." ic="calendar" />
          )
        }
      </Loaded>
    </div>
  );
}

// ------------------------------------------------------------------ mentor side

function DecideModal({ l, approve, close }: { l: Leave; approve: boolean; close: () => void }) {
  const toast = useToast();
  const changed = useChanged();
  const [busy, run] = useBusy();
  const [reply, setReply] = useState("");
  return (
    <>
      <h2>{approve ? "Approve" : "Reject"} leave</h2>
      <p>
        <b>{l.student_name}</b>
        {l.batch_name && <span className="muted"> · {l.batch_name}</span>}
        <br />
        {dates(l)} <span className="muted">({dayCount(l)})</span>
      </p>
      <div className="leave-quote mb">
        {l.reason}
        <DocLink l={l} />
      </div>
      {approve && <p className="small muted">Those class days will be marked as Leave in attendance (a day already marked present or late is kept).</p>}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          run(async () => {
            try {
              await put(`/api/leaves/${l.id}`, { status: approve ? "approved" : "rejected", reply });
              close();
              toast(approve ? "Leave approved" : "Leave rejected");
              await changed();
            } catch (err: any) {
              toast(err.message, "error");
            }
          });
        }}
      >
        <div className="field">
          <label htmlFor="lv-reply">Reply to the student {approve ? "(optional)" : "(optional, e.g. why)"}</label>
          <textarea id="lv-reply" rows={3} maxLength={1000} value={reply} onChange={(e) => setReply(e.target.value)} />
        </div>
        <div className="modal-actions">
          <button type="button" onClick={close}>
            Cancel
          </button>
          <BusyButton busy={busy} className={approve ? "primary" : "danger solid"}>
            <Icon n={approve ? "check" : "x"} />
            {approve ? "Approve" : "Reject"}
          </BusyButton>
        </div>
      </form>
    </>
  );
}

function DecideButtons({ l }: { l: Leave }) {
  const { open } = useModal();
  return (
    <div className="row" style={{ gap: 6, flexWrap: "nowrap", justifyContent: "flex-end" }}>
      <button className="sm primary" onClick={() => open((c) => <DecideModal l={l} approve close={c} />)}>
        <Icon n="check" />
        Approve
      </button>
      <button className="sm" onClick={() => open((c) => <DecideModal l={l} approve={false} close={c} />)}>
        <Icon n="x" />
        Reject
      </button>
    </div>
  );
}

export function LeavesPage() {
  const { user, isOps } = useSession();
  const q = useLeaves();
  const [st, setSt] = useState<string | null>(null);
  const [text, setText] = useState("");
  const intro =
    user.role === "mentor"
      ? "Leave requests from the students of your batches. Approving marks those class days as Leave in attendance."
      : isOps
        ? "Every student's leave requests and what was decided."
        : "Leave requests from students. Each goes to the batch mentor; you can decide too when needed.";
  return (
    <>
      <div className="head">
        <div>
          <h1>Leave requests</h1>
          <div className="muted">{intro}</div>
        </div>
      </div>
      <Loaded q={q}>
        {(list) => {
          const count = (k: string) => list.filter((l) => l.status === k).length;
          const status = st ?? (count("pending") ? "pending" : "");
          const ql = text.trim().toLowerCase();
          const f = list.filter(
            (l) => (!status || l.status === status) && (!ql || `${l.student_name} ${l.roll_no || ""} ${l.batch_name || ""} ${l.reason}`.toLowerCase().includes(ql)),
          );
          return (
            <>
              <div className="kpis">
                <Kpi ic="inbox" l="Waiting for a decision" v={count("pending")} alert={!isOps && list.some((l) => l.can_decide)} />
                <Kpi ic="check" l="Approved" v={count("approved")} />
                <Kpi ic="x" l="Rejected" v={count("rejected")} />
              </div>
              <div className="card mb">
                <div className="filters">
                  <input type="search" placeholder="Search student, batch or reason" style={{ maxWidth: 280 }} value={text} onChange={(e) => setText(e.target.value)} />
                  <div className="seg">
                    {[["", "All"], ...Object.entries(STATUS).map(([k, v]) => [k, v[0]])].map(([k, l]) => (
                      <button key={k} className={cls(status === k && "on")} onClick={() => setSt(k)}>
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
                {f.length ? (
                  <div className="tablewrap">
                    <table>
                      <thead>
                        <tr>
                          <th>Student</th>
                          <th>Dates</th>
                          <th>Reason</th>
                          <th>Applied</th>
                          <th>Status</th>
                        </tr>
                      </thead>
                      <tbody>
                        {f.map((l) => (
                          <tr key={l.id}>
                            <td>
                              <StudentLink id={l.student_id}>{l.student_name}</StudentLink>
                              <div className="small muted">
                                {[l.roll_no, l.batch_name].filter(Boolean).join(" · ")}
                                {user.role !== "mentor" && l.mentor_name && ` · mentor ${l.mentor_name}`}
                              </div>
                            </td>
                            <td style={{ whiteSpace: "nowrap" }}>
                              {dates(l)}
                              <div className="small muted">{dayCount(l)}</div>
                            </td>
                            <td className="leave-reason">
                  {l.reason}
                  <DocLink l={l} />
                </td>
                            <td className="small" style={{ whiteSpace: "nowrap" }}>
                              {fmtDT(l.created_at)}
                            </td>
                            <td>
                              {l.can_decide ? <DecideButtons l={l} /> : <Status s={l.status} />}
                              <Decision l={l} />
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                ) : (
                  <EmptyState msg={status === "pending" ? "No leave requests waiting." : "No leave requests here."} ic="calendar" />
                )}
              </div>
            </>
          );
        }}
      </Loaded>
    </>
  );
}

/** On a mentor's (or head's) dashboard: the leave requests waiting for them. Shows nothing when there are none. */
export function PendingLeavesCard() {
  const { user } = useSession();
  const q = useLeaves(["mentor", "dept_head", "admin", "academic_head"].includes(user.role));
  const waiting = (q.data || []).filter((l) => l.can_decide && l.for_me);
  if (!waiting.length) return null;
  return (
    <div className="card mb leave-card">
      <div className="card-h">
        <h2>
          <Icon n="calendar" />
          Leave requests waiting for you <span className="badge b-pending">{waiting.length}</span>
        </h2>
        <span className="spacer" />
        <Link to="/leaves">All leave requests →</Link>
      </div>
      <div className="tablewrap">
        <table>
          <tbody>
            {waiting.slice(0, 5).map((l) => (
              <tr key={l.id}>
                <td>
                  <StudentLink id={l.student_id}>{l.student_name}</StudentLink>
                  <div className="small muted">{l.batch_name}</div>
                </td>
                <td style={{ whiteSpace: "nowrap" }}>
                  {dates(l)}
                  <div className="small muted">{dayCount(l)}</div>
                </td>
                <td className="leave-reason">
                  {l.reason}
                  <DocLink l={l} />
                </td>
                <td style={{ textAlign: "right" }}>
                  <DecideButtons l={l} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
