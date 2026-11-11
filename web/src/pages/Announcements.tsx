import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useChanged, useSession } from "../auth";
import { Icon } from "../components/Icon";
import { useModal, useToast } from "../components/overlay";
import { Badge, BusyButton, EmptyState, Loaded, useBusy } from "../components/ui";
import { api, del, formData, post } from "../lib/api";
import { fmtDT, label } from "../lib/format";
import { BatchOptions, DeptOptions } from "./manageModals";

export function Announcements() {
  const { user, meta, institute } = useSession();
  const { open, confirm } = useModal();
  const toast = useToast();
  const changed = useChanged();
  const q = useQuery({ queryKey: ["announcements"], queryFn: () => api<any[]>("/api/announcements") });
  const admin = user.role === "admin";
  const canPost = admin || ["mentor", "faculty"].includes(user.role);
  const who = admin
    ? `You can announce to the whole of ${institute}, a department, a role or a batch.`
    : canPost
      ? `You can announce to the ${user.role === "mentor" ? "batches you mentor or teach" : "batches you teach"}.`
      : `Announcements are posted by the admin (whole ${institute}) and by mentors and faculty (their batches).`;
  const scopeName = (a: any) =>
    a.scope === "all"
      ? "Everyone"
      : a.scope === "batch"
        ? meta.batches.find((b) => String(b.id) === a.scope_value)?.name || "Batch"
        : a.scope === "department"
          ? meta.departments.find((d) => String(d.id) === a.scope_value)?.name || "Department"
          : label(a.scope_value) + "s";
  return (
    <Loaded q={q}>
      {(list) => (
        <>
          <div className="head">
            <div>
              <h1>Announcements</h1>
              <div className="muted">
                {list.length} active {list.length === 1 ? "announcement" : "announcements"}
                {user.role === "student" ? "" : " · " + who}
              </div>
            </div>
            {canPost && (
              <button className="primary" onClick={() => open((close) => <NewAnnouncement close={close} />)}>
                <Icon n="plus" />
                New announcement
              </button>
            )}
          </div>
          <div className="card">
            {list.length ? (
              list.map((a) => (
                <div key={a.id} className={"ann " + (a.priority === "high" ? "high" : "")}>
                  <div className="ann-ico">
                    <Icon n="megaphone" />
                  </div>
                  <div style={{ flex: 1, minWidth: 0 }}>
                    <div className="row">
                      <span className="t">{a.title}</span>
                      {a.priority === "high" && <Badge s="high" txt="important" />}
                      <span className="badge">{scopeName(a)}</span>
                      <span className="spacer" />
                      {(a.created_by === user.id || admin) && (
                        <button
                          className="danger icon"
                          title="Delete"
                          aria-label="Delete"
                          onClick={() =>
                            confirm("Delete this announcement?", "It will disappear for everyone who can see it.", "Delete", async () => {
                              await del("/api/announcements/" + a.id);
                              toast("Announcement deleted");
                              changed();
                            })
                          }
                        >
                          <Icon n="trash" />
                        </button>
                      )}
                    </div>
                    <div style={{ marginTop: 4, whiteSpace: "pre-wrap" }}>{a.body}</div>
                    <div className="small muted" style={{ marginTop: 4 }}>
                      {a.author || ""} · {fmtDT(a.created_at)}
                    </div>
                  </div>
                </div>
              ))
            ) : (
              <EmptyState msg="No announcements right now." ic="megaphone" />
            )}
          </div>
        </>
      )}
    </Loaded>
  );
}

function NewAnnouncement({ close }: { close: () => void }) {
  const { user, meta, institute } = useSession();
  const toast = useToast();
  const changed = useChanged();
  const [busy, run] = useBusy();
  const admin = user.role === "admin";
  const [scope, setScope] = useState(admin ? "all" : "batch");
  return (
    <>
      <h2>New announcement</h2>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          const v = formData(e.currentTarget);
          run(async () => {
            try {
              await post("/api/announcements", v);
              close();
              toast("Announcement published");
              changed();
            } catch (err: any) {
              toast(err.message, "error");
            }
          });
        }}
      >
        <div className="field">
          <label>Title</label>
          <input name="title" required />
        </div>
        <div className="field">
          <label>Message</label>
          <textarea name="body" required />
        </div>
        <div className="form-grid">
          <div className="field">
            <label>Send to</label>
            <select name="scope" value={scope} onChange={(e) => setScope(e.target.value)}>
              {admin ? (
                <>
                  <option value="all">Whole {institute} (everyone)</option>
                  <option value="department">A department</option>
                  <option value="role">A role</option>
                  <option value="batch">A batch</option>
                </>
              ) : (
                <option value="batch">A batch</option>
              )}
            </select>
          </div>
          <div className="field" style={{ display: scope === "all" ? "none" : "" }}>
            <label>{admin ? "Which" : "Batch"}</label>
            <select name="scope_value" required disabled={scope === "all"} key={scope}>
              {scope === "batch" ? (
                <BatchOptions meta={meta} />
              ) : scope === "department" ? (
                <DeptOptions meta={meta} />
              ) : scope === "role" ? (
                ["student", "faculty", "mentor", "staff"].map((r) => (
                  <option key={r} value={r}>
                    {label(r)}s
                  </option>
                ))
              ) : (
                <option value="">—</option>
              )}
            </select>
          </div>
          <div className="field">
            <label>Priority</label>
            <select name="priority">
              <option value="normal">Normal</option>
              <option value="high">Important</option>
            </select>
          </div>
          <div className="field">
            <label>Expires (optional)</label>
            <input name="expires_at" type="date" />
          </div>
        </div>
        <div className="modal-actions">
          <button type="button" onClick={close}>
            Cancel
          </button>
          <BusyButton busy={busy} className="primary">
            <Icon n="megaphone" />
            Publish
          </BusyButton>
        </div>
      </form>
    </>
  );
}
