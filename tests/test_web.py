import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import auth
from app.collect import collect_one
from app.db import get_session, utcnow
from app.draft import FIELDS
from app.main import app
from app.models import Job
from app.roles import ROLES
from app.web import ROLE_NAMES, ago, last_day
from tests.test_collect import raw, source

KEY = "test-key"


@pytest.fixture
def add(engine):
    def run(*jobs, **options):
        with Session(engine) as session:
            collect_one(session, source(*jobs, **options), None, utcnow())
    return run


@pytest.fixture
def visitor(engine, monkeypatch):
    monkeypatch.setenv("ROLEMATCH_API_KEY", KEY)
    monkeypatch.setenv("ROLEMATCH_PROFILE", "profile.example.toml")

    def sessions():
        with Session(engine) as session:
            yield session
    app.dependency_overrides[get_session] = sessions
    yield TestClient(app, base_url="http://localhost", follow_redirects=False)
    app.dependency_overrides.clear()


@pytest.fixture
def web(visitor):
    assert visitor.post("/login", data={"key": KEY}).headers["location"] == "/"
    return visitor


def listed(response):
    assert response.status_code == 200, response.text
    return re.findall(r'<h3><a href="/jobs/\d+">(.*?)</a>', response.text)


def some_jobs(now):
    return (raw("1", description="Python, FastAPI, Docker and Git. 2 years of experience", expires_at=now + timedelta(5)),
            raw("2", title="Data Analyst", reach="open", location="Worldwide", posted_at=now, expires_at=None),
            raw("3", title="Project Manager", posted_at=now, expires_at=None),
            raw("4", title="AI Engineer", reach="closed", location="USA", posted_at=now, expires_at=None))


# Signing in

@pytest.mark.parametrize("path", ["/", "/jobs/1", "/?role=ai_engineer"])
def test_pages_send_a_stranger_to_sign_in(visitor, path):
    response = visitor.get(path)
    assert (response.status_code, response.headers["location"]) == (303, "/login")


def test_the_cookie_is_locked_down_and_never_holds_the_key(visitor):
    cookie = visitor.post("/login", data={"key": KEY}).headers["set-cookie"]
    assert KEY not in cookie and "HttpOnly" in cookie and "SameSite=lax" in cookie
    assert "Secure" not in cookie  # this computer has no HTTPS
    away = TestClient(app, base_url="http://jobs.example.com", follow_redirects=False)
    assert "Secure" in away.post("/login", data={"key": KEY}).headers["set-cookie"]


@pytest.mark.parametrize("key", ["", "wrong", "é", "test-key-and-more"])
def test_a_wrong_key_opens_nothing(visitor, key):
    response = visitor.post("/login", data={"key": key})
    assert response.status_code == 401 and "not right" in response.text
    assert "set-cookie" not in response.headers


def test_signing_out(web):
    assert web.get("/").status_code == 200
    assert web.get("/login").headers["location"] == "/"
    assert web.post("/logout").headers["location"] == "/login"
    assert web.get("/").status_code == 303


def test_sessions_end_and_cannot_be_forged(monkeypatch):
    monkeypatch.setenv("ROLEMATCH_API_KEY", KEY)
    token = auth.new_session(now=1000)
    end, signature = token.split(".")
    assert auth.session_is_valid(token, now=1001)
    assert not auth.session_is_valid(token, now=1000 + auth.SESSION_SECONDS)
    for forged in (None, "", ".", KEY, f"{int(end) + 9}.{signature}", f"{end}.{'0' * 64}", f"{end}.é"):
        assert not auth.session_is_valid(forged, now=1001)
    monkeypatch.setenv("ROLEMATCH_API_KEY", "another-key")
    assert not auth.session_is_valid(token, now=1001)


def test_no_key_set_means_nobody_gets_in(web, monkeypatch):
    monkeypatch.delenv("ROLEMATCH_API_KEY")
    assert web.get("/").status_code == web.get("/login").status_code == 503
    assert web.post("/login", data={"key": ""}).status_code == 503


def test_the_browser_session_does_not_open_the_api(web):
    assert web.get("/api/jobs").status_code == 401


# The list

