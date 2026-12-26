from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import timedelta
from threading import Barrier

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.collect import CHECK_EVERY, Client, Result, claim, collect_one, keep_reading, known_adverts
from app.models import Job, Listing, SourceState
from app.sources import SOURCES
from app.sources.base import Batch, RawJob, Source, SourceError, get
from tests.conftest import NOW

HOUR = timedelta(hours=1)


def raw(number="1", **changes):
    return replace(RawJob(
        external_id=number, url=f"https://jobicy.com/jobs/{number}", title="Backend Engineer",
        company="Example Ltd", location="Lagos", reach="nigeria", reach_reason="On site in Lagos",
        description="Build APIs", posted_at=NOW, expires_at=NOW + timedelta(days=10)), **changes)


def source(*jobs, name="jobicy", error=None):
    def fetch(client, known):
        if error:
            raise error
        return Batch(list(jobs))
    return Source(name, name, "https://example.com", HOUR, fetch)


def count(session, model):
    return session.scalar(select(func.count()).select_from(model))


def test_running_again_adds_nothing(session):
    first = collect_one(session, source(raw()), None, NOW)
    second = collect_one(session, source(raw()), None, NOW + HOUR)
    assert (first.new, second.new, second.seen) == (1, 0, 1)
    assert (count(session, Job), count(session, Listing)) == (1, 1)


def test_same_job_on_two_sites_is_one_job_with_two_links(session):
    collect_one(session, source(raw("1")), None, NOW)
    other = raw("77", title="Backend  engineer", company="EXAMPLE Limited", description="Build APIs in Python")
    result = collect_one(session, source(other, name="myjobmag"), None, NOW)
    assert result.merged == 1
    job = session.scalar(select(Job))
    assert [l.source for l in job.listings] == ["jobicy", "myjobmag"]
    assert job.description == "Build APIs in Python"


def test_same_title_in_another_city_or_for_other_countries_stays_separate(session):
    collect_one(session, source(raw("1"), raw("2", location="Abuja"),
                                raw("3", location="USA", reach="closed"),
                                raw("4", location="Worldwide", reach="open")), None, NOW)
    assert count(session, Job) == 4


def test_other_roles_are_counted_not_stored(session):
    result = collect_one(session, source(raw(title="Banker")), None, NOW)
    assert (result.other_roles, count(session, Job)) == (1, 0)


def test_limit_holds_even_after_a_failure(session):
    failed = collect_one(session, source(error=SourceError("answered with status 500")), None, NOW)
    assert (failed.status, failed.error) == ("failed", "answered with status 500")
    assert collect_one(session, source(raw()), None, NOW + HOUR / 2).status == "waiting"
    assert collect_one(session, source(raw()), None, NOW + HOUR).status == "ok"
    assert session.get(SourceState, "jobicy", populate_existing=True).last_error == ""


def test_known_adverts_are_marked_as_still_listed(session):
    collect_one(session, source(raw("1", apply_text="")), None, NOW)

    def fetch(client, known):
        return Batch(still_listed=known(["1", "2"]), other_roles=3)
    again = replace(source(), fetch=fetch)
    result = collect_one(session, again, None, NOW + HOUR)
    assert (result.received, result.seen, result.other_roles) == (4, 1, 3)
    assert session.scalar(select(Job.last_seen_at)) == NOW + HOUR


def test_an_advert_stored_before_how_to_apply_is_opened_once_more(session):
    """Copies in use hold jobs from before, and only the advert itself can fill this in."""
    collect_one(session, source(raw("1"), raw("2", company="B", apply_text="Send it to a@example.com")), None, NOW)
    assert known_adverts(session, source(), ["1", "2"]) == {"2"}
    assert collect_one(session, source(raw("1", apply_text="")), None, NOW + HOUR).seen == 1
    assert known_adverts(session, source(), ["1", "2"]) == {"1", "2"}
    collect_one(session, source(raw("2", company="B", apply_text="")), None, NOW + 2 * HOUR)
    assert "Send it to a@example.com" in session.scalars(select(Job.apply_text)).all()  # never wiped


@pytest.mark.parametrize("offline, answers, waits", [(True, 0, 10), (True, 1, 60), (False, 0, 60)])
def test_no_internet_is_not_a_visit(session, offline, answers, waits):
    """After sleep a laptop has no internet for a moment. Losing it halfway still counts as a visit."""
    class Browser:
        answers = 0
    browser = Browser()

    def fetch(client, known):
        client.answers += answers
        raise SourceError("could not be reached", offline=offline)
    broken = replace(source(), fetch=fetch)
    assert collect_one(session, broken, browser, NOW).status == "failed"
    assert not claim(session, broken, NOW + timedelta(minutes=waits - 1))
    assert claim(session, broken, NOW + timedelta(minutes=waits))


