"""A batch's modules from a spreadsheet: the mentor uploads an Excel (.xlsx) or CSV file, one module per row in
teaching order, with who teaches it and how many hours it should take. The file becomes the batch's module list:
its order, its teachers and the planned hours. Modules not in the file are taken off the batch (with their
teachers there); modules kept keep their hours taken and completion.

Columns (any order; case and spacing don't matter):  Module | Faculty | Hours
Faculty: an email or exact name; several separated by commas. Empty = keep whoever teaches it in the batch now.
Hours: the planned hours, e.g. 30 or 12.5. Empty = keep the planned hours it has.
"""
import io
import re

from .catalog import batch_modules, module_teachers_for_new_subjects
from .db import row, rows
from .timetable_import import _text, read_table

COLUMNS = ["Module", "Faculty", "Hours"]
_ALIASES = {
    "module": "module", "module name": "module", "subject": "module", "topic": "module", "name": "module",
    "faculty": "faculty", "teacher": "faculty", "trainer": "faculty", "faculty email": "faculty", "host": "faculty",
    "hours": "hours", "planned hours": "hours", "duration": "hours", "duration (hours)": "hours", "total hours": "hours",
    "hrs": "hours",
}
MAX_HOURS = 1000


def read_rows(filename, data_b64):
    return read_table(filename, data_b64, _ALIASES, ("module",), "Module, Faculty, Hours", "modules")


def parse_hours(v):
    """Planned / taken hours: a number like 30, 12.5, "30 hrs" or "2:30" (2½ hours). None when empty."""
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    if isinstance(v, (int, float)):
        h = float(v)
    else:
        s = str(v).strip().lower()
        m = re.fullmatch(r"(\d{1,4}):([0-5]\d)", s)
        if m:
            h = int(m[1]) + int(m[2]) / 60
        else:
            m = re.fullmatch(r"(\d{1,4}(?:\.\d+)?)\s*(?:h|hr|hrs|hour|hours)?", s)
            if not m:
                raise ValueError(f"Hours \"{v}\" not understood; write a number like 30 or 12.5")
            h = float(m[1])
    if h < 0 or h > MAX_HOURS:
        raise ValueError(f"Hours must be between 0 and {MAX_HOURS}")
    return round(h, 2)


def _staff(conn):
    staff = rows(conn, "SELECT id, name, email FROM users WHERE active = 1 AND role NOT IN ('student', 'operations')")
    by_email = {s["email"].lower(): s for s in staff}
    by_name = {}
    for s in staff:
        by_name.setdefault(s["name"].strip().lower(), []).append(s)
    return by_email, by_name


def check(conn, b, items):
    """Each row as a preview line (ok / error with a message), and the modules the import would take off."""
    by_email, by_name = _staff(conn)
    out, seen = [], set()
    for n, rec in items:
        line = {"row": n, "status": "ok", "message": ""}
        try:
            name = _text(rec.get("module"))
            if not name:
                raise ValueError("Give the module a name")
            if len(name) > 120:
                raise ValueError("Module names can be at most 120 characters")
            if name.lower() in seen:
                raise ValueError(f"{name} is already in the file")
            fac = []
            for part in re.split(r"\s*(?:,|;|/|&|\band\b)\s*", _text(rec.get("faculty"))):
                if not part:
                    continue
                found = by_email.get(part.lower())
                if not found:
                    same = by_name.get(part.lower()) or []
                    if len(same) > 1:
                        raise ValueError(f"Two staff members are called \"{part}\"; use the email instead")
                    found = same[0] if same else None
                if not found:
                    raise ValueError(f"No staff member \"{part}\" (use their email or exact name)")
                if found["id"] not in [f["id"] for f in fac]:
                    fac.append(found)
            hours = parse_hours(rec.get("hours"))
        except ValueError as e:
            line.update(status="error", message=str(e), module=_text(rec.get("module")))
            out.append(line)
            continue
        seen.add(name.lower())
        line.update(module=name, faculty=[{"id": f["id"], "name": f["name"]} for f in fac], hours=hours)
        out.append(line)
    current = batch_modules(conn, b)
    removed = [m for m in current if m.lower() not in seen]
    return out, removed


