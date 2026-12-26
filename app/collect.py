"""Collect jobs from every site. Run with: python -m app.collect

With --keep it stays and reads each site again whenever its gap has passed."""
import argparse
import hashlib
import logging
import re
import sys
import time
from dataclasses import dataclass
from datetime import timedelta

import httpx
from sqlalchemy import or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .db import get_engine, utcnow
from .models import Job, Listing, SourceState
from .reach import REACHES
from .roles import role_for
from .sources import SOURCES
from .sources.base import USER_AGENT, SourceError
from .text import key

log = logging.getLogger("rolematch.collect")
CHECK_EVERY = 15 * 60  # seconds between looks at which sites are due
OFFLINE_RETRY = timedelta(minutes=10)
COMPANY_ENDINGS = re.compile(r"\b(limited|ltd|plc|inc|llc|gmbh|corp|corporation|co|company|nigeria)\b")


@dataclass
class Result:
    source: str
    status: str  # ok, waiting or failed
    received: int = 0
    malformed: int = 0
    other_roles: int = 0
    new: int = 0
    merged: int = 0
    seen: int = 0
    error: str = ""


def fingerprint(raw):
    """Same employer, same title, same place: the same opening on any site."""
    company = key(raw.company)
    company = " ".join(COMPANY_ENDINGS.sub(" ", company).split()) or company
    place = key(raw.location) if raw.reach in ("nigeria", "relocation") else ""
    text = "|".join((company, key(raw.title), raw.reach, place))
    return hashlib.sha256(text.encode()).hexdigest()


def claim(session, source, now):
    """Reserve this site's next visit. Two runs at once cannot both get it, and a
    failed visit still counts, so a broken site is never hammered."""
    if session.get(SourceState, source.name) is None:
        try:
            with session.begin_nested():
                session.add(SourceState(source=source.name))
        except IntegrityError:
            pass  # another run created it first
    claimed = session.execute(
        update(SourceState)
        .where(SourceState.source == source.name)
        .where(or_(SourceState.last_started_at.is_(None),
                   SourceState.last_started_at <= now - source.min_interval))
        .values(last_started_at=now)
        .execution_options(synchronize_session=False)
    ).rowcount == 1
    session.commit()
    return claimed


def _closing_date(job, raw, now, only_advert):
    if only_advert:
        return raw.expires_at  # follow the advert, even when it closes earlier
    if raw.expires_at and job.expires_at:
        return max(raw.expires_at, job.expires_at)
    if raw.expires_at is None and job.expires_at and job.expires_at <= now:
        return None  # advertised again after the old date passed
    return job.expires_at or raw.expires_at


def _refresh(job, raw, now, only_advert=False):
    """Later adverts may extend a job or fill gaps, never wipe what is known."""
    job.last_seen_at = now
    job.expires_at = _closing_date(job, raw, now, only_advert)
    if raw.posted_at and (job.posted_at is None or raw.posted_at > job.posted_at):
        job.posted_at = raw.posted_at
    if len(raw.description) > len(job.description):
        job.description = raw.description
    job.salary = job.salary or raw.salary
    job.apply_text = raw.apply_text or job.apply_text or raw.apply_text  # "" says it was looked for and not there
    if job.years_min is None:
        job.years_min, job.years_max = raw.years


def save(session, source, raw, role, now):
    """Store one advert. Returns new, merged or seen."""
    listing = session.scalar(
        select(Listing).where(Listing.source == source.name, Listing.external_id == raw.external_id)
    )
    if listing:
        listing.last_seen_at, listing.url = now, raw.url
        _refresh(listing.job, raw, now, only_advert=len(listing.job.listings) == 1)
        return "seen"

    mark = fingerprint(raw)
    job = session.scalar(select(Job).where(Job.fingerprint == mark))
    outcome = "merged" if job else "new"
    if job:
        _refresh(job, raw, now)
    else:
        job = Job(
            fingerprint=mark, title=raw.title, company=raw.company, role=role,
            reach=raw.reach, reach_reason=raw.reach_reason[:300], location=raw.location,
            years_min=raw.years[0], years_max=raw.years[1], salary=raw.salary,
            description=raw.description, apply_text=raw.apply_text, posted_at=raw.posted_at, expires_at=raw.expires_at,
            first_seen_at=now, last_seen_at=now,
        )
        session.add(job)
    session.add(Listing(job=job, source=source.name, external_id=raw.external_id,
                        url=raw.url, first_seen_at=now, last_seen_at=now))
    session.flush()
    return outcome


def known_adverts(session, source, ids):
    """Those that need not be opened again. One stored before rolematch read how to apply is opened once more."""
    return set(session.scalars(select(Listing.external_id).join(Listing.job).where(
        Listing.source == source.name, Listing.external_id.in_(ids), Job.apply_text.is_not(None))))


