import re
from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import applications as tracker
from app.applications import ApplicationError, Conflict
from app.collect import collect_one
from app.cv import load_cv
from app.draft import write_follow_up
from app.main import app
from app.models import Application, ApplicationEvent, Job
from tests.conftest import NOW
from tests.test_collect import raw, source, together
from tests.test_web import KEY, add, visitor, web  # noqa: F401

TEXT = dict(subject="Application for Backend Engineer", email="Dear Hiring Team,\n\nHello.", cover_letter="A letter")
TODAY = date(2026, 12, 24)
API = {"Authorization": f"Bearer {KEY}"}


@pytest.fixture
def clock(monkeypatch):
    """Lets a test choose the time."""
    class Clock:
        now = datetime(2026, 12, 24, 12, tzinfo=timezone.utc)

        def forward(self, days):
            self.now += timedelta(days=days)
    clock = Clock()
    monkeypatch.setattr(tracker, "utcnow", lambda: clock.now)
    return clock


@pytest.fixture
def job(session, clock):
    collect_one(session, source(raw()), None, NOW)
    return session.scalar(select(Job))


def go(session, application, *statuses, **options):
    for status in statuses:
        tracker.move(session, application, application.version, status, **options)


# The rules

def test_the_whole_path_with_its_history(session, job, clock):
    a = tracker.create(session, job, **TEXT)
    assert (a.status, a.approved_at, a.applied_on) == ("draft", None, None)
    go(session, a, "approved")
    assert a.approved_at == clock.now
    go(session, a, "applied", note="  On their\nsite ")
    assert (a.applied_on, a.follow_up_on) == (TODAY, TODAY + timedelta(days=7))
    clock.forward(3)
    go(session, a, "interview")
    assert a.follow_up_on == TODAY + timedelta(days=10)
    go(session, a, "offer")
    assert a.follow_up_on is None and a.applied_on == TODAY
    session.expire_all()
    assert [e.kind for e in a.events] == ["draft", "approved", "applied", "interview", "offer"]
    assert a.events[2].note == "On their site"


def test_nothing_reaches_applied_without_approval():
    ways_in = {status for status, steps in tracker.STEPS.items() if "applied" in steps}
    assert "draft" not in ways_in
    assert set(tracker.STEPS["withdrawn"]) == {"draft"}


@pytest.mark.parametrize("status", ["applied", "interview", "offer", "rejected", "draft", "", "nonsense"])
def test_steps_that_do_not_follow_are_refused(session, job, status):
    a = tracker.create(session, job, **TEXT)
    with pytest.raises(ApplicationError):
        go(session, a, status)
    assert a.status == "draft" and len(a.events) == 1


def test_approved_words_cannot_change_until_it_is_a_draft_again(session, job):
    a = tracker.create(session, job, **TEXT, approve=True)
    with pytest.raises(ApplicationError):
        tracker.edit(session, a, a.version, **{**TEXT, "email": "Other"})
    go(session, a, "draft")
    assert a.approved_at is None  # new words need a new approval
    tracker.edit(session, a, a.version, **{**TEXT, "email": "Other"}, approve=True)
    assert (a.status, a.email) == ("approved", "Other")


def test_a_wrong_click_can_be_taken_back(session, job, clock):
    a = tracker.create(session, job, **TEXT, approve=True)
    go(session, a, "applied", "approved")
    assert (a.applied_on, a.follow_up_on) == (None, None)
    go(session, a, "applied")
    clock.forward(2)
    go(session, a, "rejected", "applied")
    assert a.applied_on == TODAY and a.follow_up_on == TODAY + timedelta(days=9)


def test_a_sent_application_never_becomes_a_draft_again(session, job):
    a = tracker.create(session, job, **TEXT, approve=True)
    go(session, a, "applied", "withdrawn")
    assert set(tracker.next_steps(a)) == {"applied"}
    with pytest.raises(ApplicationError):
        go(session, a, "draft")


@pytest.mark.parametrize("days, fine", [(0, True), (-30, True), (1, False), (-400, False)])
def test_the_day_it_was_sent(session, job, days, fine):
    a = tracker.create(session, job, **TEXT, approve=True)
    on = TODAY + timedelta(days=days)
    if fine:
        go(session, a, "applied", on=on)
        assert (a.applied_on, a.follow_up_on) == (on, on + timedelta(days=7))
    else:
        with pytest.raises(ApplicationError):
            go(session, a, "applied", on=on)
        assert a.status == "approved"


def test_follow_ups(session, job, clock):
    a = tracker.create(session, job, **TEXT, approve=True)
    with pytest.raises(ApplicationError):
        tracker.followed_up(session, a, a.version)
    go(session, a, "applied")
    due = lambda: session.scalars(tracker.listed(due_on=tracker.today())).all()  # noqa: E731
    clock.forward(6)
    assert not due() and not tracker.is_due(a, tracker.today())
    clock.forward(1)
    assert due() == [a] and tracker.is_due(a, tracker.today())
    tracker.followed_up(session, a, a.version, "Wrote again")
    assert not due() and a.follow_up_on == TODAY + timedelta(days=14)
    assert (a.events[-1].kind, a.events[-1].note) == ("followed_up", "Wrote again")
    tracker.plan_follow_up(session, a, a.version, None)
    clock.forward(100)
    assert not due() and not tracker.is_due(a, tracker.today())
    for bad in (-1, 400):
        with pytest.raises(ApplicationError):
            tracker.plan_follow_up(session, a, a.version, tracker.today() + timedelta(days=bad))