def test_best_fit_first_and_filters(web, add):
    add(*some_jobs(utcnow()))
    page = web.get("/")
    assert listed(page) == ["Backend Engineer", "Data Analyst"]
    assert "2 jobs, best fit first" in page.text and "From jobicy" in page.text.replace("Jobicy", "jobicy")
    assert listed(web.get("/?role=data_analyst")) == ["Data Analyst"]
    assert listed(web.get("/?reach=closed&role=any")) == ["AI Engineer"]
    assert listed(web.get("/?q=analyst")) == ["Data Analyst"]
    assert listed(web.get("/?min_score=70")) == ["Backend Engineer"]
    assert "No open job fits" in web.get("/?q=nothing-like-this").text


def test_only_the_roles_on_the_list_until_others_are_asked_for(web, add):
    add(*some_jobs(utcnow()), raw("5", title="Frontend Developer", description="React, HTML and CSS"))
    page = web.get("/")
    assert listed(page) == ["Backend Engineer", "Data Analyst"]
    others = re.search(r'<a href="([^"]+)">2 more in other roles</a>', page.text)[1].replace("&amp;", "&")
    everything = web.get(others)
    assert set(listed(everything)) == {"Backend Engineer", "Data Analyst", "Project Manager", "Frontend Developer"}
    assert "more in other roles" not in everything.text
    assert listed(web.get("/?role=frontend_engineer")) == ["Frontend Developer"]
    assert "Your roles</option>" in page.text and '<optgroup label="Not on your list">' in page.text


def test_skills_to_learn_come_only_from_the_roles_on_the_list(web, add):
    add(raw("1", description="Python and Kafka"), raw("2", company="B", description="Python and Kafka"),
        *(raw(str(n), title="Frontend Developer", company=f"F{n}", description="React and Figma") for n in (3, 4)))
    asked = web.get("/").text.split("Asked for most, not on your list")[1]
    assert "Kafka" in asked and "Figma" not in asked


def test_a_search_that_only_other_roles_answer_says_so(web, add):
    add(raw(), raw("5", title="Frontend Developer", description="React"))
    page = web.get("/?q=frontend")
    assert listed(page) == [] and "No open job in your roles fits these filters" in page.text
    link = re.search(r'<a href="([^"]+)">Show 1 in other roles</a>', page.text)[1].replace("&amp;", "&")
    assert listed(web.get(link)) == ["Frontend Developer"]
    # Nothing else can reach 90, so there is nothing to offer.
    assert "other roles" not in web.get("/?q=frontend&min_score=90").text


def test_two_people_see_their_own_jobs_from_the_same_code(web, add, monkeypatch, tmp_path):
    add(raw("1", description="Python and Git"),
        raw("2", title="Frontend Developer", description="React, Next.js, Tailwind CSS, HTML and CSS. 3 years of experience"))
    mine = tmp_path / "profile.toml"
    mine.write_text('degree = "bachelor"\n[[roles]]\nname = "frontend_engineer"\nyears = 4\n[skills]\n'
                    '"Next.js" = "strong"\n"Tailwind CSS" = "strong"\nHTML = "strong"\n')
    assert listed(web.get("/")) == ["Backend Engineer"]
    monkeypatch.setenv("ROLEMATCH_PROFILE", str(mine))
    page = web.get("/")
    assert listed(page) == ["Frontend Developer"] and "Full marks" in page.text and "Front end developer" in page.text


def test_without_a_profile_every_role_is_listed(web, add, monkeypatch, tmp_path):
    monkeypatch.setenv("ROLEMATCH_PROFILE", str(tmp_path / "none.toml"))
    add(*some_jobs(utcnow()))
    page = web.get("/")
    assert len(listed(page)) == 3 and "All roles</option>" in page.text and "optgroup" not in page.text


def test_every_role_has_a_name_everywhere():
    assert set(ROLES) == set(ROLE_NAMES) == set(FIELDS)
    example = Path("profile.example.toml").read_text(encoding="utf-8")
    assert all(name in example for name in ROLES)


@pytest.mark.parametrize("query", ["role=pilot", "reach=moon", "min_score=abc", "min_score=-5", "min_score=²",
                                   "page_number=0", "page_number=99999999999", "role=&reach=&q=&min_score="])
def test_nonsense_filters_are_ignored(web, add, query):
    add(raw())
    assert listed(web.get(f"/?{query}")) == ["Backend Engineer"]


