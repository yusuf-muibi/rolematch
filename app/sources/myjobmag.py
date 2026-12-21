"""MyJobMag's own published feed: https://www.myjobmag.com/feeds/

Only the feed is read. The site's pages are never crawled."""
import re
from datetime import datetime, timedelta, timezone
from xml.etree.ElementTree import ParseError

from defusedxml import DefusedXmlException
from defusedxml.ElementTree import fromstring

from ..reach import nigerian_board_reach
from ..roles import years_from
from ..text import one_line, plain
from .base import RawJob, Source, SourceError, get, on_site, parse_each, required

URL = "https://www.myjobmag.com/aggregate_feed.xml"
LAGOS = timezone(timedelta(hours=1))  # The feed gives no zone. Nigeria has no clock changes.


def decode(body):
    """The feed says iso-8859-1 but can carry UTF-8, so try that first."""
    try:
        text = body.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = body.decode("cp1252", errors="replace")
    text = re.sub(r"^\s*<\?xml[^>]*\?>", "", text)
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text)


def when(value):
    value = (value or "").strip()
    if not value:
        return None
    return datetime.strptime(value.removesuffix(" GMT"), "%a, %d %b %Y %H:%M:%S").replace(tzinfo=LAGOS)


def parse_item(item):
    def raw(tag):
        return item.findtext(tag) or ""

    location = one_line(raw("location") or raw("region"), 500)
    description = plain(raw("description"))
    reach, reason = nigerian_board_reach(location, raw("working_hours"), description)
    expires = when(raw("expiryDate"))
    return RawJob(
        external_id=required(one_line(raw("id"), 100), "id"),
        url=on_site(raw("link").strip(), "myjobmag.com"),
        title=required(one_line(raw("position"), 300), "title"),
        company=required(one_line(raw("company"), 200), "company"),
        location=location, reach=reach, reach_reason=reason, description=description,
        posted_at=when(raw("pubDate")),
        # A closing date of the 19th includes the 19th.
        expires_at=expires + timedelta(days=1) if expires else None,
        years=years_from(raw("experience")),
        salary=one_line(raw("salary"), 200),
    )


def parse(body):
    try:
        root = fromstring(decode(body))
    except (ParseError, DefusedXmlException, ValueError) as error:
        raise SourceError("sent a feed that could not be read") from error
    items = root.findall("./channel/item")
    if not items:
        raise SourceError("changed its format: the feed has no jobs")
    return parse_each(items, parse_item)


def fetch(client):
    return parse(get(client, URL))


SOURCE = Source("myjobmag", "MyJobMag", "https://www.myjobmag.com", timedelta(hours=6), fetch)
