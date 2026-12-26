"""Finds requirements that skills.py does not know, such as a tool or a certificate.

It cannot say what they are. It only notices names, which adverts write with capitals ("SAP", "Salesforce"),
so the score can admit what it did not compare. Plain words such as "welding" are not noticed."""
import re

from .skills import CERTIFICATES, KINDS, PATTERNS

MOST_NAMES = 4  # in one choice; more than this is a list of examples

# Outside a list of requirements, only what follows words like these is asked of the applicant.
CUE = re.compile(
    r"\b(?:experience (?:with|in|using|of|on|working with)|knowledge (?:of|in)|proficien(?:t|cy) (?:in|with|using)"
    r"|famili?ar(?:ity)? with|expertise (?:in|with)|skilled in|understanding of|background in|certified)\b", re.I)
EXAMPLES = re.compile(r"\b(?:such as|e\.?g\b\.?|like|including)\b", re.I)
SKIP = re.compile(r"https?:|www\.|@|\b(?:reside|resident|residing|based in|located|location|commut\w+|apply|salary)\b", re.I)

CERTIFICATE = re.compile(r"\bcertifi", re.I)
_CAPITAL = r"[A-Z][\w+#.\-]*"
CERTIFICATE_NAME = re.compile(
    rf"\b(?P<title>(?:{_CAPITAL} )?[Cc]ertified(?: {_CAPITAL}){{1,4}})(?: \([A-Z\-]+\))?"
    rf"|\b(?P<name>{_CAPITAL}(?: (?:{_CAPITAL}|\d+)){{0,3}}) (?:certifications?|certificates?|[Cc]ertified)\b")

KNOWN = "\x01"  # stands where a recognised skill was
NAME = re.compile(rf"\bTCP ?/ ?IP\b|{_CAPITAL}(?:&[A-Z]+)?(?: (?:& )?(?:{_CAPITAL}|\d+(?:\.\d+)?\b))*")
# "Apache Kafka", "Azure Data Factory" and "AWS (EC2, S3)" are details of a skill that is already counted.
DETAILS = re.compile(rf"(?:{_CAPITAL} )*{KNOWN}(?: (?:{_CAPITAL}|\d[\w.]*))*(?: ?\([^()]*\))?")

# Written with capitals, but not something to have or to lack.
ORDINARY = set("""
a an the and or of in for with to on at by as is are be we you your our this that if any all must should will can
i strong good excellent proven solid deep basic advanced relevant professional previous prior minimum least
ability able knowledge experience experienced proficiency proficient familiarity familiar understanding expertise
hands-on demonstrated working ideal candidate candidates applicant applicants knowing having using use
skill skills tool tools technology technologies technical requirement requirements qualification qualifications
certification certifications certificate certificates certified education degree degrees bachelor bachelors master
masters diploma university polytechnic school college graduate years year months
communication leadership teamwork analytical analysis problem solving problem-solving time management attention detail
critical thinking interpersonal organisational organizational written verbal presentation negotiation creativity
collaboration integrity adaptability initiative planning development life cycle self-starter player
foundation practitioner intermediate expert
computer science sciences engineering mathematics maths statistics physics economics accounting finance business
administration information systems system software data technology marketing design research operations sales legal
engineer engineers developer developers manager managers analyst analysts scientist specialist architect lead senior
junior mid officer team teams department company client clients customer customers project projects product products
english french spanish german portuguese arabic hausa yoruba igbo pidgin swahili
nigeria nigerian lagos abuja ikeja lekki yaba ibadan kano kaduna port harcourt enugu ogun oyo rivers
africa african ghana kenya europe european asia america american united states kingdom london remote hybrid onsite
monday tuesday wednesday thursday friday saturday sunday january february march april may june july august september
october november december
it ict hr cv kpi api apis ui ux sla sdlc oop b2b b2c saas paas iaas ai bi us usa uk eu emea pm ceo cto cfo coo r&d id
platform platforms required competencies competency staff analytics full stack native assisted artificial intelligence
privacy notice policy equal opportunity employer employers global canada canadian philippine philippines australia india german germany
gpu gpus nsfw & ai-assisted ai-native ai-powered ai-driven ai-first remote-first fast-paced end-to-end cross-functional
nda hmo nysc ond hnd nce bsc b.sc msc m.sc beng b.eng btech b.tech mba phd ph.d waec neco ssce ssc pc mvp roi p&l qa
faq stem gmt wat est utc cet nb ps ok ms mr mrs m.s b.s
""".split())
MAKERS = {"microsoft", "google", "amazon", "apache", "adobe", "ms"}  # nothing on their own


