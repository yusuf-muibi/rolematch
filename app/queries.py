"""Which stored jobs are worth showing. Shared by the API and the command line."""
from datetime import timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.orm import selectinload

from .models import Job

STALE_AFTER = timedelta(days=45)  # for adverts that give no closing date


def job_filters(now, roles=None, reach=None, q="", include_expired=False):
    filters = [] if include_expired else [or_(
        Job.expires_at > now,
        Job.expires_at.is_(None) & (func.coalesce(Job.posted_at, Job.first_seen_at) > now - STALE_AFTER))]
    if roles:
        filters.append(Job.role.in_(roles))
    # Jobs that shut Nigeria out appear only when asked for by name.
    filters.append(Job.reach.in_(reach) if reach else Job.reach != "closed")
    if q.strip():
        filters.append(or_(Job.title.icontains(q.strip(), autoescape=True),
                           Job.company.icontains(q.strip(), autoescape=True)))
    return filters


def open_jobs(now, **filters):
    """Newest first."""
    return (select(Job).where(*job_filters(now, **filters)).options(selectinload(Job.listings))
            .order_by(func.coalesce(Job.posted_at, Job.first_seen_at).desc(), Job.id.desc()))
