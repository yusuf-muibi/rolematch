from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.collect import collect_one
from app.db import get_session, utcnow
from app.main import app
from tests.test_collect import raw, source


@pytest.fixture
def api(engine, monkeypatch):
    monkeypatch.setenv("ROLEMATCH_API_KEY", "test-key")

    def sessions():
        with Session(engine) as session:
            yield session
    app.dependency_overrides[get_session] = sessions
    now = utcnow()
    with Session(engine) as session:
        collect_one(session, source(
            raw("1", expires_at=now + timedelta(days=5), posted_at=now),
            raw("2", title="Data Analyst", reach="open", location="Worldwide", expires_at=None,
                posted_at=now - timedelta(days=1)),
            raw("3", title="AI Engineer", expires_at=now - timedelta(days=1)),
            raw("5", title="AI Engineer", reach="closed", location="USA"),
            raw("4", title="100% Backend Developer", expires_at=None, posted_at=now - timedelta(days=90)),
        ), None, now)
    yield TestClient(app, headers={"Authorization": "Bearer test-key"})
    app.dependency_overrides.clear()


def titles(response):
    assert response.status_code == 200, response.text
    return [j["title"] for j in response.json()["jobs"]]


def test_newest_open_jobs_first(api):
    assert titles(api.get("/api/jobs")) == ["Backend Engineer", "Data Analyst"]
    assert api.get("/api/jobs?include_expired=true").json()["total"] == 4
    assert titles(api.get("/api/jobs?reach=closed")) == ["AI Engineer"]


def test_filters(api):
    assert titles(api.get("/api/jobs?role=data_analyst")) == ["Data Analyst"]
    assert titles(api.get("/api/jobs?reach=open&reach=check")) == ["Data Analyst"]
    assert titles(api.get("/api/jobs?q=example&limit=1&offset=1")) == ["Data Analyst"]
    assert titles(api.get("/api/jobs?q=%25&include_expired=true")) == ["100% Backend Developer"]
    assert api.get("/api/jobs?role=pilot").status_code == 422


def test_every_job_credits_its_source(api):
    job = api.get("/api/jobs").json()["jobs"][0]
    assert job["links"] == [{"source": "jobicy", "credit": "Jobicy", "url": "https://jobicy.com/jobs/1"}]
    assert api.get(f"/api/jobs/{job['id']}").json()["description"] == "Build APIs"
    assert api.get("/api/jobs/999999").status_code == 404
    assert api.get("/api/jobs/99999999999999").status_code == 404


@pytest.mark.parametrize("path", ["/api/jobs", "/api/jobs/1", "/api/jobs/1/match", "/api/jobs/1/draft", "/api/matches", "/api/sources"])
def test_everything_private_needs_the_key(api, monkeypatch, path):
    for header in ("", "Bearer wrong", "Bearer ", "Bearer é"):
        assert api.get(path, headers={"Authorization": header.encode()}).status_code == 401
    monkeypatch.delenv("ROLEMATCH_API_KEY")
    assert api.get(path).status_code == 503


def test_health_and_sources(api):
    assert api.get("/health", headers={"Authorization": ""}).json() == {"status": "ok"}
    states = {s["source"]: s for s in api.get("/api/sources").json()}
    assert states["jobicy"]["last_received"] == 5
    assert states["remotive"]["last_visit"] is None


def test_matches_best_first(api, monkeypatch):
    monkeypatch.setenv("ROLEMATCH_PROFILE", "profile.example.toml")
    page = api.get("/api/matches").json()
    assert [j["title"] for j in page["jobs"]] == ["Backend Engineer", "Data Analyst"]
    best = page["jobs"][0]
    assert best["match"]["score"] == sum(p["points"] for p in best["match"]["parts"])
    assert best["links"][0]["credit"] == "Jobicy"
    assert api.get(f"/api/jobs/{best['id']}/match").json() == best["match"]
    assert api.get("/api/jobs/999999/match").status_code == 404

    assert api.get(f"/api/matches?min_score={best['match']['score']}").json()["total"] == 1
    second = api.get("/api/matches?limit=1&offset=1").json()
    assert second["total"] == 2 and titles_of(second) == ["Data Analyst"]
    assert api.get("/api/matches?reach=closed").json()["total"] == 0  # that role is not on this person's list
    closed = api.get("/api/matches?reach=closed&role=ai_engineer").json()["jobs"]
    assert [j["match"]["score"] <= 20 for j in closed] == [True]


def titles_of(page):
    return [j["title"] for j in page["jobs"]]


def test_matches_without_a_profile_say_what_to_do(api, monkeypatch, tmp_path):
    monkeypatch.setenv("ROLEMATCH_PROFILE", str(tmp_path / "none.toml"))
    response = api.get("/api/matches")
    assert response.status_code == 503 and "profile.example.toml" in response.json()["detail"]
    assert api.get("/api/jobs").status_code == 200
