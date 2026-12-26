"""The dashboard: plain pages made on the server. They work without scripts and load nothing from other sites."""
import hashlib
import re
import time
from datetime import timedelta
from pathlib import Path
from typing import Annotated
from urllib.parse import quote, urlencode

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, select

from . import applications, gemini, present, second_step
from .auth import (COOKIE, SESSION_SECONDS, THIS_COMPUTER, api_key, cookie_settings, new_session, require_session, same,
                   session_is_valid)
from .cv import CVError, load_cv
from .db import Db, utcnow
from .draft import write_draft
from .how_to_apply import for_job
from .match import DEGREE, EXPERIENCE, REACH, ROLE, SKILLS, rank, score
from .models import Application, Job, Reply, SourceState
from .profile import ProfileError, in_words, load_profile
from .queries import open_jobs
from .sources import SOURCES

HERE = Path(__file__).parent
PER_PAGE = 20
WRONG_KEY_PAUSE = 0.5  # seconds, so guessing is slow
THEME_COOKIE = "rolematch_theme"
THEMES = {"auto": "Auto", "light": "Light", "dark": "Dark"}  # auto follows the computer or phone
ROLE_NAMES = {
    "backend_engineer": "Backend engineer", "ai_engineer": "AI engineer",
    "data_scientist": "Data scientist", "data_analyst": "Data analyst", "business_analyst": "Business analyst",
    "project_manager": "Project manager", "frontend_engineer": "Front end developer",
}
ANY_ROLE = "any"  # without a choice, only the roles in the profile are shown
REACH_NAMES = {
    "nigeria": "In Nigeria", "open": "Remote, open to Nigeria", "check": "Remote, check first",
    "relocation": "On site abroad", "closed": "Closed to Nigeria",
}
STATUS_NAMES = {
    "draft": "Draft", "approved": "Approved", "applied": "Applied", "interview": "Interview", "offer": "Offer",
    "rejected": "Turned down", "withdrawn": "Withdrawn",
}
SCORES = (40, 60, 80)
HUNDRED = (("Skills", SKILLS, "how many you have, and how well"),
           ("Experience", EXPERIENCE, "years in that kind of role"),
           ("Role", ROLE, "how much you want it"), ("Reach", REACH, "whether you can take it from Nigeria"),
           ("Degree", DEGREE, "if one is asked for"))
HEADERS = {
    # Only our own files, and never a script written inside a page, because adverts come from strangers.
    "Content-Security-Policy": "default-src 'none'; style-src 'self'; font-src 'self'; img-src 'self'; "
                               "script-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'",
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
    "X-Robots-Tag": "noindex, nofollow",
    "X-Content-Type-Options": "nosniff",
}


def day(value):
    return f"{value.day} {value:%b %Y}" if value else ""


def mail_link(a):
    """Opens the user's own email program with everything filled in. Only a CV cannot be attached this way."""
    parts = {"cc": a.copy_to.replace(" ", ""), "subject": a.subject, "body": a.email.replace("\n", "\r\n")}
    return f"mailto:{quote(a.send_to.replace(' ', ''), safe='@,')}?" + urlencode(
        {name: value for name, value in parts.items() if value}, quote_via=quote)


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


def static(name):
    """The address changes with the file, so a browser never shows a new page in an old style."""
    return f"/static/{name}?v={hashlib.sha256((HERE / 'static' / name).read_bytes()).hexdigest()[:10]}"


templates = Jinja2Templates(directory=HERE / "templates")
templates.env.filters.update(day=day, short=lambda at: f"{at.day} {at:%b}", last_day=last_day, local_day=lambda at: day(applications.local(at)),
                             marks=present.marks, lost=present.lost, words=present.words, in_words=in_words, mail_link=mail_link,
                             first_up=lambda text: text[:1].upper() + text[1:])
templates.env.globals.update(role_names=ROLE_NAMES, reach_names=REACH_NAMES, sources=SOURCES, scores=SCORES,
                             status_names=STATUS_NAMES, themes=THEMES, hundred=HUNDRED, style=static("style.css"),
                             copy_script=static("copy.js"), icon=static("icon.svg"))

router = APIRouter(include_in_schema=False)
private = APIRouter(include_in_schema=False, dependencies=[Depends(require_session)])


def page(request, name, status=200, **values):
    values.update(code_needed=bool(second_step.secret()), on_this_computer=request.url.hostname in THIS_COMPUTER, theme=theme_in(request.cookies.get(THEME_COOKIE)), here=here(request))
    return templates.TemplateResponse(request, name, values, status_code=status, headers=HEADERS)