def mark_seen(session, source, ids, now):
    """Adverts still on the site, recognised without opening them again."""
    for listing in session.scalars(select(Listing).where(
            Listing.source == source.name, Listing.external_id.in_(ids))):
        listing.last_seen_at = listing.job.last_seen_at = now
    return len(ids)


def save_safely(session, source, raw, role, now):
    """Two runs can meet the same job at once. The loser reads the winner's row."""
    for attempt in (1, 2):
        try:
            with session.begin_nested():
                return save(session, source, raw, role, now)
        except IntegrityError:
            if attempt == 2:
                raise


def collect_one(session, source, client, now=None):
    now = now or utcnow()
    if not claim(session, source, now):
        return Result(source.name, "waiting")
    result = Result(source.name, "ok")
    answers = getattr(client, "answers", 0)

    def known(ids):
        found = known_adverts(session, source, ids)
        session.commit()  # reading a site takes minutes, so never keep the database busy meanwhile
        return found
    try:
        batch = source.fetch(client, known)
        state = session.get(SourceState, source.name, populate_existing=True)
        result.received = len(batch.jobs) + len(batch.still_listed) + batch.other_roles
        result.malformed, result.other_roles = batch.malformed, batch.other_roles
        result.seen = mark_seen(session, source, batch.still_listed, now)
        for raw in batch.jobs:
            assert raw.reach in REACHES
            role = role_for(raw.title)
            if role is None:
                result.other_roles += 1
                continue
            outcome = save_safely(session, source, raw, role, now)
            setattr(result, outcome, getattr(result, outcome) + 1)
        state.last_success_at, state.last_error = now, ""
        state.last_received, state.last_malformed = result.received, result.malformed
        session.commit()
    except Exception as error:
        session.rollback()
        # Unexpected errors can quote adverts or connection details, so name only the type.
        message = str(error) if isinstance(error, SourceError) else f"failed inside rolematch ({type(error).__name__})"
        if not isinstance(error, SourceError):
            log.exception("%s failed", source.name)
        values = {"last_error": message[:500]}
        if getattr(error, "offline", False) and getattr(client, "answers", 0) == answers:
            # This computer had no internet, as just after it wakes up. That was not a visit, so try again soon.
            values["last_started_at"] = now - source.min_interval + OFFLINE_RETRY
        session.execute(update(SourceState).where(SourceState.source == source.name).values(**values))
        session.commit()
        return Result(source.name, "failed", error=message)
    return result


class Client(httpx.Client):
    answers = 0  # how many requests reached a site

    def send(self, *args, **kwargs):
        response = super().send(*args, **kwargs)
        self.answers += 1
        return response


def make_client():
    return Client(headers={"User-Agent": USER_AGENT}, timeout=30, follow_redirects=True)


def collect_all(engine=None, client=None):
    results = []
    with client or make_client() as http:
        for source in SOURCES.values():
            with Session(engine or get_engine()) as session:
                results.append(collect_one(session, source, http))
    return results


def report(results):
    for r in results:
        if r.status == "ok":
            print(f"{r.source}: {r.received} read, {r.new} new, {r.merged} duplicates merged, "
                  f"{r.seen} already known, {r.other_roles} other roles, {r.malformed} unreadable")
        elif r.status == "waiting":
            print(f"{r.source}: skipped, visited too recently")
        else:
            print(f"{r.source}: {r.error}")


def look_after():
    """Answers to applications, the morning email and the daily backup. Each decides for itself if it is time."""
    from . import backup, inbox, morning
    with Session(get_engine()) as session:
        found = inbox.check(session)
        if found:
            print(f"{found} new {'answer' if found == 1 else 'answers'} to your applications.", flush=True)
    with Session(get_engine()) as session:
        morning.send(session)
    backup.daily()


def keep_reading(collect=collect_all, sleep=time.sleep, also=look_after):
    """Never ends by itself. Each site still decides how often it may be read."""
    first = True
    while True:
        try:
            results = collect()
            report(r for r in results if first or r.status != "waiting")
            if first:
                print("Finished reading. Refresh the page to see the jobs. New ones are added every few hours.\n", flush=True)
            first = False
        except Exception as error:  # a full disk or a busy database must not end it for good
            log.error("Reading stopped early (%s). It is tried again in %d minutes.", type(error).__name__, CHECK_EVERY // 60)
        try:
            also()
        except Exception as error:  # trouble with the mail must not stop the reading of jobs
            log.error("Looking at your mail stopped early (%s). It is tried again in %d minutes.", type(error).__name__, CHECK_EVERY // 60)
        sleep(CHECK_EVERY)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Read the job sites that are due.")
    parser.add_argument("--keep", action="store_true", help="stay, and read each site again when it is due")
    options = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    if options.keep:
        try:
            keep_reading()
        except KeyboardInterrupt:
            return 0
    results = collect_all()
    report(results)
    return 1 if any(r.status == "failed" for r in results) else 0


if __name__ == "__main__":
    sys.exit(main())
