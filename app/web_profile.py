"""The page where the user writes who they are, so nobody has to find a file. On a server there is no other way in."""
import os
import secrets
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse

from .answers import AnswersError, answers_path, load_answers, read_answers
from .auth import require_session
from .cv import CVError, cv_path, load_cv, read_cv
from .profile import ROOT, ProfileError, load_profile, profile_path, read_profile
from .roles import ROLES
from .skills import SKILLS
from .web import page

PARTS = {
    "profile": {"title": "Roles and skills", "for": "to score jobs", "path": profile_path, "load": load_profile,
                "read": read_profile, "example": "profile.example.toml"},
    "facts": {"title": "Facts for letters", "for": "to write drafts", "path": cv_path, "load": load_cv,
              "read": read_cv, "example": "cv.example.toml"},
    "answers": {"title": "Answers for forms", "for": "ready to paste, if you want them", "path": answers_path,
                "load": load_answers, "read": read_answers, "example": "answers.example.toml"},
}
MISTAKES = (ProfileError, CVError, AnswersError)
router = APIRouter(include_in_schema=False, dependencies=[Depends(require_session)])


def current(part):
    """What is saved now, or the example to start from."""
    for path in (part["path"](), ROOT / part["example"]):
        try:
            return path.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeDecodeError):
            continue
    return ""


def problem_with(part):
    try:
        part["load"]()
        return ""
    except MISTAKES as error:
        return str(error).removesuffix(" on the Profile page")


def save(path, text):
    """The new file takes the place of the old one in one step, so a crash cannot leave half of it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    new = path.with_name(f"{path.name}.{secrets.token_hex(4)}")
    try:
        with open(new, "x", encoding="utf-8", newline="\n", opener=lambda p, flags: os.open(p, flags, 0o600)) as file:
            file.write(text)
        os.replace(new, path)
    finally:
        Path(new).unlink(missing_ok=True)


def show(request, status=200, saved="", typed=None, refused=None):
    boxes = [{"name": name, "title": part["title"], "for": part["for"],
              "text": (typed or {}).get(name) or current(part),
              "problem": (refused or {}).get(name) or problem_with(part), "refused": name in (refused or {}),
              "saved": name == saved} for name, part in PARTS.items()]
    return page(request, "profile.html", status, boxes=boxes, roles=list(ROLES), skills=sorted(SKILLS, key=str.lower))


@router.get("/profile")
def profile_page(request: Request, saved: str = ""):
    return show(request, saved=saved)


@router.post("/profile/{name}")
def save_part(request: Request, name: str, text: Annotated[str, Form(max_length=60_000)] = ""):
    part = PARTS.get(name)
    if part is None:
        return page(request, "missing.html", 404)
    text = text.replace("\r\n", "\n").strip() + "\n"
    try:
        part["read"](text)
    except MISTAKES as error:
        return show(request, 422, typed={name: text}, refused={name: str(error).removesuffix(" on the Profile page")})
    save(part["path"](), text)
    return RedirectResponse(f"/profile?saved={name}", 303)
