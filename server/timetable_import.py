"""Timetable from a spreadsheet: read an Excel (.xlsx) or CSV file, one session per row, check every row
(batch, host, date, times, clashes with the timetable and with the file's other rows), then book the good ones.

Columns (the heading row can be in any order; case and spacing don't matter):
    Date | Start | End | Batch | Type | Title | Module | Host | Mode | Location
Only Date, Start and End are required, plus a Title (or, for a class, its Module). Batch empty = a staff or
whole-institute event. Host is an email or an exact name (default: whoever uploads). Type is class, activity
hour, meeting, exam or event (default class). Dates may be Excel dates or text like 2026-12-14, 14-12-2026,
14/12/2026 or 14 Dec 2026; times Excel times or text like 10:00, 2 pm or 14:30 (1-7 o'clock without am/pm is
taken as afternoon, as in the schedule form).
"""
import base64
import csv
import io
import re
from datetime import date, datetime, time, timedelta

from . import clock, scheduler
from .db import rows

MAX_BYTES = 2 * 1024 * 1024
MAX_ROWS = 500
COLUMNS = ["Date", "Start", "End", "Batch", "Type", "Title", "Module", "Host", "Mode", "Location"]
_ALIASES = {
    "date": "date", "day": "date",
    "start": "start", "starts": "start", "from": "start", "start time": "start",
    "end": "end", "ends": "end", "to": "end", "end time": "end",
    "batch": "batch", "class": "batch",
    "type": "type", "kind": "type",
    "title": "title", "session": "title", "topic": "title",
    "module": "module", "subject": "module",
    "host": "host", "faculty": "host", "teacher": "host", "host / faculty": "host", "host email": "host",
    "mode": "mode", "location": "location", "venue": "location", "room": "location", "link": "location",
}
_KINDS = {"class": "class", "activity": "activity", "activity hour": "activity", "meeting": "meeting",
          "exam": "exam", "event": "event"}
_MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


class FileProblem(ValueError):
    """The file as a whole can't be read (bad format, too big, no heading row)."""


# ---------------------------------------------------------------- reading the file
def read_rows(filename, data_b64):
    """[(row number, {column: value})] from an uploaded timetable file (base64)."""
    return read_table(filename, data_b64, _ALIASES, ("date", "start"),
                      "Date, Start, End, Batch, Type, Title, Module, Host, Mode, Location", "sessions")


def read_table(filename, data_b64, aliases, required, columns_hint, what="rows"):
    """[(row number, {column: value})] from an uploaded .xlsx / .csv (base64). The heading row is the first one
    naming every `required` column (via `aliases`, heading text -> key)."""
    try:
        raw = base64.b64decode(data_b64 or "", validate=True)
    except ValueError:
        raise FileProblem("The file could not be read. Choose it again.")
    if not raw:
        raise FileProblem("The file is empty.")
    if len(raw) > MAX_BYTES:
        raise FileProblem("The file is over 2 MB. Split it into smaller files.")
    name = (filename or "").lower()
    if name.endswith(".csv"):
        table = list(csv.reader(io.StringIO(raw.decode("utf-8-sig", errors="replace"))))
    elif name.endswith((".xlsx", ".xlsm")):
        table = _xlsx_table(raw)
    else:
        raise FileProblem("Upload an Excel file (.xlsx) or a CSV file. Old .xls files: save them as .xlsx first.")
    # the heading row: the first row that names a Date and a Start column
    for i, cells in enumerate(table[:20]):
        keys = [aliases.get(_norm_head(c)) for c in cells]
        if all(k in keys for k in required):
            break
    else:
        raise FileProblem(f"No heading row found. Use the template: {columns_hint}.")
    out = []
    for n, cells in enumerate(table[i + 1:], start=i + 2):
        rec = {k: v for k, v in zip(keys, cells) if k and v not in (None, "")}
        if any(str(v).strip() for v in rec.values()):
            out.append((n, rec))
    if len(out) > MAX_ROWS:
        raise FileProblem(f"The file has {len(out)} {what}; import at most {MAX_ROWS} at a time.")
    return out


def _xlsx_table(raw):
    from openpyxl import load_workbook  # only needed here
    try:
        wb = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
    except Exception:
        raise FileProblem("This doesn't look like an Excel file. Save it as .xlsx and try again.")
    try:
        ws = wb.worksheets[0]
        return [list(r) for r in ws.iter_rows(max_row=MAX_ROWS + 25, values_only=True)]
    finally:
        wb.close()


def _norm_head(v):
    return re.sub(r"\s+", " ", str(v or "").strip().lower().replace("*", ""))


