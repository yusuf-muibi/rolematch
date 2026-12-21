import json

import httpx
import pytest

from app.sources import jobicy, myjobmag, remotive
from app.sources.base import SourceError


def field_page(*adverts):
    cards = "".join(f'<li><h2><a href="{href}">{title}</a></h2></li>' for href, title in adverts)
    return f"<html><h1>Jobs</h1><ul>{cards}</ul><a href='/job/not-a-card'>Other</a></html>"


def advert_page(details=None, **changes):
    posting = {"@context": "https://schema.org", "@type": "JobPosting",
               "title": "Backend Engineer at Example Foods Ltd",
               "hiringOrganization": {"@type": "Organization", "name": "Example Foods Ltd"},
               "description": "&lt;p&gt;Build APIs &amp;amp; services&lt;/p&gt;",
               "datePosted": "2026-12-21", "validThrough": "2027-01-19", **changes}
    details = details or {"Job Type": "Full Time", "Experience": "3 - 5 years", "Location": "Lagos",
                          "Salary Range": "₦300,000 - ₦400,000"}
    rows = "".join(f"<li><span>{k}</span> <span>{v}</span></li>" for k, v in details.items())
    return (f'<script type="application/ld+json">{json.dumps(posting)}</script>'
            f'<ul class="job-key-info">{rows}</ul>')


def myjobmag_site(adverts, pages, asked):
    def handler(request):
        asked.append(request.url.raw_path.decode())
        if request.url.path.startswith("/jobs-by-field/"):
            return httpx.Response(200, text=field_page(*adverts))
        answer = pages.get(request.url.path.removeprefix("/job/"), 404)
        return httpx.Response(answer) if isinstance(answer, int) else httpx.Response(200, text=answer)
    return client(handler)


def client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_myjobmag_reads_an_advert():
    job = myjobmag.parse_advert(advert_page(), "backend-engineer-example")
    assert (job.title, job.company, job.reach) == ("Backend Engineer", "Example Foods Ltd", "nigeria")
    assert job.description == "Build APIs & services"
    assert (job.years, job.salary) == ((3, 5), "₦300,000 - ₦400,000")
    assert job.url == "https://www.myjobmag.com/job/backend-engineer-example"
    # Lagos time, and the closing day itself still counts.
    assert job.expires_at.isoformat() == "2027-01-20T00:00:00+01:00"


def test_myjobmag_opens_only_new_adverts_in_wanted_roles():
    asked, slept = [], []
    adverts = [("/job/backend-engineer-a", "Backend Engineer at A"), ("/job/data-analyst-b", "Data Analyst at B"),
               ("/job/driver-c", "Driver at C"), ("/job/ai-engineer-d?ref=1", "AI Engineer at D"),
               ("/apply-now/12", "Backend Engineer at E"), ("https://evil.example/x", "Backend Engineer at F")]
    site = myjobmag_site(adverts, {"backend-engineer-a": advert_page(), "ai-engineer-d": advert_page()}, asked)
    batch = myjobmag.fetch(site, lambda ids: {"data-analyst-b"} & set(ids), sleep=slept.append)
    assert asked == [f"/jobs-by-field/{f}" for f in myjobmag.FIELDS] + ["/job/backend-engineer-a", "/job/ai-engineer-d"]
    assert slept == [myjobmag.PAUSE] * 4
    assert (batch.other_roles, batch.still_listed) == (1, {"data-analyst-b"})


def fetch_two(first, second):
    adverts = [("/job/data-analyst-a", "Data Analyst at A"), ("/job/data-analyst-b", "Data Analyst at B")]
    site = myjobmag_site(adverts, {"data-analyst-a": first, "data-analyst-b": second}, [])
    return myjobmag.fetch(site, lambda ids: set(), sleep=lambda s: None)


@pytest.mark.parametrize("broken", [404, "<html>no data</html>", advert_page(title=""), advert_page(hiringOrganization=None)])
def test_one_broken_advert_does_not_lose_the_rest(broken):
    batch = fetch_two(advert_page(), broken)
    assert (len(batch.jobs), batch.malformed) == (1, 1)


@pytest.mark.parametrize("first, second", [(advert_page(), 429), (advert_page(), 403), ("<html>", "<html>")])
def test_myjobmag_stops_when_refused_or_changed(first, second):
    with pytest.raises(SourceError):
        fetch_two(first, second)


def test_an_empty_field_page_is_an_error_not_an_empty_day():
    with pytest.raises(SourceError):
        myjobmag.fetch(myjobmag_site([], {}, []), lambda ids: set(), sleep=lambda s: None)


def jobicy_job(number, **changes):
    return {"id": number, "url": f"https://jobicy.com/jobs/{number}-x", "jobTitle": "Data Analyst",
            "companyName": "Example Inc", "jobGeo": "Anywhere", "jobDescription": "<p>SQL</p>",
            "pubDate": "2026-12-21T10:50:21+00:00", "expiryDate": "2027-01-20T23:59:59+00:00",
            "salaryMin": 1000, "salaryMax": 2000, "salaryCurrency": "USD", "salaryPeriod": "monthly", **changes}


def test_jobicy_follows_pages():
    asked, slept = [], []

    def handler(request):
        asked.append(dict(request.url.params))
        first = "cursor" not in request.url.params
        return httpx.Response(200, json={"jobs": [jobicy_job(1 if first else 2)],
                                         "hasMore": first, "nextCursor": "abc" if first else None})

    batch = jobicy.fetch(client(handler), sleep=slept.append)
    assert [j.external_id for j in batch.jobs] == ["1", "2"]
    assert asked == [{"count": "100", "geo": "anywhere,emea"},
                     {"count": "100", "geo": "anywhere,emea", "cursor": "abc"}]
    assert slept == [jobicy.PAUSE]
    assert batch.jobs[0].salary == "USD 1,000 to 2,000 monthly"


def test_jobicy_stops_at_the_page_limit():
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(200, json={"jobs": [jobicy_job(1)], "hasMore": True, "nextCursor": "again"})

    jobicy.fetch(client(handler), sleep=lambda s: None)
    assert len(calls) == jobicy.MAX_PAGES


def test_remotive_reads_a_job():
    body = {"jobs": [{"id": 9, "url": "https://remotive.com/remote-jobs/x-9", "title": "AI Engineer",
                      "company_name": "Example", "candidate_required_location": "Worldwide", "salary": "",
                      "publication_date": "2026-12-18T17:17:18", "description": "<p>Hi</p>"}]}
    job = remotive.fetch(client(lambda r: httpx.Response(200, json=body))).jobs[0]
    assert (job.reach, job.posted_at.isoformat()) == ("open", "2026-12-18T17:17:18+00:00")


@pytest.mark.parametrize("response", [
    httpx.Response(429), httpx.Response(200, text="<html>"), httpx.Response(200, text=json.dumps({"jobs": None})),
])
def test_bad_answers_become_named_errors(response):
    with pytest.raises(SourceError):
        remotive.fetch(client(lambda r: response))
