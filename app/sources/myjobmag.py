"""MyJobMag's public field pages, read slowly.

Its feeds were tried first, but they cover only the last few hours and miss some adverts.
robots.txt is followed: no search pages, no links with a question mark, no apply links.
Only adverts in the wanted roles are opened, and each one only once."""
import json
import re
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from ..how_to_apply import HEADING
from ..reach import nigerian_board_reach
from ..roles import role_for, years_from
from ..text import BLOCKS, one_line, plain
from .base import Batch, RawJob, Source, SourceError, get, on_site, required

HOME = "https://www.myjobmag.com"
FIELDS = ("information-technology", "research-data-analysis", "project-management")
PAUSE = 4.0
MAX_ADVERTS = 25  # The rest wait for the next visit.
LAGOS = timezone(timedelta(hours=1))
ADVERT_PATH = re.compile(r"/job/[a-z0-9][a-z0-9-]*")
LABELS = ("Job Type", "Qualification", "Experience", "Location", "Job Field", "Salary Range")


def parse_field_page(body):
    """Links and titles on one field page, as {slug: title}."""
    found = {}
    for link in BeautifulSoup(body, "html.parser").select("h2 a[href]"):
        path = urlsplit(urljoin(HOME, link["href"])).path
        if ADVERT_PATH.fullmatch(path):
            found[path.removeprefix("/job/")] = one_line(link.get_text(" "), 500)
    return found


def _posting(soup):
    """The JobPosting block that sites publish for search engines."""
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.string or "", strict=False)
        except ValueError:
            continue
        blocks = data if isinstance(data, list) else [data]
        for block in blocks:
            if isinstance(block, dict):
                for item in [block, *(block.get("@graph") or [])]:
                    if isinstance(item, dict) and item.get("@type") == "JobPosting":
                        return item
    raise ValueError("no job data on the page")


def _day(value):
    match = re.match(r"\d{4}-\d{2}-\d{2}", str(value or ""))
    return datetime.fromisoformat(match.group()).replace(tzinfo=LAGOS) if match else None


def how_to_apply_part(soup):
    """The words between the heading "Method of Application" and the next heading or form. Its links are never followed."""
    heading = next((tag for tag in soup.find_all(["h1", "h2", "h3", "h4", "h5", "strong", "b", "p", "div"])
                    if HEADING.fullmatch(one_line(tag.get_text(" "), 60))), None)
    if heading is None:
        return ""
    inside, words = set(map(id, heading.descendants)), []
    for part in heading.next_elements:
        if id(part) in inside:
            continue
        name = getattr(part, "name", None)
        if name in ("h1", "h2", "h3", "h4", "form", "footer") or sum(map(len, words)) > 2000:
            break
        if name in BLOCKS:
            words.append("\n")
        elif name is None and part.parent.name not in ("script", "style"):
            words.append(str(part))
    return plain("".join(words).replace("\n", "<br>"))[:1500]


def parse_advert(body, slug):
    soup = BeautifulSoup(body, "html.parser")
    posting = _posting(soup)
    details = {}
    for row in soup.select("ul.job-key-info li"):
        words = one_line(row.get_text(" "), 600)
        for label in LABELS:
            if words.lower().startswith(label.lower()):
                details[label] = words[len(label):].strip(" :")
    employer = posting.get("hiringOrganization")
    company = one_line(employer.get("name") if isinstance(employer, dict) else employer, 200)
    title = one_line(posting.get("title"), 300).removesuffix(f" at {company}")
    location = details.get("Location", "")[:500]
    # The description arrives as escaped HTML inside JSON, so it is cleaned twice.
    description = plain(posting.get("description"))
    if "<" in description:
        description = plain(description)
    reach, reason = nigerian_board_reach(location, details.get("Job Type"), description)
    closes = _day(posting.get("validThrough"))
    return RawJob(
        external_id=slug, url=on_site(f"{HOME}/job/{slug}", "myjobmag.com"),
        title=required(title, "title"), company=required(company, "company"),
        location=location, reach=reach, reach_reason=reason, description=description,
        posted_at=_day(posting.get("datePosted")),
        # A closing date of the 19th includes the 19th.
        expires_at=closes + timedelta(days=1) if closes else None,
        years=years_from(details.get("Experience")),
        salary=one_line(details.get("Salary Range"), 200), apply_text=how_to_apply_part(soup),
    )


def fetch(client, known, sleep=time.sleep):
    batch, found = Batch(), {}
    for number, field in enumerate(FIELDS):
        if number:
            sleep(PAUSE)
        page = parse_field_page(get(client, f"{HOME}/jobs-by-field/{field}"))
        if not page:
            raise SourceError(f"changed its format: no adverts on the {field} page")
        found.update(page)

    wanted = [slug for slug, title in found.items() if role_for(title.rsplit(" at ", 1)[0])]
    batch.other_roles = len(found) - len(wanted)
    batch.still_listed = known(wanted)
    fresh = [slug for slug in wanted if slug not in batch.still_listed][:MAX_ADVERTS]
    for slug in fresh:
        sleep(PAUSE)
        try:
            batch.jobs.append(parse_advert(get(client, f"{HOME}/job/{slug}"), slug))
        except (KeyError, ValueError, TypeError, AttributeError):
            batch.malformed += 1
        except SourceError as error:
            if not error.gone:
                raise
            batch.malformed += 1
    if fresh and not batch.jobs:
        raise SourceError("changed its format: no advert could be read")
    return batch


SOURCE = Source("myjobmag", "MyJobMag", HOME, timedelta(hours=6), fetch, tells_how=True)
