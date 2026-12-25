"""Reads what an advert asks for: skills, years and degree. Plain rules, no AI."""
import re
from dataclasses import dataclass
from functools import lru_cache

from .skills import KINDS, skills_in
from .unknown import unknown_in

DEGREES = ("none", "diploma", "bachelor", "master", "doctorate")

OPTIONAL = re.compile(
    r"\bnice.to.haves?\b|\bbonus\b|\bpreferr?ed\b|\bpreferably\b|\badvantage(?:ous)?\b|\bdesirable\b|\bis a plus\b"
    r"|\ba (?:big |huge |strong )?plus\b|\bpluses\b|\bgood to have\b|\bideally\b|\boptional\b", re.I)
HEADING = re.compile(
    r"^\W*(?:(?:key|main|core|job|minimum|basic|the|your|our|essential|required|technical|other|additional)\s+)*"
    r"(?:requirements?|responsibilit(?:y|ies)|duties|tasks|qualifications?|skills?|experience(?! (?:with|in|of))|education"
    r"|about|role|position|mission|profile|what|who|looking for|must.haves?|summary|overview)\b", re.I)
# Everything under these headings is asked for, even without words such as "experience with".
ASKED = re.compile(r"\b(?:requirements?|qualifications?|certifications?|skills?|experience|must.haves?|looking for|profile"
                   r"|tools|technologies|tech stack|about you|who you are|you(?:['’]ll| will| must)? (?:have|bring|need|know))\b", re.I)
# Nothing after these headings is asked of the applicant.
NOT_ASKED = re.compile(r"^\W*(?:(?:our|the|your|company|employee|perks and)\s+)*(?:benefits?|perks|compensation|what we offer"
                       r"|we offer|how to apply|method of application)\b", re.I)
CHOICE = re.compile(r"\bor\b|\bone of\b|\bany of\b|\bsuch as\b|\be\.?g\b|\bsimilar\b|\bequivalent\b|\bat least one\b|\w/\w"
                    r"|\([^()]*,[^()]*\)", re.I)

WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}
NUMBER = r"(\d{1,2}|" + "|".join(WORDS) + r")"
YEARS = re.compile(
    r"\b" + NUMBER + r"\s*(?:\(\s*\w{1,5}\s*\)\s*)?\+?\s*(?:(?:-|–|—|to)\s*" + NUMBER + r"\s*\+?\s*)?"
    r"(?:years?|yrs?)\b['’]?", re.I)
# "Over 30 years of experience serving clients" describes the employer, not the applicant.
EMPLOYER = re.compile(
    r"^\W*(?:our|founded|established|with (?:over|more than))\b|\bwe(?: have|['’]ve| bring| are an? (?!looking|seeking))"
    r"|\bour (?:company|firm|team|clients?)\b|\b(?:company|firm|team) (?:that|which|who|with|of)\b", re.I)
MOST_YEARS = 15

# Used only when the advert states no number.
TITLE_YEARS = (
    (re.compile(r"\b(?:principal|staff|head|chief|director)\b", re.I), 8),
    (re.compile(r"\b(?:lead|manager iii|architect)\b", re.I), 6),
    (re.compile(r"\b(?:senior|sr)\b", re.I), 5),
    (re.compile(r"\b(?:intern|graduate|trainee|entry.level|junior|assistant|associate)\b", re.I), 0),
)
DEGREE_WORDS = (
    ("diploma", re.compile(r"\bOND\b|\bNCE\b|\bordinary national diploma\b")),
    ("bachelor", re.compile(r"\bbachelor|\bb\.? ?sc\b|\bb\.? ?tech\b|\bb\.? ?eng\b|\bhnd\b|\bfirst degree\b"
                            r"|(?<!master’s )(?<!master's )(?<!masters )(?<!master )\bdegree in\b|\buniversity degree\b", re.I)),
    ("master", re.compile(r"\bmaster['’]?s\b|\bmasters? degree\b|\bm\.? ?sc\b|\bmba\b", re.I)),
    ("doctorate", re.compile(r"\bph\.? ?d\b|\bdoctorate\b", re.I)),
)


@dataclass(frozen=True)
class Need:
    """One thing asked for. Several names mean any one of them is enough."""
    skills: tuple[str, ...]
    required: bool

    @property
    def label(self):
        return " or ".join(self.skills)


