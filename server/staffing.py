"""Helpers shared by the people and structure routes: finding a batch and making someone a subject's teacher.
"""
from .db import row
from .routes.common import ApiError, _int


def _batch(c, bid):
    b = row(c, "SELECT * FROM batches WHERE id = ?", (_int(bid),))
    if not b:
        raise ApiError(400, "Choose a valid batch.")
    return b


def _teach_subject(c, batch, subject):
    """The subject a teacher is given in a batch: one of the batch's subjects, or a module of the batch's
    department (which is then added to the batch's subjects). Returns the subject's exact name."""
    if row(c, "SELECT 1 x FROM batch_subjects WHERE batch_id = ? AND subject = ?", (batch["id"], subject)):
        return subject
    m = row(c, "SELECT name FROM department_modules WHERE department_id = ? AND lower(name) = lower(?)",
            (batch["department_id"], subject))
    if not m:
        raise ApiError(400, f"{subject} is not a subject of this batch or a module of its department.")
    c.execute("INSERT OR IGNORE INTO batch_subjects(batch_id, subject) VALUES (?,?)", (batch["id"], m["name"]))
    return m["name"]
