"""Small helpers shared by the route modules."""
from datetime import datetime

from fastapi import Depends  # noqa: F401  (re-exported for the route modules)

from ..auth import Forbidden, require  # noqa: F401
from ..deps import ApiError, Ctx, DbRouter, RawResponse, public, require_roles, signed_in  # noqa: F401
from ..schemas import given  # noqa: F401


def _now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _int(v, default=None):
    try:
        return int(v)
    except (TypeError, ValueError):
        return default
