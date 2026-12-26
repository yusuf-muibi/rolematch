"""The pages where the user approves an application and records what happened to it."""
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select

from . import applications, gemini, gmail, inbox, outbox, present, writer
from .answers import AnswersError, load_answers
from .applications import ApplicationError, Conflict
from .attachments import cv_for
from .auth import require_session
from .cv import CVError, load_cv
from .db import Db, utcnow
from .draft import write_draft, write_follow_up
from .how_to_apply import for_job
from .models import Application, Reply, SourceState
from .profile import ProfileError, load_profile
from .web import STATUS_NAMES, ago, find, page, templates

EVENT_NAMES = {**STATUS_NAMES, "draft": "Saved as a draft", "applied": "Sent, waiting for an answer",
               "followed_up": "Followed up", "received": "They received it", "answered": "They answered"}
REPLY_NAMES = {"offer": "This looks like an offer", "rejection": "This looks like a no", "assessment": "This looks like a test to do",
               "interview": "This looks like an interview", "bounced": "Your email did not arrive", "answer": "They answered",
               "received": "They received your application"}
REPLY_STEPS = {"interview": "Yes, an interview", "offer": "Yes, an offer", "rejected": "Yes, they said no", "approved": "I will send it again"}
GROUPS = {"draft": "Waiting for your approval", "approved": "Approved, ready for you to send",
          "interview": "Interviews", "offer": "Offers", "applied": "Waiting for an answer",
          "rejected": "Finished", "withdrawn": "Finished"}

templates.env.globals.update(event_names=EVENT_NAMES, reply_names=REPLY_NAMES, reply_steps=REPLY_STEPS, suggests=inbox.SUGGESTS,
                             asks_for_money=inbox.asks_for_money)
router = APIRouter(include_in_schema=False, dependencies=[Depends(require_session)])
Text = Annotated[str, Form()]


def texts(send_to: Text = "", copy_to: Text = "", subject: Text = "", email: Text = "", cover_letter: Text = ""):
    return {"send_to": send_to, "copy_to": copy_to, "subject": subject, "email": email, "cover_letter": cover_letter}


Texts = Annotated[dict, Depends(texts)]


def my_answers():
    try:
        return load_answers()
    except AnswersError:
        return []  # the Profile page says what is wrong with them


def version_in(value):
    return int(value) if value.isascii() and value.isdigit() and len(value) < 10 else 0


def day_in(value):
    if not value.strip():
        return None
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        raise ApplicationError("That day is not a date.") from None


def load(db, application_id):
    return db.get(Application, application_id) if 0 < application_id < 2**31 else None


def show(request, a, status=200, problem="", text=None, unsaved=None, written=None):
    now, today = utcnow(), applications.today()
    due, reminder = applications.is_due(a, today), None
    answers_new = [r for r in a.replies if r.state == "new"]
    if due and a.status == "applied" and not answers_new:
        try:
            reminder = write_follow_up(a.job, a.subject, a.applied_on, load_cv())
        except CVError:
            pass  # the reminder still shows, only without suggested words
    how = for_job(a.job)
    return page(request, "application.html", status, a=a, job=a.job, how=how, gmail=gmail.address(), new=answers_new,
                known=[r for r in a.replies if r.state == "done" and r.kind != "unrelated"],
                cv=cv_for(a.job.role), stuck=applications.is_stuck(a),
                answers=my_answers() if a.status == "approved" and how.way != "email" else [], text=text or a, unsaved=unsaved, problem=problem,
                written=written, can_write=bool(gemini.key()),
                due=due, reminder=reminder, today=today, steps=applications.next_steps(a),
                waiting=a.status in applications.WAITING,
                ended=a.job.expires_at is not None and a.job.expires_at <= now)


def change(request, db, application_id, work, text=None):
    """Do one change and go back to the page, or explain on the page why it was not done."""
    a = load(db, application_id)
    if a is None:
        return page(request, "missing.html", 404)
    try:
        work(a)
    except ApplicationError as error:
        clash = isinstance(error, Conflict)
        db.refresh(a)
        problem = f"{error} Nothing was saved. Check it below and try again." if clash else str(error)
        keep = text if text and a.status == "draft" and not clash else None
        return show(request, a, 409 if clash else 422, problem, text=keep, unsaved=None if keep else text)
    return RedirectResponse(f"/applications/{application_id}", 303)


@router.get("/applications")
def list_page(request: Request, db: Db):
    today = applications.today()
    groups = {name: [] for name in ["They answered", "Follow up now", *GROUPS.values()]}
    answered = set(db.scalars(select(Reply.application_id).where(Reply.state == "new")))
    every = db.scalars(applications.listed()).all()
    for a in every:
        groups["They answered" if a.id in answered else "Follow up now" if applications.is_due(a, today) else GROUPS[a.status]].append(a)
    return page(request, "applications.html", groups=[(name, items) for name, items in groups.items() if items],
                dates=present.next_dates(every, today), gmail=gmail.address(), mail=db.get(SourceState, inbox.EVERY.name), ago=ago, now=utcnow())


