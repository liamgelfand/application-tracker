from __future__ import annotations

import logging
import threading
from collections.abc import Callable

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import Integer, cast, select
from sqlalchemy.orm import Session

from ..core.security import decrypt, encrypt
from ..db import SessionLocal, get_db
from ..models import EmailAccount, ProcessedEmail
from ..schemas import (
    ConnectionTestRequest,
    ConnectionTestResult,
    EmailAccountCreate,
    EmailAccountOut,
    EmailAccountUpdate,
    MessageOut,
    SyncProgressOut,
    SyncStartedOut,
)
from ..services import sync_lock, sync_progress
from ..services.email import imap_client
from ..services.email.poller import sync_account, sync_active_accounts

logger = logging.getLogger("tracker.email_api")

router = APIRouter(prefix="/api/email-accounts", tags=["email"])


@router.get("/sync-progress", response_model=SyncProgressOut)
def get_sync_progress() -> SyncProgressOut:
    return SyncProgressOut(**sync_progress.get())


@router.get("", response_model=list[EmailAccountOut])
def list_accounts(db: Session = Depends(get_db)) -> list[EmailAccount]:
    return list(db.execute(select(EmailAccount)).scalars().all())


@router.post("", response_model=EmailAccountOut, status_code=201)
def create_account(
    payload: EmailAccountCreate, db: Session = Depends(get_db)
) -> EmailAccount:
    data = payload.model_dump()
    password = data.pop("password")
    account = EmailAccount(**data, password_encrypted=encrypt(password))
    db.add(account)
    db.commit()
    db.refresh(account)
    return account


@router.patch("/{account_id}", response_model=EmailAccountOut)
def update_account(
    account_id: int, payload: EmailAccountUpdate, db: Session = Depends(get_db)
) -> EmailAccount:
    account = db.get(EmailAccount, account_id)
    if account is None:
        raise HTTPException(status_code=404, detail="Account not found")
    data = payload.model_dump(exclude_unset=True)
    if "password" in data:
        password = data.pop("password")
        if password:
            account.password_encrypted = encrypt(password)
    for key, value in data.items():
        setattr(account, key, value)
    db.commit()
    db.refresh(account)
    return account


@router.delete("/{account_id}", response_model=MessageOut)
def delete_account(account_id: int, db: Session = Depends(get_db)) -> MessageOut:
    account = db.get(EmailAccount, account_id)
    if account is None:
        raise HTTPException(status_code=404, detail="Account not found")
    db.delete(account)
    db.commit()
    return MessageOut(message="Account deleted")


@router.post("/test", response_model=ConnectionTestResult)
def test_connection(payload: ConnectionTestRequest) -> ConnectionTestResult:
    ok, message = imap_client.test_connection(
        host=payload.imap_host,
        port=payload.imap_port,
        username=payload.username,
        password=payload.password,
        use_ssl=payload.use_ssl,
        folder=payload.folder,
    )
    return ConnectionTestResult(ok=ok, message=message)


@router.post("/{account_id}/reset", response_model=MessageOut)
def reset_processed(
    account_id: int,
    sync: bool = Query(False),
    db: Session = Depends(get_db),
) -> MessageOut:
    """Roll back the last 10 processed emails so the next sync re-analyzes only recent mail.

    This DELETES processed markers — Claude/Ollama will be called again on those 10.
    Prefer /catch-up to recover missed mail without re-spending credits.

    Holds the sync lock (409 if a sync is running) so a sync in flight can't
    overwrite the rolled-back cursor. With `sync=true` the re-analysis starts
    in the background under that same lock.
    """
    if sync:
        account = _syncable_account(db, account_id)
    else:
        account = db.get(EmailAccount, account_id)
        if account is None:
            raise HTTPException(status_code=404, detail="Account not found")

    _acquire_sync_lock()
    try:
        message = _reset_recent(db, account)
    except Exception:
        sync_lock.release()
        raise
    if not sync:
        sync_lock.release()
        return MessageOut(message=message)
    _start_background(_sync_one, account_id, 25)
    return MessageOut(message=f"{message} Sync started.")


