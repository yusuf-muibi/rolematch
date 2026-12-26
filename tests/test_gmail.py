"""Connecting Gmail and sending from it, against a pretend Google."""
import io
import json
import os
import zipfile

import httpx
import pytest
from sqlalchemy.orm import Session

from app import applications as tracker
from app import attachments, gmail
from app.models import Application, Job
from tests.fake_google import CLIENT, ME, FakeGoogle
from tests.test_collect import raw
from tests.test_web import add, visitor, web  # noqa: F401

PDF = b"%PDF-1.7 pretend"


@pytest.fixture
def google(monkeypatch, tmp_path):
    fake = FakeGoogle()
    monkeypatch.setenv("ROLEMATCH_GMAIL", str(tmp_path / "private" / "gmail.json"))
    monkeypatch.setenv("ROLEMATCH_CVS", str(tmp_path / "private" / "cvs"))
    monkeypatch.setenv("ROLEMATCH_CV", "cv.example.toml")
    monkeypatch.setattr(gmail, "make_http", lambda: httpx.Client(transport=httpx.MockTransport(fake)))
    gmail._tokens.clear()
    gmail._pending.clear()
    return fake


@pytest.fixture
def approved(google, web, add, engine):  # noqa: F811
    """An approved application, a connected Gmail and a CV. Returns (address of its page, how to send it)."""
    google.connect(web)
    web.post("/cv", data={"role": "any"}, files={"file": ("Ada Example CV.pdf", PDF)})
    add(raw(apply_text="Send your CV and cover letter to hr@example.org and copy boss@example.org"))
    with Session(engine) as session:
        number = session.query(Job).one().id
    page = web.post(f"/jobs/{number}/draft", data={"send_to": "hr@example.org", "copy_to": "boss@example.org", "subject": "Ẹ̀kọ́ role",
                                                   "email": "Dear Team,\n\nHello ₦.", "cover_letter": "Dear Team,\n\nLetter & more.", "approve": "yes"}).headers["location"]

    def send(version=None, **more):
        with Session(engine) as session:
            version = version or session.query(Application).one().version
        return web.post(f"{page}/send", data={"version": version, **more})
    return page, send


def state(engine):
    with Session(engine) as session:
        a = session.query(Application).one()
        return a.status, a.sending_since is not None, a.gmail_thread, a.gmail_reference


# Connecting

def test_connecting_and_leaving(google, web, tmp_path):  # noqa: F811
    first = web.get("/profile").text
    assert "The file you downloaded from Google" in first and "http://localhost:80/gmail/connected" in first
    asked, back = google.connect(web)
    assert (back.status_code, back.headers["location"]) == (303, "/profile?saved=gmail")
    assert asked["scope"] == f"{gmail.SEND} {gmail.READ}" and asked["access_type"] == "offline" and asked["code_challenge_method"] == "S256"
    page = web.get("/profile?saved=gmail").text
    assert ME in page and "Connected" in page and "SECRET-1" not in page and "REFRESH" not in page
    kept = tmp_path / "private" / "gmail.json"
    assert json.loads(kept.read_text())["refresh_token"] == "REFRESH"
    if os.name != "nt":
        assert kept.stat().st_mode & 0o777 == 0o600
    assert web.post("/gmail/disconnect").status_code == 303
    assert google.revoked == ["REFRESH"] and "REFRESH" not in kept.read_text() and gmail.address() == ""
    assert "Connect Gmail" in web.get("/profile").text  # the file from Google is still there


def test_only_the_person_who_started_it_can_finish_it(google, web):  # noqa: F811
    asked, _ = google.connect(web)
    for forged in ({"state": "made-up", "code": "CODE"}, {"state": asked["state"], "code": "CODE"}, {}):
        answer = web.get("/gmail/connected", params=forged)
        assert answer.status_code == 422 and "not started here" in answer.text


def test_gmail_pages_need_a_session(google, visitor):  # noqa: F811
    for path in ("/gmail/connect", "/gmail/connected?state=a&code=b"):
        assert visitor.get(path).headers["location"] == "/login"
    for path in ("/gmail/client", "/gmail/disconnect", "/cv", "/cv/remove", "/applications/1/send"):
        assert visitor.post(path).headers["location"] == "/login"


