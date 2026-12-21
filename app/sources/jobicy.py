"""Jobicy's public API. Rules: https://jobicy.com/jobs-rss-feed

Credit Jobicy, keep its links, and hide closed jobs."""
import json
import time
from datetime import datetime, timedelta

from ..reach import remote_reach
from ..text import one_line, plain
from .base import Batch, RawJob, Source, SourceError, get, on_site, parse_each, required

URL = "https://jobicy.com/api/jobs"
PLACES = "anywhere,emea"  # The only places Jobicy lists that can include Nigeria.
MAX_PAGES = 5
PAUSE = 2.0


def when(value):
    return datetime.fromisoformat(value) if value else None


def salary(item):
    low, high = item.get("salaryMin"), item.get("salaryMax")
    if not low and not high:
        return ""
    amounts = " to ".join(f"{int(n):,}" for n in (low, high) if n)
    return one_line(f"{item.get('salaryCurrency') or ''} {amounts} {item.get('salaryPeriod') or ''}", 200)


def parse_item(item):
    location = one_line(item.get("jobGeo"), 500)
    description = plain(item.get("jobDescription"))
    reach, reason = remote_reach(location, description)
    return RawJob(
        external_id=str(required(item["id"], "id")),
        url=on_site(item["url"], "jobicy.com"),
        title=required(one_line(item["jobTitle"], 300), "title"),
        company=required(one_line(item["companyName"], 200), "company"),
        location=location, reach=reach, reach_reason=reason, description=description,
        posted_at=when(item.get("pubDate")), expires_at=when(item.get("expiryDate")),
        salary=salary(item),
    )


def load(body):
    try:
        data = json.loads(body)
        jobs = data["jobs"]
        if not isinstance(jobs, list):
            raise TypeError
    except (ValueError, KeyError, TypeError) as error:
        raise SourceError("sent an answer that could not be read") from error
    return data, jobs


def fetch(client, known=None, sleep=time.sleep):
    total, cursor = Batch(), None
    for page in range(MAX_PAGES):
        if page:
            sleep(PAUSE)
        params = {"count": 100, "geo": PLACES, **({"cursor": cursor} if cursor else {})}
        data, jobs = load(get(client, URL, **params))
        batch = parse_each(jobs, parse_item)
        total.jobs += batch.jobs
        total.malformed += batch.malformed
        cursor = data.get("nextCursor")
        if not cursor or not data.get("hasMore"):
            break
    return total


SOURCE = Source("jobicy", "Jobicy", "https://jobicy.com", timedelta(hours=1), fetch)
