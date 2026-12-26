"""Reads how an advert wants to be answered: by email, to whom and under which subject, or on a website.

Plain rules, no AI. A wrong address would send a CV to a stranger, so when unsure it says so and shows the advert's words."""
import re
from dataclasses import dataclass, replace
from difflib import get_close_matches

HEADING = re.compile(r"^\W*(?:method|mode) of application\b\W*|^\W*how to apply\b\W*|^\W*application (?:method|process|instructions?|procedure)\b\W*"
                     r"|^\W*to apply\W*$", re.I)
LONGEST = 1500

ADDRESS = re.compile(r"(?<![\w.+-])[\w+-]+(?:\.[\w+-]+)*@(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,24}(?![\w-])", re.I)
SEND = re.compile(r"\b(?:send|forward|e-?mail(?:ed)?|mail|submit|apply|application|cvs?|resumes?|résumés?)\b", re.I)
# An address for help or complaints is not where applications go, even when the sentence mentions applying.
NEVER = re.compile(r"\b(?:accommodat\w+|adjustments?|disabilit\w+|accessib\w+|privacy|personal data|data protection|gdpr|fraud\w*|scams?|phishing"
                   r"|impersonat\w+|suspicious|complaints?|unsubscribe|agenc(?:y|ies)|recruiters?)\b", re.I)
QUESTIONS = re.compile(r"\b(?:enquir\w+|inquir\w+|questions?|queries)\b", re.I)
HELP_DESK = re.compile(r"^(?:accommodat\w*|accessib\w*|adjustments?|privacy|dpo|gdpr|legal|support|help|security|abuse|fraud\w*|press|media|no-?reply)[\w.+-]*@", re.I)
COPY = re.compile(r"\b(?:cc|copy(?:ing)?|copied)\b[^@.\n]{0,40}$", re.I)

QUOTES = "\"“”‘’'"
SUBJECT = "(?:subject|title)(?: line| heading)?(?: of (?:the |your )?(?:e-?mail|mail|message|application))?"
SUBJECT_RULES = [re.compile(pattern, re.I) for pattern in (
    rf"\bsubject\b[^.\n{QUOTES}]{{0,60}}[{QUOTES}]([^\n{QUOTES}]{{3,140}})[{QUOTES}]",
    rf"[{QUOTES}]([^\n{QUOTES}]{{3,140}})[{QUOTES}]\s*(?:as|in|on)\s+(?:the |your )?(?:e-?mail |mail )?{SUBJECT}",
    rf"\b(?:using|with|use|stating|state|quoting|quote|indicating|indicate|put|including)\s+(?:the |your )?([^.\n,;:]{{3,90}}?)\s+(?:as|in|on)\s+(?:the |your )?(?:e-?mail |mail )?{SUBJECT}\b",
    r"\bsubject(?: line| heading)?(?: of (?:the |your )?(?:e-?mail|mail|message|application))?\s*(?::|should (?:be|read)|must (?:be|read)|as|=)\s*:?\s*([^.\n;]{3,110})",
)]
JOB_WORDS = r"(?:job|role|position|vacancy|post)"
A_TITLE = re.compile(rf"(?:the |your )?(?:(?:relevant|exact|specific|correct|appropriate|respective|desired|preferred) )?(?:title of (?:the )?{JOB_WORDS}|{JOB_WORDS}(?: (?:title|name|position|role))?|title)"
                     r"(?: (?:you are |you['’]re |being |to be )?(?:applied|applying) for| of interest)?", re.I)
A_NAME = re.compile(r"(?:the |your )?(?:applicant['’]?s? |candidate['’]?s? )?(?:full |first and last )?names?(?: in full)?", re.I)
TITLE_WORDS = ("position", "title", "role", "vacancy", "name", "applied", "applying", "desired", "preferred", "relevant")
A_BLANK = re.compile(r"[\[(<{]\s*([^\[\](){}<>]{2,60}?)\s*[\])>}]")
BETWEEN = re.compile(r"(\s+[-–—|/:,]\s+|\s*[|/]\s*|\s+and\s+)", re.I)

ATTACH = (("cover letter", r"\b(?:cover|application|motivation) letters?\b"), ("portfolio", r"\bportfolios?\b"),
          ("certificates", r"\b(?:certificates|credentials|certifications)\b"),
          ("passport photograph", r"\bpassport photo(?:graph)?s?\b"), ("supporting documents", r"\bsupporting documents?\b"),
          ("references", r"\breferences\b"))
SALARY = re.compile(r"\b(?:salary expectations?|expected salary|current salary)\b", re.I)
MONEY = re.compile(r"\b(?:application|processing|registration|training|form) fees?\b|\bpay(?:ment)? of\b", re.I)
FREE_MAIL = re.compile(r"@(?:gmail|yahoo|hotmail|outlook|ymail|aol)\.", re.I)
SITE = re.compile(r"\b(?:on|at|via|through|visit|to)\s+(?:the |our )?(?:https?://)?((?:[a-z0-9-]+\.)+[a-z]{2,24})(?:/\S*)?", re.I)
ONLINE = re.compile(r"\b(?:click|link|online|portal|website|career page|careers page|fill (?:in |out )?(?:the |this )?form|google form)\b", re.I)
GOOGLE_FORM = re.compile(r"^(?:docs\.google\.com|forms\.gle)$", re.I)


