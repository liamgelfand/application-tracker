from __future__ import annotations

import re
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    computed_field,
    field_validator,
    model_validator,
)

from .models import (
    ApplicationStatus,
    EventSource,
    SuggestionKind,
    SuggestionStatus,
)
from .services.interview_extract import valid_timezone


# ---------- Status events ----------
class StatusEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    from_status: ApplicationStatus | None = None
    to_status: ApplicationStatus | None = None
    note: str | None = None
    source: EventSource
    created_at: datetime


# ---------- Tags ----------
_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


def _clean_tag_name(value: str) -> str:
    value = " ".join(value.split())
    if not value:
        raise ValueError("Tag name cannot be empty")
    return value


def _check_color(value: str | None) -> str | None:
    if value is not None and not _COLOR_RE.match(value):
        raise ValueError("Color must look like #rrggbb")
    return value.lower() if value else value


class TagCreate(BaseModel):
    name: str = Field(..., max_length=50)
    color: str | None = None

    _name = field_validator("name")(_clean_tag_name)
    _color = field_validator("color")(_check_color)


class TagUpdate(BaseModel):
    name: str | None = Field(None, max_length=50)
    color: str | None = None

    @field_validator("name")
    @classmethod
    def _name(cls, v: str | None) -> str | None:
        return None if v is None else _clean_tag_name(v)

    _color = field_validator("color")(_check_color)

    @model_validator(mode="after")
    def _no_null_name(self) -> "TagUpdate":
        # A name is required, so an explicit null must not clear it.
        if "name" in self.model_fields_set and self.name is None:
            raise ValueError("name cannot be null")
        return self


class TagOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    color: str | None = None


class TagWithCountOut(TagOut):
    application_count: int = 0


class ApplicationTagsIn(BaseModel):
    tag_ids: list[int] = Field(default_factory=list, max_length=50)


# ---------- Saved views ----------
class SavedViewConfig(BaseModel):
    """The list state a view restores. Unknown keys are rejected."""

    model_config = ConfigDict(extra="forbid")

    status: ApplicationStatus | None = None
    search: str = Field("", max_length=200)
    tag_ids: list[int] = Field(default_factory=list, max_length=20)
    sort: Literal["updated", "created", "company", "title", "status", "date_applied"] = (
        "updated"
    )
    direction: Literal["asc", "desc"] = "desc"


def _clean_view_name(value: str) -> str:
    value = " ".join(value.split())
    if not value:
        raise ValueError("View name cannot be empty")
    return value


class SavedViewCreate(BaseModel):
    name: str = Field(..., max_length=80)
    config: SavedViewConfig

    _name = field_validator("name")(_clean_view_name)


