"""Answers to applications: finding them, saying what they look like, and never acting on them alone."""
import base64
from datetime import timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import applications as tracker
from app import gmail, inbox, morning
from app.models import Application, ApplicationEvent, Job, Reply, SourceState
from tests.conftest import NOW
from tests.fake_google import ME
from tests.test_collect import raw
from tests.test_gmail import approved, google  # noqa: F401
from tests.test_web import add, visitor, web  # noqa: F401


def letter(number, body, sender="Ann <hr@example.org>", subject="Re: Ẹ̀kọ́ role", thread="t1", html=False, at=NOW + timedelta(hours=1), **headers):
    data = base64.urlsafe_b64encode(body.encode()).decode().rstrip("=")
    kind = "text/html" if html else "text/plain"
    named = {"From": sender, "Subject": subject, "Message-ID": f"<{number}@example.org>", **{k.replace("_", "-"): v for k, v in headers.items()}}
    return {"id": number, "threadId": thread, "internalDate": str(int(at.timestamp() * 1000)), "labelIds": ["INBOX"],
            "payload": {"mimeType": "multipart/mixed", "headers": [{"name": k, "value": v} for k, v in named.items()],
                        "parts": [{"mimeType": "multipart/alternative", "parts": [{"mimeType": kind, "body": {"data": data}}]},
                                  {"mimeType": "text/plain", "filename": "notes.txt", "body": {"data": "eA"}}]}}


@pytest.fixture
def sent(google, web, engine, approved):  # noqa: F811
    """An application that went out through Gmail in the conversation t1."""
    path, send = approved
    assert send().status_code == 303
    inbox._not_about_it.clear()
    return path


def look(engine, google, *letters, minutes=20):  # noqa: F811
    google.messages.update({m["id"]: m for m in letters})
    with Session(engine) as session:
        return inbox.check(session, NOW + timedelta(minutes=minutes))


def replies(engine):
    with Session(engine) as session:
        return [(r.kind, r.state) for r in session.scalars(select(Reply).order_by(Reply.id))]


def status(engine):
    with Session(engine) as session:
        a = session.query(Application).one()
        return a.status, a.version


@pytest.mark.parametrize("body, kind", [
    ("We are pleased to offer you the position of analyst.", "offer"),
    ("Please find your offer letter attached.", "offer"),
    ("Thank you for applying. Unfortunately, we will not be moving forward with your application.", "rejection"),
    ("After careful review we decided to pursue other candidates.", "rejection"),
    ("The position has been filled.", "rejection"),
    ("We have received your application. If you are shortlisted, we will contact you to schedule an interview.", "received"),
    ("Thank you for your application. Only shortlisted candidates will be invited for an interview.", "received"),
    ("Thank you for applying! We would like to invite you to an interview on Tuesday.", "interview"),
    ("Thanks for your interest. Please complete this coding challenge by Friday.", "assessment"),
    ("Kindly complete the online assessment using the link below.", "assessment"),
    ("Are you free for a short call? Send me your availability.", "interview"),
    ("Can we have a quick chat on Monday?", "interview"),
    ("Could you send your certificates as well?", "answer"),
])
def test_what_an_answer_looks_like(body, kind):
    assert inbox.kind_of(inbox.read_mail(letter("x", body, subject="Your application"), ME)) == kind


def test_quoted_words_and_html():
    mail = inbox.read_mail(letter("x", "<p>Hello <b>Ada</b></p><p>Call me</p><script>bad()</script>", html=True), ME)
    assert mail.body == "Hello Ada\n\nCall me" and mail.sender == "hr@example.org"
    mail = inbox.read_mail(letter("x", "Noted, thanks.\r\n\r\nOn Fri, 26 Dec 2026 at 10:00, Ada <ada@example.com> wrote:\r\n> I hope for an interview"), ME)
    assert mail.body == "Noted, thanks." and inbox.kind_of(mail) == "answer"


