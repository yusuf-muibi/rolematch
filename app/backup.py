"""Copies of what the user would hate to lose, and moving it all to another computer or a server.

Every day a copy of the database is put in private/backups. A download holds the database, the profile and the CVs, never
the key or the Gmail token: those open things, and are quick to make again."""
import io
import os
import sqlite3
import subprocess
import sys
import tempfile
import zipfile
from contextlib import closing
from pathlib import Path

from .answers import AnswersError, answers_path, read_answers
from .applications import today
from .attachments import ANY, cvs, cvs_path, file_name
from .cv import CVError, cv_path, read_cv
from .files import save
from .profile import ROOT, ProfileError, profile_path, read_profile
from .roles import ROLES

KEEP = 7
LARGEST = 300 * 1024 * 1024
DATABASE = "rolematch.db"
TEXTS = {"profile.toml": (profile_path, read_profile), "cv.toml": (cv_path, read_cv), "answers.toml": (answers_path, read_answers)}


class BackupError(Exception):
    """The backup cannot be used. Safe to show."""


def database_file():
    """The SQLite file, or None when another database is used, which has its own backups."""
    url = os.environ.get("DATABASE_URL", "")
    return Path(url.removeprefix("sqlite:///")) if url.startswith("sqlite:///") else None


def _copy(source, target):
    """A whole copy, even while rolematch is writing."""
    with closing(sqlite3.connect(source, timeout=30)) as old, closing(sqlite3.connect(target, timeout=30)) as new:
        old.backup(new)


def folder():
    return profile_path().parent / "backups"


def daily():
    """One copy a day, the last seven kept. Returns the new file, or None when today has one."""
    file, place = database_file(), folder()
    new = place / f"rolematch {today().isoformat()}.db"
    if file is None or not file.exists() or new.exists():
        return None
    place.mkdir(mode=0o700, parents=True, exist_ok=True)
    half = place / ".half"
    half.unlink(missing_ok=True)
    os.close(os.open(half, os.O_CREAT | os.O_EXCL, 0o600))
    _copy(file, half)
    os.replace(half, new)
    for old in sorted(place.glob("rolematch *.db"))[:-KEEP]:
        old.unlink(missing_ok=True)
    return new


def pack():
    """Everything in one zip file."""
    out, file = io.BytesIO(), database_file()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zipped, tempfile.TemporaryDirectory() as place:
        if file and file.exists():
            _copy(file, Path(place) / DATABASE)
            zipped.write(Path(place) / DATABASE, DATABASE)
        for name, (path, _) in TEXTS.items():
            if path().exists():
                zipped.write(path(), name)
        for role, cv in cvs().items():
            zipped.write(cv, f"cvs/{role}/{cv.name}")
    return out.getvalue()


def _ready_database(content, place):
    """Checks a database from a backup and brings it up to date, before it touches anything."""
    file = Path(place) / DATABASE
    file.write_bytes(content)
    try:
        with closing(sqlite3.connect(file)) as database:
            database.execute("PRAGMA trusted_schema=OFF")
            fine = database.execute("PRAGMA quick_check").fetchone() == ("ok",)
            kinds = dict(database.execute("SELECT name, type FROM sqlite_master WHERE type IN ('table', 'view', 'trigger')"))
    except sqlite3.DatabaseError:
        fine, kinds = False, {}
    if not fine or not {"alembic_version", "jobs", "applications"} <= set(kinds) or set(kinds.values()) != {"table"}:
        raise BackupError("The database in that backup is damaged or is not from rolematch")
    done = subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=ROOT, capture_output=True,
                          env={**os.environ, "DATABASE_URL": f"sqlite:///{file}"})
    if done.returncode:
        raise BackupError("That backup is from a newer rolematch. Update this one first")
    return file


def unpack(content):
    """Puts a backup in place of what is here. All of it is checked first, so a bad file changes nothing."""
    target = database_file()
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as zipped:
            if sum(item.file_size for item in zipped.infolist()) > LARGEST:
                raise BackupError("That backup is too large")
            names = set(zipped.namelist())
            texts = {name: zipped.read(name).decode("utf-8-sig") for name in TEXTS if name in names}
            papers = {}
            for name in names:  # only the places rolematch itself uses, whatever else is inside
                parts = name.split("/")
                if len(parts) == 3 and parts[0] == "cvs" and parts[1] in (ANY, *ROLES) and name.endswith(".pdf"):
                    papers[parts[1]] = (file_name(parts[2]), zipped.read(name))
            database = zipped.read(DATABASE) if DATABASE in names else None
    except (zipfile.BadZipFile, UnicodeDecodeError, RuntimeError, NotImplementedError):
        raise BackupError("That is not a backup from rolematch") from None
    if database is None or target is None:
        raise BackupError("That is not a backup from rolematch" if database is None else "Bringing in a backup works only with the built in database")
    for name, text in texts.items():
        try:
            TEXTS[name][1](text)
        except (ProfileError, CVError, AnswersError) as error:
            raise BackupError(f"{error}, in {name} of that backup") from None
    if not all(paper.startswith(b"%PDF-") for _, paper in papers.values()):
        raise BackupError("A CV in that backup is not a PDF")
    with tempfile.TemporaryDirectory() as place:
        ready = _ready_database(database, place)
        if target.exists():  # what was here stays in backups, in case this was a mistake
            before = folder() / "before the last backup came in.db"
            before.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            _copy(target, before)
        _copy(ready, target)
    for name, text in texts.items():
        save(TEXTS[name][0](), text)
    for role, (name, paper) in papers.items():
        for old in (cvs_path() / role).glob("*.pdf"):
            old.unlink(missing_ok=True)
        save(cvs_path() / role / name, paper)