def test_the_day_is_the_one_in_lagos(clock, monkeypatch):
    clock.now = datetime(2026, 12, 24, 23, 30, tzinfo=timezone.utc)
    assert tracker.today() == date(2026, 12, 25)
    monkeypatch.setenv("ROLEMATCH_TIMEZONE", "America/New_York")
    assert tracker.today() == date(2026, 12, 24)


@pytest.mark.parametrize("changes", [{"subject": " "}, {"email": ""}, {"subject": "x" * 601}, {"email": "x" * 10_001},
                                     {"cover_letter": "x" * 20_001}])
def test_text_that_cannot_be_saved(session, job, changes):
    with pytest.raises(ApplicationError):
        tracker.create(session, job, **{**TEXT, **changes})


def test_text_is_tidied(session, job):
    a = tracker.create(session, job, subject="One\r\nBcc: two", email="a\r\nb\0", cover_letter="")
    assert (a.subject, a.email, a.cover_letter) == ("One Bcc: two", "a\nb", "")


def test_an_older_copy_cannot_overwrite_a_newer_one(session, job):
    a = tracker.create(session, job, **TEXT)
    seen = a.version
    tracker.edit(session, a, seen, **{**TEXT, "email": "First"})
    with pytest.raises(Conflict):
        tracker.edit(session, a, seen, **{**TEXT, "email": "Second"})
    assert a.email == "First"


def test_saving_the_same_job_twice(session, job):
    first = tracker.create(session, job, **TEXT)
    assert tracker.create(session, job, **TEXT).id == first.id
    with pytest.raises(Conflict):
        tracker.create(session, job, **{**TEXT, "email": "Other"})
    assert session.scalar(select(func.count()).select_from(ApplicationEvent)) == 1


def test_many_approvals_at_once_leave_one(engine):
    with Session(engine) as session:
        collect_one(session, source(raw()), None, NOW)
        a = tracker.create(session, session.scalar(select(Job)), **TEXT)
        number, version = a.id, a.version

    def approve(session, _):
        try:
            tracker.move(session, session.get(Application, number), version, "approved")
            return 1
        except Conflict:
            return 0
    assert sum(together(engine, approve, 8)) == 1
    with Session(engine) as session:
        assert [e.kind for e in session.get(Application, number).events] == ["draft", "approved"]


def test_many_first_saves_at_once_leave_one(engine):
    with Session(engine) as session:
        collect_one(session, source(raw()), None, NOW)
    ids = together(engine, lambda s, _: tracker.create(s, s.scalar(select(Job)), **TEXT).id, 8)
    assert len(set(ids)) == 1


def test_the_follow_up_says_only_what_is_known():
    class job:
        title, company = "Data Analyst", ""
    subject, text = write_follow_up(job, "Application", date(2026, 12, 4), load_cv("cv.example.toml"))
    assert subject == "Following up: Application"
    assert "the Data Analyst position at your company on 4 December 2026" in text
    assert text.endswith("Kind regards,\nAda Example\nada@example.com")


# In the browser

@pytest.fixture
def page(web, add, engine, monkeypatch):  # noqa: F811
    """Fills in the real forms, so the pages and the rules are tested together."""
    monkeypatch.setenv("ROLEMATCH_CV", "cv.example.toml")
    add(raw(description="Python and Docker", expires_at=None))
    with Session(engine) as session:
        job_id = session.scalar(select(Job.id))

    class Page:
        job = f"/jobs/{job_id}"
        home = None

        def save(self, **changes):
            response = web.post(f"{self.job}/draft", data={**TEXT, "approve": "", **changes})
            self.home = response.headers.get("location", self.home)
            return response

        def read(self):
            return web.get(self.home).text

        def version(self):
            return re.search(r'name="version" value="(\d+)"', self.read())[1]

        def send(self, path, **data):
            return web.post(f"{self.home}/{path}", data={"version": self.version(), **data})
    return Page()


