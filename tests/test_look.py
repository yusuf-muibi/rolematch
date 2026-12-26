"""What the pages say about scores, dates and the person, and the light and dark themes."""
import re
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace as Thing

import pytest

from app import present
from app.match import Gap, Match, Part
from app.web import HUNDRED, last_day
from tests.conftest import NOW
from tests.test_collect import raw
from tests.test_web import add, visitor, web  # noqa: F401

OUT_OF = {"skills": 50, "experience": 25, "role": 10, "reach": 10, "degree": 5}


def match(score=None, gaps=(), **points):
    parts = [Part(name=n, points=points.get(n, most), out_of=most, reason="") for n, most in OUT_OF.items()]
    return Match(score=sum(p.points for p in parts) if score is None else score, certainty="good", doubts=[],
                 parts=parts, matches=[], gaps=[Gap(skill=g, required=True) for g in gaps], unknown=[], warnings=[])


def words(html):
    return re.sub(r"\s+", " ", re.sub("<[^>]+>", " ", html))


# The score line

def test_the_line_is_drawn_to_scale():
    boxes = present.marks(match(skills=25, experience=0))
    assert [round(b["width"] + present.GAP) for b in boxes] == list(OUT_OF.values())
    assert boxes[0]["got"] == pytest.approx(boxes[0]["width"] / 2, abs=.01) and boxes[1]["got"] == 0
    assert boxes[-1]["x"] + boxes[-1]["width"] <= 100
    assert all(b["x"] >= a["x"] + a["width"] for a, b in zip(boxes, boxes[1:]))


def test_the_biggest_losses_are_named_first():
    assert present.lost(match()) == "Full marks"
    assert present.lost(match(skills=40)) == "Lost 10 on skills"
    assert present.lost(match(skills=40, experience=5, role=9)) == "Lost 20 on experience and 10 on skills"


def test_the_sign_in_picture_adds_up(visitor):  # noqa: F811
    assert sum(points for _, points, _ in HUNDRED) == 100
    assert "50 Skills" in words(visitor.get("/login").text)


# Bands and pages

def found(*scores):
    return [(Thing(id=n), match(score)) for n, score in enumerate(scores)]


def test_jobs_are_grouped_by_score_across_pages():
    every = found(100, 80, 79, 60, 59, 12)
    first, second = present.grouped(every[:3], every), present.grouped(every[3:], every)
    assert [(g["name"], len(g["jobs"]), g["total"], g["continued"]) for g in first] == [
        ("80 and over", 2, 2, False), ("60 to 79", 1, 2, False)]
    assert [(g["name"], g["continued"]) for g in second] == [("60 to 79", True), ("40 to 59", False), ("Under 40", False)]


def test_page_links_say_which_scores_they_hold():
    links = present.page_links(2, 3, "/?p={}".format, found(90, 70, 50, 50, 20), 2)
    assert [(k["number"], k["scores"], k["here"]) for k in links] == [(1, "90 to 70", False), (2, "50", True), (3, "20", False)]
    assert links[2]["href"] == "/?p=3"


def test_many_pages_are_shortened():
    links = present.page_links(20, 40, str, [], 20)
    assert [k and k["number"] for k in links] == [1, None, 18, 19, 20, 21, 22, None, 40]
    assert [k["number"] for k in present.page_links(1, 9, str, [], 20)] == list(range(1, 10))


def test_the_page_shows_bands_and_page_links(web, add):  # noqa: F811
    add(*(raw(str(n), title=f"Backend Engineer {n}", company=f"Company {n}", description="Python and Git") for n in range(25)))
    page = web.get("/").text
    assert 'aria-label="Pages"' in page and 'href="/?page_number=2"' in page and "25 jobs" in page
    assert "continued" in web.get("/?page_number=2").text
    assert 'aria-label="Pages"' not in web.get("/?q=Backend+Engineer+7").text


# The profile column

def test_the_profile_is_beside_the_jobs(web, monkeypatch):  # noqa: F811
    monkeypatch.setenv("ROLEMATCH_CV", "cv.example.toml")
    page = words(web.get("/").text)
    assert "Ada Example" in page and "Backend engineer 3 years" in page and "Strong Python, FastAPI, Git" in page
    monkeypatch.setenv("ROLEMATCH_CV", "nothing-here.toml")
    assert "Your profile" in words(web.get("/").text)


def test_a_stranger_never_sees_the_profile(visitor, monkeypatch):  # noqa: F811
    monkeypatch.setenv("ROLEMATCH_CV", "cv.example.toml")
    page = visitor.get("/login").text
    assert "Ada Example" not in page and "Backend engineer" not in page