# ---------------------------------------------------------------- values
def parse_date(v):
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    if isinstance(v, (int, float)) and 20000 < v < 80000:  # an Excel serial date
        return date(1899, 12, 30) + timedelta(days=int(v))
    s = str(v or "").strip()
    m = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})(?:[ T].*)?", s)
    if m:
        return date(int(m[1]), int(m[2]), int(m[3]))
    m = re.fullmatch(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{2,4})", s)  # day first, as written in India
    if m:
        y = int(m[3]) + (2000 if len(m[3]) == 2 else 0)
        return date(y, int(m[2]), int(m[1]))
    m = re.fullmatch(r"(\d{1,2})[\s-]+([A-Za-z]{3})[A-Za-z]*[\s-]+(\d{4})", s)
    if m and m[2].lower() in _MONTHS:
        return date(int(m[3]), _MONTHS[m[2].lower()], int(m[1]))
    raise ValueError(f"Date \"{s}\" not understood; write it like 14-12-2026")


def parse_time(v):
    if isinstance(v, datetime):
        return v.strftime("%H:%M")
    if isinstance(v, time):
        return v.strftime("%H:%M")
    if isinstance(v, (int, float)) and 0 <= v < 1:  # an Excel time (fraction of a day)
        mins = round(v * 24 * 60)
        return f"{mins // 60:02d}:{mins % 60:02d}"
    s = str(v or "").strip().lower().replace(" ", "")
    m = re.fullmatch(r"(\d{1,2})(?:[:.](\d{2}))?(?::\d{2})?(am|pm|a\.m\.|p\.m\.)?", s) or re.fullmatch(r"(\d{2})(\d{2})()", s)
    if not m:
        raise ValueError(f"Time \"{v}\" not understood; write it like 10:00 or 2:30 pm")
    h, mi, ap = int(m[1]), int(m[2] or 0), (m[3] or "").replace(".", "")
    if ap == "pm" and h < 12:
        h += 12
    elif ap == "am" and h == 12:
        h = 0
    elif not ap and 1 <= h <= 7:  # "2:00" means 2 pm in a timetable
        h += 12
    if h > 23 or mi > 59:
        raise ValueError(f"Time \"{v}\" not understood; write it like 10:00 or 2:30 pm")
    return f"{h:02d}:{mi:02d}"


def _text(v):
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return re.sub(r"\s+", " ", str(v or "")).strip()


# ---------------------------------------------------------------- checking
def check(conn, user, items, allowed_batches):
    """Each row as a preview line: what will be booked, and status ok / clash / error with a message."""
    batches = {b["name"].strip().lower(): b for b in rows(conn, "SELECT id, name, mode FROM batches")}
    staff = rows(conn, "SELECT id, name, email FROM users WHERE active = 1 AND role != 'student'")
    by_email = {s["email"].lower(): s for s in staff}
    by_name = {}
    for s in staff:
        by_name.setdefault(s["name"].strip().lower(), []).append(s)
    out, booked = [], []  # booked: what earlier good rows will add, so the file can't clash with itself
    for n, rec in items:
        line = {"row": n, "status": "ok", "message": ""}
        try:
            day = parse_date(rec.get("date"))
            start, end = parse_time(rec.get("start")), parse_time(rec.get("end"))
            if end <= start:
                raise ValueError("End time must be after the start time")
            kind_txt = _text(rec.get("type")).lower() or "class"
            kind = _KINDS.get(kind_txt)
            if not kind:
                raise ValueError(f"Type \"{rec.get('type')}\" should be class, activity hour, meeting, exam or event")
            batch = None
            bname = _text(rec.get("batch"))
            if bname:
                batch = batches.get(bname.lower())
                if not batch or batch["id"] not in allowed_batches:
                    raise ValueError(f"No batch called \"{bname}\" that you can schedule for")
            module = _text(rec.get("module"))
            title = _text(rec.get("title")) or (module if kind == "class" else "") or ("Activity hour" if kind == "activity" else "")
            if not title:
                raise ValueError("Give the session a title")
            if len(title) > 200:
                raise ValueError("Keep the title under 200 characters")
            host = user
            htxt = _text(rec.get("host"))
            if htxt:
                found = by_email.get(htxt.lower()) or (by_name.get(htxt.lower()) or [None])[0]
                if not found:
                    raise ValueError(f"No staff member \"{htxt}\" (use their email or exact name)")
                if len(by_name.get(htxt.lower()) or []) > 1:
                    raise ValueError(f"Two staff members are called \"{htxt}\"; use the email instead")
                host = found
            mode = _text(rec.get("mode")).lower() or (batch["mode"] if batch else None)
            if mode not in (None, "online", "offline"):
                raise ValueError(f"Mode \"{rec.get('mode')}\" should be online or offline")
            location = _text(rec.get("location"))
            if len(location) > 200:
                raise ValueError("Keep the location under 200 characters")
        except ValueError as e:
            line.update(status="error", message=str(e))
            out.append(line)
            continue
        s_at, e_at = f"{day:%Y-%m-%d} {start}:00", f"{day:%Y-%m-%d} {end}:00"
        line.update(date=f"{day:%Y-%m-%d}", start=start, end=end, kind=kind, title=title,
                    subject=module if kind == "class" and batch else "", batch_id=batch["id"] if batch else None,
                    batch_name=batch["name"] if batch else "", host_id=host["id"], host_name=host["name"],
                    mode=mode, location=location)
        clashes = [f"{c['reason']} ({c['title']})" for c in
                   scheduler.check_conflicts(conn, s_at, e_at, line["batch_id"], host["id"])]
        for b in booked:
            if b["start_at"] < e_at and b["end_at"] > s_at and (
                    (line["batch_id"] and b["batch_id"] == line["batch_id"]) or b["host_id"] == host["id"]):
                clashes.append(f"overlaps row {b['row']} of this file")
        if clashes:
            line.update(status="clash", message="; ".join(clashes))
        booked.append({"row": n, "start_at": s_at, "end_at": e_at, "batch_id": line["batch_id"], "host_id": host["id"]})
        out.append(line)
    return out


