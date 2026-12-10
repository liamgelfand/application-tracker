from __future__ import annotations

import re
from datetime import datetime
from typing import Literal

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


class ApplicationOut(ApplicationBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    tags: list[TagOut] = []
    created_at: datetime
    updated_at: datetime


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
class EmailAccountBase(BaseModel):
    name: str
    imap_host: str
    imap_port: int = 993
    username: str
    use_ssl: bool = True
    folder: str = "INBOX"
    active: bool = True


class EmailAccountCreate(EmailAccountBase):
    password: str


class EmailAccountUpdate(BaseModel):
    name: str | None = None
    imap_host: str | None = None
    imap_port: int | None = None
    username: str | None = None
    password: str | None = None
    use_ssl: bool | None = None
    folder: str | None = None
    active: bool | None = None


class EmailAccountOut(EmailAccountBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    last_synced_at: datetime | None = None
    created_at: datetime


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


class SettingsUpdate(BaseModel):
    auto_apply_suggestions: bool | None = None
    email_poll_interval_seconds: int | None = None
    min_suggestion_confidence: int | None = None
    follow_up_days: int | None = None
    hidden_board_statuses: list[ApplicationStatus] | None = None


class SyncProgressOut(BaseModel):
    running: bool
    account_id: int | None = None
    account_name: str | None = None
    phase: str = "idle"
    current: int = 0
    total: int = 0
    message: str = ""
