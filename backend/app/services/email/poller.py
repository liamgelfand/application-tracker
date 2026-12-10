from __future__ import annotations

import logging
from datetime import datetime, timezone

from sqlalchemy import literal, or_, select, update
from sqlalchemy.orm import Session

from ...core.security import decrypt
from ...db import SessionLocal
from ...models import EmailAccount, ProcessedEmail
from .. import sync_lock, sync_progress
from ..llm.service import LLMError, get_active_provider
from ..settings_service import get_auto_apply, get_min_confidence
from ..suggestion_service import (
    apply_suggestion,
    build_interview_suggestion,
    build_suggestion_from_analysis,
)
from . import imap_client, oauth
from .analyzer import analyze_email

logger = logging.getLogger("tracker.poller")

# Abort the rest of a sync after this many LLM failures so we don't burn
# through the UID window while Ollama/API is down.
_MAX_LLM_FAILURES = 2

# Upper bound on back-to-back batches in one sync (25 mails each).
_MAX_DRAIN_BATCHES = 40

# INFO logs carry only a subject prefix; full subject/sender go to DEBUG.
_LOG_SUBJECT_CHARS = 40


def _short(subject: str | None) -> str:
    subject = subject or ""
    if len(subject) <= _LOG_SUBJECT_CHARS:
        return subject
    return subject[:_LOG_SUBJECT_CHARS] + "…"


def sync_account(
    db: Session,
    account: EmailAccount,
    *,
    fetch_limit: int = 25,
) -> dict:
    """Fetch and analyze new mail for one account.

    Always clears the progress flag on the way out, so an unexpected failure
    can't leave the UI showing a sync that will never finish.
    """
    try:
        sync_progress.begin(account.id, account.name)
        total = _sync_account(db, account, fetch_limit=fetch_limit)
        # A full batch means more mail is waiting; keep draining until caught up.
        for _ in range(_MAX_DRAIN_BATCHES):
            if (
                total.get("aborted")
                or total.get("skipped")
                or total["fetched"] < fetch_limit
            ):
                break
            before = account.last_seen_uid
            batch = _sync_account(db, account, fetch_limit=fetch_limit)
            for key in (
                "fetched", "job_related", "suggestions", "applied",
                "low_confidence", "llm_failures",
            ):
                total[key] += batch[key]
            total["aborted"] = batch["aborted"]
            if batch.get("skipped"):
                total["skipped"] = batch["skipped"]
            if account.last_seen_uid == before:
                break
        return total
    finally:
        sync_progress.release()