def test_only_a_missing_connection_counts_as_offline():
    def fails(error):
        def handler(request):
            raise error
        with Client(transport=httpx.MockTransport(handler)) as client, pytest.raises(SourceError) as problem:
            get(client, "https://example.com")
        return problem.value.offline, client.answers
    assert fails(httpx.ConnectError("no internet")) == (True, 0)
    assert fails(httpx.ReadTimeout("slow")) == (False, 0)
    with Client(transport=httpx.MockTransport(lambda request: httpx.Response(503))) as client:
        with pytest.raises(SourceError) as problem:
            get(client, "https://example.com")
    assert (problem.value.offline, client.answers) == (False, 1)


def test_keeps_reading_after_trouble_and_says_only_what_is_new(capsys):
    rounds = iter([[Result("a", "ok", new=2), Result("b", "waiting")], OSError("SECRET"),
                   [Result("a", "waiting"), Result("b", "ok", new=1)]])
    naps = []

    def collect():
        now = next(rounds)
        if isinstance(now, Exception):
            raise now
        return now

    def broken_mail():
        raise OSError("SECRET")  # must not stop the reading of jobs

    def sleep(seconds):
        naps.append(seconds)
        if len(naps) == 3:
            raise KeyboardInterrupt
    with pytest.raises(KeyboardInterrupt):
        keep_reading(collect, sleep, also=broken_mail)
    out = capsys.readouterr().out
    assert out.count("Finished reading") == 1 and out.count("visited too recently") == 1
    assert "b: 0 read, 1 new" in out and naps == [CHECK_EVERY] * 3


def test_unexpected_errors_do_not_leak_details(session):
    result = collect_one(session, source(error=RuntimeError("password=hunter2")), None, NOW)
    assert "hunter2" not in result.error
    assert "hunter2" not in session.get(SourceState, "jobicy", populate_existing=True).last_error


def test_a_failure_part_way_saves_nothing(session):
    broken = raw("2", company=None)
    assert collect_one(session, source(raw("1"), broken), None, NOW).status == "failed"
    assert count(session, Job) == 0


@pytest.mark.parametrize("second, expected", [
    (raw("1", expires_at=NOW + timedelta(days=3)), timedelta(days=3)),   # same advert closes earlier
    (raw("2", expires_at=NOW + timedelta(days=3)), timedelta(days=10)),  # another advert closes earlier
    (raw("2", expires_at=NOW + timedelta(days=20)), timedelta(days=20)),
    (raw("2", expires_at=None), timedelta(days=10)),
])
def test_closing_date(session, second, expected):
    collect_one(session, source(raw("1")), None, NOW)
    collect_one(session, source(second), None, NOW + HOUR)
    assert session.scalar(select(Job.expires_at)) == NOW + expected


def test_readvertised_after_closing_opens_again(session):
    collect_one(session, source(raw("1")), None, NOW)
    collect_one(session, source(raw("2", expires_at=None)), None, NOW + timedelta(days=30))
    assert session.scalar(select(Job.expires_at)) is None


def together(engine, work, times):
    if engine.dialect.name != "postgresql":
        pytest.skip("needs PostgreSQL")
    barrier = Barrier(times)

    def run(number):
        with Session(engine) as session:
            barrier.wait()
            return work(session, number)
    with ThreadPoolExecutor(times) as pool:
        return list(pool.map(run, range(times)))


def test_only_one_of_many_runs_may_visit_a_site(engine):
    wins = together(engine, lambda s, n: claim(s, SOURCES["remotive"], NOW), 8)
    assert sum(wins) == 1


def test_two_sites_finding_the_same_job_at_once(engine):
    names = ["jobicy", "myjobmag", "remotive"]
    results = together(engine, lambda s, n: collect_one(s, source(raw(str(n)), name=names[n]), None, NOW), 3)
    assert [r.status for r in results] == ["ok"] * 3
    with Session(engine) as session:
        assert (count(session, Job), count(session, Listing)) == (1, 3)


def test_the_dashboard_can_save_while_a_site_is_being_read(engine):
    """Reading a site takes minutes. On SQLite an open transaction would lock everyone else out."""
    def fetch(client, known):
        known(["1"])
        with Session(engine) as dashboard:
            dashboard.add(SourceState(source="saved meanwhile"))
            dashboard.commit()
        return Batch([raw()])
    with Session(engine) as session:
        assert collect_one(session, replace(source(), fetch=fetch), None, NOW).new == 1
    with Session(engine) as session:
        assert session.get(SourceState, "saved meanwhile")


def test_two_writers_wait_for_each_other(engine):
    """Both read, then write. Neither may be refused because the other was first."""
    together = Barrier(2)

    def write(number):
        together.wait()
        with Session(engine) as session:
            count(session, SourceState)
            session.add(SourceState(source=f"site {number}"))
            session.commit()
    for turn in range(10):
        with ThreadPoolExecutor(2) as pool:
            list(pool.map(write, (2 * turn, 2 * turn + 1)))
    with Session(engine) as session:
        assert count(session, SourceState) == 20
