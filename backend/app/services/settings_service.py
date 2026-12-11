from __future__ import annotations

import json

from sqlalchemy.orm import Session

from ..models import ApplicationStatus, Setting

AUTO_APPLY_KEY = "auto_apply_suggestions"
POLL_INTERVAL_KEY = "email_poll_interval_seconds"
MIN_CONFIDENCE_KEY = "min_suggestion_confidence"
FOLLOW_UP_DAYS_KEY = "follow_up_days"
HIDDEN_BOARD_KEY = "hidden_board_statuses"
FOLLOW_UP_BY_STATUS_KEY = "follow_up_days_by_status"
AUTO_GHOST_ENABLED_KEY = "auto_ghost_enabled"
AUTO_GHOST_DAYS_KEY = "auto_ghost_days"
RESUME_TEXT_KEY = "resume_text"

MIN_POLL_INTERVAL = 60
MAX_POLL_INTERVAL = 86400
DEFAULT_MIN_CONFIDENCE = 70
DEFAULT_FOLLOW_UP_DAYS = 14
DEFAULT_AUTO_GHOST_DAYS = 45
MIN_DAYS = 1
MAX_DAYS = 365
# Stages still waiting on the employer: they get follow-up reminders and can be
# auto-ghosted. Everything else (saved, offer, and the closed statuses) is never
# touched.
FOLLOW_UP_STATUSES = (
    ApplicationStatus.applied,
    ApplicationStatus.online_assessment,
    ApplicationStatus.phone_screen,
    ApplicationStatus.interview,
)
DEFAULT_HIDDEN_BOARD_STATUSES = [
    ApplicationStatus.phone_screen,
    ApplicationStatus.rejected,
    ApplicationStatus.ghosted,
]


def get_setting(db: Session, key: str, default: str | None = None) -> str | None:
    row = db.get(Setting, key)
    return row.value if row else default


def set_setting(db: Session, key: str, value: str) -> None:
    row = db.get(Setting, key)
    if row:
        row.value = value
    else:
        db.add(Setting(key=key, value=value))
    db.commit()


def get_auto_apply(db: Session) -> bool:
    return get_setting(db, AUTO_APPLY_KEY, "false") == "true"


def set_auto_apply(db: Session, value: bool) -> None:
    set_setting(db, AUTO_APPLY_KEY, "true" if value else "false")


def get_poll_interval(db: Session, default: int) -> int:
    raw = get_setting(db, POLL_INTERVAL_KEY)
    if raw is None:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def set_poll_interval(db: Session, seconds: int) -> int:
    seconds = max(MIN_POLL_INTERVAL, min(MAX_POLL_INTERVAL, int(seconds)))
    set_setting(db, POLL_INTERVAL_KEY, str(seconds))
    return seconds


def get_min_confidence(db: Session, default: int = DEFAULT_MIN_CONFIDENCE) -> int:
    raw = get_setting(db, MIN_CONFIDENCE_KEY)
    if raw is None:
        return default
    try:
        return max(0, min(100, int(raw)))
    except ValueError:
        return default


def set_min_confidence(db: Session, value: int) -> int:
    value = max(0, min(100, int(value)))
    set_setting(db, MIN_CONFIDENCE_KEY, str(value))
    return value


def get_follow_up_days(db: Session, default: int = DEFAULT_FOLLOW_UP_DAYS) -> int:
    raw = get_setting(db, FOLLOW_UP_DAYS_KEY)
    if raw is None:
        return default
    try:
        return max(1, min(365, int(raw)))
    except ValueError:
        return default


def set_follow_up_days(db: Session, value: int) -> int:
    value = max(1, min(365, int(value)))
    set_setting(db, FOLLOW_UP_DAYS_KEY, str(value))
    return value


def _check_days(value: int) -> int:
    value = int(value)
    if not MIN_DAYS <= value <= MAX_DAYS:
        raise ValueError(f"Days must be between {MIN_DAYS} and {MAX_DAYS}")
    return value


