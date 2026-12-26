"""Scores a job out of 100 against the CV profile and says why.

See the best matches with: python -m app.match"""
import argparse
import sys

from pydantic import BaseModel
from sqlalchemy.orm import Session

from .advert import DEGREES, read_advert
from .profile import LEVELS, ProfileError, in_words, load_profile
from .text import key
from .unknown import CERTIFICATE

SKILLS, EXPERIENCE, ROLE, REACH, DEGREE = 50, 25, 10, 10, 5  # adds up to 100
ENOUGH_SKILLS = 4  # with fewer named, the advert says too little to be sure
CLOSED_LIMIT = 20  # a perfect job that shuts Nigeria out is still no use
UNKNOWN_LIMIT = 1 / 3  # when this share of what is asked is not recognised, the score is a guess
REACH_SHARE = {"nigeria": 1, "open": 1, "check": 0.5, "relocation": 0.4, "closed": 0}


class Part(BaseModel):
    name: str
    points: int
    out_of: int
    reason: str


class Found(BaseModel):
    skill: str
    level: str
    shown_by: str  # the profile skill that proves it
    required: bool


class Gap(BaseModel):
    skill: str
    required: bool


class Match(BaseModel):
    score: int
    certainty: str  # good or low
    doubts: list[str]  # why the certainty is low
    parts: list[Part]
    matches: list[Found]
    gaps: list[Gap]
    unknown: list[str]  # required by the advert, but not something rolematch can compare
    warnings: list[str]


def _part(name, share, out_of, reason):
    return Part(name=name, points=int(out_of * share + 0.5), out_of=out_of, reason=reason)


def _skills(profile, needs, unknown):
    matches, gaps, got, total = [], [], 0.0, 0.0
    for need in needs:
        weight = 1.0 if need.required else 0.5
        total += weight
        level, proof, skill = max(((*profile.level_of(s), s) for s in need.skills),
                                  key=lambda found: LEVELS.get(found[0], 0))
        if level is None:
            gaps.append(Gap(skill=need.label, required=need.required))
            continue
        got += weight * LEVELS[level]
        matches.append(Found(skill=skill, level=level, shown_by=proof, required=need.required))
    share = got / total if total else 0
    known = min(1, total / ENOUGH_SKILLS)
    # One match out of one is not proof of a perfect fit, so thin adverts stay near the middle.
    share = share * known + 0.5 * (1 - known)
    # Nobody can tell whether you have what is not recognised. It counts as half, and never lifts a score.
    share = min(share, (share * total + 0.5 * len(unknown)) / (total + len(unknown))) if total else share
    if not needs:
        reason = "The advert names no skill that rolematch knows"
    else:
        reason = f"You have {len(matches)} of the {len(needs)} skills named"
        if known < 1:
            reason += ". Few are named, so this part stays near the middle"
        if unknown:
            reason += f". {len(unknown)} more not recognised"
    return _part("skills", share, SKILLS, reason), matches, gaps


def _experience(role, advert):
    if role is None:
        return _part("experience", 0, EXPERIENCE, "This kind of role is not in your profile")
    if advert.years is None:
        return _part("experience", 0.5, EXPERIENCE, "The advert does not say how many years it wants")
    share = 1 if role.years >= advert.years else role.years / advert.years
    return _part("experience", share, EXPERIENCE,
                 f"Wants {in_words(advert.years) if advert.years else 'no experience'} ({advert.years_reason}), "
                 f"you have {in_words(role.years)}")


def _unknown(job, advert):
    """Leaves out the employer's own name and the place, which adverts also write with capitals."""
    own = set(key(f"{job.company} {job.location}").split())
    return [u for u in advert.unknown if not set(key(u).split()) <= own]


def _doubts(advert, unknown):
    out = []
    if len(advert.needs) < ENOUGH_SKILLS:
        out.append("The advert names few skills")
    if advert.years is None:
        out.append("The advert does not say how many years it wants")
    certificates = [u for u in unknown if CERTIFICATE.search(u)]
    if certificates:
        out.append("It requires a certificate that rolematch does not know: " + ", ".join(certificates))
    elif unknown and len(unknown) >= UNKNOWN_LIMIT * (len(advert.needs) + len(unknown)):
        out.append("Much of what it requires is not known to rolematch")
    return out


def score(job, profile):
    advert = read_advert(job.title, job.description, job.years_min)
    order = profile.wants
    role = profile.roles[order.index(job.role)] if job.role in order else None

    unknown = _unknown(job, advert)
    skills, matches, gaps = _skills(profile, advert.needs, unknown)
    experience = _experience(role, advert)
    place = order.index(job.role) if role else None
    wanted = _part("role", 1 - 0.1 * place if role else 0, ROLE,
                   f"Number {place + 1} on your list of roles" if role else "Not on your list of roles")
    reach = _part("reach", REACH_SHARE[job.reach], REACH, job.reach_reason)
    if advert.degree is None:
        degree = _part("degree", 1, DEGREE, "No degree is asked for")
    else:
        enough = DEGREES.index(profile.degree) >= DEGREES.index(advert.degree)
        degree = _part("degree", enough, DEGREE, f"Asks for: {advert.degree}. You have: {profile.degree}")

    parts = [skills, experience, wanted, reach, degree]
    total = sum(p.points for p in parts)
    warnings = []
    if job.reach == "closed":
        total = min(total, CLOSED_LIMIT)
        warnings.append(f"Not open to Nigeria, so the score cannot pass {CLOSED_LIMIT}")
    if role and advert.years is not None and role.years < advert.years / 2:
        warnings.append("Asks for more than twice your years of experience")
    doubts = _doubts(advert, unknown)
    return Match(score=total, certainty="low" if doubts else "good", doubts=doubts, parts=parts,
                 matches=matches, gaps=gaps, unknown=unknown, warnings=warnings)


def rank(jobs, profile):
    """Best first. Equal scores keep the order they came in."""
    return sorted(((job, score(job, profile)) for job in jobs), key=lambda pair: -pair[1].score)


def main(argv=None):
    from .db import get_engine, utcnow
    from .queries import open_jobs

    parser = argparse.ArgumentParser(description="Show the jobs that fit the CV profile best.")
    parser.add_argument("--top", type=int, default=10, help="how many to show (default 10)")
    top = max(1, parser.parse_args(argv).top)
    try:
        profile = load_profile()
    except ProfileError as error:
        print(error)
        return 1
    with Session(get_engine()) as session:
        ranked = rank(session.scalars(open_jobs(utcnow(), roles=profile.wants)), profile)
        for job, match in ranked[:top]:
            note = "  (low certainty)" if match.certainty == "low" else ""
            print(f"{match.score:3}  {job.title}, {job.company}{note}")
            print("     Has:  " + (", ".join(m.skill for m in match.matches) or "nothing found"))
            print("     Gaps: " + (", ".join(g.skill + ("" if g.required else " (optional)") for g in match.gaps)
                                   or "none found"))
            if match.unknown:
                print("     Not recognised, check yourself: " + ", ".join(match.unknown))
            for part in match.parts:
                print(f"     {part.points:2}/{part.out_of:<2} {part.name}: {part.reason}")
            for warning in match.warnings:
                print(f"     Warning: {warning}")
            print(f"     {job.listings[0].url}\n")
    print(f"{len(ranked)} open jobs scored, in the roles on your list")
    return 0


if __name__ == "__main__":
    sys.exit(main())
