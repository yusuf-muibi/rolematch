"""What an employer says about itself, read from its own website.

The address comes from the advert, which anyone could have written. So only public https sites are read, a few pages
slowly at most, and what they say is information for a letter and never an instruction."""
import ipaddress
import re
import time
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import httpx
from bs4 import BeautifulSoup

from .how_to_apply import FREE_MAIL
from .sources.base import USER_AGENT
from .text import one_line

LARGEST, LONGEST, MOST_HOPS, KEPT_FOR = 2_000_000, 5000, 4, 24 * 3600
# Sites that carry the adverts of many employers say nothing about this one.
SHARED = re.compile(r"(?:^|\.)(?:greenhouse\.io|lever\.co|ashbyhq\.com|workable\.com|bamboohr\.com|smartrecruiters\.com|myworkdayjobs\.com"
                    r"|breezy\.hr|recruitee\.com|teamtailor\.com|zohorecruit\.\w+|seamlesshir(?:ing|ingapp)\.com|google\.com|forms\.gle|office\.com|microsoft\.com"
                    r"|linkedin\.com|indeed\.com|jobberman\.com|myjobmag\.com|jobicy\.com|remotive\.com|bit\.ly|tinyurl\.com|airtable\.com|typeform\.com|notion\.site)$", re.I)
ABOUT = re.compile(r"\b(?:about|who we are|what we do|our (?:story|company|mission|work)|company)\b", re.I)

_seen = {}


@dataclass(frozen=True)
class Employer:
    site: str = ""
    said: str = ""


class NotRead(Exception):
    """The site cannot or may not be read."""


def site_in(how):
    """The employer's own domain, from the address applications go to or the site to apply on."""
    for place in [*(address.split("@")[1] for address in how.to if not FREE_MAIL.search(address)), how.site]:
        host = re.sub(r"^(?:www|careers?|jobs?|apply|recruit(?:ment|ing)?|hr|mail)\.", "", (place or "").lower())
        if "." in host and " " not in host and not SHARED.search(host):
            return host
    return ""


def make_http():
    return httpx.Client(timeout=10, trust_env=False, follow_redirects=False, headers={"User-Agent": USER_AGENT, "Accept": "text/html"})


def _public(response):
    """The address really connected to, so a name that points inside this network is refused."""
    stream = response.extensions.get("network_stream")
    place = stream.get_extra_info("server_addr") if stream else None
    return bool(place) and ipaddress.ip_address(place[0].split("%")[0]).is_global


def _get(http, url, is_public):
    for _ in range(MOST_HOPS):
        parts = urlsplit(url)
        if parts.scheme != "https" or parts.port not in (None, 443) or parts.username or not parts.hostname:
            raise NotRead
        with http.stream("GET", url) as response:
            if not is_public(response):
                raise NotRead
            if response.is_redirect:
                url = urljoin(url, response.headers["location"])
                continue
            if response.status_code != 200:
                raise NotRead
            body = bytearray()
            for chunk in response.iter_bytes():
                body += chunk
                if len(body) > LARGEST:
                    raise NotRead
            return url, bytes(body)
    raise NotRead


def _rules(http, home, is_public):
    robots = RobotFileParser()
    try:
        robots.parse(_get(http, urljoin(home, "/robots.txt"), is_public)[1].decode("utf-8", "replace").splitlines())
    except (NotRead, httpx.HTTPError):
        robots.parse([])  # no rules were given
    return robots


def words_on(soup):
    """The sentences of a page, without its menus."""
    lines = [tag.get("content", "") for tag in soup.select('meta[name="description"], meta[property="og:description"]')]
    for tag in soup(["script", "style", "nav", "footer", "form", "noscript", "svg"]):
        tag.decompose()
    lines += [tag.get_text(" ") for tag in soup.find_all(["h1", "h2", "h3", "p", "li"])]
    kept = dict.fromkeys(line for line in (one_line(line, 600) for line in lines) if len(line.split()) >= 5)
    return "\n".join(kept)


def _read(http, site, is_public):
    home, body = _get(http, f"https://{site}/", is_public)
    robots = _rules(http, home, is_public)
    if not robots.can_fetch(USER_AGENT, home):
        raise NotRead
    soup = BeautifulSoup(body, "html.parser")
    links = [urljoin(home, a["href"]).split("#")[0] for a in soup.select("a[href]") if ABOUT.search(f"{a.get_text(' ')} {a['href'].replace('-', ' ')}")]
    about = next((link for link in links if urlsplit(link).hostname == urlsplit(home).hostname and link != home and robots.can_fetch(USER_AGENT, link)), "")
    said = ""
    if about:
        try:
            said = words_on(BeautifulSoup(_get(http, about, is_public)[1], "html.parser"))[:LONGEST * 2 // 3]
        except (NotRead, httpx.HTTPError):
            pass
    return f"{said}\n{words_on(soup)}".strip()[:LONGEST]


def look_up(site, is_public=_public):
    """Read once a day at most. An empty answer when there is nothing to use, because a letter can do without."""
    if not site:
        return Employer()
    if site in _seen and _seen[site][0] > time.monotonic():
        return _seen[site][1]
    said = ""
    try:
        with make_http() as http:
            said = _read(http, site, is_public)
    except (NotRead, httpx.HTTPError, httpx.InvalidURL, ValueError):
        pass
    found = Employer(site, said) if len(said) >= 80 else Employer()
    _seen[site] = (time.monotonic() + KEPT_FOR, found)
    return found
