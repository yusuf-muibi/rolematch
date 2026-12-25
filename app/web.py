"""The dashboard: plain pages made on the server, with no scripts and nothing loaded from other sites."""
from datetime import timedelta
from pathlib import Path
from typing import Annotated
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select

from . import applications
from .auth import (COOKIE, SESSION_SECONDS, api_key, cookie_settings, new_session, require_session, same,
                   session_is_valid)
from .cv import CVError, load_cv
from .db import Db, utcnow
from .draft import write_draft
from .match import rank, score
from .models import Application, Job, SourceState
from .profile import ProfileError, load_profile
from .queries import open_jobs
from .sources import SOURCES

HERE = Path(__file__).parent
PER_PAGE = 20
ROLE_NAMES = {
    "backend_engineer": "Backend engineer", "ai_engineer": "AI engineer",
    "data_scientist": "Data scientist", "data_analyst": "Data analyst", "business_analyst": "Business analyst",
    "project_manager": "Project manager",
}
REACH_NAMES = {
    "nigeria": "In Nigeria", "open": "Remote, open to Nigeria", "check": "Remote, check first",
    "relocation": "On site abroad", "closed": "Closed to Nigeria",
}
STATUS_NAMES = {
    "draft": "Draft", "approved": "Approved", "applied": "Applied", "interview": "Interview", "offer": "Offer",
    "rejected": "Turned down", "withdrawn": "Withdrawn",
}
SCORES = (40, 60, 80)
HEADERS = {
    "Content-Security-Policy": "default-src 'none'; style-src 'self'; form-action 'self'; "
                               "base-uri 'none'; frame-ancestors 'none'",
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
}


def day(value):
    return f"{value.day} {value:%b %Y}" if value else ""


def last_day(expires_at):
    """An advert that ends at midnight was last open the day before."""
    return day(expires_at - timedelta(seconds=1)) if expires_at else ""


def ago(then, now):
    minutes = max(0, int((now - then).total_seconds() // 60))
    for size, word in ((1440, "day"), (60, "hour"), (1, "minute")):
        if minutes >= size:
            number = minutes // size
            return f"{number} {word}{'' if number == 1 else 's'} ago"
    return "just now"


templates = Jinja2Templates(directory=HERE / "templates")
templates.env.filters.update(day=day, last_day=last_day, local_day=lambda at: day(applications.local(at)))
templates.env.globals.update(role_names=ROLE_NAMES, reach_names=REACH_NAMES, sources=SOURCES, scores=SCORES,
                             status_names=STATUS_NAMES)

router = APIRouter(include_in_schema=False)
private = APIRouter(include_in_schema=False, dependencies=[Depends(require_session)])


def page(request, name, status=200, **values):
    return templates.TemplateResponse(request, name, values, status_code=status, headers=HEADERS)


@router.get("/login")
def login_page(request: Request):
    api_key()  # says so plainly when no key is set
    if session_is_valid(request.cookies.get(COOKIE)):
        return RedirectResponse("/", 303)
    return page(request, "login.html")


@router.post("/login")
def login(request: Request, key: Annotated[str, Form(max_length=500)] = ""):
    if not same(key.strip(), api_key()):
        return page(request, "login.html", 401, problem="That key is not right.")
    response = RedirectResponse("/", 303)
    response.set_cookie(value=new_session(), max_age=SESSION_SECONDS, **cookie_settings(request))
    return response


@router.post("/logout")
def logout(request: Request):
    response = RedirectResponse("/login", 303)
    response.delete_cookie(**cookie_settings(request))
    return response


def my_profile():
    """(profile, problem). Without a profile the jobs can still be read, only not scored."""
    try:
        return load_profile(), ""
    except ProfileError as error:
        return None, str(error)


def number(value, low, high):
    return min(max(int(value), low), high) if value.isascii() and value.isdigit() and len(value) < 10 else low


@private.get("/")
def dashboard(request: Request, db: Db, role: str = "", reach: str = "", q: str = "",
              min_score: str = "", page_number: str = ""):
    # Links get edited and shortened by hand, so a filter that makes no sense is ignored, not refused.
    chosen = {"q": q.strip()[:100], "role": role if role in ROLE_NAMES else "",
              "reach": reach if reach in REACH_NAMES else "", "min_score": number(min_score, 0, 100)}
    now = utcnow()
    profile, problem = my_profile()
    jobs = db.scalars(open_jobs(now, role=chosen["role"] or None, reach=[chosen["reach"]] if chosen["reach"] else None,
                                q=chosen["q"]))
    if profile:
        found = [(job, match) for job, match in rank(jobs, profile) if match.score >= chosen["min_score"]]
    else:
        chosen["min_score"] = 0
        found = [(job, None) for job in jobs]

    pages = max(1, -(-len(found) // PER_PAGE))
    current = number(page_number, 1, pages)
    kept = {name: value for name, value in chosen.items() if value}

    def link(target):
        return "/?" + urlencode({**kept, "page_number": target})

    states = {s.source: s for s in db.scalars(select(SourceState))}
    visits = [{"credit": s.credit, "homepage": s.homepage,
               "read": ago(states[s.name].last_success_at, now)
               if s.name in states and states[s.name].last_success_at else "",
               "error": states[s.name].last_error if s.name in states else ""} for s in SOURCES.values()]
    shown = found[(current - 1) * PER_PAGE:current * PER_PAGE]
    statuses = dict(db.execute(select(Application.job_id, Application.status)
                               .where(Application.job_id.in_([job.id for job, _ in shown]))).all())
    due = len(db.scalars(applications.listed(due_on=applications.today())).all())
    return page(request, "jobs.html", jobs=shown, statuses=statuses, due=due, total=len(found),
                chosen=chosen, filtered=bool(kept), problem=problem, visits=visits, current=current, pages=pages,
                newer=link(current - 1) if current > 1 else "", older=link(current + 1) if current < pages else "")


def find(db, job_id):
    return db.get(Job, job_id) if 0 < job_id < 2**31 else None


@private.get("/jobs/{job_id:int}/draft")
def draft_page(request: Request, job_id: int, db: Db):
    job = find(db, job_id)
    if job is None:
        return page(request, "missing.html", 404)
    saved = applications.for_job(db, job_id)
    if saved:
        return RedirectResponse(f"/applications/{saved.id}", 303)
    draft, problem = None, ""
    try:
        draft = write_draft(job, load_profile(), load_cv())
    except (ProfileError, CVError) as error:
        problem = str(error)
    return page(request, "draft.html", job=job, draft=draft, problem=problem)


@private.get("/jobs/{job_id:int}")
def job_page(request: Request, job_id: int, db: Db):
    job = find(db, job_id)
    if job is None:
        return page(request, "missing.html", 404)
    profile, problem = my_profile()
    ended = job.expires_at is not None and job.expires_at <= utcnow()
    return page(request, "job.html", job=job, match=score(job, profile) if profile else None,
                problem=problem, ended=ended, application=applications.for_job(db, job_id))


router.include_router(private)
