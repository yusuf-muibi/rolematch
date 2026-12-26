"""The page where the user writes who they are, so nobody has to find a file. On a server there is no other way in."""
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Request, Response, UploadFile
from fastapi.responses import RedirectResponse

from . import applications, backup, gemini, gmail, second_step
from .answers import AnswersError, answers_path, load_answers, read_answers
from .auth import cookie_settings, require_session
from .cv import CVError, cv_path, load_cv, read_cv
from .files import save
from .attachments import ANY, LARGEST, FileError, cvs, keep_cv, remove_cv
from .profile import ROOT, ProfileError, load_profile, profile_path, read_profile
from .roles import ROLES
from .skills import SKILLS
from .web import HEADERS, page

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


def show(request, status=200, saved="", typed=None, refused=None, trouble=None, new_secret=""):
    boxes = [{"name": name, "title": part["title"], "for": part["for"],
              "text": (typed or {}).get(name) or current(part),
              "problem": (refused or {}).get(name) or problem_with(part), "refused": name in (refused or {}),
              "saved": name == saved} for name, part in PARTS.items()]
    return page(request, "profile.html", status, boxes=boxes, trouble=trouble or {}, saved=saved, new_secret=new_secret,
                secret_link=second_step.link(new_secret), second=bool(second_step.settings().get("secret")), can_bring_in=backup.database_file() is not None, gmail=gmail.address(),
                morning=bool(gmail.settings().get("morning")), has_client=bool(gmail.settings().get("client_id")), back_to=gmail.redirect_for(request.url), cvs=cvs(), has_gemini=bool(gemini.key()), gemini_keys=gemini.KEYS, any_role=ANY, roles=list(ROLES), skills=sorted(SKILLS, key=str.lower))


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


def back(saved):
    return RedirectResponse(f"/profile?saved={saved}", 303)


@router.post("/gmail/client")
def add_client(request: Request, file: Annotated[UploadFile | None, File()] = None):
    try:
        client = gmail.read_client(file.file.read(100_000) if file else b"", gmail.redirect_for(request.url))
    except gmail.GmailError as error:
        return show(request, 422, trouble={"gmail": str(error)})
    if client["client_id"] != gmail.settings().get("client_id"):
        gmail.disconnect()  # a token belongs to the client it was made with
    gmail.keep(**client)
    return back("client")


@router.get("/gmail/connect")
def connect(request: Request):
    try:
        return RedirectResponse(gmail.start(gmail.redirect_for(request.url)), 303)
    except gmail.GmailError as error:
        return show(request, 422, trouble={"gmail": str(error)})


@router.get("/gmail/connected")
def connected(request: Request, state: str = "", code: str = "", error: str = ""):
    try:
        gmail.finish(state, code, error)
    except gmail.GmailError as problem:
        return show(request, 422, trouble={"gmail": str(problem)})
    return back("gmail")


@router.post("/gmail/morning")
def choose_morning(on: Annotated[str, Form()] = ""):
    gmail.keep(morning=on == "yes" or None)
    return back("morning")


@router.post("/gmail/disconnect")
def disconnect():
    gmail.disconnect()
    return back("disconnected")


@router.post("/gemini")
def add_gemini(request: Request, key: Annotated[str, Form(max_length=500)] = ""):
    try:
        gemini.add_key(key)
    except gemini.GeminiError as error:
        return show(request, 422, trouble={"gemini": str(error)})
    return back("gemini")


@router.post("/gemini/remove")
def drop_gemini():
    gemini.remove_key()
    return back("no_gemini")


@router.post("/cv")
def add_cv(request: Request, role: Annotated[str, Form()] = "", file: Annotated[UploadFile | None, File()] = None):
    try:
        keep_cv(role, file.filename if file else "", file.file.read(LARGEST + 1) if file else b"")
    except FileError as error:
        return show(request, 422, trouble={"cv": str(error)})
    return back("cv")


@router.post("/cv/remove")
def drop_cv(role: Annotated[str, Form()] = ""):
    remove_cv(role)
    return back("cv")


@router.get("/backup")
def download():
    name = f"rolematch backup {applications.today().isoformat()}.zip"
    return Response(backup.pack(), media_type="application/zip",
                    headers={**HEADERS, "Content-Disposition": f'attachment; filename="{name}"'})


@router.post("/backup")
def bring_in(request: Request, file: Annotated[UploadFile | None, File()] = None, sure: Annotated[str, Form()] = ""):
    try:
        if sure != "yes":
            raise backup.BackupError("Tick the box first, because this replaces what is here")
        backup.unpack(file.file.read(backup.LARGEST + 1) if file else b"")
    except backup.BackupError as error:
        return show(request, 422, trouble={"backup": str(error)})
    return back("backup")


@router.post("/sign-in/start")
def start_second_step(request: Request):
    """Shows a new secret. It counts only once a code made with it was typed in."""
    return show(request, new_secret=second_step.new_secret())


@router.post("/sign-in/on")
def turn_on_second_step(request: Request, secret: Annotated[str, Form(pattern=r"^[A-Z2-7]{32}$")], code: Annotated[str, Form(max_length=20)] = ""):
    if not second_step.fits(secret, code):
        return show(request, 422, trouble={"sign_in": "That code is not right. Check the time on your phone and try the next one"}, new_secret=secret)
    second_step.keep(secret=secret)
    return back("sign_in")


@router.post("/sign-in/off")
def turn_off_second_step():
    second_step.keep(secret=None)
    return back("sign_in")


@router.post("/sign-in/everywhere")
def leave_everywhere(request: Request):
    second_step.sign_out_everywhere()
    response = RedirectResponse("/login", 303)
    response.delete_cookie(**cookie_settings(request))
    return response
