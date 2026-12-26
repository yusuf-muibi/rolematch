"""The page where people describe themselves, in place of editing files."""
import os
import re
from pathlib import Path

import pytest

from app.cv import load_cv
from app.profile import load_profile
from tests.test_web import add, raw, visitor, web  # noqa: F401

PROFILE = """degree = "bachelor"
[[roles]]
name = "backend_engineer"
years = 3.5
[skills]
Python = "strong"
"""
FACTS = """name = "Bola Test"
[[work]]
title = "Engineer"
company = "Example"
[[work.facts]]
did = "Built an API in Python"
"""


@pytest.fixture
def mine(web, monkeypatch, tmp_path):  # noqa: F811
    folder = tmp_path / "private"  # does not exist yet, as on a new server
    monkeypatch.setenv("ROLEMATCH_PROFILE", str(folder / "profile.toml"))
    monkeypatch.setenv("ROLEMATCH_CV", str(folder / "cv.toml"))
    return folder


def test_it_is_private(visitor):  # noqa: F811
    assert visitor.get("/profile").headers["location"] == "/login"
    assert visitor.post("/profile/profile", data={"text": PROFILE}).headers["location"] == "/login"


def test_from_nothing_to_scores_and_drafts(web, add, mine):  # noqa: F811
    add(raw(description="Python and Git. 3 years of experience"))
    start = web.get("/").text
    assert "Jobs are not scored" in start and 'href="/profile">Add your details' in start
    first = web.get("/profile").text
    assert "There is no CV profile yet. Write one." in first and "Ada Example" in first  # the example shows the form
    assert "frontend_engineer" in first and "Tailwind CSS" in first  # names to choose from

    sent = web.post("/profile/profile", data={"text": PROFILE.replace("\n", "\r\n")})  # as browsers send it
    assert (sent.status_code, sent.headers["location"]) == (303, "/profile?saved=profile")
    assert "Saved." in web.get(sent.headers["location"]).text
    assert (mine / "profile.toml").read_bytes().decode() == PROFILE
    assert web.post("/profile/facts", data={"text": FACTS}).status_code == 303
    assert load_profile().roles[0].years == 3.5 and load_cv().name == "Bola Test"
    assert sorted(p.name for p in mine.iterdir()) == ["cv.toml", "profile.toml"]  # nothing left behind
    if os.name != "nt":
        assert {p.stat().st_mode & 0o777 for p in mine.iterdir()} == {0o600}

    page = web.get("/").text
    assert "Your matches" in page and "More than 3 years" in page and "3.5" not in page
    assert "profile.toml" not in page and "Bola Test" in page
    number = re.search(r"/jobs/(\d+)", page)[1]
    assert "Wants 3 years (stated in the advert), you have more than 3 years" in web.get(f"/jobs/{number}").text
    assert "I have more than 3 years of experience in backend engineering." in web.get(f"/jobs/{number}/draft").text


@pytest.mark.parametrize("part, text, says", [
    ("profile", PROFILE.replace('"strong"', '"expert"'), "skills:"),
    ("profile", PROFILE + "phone = [", "look at"),
    ("profile", Path("profile.example.toml").read_text(encoding="utf-8"), "invented example person"),
    ("profile", "", "The CV profile has a problem"),
    ("facts", FACTS.replace("Built", "1 built"), "start with what you did"),
    ("facts", Path("cv.example.toml").read_text(encoding="utf-8"), "invented example person"),
])
def test_a_mistake_is_explained_and_nothing_is_lost(web, mine, part, text, says):  # noqa: F811
    web.post("/profile/profile", data={"text": PROFILE})
    web.post("/profile/facts", data={"text": FACTS})
    before = {p.name: p.read_text() for p in mine.iterdir()}
    answer = web.post(f"/profile/{part}", data={"text": text})
    assert answer.status_code == 422 and "Not saved." in answer.text and says in answer.text
    if "expert" in text:
        assert "expert" in answer.text  # what was typed is still there to correct
    assert {p.name: p.read_text() for p in mine.iterdir()} == before


def test_text_is_shown_as_text(web, mine):  # noqa: F811
    answer = web.post("/profile/facts", data={"text": FACTS + "# </textarea><script>alert(1)</script>"})
    assert answer.status_code == 303
    assert "<script>alert" not in web.get("/profile").text
    assert web.post("/profile/other", data={"text": "x"}).status_code == 404


def test_the_tip_about_the_window_is_only_for_this_computer(visitor):  # noqa: F811
    assert "window where you started" in visitor.get("/login").text
    assert "window where you started" not in visitor.get("/login", headers={"Host": "jobs.example.com"}).text
