"""API routes, one router per area. `server/app.py` includes them all (order does not matter)."""
from . import account, admin, grievances, groups, insights, modules, overview, referrals, schedule, suggestions, tasks

ROUTERS = [account.router, insights.router, tasks.router, schedule.router, referrals.router, grievances.router, suggestions.router, modules.router, groups.router, overview.router, admin.router]