def theme_in(value):
    return value if value in THEMES else "auto"


def here(request):
    """The page to come back to. After a form was refused, its address cannot be opened, so start again."""
    if request.method != "GET":
        return "/"
    if request.url.path.startswith("/gmail/"):
        return "/profile"  # those addresses work once
    return request.url.path + (f"?{request.url.query}" if request.url.query else "")


@router.post("/theme")
def choose_theme(request: Request, theme: Annotated[str, Form()] = "", back: Annotated[str, Form()] = "/"):
    # Only an address on this site, or a link from elsewhere could send you anywhere.
    safe = back if re.fullmatch(r"/(?![/\\])[\x21-\x5b\x5d-\x7e]{0,1000}", back) else "/"
    response = RedirectResponse(safe, 303)
    settings = {**cookie_settings(request), "key": THEME_COOKIE}
    response.set_cookie(value=theme_in(theme), max_age=365 * 24 * 3600, **settings)
    return response


@router.get("/login")
def login_page(request: Request):
    api_key()  # says so plainly when no key is set
    if session_is_valid(request.cookies.get(COOKIE)):
        return RedirectResponse("/", 303)
    return page(request, "login.html")


@router.post("/login")
def login(request: Request, key: Annotated[str, Form(max_length=500)] = "", code: Annotated[str, Form(max_length=20)] = ""):
    # Which of the two was wrong is not said, and five wrong codes stop only someone who has the key.
    if not same(key.strip(), api_key()) or not second_step.allowed(code):
        time.sleep(WRONG_KEY_PAUSE)
        return page(request, "login.html", 401, problem="That key or code is not right. After five wrong codes, wait ten minutes."
                    if second_step.secret() else "That key is not right.")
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


def my_name():
    try:
        return load_cv().name
    except CVError:
        return ""


def number(value, low, high):
    return min(max(int(value), low), high) if value.isascii() and value.isdigit() and len(value) < 10 else low


@private.get("/")
def dashboard(request: Request, db: Db, role: str = "", reach: str = "", q: str = "",
              min_score: str = "", page_number: str = ""):
    # Links get edited and shortened by hand, so a filter that makes no sense is ignored, not refused.
    chosen = {"q": q.strip()[:100], "role": role if role in ROLE_NAMES or role == ANY_ROLE else "",
              "reach": reach if reach in REACH_NAMES else "", "min_score": number(min_score, 0, 100)}
    now, today = utcnow(), applications.today()
    profile, problem = my_profile()
    jobs = db.scalars(open_jobs(now, roles=[chosen["role"]] if chosen["role"] in ROLE_NAMES else None,
                                reach=[chosen["reach"]] if chosen["reach"] else None, q=chosen["q"]))
    others = 0  # jobs that fit the filters, but in roles this person did not ask for
    if profile:
        found = [(job, match) for job, match in rank(jobs, profile) if match.score >= chosen["min_score"]]
        if not chosen["role"]:
            fitting, found = len(found), [pair for pair in found if pair[0].role in profile.wants]
            others = fitting - len(found)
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
    if profile:
        groups = present.grouped(shown, found)
    else:
        groups = [{"slug": "plain", "name": "", "jobs": shown}] if shown else []
    return page(request, "jobs.html", groups=groups, statuses=statuses, total=len(found),
                due=db.scalars(applications.listed(due_on=today)).all(),
                answers=db.scalar(select(func.count()).select_from(Reply).where(Reply.state == "new")),
                closing=lambda job: present.closing(job.expires_at, today),
                chosen=chosen, filtered=bool(kept), problem=problem, visits=visits, current=current, pages=pages,
                others=others, others_link="/?" + urlencode({**kept, "role": ANY_ROLE}), any_role=ANY_ROLE,
                profile=profile, who=my_name() if profile else "", wanted=present.wanted_most(found),
                page_links=present.page_links(current, pages, link, found, PER_PAGE) if pages > 1 else [],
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
    return page(request, "draft.html", job=job, draft=draft, problem=problem, how=for_job(job), can_write=bool(gemini.key()))


@private.get("/jobs/{job_id:int}")
def job_page(request: Request, job_id: int, db: Db):
    job = find(db, job_id)
    if job is None:
        return page(request, "missing.html", 404)
    profile, problem = my_profile()
    ended = job.expires_at is not None and job.expires_at <= utcnow()
    return page(request, "job.html", job=job, match=score(job, profile) if profile else None,
                problem=problem, ended=ended, how=for_job(job), application=applications.for_job(db, job_id),
                closing=present.closing(job.expires_at, applications.today()))


router.include_router(private)
