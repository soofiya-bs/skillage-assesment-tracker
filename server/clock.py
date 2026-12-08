"""The app's clock: India Standard Time, whatever timezone the server runs in.

Dates and times are stored as text in India time ("2026-12-08 14:30:00"). Reading the clock with
plain datetime.now() gives the server's own timezone, which is only right when the process happens to
run in India time (api/index.py sets TZ on Vercel; a laptop or CI runner elsewhere would be hours out).
Use clock.now() / clock.today() instead. India has no daylight saving, so a fixed +05:30 is exact.
"""
from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30), "IST")


def now_ist():
    """The current India time as an aware datetime (for code that formats or compares with tzinfo)."""
    return datetime.now(IST)


def now():
    """The current India time, as a naive datetime (the form every stored timestamp uses)."""
    return datetime.now(IST).replace(tzinfo=None)


def today():
    return now().date()


def stamp():
    """Now as stored text: YYYY-MM-DD HH:MM:SS."""
    return now().strftime("%Y-%m-%d %H:%M:%S")
