"""One short email to the user each morning: strong new matches, answers, follow ups and jobs about to close.

Off until the user turns it on. It goes from their own Gmail to themselves, and only when there is something to say."""
import os
from datetime import timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from sqlalchemy import select, update
from sqlalchemy.orm import joinedload

from . import applications, gmail, present
from .collect import claim
from .db import utcnow
from .match import rank
from .models import Application, Reply, SourceState
from .outbox import compose
from .profile import ProfileError, load_profile
from .queries import open_jobs

NAME = "morning"
FROM_HOUR = 7
STRONG = 70
MOST = 8


def wanted():
    return bool(gmail.settings().get("morning")) and bool(gmail.address())


def address():
    """Where rolematch opens, for the links."""
    domain = os.environ.get("RAILWAY_PUBLIC_DOMAIN")
    return os.environ.get("ROLEMATCH_ADDRESS") or (f"https://{domain}" if domain else "http://localhost:8000")


def write(db, since, today):
    """(subject, text), or None when there is nothing worth an email."""
    parts, counts, base = [], [], address()

    def add(title, lines, count):
        if lines:
            parts.append(title + "\n" + "\n".join(f"* {line}" for line in lines))
            counts.append(count)
    replies = db.scalars(select(Reply).where(Reply.state == "new").order_by(Reply.received_at.desc())).all()
    add("They answered", [f"{r.application.job.title}, {r.application.job.company}: {base}/applications/{r.application_id}" for r in replies[:MOST]],
        present.count(len(replies), "answer"))
    due = db.scalars(applications.listed(due_on=today)).all()
    add("Follow up", [f"{a.job.title}, {a.job.company}: {base}/applications/{a.id}" for a in due[:MOST]], present.count(len(due), "follow up"))
    unsent = db.scalars(select(Application).options(joinedload(Application.job)).where(Application.status.in_(("draft", "approved")))).all()
    closing = [(words, a) for a in unsent for words, soon in [present.closing(a.job.expires_at, today)] if soon]
    add("Not sent yet, and closing", [f"{a.job.title}, {a.job.company}, {words[0].lower() + words[1:]}: {base}/applications/{a.id}" for words, a in closing[:MOST]],
        f"{len(closing)} closing soon")
    try:
        profile = load_profile()
    except ProfileError:
        profile = None
    if profile:
        started = set(db.scalars(select(Application.job_id)))
        fresh = [j for j in db.scalars(open_jobs(utcnow(), roles=profile.wants)) if j.first_seen_at > since and j.id not in started]
        strong = [(j, m) for j, m in rank(fresh, profile) if m.score >= STRONG]
        add("New and a strong fit", [f"{m.score}  {j.title}, {j.company}: {base}/jobs/{j.id}" for j, m in strong[:MOST]], present.count(len(strong), "strong match", "strong matches"))
    if not parts:
        return None
    return "rolematch: " + ", ".join(counts), "Good morning.\n\n" + "\n\n".join(parts) + f"\n\nOpen rolematch: {base}\nTo stop these emails, turn them off on the Profile page.\n"


def send(db, now=None):
    """At most once a day, from seven in the morning where the user lives. Returns whether one went."""
    now = now or utcnow()
    here = now.astimezone(ZoneInfo(applications.timezone_name()))
    if not wanted() or here.hour < FROM_HOUR:
        return False
    state = db.get(SourceState, NAME)
    if state and state.last_started_at and applications.local(state.last_started_at) >= here.date():
        return False
    since = state.last_success_at if state and state.last_success_at else now - timedelta(days=1)
    if not claim(db, SimpleNamespace(name=NAME, min_interval=timedelta(hours=6)), now):
        return False
    letter = write(db, since, here.date())
    db.commit()
    values = {"last_success_at": now, "last_error": ""}
    if letter:
        try:
            gmail.send(compose(gmail.address(), *letter))
        except gmail.GmailError as error:
            letter, values = None, {"last_error": str(error)[:500]}
    db.execute(update(SourceState).where(SourceState.source == NAME).values(**values))
    db.commit()
    return bool(letter)
