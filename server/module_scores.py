"""How a module evaluation is scored. Shared by the module-evaluation routes and the reports.

Each student gets 1-5 on each criterion. Activity submission counts only when the faculty turned it on for that
module and month, so the maximum is 15 with it and 10 without. `score` in the table keeps the total scaled to
0-10 (what the first release stored), so older releases can still read it.
"""
import calendar

CRITERIA = [
    ("engagement", "Engagement in class"),
    ("activity", "Activity submission"),
    ("understanding", "Overall understanding of the topic"),
]


def month_end(month):
    """'2026-11' -> '2026-11-30'"""
    y, m = int(month[:4]), int(month[5:7])
    return f"{month}-{calendar.monthrange(y, m)[1]:02d}"


def due_at(month):
    """The deadline: the last day of the month, end of the day (India time, like every stored time)."""
    return month_end(month) + " 23:59:59"


def calc(r, activity_on):
    """Total, maximum and percentage of one evaluation row, and whether it is complete."""
    e, a, u = r.get("engagement"), r.get("activity"), r.get("understanding")
    if e is None and u is None:  # rated before the criteria existed: a mark out of 10
        s = r.get("score")
        return {"total": s, "max": 10, "pct": None if s is None else s * 10, "complete": s is not None, "legacy": True}
    parts = [e, u] + ([a] if activity_on else [])
    if any(p is None for p in parts):
        return {"total": None, "max": 15 if activity_on else 10, "pct": None, "complete": False, "legacy": False}
    mx = 5 * len(parts)
    total = sum(parts)
    return {"total": total, "max": mx, "pct": round(100 * total / mx), "complete": True, "legacy": False}


def score10(total, mx):
    return round(10 * total / mx)
