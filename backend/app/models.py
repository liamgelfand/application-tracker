from __future__ import annotations

import enum
from datetime import date, datetime, timezone

from sqlalchemy import (
    Boolean,
    Column,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    String,
    Table,
    Text,
    TypeDecorator,
    UniqueConstraint,
    false,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def _now() -> datetime:
    return datetime.now(timezone.utc)


class UTCDateTime(TypeDecorator):
    """Timezone-aware datetimes on SQLite, which drops tzinfo.

    Values are stored as naive UTC and come back as aware UTC. Writing a naive
    datetime is a bug in the caller, so it raises instead of guessing a zone.
    """

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("naive datetime; a timezone is required")
        return value.astimezone(timezone.utc).replace(tzinfo=None)

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        return value.replace(tzinfo=timezone.utc)


class ApplicationStatus(str, enum.Enum):
    saved = "saved"
    applied = "applied"
    online_assessment = "online_assessment"
    phone_screen = "phone_screen"
    interview = "interview"
    offer = "offer"
    rejected = "rejected"
    ghosted = "ghosted"
    accepted = "accepted"


class EventSource(str, enum.Enum):
    manual = "manual"
    email = "email"
    system = "system"


class SuggestionStatus(str, enum.Enum):
    pending = "pending"
    approved = "approved"
    rejected = "rejected"


class SuggestionKind(str, enum.Enum):
    status_change = "status_change"
    new_application = "new_application"
    note = "note"
    # A proposed interview time found in an email. Never applied automatically:
    # the user confirms it (api/interviews.py) or dismisses it.
    interview_time = "interview_time"


application_tags = Table(
    "application_tags",
    Base.metadata,
    Column(
        "application_id",
        ForeignKey("applications.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column("tag_id", ForeignKey("tags.id", ondelete="CASCADE"), primary_key=True, index=True),
)


class Tag(Base):
    __tablename__ = "tags"

    id: Mapped[int] = mapped_column(primary_key=True)
    # Unique case-insensitively; enforced in the API (see api/tags.py).
    name: Mapped[str] = mapped_column(String(50), unique=True)
    color: Mapped[str | None] = mapped_column(String(7), nullable=True)  # "#rrggbb"
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)

    applications: Mapped[list["Application"]] = relationship(
        secondary=application_tags, back_populates="tags"
    )


class SavedView(Base):
    """A named filter/sort/search combination for the applications list."""

    __tablename__ = "saved_views"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80), unique=True)
    config: Mapped[str] = mapped_column(Text)  # JSON string, validated on write
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class Application(Base):
    __tablename__ = "applications"

    id: Mapped[int] = mapped_column(primary_key=True)
    company: Mapped[str] = mapped_column(String(255), index=True)
    title: Mapped[str] = mapped_column(String(255))
    location: Mapped[str | None] = mapped_column(String(255), nullable=True)
    url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    source: Mapped[str | None] = mapped_column(String(255), nullable=True)
    salary: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status: Mapped[ApplicationStatus] = mapped_column(
        Enum(ApplicationStatus, native_enum=False, length=32),
        default=ApplicationStatus.saved,
        index=True,
    )
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    skills: Mapped[str | None] = mapped_column(Text, nullable=True)  # comma-separated
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    contact_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Employer req / posting id (e.g. IBM "128506") — distinguishes multiple roles
    # at the same company.
    job_id: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    date_applied: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Snapshot of updated_at when the user dismissed the follow-up reminder. The
    # reminder stays hidden until the application changes again.
    follow_up_dismissed_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)

    events: Mapped[list["StatusEvent"]] = relationship(
        back_populates="application",
        cascade="all, delete-orphan",
        order_by="StatusEvent.created_at.desc(), StatusEvent.id.desc()",
    )
    suggestions: Mapped[list["Suggestion"]] = relationship(
        back_populates="application", cascade="all, delete-orphan"
    )
    tags: Mapped[list["Tag"]] = relationship(
        secondary=application_tags,
        back_populates="applications",
        order_by="Tag.name",
    )
    interviews: Mapped[list["Interview"]] = relationship(
        back_populates="application",
        cascade="all, delete-orphan",
        order_by="Interview.scheduled_at, Interview.id",
    )
    offers: Mapped[list["Offer"]] = relationship(
        back_populates="application",
        cascade="all, delete-orphan",
        order_by="Offer.id",
    )


