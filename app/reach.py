"""Can someone living in Nigeria take this job?

nigeria     in Nigeria, on site or hybrid
open        remote, and Nigeria is allowed
check       remote, but the advert does not say clearly
closed      remote, but limited to other places
relocation  on site in another country
"""
import re

REACHES = ("nigeria", "open", "check", "closed", "relocation")

STATES = """abia abuja adamawa akwa_ibom anambra bauchi bayelsa benue borno cross_river delta
ebonyi edo ekiti enugu fct gombe imo jigawa kaduna kano katsina kebbi kogi kwara lagos nasarawa
niger ogun ondo osun oyo plateau rivers sokoto taraba yobe zamfara""".split()
STATES = re.compile(r"\b(" + "|".join(s.replace("_", " ") for s in STATES) + r")\b", re.I)

ANYWHERE = re.compile(r"\b(worldwide|anywhere|global(ly)?|any location|international)\b", re.I)
AFRICA = re.compile(r"(?<!south )(?<!north )(?<!east )(?<!southern )(?<!eastern )\bafrica\b", re.I)
NIGERIA = re.compile(r"\bnigeria\b", re.I)
WEST_AFRICA = re.compile(r"\b(west africa|sub.saharan africa)\b", re.I)
VAGUE = re.compile(r"\b(emea|time ?zones?|gmt|utc|cet|remote|flexible|wat)\b", re.I)
EXCEPT = re.compile(r"\b(except|excluding|other than|not)\b", re.I)

ELSEWHERE = (r"(the )?(united states|u\.?s\.?a?\b|united kingdom|u\.?k\b|canada|european union|e\.?u\b"
             r"|europe|australia|india|germany|france|ireland|poland|spain|portugal|brazil|mexico|latin america)")
# Phrases that shut the door even when the location field says "anywhere".
LIMITED = re.compile(
    r"(must|need to|required to|applicants|candidates|you)\b[^.\n]{0,40}\b"
    r"(be (based|located)|live|reside|based|located|residing)\b (with)?in " + ELSEWHERE
    + r"|(authori[sz]ed|authori[sz]ation|eligible|right) to work in " + ELSEWHERE
    + r"|\bonly (considering|accepting|hiring) [^.\n]{0,40}\bin " + ELSEWHERE,
    re.I,
)


def _shorten(text, limit=120):
    text = re.sub(r"\s+", " ", text).strip()
    return text if len(text) <= limit else text[: limit - 3] + "..."


def remote_reach(location, description=""):
    """Reach of a remote job, with the words that decided it."""
    where = (location or "").strip()
    if NIGERIA.search(where) and not EXCEPT.search(where):
        return "open", f"Location names Nigeria: {_shorten(where)}"

    limit = LIMITED.search(description or "")
    welcoming = ANYWHERE.search(where) or AFRICA.search(where) or WEST_AFRICA.search(where)
    if limit and not NIGERIA.search(description):
        words = f"Advert says: {_shorten(limit.group(0))}"
        # A clear location and a contradicting sentence need a human to look.
        return ("check" if welcoming else "closed"), words
    if EXCEPT.search(where):
        return "check", f"Location has an exception: {_shorten(where)}"
    if welcoming:
        return "open", f"Location: {_shorten(where)}"
    if not where:
        return "check", "The advert gives no location"
    if VAGUE.search(where):
        return "check", f"Location is not specific: {_shorten(where)}"
    return "closed", f"Limited to: {_shorten(where)}"


def nigerian_board_reach(location, working_hours, description=""):
    """MyJobMag's Nigerian site: jobs are in Nigeria unless the advert says otherwise."""
    where = (location or "").strip()
    remote = re.search(r"\bremote\b", working_hours or "", re.I)
    if where.lower() == "all":
        where = "Nigeria, any state"
    if STATES.search(where) or NIGERIA.search(where):
        kind = "Remote or on site" if remote else "On site"
        return "nigeria", f"{kind} in {_shorten(where)}"
    if remote:
        if where:
            return remote_reach(where, description)
        return "open", "Remote job on a Nigerian job board"
    if re.search(r"\b(outside nigeria|abroad|ghana|kenya|south africa|uk|usa|uae|dubai|canada)\b", where, re.I):
        return "relocation", f"On site in {_shorten(where)}"
    return "nigeria", f"Nigerian job board, location: {_shorten(where) or 'not given'}"