def _sync_account(
    db: Session,
    account: EmailAccount,
    *,
    fetch_limit: int = 25,
) -> dict:
    stats = {
        "fetched": 0,
        "job_related": 0,
        "suggestions": 0,
        "applied": 0,
        "low_confidence": 0,
        "llm_failures": 0,
        "aborted": False,
    }

    oauth_token: str | None = None
    if oauth.is_oauth(account):
        password = ""
        try:
            oauth_token = oauth.get_access_token(db, account)
        except oauth.OAuthError as exc:
            logger.warning("Account %s can't authenticate: %s", account.id, exc)
            stats["skipped"] = "oauth"
            sync_progress.fail(str(exc))
            return stats
    else:
        password = decrypt(account.password_encrypted)
        if not password:
            logger.warning("Account %s has no stored password; skipping.", account.id)
            stats["skipped"] = "no_password"
            sync_progress.fail("Account has no stored password")
            return stats

    if get_active_provider(db) is None:
        logger.warning(
            "No active LLM provider — skipping sync for account %s so mail isn't lost.",
            account.id,
        )
        sync_progress.fail("No active LLM provider configured. Add one in Settings.")
        stats["skipped"] = "no_llm"
        return stats

    try:
        emails, _fetch_max_uid, uid_validity = imap_client.fetch_new_emails(
            host=account.imap_host,
            port=account.imap_port,
            username=account.username,
            password=password,
            use_ssl=account.use_ssl,
            folder=account.folder,
            last_seen_uid=account.last_seen_uid,
            limit=fetch_limit,
            uid_validity=account.uid_validity,
            oauth_token=oauth_token,
        )
    except Exception as exc:  # noqa: BLE001
        sync_progress.fail(str(exc))
        raise

    if uid_validity is not None and uid_validity != account.uid_validity:
        if account.uid_validity is not None:
            logger.warning(
                "UIDVALIDITY of %r on account %s changed (%s -> %s); "
                "old UIDs are void, resetting last_seen_uid (was %s)",
                account.folder, account.id, account.uid_validity, uid_validity,
                account.last_seen_uid,
            )
            _retire_processed_uids(db, account)
            account.last_seen_uid = None
        account.uid_validity = uid_validity
        db.commit()

    # Process in UID order so we can advance last_seen only through a
    # contiguous success prefix (failures must not skip ahead).
    emails = sorted(emails, key=lambda m: m.uid)

    stats["fetched"] = len(emails)
    sync_progress.start(account.id, account.name, len(emails))

    auto_apply = get_auto_apply(db)
    min_confidence = get_min_confidence(db)

    # Only move the cursor past emails we've fully handled with no earlier gap.
    advance_to = account.last_seen_uid
    saw_failure = False

    for idx, msg in enumerate(emails, start=1):
        # Message-ID also counts, so mail renumbered by a UIDVALIDITY change
        # isn't sent to the LLM a second time.
        seen = [ProcessedEmail.message_uid == str(msg.uid)]
        if msg.message_id:
            seen.append(ProcessedEmail.message_id == msg.message_id)
        already = db.execute(
            select(ProcessedEmail.id)
            .where(ProcessedEmail.account_id == account.id, or_(*seen))
            .limit(1)
        ).first()
        if already:
            if not saw_failure:
                advance_to = msg.uid
            continue

        sync_progress.tick(idx, subject=msg.subject)
        logger.info("Analyzing uid=%s subject=%r", msg.uid, _short(msg.subject))
        logger.debug(
            "uid=%s full subject=%r from=%r", msg.uid, msg.subject, msg.sender
        )

        # End the read transaction before analyze/LLM so API requests aren't blocked.
        try:
            db.commit()
        except Exception:  # noqa: BLE001
            db.rollback()

        is_job_related = False
        llm_failed = False
        try:
            analysis = analyze_email(
                db, sender=msg.sender, subject=msg.subject, body=msg.body
            )
        except LLMError as exc:
            logger.warning(
                "LLM analysis failed for uid %s (%r): %s — will retry next sync",
                msg.uid, _short(msg.subject), exc,
            )
            llm_failed = True
            analysis = {}
        except Exception as exc:  # noqa: BLE001
            # One malformed email must not take down the sync thread and leave
            # the UI showing a sync that never finishes.
            logger.exception(
                "Unexpected error analyzing uid %s (%r): %s",
                msg.uid, _short(msg.subject), exc,
            )
            llm_failed = True
            analysis = {}

        if analysis is None:
            # No LLM for a non-fastpath email — leave unprocessed for retry.
            llm_failed = True
            analysis = {}

        if not llm_failed and analysis:
            logger.info(
                "uid=%s → is_job_related=%s kind=%s confidence=%s",
                msg.uid,
                analysis.get("is_job_related"),
                analysis.get("kind"),
                analysis.get("confidence"),
            )
            logger.debug("uid=%s summary=%r", msg.uid, analysis.get("summary"))

        if analysis.get("is_job_related"):
            is_job_related = True
            stats["job_related"] += 1
            conf = analysis.get("confidence")
            if conf is not None and int(conf) < min_confidence:
                logger.info(
                    "uid=%s below confidence gate (%s < %s) — no suggestion",
                    msg.uid, conf, min_confidence,
                )
                stats["low_confidence"] += 1
            else:
                suggestion = build_suggestion_from_analysis(
                    analysis,
                    sender=msg.sender,
                    subject=msg.subject,
                    snippet=msg.body,
                    email_date=msg.received_at,
                )
                if suggestion is not None:
                    db.add(suggestion)
                    db.flush()
                    stats["suggestions"] += 1
                    if auto_apply:
                        apply_suggestion(db, suggestion)
                        stats["applied"] += 1
                # Proposed interview times always wait for the user's confirmation.
                interview = build_interview_suggestion(
                    db,
                    analysis,
                    sender=msg.sender,
                    subject=msg.subject,
                    body=msg.body,
                    email_date=msg.received_at,
                    application_id=suggestion.application_id if suggestion else None,
                )
                if interview is not None:
                    db.add(interview)
                    db.flush()

        # If the LLM failed / couldn't classify, don't mark as processed and
        # don't advance last_seen_uid past this message.
        if llm_failed:
            saw_failure = True
            stats["llm_failures"] += 1
            if stats["llm_failures"] >= _MAX_LLM_FAILURES:
                logger.error(
                    "Aborting sync after %s LLM failures — remaining mail kept for retry",
                    stats["llm_failures"],
                )
                stats["aborted"] = True
                sync_progress.fail(
                    "LLM unavailable — emails left unprocessed for the next sync. "
                    "Check Settings → AI Providers (Claude active?)."
                )
                break
            continue

        db.add(
            ProcessedEmail(
                account_id=account.id,
                message_uid=str(msg.uid),
                message_id=msg.message_id,
                subject=msg.subject,
                sender=msg.sender,
                received_at=msg.received_at,
                is_job_related=is_job_related,
            )
        )
        db.commit()
        if not saw_failure:
            advance_to = msg.uid

    account.last_seen_uid = advance_to
    account.last_synced_at = datetime.now(timezone.utc)
    db.commit()
    if not stats["aborted"]:
        sync_progress.finish(
            f"Done — {stats['suggestions']} suggestion(s) from {stats['fetched']} email(s)."
        )
    return stats


def _retire_processed_uids(db: Session, account: EmailAccount) -> None:
    """Prefix old markers' UIDs with the previous UIDVALIDITY.

    The rows stay for the timeline, but can no longer collide with the
    server's new numbering.
    """
    db.execute(
        update(ProcessedEmail)
        .where(
            ProcessedEmail.account_id == account.id,
            ~ProcessedEmail.message_uid.contains(":"),
        )
        .values(
            message_uid=literal(f"{account.uid_validity}:") + ProcessedEmail.message_uid
        )
    )


def sync_all_accounts() -> None:
    """Scheduler entry point. Skips the run if another sync or a restore is
    already in progress."""
    if not sync_lock.try_acquire():
        logger.info("A sync or restore is already running; skipping scheduled sync.")
        return
    try:
        sync_active_accounts()
    finally:
        sync_lock.release()


def sync_active_accounts() -> None:
    """Sync every active account. The caller must hold the sync lock."""
    db = SessionLocal()
    try:
        accounts = (
            db.execute(select(EmailAccount).where(EmailAccount.active.is_(True)))
            .scalars()
            .all()
        )
        for account in accounts:
            try:
                stats = sync_account(db, account)
                logger.info("Synced account %s: %s", account.name, stats)
            except Exception as exc:  # noqa: BLE001 - keep the scheduler alive
                logger.exception("Failed to sync account %s: %s", account.id, exc)
    finally:
        db.close()
