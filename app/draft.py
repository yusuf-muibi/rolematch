"""Writes an email and a cover letter for one job from the CV facts. No AI, so nothing can be made up:
every claim is a line from private/cv.toml or private/profile.toml. Nothing is sent.

Print one with: python -m app.draft JOB_NUMBER"""
import argparse
import re
import sys

from pydantic import BaseModel
from sqlalchemy.orm import Session

from .advert import read_advert
from .cv import CVError, load_cv
from .how_to_apply import for_job
from .match import score
from .profile import ProfileError, in_words, load_profile

MOST_FACTS = 4  # more than this reads like a list, not a letter
FIELDS = {"backend_engineer": "backend engineering", "ai_engineer": "AI engineering",
          "data_scientist": "data science",
          "data_analyst": "data analysis", "business_analyst": "business analysis",
          "project_manager": "project management", "frontend_engineer": "front end development"}


class Draft(BaseModel):
    send_to: str = ""
    copy_to: str = ""
    subject: str
    email: str
    cover_letter: str
    checks: list[str]  # what to look at before using it


def listing(words):
    words = list(words)
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]


def _choose(cv, needs):
    """The facts that show the most of what the advert asks for, without repeating a skill."""
    places = [*cv.work, *cv.projects]
    left = [(place, fact) for place in places for fact in place.facts]
    open_needs, chosen = list(needs), []

    def worth(pair):
        return sum(2 if n.required else 1 for n in open_needs if pair[1].shows & set(n.skills))

    while left and len(chosen) < MOST_FACTS:
        best = max(left, key=worth)  # equal ones keep the order of the file
        if not worth(best):
            break
        left.remove(best)
        chosen.append(best)
        open_needs = [n for n in open_needs if not best[1].shows & set(n.skills)]
    relevant = len(chosen)
    if not chosen:
        chosen = left[:2]
    best = chosen[0]
    order = {id(fact): n for n, (_, fact) in enumerate((p, f) for p in places for f in p.facts)}
    return best, sorted(chosen, key=lambda pair: order[id(pair[1])]), relevant


def _sentence(place, fact, again=False):
    if again:
        return f"I also {fact.did}."
    if hasattr(place, "company"):
        return f"As {place.title} at {place.company}, I {fact.did}."
    return f"For the project {place.name}, I {fact.did}."


def _paragraphs(chosen):
    """One paragraph for each job or project."""
    out, last = [], None
    for place, fact in chosen:
        if place is last:
            out[-1] += " " + _sentence(place, fact, again=True)
        else:
            out.append(_sentence(place, fact))
            if getattr(place, "link", ""):
                out[-1] += f" You can see it at {place.link}."
        last = place
    return out


def _years(profile, job):
    years = next((r.years for r in profile.roles if r.name == job.role), 0)
    if years < 1:
        return ""
    return f"I have {in_words(years)} of experience in {FIELDS[job.role]}."


def _in_a_sentence(skill):
    """'Data visualisation' is written small in the middle of a sentence. Names such as Power BI and Hugging Face stay as they are."""
    ordinary = re.fullmatch(r"[A-Z][a-z]+(?: [a-z]+)+", skill) or skill in ("Budgeting", "Microservices", "Monitoring", "Statistics")
    return skill[0].lower() + skill[1:] if ordinary else skill


def _skills(match):
    """Only what the profile lists, and learning is called learning."""
    known, learning = [], []
    for found in match.matches:
        group = learning if found.level == "learning" else known
        if found.shown_by not in group:
            group.append(found.shown_by)
    out = []
    if known:
        out.append(f"Relevant to your advert, I have worked with {listing(map(_in_a_sentence, known[:8]))}.")
    if learning:
        out.append(f"I am currently learning {listing(map(_in_a_sentence, learning[:4]))}.")
    return " ".join(out)