@dataclass(frozen=True)
class Advert:
    needs: tuple[Need, ...]
    years: int | None
    years_reason: str
    degree: str | None
    unknown: tuple[str, ...] = ()  # required, but not in skills.py


def _lines(description):
    """Each sentence, whether it is required or only a wish, and whether it sits in a list of requirements."""
    wishes = ignored = asked = False
    for line in description.split("\n"):
        line = line.strip()
        if not line:
            continue
        # "Skills: Python" is a heading and a request on one line.
        if (len(line) <= 60 and len(line.split()) <= 7 and not line.endswith(".")
                and (not skills_in(line) or re.match(r"[\w ]+:", line))):
            if NOT_ASKED.search(line):
                ignored = True
            elif OPTIONAL.search(line.split(":")[0]):
                wishes, ignored = True, False
            elif HEADING.search(line):
                wishes = ignored = False
                asked = bool(ASKED.search(line))
            elif not wishes and line.endswith(":"):
                asked = bool(ASKED.search(line))
        if ignored:
            continue
        # Judge "Python is required. Go is a plus." one piece at a time.
        for part in re.split(r"(?<=[a-z)\d]\.) +(?=[A-Z])|; *|, +(?=ideally\b|preferably\b)", line):
            yield part, not (wishes or OPTIONAL.search(part)), asked


def _is_choice(line):
    return bool(CHOICE.search(re.sub(r"ci ?/ ?cd|tcp ?/ ?ip|and/or", " ", line, flags=re.I)))


def _needs(title, lines):
    found = {}  # skills asked for: is it required?
    for line, required in [(title, True), *(part[:2] for part in lines)]:
        names = skills_in(line)
        if any(pattern.search(line) for _, pattern in DEGREE_WORDS):
            names = [n for n in names if n != "Statistics"]  # a subject studied, not a skill
        choice_given = _is_choice(line)
        kinds = {}
        for name in names:
            kinds.setdefault(KINDS[name], []).append(name)
        for group in kinds.values():
            choices = [tuple(sorted(group))] if len(group) > 1 and choice_given else [(n,) for n in group]
            for choice in choices:
                found[choice] = found.get(choice, False) or required
    # "Python or Go" adds nothing when Python is asked for on its own as well.
    alone = {choice[0]: required for choice, required in found.items() if len(choice) == 1}
    kept = [Need(choice, required) for choice, required in found.items()
            if len(choice) == 1 or not any(n in alone and alone[n] >= required for n in choice)]
    return tuple(sorted(kept, key=lambda n: not n.required))


def _number(text):
    return WORDS.get(text.lower()) or int(text)


def _years(title, lines):
    asked = []
    for line, required, _ in lines:
        if not required or EMPLOYER.search(line):
            continue
        for match in YEARS.finditer(line):
            around = line[max(0, match.start() - 40): match.end() + 80]
            if re.search(r"\bexperience\b|\bminimum\b|\bat least\b|\byou have\b|\bworking (?:with|in|as)\b", around, re.I):
                low = _number(match.group(1))
                if low <= MOST_YEARS:
                    asked.append(low)
    if asked:
        # "5 years in software, 2 with Python" asks for 5 years overall.
        return max(asked), "stated in the advert"
    for pattern, years in TITLE_YEARS:
        if pattern.search(title):
            return years, "guessed from the job title"
    return None, ""


def _degree(lines):
    """The lowest degree accepted, since "BSc or MSc" lets a BSc in."""
    named = {level for line, required, _ in lines if required
             for level, pattern in DEGREE_WORDS if pattern.search(line)}
    return min(named, key=DEGREES.index) if named else None


def _unknown(lines):
    """Requirements that skills.py does not cover. Leaving them out in silence would make a poor fit look good."""
    found, seen = [], set()
    for line, required, asked in lines:
        if not required or EMPLOYER.search(line):
            continue
        studied = any(pattern.search(line) for _, pattern in DEGREE_WORDS)
        for names in unknown_in(line, asked, _is_choice(line), studied):
            new = [n for n in names if n.lower() not in seen]
            seen.update(n.lower() for n in names)
            if len(new) == len(names):  # a choice that includes something already listed adds nothing
                found.append(" or ".join(names))
    return tuple(found)


@lru_cache(maxsize=5000)
def read_advert(title, description, years_min=None):
    lines = list(_lines(description))
    years, reason = (years_min, "stated by the job site") if years_min is not None else _years(title, lines)
    return Advert(_needs(title, lines), years, reason, _degree(lines), _unknown(lines))
