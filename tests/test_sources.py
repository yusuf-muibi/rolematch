import json

import httpx
import pytest

from app.sources import jobicy, myjobmag, remotive
from app.sources.base import SourceError


def feed(*items, head='<?xml version="1.0" encoding="iso-8859-1"?>'):
    return (head + '<rss version="2.0"><channel>' + "".join(items) + "</channel></rss>").encode()


def advert(**changes):
    tags = {"id": "101", "link": "https://www.myjobmag.com/a_fields.php?id=101",
            "position": "Backend Engineer", "company": "Example Foods Ltd", "experience": "3 - 5 years",
            "description": "Build APIs &amp; services", "working_hours": "Full Time", "salary": "",
            "location": "Lagos", "region": "Lagos", "pubDate": "Mon, 21 Dec 2026 12:03:08",
            "expiryDate": "Tue, 19 Jan 2027 00:00:00", **changes}
    return "<item>" + "".join(f"<{k}><![CDATA[ {v} ]]></{k}>" for k, v in tags.items()) + "</item>"


def client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_myjobmag_reads_an_advert():
    job = myjobmag.parse(feed(advert())).jobs[0]
    assert (job.title, job.company, job.reach) == ("Backend Engineer", "Example Foods Ltd", "nigeria")
    assert job.description == "Build APIs & services"
    assert job.years == (3, 5)
    # Lagos time, and the closing day itself still counts.
    assert job.posted_at.isoformat() == "2026-12-21T12:03:08+01:00"
    assert job.expires_at.isoformat() == "2027-01-20T00:00:00+01:00"


def test_myjobmag_reads_naira_sign_despite_wrong_label():
    assert "₦" in myjobmag.parse(feed(advert(salary="₦300,000"))).jobs[0].salary


def test_one_broken_advert_does_not_lose_the_rest():
    batch = myjobmag.parse(feed(advert(), advert(id="", company="X"), advert(pubDate="soon")))
    assert (len(batch.jobs), batch.malformed) == (1, 2)


def test_links_to_other_sites_are_refused():
    batch = myjobmag.parse(feed(advert(), advert(link="https://myjobmag.com.evil.example/x"),
                                advert(link="javascript:alert(1)")))
    assert (len(batch.jobs), batch.malformed) == (1, 2)


@pytest.mark.parametrize("body", [
    b"<html>Down for maintenance", feed(),
    feed(advert(pubDate="soon")),
    b'<!DOCTYPE x [<!ENTITY a "aaaa">]><rss><channel><item>&a;</item></channel></rss>',
])
def test_unusable_feed_is_an_error_not_an_empty_day(body):
    with pytest.raises(SourceError):
        myjobmag.parse(body)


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
    assert asked == [{"count": "100"}, {"count": "100", "cursor": "abc"}]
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