def apply(conn, b, lines):
    """Make the batch's modules exactly the good rows, in order. Returns how many modules it now has."""
    bid = b["id"]
    good = [x for x in lines if x["status"] == "ok"]
    # a batch without a list of its own shows the department's syllabus; the import gives it its own list
    old = {r["subject"].lower(): r for r in rows(conn, """SELECT subject, planned_hours FROM batch_subjects
                                                          WHERE batch_id = ?""", (bid,))}
    want = {x["module"].lower() for x in good}
    for k, r in old.items():
        if k not in want:
            conn.execute("DELETE FROM batch_subjects WHERE batch_id = ? AND subject = ?", (bid, r["subject"]))
    # teachers of modules no longer on the batch stop teaching them here
    for r in rows(conn, "SELECT faculty_id, subject FROM faculty_batches WHERE batch_id = ?", (bid,)):
        if r["subject"].strip().lower() not in want:
            conn.execute("DELETE FROM faculty_batches WHERE faculty_id = ? AND batch_id = ? AND subject = ?",
                         (r["faculty_id"], bid, r["subject"]))
    new_subjects = []
    for i, x in enumerate(good, 1):
        name, k = x["module"], x["module"].lower()
        if k in old:
            name = old[k]["subject"]  # keep its stored spelling (tasks and classes refer to it)
            hours = x["hours"] if x["hours"] is not None else old[k]["planned_hours"]
            conn.execute("UPDATE batch_subjects SET position = ?, planned_hours = ? WHERE batch_id = ? AND subject = ?",
                         (i, hours, bid, name))
        else:
            conn.execute("INSERT INTO batch_subjects(batch_id, subject, position, planned_hours) VALUES (?,?,?,?)",
                         (bid, name, i, x["hours"]))
        if x["faculty"]:
            ids = {f["id"] for f in x["faculty"]}
            for r in rows(conn, "SELECT faculty_id, subject FROM faculty_batches WHERE batch_id = ? AND LOWER(subject) = LOWER(?)",
                          (bid, name)):
                if r["faculty_id"] not in ids:
                    conn.execute("DELETE FROM faculty_batches WHERE faculty_id = ? AND batch_id = ? AND subject = ?",
                                 (r["faculty_id"], bid, r["subject"]))
            for fid in ids:
                if not row(conn, "SELECT 1 x FROM faculty_batches WHERE faculty_id = ? AND batch_id = ? AND LOWER(subject) = LOWER(?)",
                           (fid, bid, name)):
                    conn.execute("INSERT INTO faculty_batches(faculty_id, batch_id, subject) VALUES (?,?,?)", (fid, bid, name))
        elif k not in old:
            new_subjects.append(name)
    module_teachers_for_new_subjects(conn, bid, new_subjects)  # a department module's faculty, if it has any
    return len(good)


def template_xlsx(conn, b):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    wb = Workbook()
    ws = wb.active
    ws.title = "Modules"
    ws.append(COLUMNS)
    current = batch_modules(conn, b)
    teach = {}
    for r in rows(conn, """SELECT fb.subject, u.email FROM faculty_batches fb JOIN users u ON u.id = fb.faculty_id
                           WHERE fb.batch_id = ? AND u.active = 1 ORDER BY u.name""", (b["id"],)):
        teach.setdefault(r["subject"].strip().lower(), []).append(r["email"])
    hours = {r["subject"].lower(): r["planned_hours"] for r in rows(
        conn, "SELECT subject, planned_hours FROM batch_subjects WHERE batch_id = ?", (b["id"],))}
    if current:  # start from the batch's list as it is
        for m in current:
            ws.append([m, ", ".join(teach.get(m.lower(), [])), hours.get(m.lower())])
    else:
        ws.append(["Introduction to Digital Marketing", "", 20])
        ws.append(["SEO", "", 30])
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="18A689")
    ws.column_dimensions["A"].width = 42
    ws.column_dimensions["B"].width = 40
    ws.column_dimensions["C"].width = 10
    ws.freeze_panes = "A2"
    help_ws = wb.create_sheet("How to fill it")
    staff = rows(conn, """SELECT name, email, role FROM users WHERE active = 1 AND role NOT IN ('student', 'operations')
                          ORDER BY name""")
    for line in [
        [f"The modules of {b['name']}, one per row on the Modules sheet, in the order they are taught."],
        ["Uploading replaces the batch's module list: modules not in the file are taken off the batch."],
        [],
        ["Column", "What to write"],
        ["Module", "The module's name. Required."],
        ["Faculty", "Who teaches it: an email or exact name; several separated by commas. Empty = keep the current teacher."],
        ["Hours", "Planned hours, e.g. 30 or 12.5. Empty = keep the current planned hours."],
        [],
        ["Staff", "Email"],
        *[[s["name"], s["email"]] for s in staff],
    ]:
        help_ws.append(line)
    for ref in ("A1", "A4", "B4", "A9", "B9"):
        help_ws[ref].font = Font(bold=True)
    help_ws.column_dimensions["A"].width = 32
    help_ws.column_dimensions["B"].width = 90
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
