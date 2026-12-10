from __future__ import annotations

import logging
from datetime import datetime, timezone

from apscheduler.schedulers.background import BackgroundScheduler

from .services.email.poller import sync_all_accounts
from .services.follow_ups import run_auto_ghost_job

logger = logging.getLogger("tracker.scheduler")

scheduler = BackgroundScheduler()
JOB_ID = "email_poll"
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


def shutdown() -> None:
    if scheduler.running:
        scheduler.shutdown(wait=False)
