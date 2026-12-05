"""In-app notifications: short messages for one person (e.g. "Your leave was approved"), shown under the
bell in the menu with an unread count. Other modules create them with notify(); nothing is emailed.
"""
from ..db import row, rows
from ..schemas import NotificationsReadIn
from .attendance import now_ist
from .common import Ctx, DbRouter, Depends, signed_in

router = DbRouter(tags=["notifications"])


def notify(c, user_id, kind, title, body=None, link=None):
    """Add a notification for user_id (the caller commits)."""
    c.execute("INSERT INTO notifications(user_id, kind, title, body, link, created_at) VALUES (?,?,?,?,?,?)",
              (user_id, kind, title[:200], (body or "")[:1000] or None, link, now_ist().strftime("%Y-%m-%d %H:%M:%S")))


def _unread(c, uid):
    return row(c, "SELECT COUNT(*) n FROM notifications WHERE user_id = ? AND read_at IS NULL", (uid,))["n"]


@router.get("/api/notifications")
def my_notifications(ctx: Ctx = Depends(signed_in)):
    """The latest 50 notifications, newest first, and how many are unread."""
    uid = ctx.user["id"]
    items = rows(ctx.conn, """SELECT id, kind, title, body, link, read_at, created_at FROM notifications
                              WHERE user_id = ? ORDER BY id DESC LIMIT 50""", (uid,))
    return {"items": items, "unread": _unread(ctx.conn, uid)}


@router.get("/api/notifications/unread-count")
def unread_count(ctx: Ctx = Depends(signed_in)):
    return {"unread": _unread(ctx.conn, ctx.user["id"])}


@router.post("/api/notifications/read")
def mark_read(b: NotificationsReadIn, ctx: Ctx = Depends(signed_in)):
    """Mark some (ids) or all of this person's notifications as read."""
    c, uid = ctx.conn, ctx.user["id"]
    stamp = now_ist().strftime("%Y-%m-%d %H:%M:%S")
    ids = b.ids if isinstance(b.ids, list) else None
    if ids is None:
        c.execute("UPDATE notifications SET read_at = ? WHERE user_id = ? AND read_at IS NULL", (stamp, uid))
    else:
        for i in ids[:200]:
            try:
                i = int(i)
            except (TypeError, ValueError):
                continue
            c.execute("UPDATE notifications SET read_at = ? WHERE id = ? AND user_id = ? AND read_at IS NULL", (stamp, i, uid))
    c.commit()
    return {"ok": True, "unread": _unread(c, uid)}
