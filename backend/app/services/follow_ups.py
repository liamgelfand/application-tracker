"""Follow-up reminders, auto-ghosting, and the weekly digest.

Every entry point takes an optional ``now`` so tests can freeze time.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import SessionLocal
from ..models import (
    Application,
    ApplicationStatus,
    EventSource,
    StatusEvent,
    Suggestion,
    SuggestionStatus,
)
from ..schemas import DigestChangeOut, DigestOut
from .settings_service import (
    FOLLOW_UP_STATUSES,
    get_auto_ghost_days,
    get_auto_ghost_enabled,
    get_follow_up_thresholds,
)

logger = logging.getLogger("tracker.follow_ups")

DIGEST_DAYS = 7
DIGEST_RECENT_LIMIT = 10


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(value: datetime | None) -> datetime | None:
    """SQLite hands back naive datetimes; they are always UTC here."""
    if value is None:
        return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def _naive(value: datetime) -> datetime:
    return value.astimezone(timezone.utc).replace(tzinfo=None)


def _follow_up_dismissed(app: Application) -> bool:
    """The reminder was dismissed and the application hasn't changed since."""
    return (
        app.follow_up_dismissed_at is not None
        and app.follow_up_dismissed_at == app.updated_at
    )


def due_follow_ups(
    db: Session, now: datetime | None = None
) -> list[tuple[Application, int, int]]:
    """(application, days waiting, threshold used) for each reminder due, oldest first."""
    now = now or _utcnow()
    thresholds = get_follow_up_thresholds(db)
    apps = db.execute(
        select(Application)
        .where(Application.status.in_(FOLLOW_UP_STATUSES))
        .order_by(Application.updated_at.asc())
    ).scalars().all()
    due: list[tuple[Application, int, int]] = []
    for app in apps:
        updated = _as_utc(app.updated_at)
        if updated is None or _follow_up_dismissed(app):
            continue
        threshold = thresholds[app.status]
        waiting = now - updated
        if waiting < timedelta(days=threshold):
            continue
        due.append((app, waiting.days, threshold))
    return due


def _last_activity(db: Session, app_ids: list[int]) -> dict[int, datetime]:
    """Newest timeline event or linked email per application."""
    latest: dict[int, datetime] = {}

    def _merge(rows) -> None:
        for app_id, when in rows:
            when = _as_utc(when)
            if when is not None and (app_id not in latest or when > latest[app_id]):
                latest[app_id] = when

    if not app_ids:
        return latest
    _merge(
        db.execute(
            select(StatusEvent.application_id, func.max(StatusEvent.created_at))
            .where(StatusEvent.application_id.in_(app_ids))
            .group_by(StatusEvent.application_id)
        ).all()
    )
    # When the email was sent, not when a sync happened to pick it up.
    _merge(
        db.execute(
            select(
                Suggestion.application_id,
                func.max(func.coalesce(Suggestion.email_date, Suggestion.created_at)),
            )
            .where(Suggestion.application_id.in_(app_ids))
            .group_by(Suggestion.application_id)
        ).all()
    )
    return latest


def auto_ghost_stale(
    db: Session, now: datetime | None = None, days: int | None = None
) -> list[int]:
    """Mark silent in-progress applications as Ghosted; returns their ids.

    Only applied / online_assessment / phone_screen / interview rows are
    considered, so saved, offer and closed statuses are never touched. Silence
    means no timeline event, linked email, creation or application date within
    ``days``. Rows whose follow-up reminder is currently dismissed are skipped:
    the user has said they're on it, and the dismissal lapses as soon as the
    application changes. Undo by setting the status back; that edit is itself a
    timeline event, so the row then gets a fresh window before it can be
    ghosted again.
    """
    now = now or _utcnow()
    days = days if days is not None else get_auto_ghost_days(db)
    cutoff = now - timedelta(days=days)
    apps = db.execute(
        select(Application).where(Application.status.in_(FOLLOW_UP_STATUSES))
    ).scalars().all()
    activity = _last_activity(db, [a.id for a in apps])

    ghosted: list[int] = []
    for app in apps:
        if app.status not in FOLLOW_UP_STATUSES or _follow_up_dismissed(app):
            continue
        candidates = [
            _as_utc(app.created_at),
            _as_utc(app.date_applied),
            activity.get(app.id),
        ]
        last = max((c for c in candidates if c is not None), default=None)
        if last is None or last > cutoff:
            continue
        db.add(
            StatusEvent(
                application_id=app.id,
                from_status=app.status,
                to_status=ApplicationStatus.ghosted,
                note=(
                    f"Auto-marked Ghosted after {days} days without activity "
                    f"(last activity {last.date().isoformat()}). "
                    "Change the status back to undo."
                ),
                source=EventSource.system,
                created_at=_naive(now),
            )
        )
        app.status = ApplicationStatus.ghosted
        ghosted.append(app.id)
    db.commit()
    return ghosted


def run_auto_ghost_job() -> None:
    """Scheduler entry point: no-op unless auto-ghosting is enabled."""
    db = SessionLocal()
    try:
        if not get_auto_ghost_enabled(db):
            return
        ghosted = auto_ghost_stale(db)
        if ghosted:
            logger.info("Auto-ghosted %d application(s): %s", len(ghosted), ghosted)
    except Exception:  # noqa: BLE001 - a failed run must not kill the scheduler
        logger.exception("Auto-ghost job failed")
    finally:
        db.close()


def build_digest(db: Session, now: datetime | None = None) -> DigestOut:
    """Summary of the last seven days."""
    now = now or _utcnow()
    start = now - timedelta(days=DIGEST_DAYS)
    start_n, now_n = _naive(start), _naive(now)

    new_apps = db.execute(
        select(func.count(Application.id)).where(
            Application.created_at >= start_n, Application.created_at <= now_n
        )
    ).scalar_one()

    rows = db.execute(
        select(StatusEvent, Application)
        .join(Application, Application.id == StatusEvent.application_id)
        .where(
            StatusEvent.created_at >= start_n,
            StatusEvent.created_at <= now_n,
            StatusEvent.from_status.is_not(None),
            StatusEvent.to_status.is_not(None),
            StatusEvent.from_status != StatusEvent.to_status,
        )
        .order_by(StatusEvent.created_at.desc(), StatusEvent.id.desc())
    ).all()

    def _reached(*statuses: ApplicationStatus) -> int:
        return len({app.id for ev, app in rows if ev.to_status in statuses})

    pending = db.execute(
        select(func.count(Suggestion.id)).where(
            Suggestion.status == SuggestionStatus.pending
        )
    ).scalar_one()

    return DigestOut(
        period_start=start,
        period_end=now,
        new_applications=new_apps,
        status_changes=len(rows),
        online_assessments=_reached(ApplicationStatus.online_assessment),
        phone_screens=_reached(ApplicationStatus.phone_screen),
        interviews=_reached(ApplicationStatus.interview),
        offers=_reached(ApplicationStatus.offer),
        newly_ghosted=_reached(ApplicationStatus.ghosted),
        pending_review=pending,
        follow_ups_due=len(due_follow_ups(db, now)),
        recent_changes=[
            DigestChangeOut(
                application_id=app.id,
                company=app.company,
                title=app.title,
                from_status=ev.from_status,
                to_status=ev.to_status,
                source=ev.source,
                created_at=ev.created_at,
            )
            for ev, app in rows[:DIGEST_RECENT_LIMIT]
        ],
    )
