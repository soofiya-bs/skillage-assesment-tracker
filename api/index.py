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

from server.app import Handler  # noqa: E402


class handler(Handler):
    pass
