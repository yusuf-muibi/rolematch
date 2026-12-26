"""Backups, moving to another place, and the second step at sign in."""
import io
import os
import re
import sqlite3
import zipfile
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app import attachments, backup, second_step
from app import db as database
from app.db import get_session, make_engine
from app.main import app
from app.models import Application, Job
from tests.test_collect import raw
from tests.test_profile_page import FACTS, PROFILE
from tests.test_web import KEY

ROOT = Path(__file__).parent.parent
PDF = b"%PDF-1.7 pretend"


class Place:
    """One whole rolematch with its own folder, as on a laptop or on a server."""

    def __init__(self, folder, monkeypatch):
        self.folder, self.monkeypatch = folder, monkeypatch
        self.here()
        self.engine = make_engine(os.environ["DATABASE_URL"])
        folder.mkdir()
        monkeypatch.setattr(database, "get_engine", lambda: self.engine)
        config = Config(ROOT / "alembic.ini")
        config.set_main_option("script_location", str(ROOT / "migrations"))
        command.upgrade(config, "head")

    def here(self):
        names = {"PROFILE": "profile.toml", "CV": "cv.toml", "ANSWERS": "answers.toml", "GMAIL": "gmail.json", "CVS": "cvs", "SIGN_IN": "sign_in.json"}
        for name, file in names.items():
            self.monkeypatch.setenv(f"ROLEMATCH_{name}", str(self.folder / file))
        self.monkeypatch.setenv("ROLEMATCH_API_KEY", KEY)
        self.monkeypatch.setenv("DATABASE_URL", f"sqlite:///{self.folder / 'rolematch.db'}")

    def browser(self):
        self.here()

        def sessions():
            with Session(self.engine) as session:
                yield session
        app.dependency_overrides[get_session] = sessions
        web = TestClient(app, base_url="http://localhost", follow_redirects=False)
        assert web.post("/login", data={"key": KEY}).headers["location"] == "/"
        return web


@pytest.fixture
def places(tmp_path, monkeypatch):
    made = []

    def make(name):
        made.append(Place(tmp_path / name, monkeypatch))
        return made[-1]
    yield make
    app.dependency_overrides.clear()
    for place in made:
        place.engine.dispose()


def fill(place):
    from app.collect import collect_one
    from tests.test_collect import NOW, source
    web = place.browser()
    with Session(place.engine) as session:
        collect_one(session, source(raw(description="Python")), None, NOW)
        number = session.query(Job).one().id
    web.post(f"/jobs/{number}/draft", data={"subject": "My words", "email": "Hello", "approve": "yes"})
    web.post("/profile/profile", data={"text": PROFILE})
    web.post("/profile/facts", data={"text": FACTS})
    web.post("/cv", data={"role": "data_analyst"}, files={"file": ("Bola CV.pdf", PDF)})
    (place.folder / "gmail.json").write_text('{"refresh_token": "TOKEN"}')
    return web


def test_everything_moves_to_a_new_place(places):
    laptop, zipped = places("laptop"), None
    web = fill(laptop)
    answer = web.get("/backup")
    zipped = answer.content
    assert re.search(r'filename="rolematch backup \d{4}-\d\d-\d\d\.zip"', answer.headers["content-disposition"])
    with zipfile.ZipFile(io.BytesIO(zipped)) as inside:
        assert set(inside.namelist()) == {"rolematch.db", "profile.toml", "cv.toml", "cvs/data_analyst/Bola CV.pdf"}
        assert b"TOKEN" not in b"".join(map(inside.read, inside.namelist()))

    server = places("server")
    web = server.browser()
    assert "Jobs are not scored" in web.get("/").text
    refused = web.post("/backup", files={"file": ("b.zip", zipped)})
    assert refused.status_code == 422 and "Tick the box" in refused.text
    assert web.post("/backup", data={"sure": "yes"}, files={"file": ("b.zip", zipped)}).headers["location"] == "/profile?saved=backup"
    page = web.get("/").text
    assert "Backend Engineer" in page and "Bola Test" in page and "Approved" in page
    with Session(server.engine) as session:
        assert session.query(Application).one().subject == "My words"
    assert attachments.cv_for("data_analyst").read_bytes() == PDF
    assert (server.folder / "backups" / "before the last backup came in.db").exists()


def zip_of(**files):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zipped:
        for name, content in files.items():
            zipped.writestr(name.replace("__", "/").replace("_dot_", "."), content)
    return out.getvalue()


def test_a_bad_backup_changes_nothing(places, tmp_path):
    here = places("here")
    web = fill(here)
    good = {name.replace("/", "__").replace(".", "_dot_"): content for name, content in
            ((n, zipfile.ZipFile(io.BytesIO(backup.pack())).read(n)) for n in ("rolematch.db", "profile.toml"))}
    other = sqlite3.connect(tmp_path / "other.db")
    other.execute("CREATE TABLE photos (id)")
    other.commit()
    other.close()
    before = {p.name: p.read_bytes() for p in here.folder.iterdir() if p.is_file() and p.suffix != ".db"}
    for content, says in ((b"no zip", "not a backup"), (zip_of(readme="x"), "not a backup"), (zip_of(**{**good, "rolematch_dot_db": b"junk"}), "damaged"),
                          (zip_of(**{**good, "rolematch_dot_db": (tmp_path / "other.db").read_bytes()}), "not from rolematch"),
                          (zip_of(**{**good, "profile_dot_toml": 'degree = "SECRET"'}), "in profile.toml of that backup"),
                          (zip_of(**good, cvs__any__a_dot_pdf=b"not a pdf"), "not a PDF")):
        answer = web.post("/backup", data={"sure": "yes"}, files={"file": ("b.zip", content)})
        assert answer.status_code == 422 and "Nothing was changed" in answer.text and says in answer.text, says
    assert {p.name: p.read_bytes() for p in here.folder.iterdir() if p.is_file() and p.suffix != ".db"} == before
    with Session(here.engine) as session:
        assert session.query(Application).one().subject == "My words"


