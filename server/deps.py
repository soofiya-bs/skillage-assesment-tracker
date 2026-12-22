"""Request plumbing shared by every route: the per-request database handle, the request
context (`Ctx`), the auth / CSRF / role dependencies, errors and the audit-log hook.

How a request runs
------------------
Route handlers are ordinary (synchronous) functions. Each request gets ONE worker thread
(`RequestDb`) and everything that touches the database - opening the connection, the session
lookup, the handler itself, the audit entry and releasing the connection - runs on that thread.
SQLite connections may only be used by the thread that opened them, and `scoring` keeps a
per-thread memo, so this matters. `DbRouter` does the hand-off automatically: register a plain
`def` handler on a `DbRouter` and it is run on the request's thread.

Auth
----
    ctx: Ctx = Depends(public)            no login needed (login, config, password reset)
    ctx: Ctx = Depends(signed_in)         any logged-in user
    ctx: Ctx = Depends(require_roles(X))  logged in and role in X, else 403

Browsers authenticate with the httpOnly `sk_session` cookie; any change they make must echo the
readable `sk_csrf` cookie in an `X-CSRF-Token` header (double-submit check). API clients send
`Authorization: Bearer <token>` instead and skip the CSRF check.
"""
import asyncio
import functools
import inspect
import json
import secrets
import traceback
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import parse_qs

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response
from pydantic import BaseModel

from . import auth, scoring, security
from .db import acquire, ensure_schema, release


# ================================================================ errors
class ApiError(Exception):
    """Raise from a handler to answer {"error": msg} with this HTTP status."""

    def __init__(self, status, msg):
        super().__init__(msg)
        self.status, self.msg = status, msg


class RawResponse:
    """Return from a handler for a non-JSON body (CSV downloads)."""

    def __init__(self, body, ctype, headers=None):
        self.body, self.ctype, self.headers = body, ctype, headers or {}


def json_response(status, data, cookies=(), headers=None):
    resp = Response(json.dumps(data, default=str), status_code=status,
                    media_type="application/json; charset=utf-8", headers=headers)
    for c in cookies:
        resp.raw_headers.append((b"set-cookie", c.encode("latin-1")))
    return resp


def error_response(status, msg, cookies=()):
    return json_response(status, {"error": msg}, cookies)


# ================================================================ per-request database thread
class RequestDb:
    """One worker thread per request; every database call of the request runs on it."""

    def __init__(self):
        self._ex = ThreadPoolExecutor(max_workers=1, thread_name_prefix="skillage-req")
        self.conn = None

    async def run(self, fn, *args, **kwargs):
        return await asyncio.get_running_loop().run_in_executor(
            self._ex, functools.partial(fn, *args, **kwargs))

    def close(self):
        self._ex.shutdown(wait=False)


def _open_conn():
    scoring.begin_request()
    return acquire()


def _start_request(conn):
    """Confirm the schema is current, then hold the handler's commits until the request ends."""
    ensure_schema(conn)
    conn.defer_commit, conn.commit_requested = True, False


async def open_db():
    """Dependency: a pooled connection (server/db.py acquire/release) for this request."""
    db = RequestDb()
    try:
        db.conn = await db.run(_open_conn)
    except Exception:
        traceback.print_exc()
        db.close()
        raise ApiError(503, "The database is not reachable right now. Please try again shortly.")
    try:
        await db.run(_start_request, db.conn)
        yield db
    finally:
        try:
            await db.run(release, db.conn)
        finally:
            db.close()


# ================================================================ request context
def client_ip(request):
    h = request.headers
    fwd = h.get("X-Forwarded-For") or h.get("X-Real-IP") or ""
    return fwd.split(",")[0].strip() or (request.client.host if request.client else "")


def is_https(request):
    return (request.headers.get("X-Forwarded-Proto") or "").lower() == "https"


def _cookies(request):
    out = {}
    for part in (request.headers.get("Cookie") or "").split(";"):
        k, _, v = part.strip().partition("=")
        if k:
            out[k] = v
    return out


class Ctx:
    """What a handler gets: the connection, the signed-in user (None on public routes),
    the session token, query parameters and helpers for the session cookies."""

    def __init__(self, request, db, token, bearer, cookies, raw_body):
        self.request, self.db, self.conn = request, db, db.conn
        self.user, self.token, self.bearer, self.cookies = None, token, bearer, cookies
        self.raw_body = raw_body  # the JSON body exactly as sent (used for the audit log)
        self.headers = request.headers
        self.ip = client_ip(request)
        self.secure = is_https(request)
        self.set_cookies = []
        self._q = parse_qs(request.url.query)

    def q(self, k):
        """A query-string value (blank values count as missing), or None."""
        v = self._q.get(k)
        return v[0] if v else None

    def start_session(self, token):
        """Log-in cookies: the session token is httpOnly (scripts can't read it); the CSRF
        token is readable so the page can echo it back in a header on every change."""
        age = auth.SESSION_HOURS * 3600
        sec = "; Secure" if self.secure else ""
        self.set_cookies.append(f"sk_session={token}; Path=/; Max-Age={age}; HttpOnly; SameSite=Lax{sec}")
        self.set_cookies.append(f"sk_csrf={secrets.token_urlsafe(24)}; Path=/; Max-Age={age}; SameSite=Lax{sec}")

    def end_session(self):
        for name in ("sk_session", "sk_csrf"):
            self.set_cookies.append(f"{name}=; Path=/; Max-Age=0; SameSite=Lax")


