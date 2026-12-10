from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .models import (
    ApplicationStatus,
    EventSource,
    SuggestionKind,
    SuggestionStatus,
)


# ---------- Status events ----------
class StatusEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    from_status: ApplicationStatus | None = None
    to_status: ApplicationStatus | None = None
    note: str | None = None
    source: EventSource
    created_at: datetime


# ---------- Applications ----------
class ApplicationBase(BaseModel):
    company: str
    title: str
    location: str | None = None
    url: str | None = None
    source: str | None = None
    salary: str | None = None
    status: ApplicationStatus = ApplicationStatus.saved
    description: str | None = None
    skills: str | None = None
    notes: str | None = None
    contact_email: str | None = None
    job_id: str | None = None
    date_applied: datetime | None = None


class ApplicationCreate(ApplicationBase):
    pass


class ApplicationUpdate(BaseModel):
    company: str | None = None
    title: str | None = None
    location: str | None = None
    url: str | None = None
    source: str | None = None
    salary: str | None = None
    status: ApplicationStatus | None = None
    description: str | None = None
    skills: str | None = None
    notes: str | None = None
    contact_email: str | None = None
    job_id: str | None = None
    date_applied: datetime | None = None
    status_note: str | None = None  # optional note attached to a status change

    # Omitting these is fine, but they back NOT NULL columns, so an explicit
    # null (or blank name) must be a 422 rather than a database error.
    @field_validator("company", "title", "status", mode="before")
    @classmethod
    def _reject_null(cls, value):
        if value is None:
            raise ValueError("may be omitted but not null")
        return value

    @field_validator("company", "title")
    @classmethod
    def _reject_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must not be blank")
        return value


