from datetime import datetime

from sqlalchemy import ForeignKey, Index, Integer, String, Text, UniqueConstraint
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
    external_id: Mapped[str] = mapped_column(String(100))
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
