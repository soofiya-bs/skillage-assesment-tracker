"""Skillage Assessment Tracker - FastAPI application.

    python run.py            local server (uvicorn) on http://localhost:8000
    api/index.py             the same `app` on Vercel's Python runtime

The routes live in server/routes/ (one router per area), request bodies in server/schemas.py,
and the auth / role / CSRF dependencies and per-request database handling in server/deps.py.
Interactive API docs: http://localhost:8000/api/docs (local runs; set SKILLAGE_API_DOCS=1 elsewhere).
"""
import asyncio
import mimetypes
import os
import secrets
import sys
import threading
import traceback
from http.server import BaseHTTPRequestHandler
from urllib.parse import unquote, urlsplit

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import Response
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import security
from .auth import Forbidden
from .db import ROOT, init_db, using_postgres
from .deps import ApiError, error_response
from .routes import ROUTERS

WEB = ROOT / "public"  # also served directly by the Vercel CDN
MAX_BODY = 5 * 1024 * 1024

# Content-Security-Policy: only our own scripts; fonts from Google; no framing by other sites.
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
       "font-src 'self' https://fonts.gstatic.com; img-src 'self' data:; connect-src 'self'; "
       "manifest-src 'self'; worker-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'")
# the API docs page (local only by default) loads Swagger UI from a CDN
DOCS_CSP = ("default-src 'self'; script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
            "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; img-src 'self' data: https://fastapi.tiangolo.com; "
            "connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'")
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "microphone=(self), camera=(self), geolocation=()",
}

DOCS = os.environ.get("SKILLAGE_API_DOCS", "1" if not using_postgres() else "0") == "1"


# ================================================================ error alerts (optional)
# Set SENTRY_DSN (Vercel → Project → Settings → Environment Variables) to get an email for every
# server error, with its reference code. Without it, errors only go to the server log.
def _init_sentry():
    dsn = os.environ.get("SENTRY_DSN")
    if not dsn:
        return None
    try:
        import sentry_sdk
    except ImportError:
        print("SENTRY_DSN is set but sentry-sdk is not installed (pip install -r requirements.txt)")
        return None
    sentry_sdk.init(
        dsn=dsn,
        environment=os.environ.get("VERCEL_ENV") or ("local" if not using_postgres() else "production"),
        release=os.environ.get("VERCEL_GIT_COMMIT_SHA") or None,
        max_request_body_size="never",   # never send request bodies (they can hold passwords)
        data_collection={"user_info": False, "stack_frame_variables": False, "http_bodies": []},
        traces_sample_rate=0.0,          # errors only, no performance tracing
        default_integrations=False,      # errors reach Sentry only through report_error below
        auto_enabling_integrations=False,
        before_send=scrub_event,
    )
    return sentry_sdk


def scrub_event(event, hint):
    """Only the error itself leaves the server: no request data, user, IP or local variables
    (a stack frame's variables can hold a password or a student's details)."""
    for k in ("request", "user", "server_name", "breadcrumbs", "extra"):
        event.pop(k, None)
    for exc in (event.get("exception") or {}).get("values") or []:
        for frame in (exc.get("stacktrace") or {}).get("frames") or []:
            frame.pop("vars", None)
    return event


SENTRY = _init_sentry()


def report_error(ref, method, path):
    """Send the exception being handled to Sentry (when configured), tagged with its reference code."""
    if SENTRY is None:
        return
    try:
        with SENTRY.new_scope() as scope:
            scope.set_tag("ref", ref)
            scope.set_tag("endpoint", f"{method} {path}")
            SENTRY.capture_exception()
    except Exception:
        traceback.print_exc()  # an alerting problem must never hide the original error

app = FastAPI(
    title="Skillage Assessment Tracker API",
    version="2.0",
    docs_url="/api/docs" if DOCS else None,
    redoc_url=None,
    openapi_url="/api/openapi.json" if DOCS else None,
    swagger_ui_oauth2_redirect_url=None,
)
for r in ROUTERS:
    app.include_router(r)


# ================================================================ errors -> {"error": "..."}
@app.exception_handler(ApiError)
async def _api_error(request, e):
    return error_response(e.status, e.msg)


@app.exception_handler(security.RateLimited)
async def _rate_limited(request, e):
    return error_response(429, str(e))


@app.exception_handler(Forbidden)
async def _forbidden(request, e):
    return error_response(403, str(e))


@app.exception_handler(RequestValidationError)
async def _invalid(request, e):
    errs = e.errors()
    if any(x.get("type") == "json_invalid" for x in errs):
        return error_response(400, "Invalid JSON")
    first = errs[0] if errs else {}
    field = ".".join(str(p) for p in first.get("loc", ()) if p != "body") or "request"
    return error_response(400, f"Invalid value for {field}: {first.get('msg', 'invalid')}")


@app.exception_handler(StarletteHTTPException)
async def _http_error(request, e):
    if e.status_code in (404, 405):
        return error_response(404, "Unknown endpoint" if request.url.path.startswith("/api/") else "Not found")
    return error_response(e.status_code, str(e.detail))
# (any other exception is logged and answered with a 500 by SecurityMiddleware below)


