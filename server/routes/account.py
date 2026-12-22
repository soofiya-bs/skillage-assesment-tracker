"""Log in / out, passwords, public config, the audit log and daily housekeeping."""
import html
import os
import time

from .. import auth, scoring, security
from ..db import institute_name, row, rows
from ..schemas import ForgotPasswordIn, LoginIn, PasswordChangeIn, ResetPasswordIn
from .common import ApiError, Ctx, DbRouter, Depends, _int, public, require_roles, signed_in

router = DbRouter(tags=["account"])


@router.post("/api/login")
def login(b: LoginIn, ctx: Ctx = Depends(public)):
    email = (b.email or "").strip()
    security.check_login_allowed(ctx.conn, email, ctx.ip)  # raises RateLimited -> 429
    res = auth.login(ctx.conn, email, b.password)
    if not res:
        security.record_failed_login(ctx.conn, email, ctx.ip)
        raise ApiError(401, "Invalid email or password.")
    security.clear_failed_logins(ctx.conn, email)
    ctx.conn.commit()
    ctx.start_session(res[0])  # httpOnly cookie; the browser never sees the token itself
    out = {"user": res[1]}
    if b.want_token:  # API clients and tests use a bearer token instead of cookies
        out["token"] = res[0]
    return out


@router.post("/api/logout")
def logout(ctx: Ctx = Depends(public)):
    tok = ctx.token or ctx.cookies.get("sk_session")
    if tok:
        auth.logout(ctx.conn, tok)
    ctx.end_session()
    return {"ok": True}


@router.post("/api/me/password")
def change_own_password(b: PasswordChangeIn, ctx: Ctx = Depends(signed_in)):
    """Change your own password (also clears the 'must change on first login' flag)."""
    u = ctx.user
    full = row(ctx.conn, "SELECT password_hash FROM users WHERE id = ?", (u["id"],))
    if not auth.verify_password(b.current or "", full["password_hash"]):
        raise ApiError(400, "Your current password is not correct.")
    new = b.new or ""
    problem = security.check_password_rules(new, u["email"])
    if problem:
        raise ApiError(400, problem)
    if new == (b.current or ""):
        raise ApiError(400, "Choose a password different from the current one.")
    security.set_password(ctx.conn, u["id"], new, must_change=False, keep_session=ctx.token)
    security.audit(ctx, "password.change_own", u["email"])
    ctx.conn.commit()
    return {"ok": True}


@router.post("/api/password/forgot")
def forgot_password(b: ForgotPasswordIn, ctx: Ctx = Depends(public)):
    """Email a one-hour reset link. Always answers the same way, so it can't reveal who has an account."""
    if not security.email_enabled():
        raise ApiError(400, "Password reset by email isn't set up yet. Please ask your admin to reset your password.")
    email = (b.email or "").strip().lower()
    security.check_login_allowed(ctx.conn, email, ctx.ip)
    u = row(ctx.conn, "SELECT id, name, email FROM users WHERE lower(email) = ? AND active = 1", (email,))
    if u and security.reset_requests_recent(ctx.conn, email) < security.RESET_MAX_PER_EMAIL:
        security.record_reset_request(ctx.conn, email)
        token = security.create_reset(ctx.conn, u["id"])
        ctx.conn.commit_now()  # the link must be saved before it is emailed
        base = os.environ.get("APP_URL") or f"{'https' if ctx.secure else 'http'}://{ctx.headers.get('Host', 'localhost')}"
        link = f"{base.rstrip('/')}/#/reset?token={token}"
        inst = html.escape(institute_name(ctx.conn))
        security.send_email(u["email"], f"Reset your {institute_name(ctx.conn)} password", f"""
            <p>Hi {html.escape(u['name'].split()[0])},</p>
            <p>Use the link below to choose a new password for the {inst} Assessment Tracker.
               It works once and expires in {security.RESET_HOURS} hour.</p>
            <p><a href="{link}">Choose a new password</a></p>
            <p>If you didn't ask for this, you can ignore this email.</p>""")
    return {"ok": True, "message": "If that email has an account, a reset link is on its way."}


@router.post("/api/password/reset")
def reset_password_with_token(b: ResetPasswordIn, ctx: Ctx = Depends(public)):
    uid = security.consume_reset(ctx.conn, b.token)
    if not uid:
        raise ApiError(400, "This reset link is invalid or has expired. Ask for a new one.")
    u = row(ctx.conn, "SELECT email FROM users WHERE id = ?", (uid,))
    problem = security.check_password_rules(b.password, u["email"])
    if problem:
        ctx.conn.rollback()
        raise ApiError(400, problem)
    security.set_password(ctx.conn, uid, b.password, must_change=False)
    ctx.conn.commit()
    return {"ok": True}


@router.get("/api/cron/cleanup")
def cron_cleanup(ctx: Ctx = Depends(public)):
    """Daily housekeeping (Vercel Cron, 02:00 India time). Requires CRON_SECRET when one is configured.

    Also works out every batch's scores for the new day: they depend on the date (30-day trend), so
    without this the first person to open a dashboard each morning would wait for all of them."""
    secret = os.environ.get("CRON_SECRET")
    if secret and (ctx.headers.get("Authorization") or "") != f"Bearer {secret}":
        raise ApiError(401, "Not allowed.")
    from .attendance_qr import finalize_due
    closed = finalize_due(ctx.conn)  # QR sessions nobody opened again after their time was up
    removed = security.cleanup(ctx.conn)
    started = time.monotonic()
    scored = len(scoring.compute_all(ctx.conn))
    return {"ok": True, "removed": removed, "closed_sessions": closed, "scored_students": scored,
            "scoring_seconds": round(time.monotonic() - started, 1)}


def demo_mode(conn):
    """One-click demo logins: only for a local copy filled with demo data (python run.py --seed),
    never on a deployed (Postgres) copy unless SKILLAGE_DEMO=1. SKILLAGE_DEMO=0 always hides them."""
    v = os.environ.get("SKILLAGE_DEMO")
    if v is not None:
        return v == "1"
    from ..db import using_postgres
    if using_postgres():
        return False
    return bool(row(conn, "SELECT 1 x FROM settings WHERE key = 'demo_data' AND value = '1'"))


@router.get("/api/config")
def public_config(ctx: Ctx = Depends(public)):
    return {"demo": demo_mode(ctx.conn), "password_reset": security.email_enabled(),
            "institute_name": institute_name(ctx.conn)}


@router.get("/api/admin/audit")
def audit_log(ctx: Ctx = Depends(require_roles("admin", "academic_head"))):
    """Recent changes: who did what, from where (newest first)."""
    page, per = max(1, _int(ctx.q("page"), 1)), 50
    q = (ctx.q("q") or "").strip().lower()
    where, params = "", []
    if q:
        where = "WHERE lower(a.action) LIKE ? OR lower(a.target) LIKE ? OR lower(COALESCE(u.name,'')) LIKE ?"
        params = [f"%{q}%"] * 3
    total = row(ctx.conn, f"SELECT COUNT(*) n FROM audit_log a LEFT JOIN users u ON u.id = a.user_id {where}", params)["n"]
    items = rows(ctx.conn, f"""SELECT a.*, u.name user_name, u.role user_role FROM audit_log a
                              LEFT JOIN users u ON u.id = a.user_id {where}
                              ORDER BY a.id DESC LIMIT {per} OFFSET {(page - 1) * per}""", params)
    return {"items": items, "total": total, "page": page, "per": per}


@router.get("/api/me")
def me(ctx: Ctx = Depends(signed_in)):
    return ctx.user