def _reset_recent(db: Session, account: EmailAccount) -> str:
    # Find the 10 most recently processed emails ordered by UID descending.
    # UIDs are stored as text, so compare numerically ("99" < "100"), and
    # leave out markers retired by a UIDVALIDITY change ("<validity>:<uid>").
    recent = (
        db.query(ProcessedEmail)
        .filter(
            ProcessedEmail.account_id == account.id,
            ~ProcessedEmail.message_uid.contains(":"),
        )
        .order_by(cast(ProcessedEmail.message_uid, Integer).desc(), ProcessedEmail.id.desc())
        .limit(10)
        .all()
    )

    if not recent:
        return "No processed emails to reset."

    ids = [r.id for r in recent]
    uids = [int(r.message_uid) for r in recent if r.message_uid and r.message_uid.isdigit()]

    db.query(ProcessedEmail).filter(ProcessedEmail.id.in_(ids)).delete(
        synchronize_session=False
    )

    # Roll last_seen_uid back to just before the oldest of the deleted emails.
    if uids:
        account.last_seen_uid = min(uids) - 1 if min(uids) > 0 else None

    db.commit()
    return f"Reset {len(ids)} recent email(s). Next sync will re-analyze them."


@router.post("/sync-all", response_model=SyncStartedOut)
def sync_all() -> SyncStartedOut:
    """Start syncing every active account in the background."""
    _acquire_sync_lock()
    _start_background(sync_active_accounts)
    return SyncStartedOut(started=True, message="Sync started.")


@router.post("/{account_id}/catch-up", response_model=SyncStartedOut)
def catch_up_missed(
    account_id: int,
    lookback: int = Query(75, ge=5, le=500),
    db: Session = Depends(get_db),
) -> SyncStartedOut:
    """Re-scan recent UIDs without re-billing already-classified mail.

    Lowers last_seen_uid by `lookback`, then syncs in the background. Messages
    already in processed_emails are skipped (no LLM). Only gaps from
    failed/skipped syncs are sent to the model.
    """
    account = _syncable_account(db, account_id)

    previous = account.last_seen_uid
    if previous is None or previous <= 0:
        return SyncStartedOut(
            started=False,
            message="Nothing to catch up — inbox has not been synced yet. Use Sync Now.",
        )

    _acquire_sync_lock()
    try:
        account.last_seen_uid = max(0, int(previous) - int(lookback))
        db.commit()
    except Exception:
        sync_lock.release()
        raise
    _start_background(_sync_one, account_id, lookback)
    return SyncStartedOut(
        started=True,
        message=(
            f"Catch-up started: re-scanning UIDs after {account.last_seen_uid} "
            f"(rolled back from {previous} by {lookback}). "
            "Already-processed mail will be skipped."
        ),
    )


@router.post("/{account_id}/sync", response_model=SyncStartedOut)
def sync_now(account_id: int, db: Session = Depends(get_db)) -> SyncStartedOut:
    _syncable_account(db, account_id)
    _acquire_sync_lock()
    _start_background(_sync_one, account_id, 25)
    return SyncStartedOut(started=True, message="Sync started.")


def _syncable_account(db: Session, account_id: int) -> EmailAccount:
    account = db.get(EmailAccount, account_id)
    if account is None:
        raise HTTPException(status_code=404, detail="Account not found")
    if not decrypt(account.password_encrypted):
        raise HTTPException(status_code=409, detail="Account has no stored password")
    return account


def _acquire_sync_lock() -> None:
    if not sync_lock.try_acquire():
        raise HTTPException(
            status_code=409, detail="A sync is already running. Try again when it finishes."
        )


def _sync_one(account_id: int, fetch_limit: int) -> None:
    db = SessionLocal()
    try:
        account = db.get(EmailAccount, account_id)
        if account is None:
            return
        stats = sync_account(db, account, fetch_limit=fetch_limit)
        logger.info("Synced account %s: %s", account.name, stats)
    finally:
        db.close()


def _start_background(target: Callable[..., None], *args: object) -> None:
    """Run a sync on a worker thread that owns (and finally releases) the
    sync lock the caller already acquired. Progress is reported through
    /sync-progress."""

    def run() -> None:
        try:
            target(*args)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Background sync failed: %s", exc)
            sync_progress.fail(f"Sync failed: {exc}")
        finally:
            sync_lock.release()

    try:
        threading.Thread(target=run, name="email-sync", daemon=True).start()
    except Exception:
        sync_lock.release()
        raise