def book(conn, user, lines, include_clashes=False):
    """Book the checked rows (ok ones, and clashing ones when asked). Returns how many were booked."""
    n = 0
    for x in lines:
        if x["status"] == "ok" or (include_clashes and x["status"] == "clash"):
            scheduler.create_event(conn, {
                "title": x["title"], "kind": x["kind"], "start_at": f"{x['date']} {x['start']}",
                "end_at": f"{x['date']} {x['end']}", "batch_id": x["batch_id"], "host_id": x["host_id"],
                "subject": x["subject"], "mode": x["mode"], "location": x["location"]}, user, force=True)
            n += 1
    return n


# ---------------------------------------------------------------- the template
def template_xlsx(conn, allowed_batches):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    wb = Workbook()
    ws = wb.active
    ws.title = "Timetable"
    ws.append(COLUMNS)
    names = [r["name"] for r in rows(conn, "SELECT id, name FROM batches ORDER BY name") if r["id"] in allowed_batches]
    first = names[0] if names else ""
    today = clock.today()
    monday = today + timedelta(days=(7 - today.weekday()) % 7 or 7)
    ws.append([monday, "10:00", "12:30", first, "Class", "", "SEO", "", "Offline", "London"])
    ws.append([monday, "09:30", "10:00", first, "Activity hour", "Activity hour", "", "", "Offline", "London"])
    ws.append([monday + timedelta(days=1), "2:00 pm", "4:30 pm", first, "Class", "", "Google Ads", "", "Online", ""])
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="18A689")
    for row in ws.iter_rows(min_row=2, max_col=1):
        for cell in row:
            cell.number_format = "DD-MM-YYYY"
    for col, width in zip("ABCDEFGHIJ", (13, 10, 10, 18, 14, 24, 22, 26, 10, 16)):
        ws.column_dimensions[col].width = width
    ws.freeze_panes = "A2"
    help_ws = wb.create_sheet("How to fill it")
    for line in [
        ["One session per row on the Timetable sheet. Delete the example rows first."],
        [],
        ["Column", "What to write"],
        ["Date", "The day, e.g. 14-12-2026 (or an Excel date). Required."],
        ["Start / End", "e.g. 10:00 and 12:30, or 2 pm and 4:30 pm. 1-7 o'clock without am/pm means afternoon. Required."],
        ["Batch", "Exactly as named in the app (see the list below). Empty = a staff or whole-institute event."],
        ["Type", "Class, Activity hour, Meeting, Exam or Event. Empty = Class."],
        ["Title", "Optional for a class (the module is used), required otherwise."],
        ["Module", "For a class: the module it covers."],
        ["Host", "The teacher's email or exact name. Empty = you."],
        ["Mode", "Online or Offline. Empty = the batch's mode."],
        ["Location", "e.g. London, Russia, Japan, Canada, a room or a meeting link."],
        [],
        ["Batches you can schedule for"],
        *[[n] for n in names],
    ]:
        help_ws.append(line)
    help_ws["A1"].font = Font(bold=True)
    help_ws["A3"].font = help_ws["B3"].font = Font(bold=True)
    help_ws[f"A{14}"].font = Font(bold=True)
    help_ws.column_dimensions["A"].width = 30
    help_ws.column_dimensions["B"].width = 100
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
