import os
import secrets
from datetime import datetime
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from .db import get_engine, utcnow
from .match import Match, rank, score
from .models import Job, SourceState
from .profile import Profile, ProfileError, load_profile
from .queries import job_filters, open_jobs
from .sources import SOURCES

app = FastAPI(title="rolematch", docs_url=None, redoc_url=None, openapi_url=None)

Role = Literal["backend_engineer", "ai_engineer", "data_analyst", "business_analyst", "project_manager"]
Reach = Literal["nigeria", "open", "check", "closed", "relocation"]


def require_key(authorization: Annotated[str, Header()] = ""):
    expected = os.environ.get("ROLEMATCH_API_KEY", "")
    if not expected:
        raise HTTPException(503, "The API key is not configured")
    if not secrets.compare_digest(authorization.encode(), f"Bearer {expected}".encode()):
        raise HTTPException(401, "Invalid or missing API key", {"WWW-Authenticate": "Bearer"})


def get_session():
    with Session(get_engine()) as session:
        yield session


Db = Annotated[Session, Depends(get_session)]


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
    filters = dict(role=role, reach=reach, q=q, include_expired=include_expired)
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


@app.get("/api/matches", dependencies=[Depends(require_key)])
def list_matches(db: Db, profile: Annotated[Profile, Depends(get_profile)],
                 role: Role | None = None,
                 reach: Annotated[list[Reach] | None, Query()] = None,
                 min_score: Annotated[int, Query(ge=0, le=100)] = 0,
                 limit: Annotated[int, Query(ge=1, le=100)] = 25,
                 offset: Annotated[int, Query(ge=0, le=100_000)] = 0) -> MatchPage:
    """Best fit first. Scores are worked out here, so they always follow the latest profile."""
    ranked = [(job, match) for job, match in rank(db.scalars(open_jobs(utcnow(), role=role, reach=reach)), profile)
              if match.score >= min_score]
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