@dataclass(frozen=True)
class HowTo:
    way: str = ""  # email, site, or empty when the advert does not say clearly
    to: tuple[str, ...] = ()
    copy: tuple[str, ...] = ()
    subject: str = ""  # as asked for, with this job's title in it
    attach: tuple[str, ...] = ("CV",)
    site: str = ""
    said: str = ""  # the advert's own words
    checks: tuple[str, ...] = ()
    unread: bool = False  # the site does tell, but this advert was stored before rolematch looked


def section_in(description):
    """The part of a description that tells how to apply."""
    lines = [line.strip() for line in description.split("\n")]
    for number, line in enumerate(lines):
        heading = HEADING.match(line)
        if heading:
            rest = [line[heading.end():], *lines[number + 1:number + 13]]
            return "\n".join(part for part in rest if part)[:LONGEST].strip()
    # No heading, so only the sentences that give an address and talk about applying.
    return "\n".join(line for line in lines if ADDRESS.search(line) and SEND.search(line))[:LONGEST]


def _addresses(text):
    to, copy = [], []
    for line in text.split("\n"):
        # One sentence at a time, because "Send your CV to a@. For help, write to b@" gives two very different addresses.
        for match in ADDRESS.finditer(line):
            before = max(line.rfind(end, 0, match.start()) for end in (". ", "! ", "; "))  # a question belongs to its answer
            after = re.search(r"[.!?;](?:\s|$)", line[match.end():])
            sentence = line[max(before, 0):match.end() + (after.start() if after else len(line))]
            address = match[0].lower()
            if NEVER.search(sentence) or HELP_DESK.match(address):
                continue
            if QUESTIONS.search(sentence) and not re.search(r"\b(?:cvs?|resumes?|résumés?)\b", sentence, re.I):
                continue
            if address not in to + copy:
                (copy if to and COPY.search(line[:match.start()]) else to).append(address)
    return tuple(to[:3]), tuple(copy[:3])


def _piece(words, title, name):
    bare = words.strip().strip(QUOTES)
    if not A_TITLE.fullmatch(bare) and len(bare.split()) <= 7:
        # Adverts are typed in a hurry: "postion tittle" means the position title. A phrase with other words in it still never matches.
        bare = " ".join((get_close_matches(w.lower(), TITLE_WORDS, 1, 0.8) or [w])[0] if len(w) > 4 else w for w in bare.split())
    if A_TITLE.fullmatch(bare):
        return title
    if A_NAME.fullmatch(bare):
        return name or "[your name]"
    return None


def _subject(text, title, name):
    for number, rule in enumerate(SUBJECT_RULES):
        found = rule.search(text)
        if not found:
            continue
        words = re.sub(r"\s+", " ", found[1]).strip(f" {QUOTES}").rstrip(".,;")
        whole = _piece(words, title, name)
        if whole:
            return whole[:300]
        words = A_BLANK.sub(lambda blank: _piece(blank[1], title, name) or f"[{blank[1]}]", words)
        parts = BETWEEN.split(words)
        # "Job title and location": the parts that are not filled in stay in brackets, to be seen.
        filled = [_piece(p, title, name) or p if n % 2 == 0 else p for n, p in enumerate(parts)]
        if filled != parts:
            filled = [f"[{p.strip()}]" if n % 2 == 0 and re.fullmatch(r"(?:the |your |preferred )*(?:location|city|state|phone number|years? of experience)", p.strip(), re.I)
                      else p for n, p in enumerate(filled)]
        elif number == 2 and re.fullmatch(r"[a-z' ]+", words):
            return f"[{words[:298]}]"  # not in quotes and all in small letters, so it describes the subject and is not one
        return "".join(filled)[:300]
    return ""


def how_to_apply(title, description="", section=None, name=""):
    """`section` is what the site itself shows under "how to apply". Without it, the description is searched."""
    said = (section or section_in(description or "")).strip()[:LONGEST]
    if not said:
        return HowTo()
    to, copy = _addresses(said)
    hosts = [host.lower() for host in SITE.findall(ADDRESS.sub(" ", said))]
    site = next((host for host in hosts if "myjobmag" not in host), "")
    checks = []
    if MONEY.search(said):
        checks.append("The advert mentions a payment. Real employers do not charge applicants, so check who this is first")
    if to and FREE_MAIL.search(to[0]):
        checks.append(f"{to[0]} is a free email address, not the company's own, so check the employer first")
    if SALARY.search(said):
        checks.append("They ask for your salary expectation, so add it")
    if "email protected" in said.replace("\xa0", " ") and not to:
        checks.append("The site hides the email address, so open the advert to see it")
    subject = _subject(said, title, name) if to else ""
    if "[" in subject and "]" in subject:
        checks.append("Fill in the part of the subject that is in brackets")
    attach = ("CV", *(what for what, pattern in ATTACH if re.search(pattern, said, re.I)))
    way = "email" if to else "site" if site or ONLINE.search(said) else ""
    return HowTo(way=way, to=to, copy=copy, subject=subject, attach=attach,
                 site="a Google form" if GOOGLE_FORM.match(site) else site, said=said, checks=tuple(checks))


def for_job(job, name=""):
    how = how_to_apply(job.title, job.description, job.apply_text, name)
    if not how.way and job.apply_text is None and job.listings:
        from .sources import SOURCES  # here, because the sites use this module too
        if any(SOURCES[listing.source].tells_how for listing in job.listings if listing.source in SOURCES):
            return replace(how, unread=True, checks=("rolematch has not read yet how this employer wants to be answered. It will on one of its next visits "
                                                     "to the site. Until then, open the advert to see",))
        # These sites send you on to the employer from their own page, so the link is the answer.
        return replace(how, way="site", site=SOURCES[job.listings[0].source].credit)
    return how
