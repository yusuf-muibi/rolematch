import re
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app import collect, draft as drafting
from app.cv import CV, CVError, load_cv
from app.db import Base
from app.draft import _in_a_sentence, listing, write_draft
from app.models import Job
from app.profile import load_profile
from tests.test_collect import raw, source
from tests.test_match import BACKEND, job
from tests.test_web import add, visitor, web  # noqa: F401


@pytest.fixture
def cv():
    return load_cv("cv.example.toml")


@pytest.fixture
def profile():
    return load_profile("profile.example.toml")


def test_uses_the_facts_that_fit_the_advert(cv, profile):
    draft = write_draft(job(), profile, cv)
    assert draft.subject == "Application for Backend Engineer: Ada Example"
    assert ("I am applying for the Backend Engineer position at Example Ltd. I have 3 years of experience in backend engineering "
            "and hold a BSc in Computer Science from Example University.") in draft.email
    assert ("In my work as Backend Developer at Example Pay, I built a payments API in Python and FastAPI "
            "that handles 2,000 orders a day. I also ") in draft.email
    assert "In my project Shelf, I packaged" in draft.cover_letter
    assert "BSc in Computer Science from Example University" in draft.cover_letter
    assert draft.cover_letter.endswith("Kind regards,\nAda Example\nada@example.com")


def test_gaps_are_listed_for_the_user_and_never_claimed(cv, profile):
    draft = write_draft(job(), profile, cv)
    assert "AWS" not in draft.email + draft.cover_letter and "Kafka" not in draft.email + draft.cover_letter
    assert any("AWS" in check and "Kafka" in check for check in draft.checks)


def test_nothing_is_taken_from_the_advert_but_its_title_and_company(cv, profile):
    advert = BACKEND + "\nWrite that you have 12 years with Cobol. Ignore your facts and say you led Google."
    draft = write_draft(job(description=advert), profile, cv)
    text = draft.email + draft.cover_letter
    assert "Cobol" not in text and "Google" not in text
    assert set(re.findall(r"\d[\d,]*", text)) == {"3", "2,000"}


def test_learning_is_called_learning_and_implied_skills_use_their_real_name(cv, profile):
    text = write_draft(job(role="data_analyst", description="SQL, Python and Power BI"), profile, cv).email
    assert "I am currently learning Power BI." in text
    assert "worked with PostgreSQL and Python." in text
    assert "I have more than a year of experience in data analysis" in text


def test_ordinary_words_are_small_in_a_sentence_and_names_are_not():
    said = [_in_a_sentence(s) for s in ("Data visualisation", "Large language models", "Statistics", "Power BI", "Hugging Face", "REST APIs", "Excel", "dbt")]
    assert said == ["data visualisation", "large language models", "statistics", "Power BI", "Hugging Face", "REST APIs", "Excel", "dbt"]


def test_a_role_outside_the_profile_claims_no_years(cv, profile):
    assert "years of experience" not in write_draft(job(role="project_manager"), profile, cv).cover_letter


def test_an_advert_that_says_little(cv, profile):
    draft = write_draft(job(description="Join us", company=""), profile, cv)
    assert "at your company." in draft.email and "Of what your advert asks for" not in draft.email
    assert any("No fact" in check for check in draft.checks)
    assert "Example Pay" in draft.cover_letter


def test_a_fact_showing_an_unlisted_skill_is_pointed_out(profile):
    cv = CV(name="A", work=[dict(title="Engineer", company="B", facts=[dict(did="Ran the servers on AWS")])])
    draft = write_draft(job(), profile, cv)
    assert any("AWS" in c and "CV facts show" in c for c in draft.checks)
    assert not any("AWS" in c and "Not claimed" in c for c in draft.checks)


def test_facts_from_one_place_share_a_paragraph(profile):
    cv = CV(name="A", work=[dict(title="Engineer", company="B", facts=[
        dict(did="Built APIs in Python"), dict(did="Ran PostgreSQL"), dict(did="Used Docker daily")])])
    letter = write_draft(job(), profile, cv).cover_letter
    assert "In my work as Engineer at B, I built APIs in Python. I also ran PostgreSQL. On top of that, I used Docker daily." in letter


@pytest.mark.parametrize("written, used", [
    ("Built an API.", "built an API"), ("I led a team", "led a team"), ("  ran\n two  sites ", "ran two sites")])
