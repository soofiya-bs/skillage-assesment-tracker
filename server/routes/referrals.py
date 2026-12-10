"""Refer & earn: anyone (except the admin account) refers friends (leads).
Heads and the sales head follow up every lead and update its status; only heads mark rewards paid.

Rewards are for students only: their first friend who enrols earns `referral_reward_first` (default 2,000),
every friend after that `referral_reward_next` (default 3,000). Staff can refer, but earn no reward."""
import re

from .. import auth
from ..db import get_settings, institute_name, row, rows
from ..schemas import ReferralIn, ReferralUpdateIn, given
from .common import ApiError, Ctx, DbRouter, Depends, _now, require_roles, signed_in

router = DbRouter(tags=["referrals"])

REF_STATUSES = ("new", "contacted", "enrolled", "not_interested")


def referral_code(uid):
    return f"SK{uid:04d}"


def _digits(phone):
    return re.sub(r"\D", "", phone or "")[-10:]


def reward_amounts(c):
    s = get_settings(c)
    return {"first": s.get("referral_reward_first", 2000), "next": s.get("referral_reward_next", 3000)}


def next_reward(c, referrer, exclude_id=None):
    """What the referrer's next enrolled friend earns: nothing for staff; for a student the first-friend
    amount until one of their referrals has earned a reward, then the amount for every friend after."""
    if not referrer or referrer["role"] != "student":
        return 0
    amounts = reward_amounts(c)
    earned = row(c, "SELECT 1 x FROM referrals WHERE referrer_id = ? AND status = 'enrolled' AND reward > 0 AND id != ?",
                 (referrer["id"], exclude_id or 0))
    return amounts["next"] if earned else amounts["first"]


@router.get("/api/referrals/mine")
def my_referrals(ctx: Ctx = Depends(signed_in)):
    c, u = ctx.conn, ctx.user
    items = rows(c, "SELECT * FROM referrals WHERE referrer_id = ? ORDER BY id DESC", (u["id"],))
    earned = sum(r["reward"] or 0 for r in items if r["status"] == "enrolled")
    paid = sum(r["reward"] or 0 for r in items if r["paid_at"])
    student = u["role"] == "student"
    return {"code": referral_code(u["id"]), "earns": student, "reward": next_reward(c, u),
            "rewards": reward_amounts(c) if student else None,
            "courses": [d["name"] for d in rows(c, "SELECT name FROM departments ORDER BY name")],
            "items": items,
            "stats": {"referred": len(items), "enrolled": sum(1 for r in items if r["status"] == "enrolled"),
                      "earned": earned, "paid": paid, "pending": earned - paid}}


@router.post("/api/referrals")
def create_referral(b: ReferralIn, ctx: Ctx = Depends(signed_in)):
    c, u = ctx.conn, ctx.user
    if u["role"] == "admin":
        raise ApiError(403, "The admin account manages referrals rather than making them.")
    name = (b.name or "").strip()
    phone = _digits(b.phone)
    email = (b.email or "").strip().lower() or None
    if not name:
        raise ApiError(400, "Enter your friend's name.")
    if len(phone) != 10:
        raise ApiError(400, "Enter a 10-digit mobile number.")
    if email and not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
        raise ApiError(400, "Enter a valid email address, or leave it blank.")
    for r in rows(c, "SELECT phone, email, status FROM referrals WHERE status != 'not_interested'"):
        if _digits(r["phone"]) == phone or (email and r["email"] == email):
            raise ApiError(400, "This person has already been referred.")
    if email and row(c, "SELECT 1 x FROM users WHERE lower(email) = lower(?)", (email,)):
        raise ApiError(400, f"This person is already part of {institute_name(c)}.")
    cur = c.execute("""INSERT INTO referrals(referrer_id, name, phone, email, course, note)
                       VALUES (?,?,?,?,?,?)""", (u["id"], name, phone, email,
                                                 (b.course or "").strip() or None, (b.note or "").strip() or None))
    c.commit()
    return {"id": cur.lastrowid}


@router.get("/api/admin/referrals")
def all_referrals(ctx: Ctx = Depends(require_roles(auth.LEAD_ROLES))):
    items = rows(ctx.conn, """SELECT r.*, u.name referrer_name, u.role referrer_role, u.email referrer_email
                              FROM referrals r JOIN users u ON u.id = r.referrer_id ORDER BY r.id DESC""")
    for r in items:
        r["referrer_code"] = referral_code(r["referrer_id"])
    return items


@router.put("/api/referrals/{rid:int}")
def update_referral(rid: int, b: ReferralUpdateIn, ctx: Ctx = Depends(require_roles(auth.LEAD_ROLES))):
    c = ctx.conn
    if b.paid and ctx.user["role"] not in auth.HEAD_ROLES:
        raise ApiError(403, "Only the admin or academic head can mark a reward as paid.")
    r = row(c, "SELECT * FROM referrals WHERE id = ?", (int(rid),))
    if not r:
        raise ApiError(404, "Referral not found.")
    status, reward, paid_at = r["status"], r["reward"], r["paid_at"]
    if given(b, "status"):
        if b.status not in REF_STATUSES:
            raise ApiError(400, "Unknown status.")
        if paid_at and b.status != "enrolled":
            raise ApiError(400, "The reward is already paid, so this referral must stay enrolled.")
        status = b.status
        if status == "enrolled" and reward is None:
            reward = next_reward(c, row(c, "SELECT id, role FROM users WHERE id = ?", (r["referrer_id"],)), r["id"])
        if status != "enrolled":
            reward = None
    if b.paid:
        if status != "enrolled":
            raise ApiError(400, "Only enrolled referrals can be paid.")
        if not reward:
            raise ApiError(400, "This referral has no reward to pay (staff referrals earn no reward).")
        paid_at = paid_at or _now()
    c.execute("UPDATE referrals SET status = ?, reward = ?, paid_at = ?, updated_at = ? WHERE id = ?",
              (status, reward, paid_at, _now(), r["id"]))
    c.commit()
    return {"ok": True}
