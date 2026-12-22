"""QR attendance: a staff member starts a session for a batch, the projector shows a QR code that changes
every few seconds, and students scan it in the app to be marked present. Everything is decided here, on the
server, by the server's clock.

Who
    Any teaching staff member (admin, academic head, department head, mentor, faculty) can start a session for
    any active batch, so a substitute teacher can take attendance. The person who started it, and anyone who
    takes attendance in that batch, can close it early and add or remove marks (with a reason). Operations can
    read sessions; students scan.

The code on the screen
    "SKA1.<session>.<window>.<signature>": the signature is HMAC-SHA256 (secret: ATTENDANCE_QR_SECRET) over
    "<session>.<window>", and the window number goes up every rotate_seconds from the start. A scan is accepted
    with the current window or the one before, so a forwarded photo stops working within two rotations.
    The screen shows it as a link to the app (https://<site>/#/scan/<code>), so a phone's own camera works too.

The rules for a scan, in this order (each rejection is written to attendance_attempts):
    device   the student's phone isn't the one registered to them
    invalid  not a valid code (unknown session, or a forged / edited signature)
    (already marked present: "Already marked", nothing new is stored)
    removed  their mark in this session was removed by the staff member
    late     the session has closed (window over or closed early)
    batch    the session is for a batch they aren't enrolled in
    expired  the code is from an older window (a photo or a forwarded code)
    device   this phone already marked someone else in this session

How it connects to the daily attendance
    Reports, scores and the day sheet read the `attendance` table: one row per student per day. A session
    writes that row with method 'qr': present when the student was present in any session that day, absent when
    they missed every closed session. A row entered by hand (method 'manual': the day sheet or an approved leave)
    is never changed by a session.
"""
import csv
import hashlib
import hmac
import io
import os
import re
import secrets
from datetime import date, datetime, timedelta

from .. import auth, clock, db
from ..db import get_settings, row, rows
from ..reports import ATTENDANCE_MIN_PCT, attendance_summary
from ..schemas import QrDeviceIn, QrMarkIn, QrScanIn, QrStartIn
from .attendance import MARKERS, READERS, _roster, allowed_batch_ids, own_batch_ids
from .common import ApiError, Ctx, DbRouter, Depends, RawResponse, require, signed_in
from ..deps import json_response

router = DbRouter(tags=["attendance"])

TAKERS = MARKERS  # every teaching role
DEVICE_RESETTERS = auth.HEAD_ROLES  # "Reset phone"
SCAN_MAX_PER_MINUTE = 12  # scans one student can send in a minute
CODE_RX = re.compile(r"SKA1\.(\d{1,12})\.(\d{1,9})\.([0-9a-f]{32})")
DEVICE_RX = re.compile(r"^[A-Za-z0-9_-]{22,64}$")
FMT = "%Y-%m-%d %H:%M:%S"
WINDOW_LIMITS = (1, 60)  # minutes
ROTATE_LIMITS = (5, 300)  # seconds (or 0: the code never changes)

REASONS = {"late", "expired", "invalid", "device", "batch", "removed"}


# ================================================================ settings
def _int_setting(v, default):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return default


def check_qr_settings(values):
    """Called by PUT /api/settings before saving."""
    if "att_window_minutes" in values:
        w = _int_setting(values["att_window_minutes"], None)
        if w is None or not WINDOW_LIMITS[0] <= w <= WINDOW_LIMITS[1]:
            raise ApiError(400, f"Attendance window: give a number of minutes from {WINDOW_LIMITS[0]} to {WINDOW_LIMITS[1]}.")
    if "att_rotate_seconds" in values:
        r = _int_setting(values["att_rotate_seconds"], None)
        if r is None or not (r == 0 or ROTATE_LIMITS[0] <= r <= ROTATE_LIMITS[1]):
            raise ApiError(400, f"QR change interval: 0 (never) or {ROTATE_LIMITS[0]} to {ROTATE_LIMITS[1]} seconds.")


def _qr_settings(c):
    s = get_settings(c)
    return (_int_setting(s.get("att_window_minutes"), 5), _int_setting(s.get("att_rotate_seconds"), 15))


# ================================================================ signing
def _secret():
    s = (os.environ.get("ATTENDANCE_QR_SECRET") or "").strip()
    if s:
        if len(s) < 32:
            raise ApiError(503, "ATTENDANCE_QR_SECRET is too short: use at least 32 random characters.")
        return s.encode()
    if db.using_postgres():
        raise ApiError(503, "QR attendance isn't set up on this server yet: add ATTENDANCE_QR_SECRET (see DEPLOY.md).")
    # local runs: a random secret kept next to the database file (never committed: data/ is ignored)
    f = db.DB_PATH.parent / "qr-secret.txt"
    if not f.is_file():
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(secrets.token_hex(32), encoding="utf-8")
    return f.read_text(encoding="utf-8").strip().encode()