# ================================================================ middleware: size limit + security headers
class SecurityMiddleware:
    """Pure ASGI middleware: refuses oversized API bodies and adds the security headers
    (CSP, framing, sniffing, HSTS behind HTTPS, no-store on JSON) to every response."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
        path = scope.get("path", "")
        https = headers.get("x-forwarded-proto", "").lower() == "https"
        csp = DOCS_CSP if DOCS and path == "/api/docs" else CSP

        async def send_wrapper(msg):
            if msg["type"] == "http.response.start":
                hs = list(msg.get("headers", []))
                names = {k.lower() for k, _ in hs}
                for k, v in SECURITY_HEADERS.items():
                    hs.append((k.lower().encode(), v.encode()))
                hs.append((b"content-security-policy", csp.encode()))
                if https:
                    hs.append((b"strict-transport-security", b"max-age=31536000; includeSubDomains"))
                ctype = next((v for k, v in hs if k.lower() == b"content-type"), b"")
                if ctype.startswith(b"application/json") and b"cache-control" not in names:
                    hs.append((b"cache-control", b"no-store"))
                msg = {**msg, "headers": hs}
            await send(msg)

        if path.startswith("/api/"):
            try:
                n = int(headers.get("content-length") or 0)
            except ValueError:
                n = 0
            if n > MAX_BODY:
                return await error_response(413, "That request is too large.")(scope, receive, send_wrapper)
        try:
            await self.app(scope, receive, send_wrapper)
        except Exception:  # anything that escaped the exception handlers
            # a short reference ties what the person sees to the full traceback in the server log
            # (Vercel → Project → Logs: search for "ref=<code>")
            ref = secrets.token_hex(4)
            print(f"ERROR ref={ref} {scope.get('method', '')} {path}", file=sys.stderr, flush=True)
            traceback.print_exc()
            report_error(ref, scope.get("method", ""), path)
            await error_response(500, f"Something went wrong on the server (reference {ref}). Please try again; "
                                      "if it keeps happening, send this reference to your admin.")(scope, receive, send_wrapper)


app.add_middleware(SecurityMiddleware)


# ================================================================ pages (local runs; Vercel serves public/ itself)
NOT_BUILT = ("The web app has not been built yet. Run these once in the project folder, then reload:\n\n"
             "    npm install\n    npm run build\n\nThe API already works: /api/docs")


@app.api_route("/{path:path}", methods=["GET", "POST", "PUT", "DELETE", "PATCH"], include_in_schema=False)
async def pages(path: str, request: Request):
    if request.url.path.startswith("/api/"):
        return error_response(404, "Unknown endpoint")
    if request.method != "GET":
        return error_response(404, "Not found")
    if not (WEB / "index.html").is_file():
        return Response(NOT_BUILT, status_code=503, media_type="text/plain; charset=utf-8")
    path = path or "index.html"
    f = (WEB / path).resolve()
    if not str(f).startswith(str(WEB.resolve())) or not f.is_file():
        f = WEB / "index.html"
    ctype = mimetypes.guess_type(str(f))[0] or "application/octet-stream"
    if f.suffix == ".webmanifest":
        ctype = "application/manifest+json"
    if ctype.startswith(("text", "application/j")):
        ctype += "; charset=utf-8"
    return Response(f.read_bytes(), media_type=ctype, headers={"Cache-Control": "no-cache"})


# ================================================================ running it
def serve(host="0.0.0.0", port=8000):
    """Local server (python run.py)."""
    import uvicorn
    init_db()
    print(f"Skillage Assessment Tracker running on http://localhost:{port}")
    quiet = os.environ.get("SKILLAGE_QUIET") == "1"
    uvicorn.run(app, host=host, port=port, log_level="warning" if quiet else "info",
                access_log=not quiet, server_header=False)


# ---------------------------------------------------------------- standard-library bridge
# `Handler` serves the same ASGI app from Python's built-in http.server. The test-suite uses it
# (ThreadingHTTPServer(..., app.Handler)), so the tests run against the real FastAPI app.
_loop, _loop_lock = None, threading.Lock()


def _event_loop():
    global _loop
    with _loop_lock:
        if _loop is None:
            _loop = asyncio.new_event_loop()
            threading.Thread(target=_loop.run_forever, daemon=True, name="skillage-asgi").start()
        return _loop


class Handler(BaseHTTPRequestHandler):
    server_version = "SkillageTracker/2.0"
    protocol_version = "HTTP/1.0"

    def log_message(self, fmt, *args):
        if os.environ.get("SKILLAGE_QUIET") != "1":
            super().log_message(fmt, *args)

    def do_GET(self):
        self._asgi("GET")

    def do_POST(self):
        self._asgi("POST")

    def do_PUT(self):
        self._asgi("PUT")

    def do_DELETE(self):
        self._asgi("DELETE")

    def do_PATCH(self):
        self._asgi("PATCH")

    def _asgi(self, method):
        u = urlsplit(self.path)
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = 0
        body = self.rfile.read(n) if 0 < n <= MAX_BODY else b""
        scope = {
            "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
            "method": method, "scheme": "http", "root_path": "",
            "path": unquote(u.path), "raw_path": u.path.encode("latin-1"),
            "query_string": u.query.encode("latin-1"),
            "headers": [(k.lower().encode("latin-1"), v.encode("latin-1")) for k, v in self.headers.items()],
            "client": tuple(self.client_address[:2]), "server": tuple(self.server.server_address[:2]),
        }
        sent = {"status": 500, "headers": [], "body": []}
        chunks = [{"type": "http.request", "body": body, "more_body": False}]

        async def receive():
            if chunks:
                return chunks.pop()
            await asyncio.Event().wait()  # no more body; wait until cancelled

        async def send(msg):
            if msg["type"] == "http.response.start":
                sent["status"], sent["headers"] = msg["status"], msg.get("headers", [])
            elif msg["type"] == "http.response.body":
                sent["body"].append(msg.get("body", b""))

        asyncio.run_coroutine_threadsafe(app(scope, receive, send), _event_loop()).result()
        data = b"".join(sent["body"])
        self.send_response(sent["status"])
        for k, v in sent["headers"]:
            if k.lower() != b"content-length":
                self.send_header(k.decode("latin-1"), v.decode("latin-1"))
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)
