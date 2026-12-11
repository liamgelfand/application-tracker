from __future__ import annotations

import logging
from datetime import datetime, timezone

from apscheduler.schedulers.background import BackgroundScheduler

from .services.auto_backup import run_scheduled_backup
from .services.email.poller import sync_all_accounts
from .services.follow_ups import run_auto_ghost_job

logger = logging.getLogger("tracker.scheduler")

scheduler = BackgroundScheduler()
JOB_ID = "email_poll"
BACKUP_JOB_ID = "auto_backup"
AUTO_GHOST_JOB_ID = "auto_ghost"


def start(interval_seconds: int) -> None:
    # Do NOT sync on startup — wait a full interval (or Sync Now in Settings).
    # Startup sync used to hit a dead Ollama provider and burn/stuck the app.
    from datetime import timedelta

    scheduler.add_job(
        sync_all_accounts,
        trigger="interval",
        seconds=interval_seconds,
        id=JOB_ID,
        replace_existing=True,
        max_instances=1,
        next_run_time=datetime.now(timezone.utc) + timedelta(seconds=interval_seconds),
    )
    # Cheap and local (no inbox or LLM), so it also runs once right at startup.
    # It does nothing unless auto-ghosting is enabled in Settings.
    scheduler.add_job(
        run_auto_ghost_job,
        trigger="interval",
        days=1,
        id=AUTO_GHOST_JOB_ID,
        replace_existing=True,
        max_instances=1,
        next_run_time=datetime.now(timezone.utc),
    )
    scheduler.start()
    logger.info(
        "Scheduler started; next sync in %ss (no sync on startup)", interval_seconds
    )


def reschedule(interval_seconds: int) -> None:
    scheduler.reschedule_job(JOB_ID, trigger="interval", seconds=interval_seconds)
    logger.info("Rescheduled inbox polling to every %ss", interval_seconds)


def schedule_auto_backup(enabled: bool, interval_hours: int) -> None:
    """Add, retime or remove the backup job. Safe before the scheduler starts."""
    if not enabled:
        if scheduler.get_job(BACKUP_JOB_ID):
            scheduler.remove_job(BACKUP_JOB_ID)
        return
    # No immediate run: "Back up now" covers that, and a restart loop must not
    # write a backup every launch.
    scheduler.add_job(
        run_scheduled_backup,
        trigger="interval",
        hours=interval_hours,
        id=BACKUP_JOB_ID,
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    logger.info("Automatic backup every %sh", interval_hours)


def shutdown() -> None:
    if scheduler.running:
        scheduler.shutdown(wait=False)