def get_follow_up_overrides(db: Session) -> dict[ApplicationStatus, int]:
    """Per-stage follow-up windows the user set explicitly (no fallbacks)."""
    raw = get_setting(db, FOLLOW_UP_BY_STATUS_KEY)
    if raw is None:
        return {}
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    if not isinstance(data, dict):
        return {}
    out: dict[ApplicationStatus, int] = {}
    for key, value in data.items():
        try:
            status = ApplicationStatus(key)
            days = _check_days(value)
        except (TypeError, ValueError):
            continue
        if status in FOLLOW_UP_STATUSES:
            out[status] = days
    return out


def set_follow_up_overrides(
    db: Session, updates: dict[ApplicationStatus, int | None]
) -> dict[ApplicationStatus, int]:
    """Merge per-stage windows into the stored ones; None clears a stage.

    Raises ValueError for a stage that has no follow-ups or days outside 1-365.
    """
    current = get_follow_up_overrides(db)
    for status, days in updates.items():
        status = ApplicationStatus(status)
        if status not in FOLLOW_UP_STATUSES:
            raise ValueError(f"No follow-up reminders for status '{status.value}'")
        if days is None:
            current.pop(status, None)
        else:
            current[status] = _check_days(days)
    set_setting(
        db,
        FOLLOW_UP_BY_STATUS_KEY,
        json.dumps({s.value: d for s, d in current.items()}),
    )
    return current


def get_follow_up_thresholds(db: Session) -> dict[ApplicationStatus, int]:
    """Effective window per follow-up stage, falling back to follow_up_days."""
    fallback = get_follow_up_days(db)
    overrides = get_follow_up_overrides(db)
    return {s: overrides.get(s, fallback) for s in FOLLOW_UP_STATUSES}


def get_auto_ghost_enabled(db: Session) -> bool:
    return get_setting(db, AUTO_GHOST_ENABLED_KEY, "false") == "true"


def set_auto_ghost_enabled(db: Session, value: bool) -> None:
    set_setting(db, AUTO_GHOST_ENABLED_KEY, "true" if value else "false")


def get_auto_ghost_days(db: Session) -> int:
    raw = get_setting(db, AUTO_GHOST_DAYS_KEY)
    if raw is None:
        return DEFAULT_AUTO_GHOST_DAYS
    try:
        return _check_days(int(raw))
    except ValueError:
        return DEFAULT_AUTO_GHOST_DAYS


def set_auto_ghost_days(db: Session, value: int) -> int:
    value = _check_days(value)
    set_setting(db, AUTO_GHOST_DAYS_KEY, str(value))
    return value


def get_resume_text(db: Session) -> str:
    return get_setting(db, RESUME_TEXT_KEY, "") or ""


def set_resume_text(db: Session, value: str) -> str:
    value = value.strip()
    set_setting(db, RESUME_TEXT_KEY, value)
    return value


def _ordered_statuses(statuses: list[ApplicationStatus]) -> list[ApplicationStatus]:
    wanted = set(statuses)
    return [s for s in ApplicationStatus if s in wanted]


def get_hidden_board_statuses(db: Session) -> list[ApplicationStatus]:
    raw = get_setting(db, HIDDEN_BOARD_KEY)
    if raw is None:
        return list(DEFAULT_HIDDEN_BOARD_STATUSES)
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return list(DEFAULT_HIDDEN_BOARD_STATUSES)
    if not isinstance(data, list):
        return list(DEFAULT_HIDDEN_BOARD_STATUSES)
    parsed: list[ApplicationStatus] = []
    for item in data:
        try:
            parsed.append(ApplicationStatus(item))
        except ValueError:
            continue
    return _ordered_statuses(parsed)


def set_hidden_board_statuses(
    db: Session, statuses: list[ApplicationStatus]
) -> list[ApplicationStatus]:
    unique = _ordered_statuses(list(dict.fromkeys(statuses)))
    if len(unique) >= len(ApplicationStatus):
        raise ValueError("At least one status must stay visible on the board")
    set_setting(db, HIDDEN_BOARD_KEY, json.dumps([s.value for s in unique]))
    return unique
