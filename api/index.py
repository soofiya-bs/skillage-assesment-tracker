"""Vercel entry point: every request (pages and /api/*) is handled by the app's own HTTP handler.

Vercel's Python runtime serves a BaseHTTPRequestHandler subclass named `handler`.
Data lives in Postgres (DATABASE_URL, added by the Neon integration); see DEPLOY.md.
"""
import os
import sys
import time

# Server-side dates and deadlines use Indian time, as they do locally.
os.environ["TZ"] = "Asia/Kolkata"
if hasattr(time, "tzset"):
    time.tzset()
os.environ.setdefault("SKILLAGE_QUIET", "1")

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from urllib.parse import parse_qsl, urlencode, urlsplit  # noqa: E402

from server.app import Handler  # noqa: E402


class handler(Handler):
    def _dispatch(self, method):
        # vercel.json rewrites every URL to /api/index?__path=<original path>; put the original back
        u = urlsplit(self.path)
        q = parse_qsl(u.query, keep_blank_values=True)
        orig = [v for k, v in q if k == "__path"]
        if orig:
            rest = [(k, v) for k, v in q if k != "__path"]
            self.path = (orig[0] or "/") + ("?" + urlencode(rest) if rest else "")
        return super()._dispatch(method)
