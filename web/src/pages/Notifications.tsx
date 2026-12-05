import { useEffect } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { Icon } from "../components/Icon";
import { EmptyState, Loaded } from "../components/ui";
import { api, post } from "../lib/api";
import { cls, fmtDT } from "../lib/format";

// In-app notifications (e.g. "Your leave was approved"). The menu shows how many are unread; opening this page
// marks them read. Other features add them on the server with notifications.notify().

type Note = { id: number; kind: string; title: string; body: string | null; link: string | null; read_at: string | null; created_at: string };
type Notes = { items: Note[]; unread: number };

const ICON: Record<string, string> = { leave_approved: "check", leave_rejected: "x" };
const TONE: Record<string, string> = { leave_approved: "ok", leave_rejected: "bad" };

export const useUnreadNotifications = (enabled = true) =>
  useQuery({
    queryKey: ["notifications-unread"],
    queryFn: () => api<{ unread: number }>("/api/notifications/unread-count"),
    enabled,
    refetchInterval: 60000,
  });

function NoteRow({ n, fresh }: { n: Note; fresh: boolean }) {
  const inner = (
    <>
      <span className={cls("note-ic", TONE[n.kind])}>
        <Icon n={ICON[n.kind] || "bell"} />
      </span>
      <div className="note-text">
        <b>{n.title}</b>
        {n.body && <div className="small">{n.body}</div>}
        <div className="small muted">{fmtDT(n.created_at)}</div>
      </div>
      {fresh && <span className="note-dot" aria-label="New" />}
    </>
  );
  return n.link ? (
    <Link to={n.link} className={cls("note", fresh && "fresh")}>
      {inner}
    </Link>
  ) : (
    <div className={cls("note", fresh && "fresh")}>{inner}</div>
  );
}

export function NotificationsPage() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["notifications"], queryFn: () => api<Notes>("/api/notifications") });
  const unread = q.data?.unread || 0;
  useEffect(() => {
    // seen now: mark them read (they stay highlighted on this visit)
    if (unread) post("/api/notifications/read", {}).then(() => qc.invalidateQueries({ queryKey: ["notifications-unread"] }));
  }, [unread, qc]);
  return (
    <>
      <div className="head">
        <div>
          <h1>Notifications</h1>
          <div className="muted">Updates for you, such as decisions on your leave requests.</div>
        </div>
      </div>
      <Loaded q={q}>
        {(d) => (
          <div className="card notes">
            {d.items.length ? d.items.map((n) => <NoteRow key={n.id} n={n} fresh={!n.read_at} />) : <EmptyState msg="No notifications yet." ic="bell" />}
          </div>
        )}
      </Loaded>
    </>
  );
}

/** On the dashboard: unread notifications, if any (nothing otherwise). */
export function UnreadNotificationsCard() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["notifications"], queryFn: () => api<Notes>("/api/notifications") });
  const fresh = (q.data?.items || []).filter((n) => !n.read_at);
  if (!fresh.length) return null;
  return (
    <div className="card mb notes">
      <div className="card-h">
        <h2>
          <Icon n="bell" />
          New for you <span className="badge b-pending">{fresh.length}</span>
        </h2>
        <span className="spacer" />
        <button
          className="sm"
          onClick={async () => {
            await post("/api/notifications/read", { ids: fresh.map((n) => n.id) });
            await qc.invalidateQueries({ queryKey: ["notifications"] });
            await qc.invalidateQueries({ queryKey: ["notifications-unread"] });
          }}
        >
          Mark as read
        </button>
      </div>
      {fresh.slice(0, 5).map((n) => (
        <NoteRow key={n.id} n={n} fresh />
      ))}
    </div>
  );
}