class SavedViewUpdate(BaseModel):
    name: str | None = Field(None, max_length=80)
    config: SavedViewConfig | None = None

    @field_validator("name")
    @classmethod
    def _name(cls, v: str | None) -> str | None:
        return None if v is None else _clean_view_name(v)

    @model_validator(mode="after")
    def _no_nulls(self) -> "SavedViewUpdate":
        for field in ("name", "config"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class SavedViewOut(BaseModel):
    id: int
    name: str
    config: SavedViewConfig
    created_at: datetime


# ---------- Bulk edit ----------
BULK_MAX_IDS = 200


class BulkEditIn(BaseModel):
    ids: list[int] = Field(..., min_length=1, max_length=BULK_MAX_IDS)
    action: Literal["set_status", "add_tags", "remove_tags", "delete"]
    status: ApplicationStatus | None = None
    tag_ids: list[int] = Field(default_factory=list, max_length=50)

    @model_validator(mode="after")
    def _check_action(self) -> "BulkEditIn":
        if self.action == "set_status" and self.status is None:
            raise ValueError("status is required for set_status")
        if self.action in ("add_tags", "remove_tags") and not self.tag_ids:
            raise ValueError("tag_ids is required for tag actions")
        return self


class BulkEditOut(BaseModel):
    affected: int
    message: str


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
    tags: list[TagOut] = []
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
    # Set for interview_time suggestions: the times to choose from.
    proposed_interviews: list[ProposedInterviewOut] = []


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
    resume_text: str = ""


MAX_RESUME_CHARS = 30000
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
    # Empty string clears it; null leaves it unchanged.
    resume_text: str | None = Field(None, max_length=MAX_RESUME_CHARS)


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


# ---------- Contacts ----------
_EMAIL_RE = re.compile(r"^[^@\s<>,;]+@[^@\s<>,;]+\.[^@\s<>,;]+$")
DEFAULT_RELATIONSHIP = "recruiter"


def _blank_to_none(value):
    if isinstance(value, str):
        value = value.strip()
        return value or None
    return value


def _clean_email(value: str | None) -> str | None:
    value = _blank_to_none(value)
    if value is None:
        return None
    value = value.lower()
    if len(value) > 255 or not _EMAIL_RE.match(value):
        raise ValueError("must be a valid email address")
    return value


def _clean_linkedin(value: str | None) -> str | None:
    value = _blank_to_none(value)
    if value is None:
        return None
    # Rendered as a link, so only web URLs (never javascript: and friends).
    if not re.match(r"^https?://[^\s]+$", value, re.IGNORECASE):
        raise ValueError("must be an http(s) URL")
    return value


def _clean_relationship(value: str) -> str:
    value = (value or "").strip()
    if not value:
        raise ValueError("must not be blank")
    return value


class ContactBase(BaseModel):
    name: str = Field(max_length=255)
    email: str | None = None
    phone: str | None = Field(None, max_length=64)
    company: str | None = Field(None, max_length=255)
    role: str | None = Field(None, max_length=255)
    linkedin: str | None = Field(None, max_length=512)
    notes: str | None = None

    @field_validator("name")
    @classmethod
    def _name_not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("must not be blank")
        return value

    @field_validator("email")
    @classmethod
    def _email_valid(cls, value: str | None) -> str | None:
        return _clean_email(value)

    @field_validator("linkedin")
    @classmethod
    def _linkedin_valid(cls, value: str | None) -> str | None:
        return _clean_linkedin(value)

    @field_validator("phone", "company", "role", "notes")
    @classmethod
    def _optional_text(cls, value: str | None) -> str | None:
        return _blank_to_none(value)


class ContactCreate(ContactBase):
    pass


class ContactUpdate(BaseModel):
    name: str | None = Field(None, max_length=255)
    email: str | None = None
    phone: str | None = Field(None, max_length=64)
    company: str | None = Field(None, max_length=255)
    role: str | None = Field(None, max_length=255)
    linkedin: str | None = Field(None, max_length=512)
    notes: str | None = None

    # name backs a NOT NULL column: omitting it is fine, an explicit null is not.
    @field_validator("name", mode="before")
    @classmethod
    def _reject_null(cls, value):
        if value is None:
            raise ValueError("may be omitted but not null")
        return value

    @field_validator("name")
    @classmethod
    def _name_not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("must not be blank")
        return value

    @field_validator("email")
    @classmethod
    def _email_valid(cls, value: str | None) -> str | None:
        return _clean_email(value)

    @field_validator("linkedin")
    @classmethod
    def _linkedin_valid(cls, value: str | None) -> str | None:
        return _clean_linkedin(value)

    @field_validator("phone", "company", "role", "notes")
    @classmethod
    def _optional_text(cls, value: str | None) -> str | None:
        return _blank_to_none(value)


class ContactOut(ContactBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: datetime
    application_count: int = 0


class ContactLinkedApplicationOut(BaseModel):
    application_id: int
    company: str
    title: str
    status: ApplicationStatus
    relationship: str


class ContactDetailOut(ContactOut):
    applications: list[ContactLinkedApplicationOut] = []


class ContactPageOut(BaseModel):
    items: list[ContactOut]
    total: int
    limit: int
    offset: int


class ContactLinkIn(BaseModel):
    application_id: int
    relationship: str = Field(DEFAULT_RELATIONSHIP, max_length=64)

    @field_validator("relationship")
    @classmethod
    def _relationship_valid(cls, value: str) -> str:
        return _clean_relationship(value)


class ContactLinkUpdate(BaseModel):
    relationship: str = Field(max_length=64)

    @field_validator("relationship")
    @classmethod
    def _relationship_valid(cls, value: str) -> str:
        return _clean_relationship(value)


class ApplicationContactOut(BaseModel):
    """A contact as shown on one application, with how they relate to it."""

    contact: ContactOut
    relationship: str


class ContactSuggestionOut(BaseModel):
    """A person seen on an application's emails who is not yet linked to it."""

    email: str
    name: str
    company: str | None = None
    relationship: str = DEFAULT_RELATIONSHIP
    application_ids: list[int]
    # Set when a contact with this email exists: confirming only adds links.
    existing_contact_id: int | None = None


class ContactSuggestionConfirmItem(BaseModel):
    email: str
    name: str = Field(max_length=255)
    company: str | None = Field(None, max_length=255)
    relationship: str = Field(DEFAULT_RELATIONSHIP, max_length=64)
    application_ids: list[int] = Field(min_length=1)

    @field_validator("email")
    @classmethod
    def _email_valid(cls, value: str) -> str:
        cleaned = _clean_email(value)
        if cleaned is None:
            raise ValueError("must be a valid email address")
        return cleaned

    @field_validator("name")
    @classmethod
    def _name_not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("must not be blank")
        return value

    @field_validator("company")
    @classmethod
    def _company_clean(cls, value: str | None) -> str | None:
        return _blank_to_none(value)

    @field_validator("relationship")
    @classmethod
    def _relationship_valid(cls, value: str) -> str:
        return _clean_relationship(value)


class ContactSuggestionConfirmIn(BaseModel):
    items: list[ContactSuggestionConfirmItem] = Field(min_length=1, max_length=200)


class ContactSuggestionConfirmOut(BaseModel):
    created: int
    linked: int


# ---------- Follow-up drafts ----------
class FollowUpDraftIn(BaseModel):
    contact_id: int | None = None


class FollowUpDraftOut(BaseModel):
    to: str | None = None
    subject: str
    body: str
    source: Literal["llm", "template"]
    # Why the template was used instead of the model, when it was.
    note: str | None = None


# ---------- Interviews ----------
InterviewKind = Literal[
    "phone", "video", "onsite", "technical", "behavioral", "final", "other"
]
_VIDEO_LINK_RE = re.compile(r"^https?://[^\s<>\"']+$", re.IGNORECASE)


def _aware(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("must include a UTC offset, e.g. 2026-03-04T14:00:00-05:00")
    return value


def _clean_timezone(value: str) -> str:
    value = value.strip()
    if not value or not valid_timezone(value):
        raise ValueError("must be an IANA timezone name, e.g. America/New_York")
    return value


def _clean_video_link(value: str | None) -> str | None:
    value = _blank_to_none(value)
    if value is not None and not _VIDEO_LINK_RE.match(value):
        raise ValueError("must be an http(s) link")
    return value


class InterviewBase(BaseModel):
    scheduled_at: datetime
    timezone: str = "UTC"  # zone to display the time in; scheduled_at is the instant
    duration_minutes: int = Field(60, ge=5, le=1440)
    kind: InterviewKind = "video"
    location: str | None = Field(None, max_length=255)
    video_link: str | None = Field(None, max_length=1024)
    notes: str | None = Field(None, max_length=10000)

    @field_validator("scheduled_at")
    @classmethod
    def _scheduled_at_aware(cls, value: datetime) -> datetime:
        return _aware(value)

    @field_validator("timezone")
    @classmethod
    def _timezone_valid(cls, value: str) -> str:
        return _clean_timezone(value)

    @field_validator("video_link")
    @classmethod
    def _video_link_valid(cls, value: str | None) -> str | None:
        return _clean_video_link(value)

    @field_validator("location", "notes")
    @classmethod
    def _optional_text(cls, value: str | None) -> str | None:
        return _blank_to_none(value)


class InterviewCreate(InterviewBase):
    pass


class InterviewUpdate(BaseModel):
    scheduled_at: datetime | None = None
    timezone: str | None = None
    duration_minutes: int | None = Field(None, ge=5, le=1440)
    kind: InterviewKind | None = None
    location: str | None = Field(None, max_length=255)
    video_link: str | None = Field(None, max_length=1024)
    notes: str | None = Field(None, max_length=10000)

    # These back NOT NULL columns: omitting them is fine, an explicit null is not.
    @field_validator("scheduled_at", "timezone", "duration_minutes", "kind", mode="before")
    @classmethod
    def _reject_null(cls, value):
        if value is None:
            raise ValueError("may be omitted but not null")
        return value

    @field_validator("scheduled_at")
    @classmethod
    def _scheduled_at_aware(cls, value: datetime) -> datetime:
        return _aware(value)

    @field_validator("timezone")
    @classmethod
    def _timezone_valid(cls, value: str) -> str:
        return _clean_timezone(value)

    @field_validator("video_link")
    @classmethod
    def _video_link_valid(cls, value: str | None) -> str | None:
        return _clean_video_link(value)

    @field_validator("location", "notes")
    @classmethod
    def _optional_text(cls, value: str | None) -> str | None:
        return _blank_to_none(value)


class InterviewOut(InterviewBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    application_id: int
    created_at: datetime
    updated_at: datetime


class InterviewListItemOut(InterviewOut):
    """An interview with the application it belongs to, for cross-application lists."""

    company: str
    title: str


class ProposedInterviewOut(BaseModel):
    """A time found in an email. Nothing is created until the user confirms."""

    local: datetime  # wall-clock time as written (no zone)
    timezone: str | None = None  # None when the email names no recognisable zone
    scheduled_at: datetime | None = None  # the instant, when the zone is known
    duration_minutes: int | None = None
    kind: str | None = None
    video_link: str | None = None


class InterviewConfirmIn(InterviewCreate):
    # Needed when the suggestion isn't attached to an application yet.
    application_id: int | None = None


# ---------- Offers ----------
OfferStatus = Literal["pending", "negotiating", "accepted", "declined", "expired"]
WorkMode = Literal["onsite", "hybrid", "remote"]
Money = Annotated[int, Field(ge=0, le=100_000_000)]


class OfferBase(BaseModel):
    base_salary: Money = 0
    bonus: Money = 0  # annual
    equity: Money = 0  # total grant value
    equity_vest_years: int = Field(4, ge=1, le=10)
    sign_on: Money = 0  # one-time
    pto_days: int | None = Field(None, ge=0, le=365)
    benefits_notes: str | None = Field(None, max_length=10000)
    location: str | None = Field(None, max_length=255)
    work_mode: WorkMode | None = None
    start_date: date | None = None
    deadline: date | None = None
    status: OfferStatus = "pending"

    @field_validator("benefits_notes", "location")
    @classmethod
    def _optional_text(cls, value: str | None) -> str | None:
        return _blank_to_none(value)


class OfferCreate(OfferBase):
    pass


class OfferUpdate(BaseModel):
    base_salary: Money | None = None
    bonus: Money | None = None
    equity: Money | None = None
    equity_vest_years: int | None = Field(None, ge=1, le=10)
    sign_on: Money | None = None
    pto_days: int | None = Field(None, ge=0, le=365)
    benefits_notes: str | None = Field(None, max_length=10000)
    location: str | None = Field(None, max_length=255)
    work_mode: WorkMode | None = None
    start_date: date | None = None
    deadline: date | None = None
    status: OfferStatus | None = None

    # These back NOT NULL columns: omitting them is fine, an explicit null is not.
    @field_validator(
        "base_salary",
        "bonus",
        "equity",
        "equity_vest_years",
        "sign_on",
        "status",
        mode="before",
    )
    @classmethod
    def _reject_null(cls, value):
        if value is None:
            raise ValueError("may be omitted but not null")
        return value

    @field_validator("benefits_notes", "location")
    @classmethod
    def _optional_text(cls, value: str | None) -> str | None:
        return _blank_to_none(value)


class OfferOut(OfferBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    application_id: int
    created_at: datetime
    updated_at: datetime

    @computed_field  # type: ignore[prop-decorator]
    @property
    def first_year_total(self) -> int:
        """Base + bonus + one year of vesting equity + sign-on."""
        return (
            self.base_salary
            + self.bonus
            + round(self.equity / self.equity_vest_years)
            + self.sign_on
        )


class OfferListItemOut(OfferOut):
    """An offer with the application it belongs to, for the comparison page."""

    company: str
    title: str


# ---------- Resume tailoring ----------
class BulletSuggestionOut(BaseModel):
    original: str  # a line taken from the user's resume
    suggested: str


class ResumeTailoringOut(BaseModel):
    source: Literal["llm", "keywords"]
    matched_keywords: list[str] = []
    missing_keywords: list[str] = []
    bullet_suggestions: list[BulletSuggestionOut] = []
    cover_letter: str | None = None
    # Why only the keyword report was produced, when that is the case.
    note: str | None = None