def test_an_answer_waits_for_the_user_to_say_what_it_means(google, web, engine, sent):  # noqa: F811
    assert look(engine, google, letter("a", "We would like to invite you to an interview.")) == 1
    assert replies(engine) == [("interview", "new")] and status(engine)[0] == "applied"  # nothing moved by itself
    assert "1 answer to your applications" in web.get("/").text
    page = web.get("/applications").text
    assert "They answered" in page and "Your Gmail was checked" in page
    page = web.get(sent).text
    assert "This looks like an interview" in page and "Yes, an interview" in page and "hr@example.org" in page
    with Session(engine) as session:
        number = session.query(Reply).one().id
    assert web.post(f"/replies/{number}", data={"version": status(engine)[1], "action": "interview"}).status_code == 303
    assert status(engine)[0] == "interview" and replies(engine) == [("interview", "done")]
    page = web.get(sent).text
    assert "From their email: Re: Ẹ̀kọ́ role" in page and "Their emails" in page and "This looks like" not in page
    assert "already dealt with" in web.post(f"/replies/{number}", data={"version": status(engine)[1], "action": "offer"}).text


@pytest.mark.parametrize("action, kind, after", [("rejected", "interview", "rejected"), ("noted", "interview", "applied"), ("unrelated", "unrelated", "applied")])
def test_the_user_knows_better(google, web, engine, sent, action, kind, after):  # noqa: F811
    look(engine, google, letter("a", "We would like to invite you to an interview."))
    with Session(engine) as session:
        number = session.query(Reply).one().id
    assert web.post(f"/replies/{number}", data={"version": 1, "action": action}).status_code == 409  # an old tab
    assert replies(engine) == [("interview", "new")]
    assert web.post(f"/replies/{number}", data={"version": status(engine)[1], "action": action}).status_code == 303
    assert (replies(engine), status(engine)[0]) == ([(kind, "done")], after)


def test_a_receipt_is_written_down_without_asking(google, web, engine, sent):  # noqa: F811
    assert look(engine, google, letter("a", "We have received your application.")) == 0
    assert replies(engine) == [("received", "done")] and status(engine)[0] == "applied"
    with Session(engine) as session:
        assert session.query(ApplicationEvent).order_by(ApplicationEvent.id.desc()).first().kind == "received"
    assert "They received it" in web.get(sent).text and "answers to your" not in web.get("/").text


def test_an_email_that_never_arrived(google, web, engine, sent):  # noqa: F811
    look(engine, google, letter("a", "Address not found", sender="Mail Delivery <mailer-daemon@googlemail.com>", subject="Delivery Status Notification (Failure)"))
    page = web.get(sent).text
    assert "Your email did not arrive" in page and "I will send it again" in page and "It is an offer" not in page


def test_each_email_once_and_mine_never(google, engine, sent):  # noqa: F811
    mine = letter("m", "Any news about the interview?", sender=f"Ada <{ME}>")
    assert look(engine, google, letter("a", "Hello, about your application."), mine) == 1
    assert look(engine, google, minutes=40) == 0 and look(engine, google, minutes=41) is None  # not time yet
    assert len(replies(engine)) == 1


@pytest.mark.parametrize("body, sender, subject, about, headers", [
    ("Your application to Example Ltd was viewed", "Jobs <alerts@linkedin.com>", "Example Ltd", False, {}),
    ("10 new jobs at Example for you. Apply now!", "News <news@elsewhere.example>", "Example is hiring", False, {"List_Unsubscribe": "<x>"}),
    ("Your parcel from Example is on its way", "Shop <shop@elsewhere.example>", "Order", False, {}),
    ("Lunch on Friday?", "Bob <bob@elsewhere.example>", "Example", False, {}),
    ("Thank you for your application to Example Ltd.", "Example <no-reply@greenhouse.io>", "Your application", True, {}),
    ("Please complete the test for your application.", "Ann <ann@example.org>", "Next step", True, {}),
    ("About the Backend Engineer role at Example: are you free for an interview?", "Zed <zed@agency.example>", "Hello", True, {}),
])
def test_only_mail_about_the_application(google, engine, sent, body, sender, subject, about, headers):  # noqa: F811
    look(engine, google, letter("a", body, sender=sender, subject=subject, thread="other", **headers))
    assert bool(replies(engine)) == about
    assert "from:example.org" in google.query and '"example"' in google.query and "-in:sent" in google.query


def test_older_mail_is_not_an_answer(google, engine, sent):  # noqa: F811
    look(engine, google, letter("a", "Your application", thread="other", at=NOW - timedelta(days=9)))
    assert replies(engine) == []


def test_trouble_is_shown_and_tried_again(google, web, engine, sent):  # noqa: F811
    gmail._tokens.clear()
    google.refuse = "ended"
    assert look(engine, google) == 0
    page = web.get("/applications").text
    assert "Google ended the connection" in page and "Check now" in page
    google.refuse = None
    assert look(engine, google, letter("a", "Hello about your application"), minutes=40) == 1
    assert "Google ended" not in web.get("/applications").text


