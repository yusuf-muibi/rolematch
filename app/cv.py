"""The facts a draft may use. They stay in a private file, never in git."""
import os
import re
import tomllib
from pathlib import Path
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, ValidationError

from .profile import BY_LOWER, is_example
from .skills import IMPLIES, skills_in

DEFAULT_PATH = "private/cv.toml"


class CVError(Exception):
    """The facts are missing or wrong. The message never repeats them."""


def _tidy(value):
    return re.sub(r"\s+", " ", value).strip()


def _deed(value):
    """'I built an API.' and 'Built an API' both become 'built an API', to follow the word I."""
    value = re.sub(r"^I\s+", "", _tidy(value)).rstrip(".")
    first = value.split(" ")[0]
    if not first.isascii() or not first.isalpha() or first[1:] != first[1:].lower():
        raise ValueError("start with what you did, such as Built or Led")
    return value[0].lower() + value[1:]


def _known_skills(value):
    if any(name.lower() not in BY_LOWER for name in value):
        raise ValueError("not recognised. See the names in app/skills.py")
    return [BY_LOWER[name.lower()] for name in value]


Words = Annotated[str, Field(min_length=1, max_length=200), AfterValidator(_tidy)]
Deed = Annotated[str, Field(min_length=3, max_length=400), AfterValidator(_deed)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Fact(Strict):
    did: Deed
    skills: Annotated[list[str], AfterValidator(_known_skills)] = []  # shown by it but not named in it

    @property
    def shows(self):
        named = {*skills_in(self.did), *self.skills}
        return named | {implied for name in named for implied in IMPLIES.get(name, ())}


class Work(Strict):
    title: Words
    company: Words
    facts: Annotated[list[Fact], Field(min_length=1)]


class Project(Strict):
    name: Words
    link: Words = ""
    facts: Annotated[list[Fact], Field(min_length=1)]


class Education(Strict):
    award: Words
    school: Words


class CV(Strict):
    name: Words
    contact: list[Words] = []  # printed under the name, one per line
    work: list[Work] = []  # latest first
    projects: list[Project] = []
    education: list[Education] = []


def load_cv(path=None):
    path = Path(path or os.environ.get("ROLEMATCH_CV") or DEFAULT_PATH)
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        raise CVError("No CV facts found. Copy cv.example.toml to private/cv.toml") from None
    except (OSError, UnicodeDecodeError):
        raise CVError("The CV facts could not be read") from None
    except tomllib.TOMLDecodeError:
        raise CVError("The CV facts are not valid TOML") from None
    if is_example(path, data, "cv.example.toml"):
        raise CVError("The CV facts still describe the invented example person. "
                      f"Open {path} in a text editor, write your own facts, save it and refresh this page")
    try:
        cv = CV(**data)
    except ValidationError as error:
        raise CVError("The CV facts have a problem. " + "; ".join(map(_describe, error.errors()))) from None
    if not cv.work and not cv.projects:
        raise CVError("The CV facts need at least one job or project")
    return cv


def _describe(error):
    known = {name for model in (CV, Work, Project, Education, Fact) for name in model.model_fields}
    where = " ".join(f"number {p + 1}" if isinstance(p, int) else p if p in known else "an unknown setting"
                     for p in error["loc"])
    return f"{where or 'the file'}: {error['msg'].removeprefix('Value error, ')}"
