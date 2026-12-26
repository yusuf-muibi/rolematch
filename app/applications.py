"""Applications the user is preparing or has sent. One is sent only when it was approved and the user presses send.
This keeps the text the user approved, records what happened, and says when to follow up."""
import os
import re
from contextlib import contextmanager
from datetime import date, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import case, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import joinedload
from sqlalchemy.orm.exc import StaleDataError

from .db import utcnow
from .how_to_apply import ADDRESS
from .models import Application, ApplicationEvent

FOLLOW_UP_AFTER = timedelta(days=7)
FURTHEST = timedelta(days=366)
GIVE_UP = timedelta(minutes=3)  # a send that takes longer than this has failed somewhere
LONGEST = {"send_to": 600, "copy_to": 600, "subject": 600, "email": 10_000, "cover_letter": 20_000, "note": 500}
MOST_ADDRESSES = 5
WAITING = ("applied", "interview")  # someone else has to answer, so a follow up makes sense

# Where each status can go, and the words on the button. The only way to "applied" is through "approved".
STEPS = {
    "draft": {"approved": "Approve", "withdrawn": "Drop it"},
    "approved": {"applied": "I sent it", "draft": "Change the text", "withdrawn": "Drop it"},
    "applied": {"interview": "Got an interview", "offer": "Got an offer", "rejected": "Turned down",
                "withdrawn": "Withdraw", "approved": "I have not sent it yet"},
    "interview": {"offer": "Got an offer", "rejected": "Turned down", "withdrawn": "Withdraw",
                  "applied": "No interview yet"},
    "offer": {"withdrawn": "Say no to it", "interview": "No offer yet"},
    "rejected": {"applied": "Still waiting", "interview": "Still interviewing"},
    "withdrawn": {"draft": "Start again"},
}


class ApplicationError(Exception):
    """The request makes no sense. The message is safe to show."""


class Conflict(ApplicationError):
    """Someone, usually another browser tab, got there first."""


def timezone_name():
    return os.environ.get("ROLEMATCH_TIMEZONE") or "Africa/Lagos"


def local(moment):
    """The date where the user lives, which is not always the date in UTC."""
    return moment.astimezone(ZoneInfo(timezone_name())).date()


def today():
    return local(utcnow())


def next_steps(application):
    if application.status == "withdrawn" and application.applied_on:
        return {"applied": "Still waiting"}  # it was sent, so the text can no longer change
    return STEPS[application.status]


def is_due(application, on):
    return (application.status in WAITING and application.follow_up_on is not None
            and application.follow_up_on <= on)


def _clean(name, value, required=False):
    value = value.replace("\r\n", "\n").replace("\r", "\n").replace("\0", "").strip()
    if name in ("subject", "note"):
        value = re.sub(r"\s+", " ", value)
    label = name.replace("_", " ")
    if required and not value:
        raise ApplicationError(f"The {label} is empty.")
    if len(value) > LONGEST[name]:
        raise ApplicationError(f"The {label} is longer than {LONGEST[name]:,} characters.")
    return value


def _addresses(name, value):
    """One or more addresses, tidied to "a@example.com, b@example.com". Nothing else can get in, such as a line break."""
    found = [a for a in re.split(r"[\s,;]+", _clean(name, value)) if a]
    wrong = next((a for a in found if not ADDRESS.fullmatch(a)), None)
    if wrong:
        raise ApplicationError(f"{wrong[:80]} is not an email address.")
    if len(found) > MOST_ADDRESSES:
        raise ApplicationError(f"That is more than {MOST_ADDRESSES} addresses.")
    return ", ".join(dict.fromkeys(a.lower() for a in found))


def clean_text(text):
    return _clean("email", text, required=True)


def _texts(subject, email, cover_letter, send_to="", copy_to=""):
    return {"send_to": _addresses("send_to", send_to), "copy_to": _addresses("copy_to", copy_to), "subject": _clean("subject", subject, required=True), "email": _clean("email", email, required=True),
            "cover_letter": _clean("cover_letter", cover_letter)}


def is_stuck(application):
    """A send that began but never finished, long enough ago that it is not still busy."""
    return bool(application.sending_since and application.sending_since < utcnow() - GIVE_UP)


def begin_sending(db, application, version, statuses=("approved",)):
    """Say "being sent" and save that first. A second click, or another tab, then finds it taken and stops."""
    with _saving(db, application, version):
        if application.status not in statuses:
            raise ApplicationError("Only an approved application can be sent." if "approved" in statuses else
                                   "There is nobody to follow up with yet.")
        if application.sending_since and not is_stuck(application):
            raise ApplicationError("This is already being sent. Wait a few minutes before you try again.")
        if not application.send_to:
            raise ApplicationError("There is no address to send it to.")
        application.sending_since = application.updated_at = utcnow()


def not_sent(db, application, version):
    """It certainly did not go, so it can be tried again."""
    with _saving(db, application, version):
        application.sending_since, application.updated_at = None, utcnow()


def sent(db, application, version, thread, reference):
    with _saving(db, application, version):
        application.sending_since = None
        application.gmail_thread, application.gmail_reference = thread, reference
        _move(application, "applied", utcnow(), "From your Gmail", today())