@pytest.mark.parametrize("content, says", [
    ("not json", "not the file from Google"), ("{}", "not the file from Google"), ('{"web": {"client_id": "x", "client_secret": "S"}}', "not the file"),
    (json.dumps({"installed": CLIENT["web"]}), "desktop app"),
    (json.dumps({"web": {**CLIENT["web"], "redirect_uris": ["http://localhost:8000/"]}}), "Authorized redirect URIs"),
])
def test_a_wrong_file_is_explained(google, web, content, says):  # noqa: F811
    answer = web.post("/gmail/client", files={"file": ("f.json", content)})
    assert answer.status_code == 422 and says in answer.text and "SECRET-1" not in answer.text and gmail.settings() == {}


def test_both_permissions_are_needed(google, web):  # noqa: F811
    google.scope = gmail.SEND
    _, back = google.connect(web)
    assert back.status_code == 422 and "Both boxes" in back.text and google.revoked == ["REFRESH"] and gmail.address() == ""


def test_saying_no_at_google(google, web):  # noqa: F811
    asked, _ = google.connect(web)
    gmail.disconnect()
    state = web.get("/gmail/connect").headers["location"].split("state=")[1].split("&")[0]
    assert "not given permission" in web.get("/gmail/connected", params={"state": state, "error": "access_denied"}).text


def test_the_gmail_api_is_off(google, web):  # noqa: F811
    google.refuse = "off"
    _, back = google.connect(web)
    assert back.status_code == 422 and "not switched on" in back.text and gmail.SWITCH_ON in back.text


# CVs

def test_cvs_by_role(google, web):  # noqa: F811
    for role, name in (("any", "General.pdf"), ("data_analyst", "C:\\Users\\Ada\\Ada CV (Data).PDF"), ("any", "Newer <b>.pdf")):
        assert web.post("/cv", data={"role": role}, files={"file": (name, PDF)}).status_code == 303
    assert attachments.cv_for("data_analyst").name == "Ada CV (Data).pdf"
    assert attachments.cv_for("backend_engineer").name == "Newer b.pdf"  # replaced, not piled up
    page = web.get("/profile").text
    assert "Every other role" in page and "Ada CV (Data).pdf" in page
    web.post("/cv/remove", data={"role": "any"})
    assert attachments.cv_for("backend_engineer") is None and attachments.cv_for("data_analyst")


@pytest.mark.parametrize("role, content, says", [("any", b"PK word file", "not a PDF"), ("any", b"", "Choose a file"), ("pilot", PDF, "which roles"),
                                                 ("../..", PDF, "which roles"), ("any", PDF + b"x" * attachments.LARGEST, "larger than 5 MB")])
def test_a_file_that_is_no_cv(google, web, role, content, says):  # noqa: F811
    answer = web.post("/cv", data={"role": role}, files={"file": ("a.pdf", content)})
    assert answer.status_code == 422 and says in answer.text and attachments.cvs() == {}


def test_the_letter_opens_as_a_document():
    with zipfile.ZipFile(io.BytesIO(attachments.letter_file("Dear Ọlá & co,\n\nOne\nTwo <b>\x00"))) as file:
        text = file.read("word/document.xml").decode()
    assert text.count("<w:p>") == 2 and "Dear Ọlá &amp; co," in text and "<w:br/>" in text and "&lt;b&gt;</w:t>" in text


# Sending

def test_sent_once_with_everything_the_advert_asked_for(google, web, engine, approved):  # noqa: F811
    path, send = approved
    page = web.get(path).text
    assert "Send from my Gmail" in page and "Ada Example CV.pdf" in page and 'value="yes" checked' in page
    assert google.sent == []  # approving alone never sends
    assert send(letter="yes").status_code == 303
    (message, _), = google.sent
    assert (message["To"], message["Cc"], message["Subject"]) == ("hr@example.org", "boss@example.org", "Ẹ̀kọ́ role")
    assert message["From"] == f"Ada Example <{ME}>"
    assert message.get_body().get_content().replace("\r\n", "\n") == "Dear Team,\n\nHello ₦.\n"
    files = {part.get_filename(): part.get_content() for part in message.iter_attachments()}
    assert files["Ada Example CV.pdf"] == PDF and files["Cover letter Ada Example.docx"].startswith(b"PK")
    assert state(engine) == ("applied", False, "t1", "<m1@mail.gmail.com>")
    page = web.get(path).text
    assert "From your Gmail" in page and "Send from my Gmail" not in page