class Contact(Base):
    """A person tied to the job hunt (recruiter, hiring manager, referral...)."""

    __tablename__ = "contacts"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255), index=True)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    phone: Mapped[str | None] = mapped_column(String(64), nullable=True)
    company: Mapped[str | None] = mapped_column(String(255), nullable=True)
    role: Mapped[str | None] = mapped_column(String(255), nullable=True)
    linkedin: Mapped[str | None] = mapped_column(String(512), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)

    links: Mapped[list["ApplicationContact"]] = relationship(
        back_populates="contact", cascade="all, delete-orphan"
    )


class ApplicationContact(Base):
    """Many-to-many link between an application and a contact, with a label.

    SQLite doesn't enforce FKs here, so deleting or merging an application
    removes/moves its rows explicitly (see api/applications.py).
    """

    __tablename__ = "application_contacts"

    application_id: Mapped[int] = mapped_column(
        ForeignKey("applications.id", ondelete="CASCADE"), primary_key=True
    )
    contact_id: Mapped[int] = mapped_column(
        ForeignKey("contacts.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    # Free-form label: recruiter, hiring manager, referral, ...
    relationship_label: Mapped[str] = mapped_column(
        String(64), default="recruiter", server_default="recruiter"
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)

    contact: Mapped["Contact"] = relationship(back_populates="links")
    application: Mapped["Application"] = relationship()


class Interview(Base):
    """A scheduled interview. ``scheduled_at`` is an aware instant (UTC in the
    database); ``timezone`` is the IANA zone it should be shown in."""

    __tablename__ = "interviews"

    id: Mapped[int] = mapped_column(primary_key=True)
    application_id: Mapped[int] = mapped_column(
        ForeignKey("applications.id", ondelete="CASCADE"), index=True
    )
    scheduled_at: Mapped[datetime] = mapped_column(UTCDateTime, index=True)
    timezone: Mapped[str] = mapped_column(String(64), default="UTC", server_default="UTC")
    duration_minutes: Mapped[int] = mapped_column(Integer, default=60, server_default="60")
    # phone | video | onsite | technical | behavioral | final | other
    kind: Mapped[str] = mapped_column(String(32), default="video", server_default="video")
    location: Mapped[str | None] = mapped_column(String(255), nullable=True)
    video_link: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)

    application: Mapped["Application"] = relationship(back_populates="interviews")


class Offer(Base):
    """A job offer. Money is whole currency units per year (equity is the total
    grant, spread over ``equity_vest_years``)."""

    __tablename__ = "offers"

    id: Mapped[int] = mapped_column(primary_key=True)
    application_id: Mapped[int] = mapped_column(
        ForeignKey("applications.id", ondelete="CASCADE"), index=True
    )
    base_salary: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    bonus: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    equity: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    equity_vest_years: Mapped[int] = mapped_column(Integer, default=4, server_default="4")
    sign_on: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    pto_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    benefits_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    location: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # onsite | hybrid | remote
    work_mode: Mapped[str | None] = mapped_column(String(16), nullable=True)
    start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    deadline: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    # pending | negotiating | accepted | declined | expired
    status: Mapped[str] = mapped_column(String(16), default="pending", server_default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)

    application: Mapped["Application"] = relationship(back_populates="offers")


class StatusEvent(Base):
    __tablename__ = "status_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    application_id: Mapped[int] = mapped_column(
        ForeignKey("applications.id", ondelete="CASCADE"), index=True
    )
    from_status: Mapped[ApplicationStatus | None] = mapped_column(
        Enum(ApplicationStatus, native_enum=False, length=32), nullable=True
    )
    to_status: Mapped[ApplicationStatus | None] = mapped_column(
        Enum(ApplicationStatus, native_enum=False, length=32), nullable=True
    )
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    source: Mapped[EventSource] = mapped_column(Enum(EventSource), default=EventSource.manual)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)

    application: Mapped["Application"] = relationship(back_populates="events")


