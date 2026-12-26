"""How an advert wants to be answered. The adverts are invented, in the wording real ones use."""
import re
from dataclasses import replace
from urllib.parse import parse_qs, urlsplit

import pytest
from sqlalchemy.orm import Session

from app import applications as tracker
from app.collect import save
from app.db import utcnow
from app.how_to_apply import how_to_apply, section_in
from app.models import Job
from app.sources import SOURCES
from app.sources.myjobmag import parse_advert
from tests.test_collect import raw
from tests.test_sources import advert_page
from tests.test_web import add, visitor, web  # noqa: F401


def read(words, title="Web Developer", name="Ada Example"):
    return how_to_apply(title, section=words, name=name)


@pytest.mark.parametrize("words, to, copy, subject", [
    ("Interested and qualified candidates should forward their CV to: talent@example.com using the job position as subject of the email.",
     ("talent@example.com",), (), "Web Developer"),
    ("Send your CV to HR@example.com and copy vacancy@example.com with the subject line: “Application – [Position Applied For]”.",
     ("hr@example.com",), ("vacancy@example.com",), "Application – Web Developer"),
    ('Send your CV to career@example.com with the subject: "Application – Pre-Sales / Architect."', ("career@example.com",), (),
     "Application – Pre-Sales / Architect"),
    ("Send your CV to jobs@example.org using Job Title and Location as the subject of the mail.", ("jobs@example.org",), (),
     "Web Developer and [Location]"),
    ("Email your resume to hr@example.com. Subject should be Job Title - Full Name.", ("hr@example.com",), (), "Web Developer - Ada Example"),
    ("Kindly send your CV with the title of the role as the subject of your email to careers@example.ng", ("careers@example.ng",), (),
     "Web Developer"),
    ("Send your CV to a@example.com, quoting “Backend/Lagos” in the subject line", ("a@example.com",), (), "Backend/Lagos"),
    ("Qualified candidates should send their CV to: recruitment@example.com", ("recruitment@example.com",), (), ""),
    # Typed in a hurry, as real ones are.
    ("Kindly send your CV to jobs@example.org with the postion sitle as subject line", ("jobs@example.org",), (), "Web Developer"),
    ("Send your CV to jobs@example.org using the Job Tittle as the subject of the mail", ("jobs@example.org",), (), "Web Developer"),
    ("Send your CV to jobs@example.org using the relevant position title as the email subject.", ("jobs@example.org",), (), "Web Developer"),
    # Words that describe a subject are never sent as the subject. Real words in it are kept.
    ("Send your CV to jobs@example.org with your area of interest as the subject", ("jobs@example.org",), (), "[area of interest]"),
    ("Send your CV to jobs@example.org using Web Developer Lagos as the subject", ("jobs@example.org",), (), "Web Developer Lagos"),
])
def test_by_email(words, to, copy, subject):
    how = read(words)
    assert (how.way, how.to, how.copy, how.subject) == ("email", to, copy, subject)
    assert how.said == words and how.attach[0] == "CV"


@pytest.mark.parametrize("words, site", [
    ("Interested and qualified? Go to Example Co on docs.google.com to apply", "a Google form"),
    ("Interested and qualified? Go to Example Nation on www.example.com to apply", "www.example.com"),
    ("Apply online through our careers page.", ""),
])
def test_on_a_site(words, site):
    how = read(words)
    assert (how.way, how.site, how.to) == ("site", site, ())


@pytest.mark.parametrize("words", ["", "We thank all applicants.", "To request an accommodation, contact help@example.com",
                                   "If you need an accommodation during the application process, email your request to hiring@example.com",
                                   "To apply safely, report fraud and fake adverts to jobs@example.com", "Applicants can read our privacy notice or mail dpo@example.com",
                                   "Questions about your application? Email people@example.com", "Agencies: do not send CVs to talent@example.com",
                                   "Send your CV to [email protected] using the role as subject"])
def test_unsure_means_no_address(words):
    assert (read(words).way, read(words).to) == ("", ())


def test_only_the_right_one_of_two_addresses():
    how = read("Send your CV to jobs@example.com. If you have a disability and need help to apply, write to care@example.com. For enquiries, mail info@example.com")
    assert how.to == ("jobs@example.com",) and how.copy == ()


def test_sites_that_send_you_on_from_their_own_page(web, add, engine):  # noqa: F811
    add(raw(description="Python"))
    page = web.get(f"/jobs/{number_of(engine)}").text
    assert "<dt>On</dt>" in page and "Jobicy" in page and "does not say clearly" not in page


def test_an_advert_stored_before_this_was_read_says_so(web, engine):  # noqa: F811
    source = replace(SOURCES["myjobmag"], fetch=None)
    with Session(engine) as session:
        save(session, source, raw(apply_text=None), "backend_engineer", utcnow())
        session.commit()
    page = web.get(f"/jobs/{number_of(engine)}").text
    assert "has not read yet how this employer" in page and "does not say clearly" not in page and "<dt>On</dt>" not in page
    with Session(engine) as session:
        save(session, source, raw(apply_text="Send your CV to jobs@example.com"), "backend_engineer", utcnow())
        session.commit()
    page = web.get(f"/jobs/{number_of(engine)}").text
    assert "jobs@example.com" in page and "has not read yet" not in page