def test_nothing_in_a_backup_can_be_put_elsewhere(places, tmp_path):
    here = places("here")
    web = fill(here)
    whole = zipfile.ZipFile(io.BytesIO(backup.pack()))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zipped:
        zipped.writestr("rolematch.db", whole.read("rolematch.db"))
        for name in ("../evil.toml", "cvs/../evil.pdf", "cvs/any/../../evil.pdf", "/evil.pdf", "cvs/pilot/a.pdf", ".env", "gmail.json"):
            zipped.writestr(name, "%PDF-evil")
    assert web.post("/backup", data={"sure": "yes"}, files={"file": ("b.zip", out.getvalue())}).status_code == 303
    assert not [p for p in tmp_path.rglob("*") if "evil" in p.name or p.name == ".env"]
    assert "TOKEN" in (here.folder / "gmail.json").read_text()


def test_a_copy_every_day_for_a_week(places, monkeypatch):
    from datetime import date, timedelta
    fill(places("here"))
    for day in range(10):
        monkeypatch.setattr(backup, "today", lambda day=day: date(2026, 12, 20) + timedelta(days=day))
        assert backup.daily() and backup.daily() is None
    kept = sorted(p.name for p in backup.folder().iterdir())
    assert len(kept) == 7 and kept[0] == "rolematch 2026-12-23.db" and kept[-1] == "rolematch 2026-12-29.db"
    with sqlite3.connect(backup.folder() / kept[-1]) as copy:
        assert copy.execute("SELECT subject FROM applications").fetchall() == [("My words",)]


def test_no_copies_of_another_kind_of_database(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://x")
    assert backup.daily() is None


# The second step

def test_the_codes_are_the_standard_ones():
    """The examples in RFC 6238, so every authenticator app agrees."""
    shared = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
    for moment, code in ((59, "287082"), (1111111109, "081804"), (1234567890, "005924"), (20000000000, "353130")):
        assert second_step.code_at(shared, moment // 30) == code


@pytest.fixture
def step(places, monkeypatch):
    monkeypatch.setattr("app.web.WRONG_KEY_PAUSE", 0)
    second_step._used.clear()
    second_step._wrong.clear()
    web = places("here").browser()
    shared = re.search(r"<code>([A-Z2-7]{32})</code>", web.post("/sign-in/start").text)[1]
    return web, shared


def now_code(shared, ahead=0):
    import time
    return second_step.code_at(shared, int(time.time() // 30) + ahead)


def test_a_code_is_needed_only_after_one_worked(step):
    web, shared = step
    assert "Code from" not in web.get("/login", headers={"Cookie": ""}).text
    wrong = web.post("/sign-in/on", data={"secret": shared, "code": "000000"})
    assert wrong.status_code == 422 and "not right" in wrong.text and shared in wrong.text and not second_step.secret()
    assert web.post("/sign-in/on", data={"secret": shared, "code": now_code(shared)}).status_code == 303
    assert shared not in web.get("/profile").text

    fresh = TestClient(app, base_url="http://localhost", follow_redirects=False)
    assert "Code from your authenticator app" in fresh.get("/login").text
    assert fresh.post("/login", data={"key": KEY}).status_code == 401
    assert fresh.post("/login", data={"key": KEY, "code": now_code(shared)}).status_code == 401  # used once already
    assert fresh.post("/login", data={"key": KEY, "code": now_code(shared, 1)}).status_code == 303
    assert fresh.get("/api/jobs", headers={"Authorization": f"Bearer {KEY}"}).status_code == 403  # or a stolen key would do
    assert web.post("/sign-in/off").status_code == 303
    assert fresh.post("/login", data={"key": KEY}).status_code == 303


def test_guessing_codes_stops(step):
    web, shared = step
    second_step.keep(secret=shared)
    assert [second_step.allowed("000000", now=1000 + n) for n in range(5)] == [False] * 5
    right = second_step.code_at(shared, 1010 // 30)
    assert not second_step.allowed(right, now=1010) and second_step.allowed(second_step.code_at(shared, 1700 // 30), now=1700)


def test_an_owner_without_the_phone_gets_back_in(step, monkeypatch):
    _, shared = step
    second_step.keep(secret=shared)
    monkeypatch.setenv("ROLEMATCH_SKIP_CODE", "yes")
    assert TestClient(app, base_url="http://localhost", follow_redirects=False).post("/login", data={"key": KEY}).status_code == 303


def test_signing_out_everywhere(places):
    web = places("here").browser()
    other = TestClient(app, base_url="http://localhost", follow_redirects=False)
    other.post("/login", data={"key": KEY})
    assert other.get("/profile").status_code == 200
    assert web.post("/sign-in/everywhere").headers["location"] == "/login"
    assert other.get("/profile").status_code == 303 and web.get("/profile").status_code == 303
    assert web.post("/login", data={"key": KEY}).status_code == 303 and web.get("/profile").status_code == 200
