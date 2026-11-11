"""Vercel entry point: the FastAPI (ASGI) `app` handles every /api/* request.

Vercel's Python runtime serves an ASGI application named `app`. Pages and assets in public/
are served by Vercel's CDN. Data lives in Postgres (DATABASE_URL, added by the Neon
integration); see DEPLOY.md.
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

from urllib.parse import parse_qsl, urlencode  # noqa: E402

from server.app import app  # noqa: E402


class RestoreRewrittenPath:
    """vercel.json rewrites /api/<x> to /api/index?__path=/api/<x>; put the original path back."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            q = parse_qsl(scope.get("query_string", b"").decode("latin-1"), keep_blank_values=True)
            orig = [v for k, v in q if k == "__path"]
            if orig:
                path = orig[0] or "/"
                rest = urlencode([(k, v) for k, v in q if k != "__path"])
                scope = {**scope, "path": path, "raw_path": path.encode("utf-8"),
                         "query_string": rest.encode("latin-1")}
        await self.app(scope, receive, send)


app.add_middleware(RestoreRewrittenPath)