def test_warnings():
    assert "payment" in read("Send CV to a@example.com. A processing fee of N5,000 applies.").checks[0]
    assert "free email address" in read("Send your CV to examplecompany@gmail.com").checks[0]
    assert "salary expectation" in read("Send CV and salary expectation to a@example.com").checks[0]
    assert "brackets" in read("Send CV to a@example.com using job title and location as subject").checks[0]
    assert "hides the email" in read("Send your CV to [email\xa0protected]").checks[0]


def test_what_to_attach():
    assert read("Send CV, cover letter and credentials to a@example.com").attach == ("CV", "cover letter", "certificates")


def test_found_in_a_description():
    text = "Build things.\nAsk privacy@example.com about data.\n\nMethod of Application\nSend your CV to jobs@example.com\nwith the role as subject."
    assert section_in(text) == "Send your CV to jobs@example.com\nwith the role as subject."
    assert section_in("Build things.\nSend your CV to jobs@example.com today.\nWrite to press@example.com") == "Send your CV to jobs@example.com today."
    assert how_to_apply("X", "We value privacy.").way == ""


def test_the_site_part_is_read_up_to_the_next_heading():
    page = advert_page() + ('<h2 id="m">Method of Application</h2><div>Send your CV to <b>jobs@example.com</b><br>'
                            'using the job title as subject. <a href="/apply-now/1">Apply</a></div><script>x@evil.example</script>'
                            '<h3>Related jobs</h3><p>Send CV to other@example.com</p>')
    text = parse_advert(page, "a").apply_text
    assert text == "Send your CV to jobs@example.com\nusing the job title as subject. Apply"
    assert parse_advert(advert_page(), "a").apply_text == ""


def number_of(engine):
    with Session(engine) as session:
        return session.query(Job).one().id


def test_from_advert_to_approved_email(web, add, engine, monkeypatch):  # noqa: F811
    monkeypatch.setenv("ROLEMATCH_CV", "cv.example.toml")
    add(raw(title="Web Developer", description="Python and Git",
            apply_text="Send your CV and cover letter to HR@example.com and copy boss@example.com using the job title as subject."))
    number = number_of(engine)
    page = web.get(f"/jobs/{number}").text
    assert "hr@example.com" in page and "CV, cover letter" in page and "What the advert says" in page
    draft = web.get(f"/jobs/{number}/draft").text
    assert 'name="send_to" value="hr@example.com"' in draft and 'name="copy_to" value="boss@example.com"' in draft
    assert 'name="subject" value="Web Developer"' in draft and "Attach: CV, cover letter." in draft
    sent = web.post(f"/jobs/{number}/draft", data={"send_to": "hr@example.com", "copy_to": "boss@example.com", "subject": "Web Developer",
                                                   "email": "Dear Team,\n\n5% & more", "approve": "yes"})
    page = web.get(sent.headers["location"]).text
    link = re.search(r'href="(mailto:[^"]+)"', page)[1].replace("&amp;", "&")
    asked = parse_qs(urlsplit(link).query)
    assert urlsplit(link).path == "hr@example.com" and asked == {
        "cc": ["boss@example.com"], "subject": ["Web Developer"], "body": ["Dear Team,\r\n\r\n5% & more"]}
    assert "attach your CV and cover letter" in page


def test_forms_get_the_saved_answers(web, add, engine, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setenv("ROLEMATCH_ANSWERS", str(tmp_path / "answers.toml"))
    add(raw(apply_text="Interested? Go to Example on forms.gle to apply"))
    saved = web.post("/profile/answers", data={"text": '"Notice period" = "One month"\n"Why us?" = """\nLine one\nLine two"""\n'})
    assert saved.status_code == 303
    page = web.get(web.post(f"/jobs/{number_of(engine)}/draft", data={"subject": "S", "email": "E", "approve": "yes"}).headers["location"]).text
    assert "Apply on a Google form" in page and "Notice period" in page and "Line one\nLine two" in page and "mailto:" not in page


@pytest.mark.parametrize("text, says", [('"Years" = 3', "with quotes around both"), ("Notice = One", "look at line 1"),
                                        (open("answers.example.toml", encoding="utf-8").read(), "invented example person")])
def test_answers_that_cannot_be_kept(web, monkeypatch, tmp_path, text, says):  # noqa: F811
    monkeypatch.setenv("ROLEMATCH_ANSWERS", str(tmp_path / "mine" / "answers.toml"))
    answer = web.post("/profile/answers", data={"text": text})
    assert answer.status_code == 422 and says in answer.text and not (tmp_path / "mine").exists()
    assert "Answers for forms" in web.get("/profile").text


@pytest.mark.parametrize("given, kept", [("", ""), (" HR@Example.com ;b@example.com\r\n", "hr@example.com, b@example.com"),
                                         ("a@example.com, a@example.com", "a@example.com")])
def test_addresses_are_tidied(given, kept):
    assert tracker._addresses("send_to", given) == kept


@pytest.mark.parametrize("given", ["not an address", "a@b", "x@example.com\r\nBcc: y@example.com", ",".join(f"a{n}@example.com" for n in range(6))])
def test_anything_else_is_refused(given):
    with pytest.raises(tracker.ApplicationError):
        tracker._addresses("send_to", given)
