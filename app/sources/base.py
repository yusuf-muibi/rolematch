from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Callable

MAX_BYTES = 15_000_000
USER_AGENT = "rolematch/0.1 (personal job finder; +https://github.com/yusuf-muibi/rolematch)"


class SourceError(Exception):
    """A site could not be read. The message is safe to store and show."""


@dataclass
class RawJob:
    external_id: str
    url: str
    title: str
    company: str
    location: str
    reach: str
    reach_reason: str
    description: str
    posted_at: datetime | None = None
    expires_at: datetime | None = None
    years: tuple[int | None, int | None] = (None, None)
    salary: str = ""


@dataclass
class Batch:
    jobs: list[RawJob] = field(default_factory=list)
    malformed: int = 0


@dataclass(frozen=True)
class Source:
    name: str
    credit: str
    homepage: str
    min_interval: timedelta
    fetch: Callable


def get(client, url, **params):
    """One polite request with a size limit."""
    try:
        with client.stream("GET", url, params=params or None) as response:
            if response.status_code != 200:
                raise SourceError(f"answered with status {response.status_code}")
            body = bytearray()
            for chunk in response.iter_bytes():
                body += chunk
                if len(body) > MAX_BYTES:
                    raise SourceError("sent more data than expected")
            return bytes(body)
    except SourceError:
        raise
    except Exception as error:  # network errors come in many types
        raise SourceError(f"could not be reached ({type(error).__name__})") from error


def on_site(url, host):
    """Only keep links that really go to the site they claim to come from."""
    from urllib.parse import urlsplit

    parts = urlsplit(url)
    name = parts.hostname or ""
    if parts.scheme != "https" or not (name == host or name.endswith("." + host)):
        raise ValueError("unexpected link")
    return url


def parse_each(items, parse):
    """One broken advert must not lose the rest."""
    batch = Batch()
    for item in items:
        try:
            batch.jobs.append(parse(item))
        except (KeyError, ValueError, TypeError, AttributeError, OverflowError):
            batch.malformed += 1
    if items and not batch.jobs:
        raise SourceError("changed its format: no advert could be read")
    return batch


def required(value, name):
    if not value:
        raise ValueError(f"missing {name}")
    return value
