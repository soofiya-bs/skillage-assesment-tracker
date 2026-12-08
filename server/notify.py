"""In-app notifications: adding one (shared by the leave, notification and other routes)."""
from .clock import now_ist


def notify(c, user_id, kind, title, body=None, link=None):
    """Add a notification for user_id (the caller commits)."""
    c.execute("INSERT INTO notifications(user_id, kind, title, body, link, created_at) VALUES (?,?,?,?,?,?)",
              (user_id, kind, title[:200], (body or "")[:1000] or None, link, now_ist().strftime("%Y-%m-%d %H:%M:%S")))
