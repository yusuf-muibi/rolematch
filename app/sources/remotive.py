"""Remotive's public API, at most four reads a day.

Credit Remotive, keep its links, never pass its jobs to other job sites,
and never use them to collect signups."""
from datetime import datetime, timedelta, timezone

from ..reach import remote_reach
from ..text import one_line, plain
from .base import RawJob, Source, get, on_site, parse_each, required
from .jobicy import load

URL = "https://remotive.com/api/remote-jobs"


def when(value):
    if not value:
        return None
    parsed = datetime.fromisoformat(value)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def parse_item(item):
    location = one_line(item.get("candidate_required_location"), 500)
    description = plain(item.get("description"))
    reach, reason = remote_reach(location, description)
    return RawJob(
        external_id=str(required(item["id"], "id")),
        url=on_site(item["url"], "remotive.com"),
        title=required(one_line(item["title"], 300), "title"),
        company=required(one_line(item["company_name"], 200), "company"),
        location=location, reach=reach, reach_reason=reason, description=description,
        posted_at=when(item.get("publication_date")), salary=one_line(item.get("salary"), 200),
    )


def fetch(client, known=None):
    _, jobs = load(get(client, URL))
    return parse_each(jobs, parse_item)


SOURCE = Source("remotive", "Remotive", "https://remotive.com", timedelta(hours=6), fetch)