async def _raw_json(request):
    if request.method == "GET":
        return {}
    data = await request.body()  # already read (and cached) by FastAPI when the route has a body
    if not data:
        return {}
    try:
        return json.loads(data)
    except ValueError:
        raise ApiError(400, "Invalid JSON")


# ================================================================ auth dependencies
async def public(request: Request, db: RequestDb = Depends(open_db)) -> Ctx:
    """No login required. The session token (if any) is still available as ctx.token."""
    cookies = _cookies(request)
    bearer = (request.headers.get("Authorization") or "").replace("Bearer ", "").strip()
    token = bearer or cookies.get("sk_session") or None
    return Ctx(request, db, token, bearer, cookies, await _raw_json(request))


async def signed_in(ctx: Ctx = Depends(public)) -> Ctx:
    """Any logged-in user (cookie session or bearer token)."""
    # cookie-authenticated changes must echo the CSRF cookie in a header (a forged
    # cross-site request can send the cookie but cannot read it to copy it)
    if ctx.request.method != "GET" and not ctx.bearer and ctx.cookies.get("sk_session"):
        sent = ctx.headers.get("X-CSRF-Token") or ""
        if not sent or not secrets.compare_digest(sent, ctx.cookies.get("sk_csrf") or ""):
            raise ApiError(403, "Your session check failed. Please reload the page.")
    ctx.user = await ctx.db.run(auth.user_from_token, ctx.conn, ctx.token)
    if not ctx.user:
        if ctx.token and await ctx.db.run(auth.was_replaced, ctx.conn, ctx.token):
            raise ApiError(401, auth.REPLACED_MSG)
        raise ApiError(401, "Please log in.")
    return ctx


def require_roles(*role_sets):
    """Dependency factory: logged in AND role in any of the given sets/names."""
    allowed = set()
    for r in role_sets:
        allowed |= {r} if isinstance(r, str) else set(r)

    async def check_role(ctx: Ctx = Depends(signed_in)) -> Ctx:
        if ctx.user["role"] not in allowed:
            raise ApiError(403, "Your role cannot do this.")
        return ctx
    check_role.allowed_roles = frozenset(allowed)
    return check_role


# ================================================================ audit log
# every successful change by staff goes to the audit log, except these routine actions
# (grievance text is confidential, so raising one and the replies stay out of the audit log)
AUDIT_SKIP = {"login", "logout", "ask", "assistant_ask", "change_own_password", "submit_task", "create_referral",
              "create_grievance", "reply_grievance"}


def _audit_detail(body):
    out = {}
    for k, v in (body if isinstance(body, dict) else {}).items():
        if "password" in k.lower() or k in ("token", "current", "new"):
            continue
        if k == "csv":
            out["csv_rows"] = len([x for x in str(v).splitlines() if x.strip()])
        elif k == "grades" and isinstance(v, list):
            out["grades"] = len(v)
        else:
            out[k] = v if not isinstance(v, str) else v[:200]
    return out


# ================================================================ router that runs handlers on the request thread
def _run_handler(fn, ctx, kwargs):
    """Runs on the request's database thread: handler, audit entry, ONE commit, response.

    The request is one transaction. A handler's own conn.commit() calls are held back (see
    db.PgConn.commit); its changes and the audit entry are committed together here, after the
    handler succeeds. Any error rolls back everything the request wrote, so a failure halfway
    through never leaves half-saved data. (conn.commit_now() is for the rare write that must
    survive a failed request, such as counting a failed login.)"""
    conn = ctx.conn
    try:
        res = fn(**kwargs)
        u = ctx.user
        if ctx.request.method != "GET" and u and u["role"] != "student" and fn.__name__ not in AUDIT_SKIP:
            security.audit(ctx, fn.__name__, ctx.request.url.path, _audit_detail(ctx.raw_body))
        if ctx.request.method != "GET" or conn.commit_requested:
            conn.commit_now()
    except ApiError as e:
        conn.rollback()
        return error_response(e.status, e.msg, ctx.set_cookies)
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.commit_requested = False
    if isinstance(res, Response):
        return res
    if isinstance(res, RawResponse):
        resp = Response(res.body, media_type=res.ctype, headers=res.headers)
        for c in ctx.set_cookies:
            resp.raw_headers.append((b"set-cookie", c.encode("latin-1")))
        return resp
    return json_response(200, res, ctx.set_cookies)


def _on_request_thread(fn):
    sig = inspect.signature(fn)
    models = {n: p.annotation for n, p in sig.parameters.items()
              if inspect.isclass(p.annotation) and issubclass(p.annotation, BaseModel)}
    ctx_names = [n for n, p in sig.parameters.items() if p.annotation is Ctx]
    if not ctx_names:
        raise TypeError(f"{fn.__name__} needs a `ctx: Ctx = Depends(...)` parameter")

    @functools.wraps(fn)  # FastAPI reads the parameters (and their Depends) from `fn`
    async def endpoint(**kwargs):
        for name, model in models.items():  # an empty request body counts as {}
            if kwargs.get(name) is None:
                kwargs[name] = model()
        ctx = kwargs[ctx_names[0]]
        return await ctx.db.run(_run_handler, fn, ctx, kwargs)
    return endpoint


class DbRouter(APIRouter):
    """APIRouter whose plain `def` handlers run on the request's database thread, with the
    audit hook applied and the result sent as JSON (dict/list) or as a RawResponse."""

    def add_api_route(self, path, endpoint, **kwargs):
        if not inspect.iscoroutinefunction(endpoint):
            endpoint = _on_request_thread(endpoint)
        kwargs.setdefault("response_class", Response)
        return super().add_api_route(path, endpoint, **kwargs)