def write_draft(job, profile, cv):
    advert, match = read_advert(job.title, job.description, job.years_min), score(job, profile)
    best, chosen, relevant = _choose(cv, advert.needs)
    company = job.company or "your company"
    apply = f"I am applying for the {job.title} position at {company}."
    years, skills = _years(profile, job), _skills(match)
    sign = "\n".join(["Kind regards,", cv.name, *cv.contact])

    email = "\n\n".join(filter(None, [
        "Dear Hiring Team,", " ".join(filter(None, [apply, years])), _sentence(*best), skills,
        "I would welcome the chance to talk about the role.", sign]))
    degree = f"I hold a {cv.education[0].award} from {cv.education[0].school}." if cv.education else ""
    letter = "\n\n".join(filter(None, [
        "Dear Hiring Team,", " ".join(filter(None, [apply, years])), *_paragraphs(chosen),
        " ".join(filter(None, [skills, degree])),
        "I would welcome the chance to talk about how I can help your team. Thank you for your time.", sign]))

    how = for_job(job, cv.name)
    if how.way == "email":
        checks = [f"Attach: {', '.join(how.attach)}."]
        if not how.subject:
            checks.append("The advert asks for no special subject, so this one is rolematch's own.")
    elif how.way == "site":
        checks = [f"They take applications on {how.site or 'a website'}, so copy what you need from here."]
    elif how.unread:
        checks = []
    else:
        checks = ["The advert does not say clearly how to apply, so open it before you send anything."]
    checks += [f"{check}." for check in how.checks]
    if not relevant:
        checks.append("No fact in your CV file shows a skill this advert names, so the first ones were used.")
    unlisted = {s for _, fact in chosen for s in fact.shows} & {s for n in advert.needs for s in n.skills}
    unlisted = sorted(s for s in unlisted if profile.level_of(s)[0] is None)
    gaps = [g.skill for g in match.gaps if not set(g.skill.split(" or ")) & set(unlisted)]
    if gaps:
        checks.append("Not claimed, because your profile does not list them: " + ", ".join(gaps))
    if unlisted:
        checks.append("Your CV facts show these but your profile does not list them: " + ", ".join(unlisted))
    if match.unknown:
        checks.append("The advert also requires these, which rolematch does not know: " + ", ".join(match.unknown))
    checks += match.warnings
    return Draft(send_to=", ".join(how.to), copy_to=", ".join(how.copy),
                 subject=how.subject or f"Application for {job.title}: {cv.name}", email=email, cover_letter=letter, checks=checks)


def write_follow_up(job, subject, applied_on, cv):
    """(subject, text) of a short, polite reminder about an application already sent."""
    text = "\n\n".join([
        "Dear Hiring Team,",
        f"I applied for the {job.title} position at {job.company or 'your company'} on "
        f"{applied_on.day} {applied_on:%B %Y}. I am still interested and would like to ask if there is any news. "
        "Please tell me if you need anything else from me.",
        "\n".join(["Kind regards,", cv.name, *cv.contact])])
    return f"Following up: {subject}", text


def main(argv=None):
    from .db import get_engine
    from .models import Job

    parser = argparse.ArgumentParser(description="Draft an email and cover letter for one job. Nothing is sent.")
    parser.add_argument("job", type=int, help="the number in the job's dashboard address")
    number = parser.parse_args(argv).job
    try:
        profile, cv = load_profile(), load_cv()
    except (ProfileError, CVError) as error:
        print(error)
        return 1
    with Session(get_engine()) as session:
        job = session.get(Job, number) if 0 < number < 2**31 else None
        if job is None:
            print("Job not found")
            return 1
        draft = write_draft(job, profile, cv)
    if draft.send_to:
        print(f"TO\n{draft.send_to}" + (f"\nCopy to: {draft.copy_to}" if draft.copy_to else "") + "\n\n")
    print(f"EMAIL\nSubject: {draft.subject}\n\n{draft.email}\n\n\nCOVER LETTER\n\n{draft.cover_letter}\n\n\nCHECK FIRST")
    for check in draft.checks:
        print(f"* {check}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