@router.post("/applications/check")
def check_mail(db: Db):
    """Look for answers now, instead of waiting for the next look."""
    inbox.check(db, every=inbox.AT_ONCE)
    return RedirectResponse("/applications", 303)


@router.post("/replies/{reply_id:int}")
def answer_reply(request: Request, reply_id: int, db: Db, version: Text = "", action: Text = ""):
    reply = db.get(Reply, reply_id) if 0 < reply_id < 2**31 else None
    if reply is None:
        return page(request, "missing.html", 404)
    return change(request, db, reply.application_id, lambda a: applications.settle(db, reply, version_in(version), action))


@router.get("/applications/{application_id:int}")
def application_page(request: Request, application_id: int, db: Db):
    a = load(db, application_id)
    return show(request, a) if a else page(request, "missing.html", 404)


@router.post("/jobs/{job_id:int}/draft")
def save_new(request: Request, job_id: int, db: Db, text: Texts, approve: Text = ""):
    job = find(db, job_id)
    if job is None:
        return page(request, "missing.html", 404)
    try:
        a = applications.create(db, job, **text, approve=approve == "yes")
    except Conflict as error:
        return show(request, applications.for_job(db, job_id), 409, str(error), unsaved=text)
    except ApplicationError as error:
        return page(request, "draft.html", 422, job=job, draft={**text, "checks": [str(error)]}, problem="", how=for_job(job), can_write=bool(gemini.key()))
    return RedirectResponse(f"/applications/{a.id}", 303)


@router.post("/jobs/{job_id:int}/write")
def write_with_gemini(request: Request, job_id: int, db: Db):
    """Shows new words to read and change. Nothing is saved until the user presses save."""
    job, a = find(db, job_id), applications.for_job(db, job_id)
    if job is None:
        return page(request, "missing.html", 404)
    if a and a.status != "draft":
        return RedirectResponse(f"/applications/{a.id}", 303)
    draft, problem = None, ""
    try:
        profile, cv = load_profile(), load_cv()
        try:
            draft = writer.write(job, profile, cv)
        except gemini.GeminiError as error:
            problem, draft = f"{error}.", None if a else write_draft(job, profile, cv)
    except (ProfileError, CVError) as error:
        problem = f"{error}."
    if a:
        text = draft and {"send_to": a.send_to or draft.send_to, "copy_to": a.copy_to or draft.copy_to, "email": draft.email, "cover_letter": draft.cover_letter,
                          "subject": draft.subject if for_job(job).subject else a.subject}
        return show(request, a, 502 if problem else 200, problem, text=text, written=draft.checks if draft else None)
    return page(request, "draft.html", 502 if problem else 200, job=job, draft=draft, problem="" if draft else problem.rstrip("."),
                trouble=problem if draft else "", how=for_job(job), can_write=bool(gemini.key()))


@router.post("/applications/{application_id:int}/text")
def save_text(request: Request, application_id: int, db: Db, text: Texts, version: Text = "", approve: Text = ""):
    return change(request, db, application_id, lambda a: applications.edit(
        db, a, version_in(version), **text, approve=approve == "yes"), text)


@router.post("/applications/{application_id:int}/status")
def save_status(request: Request, application_id: int, db: Db, version: Text = "", status: Text = "",
                note: Text = "", on: Text = ""):
    return change(request, db, application_id, lambda a: applications.move(
        db, a, version_in(version), status, note=note, on=day_in(on)))


@router.post("/applications/{application_id:int}/send")
def send_it(request: Request, application_id: int, db: Db, version: Text = "", letter: Text = ""):
    """The user pressed send on text they approved. This is the only place an application leaves from."""
    return change(request, db, application_id, lambda a: outbox.send(db, a, version_in(version), with_letter=letter == "yes"))


@router.post("/applications/{application_id:int}/follow-up")
def save_follow_up(request: Request, application_id: int, db: Db, version: Text = "", action: Text = "", text: Text = "",
                   note: Text = "", on: Text = ""):
    def work(a):
        if action == "send":
            return outbox.follow_up(db, a, version_in(version), text)
        if action == "done":
            return applications.followed_up(db, a, version_in(version), note)
        day = None if action == "none" else day_in(on)
        if action != "none" and day is None:
            raise ApplicationError("Choose a day first.")
        applications.plan_follow_up(db, a, version_in(version), day)
    return change(request, db, application_id, work)