class ApplicationOut(ApplicationBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: datetime
    updated_at: datetime


class FollowUpReminderOut(ApplicationOut):
    """A follow-up reminder: the application plus why it is due."""

    days_waiting: int
    threshold_days: int


class EmailActivityOut(BaseModel):
    """Related email / suggestion activity for an application timeline."""

    id: int
    kind: str  # suggestion | processed_email
    subject: str | None = None
    sender: str | None = None
    snippet: str | None = None
    summary: str | None = None
    suggestion_status: SuggestionStatus | None = None
    is_job_related: bool | None = None
    created_at: datetime


class ApplicationDetailOut(ApplicationOut):
    events: list[StatusEventOut] = []
    related_emails: list[EmailActivityOut] = []


class MergeApplicationsIn(BaseModel):
    source_id: int
    target_id: int


class DuplicateGroupOut(BaseModel):
    """Rows that look like one posting split across several applications."""

    company: str
    reason: str
    applications: list[ApplicationOut]


class DuplicatePairIn(BaseModel):
    """Two applications the user says are not duplicates. Order is irrelevant."""

    first_id: int
    second_id: int


class DismissedDuplicateOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    low_id: int
    high_id: int
    created_at: datetime
    # Filled in by the list endpoint so the UI can name the pair.
    applications: list[ApplicationOut] = []


# ---------- Parsing ----------
class ParseRequest(BaseModel):
    text: str = Field(..., min_length=1)


class ParsedJob(BaseModel):
    company: str | None = None
    title: str | None = None
    location: str | None = None
    url: str | None = None
    salary: str | None = None
    source: str | None = None
    description: str | None = None
    skills: list[str] = []


# ---------- Research ----------
class ResearchRequest(BaseModel):
    url: str | None = Field(None, max_length=2048)  # pasted URL; defaults to app.url
    overwrite: bool = False  # also propose fields the user already filled


class ResearchFieldDiff(BaseModel):
    field: str
    current: str | None = None
    proposed: str
    overwrites: bool = False  # current value is user data, not empty/placeholder


class ResearchProposalOut(BaseModel):
    source_url: str
    fields: dict[str, str | None]
    diff: list[ResearchFieldDiff]


class ResearchApplyIn(BaseModel):
    fields: dict[str, str | None]
    overwrite: bool = False
    source_url: str | None = Field(None, max_length=2048)


# ---------- LLM providers ----------
class LLMProviderBase(BaseModel):
    name: str
    provider: str
    model: str
    api_base: str | None = None


class LLMProviderCreate(LLMProviderBase):
    api_key: str | None = None
    is_active: bool = False


class LLMProviderUpdate(BaseModel):
    name: str | None = None
    provider: str | None = None
    model: str | None = None
    api_base: str | None = None
    api_key: str | None = None  # send new key to replace; omit to keep existing
    is_active: bool | None = None


class LLMProviderOut(LLMProviderBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    is_active: bool
    has_api_key: bool = False
    created_at: datetime


class LLMProviderTestIn(BaseModel):
    """Test credentials before or after saving a provider."""

    provider: str
    model: str
    api_key: str | None = None
    api_base: str | None = None


# ---------- Email accounts ----------
EmailAuthType = Literal["password", "oauth_google", "oauth_microsoft"]


class EmailAccountBase(BaseModel):
    name: str
    imap_host: str
    imap_port: int = 993
    username: str
    use_ssl: bool = True
    folder: str = "INBOX"
    active: bool = True
    auth_type: EmailAuthType = "password"
    instant_sync: bool = False


class EmailAccountCreate(EmailAccountBase):
    password: str | None = None
    # Your own OAuth client (see docs/oauth.md); the secret is stored encrypted.
    oauth_client_id: str | None = None
    oauth_client_secret: str | None = None

    @model_validator(mode="after")
    def _credentials_for_auth_type(self) -> EmailAccountCreate:
        if self.auth_type == "password" and not self.password:
            raise ValueError("A password is required for password sign-in")
        if self.auth_type != "password" and not (self.oauth_client_id or "").strip():
            raise ValueError("An OAuth client ID is required for OAuth sign-in")
        return self


class EmailAccountUpdate(BaseModel):
    name: str | None = None
    imap_host: str | None = None
    imap_port: int | None = None
    username: str | None = None
    password: str | None = None
    use_ssl: bool | None = None
    folder: str | None = None
    active: bool | None = None
    auth_type: EmailAuthType | None = None
    instant_sync: bool | None = None
    oauth_client_id: str | None = None
    oauth_client_secret: str | None = None  # send to replace; omit to keep


class EmailAccountOut(EmailAccountBase):
    """Never carries secrets or tokens, only whether they are stored."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    has_password: bool = False
    has_oauth_client_secret: bool = False
    has_oauth_token: bool = False
    last_synced_at: datetime | None = None
    created_at: datetime


class OAuthStartOut(BaseModel):
    auth_url: str


class ConnectionTestRequest(BaseModel):
    imap_host: str
    imap_port: int = 993
    username: str
    password: str
    use_ssl: bool = True
    folder: str = "INBOX"


class ConnectionTestResult(BaseModel):
    ok: bool
    message: str


# ---------- Suggestions ----------
class SuggestionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    application_id: int | None = None
    kind: SuggestionKind
    status: SuggestionStatus
    suggested_status: ApplicationStatus | None = None
    summary: str | None = None
    confidence: int | None = None
    company: str | None = None
    title: str | None = None
    job_id: str | None = None
    email_subject: str | None = None
    email_sender: str | None = None
    email_snippet: str | None = None
    email_date: datetime | None = None
    created_at: datetime


class SuggestionApproveIn(BaseModel):
    company: str | None = None
    title: str | None = None
    suggested_status: ApplicationStatus | None = None


class SuggestionBulkIn(BaseModel):
    ids: list[int] = Field(default_factory=list)


# ---------- Misc ----------
class MessageOut(BaseModel):
    message: str


class SettingsOut(BaseModel):
    email_poll_interval_seconds: int
    auto_apply_suggestions: bool
    min_suggestion_confidence: int = 70
    follow_up_days: int = 14
    hidden_board_statuses: list[ApplicationStatus] = Field(
        default_factory=lambda: [
            ApplicationStatus.phone_screen,
            ApplicationStatus.rejected,
            ApplicationStatus.ghosted,
        ]
    )
    # Only stages the user set explicitly; missing stages use follow_up_days.
    follow_up_days_by_status: dict[ApplicationStatus, int] = Field(default_factory=dict)
    auto_ghost_enabled: bool = False
    auto_ghost_days: int = 45


Days = Annotated[int, Field(ge=1, le=365)]


class SettingsUpdate(BaseModel):
    auto_apply_suggestions: bool | None = None
    email_poll_interval_seconds: int | None = None
    min_suggestion_confidence: int | None = None
    follow_up_days: int | None = None
    hidden_board_statuses: list[ApplicationStatus] | None = None
    # Merged into the stored values; a null value clears that stage's override.
    follow_up_days_by_status: dict[ApplicationStatus, Days | None] | None = None
    auto_ghost_enabled: bool | None = None
    auto_ghost_days: Days | None = None


# ---------- Weekly digest ----------
class DigestChangeOut(BaseModel):
    application_id: int
    company: str
    title: str
    from_status: ApplicationStatus | None = None
    to_status: ApplicationStatus | None = None
    source: EventSource
    created_at: datetime


class DigestOut(BaseModel):
    period_start: datetime
    period_end: datetime
    new_applications: int
    status_changes: int
    online_assessments: int
    phone_screens: int
    interviews: int
    offers: int
    newly_ghosted: int
    pending_review: int
    follow_ups_due: int
    recent_changes: list[DigestChangeOut]


class SyncProgressOut(BaseModel):
    running: bool
    account_id: int | None = None
    account_name: str | None = None
    phase: str = "idle"
    current: int = 0
    total: int = 0
    message: str = ""
    finished: int = 0


class SyncStartedOut(BaseModel):
    """Sync Now / catch-up return at once; follow /sync-progress for the rest."""

    ok: bool = True
    started: bool
    message: str
