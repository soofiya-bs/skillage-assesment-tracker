"""API routes, one router per area. `server/app.py` includes them all (order does not matter)."""
from . import account, admin, attendance, attendance_qr, grievances, groups, insights, leaves, module_ratings, modules, notifications, overview, people, referrals, schedule, structure, suggestions, tasks

ROUTERS = [account.router, insights.router, tasks.router, schedule.router, referrals.router, grievances.router, suggestions.router, modules.router, groups.router, attendance.router, attendance_qr.router, leaves.router, module_ratings.router, notifications.router, overview.router, admin.router, people.router, structure.router]