def test_nothing_happens_without_gmail(engine, web, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setenv("ROLEMATCH_GMAIL", str(tmp_path / "none.json"))
    with Session(engine) as session:
        assert inbox.check(session) is None and session.get(SourceState, "gmail") is None
    assert "Check now" not in web.get("/applications").text


def test_an_answer_that_asks_for_money_is_marked(google, web, engine, sent):  # noqa: F811
    look(engine, google, letter("a", "Congratulations! Come for an interview. A registration fee of N5,000 applies. <script>alert(1)</script>"))
    page = web.get(sent).text
    assert "This mentions a payment" in page and "<script>alert" not in page


# Follow ups

def test_a_follow_up_goes_out_in_the_same_conversation(google, web, engine, sent, monkeypatch):  # noqa: F811
    assert "Time to follow up" not in web.get(sent).text
    monkeypatch.setattr(tracker, "utcnow", lambda: NOW + timedelta(days=8))
    page = web.get(sent).text
    assert "Time to follow up" in page and "in the same conversation" in page
    version = status(engine)[1]
    answer = web.post(f"{sent}/follow-up", data={"version": version, "action": "send", "text": "Any news?"})
    assert answer.status_code == 303
    message, thread = google.sent[1]
    assert (thread, message["To"], message["Subject"]) == ("t1", "hr@example.org", "Re: Ẹ̀kọ́ role")
    assert message["In-Reply-To"] == "<m1@mail.gmail.com>" and message.get_content().strip() == "Any news?"
    assert web.post(f"{sent}/follow-up", data={"version": version, "action": "send", "text": "Any news?"}).status_code == 409
    assert len(google.sent) == 2 and "Time to follow up" not in web.get(sent).text
    with Session(engine) as session:
        assert session.query(Application).one().follow_up_on == (NOW + timedelta(days=15)).date()


def test_no_reminder_while_an_answer_waits(google, web, engine, sent, monkeypatch):  # noqa: F811
    look(engine, google, letter("a", "Could you send your certificates?"))
    monkeypatch.setattr(tracker, "utcnow", lambda: NOW + timedelta(days=8))
    page = web.get(sent).text
    assert "They answered" in page and "Time to follow up" not in page


def test_an_empty_follow_up_is_not_sent(google, web, engine, sent):  # noqa: F811
    assert web.post(f"{sent}/follow-up", data={"version": status(engine)[1], "action": "send", "text": " "}).status_code == 422
    assert len(google.sent) == 1


# The morning email

def test_the_morning_email(google, web, add, engine, sent, monkeypatch):  # noqa: F811
    monkeypatch.setenv("ROLEMATCH_ADDRESS", "http://localhost:8001")
    monkeypatch.setenv("ROLEMATCH_TIMEZONE", "Africa/Lagos")
    add(raw("9", company="Strong Fit Ltd", description="Python, FastAPI, PostgreSQL, Docker and Git. 2 years of experience", expires_at=NOW + timedelta(days=9)),
        raw("10", title="Frontend Developer", company="Not Mine"), name="remotive")
    look(engine, google, letter("a", "We would like to invite you to an interview."))
    six, eight = NOW.replace(hour=4) + timedelta(days=1), NOW.replace(hour=7) + timedelta(days=1)

    def go(now):
        with Session(engine) as session:
            return morning.send(session, now)
    assert not go(eight)  # off until it is turned on
    assert web.post("/gmail/morning", data={"on": "yes"}).status_code == 303 and "checked" in web.get("/profile").text
    monkeypatch.setattr(morning, "utcnow", lambda: eight)
    assert not go(six) and go(eight) and not go(eight + timedelta(hours=3))
    message = google.sent[-1][0]
    text = message.get_content()
    assert message["To"] == ME and message["Subject"] == "rolematch: 1 answer, 1 strong match"
    assert "Strong Fit Ltd" in text and "http://localhost:8001/jobs/" in text and "Not Mine" not in text and "They answered" in text
    web.post("/gmail/morning")
    assert not go(eight + timedelta(days=1))


def test_no_news_no_email(google, web, engine, sent, monkeypatch):  # noqa: F811
    web.post("/gmail/morning", data={"on": "yes"})
    with Session(engine) as session:
        assert not morning.send(session, NOW.replace(hour=9) + timedelta(days=1))
    assert len(google.sent) == 1
