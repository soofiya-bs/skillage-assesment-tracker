"""API routes, one router per area. `server/app.py` includes them all (order does not matter)."""
from . import account, admin, grievances, insights, referrals, schedule, tasks

ROUTERS = [account.router, insights.router, tasks.router, schedule.router, referrals.router, grievances.router, admin.router]