def _sign(sid, win):
    return hmac.new(_secret(), f"{sid}.{win}".encode(), hashlib.sha256).hexdigest()[:32]


def make_code(sid, win):
    return f"SKA1.{sid}.{win}.{_sign(sid, win)}"


def parse_code(text):
    """(session id, window) from a scanned code or link, or None when it isn't a genuine code."""
    m = CODE_RX.search(str(text or "")[:500])
    if not m:
        return None
    sid, win, sig = int(m.group(1)), int(m.group(2)), m.group(3)
    if not hmac.compare_digest(sig, _sign(sid, win)):
        return None
    return sid, win


# ================================================================ time
def _t(text):
    return datetime.strptime(text, FMT)


def _stamp(dt):
    return dt.strftime(FMT)


def _elapsed(s, now):
    return (now - _t(s["started_at"])).total_seconds()


def _window(s, now):
    r = s["rotate_seconds"]
    return int(max(0.0, _elapsed(s, now)) // r) if r else 0


def _closes_at(s):
    return s["closed_at"] or s["ends_at"]


def _is_open(s, now):
    return not s["closed_at"] and _stamp(now) < s["ends_at"]


# ================================================================ sessions
SESSION_SQL = """SELECT s.*, b.name batch_name, b.department_id, u.name started_by_name, cu.name closed_by_name
                 FROM attendance_sessions s JOIN batches b ON b.id = s.batch_id
                 LEFT JOIN users u ON u.id = s.started_by LEFT JOIN users cu ON cu.id = s.closed_by"""


def _session(c, sid):
    return row(c, SESSION_SQL + " WHERE s.id = ?", (sid,))


def _title(s):
    return s["batch_name"] + (f" · {s['subject']}" if s.get("subject") else "")


def can_view(c, user, s):
    return user["role"] in READERS and (s["started_by"] == user["id"] or s["batch_id"] in allowed_batch_ids(c, user))


def can_manage(c, user, s):
    """Close early, add / remove marks, see the live code: who started it, and whoever takes attendance in the batch."""
    return user["role"] in TAKERS and (s["started_by"] == user["id"] or s["batch_id"] in allowed_batch_ids(c, user))


def _get_session(ctx, sid, manage=False):
    s = _session(ctx.conn, sid)
    if not s or not can_view(ctx.conn, ctx.user, s):
        raise ApiError(404, "Attendance session not found.")
    if manage:
        require(can_manage(ctx.conn, ctx.user, s), "Only the person who started this session, or staff of the batch, can change it.")
    finalize(ctx.conn, s)
    return _session(ctx.conn, sid)


def _rowcount(cur):
    return getattr(getattr(cur, "_cur", cur), "rowcount", 0) or 0


def finalize(c, s, now=None):
    """Once a session has closed (its time is up, or it was closed early): every student on the batch's list with
    no mark is absent, and their daily rows are written. Runs once per session (the UPDATE claims it)."""
    now = now or clock.now()
    if s["finalized"] or _is_open(s, now):
        return False
    closed = _closes_at(s)
    if _rowcount(c.execute("UPDATE attendance_sessions SET finalized = 1, closed_at = COALESCE(closed_at, ends_at) "
                           "WHERE id = ? AND finalized = 0", (s["id"],))) != 1:
        return False  # another request did it
    for st in _roster(c, s["batch_id"]):
        c.execute("""INSERT OR IGNORE INTO attendance_marks(session_id, student_id, status, method, marked_at)
                     VALUES (?, ?, 'absent', 'qr', ?)""", (s["id"], st["id"], closed))
        sync_day(c, s["batch_id"], st["id"], s["day"])
    c.commit()
    return True


def finalize_due(c):
    """Close every session whose time is up. Called by the attendance routes and the nightly job."""
    now = clock.now()
    due = rows(c, SESSION_SQL + " WHERE s.finalized = 0 AND (s.closed_at IS NOT NULL OR s.ends_at <= ?)", (_stamp(now),))
    for s in due:
        finalize(c, s, now)
    return len(due)


def sync_day(c, bid, student_id, day):
    """Write the student's daily attendance row from their marks in that day's sessions.
    Present in any session: present (check-in = first time present). Absent in every closed session: absent.
    A row entered by hand (method 'manual') is left as it is."""
    key = (bid, student_id, day)
    cur = row(c, "SELECT id, method FROM attendance WHERE batch_id = ? AND student_id = ? AND day = ?", key)
    if cur and cur["method"] != "qr":
        return
    marks = rows(c, """SELECT m.status, m.method, m.marked_at, m.reason, m.session_id, s.started_by, s.finalized
                       FROM attendance_marks m JOIN attendance_sessions s ON s.id = m.session_id
                       WHERE s.batch_id = ? AND s.day = ? AND m.student_id = ? ORDER BY m.marked_at, m.id""",
                 (bid, day, student_id))
    present = [m for m in marks if m["status"] == "present"]
    if present:
        first = present[0]
        status, session_id, check_in, by = "present", first["session_id"], first["marked_at"][11:16], first["started_by"]
        note = f"QR session · marked by hand: {first['reason']}"[:200] if first["method"] == "manual" else "QR session"
    elif any(m["finalized"] for m in marks):
        last = marks[-1]
        status, session_id, check_in, by = "absent", last["session_id"], None, last["started_by"]
        note = "QR session · didn't scan"
    else:
        if cur:  # e.g. a present mark was removed while the session is still open
            c.execute("DELETE FROM attendance WHERE id = ?", (cur["id"],))
        return
    c.execute("""INSERT INTO attendance(batch_id, student_id, day, status, check_in, note, marked_by, marked_at, method, session_id)
                 VALUES (?,?,?,?,?,?,?,?,'qr',?) ON CONFLICT(batch_id, student_id, day) DO UPDATE SET
                 status=excluded.status, check_in=excluded.check_in, check_out=NULL, note=excluded.note,
                 marked_by=excluded.marked_by, marked_at=excluded.marked_at, method='qr', session_id=excluded.session_id""",
              (bid, student_id, day, status, check_in, note, by, clock.stamp(), session_id))


def _counts(c, s):
    total = len(_roster(c, s["batch_id"]))
    r = row(c, """SELECT SUM(CASE WHEN status = 'present' THEN 1 ELSE 0 END) present,
                         SUM(CASE WHEN status = 'absent' THEN 1 ELSE 0 END) absent
                  FROM attendance_marks WHERE session_id = ?""", (s["id"],))
    return {"present": int(r["present"] or 0), "absent": int(r["absent"] or 0), "total": total}


def _public(c, s, now=None):
    now = now or clock.now()
    return dict(id=s["id"], batch_id=s["batch_id"], batch_name=s["batch_name"], subject=s["subject"], title=_title(s),
                day=s["day"], started_at=s["started_at"], ends_at=s["ends_at"], closed_at=_closes_at(s) if not _is_open(s, now) else None,
                closed_early=bool(s["closed_by"]), closed_by_name=s.get("closed_by_name"),
                started_by=s["started_by"], started_by_name=s["started_by_name"], open=_is_open(s, now),
                window_minutes=s["window_minutes"], rotate_seconds=s["rotate_seconds"], method="qr", **_counts(c, s))


# ================================================================ staff: start, live screen, close
@router.get("/api/attendance/qr/options")
def qr_options(ctx: Ctx = Depends(signed_in)):
    """What the Take attendance (QR) form needs: every active batch (a substitute can take any), with the
    person's own batches marked, each batch's modules, the current settings and the sessions still running."""
    c, u = ctx.conn, ctx.user
    require(u["role"] in TAKERS, "Only teaching staff take attendance.")
    finalize_due(c)
    own = own_batch_ids(c, u)
    batches = rows(c, """SELECT b.id, b.name, b.mode, d.name department_name FROM batches b
                         JOIN departments d ON d.id = b.department_id WHERE b.active = 1 ORDER BY d.name, b.name""")
    subs = rows(c, "SELECT batch_id, subject FROM batch_subjects ORDER BY COALESCE(position, 9999), subject")
    for b in batches:
        b["mine"] = b["id"] in own
        b["subjects"] = [x["subject"] for x in subs if x["batch_id"] == b["id"]]
    w, r = _qr_settings(c)
    live = [_public(c, s) for s in rows(c, SESSION_SQL + " WHERE s.finalized = 0 ORDER BY s.started_at DESC")
            if can_manage(c, u, s)]
    return {"batches": batches, "window_minutes": w, "rotate_seconds": r, "live": live}


@router.post("/api/attendance/sessions")
def start_session(b: QrStartIn, ctx: Ctx = Depends(signed_in)):
    c, u = ctx.conn, ctx.user
    require(u["role"] in TAKERS, "Only teaching staff take attendance.")
    _secret()  # fail now, not on the projector, if the server isn't set up
    batch = row(c, "SELECT id, name FROM batches WHERE id = ? AND active = 1", (b.batch_id,))
    if not batch:
        raise ApiError(400, "Choose a batch.")
    subject = (b.subject or "").strip() or None
    if subject and not row(c, "SELECT 1 x FROM batch_subjects WHERE batch_id = ? AND subject = ?", (batch["id"], subject)):
        raise ApiError(400, "That module isn't one of this batch's modules.")
    finalize_due(c)
    running = row(c, SESSION_SQL + " WHERE s.batch_id = ? AND s.finalized = 0", (batch["id"],))
    if running:
        raise ApiError(409, f"{batch['name']} already has attendance open (started by {running['started_by_name']} at "
                            f"{running['started_at'][11:16]}). Close it first or open its screen.")
    w, r = _qr_settings(c)
    now = clock.now().replace(microsecond=0)
    cur = c.execute("""INSERT INTO attendance_sessions(batch_id, subject, day, started_by, started_at, ends_at,
                       window_minutes, rotate_seconds) VALUES (?,?,?,?,?,?,?,?)""",
                    (batch["id"], subject, now.date().isoformat(), u["id"], _stamp(now),
                     _stamp(now + timedelta(minutes=w)), w, r))
    c.commit()
    return _public(c, _session(c, cur.lastrowid), now)


@router.get("/api/attendance/sessions/{sid:int}/live")
def live_screen(sid: int, ctx: Ctx = Depends(signed_in)):
    """The projector screen, polled every couple of seconds: the code for the current window (only while open),
    the time left by the server's clock, the count and the latest names."""
    s = _get_session(ctx, sid, manage=True)
    c, now = ctx.conn, clock.now()
    out = _public(c, s, now)
    out["server_now"] = _stamp(now)
    recent = rows(c, """SELECT u.name, m.marked_at, m.method FROM attendance_marks m JOIN users u ON u.id = m.student_id
                        WHERE m.session_id = ? AND m.status = 'present' ORDER BY m.marked_at DESC, m.id DESC LIMIT 8""", (sid,))
    out["recent"] = recent
    if out["open"]:
        el = _elapsed(s, now)
        out["remaining_ms"] = int(max(0.0, (_t(s["ends_at"]) - now).total_seconds()) * 1000)
        out["code"] = make_code(sid, _window(s, now))
        r = s["rotate_seconds"]
        out["rotation_ms"] = int((r - (el % r)) * 1000) if r else None  # until the next code
    return out


@router.post("/api/attendance/sessions/{sid:int}/close")
def close_session(sid: int, ctx: Ctx = Depends(signed_in)):
    c = ctx.conn
    s = _get_session(ctx, sid, manage=True)
    if _is_open(s, clock.now()):
        c.execute("UPDATE attendance_sessions SET closed_at = ?, closed_by = ? WHERE id = ? AND closed_at IS NULL",
                  (clock.stamp(), ctx.user["id"], sid))
        finalize(c, _session(c, sid))
    c.commit()
    return _public(c, _session(c, sid))


# ================================================================ staff: records, detail, manual marks, exports
def _range(ctx):
    to = ctx.q("to") or clock.today().isoformat()
    try:
        to = date.fromisoformat(to[:10]).isoformat()
        frm = date.fromisoformat(ctx.q("from")[:10]).isoformat() if ctx.q("from") else \
            (date.fromisoformat(to) - timedelta(days=29)).isoformat()
    except ValueError:
        raise ApiError(400, "Give the dates as YYYY-MM-DD.")
    if frm > to:
        raise ApiError(400, "The start date is after the end date.")
    return frm, to


def _batch_for(ctx, bid):
    b = row(ctx.conn, "SELECT id, name FROM batches WHERE id = ?", (bid,))
    if not b or ctx.user["role"] not in READERS or b["id"] not in allowed_batch_ids(ctx.conn, ctx.user):
        raise ApiError(404, "Batch not found.")
    return b


@router.get("/api/batches/{bid:int}/attendance/records")
def batch_records(bid: int, ctx: Ctx = Depends(signed_in)):
    """Every QR session and every day taken by hand (the day sheet, with older records) between ?from and ?to,
    newest first, each labelled with its method."""
    c = ctx.conn
    _batch_for(ctx, bid)
    finalize_due(c)
    frm, to = _range(ctx)
    now = clock.now()
    out = [_public(c, s, now) for s in rows(c, SESSION_SQL + " WHERE s.batch_id = ? AND s.day BETWEEN ? AND ?",
                                              (bid, frm, to))]
    total = len(_roster(c, bid))
    for d in rows(c, """SELECT a.day, COUNT(*) marked, MAX(a.marked_at) last_marked_at,
                               SUM(CASE WHEN a.status IN ('present','late') THEN 1 ELSE 0 END) present,
                               SUM(CASE WHEN a.status = 'late' THEN 1 ELSE 0 END) late,
                               SUM(CASE WHEN a.status = 'absent' THEN 1 ELSE 0 END) absent,
                               SUM(CASE WHEN a.status = 'leave' THEN 1 ELSE 0 END) leave
                        FROM attendance a WHERE a.batch_id = ? AND a.day BETWEEN ? AND ? AND a.method = 'manual'
                        GROUP BY a.day""", (bid, frm, to)):
        by = rows(c, """SELECT DISTINCT u.name FROM attendance a JOIN users u ON u.id = a.marked_by
                        WHERE a.batch_id = ? AND a.day = ? AND a.method = 'manual' ORDER BY u.name""", (bid, d["day"]))
        out.append(dict(method="manual", day=d["day"], title="Day sheet", started_at=d["day"] + " 00:00:00",
                        marked_by=", ".join(x["name"] for x in by), present=int(d["present"] or 0),
                        late=int(d["late"] or 0), absent=int(d["absent"] or 0), leave=int(d["leave"] or 0),
                        marked=int(d["marked"]), total=total, last_marked_at=d["last_marked_at"]))
    out.sort(key=lambda x: (x["day"], x["started_at"]), reverse=True)
    return {"from": frm, "to": to, "records": out}


def _detail(c, s):
    roster = {st["id"]: st for st in _roster(c, s["batch_id"])}
    marks = {m["student_id"]: m for m in rows(c, """SELECT m.*, u.name marked_by_name FROM attendance_marks m
                                                   LEFT JOIN users u ON u.id = m.marked_by WHERE m.session_id = ?""", (s["id"],))}
    extra = rows(c, f"""SELECT u.id, u.name, e.roll_no FROM users u LEFT JOIN enrollments e ON e.student_id = u.id
                        WHERE u.id IN ({','.join('?' * len(marks)) or 'NULL'})""", tuple(marks)) if marks else []
    people = dict(roster)
    for p in extra:  # someone marked who has since left the batch
        people.setdefault(p["id"], p)
    day_rows = {r["student_id"]: r for r in rows(c, "SELECT student_id, status, method FROM attendance WHERE batch_id = ? AND day = ?",
                                                 (s["batch_id"], s["day"]))}
    students = []
    for pid, p in people.items():
        m = marks.get(pid) or {}
        d = day_rows.get(pid) or {}
        students.append(dict(id=pid, name=p["name"], roll_no=p.get("roll_no"), status=m.get("status") or "pending",
                             method=m.get("method"), marked_at=m.get("marked_at"),
                             seconds_after_start=m.get("seconds_after_start") if m.get("status") == "present" else None,
                             marked_by_name=m.get("marked_by_name"), reason=m.get("reason"), device=(m.get("device_id") or "")[-6:] or None,
                             day_status=d.get("status"), day_method=d.get("method"), on_list=pid in roster))
    order = {"present": 0, "pending": 1, "absent": 2}
    students.sort(key=lambda x: (order.get(x["status"], 3), x["roll_no"] or "", x["name"]))
    attempts = rows(c, """SELECT a.at, a.reason, a.detail, a.ip, a.device_id, u.name student_name, e.roll_no
                          FROM attendance_attempts a LEFT JOIN users u ON u.id = a.student_id
                          LEFT JOIN enrollments e ON e.student_id = a.student_id
                          WHERE a.session_id = ? ORDER BY a.at DESC, a.id DESC""", (s["id"],))
    for a in attempts:
        a["device_id"] = (a["device_id"] or "")[-6:] or None
    return students, attempts


@router.get("/api/attendance/sessions/{sid:int}")
def session_detail(sid: int, ctx: Ctx = Depends(signed_in)):
    s = _get_session(ctx, sid)
    students, attempts = _detail(ctx.conn, s)
    return dict(_public(ctx.conn, s), students=students, attempts=attempts, can_manage=can_manage(ctx.conn, ctx.user, s))


@router.post("/api/attendance/sessions/{sid:int}/marks")
def manual_mark(sid: int, b: QrMarkIn, ctx: Ctx = Depends(signed_in)):
    """Mark a student present by hand, or remove their present mark (status absent). A reason is required;
    the mark is flagged as manual, with who did it, in every view and export."""
    c = ctx.conn
    s = _get_session(ctx, sid, manage=True)
    status = (b.status or "").strip().lower()
    if status not in ("present", "absent"):
        raise ApiError(400, "Status must be present or absent.")
    reason = (b.reason or "").strip()[:300]
    if len(reason) < 3:
        raise ApiError(400, "Give a reason for marking by hand.")
    if not row(c, "SELECT 1 x FROM enrollments WHERE student_id = ? AND batch_id = ?", (b.student_id, s["batch_id"])) and \
            not row(c, "SELECT 1 x FROM attendance_marks WHERE session_id = ? AND student_id = ?", (sid, b.student_id)):
        raise ApiError(400, "That student isn't in this batch.")
    now = clock.now()
    secs = int((now - _t(s["started_at"])).total_seconds())
    c.execute("""INSERT INTO attendance_marks(session_id, student_id, status, method, marked_at, seconds_after_start,
                 marked_by, reason, ip) VALUES (?,?,?,'manual',?,?,?,?,?)
                 ON CONFLICT(session_id, student_id) DO UPDATE SET status=excluded.status, method='manual',
                 marked_at=excluded.marked_at, seconds_after_start=excluded.seconds_after_start, marked_by=excluded.marked_by,
                 reason=excluded.reason, device_id=NULL, ip=excluded.ip""",
              (sid, b.student_id, status, _stamp(now), secs, ctx.user["id"], reason, ctx.ip))
    sync_day(c, s["batch_id"], b.student_id, s["day"])
    c.commit()
    students, attempts = _detail(c, _session(c, sid))
    return dict(_public(c, _session(c, sid)), students=students, attempts=attempts, can_manage=True)


def _csv(header, data):
    def safe(v):  # a cell starting with = + - @ would run as a formula in Excel
        v = "" if v is None else str(v)
        return "'" + v if v[:1] in ("=", "+", "-", "@") else v
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header)
    for r in data:
        w.writerow([safe(x) for x in r])
    return "\ufeff" + buf.getvalue()  # BOM: Excel opens it as UTF-8


