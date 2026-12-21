import os
import secrets
from datetime import datetime, timedelta
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func, or_, select, text
from sqlalchemy.orm import Session, selectinload

from .db import get_engine, utcnow
from .models import Job, SourceState
from .sources import SOURCES

app = FastAPI(title="rolematch", docs_url=None, redoc_url=None, openapi_url=None)

Role = Literal["backend_engineer", "ai_engineer", "data_analyst", "business_analyst", "project_manager"]
Reach = Literal["nigeria", "open", "check", "closed", "relocation"]
STALE_AFTER = timedelta(days=45)  # for adverts that give no closing date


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


def as_dict(job):
    data = {c.name: getattr(job, c.name) for c in Job.__table__.columns}
    data["links"] = [{"source": l.source, "credit": SOURCES[l.source].credit, "url": l.url}
                     for l in job.listings]
    return data


def still_open(now):
    return or_(Job.expires_at > now,
               Job.expires_at.is_(None) & (func.coalesce(Job.posted_at, Job.first_seen_at) > now - STALE_AFTER))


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
    filters = [] if include_expired else [still_open(utcnow())]
    if role:
        filters.append(Job.role == role)
    # Jobs that shut Nigeria out appear only when asked for by name.
    filters.append(Job.reach.in_(reach) if reach else Job.reach != "closed")
    if q.strip():
        filters.append(or_(Job.title.icontains(q.strip(), autoescape=True),
                           Job.company.icontains(q.strip(), autoescape=True)))
    total = db.scalar(select(func.count()).select_from(Job).where(*filters))
    jobs = db.scalars(
        select(Job).where(*filters).options(selectinload(Job.listings))
        .order_by(func.coalesce(Job.posted_at, Job.first_seen_at).desc(), Job.id.desc())
        .limit(limit).offset(offset)
    )
    return JobPage(total=total, jobs=[JobSummary(**as_dict(j)) for j in jobs])


@app.get("/api/jobs/{job_id}", dependencies=[Depends(require_key)])
def get_job(job_id: int, db: Db) -> JobDetail:
    job = db.get(Job, job_id) if 0 < job_id < 2**31 else None
    if job is None:
        raise HTTPException(404, "Job not found")
    return JobDetail(**as_dict(job))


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