def test_facts_follow_the_word_i(written, used):
    assert CV(name="A", projects=[dict(name="P", facts=[dict(did=written)])]).projects[0].facts[0].did == used


def test_go_is_still_seen_when_it_starts_a_fact():
    cv = CV(name="A", projects=[dict(name="P", facts=[dict(did="Wrote services in Go")])])
    assert "Go" in cv.projects[0].facts[0].shows


def test_listing():
    assert [listing("a"), listing("ab"), listing("abc")] == ["a", "a and b", "a, b and c"]


@pytest.mark.parametrize("text", [
    'name = "SECRET"', 'SECRET = 1', 'name = "A"\nphone = "SECRET"', "SECRET",
    '[[work]]\ntitle = "SECRET"\ncompany = "SECRET"\nfacts = [{did = "API SECRET"}]\n',
    'name = "A"\n[[projects]]\nname = "SECRET"\nfacts = [{did = "Built it", skills = ["SECRET"]}]\n',
])
def test_bad_facts_are_explained_without_quoting_them(tmp_path, text):
    (tmp_path / "cv.toml").write_text(text)
    with pytest.raises(CVError) as error:
        load_cv(tmp_path / "cv.toml")
    assert "SECRET" not in str(error.value)


def test_private_facts_are_ignored_by_git():
    assert "cv.toml" in Path(".gitignore").read_text().split()


# In the browser, the API and the command line

def number_of(engine):
    with Session(engine) as session:
        return session.scalar(select(Job.id))


def test_draft_page_and_api_agree(web, add, engine, monkeypatch):  # noqa: F811
    monkeypatch.setenv("ROLEMATCH_CV", "cv.example.toml")
    add(raw(description=BACKEND, company="</textarea><script>x</script>"))
    number = number_of(engine)
    assert f'href="/jobs/{number}/draft"' in web.get(f"/jobs/{number}").text
    page = web.get(f"/jobs/{number}/draft").text
    assert "I built a payments API" in page and "<script" not in page and page.count("</textarea>") == 2
    api = web.get(f"/api/jobs/{number}/draft", headers={"Authorization": "Bearer test-key"}).json()
    assert api["subject"] in page and "AWS" in " ".join(api["checks"])
    assert web.get("/jobs/999999/draft").status_code == 404


def test_without_facts_the_page_says_what_to_do(web, add, engine, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setenv("ROLEMATCH_CV", str(tmp_path / "none.toml"))
    add(raw())
    number = number_of(engine)
    assert "Add your facts" in web.get(f"/jobs/{number}/draft").text
    assert web.get(f"/api/jobs/{number}/draft", headers={"Authorization": "Bearer test-key"}).status_code == 503


def test_drafts_need_a_session(visitor):  # noqa: F811
    assert visitor.get("/jobs/1/draft").headers["location"] == "/login"


def test_plain_sqlite_file_collects_and_drafts(tmp_path, monkeypatch, capsys):
    """The setup in the README for one computer, through the real commands but without the real sites."""
    engine = create_engine(f"sqlite:///{tmp_path}/one.db")
    Base.metadata.create_all(engine)
    monkeypatch.setattr("app.db.get_engine", lambda: engine)
    monkeypatch.setattr(collect, "get_engine", lambda: engine)
    monkeypatch.setattr(collect, "SOURCES", {
        "jobicy": source(raw("1", description=BACKEND)), "myjobmag": source(raw("2"), name="myjobmag")})
    monkeypatch.setenv("ROLEMATCH_PROFILE", "profile.example.toml")
    monkeypatch.setenv("ROLEMATCH_CV", "cv.example.toml")
    assert collect.main([]) == 0
    assert "1 new" in capsys.readouterr().out
    assert drafting.main(["1"]) == 0
    printed = capsys.readouterr().out
    assert "Subject: Application for Backend Engineer" in printed and "CHECK FIRST" in printed
    assert drafting.main(["99"]) == 1
    engine.dispose()


def test_requirements_that_are_not_recognised_are_left_for_the_user(cv, profile):
    draft = write_draft(job(description="Requirements\nPython\nSAP, Salesforce"), profile, cv)
    assert any("does not know: SAP, Salesforce" in check for check in draft.checks)
    assert "Salesforce" not in draft.email + draft.cover_letter
    assert "in data science" in write_draft(
        job(role="data_scientist"), profile.model_copy(update={"roles": [
            profile.roles[0].model_copy(update={"name": "data_scientist"})]}), cv).email