def test_from_draft_to_follow_up_in_the_browser(web, page, clock):  # noqa: F811
    form = web.get(f"{page.job}/draft").text
    assert form.index("Save as draft") < form.index("Save and approve")  # Enter presses the first one
    assert page.save().status_code == 303
    assert web.get(f"{page.job}/draft").headers["location"] == page.home
    assert "Your application: draft" in web.get(page.job).text
    assert '<p class="status">Draft</p>' in web.get("/").text
    assert "Waiting for your approval" in web.get("/applications").text

    assert page.send("text", **{**TEXT, "email": "My own words"}, approve="yes").status_code == 303
    approved = page.read()
    assert "My own words" in approved and "The text you approved" in approved and "I sent it" in approved
    assert 'action="/applications/1/text"' not in approved
    assert "ready for you to send" in web.get("/applications").text

    assert page.send("status", status="applied", on=TODAY.isoformat(), note="By email").status_code == 303
    assert "By email" in page.read() and "Time to follow up" not in page.read()
    clock.forward(7)
    assert "1 follow up is due" in web.get("/").text and "Follow up now" in web.get("/applications").text
    assert "Time to follow up" in page.read() and "on 24 December 2026" in page.read()
    assert page.send("follow-up", action="done").status_code == 303
    assert "Followed up" in page.read() and "due" not in re.sub("<[^>]+>", "", web.get("/").text)
    assert page.send("follow-up", action="plan", on="2027-01-05").status_code == 303
    assert "Follow up 5 Jan 2027" in re.sub("<[^>]+>", "", page.read())
    assert page.send("follow-up", action="none").status_code == 303
    assert page.send("status", status="rejected").status_code == 303
    assert "Finished" in web.get("/applications").text


def test_a_second_tab_does_not_lose_or_overwrite_words(web, page):  # noqa: F811
    page.save()
    old = page.version()
    page.send("text", **{**TEXT, "email": "Saved in tab one"})
    clash = web.post(f"{page.home}/text", data={**TEXT, "email": "Typed in tab two", "version": old})
    assert clash.status_code == 409
    assert "Typed in tab two" in clash.text and "Saved in tab one" in clash.text and "not saved" in clash.text
    assert "Typed in tab two" not in page.read()
    again = page.save(email="Another first save")
    assert again.status_code == 409 and "Another first save" in again.text


def test_mistakes_are_explained_and_keep_the_words(web, page):  # noqa: F811
    refused = page.save(subject="", email="Keep me")
    assert refused.status_code == 422 and "subject is empty" in refused.text and "Keep me" in refused.text
    page.save()
    refused = page.send("text", **{**TEXT, "subject": "", "email": "Keep me"})
    assert refused.status_code == 422 and "Keep me" in refused.text
    assert page.send("status", status="offer").status_code == 422
    page.send("status", status="approved")
    for day in ("soon", "2999-01-01", "0001-01-01"):
        assert page.send("status", status="applied", on=day).status_code == 422
    page.send("status", status="applied")
    for data in ({"action": "plan", "on": ""}, {"action": "plan", "on": "9999-12-31"}, {}):
        assert page.send("follow-up", **data).status_code == 422
    assert web.post(f"{page.home}/status", data={"version": "x", "status": "offer"}).status_code == 409


def test_words_typed_by_the_user_cannot_put_code_in_a_page(web, page):  # noqa: F811
    attack = '</textarea>"><script>alert(1)</script>'
    page.save(subject=attack, email=attack, cover_letter=attack)
    page.send("status", status="approved", note=attack)
    for path in (page.home, "/applications"):
        ours, rest = re.subn(r'<script src="/static/copy\.js\?v=[0-9a-f]{10}" defer></script>', "", web.get(path).text)[::-1]
        assert "<script" not in rest and ours == (path == page.home)  # our own file, once, and nothing else


@pytest.mark.parametrize("method, path", [
    ("GET", "/applications"), ("GET", "/applications/1"), ("POST", "/jobs/1/draft"), ("POST", "/applications/1/text"),
    ("POST", "/applications/1/status"), ("POST", "/applications/1/follow-up")])
def test_a_stranger_sees_and_changes_nothing(page, engine, method, path):
    page.save()
    stranger = TestClient(app, base_url="http://localhost", follow_redirects=False)
    # The API key as a header does not count either: approving is for a person in the browser.
    response = stranger.request(method, path, headers=API, data={"version": "1", "status": "approved"})
    assert response.headers["location"] == "/login"
    with Session(engine) as session:
        assert session.scalar(select(Application.status)) == "draft"


@pytest.mark.parametrize("path", ["/applications/999", "/applications/99999999999999999999"])
def test_a_missing_application(web, path):  # noqa: F811
    assert web.get(path).status_code == 404
    assert web.post(f"{path}/status", data={"status": "approved"}).status_code == 404


def test_an_empty_list_says_what_to_do(web):  # noqa: F811
    assert "None yet" in web.get("/applications").text


def test_the_api_reads_and_cannot_approve(web, page, clock):  # noqa: F811
    assert web.get("/api/applications").status_code == web.get("/api/applications/1").status_code == 401
    page.save(approve="yes")
    page.send("status", status="applied")
    [found] = web.get("/api/applications", headers=API).json()
    assert (found["status"], found["applied_on"], found["follow_up_due"]) == ("applied", "2026-12-24", False)
    assert web.get("/api/applications?due=true", headers=API).json() == []
    assert web.get("/api/applications?status=draft", headers=API).json() == []
    clock.forward(8)
    assert web.get("/api/applications?due=true", headers=API).json()[0]["follow_up_due"]
    detail = web.get(f"/api{page.home}", headers=API).json()
    assert detail["email"] == TEXT["email"] and [e["kind"] for e in detail["history"]] == [
        "draft", "approved", "applied"]
    assert web.get("/api/applications/999", headers=API).status_code == 404
    assert web.post(f"/api{page.home}", headers=API).status_code == 405