def _download(body, name):
    return RawResponse(body, "text/csv; charset=utf-8", {"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/api/attendance/sessions/{sid:int}/csv")
def session_csv(sid: int, ctx: Ctx = Depends(signed_in)):
    s = _get_session(ctx, sid)
    students, attempts = _detail(ctx.conn, s)
    data = [[s["day"], _title(s), x["roll_no"], x["name"], x["status"], x["method"] or "",
             x["marked_at"] or "", x["seconds_after_start"] if x["seconds_after_start"] is not None else "",
             x["marked_by_name"] or "", x["reason"] or ""] for x in students]
    data += [[s["day"], _title(s), a["roll_no"], a["student_name"], "rejected: " + a["reason"], "qr", a["at"], "", "", a["detail"] or ""]
             for a in attempts]
    body = _csv(["Date", "Class", "Roll no", "Student", "Status", "Method", "Marked at", "Seconds after start",
                 "Marked by (manual)", "Reason / note"], data)
    return _download(body, f"attendance_{s['day']}_{re.sub(r'[^A-Za-z0-9]+', '-', s['batch_name'])}_{sid}.csv")


@router.get("/api/batches/{bid:int}/attendance/register")
def register(bid: int, ctx: Ctx = Depends(signed_in)):
    """Students x classes between ?from and ?to: a column for each QR session and each day taken by hand
    (older records included), P / L / A / LV, and each student's attendance % (the same figure the reports and
    scores use). ?format=csv downloads it."""
    c = ctx.conn
    b = _batch_for(ctx, bid)
    finalize_due(c)
    frm, to = _range(ctx)
    sessions = rows(c, "SELECT id, day, started_at, subject FROM attendance_sessions WHERE batch_id = ? AND day BETWEEN ? AND ? "
                       "ORDER BY started_at", (bid, frm, to))
    marks = {(m["session_id"], m["student_id"]): m for m in rows(c, f"""SELECT session_id, student_id, status, method
             FROM attendance_marks WHERE session_id IN ({','.join('?' * len(sessions)) or 'NULL'})""", tuple(x["id"] for x in sessions))}
    daily = rows(c, "SELECT student_id, day, status, method FROM attendance WHERE batch_id = ? AND day BETWEEN ? AND ?", (bid, frm, to))
    manual_days = sorted({r["day"] for r in daily if r["method"] == "manual"})
    cols = [dict(key=f"s{x['id']}", day=x["day"], label=f"{x['day']} {x['started_at'][11:16]} QR" + (f" · {x['subject']}" if x["subject"] else ""),
                 method="qr", session_id=x["id"], at=x["started_at"]) for x in sessions]
    cols += [dict(key=f"d{d}", day=d, label=f"{d} day sheet", method="manual", at=d + " 00:00:00") for d in manual_days]
    cols.sort(key=lambda x: x["at"])
    code = {"present": "P", "late": "L", "absent": "A", "leave": "LV"}
    by_student = {}
    for r in daily:
        by_student.setdefault(r["student_id"], []).append(r)
    out = []
    for st in _roster(c, bid):
        mine = by_student.get(st["id"], [])
        day_manual = {r["day"]: r for r in mine if r["method"] == "manual"}
        cells = {}
        for col in cols:
            if col["method"] == "qr":
                m = marks.get((col["session_id"], st["id"]))
                cells[col["key"]] = (code[m["status"]] + ("*" if m["method"] == "manual" else "")) if m else ""
            else:
                r = day_manual.get(col["day"])
                cells[col["key"]] = code[r["status"]] if r else ""
        summary = attendance_summary(mine)
        out.append(dict(id=st["id"], name=st["name"], roll_no=st["roll_no"], cells=cells, pct=summary["pct"],
                        present=summary["present"] + summary["late"], days=summary["days"]))
    if (ctx.q("format") or "") == "csv":
        data = [[s["roll_no"], s["name"], *[s["cells"][col["key"]] for col in cols], s["present"], s["days"],
                 "" if s["pct"] is None else s["pct"]] for s in out]
        body = _csv(["Roll no", "Student", *[col["label"] for col in cols], "Days present", "Days marked", "Attendance %"], data)
        body += "\nP present, L late, A absent, LV leave; * marked by hand in a QR session. The % counts days (leave days don't count against).\n"
        return _download(body, f"register_{re.sub(r'[^A-Za-z0-9]+', '-', b['name'])}_{frm}_{to}.csv")
    return {"from": frm, "to": to, "columns": cols, "students": out, "min_pct": ATTENDANCE_MIN_PCT}


# ================================================================ students: phone, scan, history
def _device(v):
    v = (v or "").strip()
    if not DEVICE_RX.match(v):
        raise ApiError(400, "This browser couldn't be identified. Allow the app to store data on this phone and try again.")
    return v


def _student(ctx):
    require(ctx.user["role"] == "student", "Only students scan attendance codes.")
    return ctx.user


@router.post("/api/attendance/device")
def register_device(b: QrDeviceIn, ctx: Ctx = Depends(signed_in)):
    """The first time a student opens Scan QR, their phone (a random id it keeps) is registered to them.
    After that, scans from any other phone are refused until an admin resets it."""
    u, c = _student(ctx), ctx.conn
    dev = _device(b.device_id)
    mine = row(c, "SELECT device_id, bound_at FROM student_devices WHERE student_id = ?", (u["id"],))
    if mine:
        if hmac.compare_digest(mine["device_id"], dev):
            return {"ok": True, "registered_at": mine["bound_at"]}
        _log(c, ctx, None, "device", "Opened Scan QR on a phone that isn't the registered one", dev)
        return json_response(403, {"ok": False, "result": "device",
                                   "error": "Your account is registered to another phone. Ask the admin to reset your phone, then open Scan QR on the new one."})
    other = row(c, "SELECT student_id FROM student_devices WHERE device_id = ?", (dev,))
    if other:
        _log(c, ctx, None, "device", "Tried to register a phone already registered to another student", dev)
        return json_response(403, {"ok": False, "result": "device",
                                   "error": "This phone is already registered to another student. Use your own phone."})
    stamp = clock.stamp()
    c.execute("INSERT INTO student_devices(student_id, device_id, bound_at, user_agent) VALUES (?,?,?,?)",
              (u["id"], dev, stamp, (ctx.headers.get("User-Agent") or "")[:200]))
    c.commit()
    return {"ok": True, "registered_at": stamp, "new": True}


def _log(c, ctx, sid, reason, detail, dev=None):
    c.execute("INSERT INTO attendance_attempts(at, session_id, student_id, reason, detail, ip, device_id) VALUES (?,?,?,?,?,?,?)",
              (clock.stamp(), sid, ctx.user["id"], reason, (detail or "")[:300], ctx.ip, dev))
    c.commit()


@router.post("/api/attendance/scan")
def scan(b: QrScanIn, ctx: Ctx = Depends(signed_in)):
    u, c = _student(ctx), ctx.conn
    now = clock.now()
    key = f"scan:{u['id']}"
    recent = row(c, "SELECT COUNT(*) n FROM login_attempts WHERE key = ? AND at > ?", (key, _stamp(now - timedelta(minutes=1))))["n"]
    if recent >= SCAN_MAX_PER_MINUTE:
        return json_response(429, {"ok": False, "result": "rate", "error": "Too many scans. Wait a minute and try again."})
    c.execute("INSERT INTO login_attempts(key, at) VALUES (?, ?)", (key, _stamp(now)))
    c.commit()
    dev = (b.device_id or "").strip()[:64]

    def fail(reason, msg, sid=None, extra=None):
        _log(c, ctx, sid, reason, msg, dev or None)
        return json_response(410 if reason == "late" else 403 if reason in ("device", "batch") else 400,
                             dict(ok=False, result=reason, error=msg, **(extra or {})))

    parsed = parse_code(b.code)  # read first so a rejection is logged against its session; checked in order below
    known = parsed and row(c, "SELECT id FROM attendance_sessions WHERE id = ?", (parsed[0],))
    mine = row(c, "SELECT device_id FROM student_devices WHERE student_id = ?", (u["id"],))
    if not mine or not DEVICE_RX.match(dev) or not hmac.compare_digest(mine["device_id"], dev):
        return fail("device", "This phone isn't the one registered to your account. Use your registered phone, "
                              "or ask the admin to reset your phone." if mine else
                              "This phone isn't registered yet. Open Scan QR from the app's menu and try again.",
                    known["id"] if known else None)
    if not parsed:
        return fail("invalid", "This isn't a valid attendance QR code.")
    sid, win = parsed
    s = _session(c, sid)
    if not s:
        return fail("invalid", "This attendance session doesn't exist.")
    finalize(c, s, now)
    s = _session(c, sid)
    info = {"session": {"id": sid, "title": _title(s), "batch_name": s["batch_name"], "subject": s["subject"],
                        "started_at": s["started_at"], "closes_at": _closes_at(s)}}
    had = row(c, "SELECT status, method, marked_at FROM attendance_marks WHERE session_id = ? AND student_id = ?", (sid, u["id"]))
    if had and had["status"] == "present":
        return dict(ok=True, already=True, marked_at=had["marked_at"], **info)
    if had and had["method"] == "manual" and _is_open(s, now):
        return fail("removed", "Your mark for this class was removed by the staff member. Talk to them.", sid, info)
    if not _is_open(s, now):
        return fail("late", f"Attendance for {_title(s)} closed at {_closes_at(s)[11:19]}. Late entries are not accepted.", sid, info)
    enr = row(c, "SELECT batch_id FROM enrollments WHERE student_id = ?", (u["id"],))
    if not enr or enr["batch_id"] != s["batch_id"]:
        return fail("batch", f"This class is for {s['batch_name']}, which isn't your batch.", sid, info)
    cur = _window(s, now)
    if win not in (cur, cur - 1):
        return fail("expired", "That QR code has expired. Scan the code on the screen now.", sid, info)
    if row(c, "SELECT 1 x FROM attendance_marks WHERE session_id = ? AND device_id = ? AND student_id <> ?", (sid, dev, u["id"])):
        return fail("device", "This phone has already marked attendance for another student in this class.", sid, info)
    secs = int(_elapsed(s, now))
    ins = c.execute("""INSERT OR IGNORE INTO attendance_marks(session_id, student_id, status, method, marked_at,
                       seconds_after_start, device_id, ip) VALUES (?,?,'present','qr',?,?,?,?)""",
                    (sid, u["id"], _stamp(now), secs, dev, ctx.ip))
    if _rowcount(ins) != 1:  # a second scan at the same moment, or the same phone for two students
        again = row(c, "SELECT status, marked_at FROM attendance_marks WHERE session_id = ? AND student_id = ?", (sid, u["id"]))
        if again and again["status"] == "present":
            return dict(ok=True, already=True, marked_at=again["marked_at"], **info)
        return fail("device", "This phone has already marked attendance for another student in this class.", sid, info)
    sync_day(c, s["batch_id"], u["id"], s["day"])
    c.commit()
    return dict(ok=True, already=False, marked_at=_stamp(now), seconds_after_start=secs, **info)


@router.get("/api/me/attendance/sessions")
def my_sessions(ctx: Ctx = Depends(signed_in)):
    """A student's QR classes: their result in each (their daily attendance, older records included, is
    GET /api/me/attendance)."""
    if ctx.user["role"] != "student":
        return {"sessions": [], "device": None}
    c, u = ctx.conn, ctx.user
    finalize_due(c)
    out = rows(c, """SELECT s.id, s.day, s.subject, s.started_at, b.name batch_name, m.status, m.method, m.marked_at,
                            m.seconds_after_start FROM attendance_marks m JOIN attendance_sessions s ON s.id = m.session_id
                     JOIN batches b ON b.id = s.batch_id WHERE m.student_id = ? ORDER BY s.started_at DESC LIMIT 200""", (u["id"],))
    dev = row(c, "SELECT bound_at FROM student_devices WHERE student_id = ?", (u["id"],))
    return {"sessions": out, "device": dev}


# ================================================================ admin: phones
@router.get("/api/attendance/devices")
def devices(ctx: Ctx = Depends(signed_in)):
    """When each student registered their phone (for Manage → Students)."""
    require(ctx.user["role"] in DEVICE_RESETTERS, "Only the admin and academic head manage phones.")
    return {str(r["student_id"]): r["bound_at"] for r in rows(ctx.conn, "SELECT student_id, bound_at FROM student_devices")}


@router.post("/api/students/{uid:int}/reset-device")
def reset_device(uid: int, ctx: Ctx = Depends(signed_in)):
    """Forget a student's phone, so the next phone they open Scan QR on becomes theirs."""
    require(ctx.user["role"] in DEVICE_RESETTERS, "Only the admin and academic head can reset a phone.")
    c = ctx.conn
    if not row(c, "SELECT 1 x FROM users WHERE id = ? AND role = 'student'", (uid,)):
        raise ApiError(404, "Student not found.")
    c.execute("DELETE FROM student_devices WHERE student_id = ?", (uid,))
    c.commit()
    return {"ok": True}
