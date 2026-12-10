"""Draft a follow-up email for an application. Never sends anything.

Uses the active LLM when there is one and falls back to a fixed template when
it is not configured (or fails), so the feature always produces a draft.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from ..models import Application, Contact
from ..schemas import FollowUpDraftOut
from .llm.service import LLMError, LLMNotConfigured, complete_json

logger = logging.getLogger("tracker.follow_up_draft")

MAX_SUBJECT_LEN = 200
MAX_BODY_LEN = 4000

_SYSTEM_PROMPT = (
    "You write short, polite, professional follow-up emails for job seekers. "
    "Write in the first person as the candidate. Keep the body under 150 words, "
    "do not invent facts, and do not include placeholders other than the "
    "candidate's name signature line '[Your name]'. "
    'Respond with JSON only: {"subject": "...", "body": "..."}'
)


def _days_since(value: datetime | None, now: datetime) -> int | None:
    if value is None:
        return None
    if value.tzinfo is not None:
        value = value.astimezone(timezone.utc).replace(tzinfo=None)
    return max((now.replace(tzinfo=None) - value).days, 0)


def _greeting(contact: Contact | None) -> str:
    if contact is None:
        return "Hello,"
    first = contact.name.strip().split()[0] if contact.name.strip() else ""
    return f"Hi {first}," if first else "Hello,"


def template_draft(app: Application, contact: Contact | None) -> tuple[str, str]:
    subject = f"Following up: {app.title} application at {app.company}"
    applied = ""
    if app.date_applied is not None:
        applied = f" on {app.date_applied:%B} {app.date_applied.day}"
    body = (
        f"{_greeting(contact)}\n\n"
        f"I applied for the {app.title} position at {app.company}{applied} and "
        "wanted to follow up on the status of my application. I remain very "
        "interested in the role and would be glad to share any additional "
        "information that would be helpful.\n\n"
        "Thank you for your time and consideration.\n\n"
        "Best regards,\n[Your name]"
    )
    return subject, body


def _facts(app: Application, contact: Contact | None, now: datetime) -> str:
    lines = [
        f"Company: {app.company}",
        f"Role: {app.title}",
        f"Current status: {app.status.value.replace('_', ' ')}",
    ]
    if app.date_applied:
        lines.append(f"Applied on: {app.date_applied:%Y-%m-%d}")
    waiting = _days_since(app.updated_at, now)
    if waiting is not None:
        lines.append(f"Days since last update: {waiting}")
    if contact is not None:
        lines.append(f"Recipient: {contact.name}" + (f", {contact.role}" if contact.role else ""))
    else:
        lines.append("Recipient: unknown (use a neutral greeting)")
    return "\n".join(lines)


def _clean_llm_text(value: object, limit: int) -> str | None:
    if not isinstance(value, str):
        return None
    value = value.strip()
    return value[:limit] if value else None


def build_draft(
    db: Session,
    app: Application,
    contact: Contact | None,
    *,
    now: datetime | None = None,
) -> FollowUpDraftOut:
    now = now or datetime.now(timezone.utc)
    to = (contact.email if contact and contact.email else None) or app.contact_email or None
    facts = _facts(app, contact, now)  # read before the LLM call releases the session
    fallback_subject, fallback_body = template_draft(app, contact)

    note: str | None = None
    try:
        data = complete_json(
            db,
            [
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": f"Write the follow-up email.\n\n{facts}"},
            ],
            temperature=0.4,
        )
    except LLMNotConfigured:
        note = "No AI provider is configured, so a template was used."
    except LLMError as exc:
        logger.warning("Follow-up draft fell back to template: %s", exc)
        note = "The AI provider failed, so a template was used."
    else:
        if isinstance(data, dict):
            subject = _clean_llm_text(data.get("subject"), MAX_SUBJECT_LEN)
            body = _clean_llm_text(data.get("body"), MAX_BODY_LEN)
            if subject and body:
                # A subject is one line; strip anything that would break a header.
                subject = " ".join(subject.split())
                return FollowUpDraftOut(to=to, subject=subject, body=body, source="llm")
        note = "The AI reply was unusable, so a template was used."

    return FollowUpDraftOut(
        to=to, subject=fallback_subject, body=fallback_body, source="template", note=note
    )