def test_skills_asked_for_most():
    jobs = [(None, match(gaps=g)) for g in (["AWS", "Go"], ["AWS", "dbt"], ["AWS", "dbt"], ["Kafka"])]
    assert present.wanted_most(jobs) == [("AWS", 3), ("dbt", 2)]  # one job alone is not a pattern
    assert present.wanted_most([(None, None)]) == []


# Dates

@pytest.mark.parametrize("days, said, urgent", [
    (0, "Closes today, 26 Dec", True), (1, "Closes tomorrow, 27 Dec", True), (3, "Closes in 3 days, 29 Dec", True),
    (4, "Closes 30 Dec", False), (-1, "Closed 25 Dec", False)])
def test_a_close_date_near_is_marked(days, said, urgent):
    noon = datetime(2026, 12, 26, 12, tzinfo=timezone.utc)
    assert present.closing(noon + timedelta(days), date(2026, 12, 26)) == (said, urgent)


def test_midnight_belongs_to_the_day_before():
    ends = datetime(2027, 1, 1, tzinfo=timezone.utc)  # already 1 January in Lagos a second earlier
    assert present.closing(ends, date(2026, 12, 1))[0] == "Closes 31 Dec" and last_day(ends) == "31 Dec 2026"
    assert present.closing(None, date(2026, 12, 1)) == ("", False)


def test_next_dates_in_order():
    today, ends = date(2026, 12, 26), datetime(2026, 12, 28, 12, tzinfo=timezone.utc)
    late = Thing(status="applied", follow_up_on=date(2026, 12, 24), job=Thing(expires_at=ends))
    talk = Thing(status="interview", follow_up_on=date(2027, 1, 2), job=Thing(expires_at=None))
    draft = Thing(status="draft", follow_up_on=None, job=Thing(expires_at=ends))
    gone = Thing(status="approved", follow_up_on=None, job=Thing(expires_at=ends - timedelta(9)))
    over = Thing(status="rejected", follow_up_on=None, job=Thing(expires_at=ends))
    dates = present.next_dates([talk, over, gone, draft, late], today)
    assert [(d["a"], d["what"], d["late"]) for d in dates] == [
        (late, "Follow up", True), (draft, "Job closes", False), (talk, "Follow up", False)]


def test_a_job_closing_soon_is_marked_on_the_page(web, add):  # noqa: F811
    add(raw("1", expires_at=NOW + timedelta(1)), raw("2", title="Data Analyst", expires_at=NOW + timedelta(20)))
    assert web.get("/").text.count('class="soon"') == 1


# Themes and files

def test_a_theme_is_kept_and_needs_no_sign_in(visitor):  # noqa: F811
    assert 'data-theme="auto"' in visitor.get("/login").text
    answer = visitor.post("/theme", data={"theme": "dark", "back": "/login"})
    assert (answer.status_code, answer.headers["location"]) == (303, "/login")
    assert "HttpOnly" in answer.headers["set-cookie"] and 'data-theme="dark"' in visitor.get("/login").text
    visitor.post("/theme", data={"theme": '"><script>'})
    assert 'data-theme="auto"' in visitor.get("/login").text


def test_choosing_a_theme_comes_back_to_the_same_page(web, add):  # noqa: F811
    page = web.get("/?q=data&min_score=40").text
    back = re.search(r'name="back" value="(.*?)"', page)[1].replace("&amp;", "&")
    assert web.post("/theme", data={"theme": "light", "back": back}).headers["location"] == "/?q=data&min_score=40"


@pytest.mark.parametrize("back", ["https://bad.example", "//bad.example", "/\\bad.example", "/a\\b", "bad", "",
                                  "/x\r\nSet-Cookie: a=b", "javascript:alert(1)", "/" + "a" * 2000])
def test_a_theme_link_cannot_send_you_to_another_site(visitor, back):  # noqa: F811
    assert visitor.post("/theme", data={"theme": "dark", "back": back}).headers["location"] == "/"


def test_every_file_a_page_asks_for_is_ours_and_there(visitor):  # noqa: F811
    page = visitor.get("/login")
    files = re.findall(r'(?:href|src)="(/static/.*?)"', page.text)
    style = visitor.get(next(f for f in files if "style.css" in f)).text
    fonts = re.findall(r'url\("(.*?)"\)', style)
    assert len(fonts) == 6 and "http" not in style and "@import" not in style
    for name in [*files, *(f"/static/{font}" for font in fonts), "/static/copy.js"]:
        assert visitor.get(name).status_code == 200, name
    policy = page.headers["content-security-policy"]
    assert "script-src 'self'" in policy and "unsafe" not in policy and "http" not in policy