def test_the_letter_stays_out_unless_ticked(google, approved):
    approved[1]()
    assert [part.get_filename() for part in google.sent[0][0].iter_attachments()] == ["Ada Example CV.pdf"]


def test_a_double_click_sends_one_email(google, engine, approved):
    _, send = approved
    with Session(engine) as session:
        version = session.query(Application).one().version
    assert [send(version).status_code, send(version).status_code] == [303, 409] and len(google.sent) == 1


def test_two_clicks_at_the_same_moment(google, web, engine, approved, monkeypatch):  # noqa: F811
    path, send = approved
    second = []
    real = gmail.send

    def slow(message, thread=""):
        if not second:
            second.append(send())  # the other click arrives while Gmail is still busy
        return real(message, thread)
    monkeypatch.setattr(gmail, "send", slow)
    assert send().status_code == 303
    assert second[0].status_code == 422 and "already being sent" in second[0].text and len(google.sent) == 1


@pytest.mark.parametrize("trouble, says", [("offline", "nothing was sent"), ("ended", "Google ended the connection"), (403, "Gmail refused"), (400, "error (400)")])
def test_a_failure_leaves_it_ready_to_try_again(google, web, engine, approved, trouble, says):  # noqa: F811
    path, send = approved
    gmail._tokens.clear()
    if trouble == "offline":
        gmail._tokens["REFRESH"] = ("ACCESS", 9e12)
        google.offline = True
    else:
        google.refuse = trouble
    answer = send()
    assert answer.status_code == 422 and "Not sent." in answer.text and says in answer.text
    assert state(engine)[:2] == ("approved", False) and google.sent == []
    google.offline, google.refuse = False, None
    assert send().status_code == 303 and len(google.sent) == 1


def test_when_nobody_knows_if_it_went_it_never_goes_twice_by_itself(google, web, engine, approved, monkeypatch):  # noqa: F811
    path, send = approved
    google.break_after_sending = True
    answer = send()
    assert "Look in your Gmail under Sent" in answer.text and state(engine)[:2] == ("approved", True)
    assert "Being sent" in web.get(path).text and "already being sent" in send().text and len(google.sent) == 1
    monkeypatch.setattr(tracker, "GIVE_UP", -tracker.GIVE_UP)  # some minutes later
    assert "It is not certain" in web.get(path).text
    with Session(engine) as session:
        version = session.query(Application).one().version
    web.post(f"{path}/status", data={"version": version, "status": "applied"})  # they found it in Sent
    assert state(engine)[:2] == ("applied", False) and len(google.sent) == 1


def test_only_approved_text_is_sent(google, web, engine, approved):  # noqa: F811
    path, send = approved
    with Session(engine) as session:
        version = session.query(Application).one().version
    web.post(f"{path}/status", data={"version": version, "status": "draft"})
    assert "Only an approved application" in send().text and google.sent == []


def test_no_cv_no_sending(google, web, approved):  # noqa: F811
    path, send = approved
    web.post("/cv/remove", data={"role": "any"})
    assert "Add your CV" in web.get(path).text and "Add your CV on the Profile page first" in send().text and google.sent == []


def test_a_token_that_ended_early_is_renewed_once(google, web, monkeypatch):  # noqa: F811
    google.connect(web)
    gmail._tokens["REFRESH"] = ("OLD", 9e12)
    real = google.__call__

    def strict(request):
        if request.headers.get("authorization") == "Bearer OLD":
            return httpx.Response(401, json={})
        return real(request)
    monkeypatch.setattr(gmail, "make_http", lambda: httpx.Client(transport=httpx.MockTransport(strict)))
    assert gmail.call("GET", "profile")["emailAddress"] == ME.upper()
