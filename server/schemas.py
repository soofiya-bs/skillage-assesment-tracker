"""Request bodies (Pydantic models).

The models are deliberately lenient: every field is optional and loosely typed, and the
handlers keep their own checks and friendly error messages (e.g. "Title is required."), so the
API answers exactly as it did before the FastAPI port. Use `given(body, "field")` where a
handler needs to know whether a field was sent at all (partial updates).

Types:
    Text  a string; numbers are accepted and turned into text
    Id    an integer id; anything that isn't a whole number (e.g. "") becomes None
    Any   passed through as sent (the handler converts it)
"""
from typing import Annotated, Any, List, Optional

from pydantic import BaseModel, BeforeValidator, ConfigDict


def _to_text(v):
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return str(v)
    return v


def _to_id(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


Text = Annotated[Optional[str], BeforeValidator(_to_text)]
Id = Annotated[Optional[int], BeforeValidator(_to_id)]


class Body(BaseModel):
    model_config = ConfigDict(extra="ignore")


def given(body, field):
    """True when the request included `field` (even as null)."""
    return field in body.model_fields_set


# ---------------------------------------------------------------- account
class LoginIn(Body):
    email: Text = None
    password: Text = ""
    want_token: Any = None  # API clients and tests get a bearer token instead of cookies


class PasswordChangeIn(Body):
    current: Text = None
    new: Text = None


class ForgotPasswordIn(Body):
    email: Text = None


class ResetPasswordIn(Body):
    token: Text = None
    password: Text = None


# ---------------------------------------------------------------- tasks
class TaskIn(Body):
    title: Text = None
    description: Text = None
    kind: Text = "assignment"  # assignment | class_activity
    category: Text = None
    batch_id: Id = None
    max_score: Any = None
    weight: Any = None
    assigned_on: Text = None
    due_date: Text = None  # "YYYY-MM-DD", "YYYY-MM-DDTHH:MM" or with seconds
    criteria: Any = None  # optional [{"name": "Research", "max": 5}, ...]; max_score becomes their total
    group_wise: Any = None  # true = graded per group: every member gets the group's mark


class TaskUpdateIn(Body):
    title: Text = None
    description: Text = None
    category: Text = None  # the module the task belongs to
    criteria: Any = None
    group_wise: Any = None  # switch to / from group evaluation (only before anyone is graded)
    created_by: Id = None  # who gave it (the batch mentor or a head can correct it)
    evaluated_by: Id = None  # who entered its marks (the batch mentor or a head can correct it)


class SubmissionIn(Body):
    content: Text = None
    link: Text = None


class Grade(Body):
    student_id: Id = None
    group_id: Id = None  # group-wise tasks: grade the whole group (every member gets this mark)
    score: Any = None  # blank / null = not graded
    criteria: Any = None  # marks per criterion (same order as the task's criteria); the score is their total
    feedback: Text = None


class EvaluateIn(Body):
    grades: List[Grade] = []


# ---------------------------------------------------------------- schedule & announcements
class EventIn(Body):
    model_config = ConfigDict(extra="allow")  # passed on to scheduler.create_event as sent
    title: Any = None
    kind: Any = None
    start_at: Any = None
    end_at: Any = None
    batch_id: Any = None
    department_id: Any = None
    host_id: Any = None
    mode: Any = None
    location: Any = None
    notes: Any = None
    subject: Any = None  # the module / subject a class covers
    extra: Any = None  # an extra class / activity hour beyond the regular day plan
    repeat: Any = None  # {"days": [0-6, Monday = 0], "until": "YYYY-MM-DD"}: the same session on those days
    force: Any = None


class TimetableImportIn(Body):
    filename: Text = None
    data: Any = None  # the file, base64
    commit: Any = None  # false: check and preview only; true: book the rows
    include_clashes: Any = None  # also book rows that clash


class MarkSubmittedIn(Body):  # temporary: mark work handed in before the app as submitted
    student_id: Id = None
    student_ids: Any = None  # several at once
    submitted: Any = None


class TimetableIn(Body):
    batch_id: Id = None
    week_start: Text = None
    days: Any = None
    slots: Any = None
    requirements: Any = None
    commit: Any = None
    use_day_plan: Any = None  # take each day's classes (and activity hours) from the batch timing's day plan
    activity_hours: Any = None  # with the day plan: add its activity hours too (default on)


class AnnouncementIn(Body):
    title: Text = None
    body: Text = None
    scope: Text = "all"  # all | department | batch | role
    scope_value: Any = None
    priority: Text = None
    expires_at: Text = None


# ---------------------------------------------------------------- referrals & assistant
class ReferralIn(Body):
    name: Text = None
    phone: Text = None
    email: Text = None
    course: Text = None
    note: Text = None


class ReferralUpdateIn(Body):
    status: Any = None  # new | contacted | enrolled | not_interested
    paid: Any = None


class GrievanceIn(Body):
    category: Text = None  # academic | faculty | facilities | fees | harassment | other
    subject: Text = None
    description: Text = None
    anonymous: Any = None  # true = hide the name from the people handling it


class GrievanceReplyIn(Body):
    body: Text = None


class GrievanceStatusIn(Body):
    status: Text = None  # open | in_review | resolved | closed


class SuggestionIn(Body):
    title: Text = None
    body: Text = None
    batch_ids: Any = None  # [1, 2]: one suggestion each, to the batch's mentor
    department_ids: Any = None  # [1]: one suggestion each, to the department's head


class SuggestionReplyIn(Body):
    body: Text = None


class SuggestionStatusIn(Body):
    status: Text = None  # new | in_progress | done | declined


class AttendanceRecord(Body):
    student_id: Id = None
    status: Text = None  # present | late | absent | leave; blank = not marked (clears the day's record)
    check_in: Text = None  # "HH:MM"
    check_out: Text = None
    note: Text = None


class AttendanceIn(Body):
    day: Text = None  # "YYYY-MM-DD"
    records: List[AttendanceRecord] = []


class QrStartIn(Body):
    batch_id: Id = None
    subject: Text = None  # optional: one of the batch's modules


class QrScanIn(Body):
    code: Text = None  # what the QR holds (the code itself, or the link with it)
    device_id: Text = None  # the random id this phone keeps for the student


class QrDeviceIn(Body):
    device_id: Text = None


class QrMarkIn(Body):
    student_id: Id = None
    status: Text = None  # present | absent (absent removes a present mark)
    reason: Text = None  # required


class LeaveIn(Body):
    from_day: Text = None  # "YYYY-MM-DD"
    to_day: Text = None  # defaults to from_day (one day)
    reason: Text = None
    document: Any = None  # optional {name, type, data (base64)}: a PDF or image showing the reason


class ModuleRating(Body):
    student_id: Id = None
    engagement: Any = None  # 1-5: engagement in class
    activity: Any = None  # 1-5: activity submission (only when turned on for the module)
    understanding: Any = None  # 1-5: overall understanding of the topic; all blank clears the evaluation
    note: Text = None


class ModuleRatingsIn(Body):
    month: Text = None  # "YYYY-MM"
    subject: Text = None
    ratings: List[ModuleRating] = []


class ModuleActivityIn(Body):
    month: Text = None
    subject: Text = None
    on: bool = False  # whether activity submission is one of this module's criteria


class ModuleCoverageIn(Body):
    month: Text = None
    subject: Text = None
    covered: bool = True


class ModuleImportIn(Body):
    filename: Text = None
    data: Any = None  # the file, base64
    commit: Any = None  # false: check and preview only; true: replace the batch's modules


class ModuleProgressIn(Body):
    subject: Text = None
    planned_hours: Any = None  # sent = set (empty clears it); not sent = unchanged
    hours_taken: Any = None
    complete: Any = None  # true / false marks the module complete or not; not sent = unchanged


class BatchModulesIn(Body):
    modules: List[Any] = []  # the batch's module names, in order


class NotificationsReadIn(Body):
    ids: Any = None  # the notifications to mark as read; leave out for all


class LeaveDecisionIn(Body):
    status: Text = None  # approved | rejected
    reply: Text = None


class GroupIn(Body):
    name: Text = None
    leader_id: Id = None
    member_ids: Any = None  # the students in the group (the leader is added if missing)


class GroupAutoIn(Body):
    count: Id = None  # split the students who have no group yet into this many groups


class ModuleIn(Body):
    name: Text = None
    faculty_ids: Any = None  # who manages the module
    days: Any = None  # how many days it takes (empty: not set)


class ModuleUpdateIn(Body):
    name: Text = None
    faculty_ids: Any = None
    days: Any = None


class ModuleOrderIn(Body):
    ids: Any = None  # every module of the department, in the new order


class AskIn(Body):
    question: Text = ""


class SettingsIn(Body):
    w_activity_hour: Any = None
    w_modules: Any = None
    w_attendance: Any = None
    w_assignment: Any = None
    w_class_activity: Any = None
    w_timeliness: Any = None
    w_absolute: Any = None
    w_percentile: Any = None
    min_closed_tasks: Any = None
    min_completion: Any = None
    at_risk_below: Any = None
    institute_name: Any = None
    referral_reward_first: Any = None
    referral_reward_next: Any = None
    ai_daily_limit: Any = None
    att_window_minutes: Any = None
    att_rotate_seconds: Any = None
    slots_offline: Any = None
    slots_online: Any = None
    day_plan_morning: Any = None
    day_plan_afternoon: Any = None
    day_plan_full_day: Any = None
    referral_message: Any = None


# ---------------------------------------------------------------- people & structure
class NewUserIn(Body):
    role: Text = None  # student (default) or a staff role
    name: Text = None
    email: Text = None
    phone: Text = None
    password: Text = None  # blank = generate a temporary one
    batch_id: Any = None
    roll_no: Text = None
    department_id: Any = None
    subject: Text = None
    department_ids: Any = None  # faculty / mentors: every department they work in (the first is the main one)
    assignments: Any = None  # faculty / mentors: [{"batch_id": 3, "subject": "Marketing"}, ...]
    module_ids: Any = None  # faculty / mentors: the modules they manage


class UserUpdateIn(Body):
    name: Text = None
    email: Text = None
    phone: Text = None
    active: Any = None
    role: Text = None
    department_id: Any = None
    batch_id: Any = None
    roll_no: Text = None
    department_ids: Any = None  # faculty / mentors (replaces the list)
    assignments: Any = None  # faculty / mentors (replaces their batch assignments)
    module_ids: Any = None  # faculty / mentors (replaces their modules)


class AdminPasswordIn(Body):
    password: Text = None


class ImportIn(Body):
    csv: Text = None
    batch_id: Id = None
    line_offset: Any = None
    password: Text = None


class DepartmentIn(Body):
    name: Text = None
    code: Text = None
    modes: Any = "online,offline"  # "online,offline" or a list
    subjects: Any = None  # the department's modules (names, in order); new batches start with them
    head_ids: Any = None  # the department heads (faculty / mentors chosen here become department heads)


class BatchIn(Body):
    name: Text = None
    department_id: Any = None
    mode: Any = None
    mentor_id: Any = None
    class_days: Any = None  # [0..6] or "0,2,4"
    timing: Text = None  # morning | afternoon | full_day
    start_date: Any = None
    end_date: Any = None
    subjects: Any = None  # list or comma-separated


class FacultyAssignIn(Body):
    faculty_id: Any = None
    subject: Text = None
