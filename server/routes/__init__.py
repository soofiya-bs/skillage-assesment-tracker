"""API routes, one router per area. `server/app.py` includes them all (order does not matter)."""
from . import account, admin, attendance, grievances, groups, insights, leaves, modules, notifications, overview, referrals, schedule, suggestions, tasks

ROUTERS = [account.router, insights.router, tasks.router, schedule.router, referrals.router, grievances.router, suggestions.router, modules.router, groups.router, attendance.router, leaves.router, notifications.router, overview.router, admin.router]