def _record(application, kind, now, note=""):
    application.updated_at = now
    application.events.append(ApplicationEvent(kind=kind, note=note, at=now))


@contextmanager
def _saving(db, application, version):
    """Save everything inside as one change, or nothing if someone saved since `version` was read."""
    clash = "This application was changed somewhere else."
    try:
        if application.version != version:
            raise Conflict(clash)
        with db.no_autoflush:  # reading the history must not send half a change
            yield
        db.commit()
    except StaleDataError:
        db.rollback()
        raise Conflict(clash) from None
    except ApplicationError:
        db.rollback()
        raise


def for_job(db, job_id):
    return db.scalar(select(Application).where(Application.job_id == job_id))


def create(db, job, *, subject, email, cover_letter, send_to="", copy_to="", approve=False):
    """Save the draft for a job. Each job has at most one application."""
    texts, now, job_id = _texts(subject, email, cover_letter, send_to, copy_to), utcnow(), job.id
    application = Application(job_id=job_id, status="draft", created_at=now, updated_at=now, **texts)
    _record(application, "draft", now)
    if approve:
        _move(application, "approved", now)
    db.add(application)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = for_job(db, job_id)
        # A double click sends the same text twice, which is not a conflict.
        if existing and all(getattr(existing, name) == value for name, value in texts.items()):
            return existing
        raise Conflict("This job already has a saved application.") from None
    return application


def edit(db, application, version, *, subject, email, cover_letter, send_to="", copy_to="", approve=False):
    """Change the text. Only a draft can change, so approved words stay exactly as approved."""
    with _saving(db, application, version):
        if application.status != "draft":
            raise ApplicationError("Only a draft can be changed.")
        now = utcnow()
        for name, value in _texts(subject, email, cover_letter, send_to, copy_to).items():
            setattr(application, name, value)
        application.updated_at = now
        if approve:
            _move(application, "approved", now)


def _move(application, status, now, note="", on=None):
    if status == "approved":
        application.approved_at = application.approved_at or now
        application.applied_on = None
    elif status == "draft":
        application.approved_at = None
    if status == "applied" and application.applied_on is None:
        application.applied_on = on
        application.follow_up_on = on + FOLLOW_UP_AFTER
    else:
        application.follow_up_on = today() + FOLLOW_UP_AFTER if status in WAITING else None
    application.status = status
    _record(application, status, now, note)


def move(db, application, version, status, *, note="", on=None):
    """Record what happened. `on` is the day it was sent, today if not given."""
    with _saving(db, application, version):
        if status not in next_steps(application):
            raise ApplicationError("That step does not follow from where this application is now.")
        on = on or today()
        now = utcnow()
        application.sending_since = None  # the user knows better whether it went
        if status == "applied" and application.applied_on is None:
            if on > today():
                raise ApplicationError("The day you sent it cannot be in the future.")
            if on < today() - FURTHEST:
                raise ApplicationError("The day you sent it is more than a year ago.")
        _move(application, status, now, _clean("note", note), on)


def plan_follow_up(db, application, version, on: date | None):
    """Choose the day to follow up, or None for no reminder."""
    with _saving(db, application, version):
        if application.status not in WAITING:
            raise ApplicationError("There is nobody to follow up with yet.")
        if on and not today() <= on <= today() + FURTHEST:
            raise ApplicationError("Choose a day from today up to a year ahead.")
        application.follow_up_on, application.updated_at = on, utcnow()


def settle(db, reply, version, action):
    """The user says what an answer means. `action` is a status to move to, or noted, or unrelated."""
    application = reply.application
    if reply.state != "new":
        raise Conflict("That answer was already dealt with.")
    if action in ("noted", "unrelated"):
        with _saving(db, application, version):
            reply.state, application.updated_at = "done", utcnow()
            if action == "unrelated":
                reply.kind = "unrelated"
            else:
                _record(application, "answered", utcnow(), _clean("note", reply.subject[:400]))
        return
    reply.state = "done"  # saved together with the step, or not at all
    try:
        move(db, application, version, action, note=f"From their email: {reply.subject}"[:400])
    except ApplicationError:
        db.refresh(reply)
        raise


def followed_up(db, application, version, note=""):
    """The user wrote to them, so wait another week."""
    with _saving(db, application, version):
        if application.status not in WAITING:
            raise ApplicationError("There is nobody to follow up with yet.")
        application.sending_since = None
        application.follow_up_on = today() + FOLLOW_UP_AFTER
        _record(application, "followed_up", utcnow(), _clean("note", note))


def _due_filter(on):
    return Application.status.in_(WAITING) & (Application.follow_up_on <= on)


def listed(status=None, due_on=None):
    """The ones needing a follow up first, soonest first, then the latest change first."""
    query = select(Application).options(joinedload(Application.job))
    if status:
        query = query.where(Application.status == status)
    if due_on:
        query = query.where(_due_filter(due_on))
    planned = case((Application.follow_up_on.is_(None), 1), else_=0)
    return query.order_by(planned, Application.follow_up_on, Application.updated_at.desc(), Application.id.desc())