def test_pages_keep_the_filters(web, add):
    add(*(raw(str(n), title=f"Backend Engineer {n}", company=f"Example {n}") for n in range(45)))
    first = web.get("/?q=backend")
    assert len(listed(first)) == 20 and "Page 1 of 3" in first.text and "Previous" not in first.text
    following = re.search(r'href="([^"]+)" rel="next"', first.text)[1].replace("&amp;", "&")
    second = web.get(following)
    assert "Page 2 of 3" in second.text and 'value="backend"' in second.text
    last = web.get("/?q=backend&page_number=3")
    assert len(listed(last)) == 5 and 'rel="next"' not in last.text
    seen = listed(first) + listed(second) + listed(last)
    assert len(set(seen)) == 45


def test_an_empty_database_says_what_to_do(web):
    page = web.get("/").text
    assert "takes a few minutes" in page and page.count("not read yet") == 3


def test_a_site_that_failed_is_shown(web, add):
    from app.sources.base import SourceError
    add(error=SourceError("answered with status 500"))
    assert "answered with status 500" in web.get("/").text


def test_without_a_profile_jobs_still_show(web, add, monkeypatch, tmp_path):
    add(raw())
    monkeypatch.setenv("ROLEMATCH_PROFILE", str(tmp_path / "none.toml"))
    page = web.get("/?min_score=80")
    assert listed(page) == ["Backend Engineer"] and "profile.example.toml" in page.text
    assert "This job is not scored" in web.get(re.search(r"/jobs/\d+", page.text)[0]).text


# One job

def test_a_job_page_explains_its_score(web, add, engine):
    add(raw(description="Python, PostgreSQL, SQL and Kafka. 5 years of experience", salary="Good pay"))
    with Session(engine) as session:
        number = session.scalar(select(Job.id))
    page = web.get(f"/jobs/{number}").text
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", page))
    api = web.get(f"/api/jobs/{number}/match", headers={"Authorization": f"Bearer {KEY}"}).json()
    assert f"{api['score']} out of 100" in text
    for part in api["parts"]:
        assert f"{part['points']} of {part['out_of']}" in text and part["reason"] in text
    assert "shown by PostgreSQL" in text and "Kafka" in text and "Good pay" in text
    assert 'href="https://jobicy.com/jobs/1"' in page


def test_a_closed_job_says_so(web, add, engine):
    add(raw(expires_at=utcnow() - timedelta(days=2)))
    with Session(engine) as session:
        number = session.scalar(select(Job.id))
    assert "no longer accepts applications" in web.get(f"/jobs/{number}").text


@pytest.mark.parametrize("number", ["999999", "0", "99999999999999999999"])
def test_a_missing_job(web, number):
    response = web.get(f"/jobs/{number}")
    assert response.status_code == 404 and "Job not found" in response.text


# Adverts are untrusted

def test_adverts_cannot_put_code_in_a_page(web, add, engine):
    attack = '"><script>alert(1)</script>'
    add(raw(title="Backend Engineer " + attack, company=attack, location=attack, reach_reason=attack,
            description=attack, salary=attack))
    with Session(engine) as session:
        number = session.scalar(select(Job.id))
    for page in (web.get("/"), web.get(f"/jobs/{number}"), web.get("/", params={"q": attack})):
        assert page.status_code == 200 and "<script" not in page.text
        assert "default-src 'none'" in page.headers["content-security-policy"]
        assert page.headers["cache-control"] == "no-store"


def test_dates_in_words():
    now = datetime(2026, 12, 23, 12, tzinfo=timezone.utc)
    assert last_day(datetime(2027, 1, 1, tzinfo=timezone.utc)) == "31 Dec 2026"
    assert [ago(now - timedelta(minutes=m), now) for m in (0, 1, 59, 60, 1440 * 3)] == [
        "just now", "1 minute ago", "59 minutes ago", "1 hour ago", "3 days ago"]


def test_requirements_that_are_not_recognised_are_shown_safely(web, add):
    advert = "Requirements\nPython, Git, FastAPI and Docker\n3 years of experience\nSAP, Salesforce and HubSpot<b>X</b>"
    add(raw(description=advert))
    page = web.get("/").text
    one = web.get(re.search(r"/jobs/\d+", page)[0]).text
    assert "SAP, Salesforce, HubSpot" in page and "not recognised" in page
    assert "<li>Salesforce</li>" in one and "not known to rolematch" in one and "Low certainty" in one
    assert "<b>X</b>" not in page + one


def test_data_scientist_jobs_have_their_own_filter(web, add):
    add(raw("1", title="Data Scientist"), raw("2", title="AI Engineer"))
    assert listed(web.get("/?role=data_scientist")) == ["Data Scientist"]
    assert listed(web.get("/?role=ai_engineer")) == ["AI Engineer"]