def _ordinary(word):
    word = re.sub(r"['’]s$", "", word.lower()).rstrip(".")
    return word in ORDINARY or (word.endswith("s") and word[:-1] in ORDINARY)


def _strong(word):
    """Unmistakably a name wherever it stands: SAP, ServiceNow, S3."""
    return sum(c.isupper() for c in word) > 1 or (word[0].isupper() and any(c.isdigit() for c in word))


def _trim(text, makers=False):
    """Drops ordinary words from both ends. "Strong SAP" gives "SAP"."""
    words = [w.rstrip(".-") for w in text.split()]
    while words and (_ordinary(words[0]) or words[0].isdigit()):
        words.pop(0)
    while words and _ordinary(words[-1]):
        words.pop()
    if not words or len(words) > 4 or (not makers and all(w.lower() in MAKERS for w in words)):
        return ""
    return " ".join(words)


def _is_title_case(line):
    """In "Strong Problem Solving Skills" capitals mean nothing. A list with commas is different."""
    words = re.findall(r"[A-Za-z]{4,}", line)
    if "," in line or not words:
        return False
    return sum(w[0].isupper() for w in words) > len(words) / 2


def _certificates(line, choice):
    known = {name for name in CERTIFICATES if PATTERNS[name].search(line)}
    if known and choice:
        return []  # "PMP or CISM certification" is met by the one that is known
    found = []
    for match in CERTIFICATE_NAME.finditer(line):
        name = match["title"] or _trim(match["name"], makers=True)
        if name and not any(PATTERNS[k].search(match[0]) for k in known):
            found.append(name if match["title"] else f"{name} certification")
    return found


def _names(line, only_strong, sentence=True):
    shouted = line.isupper() and "," not in line and len(line.split()) > 2
    if shouted:
        return []
    found = []
    start = re.match(r"\W*", line).end() if sentence else -1
    for match in NAME.finditer(line):
        words = match[0].split()
        if match.start() == start and not only_strong and not _strong(words[0]):
            # The first word of a sentence always has a capital. It is a name only at the head of a list of names.
            rest = line[match.start() + len(words[0]):]
            if len(words) == 1 and not re.match(r"(?:, | ?/ ?| and | or )[A-Z]", rest):
                continue
            if len(words) > 1 and not any(map(_strong, words[1:])) and _ordinary(words[0]):
                words = words[1:]
        if only_strong:
            words = [w for w in words if _strong(w) or w[0].isdigit()]
        name = _trim(" ".join(words))
        if len(name) > 1:
            found.append(name)
    return found


def unknown_in(line, asked, choice, studied):
    """Groups of names in one required line. Any one name in a group is enough.

    asked: the line is in a list of requirements. choice: it offers alternatives. studied: it names a degree."""
    if len(line) > 1000 or SKIP.search(line) or not re.search(r"[A-Z]", line):
        return []
    cue = CUE.search(line)
    if not asked and not cue:
        return []
    groups = [[c] for c in dict.fromkeys(_certificates(line, choice))]
    text = CERTIFICATE_NAME.sub(" ", line)
    if not asked:
        text = text.partition(cue[0])[2]
    text = re.sub(r"^\W*[\w /&]{1,40}: ", "", text)  # "Tools: SAP"
    if not NAME.search(text):
        return groups
    title_case = not cue and _is_title_case(text)
    has_known = False
    for name in KINDS:
        text, times = PATTERNS[name].subn(KNOWN, text)
        has_known = has_known or bool(times)
    if choice and has_known:
        return groups  # the known one stands for the choice, as a match or as a gap
    text = DETAILS.sub(" , ", text)
    names = _names(text, studied or title_case, sentence=asked)
    if choice and names:
        examples = EXAMPLES.search(text)
        after = _names(text[examples.end():], studied, sentence=False) if examples else []
        names = list(dict.fromkeys(after or names))[:MOST_NAMES]
        return groups + [names]
    return groups + [[n] for n in dict.fromkeys(names)]
