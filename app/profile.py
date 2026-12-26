"""The CV profile that jobs are compared with. It stays in a private file, never in git."""
import os
import re
import tomllib
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from .roles import ROLES
from .skills import IMPLIES, SKILLS

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PATH = "private/profile.toml"
LEVELS = {"strong": 1.0, "working": 0.8, "learning": 0.4}
BY_LOWER = {name.lower(): name for name in SKILLS}


def in_words(years):
    """Nobody says 3.5 years, so 3.5 becomes "more than 3 years"."""
    if years < 0.75:
        return "less than a year"
    whole, almost = int(years), years % 1 >= 0.75
    if almost:
        return f"almost {'a year' if whole == 0 else f'{whole + 1} years'}"
    number = "a year" if whole == 1 and years % 1 else "1 year" if whole == 1 else f"{whole} years"
    return f"more than {number}" if years % 1 else number


class ProfileError(Exception):
    """The profile is missing or wrong. The message never repeats its contents."""


class RoleWanted(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    years: Annotated[float, Field(ge=0, le=60)]

    @field_validator("name")
    @classmethod
    def known(cls, value):
        if value not in ROLES:
            raise ValueError("use one of: " + ", ".join(ROLES))
        return value


class Profile(BaseModel):
    # Anything extra is refused, so contact details cannot slip in here.
    model_config = ConfigDict(extra="forbid")
    degree: Literal["none", "diploma", "bachelor", "master", "doctorate"]
    roles: Annotated[list[RoleWanted], Field(min_length=1)]  # best liked first
    skills: Annotated[dict[str, Literal["strong", "working", "learning"]], Field(min_length=1)]

    @field_validator("roles")
    @classmethod
    def once_each(cls, value):
        if len({r.name for r in value}) != len(value):
            raise ValueError("each role may appear once")
        return value

    @field_validator("skills")
    @classmethod
    def recognised(cls, value):
        unknown = sum(name.lower() not in BY_LOWER for name in value)
        if unknown:
            raise ValueError(f"{unknown} not recognised. See the names in app/skills.py")
        named = {BY_LOWER[name.lower()]: level for name, level in value.items()}
        if len(named) != len(value):
            raise ValueError("each skill may appear once")
        return named

    @property
    def wants(self):
        return [role.name for role in self.roles]

    def level_of(self, skill):
        """(level, the skill that proves it). Knowing PostgreSQL shows SQL."""
        best = (self.skills[skill], skill) if skill in self.skills else (None, "")
        for name, level in self.skills.items():
            if skill in IMPLIES.get(name, ()) and LEVELS[level] > LEVELS.get(best[0], 0):
                best = (level, name)
        return best


def is_example(path, data, example):
    """True for a copy of the invented example that nobody has edited yet."""
    example = ROOT / example
    return (example.exists() and (path is None or path.resolve() != example)
            and data == tomllib.loads(example.read_text(encoding="utf-8")))


def profile_path():
    return Path(os.environ.get("ROLEMATCH_PROFILE") or DEFAULT_PATH)


def load_profile(path=None):
    path = Path(path or profile_path())
    try:
        text = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        raise ProfileError("There is no CV profile yet. Write one on the Profile page") from None
    except (OSError, UnicodeDecodeError):
        raise ProfileError("The CV profile could not be read") from None
    return read_profile(text, path)


def read_profile(text, path=None):
    """The profile in this text. Without a path it is something typed in, not yet saved."""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise ProfileError(f"The CV profile is not written in the right form: {where_in(error)}") from None
    if is_example(path, data, "profile.example.toml"):
        raise ProfileError("The CV profile still describes the invented example person. "
                           "Describe yourself on the Profile page")
    try:
        return Profile(**data)
    except ValidationError as error:
        problems = "; ".join(_describe(e) for e in error.errors())
        raise ProfileError(f"The CV profile has a problem. {problems}") from None


def where_in(error):
    """Python says which line is wrong, but may quote it. Only the place is kept."""
    found = re.search(r"\(at (line \d+, column \d+|end of document)\)", str(error))
    return f"look at {found[1]}" if found else "check the quotes and brackets"


def _describe(error):
    where = error["loc"][0] if error["loc"] and error["loc"][0] in Profile.model_fields else "an unknown setting"
    return f"{where}: {error['msg'].removeprefix('Value error, ')}"
