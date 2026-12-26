from datetime import date, datetime
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy import func, select, text

from . import applications, web, web_applications, web_profile
from .auth import require_key
from .cv import CV, CVError, load_cv
from .db import Db, utcnow
from .draft import Draft, write_draft
from .match import Match, rank, score
from .models import Application, Job, SourceState
from .profile import Profile, ProfileError, load_profile
from .queries import job_filters, open_jobs
from .roles import ROLES
from .sources import SOURCES

app = FastAPI(title="rolematch", docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=web.HERE / "static"))
app.include_router(web.router)
app.include_router(web_applications.router)
app.include_router(web_profile.router)

Role = Literal[tuple(ROLES)]
Reach = Literal["nigeria", "open", "check", "closed", "relocation"]
Status = Literal["draft", "approved", "applied", "interview", "offer", "rejected", "withdrawn"]


class Link(BaseModel):
    source: str
    credit: str
    url: str


class JobSummary(BaseModel):
    id: int
    title: str
    company: str
    role: str
    reach: str
    reach_reason: str
    location: str
    years_min: int | None
    years_max: int | None
    salary: str
    posted_at: datetime | None
    expires_at: datetime | None
    links: list[Link]


class JobDetail(JobSummary):
    description: str


class JobPage(BaseModel):
    total: int
    jobs: list[JobSummary]


class ScoredJob(JobSummary):
    match: Match


class MatchPage(BaseModel):
    total: int
    jobs: list[ScoredJob]


class ApplicationSummary(BaseModel):
    id: int
    job_id: int
    title: str
    company: str
    status: Status
    approved_at: datetime | None
    applied_on: date | None
    follow_up_on: date | None
    follow_up_due: bool


class Event(BaseModel):
    kind: str
    note: str
    at: datetime


class ApplicationDetail(ApplicationSummary):
    send_to: str
    copy_to: str
    subject: str
    email: str
    cover_letter: str
    history: list[Event]


def as_dict(job):
    data = {c.name: getattr(job, c.name) for c in Job.__table__.columns}
    data["links"] = [{"source": l.source, "credit": SOURCES[l.source].credit, "url": l.url}
                     for l in job.listings]
    return data


@app.get("/health")
def health(db: Db):
    try:
        db.execute(text("SELECT 1"))
    except Exception:
        raise HTTPException(503, "The database is not reachable") from None
    return {"status": "ok"}


@app.get("/api/jobs", dependencies=[Depends(require_key)])
def list_jobs(db: Db, role: Role | None = None,
              reach: Annotated[list[Reach] | None, Query()] = None,
              q: Annotated[str, Query(max_length=100)] = "",
              include_expired: bool = False,
              limit: Annotated[int, Query(ge=1, le=100)] = 25,
              offset: Annotated[int, Query(ge=0, le=100_000)] = 0) -> JobPage:
    filters = dict(roles=[role] if role else None, reach=reach, q=q, include_expired=include_expired)
    now = utcnow()
    total = db.scalar(select(func.count()).select_from(Job).where(*job_filters(now, **filters)))
    jobs = db.scalars(open_jobs(now, **filters).limit(limit).offset(offset))
    return JobPage(total=total, jobs=[JobSummary(**as_dict(j)) for j in jobs])


def find_job(job_id: int, db: Db):
    job = db.get(Job, job_id) if 0 < job_id < 2**31 else None
    if job is None:
        raise HTTPException(404, "Job not found")
    return job


def get_profile():
    try:
        return load_profile()  # read each time, so an edited profile counts at once
    except ProfileError as error:
        raise HTTPException(503, str(error)) from None


@app.get("/api/jobs/{job_id}", dependencies=[Depends(require_key)])
def get_job(job: Annotated[Job, Depends(find_job)]) -> JobDetail:
    return JobDetail(**as_dict(job))


@app.get("/api/jobs/{job_id}/match", dependencies=[Depends(require_key)])
def get_match(job: Annotated[Job, Depends(find_job)],
              profile: Annotated[Profile, Depends(get_profile)]) -> Match:
    return score(job, profile)


def get_cv():
    try:
        return load_cv()
    except CVError as error:
        raise HTTPException(503, str(error)) from None


@app.get("/api/jobs/{job_id}/draft", dependencies=[Depends(require_key)])
def get_draft(job: Annotated[Job, Depends(find_job)], profile: Annotated[Profile, Depends(get_profile)],
              cv: Annotated[CV, Depends(get_cv)]) -> Draft:
    return write_draft(job, profile, cv)


def as_summary(application):
    return dict(id=application.id, job_id=application.job_id, title=application.job.title,
                company=application.job.company, status=application.status, approved_at=application.approved_at,
                applied_on=application.applied_on, follow_up_on=application.follow_up_on,
                follow_up_due=applications.is_due(application, applications.today()))


# Reading only. Approving is a decision for a person, so it happens in the browser and has no endpoint here.
@app.get("/api/applications", dependencies=[Depends(require_key)])
def list_applications(db: Db, status: Status | None = None, due: bool = False) -> list[ApplicationSummary]:
    query = applications.listed(status=status, due_on=applications.today() if due else None)
    return [ApplicationSummary(**as_summary(a)) for a in db.scalars(query)]


@app.get("/api/applications/{application_id}", dependencies=[Depends(require_key)])
def get_application(application_id: int, db: Db) -> ApplicationDetail:
    found = db.get(Application, application_id) if 0 < application_id < 2**31 else None
    if found is None:
        raise HTTPException(404, "Application not found")
    return ApplicationDetail(**as_summary(found), send_to=found.send_to, copy_to=found.copy_to, subject=found.subject, email=found.email,
                             cover_letter=found.cover_letter,
                             history=[Event(kind=e.kind, note=e.note, at=e.at) for e in found.events])


@app.get("/api/matches", dependencies=[Depends(require_key)])
def list_matches(db: Db, profile: Annotated[Profile, Depends(get_profile)],
                 role: Role | None = None,
                 reach: Annotated[list[Reach] | None, Query()] = None,
                 min_score: Annotated[int, Query(ge=0, le=100)] = 0,
                 limit: Annotated[int, Query(ge=1, le=100)] = 25,
                 offset: Annotated[int, Query(ge=0, le=100_000)] = 0) -> MatchPage:
    """Best fit first. Scores are worked out here, so they always follow the latest profile."""
    jobs = db.scalars(open_jobs(utcnow(), roles=[role] if role else profile.wants, reach=reach))
    ranked = [(job, match) for job, match in rank(jobs, profile) if match.score >= min_score]
    return MatchPage(total=len(ranked), jobs=[ScoredJob(**as_dict(job), match=match)
                                              for job, match in ranked[offset:offset + limit]])


@app.get("/api/sources", dependencies=[Depends(require_key)])
def list_sources(db: Db):
    states = {s.source: s for s in db.scalars(select(SourceState))}
    out = []
    for s in SOURCES.values():
        state = states.get(s.name)
        out.append({
            "source": s.name, "credit": s.credit, "homepage": s.homepage,
            "hours_between_visits": s.min_interval.total_seconds() / 3600,
            "last_visit": state and state.last_started_at,
            "last_success": state and state.last_success_at,
            "last_error": state.last_error if state else "",
            "last_received": state.last_received if state else 0,
            "last_unreadable": state.last_malformed if state else 0,
        })
    return out
