"""Which announcements a person sees (shared by the schedule and dashboard routes)."""
from . import auth
from .db import rows
from .routes.common import _int


# ================================================================ announcements
def announcements_for(c, u):
    allowed = auth.visible_batch_ids(c, u)
    out = []
    for a in rows(c, """SELECT a.*, u.name author FROM announcements a LEFT JOIN users u ON u.id=a.created_by
                        WHERE a.expires_at IS NULL OR a.expires_at > datetime('now','localtime')
                        ORDER BY a.priority='high' DESC, a.created_at DESC LIMIT 200"""):
        sv = a["scope_value"]
        if u["role"] == "dept_head":
            # department heads: general announcements and their own department's only
            if a["scope"] == "all" or (a["scope"] == "department" and _int(sv) == u["department_id"]):
                out.append(a)
            continue
        ok = (a["scope"] == "all" or a["created_by"] == u["id"] or u["role"] in auth.VIEW_ALL_ROLES
              or (a["scope"] == "role" and sv in (u["role"], u.get("base_role"),
                                                  "staff" if u["role"] in auth.STAFF_ROLES else ""))
              or (a["scope"] == "batch" and _int(sv) in allowed)
              or (a["scope"] == "department" and _int(sv) in auth.visible_department_ids(c, u)))
        if ok:
            out.append(a)
    return out
