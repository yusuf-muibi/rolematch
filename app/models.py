from datetime import date, datetime

from sqlalchemy import Date, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base, UTCDateTime


class Job(Base):
    """One real opening, however many sites advertise it."""

    __tablename__ = "jobs"
    __table_args__ = (Index("ix_jobs_role_reach", "role", "reach"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    fingerprint: Mapped[str] = mapped_column(String(64), unique=True)
    title: Mapped[str] = mapped_column(String(300))
    company: Mapped[str] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(30))
    reach: Mapped[str] = mapped_column(String(20))
    reach_reason: Mapped[str] = mapped_column(String(300))
    location: Mapped[str] = mapped_column(String(500), default="")
    years_min: Mapped[int | None] = mapped_column(Integer)
    years_max: Mapped[int | None] = mapped_column(Integer)
    salary: Mapped[str] = mapped_column(String(200), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    # What the site shows under "how to apply". None means nobody has looked yet.
    apply_text: Mapped[str | None] = mapped_column(Text)
    posted_at: Mapped[datetime | None] = mapped_column(UTCDateTime, index=True)
    expires_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    first_seen_at: Mapped[datetime] = mapped_column(UTCDateTime)
    last_seen_at: Mapped[datetime] = mapped_column(UTCDateTime)

    listings: Mapped[list["Listing"]] = relationship(
        back_populates="job", order_by="Listing.id"
    )


class Listing(Base):
    """One advert on one site. Keeps the link and the credit each site asks for."""

    __tablename__ = "listings"
    __table_args__ = (UniqueConstraint("source", "external_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id"), index=True)
    source: Mapped[str] = mapped_column(String(30))
    external_id: Mapped[str] = mapped_column(String(300))
    url: Mapped[str] = mapped_column(String(1000))
    first_seen_at: Mapped[datetime] = mapped_column(UTCDateTime)
    last_seen_at: Mapped[datetime] = mapped_column(UTCDateTime)

    job: Mapped[Job] = relationship(back_populates="listings")


class SourceState(Base):
    """When each site was last asked, so its limit holds across restarts."""

    __tablename__ = "source_states"

    source: Mapped[str] = mapped_column(String(30), primary_key=True)
    last_started_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    last_success_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    last_error: Mapped[str] = mapped_column(String(500), default="")
    last_received: Mapped[int] = mapped_column(Integer, default=0)
    last_malformed: Mapped[int] = mapped_column(Integer, default=0)


class Application(Base):
    """What the user prepared for one job, and how far it got. The rules live in applications.py."""

    __tablename__ = "applications"

    id: Mapped[int] = mapped_column(primary_key=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id"), unique=True)
    status: Mapped[str] = mapped_column(String(20), index=True)
    send_to: Mapped[str] = mapped_column(String(600), default="")
    copy_to: Mapped[str] = mapped_column(String(600), default="")
    subject: Mapped[str] = mapped_column(String(600))
    email: Mapped[str] = mapped_column(Text)
    cover_letter: Mapped[str] = mapped_column(Text, default="")
    approved_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    applied_on: Mapped[date | None] = mapped_column(Date)
    follow_up_on: Mapped[date | None] = mapped_column(Date)
    sending_since: Mapped[datetime | None] = mapped_column(UTCDateTime)  # set before Gmail is asked, so nothing goes twice
    gmail_thread: Mapped[str] = mapped_column(String(100), default="")
    gmail_reference: Mapped[str] = mapped_column(String(500), default="")  # its Message-ID
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime)
    version: Mapped[int] = mapped_column(Integer)

    job: Mapped[Job] = relationship()
    events: Mapped[list["ApplicationEvent"]] = relationship(order_by="ApplicationEvent.id")

    replies: Mapped[list["Reply"]] = relationship(order_by="Reply.received_at", back_populates="application")

    # Every save checks that nobody saved in between, so two tabs cannot overwrite each other.
    __mapper_args__ = {"version_id_col": version}


class ApplicationEvent(Base):
    """One line of an application's history. Lines are added, never changed."""

    __tablename__ = "application_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    application_id: Mapped[int] = mapped_column(ForeignKey("applications.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20))  # a status, or followed_up
    note: Mapped[str] = mapped_column(String(500), default="")
    at: Mapped[datetime] = mapped_column(UTCDateTime)


class Reply(Base):
    """An email about an application, found in the user's Gmail. Only its first words are kept."""

    __tablename__ = "replies"

    id: Mapped[int] = mapped_column(primary_key=True)
    application_id: Mapped[int] = mapped_column(ForeignKey("applications.id"), index=True)
    gmail_id: Mapped[str] = mapped_column(String(100), unique=True)
    gmail_thread: Mapped[str] = mapped_column(String(100))
    gmail_reference: Mapped[str] = mapped_column(String(500), default="")
    sender: Mapped[str] = mapped_column(String(300))
    subject: Mapped[str] = mapped_column(String(600))
    excerpt: Mapped[str] = mapped_column(Text, default="")
    kind: Mapped[str] = mapped_column(String(20))  # what it looks like. The user decides
    state: Mapped[str] = mapped_column(String(20))  # new, or done once the user has answered
    received_at: Mapped[datetime] = mapped_column(UTCDateTime)

    application: Mapped[Application] = relationship(back_populates="replies")