class DismissedDuplicate(Base):
    """A pair the user said is not a duplicate, so it stops being suggested.

    Stored order-independently: low_id is always the smaller application id.
    SQLite doesn't enforce FKs here, so deleting/merging an application also
    removes its rows explicitly (see api/applications.py).
    """

    __tablename__ = "dismissed_duplicates"
    __table_args__ = (UniqueConstraint("low_id", "high_id", name="uq_dismissed_pair"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    low_id: Mapped[int] = mapped_column(
        ForeignKey("applications.id", ondelete="CASCADE"), index=True
    )
    high_id: Mapped[int] = mapped_column(
        ForeignKey("applications.id", ondelete="CASCADE"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class EmailAccount(Base):
    __tablename__ = "email_accounts"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255))
    imap_host: Mapped[str] = mapped_column(String(255))
    imap_port: Mapped[int] = mapped_column(Integer, default=993)
    username: Mapped[str] = mapped_column(String(255))
    password_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    use_ssl: Mapped[bool] = mapped_column(Boolean, default=True)
    folder: Mapped[str] = mapped_column(String(255), default="INBOX")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_seen_uid: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # IMAP UIDVALIDITY of `folder` when last_seen_uid was recorded; a change
    # means the server renumbered the folder and old UIDs are meaningless.
    uid_validity: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # 'password' (IMAP LOGIN) | 'oauth_google' | 'oauth_microsoft' (XOAUTH2).
    auth_type: Mapped[str] = mapped_column(
        String(32), default="password", server_default="password"
    )
    # The user's own OAuth client; every secret below is encrypted.
    oauth_client_id: Mapped[str | None] = mapped_column(String(512), nullable=True)
    oauth_client_secret_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    oauth_refresh_token_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    oauth_access_token_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Naive UTC expiry of the access token.
    oauth_expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Keep an IMAP IDLE connection open and sync as soon as mail arrives.
    instant_sync: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false()
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class ProcessedEmail(Base):
    __tablename__ = "processed_emails"

    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(
        ForeignKey("email_accounts.id", ondelete="CASCADE"), index=True
    )
    message_uid: Mapped[str] = mapped_column(String(255), index=True)
    message_id: Mapped[str | None] = mapped_column(String(512), nullable=True)
    subject: Mapped[str | None] = mapped_column(Text, nullable=True)
    sender: Mapped[str | None] = mapped_column(String(512), nullable=True)
    received_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    is_job_related: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class Suggestion(Base):
    __tablename__ = "suggestions"

    id: Mapped[int] = mapped_column(primary_key=True)
    application_id: Mapped[int | None] = mapped_column(
        ForeignKey("applications.id", ondelete="CASCADE"), nullable=True, index=True
    )
    kind: Mapped[SuggestionKind] = mapped_column(Enum(SuggestionKind))
    status: Mapped[SuggestionStatus] = mapped_column(
        Enum(SuggestionStatus), default=SuggestionStatus.pending, index=True
    )
    suggested_status: Mapped[ApplicationStatus | None] = mapped_column(
        Enum(ApplicationStatus, native_enum=False, length=32), nullable=True
    )
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    payload: Mapped[str | None] = mapped_column(Text, nullable=True)  # JSON string
    confidence: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 0-100
    email_subject: Mapped[str | None] = mapped_column(Text, nullable=True)
    email_sender: Mapped[str | None] = mapped_column(String(512), nullable=True)
    email_snippet: Mapped[str | None] = mapped_column(Text, nullable=True)
    # When the email was actually sent. Timelines and ordering use this rather
    # than created_at, which is only when the sync happened to run.
    email_date: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)

    application: Mapped["Application | None"] = relationship(back_populates="suggestions")


class LLMProvider(Base):
    __tablename__ = "llm_providers"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255))  # user-friendly label
    provider: Mapped[str] = mapped_column(String(64))  # openai|anthropic|gemini|ollama|...
    model: Mapped[str] = mapped_column(String(255))
    api_key_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    api_base: Mapped[str | None] = mapped_column(String(512), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class Setting(Base):
    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String(255), primary_key=True)
    value: Mapped[str | None] = mapped_column(Text, nullable=True)
